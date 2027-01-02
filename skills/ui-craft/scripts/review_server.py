#!/usr/bin/env python3
"""Localhost guided prototype review server with rich text + pasted screenshot submission."""
import argparse
import base64
import binascii
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import tempfile
import threading
from urllib.parse import unquote, urlsplit


SKILL_DIR = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = SKILL_DIR / "references" / "review-shell.html"

MAX_BODY_BYTES = 32 * 1024 * 1024
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGES = 30

ALLOWED_MIMES = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}

DATA_URL_RE = re.compile(r"^data:(image/[a-z0-9.+-]+);base64,([A-Za-z0-9+/=\s]+)$", re.I)


def slugify(value: str, fallback: str = "item") -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return (cleaned[:40] or fallback)


def check_magic(mime: str, raw: bytes) -> bool:
    if mime == "image/png":
        return raw.startswith(b"\x89PNG\r\n\x1a\n")
    if mime == "image/jpeg":
        return raw.startswith(b"\xff\xd8\xff")
    if mime == "image/gif":
        return raw.startswith((b"GIF87a", b"GIF89a"))
    if mime == "image/webp":
        return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    return False


def decode_data_url(data_url: str) -> tuple[str, bytes]:
    match = DATA_URL_RE.match((data_url or "").strip())
    if not match:
        raise ValueError("invalid image data URL")
    mime = match.group(1).lower()
    if mime not in ALLOWED_MIMES:
        raise ValueError(f"unsupported image MIME type: {mime}")
    try:
        raw = base64.b64decode(match.group(2), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("invalid base64 image payload") from exc
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("image exceeds 10 MiB limit or is empty")
    if not check_magic(mime, raw):
        raise ValueError(f"image bytes do not match declared type {mime}")
    return ALLOWED_MIMES[mime], raw


def load_manifest(manifest_path: Path) -> dict:
    resolved = manifest_path.resolve()
    base = resolved.parent
    data = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("manifest must be a JSON object")

    def hydrate_list(entries):
        out = []
        for idx, entry in enumerate(entries or []):
            if not isinstance(entry, dict):
                raise ValueError(f"manifest stop #{idx} must be an object")
            item = dict(entry)
            item.setdefault("id", slugify(str(item.get("label") or f"stop-{idx + 1}")))
            for html_key, path_key in (("beforeHtml", "beforePath"), ("afterHtml", "afterPath")):
                if path_key in item and html_key not in item:
                    target = (base / str(item[path_key])).resolve()
                    if not target.is_relative_to(base):
                        raise ValueError(f"{path_key} escapes manifest directory")
                    item[html_key] = target.read_text(encoding="utf-8")
                    del item[path_key]
            out.append(item)
        return out

    return {
        "title": str(data.get("title") or resolved.stem),
        "tour": hydrate_list(data.get("tour")),
        "otherStates": hydrate_list(data.get("otherStates")),
    }


def next_round_number(rounds_dir: Path) -> int:
    if not rounds_dir.is_dir():
        return 1
    highest = 0
    for child in rounds_dir.iterdir():
        match = re.fullmatch(r"round-(\d+)", child.name)
        if match and child.is_dir():
            highest = max(highest, int(match.group(1)))
    return highest + 1


def load_previous_rounds(out_dir: Path) -> list[dict]:
    rounds_dir = out_dir.resolve() / "rounds"
    if not rounds_dir.is_dir():
        return []
    entries = []
    for child in sorted(rounds_dir.iterdir()):
        match = re.fullmatch(r"round-(\d+)", child.name)
        review_file = child / "review.json"
        if not match or not review_file.is_file():
            continue
        try:
            data = json.loads(review_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        round_id = child.name
        notes = []
        for note in data.get("notes") or []:
            atts = []
            for att in note.get("attachments") or []:
                name = str(att.get("name") or "")
                if name:
                    atts.append({
                        "name": name,
                        "previewUrl": f"/history/{round_id}/attachments/{name}",
                    })
            notes.append({
                "index": note.get("index"),
                "screenId": note.get("screenId") or "",
                "context": note.get("context") or "",
                "verdict": note.get("verdict") or "",
                "text": note.get("text") or "",
                "attachments": atts,
            })
        entries.append({
            "round": int(data.get("round") or int(match.group(1))),
            "roundId": round_id,
            "submittedAt": str(data.get("submittedAt") or ""),
            "agentNote": str(data.get("agentNote") or ""),
            "verdicts": data.get("verdicts") or {},
            "clearedPriorApprovals": [
                str(k) for k in (data.get("clearedPriorApprovals") or []) if str(k)
            ],
            "notes": notes,
        })
    entries.sort(key=lambda item: item["round"])
    return entries


def compute_prior_approvals(rounds: list[dict]) -> dict[str, int]:
    approved: dict[str, int] = {}
    for entry in rounds:
        round_num = int(entry.get("round") or 0)
        cleared = entry.get("clearedPriorApprovals") or []
        if isinstance(cleared, list):
            for screen in cleared:
                approved.pop(str(screen), None)
        noted_screens = {
            str(note.get("screenId") or note.get("context") or "")
            for note in (entry.get("notes") or [])
            if isinstance(note, dict) and (note.get("screenId") or note.get("context"))
        }
        verdicts = entry.get("verdicts") or {}
        if isinstance(verdicts, dict):
            for screen, status in verdicts.items():
                key = str(screen)
                if status == "approved" and key not in noted_screens:
                    approved[key] = round_num
                else:
                    approved.pop(key, None)
        for screen in noted_screens:
            approved.pop(screen, None)
    return approved


def _atomic_write_text(dest: Path, content: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=dest.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, dest)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def save_review(payload: dict, out_dir: Path, agent_note: str = "") -> dict:
    if not isinstance(payload, dict):
        raise ValueError("review payload must be a JSON object")

    title = str(payload.get("title") or "Prototype").strip()
    submitted_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    verdicts_raw = payload.get("verdicts") or {}
    if not isinstance(verdicts_raw, dict):
        raise ValueError("verdicts must be an object")
    verdicts = {
        str(k): str(v)
        for k, v in verdicts_raw.items()
        if str(v) in ("approved", "rejected", "needs-changes")
    }

    cleared_raw = payload.get("clearedPriorApprovals") or []
    if not isinstance(cleared_raw, list):
        raise ValueError("clearedPriorApprovals must be a list")
    cleared_prior = list(dict.fromkeys(
        str(k) for k in cleared_raw if str(k) and str(k) not in verdicts
    ))

    notes_raw = payload.get("notes") or []
    if not isinstance(notes_raw, list):
        raise ValueError("notes must be a list")

    # Validate the entire payload and decode all attachments before touching disk.
    parsed_notes = []
    img_counter = 0

    for idx, note in enumerate(notes_raw, start=1):
        if not isinstance(note, dict):
            raise ValueError(f"note #{idx} must be an object")
        context = str(note.get("context") or note.get("screenId") or f"item-{idx}").strip()
        text = str(note.get("text") or "").strip()
        verdict = str(note.get("verdict") or "").strip()
        atts = note.get("attachments") or []
        if not isinstance(atts, list):
            raise ValueError(f"note #{idx} attachments must be a list")

        decoded_atts = []
        for att in atts:
            if not isinstance(att, dict):
                raise ValueError("attachment must be an object")
            img_counter += 1
            if img_counter > MAX_IMAGES:
                raise ValueError(f"too many images (max {MAX_IMAGES})")
            ext, raw = decode_data_url(str(att.get("dataUrl") or ""))
            filename = f"{img_counter:02d}-{slugify(context, 'shot')}.{ext}"
            decoded_atts.append((filename, raw))

        parsed_notes.append({
            "index": idx,
            "screenId": str(note.get("screenId") or ""),
            "context": context,
            "verdict": verdict,
            "text": text,
            "decoded_atts": decoded_atts,
        })

    if not parsed_notes and not verdicts and not cleared_prior:
        raise ValueError("review has no notes or verdicts")

    out_dir = out_dir.resolve()
    prior_approvals = compute_prior_approvals(load_previous_rounds(out_dir))
    rounds_dir = out_dir / "rounds"
    rounds_dir.mkdir(parents=True, exist_ok=True)
    round_num = next_round_number(rounds_dir)
    round_id = f"round-{round_num:02d}"
    round_dir = rounds_dir / round_id
    final_attachments_dir = round_dir / "attachments"

    saved_attachments = []
    saved_notes = []
    client_notes = []

    tmp_round_dir = Path(tempfile.mkdtemp(prefix=f".tmp-{round_id}-", dir=rounds_dir))
    try:
        tmp_attachments_dir = tmp_round_dir / "attachments"
        for note in parsed_notes:
            note_files = []
            client_atts = []
            for filename, raw in note["decoded_atts"]:
                tmp_attachments_dir.mkdir(parents=True, exist_ok=True)
                tmp_dest = (tmp_attachments_dir / filename).resolve()
                if not tmp_dest.is_relative_to(tmp_attachments_dir.resolve()):
                    raise ValueError("attachment path escapes output directory")
                tmp_dest.write_bytes(raw)
                final_dest = final_attachments_dir / filename
                final_dest_str = str(final_dest)
                note_files.append({"name": filename, "path": final_dest_str, "bytes": len(raw)})
                client_atts.append({
                    "name": filename,
                    "previewUrl": f"/history/{round_id}/attachments/{filename}",
                })
                saved_attachments.append(final_dest_str)

            saved_notes.append({
                "index": note["index"],
                "screenId": note["screenId"],
                "context": note["context"],
                "verdict": note["verdict"],
                "text": note["text"],
                "attachments": note_files,
            })
            client_notes.append({
                "index": note["index"],
                "screenId": note["screenId"],
                "context": note["context"],
                "verdict": note["verdict"],
                "text": note["text"],
                "attachments": client_atts,
            })

        current_noted = {
            note["screenId"] or note["context"]
            for note in saved_notes
            if note["screenId"] or note["context"]
        }
        carried_approvals = {
            screen: rnum
            for screen, rnum in prior_approvals.items()
            if screen not in verdicts and screen not in current_noted and screen not in cleared_prior
        }

        lines = [f"# UI Craft Review: {title} (Round {round_num})", ""]
        if verdicts or carried_approvals or cleared_prior:
            lines.append("## Screen verdicts")
            lines.append("")
            labels = {
                "approved": "Approved",
                "rejected": "Rejected",
                "needs-changes": "Needs changes",
            }
            for screen, status in verdicts.items():
                lines.append(f"- **{screen}**: {labels.get(status, status)}")
            for screen, rnum in carried_approvals.items():
                lines.append(f"- **{screen}**: Approved (Round {rnum})")
            for screen in cleared_prior:
                lines.append(f"- **{screen}**: Approval cleared")
            lines.append("")

        if saved_notes:
            lines.append("## Feedback items")
            lines.append("")
            for note in saved_notes:
                verdict_suffix = f" ({note['verdict']})" if note["verdict"] else ""
                lines.append(f"### {note['index']}. {note['context']}{verdict_suffix}")
                lines.append("")
                if note["text"]:
                    lines.append(note["text"])
                    lines.append("")
                for att in note["attachments"]:
                    lines.append(f"- Screenshot: `{att['path']}`")
                if note["attachments"]:
                    lines.append("")

        markdown = "\n".join(lines).rstrip() + "\n"
        record = {
            "round": round_num,
            "roundId": round_id,
            "submittedAt": submitted_at,
            "agentNote": agent_note,
            "title": title,
            "verdicts": verdicts,
            "clearedPriorApprovals": cleared_prior,
            "notes": saved_notes,
        }
        record_json = json.dumps(record, indent=2, ensure_ascii=False) + "\n"

        (tmp_round_dir / "review.md").write_text(markdown, encoding="utf-8")
        (tmp_round_dir / "review.json").write_text(record_json, encoding="utf-8")

        os.rename(tmp_round_dir, round_dir)
    except BaseException:
        shutil.rmtree(tmp_round_dir, ignore_errors=True)
        raise

    round_md = round_dir / "review.md"
    latest_md = out_dir / "review.md"
    latest_json = out_dir / "review.json"
    _atomic_write_text(latest_md, markdown)
    _atomic_write_text(latest_json, record_json)

    return {
        "ok": True,
        "round": round_num,
        "roundId": round_id,
        "submittedAt": submitted_at,
        "reviewPath": str(latest_md),
        "roundReviewPath": str(round_md),
        "jsonPath": str(latest_json),
        "attachments": saved_attachments,
        "markdown": markdown,
        "roundSummary": {
            "round": round_num,
            "roundId": round_id,
            "submittedAt": submitted_at,
            "agentNote": agent_note,
            "verdicts": verdicts,
            "clearedPriorApprovals": cleared_prior,
            "notes": client_notes,
        },
    }


class ReviewServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, server_address, handler_cls, *, config: dict, out_dir: Path,
                 proto_root: Path | None, token: str, wait_mode: bool):
        self.config = config
        self.out_dir = out_dir
        self.proto_root = proto_root.resolve() if proto_root else None
        self.token = token
        self.wait_mode = wait_mode
        self.submit_lock = threading.Lock()
        self.wait_completed = False
        self.last_result: dict | None = None
        super().__init__(server_address, handler_cls)


class ReviewHandler(BaseHTTPRequestHandler):
    server: ReviewServer

    def log_message(self, format, *args):
        return

    def _is_valid_host(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        port = self.server.server_port
        return host in {f"localhost:{port}", f"127.0.0.1:{port}"}

    def send_json(self, status: int, body: dict):
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self):
        if not self._is_valid_host():
            self.send_error(HTTPStatus.FORBIDDEN, "Invalid Host header")
            return

        parsed = urlsplit(self.path)
        path = parsed.path

        if path in ("/", "/index.html"):
            template = TEMPLATE_PATH.read_text(encoding="utf-8")
            payload = dict(self.server.config)
            payload["token"] = self.server.token
            payload["waitMode"] = self.server.wait_mode
            with self.server.submit_lock:
                payload["previousRounds"] = load_previous_rounds(self.server.out_dir)
                payload["nextRound"] = next_round_number(self.server.out_dir.resolve() / "rounds")
            payload["agentNote"] = self.server.config.get("agentNote", "")
            rendered = template.replace("__PAYLOAD__", json.dumps(payload).replace("<", "\\u003c"))
            data = rendered.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/health":
            self.send_json(HTTPStatus.OK, {"ok": True})
            return

        if path.startswith("/history/"):
            rel = unquote(path[len("/history/"):])
            rounds_root = (self.server.out_dir.resolve() / "rounds").resolve()
            if not rel or rel.startswith("/") or not rounds_root.is_dir():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            target = (rounds_root / rel).resolve()
            if not target.is_relative_to(rounds_root) or not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            ctype, _ = mimetypes.guess_type(str(target))
            if ctype not in ALLOWED_MIMES:
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return

        if path.startswith("/proto/") and self.server.proto_root is not None:
            rel = unquote(path[len("/proto/"):])
            if not rel or rel.startswith("/"):
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            target = (self.server.proto_root / rel).resolve()
            if not target.is_relative_to(self.server.proto_root) or not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            ctype, _ = mimetypes.guess_type(str(target))
            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "sandbox allow-scripts allow-forms allow-popups")
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        if not self._is_valid_host():
            self.send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "invalid host"})
            return

        if urlsplit(self.path).path != "/api/review":
            self.send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not found"})
            return

        origin = self.headers.get("Origin")
        port = self.server.server_port
        allowed_origins = {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}
        if origin and origin not in allowed_origins:
            self.send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "invalid origin"})
            return

        token = self.headers.get("X-Review-Token") or ""
        if not secrets.compare_digest(token, self.server.token):
            self.send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "invalid review token"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid content-length"})
            return

        if length <= 0 or length > MAX_BODY_BYTES:
            self.send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": "payload too large or empty"})
            return

        try:
            raw = self.rfile.read(length)
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            return

        should_shutdown = False
        with self.server.submit_lock:
            if self.server.wait_mode and self.server.wait_completed:
                self.send_json(HTTPStatus.CONFLICT, {"ok": False, "error": "review already submitted"})
                return
            try:
                result = save_review(
                    payload,
                    self.server.out_dir,
                    agent_note=str(self.server.config.get("agentNote") or ""),
                )
            except ValueError as exc:
                self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            self.server.last_result = result
            if self.server.wait_mode:
                self.server.wait_completed = True
                should_shutdown = True

        self.send_json(HTTPStatus.OK, result)

        if should_shutdown:
            threading.Timer(0.15, self.server.shutdown).start()


