import base64
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


def script(name):
    path = Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


frames = script("frames")
transcript = script("transcript")
embed = script("embed")


class ScriptTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, module, *args):
        stdout = io.StringIO()
        with patch.object(sys, "argv", [module.__file__, *map(str, args)]), \
                contextlib.redirect_stdout(stdout):
            module.main()
        return stdout.getvalue()

    def fails(self, message, module, *args):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
            self.cli(module, *args)
        self.assertNotEqual(error.exception.code, 0)
        self.assertIn(message, stderr.getvalue() + str(error.exception))


class TranscriptTest(ScriptTest):
    def setUp(self):
        super().setUp()
        self.src = self.root / "captions.json3"
        self.dst = self.root / "transcript.txt"

    def test_sort_group_clean_and_stamp(self):
        events = [
            {"tStartMs": 3600000, "segs": [{"utf8": "end"}]},
            {"tStartMs": 15999.5, "segs": [{"utf8": " first\n"}, {"utf8": "line"}]},
            {"tStartMs": 16000, "segs": [{"utf8": "more"}]},
            {"tStartMs": 0, "segs": [None, {"utf8": None}, {"utf8": "start"}]},
        ]
        self.src.write_text(json.dumps({"events": events}))
        self.cli(transcript, self.src, self.dst, "--block", 15)
        self.assertEqual(self.dst.read_text(),
                         "[00:00] start\n[00:15] first line more\n[1:00:00] end\n")

    def test_invalid_document(self):
        for data in ([], None, 1, {}, {"events": None}, {"events": {}}):
            with self.subTest(data=data):
                self.src.write_text(json.dumps(data))
                self.fails("events list", transcript, self.src, self.dst)
        self.src.write_text("{")
        self.fails("cannot read captions", transcript, self.src, self.dst)
        self.fails("--block", transcript, self.src, self.dst, "--block", 0)
        self.assertFalse(self.dst.exists())

    def test_lone_surrogate_keeps_surrounding_text(self):
        self.dst.write_text("original")
        events = [{"tStartMs": 0, "segs": [{"utf8": "café \ud800 end"}]}]
        self.src.write_text(json.dumps({"events": events}))
        self.cli(transcript, self.src, self.dst)
        self.assertEqual(self.dst.read_text(encoding="utf-8"), "[00:00] café ? end\n")

    def test_deeply_nested_json_preserves_existing_transcript(self):
        self.dst.write_text("original")
        self.src.write_text("[]")
        with patch.object(json, "load", side_effect=RecursionError):
            self.fails("cannot read captions", transcript, self.src, self.dst)
        self.assertEqual(self.dst.read_text(), "original")

    def test_no_usable_captions_preserves_existing_transcript(self):
        events = [None, {}, {"segs": [{"utf8": "missing time"}]},
                  {"tStartMs": 0, "segs": None},
                  {"tStartMs": 0, "segs": [None, {"utf8": None}, {"utf8": " \n"}]}]
        for time in (None, True, "10", -1, float("inf"), float("nan")):
            events.append({"tStartMs": time, "segs": [{"utf8": "ignore"}]})
        self.dst.write_text("original")
        for batch in ([], events):
            self.src.write_text(json.dumps({"events": batch}))
            self.fails("no usable caption", transcript, self.src, self.dst)
            self.assertEqual(self.dst.read_text(), "original")
        events.append({"tStartMs": 42, "segs": [{"utf8": "keep"}]})
        self.src.write_text(json.dumps({"events": events}))
        self.cli(transcript, self.src, self.dst)
        self.assertEqual(self.dst.read_text(), "[00:00] keep\n")


