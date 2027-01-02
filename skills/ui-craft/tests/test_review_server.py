import base64
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import tempfile
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "review_server.py"
SPEC = importlib.util.spec_from_file_location("review_server", SCRIPT_PATH)
MOD = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MOD)

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
TINY_PNG_DATA_URL = "data:image/png;base64," + base64.b64encode(TINY_PNG).decode("ascii")


def post_json(url: str, body: dict, headers: dict[str, str]):
    raw = json.dumps(body).encode("utf-8")
    req = Request(url, data=raw, method="POST", headers={"Content-Type": "application/json", **headers})
    return urlopen(req, timeout=5)


class ReviewServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def start_server(self, argv):
        args = MOD.parse_args(argv)
        server, url = MOD.build_server(args)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(timeout=2)))
        return server, url, thread

    def test_manifest_mode_serves_shell_and_saves_rich_review(self):
        before = self.root / "before.html"
        after = self.root / "after.html"
        before.write_text("<html><body><h1>Before</h1></body></html>", encoding="utf-8")
        after.write_text("<html><body><h1>After</h1></body></html>", encoding="utf-8")
        manifest = self.root / "manifest.json"
        manifest.write_text(
            json.dumps({
                "title": "Demo Review",
                "tour": [{
                    "id": "settings",
                    "label": "Settings",
                    "whatChanged": ["Moved status badge above the fold"],
                    "focusViewport": 390,
                    "focusTheme": "dark",
                    "beforePath": "before.html",
                    "afterPath": "after.html",
                }],
                "otherStates": [],
            }),
            encoding="utf-8",
        )
        out_dir = self.root / "out"
        server, url, thread = self.start_server([
            "--manifest", str(manifest),
            "--out-dir", str(out_dir),
            "--wait",
        ])

        html = urlopen(url, timeout=5).read().decode("utf-8")
        self.assertIn("Demo Review", html)
        self.assertIn("Moved status badge above the fold", html)
        self.assertNotIn("__PAYLOAD__", html)

        # Missing token must be rejected
        with self.assertRaises(HTTPError) as ctx:
            post_json(url + "api/review", {"notes": []}, {})
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        # Valid submission with text + pasted PNG screenshot
        payload = {
            "title": "Demo Review",
            "verdicts": {"settings": "needs-changes"},
            "notes": [
                {
                    "screenId": "settings",
                    "context": "Settings · 390px · dark",
                    "verdict": "needs-changes",
                    "text": "Remove this extra pill",
                    "attachments": [{"name": "clip.png", "dataUrl": TINY_PNG_DATA_URL}],
                },
                {
                    "screenId": "settings",
                    "context": "Settings · 390px · dark",
                    "verdict": "needs-changes",
                    "text": "Increase spacing here",
                    "attachments": [{"name": "clip2.png", "dataUrl": TINY_PNG_DATA_URL}],
                },
            ],
        }
        with post_json(url + "api/review", payload, {"X-Review-Token": server.token}) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))

        self.assertTrue(data["ok"])
        self.assertEqual(len(data["attachments"]), 2)
        for att in data["attachments"]:
            p = Path(att)
            self.assertTrue(p.is_file())
            self.assertEqual(p.read_bytes(), TINY_PNG)

        md = Path(data["reviewPath"]).read_text(encoding="utf-8")
        self.assertIn("Remove this extra pill", md)
        self.assertIn("Increase spacing here", md)
        self.assertIn(data["attachments"][0], md)

        # --wait mode shuts the server down automatically
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())

    def test_wrapper_mode_serves_prototype_and_blocks_traversal(self):
        proto_dir = self.root / "proto"
        proto_dir.mkdir()
        (proto_dir / "index.html").write_text("<html><body>Wrapped Prototype</body></html>", encoding="utf-8")
        secret = self.root / "secret.txt"
        secret.write_text("top secret", encoding="utf-8")

        out_dir = self.root / "out"
        server, url, _ = self.start_server([
            "--prototype", str(proto_dir / "index.html"),
            "--out-dir", str(out_dir),
            "--title", "Bunsho M3b",
        ])

        with urlopen(url + "proto/index.html", timeout=5) as resp:
            body = resp.read().decode("utf-8")
            csp = resp.headers.get("Content-Security-Policy") or ""
        self.assertIn("Wrapped Prototype", body)
        self.assertIn("sandbox", csp)
        self.assertNotIn("allow-same-origin", csp)

        with self.assertRaises(HTTPError) as ctx:
            urlopen(url + "proto/%2e%2e/secret.txt", timeout=5)
        self.assertIn(ctx.exception.code, (403, 404))
        ctx.exception.close()

    def test_rejects_mismatched_magic_bytes_and_bad_origin(self):
        proto = self.root / "index.html"
        proto.write_text("<html><body>Hello</body></html>", encoding="utf-8")
        out_dir = self.root / "out"
        server, url, _ = self.start_server(["--prototype", str(proto), "--out-dir", str(out_dir)])

        # Cross-origin POST must fail
        with self.assertRaises(HTTPError) as ctx:
            post_json(
                url + "api/review",
                {"verdicts": {"a": "approved"}, "notes": []},
                {"X-Review-Token": server.token, "Origin": "https://evil.example"},
            )
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        # Fake PNG bytes must fail validation
        fake = "data:image/png;base64," + base64.b64encode(b"not a real png").decode("ascii")
        with self.assertRaises(HTTPError) as ctx:
            post_json(
                url + "api/review",
                {"notes": [{"context": "home", "text": "bad", "attachments": [{"dataUrl": fake}]}]},
                {"X-Review-Token": server.token},
            )
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

    def test_multi_round_history_persists_across_restarts(self):
        proto = self.root / "index.html"
        proto.write_text("<html><body>Multi-round</body></html>", encoding="utf-8")
        out_dir = self.root / "out"

        # Round 1
        server1, url1, _ = self.start_server([
            "--prototype", str(proto),
            "--out-dir", str(out_dir),
            "--agent-note", "Initial prototype ready.",
        ])
        html1 = urlopen(url1, timeout=5).read().decode("utf-8")
        self.assertIn("Initial prototype ready.", html1)
        with post_json(
            url1 + "api/review",
            {
                "title": "Multi-round",
                "verdicts": {"home": "approved"},
                "notes": [{
                    "screenId": "home",
                    "context": "Custom header note",
                    "text": "Round 1 note",
                    "attachments": [{"name": "r1.png", "dataUrl": TINY_PNG_DATA_URL}],
                }],
            },
            {"X-Review-Token": server1.token},
        ) as resp:
            r1 = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(r1["round"], 1)
        self.assertEqual(r1["roundId"], "round-01")
        self.assertEqual(r1["roundSummary"]["agentNote"], "Initial prototype ready.")
        self.assertTrue(r1["submittedAt"].endswith("Z"))

        # Restart a fresh server on the same --out-dir (Round 2)
        server2, url2, _ = self.start_server(["--prototype", str(proto), "--out-dir", str(out_dir)])
        html2 = urlopen(url2, timeout=5).read().decode("utf-8")
        self.assertIn("Round 1 note", html2)
        self.assertIn('"nextRound": 2', html2)
        hydrated = MOD.load_previous_rounds(out_dir)
        self.assertEqual(hydrated[0]["notes"][0]["screenId"], "home")
        self.assertEqual(hydrated[0]["notes"][0]["context"], "Custom header note")

        # Historical screenshot served safely and traversal blocked
        preview_url = r1["roundSummary"]["notes"][0]["attachments"][0]["previewUrl"]
        img_bytes = urlopen(url2.rstrip("/") + preview_url, timeout=5).read()
        self.assertEqual(img_bytes, TINY_PNG)
        with self.assertRaises(HTTPError) as ctx:
            urlopen(url2 + "history/round-01/review.json", timeout=5)
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        # Submit Round 2 — does not overwrite Round 1
        with post_json(
            url2 + "api/review",
            {
                "title": "Multi-round",
                "verdicts": {"home": "rejected"},
                "notes": [{"context": "home", "text": "Round 2 note", "attachments": []}],
            },
            {"X-Review-Token": server2.token},
        ) as resp:
            r2 = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(r2["round"], 2)
        self.assertTrue((out_dir / "rounds" / "round-01" / "review.md").is_file())
        self.assertTrue((out_dir / "rounds" / "round-02" / "review.md").is_file())
        latest_md = (out_dir / "review.md").read_text(encoding="utf-8")
        self.assertIn("Round 2 note", latest_md)
        self.assertIn("**home**: Rejected", latest_md)

    def test_rejects_foreign_host_header_on_get_and_post(self):
        proto = self.root / "index.html"
        proto.write_text("<html><body>Host check</body></html>", encoding="utf-8")
        out_dir = self.root / "out"
        server, url, _ = self.start_server(["--prototype", str(proto), "--out-dir", str(out_dir)])

        for path in ("", "health", "proto/index.html"):
            req = Request(url + path, headers={"Host": f"evil.example:{server.server_port}"})
            with self.assertRaises(HTTPError) as ctx:
                urlopen(req, timeout=5)
            body = ctx.exception.read().decode("utf-8", errors="replace")
            self.assertEqual(ctx.exception.code, 403)
            self.assertNotIn(server.token, body)
            ctx.exception.close()

        with self.assertRaises(HTTPError) as ctx:
            post_json(
                url + "api/review",
                {"verdicts": {"home": "approved"}, "notes": []},
                {"X-Review-Token": server.token, "Host": f"evil.example:{server.server_port}"},
            )
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

    def test_invalid_submissions_leave_no_round_dir_or_partial_files(self):
        proto = self.root / "index.html"
        proto.write_text("<html><body>Validation</body></html>", encoding="utf-8")
        out_dir = self.root / "out"
        server, url, _ = self.start_server(["--prototype", str(proto), "--out-dir", str(out_dir)])

        # Empty submission must not advance round counter
        with self.assertRaises(HTTPError) as ctx:
            post_json(url + "api/review", {"verdicts": {}, "notes": []}, {"X-Review-Token": server.token})
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        # Valid first attachment + invalid second attachment must not leave partial files
        fake = "data:image/png;base64," + base64.b64encode(b"bad png").decode("ascii")
        with self.assertRaises(HTTPError) as ctx:
            post_json(
                url + "api/review",
                {
                    "notes": [{
                        "context": "home",
                        "text": "partial",
                        "attachments": [
                            {"name": "ok.png", "dataUrl": TINY_PNG_DATA_URL},
                            {"name": "bad.png", "dataUrl": fake},
                        ],
                    }],
                },
                {"X-Review-Token": server.token},
            )
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        rounds_dir = out_dir / "rounds"
        self.assertFalse(rounds_dir.exists() and any(rounds_dir.iterdir()))

        # First valid submission still gets round 1
        with post_json(
            url + "api/review",
            {"notes": [{"context": "home", "text": "clean round 1", "attachments": []}]},
            {"X-Review-Token": server.token},
        ) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(data["round"], 1)
        self.assertEqual(data["roundId"], "round-01")

    def test_concurrent_submissions_serialize_rounds_and_wait_mode_rejects_duplicates(self):
        proto = self.root / "index.html"
        proto.write_text("<html><body>Concurrent</body></html>", encoding="utf-8")
        out_dir = self.root / "out"
        server, url, _ = self.start_server(["--prototype", str(proto), "--out-dir", str(out_dir)])

        barrier = threading.Barrier(4)

        def submit_one(idx: int) -> int:
            barrier.wait(timeout=5)
            with post_json(
                url + "api/review",
                {"notes": [{"context": f"screen-{idx}", "text": f"note {idx}", "attachments": []}]},
                {"X-Review-Token": server.token},
            ) as resp:
                self.assertEqual(resp.status, 200)
                return json.loads(resp.read().decode("utf-8"))["round"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            rounds = list(pool.map(submit_one, range(4)))

        self.assertEqual(sorted(rounds), [1, 2, 3, 4])
        for n in range(1, 5):
            self.assertTrue((out_dir / "rounds" / f"round-{n:02d}" / "review.json").is_file())

        # --wait mode must accept only one submission and reject concurrent duplicates
        wait_dir = self.root / "out-wait"
        wait_server, wait_url, wait_thread = self.start_server([
            "--prototype", str(proto),
            "--out-dir", str(wait_dir),
            "--wait",
        ])
        wait_barrier = threading.Barrier(2)

        def submit_wait(idx: int) -> int:
            wait_barrier.wait(timeout=5)
            try:
                with post_json(
                    wait_url + "api/review",
                    {"notes": [{"context": "wait", "text": f"wait {idx}", "attachments": []}]},
                    {"X-Review-Token": wait_server.token},
                ) as resp:
                    return resp.status
            except HTTPError as err:
                code = err.code
                err.close()
                return code
            except URLError:
                return 409

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(submit_wait, range(2)))

        wait_thread.join(timeout=3)
        self.assertFalse(wait_thread.is_alive())
        self.assertEqual(statuses.count(200), 1)
        self.assertEqual(statuses.count(409), 1)
        saved_rounds = [p.name for p in (wait_dir / "rounds").iterdir() if p.is_dir()]
        self.assertEqual(saved_rounds, ["round-01"])

    def test_wrapper_navigation_during_draft_restores_new_context_after_queue(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available")
        template = (SCRIPT_PATH.parents[1] / "references" / "review-shell.html").read_text(encoding="utf-8")
        match = re.search(r"<script>(.*)</script>", template, re.S)
        self.assertIsNotNone(match)
        script_body = match.group(1)

        harness = r"""
const vm = require("vm");
const scriptSrc = process.argv[1];
const config = {
  mode: "wrapper",
  title: "Wrapper Nav Test",
  prototypeUrl: "/proto/index.html",
  defaultTag: "screen-a",
  token: "tok",
  waitMode: false,
  previousRounds: [],
  nextRound: 1,
  agentNote: "",
};

function makeClassList() {
  const set = new Set();
  return {
    add: (...c) => c.forEach(x => set.add(x)),
    remove: (...c) => c.forEach(x => set.delete(x)),
    toggle: (c, force) => {
      if (force === undefined) { if (set.has(c)) set.delete(c); else set.add(c); }
      else if (force) set.add(c); else set.delete(c);
    },
    contains: (c) => set.has(c),
  };
}

function makeEl(tag, id = "") {
  const listeners = new Map();
  const attrs = new Map();
  const children = [];
  const el = {
    tagName: tag.toUpperCase(),
    id,
    value: "",
    textContent: "",
    hidden: false,
    disabled: false,
    style: {},
    dataset: {},
    classList: makeClassList(),
    contentWindow: tag === "iframe" ? { isFrameWin: true } : null,
    get childElementCount() { return children.length; },
    append(...nodes) { children.push(...nodes); },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k) ?? null; },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    dispatch(type, evt = {}) {
      for (const fn of (listeners.get(type) || [])) fn(evt);
    },
    click() { this.dispatch("click", { stopPropagation() {} }); },
    focus() {},
    showModal() {},
    close() {},
  };
  return el;
}

const byId = new Map();
const docListeners = new Map();
const winListeners = new Map();
const storage = new Map();
const createdIframes = [];

const ids = [
  "app-title", "mode-badge", "manifest-controls", "tour-bar", "tour-stops",
  "other-states", "brief-box", "brief-title", "brief-list", "btn-focus-preset",
  "stage", "workspace", "presence-dot", "presence-text", "round-pill", "thread",
  "context-tag", "btn-verdict-ok", "btn-verdict-reject", "btn-tour-approve",
  "btn-tour-reject", "btn-toggle-drawer", "toggle-label", "btn-rail-expand",
  "rail-count", "btn-close-drawer", "drawer-scrim", "composer", "note-input",
  "draft-thumbs", "file-input", "btn-add-note", "status-banner", "btn-copy-md",
  "btn-submit", "submit-label", "lightbox", "lightbox-img", "lightbox-name",
  "lightbox-close", "btn-flip", "btn-side", "btn-before", "btn-after",
  "btn-theme", "btn-scale", "btn-prev", "btn-next",
];
for (const id of ids) byId.set(id, makeEl("div", id));

const sandbox = {
  console,
  URL,
  URLSearchParams,
  Intl,
  setTimeout,
  clearTimeout,
  localStorage: {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
  },
  document: {
    getElementById: (id) => byId.get(id) || null,
    querySelectorAll: () => [],
    createElement: (tag) => {
      const el = makeEl(tag);
      if (tag === "iframe") createdIframes.push(el);
      return el;
    },
    addEventListener: (type, fn) => {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
  },
  window: {
    innerWidth: 1280,
    location: { origin: "http://localhost:9999", href: "http://localhost:9999/" },
    addEventListener: (type, fn) => {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push(fn);
    },
  },
};
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
const code = scriptSrc.replace("__PAYLOAD__", JSON.stringify(config))
  + "\n;globalThis.__TEST__ = { state, els };";
vm.runInContext(code, ctx);

const { state, els } = sandbox.__TEST__;
const iframe = createdIframes[0];
if (!iframe || iframe.getAttribute("sandbox") !== "allow-scripts allow-forms allow-popups") {
  throw new Error("Expected sandboxed wrapper iframe without allow-same-origin");
}

// Start drafting on A
els.noteInput.value = "Fix header on A";
els.noteInput.dispatch("input");
if (els.contextTag.value !== "screen-a") throw new Error("Expected initial context screen-a");

// Navigate wrapper iframe to B while draft for A is active
for (const fn of (winListeners.get("message") || [])) {
  fn({ source: iframe.contentWindow, data: { type: "ui-craft:context", hash: "#state=screen-b" } });
}
if (els.contextTag.value !== "screen-a") {
  throw new Error("Draft context should remain screen-a during navigation, got " + els.contextTag.value);
}

// Queue A's note -> must attribute to screen-a and immediately restore screen-b
els.addNote.click();
if (state.notes.length !== 1 || state.notes[0].screenId !== "screen-a" || state.notes[0].context !== "screen-a") {
  throw new Error("First note attributed wrong: " + JSON.stringify(state.notes[0]));
}
if (els.contextTag.value !== "screen-b") {
  throw new Error("Context should restore to screen-b after queueing A, got " + els.contextTag.value);
}

// Next note typed on B must be attributed to screen-b
els.noteInput.value = "Fix footer on B";
els.noteInput.dispatch("input");
els.addNote.click();
if (state.notes.length !== 2 || state.notes[1].screenId !== "screen-b" || state.notes[1].context !== "screen-b") {
  throw new Error("Second note attributed wrong: " + JSON.stringify(state.notes[1]));
}
console.log("WRAPPER_NAV_OK");
"""
        proc = subprocess.run(
            [node, "-e", harness, script_body],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        self.assertIn("WRAPPER_NAV_OK", proc.stdout)

    def test_delayed_filereader_preserves_context_and_blocks_premature_queue_or_send(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available")
        template = (SCRIPT_PATH.parents[1] / "references" / "review-shell.html").read_text(encoding="utf-8")
        match = re.search(r"<script>(.*)</script>", template, re.S)
        self.assertIsNotNone(match)
        script_body = match.group(1)

        harness = r"""
const vm = require("vm");
const scriptSrc = process.argv[1];
const pngDataUrl = process.argv[2];
const config = {
  mode: "manifest",
  title: "Async Paste Test",
  token: "tok",
  waitMode: false,
  previousRounds: [],
  nextRound: 1,
  agentNote: "",
  manifest: {
    title: "Async Paste Test",
    tour: [
      { id: "screen-a", label: "Screen A", afterHtml: "<html><body>A</body></html>" },
      { id: "screen-b", label: "Screen B", afterHtml: "<html><body>B</body></html>" },
    ],
    otherStates: [],
  },
};

function makeClassList() {
  const set = new Set();
  return {
    add: (...c) => c.forEach(x => set.add(x)),
    remove: (...c) => c.forEach(x => set.delete(x)),
    toggle: (c, force) => {
      if (force === undefined) { if (set.has(c)) set.delete(c); else set.add(c); }
      else if (force) set.add(c); else set.delete(c);
    },
    contains: (c) => set.has(c),
  };
}

function makeEl(tag, id = "") {
  const listeners = new Map();
  const attrs = new Map();
  const children = [];
  return {
    tagName: tag.toUpperCase(),
    id,
    value: "",
    textContent: "",
    hidden: false,
    disabled: false,
    style: {},
    dataset: {},
    classList: makeClassList(),
    contentWindow: tag === "iframe" ? { isFrameWin: true } : null,
    get childElementCount() { return children.length; },
    append(...nodes) { children.push(...nodes); },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k) ?? null; },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    dispatch(type, evt = {}) {
      for (const fn of (listeners.get(type) || [])) fn(evt);
    },
    click() { this.dispatch("click", { stopPropagation() {} }); },
    focus() {},
    showModal() {},
    close() {},
  };
}

const byId = new Map();
const docListeners = new Map();
const winListeners = new Map();
const storage = new Map();
const pendingReaders = [];
const fetchCalls = [];

const ids = [
  "app-title", "mode-badge", "manifest-controls", "tour-bar", "tour-stops",
  "other-states", "brief-box", "brief-title", "brief-list", "btn-focus-preset",
  "stage", "workspace", "presence-dot", "presence-text", "round-pill", "thread",
  "context-tag", "btn-verdict-ok", "btn-verdict-reject", "btn-tour-approve",
  "btn-tour-reject", "btn-toggle-drawer", "toggle-label", "btn-rail-expand",
  "rail-count", "btn-close-drawer", "drawer-scrim", "composer", "note-input",
  "draft-thumbs", "file-input", "btn-add-note", "status-banner", "btn-copy-md",
  "btn-submit", "submit-label", "lightbox", "lightbox-img", "lightbox-name",
  "lightbox-close", "btn-flip", "btn-side", "btn-before", "btn-after",
  "btn-theme", "btn-scale", "btn-prev", "btn-next",
];
for (const id of ids) byId.set(id, makeEl("div", id));

class DelayedFileReader {
  readAsDataURL(file) {
    pendingReaders.push({ reader: this, file });
  }
}

const sandbox = {
  console,
  URL,
  URLSearchParams,
  Intl,
  setTimeout,
  clearTimeout,
  FileReader: DelayedFileReader,
  fetch: async (url, init) => {
    fetchCalls.push({ url, body: JSON.parse(init.body) });
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        round: 1,
        attachments: ["a.png"],
        markdown: "# ok",
        roundSummary: { round: 1, verdicts: {}, notes: [] },
      }),
    };
  },
  localStorage: {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
  },
  document: {
    getElementById: (id) => byId.get(id) || null,
    querySelectorAll: () => [],
    createElement: (tag) => makeEl(tag),
    addEventListener: (type, fn) => {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
  },
  window: {
    innerWidth: 1280,
    location: { origin: "http://localhost:9999", href: "http://localhost:9999/" },
    addEventListener: (type, fn) => {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push(fn);
    },
  },
};
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
const code = scriptSrc.replace("__PAYLOAD__", JSON.stringify(config))
  + "\n;globalThis.__TEST__ = { state, els, selectStop, addImageFiles, queueDraftNote, submitReview };";
vm.runInContext(code, ctx);

(async () => {
  const { state, els, selectStop, addImageFiles, queueDraftNote, submitReview } = sandbox.__TEST__;

  // 1. Start pasting screenshot on Screen A (FileReader has NOT finished yet)
  const pasteJob1 = addImageFiles([{ name: "shot-a.png", type: "image/png", size: 68 }]);
  if (pendingReaders.length !== 1) throw new Error("Expected 1 pending FileReader");

  // Navigate to Screen B while FileReader is still pending
  selectStop("screen-b", false);
  if (!els.contextTag.value.startsWith("Screen A")) {
    throw new Error("Context should remain Screen A while read is pending, got " + els.contextTag.value);
  }

  // Click Queue BEFORE FileReader finishes -> must NOT overtake pending read
  const queuePromise = queueDraftNote(false);
  await Promise.resolve();
  if (state.notes.length !== 0) {
    throw new Error("Queue overtook pending FileReader");
  }

  // Now complete FileReader #1
  const r1 = pendingReaders.shift();
  r1.reader.result = pngDataUrl;
  r1.reader.onload();
  await pasteJob1;
  await queuePromise;

  if (state.notes.length !== 1 || state.notes[0].screenId !== "screen-a" || state.notes[0].attachments.length !== 1) {
    throw new Error("Queued screenshot attributed wrongly: " + JSON.stringify(state.notes));
  }
  if (!els.contextTag.value.startsWith("Screen B")) {
    throw new Error("Context should switch to Screen B after queueing A, got " + els.contextTag.value);
  }

  // 2. Start pasting screenshot on Screen B, navigate back to A, click Send BEFORE FileReader completes
  const pasteJob2 = addImageFiles([{ name: "shot-b.png", type: "image/png", size: 68 }]);
  selectStop("screen-a", false);
  const submitPromise = submitReview();
  await Promise.resolve();
  if (fetchCalls.length !== 0) {
    throw new Error("Send overtook pending FileReader");
  }

  const r2 = pendingReaders.shift();
  r2.reader.result = pngDataUrl;
  r2.reader.onload();
  await pasteJob2;
  await submitPromise;

  if (fetchCalls.length !== 1) throw new Error("Expected exactly 1 fetch call");
  const sentNotes = fetchCalls[0].body.notes;
  if (sentNotes.length !== 2) throw new Error("Expected 2 notes in POST, got " + sentNotes.length);
  if (sentNotes[1].screenId !== "screen-b" || sentNotes[1].attachments.length !== 1) {
    throw new Error("Second screenshot attributed wrongly in POST: " + JSON.stringify(sentNotes[1]));
  }
  console.log("DELAYED_READER_OK");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        proc = subprocess.run(
            [node, "-e", harness, script_body, TINY_PNG_DATA_URL],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        self.assertIn("DELAYED_READER_OK", proc.stdout)

    def test_submission_locks_mutations_and_prevents_silent_loss_during_delayed_fetch(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available")
        template = (SCRIPT_PATH.parents[1] / "references" / "review-shell.html").read_text(encoding="utf-8")
        match = re.search(r"<script>(.*)</script>", template, re.S)
        self.assertIsNotNone(match)
        script_body = match.group(1)

        harness = r"""
const vm = require("vm");
const scriptSrc = process.argv[1];
const pngDataUrl = process.argv[2];
const config = {
  mode: "manifest",
  title: "Delayed Fetch Test",
  token: "tok",
  waitMode: false,
  previousRounds: [],
  nextRound: 1,
  agentNote: "",
  manifest: {
    title: "Delayed Fetch Test",
    tour: [
      { id: "screen-a", label: "Screen A", afterHtml: "<html><body>A</body></html>" },
    ],
    otherStates: [],
  },
};

function makeClassList() {
  const set = new Set();
  return {
    add: (...c) => c.forEach(x => set.add(x)),
    remove: (...c) => c.forEach(x => set.delete(x)),
    toggle: (c, force) => {
      if (force === undefined) { if (set.has(c)) set.delete(c); else set.add(c); }
      else if (force) set.add(c); else set.delete(c);
    },
    contains: (c) => set.has(c),
  };
}

function makeEl(tag, id = "") {
  const listeners = new Map();
  const attrs = new Map();
  const children = [];
  return {
    tagName: tag.toUpperCase(),
    id,
    value: "",
    textContent: "",
    hidden: false,
    disabled: false,
    style: {},
    dataset: {},
    classList: makeClassList(),
    contentWindow: tag === "iframe" ? { isFrameWin: true } : null,
    get childElementCount() { return children.length; },
    append(...nodes) { children.push(...nodes); },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k) ?? null; },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    dispatch(type, evt = {}) {
      for (const fn of (listeners.get(type) || [])) fn(evt);
    },
    click() { this.dispatch("click", { stopPropagation() {} }); },
    focus() {},
    showModal() {},
    close() {},
  };
}

const byId = new Map();
const docListeners = new Map();
const winListeners = new Map();
const storage = new Map();
let readerCalls = 0;
let resolveFetch;
const fetchCalls = [];

const ids = [
  "app-title", "mode-badge", "manifest-controls", "tour-bar", "tour-stops",
  "other-states", "brief-box", "brief-title", "brief-list", "btn-focus-preset",
  "stage", "workspace", "presence-dot", "presence-text", "round-pill", "thread",
  "context-tag", "btn-verdict-ok", "btn-verdict-reject", "btn-tour-approve",
  "btn-tour-reject", "btn-toggle-drawer", "toggle-label", "btn-rail-expand",
  "rail-count", "btn-close-drawer", "drawer-scrim", "composer", "note-input",
  "draft-thumbs", "file-input", "btn-add-note", "status-banner", "btn-copy-md",
  "btn-submit", "submit-label", "lightbox", "lightbox-img", "lightbox-name",
  "lightbox-close", "btn-flip", "btn-side", "btn-before", "btn-after",
  "btn-theme", "btn-scale", "btn-prev", "btn-next",
];
for (const id of ids) byId.set(id, makeEl("div", id));

class CountingFileReader {
  readAsDataURL() {
    readerCalls += 1;
    this.result = pngDataUrl;
    if (this.onload) this.onload();
  }
}

const sandbox = {
  console,
  URL,
  URLSearchParams,
  Intl,
  setTimeout,
  clearTimeout,
  FileReader: CountingFileReader,
  fetch: (url, init) => {
    fetchCalls.push({ url, body: JSON.parse(init.body) });
    return new Promise((resolve) => {
      resolveFetch = () => resolve({
        ok: true,
        status: 200,
        json: async () => ({
          ok: true,
          round: 1,
          attachments: [],
          markdown: "# ok",
          roundSummary: { round: 1, verdicts: {}, notes: [] },
        }),
      });
    });
  },
  localStorage: {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
  },
  document: {
    getElementById: (id) => byId.get(id) || null,
    querySelectorAll: () => [],
    createElement: (tag) => makeEl(tag),
    addEventListener: (type, fn) => {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
  },
  window: {
    innerWidth: 1280,
    location: { origin: "http://localhost:9999", href: "http://localhost:9999/" },
    addEventListener: (type, fn) => {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push(fn);
    },
  },
};
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
const code = scriptSrc.replace("__PAYLOAD__", JSON.stringify(config))
  + "\n;globalThis.__TEST__ = { state, els, submitReview, addImageFiles, toggleCurrentVerdict, queueDraftNote };";
vm.runInContext(code, ctx);

(async () => {
  const { state, els, submitReview, addImageFiles, toggleCurrentVerdict, queueDraftNote } = sandbox.__TEST__;

  els.noteInput.value = "Round 1 feedback";
  els.noteInput.dispatch("input");

  // Start submission with delayed fetch
  const submitPromise = submitReview();
  await Promise.resolve();
  if (fetchCalls.length !== 1) throw new Error("Expected fetch to be in flight");

  // Verify composer and verdict controls are locked during in-flight submission
  for (const name of ["noteInput", "contextTag", "fileInput", "addNote", "verdictOk", "verdictReject", "tourApprove", "tourReject", "submit"]) {
    if (!els[name].disabled) throw new Error("Expected control to be disabled during submit: " + name);
  }

  // Attempt mutations while fetch is in flight: all must be blocked
  toggleCurrentVerdict("rejected");
  await addImageFiles([{ name: "late.png", type: "image/png", size: 68 }]);
  const queuedDuringSubmit = await queueDraftNote(false);
  if (readerCalls !== 0) throw new Error("Image ingestion should be blocked during submit");
  if (queuedDuringSubmit) throw new Error("Queueing should be blocked during submit");
  if (state.verdicts["screen-a"]) throw new Error("Verdict mutation should be blocked during submit");

  // Even if text were injected programmatically mid-flight, completion must not wipe it
  els.noteInput.value = "Unsent follow-up";
  resolveFetch();
  await submitPromise;

  if (els.noteInput.value !== "Unsent follow-up") {
    throw new Error("Text written during submit was silently deleted");
  }
  if (state.roundNumber !== 2) throw new Error("Expected round 2 after submit");
  for (const name of ["noteInput", "contextTag", "fileInput", "addNote", "verdictOk", "verdictReject", "tourApprove", "tourReject", "submit"]) {
    if (els[name].disabled) throw new Error("Expected control to unlock after submit: " + name);
  }
  console.log("DELAYED_FETCH_OK");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        proc = subprocess.run(
            [node, "-e", harness, script_body, TINY_PNG_DATA_URL],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        self.assertIn("DELAYED_FETCH_OK", proc.stdout)

    def test_prior_round_approvals_carry_over_and_respect_notes_and_clears(self):
        proto = self.root / "index.html"
        proto.write_text("<html><body>Carryover</body></html>", encoding="utf-8")
        out_dir = self.root / "out"

        server1, url1, _ = self.start_server(["--prototype", str(proto), "--out-dir", str(out_dir)])
        with post_json(
            url1 + "api/review",
            {
                "title": "Carryover",
                "verdicts": {
                    "screen-a": "approved",
                    "screen-b": "approved",
                    "screen-d": "approved",
                },
                "notes": [
                    {"screenId": "screen-c", "context": "Screen C", "text": "Fix spacing", "attachments": []},
                    {"screenId": "screen-d", "context": "Screen D", "text": "Typo in title", "attachments": []},
                ],
            },
            {"X-Review-Token": server1.token},
        ) as resp:
            self.assertEqual(resp.status, 200)

        rounds_after_r1 = MOD.load_previous_rounds(out_dir)
        self.assertEqual(MOD.compute_prior_approvals(rounds_after_r1), {"screen-a": 1, "screen-b": 1})

        server2, url2, _ = self.start_server(["--prototype", str(proto), "--out-dir", str(out_dir)])
        with post_json(
            url2 + "api/review",
            {
                "title": "Carryover",
                "verdicts": {"screen-c": "approved"},
                "clearedPriorApprovals": ["screen-b"],
                "notes": [],
            },
            {"X-Review-Token": server2.token},
        ) as resp:
            self.assertEqual(resp.status, 200)
            r2 = json.loads(resp.read().decode("utf-8"))

        md2 = Path(r2["reviewPath"]).read_text(encoding="utf-8")
        self.assertIn("- **screen-c**: Approved", md2)
        self.assertIn("- **screen-a**: Approved (Round 1)", md2)
        self.assertIn("- **screen-b**: Approval cleared", md2)
        self.assertNotIn("**screen-b**: Approved", md2)
        self.assertNotIn("screen-d", md2)

        rounds_after_r2 = MOD.load_previous_rounds(out_dir)
        self.assertEqual(rounds_after_r2[1]["clearedPriorApprovals"], ["screen-b"])
        self.assertEqual(MOD.compute_prior_approvals(rounds_after_r2), {"screen-a": 1, "screen-c": 2})

        # Clear-only submission (no notes, no verdicts) must succeed and remove prior approval
        server3, url3, _ = self.start_server(["--prototype", str(proto), "--out-dir", str(out_dir)])
        with post_json(
            url3 + "api/review",
            {
                "title": "Carryover",
                "verdicts": {},
                "clearedPriorApprovals": ["screen-a"],
                "notes": [],
            },
            {"X-Review-Token": server3.token},
        ) as resp:
            self.assertEqual(resp.status, 200)
            r3 = json.loads(resp.read().decode("utf-8"))

        md3 = Path(r3["reviewPath"]).read_text(encoding="utf-8")
        self.assertIn("- **screen-c**: Approved (Round 2)", md3)
        self.assertIn("- **screen-a**: Approval cleared", md3)
        self.assertNotIn("**screen-a**: Approved", md3)
        self.assertEqual(MOD.compute_prior_approvals(MOD.load_previous_rounds(out_dir)), {"screen-c": 2})

    def test_approvals_update_panel_counters_and_persist_across_rounds_in_ui(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available")
        template = (SCRIPT_PATH.parents[1] / "references" / "review-shell.html").read_text(encoding="utf-8")
        match = re.search(r"<script>(.*)</script>", template, re.S)
        self.assertIsNotNone(match)
        script_body = match.group(1)

        harness = r"""
const vm = require("vm");
const scriptSrc = process.argv[1];

function runWithConfig(config) {
  function makeClassList() {
    const set = new Set();
    return {
      add: (...c) => c.forEach(x => set.add(x)),
      remove: (...c) => c.forEach(x => set.delete(x)),
      toggle: (c, force) => {
        if (force === undefined) { if (set.has(c)) set.delete(c); else set.add(c); }
        else if (force) set.add(c); else set.delete(c);
      },
      contains: (c) => set.has(c),
    };
  }

  function makeEl(tag, id = "") {
    const listeners = new Map();
    const attrs = new Map();
    const children = [];
    let _text = "";
    let _className = "";
    return {
      tagName: tag.toUpperCase(),
      id,
      value: "",
      title: "",
      hidden: false,
      disabled: false,
      style: {},
      dataset: {},
      classList: makeClassList(),
      children,
      contentWindow: tag === "iframe" ? { isFrameWin: true } : null,
      get className() { return _className; },
      set className(v) { _className = String(v); },
      get textContent() { return _text; },
      set textContent(v) {
        _text = String(v);
        if (_text === "") children.length = 0;
      },
      get childElementCount() { return children.length; },
      append(...nodes) { children.push(...nodes); },
      setAttribute(k, v) { attrs.set(k, String(v)); },
      getAttribute(k) { return attrs.get(k) ?? null; },
      addEventListener(type, fn) {
        if (!listeners.has(type)) listeners.set(type, []);
        listeners.get(type).push(fn);
      },
      dispatch(type, evt = {}) {
        for (const fn of (listeners.get(type) || [])) fn(evt);
      },
      click() { this.dispatch("click", { stopPropagation() {} }); },
      focus() {},
      showModal() {},
      close() {},
    };
  }

  const byId = new Map();
  const storage = new Map();
  const fetchCalls = [];
  const ids = [
    "app-title", "mode-badge", "manifest-controls", "tour-bar", "tour-stops",
    "other-states", "brief-box", "brief-title", "brief-list", "btn-focus-preset",
    "stage", "workspace", "presence-dot", "presence-text", "round-pill", "thread",
    "context-tag", "btn-verdict-ok", "btn-verdict-reject", "btn-tour-approve",
    "btn-tour-reject", "btn-toggle-drawer", "toggle-label", "btn-rail-expand",
    "rail-count", "btn-close-drawer", "drawer-scrim", "composer", "note-input",
    "draft-thumbs", "file-input", "btn-add-note", "status-banner", "btn-copy-md",
    "btn-submit", "submit-label", "lightbox", "lightbox-img", "lightbox-name",
    "lightbox-close", "btn-flip", "btn-side", "btn-before", "btn-after",
    "btn-theme", "btn-scale", "btn-prev", "btn-next",
  ];
  for (const id of ids) byId.set(id, makeEl("div", id));

  const sandbox = {
    console,
    URL,
    URLSearchParams,
    Intl,
    setTimeout: () => 0,
    clearTimeout: () => {},
    fetch: async (url, init) => {
      const body = JSON.parse(init.body);
      fetchCalls.push(body);
      return {
        ok: true,
        status: 200,
        json: async () => ({
          ok: true,
          round: config.nextRound || 1,
          attachments: [],
          markdown: "# ok",
          roundSummary: {
            round: config.nextRound || 1,
            verdicts: body.verdicts,
            clearedPriorApprovals: body.clearedPriorApprovals || [],
            notes: body.notes,
          },
        }),
      };
    },
    localStorage: {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
      removeItem: (k) => storage.delete(k),
    },
    document: {
      getElementById: (id) => byId.get(id) || null,
      querySelectorAll: () => [],
      createElement: (tag) => makeEl(tag),
      addEventListener: () => {},
    },
    window: {
      innerWidth: 1280,
      location: { origin: "http://localhost:9999", href: "http://localhost:9999/" },
      addEventListener: () => {},
    },
  };
  sandbox.globalThis = sandbox;
  const ctx = vm.createContext(sandbox);
  const code = scriptSrc.replace("__PAYLOAD__", JSON.stringify(config))
    + "\n;globalThis.__TEST__ = { state, els, selectStop, toggleCurrentVerdict, submitReview, buildClientMarkdown };";
  vm.runInContext(code, ctx);
  return { ...sandbox.__TEST__, fetchCalls };
}

function findNodes(root, pred, out = []) {
  if (pred(root)) out.push(root);
  for (const child of (root.children || [])) findNodes(child, pred, out);
  return out;
}

(async () => {
  const manifest = {
    title: "History Test",
    tour: [
      { id: "screen-a", label: "Screen A", afterHtml: "<html><body>A</body></html>" },
      { id: "screen-b", label: "Screen B", afterHtml: "<html><body>B</body></html>" },
      { id: "screen-c", label: "Screen C", afterHtml: "<html><body>C</body></html>" },
    ],
    otherStates: [],
  };

  // Round 1: approve A and B -> counters and thread reflect approvals
  const r1 = runWithConfig({
    mode: "manifest",
    title: "History Test",
    token: "tok",
    waitMode: true,
    previousRounds: [],
    nextRound: 1,
    agentNote: "",
    manifest,
  });

  r1.toggleCurrentVerdict("approved");
  r1.selectStop("screen-b", false);
  r1.toggleCurrentVerdict("approved");
  r1.selectStop("screen-c", false);

  if (r1.els.railCount.textContent !== "2" || r1.els.railCount.classList.contains("empty")) {
    throw new Error("Expected railCount=2 after 2 approvals, got " + r1.els.railCount.textContent);
  }
  if (r1.els.toggleLabel.textContent !== "Agent (2 ✓)") {
    throw new Error("Expected Agent (2 ✓), got " + r1.els.toggleLabel.textContent);
  }
  if (r1.els.submitLabel.textContent !== "↑ Send (2 ✓)") {
    throw new Error("Expected ↑ Send (2 ✓), got " + r1.els.submitLabel.textContent);
  }

  // Clicking a verdict chip in the thread jumps back to Screen A
  const chips = findNodes(r1.els.thread, n => n.className && n.className.includes("verdict-chip"));
  if (chips.length !== 2) throw new Error("Expected 2 verdict chips in thread, got " + chips.length);
  chips[0].click();
  if (r1.state.stopId !== "screen-a") throw new Error("Clicking verdict chip did not jump to screen-a");

  // Add a note on Screen C -> rail count becomes 3
  r1.selectStop("screen-c", false);
  r1.els.noteInput.value = "Fix button alignment";
  r1.els.noteInput.dispatch("input");
  if (r1.els.railCount.textContent !== "3") {
    throw new Error("Expected railCount=3 with 2 approvals + 1 note, got " + r1.els.railCount.textContent);
  }
  if (r1.els.toggleLabel.textContent !== "Agent (1 · 2 ✓)") {
    throw new Error("Expected Agent (1 · 2 ✓), got " + r1.els.toggleLabel.textContent);
  }

  // Submit Round 1 in --wait mode -> approved tour chips stay green
  await r1.submitReview();
  const tourChipsAfterSubmit = r1.els.tourStops.children;
  if (!tourChipsAfterSubmit[0].className.includes("state-ok") || !tourChipsAfterSubmit[1].className.includes("state-ok")) {
    throw new Error("Approved tour chips lost state-ok after submit");
  }

  // Round 2: starts on first unreviewed stop (screen-c) while screen-a & screen-b stay approved
  const r2 = runWithConfig({
    mode: "manifest",
    title: "History Test",
    token: "tok",
    waitMode: false,
    previousRounds: [{
      round: 1,
      roundId: "round-01",
      submittedAt: "2027-01-02T00:00:00Z",
      agentNote: "Round 1",
      verdicts: { "screen-a": "approved", "screen-b": "approved" },
      clearedPriorApprovals: [],
      notes: [{ index: 1, screenId: "screen-c", context: "Screen C", text: "Fix alignment", attachments: [] }],
    }],
    nextRound: 2,
    agentNote: "Fixed alignment",
    manifest,
  });

  if (r2.state.stopId !== "screen-c") {
    throw new Error("Expected Round 2 to focus first unreviewed stop screen-c, got " + r2.state.stopId);
  }
  if (!r2.els.tourStops.children[0].className.includes("state-ok")
      || r2.els.tourStops.children[0].title !== "Approved in Round 1") {
    throw new Error("Expected screen-a to stay green with Round 1 title");
  }
  if (r2.els.tourStops.children[2].className.includes("state-ok")) {
    throw new Error("Expected screen-c to remain unreviewed in Round 2");
  }

  // Selecting screen-a shows Approved (R1); clicking it clears the carried-over approval
  r2.selectStop("screen-a", false);
  if (r2.els.tourApprove.textContent !== "✓ Approved (R1)" || r2.els.tourApprove.getAttribute("aria-pressed") !== "true") {
    throw new Error("Expected ✓ Approved (R1) button state, got " + r2.els.tourApprove.textContent);
  }
  r2.toggleCurrentVerdict("approved");
  if (!r2.state.clearedPriorApprovals.includes("screen-a")) {
    throw new Error("Expected screen-a in clearedPriorApprovals");
  }
  if (r2.els.tourApprove.textContent !== "✓ Approve" || r2.els.tourStops.children[0].className.includes("state-ok")) {
    throw new Error("Clearing prior approval should reset button and chip");
  }
  if (r2.els.railCount.textContent !== "1" || r2.els.toggleLabel.textContent !== "Agent (1 ↺)" || r2.els.submitLabel.textContent !== "↑ Send (1 ↺)") {
    throw new Error("Expected pending counters to reflect cleared prior approval: " + r2.els.railCount.textContent + " / " + r2.els.toggleLabel.textContent + " / " + r2.els.submitLabel.textContent);
  }

  // Clear-only submission must be allowed by the client
  await r2.submitReview();
  if (r2.fetchCalls.length !== 1 || JSON.stringify(r2.fetchCalls[0].clearedPriorApprovals) !== '["screen-a"]') {
    throw new Error("Expected clear-only POST with clearedPriorApprovals: " + JSON.stringify(r2.fetchCalls));
  }
  if (r2.els.tourStops.children[0].className.includes("state-ok")) {
    throw new Error("Cleared screen-a should stay unapproved after clear-only submit");
  }

  // Queuing a note on prior-approved screen-b suppresses its Approved (R1) button, chip, and export
  r2.selectStop("screen-b", false);
  if (r2.els.tourApprove.textContent !== "✓ Approved (R1)") {
    throw new Error("Expected screen-b to still show Approved (R1), got " + r2.els.tourApprove.textContent);
  }
  r2.els.noteInput.value = "Re-check spacing on B";
  r2.els.noteInput.dispatch("input");
  r2.els.addNote.click();
  if (r2.els.tourApprove.textContent !== "✓ Approve" || r2.els.tourApprove.getAttribute("aria-pressed") !== "false") {
    throw new Error("Queuing a note on screen-b must suppress Approved (R1) button, got " + r2.els.tourApprove.textContent);
  }
  if (!r2.els.tourStops.children[1].className.includes("state-changes")) {
    throw new Error("Expected screen-b chip to show state-changes");
  }
  const clientMd = r2.buildClientMarkdown();
  if (clientMd.includes("**Screen B**: Approved")) {
    throw new Error("Client markdown must exclude noted screen-b from carried approvals: " + clientMd);
  }
  console.log("APPROVAL_HISTORY_OK");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        proc = subprocess.run(
            [node, "-e", harness, script_body],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        self.assertIn("APPROVAL_HISTORY_OK", proc.stdout)

    def test_panel_defaults_collapsed_and_preview_bridge_blocks_navigation(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available")
        template = (SCRIPT_PATH.parents[1] / "references" / "review-shell.html").read_text(encoding="utf-8")
        match = re.search(r"<script>(.*)</script>", template, re.S)
        self.assertIsNotNone(match)
        script_body = match.group(1)

        harness = r"""
const vm = require("vm");
const scriptSrc = process.argv[1];

function makeClassList() {
  const set = new Set();
  return {
    add: (...c) => c.forEach(x => set.add(x)),
    remove: (...c) => c.forEach(x => set.delete(x)),
    toggle: (c, force) => {
      if (force === undefined) { if (set.has(c)) set.delete(c); else set.add(c); }
      else if (force) set.add(c); else set.delete(c);
    },
    contains: (c) => set.has(c),
  };
}

function makeEl(tag, id = "") {
  const listeners = new Map();
  const attrs = new Map();
  const children = [];
  return {
    tagName: tag.toUpperCase(),
    id,
    value: "",
    textContent: "",
    hidden: false,
    disabled: false,
    style: {},
    dataset: {},
    classList: makeClassList(),
    contentWindow: tag === "iframe" ? { isFrameWin: true } : null,
    get childElementCount() { return children.length; },
    append(...nodes) { children.push(...nodes); },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k) ?? null; },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    dispatch(type, evt = {}) {
      for (const fn of (listeners.get(type) || [])) fn(evt);
    },
    click() { this.dispatch("click", { stopPropagation() {} }); },
    focus() {},
    showModal() {},
    close() {},
  };
}

const byId = new Map();
const storage = new Map();
const ids = [
  "app-title", "mode-badge", "manifest-controls", "tour-bar", "tour-stops",
  "other-states", "brief-box", "brief-title", "brief-list", "btn-focus-preset",
  "stage", "workspace", "presence-dot", "presence-text", "round-pill", "thread",
  "context-tag", "btn-verdict-ok", "btn-verdict-reject", "btn-tour-approve",
  "btn-tour-reject", "btn-toggle-drawer", "toggle-label", "btn-rail-expand",
  "rail-count", "btn-close-drawer", "drawer-scrim", "composer", "note-input",
  "draft-thumbs", "file-input", "btn-add-note", "status-banner", "btn-copy-md",
  "btn-submit", "submit-label", "lightbox", "lightbox-img", "lightbox-name",
  "lightbox-close", "btn-flip", "btn-side", "btn-before", "btn-after",
  "btn-theme", "btn-scale", "btn-prev", "btn-next",
];
for (const id of ids) byId.set(id, makeEl("div", id));

const config = {
  mode: "manifest",
  title: "Bridge Test",
  token: "tok",
  waitMode: false,
  previousRounds: [],
  nextRound: 1,
  agentNote: "",
  manifest: {
    title: "Bridge Test",
    tour: [{ id: "history", label: "History", afterHtml: "<html><body><form method=\"get\" action=\"#history\"></form></body></html>" }],
    otherStates: [],
  },
};

const sandbox = {
  console,
  URL,
  URLSearchParams,
  Intl,
  setTimeout,
  clearTimeout,
  localStorage: {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
  },
  document: {
    getElementById: (id) => byId.get(id) || null,
    querySelectorAll: () => [],
    createElement: (tag) => makeEl(tag),
    addEventListener: () => {},
  },
  window: {
    innerWidth: 1440,
    location: { origin: "http://localhost:9999", href: "http://localhost:9999/" },
    addEventListener: () => {},
  },
};
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(
  scriptSrc.replace("__PAYLOAD__", JSON.stringify(config))
  + "\n;globalThis.__TEST__ = { state, els, injectPrototypeBridge };",
  ctx
);

const { state, els, injectPrototypeBridge } = sandbox.__TEST__;
if (!state.panelCollapsed || !els.workspace.classList.contains("panel-collapsed")) {
  throw new Error("Expected agent panel to start collapsed on desktop when no pref is saved");
}
els.railCount.click();
if (state.panelCollapsed || els.workspace.classList.contains("panel-collapsed")) {
  throw new Error("Expected clicking rail-count to expand agent panel");
}

// Execute injected bridge script inside a mock iframe DOM and verify submit/link guards
const bridgedHtml = injectPrototypeBridge("<html><body>Hi</body></html>", "f-1");
const scriptMatch = bridgedHtml.match(/<script>(.*)<\/script>/s);
if (!scriptMatch) throw new Error("Bridge script not injected");

const frameDocListeners = new Map();
let scrolledTarget = null;
const frameSandbox = {
  document: {
    readyState: "complete",
    documentElement: { style: {} },
    body: { style: {}, scrollHeight: 800 },
    getElementById(id) {
      if (id === "history") {
        return { scrollIntoView() { scrolledTarget = id; } };
      }
      return null;
    },
    querySelector() { return null; },
    addEventListener(type, fn) {
      if (!frameDocListeners.has(type)) frameDocListeners.set(type, []);
      frameDocListeners.get(type).push(fn);
    },
  },
  window: {
    parent: { postMessage() {} },
    addEventListener() {},
  },
};
vm.runInNewContext(scriptMatch[1], frameSandbox);

function dispatchSubmit(method, formmethod = null) {
  let prevented = false;
  const evt = {
    defaultPrevented: false,
    target: { getAttribute: (k) => (k === "method" ? method : null) },
    submitter: formmethod ? { getAttribute: (k) => (k === "formmethod" ? formmethod : null) } : null,
    preventDefault() { prevented = true; this.defaultPrevented = true; },
  };
  for (const fn of (frameDocListeners.get("submit") || [])) fn(evt);
  return prevented;
}

function dispatchLinkClick(href, target = null) {
  let prevented = false;
  const link = {
    getAttribute: (k) => (k === "href" ? href : k === "target" ? target : null),
    closest: (sel) => (sel === "a[href]" ? link : null),
  };
  const evt = {
    defaultPrevented: false,
    target: link,
    preventDefault() { prevented = true; this.defaultPrevented = true; },
  };
  for (const fn of (frameDocListeners.get("click") || [])) fn(evt);
  return prevented;
}

if (!dispatchSubmit("get")) throw new Error("GET form submit must be prevented in srcdoc");
if (!dispatchSubmit("post")) throw new Error("POST form submit must be prevented in srcdoc");
if (dispatchSubmit("dialog")) throw new Error("method=dialog form submit must stay allowed");
if (dispatchSubmit("post", "dialog")) throw new Error("formmethod=dialog submit must stay allowed");
if (!dispatchLinkClick("/entries")) throw new Error("Root link navigation must be prevented in srcdoc");
if (!dispatchLinkClick("")) throw new Error("Empty href link must be prevented in srcdoc");
if (!dispatchLinkClick("#")) throw new Error("Bare hash link must be prevented in srcdoc");
scrolledTarget = null;
if (!dispatchLinkClick("#history")) throw new Error("Hash link default navigation must be prevented in srcdoc");
if (scrolledTarget !== "history") throw new Error("Hash link must explicitly scroll target into view, got " + scrolledTarget);
if (dispatchLinkClick("https://example.com", "_blank")) throw new Error("target=_blank link must stay allowed");

// Verify mobile defaults: fit scale, collapsible notes toggle, and body drawer-open lock
const mById = new Map();
const mIds = [...ids, "btn-brief-toggle"];
for (const id of mIds) mById.set(id, makeEl("div", id));
const mBody = makeEl("body");
const mConfig = {
  ...config,
  manifest: {
    title: "Mobile Test",
    tour: [{ id: "detail", label: "Detail", whatChanged: ["Bullet 1", "Bullet 2"], afterHtml: "<html><body>D</body></html>" }],
    otherStates: [],
  },
};
const mSandbox = {
  console,
  URL,
  URLSearchParams,
  Intl,
  setTimeout,
  clearTimeout,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  document: {
    body: mBody,
    getElementById: (id) => mById.get(id) || null,
    querySelectorAll: () => [],
    createElement: (tag) => makeEl(tag),
    addEventListener: () => {},
  },
  window: {
    innerWidth: 390,
    location: { origin: "http://localhost:9999", href: "http://localhost:9999/" },
    addEventListener: () => {},
  },
};
mSandbox.globalThis = mSandbox;
vm.runInContext(
  scriptSrc.replace("__PAYLOAD__", JSON.stringify(mConfig))
  + "\n;globalThis.__MTEST__ = { state, els };",
  vm.createContext(mSandbox)
);
const m = mSandbox.__MTEST__;
if (m.state.scale !== "fit") throw new Error("Expected mobile default scale=fit, got " + m.state.scale);
if (!m.els.briefBox.classList.contains("notes-collapsed")) {
  throw new Error("Expected mobile brief notes to start collapsed");
}
if (m.els.briefToggle.textContent !== "2 notes ▾") {
  throw new Error("Expected 2 notes toggle label, got " + m.els.briefToggle.textContent);
}
m.els.briefToggle.click();
if (m.els.briefBox.classList.contains("notes-collapsed") || m.els.briefToggle.textContent !== "Hide ▴") {
  throw new Error("Expected briefToggle click to expand mobile notes");
}
m.els.toggleDrawer.click();
if (!mBody.classList.contains("drawer-open")) {
  throw new Error("Expected opening mobile drawer to add drawer-open on body");
}

// Verify desktop brief notes start expanded and can be collapsed/restored
const dById = new Map();
for (const id of mIds) dById.set(id, makeEl("div", id));
const dStorage = new Map();
const dSandbox = {
  ...mSandbox,
  localStorage: {
    getItem: (k) => (dStorage.has(k) ? dStorage.get(k) : null),
    setItem: (k, v) => dStorage.set(k, String(v)),
    removeItem: (k) => dStorage.delete(k),
  },
  document: {
    ...mSandbox.document,
    getElementById: (id) => dById.get(id) || null,
  },
  window: { ...mSandbox.window, innerWidth: 1440 },
};
dSandbox.globalThis = dSandbox;
vm.runInContext(
  scriptSrc.replace("__PAYLOAD__", JSON.stringify(mConfig))
  + "\n;globalThis.__DTEST__ = { state, els };",
  vm.createContext(dSandbox)
);
const d = dSandbox.__DTEST__;
if (d.els.briefBox.classList.contains("notes-collapsed") || d.els.briefToggle.textContent !== "Hide ▴") {
  throw new Error("Expected desktop brief notes to start expanded with Hide toggle");
}
d.els.briefToggle.click();
if (!d.els.briefBox.classList.contains("notes-collapsed") || d.els.briefToggle.textContent !== "2 notes ▾") {
  throw new Error("Expected desktop briefToggle click to collapse notes");
}
const persistedPrefs = JSON.parse(dStorage.get("ui-craft:prefs:v1") || "{}");
if (persistedPrefs.notesCollapsed !== true) {
  throw new Error("Expected notesCollapsed preference to be persisted");
}

console.log("BRIDGE_AND_PANEL_OK");
"""
        proc = subprocess.run(
            [node, "-e", harness, script_body],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        self.assertIn("BRIDGE_AND_PANEL_OK", proc.stdout)

    def test_browser_srcdoc_hash_link_and_form_do_not_nest_review_shell(self):
        node = shutil.which("node")
        pw_bin = shutil.which("playwright")
        if not node or not pw_bin:
            self.skipTest("node and playwright are required for browser regression test")
        node_path = None
        for parent in Path(pw_bin).resolve().parents:
            if (parent / "playwright" / "package.json").is_file():
                node_path = str(parent)
                break
        if not node_path:
            self.skipTest("playwright node_modules directory not found")

        after_html = """<!doctype html>
<html>
<body style="margin:0;padding:16px">
  <a id="hash-link" href="#history">Jump to history</a>
  <form method="get" action="#history">
    <input type="hidden" name="from" value="r1" />
    <button id="submit-btn" type="submit">Compare selected</button>
  </form>
  <div style="height:1200px"></div>
  <section id="history">History Target</section>
</body>
</html>"""
        manifest = self.root / "manifest.json"
        manifest.write_text(
            json.dumps({
                "title": "Browser Guard Test",
                "tour": [{
                    "id": "history",
                    "label": "History",
                    "afterHtml": after_html,
                }],
                "otherStates": [],
            }),
            encoding="utf-8",
        )
        out_dir = self.root / "out"
        _, url, _ = self.start_server(["--manifest", str(manifest), "--out-dir", str(out_dir)])

        script = r"""
const { chromium } = require("playwright");
const url = process.argv[1];
async function launchBrowser() {
  try {
    return await chromium.launch();
  } catch (err) {
    try {
      return await chromium.launch({ channel: "chrome" });
    } catch (_) {
      throw err;
    }
  }
}
(async () => {
  const browser = await launchBrowser();
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    await page.goto(url, { waitUntil: "networkidle" });
    const frame = page.frameLocator("main#stage iframe").first();
    await frame.locator("#hash-link").waitFor();

    await frame.locator("#hash-link").click();
    await page.waitForTimeout(200);
    if (await frame.locator("#app-title").count() !== 0) {
      throw new Error("Hash link loaded a nested review shell inside srcdoc iframe");
    }
    if (await frame.locator("#history").textContent() !== "History Target") {
      throw new Error("Hash link navigated away from prototype content");
    }

    await frame.locator("#submit-btn").click();
    await page.waitForTimeout(200);
    if (await frame.locator("#app-title").count() !== 0) {
      throw new Error("Form submit loaded a nested review shell inside srcdoc iframe");
    }
    if (await frame.locator("#history").textContent() !== "History Target") {
      throw new Error("Form submit navigated away from prototype content");
    }
    console.log("BROWSER_SRCDOC_OK");
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        env = dict(os.environ)
        env["NODE_PATH"] = node_path + (os.pathsep + env["NODE_PATH"] if env.get("NODE_PATH") else "")
        proc = subprocess.run(
            [node, "-e", script, url],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        if proc.returncode != 0 and "Executable doesn't exist" in (proc.stderr or ""):
            self.skipTest("playwright chromium browser binary is not installed")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        self.assertIn("BROWSER_SRCDOC_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
