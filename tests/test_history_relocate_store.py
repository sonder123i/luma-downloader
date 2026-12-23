import tempfile
import unittest
from pathlib import Path

from link_downloader.history import HistoryStore


class RelocationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / ".tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / "history.db"
        self.store = HistoryStore(self.db)
        self.addCleanup(self.store.close)
        hid = self.store.record_parsed(source="video", reopen_url="https://example.org/test")
        self.old = self.root / "old" / "sample.mp4"
        self.new = self.root / "sample.mp4"
        self.new.write_bytes(b"new")
        self.store.bind_task(history_id=hid, task_id="t")
        self.store.record_completed(source="video", task_id="t", file_path=self.old)
        self.entry, = self.store.search()
        self.file, = self.entry.files

    def test_reopen_and_stale_completion(self):
        self.assertTrue(self.store.relocate(self.entry, self.file, self.new))
        self.assertEqual(self.store.record_completed(source="video", task_id="t", file_path=self.old), "conflict")
        self.store.close()
        reopened = HistoryStore(self.db)
        self.addCleanup(reopened.close)
        file = reopened.search()[0].files[0]
        self.assertEqual(file.path.read_bytes(), b"new")
        self.assertEqual(file.completed_at, self.file.completed_at)

    def test_invalid_or_no_longer_missing(self):
        other = self.root / "other.mp4"
        other.touch()
        for path in (other, Path("sample.mp4"), self.old):
            self.assertFalse(self.store.relocate(self.entry, self.file, path))
        self.old.parent.mkdir()
        self.old.touch()
        self.assertFalse(self.store.relocate(self.entry, self.file, self.new))
        self.assertEqual(self.store.search()[0], self.entry)

    def test_stale_selection_cannot_rebind(self):
        self.assertTrue(self.store.relocate(self.entry, self.file, self.new))
        second = self.root / "second" / self.new.name
        second.parent.mkdir()
        second.touch()
        self.assertFalse(self.store.relocate(self.entry, self.file, second))
        self.assertEqual(self.store.search()[0].files[0].path, self.new)
