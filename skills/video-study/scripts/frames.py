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
import pathlib
import subprocess
import sys

COLS, PER_SHEET, THUMB_W = 3, 9, 640


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{cmd[0]} failed: {r.stderr.strip()[-400:]}")
    return r.stdout


def duration(video):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", str(video)])
    return float(out.strip())


def grab(video, second, dest, vf, quality=4):
    # -ss before -i seeks fast. Never ask for a second past the duration:
    # frames there can be solid green.
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", str(second), "-i", str(video),
           "-frames:v", "1"]
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-q:v", str(quality), str(dest)]
    run(cmd)


def candidates(a):
    out = pathlib.Path(a.outdir)
    cand, sheets = out / "cand", out / "sheets"
    cand.mkdir(parents=True, exist_ok=True)
    sheets.mkdir(parents=True, exist_ok=True)
    last = int(duration(a.video)) - 2
    end = min(a.end, last) if a.end else last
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
                "-map", "[o]", "-frames:v", "1", "-q:v", "4",
                str(sheets / f"sheet{n:02d}.jpg")]
        run(cmd)
        print(f"sheet{n:02d}.jpg: " + " ".join(str(s) for s in chunk))


def final(a):
    out = pathlib.Path(a.outdir) / "img"
    out.mkdir(parents=True, exist_ok=True)
    limit = duration(a.video) - 2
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
    total = int(duration(a.video))
    idx = 0
    for start in range(0, total, a.chunk):
        idx += 1
        end = min(start + a.chunk, total)
        dest = out / f"clip{idx:02d}_{start:04d}_{end:04d}.mp4"
        vf = f"scale=-2:'min({a.height},ih)'"
        run(["ffmpeg", "-y", "-v", "error",
             "-ss", str(start), "-i", str(a.video), "-t", str(end - start),
             "-vf", vf, "-r", str(a.fps),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
             "-c:a", "aac", "-b:a", "64k",
             "-movflags", "+faststart", str(dest)])
        print(f"{dest}: {start}..{end}s")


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
    if a.cmd == "candidates":
        candidates(a)
    elif a.cmd == "final":
        final(a)
    else:
        clips(a)


if __name__ == "__main__":
    main()
