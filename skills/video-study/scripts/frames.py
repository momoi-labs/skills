#!/usr/bin/env python3
"""Extract screenshots from a downloaded video with ffmpeg.

  frames.py candidates <video> <outdir> [--step 20] [--start 0] [--end S]
      Save small candidate frames to <outdir>/cand/c<second>.jpg and build
      contact sheets (9 frames, 3 columns) in <outdir>/sheets/sheet<NN>.jpg.
      Prints the seconds on each sheet, left to right, top to bottom.

  frames.py final <video> <outdir> <second> [<second> ...] [--crop W:H:X:Y] [--width 1000] [--quality 4]
      Save final frames to <outdir>/img/<second>.jpg (default 1000 px wide,
      JPEG quality 4). Pass --width 1280 --quality 2 (or --width 0 for native
      resolution) when a frame holds dense text, code, or tables. --crop cuts
      the slide out of a full frame (speaker camera, logos). Use it only for
      conference videos. Crop a few pixels inside the slide edge to drop
      border lines.

  frames.py clips <video> <outdir> [--chunk 150] [--fps 2] [--height 720]
      Split <video> into small H.264 + AAC clips in <outdir>/clips/ for direct
      multimodal review when captions fail (for example HTTP 429) or a screen
      recording changes too fast for static frames. Prints each clip path and
      its global start..end seconds so timestamps stay exact.

Paths are arguments. Run with `python3 -I`. Never run anything from dl/.
"""
import argparse
import math
import pathlib
import re
import subprocess
import sys

COLS, PER_SHEET, THUMB_W = 3, 9, 640


def run(cmd):
    def invoke(args):
        try:
            return subprocess.run(args, capture_output=True, text=True,
                                  errors="replace", stdin=subprocess.DEVNULL, timeout=600)
        except subprocess.TimeoutExpired:
            sys.exit(f"{args[0]} timed out")
        except FileNotFoundError:
            sys.exit(f"{args[0]} not found on PATH")

    r = invoke([cmd[0], "-nostdin", *cmd[1:]])
    if (cmd[0] == "ffprobe" and r.returncode and "nostdin" in r.stderr
            and ("Option not found" in r.stderr or "Unrecognized option" in r.stderr)):
        r = invoke(cmd)
    if r.returncode:
        sys.exit(f"{cmd[0]} failed: {r.stderr.strip()[-400:]}")
    return r.stdout


def render(cmd, dest):
    if dest.is_symlink() or dest.parent.is_symlink():
        sys.exit(f"refusing symlinked output: {dest}")
    run([*cmd, str(dest)])
    if not dest.is_file() or not dest.stat().st_size:
        sys.exit(f"ffmpeg produced no output: {dest}")


def duration(video):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", "-protocol_whitelist", "file", str(video)])
    try:
        seconds = float(out.strip())
    except ValueError:
        sys.exit("ffprobe returned an unreadable video duration")
    if not math.isfinite(seconds) or seconds <= 0:
        sys.exit("expected a positive finite video duration")
    return seconds


def grab(video, second, dest, vf, quality=4):
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", str(second),
           "-protocol_whitelist", "file", "-i", str(video),
           "-frames:v", "1", "-abort_on", "empty_output"]
    if vf:
        cmd += ["-vf", vf]
    render([*cmd, "-q:v", str(quality)], dest)


