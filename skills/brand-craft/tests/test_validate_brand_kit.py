import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "validate_brand_kit.py"
MARK = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}"><path fill="#1F7358" d="M0 0h10v10H0z"/></svg>'
MONO = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}"><path fill="currentColor" d="M0 0h10v10H0z"/></svg>'


def run(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def png(path, size, pixel, channels=3, depth=8, color_type=None):
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(size):
            rows += bytes(pixel(x, y))
    ct = color_type if color_type is not None else (6 if channels == 4 else 2)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, depth, ct, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b""))
    return path


BG = (11, 61, 59)


def centered(radius_fraction, channels=3, edge_alpha=255):
    def make(size):
        def pixel(x, y):
            dx, dy = x + 0.5 - size / 2, y + 0.5 - size / 2
            inside = (dx * dx + dy * dy) ** 0.5 <= radius_fraction * size
            rgb = (240, 240, 230) if inside else BG
            if channels == 4:
                alpha = 255 if inside else edge_alpha
                return (*rgb, alpha)
            return rgb
        return pixel
    return make


class IntegratedKit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_kit(self, vb="0 0 10 10", skip=()):
        files = {
            "mark.svg": MARK, "mark-dark.svg": MARK, "mark-mono.svg": MONO, "favicon.svg": MARK,
            "lockup.svg": MARK, "lockup-dark.svg": MARK, "lockup-mono.svg": MONO,
        }
        for name, tpl in files.items():
            if name not in skip:
                square = name.startswith(("mark", "favicon"))
                (self.dir / name).write_text(tpl.format(vb=vb if square else "0 0 30 10"))
        for name in ("usage.html", "README.md"):
            if name not in skip:
                (self.dir / name).write_text("ok")

    def test_default_profile_still_requires_separate_symbol_files(self):
        self.write_kit()
        result = run(self.dir)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Missing required brand file: wordmark.svg", result.stdout)
        self.assertIn("Missing required brand file: lockup-stacked.svg", result.stdout)

    def test_default_profile_rejects_empty_directory(self):
        result = run(self.dir)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Missing required brand file: mark.svg", result.stdout)

    def test_integrated_profile_passes_without_wordmark_or_stacked(self):
        self.write_kit()
        result = run(self.dir, "--profile", "integrated-initial")
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_integrated_profile_requires_lockup_and_dark_variants(self):
        self.write_kit(skip=("lockup.svg", "lockup-dark.svg"))
        result = run(self.dir, "--profile", "integrated-initial")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Missing required brand file: lockup.svg", result.stdout)
        self.assertIn("lockup-dark.svg", result.stdout)

    def test_nonzero_origin_needs_opt_in(self):
        self.write_kit(vb="0 -3.61 10 10")
        self.assertIn("viewBox origin must be 0 0", run(self.dir, "--profile", "integrated-initial").stdout)
        self.assertEqual(run(self.dir, "--profile", "integrated-initial", "--allow-viewbox-origin").returncode, 0)

    def test_opt_in_origin_keeps_extent_and_square_checks(self):
        self.write_kit(vb="0 -3 0 10")
        out = run(self.dir, "--profile", "integrated-initial", "--allow-viewbox-origin").stdout
        self.assertIn("width and height must be positive", out)
        self.assertIn("expected square viewBox", out)


class Maskable(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        for name in ("mark.svg", "mark-dark.svg", "favicon.svg", "lockup.svg", "lockup-dark.svg"):
            (self.dir / name).write_text(MARK.format(vb="0 0 10 10"))
        for name in ("mark-mono.svg", "lockup-mono.svg"):
            (self.dir / name).write_text(MONO.format(vb="0 0 10 10"))
        for name in ("usage.html", "README.md"):
            (self.dir / name).write_text("ok")

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, *pngs):
        return run(self.dir, "--profile", "integrated-initial", "--maskable", *pngs, "--maskable-background", "#0B3D3B")

    def test_safe_icons_pass_at_both_sizes(self):
        a = png(self.dir / "icon-192.png", 192, centered(0.36)(192))
        b = png(self.dir / "icon-512.png", 512, centered(0.36)(512))
        result = self.check(a, b)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_clipped_icon_fails(self):
        a = png(self.dir / "icon-192.png", 192, centered(0.47)(192))
        result = self.check(a)
        self.assertEqual(result.returncode, 1)
        self.assertIn("outside the centered 40% radius", result.stdout)

    def test_transparent_icon_fails(self):
        a = png(self.dir / "icon-192.png", 192, centered(0.3, channels=4, edge_alpha=0)(192), channels=4)
        result = self.check(a)
        self.assertEqual(result.returncode, 1)
        self.assertIn("transparent pixels", result.stdout)

    def test_invalid_and_missing_inputs_fail_clearly(self):
        bad = self.dir / "bad.png"
        bad.write_text("not a png")
        result = self.check(bad, self.dir / "missing.png")
        self.assertEqual(result.returncode, 1)
        self.assertIn("maskable bad.png: not a PNG file", result.stdout)
        self.assertIn("maskable missing.png: file not found", result.stdout)

    def test_unsupported_format_and_size_are_rejected(self):
        gray = png(self.dir / "gray.png", 192, lambda x, y: (128,), channels=1, color_type=0)
        small = png(self.dir / "small.png", 64, centered(0.3)(64))
        out = self.check(gray, small).stdout
        self.assertIn("unsupported PNG format", out)
        self.assertIn("expected a square 192 or 512 px export", out)

    def test_background_is_required(self):
        a = png(self.dir / "icon-192.png", 192, centered(0.3)(192))
        result = run(self.dir, "--maskable", a)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--maskable requires --maskable-background", result.stderr)


if __name__ == "__main__":
    unittest.main()
