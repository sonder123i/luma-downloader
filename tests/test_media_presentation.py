import unittest
from dataclasses import replace, FrozenInstanceError
from link_downloader.media_presentation import MediaPresentation


class PresentationTests(unittest.TestCase):
    def setUp(self):
        self.item = MediaPresentation(row_id="a", revision=1, title="同名", state="ready")

    def test_old_record(self):
        self.assertIsNone(self.item.progress)
        self.assertIsNone(self.item.size_bytes)
        self.assertIsNone(self.item.duration_ms)
        self.assertEqual(self.item.cover_state, "empty")

    def test_same_title_other_row(self):
        self.assertFalse(replace(self.item, row_id="b").accepts_cover("a", 1))

    def test_late_result(self):
        updated = replace(self.item, revision=2)
        self.assertFalse(updated.accepts_cover("a", 1))
        self.assertTrue(updated.accepts_cover("a", 2))

    def test_read_only(self):
        with self.assertRaises(FrozenInstanceError):
            self.item.title = "changed"
