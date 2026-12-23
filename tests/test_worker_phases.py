"""Offline unit tests for worker post-process progress frames and output verification.

Run this module alone (no network, no Qt, no engine binaries)::

    .venv/Scripts/python.exe -m unittest discover -s tests -p "test_worker_phases.py" -v

``worker.send`` and ``output_verify.verify`` are mocked, so nothing is printed
to stdout and no ffprobe subprocess is spawned.
"""
import unittest
from unittest.mock import Mock, call, patch

from link_downloader import output_verify, worker

# Values that must never reach the UI from an event or a verify request.
LEAKS = ("D:", "http", "://", "secret", "abc123", "token", ".mp4", ".mp3", "42", "77")


def manager():
    """One parent mock so send/verify call order can be asserted together."""
    return Mock()


class PostprocessProgressTests(unittest.TestCase):
    def frames(self, event):
        with patch.object(worker, "send") as send:
            worker.postprocess_progress(event)
        return send.call_args_list

    def assertCleanProgress(self, frames, word):
        self.assertEqual(len(frames), 1, frames)
        args, kwargs = frames[0]
        self.assertEqual(args, ("progress",))
        self.assertEqual(set(kwargs), {"text"})
        text = kwargs["text"]
        self.assertIsInstance(text, str)
        self.assertIn(word, text)
        for leak in LEAKS:
            self.assertNotIn(leak, text, leak)

    def test_merger_started_sends_clean_progress_frame(self):
        self.assertCleanProgress(self.frames({
            "status": "started",
            "postprocessor": "Merger",
            "path": "D:/secret/样片.mp4",
            "percent": 42,
            "token": "abc123",
            "url": "https://example.invalid/secret.mp4?tok=abc123",
        }), "合并")

    def test_extract_audio_started_sends_clean_progress_frame(self):
        self.assertCleanProgress(self.frames({
            "status": "started",
            "postprocessor": "ExtractAudio",
            "path": "D:/secret/样片.mp3",
            "percent": 77,
            "info_dict": {"token": "abc123"},
        }), "提取")

    def test_unknown_or_finished_events_send_nothing(self):
        events = (
            {"status": "finished", "postprocessor": "Merger"},
            {"status": "finished", "postprocessor": "ExtractAudio"},
            {"status": "processed", "postprocessor": "Merger"},
            {"status": "started", "postprocessor": "SubtitleConvert"},
            {"status": "started", "postprocessor": "XYZzy"},
            {"status": "started"},
            {"postprocessor": "Merger"},
            None, "", 123, 4.5, [], (), "started",
        )
        for event in events:
            with self.subTest(event=event):
                self.assertEqual(self.frames(event), [])


class VerifySelectedOutputTests(unittest.TestCase):
    def test_verify_is_opt_in(self):
        for request in ({}, {"verify_output": False}, {"verify_output": None},
                        {"verify_output": "yes"}, {"verify_output": 1}):
            with self.subTest(request=request):
                m = manager()
                with patch.object(worker, "send", m.send), \
                     patch.object(output_verify, "verify", m.verify):
                    worker.verify_selected_output(request, "D:/secret/样片.mp4", height=720)
                m.verify.assert_not_called()
                m.send.assert_not_called()

    def test_hint_is_sent_before_verify(self):
        m = manager()
        path = "D:/secret/样片.mp4"
        options = dict(height=720, metadata={"acodec": "aac"})
        with patch.object(worker, "send", m.send), \
             patch.object(output_verify, "verify", m.verify):
            worker.verify_selected_output({"verify_output": True}, path, **options)
        self.assertEqual(m.mock_calls, [
            call.send("progress", text="正在校验成品…"),
            call.verify(path, worker.ENGINE_DIR, **options),
        ])

    def test_verify_failure_still_raises_user_error(self):
        m = manager()
        path = "D:/secret/样片.mp4"
        m.verify.side_effect = ValueError("bad stream token=abc123")
        with patch.object(worker, "send", m.send), \
             patch.object(output_verify, "verify", m.verify):
            with self.assertRaises(worker.UserError) as ctx:
                worker.verify_selected_output({"verify_output": True}, path, height=1080)
        message = str(ctx.exception)
        self.assertIn("校验失败", message)
        for leak in LEAKS + (path, "bad stream"):
            self.assertNotIn(leak, message, leak)
        # The hint is still emitted before the verification that failed.
        self.assertEqual(m.mock_calls[0], call.send("progress", text="正在校验成品…"))


if __name__ == "__main__":
    unittest.main()
