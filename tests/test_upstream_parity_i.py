"""Offline tests for Batch I: reparse guards, ffdl stop control, merge slots."""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from link_downloader import ffdl_guard, merge_slots, native_ranges, reparse_guard, worker


class ReparseIdentityTests(unittest.TestCase):
    def test_same_work_passes_by_id_or_vd_source_id(self) -> None:
        old = {"id": "v1", "title": "作品"}
        reparse_guard.verify_reparse_identity(old, {"id": "v1"})
        reparse_guard.verify_reparse_identity(
            {"id": "short", "vd_source_id": "v1"}, {"id": "v1"})

    def test_different_work_is_rejected_without_leaking_url(self) -> None:
        old = {"id": "v1", "url": "https://example.invalid/watch?token=secret"}
        fresh = {"id": "v2", "url": "https://example.invalid/watch?token=other"}
        with self.assertRaises(reparse_guard.ReparseMismatchError) as caught:
            reparse_guard.verify_reparse_identity(old, fresh)
        self.assertIsInstance(caught.exception, ValueError)
        self.assertIn("停止续传", str(caught.exception))
        self.assertNotIn("example.invalid", str(caught.exception))
        self.assertNotIn("secret", str(caught.exception))

    def test_vd_source_id_takes_precedence_over_old_id(self) -> None:
        old = {"id": "short", "vd_source_id": "canonical"}
        reparse_guard.verify_reparse_identity(old, {"id": "canonical"})
        with self.assertRaises(reparse_guard.ReparseMismatchError):
            reparse_guard.verify_reparse_identity(old, {"id": "short"})

    def test_legacy_record_without_identity_fields_is_compatible(self) -> None:
        reparse_guard.verify_reparse_identity({}, {"id": "v9"})
        reparse_guard.verify_reparse_identity(None, None)
        reparse_guard.verify_reparse_identity({"title": "旧记录"}, {"id": "v9"})

    def test_douyin_strict_detects_missing_stream_and_quality_swap(self) -> None:
        old = {
            "id": "dy1",
            "extractor_key": "DouyinShare",
            "formats": [{
                "format_id": "v1080", "width": 1920, "height": 1080,
                "vcodec": "avc1", "acodec": "aac", "filesize": 1000,
            }],
        }
        good = {
            "id": "dy1",
            "formats": [{
                "format_id": "v1080", "width": 1920, "height": 1080,
                "vcodec": "avc1", "acodec": "aac", "filesize": 1000,
            }],
        }
        reparse_guard.verify_reparse_identity(old, good, stream_ids=("v1080",))

        changed = {
            "id": "dy1",
            "formats": [{
                "format_id": "v1080", "width": 1280, "height": 720,
                "vcodec": "avc1", "acodec": "aac", "filesize": 1000,
            }],
        }
        with self.assertRaises(reparse_guard.ReparseMismatchError):
            reparse_guard.verify_reparse_identity(old, changed, stream_ids=("v1080",))

        for field, value in (("width", 0), ("height", 720), ("vcodec", "hev1"),
                             ("acodec", "none"), ("filesize", 999)):
            swapped = {
                "id": "dy1",
                "formats": [dict(good["formats"][0], **{field: value})],
            }
            with self.assertRaises(reparse_guard.ReparseMismatchError, msg=field):
                reparse_guard.verify_reparse_identity(old, swapped, stream_ids=("v1080",))

        missing = {"id": "dy1", "formats": [{"format_id": "v720", "height": 720}]}
        with self.assertRaises(reparse_guard.ReparseMismatchError):
            reparse_guard.verify_reparse_identity(old, missing, stream_ids=("v1080",))

        # Non-Douyin strict=False does not require the stream list.
        reparse_guard.verify_reparse_identity(
            dict(old, extractor_key="Generic"), missing, stream_ids=("v1080",))
        # Explicit strict_douyin works even when extractor_key is absent.
        with self.assertRaises(reparse_guard.ReparseMismatchError):
            reparse_guard.verify_reparse_identity(
                {"id": "dy1", "formats": old["formats"]}, missing,
                stream_ids=("v1080",), strict_douyin=True)

    def test_old_record_missing_stream_fields_is_compatible(self) -> None:
        old = {"id": "dy1", "extractor_key": "DouyinShare",
               "formats": [{"format_id": "v1", "height": 1080}]}
        fresh = {"id": "dy1",
                 "formats": [{"format_id": "v1", "height": 1080, "width": 1920,
                              "vcodec": "avc1", "acodec": "aac", "filesize": 99}]}
        reparse_guard.verify_reparse_identity(old, fresh, stream_ids=("v1",))

        # No old format row at all: only presence in new formats is required.
        reparse_guard.verify_reparse_identity(
            {"id": "dy1", "extractor_key": "DouyinShare"}, fresh, stream_ids=("v1",))

    def test_merge_reparse_info_preserves_identity_and_records_source_id(self) -> None:
        old = {"id": "short", "title": "原标题", "uploader": "原作者",
               "formats": [{"format_id": "a"}]}
        fresh = {"id": "canonical", "title": "新标题", "uploader": "新作者",
                 "formats": [{"format_id": "a"}], "duration": 12}
        merged = reparse_guard.merge_reparse_info(old, fresh)
        self.assertEqual(merged["id"], "short")
        self.assertEqual(merged["title"], "原标题")
        self.assertEqual(merged["uploader"], "原作者")
        self.assertEqual(merged["vd_source_id"], "canonical")
        self.assertEqual(merged["duration"], 12)
        # Inputs are not mutated.
        self.assertEqual(old["id"], "short")
        self.assertNotIn("vd_source_id", fresh)
        # Custom identity key list.
        custom = reparse_guard.merge_reparse_info(
            old, fresh, identity_keys=("title",))
        self.assertEqual(custom["id"], "canonical")
        self.assertEqual(custom["title"], "原标题")
        self.assertEqual(custom["vd_source_id"], "canonical")

    def test_reparse_chain_uses_latest_source_id(self) -> None:
        old = {"id": "short"}
        first = reparse_guard.merge_reparse_info(old, {"id": "canonical-1", "title": "T"})
        reparse_guard.verify_reparse_identity(first, {"id": "canonical-1", "title": "T"})
        with self.assertRaises(reparse_guard.ReparseMismatchError):
            reparse_guard.verify_reparse_identity(first, {"id": "canonical-2", "title": "T"})
        second = reparse_guard.merge_reparse_info(
            first, {"id": "canonical-1", "title": "T"})
        self.assertEqual(second["id"], "short")
        self.assertEqual(second["vd_source_id"], "canonical-1")


