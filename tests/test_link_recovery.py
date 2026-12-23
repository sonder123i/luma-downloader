"""Offline sharing text and interrupted disk writes using the loopback HTTP fixture."""
import errno
import hashlib
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_media_resume as fixture
from link_downloader.link_input import InputIssue, parse_links
from link_downloader.media_resume import Checkpoint
from link_downloader import web_media

SHARE = "https://pan.quark.cn/s/abcdef123456"


class PasswordTest(unittest.TestCase):
    def test_variants_and_boundaries(self):
        for marker in ("提取码：a1b2", "提取码〖a1b2〗", "提取码是 a1b2",
                       "提取码是a1b2", "访问码【a1b2】"):
            for separator in (" ", "\n", ""):
                with self.subTest(marker=marker, separator=separator):
                    item, = parse_links(SHARE + separator + marker)
                    self.assertEqual((item.url, item.password), (SHARE, "a1b2"))
                    self.assertNotIn("a1b2", repr(item))

    def test_no_cross_binding(self):
        a, b = parse_links(SHARE + " 提取码是 a1b2 " + SHARE + "x 提取码〖B3c4〗")
        self.assertEqual((a.password, b.password), ("a1b2", "B3c4"))

    def test_duplicate_or_conflicting(self):
        a, = parse_links(SHARE + " 提取码是 a1b2 提取码〖a1b2〗")
        self.assertEqual(a.password, "a1b2")
        issue, = parse_links(SHARE + " 提取码是 a1b2 提取码〖b3c4〗")
        self.assertIsInstance(issue, InputIssue)

    def test_invalid_marker(self):
        for marker in ("提取码〖a1b2", "提取码【a1b2〗", "提取码是 "):
            item, = parse_links(SHARE + " " + marker)
            self.assertIsNone(item.password)


class DiskTest(unittest.TestCase):
    setUp = fixture.ResumeTest.setUp
    run_transfer = fixture.ResumeTest.run_transfer

    def test_worker_exit_resumes_only_durable_bytes(self):
        # Exit without unwinding the file context or running error cleanup.
        # The server sends only the prefix, so the child cannot finish early.
        data = fixture.DATA
        self.server.replies.append((200, '"v1"', len(data), data[:fixture.CUT], None))
        stage = self.root / "interrupted"
        stage.mkdir()
        script = """
import os, socket, sys
from link_downloader import web_media
from link_downloader.media_resume import Checkpoint
stage, port, url, task = sys.argv[1:]
web_media.resolve_public_host = lambda *a, **kw: [(socket.AF_INET, ('127.0.0.1', int(port)))]
save = Checkpoint.save
def exit_after_save(point, handle):
    save(point, handle)
    if point.offset:
        os._exit(73)
Checkpoint.save = exit_after_save
web_media.download_media(url, stage, resume_id=task)
"""
        child = subprocess.run(
            [sys.executable, "-c", script, str(stage), str(self.server.server_port),
             fixture.URL, fixture.TASK],
            cwd=Path(__file__).resolve().parents[1], timeout=15,
        )
        self.assertEqual(child.returncode, 73)
        self.assertFalse(list(stage.iterdir()))
        self.assertTrue(self.point.restore(web_media.MEDIA_LIMIT))
        n = self.point.offset
        self.assertTrue(0 < n <= fixture.CUT)
        self.server.replies.append((206, '"v1"', len(data)-n, data[n:],
                                    f"bytes {n}-{len(data)-1}/{len(data)}"))
        self.assertEqual(self.run_transfer(), data)
        self.assertEqual(self.server.requests, [(None, None), (f"bytes={n}-", '"v1"')])
        self.assertFalse(list(self.root.glob(".link-resume-*")))

    def fault(self, mode):
        original = Checkpoint.create

        def create(point, *args):
            file = original(point, *args)
            write = file.write

            def limited(data):
                if mode == "short":
                    return write(data[:8191])
                if file.tell() < web_media.PIECE_SIZE:
                    return write(data)
                if mode == "no_space":
                    write(data[:11])
                    raise OSError(errno.ENOSPC, "disk full")
                if mode == "bad_size":
                    return len(data)
                return 0

            file.write = limited
            return file

        self.server.replies.append((200, '"v1"', len(fixture.DATA), fixture.DATA, None))
        return patch.object(Checkpoint, "create", create)

    def test_short_writes(self):
        with self.fault("short"):
            self.assertEqual(self.run_transfer(), fixture.DATA)

    def test_zero_write(self):
        with self.fault("zero"), self.assertRaises(web_media.WebMediaError):
            self.run_transfer()
        self.assertFalse(list((self.root / "0").iterdir()))

    def test_wrong_size(self):
        with self.fault("bad_size"), self.assertRaises(web_media.WebMediaError):
            self.run_transfer()
        self.assertFalse(list((self.root / "0").iterdir()))

    def test_enospc_and_resume(self):
        with self.fault("no_space"), self.assertRaisesRegex(web_media.WebMediaError, "空间不足"):
            self.run_transfer()
        self.assertFalse(list((self.root / "0").iterdir()))
        self.assertTrue(self.point.restore(web_media.MEDIA_LIMIT))
        n = self.point.offset
        self.assertGreater(self.point.part.stat().st_size, n)
        data = fixture.DATA
        self.server.replies.append((206, '"v1"', len(data)-n, data[n:],
                                    f"bytes {n}-{len(data)-1}/{len(data)}"))
        restored = self.run_transfer()
        self.assertEqual(self.server.requests[-1], (f"bytes={n}-", '"v1"'))
        self.assertEqual(hashlib.sha256(restored).digest(), hashlib.sha256(data).digest())

    def test_repeated_disconnects(self):
        step = 1024 * 1024
        data = bytes(range(251)) * 19000
        offsets = range(0, len(data), step)
        for start in offsets:
            span = f"bytes {start}-{len(data)-1}/{len(data)}" if start else None
            self.server.replies.append((206 if start else 200, '"v1"', len(data)-start,
                                        data[start:start+step], span))
        self.assertEqual(self.run_transfer(), data)
        self.assertEqual(self.server.requests, [(None, None)] + [
            (f"bytes={n}-", '"v1"') for n in offsets[1:]])

    def test_changed_midstream(self):
        n = 1024 * 1024
        self.server.replies.extend([
            (200, '"v1"', n+3, b"a"*n, None),
            (206, '"v2"', 3, b"bad", f"bytes {n}-{n+2}/{n+3}")])
        with self.assertRaises(web_media.WebMediaError):
            self.run_transfer()
        self.assertEqual(self.point.part.stat().st_size, n)
        self.assertFalse(list((self.root / "0").iterdir()))

    def test_stalled_resume_stops(self):
        n = 1024 * 1024
        self.server.replies.extend([
            (200, '"v1"', n+3, b"a"*n, None),
            (206, '"v1"', 3, b"", f"bytes {n}-{n+2}/{n+3}")])
        with self.assertRaises(web_media.WebMediaError):
            self.run_transfer()
        self.assertEqual(len(self.server.requests), 2)
        self.assertTrue(self.point.restore(web_media.MEDIA_LIMIT))
        self.assertEqual(self.point.offset, n)