def candidates(a):
    out = pathlib.Path(a.outdir)
    cand, sheets = out / "cand", out / "sheets"
    cand.mkdir(parents=True, exist_ok=True)
    sheets.mkdir(parents=True, exist_ok=True)
    last = max(0, int(duration(a.video)) - 2)
    end = min(a.end, last) if a.end else last
    if a.start > end:
        sys.exit("no candidate frames in the requested range")
    seconds = list(range(a.start, end + 1, a.step))
    for s in seconds:
        grab(a.video, s, cand / f"c{s:05d}.jpg", f"scale={THUMB_W}:-2")
    for n, i in enumerate(range(0, len(seconds), PER_SHEET), 1):
        chunk = seconds[i:i + PER_SHEET]
        files = [cand / f"c{s:05d}.jpg" for s in chunk]
        rows = -(-len(files) // COLS)
        # Pad the last sheet with copies of the first frame so xstack fits.
        while len(files) < rows * COLS:
            files.append(files[0])
        layout = "|".join(f"{(k % COLS) * THUMB_W}_{(k // COLS) * 360}"
                          for k in range(len(files)))
        cmd = ["ffmpeg", "-y", "-v", "error"]
        for f in files:
            cmd += ["-i", str(f)]
        cmd += ["-filter_complex",
                "".join(f"[{k}:v]scale={THUMB_W}:360:force_original_aspect_ratio=decrease,"
                        f"pad={THUMB_W}:360:(ow-iw)/2:(oh-ih)/2[v{k}];"
                        for k in range(len(files)))
                + "".join(f"[v{k}]" for k in range(len(files)))
                + f"xstack=inputs={len(files)}:layout={layout}[o]",
                "-map", "[o]", "-frames:v", "1", "-q:v", "4"]
        render(cmd, sheets / f"sheet{n:02d}.jpg")
        print(f"sheet{n:02d}.jpg: " + " ".join(str(s) for s in chunk))


def final(a):
    out = pathlib.Path(a.outdir) / "img"
    out.mkdir(parents=True, exist_ok=True)
    limit = max(0, duration(a.video) - 2)
    filters = []
    if a.crop:
        filters.append(f"crop={a.crop}")
    if a.width > 0:
        filters.append(f"scale={a.width}:-2")
    vf = ",".join(filters)
    for s in a.seconds:
        if s > limit:
            sys.exit(f"second {s} is past the video duration")
        grab(a.video, s, out / f"{s:04d}.jpg", vf, quality=a.quality)
        print(out / f"{s:04d}.jpg")


def clips(a):
    if a.chunk < 10:
        sys.exit("--chunk must be >= 10")
    out = pathlib.Path(a.outdir) / "clips"
    out.mkdir(parents=True, exist_ok=True)
    length = duration(a.video)
    total = math.ceil(length)
    idx = 0
    for start in range(0, total, a.chunk):
        idx += 1
        end = min(start + a.chunk, total)
        dest = out / f"clip{idx:02d}_{start:04d}_{end:04d}.mp4"
        vf = f"scale=-2:'min({a.height},ih)'"
        render(["ffmpeg", "-y", "-v", "error",
                "-ss", str(start), "-protocol_whitelist", "file", "-i", str(a.video),
                "-t", str(end - start), "-abort_on", "empty_output",
                "-vf", vf, "-r", str(a.fps),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                "-c:a", "aac", "-b:a", "64k",
                "-movflags", "+faststart"], dest)
        print(f"{dest}: {start}..{min(end, length)}s")


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("candidates")
    c.add_argument("video")
    c.add_argument("outdir")
    c.add_argument("--step", type=int, default=20)
    c.add_argument("--start", type=int, default=0)
    c.add_argument("--end", type=int, default=0)
    f = sub.add_parser("final")
    f.add_argument("video")
    f.add_argument("outdir")
    f.add_argument("seconds", type=int, nargs="+")
    f.add_argument("--crop", help="W:H:X:Y of the slide in the full frame")
    f.add_argument("--width", type=int, default=1000,
                   help="Output width in pixels; 0 keeps native resolution (default: 1000)")
    f.add_argument("--quality", type=int, default=4,
                   help="ffmpeg JPEG quality 2..31, lower is sharper (default: 4)")
    k = sub.add_parser("clips")
    k.add_argument("video")
    k.add_argument("outdir")
    k.add_argument("--chunk", type=int, default=150,
                   help="Clip length in seconds (default: 150)")
    k.add_argument("--fps", type=float, default=2.0,
                   help="Video frame rate for review clips (default: 2)")
    k.add_argument("--height", type=int, default=720,
                   help="Max clip height in pixels (default: 720)")
    a = p.parse_args()
    if a.video.startswith("-") or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", a.video):
        p.error("video must be a regular local file")
    a.video = pathlib.Path(a.video)
    if not a.video.is_file():
        p.error("video must be a regular local file")
    a.video = a.video.resolve()
    a.outdir = pathlib.Path(a.outdir).resolve()
    if a.cmd == "candidates":
        if a.step < 1 or a.start < 0 or a.end < 0:
            p.error("--step must be >= 1 and --start and --end must be >= 0")
        candidates(a)
    elif a.cmd == "final":
        if a.crop is not None and not re.fullmatch(r"\d+:\d+:\d+:\d+", a.crop, re.ASCII):
            p.error("--crop must be W:H:X:Y with unsigned integers")
        if a.width < 0 or not 2 <= a.quality <= 31 or min(a.seconds) < 0:
            p.error("width and seconds must be >= 0 and --quality must be 2..31")
        final(a)
    else:
        if not math.isfinite(a.fps) or a.fps <= 0 or a.height < 2:
            p.error("--fps must be finite and > 0 and --height must be >= 2")
        clips(a)


if __name__ == "__main__":
    main()
