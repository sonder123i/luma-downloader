"""D07: preview, execution and undo must refer to the same artifacts."""
import errno
import os
import sqlite3
from pathlib import Path
from unittest.mock import patch

from link_downloader.smartlib import organizer
from tests.test_smart_acceptance_matrix import MatrixBase


class OrganizeSafety(MatrixBase):
    def setUp(self):
        super().setUp()
        self.rid, self.aid, self.src = self.ingest_file("in/src.mp4", b"abcdef", title="output")
        self.preview = organizer.preview_organize(self.store, [self.rid], template="{标题}",
                                                  base_dir=self.root / "out")
        self.target = Path(self.preview["items"][0]["target"])

    def execute(self):
        return organizer.execute_organize(self.store, self.preview, confirmed=True)

    def test_changed_source_same_size_and_time(self):
        stamp = self.src.stat().st_mtime_ns
        self.src.write_bytes(b"UVWXYZ")
        os.utime(self.src, ns=(stamp, stamp))
        self.assertEqual(self.execute()["moved"], 0)
        self.assertEqual(self.src.read_bytes(), b"UVWXYZ")
        self.assertFalse(self.target.exists())

    def test_replayed_preview_does_not_move_replacement(self):
        first = self.execute()
        self.assertEqual(first["moved"], 1)
        self.src.write_bytes(b"user01")
        self.target.rename(self.root / "manual.mp4")
        self.assertEqual(self.execute()["moved"], 0)
        self.assertEqual(self.src.read_bytes(), b"user01")

    def test_undo_refuses_identical_replacement(self):
        result = self.execute()
        replacement = self.root / "replacement"
        replacement.write_bytes(self.target.read_bytes())
        stamp = self.target.stat().st_mtime_ns
        os.utime(replacement, ns=(stamp, stamp))
        replacement.replace(self.target)
        undo = organizer.undo_organize(self.store, result["runId"], confirmed=True)
        self.assertEqual(undo["undone"], 0)
        self.assertEqual(self.target.read_bytes(), b"abcdef")

    def test_index_write_failure_restores_source_and_allows_retry(self):
        # Inject failure only into the isolated index transaction after the move.
        def deny_update(action, table, *args):
            if action == sqlite3.SQLITE_UPDATE and table == "artifacts":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.store.conn.set_authorizer(deny_update)
        try:
            self.assertEqual(self.execute()["failed"], 1)
        finally:
            self.store.conn.set_authorizer(None)
        self.assertTrue(self.src.exists())
        self.assertFalse(self.target.exists())
        self.assertEqual(self.src.read_bytes(), b"abcdef")
        self.assertEqual(self.execute()["moved"], 1)

    def test_cross_volume_source_replaced_before_cleanup(self):
        rename = os.rename

        def race(src, dst):
            if Path(src) == self.src:
                raise OSError(errno.EXDEV, "fixture")
            rename(src, dst)
            self.src.write_bytes(b"user01")

        with patch.object(organizer.os, "rename", side_effect=race):
            self.assertEqual(self.execute()["failed"], 1)
        self.assertEqual(self.src.read_bytes(), b"user01")
        self.assertEqual(self.target.read_bytes(), b"abcdef")

    def test_cross_volume_target_replaced_during_verification(self):
        rename = os.rename

        def race(src, dst):
            if Path(src) == self.src:
                raise OSError(errno.EXDEV, "fixture")
            rename(src, dst)
            replacement = self.root / "other"
            replacement.write_bytes(b"user01")
            replacement.replace(dst)

        with patch.object(organizer.os, "rename", side_effect=race):
            self.assertEqual(self.execute()["failed"], 1)
        self.assertEqual(self.src.read_bytes(), b"abcdef")
        self.assertTrue(self.target.exists())
        self.assertEqual(self.target.read_bytes(), b"user01")