class RetireTokenTests(unittest.TestCase):
    def test_retire_renew_and_late_result(self) -> None:
        token = reparse_guard.RetireToken()
        stale_generation = token.snapshot()
        token.retire()
        self.assertTrue(token.is_retired())
        self.assertTrue(token.retired)
        self.assertTrue(stale_generation.is_set())
        self.assertIsNone(token.accept("late result"))

        self.assertTrue(token.renew())
        self.assertFalse(token.is_retired())
        self.assertTrue(stale_generation.is_set())
        self.assertEqual(token.accept("fresh result"), "fresh result")

    def test_wait_wakes_threads_and_is_thread_safe(self) -> None:
        token = reparse_guard.RetireToken()
        woken = []

        def waiter():
            woken.append(token.wait(2.0))

        threads = [threading.Thread(target=waiter) for _ in range(4)]
        for thread in threads:
            thread.start()
        time.sleep(0.02)
        token.retire()
        for thread in threads:
            thread.join(3.0)
            self.assertFalse(thread.is_alive())
        self.assertEqual(woken, [True] * 4)

        errors = []

        def hammer():
            try:
                for _ in range(200):
                    token.retire()
                    token.is_retired()
                    token.renew()
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=hammer) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5.0)
        self.assertEqual(errors, [])


class FfdlGuardTests(unittest.TestCase):
    def test_parse_progress_fields_ignores_na_and_negative(self) -> None:
        parsed = ffdl_guard.parse_progress_fields([
            "frame=12",
            "total_size=N/A",
            "out_time_us=1200000",
            "total_size=-1",
            "out_time_us=N/A",
            "out_time_us=-577014",
            "total_size=2048",
            "progress=continue",
        ])
        self.assertEqual(parsed, {"total_size": 2048, "out_time_us": 1200000})

    def test_parse_progress_fields_accepts_string_and_missing_values(self) -> None:
        parsed = ffdl_guard.parse_progress_fields(
            "total_size=4096\nout_time_us=7\nout_time_us=bad\n")
        self.assertEqual(parsed, {"total_size": 4096, "out_time_us": 7})
        empty = ffdl_guard.parse_progress_fields(["total_size=N/A", "out_time_us=-5"])
        self.assertEqual(empty, {"total_size": None, "out_time_us": None})
        self.assertEqual(ffdl_guard.parse_progress_fields([]),
                         {"total_size": None, "out_time_us": None})

    def test_extract_http_error_keeps_raw_status(self) -> None:
        self.assertEqual(
            ffdl_guard.extract_http_error(["[http @ 0x1] HTTP error 403 Forbidden"]), 403)
        self.assertEqual(
            ffdl_guard.extract_http_error(["HTTP error 404 Not Found"]), 404)
        self.assertEqual(
            ffdl_guard.extract_http_error(["HTTP error 503 Service Unavailable"]), 503)
        self.assertEqual(
            ffdl_guard.extract_http_error(["Server returned 502 Bad Gateway"]), 502)
        self.assertEqual(
            ffdl_guard.extract_http_error(["HTTP/1.1 500 Internal Server Error"]), 500)
        self.assertIsNone(ffdl_guard.extract_http_error(["HTTP/1.1 200 OK"]))
        self.assertIsNone(ffdl_guard.extract_http_error(["Conversion failed!"]))

    def test_non_live_stop_cancels_immediately(self) -> None:
        controller = ffdl_guard.LiveStopController(live=False)
        self.assertEqual(controller.poll(0.0, lambda: False), "continue")
        self.assertEqual(controller.poll(0.0, lambda: True), "cancel")

    def test_live_stall_sends_q_then_kills_after_end_wait(self) -> None:
        controller = ffdl_guard.LiveStopController(live=True)
        controller.record_bytes(1024, 0.0)
        self.assertEqual(controller.poll(59.0, lambda: False), "continue")
        self.assertEqual(controller.poll(60.0, lambda: False), "send_q")
        self.assertEqual(controller.poll(69.9, lambda: False), "continue")
        self.assertEqual(controller.poll(70.0, lambda: False), "kill")

    def test_new_bytes_reset_stall_timer(self) -> None:
        controller = ffdl_guard.LiveStopController(live=True)
        controller.record_bytes(1024, 0.0)
        controller.record_bytes(2048, 50.0)
        self.assertEqual(controller.poll(100.0, lambda: False), "continue")
        self.assertEqual(controller.poll(110.0, lambda: False), "send_q")

    def test_request_finish_keeps_recorded_bytes(self) -> None:
        controller = ffdl_guard.LiveStopController(live=True)
        controller.record_bytes(500, 0.0)
        controller.request_finish()
        self.assertEqual(controller.poll(1.0, lambda: False), "send_q")
        self.assertEqual(controller.poll(10.9, lambda: False), "continue")
        self.assertEqual(controller.poll(11.0, lambda: False), "kill")

    def test_zero_bytes_is_cancelled_not_finished(self) -> None:
        controller = ffdl_guard.LiveStopController(live=True)
        controller.request_finish()
        self.assertEqual(controller.poll(0.0, lambda: False), "cancel")
        controller = ffdl_guard.LiveStopController(live=True)
        controller.record_bytes(0, 0.0)
        self.assertEqual(controller.poll(60.0, lambda: False), "cancel")

    def test_live_should_stop_finishes_when_bytes_recorded(self) -> None:
        controller = ffdl_guard.LiveStopController(live=True)
        controller.record_bytes(64, 0.0)
        self.assertEqual(controller.poll(0.1, lambda: True), "send_q")