def build_server(args: argparse.Namespace) -> tuple[ReviewServer, str]:
    proto_root: Path | None = None
    if args.manifest:
        manifest = load_manifest(Path(args.manifest))
        config = {
            "mode": "manifest",
            "title": args.title or manifest["title"],
            "manifest": manifest,
        }
    elif args.prototype:
        proto = Path(args.prototype).resolve()
        if proto.is_dir():
            entry = proto / "index.html"
            if not entry.is_file():
                raise ValueError(f"directory has no index.html: {proto}")
            proto_root = proto
            entry_name = "index.html"
        elif proto.is_file():
            proto_root = proto.parent
            entry_name = proto.name
        else:
            raise ValueError(f"prototype path not found: {proto}")
        config = {
            "mode": "wrapper",
            "title": args.title or proto.stem,
            "prototypeUrl": f"/proto/{entry_name}",
            "defaultTag": args.default_tag or proto.stem,
        }
    elif args.url:
        parsed = urlsplit(args.url)
        if parsed.scheme not in ("http", "https"):
            raise ValueError("--url must use http:// or https://")
        config = {
            "mode": "wrapper",
            "title": args.title or parsed.netloc,
            "prototypeUrl": args.url,
            "defaultTag": args.default_tag or parsed.netloc,
        }
    else:
        raise ValueError("provide one of --manifest, --prototype, or --url")

    if args.agent_note:
        config["agentNote"] = args.agent_note.strip()

    token = secrets.token_urlsafe(24)
    server = ReviewServer(
        ("127.0.0.1", args.port),
        ReviewHandler,
        config=config,
        out_dir=Path(args.out_dir),
        proto_root=proto_root,
        token=token,
        wait_mode=args.wait,
    )
    url = f"http://localhost:{server.server_port}/"
    return server, url


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Serve a guided UI prototype review shell that accepts rich notes and pasted screenshots."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--manifest", help="Path to guided tour manifest JSON (tour + otherStates)")
    source.add_argument("--prototype", help="Path to an existing standalone HTML file or prototype directory")
    source.add_argument("--url", help="Existing local preview URL to wrap (e.g. http://localhost:5173)")
    parser.add_argument("--out-dir", required=True, help="Directory where review.md, review.json, and attachments/ are written")
    parser.add_argument("--port", type=int, default=0, help="Port to bind on localhost (0 picks a free port)")
    parser.add_argument("--title", default="", help="Title displayed in the review header")
    parser.add_argument("--default-tag", default="", help="Default screen tag for wrapper mode")
    parser.add_argument("--agent-note", default="", help="Short note from the agent shown at the start of this round in the review thread")
    parser.add_argument("--wait", action="store_true", help="Exit cleanly after the user submits a review so the waiting agent wakes up")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    server, url = build_server(args)
    print(f"REVIEW_URL={url}", flush=True)
    print(f"REVIEW_OUT_DIR={Path(args.out_dir).resolve()}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

    if server.last_result:
        print(f"REVIEW_ROUND={server.last_result['round']}", flush=True)
        print(f"REVIEW_MD={server.last_result['reviewPath']}", flush=True)
        print(f"REVIEW_JSON={server.last_result['jsonPath']}", flush=True)
        for att in server.last_result["attachments"]:
            print(f"REVIEW_ATTACHMENT={att}", flush=True)
        print("--- REVIEW MARKDOWN ---", flush=True)
        print(server.last_result["markdown"], end="", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
