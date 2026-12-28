import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.validate_skills import MARKETPLACES, ROOT, validate


class RepositoryTest(unittest.TestCase):
    def test_repository_in_isolated_mode(self):
        with tempfile.TemporaryDirectory() as cwd:
            result = subprocess.run(
                [sys.executable, "-I", ROOT / "scripts/validate_skills.py"],
                cwd=cwd, text=True, capture_output=True
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("passed", result.stdout)


class ValidatorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "repo"
        self.skill = self.root / "skills/brand-craft/SKILL.md"
        self.other = self.root / "skills/other/SKILL.md"
        for path in (self.skill, self.other):
            path.parent.mkdir(parents=True)
            path.write_text(f"---\nname: {path.parent.name}\ndescription: Test\n---\n")
        self.doc = self.skill.parent / "references/guide.md"
        self.doc.parent.mkdir()
        self.plugins = [{"name": "workflow", "version": "1.0.0",
                         "skills": ["./skills/brand-craft", "./skills/other"]}]
        for name in MARKETPLACES:
            self.manifest(name)

    def manifest(self, name):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"plugins": self.plugins}))

    def reject(self, message):
        errors = validate(self.root)
        self.assertIn(message, "\n".join(errors), errors)

    def test_quoted_and_folded_yaml(self):
        self.skill.write_text(
            "---\nname: 'brand-craft' # ID\ndescription: >-\n  Choose a\n  brand.\n"
            "allowed-tools:\n  - Bash(git status *)\n  - Bash(git diff *)\n---\n"
            "Bash(git *) in prose is not permission.\n"
        )
        self.other.write_text('---\nname: "other"\ndescription: "A # and a colon: ok"\n---\n')
        self.assertEqual(validate(self.root), [])

    def test_missing_skill_and_frontmatter(self):
        self.skill.unlink()
        self.reject("missing SKILL.md")
        for text in ("", "# Test", "---\nname: brand-craft\n", "---\ninvalid\n---"):
            with self.subTest(text=text):
                self.skill.write_text(text)
                self.reject("frontmatter")

    def test_missing_wrong_duplicate_names(self):
        for name in ("", "wrong", "other"):
            with self.subTest(name=name):
                self.skill.write_text(f"---\nname: {name}\ndescription: test\n---")
                self.reject("name must match")
        self.reject("duplicate skill name")
        self.skill.write_text("---\nname: other\nname: brand-craft\ndescription: test\n---")
        self.reject("duplicate frontmatter field")

    def test_missing_or_empty_description(self):
        for field in ("", "description:", "description:   # note", 'description: "   "',
                      "description: ''", "description: |-\n  ", "description: >"):
            with self.subTest(field=field):
                self.skill.write_text(f"---\nname: brand-craft\n{field}\n---")
                self.reject("empty description")
        for value in ("null", "[]", "{}", "false", '"unterminated'):
            with self.subTest(value=value):
                self.skill.write_text(f"---\nname: brand-craft\ndescription: {value}\n---")
                self.assertTrue(validate(self.root))

    def test_missing_or_malformed_manifest(self):
        path = self.root / MARKETPLACES[0]
        path.unlink()
        self.reject(MARKETPLACES[0])
        for data in ("{", "[]", "{}", '{"plugins":[null]}', '{"plugins":[{}]}'):
            with self.subTest(data=data):
                path.write_text(data)
                self.reject(MARKETPLACES[0])

    def test_manifest_version_and_group_drift(self):
        plugin = self.plugins[0]
        plugin["version"] = "2.0.0"
        self.manifest(MARKETPLACES[0])
        self.reject("versions or skill lists differ")
        plugin["version"] = "1.0.0"
        plugin["skills"].reverse()
        self.manifest(MARKETPLACES[0])
        self.reject("versions or skill lists differ")
        self.plugins.append({"name": "other", "version": "1.0.0",
                             "skills": [plugin["skills"].pop()]})
        self.manifest(MARKETPLACES[0])
        self.reject("versions or skill lists differ")
        del plugin["version"]
        self.manifest(MARKETPLACES[0])
        self.reject("missing plugin name or version")

    def test_duplicate_skills_across_plugins_and_within_plugin(self):
        self.plugins.append({"name": "more", "version": "1", "skills": ["./skills/other"]})
        self.manifest(MARKETPLACES[1])
        self.reject("duplicate skill")
        self.plugins.pop()
        self.plugins[0]["skills"].append("./skills/other")
        self.manifest(MARKETPLACES[1])
        self.reject("duplicate skill")
        self.plugins[0]["skills"].pop()
        self.plugins.append(self.plugins[0])
        self.manifest(MARKETPLACES[1])
        self.reject("duplicate plugin")

    def test_both_manifests_must_match_disk(self):
        self.plugins[0]["skills"].pop()
        for name in MARKETPLACES:
            self.manifest(name)
        self.reject("skill list differs from disk")
        self.plugins[0]["skills"].append("./skills/missing")
        for name in MARKETPLACES:
            self.manifest(name)
        self.reject("./skills/missing")

    def test_links_across_skills_and_fenced_examples(self):
        (self.doc.parent / "two words (test).md").touch()
        self.doc.write_text(
            '[other](../../other/SKILL.md#heading "Title") [local](../SKILL.md?raw=1)\n'
            "[image](two%20words%20(test).md) [link](<two words (test).md>)\n"
            "[web](https://example.org/f) [web](http://example.org/) [here](#top)\n"
            "[email](mailto:a@example.org) `[inline](missing)`\n"
            "````md\n[missing](foo)\n```\n[missing](bar)\n````\n"
            "  ~~~example\n![missing](missing.png)\n  ~~~\n"
            "[ref]: ../../other/SKILL.md\n"
        )
        self.assertEqual(validate(self.root), [])

    def test_in_repository_symlink(self):
        target = self.root / "approved.txt"
        target.touch()
        (self.doc.parent / "alias").symlink_to(target)
        self.doc.write_text("[link](alias)")
        self.assertEqual(validate(self.root), [])

    def test_broken_relative_links(self):
        for link in ("[x](missing)", "[x](../../other/missing.md#top)", "![a](photo.jpg)",
                     "[x][ref]\n[ref]: nope.md", "[x](<absent file>)", "~~~\n~~~\n[x](gone)"):
            with self.subTest(link=link):
                self.doc.write_text(link)
                self.reject("broken link")

    def test_links_cannot_escape_root(self):
        outside = self.root.parent / "outside"
        outside.touch()
        (self.doc.parent / "redirect").symlink_to(outside)
        for target in ("../../../../outside", "%2e%2e/../../../outside", "redirect", str(outside)):
            with self.subTest(target=target):
                self.doc.write_text(f"[x]({target})")
                self.reject("link escapes repository")

    def test_hidden_unicode_in_prose_templates_and_scripts(self):
        for code in (0x200B, 0x200C, 0x200D, 0xFEFF, 0x2060, 0x202A, 0x202E,
                     0x2066, 0x206F, 0xE0001, 0xE0020, 0xE007F):
            with self.subTest(code=code):
                self.doc.write_text("```\n" + chr(code) + "\n```")
                self.reject(f"hidden Unicode U+{code:04X}")
        self.doc.unlink()
        for ext in (".py", ".html", ".yaml"):
            path = self.doc.with_suffix(ext)
            path.write_text("prefix\u200bsuffix")
            self.reject("hidden Unicode")
            path.unlink()

    def test_overbroad_git_grants(self):
        for tools in ("Bash(git *)", "Bash(git status *), Bash(git *)", '"Bash(git *)"',
                      "[Read, Bash(git *)]", "\n  - Read\n  - Bash(git *)", ">-\n  Bash(git *)"):
            with self.subTest(tools=tools):
                self.skill.write_text("---\nname: brand-craft\ndescription: Test\n"
                                      f"allowed-tools: {tools}\n---")
                self.reject("forbidden Bash(git *)")

    def test_yt_dlp_terminator(self):
        self.doc.write_text('`yt-dlp --list-subs --no-playlist -- "<url>"`')
        self.assertEqual(validate(self.root), [])
        for cmd in ('yt-dlp --list-subs "<url>"', 'yt-dlp <url> --', 'yt-dlp --no-playlist <url>',
                    'yt-dlp -q \\\n  "<url>"'):
            with self.subTest(cmd=cmd):
                self.doc.write_text(f"```bash\n{cmd}\n```")
                self.reject("option terminator")

    def test_predictable_temp_execution(self):
        self.doc.write_text("python3 -I /tmp/showcase-example/make_assets.py")
        self.reject("predictable showcase")

    def test_script_payload_escape(self):
        for suffix in (".md", ".html"):
            path = self.doc.with_suffix(suffix)
            path.write_text(r't.replace("__PAYLOAD__", json.dumps(payload).replace("<", "\\u003c"))')
            self.assertEqual(validate(self.root), [])
            for text in ('t.replace("__PAYLOAD__", json.dumps(payload))',
                         "t.replace('__PAYLOAD__',\n json.dumps(payload, indent=2))",
                         r't.replace("__PAYLOAD__", json.dumps(payload).replace("<", "\u003c"))'):
                with self.subTest(text=text):
                    path.write_text(text)
                    self.reject("escape <")
            path.unlink()

    def test_subtitle_as_html(self):
        self.doc.with_suffix(".html").write_text(
            'document.getElementById("brand-sub").innerHTML = PAYLOAD.subtitle;')
        self.reject("subtitle as text")

    def test_endorsement_requires_local_opt_in(self):
        for text in ("Only when explicitly requested, add the Momoi Labs lockup.",
                     "Include the Momoi Labs logo only if the user explicitly requests it.",
                     "Only include [ //_ ] MOMOI LABS when explicitly requested.",
                     "Never include the Momoi Labs lockup by default.",
                     "The publisher endorsement is opt-in."):
            with self.subTest(text=text):
                self.doc.write_text(text)
                self.assertEqual(validate(self.root), [])
        for text in ("Include the official small Momoi Labs dark lockup.",
                     "No banner? Put the small Momoi Labs\nlockup below.",
                     "Always include the Momoi Labs endorsement.",
                     "Include the **Momoi Labs** dark lockup in og.png.",
                     "Include the Momoi Labs logo.",
                     "Add [ //_ ] MOMOI LABS.",
                     "Never include photos but always include Momoi Labs lockup.",
                     "Never include photos, always include the publisher endorsement.",
                     "Photos are opt-in and always include the Momoi Labs logo.",
                     "Only when requested, add photos and always include the Momoi Labs logo.",
                     "Never include the Momoi Labs logo but add the Momoi Labs lockup.",
                     "Use momoi-labs/web/docs/brand/lockup-dark.svg"):
            with self.subTest(text=text):
                self.doc.write_text("Optional photos are opt-in.\n\n" + text)
                self.reject("endorsement must be opt-in")


if __name__ == "__main__":
    unittest.main()