class FramesTest(ScriptTest):
    def setUp(self):
        super().setUp()
        self.video = self.root / "test video.mp4"
        self.video.touch()
        mock = patch.object(subprocess, "run")
        self.run_tool = mock.start()
        self.addCleanup(mock.stop)
        self.run_tool.return_value = subprocess.CompletedProcess([], 0, "32.5", "")
        self.run_tool.side_effect = self.render

    def render(self, cmd, **kwargs):
        if cmd[0] == "ffmpeg":
            Path(cmd[-1]).write_bytes(b"media")
        return self.run_tool.return_value

    def test_local_regular_file_required(self):
        with contextlib.chdir(self.root):
            Path("-flag").touch()
            Path("file:test").touch()
            for video in ("missing", self.root, "-flag", "https://example.org/video",
                          "file:test", "pipe:0", "concat:test|test"):
                with self.subTest(video=video):
                    self.fails("regular local file", frames, "candidates", "--", video, ".")
        self.run_tool.assert_not_called()

    def test_reject_filter_injection(self):
        for crop in ("", "0:0", "1:2:3:-1", "1:2:3:4,scale=2:2",
                     "1:2:3:4;movie=x", "1:2:3:4\n", "1:2:3:４"):
            with self.subTest(crop=crop):
                self.fails("--crop", frames, "final", self.video, self.root, 0, "--crop", crop)
        self.run_tool.assert_not_called()

    def test_invalid_numeric_arguments(self):
        cases = {"candidates": ["--step 0", "--step -1", "--start -2", "--end -1"],
                 "final": ["-1", "0 --width -1", "0 --quality 1", "0 --quality 32"],
                 "clips": ["--chunk 9", "--fps 0", "--fps -1", "--fps nan",
                           "--fps inf", "--height 1"]}
        for mode, samples in cases.items():
            for sample in samples:
                with self.subTest(mode=mode, sample=sample):
                    self.fails("must be", frames, mode, self.video, self.root, *sample.split())
        self.run_tool.assert_not_called()

    def test_invalid_durations(self):
        for duration in ("", "N/A", "nan", "inf", "-1", "0"):
            with self.subTest(duration=duration):
                self.run_tool.return_value.stdout = duration
                self.fails("duration", frames, "candidates", self.video, self.root)

    def test_missing_executable_and_tool_error(self):
        self.run_tool.side_effect = FileNotFoundError
        for tool in ("ffmpeg", "ffprobe"):
            with self.assertRaisesRegex(SystemExit, f"{tool} not found"):
                frames.run([tool])
        self.run_tool.side_effect = None
        self.run_tool.return_value = subprocess.CompletedProcess([], 1, "", "bad input")
        self.fails("ffprobe failed: bad input", frames, "clips", self.video, self.root)
        self.assertEqual(self.run_tool.call_count, 3)

    def test_timeout_and_silent_output_failure(self):
        self.run_tool.side_effect = subprocess.TimeoutExpired("ffprobe", 600)
        self.fails("timed out", frames, "candidates", self.video, self.root)
        self.run_tool.side_effect = None
        self.fails("no output", frames, "final", self.video, self.root, 0)
        (self.root / "img/0000.jpg").touch()
        self.fails("no output", frames, "final", self.video, self.root, 0)

    def test_symlinked_frame_destination(self):
        (self.root / "img").symlink_to(self.root, target_is_directory=True)
        self.fails("symlinked output", frames, "final", self.video, self.root, 0)
        self.assertFalse((self.root / "0000.jpg").exists())

    def test_unsupported_probe_flag_keeps_stdin_closed(self):
        self.run_tool.side_effect = [
            subprocess.CompletedProcess([], 1, "", "option 'nostdin': Option not found"),
            subprocess.CompletedProcess([], 0, "10", "")]
        self.assertEqual(frames.duration(self.video), 10)
        first, second = self.run_tool.call_args_list
        self.assertIn("-nostdin", first.args[0])
        self.assertNotIn("-nostdin", second.args[0])
        self.assertEqual(second.kwargs["stdin"], subprocess.DEVNULL)

    def test_final_command_and_limits(self):
        self.cli(frames, "final", self.video, self.root, 3, "--crop", "640:480:1:2",
                 "--quality", 2)
        probe, capture = self.run_tool.call_args_list
        for call in (probe, capture):
            self.assertIn("-nostdin", call.args[0])
            self.assertEqual(call.kwargs["errors"], "replace")
            self.assertEqual(call.kwargs["stdin"], subprocess.DEVNULL)
            self.assertIn(str(self.video), call.args[0])
        self.assertIn("crop=640:480:1:2,scale=1000:-2", capture.args[0])
        self.assertTrue(capture.args[0][-1].endswith("img/0003.jpg"))
        self.cli(frames, "final", self.video, self.root, 0, "--width", 0, "--quality", 31)
        self.assertNotIn("-vf", self.run_tool.call_args.args[0])
        self.fails("past", frames, "final", self.video, self.root, 33)
        self.fails("no candidate", frames, "candidates", self.video, self.root, "--start", 40)

    def test_short_video(self):
        for seconds in ("0.1", "1", "2.9"):
            self.run_tool.return_value.stdout = seconds
            self.assertIn("sheet01.jpg: 0", self.cli(frames, "candidates", self.video, self.root))
            self.assertIn("0000.jpg", self.cli(frames, "final", self.video, self.root, 0))
            self.assertIn("clip01_", self.cli(frames, "clips", self.video, self.root))

    def test_contact_sheets_and_last_partial_clip(self):
        sheets = self.cli(frames, "candidates", self.video, self.root, "--start", 1,
                          "--end", 10, "--step", 1)
        self.assertEqual(sheets, "sheet01.jpg: 1 2 3 4 5 6 7 8 9\nsheet02.jpg: 10\n")
        self.assertEqual(self.run_tool.call_args.args[0].count("-i"), 3)
        clips = self.cli(frames, "clips", self.video, self.root, "--chunk", 16)
        self.assertIn("clip03_0032_0033.mp4", clips)