class MergeSlotTests(unittest.TestCase):
    def test_invalid_limit_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            merge_slots.MergeSlotCoordinator(0)

    def test_download_acquire_release_is_idempotent(self) -> None:
        coordinator = merge_slots.MergeSlotCoordinator(1)
        self.assertTrue(coordinator.acquire_download("a"))
        self.assertTrue(coordinator.acquire_download("a"))
        self.assertEqual(coordinator.active_downloads, {"a"})
        self.assertTrue(coordinator.release_download("a"))
        self.assertFalse(coordinator.release_download("a"))
        self.assertEqual(coordinator.active_downloads, frozenset())

    def test_begin_local_merge_releases_download_and_wakes_waiter(self) -> None:
        coordinator = merge_slots.MergeSlotCoordinator(1)
        coordinator.acquire_download("A")
        acquired = threading.Event()

        def waiter():
            coordinator.acquire_download("B")
            acquired.set()

        thread = threading.Thread(target=waiter)
        thread.start()
        deadline = time.monotonic() + 2.0
        while coordinator.waiting_downloads != ("B",) and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertEqual(coordinator.waiting_downloads, ("B",))

        coordinator.begin_local_merge("A")
        self.assertTrue(acquired.wait(2.0), "waiting download was not woken")
        self.assertEqual(coordinator.active_downloads, {"B"})
        self.assertEqual(coordinator.active_merges, {"A"})
        thread.join(2.0)
        coordinator.finish("A")
        coordinator.finish("B")
        self.assertEqual(coordinator.counts(),
                         {"downloads": 0, "merges": 0,
                          "waiting_downloads": 0, "waiting_merges": 0})

    def test_return_to_network_releases_merge_before_waiting_download(self) -> None:
        coordinator = merge_slots.MergeSlotCoordinator(1)
        coordinator.acquire_download("A")
        coordinator.begin_local_merge("A")
        coordinator.acquire_download("B")
        self.assertEqual(coordinator.active_merges, {"A"})
        self.assertEqual(coordinator.active_downloads, {"B"})

        returned = threading.Event()
        errors = []

        def back_to_network():
            try:
                coordinator.return_to_network("A")
                returned.set()
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        thread = threading.Thread(target=back_to_network)
        thread.start()
        deadline = time.monotonic() + 2.0
        while coordinator.waiting_downloads != ("A",) and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertEqual(coordinator.waiting_downloads, ("A",))
        # The merge slot was released before blocking on the download slot.
        self.assertEqual(coordinator.active_merges, frozenset())

        coordinator.begin_local_merge("B")
        self.assertTrue(returned.wait(2.0), "return_to_network deadlocked")
        self.assertEqual(errors, [])
        self.assertEqual(coordinator.active_downloads, {"A"})
        self.assertEqual(coordinator.active_merges, {"B"})
        thread.join(2.0)
        coordinator.finish("A")
        coordinator.finish("B")

    def test_download_queue_is_fifo(self) -> None:
        coordinator = merge_slots.MergeSlotCoordinator(1)
        coordinator.acquire_download("A")
        order = []
        events = {}

        def waiter(task_id):
            coordinator.acquire_download(task_id)
            order.append(task_id)
            events[task_id].set()
            coordinator.release_download(task_id)

        for task_id in ("B", "C", "D"):
            events[task_id] = threading.Event()
        threads = [threading.Thread(target=waiter, args=(task_id,))
                   for task_id in ("B", "C", "D")]
        threads[0].start()
        deadline = time.monotonic() + 2.0
        while coordinator.waiting_downloads != ("B",) and time.monotonic() < deadline:
            time.sleep(0.005)
        threads[1].start()
        while coordinator.waiting_downloads != ("B", "C") and time.monotonic() < deadline:
            time.sleep(0.005)
        threads[2].start()
        while (coordinator.waiting_downloads != ("B", "C", "D")
               and time.monotonic() < deadline):
            time.sleep(0.005)
        self.assertEqual(coordinator.waiting_downloads, ("B", "C", "D"))

        coordinator.release_download("A")
        for thread in threads:
            thread.join(3.0)
            self.assertFalse(thread.is_alive())
        self.assertEqual(order, ["B", "C", "D"])

    def test_finish_is_idempotent_and_clears_waiting_state(self) -> None:
        coordinator = merge_slots.MergeSlotCoordinator(1)
        coordinator.acquire_download("A")
        coordinator.begin_local_merge("A")
        self.assertTrue(coordinator.finish("A"))
        self.assertFalse(coordinator.finish("A"))
        self.assertEqual(coordinator.counts(),
                         {"downloads": 0, "merges": 0,
                          "waiting_downloads": 0, "waiting_merges": 0})

    def test_multithreaded_pressure_never_exceeds_limits_or_deadlocks(self) -> None:
        coordinator = merge_slots.MergeSlotCoordinator(2)
        errors = []
        peaks = {"downloads": 0, "merges": 0}
        seen_lock = threading.Lock()

        def worker_thread(task_id):
            try:
                for _ in range(4):
                    coordinator.acquire_download(task_id)
                    with seen_lock:
                        counts = coordinator.counts()
                        peaks["downloads"] = max(peaks["downloads"], counts["downloads"])
                    coordinator.begin_local_merge(task_id)
                    with seen_lock:
                        counts = coordinator.counts()
                        peaks["merges"] = max(peaks["merges"], counts["merges"])
                    time.sleep(0.002)
                    coordinator.return_to_network(task_id)
                    time.sleep(0.001)
                    coordinator.finish(task_id)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker_thread, args=(f"t{i}",))
                   for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20.0)
            self.assertFalse(thread.is_alive(), "merge slot coordinator deadlocked")
        self.assertEqual(errors, [])
        self.assertLessEqual(peaks["downloads"], 2)
        self.assertLessEqual(peaks["merges"], 2)
        self.assertEqual(coordinator.counts(),
                         {"downloads": 0, "merges": 0,
                          "waiting_downloads": 0, "waiting_merges": 0})


