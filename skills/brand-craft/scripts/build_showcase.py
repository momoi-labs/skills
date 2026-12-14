#!/usr/bin/env python3
"""Build an offline Brand Craft showcase gallery from a showcase.json study file.

Uses only the Python 3 standard library (safe with `python3 -I`).
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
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
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="strict")
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.IGNORECASE):
        raise StudyError(f"{field}: DOCTYPE and ENTITY declarations are not allowed in SVG")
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
            low = value.lower()
            if "javascript:" in low or "@import" in low or re.search(r"url\(\s*['\"]?(?!#)", low):
                raise StudyError(f"{field}: external or scripted value in attribute '{name}' is not allowed")
        if tag == "style" and el.text:
            low = el.text.lower()
            if "@import" in low or "javascript:" in low or re.search(r"url\(\s*['\"]?(?!#)", low):
                raise StudyError(f"{field}: external reference in <style> is not allowed")
    if not root.attrib.get("viewBox"):
        raise StudyError(f"{field}: SVG needs a viewBox")
    return raw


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
            return data_uri("image/svg+xml", payload)
        mime = (kinds or {}).get(suffix)
        if mime is None:
            raise StudyError(f"{field}: unsupported file type '{suffix}'")
        self.files[field] = path
        return data_uri(mime, path.read_bytes())

    def build_payload(self, data: dict, views: list[str], blind: bool) -> dict:
        fonts = []
        for i, f in enumerate(data.get("fonts") or []):
            fid = ident(f.get("id"), f"fonts[{i}].id")
            fonts.append({
                "id": fid,
                "family": text(f.get("family"), f"fonts[{i}].family", 80) or fid,
                "license": text(f.get("license"), f"fonts[{i}].license", 120),
                "source": text(f.get("source"), f"fonts[{i}].source", 300),
                "src": self.asset(f.get("file"), f"fonts[{i}].file", FONT_MIME) if f.get("file") else None,
            })
            if not f.get("license"):
                self.gaps.append(f"fonts[{i}] ({fid}): license and provenance missing")
        font_ids = {f["id"] for f in fonts}

        scenes = []
        for i, s in enumerate(data.get("scenes") or []):
            field = f"scenes[{i}]"
            quad = s.get("quad")
            if not (isinstance(quad, list) and len(quad) == 4 and all(isinstance(p, list) and len(p) == 2 for p in quad)):
                raise StudyError(f"{field}.quad: expected four [x, y] corners (top-left, top-right, bottom-right, bottom-left)")
            size = s.get("size")
            if not (isinstance(size, list) and len(size) == 2):
                raise StudyError(f"{field}.size: expected [width, height] in photo pixels")
            plane = s.get("plane") or [4, 3]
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
                "credit": text(s.get("credit"), f"{field}.credit", 200),
                "license": text(s.get("license"), f"{field}.license", 120),
                "cleared": bool(s.get("cleared")) and bool(s.get("license")),
                "simulated": True,
            })
            if not s.get("license"):
                self.gaps.append(f"{field} ({s.get('id')}): photo rights not recorded, preview only")

        screens = []
        for i, sc in enumerate(data.get("screens") or []):
            field = f"screens[{i}]"
            size = sc.get("size")
            if not (isinstance(size, list) and len(size) == 2):
                raise StudyError(f"{field}.size: expected [width, height] in screenshot pixels")
            placements = []
            for j, p in enumerate(sc.get("placements") or []):
                pf = f"{field}.placements[{j}]"
                bg = p.get("bg", "")
                if bg and not HEX_RE.match(bg):
                    raise StudyError(f"{pf}.bg: expected #RRGGBB")
                placements.append({
                    "label": text(p.get("label"), f"{pf}.label", 60),
                    "art": p.get("art") if p.get("art") in ("mark", "lockup") else "mark",
                    "x": number(p.get("x"), f"{pf}.x"), "y": number(p.get("y"), f"{pf}.y"),
                    "w": number(p.get("w"), f"{pf}.w"), "h": number(p.get("h"), f"{pf}.h"),
                    "bg": bg, "dark": bool(p.get("dark")),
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
        for i, e in enumerate(data.get("entries") or []):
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
            art_in = e.get("art") or {}
            art = {}
            for key in ART_KEYS:
                if art_in.get(key):
                    uri = self.asset(art_in[key], f"{field}.art.{key}", svg=True)
                    if uri:
                        art[key] = uri
            if "mark" not in art:
                self.gaps.append(f"{field} ({eid}): mark artwork missing")
            font = e.get("font") or ""
            if font and font not in font_ids:
                self.gaps.append(f"{field} ({eid}): font '{font}' is not listed in fonts")
            captures = {}
            for sid, rel in (e.get("captures") or {}).items():
                ident(sid, f"{field}.captures key")
                uri = self.asset(rel, f"{field}.captures.{sid}", RASTER_MIME)
                if uri:
                    captures[sid] = uri
            if e.get("approved"):
                approved += 1
            entries.append({
                "id": eid,
                "name": text(e.get("name"), f"{field}.name", 80) or eid,
                "status": status,
                "approved": bool(e.get("approved")),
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
                if s["art"] not in e["art"] and "mark" not in e["art"]:
                    self.gaps.append(f"{e['id']}: no artwork for scene {s['id']}")

        lang = data.get("lang", "en")
        if not re.match(r"^[a-zA-Z]{2,3}(-[A-Za-z0-9]{2,8})?$", str(lang)):
            raise StudyError("lang: expected a BCP 47 tag such as en or pt-BR")
        return {
            "title": text(data.get("title"), "title", 120) or "Brand showcase",
            "brand": text(data.get("brand"), "brand", 60),
            "lang": lang,
            "labels": {k: text(v, f"labels.{k}", 80) for k, v in (data.get("labels") or {}).items() if isinstance(k, str) and ID_RE.match(k)},
            "views": views,
            "blind": blind,
            "fonts": fonts,
            "scenes": scenes,
            "screens": screens,
            "entries": entries,
            "retired": retired,
            "gaps": self.gaps,
        }

    def write_kit(self, data: dict, payload: dict, out: Path) -> None:
        entry = next((e for e in payload["entries"] if e["approved"]), None)
        if entry is None:
            return
        raw = next(e for e in data["entries"] if e.get("id") == entry["id"])
        downloads = out / "downloads"
        downloads.mkdir(parents=True, exist_ok=True)
        name = f"{entry['id'].lower()}-media-kit.zip"
        members: list[tuple[str, Path]] = []
        for key in ART_KEYS:
            path = self.files.get(f"{self.index_of(data, entry['id'])}.art.{key}")
            if path:
                members.append((f"logo/{path.name}", path))
        for j, rel in enumerate(raw.get("kit") or []):
            path = safe_path(self.base, rel, f"{entry['id']}.kit[{j}]")
            if path.is_file():
                members.append((f"kit/{path.name}", path))
            else:
                self.gaps.append(f"{entry['id']}.kit[{j}]: missing file '{rel}'")
        credits = [f"{payload['brand'] or payload['title']} media kit: {entry['name']} ({entry['id']})", ""]
        for i, s in enumerate(payload["scenes"]):
            path = self.files.get(f"scenes[{i}].photo")
            if s["cleared"] and path:
                members.append((f"photos/{path.name}", path))
                credits.append(f"photos/{path.name}: {s['credit'] or 'no credit given'} ({s['license']})")
            else:
                credits.append(f"Excluded scene {s['id']}: rights not cleared")
        for f in payload["fonts"]:
            credits.append(f"Font {f['family']}: {f['license'] or 'license missing'} {f['source']}".rstrip())
        with zipfile.ZipFile(downloads / name, "w", zipfile.ZIP_DEFLATED) as zf:
            used = set()
            for arc, path in members:
                if arc in used:
                    continue
                used.add(arc)
                zf.write(path, arc)
            zf.writestr("CREDITS.txt", "\n".join(credits) + "\n")
            used.add("CREDITS.txt")
        entry["kit"] = [{"href": f"downloads/{name}", "label": name, "files": sorted(used)}]

    @staticmethod
    def index_of(data: dict, eid: str) -> str:
        for i, e in enumerate(data.get("entries") or []):
            if e.get("id") == eid:
                return f"entries[{i}]"
        return ""


def divergence_report(entries: list[dict]) -> tuple[list[str], list[str]]:
    proposals = [e for e in entries if e.get("status", "proposal") == "proposal"]
    log = [f"{e.get('id')}: concept={e.get('concept') or '?'} silhouette={e.get('silhouette') or '?'} font={e.get('font') or '?'}" for e in proposals]
    errors = []
    concepts = {e.get("concept") for e in proposals if e.get("concept") in CONCEPTS}
    fonts = {e.get("font") for e in proposals if e.get("font")}
    if len(concepts) < 4:
        errors.append(f"broad study needs at least 4 of the 5 concept types, found {len(concepts)}: {', '.join(sorted(concepts)) or 'none'}")
    if len(fonts) < 4:
        errors.append(f"broad study needs at least 4 distinct primary font families, found {len(fonts)}")
    for i, a in enumerate(proposals):
        for b in proposals[i + 1 :]:
            if (a.get("concept"), (a.get("silhouette") or "").lower(), a.get("font")) == (b.get("concept"), (b.get("silhouette") or "").lower(), b.get("font")):
                errors.append(f"{a.get('id')} and {b.get('id')} share concept, silhouette and font; they differ only cosmetically")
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
            log, problems = divergence_report([e for e in data.get("entries") or [] if isinstance(e, dict)])
            for line in log:
                print(f"DIRECTION {line}")
            if problems:
                for p in problems:
                    print(f"FAIL: {p}")
                sys.exit(1)
        payload = builder.build_payload(data, views, args.blind)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        builder.write_kit(data, payload, out)
    except StudyError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(2)

    blob = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    html = TEMPLATE.read_text(encoding="utf-8").replace("__LANG__", payload["lang"]).replace("__PAYLOAD__", blob)
    (out / "index.html").write_text(html, encoding="utf-8")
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
