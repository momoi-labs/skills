#!/usr/bin/env python3
"""Build an offline Brand Craft showcase gallery from a showcase.json study file.

Uses only the Python 3 standard library (safe with `python3 -I`).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATE = SKILL_DIR / "references" / "showcase-template.html"
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
VIEWS = ("overview", "photos", "type", "product", "sizes", "kit")
CONCEPTS = ("type-only", "integrated-initial", "character", "abstract-symbol", "product-metaphor")
STATUSES = ("current", "proposal", "retired")
ART_KEYS = ("mark", "mark_dark", "mark_mono", "lockup", "lockup_dark", "lockup_mono")
RASTER_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
FONT_MIME = {".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".otf": "font/otf"}
SVG_FORBIDDEN = {"script", "foreignobject", "image", "iframe", "embed", "object", "audio", "video", "canvas", "animate", "set", "animatemotion", "animatetransform", "handler", "listener"}
HREF_ATTRS = {"href", "{http://www.w3.org/1999/xlink}href"}
XML_DECL_RE = re.compile(r"^\ufeff?\s*<\?xml\s[^<>?]*\?>")
RASTER_MAGIC = {".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",), ".webp": (b"RIFF",)}
KIT_TEXT = {".txt", ".md"}
ARCHIVE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}-media-kit\.zip$")
ARCHIVE_MARK = b"brand-craft showcase media kit"
WINDOWS_BAD = set('<>:"/\\|?*')
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"{p}{n}" for p in ("COM", "LPT") for n in "0123456789\u00b9\u00b2\u00b3")}
GEOMETRY_ATTRS = {"d", "points", "x", "y", "cx", "cy", "r", "rx", "ry", "x1", "y1", "x2", "y2", "width", "height", "transform", "viewbox"}
NON_GEOMETRY_TAGS = {"style", "title", "desc", "metadata", "lineargradient", "radialgradient", "stop", "defs"}
GEOMETRY_TOKEN_RE = re.compile(r"[A-Za-z]+|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
COORD_ATTRS = {"x": "x", "cx": "x", "x1": "x", "x2": "x", "y": "y", "cy": "y", "y1": "y", "y2": "y"}
LENGTH_ATTRS = {"r", "rx", "ry", "width", "height"}
PATH_ARGS = {"m": "xy", "l": "xy", "t": "xy", "h": "x", "v": "y", "c": "xyxyxy", "s": "xyxy", "q": "xyxy", "a": "llrffxy", "z": ""}
PATH_COMMAND_RE = re.compile(r"[\s,]*([A-Za-z])")
PATH_NUMBER_RE = re.compile(r"[\s,]*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
PATH_FLAG_RE = re.compile(r"[\s,]*([01])")
LENGTH_RE = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(?:px)?\s*$")
TRANSFORM_RE = re.compile(r"([A-Za-z]+)\s*\(([^()]*)\)")
MARK_NODE_LIMIT = 20000


class StudyError(Exception):
    pass


def local_name(tag: str) -> str:
    return tag.split("}", 1)[-1].lower()


def safe_path(base: Path, rel: object, field: str) -> Path:
    if not isinstance(rel, str) or not rel.strip():
        raise StudyError(f"{field}: expected a relative file path")
    if rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel) or "\\" in rel:
        raise StudyError(f"{field}: absolute or Windows paths are not allowed ('{rel}')")
    parts = Path(rel).parts
    if ".." in parts or rel.startswith("~"):
        raise StudyError(f"{field}: path must stay inside the study folder ('{rel}')")
    resolved = (base / rel).resolve()
    try:
        resolved.relative_to(base.resolve())
    except ValueError as exc:
        raise StudyError(f"{field}: path resolves outside the study folder ('{rel}')") from exc
    return resolved


def sanitize_svg(path: Path, field: str) -> bytes:
    try:
        text = path.read_bytes().decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise StudyError(f"{field}: SVG must be UTF-8 text") from exc
    text = XML_DECL_RE.sub("", text, count=1).lstrip("\ufeff \t\r\n")
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.IGNORECASE):
        raise StudyError(f"{field}: DOCTYPE and ENTITY declarations are not allowed in SVG")
    if "<?" in text:
        raise StudyError(f"{field}: XML processing instructions are not allowed in SVG")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise StudyError(f"{field}: SVG parse error: {exc}") from exc
    if local_name(root.tag) != "svg":
        raise StudyError(f"{field}: root element must be <svg>")
    for el in root.iter():
        tag = local_name(el.tag)
        if tag in SVG_FORBIDDEN:
            raise StudyError(f"{field}: active or embedded <{tag}> is not allowed in SVG")
        for key, value in el.attrib.items():
            name = local_name(key)
            if name.startswith("on"):
                raise StudyError(f"{field}: event attribute '{name}' is not allowed in SVG")
            if key in HREF_ATTRS and not value.strip().startswith("#"):
                raise StudyError(f"{field}: external reference '{value}' is not allowed in SVG")
            if "\\" in value:
                raise StudyError(f"{field}: backslash in attribute '{name}' is not allowed in SVG")
            low = value.lower()
            if "javascript:" in low or "@import" in low or re.search(r"url\(\s*['\"]?(?!#)", low):
                raise StudyError(f"{field}: external or scripted value in attribute '{name}' is not allowed")
        if tag == "style" and el.text:
            if "\\" in el.text:
                raise StudyError(f"{field}: backslash in <style> is not allowed in SVG")
            low = el.text.lower()
            if "@import" in low or "javascript:" in low or re.search(r"url\(\s*['\"]?(?!#)", low):
                raise StudyError(f"{field}: external reference in <style> is not allowed")
    if not root.attrib.get("viewBox"):
        raise StudyError(f"{field}: SVG needs a viewBox")
    return text.encode("utf-8")


def check_raster(path: Path, field: str) -> bytes:
    payload = path.read_bytes()
    suffix = path.suffix.lower()
    ok = any(payload.startswith(m) for m in RASTER_MAGIC.get(suffix, ()))
    if suffix == ".webp":
        ok = ok and payload[8:12] == b"WEBP"
    if not ok:
        raise StudyError(f"{field}: file content does not match its '{suffix}' type")
    return payload


def flag(value: object, field: str) -> bool:
    if value is None:
        return False
    if not isinstance(value, bool):
        raise StudyError(f"{field}: expected true or false, got {json.dumps(value)}")
    return value


def items(value: object, field: str) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise StudyError(f"{field}: expected a list")
    for i, item in enumerate(value):
        if not isinstance(item, dict):
            raise StudyError(f"{field}[{i}]: expected an object")
    return value


def mapping(value: object, field: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise StudyError(f"{field}: expected an object")
    return value


def pair_list(value: object, field: str, hint: str) -> list:
    if not (isinstance(value, list) and len(value) == 2):
        raise StudyError(f"{field}: expected {hint}")
    return value


def data_uri(mime: str, payload: bytes) -> str:
    return f"data:{mime};base64,{base64.b64encode(payload).decode('ascii')}"


def text(value: object, field: str, limit: int = 600) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise StudyError(f"{field}: expected text")
    return value[:limit]


def number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) > 1e6:
        raise StudyError(f"{field}: expected a finite number")
    return float(value)


def ident(value: object, field: str) -> str:
    if not isinstance(value, str) or not ID_RE.match(value):
        raise StudyError(f"{field}: ids use 1-32 letters, digits, '-' or '_' ('{value}')")
    return value


class Builder:
    def __init__(self, study: Path):
        self.study = study
        self.base = study.parent
        self.gaps: list[str] = []
        self.files: dict[str, Path] = {}
        self.svgs: dict[str, bytes] = {}
        self.kits: dict[str, list[tuple[str, str, bytes, Path]]] = {}

    def load(self) -> dict:
        try:
            data = json.loads(self.study.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            raise StudyError(f"cannot read {self.study.name}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise StudyError(f"{self.study.name}: malformed JSON at line {exc.lineno}: {exc.msg}") from exc
        if not isinstance(data, dict):
            raise StudyError(f"{self.study.name}: top level must be an object")
        return data

    def asset(self, rel: object, field: str, kinds: dict[str, str] | None = None, svg: bool = False) -> str | None:
        path = safe_path(self.base, rel, field)
        if not path.is_file():
            self.gaps.append(f"{field}: missing file '{rel}'")
            return None
        suffix = path.suffix.lower()
        if svg:
            if suffix != ".svg":
                raise StudyError(f"{field}: expected an .svg file ('{rel}')")
            payload = sanitize_svg(path, field)
            self.files[field] = path
            self.svgs[field] = payload
            return data_uri("image/svg+xml", payload)
        mime = (kinds or {}).get(suffix)
        if mime is None:
            raise StudyError(f"{field}: unsupported file type '{suffix}'")
        payload = check_raster(path, field) if suffix in RASTER_MAGIC else path.read_bytes()
        self.files[field] = path
        return data_uri(mime, payload)

    def kit_member(self, rel: object, field: str) -> tuple[str, str, bytes, Path] | None:
        path = safe_path(self.base, rel, field)
        if not path.is_file():
            self.gaps.append(f"{field}: missing file '{rel}'")
            return None
        suffix = path.suffix.lower()
        if suffix == ".svg":
            return field, f"kit/{path.name}", sanitize_svg(path, field), path
        if suffix in RASTER_MAGIC:
            return field, f"kit/{path.name}", check_raster(path, field), path
        if suffix in KIT_TEXT:
            payload = path.read_bytes()
            if re.search(rb"<\s*(script|html|iframe|object|embed)\b", payload, re.IGNORECASE):
                raise StudyError(f"{field}: markup is not allowed in kit text files")
            return field, f"kit/{path.name}", payload, path
        raise StudyError(f"{field}: kit files must be .svg, .png, .jpg, .webp, .txt or .md (got '{suffix or path.name}')")

    def build_payload(self, data: dict, views: list[str], blind: bool) -> dict:
        fonts = []
        for i, f in enumerate(items(data.get("fonts"), "fonts")):
            fid = ident(f.get("id"), f"fonts[{i}].id")
            fonts.append({
                "id": fid,
                "family": text(f.get("family"), f"fonts[{i}].family", 80) or fid,
                "license": text(f.get("license"), f"fonts[{i}].license", 120),
                "source": text(f.get("source"), f"fonts[{i}].source", 300),
                "src": self.asset(f.get("file"), f"fonts[{i}].file", FONT_MIME) if f.get("file") else None,
            })
            if not f.get("file"):
                self.gaps.append(f"fonts[{i}].file ({fid}): no font file, the type study cannot render it")
            if not f.get("license"):
                self.gaps.append(f"fonts[{i}] ({fid}): license and provenance missing")
        font_ids = {f["id"] for f in fonts}

        scenes = []
        for i, s in enumerate(items(data.get("scenes"), "scenes")):
            field = f"scenes[{i}]"
            quad = s.get("quad")
            if not (isinstance(quad, list) and len(quad) == 4 and all(isinstance(p, list) and len(p) == 2 for p in quad)):
                raise StudyError(f"{field}.quad: expected four [x, y] corners (top-left, top-right, bottom-right, bottom-left)")
            size = pair_list(s.get("size"), f"{field}.size", "[width, height] in photo pixels")
            plane = pair_list(s.get("plane") or [4, 3], f"{field}.plane", "[width, height] aspect")
            if s.get("blend", "multiply") not in ("multiply", "normal", "screen", "overlay"):
                raise StudyError(f"{field}.blend: use multiply, normal, screen or overlay")
            scenes.append({
                "id": ident(s.get("id"), f"{field}.id"),
                "label": text(s.get("label"), f"{field}.label", 80),
                "photo": self.asset(s.get("photo"), f"{field}.photo", RASTER_MIME),
                "occlusion": self.asset(s.get("occlusion"), f"{field}.occlusion", {".png": "image/png", ".webp": "image/webp"}) if s.get("occlusion") else None,
                "size": [number(size[0], f"{field}.size"), number(size[1], f"{field}.size")],
                "quad": [[number(p[0], f"{field}.quad"), number(p[1], f"{field}.quad")] for p in quad],
                "plane": [number(plane[0], f"{field}.plane"), number(plane[1], f"{field}.plane")],
                "art": s.get("art") if s.get("art") in ("mark", "lockup") else "mark",
                "blend": s.get("blend", "multiply"),
                "opacity": number(s.get("opacity", 0.92), f"{field}.opacity"),
                "credit": text(s.get("credit"), f"{field}.credit", 200).strip(),
                "license": text(s.get("license"), f"{field}.license", 120).strip(),
                "cleared": flag(s.get("cleared"), f"{field}.cleared"),
                "simulated": True,
            })
            if not scenes[-1]["license"]:
                self.gaps.append(f"{field} ({s.get('id')}): photo rights not recorded, preview only")
            if not scenes[-1]["credit"]:
                self.gaps.append(f"{field} ({s.get('id')}): photo credit not recorded, preview only")
            scenes[-1]["cleared"] = scenes[-1]["cleared"] and bool(scenes[-1]["license"] and scenes[-1]["credit"])

        screens = []
        for i, sc in enumerate(items(data.get("screens"), "screens")):
            field = f"screens[{i}]"
            size = pair_list(sc.get("size"), f"{field}.size", "[width, height] in screenshot pixels")
            placements = []
            for j, p in enumerate(items(sc.get("placements"), f"{field}.placements")):
                pf = f"{field}.placements[{j}]"
                bg = text(p.get("bg"), f"{pf}.bg", 40)
                if bg and not HEX_RE.match(bg):
                    raise StudyError(f"{pf}.bg: expected #RRGGBB")
                placements.append({
                    "label": text(p.get("label"), f"{pf}.label", 60),
                    "art": p.get("art") if p.get("art") in ("mark", "lockup") else "mark",
                    "x": number(p.get("x"), f"{pf}.x"), "y": number(p.get("y"), f"{pf}.y"),
                    "w": number(p.get("w"), f"{pf}.w"), "h": number(p.get("h"), f"{pf}.h"),
                    "bg": bg, "dark": flag(p.get("dark"), f"{pf}.dark"),
                })
            screens.append({
                "id": ident(sc.get("id"), f"{field}.id"),
                "label": text(sc.get("label"), f"{field}.label", 80),
                "image": self.asset(sc.get("image"), f"{field}.image", RASTER_MIME),
                "size": [number(size[0], f"{field}.size"), number(size[1], f"{field}.size")],
                "placements": placements,
            })

        entries = []
        retired = []
        seen: set[str] = set()
        approved = 0
        for i, e in enumerate(items(data.get("entries"), "entries")):
            field = f"entries[{i}]"
            eid = ident(e.get("id"), f"{field}.id")
            if eid in seen:
                raise StudyError(f"{field}.id: duplicate id '{eid}'")
            seen.add(eid)
            status = e.get("status", "proposal")
            if status not in STATUSES:
                raise StudyError(f"{field}.status: use current, proposal or retired")
            if status == "retired":
                retired.append(eid)
                continue
            is_approved = flag(e.get("approved"), f"{field}.approved")
            art_in = mapping(e.get("art"), f"{field}.art")
            art = {}
            for key in ART_KEYS:
                if art_in.get(key):
                    uri = self.asset(art_in[key], f"{field}.art.{key}", svg=True)
                    if uri:
                        art[key] = uri
            if "mark" not in art:
                self.gaps.append(f"{field} ({eid}): mark artwork missing")
            font = text(e.get("font"), f"{field}.font", 32)
            if font and font not in font_ids:
                self.gaps.append(f"{field} ({eid}): font '{font}' is not listed in fonts")
            captures = {}
            for sid, rel in mapping(e.get("captures"), f"{field}.captures").items():
                ident(sid, f"{field}.captures key")
                uri = self.asset(rel, f"{field}.captures.{sid}", RASTER_MIME)
                if uri:
                    captures[sid] = uri
            if is_approved:
                approved += 1
            kit_in = e.get("kit")
            if kit_in is not None and not isinstance(kit_in, list):
                raise StudyError(f"{field}.kit: expected a list of file paths")
            self.kits[eid] = [m for j, rel in enumerate(kit_in or []) if (m := self.kit_member(rel, f"{field}.kit[{j}]"))]
            entries.append({
                "id": eid,
                "name": text(e.get("name"), f"{field}.name", 80) or eid,
                "status": status,
                "approved": is_approved,
                "concept": text(e.get("concept"), f"{field}.concept", 40),
                "silhouette": text(e.get("silhouette"), f"{field}.silhouette", 120),
                "font": font,
                "rationale": text(e.get("rationale"), f"{field}.rationale"),
                "tradeoff": text(e.get("tradeoff"), f"{field}.tradeoff"),
                "art": art,
                "captures": captures,
                "kit": [],
            })
        if approved > 1:
            raise StudyError("only one entry can be approved for the cleared media kit")
        if not entries:
            raise StudyError("entries: add at least one current or proposal entry")
        for e in entries:
            for s in scenes:
                if s["art"] not in e["art"]:
                    self.gaps.append(f"{e['id']}: scene {s['id']} asks for the {s['art']} artwork, which is missing")
            for sc in screens:
                if sc["id"] in e["captures"]:
                    continue
                for p in sc["placements"]:
                    if p["art"] not in e["art"]:
                        self.gaps.append(f"{e['id']}: screen {sc['id']} asks for the {p['art']} artwork, which is missing")
        for view, key in (("photos", "scenes"), ("type", "fonts"), ("product", "screens")):
            if view in views and not {"scenes": scenes, "fonts": fonts, "screens": screens}[key]:
                self.gaps.append(f"{view} view: the study has no {key}; add them or leave the view out with --views")

        lang = data.get("lang", "en")
        if not re.match(r"^[a-zA-Z]{2,3}(-[A-Za-z0-9]{2,8})?$", str(lang)):
            raise StudyError("lang: expected a BCP 47 tag such as en or pt-BR")
        return {
            "title": text(data.get("title"), "title", 120) or "Brand showcase",
            "brand": text(data.get("brand"), "brand", 60),
            "lang": lang,
            "labels": {k: text(v, f"labels.{k}", 80) for k, v in mapping(data.get("labels"), "labels").items() if ID_RE.match(k)},
            "views": views,
            "blind": blind,
            "fonts": fonts,
            "scenes": scenes,
            "screens": screens,
            "entries": entries,
            "retired": retired,
            "gaps": self.gaps,
        }

    @staticmethod
    def remove_old_archives(downloads: Path, root: Path) -> None:
        if not guard(downloads, root).is_dir():
            return
        for path in downloads.iterdir():
            if ARCHIVE_RE.match(path.name) and Builder.is_ours(path):
                guard(path, root).unlink()

    @staticmethod
    def is_ours(path: Path) -> bool:
        if not path.is_file() or path.is_symlink():
            return False
        try:
            with zipfile.ZipFile(path) as zf:
                return zf.comment == ARCHIVE_MARK
        except (zipfile.BadZipFile, OSError):
            return False

    def blocked_photos(self, payload: dict) -> tuple[dict[Path, str], dict[str, str]]:
        paths: dict[Path, str] = {}
        hashes: dict[str, str] = {}
        for i, s in enumerate(payload["scenes"]):
            if s["cleared"]:
                continue
            for key in ("photo", "occlusion"):
                path = self.files.get(f"scenes[{i}].{key}")
                if path:
                    paths[path] = s["id"]
                    hashes[hashlib.sha256(path.read_bytes()).hexdigest()] = s["id"]
        return paths, hashes

    def write_kit(self, data: dict, payload: dict, out: Path) -> None:
        root = out.resolve()
        downloads = guard(out / "downloads", root)
        entry = next((e for e in payload["entries"] if e["approved"]), None)
        if entry is not None:
            name = f"{entry['id'].lower()}-media-kit.zip"
            target = downloads / name
            paths, hashes = self.blocked_photos(payload)
            exports = [(field, arc, path) for field, arc, _, path in self.kits.get(entry["id"], [])]
            for i, s in enumerate(payload["scenes"]):
                path = self.files.get(f"scenes[{i}].photo")
                if s["cleared"] and path:
                    exports.append((f"scenes[{i}].photo", f"photos/{path.name}", path))
            for field, arc, path in exports:
                sid = paths.get(path) or hashes.get(hashlib.sha256(path.read_bytes()).hexdigest())
                if sid:
                    raise StudyError(f"{field}: '{arc}' is the photo of scene {sid}, whose rights are not cleared")
            members = self.kit_contents(data, payload, entry)
            guard(target, root)
            if target.exists() and not self.is_ours(target):
                raise StudyError(f"{target}: a file with this name exists and was not made by this builder; move it away and build again")
        self.remove_old_archives(downloads, root)
        if entry is None:
            return
        downloads.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.comment = ARCHIVE_MARK
            for arc, blob in members:
                zf.writestr(arc, blob)
        entry["kit"] = [{"href": f"downloads/{name}", "label": name, "files": sorted(arc for arc, _ in members)}]

    def kit_contents(self, data: dict, payload: dict, entry: dict) -> list[tuple[str, bytes]]:
        sources: list[tuple[str, str, bytes]] = []
        prefix = self.index_of(data, entry["id"])
        for key in ART_KEYS:
            field = f"{prefix}.art.{key}"
            path = self.files.get(field)
            if path:
                sources.append((field, f"logo/{path.name}", self.svgs[field]))
        sources.extend((field, arc, blob) for field, arc, blob, _ in self.kits.get(entry["id"], []))
        credits = [f"{payload['brand'] or payload['title']} media kit: {entry['name']} ({entry['id']})", ""]
        credited: dict[str, tuple[str, str, bytes]] = {}
        by_content: dict[str, tuple[str, str]] = {}
        for i, s in enumerate(payload["scenes"]):
            field = f"scenes[{i}].photo"
            path = self.files.get(field)
            if not (s["cleared"] and path):
                credits.append(f"Excluded scene {s['id']}: rights not cleared")
                continue
            arc = f"photos/{path.name}"
            blob = path.read_bytes()
            sources.append((field, arc, blob))
            line = f"{arc}: {s['credit']} ({s['license']})"
            prior = credited.get(arc)
            if prior is None:
                credited[arc] = (field, line, blob)
                credits.append(line)
            elif prior[2] == blob and prior[1] != line:
                raise StudyError(f"{field}: '{arc}' is also the photo of {prior[0]} with a different credit or license; make them match")
            rights = (s["credit"], s["license"])
            twin = by_content.setdefault(hashlib.sha256(blob).hexdigest(), (field, rights))
            if twin[1] != rights:
                raise StudyError(f"{field}: '{arc}' has the same content as the photo of {twin[0]} with a different credit or license; make them match")
        for f in payload["fonts"]:
            credits.append(f"Font {f['family']}: {f['license'] or 'license missing'} {f['source']}".rstrip())
        sources.append(("credits", "CREDITS.txt", ("\n".join(credits) + "\n").encode("utf-8")))
        members: list[tuple[str, bytes]] = []
        seen: dict[str, tuple[str, str, bytes]] = {}
        for field, arc, blob in sources:
            if not portable(arc):
                raise StudyError(f"{field}: file name {arc!r} is not valid on Windows (no <>:\"\\|?*, control characters, trailing dot or space, or names such as CON, NUL, COM1); rename it")
            key = unicodedata.normalize("NFC", arc).casefold()
            if key in seen:
                first, first_arc, first_blob = seen[key]
                if first_arc == arc and first_blob == blob:
                    continue
                raise StudyError(f"{field} and {first}: both files become '{first_arc}' in the media kit (case and Unicode form are ignored); rename one of them")
            seen[key] = (field, arc, blob)
            members.append((arc, blob))
        return members

    @staticmethod
    def index_of(data: dict, eid: str) -> str:
        for i, e in enumerate(items(data.get("entries"), "entries")):
            if e.get("id") == eid:
                return f"entries[{i}]"
        return ""


def portable(arc: str) -> bool:
    for part in arc.split("/"):
        if not part or part[-1] in ". " or any(c in WINDOWS_BAD or ord(c) < 32 or ord(c) == 127 for c in part):
            return False
        if part.split(".", 1)[0].rstrip(" ").upper() in WINDOWS_RESERVED:
            return False
    return True


def guard(path: Path, root: Path) -> Path:
    if path.is_symlink():
        raise StudyError(f"{path}: is a symbolic link; the builder does not write or delete through links in --out")
    try:
        path.resolve().relative_to(root)
    except ValueError as exc:
        raise StudyError(f"{path}: resolves outside --out") from exc
    return path


def geometry_value(value: str) -> str:
    out = []
    for tok in GEOMETRY_TOKEN_RE.findall(value):
        out.append(tok if tok[0].isalpha() else f"{round(float(tok), 3) + 0:g}")
    return " ".join(out)


def geometry_number(value: float) -> str:
    return format(round(value, 4) + 0, ".4f").rstrip("0").rstrip(".")


def normalized(value: float, frame: tuple | None, axis: str) -> str:
    if frame:
        offset = frame[0] if axis == "x" else frame[1] if axis == "y" else 0
        value = (value - offset) / frame[2]
    return geometry_number(value)


def geometry_length(value: str) -> float:
    match = LENGTH_RE.match(value)
    if not match:
        raise ValueError(value)
    return float(match.group(1))


def path_key(d: str, frame: tuple | None) -> str:
    out: list[str] = []
    pos, cmd, start = 0, None, True
    while True:
        match = PATH_COMMAND_RE.match(d, pos)
        if match:
            cmd, pos = match.group(1), match.end()
            if cmd.lower() not in PATH_ARGS:
                raise ValueError(cmd)
            out.append("M" if start and cmd == "m" else cmd)
            if cmd.lower() == "z":
                continue
        elif not d[pos:].strip(" \t\r\n,"):
            return " ".join(out)
        elif cmd is None or cmd.lower() == "z":
            raise ValueError(d[pos:])
        elif cmd in "Mm":
            cmd = "L" if cmd == "M" else "l"
            out.append(cmd)
        for kind in PATH_ARGS[cmd.lower()]:
            match = (PATH_FLAG_RE if kind == "f" else PATH_NUMBER_RE).match(d, pos)
            if not match:
                raise ValueError(d[pos:])
            pos = match.end()
            if kind in "fr":
                out.append(geometry_value(match.group(1)))
            else:
                out.append(normalized(float(match.group(1)), frame, "l" if cmd.islower() and not start else kind))
        start = False


def transform_key(value: str, frame: tuple | None) -> str:
    out = []
    parts = TRANSFORM_RE.findall(value)
    if not parts or TRANSFORM_RE.sub("", value).strip(" \t\r\n,"):
        raise ValueError(value)
    for name, args in parts:
        name = name.lower()
        nums = [float(t) for t in GEOMETRY_TOKEN_RE.findall(args) if not t[0].isalpha()]
        if name == "translate":
            vals = [normalized(v, frame, "l") for v in nums]
        elif name == "matrix" and len(nums) == 6:
            vals = [geometry_number(v) for v in nums[:4]] + [normalized(v, frame, "l") for v in nums[4:]]
        elif name == "rotate" and len(nums) == 3:
            vals = [geometry_number(nums[0]), normalized(nums[1], frame, "x"), normalized(nums[2], frame, "y")]
        else:
            vals = [geometry_number(v) for v in nums]
        out.append(f"{name}({' '.join(vals)})")
    return " ".join(out)


def geometry_attr(tag: str, name: str, value: str, frame: tuple | None) -> str:
    try:
        if name == "d":
            return path_key(value, frame)
        if name == "transform":
            return transform_key(value, frame)
        if name == "points":
            nums = [float(t) for t in GEOMETRY_TOKEN_RE.findall(value) if not t[0].isalpha()]
            if len(nums) % 2:
                raise ValueError(value)
            return " ".join(normalized(v, frame, "xy"[i % 2]) for i, v in enumerate(nums))
        if name in LENGTH_ATTRS or (tag == "use" and name in ("x", "y")):
            return normalized(geometry_length(value), frame, "l")
        if name in COORD_ATTRS:
            return normalized(geometry_length(value), frame, COORD_ATTRS[name])
    except ValueError:
        pass
    return geometry_value(value)


def geometry_key(el: ET.Element, ids: dict, frame: tuple | None, budget: list[int], seen: frozenset = frozenset()) -> tuple:
    budget[0] -= 1
    if budget[0] < 0:
        raise ValueError("mark references expand too far")
    tag = local_name(el.tag)
    attrs = [(local_name(k), geometry_attr(tag, local_name(k), v, frame)) for k, v in el.attrib.items() if local_name(k) in GEOMETRY_ATTRS]
    words = " ".join((el.text or "").split())
    children = [geometry_key(c, ids, frame, budget, seen) for c in el if local_name(c.tag) not in NON_GEOMETRY_TAGS]
    if tag == "use":
        ref = next((el.attrib[k].strip()[1:] for k in ("href", "{http://www.w3.org/1999/xlink}href") if el.attrib.get(k, "").strip().startswith("#")), None)
        if ref in ids and ref not in seen:
            children.append(geometry_key(ids[ref], ids, frame, budget, seen | {ref}))
    tails = " ".join(" ".join((c.tail or "").split()) for c in el).strip()
    return (tag, tuple(sorted(attrs)), words, tails, tuple(children))


def mark_key(root: ET.Element) -> tuple:
    ids: dict[str, ET.Element] = {}
    for el in root.iter():
        if el.get("id"):
            ids.setdefault(el.get("id").strip(), el)
    box = [float(t) for t in GEOMETRY_TOKEN_RE.findall(root.get("viewBox", "")) if not t[0].isalpha()]
    frame, size = None, ()
    if len(box) == 4 and box[2] > 0 and box[3] > 0:
        frame, size = (box[0], box[1], box[2]), (("aspect", geometry_number(box[2] / box[3])),)
    else:
        try:
            width = geometry_length(root.get("width", ""))
        except ValueError:
            width = 0
        try:
            height = geometry_length(root.get("height", ""))
        except ValueError:
            height = 0
        if width > 0:
            frame = (0, 0, width)
            size = (("aspect", geometry_number(width / height)),) if height > 0 else ()
        elif root.get("viewBox"):
            size = (("viewbox", geometry_value(root.get("viewBox"))),)
    budget = [MARK_NODE_LIMIT]
    words = " ".join((root.text or "").split())
    children = tuple(geometry_key(c, ids, frame, budget) for c in root if local_name(c.tag) not in NON_GEOMETRY_TAGS)
    tails = " ".join(" ".join((c.tail or "").split()) for c in root).strip()
    return ("svg", size, words, tails, children)


def mark_signature(base: Path, entry: dict, field: str) -> tuple[bytes, object] | None:
    rel = mapping(entry.get("art"), f"{field}.art").get("mark")
    if not rel:
        return None
    path = safe_path(base, rel, f"{field}.art.mark")
    if not path.is_file():
        return None
    raw = path.read_bytes()
    text = XML_DECL_RE.sub("", raw.decode("utf-8", errors="replace"), count=1).lstrip("\ufeff \t\r\n")
    if re.search(r"<!DOCTYPE|<!ENTITY|<\?", text, re.IGNORECASE):
        return raw, re.sub(r">\s+<", "><", re.sub(r"\s+", " ", text)).strip()
    try:
        return raw, mark_key(ET.fromstring(text))
    except (ET.ParseError, ValueError):
        return raw, re.sub(r">\s+<", "><", re.sub(r"\s+", " ", text)).strip()


def divergence_report(data: dict, base: Path) -> tuple[list[str], list[str]]:
    families: dict[str, str] = {}
    files: dict[str, set[str]] = {}
    unnamed = []
    for i, f in enumerate(items(data.get("fonts"), "fonts")):
        if isinstance(f.get("id"), str):
            name = f.get("family").strip() if isinstance(f.get("family"), str) else ""
            families[f["id"]] = name
            if not name:
                unnamed.append(f"fonts[{i}] ({f['id']}): family name missing; --broad needs it to count distinct families")
            keys = set()
            if f.get("file"):
                path = safe_path(base, f.get("file"), f"fonts[{i}].file")
                keys.add(f"path:{path}")
                if path.is_file():
                    keys.add(f"sha:{hashlib.sha256(path.read_bytes()).hexdigest()}")
            files[f["id"]] = keys
    indexed = [(f"entries[{i}]", e) for i, e in enumerate(items(data.get("entries"), "entries"))]
    proposals = [(field, e) for field, e in indexed if e.get("status", "proposal") == "proposal"]

    def family(e: dict) -> str:
        return families.get(e.get("font"), "") if isinstance(e.get("font"), str) else ""

    declared = set(families)
    log = [f"{e.get('id')}: concept={e.get('concept') or '?'} silhouette={e.get('silhouette') or '?'} font={e.get('font') or '?'} family={family(e) or '?'}" for _, e in proposals]
    errors = unnamed + [f"{e.get('id')}: font '{e.get('font')}' is not declared in fonts" for _, e in proposals if e.get("font") and e.get("font") not in declared]
    concepts = {e.get("concept") for _, e in proposals if e.get("concept") in CONCEPTS}
    groups: list[set[str]] = []
    for fid in {e.get("font") for _, e in proposals if isinstance(e.get("font"), str) and families.get(e.get("font"))}:
        keys = {f"name:{families[fid].casefold()}"} | files[fid]
        merged = [g for g in groups if g & keys]
        for g in merged:
            groups.remove(g)
            keys |= g
        groups.append(keys)
    if len(concepts) < 4:
        errors.append(f"broad study needs at least 4 of the 5 concept types, found {len(concepts)}: {', '.join(sorted(concepts)) or 'none'}")
    if len(groups) < 4:
        errors.append(f"broad study needs at least 4 distinct primary font families, found {len(groups)}")
    sigs = {field: mark_signature(base, e, field) for field, e in proposals}
    for i, (fa, a) in enumerate(proposals):
        for fb, b in proposals[i + 1 :]:
            if (a.get("concept"), str(a.get("silhouette") or "").lower(), family(a).casefold()) == (b.get("concept"), str(b.get("silhouette") or "").lower(), family(b).casefold()):
                errors.append(f"{a.get('id')} and {b.get('id')} share concept, silhouette and font family; they differ only cosmetically")
            sa, sb = sigs[fa], sigs[fb]
            if sa and sb and (sa[0] == sb[0] or sa[1] == sb[1]):
                errors.append(f"{a.get('id')} and {b.get('id')} use identical mark artwork")
    return log, errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Build an offline Brand Craft showcase gallery.")
    parser.add_argument("study", help="Path to showcase.json; asset paths resolve relative to its folder")
    parser.add_argument("--out", required=True, help="Output folder for index.html and downloads/")
    parser.add_argument("--views", default=",".join(VIEWS), help=f"Comma-separated views to include (default: {','.join(VIEWS)})")
    parser.add_argument("--blind", action="store_true", help="Open with names and descriptions hidden for an uncaptioned review")
    parser.add_argument("--broad", action="store_true", help="Enforce broad-study divergence: 4+ concept types, 4+ fonts, no cosmetic twins")
    parser.add_argument("--require-complete", action="store_true", help="Exit non-zero when the comparison has gaps")
    args = parser.parse_args()

    views = [v.strip() for v in args.views.split(",") if v.strip()]
    unknown = [v for v in views if v not in VIEWS]
    if unknown or not views:
        parser.error(f"--views: unknown view(s) {', '.join(unknown) or '(empty)'}; choose from {', '.join(VIEWS)}")

    builder = Builder(Path(args.study))
    try:
        data = builder.load()
        if args.broad:
            log, problems = divergence_report(data, builder.base)
            for line in log:
                print(f"DIRECTION {line}")
            if problems:
                for p in problems:
                    print(f"FAIL: {p}")
                sys.exit(1)
        payload = builder.build_payload(data, views, args.blind)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        index = guard(out / "index.html", out.resolve())
        builder.write_kit(data, payload, out)
    except StudyError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(2)

    blob = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    html = TEMPLATE.read_text(encoding="utf-8").replace("__LANG__", payload["lang"]).replace("__PAYLOAD__", blob)
    index.write_text(html, encoding="utf-8")
    for name in payload["retired"]:
        print(f"INFO: retired entry {name} excluded from gallery, comparison and downloads")
    for gap in payload["gaps"]:
        print(f"GAP: {gap}")
    print(f"Wrote {out / 'index.html'} ({len(payload['entries'])} entries, {len(payload['scenes'])} scenes, {len(payload['screens'])} screens)")
    for e in payload["entries"]:
        for k in e["kit"]:
            print(f"Wrote {out / k['href']} ({len(k['files'])} files)")
    if payload["gaps"]:
        print(f"INCOMPLETE: {len(payload['gaps'])} gap(s); do not call this comparison finished")
        if args.require_complete:
            sys.exit(1)


if __name__ == "__main__":
    main()
