#!/usr/bin/env python3
"""Write summary.html from summary.src.html by replacing each {{IMG:<name>}}
placeholder with a base64 data URI of <dir>/img/<name>.jpg.

usage: embed.py <video-dir>

Exits with an error when an image is missing or any literal {{ is left over.
"""
import base64
import pathlib
import re
import sys


def main(root):
    d = pathlib.Path(root).resolve()
    source = d / "summary.src.html"
    output = d / "summary.html"
    if source.is_symlink() or output.is_symlink():
        sys.exit("summary paths must not be symlinks")
    if not source.is_file():
        sys.exit(f"missing source: {source}")
    src = source.read_text(encoding="utf-8")
    images = d / "img"
    if images.is_symlink():
        sys.exit("img must be a local directory, not a symlink")

    def sub(m):
        path = (images / f"{m.group(1)}.jpg").resolve()
        if images not in path.parents:
            sys.exit("image path escapes img directory")
        if not path.is_file():
            sys.exit(f"missing image: {path}")
        data = path.read_bytes()
        if not data.startswith(bytes.fromhex("ffd8ff")):
            sys.exit(f"not a JPEG: {path}")
        return "data:image/jpeg;base64," + base64.b64encode(data).decode()

    out = re.sub(r"\{\{IMG:([\w-]+)\}\}", sub, src)
    if "{{" in out:
        sys.exit("unresolved placeholder in summary")
    output.write_text(out, encoding="utf-8")
    print(f"{len(out) // 1024} KB, {out.count('data:image/jpeg')} images")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: embed.py <video-dir>")
    try:
        main(sys.argv[1])
    except (OSError, UnicodeError, RuntimeError) as exc:
        sys.exit(str(exc))
