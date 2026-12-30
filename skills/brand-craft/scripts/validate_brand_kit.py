#!/usr/bin/env python3
"""Validate a Momoi Labs `docs/brand/` kit and optional React `<BrandMark />` component.

Uses 100% Python 3 standard library (safe with `python3 -I`).
"""

from __future__ import annotations

import argparse
import math
import re
import stat
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from urllib.parse import unquote

BASE_REQUIRED = (
    "mark.svg",
    "mark-mono.svg",
    "favicon.svg",
    "wordmark.svg",
    "lockup.svg",
    "lockup-mono.svg",
    "lockup-stacked.svg",
    "lockup-stacked-mono.svg",
    "usage.html",
    "README.md",
)
DARK_VARIANTS = ("mark-dark.svg", "lockup-dark.svg", "lockup-stacked-dark.svg")
INTEGRATED_REQUIRED = (
    "mark.svg",
    "mark-mono.svg",
    "favicon.svg",
    "lockup.svg",
    "lockup-mono.svg",
    "usage.html",
    "README.md",
)
INTEGRATED_DARK_VARIANTS = ("mark-dark.svg", "lockup-dark.svg")
PROFILES = {
    "separate-symbol": (BASE_REQUIRED, DARK_VARIANTS),
    "integrated-initial": (INTEGRATED_REQUIRED, INTEGRATED_DARK_VARIANTS),
}
MASKABLE_SAFE_RADIUS = 0.4
MASKABLE_SIZES = (192, 512)
BANNER_WIDTH = 1600
BANNER_MIN_HEIGHT = 600
BANNER_MAX_HEIGHT = 660
OG_SIZE = (1200, 630)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
ALLOWED_MONO_HEX = {"#fff", "#ffffff", "#000", "#000000"}
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
VIEWBOX_NUMBER_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1].lower()


def is_grayscale_hex(h: str) -> bool:
    s = h.lower().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) == 8:
        s = s[:6]
    if len(s) != 6:
        return False
    return s[0:2] == s[2:4] == s[4:6]


def parse_viewbox_strict(value: str) -> list[float] | None:
    parts = re.split(r"\s*,\s*|\s+", value.strip())
    if len(parts) != 4 or not all(VIEWBOX_NUMBER_RE.fullmatch(p) for p in parts):
        return None
    numbers = [float(p) for p in parts]
    if not all(math.isfinite(v) for v in numbers):
        return None
    return numbers


def check_svg_tree(svg_path: Path, is_mono: bool, must_be_square: bool, allow_origin: bool = False) -> list[str]:
    errors: list[str] = []
    try:
        raw = svg_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [f"{svg_path.name}: cannot read SVG"]
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        return [f"{svg_path.name}: XML parse error: {exc}"]

    vb_raw = root.attrib.get("viewBox", "")
    if allow_origin:
        vb = parse_viewbox_strict(vb_raw)
        if vb is None:
            errors.append(f"{svg_path.name}: viewBox must be exactly four finite numbers (got '{vb_raw}')")
        elif vb[2] <= 0 or vb[3] <= 0:
            errors.append(f"{svg_path.name}: viewBox width and height must be positive (got '{vb_raw}')")
    else:
        vb = [float(x) for x in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?)", vb_raw)]
        if len(vb) != 4:
            errors.append(f"{svg_path.name}: missing 4-number viewBox")
            vb = None
        elif abs(vb[0]) > 1e-3 or abs(vb[1]) > 1e-3:
            errors.append(f"{svg_path.name}: viewBox origin must be 0 0 (got '{vb_raw}')")
    if vb and must_be_square and abs(vb[2] - vb[3]) > 1e-2:
        errors.append(f"{svg_path.name}: expected square viewBox (got {vb[2]:g}x{vb[3]:g})")

    def walk(el: ET.Element, in_mask_or_grad: bool) -> None:
        tag = local_tag(el.tag)
        if tag in ("text", "image", "script"):
            errors.append(f"{svg_path.name}: forbidden <{tag}> element inside SVG")
        if tag == "mask" and in_mask_or_grad:
            errors.append(f"{svg_path.name}: nested <mask> inside <mask>/gradient is not allowed")

        next_mask_or_grad = in_mask_or_grad or tag in ("mask", "lineargradient", "radialgradient")
        for attr_name in ("fill", "stroke", "stop-color", "style"):
            val = el.attrib.get(attr_name, "")
            for hm in HEX_RE.finditer(val):
                h = hm.group(0).lower()
                if is_mono:
                    if next_mask_or_grad:
                        if not is_grayscale_hex(h):
                            errors.append(f"{svg_path.name}: chromatic color '{h}' inside <mask>/gradient in mono asset")
                    elif h not in ALLOWED_MONO_HEX:
                        errors.append(f"{svg_path.name}: non-monochrome color '{h}' in mono asset (use currentColor or <mask>)")

        for child in list(el):
            walk(child, next_mask_or_grad)

    walk(root, False)

    if is_mono and "currentColor" not in raw:
        errors.append(f"{svg_path.name}: monochrome/wordmark SVG must use currentColor")

    return errors


