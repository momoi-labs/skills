#!/usr/bin/env python3
"""Validate a Momoi Labs `docs/brand/` kit and optional React `<BrandMark />` component.

Uses 100% Python 3 standard library (safe with `python3 -I`).
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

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
ALLOWED_MONO_HEX = {"#fff", "#ffffff", "#000", "#000000"}
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")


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


def check_svg_tree(svg_path: Path, is_mono: bool, must_be_square: bool) -> list[str]:
    errors: list[str] = []
    raw = svg_path.read_text(encoding="utf-8", errors="replace")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        return [f"{svg_path.name}: XML parse error: {exc}"]

    vb_raw = root.attrib.get("viewBox", "")
    vb = [float(x) for x in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?)", vb_raw)]
    if len(vb) != 4:
        errors.append(f"{svg_path.name}: missing 4-number viewBox")
    else:
        if abs(vb[0]) > 1e-3 or abs(vb[1]) > 1e-3:
            errors.append(f"{svg_path.name}: viewBox origin must be 0 0 (got '{vb_raw}')")
        if must_be_square and abs(vb[2] - vb[3]) > 1e-2:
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate a Momoi Labs docs/brand kit.")
    parser.add_argument("brand_dir", help="Path to docs/brand directory")
    parser.add_argument("--react-component", default="", help="Optional path to React <BrandMark /> .tsx component")
    parser.add_argument("--strict-png", action="store_true", help="Require matching png/*.png files for every SVG")
    args = parser.parse_args()

    bdir = Path(args.brand_dir)
    if not bdir.is_dir():
        sys.exit(f"FAIL: Not a directory: {bdir}")

    errors: list[str] = []
    warnings: list[str] = []

    for fname in BASE_REQUIRED:
        if not (bdir / fname).is_file():
            errors.append(f"Missing required brand file: {fname}")

    mark_svg = bdir / "mark.svg"
    adaptive_single_files = False
    if mark_svg.is_file():
        mraw = mark_svg.read_text(encoding="utf-8", errors="replace")
        adaptive_single_files = "light-dark(" in mraw or "prefers-color-scheme" in mraw

    if not adaptive_single_files:
        for df in DARK_VARIANTS:
            if not (bdir / df).is_file():
                errors.append(f"Missing dark variant (and mark.svg is not theme-adaptive): {df}")

    svgs = sorted(bdir.glob("*.svg"))
    for s in svgs:
        is_mono = s.stem.endswith("-mono") or s.stem == "wordmark"
        must_be_square = s.stem == "favicon" or s.stem.startswith("mark")
        errors.extend(check_svg_tree(s, is_mono=is_mono, must_be_square=must_be_square))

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
    elif args.strict_png:
        errors.append("Missing required png/ directory (--strict-png)")

    if args.react_component:
        errors.extend(check_react_component(Path(args.react_component)))

    print(f"Checked {len(svgs)} SVGs in {bdir}")
    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"FAIL: {e}")

    if errors:
        sys.exit(1)
    print("PASS: Brand kit passed all structural, monochrome, SVG hygiene, and React checks.")


if __name__ == "__main__":
    main()
