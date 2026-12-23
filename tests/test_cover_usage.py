import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from link_downloader.media_binding import SessionMedia
from link_downloader.public_covers import PublicCovers


class CoverUsageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / ".tmp")
        self.addCleanup(tmp.cleanup)
        self.media = SessionMedia()
        self.media.disk = self.disk = PublicCovers(tmp.name)

    def test_counts_only_owned_files(self):
        self.assertEqual(self.media.cover_usage(), (0, 0, 0))
        self.disk.root.mkdir()
        other = self.disk.root / "other.rgba"
        other.write_bytes(b"keep")
        self.disk.path("task", "1").write_bytes(b"123")
        self.media.images["key"] = object()
        self.assertEqual(self.media.cover_usage(), (1, 1, 3))
        self.assertTrue(self.media.clear())
        self.assertEqual(self.media.cover_usage(), (0, 0, 0))
        self.assertEqual(other.read_bytes(), b"keep")

    def test_redirected_cache_is_not_cleared(self):
        self.disk.root.mkdir()
        path = self.disk.path("task", "1")
        path.touch()
        with patch.object(Path, "is_junction", return_value=True):
            self.assertIsNone(self.media.cover_usage())
            self.assertFalse(self.media.clear())
            self.disk.discard("task", "1")
        self.assertTrue(path.exists())

    def test_unreadable_is_unknown(self):
        with patch.object(Path, "iterdir", side_effect=PermissionError):
            self.assertIsNone(self.media.cover_usage())
            self.assertFalse(self.media.clear())