def check_react_component(tsx_path: Path) -> list[str]:
    errors: list[str] = []
    if not tsx_path.is_file():
        return [f"React component not found: {tsx_path}"]
    code = tsx_path.read_text(encoding="utf-8", errors="replace")
    needs_scoped_ids = bool(re.search(r"<(?:clipPath|mask|linearGradient|radialGradient)\b", code))
    if needs_scoped_ids:
        if "useId" not in code:
            errors.append(f"{tsx_path.name}: defines SVG <clipPath>/<mask>/<gradient> without React useId() (risks hidden-DOM collisions)")
        elif not re.search(r"url\(#\$\{", code):
            errors.append(f"{tsx_path.name}: defines SVG IDs but url(#...) references do not interpolate useId()")
    if "aria-hidden" not in code:
        errors.append(f"{tsx_path.name}: missing aria-hidden handling for decorative vs named instances")
    return errors


def parse_hex_color(value: str) -> tuple[int, int, int]:
    s = value.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        raise ValueError(f"expected #RGB or #RRGGBB, got '{value}'")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def parse_png_ihdr(chunk: bytes) -> tuple[int, int, int, int, int, int, int]:
    if len(chunk) != 13:
        raise ValueError("malformed IHDR chunk")
    header = struct.unpack(">IIBBBBB", chunk)
    w, h, depth, color_type, compression, filter_method, interlace = header
    if not (0 < w < 2**31 and 0 < h < 2**31):
        raise ValueError(f"invalid IHDR size {w}x{h}")
    if depth not in PNG_DEPTHS.get(color_type, ()):
        raise ValueError(f"invalid IHDR bit depth {depth} for color type {color_type}")
    if compression != 0 or filter_method != 0 or interlace not in (0, 1):
        raise ValueError(
            f"invalid IHDR methods (compression {compression}, filter {filter_method}, interlace {interlace})"
        )
    return header


PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
ADAM7_PASSES = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


