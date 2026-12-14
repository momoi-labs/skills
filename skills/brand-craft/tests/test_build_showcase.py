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

    def test_no_current_and_single_entry(self):
        data = json.loads((self.study / "showcase.json").read_text())
        data["entries"] = [data["entries"][2]]
        (self.study / "one.json").write_text(json.dumps(data))
        result = run(self.study / "one.json", "--out", self.out, "--views", "overview,sizes")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = payload((self.out / "index.html").read_text())
        self.assertEqual(out["views"], ["overview", "sizes"])
        self.assertFalse(any(e["status"] == "current" for e in out["entries"]))

    def test_two_approved_entries_are_rejected(self):
        data = json.loads((self.study / "showcase.json").read_text())
        data["entries"][2]["approved"] = True
        (self.study / "two.json").write_text(json.dumps(data))
        result = run(self.study / "two.json", "--out", self.out)
        self.assertEqual(result.returncode, 2)
        self.assertIn("only one entry can be approved", result.stderr)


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