class WorkerReparseWiringTests(unittest.TestCase):
    def test_expired_refresh_rejects_different_work(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp).resolve()
            name = stage / "a.mp4"
            old = dict(id="old-work", format_id="best", extractor_key="Fixture",
                       vcodec="avc1", ext="mp4", protocol="http",
                       url="https://cdn.example/old")
            fresh = dict(old, id="other-work", url="https://cdn.example/new")
            params = dict(quiet=True, no_warnings=True, noprogress=True,
                          proxy="", cachedir=False, retries=0)
            with worker.SingleVideoDL(params) as engine, \
                    mock.patch.object(worker, "send"), \
                    mock.patch.object(engine, "extract_info", return_value=fresh), \
                    mock.patch.object(engine, "_http_file",
                                      side_effect=[native_ranges.ExpiredMedia()]):
                engine.dash_task = "e" * 32, stage
                engine.refresh_page = "https://example.org/watch"
                with self.assertRaises(worker.UserError) as caught:
                    engine.dl(str(name), old)
                self.assertIn("停止续传", str(caught.exception))

    def test_expired_refresh_same_work_still_resumes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp).resolve()
            name = stage / "a.mp4"
            old = dict(id="work-1", format_id="best", extractor_key="Fixture",
                       vcodec="avc1", ext="mp4", protocol="http",
                       url="https://cdn.example/old")
            fresh = dict(old, protocol="https", url="https://cdn.example/new")
            params = dict(quiet=True, no_warnings=True, noprogress=True,
                          proxy="", cachedir=False, retries=0)
            with worker.SingleVideoDL(params) as engine, \
                    mock.patch.object(worker, "send"), \
                    mock.patch.object(engine, "extract_info",
                                      return_value=fresh) as read, \
                    mock.patch.object(engine, "_http_file",
                                      side_effect=[native_ranges.ExpiredMedia(), True]) as dl:
                engine.dash_task = "e" * 32, stage
                engine.refresh_page = "https://example.org/page"
                self.assertTrue(engine.dl(str(name), old))
                read.assert_called_once_with("https://example.org/page", download=False)
                self.assertEqual(dl.call_args.args[1]["url"], fresh["url"])


if __name__ == "__main__":
    unittest.main()