def _png_pass_geometry(width: int, height: int, depth: int, color_type: int, interlace: int) -> list[tuple[int, int]]:
    channels = PNG_CHANNELS[color_type]
    if interlace == 0:
        return [(height, (width * channels * depth + 7) // 8)]
    passes: list[tuple[int, int]] = []
    for x0, y0, dx, dy in ADAM7_PASSES:
        pw = (width - x0 + dx - 1) // dx if width > x0 else 0
        ph = (height - y0 + dy - 1) // dy if height > y0 else 0
        if pw > 0 and ph > 0:
            passes.append((ph, (pw * channels * depth + 7) // 8))
    return passes


def _validate_png_scanlines(raw: bytes, width: int, height: int, depth: int, color_type: int, interlace: int) -> None:
    passes = _png_pass_geometry(width, height, depth, color_type, interlace)
    expected = sum(ph * (stride + 1) for ph, stride in passes)
    if len(raw) < expected:
        raise ValueError("truncated image data")
    offset = 0
    for ph, stride in passes:
        step = stride + 1
        for _ in range(ph):
            filt = raw[offset]
            if filt > 4:
                raise ValueError(f"invalid PNG filter type {filt}")
            offset += step


def _read_png_chunks(png_path: Path) -> tuple[tuple[int, int, int, int, int, int, int], bytes | None, bytes, bool]:
    data = png_path.read_bytes()
    if data[:8] != PNG_SIGNATURE:
        raise ValueError("not a PNG file")
    pos = 8
    header = None
    trns = None
    plte_len: int | None = None
    idat = bytearray()
    saw_idat = False
    in_idat = False
    idat_done = False
    ended = False
    while pos < len(data):
        if pos + 12 > len(data):
            raise ValueError("truncated PNG chunk")
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        ctype = data[pos + 4 : pos + 8]
        if pos + 12 + length > len(data):
            raise ValueError(f"truncated PNG chunk {ctype!r}")
        chunk = data[pos + 8 : pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length : pos + 12 + length])
        if zlib.crc32(ctype + chunk) & 0xFFFFFFFF != crc:
            raise ValueError(f"bad CRC in PNG chunk {ctype!r}")
        pos += 12 + length
        if header is None and ctype != b"IHDR":
            raise ValueError("IHDR must be the first PNG chunk")
        if ctype != b"IDAT" and in_idat:
            idat_done = True
            in_idat = False
        if ctype == b"IHDR":
            if header is not None:
                raise ValueError("malformed IHDR chunk")
            header = parse_png_ihdr(chunk)
        elif ctype == b"PLTE":
            if saw_idat:
                raise ValueError("PLTE chunk must precede IDAT")
            if plte_len is not None:
                raise ValueError("duplicate PLTE chunk")
            if length == 0 or length % 3 != 0 or length > 768:
                raise ValueError("malformed PLTE chunk")
            plte_len = length
        elif ctype == b"tRNS":
            trns = chunk
        elif ctype == b"IDAT":
            if idat_done:
                raise ValueError("non-consecutive IDAT chunk")
            saw_idat = True
            in_idat = True
            idat += chunk
        elif ctype == b"IEND":
            if length != 0:
                raise ValueError("malformed IEND chunk")
            ended = True
            break
    if header is None:
        raise ValueError("missing IHDR chunk")
    if not ended:
        raise ValueError("truncated PNG: missing IEND chunk")
    _, _, depth, color_type, _, _, _ = header
    if color_type == 3:
        if plte_len is None:
            raise ValueError("missing PLTE chunk for indexed PNG")
        if plte_len > 3 * (1 << depth):
            raise ValueError("malformed PLTE chunk: exceeds bit depth entry limit")
    elif color_type in (0, 4) and plte_len is not None:
        raise ValueError(f"forbidden PLTE chunk for color type {color_type}")
    return header, trns, bytes(idat), saw_idat


def read_png_dimensions(png_path: Path) -> tuple[int, int]:
    header, _, idat, saw_idat = _read_png_chunks(png_path)
    width, height, depth, color_type, _, _, interlace = header
    if not saw_idat:
        raise ValueError("missing IDAT chunk")
    try:
        raw = zlib.decompress(idat)
    except zlib.error as exc:
        raise ValueError(f"corrupt image data: {exc}") from exc
    _validate_png_scanlines(raw, width, height, depth, color_type, interlace)
    return width, height


def read_png_rgba(png_path: Path) -> tuple[int, int, list[bytes]]:
    header, trns, idat, _ = _read_png_chunks(png_path)
    width, height, depth, color_type, _, _, interlace = header
    channels = {2: 3, 6: 4}.get(color_type)
    if depth != 8 or channels is None or interlace != 0:
        raise ValueError(
            f"unsupported PNG format (bit depth {depth}, color type {color_type}, interlace {interlace}); "
            "export 8-bit non-interlaced RGB or RGBA"
        )
    key = None
    if trns is not None:
        if color_type != 2 or len(trns) != 6:
            raise ValueError(f"malformed tRNS chunk for color type {color_type}")
        samples = struct.unpack(">HHH", trns)
        key = bytes(samples) if max(samples) <= 255 else None
    try:
        raw = zlib.decompress(idat)
    except zlib.error as exc:
        raise ValueError(f"corrupt image data: {exc}") from exc
    stride = width * channels
    if len(raw) < height * (stride + 1):
        raise ValueError("truncated image data")
    rows: list[bytes] = []
    prev = bytearray(stride)
    offset = 0
    for _ in range(height):
        filt = raw[offset]
        offset += 1
        line = bytearray(raw[offset : offset + stride])
        offset += stride
        for i in range(stride):
            left = line[i - channels] if i >= channels else 0
            up = prev[i]
            corner = prev[i - channels] if i >= channels else 0
            if filt == 1:
                line[i] = (line[i] + left) & 255
            elif filt == 2:
                line[i] = (line[i] + up) & 255
            elif filt == 3:
                line[i] = (line[i] + (left + up) // 2) & 255
            elif filt == 4:
                p = left + up - corner
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - corner)
                line[i] = (line[i] + (left if pa <= pb and pa <= pc else up if pb <= pc else corner)) & 255
            elif filt != 0:
                raise ValueError(f"invalid PNG filter type {filt}")
        if channels == 3:
            rgba = bytearray()
            for i in range(0, stride, 3):
                px = bytes(line[i : i + 3])
                rgba += px + (b"\x00" if px == key else b"\xff")
            rows.append(bytes(rgba))
        else:
            rows.append(bytes(line))
        prev = line
    return width, height, rows


def check_maskable_png(png_path: Path, background: tuple[int, int, int], tolerance: int) -> list[str]:
    name = png_path.name
    if not png_path.is_file():
        return [f"maskable {name}: file not found"]
    try:
        width, height, rows = read_png_rgba(png_path)
    except ValueError as exc:
        return [f"maskable {name}: {exc}"]
    if width != height or width not in MASKABLE_SIZES:
        return [f"maskable {name}: expected a square 192 or 512 px export (got {width}x{height})"]
    transparent = 0
    outside = 0
    radius = MASKABLE_SAFE_RADIUS * width
    center = width / 2
    for y, row in enumerate(rows):
        for x in range(width):
            r, g, b, a = row[x * 4 : x * 4 + 4]
            if a < 255:
                transparent += 1
            if math.hypot(x + 0.5 - center, y + 0.5 - center) > radius:
                if max(abs(r - background[0]), abs(g - background[1]), abs(b - background[2])) > tolerance:
                    outside += 1
    errors: list[str] = []
    if transparent:
        errors.append(f"maskable {name}: {transparent} transparent pixels; maskable icons must be opaque full bleed")
    if outside:
        errors.append(
            f"maskable {name}: {outside} pixels outside the centered 40% radius safe zone differ from the declared background"
        )
    return errors


def check_banners_and_og(png_dir: Path, strict_png: bool) -> tuple[list[str], list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    notes: list[str] = []

    banner_light = png_dir / "banner-light.png"
    banner_dark = png_dir / "banner-dark.png"
    has_light = banner_light.is_file()
    has_dark = banner_dark.is_file()
    if has_light != has_dark:
        present = banner_light.name if has_light else banner_dark.name
        missing = banner_dark.name if has_light else banner_light.name
        errors.append(f"Incomplete README hero banner pair: found png/{present} without png/{missing}")
    elif has_light and has_dark:
        dims: dict[str, tuple[int, int]] = {}
        for p in (banner_light, banner_dark):
            try:
                dims[p.name] = read_png_dimensions(p)
            except ValueError as exc:
                errors.append(f"png/{p.name}: {exc}")
        if len(dims) == 2:
            lw, lh = dims[banner_light.name]
            dw, dh = dims[banner_dark.name]
            if (lw, lh) != (dw, dh):
                errors.append(
                    f"README hero banner dimension mismatch: png/banner-light.png is {lw}x{lh} "
                    f"but png/banner-dark.png is {dw}x{dh} (must match to prevent light/dark layout shift)"
                )
            else:
                notes.append(f"Checked README hero banners ({lw}x{lh})")
                if lw != BANNER_WIDTH or not (BANNER_MIN_HEIGHT <= lh <= BANNER_MAX_HEIGHT):
                    msg = (
                        f"README hero banner size {lw}x{lh} outside standard panoramic range "
                        f"{BANNER_WIDTH}x{BANNER_MIN_HEIGHT}..{BANNER_WIDTH}x{BANNER_MAX_HEIGHT}"
                    )
                    if strict_png:
                        errors.append(msg)
                    else:
                        warnings.append(msg)

    og_path = png_dir / "og.png"
    if og_path.is_file():
        try:
            ow, oh = read_png_dimensions(og_path)
        except ValueError as exc:
            errors.append(f"png/og.png: {exc}")
        else:
            notes.append(f"Checked social card png/og.png ({ow}x{oh})")
            if (ow, oh) != OG_SIZE:
                msg = f"Social card png/og.png is {ow}x{oh} (expected {OG_SIZE[0]}x{OG_SIZE[1]})"
                if strict_png:
                    errors.append(msg)
                else:
                    warnings.append(msg)

    return errors, warnings, notes


DESIGN_HEADINGS = (
    "Visual posture", "Color and surfaces", "Typography", "Layout and elevation",
    "Brand assets", "Do and don't", "Sources and scope",
)
DESIGN_MAX_BYTES = 65536
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.*?)(?<!`)\1(?!`)")
ASSET_SUFFIX = re.compile(r"\.(?:svg|png|jpe?g|webp|ico|html|md|css|tsx?|json|webmanifest)$", re.I)


def design_prose(lines: list[str]):
    fence = ""
    for number, line in enumerate(lines, 1):
        if fence:
            if re.fullmatch(rf"\s*{fence[0]}{{{len(fence)},}}\s*", line):
                fence = ""
        elif match := re.match(r"\s*(`{3,}(?!.*`)|~{3,})", line):
            fence = match[1]
        else:
            yield number, line


def design_links(prose: str):
    for definition in re.finditer(r"^ {0,3}\[[^\]\n]+\]:\s*(?:<([^>\n]+)>|(\S+))", prose, re.M):
        yield definition[1] or definition[2]
    end = 0
    for link in re.finditer(r"\]\(\s*", prose):
        if link.start() < end:
            continue
        start = link.end()
        if prose.startswith("<", start):
            end = prose.find(">", start)
            if end < 0:
                yield ""
                return
            yield prose[start + 1:end]
            continue
        depth = 0
        end = start
        while end < len(prose):
            char = prose[end]
            if char.isspace() or (char == ")" and not depth):
                break
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            elif char == "\\":
                end += 1
            end += 1
        yield re.sub(r"\\([() ])", r"\1", prose[start:end])


def design_file_exists(root: Path, dest: str) -> bool:
    try:
        path = unquote(re.split(r"[?#]", dest, maxsplit=1)[0], errors="strict")
        if (not path.strip() or path.startswith("/") or path.endswith(("/", "/."))
                or "\\" in path or ".." in Path(path).parts or re.match(r"^[\w+.-]+:", path)):
            return False
        target = (root / path).resolve(strict=True)
        return target.is_relative_to(root) and target.is_file()
    except (OSError, ValueError, RuntimeError):
        return False


def is_design_asset(root: Path, token: str) -> bool:
    if "<" in token or ">" in token or re.match(r"(?:https?://|mailto:|#|@|--)", token, re.I):
        return False
    path = re.split(r"[?#]", token, maxsplit=1)[0]
    if re.match(r"(?:/|\./|\.\./|~/|file:|\\|[a-z]:[/\\])", path, re.I) or ".." in re.split(r"[/\\]", path):
        return True
    if ASSET_SUFFIX.search(path):
        return True
    if re.fullmatch(r"(?:application|audio|font|image|model|text|video)/[\w.+-]+", token, re.I):
        return False
    directory, slash, rest = path.partition("/")
    if not slash or not rest:
        return False
    try:
        return directory == "png" or (root / directory).is_dir()
    except (OSError, ValueError):
        return False


def check_design(brand_dir: Path) -> tuple[list[str], list[str], list[str]]:
    guide = brand_dir / "DESIGN.md"
    try:
        if not stat.S_ISREG(guide.stat().st_mode):
            return [], [], []
        with guide.open("rb") as stream:
            data = stream.read(DESIGN_MAX_BYTES + 1)
    except (OSError, RuntimeError):
        return [], [], []

    lines = data[:DESIGN_MAX_BYTES].decode("utf-8-sig", errors="surrogateescape").splitlines()
    prose = list(design_prose(lines))
    text = "\n".join(CODE_SPAN.sub("`", line) for _, line in prose)
    markers = re.findall(r"<!--\s*brand-craft-design(?![\w-])", text)
    if not markers:
        return [], [], []
    try:
        root = brand_dir.resolve(strict=True)
        if not guide.resolve(strict=True).is_relative_to(root):
            return ["DESIGN.md: expected a file inside the brand directory"], [], []
    except (OSError, RuntimeError):
        return ["DESIGN.md: cannot resolve file"], [], []
    if len(data) > DESIGN_MAX_BYTES:
        return [f"DESIGN.md: exceeds {DESIGN_MAX_BYTES} bytes"], [], []
    if any(re.search(r"[\udc80-\udcff]", line) for line in lines):
        return ["DESIGN.md: invalid UTF-8"], [], []
    if len(markers) != 1:
        return ["DESIGN.md: duplicate brand-craft-design marker"], [], []
    marker = re.search(r"^[ \t]*<!-- brand-craft-design: ([0-9]+) -->[ \t]*$", text, re.M)
    if not marker:
        return ["DESIGN.md: malformed marker, expected <!-- brand-craft-design: 1 -->"], [], []
    if marker[1] != "1":
        return [f"DESIGN.md: unsupported version {marker[1]}, expected 1"], [], []

    errors = []
    warnings = []
    if len(lines) > 120:
        warnings.append(f"DESIGN.md: {len(lines)} lines exceeds the 120-line target")
    for dest in design_links(text):
        if re.match(r"^(?:https?://|mailto:|#)", dest, re.I):
            continue
        if not design_file_exists(root, dest):
            errors.append(f"DESIGN.md: missing or invalid kit file {dest!r}")

    headings = []
    section = ""
    for number, line in prose:
        if heading := re.match(r"^ {0,3}(#{1,2})\s+(.+)", line):
            section = re.sub(r"\s+#+$", "", heading[2].strip()) if heading[1] == "##" else ""
            headings.append(section)
        if section == "Brand assets":
            for span in CODE_SPAN.finditer(line):
                token = span[2].strip()
                if is_design_asset(root, token) and not design_file_exists(root, token):
                    errors.append(f"DESIGN.md:{number}: missing or invalid kit file {token!r}")
    for name in DESIGN_HEADINGS:
        if name not in headings:
            errors.append(f"DESIGN.md: missing ## {name}")
        elif headings.count(name) > 1:
            errors.append(f"DESIGN.md: duplicate ## {name}")
    return errors, warnings, ["Checked DESIGN.md (v1)"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate a Momoi Labs docs/brand kit.")
    parser.add_argument("brand_dir", help="Path to docs/brand directory")
    parser.add_argument("--react-component", default="", help="Optional path to React <BrandMark /> .tsx component")
    parser.add_argument(
        "--strict-png",
        action="store_true",
        help="Require matching png/*.png files for every SVG and enforce standard banner/OG sizes when present",
    )
    parser.add_argument(
        "--profile",
        choices=sorted(PROFILES),
        default="separate-symbol",
        help="Required file set: separate-symbol (default) or integrated-initial",
    )
    parser.add_argument(
        "--allow-viewbox-origin",
        action="store_true",
        help="Accept finite nonzero viewBox origins (width and height must stay positive)",
    )
    parser.add_argument("--maskable", nargs="+", default=[], metavar="PNG", help="Maskable 192/512 px PNG exports to check")
    parser.add_argument("--maskable-background", default="", help="Declared solid background color for --maskable, e.g. #0B3D3B")
    parser.add_argument(
        "--maskable-tolerance",
        type=int,
        default=8,
        help="Max per-channel difference from the background outside the safe zone (default 8)",
    )
    args = parser.parse_args()

    if args.maskable and not args.maskable_background:
        parser.error("--maskable requires --maskable-background")
    background = (0, 0, 0)
    if args.maskable:
        try:
            background = parse_hex_color(args.maskable_background)
        except ValueError as exc:
            parser.error(f"--maskable-background: {exc}")
    required, dark_variants = PROFILES[args.profile]

    bdir = Path(args.brand_dir)
    if not bdir.is_dir():
        sys.exit(f"FAIL: Not a directory: {bdir}")

    errors, warnings, design_notes = check_design(bdir)

    for fname in required:
        if not (bdir / fname).is_file():
            errors.append(f"Missing required brand file: {fname}")

    mark_svg = bdir / "mark.svg"
    adaptive_single_files = False
    if mark_svg.is_file():
        mraw = mark_svg.read_text(encoding="utf-8", errors="replace")
        adaptive_single_files = "light-dark(" in mraw or "prefers-color-scheme" in mraw

    if not adaptive_single_files:
        for df in dark_variants:
            if not (bdir / df).is_file():
                errors.append(f"Missing dark variant (and mark.svg is not theme-adaptive): {df}")

    svgs = sorted(bdir.glob("*.svg"))
    for s in svgs:
        is_mono = s.stem.endswith("-mono") or s.stem == "wordmark"
        must_be_square = s.stem == "favicon" or s.stem.startswith("mark")
        errors.extend(check_svg_tree(s, is_mono=is_mono, must_be_square=must_be_square, allow_origin=args.allow_viewbox_origin))

    png_notes: list[str] = []
    png_dir = bdir / "png"
    if png_dir.is_dir():
        for s in svgs:
            png = png_dir / f"{s.stem}.png"
            if not png.is_file():
                msg = f"Missing raster export: png/{png.name}"
                if args.strict_png:
                    errors.append(msg)
                else:
                    warnings.append(msg)
        bo_errors, bo_warnings, png_notes = check_banners_and_og(png_dir, args.strict_png)
        errors.extend(bo_errors)
        warnings.extend(bo_warnings)
    elif args.strict_png:
        errors.append("Missing required png/ directory (--strict-png)")

    if args.react_component:
        errors.extend(check_react_component(Path(args.react_component)))

    for png in args.maskable:
        errors.extend(check_maskable_png(Path(png), background, args.maskable_tolerance))

    suffix = "" if args.profile == "separate-symbol" else f" (profile: {args.profile})"
    print(f"Checked {len(svgs)} SVGs in {bdir}{suffix}")
    for note in png_notes + design_notes:
        print(note)
    if args.maskable:
        print(f"Checked {len(args.maskable)} maskable PNGs against {args.maskable_background}")
    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"FAIL: {e}")

    if errors:
        sys.exit(1)
    print("PASS: Brand kit passed all structural, monochrome, SVG hygiene, and React checks.")


if __name__ == "__main__":
    main()
