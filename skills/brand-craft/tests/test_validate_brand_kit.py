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


def png(path, size, pixel, channels=3, depth=8, color_type=None, extra=b""):
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(size):
            rows += bytes(pixel(x, y))
    ct = color_type if color_type is not None else (6 if channels == 4 else 2)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, depth, ct, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + extra + chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b""))
    return path


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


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

    def test_opt_in_origin_parses_whole_attribute(self):
        for vb in ("1e-2 0 10 10", "-1.5E+0,0,10,10", " 0 , -3 10 10 "):
            self.write_kit(vb=vb)
            result = run(self.dir, "--profile", "integrated-initial", "--allow-viewbox-origin")
            self.assertEqual(result.returncode, 0, f"{vb}: {result.stdout}")
        for vb in ("nan 1 0 10 10", "inf 0 10 10", "0 0 10 1e999", "0 0 10", "0 0 10 10 4", "0 0 1-0 10", "0,,0 10 10"):
            self.write_kit(vb=vb)
            result = run(self.dir, "--profile", "integrated-initial", "--allow-viewbox-origin")
            self.assertEqual(result.returncode, 1, vb)
            self.assertIn("viewBox must be exactly four finite numbers", result.stdout, vb)

    def test_default_output_has_no_profile_suffix(self):
        self.write_kit()
        first = run(self.dir).stdout.splitlines()[0]
        self.assertEqual(first, f"Checked 7 SVGs in {self.dir}")
        self.assertIn("(profile: integrated-initial)", run(self.dir, "--profile", "integrated-initial").stdout)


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

    def test_rgb_trns_transparency_fails(self):
        key = struct.pack(">HHH", *BG)
        a = png(self.dir / "icon-192.png", 192, centered(0.3)(192), extra=chunk(b"tRNS", key))
        result = self.check(a)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("transparent pixels", result.stdout)

    def test_truncated_and_corrupt_png_fail(self):
        a = png(self.dir / "icon-192.png", 192, centered(0.3)(192))
        data = a.read_bytes()
        a.write_bytes(data[:-12])
        b = self.dir / "icon-512.png"
        png(b, 512, centered(0.3)(512))
        raw = bytearray(b.read_bytes())
        raw[40] ^= 0xFF
        b.write_bytes(bytes(raw))
        result = self.check(a, b)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("maskable icon-192.png: truncated PNG: missing IEND chunk", result.stdout)
        self.assertIn("maskable icon-512.png: bad CRC", result.stdout)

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

    def test_invalid_ihdr_fields_fail(self):
        good = png(self.dir / "good.png", 192, centered(0.3)(192)).read_bytes()
        cases = {
            "size": (0, 192, 8, 2, 0, 0, 0),
            "depth": (192, 192, 4, 2, 0, 0, 0),
            "compression": (192, 192, 8, 2, 1, 0, 0),
            "filter": (192, 192, 8, 2, 0, 1, 0),
            "interlace": (192, 192, 8, 2, 0, 0, 2),
        }
        paths = []
        for name, fields in cases.items():
            path = self.dir / f"{name}.png"
            path.write_bytes(good[:8] + chunk(b"IHDR", struct.pack(">IIBBBBB", *fields)) + good[33:])
            paths.append(path)
        out = self.check(*paths).stdout
        for name in cases:
            self.assertIn(f"maskable {name}.png: invalid IHDR", out)

    def test_background_is_required(self):
        a = png(self.dir / "icon-192.png", 192, centered(0.3)(192))
        result = run(self.dir, "--maskable", a)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--maskable requires --maskable-background", result.stderr)


def solid_png(path, width, height):
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = (b"\x00" + b"\x00" * (width * 3)) * height
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, level=1))
        + chunk(b"IEND", b"")
    )
    return path


