"""M4 targeted boundary acceptance tests for F08, F09, and F10.

F07 (PresetStore CRUD, per-type defaults, secret-free export, corrupted import)
is tested directly in tests/test_smart_s04_s07.py.
"""
from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

from link_downloader.downloads.ratelimit import DualPacer, TokenBucket
from link_downloader.next_ui.batch_parity import batch_plan, format_batch_summary
from link_downloader.smartlib.templates import plan_output, plan_relative, validate_template


class M4BatchParamsF08Tests(unittest.TestCase):
    def test_ten_items_two_unsupported_quality_not_silently_downgraded(self):
        entries = [
            {"entryKey": f"e{i:02d}", "source": "bilibili", "status": "ready", "mode": "single", "canEnqueue": True}
            for i in range(1, 11)
        ]
        heights = {f"e{i:02d}": [720, 1080] for i in range(1, 9)}
        heights["e09"] = [1440, 2160]
        heights["e10"] = [2160]

        plan = batch_plan(entries, heights, limit=1080)
        self.assertEqual(plan["eligible"], [f"e{i:02d}" for i in range(1, 9)])
        self.assertEqual(plan["skipped"], {"无 1080p 以内画质": ["e09", "e10"]})
        summary = format_batch_summary(len(plan["eligible"]), plan["skipped"])
        self.assertIn("8", summary)
        self.assertIn("无 1080p 以内画质", summary)


class M4NamingTemplateF09Tests(unittest.TestCase):
    def test_chinese_reserved_long_empty_collision_and_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "downloads"
            base.mkdir()

            # 1. Path traversal in template must be rejected.
            with self.assertRaises(ValueError):
                validate_template("../escape/{标题}.{扩展名}")

            # 2. Traversal characters in field values must stay inside base_dir.
            item = plan_output(
                base_dir=base,
                template="{作者}/{标题}.{扩展名}",
                fields={"author": "../../outside", "title": "中文标题/子串\\测试"},
                ext="mp4",
            )
            self.assertTrue(item.ok, item.error)
            target = Path(item.path).resolve()
            self.assertEqual(os.path.commonpath([str(base.resolve()), str(target)]), str(base.resolve()))
            self.assertNotIn("..", Path(item.rel_path).parts)

            # 3. Windows reserved device names are sanitized.
            reserved_item = plan_output(
                base_dir=base,
                template="{标题}.{扩展名}",
                fields={"title": "CON"},
                ext="mp4",
            )
            self.assertTrue(reserved_item.ok, reserved_item.error)
            self.assertNotEqual(reserved_item.stem.upper(), "CON")

            # 4. Empty field uses fallback literal; preview matches execution rel_path.
            rel = plan_relative(
                template="{作者|未知作者}/{标题}.{扩展名}",
                fields={"author": "", "title": "测试集"},
                ext="mp4",
            )
            out = plan_output(
                base_dir=base,
                template="{作者|未知作者}/{标题}.{扩展名}",
                fields={"author": "", "title": "测试集"},
                ext="mp4",
            )
            self.assertTrue(rel["ok"] and out.ok)
            self.assertEqual(rel["relPath"], out.rel_path)
            self.assertTrue(out.rel_path.startswith("未知作者/"))

            # 5. Overly long Chinese title stays within safe length limits.
            long_item = plan_output(
                base_dir=base,
                template="{标题}.{扩展名}",
                fields={"title": "长标题测试" * 60},
                ext="mp4",
            )
            self.assertTrue(long_item.ok, long_item.error)
            self.assertLessEqual(len(long_item.path.encode("utf-16-le")) // 2, 230)

            # 6. Duplicate collision: rename creates numbered copy; skip refuses without overwriting.
            first_path = Path(out.path)
            first_path.parent.mkdir(parents=True, exist_ok=True)
            first_path.write_bytes(b"original")
            renamed = plan_output(
                base_dir=base,
                template="{作者|未知作者}/{标题}.{扩展名}",
                fields={"author": "", "title": "测试集"},
                ext="mp4",
                conflict="rename",
            )
            self.assertTrue(renamed.ok and renamed.conflict_resolved)
            self.assertNotEqual(renamed.path, out.path)
            # Verify actual disk write at planned path matches preview relative path.
            renamed_path = Path(renamed.path)
            renamed_path.write_bytes(b"second-copy")
            self.assertEqual(renamed_path.relative_to(base).as_posix(), renamed.rel_path)
            self.assertEqual(first_path.read_bytes(), b"original")
            self.assertEqual(renamed_path.read_bytes(), b"second-copy")
            skipped = plan_output(
                base_dir=base,
                template="{作者|未知作者}/{标题}.{扩展名}",
                fields={"author": "", "title": "测试集"},
                ext="mp4",
                conflict="skip",
            )
            self.assertFalse(skipped.ok)
            self.assertEqual(first_path.read_bytes(), b"original")


class M4RateLimitF10Tests(unittest.TestCase):
    def test_dual_queues_share_global_budget_and_live_rate_change(self):
        # Global budget: 16 KiB/s shared across two queues using DualPacer.
        global_bucket = TokenBucket(16384)
        pacer_a = DualPacer(global_bucket, TokenBucket(0))
        pacer_b = DualPacer(global_bucket, TokenBucket(0))
        chunk = 4096
        counts = [0, 0]
        stop = threading.Event()

        def worker(idx: int, pacer: DualPacer):
            while not stop.is_set():
                try:
                    pacer.acquire(chunk, cancel_check=stop.is_set)
                except InterruptedError:
                    break
                counts[idx] += chunk

        t0 = time.monotonic()
        threads = [
            threading.Thread(target=worker, args=(0, pacer_a)),
            threading.Thread(target=worker, args=(1, pacer_b)),
        ]
        for t in threads:
            t.start()
        time.sleep(0.8)
        stop.set()
        for t in threads:
            t.join(timeout=2.0)
        elapsed = time.monotonic() - t0
        total = counts[0] + counts[1]
        # Expected ceiling: rate * elapsed + initial burst (max(rate*0.25, 4096)) + 2 chunks in flight.
        max_allowed = 16384 * elapsed + 4096 + 2 * chunk
        self.assertLessEqual(total, max_allowed, f"shared rate exceeded: {total} > {max_allowed:.0f} in {elapsed:.2f}s")
        self.assertGreater(counts[0], 0, "queue A starved")
        self.assertGreater(counts[1], 0, "queue B starved")

        # Live rate change to unlimited (0) takes effect immediately.
        global_bucket.set_rate(0)
        self.assertEqual(global_bucket.rate, 0)
        t1 = time.monotonic()
        pacer_a.acquire(65536)
        self.assertLess(time.monotonic() - t1, 0.1)


if __name__ == "__main__":
    unittest.main()
