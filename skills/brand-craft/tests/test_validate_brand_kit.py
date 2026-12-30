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
MARKER = "<!-- brand-craft-design: 1 -->"
DESIGN = (
    f"{MARKER}\n"
    "## Visual posture\n"
    "## Color and surfaces\n"
    "## Typography\n"
    "## Layout and elevation\n"
    "## Brand assets\n"
    "## Do and don't\n"
    "## Sources and scope\n"
)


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

    def check_design(self, text, profile="integrated-initial"):
        (self.dir / "DESIGN.md").write_bytes(text.encode("utf-8"))
        result = run(self.dir, "--profile", profile)
        self.assertEqual(result.stderr, "")
        return result

    def add_separate_assets(self):
        for name in ("wordmark.svg", "lockup-stacked.svg", "lockup-stacked-dark.svg", "lockup-stacked-mono.svg"):
            (self.dir / name).write_text(MONO.format(vb="0 0 30 10"))

    def test_absent_and_unmarked_design_preserve_exact_output(self):
        self.write_kit()
        for profile, count, suffix in (("integrated-initial", 7, " (profile: integrated-initial)"),
                                       ("separate-symbol", 11, "")):
            with self.subTest(profile=profile):
                if profile == "separate-symbol":
                    self.add_separate_assets()
                expected = (
                    f"Checked {count} SVGs in {self.dir}{suffix}\n"
                    "PASS: Brand kit passed all structural, monochrome, SVG hygiene, and React checks.\n"
                )
                absent = run(self.dir, "--profile", profile)
                self.assertEqual((absent.returncode, absent.stdout, absent.stderr), (0, expected, ""))
                text = f"# My guide\n[other](../other)\n```md\n{DESIGN}\n```\n" + "\n" * 121
                unmarked = self.check_design(text, profile)
                self.assertEqual((unmarked.returncode, unmarked.stdout), (0, expected))
                (self.dir / "DESIGN.md").unlink()

    def test_unmarked_design_skips_size_and_marker_examples(self):
        self.write_kit()
        for text in ("x" * 70000, "x" * 65536 + DESIGN, f"`{MARKER}`",
                     f"``example `{MARKER}` here``", "<!-- brand-craft-design-notes -->"):
            with self.subTest(prefix=text[:40]):
                result = self.check_design(text)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertNotIn("DESIGN.md", result.stdout)

    def test_non_regular_and_unmarked_external_design_preserve_output(self):
        self.dir = self.dir / "docs" / "brand"
        self.dir.mkdir(parents=True)
        self.write_kit()
        guide = self.dir / "DESIGN.md"
        baseline = run(self.dir, "--profile", "integrated-initial")

        def assert_unchanged():
            result = run(self.dir, "--profile", "integrated-initial")
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, baseline.stdout, ""))

        guide.mkdir()
        assert_unchanged()
        guide.rmdir()
        guide.symlink_to("DESIGN.md")
        assert_unchanged()
        guide.unlink()
        guide.symlink_to("../../DESIGN.md")
        assert_unchanged()
        (self.dir.parents[1] / "DESIGN.md").write_text("# Architecture")
        assert_unchanged()

    def test_guide_template_validates_for_both_profiles(self):
        self.write_kit()
        guide = SCRIPT.parent.parent / "references/design-md-guide.md"
        template = guide.read_text(encoding="utf-8").split("```markdown\n")[1].split("```")[0]
        self.assertTrue(40 <= len(template.splitlines()) <= 120)
        for profile in ("integrated-initial", "separate-symbol"):
            if profile == "separate-symbol":
                self.add_separate_assets()
            result = self.check_design(template, profile)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("Checked DESIGN.md (v1)", result.stdout)

    def test_integrated_design_bom_crlf_and_local_references(self):
        self.write_kit()
        (self.dir / "art").mkdir()
        (self.dir / "art/photo 1.png").touch()
        (self.dir / "alias.md").symlink_to("README.md")
        text = DESIGN.replace("## Brand assets", """## Brand assets
`mark.svg` `art/photo 1.png` `currentColor` `BrandMark` `--color-accent`
[preview](usage.html) [inventory](./README.md#fonts) [alias](alias.md)
![photo](art/photo%201.png) [photo](<art/photo 1.png> "sample")
[web](https://example.org) [http](http://example.org) [email](mailto:a@example.org) [top](#top)""")
        result = self.check_design("\ufeff" + text.replace("\n", "\r\n") + "`docs/kiso.md`")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Checked DESIGN.md (v1)", result.stdout)
        self.assertNotIn("WARN:", result.stdout)

    def test_only_referenced_separate_assets_are_checked(self):
        self.write_kit()
        text = DESIGN.replace("## Brand assets", "## Brand assets\n`wordmark.svg` `lockup-stacked.svg`")
        result = self.check_design(text)
        self.assertEqual(result.returncode, 1)
        for name in ("wordmark.svg", "lockup-stacked.svg"):
            self.assertIn(name, result.stdout)
        self.add_separate_assets()
        result = self.check_design(text, "separate-symbol")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Checked DESIGN.md (v1)", result.stdout)

    def test_design_marker_errors(self):
        self.write_kit()
        for marker, problem in (
            (MARKER + "\n" + MARKER, "duplicate"),
            (MARKER + MARKER, "duplicate"),
            ("<!-- brand-craft-design: 2 -->", "unsupported version 2"),
            ("<!-- brand-craft-design: -->", "malformed"),
            ("<!-- brand-craft-design: one -->", "malformed"),
            ("<!-- brand-craft-design 1 -->", "malformed"),
            ("<!-- brand-craft-design: 1", "malformed"),
        ):
            with self.subTest(marker=marker):
                result = self.check_design(DESIGN.replace(MARKER, marker))
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"FAIL: DESIGN.md: {problem}", result.stdout)

    def test_each_design_heading_is_required_once(self):
        self.write_kit()
        for heading in DESIGN.splitlines()[1:]:
            with self.subTest(heading=heading):
                missing = self.check_design(DESIGN.replace(heading, "#" + heading))
                self.assertEqual(missing.returncode, 1)
                self.assertIn(f"missing {heading}", missing.stdout)
                duplicate = self.check_design(DESIGN + heading)
                self.assertEqual(duplicate.returncode, 1)
                self.assertIn(f"duplicate {heading}", duplicate.stdout)

    def test_design_fences_exclude_markers_headings_links_and_assets(self):
        self.write_kit()
        for fence in ("```", "~~~"):
            with self.subTest(fence=fence):
                example = f"{fence}{fence}md\n{fence}\n{DESIGN}`missing.svg` [bad](../bad)\n{fence}{fence}\n"
                text = DESIGN.replace("## Brand assets\n", "## Brand assets\n" + example)
                result = self.check_design(text)
                self.assertEqual(result.returncode, 0, result.stdout)
                result = self.check_design(example + DESIGN.replace("## Typography", ""))
                self.assertEqual(result.returncode, 1)
                self.assertIn("missing ## Typography", result.stdout)

    def test_design_links_reject_invalid_paths_anywhere(self):
        self.write_kit()
        (self.dir / "art").mkdir()
        for dest in ("", " ", "<>", "missing", "art", ".", "/mark.svg", str(self.dir / "mark.svg"),
                     "art/../mark.svg", "%2e%2e/mark.svg", "../private", "//host/file", "file:///mark.svg",
                     "C:/mark.svg", r"..\mark.svg", "mark.svg%00", "?x", "mark.svg/",
                     "\n../outside\n", "missing(a(b)).svg", "missing file.svg"):
            with self.subTest(dest=dest):
                result = self.check_design(DESIGN + f"[valid](mark.svg) [bad]({dest})")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("missing or invalid kit file", result.stdout)

    def test_design_ignores_inline_code_without_hiding_real_assets(self):
        self.write_kit()
        text = "```x``` inline\n" + DESIGN.replace("## Brand assets", "## Brand assets\n```x``` inline")
        result = self.check_design(text + "Write `[label](missing.svg)` or ``[a](missing) `x` here``")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Checked DESIGN.md (v1)", result.stdout)
        result = self.check_design(text.replace("```x``` inline", "```missing.svg``` inline"))
        self.assertIn("missing or invalid kit file 'missing.svg'", result.stdout)

    def test_design_reference_links(self):
        self.write_kit()
        (self.dir / "two words.md").touch()
        text = DESIGN + "[x][y] [local][z]\n   [y]: mark.svg\n[z]: <two words.md>\n[web]: https://example.org"
        result = self.check_design(text)
        self.assertEqual(result.returncode, 0, result.stdout)
        for dest in ("../outside", "missing.svg", "<missing file.md>"):
            with self.subTest(dest=dest):
                result = self.check_design(text.replace("mark.svg", dest))
                self.assertEqual(result.returncode, 1)
                self.assertIn("missing or invalid kit file", result.stdout)

    def test_design_asset_section_allows_non_paths(self):
        self.write_kit()
        tokens = ("<BrandMark />", "https://example.org/x", "http://example.org/x.svg", "mailto:a@b.md",
                  "#mark.svg", "image/svg+xml", "text/css", "light/dark", "@momoi/brand", ".brand-mark",
                  "--brand-mark", "currentColor")
        assets = " ".join(f"`{token}`" for token in tokens)
        result = self.check_design(DESIGN.replace("## Brand assets", "## Brand assets\n" + assets))
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_design_and_kit_errors_are_reported_together(self):
        self.write_kit(skip=("README.md",))
        (self.dir / "broken.svg").symlink_to("missing.svg")
        (self.dir / "loop.svg").symlink_to("loop.svg")
        result = self.check_design(MARKER)
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL: DESIGN.md: missing ## Typography", result.stdout)
        self.assertIn("FAIL: Missing required brand file: README.md", result.stdout)
        for name in ("broken.svg", "loop.svg"):
            self.assertIn(f"FAIL: {name}: cannot read SVG", result.stdout)

    def test_design_asset_path_detection(self):
        self.write_kit()
        (self.dir / "art").mkdir()
        paths = ["art/unknown", "png/missing", "../README.md", "/mark.svg", "art/../mark.svg",
                 "./missing", "~/unknown", "file:missing", r"\\host\share", "C:/missing", r"C:\missing",
                 r"other\..\unknown", "other/../unknown", "image/missing.svg", "absent.svg#mark", "absent.png?size=2"]
        paths += ["missing." + ext for ext in "SVG png jpg jpeg webp ico html md css tsx ts json webmanifest".split()]
        assets = "### Files\n" + " ".join(f"`{path}`" for path in paths)
        result = self.check_design(DESIGN.replace("## Brand assets", "## Brand assets\n" + assets))
        self.assertEqual(result.returncode, 1)
        for path in paths:
            self.assertIn(repr(path), result.stdout)

    def test_design_symlinks_cannot_escape_or_disclose_targets(self):
        self.write_kit()
        with tempfile.TemporaryDirectory() as outside:
            private = Path(outside) / "private.md"
            private.write_text(DESIGN)
            (self.dir / "alias.md").symlink_to(private)
            (self.dir / "art").symlink_to(outside)
            (self.dir / "loop.svg").symlink_to("loop.svg")
            text = DESIGN.replace("## Brand assets", "## Brand assets\n`alias.md` [file](art/private.md) `loop.svg`")
            result = self.check_design(text)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout.count("missing or invalid kit file"), 3)
            self.assertNotIn(outside, result.stdout)
            (self.dir / "loop.svg").unlink()
            guide = self.dir / "DESIGN.md"
            guide.unlink()
            guide.symlink_to(private)
            result = run(self.dir, "--profile", "integrated-initial")
            self.assertEqual(result.returncode, 1)
            self.assertIn("FAIL: DESIGN.md: expected a file inside the brand directory", result.stdout)
            self.assertNotIn(outside, result.stdout + result.stderr)
            self.assertEqual(result.stderr, "")

    def test_design_line_warning_threshold_counts_fenced_lines(self):
        self.write_kit()
        for count in (120, 121):
            text = DESIGN + "~~~\n" + "\n" * (count - len(DESIGN.splitlines()) - 2) + "~~~\n"
            result = self.check_design(text)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual("WARN: DESIGN.md" in result.stdout, count > 120)

    def test_design_byte_limit_precedes_encoding_error(self):
        self.write_kit()
        text = DESIGN + "é" * 100
        result = self.check_design(text + "x" * (65536 - len(text.encode())))
        self.assertEqual(result.returncode, 0, result.stdout)
        guide = self.dir / "DESIGN.md"
        for size, problem in ((65537, "65536 bytes"), (65536, "invalid UTF-8")):
            guide.write_bytes(DESIGN.encode().ljust(size, b"\xff"))
            result = run(self.dir, "--profile", "integrated-initial")
            self.assertEqual(result.returncode, 1)
            self.assertIn(problem, result.stdout)
            self.assertEqual(result.stderr, "")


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
