"""Offline contract tests for transient transfer metrics.

This file is the executable contract for ``link_downloader.transfer_metrics``
and for the ``metrics`` payload that ``link_downloader.worker.progress_reporter``
puts on download frames. Nothing here touches the network, accounts, a real
download, or a desktop: the worker hook is driven with in-memory yt-dlp dicts
and ``worker.send`` is replaced with a recorder. Run this module alone:

    QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests \
        -p "test_transfer_metrics.py" -v

Pinned choices where the brief leaves room:

``metrics(data) -> dict``
- Only the five known keys are read: ``downloaded_bytes``, ``total_bytes``,
  ``total_bytes_estimate``, ``speed`` and ``eta``; the result uses the same
  names and never invents missing values.
- Only real ``int``/``float`` values are accepted. Booleans, strings, ``None``
  and unknown keys are ignored; negative and non-finite values are ignored.
- Zero is a real measurement and is kept (notably ``speed == 0`` and
  ``eta == 0``).
- When an exact ``total_bytes`` is known, ``total_bytes_estimate`` is dropped
  from the result, even when the exact total is ``0``.

``describe(data) -> str``
- Empty or entirely unknown input produces ``""``; no path, URL or title is
  ever echoed.
- Known speed renders with ``/s``; a zero speed still renders with ``/s``.
- A known estimated total renders with ``约``; an exact total does not.
- Remaining time is rendered with ``剩余``. A positive speed plus known
  downloaded/total values may be used when ``eta`` is absent, while an
  explicit ``eta`` takes precedence (including ``eta == 0``).

``worker.progress_reporter()``
- Downloading frames carry a top-level ``metrics`` dict built from the hook
  data, and no path-like or private fields (filename, temp name, info_dict,
  URL, title).
- ``finished`` frames carry no ``metrics`` key at all.
"""
import json
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from link_downloader import transfer_metrics
from link_downloader import worker

KNOWN = {
    "downloaded_bytes",
    "total_bytes",
    "total_bytes_estimate",
    "speed",
    "eta",
}
PRIVATE_KEYS = {
    "filename",
    "_filename",
    "tmpfilename",
    "filepath",
    "path",
    "url",
    "info_dict",
    "title",
}
PRIVATE_TEXT = ("private.mp4", "C:/Users", "C:\\Users", "secret.mp4", "https://")


