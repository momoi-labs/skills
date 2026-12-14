#!/usr/bin/env python3
"""Generate the synthetic scene and product PNGs for the neutral showcase example.

Uses only the Python 3 standard library. Output is deterministic.
"""

from __future__ import annotations

import argparse
import random
import struct
import zlib
from pathlib import Path


def write_png(path: Path, width: int, height: int, pixel) -> None:
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            rows += bytes(pixel(x, y))
    channels = len(pixel(0, 0))
    color_type = 6 if channels == 4 else 2

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))


def clamp(v: float) -> int:
    return max(0, min(255, int(v)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent), help="Folder that receives scenes/ and screens/")
    args = parser.parse_args()
    out = Path(args.out)
    (out / "scenes").mkdir(parents=True, exist_ok=True)
    (out / "screens").mkdir(parents=True, exist_ok=True)
    rnd = random.Random(7)
    noise = [rnd.randint(-10, 10) for _ in range(4096)]

    def grain(x: int, y: int) -> int:
        return noise[(x * 31 + y * 17) % 4096]

    def wall(x, y):
        g = grain(x, y)
        shade = 214 - y * 0.05 - abs(x - 480) * 0.03
        if y > 520:
            return (clamp(120 + g), clamp(96 + g), clamp(74 + g))
        return (clamp(shade + g), clamp(shade - 6 + g), clamp(shade - 16 + g))

    write_png(out / "scenes" / "wall.png", 960, 640, wall)

    def inside(px, py, quad):
        sign = None
        for i in range(4):
            x1, y1 = quad[i]
            x2, y2 = quad[(i + 1) % 4]
            c = (x2 - x1) * (py - y1) - (y2 - y1) * (px - x1)
            if c != 0:
                s = c > 0
                if sign is None:
                    sign = s
                elif s != sign:
                    return False
        return True

    card = [(250, 170), (700, 120), (740, 470), (290, 540)]

    def desk(x, y):
        g = grain(x, y)
        if inside(x, y, card):
            return (clamp(244 + g // 2), clamp(242 + g // 2), clamp(236 + g // 2))
        return (clamp(58 + g), clamp(52 + g), clamp(48 + g))

    write_png(out / "scenes" / "card.png", 960, 640, desk)

    sign = [(330, 150), (650, 170), (650, 410), (330, 430)]

    def street(x, y):
        g = grain(x, y)
        if inside(x, y, sign):
            return (clamp(236 + g // 3), clamp(236 + g // 3), clamp(232 + g // 3))
        base = 90 + y * 0.12
        return (clamp(base + g), clamp(base + 8 + g), clamp(base + 20 + g))

    write_png(out / "scenes" / "sign.png", 960, 640, street)

    def leaf(x, y):
        dx, dy = (x - 650) / 120, (y - 470) / 70
        if dx * dx + dy * dy < 1:
            return (38, 92, 54, 255)
        return (0, 0, 0, 0)

    write_png(out / "scenes" / "sign-occlusion.png", 960, 640, leaf)

    def app(x, y):
        if y < 64:
            return (250, 250, 248) if not (24 <= x <= 184 and 18 <= y <= 46) else (200, 60, 60)
        if y == 64:
            return (220, 220, 214)
        if x < 220:
            return (244, 244, 240)
        if 260 <= x <= 1220 and 110 <= y <= 300:
            return (255, 255, 255)
        return (236, 236, 232)

    write_png(out / "screens" / "app.png", 1280, 800, app)

    def tab(x, y):
        if y < 40:
            if 8 <= x <= 248 and 6 <= y <= 40:
                return (255, 255, 255) if not (20 <= x <= 35 and 15 <= y <= 30) else (200, 60, 60)
            return (222, 222, 218)
        return (248, 248, 246)

    write_png(out / "screens" / "tab.png", 640, 200, tab)
    print(f"Wrote synthetic scenes and screens to {out}")


if __name__ == "__main__":
    main()