class BannersAndOg(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.png_dir = self.dir / "png"
        self.png_dir.mkdir()
        svgs = ("mark.svg", "mark-dark.svg", "favicon.svg", "lockup.svg", "lockup-dark.svg")
        monos = ("mark-mono.svg", "lockup-mono.svg")
        for name in svgs:
            (self.dir / name).write_text(MARK.format(vb="0 0 10 10"))
            solid_png(self.png_dir / f"{Path(name).stem}.png", 16, 16)
        for name in monos:
            (self.dir / name).write_text(MONO.format(vb="0 0 10 10"))
            solid_png(self.png_dir / f"{Path(name).stem}.png", 16, 16)
        for name in ("usage.html", "README.md"):
            (self.dir / name).write_text("ok")

    def tearDown(self):
        self.tmp.cleanup()

    def test_backward_compatible_without_banners_or_og(self):
        result = run(self.dir, "--profile", "integrated-initial", "--strict-png")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("banner", result.stdout)
        self.assertNotIn("og.png", result.stdout)

    def test_valid_banner_pair_and_og_pass(self):
        solid_png(self.png_dir / "banner-light.png", 1600, 640)
        solid_png(self.png_dir / "banner-dark.png", 1600, 640)
        solid_png(self.png_dir / "og.png", 1200, 630)
        result = run(self.dir, "--profile", "integrated-initial", "--strict-png")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Checked README hero banners (1600x640)", result.stdout)
        self.assertIn("Checked social card png/og.png (1200x630)", result.stdout)

    def test_unpaired_banner_fails(self):
        solid_png(self.png_dir / "banner-light.png", 1600, 600)
        result = run(self.dir, "--profile", "integrated-initial")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Incomplete README hero banner pair", result.stdout)
        self.assertIn("without png/banner-dark.png", result.stdout)

    def test_mismatched_banner_dimensions_fail(self):
        solid_png(self.png_dir / "banner-light.png", 1600, 600)
        solid_png(self.png_dir / "banner-dark.png", 1600, 660)
        result = run(self.dir, "--profile", "integrated-initial")
        self.assertEqual(result.returncode, 1)
        self.assertIn("README hero banner dimension mismatch", result.stdout)

    def test_out_of_range_banner_warns_then_fails_strict(self):
        solid_png(self.png_dir / "banner-light.png", 1200, 400)
        solid_png(self.png_dir / "banner-dark.png", 1200, 400)
        default_res = run(self.dir, "--profile", "integrated-initial")
        self.assertEqual(default_res.returncode, 0, default_res.stdout)
        self.assertIn("WARN: README hero banner size 1200x400", default_res.stdout)
        strict_res = run(self.dir, "--profile", "integrated-initial", "--strict-png")
        self.assertEqual(strict_res.returncode, 1)
        self.assertIn("FAIL: README hero banner size 1200x400", strict_res.stdout)

    def test_wrong_og_dimensions_warn_then_fail_strict(self):
        solid_png(self.png_dir / "og.png", 1200, 600)
        default_res = run(self.dir, "--profile", "integrated-initial")
        self.assertEqual(default_res.returncode, 0, default_res.stdout)
        self.assertIn("WARN: Social card png/og.png is 1200x600 (expected 1200x630)", default_res.stdout)
        strict_res = run(self.dir, "--profile", "integrated-initial", "--strict-png")
        self.assertEqual(strict_res.returncode, 1)
        self.assertIn("FAIL: Social card png/og.png is 1200x600 (expected 1200x630)", strict_res.stdout)

    def test_invalid_banner_or_og_png_fails(self):
        (self.png_dir / "banner-light.png").write_text("not a png")
        solid_png(self.png_dir / "banner-dark.png", 1600, 600)
        (self.png_dir / "og.png").write_bytes(b"\x89PNG\r\n\x1a\nshort")
        result = run(self.dir, "--profile", "integrated-initial")
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL: png/banner-light.png: not a PNG file", result.stdout)
        self.assertIn("FAIL: png/og.png: truncated PNG chunk", result.stdout)

    def test_ihdr_only_and_corrupt_idat_or_missing_iend_fail(self):
        header_og = struct.pack(">IIBBBBB", 1200, 630, 8, 2, 0, 0, 0)
        header_banner = struct.pack(">IIBBBBB", 1600, 640, 8, 2, 0, 0, 0)

        # IHDR-only banner (no IDAT, no IEND) and missing-IDAT OG (IHDR + IEND only)
        (self.png_dir / "banner-light.png").write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header_banner))
        solid_png(self.png_dir / "banner-dark.png", 1600, 640)
        (self.png_dir / "og.png").write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header_og) + chunk(b"IEND", b""))
        res1 = run(self.dir, "--profile", "integrated-initial", "--strict-png")
        self.assertEqual(res1.returncode, 1)
        self.assertIn("FAIL: png/banner-light.png: truncated PNG: missing IEND chunk", res1.stdout)
        self.assertIn("FAIL: png/og.png: missing IDAT chunk", res1.stdout)

        # Corrupt IDAT CRC in banner-light, corrupt zlib payload in banner-dark, truncated image data in og.png
        good_banner = solid_png(self.png_dir / "banner-light.png", 1600, 640).read_bytes()
        corrupt_crc = bytearray(good_banner)
        corrupt_crc[42] ^= 0xFF
        (self.png_dir / "banner-light.png").write_bytes(bytes(corrupt_crc))
        (self.png_dir / "banner-dark.png").write_bytes(
            b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header_banner) + chunk(b"IDAT", b"not-zlib") + chunk(b"IEND", b"")
        )
        (self.png_dir / "og.png").write_bytes(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", header_og)
            + chunk(b"IDAT", zlib.compress(b"\x00" * 16))
            + chunk(b"IEND", b"")
        )
        res2 = run(self.dir, "--profile", "integrated-initial", "--strict-png")
        self.assertEqual(res2.returncode, 1)
        self.assertIn("FAIL: png/banner-light.png: bad CRC in PNG chunk b'IDAT'", res2.stdout)
        self.assertIn("FAIL: png/banner-dark.png: corrupt image data:", res2.stdout)
        self.assertIn("FAIL: png/og.png: truncated image data", res2.stdout)

    def test_invalid_scanline_filter_fails_for_non_interlaced_and_adam7(self):
        # Non-interlaced OG PNG with invalid filter byte 5
        header_og = struct.pack(">IIBBBBB", 1200, 630, 8, 2, 0, 0, 0)
        bad_rows = (b"\x05" + b"\x00" * (1200 * 3)) * 630
        (self.png_dir / "og.png").write_bytes(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", header_og)
            + chunk(b"IDAT", zlib.compress(bad_rows, level=1))
            + chunk(b"IEND", b"")
        )

        # Adam7-interlaced banner pair: valid dark, invalid filter byte 5 in pass 2 of light
        header_banner_adam7 = struct.pack(">IIBBBBB", 1600, 640, 8, 2, 0, 0, 1)
        adam7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
        good_adam7 = bytearray()
        bad_adam7 = bytearray()
        for idx, (x0, y0, dx, dy) in enumerate(adam7):
            pw = (1600 - x0 + dx - 1) // dx
            ph = (640 - y0 + dy - 1) // dy
            good_pass = (b"\x00" + b"\x00" * (pw * 3)) * ph
            good_adam7 += good_pass
            if idx == 1:
                bad_adam7 += (b"\x05" + b"\x00" * (pw * 3)) + (b"\x00" + b"\x00" * (pw * 3)) * (ph - 1)
            else:
                bad_adam7 += good_pass

        (self.png_dir / "banner-light.png").write_bytes(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", header_banner_adam7)
            + chunk(b"IDAT", zlib.compress(bytes(bad_adam7), level=1))
            + chunk(b"IEND", b"")
        )
        (self.png_dir / "banner-dark.png").write_bytes(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", header_banner_adam7)
            + chunk(b"IDAT", zlib.compress(bytes(good_adam7), level=1))
            + chunk(b"IEND", b"")
        )

        res = run(self.dir, "--profile", "integrated-initial", "--strict-png")
        self.assertEqual(res.returncode, 1)
        self.assertIn("FAIL: png/og.png: invalid PNG filter type 5", res.stdout)
        self.assertIn("FAIL: png/banner-light.png: invalid PNG filter type 5", res.stdout)
        self.assertNotIn("FAIL: png/banner-dark.png", res.stdout)

    def test_indexed_png_requires_valid_plte_before_idat(self):
        header_idx = struct.pack(">IIBBBBB", 1200, 630, 8, 3, 0, 0, 0)
        idx_rows = (b"\x00" + b"\x00" * 1200) * 630
        idat = chunk(b"IDAT", zlib.compress(idx_rows, level=1))
        plte = chunk(b"PLTE", b"\x11\x16\x20\xff\xff\xff")

        # Missing PLTE fails
        (self.png_dir / "og.png").write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header_idx) + idat + chunk(b"IEND", b""))
        res_missing = run(self.dir, "--profile", "integrated-initial", "--strict-png")
        self.assertEqual(res_missing.returncode, 1)
        self.assertIn("FAIL: png/og.png: missing PLTE chunk for indexed PNG", res_missing.stdout)

        # PLTE after IDAT fails
        (self.png_dir / "og.png").write_bytes(
            b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header_idx) + idat + plte + chunk(b"IEND", b"")
        )
        res_order = run(self.dir, "--profile", "integrated-initial", "--strict-png")
        self.assertEqual(res_order.returncode, 1)
        self.assertIn("FAIL: png/og.png: PLTE chunk must precede IDAT", res_order.stdout)

        # Valid PLTE before IDAT passes
        (self.png_dir / "og.png").write_bytes(
            b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header_idx) + plte + idat + chunk(b"IEND", b"")
        )
        res_ok = run(self.dir, "--profile", "integrated-initial", "--strict-png")
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout)


if __name__ == "__main__":
    unittest.main()
