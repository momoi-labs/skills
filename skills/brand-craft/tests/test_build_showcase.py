import base64
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = SKILL / "scripts" / "build_showcase.py"
EXAMPLE = SKILL / "examples" / "showcase"


def run(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def payload(html):
    start = html.index('<script type="application/json" id="payload">') + len('<script type="application/json" id="payload">')
    return json.loads(html[start : html.index("</script>", start)])


class Example(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shared = tempfile.TemporaryDirectory()
        cls.source = Path(cls.shared.name) / "study"
        shutil.copytree(EXAMPLE, cls.source, ignore=shutil.ignore_patterns("fonts", "scenes", "screens"))
        subprocess.run([sys.executable, "-I", str(cls.source / "make_assets.py"), "--out", str(cls.source)], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.shared.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.study = self.dir / "study"
        shutil.copytree(self.source, self.study)
        self.out = self.dir / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def test_builds_offline_gallery_with_retired_entry_excluded(self):
        result = run(self.study / "showcase.json", "--out", self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        html = (self.out / "index.html").read_text()
        data = payload(html)
        self.assertEqual([e["id"] for e in data["entries"]], ["now", "A", "B", "C", "D", "E", "F"])
        self.assertEqual(data["retired"], ["old"])
        self.assertNotIn("http://", html.replace("http://www.w3.org", ""))
        self.assertIn("default-src 'none'", html)
        self.assertIn("GAP: fonts[0].file: missing file", result.stdout)
        self.assertIn("INCOMPLETE", result.stdout)

    def test_only_approved_entry_gets_cleared_kit(self):
        run(self.study / "showcase.json", "--out", self.out)
        kits = sorted(p.name for p in (self.out / "downloads").iterdir())
        self.assertEqual(kits, ["a-media-kit.zip"])
        with zipfile.ZipFile(self.out / "downloads" / "a-media-kit.zip") as zf:
            names = set(zf.namelist())
        self.assertTrue({"logo/a-mark.svg", "logo/a-lockup.svg", "photos/wall.png", "CREDITS.txt"} <= names)
        self.assertFalse(any(n.startswith("logo/b-") for n in names))
        data = payload((self.out / "index.html").read_text())
        self.assertEqual([e["id"] for e in data["entries"] if e["kit"]], ["A"])

    def test_require_complete_fails_on_gaps(self):
        self.assertEqual(run(self.study / "showcase.json", "--out", self.out, "--require-complete").returncode, 1)

    def test_broad_study_logs_directions_and_passes(self):
        result = run(self.study / "showcase.json", "--out", self.out, "--broad")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("DIRECTION C: concept=character silhouette=round face font=bricolage", result.stdout)

    def test_broad_study_rejects_six_cosmetic_variants(self):
        data = json.loads((self.study / "showcase.json").read_text())
        base = data["entries"][1]
        data["entries"] = [dict(base, id=f"V{i}", approved=False) for i in range(6)]
        (self.study / "cosmetic.json").write_text(json.dumps(data))
        result = run(self.study / "cosmetic.json", "--out", self.out, "--broad")
        self.assertEqual(result.returncode, 1)
        self.assertIn("at least 4 of the 5 concept types", result.stdout)
        self.assertIn("V0 and V1 share concept, silhouette and font", result.stdout)

    def test_broad_counts_font_families_not_ids(self):
        data = json.loads((self.study / "showcase.json").read_text())
        for f in data["fonts"]:
            f["family"] = "Same Sans"
        (self.study / "fam.json").write_text(json.dumps(data))
        result = run(self.study / "fam.json", "--out", self.out, "--broad")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("4 distinct primary font families, found 1", result.stdout)

    def test_broad_rejects_identical_artwork(self):
        art = self.study / "art"
        (art / "spaced.svg").write_text((art / "a-mark.svg").read_text().replace("><", ">\n  <").replace(" ", "  "))
        data = json.loads((self.study / "showcase.json").read_text())
        data["entries"][2]["art"]["mark"] = "art/a-mark.svg"
        data["entries"][3]["art"]["mark"] = "art/spaced.svg"
        (self.study / "same.json").write_text(json.dumps(data))
        result = run(self.study / "same.json", "--out", self.out, "--broad")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("A and B use identical mark artwork", result.stdout)
        self.assertIn("A and C use identical mark artwork", result.stdout)
        self.assertIn("B and C use identical mark artwork", result.stdout)

    def test_flags_need_real_booleans(self):
        data = json.loads((self.study / "showcase.json").read_text())
        data["entries"][1]["approved"] = "false"
        (self.study / "str.json").write_text(json.dumps(data))
        result = run(self.study / "str.json", "--out", self.out)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("entries[1].approved: expected true or false", result.stderr)
        data["entries"][1]["approved"] = True
        data["scenes"][0]["cleared"] = "false"
        (self.study / "str.json").write_text(json.dumps(data))
        result = run(self.study / "str.json", "--out", self.out)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("scenes[0].cleared: expected true or false", result.stderr)
        self.assertFalse((self.out / "downloads").exists())

    def test_withdrawn_approval_removes_generated_archive(self):
        self.assertEqual(run(self.study / "showcase.json", "--out", self.out).returncode, 0)
        downloads = self.out / "downloads"
        (downloads / "notes.txt").write_text("user file")
        with zipfile.ZipFile(downloads / "z-media-kit.zip", "w") as zf:
            zf.writestr("x.txt", "user archive")
        data = json.loads((self.study / "showcase.json").read_text())
        data["entries"][1]["approved"] = False
        (self.study / "none.json").write_text(json.dumps(data))
        result = run(self.study / "none.json", "--out", self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(p.name for p in downloads.iterdir()), ["notes.txt", "z-media-kit.zip"])
        self.assertEqual([e["id"] for e in payload((self.out / "index.html").read_text())["entries"] if e["kit"]], [])

    def test_no_current_and_single_entry(self):
        data = json.loads((self.study / "showcase.json").read_text())
        data["entries"] = [data["entries"][2]]
        (self.study / "one.json").write_text(json.dumps(data))
        result = run(self.study / "one.json", "--out", self.out, "--views", "overview,sizes")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = payload((self.out / "index.html").read_text())
        self.assertEqual(out["views"], ["overview", "sizes"])
        self.assertFalse(any(e["status"] == "current" for e in out["entries"]))

    def test_kit_cannot_export_uncleared_photo(self):
        data = json.loads((self.study / "showcase.json").read_text())
        data["scenes"][0]["cleared"] = False
        shutil.copy(self.study / "scenes" / "wall.png", self.study / "art" / "texture.png")
        (self.study / "art" / "linked.png").symlink_to("../scenes/wall.png")
        for kit in (["scenes/wall.png"], ["art/linked.png"], ["art/texture.png"]):
            data["entries"][1]["kit"] = kit
            (self.study / "leak.json").write_text(json.dumps(data))
            result = run(self.study / "leak.json", "--out", self.out)
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("scene wall, whose rights are not cleared", result.stderr)
            self.assertFalse((self.out / "downloads" / "a-media-kit.zip").exists())

    def test_cleared_scene_cannot_reuse_uncleared_photo(self):
        data = json.loads((self.study / "showcase.json").read_text())
        data["scenes"][0]["cleared"] = False
        shutil.copy(self.study / "scenes" / "wall.png", self.study / "scenes" / "copy.png")
        (self.study / "scenes" / "linked.png").symlink_to("wall.png")
        for photo in ("scenes/wall.png", "scenes/copy.png", "scenes/linked.png", "scenes/sign-occlusion.png"):
            data["scenes"][1]["photo"] = photo
            data["scenes"][2]["cleared"] = photo != "scenes/sign-occlusion.png"
            (self.study / "reuse.json").write_text(json.dumps(data))
            result = run(self.study / "reuse.json", "--out", self.out)
            self.assertEqual(result.returncode, 2, photo + result.stdout)
            self.assertIn("whose rights are not cleared", result.stderr)
            self.assertFalse((self.out / "downloads").exists())

    def test_unmarked_archive_with_same_name_is_kept(self):
        downloads = self.out / "downloads"
        downloads.mkdir(parents=True)
        with zipfile.ZipFile(downloads / "a-media-kit.zip", "w") as zf:
            zf.writestr("mine.txt", "user archive")
        before = (downloads / "a-media-kit.zip").read_bytes()
        result = run(self.study / "showcase.json", "--out", self.out)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("was not made by this builder", result.stderr)
        self.assertEqual((downloads / "a-media-kit.zip").read_bytes(), before)
        self.assertEqual(run(self.study / "showcase.json", "--out", self.dir / "fresh").returncode, 0)
        self.assertEqual(run(self.study / "showcase.json", "--out", self.dir / "fresh").returncode, 0)

    def test_broad_rejects_undeclared_fonts(self):
        data = json.loads((self.study / "showcase.json").read_text())
        data["fonts"] = []
        (self.study / "nofonts.json").write_text(json.dumps(data))
        result = run(self.study / "nofonts.json", "--out", self.out, "--broad")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL: B: font 'plexmono' is not declared in fonts", result.stdout)
        self.assertIn("4 distinct primary font families, found 0", result.stdout)
        result = run(self.study / "nofonts.json", "--out", self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("GAP: entries[2] (B): font 'plexmono' is not listed in fonts", result.stdout)

    def test_scene_blend_applies_to_plane(self):
        run(self.study / "showcase.json", "--out", self.out)
        html = (self.out / "index.html").read_text()
        self.assertIn("pl.style.mixBlendMode=s.blend", html)
        self.assertNotIn("i.style.mixBlendMode", html)

    def test_two_approved_entries_are_rejected(self):
        data = json.loads((self.study / "showcase.json").read_text())
        data["entries"][2]["approved"] = True
        (self.study / "two.json").write_text(json.dumps(data))
        result = run(self.study / "two.json", "--out", self.out)
        self.assertEqual(result.returncode, 2)
        self.assertIn("only one entry can be approved", result.stderr)

    def assert_kit_rejected(self, data, needle):
        self.assertEqual(run(self.study / "showcase.json", "--out", self.out).returncode, 0)
        kit = self.out / "downloads" / "a-media-kit.zip"
        before = kit.read_bytes()
        (self.study / "clash.json").write_text(json.dumps(data))
        result = run(self.study / "clash.json", "--out", self.out)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(needle, result.stderr)
        self.assertEqual(kit.read_bytes(), before)

    def test_kit_rejects_photos_with_one_name(self):
        data = json.loads((self.study / "showcase.json").read_text())
        for folder, source in (("a", "wall.png"), ("b", "card.png")):
            (self.study / folder).mkdir()
            shutil.copy(self.study / "scenes" / source, self.study / folder / "wall.png")
        data["scenes"][0]["photo"] = "a/wall.png"
        data["scenes"][1]["photo"] = "b/wall.png"
        self.assert_kit_rejected(data, "scenes[1].photo and scenes[0].photo: both files become 'photos/wall.png'")

    def test_kit_rejects_names_that_differ_only_in_case(self):
        data = json.loads((self.study / "showcase.json").read_text())
        shutil.copy(self.study / "scenes" / "card.png", self.study / "scenes" / "Wall.png")
        data["scenes"][1]["photo"] = "scenes/Wall.png"
        self.assert_kit_rejected(data, "scenes[1].photo and scenes[0].photo: both files become 'photos/wall.png'")

    def test_kit_rejects_extra_files_with_one_name(self):
        data = json.loads((self.study / "showcase.json").read_text())
        for folder in ("x", "y"):
            (self.study / folder).mkdir()
            (self.study / folder / "notes.txt").write_text(f"notes from {folder}")
        data["entries"][1]["kit"] = ["x/notes.txt", "y/notes.txt"]
        self.assert_kit_rejected(data, "entries[1].kit[1] and entries[1].kit[0]: both files become 'kit/notes.txt'")

    def test_kit_rejects_logo_files_with_one_name(self):
        data = json.loads((self.study / "showcase.json").read_text())
        (self.study / "mono").mkdir()
        shutil.copy(self.study / "art" / "b-mark.svg", self.study / "mono" / "a-mark.svg")
        data["entries"][1]["art"]["mark_mono"] = "mono/a-mark.svg"
        self.assert_kit_rejected(data, "entries[1].art.mark_mono and entries[1].art.mark: both files become 'logo/a-mark.svg'")

    def test_kit_rejects_backslash_in_file_name(self):
        data = json.loads((self.study / "showcase.json").read_text())
        (self.study / "..\\..\\notes.txt").write_text("notes")
        (self.study / "notes.txt").symlink_to("..\\..\\notes.txt")
        data["entries"][1]["kit"] = ["notes.txt"]
        self.assert_kit_rejected(data, "is not valid on Windows")

    def test_kit_rejects_names_invalid_on_windows(self):
        for name in ("Wall?.txt", "CON.txt", "com1.md", "ab:c.txt", 'a"b.txt', "a|b.txt", "tab\x01.txt"):
            data = json.loads((self.study / "showcase.json").read_text())
            (self.study / name).write_text("notes")
            data["entries"][1]["kit"] = [name]
            with self.subTest(name=name):
                self.assert_kit_rejected(data, "is not valid on Windows")

    def test_blank_credit_or_license_keeps_photo_out_of_kit(self):
        for key, value, gap in (("license", "   ", "photo rights not recorded"), ("credit", None, "photo credit not recorded"), ("credit", " ", "photo credit not recorded")):
            data = json.loads((self.study / "showcase.json").read_text())
            if value is None:
                del data["scenes"][0][key]
            else:
                data["scenes"][0][key] = value
            (self.study / "blank.json").write_text(json.dumps(data))
            with self.subTest(key=key, value=value):
                result = run(self.study / "blank.json", "--out", self.out)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"GAP: scenes[0] (wall): {gap}, preview only", result.stdout)
                with zipfile.ZipFile(self.out / "downloads" / "a-media-kit.zip") as zf:
                    self.assertNotIn("photos/wall.png", zf.namelist())
                    self.assertIn("Excluded scene wall", zf.read("CREDITS.txt").decode())

    def test_kit_rejects_same_photo_bytes_with_two_credits(self):
        data = json.loads((self.study / "showcase.json").read_text())
        shutil.copy(self.study / "scenes" / "wall.png", self.study / "scenes" / "wall-copy.png")
        data["scenes"][1]["photo"] = "scenes/wall-copy.png"
        data["scenes"][1]["license"] = "All rights reserved"
        self.assert_kit_rejected(data, "scenes[1].photo: 'photos/wall-copy.png' has the same content as the photo of scenes[0].photo with a different credit or license")

    def test_output_symlinks_are_refused(self):
        outside = Path(tempfile.mkdtemp(dir=self.dir))
        victim = outside / "victim.html"
        victim.write_text("keep")
        self.out.mkdir()
        (self.out / "index.html").symlink_to(victim)
        result = run(self.study / "showcase.json", "--out", self.out)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("is a symbolic link", result.stderr)
        self.assertEqual(victim.read_text(), "keep")
        self.assertEqual(list(outside.iterdir()), [victim])
        (self.out / "index.html").unlink()
        (self.out / "downloads").symlink_to(outside, target_is_directory=True)
        result = run(self.study / "showcase.json", "--out", self.out)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("is a symbolic link", result.stderr)
        self.assertEqual(list(outside.iterdir()), [victim])
        self.assertFalse((self.out / "index.html").exists())
        self.assertEqual(run(self.study / "showcase.json", "--out", self.dir / "other").returncode, 0)
        shutil.move(self.dir / "other" / "downloads" / "a-media-kit.zip", outside / "a-media-kit.zip")
        data = json.loads((self.study / "showcase.json").read_text())
        data["entries"][1]["approved"] = False
        (self.study / "none.json").write_text(json.dumps(data))
        result = run(self.study / "none.json", "--out", self.out)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertTrue((outside / "a-media-kit.zip").exists())

    def test_broad_ignores_color_when_comparing_artwork(self):
        art = self.study / "art"
        (art / "recolor.svg").write_text((art / "a-mark.svg").read_text().replace("#1f6f5c", "RGB(200, 30, 30)"))
        (art / "named.svg").write_text((art / "a-mark.svg").read_text().replace('fill="#1f6f5c"', "fill='navy'"))
        data = json.loads((self.study / "showcase.json").read_text())
        data["entries"][2]["art"]["mark"] = "art/recolor.svg"
        data["entries"][3]["art"]["mark"] = "art/named.svg"
        (self.study / "recolor.json").write_text(json.dumps(data))
        result = run(self.study / "recolor.json", "--out", self.out, "--broad")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("A and B use identical mark artwork", result.stdout)
        self.assertIn("A and C use identical mark artwork", result.stdout)

    def test_broad_compares_geometry_not_presentation(self):
        art = self.study / "art"
        mark = (art / "a-mark.svg").read_text()
        variants = {
            "styled.svg": mark.replace('fill="#1f6f5c"', 'class="m" style="fill: rgb(200, 30, 30)"').replace("><path", "><style>.m{fill:rgb(10,20,30)}</style><path"),
            "stroked.svg": mark.replace('fill="#1f6f5c"', 'fill="none" stroke="#000" stroke-width="9"'),
            "sized.svg": mark.replace('viewBox="0 0 100 100"', 'width="512" height="512" viewBox="0 0 100.0 100"').replace("M20 8h22", "M 20,8 h 22.0"),
        }
        data = json.loads((self.study / "showcase.json").read_text())
        for i, (name, svg) in enumerate(variants.items()):
            (art / name).write_text(svg)
            data["entries"][2 + i]["art"]["mark"] = f"art/{name}"
        (self.study / "cosmetic-art.json").write_text(json.dumps(data))
        result = run(self.study / "cosmetic-art.json", "--out", self.out, "--broad")
        self.assertEqual(result.returncode, 1, result.stdout)
        for other in ("B", "C", "D"):
            self.assertIn(f"A and {other} use identical mark artwork", result.stdout)
        self.assertNotIn("E use identical", result.stdout)
        self.assertNotIn("F use identical", result.stdout)

    def broad_with_marks(self, marks):
        data = json.loads((self.study / "showcase.json").read_text())
        for i, svg in enumerate(marks):
            (self.study / "art" / f"m{i}.svg").write_text(svg)
            data["entries"][1 + i]["art"]["mark"] = f"art/m{i}.svg"
        (self.study / "marks.json").write_text(json.dumps(data))
        return run(self.study / "marks.json", "--out", self.out, "--broad")

    def test_broad_resolves_use_references(self):
        defs = '<defs><circle id="o" cx="50" cy="50" r="40"/><rect id="s" x="10" y="10" width="80" height="80"/></defs>'
        head = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 100 100">'
        result = self.broad_with_marks([f'{head}{defs}<use href="#o"/></svg>', f'{head}{defs}<use xlink:href="#s"/></svg>'])
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("use identical mark artwork", result.stdout)

    def test_broad_normalizes_scaled_viewbox(self):
        a = (self.study / "art" / "a-mark.svg").read_text()
        now = (self.study / "art" / "current-mark.svg").read_text()
        result = self.broad_with_marks([
            a,
            a.replace('viewBox="0 0 100 100"', 'viewBox="0 0 200 200"').replace("M20 8h22v62h38v22H20z", "M40 16h44v124h76v44H40z"),
            now,
            now.replace('viewBox="0 0 100 100"', 'viewBox="0 0 200 200"')
            .replace("M50 8a42 42 0 1 1 0 84a42 42 0 1 1 0-84zm0 18a24 24 0 1 0 0 48a24 24 0 1 0 0-48z", "M100 16a84 84 0 1 1 0 168a84 84 0 1 1 0-168zm0 36a48 48 0 1 0 0 96a48 48 0 1 0 0-96z")
            .replace('cx="50" cy="50" r="9"', 'cx="100" cy="100" r="18"'),
        ])
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("A and B use identical mark artwork", result.stdout)
        self.assertIn("C and D use identical mark artwork", result.stdout)
        self.assertEqual(result.stdout.count("use identical mark artwork"), 2, result.stdout)

    def test_broad_normalizes_translated_viewbox(self):
        a = (self.study / "art" / "a-mark.svg").read_text()
        now = (self.study / "art" / "current-mark.svg").read_text()
        result = self.broad_with_marks([
            a,
            a.replace('viewBox="0 0 100 100"', 'viewBox="-50 -50 100 100"').replace("M20 8h22v62h38v22H20z", "M-30 -42h22v62h38v22H-30z"),
            now,
            now.replace('viewBox="0 0 100 100"', 'viewBox="50 50 100 100"').replace("M50 8a42", "M100 58a42").replace('cx="50" cy="50"', 'cx="100" cy="100"'),
        ])
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("A and B use identical mark artwork", result.stdout)
        self.assertIn("C and D use identical mark artwork", result.stdout)
        self.assertEqual(result.stdout.count("use identical mark artwork"), 2, result.stdout)

    def test_broad_treats_leading_relative_move_as_absolute(self):
        head = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="{}"><path d="{}"/></svg>'
        result = self.broad_with_marks([
            head.format("0 0 96 96", "m18 24 h60 v40 h-60 z"),
            head.format("38 -14 96 96", "m56 10 h60 v40 h-60 z"),
        ])
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("A and B use identical mark artwork", result.stdout)

    def test_broad_keeps_implicit_lines_after_move_relative(self):
        head = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96"><path d="{}"/></svg>'
        result = self.broad_with_marks([head.format("m18 24 60 0 0 40 z"), head.format("M18 24 60 0 0 40 z")])
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("use identical mark artwork", result.stdout)

    def test_broad_counts_one_font_file_once(self):
        data = json.loads((self.study / "showcase.json").read_text())
        for f in data["fonts"]:
            f["file"] = "fonts/Fraunces.ttf"
        (self.study / "onefile.json").write_text(json.dumps(data))
        result = run(self.study / "onefile.json", "--out", self.out, "--broad")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("4 distinct primary font families, found 1", result.stdout)
        for f in data["fonts"]:
            del f["family"]
        (self.study / "onefile.json").write_text(json.dumps(data))
        result = run(self.study / "onefile.json", "--out", self.out, "--broad")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL: fonts[0] (fraunces): family name missing", result.stdout)
        self.assertIn("4 distinct primary font families, found 0", result.stdout)

    def test_kit_rejects_one_photo_with_two_credits(self):
        data = json.loads((self.study / "showcase.json").read_text())
        data["scenes"][1]["photo"] = "scenes/wall.png"
        data["scenes"][1]["license"] = "All rights reserved"
        self.assert_kit_rejected(data, "scenes[1].photo: 'photos/wall.png' is also the photo of scenes[0].photo with a different credit or license")

    def test_shared_photo_is_one_member_and_credits_match_archive(self):
        data = json.loads((self.study / "showcase.json").read_text())
        shutil.copy(self.study / "scenes" / "wall.png", self.study / "art" / "wall.png")
        data["scenes"][1]["photo"] = "scenes/wall.png"
        data["scenes"][2]["photo"] = "art/wall.png"
        (self.study / "shared.json").write_text(json.dumps(data))
        result = run(self.study / "shared.json", "--out", self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        with zipfile.ZipFile(self.out / "downloads" / "a-media-kit.zip") as zf:
            names = zf.namelist()
            credits = zf.read("CREDITS.txt").decode()
            self.assertEqual(len(names), len(set(names)))
            listed = [line.split(":")[0] for line in credits.splitlines() if line.startswith("photos/")]
            self.assertEqual(listed, ["photos/wall.png"])
            self.assertEqual(zf.read("photos/wall.png"), (self.study / "scenes" / "wall.png").read_bytes())
        kit = payload((self.out / "index.html").read_text())["entries"][1]["kit"][0]["files"]
        self.assertEqual(sorted(names), kit)


class Safety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "ok.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><path d="M0 0h10v10H0z"/></svg>')

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, mark="ok.svg", name="Safe", raw=None):
        study = self.dir / "s.json"
        study.write_text(raw if raw is not None else json.dumps({"entries": [{"id": "A", "name": name, "art": {"mark": mark}}]}))
        return run(study, "--out", self.dir / "out")

    def svg(self, body):
        (self.dir / "bad.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10">{body}</svg>')
        return self.build("bad.svg")

    def assert_rejected(self, result, needle):
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(needle, result.stderr)

    def test_path_traversal_and_absolute_paths(self):
        self.assert_rejected(self.build("../ok.svg"), "must stay inside the study folder")
        self.assert_rejected(self.build("/etc/hostname"), "absolute or Windows paths are not allowed")
        self.assert_rejected(self.build("C:/x.svg"), "absolute or Windows paths are not allowed")

    def test_symlink_escape(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        target = Path(outside.name) / "x.svg"
        target.write_text((self.dir / "ok.svg").read_text())
        (self.dir / "link.svg").symlink_to(target)
        self.assert_rejected(self.build("link.svg"), "resolves outside the study folder")

    def test_active_svg_content(self):
        self.assert_rejected(self.svg('<path onload="alert(1)" d="M0 0"/>'), "event attribute 'onload'")
        self.assert_rejected(self.svg("<script>alert(1)</script>"), "<script>")
        self.assert_rejected(self.svg("<foreignObject><div/></foreignObject>"), "<foreignobject>")
        self.assert_rejected(self.svg('<use href="https://example.com/a.svg#x"/>'), "external reference")
        self.assert_rejected(self.svg('<use xlink:href="file:///etc/passwd"/>'), "external reference")
        self.assert_rejected(self.svg('<rect fill="url(https://example.com/p)" width="1" height="1"/>'), "external or scripted value")
        self.assert_rejected(self.svg("<style>@import url(https://example.com/a.css);</style>"), "external reference in <style>")

    def test_css_escapes_are_rejected(self):
        self.assert_rejected(self.svg("<style>.a{fill:u\\72l(https://example.com/p)}</style>"), "backslash in <style>")
        self.assert_rejected(self.svg('<rect style="fill:\\75rl(https://example.com/p)" width="1" height="1"/>'), "backslash in attribute 'style'")
        self.assert_rejected(self.svg('<rect fill="u\\72l(https://example.com/p)" width="1" height="1"/>'), "backslash in attribute 'fill'")

    def test_require_complete_flags_fallbacks_and_empty_sections(self):
        (self.dir / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        study = self.dir / "s.json"
        scene = {"id": "wall", "photo": "photo.png", "size": [10, 10], "quad": [[0, 0], [1, 0], [1, 1], [0, 1]], "art": "lockup", "credit": "me", "license": "CC0"}
        study.write_text(json.dumps({"scenes": [scene], "entries": [{"id": "A", "art": {"mark": "ok.svg"}}]}))
        result = run(study, "--out", self.dir / "out", "--views", "overview,photos", "--require-complete")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("GAP: A: scene wall asks for the lockup artwork, which is missing", result.stdout)
        study.write_text(json.dumps({"entries": [{"id": "A", "art": {"mark": "ok.svg"}}]}))
        result = run(study, "--out", self.dir / "out", "--require-complete")
        self.assertEqual(result.returncode, 1, result.stdout)
        for gap in ("photos view: the study has no scenes", "type view: the study has no fonts", "product view: the study has no screens"):
            self.assertIn(f"GAP: {gap}", result.stdout)
        result = run(study, "--out", self.dir / "out", "--views", "overview,sizes", "--require-complete")
        self.assertEqual(result.returncode, 0, result.stdout)

    def kit_build(self, *files):
        study = self.dir / "s.json"
        study.write_text(json.dumps({"entries": [{"id": "A", "approved": True, "art": {"mark": "ok.svg"}, "kit": list(files)}]}))
        return run(study, "--out", self.dir / "out")

    def test_kit_rejects_active_files(self):
        (self.dir / "page.html").write_text("<script>alert(1)</script>")
        self.assert_rejected(self.kit_build("page.html"), "kit files must be")
        (self.dir / "evil.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><script>alert(1)</script></svg>')
        self.assert_rejected(self.kit_build("evil.svg"), "<script>")
        (self.dir / "fake.png").write_text("<html><script>alert(1)</script></html>")
        self.assert_rejected(self.kit_build("fake.png"), "does not match its '.png' type")
        self.assertFalse((self.dir / "out" / "downloads").exists())

    def test_processing_instructions_and_declaration(self):
        self.assert_rejected(self.build_raw_svg('<?xml version="1.0"?><?xml-stylesheet href="https://example.com/a.css"?>'), "processing instructions")
        self.assert_rejected(self.build_raw_svg('<?xml version="1.0"?><!DOCTYPE svg>'), "DOCTYPE")
        result = self.build_raw_svg('<?xml version="1.0" encoding="UTF-8"?>\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        uri = payload((self.dir / "out" / "index.html").read_text())["entries"][0]["art"]["mark"]
        self.assertTrue(base64.b64decode(uri.split(",", 1)[1]).startswith(b"<svg"))
        study = self.dir / "s.json"
        study.write_text(json.dumps({"entries": [{"id": "A", "approved": True, "art": {"mark": "pi.svg"}, "kit": ["pi.svg"]}]}))
        self.assertEqual(run(study, "--out", self.dir / "out").returncode, 0)
        with zipfile.ZipFile(self.dir / "out" / "downloads" / "a-media-kit.zip") as zf:
            self.assertTrue(zf.read("logo/pi.svg").startswith(b"<svg"))
            self.assertTrue(zf.read("kit/pi.svg").startswith(b"<svg"))

    def build_raw_svg(self, prolog):
        (self.dir / "pi.svg").write_text(prolog + (self.dir / "ok.svg").read_text())
        return self.build("pi.svg")

    def test_font_without_file_is_a_gap(self):
        study = self.dir / "s.json"
        study.write_text(json.dumps({"fonts": [{"id": "x", "family": "X", "license": "OFL", "source": "local"}], "entries": [{"id": "A", "font": "x", "art": {"mark": "ok.svg"}}]}))
        result = run(study, "--out", self.dir / "out", "--require-complete")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("GAP: fonts[0].file (x): no font file", result.stdout)

    def test_wrong_types_report_the_field(self):
        cases = [
            ({"entries": [1]}, "entries[0]: expected an object"),
            ({"entries": {"id": "A"}}, "entries: expected a list"),
            ({"fonts": "x", "entries": [{"id": "A"}]}, "fonts: expected a list"),
            ({"entries": [{"id": "A", "art": ["ok.svg"]}]}, "entries[0].art: expected an object"),
            ({"entries": [{"id": "A", "captures": ["x"]}]}, "entries[0].captures: expected an object"),
            ({"entries": [{"id": "A", "kit": "x.svg"}]}, "entries[0].kit: expected a list"),
            ({"entries": [{"id": "A", "font": ["x"]}]}, "entries[0].font: expected text"),
            ({"labels": [], "entries": [{"id": "A"}]}, "labels: expected an object"),
            ({"scenes": [{"id": "s", "quad": [[0, 0], [1, 0], [1, 1], [0, 1]], "size": [1, 1], "plane": 5}], "entries": [{"id": "A"}]}, "scenes[0].plane: expected"),
        ]
        for raw, needle in cases:
            self.assert_rejected(self.build(raw=json.dumps(raw)), needle)
        study = self.dir / "s.json"
        study.write_text(json.dumps({"entries": [1]}))
        result = run(study, "--out", self.dir / "out", "--broad")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("entries[0]: expected an object", result.stderr)

    def test_malformed_input(self):
        self.assert_rejected(self.build(raw="{not json"), "malformed JSON")
        self.assert_rejected(self.build(raw="[]"), "top level must be an object")
        self.assert_rejected(self.build(raw=json.dumps({"entries": [{"id": "../x"}]})), "ids use")
        (self.dir / "broken.svg").write_text("<svg")
        self.assert_rejected(self.build("broken.svg"), "SVG parse error")

    def test_supplied_text_is_escaped(self):
        result = self.build(name='</script><script>alert(1)</script><img src=x onerror=alert(2)>')
        self.assertEqual(result.returncode, 0, result.stderr)
        html = (self.dir / "out" / "index.html").read_text()
        self.assertNotIn("<script>alert", html)
        self.assertNotIn("<img src=x", html)
        self.assertEqual(payload(html)["entries"][0]["name"][:9], "</script>")


if __name__ == "__main__":
    unittest.main()
