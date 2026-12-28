"""Validate skill metadata, marketplace membership, links and safety rules."""
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
MARKETPLACES = (".claude-plugin/marketplace.json", ".cursor-plugin/marketplace.json")
HIDDEN = re.compile(
    "[\u00ad\u034f\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f"
    "\ufeff\U000e0001\U000e0020-\U000e007f]"
)
GIT_WILDCARD = re.compile(r"Bash\s*\(\s*git\s+\*\s*\)", re.I)
PAYLOAD = re.compile(r"""\.replace\s*\(\s*["']__PAYLOAD__["']\s*,\s*json\.dumps\s*\(""")
ESCAPE = re.compile(r"""\s*\.replace\s*\(\s*["']<["']\s*,\s*["']\\\\u003[cC]["']\s*\)""")
ENDORSEMENT = re.compile(
    r"(?:momoi[ -]labs|publisher)(?:['’]s?)?(?: (?:official|small|dark|light|brand|logo)){0,4}"
    r" (?:lockup|endorsement|logo)\b|momoi-labs/web/docs/brand/lockup|by momoi labs"
    r"|(?:endorsement|lockup|logo) (?:for|of|from) momoi labs|\[\s*//\s*\] momoi labs", re.I
)
ENDORSEMENT_REQUEST = (
    r"(?:only )?(?:(?:if|when) (?:the (?:user|organization|publisher) )?"
    r"(?:explicitly )?(?:requested|asked|requests it|asks for it)"
    r"|(?:on|upon) (?:an? )?(?:explicit )?request)"
)
OPT_IN_BEFORE = re.compile(
    rf"\b(?:(?:never|do not|{ENDORSEMENT_REQUEST},?) (?:add|use|embed|include|place) (?:the )?"
    r"(?:official |small )*|opt[ -]in )$", re.I
)
OPT_IN_AFTER = re.compile(rf" (?:(?:is )?opt[ -]in|{ENDORSEMENT_REQUEST})\b", re.I)


def scalar(value):
    value = value.strip()
    if value.startswith('"'):
        parsed, end = json.JSONDecoder().raw_decode(value)
        if value[end:].strip() and not value[end:].lstrip().startswith("#"):
            raise ValueError("invalid quoted scalar")
        return parsed
    if value.startswith("'"):
        match = re.fullmatch(r"'((?:[^']|'')*)'\s*(?:#.*)?", value)
        if not match:
            raise ValueError("invalid quoted scalar")
        return match[1].replace("''", "'")
    value = re.split(r"(?:^|\s)#", value, maxsplit=1)[0].strip()
    if value.lower() in ("null", "~", "true", "false") or value.startswith(("[", "{", "- ")):
        raise ValueError("expected a string")
    return value


def frontmatter(text):
    """Read the flat YAML mapping used by skills, including block scalars and tool lists."""
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError("missing or unterminated frontmatter")
    fields = {}
    key = None
    for line in lines[1:lines.index("---", 1)]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith(" ") or line.startswith("- "):
            if key is None:
                raise ValueError("unexpected frontmatter indentation")
            if line.startswith("- ") and key != "allowed-tools":
                raise ValueError(f"unexpected list for {key}")
            fields[key].append(line.strip())
            continue
        match = re.fullmatch(r"([\w-]+):(?:\s+(.*))?", line)
        if not match:
            raise ValueError("invalid frontmatter field")
        key, value = match.groups()
        if key in fields:
            raise ValueError(f"duplicate frontmatter field {key}")
        fields[key] = [value or ""]
    result = {}
    for key in ("name", "description", "allowed-tools"):
        first, *rest = fields.get(key, [""])
        if re.fullmatch(r"[>|][+-]?(?:\s+#.*)?", first):
            value = " ".join(rest)
        elif key == "allowed-tools" and (rest or first.startswith("[")):
            value = " ".join([first, *rest])
        else:
            value = scalar(" ".join([first, *rest]))
        result[key] = value.strip()
    return result


def check_metadata(path, text, names):
    try:
        meta = frontmatter(text)
    except ValueError as exc:
        yield str(exc)
        return
    name = meta["name"]
    if name != path.parent.name:
        yield "name must match directory"
    if name in names:
        yield f"duplicate skill name {name}"
    names.add(name)
    if not meta["description"]:
        yield "empty description"
    if GIT_WILDCARD.search(meta["allowed-tools"]):
        yield "forbidden Bash(git *) wildcard"


def marketplace(text, expected):
    data = json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get("plugins"), list):
        raise ValueError("expected a plugins list")
    plugins = {}
    seen = set()
    for plugin in data["plugins"]:
        if not isinstance(plugin, dict):
            raise ValueError("invalid plugin")
        name, version, skills = (plugin.get(key) for key in ("name", "version", "skills"))
        if not all(isinstance(v, str) and v.strip() for v in (name, version)):
            raise ValueError("missing plugin name or version")
        if name in plugins:
            raise ValueError(f"duplicate plugin {name}")
        if not isinstance(skills, list) or not all(isinstance(s, str) for s in skills):
            raise ValueError(f"invalid skill list for {name}")
        for skill in skills:
            if skill in seen:
                raise ValueError(f"duplicate skill {skill}")
            seen.add(skill)
        plugins[name] = (version, skills)
    if seen != expected:
        raise ValueError(f"skill list differs from disk: {sorted(seen ^ expected)}")
    return plugins


