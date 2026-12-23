"""Cross-page tests reuse the isolated window and simulated download engine."""
import unittest
from PySide6.QtGui import QImage
from link_downloader.preview_worker import size_estimates
from link_downloader.media_binding import BoundCard
import test_bilibili_parts as fixtures


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.BilibiliPartsWindowTest()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.window = self.case.make_window()

    def test_result_to_queue_and_history(self):
        w = self.window
        p = w.link_page
        self.case.parse(w, fixtures.PLAIN_URL)
        entry = self.case.select_entry(w, 0)
        p.video_ready(entry, dict(title=fixtures.PLAIN_TITLE, heights=[720], author="测试作者",
                                  sizes={"720": 10000}, cover_key="pic", duration_ms=91200))
        p.show_detail(entry)
        p.directory.setText(str(self.case.downloads))
        p.quality.setCurrentIndex(p.quality.findData(720))
        card = p.preview_strip
        self.assertIsInstance(card, BoundCard)
        self.assertEqual(card.item.size_bytes, 10000)
        image = QImage(80, 45, QImage.Format.Format_RGB32)
        image.fill(0xff557799)
        p.previews.images["pic"] = image
        p.previews.changed.emit("pic")
        self.assertTrue(card.has_cover())
        card.dispatch(card.item.row_id, card.item.revision - 1, "enqueue")
        self.assertFalse(w.video_queue.tasks)
        card.trigger_action("enqueue")
        self.case.wait_terminal(w)
        q = w.queue
        q.tasks.setCurrentItem(q.tasks.topLevelItem(0))
        self.assertTrue(q.media_card.has_cover())
        self.assertEqual(q.media_card.item.quality, "720p")
        self.assertEqual(q.media_card.item.state, "completed")
        h = w.history_page
        h.refresh()
        row = h.items.topLevelItem(0)
        self.assertIsNotNone(row)
        h.items.setCurrentItem(row.child(0))
        self.assertTrue(h.media_card.has_cover())
        self.assertEqual(h.media_card.item.author, "测试作者")
        p.clear_private_artwork()
        self.assertFalse(h.media_card.has_cover())
        self.assertFalse(q.media_card.has_cover())
        self.assertTrue(row.icon(0).isNull())

    def test_video_page_quality(self):
        w = self.window
        w.url.setText(fixtures.PLAIN_URL)
        w.show_outcome(dict(kind="result", title="样片", heights=[720], sizes={"720": 123}))
        w.quality.setCurrentIndex(1)
        self.assertEqual(w.preview_strip.item.size_bytes,123)
        w.url.clear()
        self.assertIsNone(w.preview_strip.item)


class EstimateTests(unittest.TestCase):
    def test_audio_and_video(self):
        formats = [{"vcodec":"none", "acodec":"aac", "filesize":22},
                   {"height":720, "acodec":"aac", "filesize":55},
                   {"height":1080, "acodec":"none", "filesize_approx":100}]
        self.assertEqual(size_estimates(dict(formats=formats)), {"720":55,"1080":122,"auto":122})
        self.assertEqual(size_estimates(dict(formats=formats[2:])),{})
        self.assertEqual(size_estimates(dict(formats=formats,is_live=True)),{})
setUpModule = fixtures.setUpModule