class MetricsTest(unittest.TestCase):
    def test_all_known_fields_are_kept_with_the_same_names(self):
        data = {
            "downloaded_bytes": 1024,
            "total_bytes": 4096,
            "speed": 512.5,
            "eta": 6,
        }
        self.assertEqual(
            transfer_metrics.metrics(data),
            {
                "downloaded_bytes": 1024,
                "total_bytes": 4096,
                "speed": 512.5,
                "eta": 6,
            },
        )

    def test_result_only_contains_known_keys(self):
        result = transfer_metrics.metrics(
            {
                "downloaded_bytes": 1,
                "total_bytes": 2,
                "total_bytes_estimate": 3,
                "speed": 4,
                "eta": 5,
                "status": "downloading",
                "filename": "C:/Users/secret.mp4",
                "url": "https://example.invalid/v",
                "info_dict": {"title": "private.mp4"},
            }
        )
        self.assertLessEqual(set(result), KNOWN)

    def test_unknown_input_is_not_filled(self):
        for data in (
            {},
            {"status": "downloading"},
            {"downloaded_bytes": None, "speed": None},
            {"filename": "C:/Users/secret.mp4", "title": "private.mp4"},
        ):
            with self.subTest(data=data):
                self.assertEqual(transfer_metrics.metrics(data), {})

    def test_booleans_are_ignored(self):
        for value in (True, False):
            with self.subTest(value=value):
                data = {key: value for key in KNOWN}
                self.assertEqual(transfer_metrics.metrics(data), {})

    def test_negative_values_are_ignored(self):
        for value in (-1, -0.5, -1024):
            with self.subTest(value=value):
                data = {key: value for key in KNOWN}
                self.assertEqual(transfer_metrics.metrics(data), {})

    def test_non_finite_values_are_ignored(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                data = {key: value for key in KNOWN}
                self.assertEqual(transfer_metrics.metrics(data), {})

    def test_strings_are_ignored(self):
        data = {key: "123" for key in KNOWN}
        self.assertEqual(transfer_metrics.metrics(data), {})

    def test_zero_speed_is_kept(self):
        self.assertEqual(transfer_metrics.metrics({"speed": 0}), {"speed": 0})
        self.assertEqual(transfer_metrics.metrics({"speed": 0.0}), {"speed": 0.0})

    def test_zero_is_a_real_measurement_for_every_field(self):
        self.assertEqual(
            transfer_metrics.metrics(
                {
                    "downloaded_bytes": 0,
                    "total_bytes": 0,
                    "speed": 0,
                    "eta": 0,
                }
            ),
            {
                "downloaded_bytes": 0,
                "total_bytes": 0,
                "speed": 0,
                "eta": 0,
            },
        )
        self.assertEqual(
            transfer_metrics.metrics({"total_bytes_estimate": 0}),
            {"total_bytes_estimate": 0},
        )

    def test_exact_total_wins_over_estimate(self):
        result = transfer_metrics.metrics(
            {"downloaded_bytes": 10, "total_bytes": 2048, "total_bytes_estimate": 9999}
        )
        self.assertEqual(result["total_bytes"], 2048)
        self.assertNotIn("total_bytes_estimate", result)

    def test_exact_zero_total_still_wins_over_estimate(self):
        result = transfer_metrics.metrics(
            {"total_bytes": 0, "total_bytes_estimate": 2048}
        )
        self.assertEqual(result, {"total_bytes": 0})

    def test_estimate_is_kept_when_exact_total_is_unusable(self):
        for exact in (None, -1, True, float("nan"), "2048"):
            with self.subTest(exact=exact):
                result = transfer_metrics.metrics(
                    {"total_bytes": exact, "total_bytes_estimate": 2048}
                )
                self.assertEqual(result, {"total_bytes_estimate": 2048})


class DescribeTest(unittest.TestCase):
    def test_empty_input_is_an_empty_string(self):
        for data in (
            {},
            {"status": "downloading"},
            {"filename": "C:/Users/secret.mp4", "title": "private.mp4"},
            {"downloaded_bytes": None, "total_bytes": True},
            {"speed": -1, "eta": float("nan")},
        ):
            with self.subTest(data=data):
                self.assertEqual(transfer_metrics.describe(data), "")

    def test_known_speed_renders_per_second(self):
        for data in (
            {"speed": 1536},
            {"speed": 0},
            {"downloaded_bytes": 2048, "total_bytes": 4096, "speed": 512.0},
        ):
            with self.subTest(data=data):
                text = transfer_metrics.describe(data)
                self.assertIsInstance(text, str)
                self.assertIn("/s", text)

    def test_estimated_total_is_marked_approximate(self):
        text = transfer_metrics.describe(
            {"downloaded_bytes": 512, "total_bytes_estimate": 4096}
        )
        self.assertTrue(text)
        self.assertIn("约", text)

    def test_exact_total_is_not_marked_approximate(self):
        text = transfer_metrics.describe(
            {"downloaded_bytes": 512, "total_bytes": 4096}
        )
        self.assertTrue(text)
        self.assertNotIn("约", text)

    def test_exact_total_wins_over_estimate_in_text(self):
        text = transfer_metrics.describe(
            {"downloaded_bytes": 0, "total_bytes": 1024, "total_bytes_estimate": 9999999}
        )
        self.assertNotIn("约", text)

    def test_remaining_can_be_inferred_from_positive_speed(self):
        text = transfer_metrics.describe(
            {"downloaded_bytes": 0, "total_bytes": 100, "speed": 10}
        )
        self.assertIn("剩余", text)

    def test_explicit_eta_wins_over_inference(self):
        text = transfer_metrics.describe(
            {
                "downloaded_bytes": 0,
                "total_bytes": 10**12,
                "speed": 1.0,
                "eta": 5,
            }
        )
        self.assertIn("剩余", text)
        self.assertIn("5", text)
        self.assertNotIn("11574074", text)

    def test_zero_eta_is_kept_and_rendered(self):
        text = transfer_metrics.describe(
            {"downloaded_bytes": 0, "total_bytes": 100, "speed": 10, "eta": 0}
        )
        self.assertIn("剩余", text)

    def test_zero_speed_does_not_infer_remaining(self):
        text = transfer_metrics.describe(
            {"downloaded_bytes": 0, "total_bytes": 100, "speed": 0}
        )
        self.assertIn("/s", text)
        self.assertNotIn("剩余", text)

    def test_unknown_fields_are_never_echoed(self):
        data = {
            "filename": "C:/Users/secret.mp4",
            "tmpfilename": "C:\\Users\\secret.mp4.part",
            "info_dict": {"title": "private.mp4", "url": "https://example.invalid/v"},
        }
        text = transfer_metrics.describe(data)
        self.assertEqual(text, "")


class ProgressReporterTest(unittest.TestCase):
    def record(self, data):
        frames = []

        def fake_send(kind, **fields):
            frames.append((kind, fields))

        with patch.object(worker, "send", fake_send):
            worker.progress_reporter()(data)
        return frames

    def download_data(self):
        return {
            "status": "downloading",
            "downloaded_bytes": 1024,
            "total_bytes": 4096,
            "total_bytes_estimate": 8192,
            "speed": 512.0,
            "eta": 6,
            "filename": "C:/Users/secret.mp4",
            "_filename": "C:\\Users\\secret.mp4.part",
            "tmpfilename": "C:\\Users\\secret.mp4.part",
            "info_dict": {
                "title": "private.mp4",
                "url": "https://example.invalid/v",
            },
        }

    def test_download_frame_carries_metrics_dict(self):
        frames = self.record(self.download_data())
        self.assertTrue(frames)
        kinds = [kind for kind, _ in frames]
        self.assertIn("progress", kinds)
        fields = next(fields for kind, fields in frames if kind == "progress")
        self.assertIn("metrics", fields)
        self.assertIsInstance(fields["metrics"], dict)
        self.assertLessEqual(set(fields["metrics"]), KNOWN)
        self.assertEqual(fields["metrics"].get("downloaded_bytes"), 1024)
        self.assertEqual(fields["metrics"].get("total_bytes"), 4096)
        self.assertNotIn("total_bytes_estimate", fields["metrics"])

    def test_download_frame_has_no_private_fields(self):
        frames = self.record(self.download_data())
        for kind, fields in frames:
            with self.subTest(kind=kind):
                self.assertFalse(PRIVATE_KEYS & set(fields))
                payload = json.dumps(fields, ensure_ascii=False)
                for text in PRIVATE_TEXT:
                    self.assertNotIn(text, payload)
                if "metrics" in fields:
                    self.assertFalse(PRIVATE_KEYS & set(fields["metrics"]))
                    self.assertLessEqual(set(fields["metrics"]), KNOWN)

    def test_finished_frame_has_no_metrics(self):
        frames = self.record(
            {
                "status": "finished",
                "downloaded_bytes": 4096,
                "total_bytes": 4096,
                "speed": 0,
                "eta": 0,
                "filename": "C:/Users/secret.mp4",
                "info_dict": {"title": "private.mp4"},
            }
        )
        self.assertTrue(frames)
        for _, fields in frames:
            self.assertNotIn("metrics", fields)


if __name__ == "__main__":
    unittest.main()
