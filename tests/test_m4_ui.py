import os
import unittest
import tempfile
from unittest.mock import MagicMock,patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication
from link_downloader.link_page import LinkPage
from test_m4 import A,B,POST,parts,collection,status,x,b


class Joined(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.page=LinkPage(MagicMock(writable=True),MagicMock(),MagicMock(error=""),
                           job=MagicMock(active=False),download_dir=folder.name)
        self.addCleanup(self.page.close)
        self.page.video.enqueue.return_value={"id":"task1"}

    def parse(self,url,result):
        page=self.page
        page.text.setPlainText(url)
        page.identify()
        page.items.setCurrentItem(page.items.topLevelItem(0))
        page.video_parsed(dict(kind="result", **result))
        return page.entries[0]

    def test_season_and_parts(self):
        p=self.page
        e=self.parse(b.canonical_part_url(A,2),dict(title="合集",parts=parts(A,2),season=collection()))
        self.assertFalse(p.season_button.isHidden())
        self.assertEqual(e["checked_pages"],{2})
        p.season_button.click()
        self.assertEqual(len(e["collection"]),3)
        p.collection_tree.setCurrentItem(p.collection_tree.topLevelItem(2))
        p.expand_button.click()
        self.assertTrue(p.parsing)
        p.video_parsed(dict(kind="result",parts=parts(B,3)))
        self.assertEqual(len(e["collection"]),5)
        p.season_button.click()
        self.assertEqual(e["checked_pages"],{2})
        p.season_button.click()
        e["checked_indexes"]={4}
        p.add_entry(e)
        self.assertEqual(p.video.enqueue.call_args.kwargs["url"],b.canonical_part_url(B,2))

    def test_animation_format(self):
        p=self.page
        with patch.object(x,"_status",return_value=status()):
            title,rows=x.inspect_gallery(POST)
        e=self.parse(POST,dict(title=title,media_type="gallery",entries=rows))
        self.assertFalse(p.animation_format.isHidden())
        e["checked_indexes"]={1}
        p.add_entry(e)
        self.assertTrue(p.video.enqueue.call_args.kwargs["url"].endswith(".gif"))

    def test_mp4(self):
        p=self.page
        with patch.object(x,"_status",return_value=status()):
            title,rows=x.inspect_gallery(POST)
        e=self.parse(POST,dict(title=title,media_type="gallery",entries=rows))
        p.animation_format.setCurrentIndex(1)
        e["checked_indexes"]={1}
        p.add_entry(e)
        self.assertEqual(p.video.enqueue.call_args.kwargs["url"],x.selection_url(POST,rows[0]["selection"]))