def markdown_prose(text):
    fence = None
    for line in text.splitlines():
        line = re.sub(r"^(?: {0,3}> ?)+", "", line)
        if fence:
            if re.fullmatch(rf"\s*{fence[0]}{{{len(fence)},}}\s*", line):
                fence = None
        elif match := re.match(r"\s*(`{3,}|~{3,})", line):
            fence = match[1]
        else:
            yield re.sub(r"(`+).*?\1", "", line)


def check_links(root, path, text):
    prose = "\n".join(markdown_prose(text))
    links = re.finditer(
        r"(?:\]\(\s*|^ {0,3}\[[^\]\n]+\]:\s*)"
        r"(?:<([^>\n]+)>|((?:\\.|[^\s()\\]|\([^()\n]*\))+))", prose, re.M
    )
    for match in links:
        dest = match[1] or match[2]
        if dest.startswith("#") or re.match(r"^(?:https?://|mailto:)", dest, re.I):
            continue
        try:
            url = urlsplit(re.sub(r"\\([() ])", r"\1", dest))
            target = (path.parent / unquote(url.path)).resolve()
            if url.scheme or url.netloc or not target.is_relative_to(root):
                yield f"link escapes repository: {dest}"
            elif not target.exists():
                yield f"broken link: {dest}"
        except (OSError, ValueError, RuntimeError):
            yield f"invalid link: {dest}"


def safety_checks(path, text):
    commands = re.sub(r"\\\n\s*", " ", text)
    for match in re.finditer(r"\byt-dlp\b[^`\n]*?<url>", commands):
        if not re.search(r"""\s--\s+["']?<url>$""", match[0]):
            yield "yt-dlp URL needs an option terminator (--)"
    if "/tmp/showcase-example" in text:
        yield "predictable showcase directory"
    for match in PAYLOAD.finditer(text):
        end = text.find(")", match.end())
        if end == -1 or not ESCAPE.match(text, end + 1):
            yield "escape < before injecting __PAYLOAD__"
    if "brand-craft" in path.parts:
        plain = re.sub(r"[*_`]", "", text)
        for sentence in re.split(r"(?<=[.!?])\s+|\n\s*\n", plain):
            sentence = " ".join(sentence.split())
            for match in ENDORSEMENT.finditer(sentence):
                if not (OPT_IN_BEFORE.search(sentence, 0, match.start())
                        or OPT_IN_AFTER.match(sentence, match.end())):
                    yield "Momoi Labs or publisher endorsement must be opt-in"
        if re.search(r"""getElementById\(["']brand-sub["']\)\s*\.innerHTML""", text):
            yield "render the workbench subtitle as text"


def validate(root=ROOT):
    root = Path(root).resolve()
    skills = root / "skills"
    if not skills.is_dir() or skills.is_symlink():
        return ["missing or unsafe skills directory"]
    directories = sorted(p for p in skills.iterdir() if p.is_dir())
    errors = [] if directories else ["no skills found"]
    names = set()
    expected = {f"./skills/{p.name}" for p in directories}
    manifests = []
    for name in MARKETPLACES:
        path = root / name
        try:
            if not path.resolve().is_relative_to(root):
                raise ValueError("manifest escapes repository")
            text = path.read_text(encoding="utf-8")
            if HIDDEN.search(text):
                raise ValueError("hidden Unicode")
            manifests.append(marketplace(text, expected))
        except (OSError, ValueError, RuntimeError) as exc:
            errors.append(f"{name}: {exc}")
    if len(manifests) == 2 and manifests[0] != manifests[1]:
        errors.append("marketplace plugin versions or skill lists differ")

    for directory in directories:
        if directory.is_symlink() or not (directory / "SKILL.md").is_file():
            errors.append(f"{directory.name}: missing SKILL.md or symlinked skill directory")
    for path in sorted(skills.rglob("*")):
        relative = path.relative_to(root)
        try:
            if path.is_symlink() and not path.resolve(strict=True).is_relative_to(root):
                errors.append(f"{relative}: symlink escapes repository")
                continue
            if not path.is_file() or path.suffix == ".pyc":
                continue
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            if path.suffix.lower() in {".md", ".html", ".py", ".yaml", ".yml", ".json", ".svg"}:
                errors.append(f"{relative}: invalid UTF-8")
            continue
        except (OSError, RuntimeError) as exc:
            errors.append(f"{relative}: {exc}")
            continue
        if hidden := HIDDEN.search(text):
            line = text.count("\n", 0, hidden.start()) + 1
            errors.append(f"{relative}:{line}: hidden Unicode U+{ord(hidden[0]):04X}")
        if path.name == "SKILL.md" and path.parent.parent == skills:
            errors.extend(f"{relative}: {error}" for error in check_metadata(path, text, names))
        if path.suffix.lower() == ".md":
            errors.extend(f"{relative}: {error}" for error in check_links(root, path, text))
        if path.suffix.lower() in (".md", ".html"):
            errors.extend(f"{relative}: {error}" for error in safety_checks(relative, text))
    return list(dict.fromkeys(errors))


if __name__ == "__main__":
    problems = validate()
    if problems:
        print("\n".join(problems), file=sys.stderr)
        sys.exit(1)
    print("Skill validation passed.")
