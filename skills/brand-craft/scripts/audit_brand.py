#!/usr/bin/env python3
"""Deterministic SVG vector forensics, Kiso token drift checks, PNG header inspection, and WCAG 2.1 contrast audit.

Uses 100% Python 3 standard library (safe with `python3 -I`).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SKIP_CONTAINER_TAGS = {"defs", "mask", "clippath", "pattern", "lineargradient", "radialgradient", "metadata", "title", "desc"}
DRAW_TAGS = {"path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
TRANSFORM_RE = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")
CMD_OR_NUM_RE = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")


def local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1].lower()


def normalize_hex(val: str) -> str | None:
    s = val.strip().lstrip("#")
    if len(s) == 3 and re.fullmatch(r"[0-9a-fA-F]{3}", s):
        s = "".join(c * 2 for c in s)
    if len(s) == 8 and re.fullmatch(r"[0-9a-fA-F]{8}", s):
        s = s[:6]
    if len(s) == 6 and re.fullmatch(r"[0-9a-fA-F]{6}", s):
        return "#" + s.lower()
    return None


def rel_luminance(hex_color: str) -> float:
    norm = normalize_hex(hex_color)
    if not norm:
        raise ValueError(f"Invalid hex color: {hex_color}")
    h = norm.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def contrast_ratio(hex_a: str, hex_b: str) -> float:
    la, lb = rel_luminance(hex_a), rel_luminance(hex_b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


# ---------------------------------------------------------------------------
# 2D affine matrices [a, b, c, d, e, f] -> x' = a*x + c*y + e, y' = b*x + d*y + f
# ---------------------------------------------------------------------------
def mat_mul(m1: tuple[float, ...], m2: tuple[float, ...]) -> tuple[float, ...]:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def apply_mat(m: tuple[float, ...], x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def parse_transform(attr: str) -> tuple[tuple[float, ...], list[str]]:
    mat = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    notes: list[str] = []
    for name, raw_args in TRANSFORM_RE.findall(attr or ""):
        vals = [float(x) for x in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?", raw_args)]
        fn = name.lower()
        step: tuple[float, ...] | None = None
        if fn == "translate" and vals:
            tx = vals[0]
            ty = vals[1] if len(vals) > 1 else 0.0
            step = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif fn == "scale" and vals:
            sx = vals[0]
            sy = vals[1] if len(vals) > 1 else sx
            if sy < 0:
                notes.append(f"negative-Y scale({sx:g}, {sy:g}) [potrace dump signature]")
            if abs(abs(sx) - abs(sy)) > 1e-4:
                notes.append(f"non-uniform scale({sx:g}, {sy:g}) [distorts X/Y ratio by {abs(abs(sx)-abs(sy)):.4f}]")
            step = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif fn == "rotate" and vals:
            rad = math.radians(vals[0])
            cos_a, sin_a = math.cos(rad), math.sin(rad)
            rot = (cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
            if len(vals) >= 3:
                cx, cy = vals[1], vals[2]
                step = mat_mul((1.0, 0.0, 0.0, 1.0, cx, cy), mat_mul(rot, (1.0, 0.0, 0.0, 1.0, -cx, -cy)))
            else:
                step = rot
        elif fn == "matrix" and len(vals) == 6:
            step = tuple(vals)
        if step is not None:
            mat = mat_mul(mat, step)
    return mat, notes


def tokenize_path_d(d: str) -> list[str]:
    tokens: list[str] = []
    # Split cleanly; handle SVG arc flags concatenated with digits only if standard fails
    for tok in CMD_OR_NUM_RE.findall(d or ""):
        tokens.append(tok)
    return tokens


@dataclass
class PathStats:
    commands: int = 0
    subpaths: int = 0
    lines: int = 0
    curves: int = 0
    arcs: int = 0
    points: list[tuple[float, float]] = field(default_factory=list)
    chords: list[float] = field(default_factory=list)


def analyze_path_d(d: str, ctm: tuple[float, ...]) -> PathStats:
    stats = PathStats()
    tokens = tokenize_path_d(d)
    i = 0
    cmd = ""
    cx = cy = 0.0
    sx = sy = 0.0
    prev_tx, prev_ty = None, None

    def next_float() -> float:
        nonlocal i
        v = float(tokens[i])
        i += 1
        return v

    def has_num() -> bool:
        return i < len(tokens) and not tokens[i].isalpha()

    def record_point(px: float, py: float, is_draw: bool) -> None:
        nonlocal prev_tx, prev_ty
        tx, ty = apply_mat(ctm, px, py)
        stats.points.append((tx, ty))
        if is_draw and prev_tx is not None and prev_ty is not None:
            dist = math.hypot(tx - prev_tx, ty - prev_ty)
            stats.chords.append(dist)
        prev_tx, prev_ty = tx, ty

    try:
        while i < len(tokens):
            if tokens[i].isalpha():
                cmd = tokens[i]
                i += 1
                stats.commands += 1
                if cmd in ("Z", "z"):
                    cx, cy = sx, sy
                    record_point(cx, cy, True)
                    continue
            else:
                if cmd == "M":
                    cmd = "L"
                elif cmd == "m":
                    cmd = "l"
                elif cmd:
                    stats.commands += 1
                else:
                    i += 1
                    continue

            if cmd in ("M", "m"):
                x, y = next_float(), next_float()
                if cmd == "m":
                    cx, cy = cx + x, cy + y
                else:
                    cx, cy = x, y
                sx, sy = cx, cy
                stats.subpaths += 1
                record_point(cx, cy, False)
                while has_num():
                    stats.commands += 1
                    nx, ny = next_float(), next_float()
                    if cmd == "m":
                        cx, cy = cx + nx, cy + ny
                    else:
                        cx, cy = nx, ny
                    stats.lines += 1
                    record_point(cx, cy, True)
            elif cmd in ("L", "l", "T", "t"):
                while has_num():
                    x, y = next_float(), next_float()
                    cx, cy = (cx + x, cy + y) if cmd.islower() else (x, y)
                    if cmd in ("L", "l"):
                        stats.lines += 1
                    else:
                        stats.curves += 1
                    record_point(cx, cy, True)
            elif cmd in ("H", "h"):
                while has_num():
                    x = next_float()
                    cx = cx + x if cmd == "h" else x
                    stats.lines += 1
                    record_point(cx, cy, True)
            elif cmd in ("V", "v"):
                while has_num():
                    y = next_float()
                    cy = cy + y if cmd == "v" else y
                    stats.lines += 1
                    record_point(cx, cy, True)
            elif cmd in ("C", "c"):
                while has_num():
                    x1, y1 = next_float(), next_float()
                    x2, y2 = next_float(), next_float()
                    x, y = next_float(), next_float()
                    if cmd == "c":
                        p0 = (cx, cy)
                        p1 = (cx + x1, cy + y1)
                        p2 = (cx + x2, cy + y2)
                        p3 = (cx + x, cy + y)
                    else:
                        p0 = (cx, cy)
                        p1 = (x1, y1)
                        p2 = (x2, y2)
                        p3 = (x, y)
                    # Sample cubic Bezier at t=0.25, 0.5, 0.75 for tighter bounds
                    for t in (0.25, 0.5, 0.75):
                        mt = 1.0 - t
                        bx = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
                        by = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
                        tx, ty = apply_mat(ctm, bx, by)
                        stats.points.append((tx, ty))
                    cx, cy = p3
                    stats.curves += 1
                    record_point(cx, cy, True)
            elif cmd in ("S", "s", "Q", "q"):
                while has_num():
                    x1, y1 = next_float(), next_float()
                    x, y = next_float(), next_float()
                    if cmd.islower():
                        p1 = (cx + x1, cy + y1)
                        p2 = (cx + x, cy + y)
                    else:
                        p1 = (x1, y1)
                        p2 = (x, y)
                    midx = 0.25 * cx + 0.5 * p1[0] + 0.25 * p2[0]
                    midy = 0.25 * cy + 0.5 * p1[1] + 0.25 * p2[1]
                    stats.points.append(apply_mat(ctm, midx, midy))
                    cx, cy = p2
                    stats.curves += 1
                    record_point(cx, cy, True)
            elif cmd in ("A", "a"):
                while has_num():
                    _rx, _ry, _rot, _la, _sw = next_float(), next_float(), next_float(), next_float(), next_float()
                    x, y = next_float(), next_float()
                    cx, cy = (cx + x, cy + y) if cmd == "a" else (x, y)
                    stats.arcs += 1
                    record_point(cx, cy, True)
            else:
                i += 1
    except (IndexError, ValueError):
        pass

    return stats


def eff_attr(el: ET.Element, inherited: dict[str, str], key: str, default: str = "") -> str:
    val = el.attrib.get(key)
    if val is not None:
        return val
    style = el.attrib.get("style", "")
    m = re.search(rf"(?:^|;)\s*{re.escape(key)}\s*:\s*([^;]+)", style)
    if m:
        return m.group(1).strip()
    return inherited.get(key, default)


def parse_float(val: str, default: float = 0.0) -> float:
    m = re.match(r"^\s*([-+]?(?:\d*\.\d+|\d+\.?))", val or "")
    return float(m.group(1)) if m else default


def inspect_svg(path: Path, allow_organic_paths: bool = False) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    findings: list[dict[str, str]] = []

    def add(sev: str, code: str, msg: str) -> None:
        findings.append({"severity": sev, "code": code, "message": msg})

    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        add("blocker", "XML_PARSE", f"Invalid SVG XML: {exc}")
        return {"file": str(path), "findings": findings}

    vb_raw = root.attrib.get("viewBox", "")
    vb = [float(x) for x in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?)", vb_raw)]
    if len(vb) != 4:
        add("blocker", "MISSING_VIEWBOX", "Missing or invalid 4-number viewBox.")
        vb_x, vb_y, vb_w, vb_h = 0.0, 0.0, 0.0, 0.0
    else:
        vb_x, vb_y, vb_w, vb_h = vb
        if abs(vb_x) > 1e-3 or abs(vb_y) > 1e-3:
            add("major", "NONZERO_VIEWBOX_ORIGIN", f'viewBox="{vb_raw}" has non-zero origin (expected 0 0 W H).')

    static_ids: list[str] = []
    text_nodes = 0
    image_nodes = 0
    script_nodes = 0
    nested_masks = 0
    transform_notes: list[str] = []
    total_commands = 0
    total_lines = 0
    total_curves = 0
    jitter_count = 0
    jitter_threshold = 0.005 * max(vb_w, vb_h, 1.0)

    round_cap_transparent_strokes = 0
    seam_patch_paths = 0
    stroke_weights: set[float] = set()
    thin_rects: list[dict[str, float]] = []
    bg_containers: list[dict[str, Any]] = []
    fg_shapes: list[dict[str, Any]] = []
    all_points: list[tuple[float, float]] = []

    def walk(
        el: ET.Element,
        ctm: tuple[float, ...],
        inherited: dict[str, str],
        in_skip: bool,
        in_mask: bool,
    ) -> None:
        nonlocal text_nodes, image_nodes, script_nodes, nested_masks
        nonlocal total_commands, total_lines, total_curves, jitter_count
        nonlocal round_cap_transparent_strokes, seam_patch_paths

        tag = local_tag(el.tag)
        if "id" in el.attrib:
            static_ids.append(el.attrib["id"])

        if tag == "text":
            text_nodes += 1
        elif tag == "image":
            image_nodes += 1
        elif tag == "script":
            script_nodes += 1
        elif tag == "mask" and in_mask:
            nested_masks += 1

        next_skip = in_skip or (tag in SKIP_CONTAINER_TAGS)
        next_mask = in_mask or (tag == "mask")

        t_attr = el.attrib.get("transform", "")
        local_mat, t_notes = parse_transform(t_attr)
        for note in t_notes:
            if note not in transform_notes:
                transform_notes.append(note)
        next_ctm = mat_mul(ctm, local_mat)

        cur_inh = dict(inherited)
        for k in ("fill", "stroke", "stroke-width", "stroke-linecap", "stroke-opacity", "fill-opacity", "opacity"):
            if k in el.attrib:
                cur_inh[k] = el.attrib[k]
        style = el.attrib.get("style", "")
        for m in re.finditer(r"([a-z-]+)\s*:\s*([^;]+)", style):
            cur_inh[m.group(1).strip()] = m.group(2).strip()

        if not next_skip and tag in DRAW_TAGS:
            fill = eff_attr(el, cur_inh, "fill", "#000000")
            stroke = eff_attr(el, cur_inh, "stroke", "none")
            sw = parse_float(eff_attr(el, cur_inh, "stroke-width", "1" if stroke.lower() != "none" else "0"))
            if stroke.lower() == "none":
                sw = 0.0
            s_op = parse_float(eff_attr(el, cur_inh, "stroke-opacity", "1"), 1.0)
            g_op = parse_float(eff_attr(el, cur_inh, "opacity", "1"), 1.0)
            cap = eff_attr(el, cur_inh, "stroke-linecap", "butt").lower()

            if sw > 0:
                stroke_weights.add(round(sw, 3))
            if sw > 0 and cap == "round" and (s_op < 0.99 or g_op < 0.99):
                round_cap_transparent_strokes += 1
            if sw > 0 and fill.lower() != "none" and stroke.lower() != "none":
                nf = normalize_hex(fill) or fill.lower()
                ns = normalize_hex(stroke) or stroke.lower()
                if nf == ns:
                    seam_patch_paths += 1

            pts: list[tuple[float, float]] = []
            shape_kind = tag
            extra: dict[str, Any] = {}

            if tag == "rect":
                x = parse_float(el.attrib.get("x", "0"))
                y = parse_float(el.attrib.get("y", "0"))
                w = parse_float(el.attrib.get("width", "0"))
                h = parse_float(el.attrib.get("height", "0"))
                rx = parse_float(el.attrib.get("rx", "0"))
                corners = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
                pts = [apply_mat(next_ctm, px, py) for px, py in corners]
                # Check if this rect is a full-bleed plate / border ring (>= 90% of viewBox)
                scale_x = math.hypot(next_ctm[0], next_ctm[1])
                scale_y = math.hypot(next_ctm[2], next_ctm[3])
                tw, th = w * scale_x, h * scale_y
                is_bg = vb_w > 0 and vb_h > 0 and tw >= 0.90 * vb_w and th >= 0.90 * vb_h
                if is_bg:
                    bg_containers.append({"w": round(tw, 2), "h": round(th, 2), "rx": rx, "fill": fill, "stroke": stroke, "stroke_width": sw})
                    pts = []  # exclude outer plate from interior glyph bounds
                else:
                    min_dim = min(tw, th)
                    if vb_w > 0 and 0 < min_dim <= 0.22 * vb_w:
                        thin_rects.append({"w": round(tw, 2), "h": round(th, 2), "min_dim": round(min_dim, 2)})
                    extra = {"w": round(tw, 2), "h": round(th, 2)}
            elif tag == "circle":
                cx = parse_float(el.attrib.get("cx", "0"))
                cy = parse_float(el.attrib.get("cy", "0"))
                r = parse_float(el.attrib.get("r", "0"))
                pts = [apply_mat(next_ctm, cx + dx, cy + dy) for dx, dy in ((-r, 0), (r, 0), (0, -r), (0, r))]
            elif tag == "ellipse":
                cx = parse_float(el.attrib.get("cx", "0"))
                cy = parse_float(el.attrib.get("cy", "0"))
                rx = parse_float(el.attrib.get("rx", "0"))
                ry = parse_float(el.attrib.get("ry", "0"))
                pts = [apply_mat(next_ctm, cx + dx, cy + dy) for dx, dy in ((-rx, 0), (rx, 0), (0, -ry), (0, ry))]
            elif tag == "line":
                x1, y1 = parse_float(el.attrib.get("x1", "0")), parse_float(el.attrib.get("y1", "0"))
                x2, y2 = parse_float(el.attrib.get("x2", "0")), parse_float(el.attrib.get("y2", "0"))
                pts = [apply_mat(next_ctm, x1, y1), apply_mat(next_ctm, x2, y2)]
            elif tag in ("polygon", "polyline"):
                nums = [float(v) for v in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?)", el.attrib.get("points", ""))]
                for idx in range(0, len(nums) - 1, 2):
                    pts.append(apply_mat(next_ctm, nums[idx], nums[idx + 1]))
            elif tag == "path":
                st = analyze_path_d(el.attrib.get("d", ""), next_ctm)
                total_commands += st.commands
                total_lines += st.lines
                total_curves += st.curves
                jitter_count += sum(1 for ch in st.chords if 0 < ch < jitter_threshold)
                pts = st.points
                extra = {"commands": st.commands, "subpaths": st.subpaths}

            if pts:
                pad = (sw * 0.5) * math.sqrt(abs(next_ctm[0] * next_ctm[3] - next_ctm[1] * next_ctm[2]))
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                bx0, by0, bx1, by1 = min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad
                all_points.extend([(bx0, by0), (bx1, by1)])
                fg_shapes.append(
                    {
                        "tag": shape_kind,
                        "bbox": [round(bx0, 2), round(by0, 2), round(bx1, 2), round(by1, 2)],
                        "fill": fill,
                        "stroke": stroke,
                        "stroke_width": sw,
                        **extra,
                    }
                )

        for child in list(el):
            walk(child, next_ctm, cur_inh, next_skip, next_mask)

    walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), {}, False, False)

    for tn in transform_notes:
        add("major", "AUTOTRACE_TRANSFORM", tn)
    if jitter_count >= 15:
        if allow_organic_paths:
            add(
                "info",
                "AUTOTRACE_JITTER",
                f"{jitter_count} micro-segments (< {jitter_threshold:.2f} units) retained "
                "(--allow-organic-paths: intentional calligraphic kasure or organic vector-art texture).",
            )
        else:
            add(
                "major",
                "AUTOTRACE_JITTER",
                f"{jitter_count} micro-segments (< {jitter_threshold:.2f} units) suggest raw potrace/vtracer output "
                "(pass --allow-organic-paths when auditing intentional calligraphic kasure or organic vector-art layers).",
            )
    if round_cap_transparent_strokes >= 3:
        add("major", "OPACITY_CAP_OVERLAP", f"{round_cap_transparent_strokes} strokes use round linecap + partial opacity (bright dot artifacts at vertices).")
    if seam_patch_paths > 0:
        add("minor", "SEAM_STROKE_PATCH", f"{seam_patch_paths} path(s) apply stroke equal to fill color to hide trace gaps.")
    if text_nodes:
        add("blocker", "UNCONVERTED_TEXT", f"{text_nodes} <text> node(s) found; convert typography to outlines for brand SVG portability.")
    if image_nodes:
        add("blocker", "EMBEDDED_RASTER", f"{image_nodes} embedded <image> node(s) found.")
    if script_nodes:
        add("blocker", "SCRIPT_IN_SVG", f"{script_nodes} <script> node(s) found.")
    if nested_masks:
        add("major", "NESTED_MASK", f"{nested_masks} nested <mask> element(s) found (unreliable compositing across browsers).")
    if static_ids:
        add("minor", "STATIC_DEFS_IDS", f"{len(static_ids)} static id(s) {static_ids[:4]}; React inline components must scope IDs with useId().")

    # Background container separation check (dark plate with no ring)
    for bg in bg_containers:
        if bg["stroke"].lower() == "none" and bg["fill"].lower() not in ("none", "transparent"):
            nf = normalize_hex(bg["fill"])
            if nf and rel_luminance(nf) < 0.08 and "prefers-color-scheme" not in raw and "light-dark(" not in raw:
                add("major", "NO_DARK_TAB_RING", f"Dark container plate ({nf}) has no border/ring and no theme query; disappears on dark tabs/sidebars.")

    # Weight mismatch check between strokes and thin filled bars/rects
    seen_weight_msgs: set[str] = set()
    for sw in sorted(stroke_weights):
        for tr in thin_rects:
            ratio = tr["min_dim"] / sw if sw > 0 else 1.0
            if abs(ratio - 1.0) >= 0.10:
                msg = f"Stroke width {sw:g} vs thin rect dimension {tr['min_dim']:g} ({(1-ratio)*100:+.1f}% visual weight delta)."
                if msg not in seen_weight_msgs:
                    seen_weight_msgs.add(msg)
                    add("minor", "STROKE_RECT_WEIGHT_MISMATCH", msg)

    bounds_info: dict[str, Any] = {}
    if all_points and vb_w > 0 and vb_h > 0:
        gx0 = min(p[0] for p in all_points)
        gy0 = min(p[1] for p in all_points)
        gx1 = max(p[0] for p in all_points)
        gy1 = max(p[1] for p in all_points)
        m_left = gx0 - vb_x
        m_right = (vb_x + vb_w) - gx1
        m_top = gy0 - vb_y
        m_bottom = (vb_y + vb_h) - gy1
        bounds_info = {
            "glyph_bbox": [round(gx0, 2), round(gy0, 2), round(gx1, 2), round(gy1, 2)],
            "margins": {
                "left": round(m_left, 2),
                "right": round(m_right, 2),
                "top": round(m_top, 2),
                "bottom": round(m_bottom, 2),
                "horiz_delta": round(abs(m_left - m_right), 2),
                "vert_delta": round(abs(m_top - m_bottom), 2),
            },
        }
        if min(m_left, m_right, m_top, m_bottom) < 0.5:
            add("major", "CLIP_RISK", f"Foreground glyph touches/clips viewBox edge (min margin {min(m_left, m_right, m_top, m_bottom):.2f}).")
        elif abs(m_left - m_right) >= 0.8 and len(fg_shapes) <= 6:
            add("minor", "ASYMMETRIC_MARGINS", f"Horizontal margins differ: left={m_left:.2f} vs right={m_right:.2f} (delta {abs(m_left-m_right):.2f}).")

        # Baseline alignment check across peer side-by-side top-level visual units:
        # 1) Exclude interior shapes enclosed within a larger foreground container's X/Y bounds
        #    (e.g., an enso or chalk piece inside an outer slate frame).
        # 2) Merge overlapping/touching foreground shapes (e.g., frame + lip + tray) into
        #    connected visual units before checking side-by-side peer baselines.
        non_enclosed: list[list[float]] = []
        enc_tol = 1.0
        for idx_a, sa in enumerate(fg_shapes):
            ax0, ay0, ax1, ay1 = sa["bbox"]
            a_area = max(0.0, ax1 - ax0) * max(0.0, ay1 - ay0)
            enclosed = False
            for idx_b, sb in enumerate(fg_shapes):
                if idx_a == idx_b:
                    continue
                bx0, by0, bx1, by1 = sb["bbox"]
                b_area = max(0.0, bx1 - bx0) * max(0.0, by1 - by0)
                if (
                    b_area > a_area + 1e-3
                    and bx0 - enc_tol <= ax0
                    and ax1 <= bx1 + enc_tol
                    and by0 - enc_tol <= ay0
                    and ay1 <= by1 + enc_tol
                ):
                    enclosed = True
                    break
            if not enclosed:
                non_enclosed.append([ax0, ay0, ax1, ay1])

        units = [list(b) for b in non_enclosed]
        merged_any = True
        join_tol = 0.5
        while merged_any:
            merged_any = False
            for i in range(len(units)):
                for j in range(i + 1, len(units)):
                    ux0, uy0, ux1, uy1 = units[i]
                    vx0, vy0, vx1, vy1 = units[j]
                    if min(ux1, vx1) + join_tol >= max(ux0, vx0) and min(uy1, vy1) + join_tol >= max(uy0, vy0):
                        units[i] = [min(ux0, vx0), min(uy0, vy0), max(ux1, vx1), max(uy1, vy1)]
                        units.pop(j)
                        merged_any = True
                        break
                if merged_any:
                    break

        if 2 <= len(units) <= 6:
            units.sort(key=lambda b: b[0])
            max_drift = max(4.0, 0.08 * vb_h)
            drifted_bottoms: list[float] = []
            for i in range(len(units)):
                for j in range(i + 1, len(units)):
                    ux0, uy0, ux1, uy1 = units[i]
                    vx0, vy0, vx1, vy1 = units[j]
                    # Must be disjoint horizontally and share vertical row overlap
                    disjoint_x = max(ux0, vx0) >= min(ux1, vx1) - 1.0
                    overlap_y = min(uy1, vy1) > max(uy0, vy0)
                    if not (disjoint_x and overlap_y):
                        continue
                    ucy, vcy = 0.5 * (uy0 + uy1), 0.5 * (vy0 + vy1)
                    # Skip pairs where one shorter unit is symmetrically inset top & bottom on the same center axis
                    vertically_inset = (uy0 + 1.5 < vy0 and vy1 + 1.5 < uy1) or (vy0 + 1.5 < uy0 and uy1 + 1.5 < vy1)
                    if vertically_inset and abs(ucy - vcy) <= 1.5:
                        continue
                    db = abs(uy1 - vy1)
                    if 0.75 <= db <= max_drift:
                        drifted_bottoms = [round(u[3], 2) for u in units]
                        break
                if drifted_bottoms:
                    break
            if drifted_bottoms:
                add("minor", "BASELINE_DRIFT", f"Peer side-by-side foreground units sit at slightly mismatched bottoms: {drifted_bottoms}.")

    colors_found = sorted({normalize_hex(m.group(0)) for m in HEX_RE.finditer(raw) if normalize_hex(m.group(0))})

    return {
        "file": str(path),
        "viewBox": vb_raw,
        "aspect_ratio": round(vb_w / vb_h, 3) if vb_h else None,
        "uses_currentColor": "currentColor" in raw,
        "uses_theme_media": "prefers-color-scheme" in raw or "light-dark(" in raw,
        "hex_colors": colors_found,
        "path_stats": {
            "commands": total_commands,
            "lines": total_lines,
            "curves": total_curves,
            "jitter_microsegments": jitter_count,
        },
        "foreground_shapes": fg_shapes[:12],
        "containers": bg_containers,
        "bounds": bounds_info,
        "findings": findings,
    }


def resolve_css_value(raw_val: str, vars_map: dict[str, str], depth: int = 0) -> str:
    if depth > 4:
        return raw_val
    def repl(m: re.Match[str]) -> str:
        name = m.group(1)
        if name in vars_map:
            return resolve_css_value(vars_map[name], vars_map, depth + 1)
        return m.group(0)
    return re.sub(r"var\(\s*(--[a-zA-Z0-9-]+)\s*\)", repl, raw_val)


def split_light_dark(val: str) -> dict[str, str]:
    m = re.match(r"^light-dark\(\s*([^,]+)\s*,\s*([^)]+)\s*\)$", val.strip())
    if m:
        return {"light": m.group(1).strip(), "dark": m.group(2).strip()}
    return {"light": val.strip(), "dark": val.strip()}


def parse_kiso_tokens(tokens_path: Path) -> dict[str, Any]:
    css = tokens_path.read_text(encoding="utf-8", errors="replace")
    blocks: dict[str, dict[str, str]] = {}
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        sel = re.sub(r"\s+", " ", m.group(1).strip())
        decls = blocks.setdefault(sel, {})
        for d in re.finditer(r"(--[a-zA-Z0-9-]+)\s*:\s*([^;]+);", m.group(2)):
            decls[d.group(1)] = d.group(2).strip()

    root_vars = blocks.get(":root", {})
    accents: dict[str, dict[str, Any]] = {}
    keys = (
        "--color-background",
        "--color-sidebar",
        "--color-surface",
        "--color-foreground",
        "--color-muted-foreground",
        "--color-accent-base",
        "--color-link",
        "--color-border-strong",
    )

    def summarize(merged: dict[str, str]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k in keys:
            if k in merged:
                resolved = resolve_css_value(merged[k], merged)
                out[k] = split_light_dark(resolved)
        return out

    accents["default"] = summarize(root_vars)
    for sel, decls in blocks.items():
        m = re.match(r'^\[data-accent="([^"]+)"\]$', sel)
        if m:
            merged = dict(root_vars)
            merged.update(decls)
            accents[m.group(1)] = summarize(merged)

    return accents


def inspect_app_metadata(files: list[Path], tokens_map: dict[str, Any] | None) -> dict[str, Any]:
    active_accent = "default"
    theme_metas: list[dict[str, str]] = []
    manifest_colors: dict[str, str] = {}
    findings: list[dict[str, str]] = []

    for f in files:
        txt = f.read_text(encoding="utf-8", errors="replace")
        m_acc = re.search(r'data-accent=["\']([^"\']+)["\']', txt)
        if m_acc:
            active_accent = m_acc.group(1)

        if f.suffix in (".html", ".astro", ".tsx", ".jsx", ".svelte"):
            for tag in re.finditer(r"<meta\b[^>]*name=[\"']theme-color[\"'][^>]*>", txt, re.I):
                raw_tag = tag.group(0)
                c_m = re.search(r'content=["\']([^"\']+)["\']', raw_tag, re.I)
                med_m = re.search(r'media=["\']([^"\']+)["\']', raw_tag, re.I)
                if c_m:
                    theme_metas.append(
                        {
                            "file": f.name,
                            "content": normalize_hex(c_m.group(1)) or c_m.group(1),
                            "media": med_m.group(1) if med_m else "any",
                        }
                    )

        if f.name.endswith(".webmanifest") or f.suffix == ".json":
            try:
                data = json.loads(txt)
                for k in ("theme_color", "background_color"):
                    if k in data and isinstance(data[k], str):
                        manifest_colors[k] = normalize_hex(data[k]) or data[k]
            except json.JSONDecodeError:
                findings.append({"severity": "major", "code": "INVALID_JSON", "message": f"Invalid JSON in {f}"})

    if tokens_map and active_accent in tokens_map:
        expected_bg = tokens_map[active_accent].get("--color-background", {})
        for tm in theme_metas:
            mode = "dark" if "dark" in tm["media"] else ("light" if "light" in tm["media"] else None)
            if mode and mode in expected_bg:
                exp = normalize_hex(expected_bg[mode])
                got = normalize_hex(tm["content"])
                if exp and got and exp != got:
                    findings.append(
                        {
                            "severity": "major",
                            "code": "THEME_COLOR_DRIFT",
                            "message": (
                                f"{tm['file']} <meta name='theme-color'> ({mode}) is {got}, "
                                f"but [data-accent='{active_accent}'] --color-background ({mode}) is {exp}."
                            ),
                        }
                    )
        exp_dark = normalize_hex(expected_bg.get("dark", ""))
        for k, got in manifest_colors.items():
            for tm in theme_metas:
                if "dark" in tm["media"] and got and normalize_hex(tm["content"]) and got != normalize_hex(tm["content"]):
                    findings.append(
                        {
                            "severity": "minor",
                            "code": "MANIFEST_META_MISMATCH",
                            "message": f"manifest {k}={got} disagrees with {tm['file']} dark theme-color={tm['content']}.",
                        }
                    )
            if exp_dark and got and exp_dark != got:
                findings.append(
                    {
                        "severity": "major",
                        "code": "MANIFEST_TOKEN_DRIFT",
                        "message": f"manifest {k}={got} disagrees with [data-accent='{active_accent}'] dark bg={exp_dark}.",
                    }
                )

    return {
        "active_accent": active_accent,
        "theme_color_meta": theme_metas,
        "manifest_colors": manifest_colors,
        "findings": findings,
    }


def inspect_pngs(paths: list[Path]) -> list[dict[str, Any]]:
    results = []
    for p in paths:
        data = p.read_bytes()
        if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
            results.append({"file": str(p), "valid": False, "error": "Not a PNG file"})
            continue
        w, h = struct.unpack(">II", data[16:24])
        results.append(
            {
                "file": str(p),
                "valid": True,
                "width": w,
                "height": h,
                "aspect": round(w / h, 3) if h else None,
                "bytes": len(data),
            }
        )
    return results


def audit_colors(items: list[str]) -> dict[str, Any]:
    palette: dict[str, str] = {}
    for item in items:
        if "=" in item:
            k, v = item.split("=", 1)
            norm = normalize_hex(v)
            if norm:
                palette[k.strip()] = norm
    pairs = []
    names = list(palette.keys())
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            n1, n2 = names[i], names[j]
            c = contrast_ratio(palette[n1], palette[n2])
            if c >= 7.0:
                grade = "AAA"
            elif c >= 4.5:
                grade = "AA-text"
            elif c >= 3.0:
                grade = "AA-graphic"
            else:
                grade = "FAIL"
            pairs.append({"a": n1, "a_hex": palette[n1], "b": n2, "b_hex": palette[n2], "ratio": round(c, 2), "grade": grade})
    return {"palette": palette, "pairs": pairs}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Deterministic SVG vector forensics, Kiso token alignment audit, PNG header inspection, and WCAG 2.1 contrast check."
    )
    parser.add_argument("--svg", nargs="*", default=[], help="SVG files to inspect")
    parser.add_argument("--tokens", default="", help="Path to Kiso tokens.css")
    parser.add_argument("--html", nargs="*", default=[], help="Layout HTML/Astro/manifest files to check for accent/theme-color drift")
    parser.add_argument("--png", nargs="*", default=[], help="PNG assets to inspect header dimensions")
    parser.add_argument("--colors", nargs="*", default=[], help="Color pairs as Name=#RRGGBB for WCAG 2.1 matrix")
    parser.add_argument(
        "--allow-organic-paths",
        action="store_true",
        help="Downgrade AUTOTRACE_JITTER from [MAJOR] to [INFO] for intentional calligraphic kasure or organic vector-art paths",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output instead of human-readable report")
    args = parser.parse_args()

    report: dict[str, Any] = {}

    if args.svg:
        report["svgs"] = [inspect_svg(Path(p), allow_organic_paths=args.allow_organic_paths) for p in args.svg]
    tokens_map = parse_kiso_tokens(Path(args.tokens)) if args.tokens else None
    if tokens_map is not None:
        report["tokens"] = tokens_map
    if args.html:
        report["metadata"] = inspect_app_metadata([Path(p) for p in args.html], tokens_map)
    if args.png:
        report["pngs"] = inspect_pngs([Path(p) for p in args.png])
    if args.colors:
        report["wcag"] = audit_colors(args.colors)

    if args.json:
        print(json.dumps(report, indent=2))
        return

    if not report:
        parser.print_help()
        return

    if "svgs" in report:
        print("=== SVG VECTOR FORENSICS ===")
        for item in report["svgs"]:
            print(f"\n[{Path(item['file']).name}] viewBox={item.get('viewBox')} aspect={item.get('aspect_ratio')} currentColor={item.get('uses_currentColor')} themeMedia={item.get('uses_theme_media')}")
            ps = item.get("path_stats", {})
            print(f"  paths: cmds={ps.get('commands')} lines={ps.get('lines')} curves={ps.get('curves')} micro_jitter={ps.get('jitter_microsegments')}")
            if item.get("bounds"):
                m = item["bounds"]["margins"]
                print(f"  glyph_bbox={item['bounds']['glyph_bbox']} margins=L:{m['left']} R:{m['right']} T:{m['top']} B:{m['bottom']} (dx={m['horiz_delta']}, dy={m['vert_delta']})")
            if item.get("hex_colors"):
                print(f"  colors={', '.join(item['hex_colors'])}")
            for f in item.get("findings", []):
                print(f"  [{f['severity'].upper()}] {f['code']}: {f['message']}")
            if not item.get("findings"):
                print("  [OK] No vector hygiene issues detected.")

    if "metadata" in report:
        print("\n=== APP TOKEN & METADATA DRIFT ===")
        md = report["metadata"]
        print(f"  active data-accent: {md['active_accent']}")
        for tm in md["theme_color_meta"]:
            print(f"  meta theme-color ({tm['media']}) in {tm['file']}: {tm['content']}")
        if md["manifest_colors"]:
            print(f"  manifest colors: {md['manifest_colors']}")
        for f in md["findings"]:
            print(f"  [{f['severity'].upper()}] {f['code']}: {f['message']}")
        if not md["findings"]:
            print("  [OK] Metadata aligns with Kiso tokens.")

    if "pngs" in report:
        print("\n=== PNG ASSETS ===")
        for p in report["pngs"]:
            if p["valid"]:
                print(f"  {Path(p['file']).name}: {p['width']}x{p['height']} px ({p['bytes']} bytes)")
            else:
                print(f"  {Path(p['file']).name}: INVALID ({p['error']})")

    if "wcag" in report:
        print("\n=== WCAG 2.1 CONTRAST MATRIX ===")
        for pr in report["wcag"]["pairs"]:
            print(f"  {pr['a']} ({pr['a_hex']}) vs {pr['b']} ({pr['b_hex']}): {pr['ratio']:.2f}:1 [{pr['grade']}]")


if __name__ == "__main__":
    main()
