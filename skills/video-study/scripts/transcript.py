#!/usr/bin/env python3
"""Turn a YouTube json3 caption file into a transcript with one line per
time block (default 30 seconds), each prefixed with [MM:SS] or [H:MM:SS]."""
import argparse
import json


def stamp(seconds):
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("src", help="Path to captions .json3 file")
    p.add_argument("dst", help="Path to output transcript .txt file")
    p.add_argument("--block", type=int, default=30,
                   help="Seconds per transcript line (default: 30)")
    a = p.parse_args()
    if a.block < 1:
        p.error("--block must be >= 1")

    with open(a.src, encoding="utf-8") as f:
        events = json.load(f).get("events", [])
    blocks = {}
    for event in events:
        text = "".join(seg.get("utf8", "") for seg in event.get("segs", []))
        text = text.replace("\n", " ").strip()
        if text:
            key = event["tStartMs"] // 1000 // a.block
            blocks.setdefault(key, []).append(text)
    lines = [f"[{stamp(k * a.block)}] " + " ".join(v) for k, v in sorted(blocks.items())]
    with open(a.dst, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