class EmbedTest(ScriptTest):
    def setUp(self):
        super().setUp()
        self.source = self.root / "summary.src.html"
        self.output = self.root / "summary.html"
        self.images = self.root / "img"
        self.images.mkdir()
        self.image = self.images / "0140.jpg"
        self.jpeg = b"\xff\xd8\xffimage"

    def test_embed_multiple(self):
        self.source.write_text("{{IMG:0140}} {{IMG:0140}}")
        self.image.write_bytes(self.jpeg)
        with contextlib.redirect_stdout(io.StringIO()):
            embed.main(self.root)
        uri = "data:image/jpeg;base64," + base64.b64encode(self.jpeg).decode()
        self.assertEqual(self.output.read_text(), f"{uri} {uri}")

    def test_missing_files_and_bad_magic(self):
        with self.assertRaisesRegex(SystemExit, "missing source"):
            embed.main(self.root)
        self.source.write_text("{{IMG:0140}}")
        with self.assertRaisesRegex(SystemExit, "missing image"):
            embed.main(self.root)
        for data in (b"", b"\xff\xd8x", b"<html>"):
            self.image.write_bytes(data)
            with self.assertRaisesRegex(SystemExit, "not a JPEG"):
                embed.main(self.root)
        self.assertFalse(self.output.exists())

    def test_symlink_escape(self):
        outside = self.root / "0140.jpg"
        outside.write_bytes(self.jpeg)
        self.source.write_text("{{IMG:0140}}")
        self.image.symlink_to(outside)
        with self.assertRaisesRegex(SystemExit, "escapes"):
            embed.main(self.root)
        self.image.unlink()
        self.images.rmdir()
        self.images.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(SystemExit, "symlink"):
            embed.main(self.root)
        self.assertFalse(self.output.exists())

    def test_symlinked_source_and_output(self):
        target = self.root / "untouched"
        target.write_text("private")
        for path in (self.source, self.output):
            path.symlink_to(target)
            with self.assertRaisesRegex(SystemExit, "symlinks"):
                embed.main(self.root)
            path.unlink()
            self.assertEqual(target.read_text(), "private")
            self.source.write_text("guide")

    def test_unresolved_placeholders(self):
        for marker in ("{{IMG:0140}", "{{IMG:../secret}}", "{{other}}", "{{"):
            self.source.write_text(marker)
            with self.assertRaisesRegex(SystemExit, "placeholder"):
                embed.main(self.root)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
