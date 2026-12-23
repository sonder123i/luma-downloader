"""Offline acceptance tests for the history store (AB-SPEC section B)."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

from link_downloader.history import (
    HistoryConflictError,
    HistoryStorageError,
    HistoryStore,
    file_status,
)


ROOT = Path(__file__).resolve().parents[1]

BAIDU_URL = "https://pan.baidu.com/s/1Fixture"
QUARK_URL = "https://pan.quark.cn/s/fixture"
VIDEO_URL = "https://www.bilibili.com/video/BV1Fixture/?p=2"

T1 = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
T2 = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)

_IMPORTS = """\
import json
import sys
from datetime import datetime
from pathlib import Path

from link_downloader.history import HistoryStore

payload = json.loads(sys.argv[1])


def entry_json(entry):
    return {
        "history_id": entry.history_id,
        "source": entry.source,
        "reopen_url": entry.reopen_url,
        "title": entry.title,
        "last_parsed_at": entry.last_parsed_at.isoformat(),
        "files": [
            {
                "task_id": item.task_id,
                "path": str(item.path),
                "completed_at": item.completed_at.isoformat(),
            }
            for item in entry.files
        ],
    }
"""

_SEARCH_BODY = """\
store = HistoryStore(Path(payload["db"]))
try:
    result = [
        entry_json(entry)
        for entry in store.search(payload.get("query", ""), source=payload.get("source"))
    ]
finally:
    store.close()
"""

_RECORD_BODY = """\
store = HistoryStore(Path(payload["db"]))
try:
    result = []
    for item in payload["completions"]:
        stamp = item.get("completed_at")
        result.append(
            store.record_completed(
                source=item["source"],
                task_id=item["task_id"],
                file_path=Path(item["path"]),
                completed_at=datetime.fromisoformat(stamp) if stamp else None,
            )
        )
finally:
    store.close()
"""


class CompletionBridge:
    """Mirrors the integration gate: only completed events with a final filePath."""

    def __init__(self, store: HistoryStore, source: str):
        self.store = store
        self.source = source
        self.calls = 0

    def handle(self, task_id: str, event: dict) -> str | None:
        if event.get("status") != "completed":
            return None
        file_path = event.get("filePath")
        if not file_path:
            return None
        self.calls += 1
        return self.store.record_completed(
            source=self.source, task_id=task_id, file_path=Path(file_path)
        )


class HistoryStoreTest(unittest.TestCase):
    def setUp(self):
        self._scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self._scratch.cleanup)
        self.root = Path(self._scratch.name)
        self.db = self.root / "history.sqlite3"

    def make_store(self) -> HistoryStore:
        store = HistoryStore(self.db)
        self.addCleanup(store.close)
        return store

    def write_file(self, name: str, content: bytes = b"fixture") -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def new_process(self, body: str, **payload):
        values = {"db": str(self.db)}
        values.update(payload)
        script = "\n".join(
            (_IMPORTS, body, 'print(json.dumps(result, ensure_ascii=False))')
        )
        environment = dict(
            os.environ,
            PYTHONUTF8="1",
            PYTHONIOENCODING="utf-8",
            PYTHONPATH=str(ROOT),
        )
        completed = subprocess.run(
            [sys.executable, "-c", script, json.dumps(values, ensure_ascii=False)],
            cwd=str(ROOT),
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if completed.returncode != 0:
            self.fail(f"新进程读取失败: {completed.stderr}")
        lines = [line for line in completed.stdout.splitlines() if line.strip()]
        return json.loads(lines[-1])

    def test_b1_parsed_records_dedupe_and_search(self):
        store = self.make_store()
        first_id = store.record_parsed(
            source="baidu", reopen_url=BAIDU_URL, title="百度资料"
        )
        second_id = store.record_parsed(
            source="baidu", reopen_url=BAIDU_URL, title="Shared Title"
        )
        third_id = store.record_parsed(source="baidu", reopen_url=BAIDU_URL, title="")
        self.assertEqual(first_id, second_id)
        self.assertEqual(first_id, third_id)

        video_id = store.record_parsed(
            source="video", reopen_url=VIDEO_URL, title="Video Sample"
        )
        quark_id = store.record_parsed(
            source="quark", reopen_url=QUARK_URL, title="夸克资料"
        )
        self.assertEqual(len({first_id, video_id, quark_id}), 3)

        before_reopen = store.search()
        stamps = [entry.last_parsed_at for entry in before_reopen]
        self.assertEqual(stamps, sorted(stamps, reverse=True))

        store.close()
        reopened = self.make_store()

        baidu_entries = reopened.search(source="baidu")
        self.assertEqual(len(baidu_entries), 1)
        self.assertEqual(baidu_entries[0].history_id, first_id)
        self.assertEqual(baidu_entries[0].title, "Shared Title")
        self.assertEqual(baidu_entries[0].reopen_url, BAIDU_URL)

        self.assertEqual([entry.history_id for entry in reopened.search("shared")],
                         [first_id])
        self.assertEqual([entry.history_id for entry in reopened.search("SHARED TITLE")],
                         [first_id])
        self.assertEqual([entry.history_id for entry in reopened.search("/s/1Fixture")],
                         [first_id])
        self.assertEqual([entry.history_id for entry in reopened.search("p=2")],
                         [video_id])
        self.assertEqual(len(reopened.search("")), 3)
        self.assertEqual(reopened.search("", source="quark")[0].source, "quark")
        self.assertEqual(reopened.search("", source="video")[0].reopen_url, VIDEO_URL)

    def test_entry_activity_moves_on_new_files_but_not_on_replay(self):
        store = self.make_store()
        share_url = "https://pan.baidu.com/s/1Clock"
        first_file = self.write_file("downloads/clock-1.mp4")
        second_file = self.write_file("downloads/clock-2.mp4")
        moments = [
            datetime(2026, 2, 1, 8, 0, tzinfo=timezone.utc),   # parse share
            datetime(2026, 2, 1, 8, 10, tzinfo=timezone.utc),  # bind first task
            datetime(2026, 2, 1, 8, 20, tzinfo=timezone.utc),  # bind second task
            datetime(2026, 2, 1, 9, 0, tzinfo=timezone.utc),   # first file
            datetime(2026, 2, 1, 10, 0, tzinfo=timezone.utc),  # parse video
            datetime(2026, 2, 1, 11, 0, tzinfo=timezone.utc),  # second file
            datetime(2026, 2, 1, 12, 0, tzinfo=timezone.utc),  # parse quark
            datetime(2026, 2, 1, 13, 0, tzinfo=timezone.utc),  # replay
        ]
        first_file_at = moments[3]
        second_file_at = moments[5]
        with mock.patch(
            "link_downloader.history._utc_now", side_effect=iter(moments)
        ):
            share_id = store.record_parsed(
                source="baidu", reopen_url=share_url, title="分享"
            )
            store.bind_task(history_id=share_id, task_id="clock-first")
            store.bind_task(history_id=share_id, task_id="clock-second")
            self.assertEqual(
                store.record_completed(
                    source="baidu", task_id="clock-first", file_path=first_file
                ),
                "recorded",
            )
            other_id = store.record_parsed(
                source="video", reopen_url=VIDEO_URL, title="另一条"
            )
            self.assertEqual(
                [entry.history_id for entry in store.search()],
                [other_id, share_id],
            )

            self.assertEqual(
                store.record_completed(
                    source="baidu", task_id="clock-second", file_path=second_file
                ),
                "recorded",
            )
            self.assertEqual(
                [entry.history_id for entry in store.search()],
                [share_id, other_id],
            )

            third_id = store.record_parsed(
                source="quark", reopen_url=QUARK_URL, title="第三条"
            )
            self.assertEqual(
                [entry.history_id for entry in store.search()],
                [third_id, share_id, other_id],
            )

            self.assertEqual(
                store.record_completed(
                    source="baidu", task_id="clock-second", file_path=second_file
                ),
                "duplicate",
            )
            self.assertEqual(
                [entry.history_id for entry in store.search()],
                [third_id, share_id, other_id],
            )

        files = {
            item.task_id: item.completed_at
            for item in store.search(source="baidu")[0].files
        }
        self.assertEqual(
            files,
            {"clock-first": first_file_at, "clock-second": second_file_at},
        )

    def test_b2_completed_files_duplicate_and_conflict(self):
        store = self.make_store()
        history_id = store.record_parsed(
            source="baidu", reopen_url=BAIDU_URL, title="分享"
        )
        store.bind_task(history_id=history_id, task_id="task-a")
        store.bind_task(history_id=history_id, task_id="task-b")
        store.bind_task(history_id=history_id, task_id="task-a")  # idempotent

        file_a = self.write_file("downloads/alpha.mp4", b"a")
        file_b = self.write_file("downloads/beta.mp4", b"b")
        file_c = self.write_file("downloads/gamma.mp4", b"c")
        self.assertEqual(
            store.record_completed(
                source="baidu", task_id="task-a", file_path=file_a, completed_at=T1
            ),
            "recorded",
        )
        self.assertEqual(
            store.record_completed(
                source="baidu", task_id="task-b", file_path=file_b, completed_at=T2
            ),
            "recorded",
        )
        self.assertEqual(
            store.record_completed(
                source="baidu", task_id="task-c", file_path=file_c, completed_at=T2
            ),
            "unbound",
        )
        store.bind_task(history_id=history_id, task_id="task-c")
        self.assertEqual(
            store.record_completed(
                source="baidu", task_id="task-c", file_path=file_c, completed_at=T2
            ),
            "recorded",
        )

        entry = store.search(source="baidu")[0]
        self.assertEqual([item.task_id for item in entry.files], ["task-b", "task-c", "task-a"])
        self.assertEqual([str(item.path) for item in entry.files],
                         [str(file_b), str(file_c), str(file_a)])

        replay = store.record_completed(
            source="baidu", task_id="task-a", file_path=file_a,
            completed_at=T1 + timedelta(hours=5),
        )
        self.assertEqual(replay, "duplicate")
        entry = store.search("alpha.mp4")[0]
        alpha = next(item for item in entry.files if item.task_id == "task-a")
        self.assertEqual(alpha.completed_at, T1)
        self.assertEqual(len(entry.files), 3)

        conflict = store.record_completed(
            source="baidu", task_id="task-a",
            file_path=self.root / "downloads" / "other.mp4",
        )
        self.assertEqual(conflict, "conflict")
        entry = store.search("beta.mp4")[0]
        self.assertEqual(len(entry.files), 3)
        self.assertEqual(
            next(item.path for item in entry.files if item.task_id == "task-a"), file_a
        )

        other_history = store.record_parsed(
            source="baidu", reopen_url="https://pan.baidu.com/s/2Other", title="另一条"
        )
        with self.assertRaises(HistoryConflictError):
            store.bind_task(history_id=other_history, task_id="task-a")
        self.assertEqual(
            store.record_completed(
                source="baidu", task_id="task-a", file_path=file_a, completed_at=T1
            ),
            "duplicate",
        )

    def test_b3_unbound_binding_and_new_process_snapshot(self):
        store = self.make_store()
        history_id = store.record_parsed(
            source="baidu", reopen_url=BAIDU_URL, title="迟到完成"
        )
        file_path = self.write_file("downloads/late.mp4")
        self.assertEqual(
            store.record_completed(
                source="baidu", task_id="late-task", file_path=file_path,
                completed_at=T1,
            ),
            "unbound",
        )
        self.assertEqual(store.search("late-task"), ())

        store.bind_task(history_id=history_id, task_id="late-task")
        self.assertEqual(
            store.record_completed(
                source="baidu", task_id="late-task", file_path=file_path,
                completed_at=T1,
            ),
            "recorded",
        )
        self.assertEqual(len(store.search(source="baidu")[0].files), 1)

        snapshot_id = store.record_parsed(
            source="quark", reopen_url=QUARK_URL, title="重启补登"
        )
        snapshot_file = self.write_file("downloads/snapshot.mp4")
        store.bind_task(history_id=snapshot_id, task_id="snapshot-task")
        store.close()

        payload = {
            "completions": [
                {
                    "source": "quark",
                    "task_id": "snapshot-task",
                    "path": str(snapshot_file),
                    "completed_at": T2.isoformat(),
                }
            ]
            * 2
        }
        self.assertEqual(
            self.new_process(_RECORD_BODY, **payload), ["recorded", "duplicate"]
        )

        reopened = self.make_store()
        entry = reopened.search(source="quark")[0]
        self.assertEqual(entry.history_id, snapshot_id)
        self.assertEqual(len(entry.files), 1)
        self.assertEqual(entry.files[0].path, snapshot_file)
        self.assertEqual(entry.files[0].completed_at, T2)

        self.assertEqual(
            reopened.record_completed(
                source="quark", task_id="snapshot-task", file_path=snapshot_file
            ),
            "duplicate",
        )

    def test_b3_non_completed_events_never_reach_store(self):
        store = self.make_store()
        history_id = store.record_parsed(
            source="video", reopen_url=VIDEO_URL, title="状态门"
        )
        for task_id in ("cancelled", "failed", "paused", "saved-dir"):
            store.bind_task(history_id=history_id, task_id=task_id)
        bridge = CompletionBridge(store, "video")
        file_path = self.write_file("downloads/never.mp4")
        events = [
            ("cancelled", {"status": "cancelled", "filePath": str(file_path)}),
            ("failed", {"status": "failed", "filePath": str(file_path)}),
            ("paused", {"status": "paused", "filePath": str(file_path)}),
            ("saved-dir", {"status": "completed", "saveDir": str(self.root)}),
            ("saved-dir", {"status": "completed", "progress": 1.0}),
            ("cancelled", {"status": "running"}),
        ]
        for task_id, event in events:
            self.assertIsNone(bridge.handle(task_id, event))
        self.assertEqual(bridge.calls, 0)
        self.assertEqual(store.search(source="video")[0].files, ())

    def test_b4_not_a_directory_component_is_missing(self):
        blocker = self.write_file("blocker.mp4")
        nested = blocker / "child.mp4"
        self.assertEqual(file_status(nested), "missing")
        with mock.patch.object(
            Path, "stat", side_effect=NotADirectoryError("not a directory")
        ):
            self.assertEqual(file_status(nested), "missing")
        with mock.patch.object(Path, "stat", side_effect=PermissionError("denied")):
            self.assertEqual(file_status(nested), "unavailable")

    def test_b4_file_status_after_move_delete_and_directory(self):
        store = self.make_store()
        history_id = store.record_parsed(
            source="baidu", reopen_url=BAIDU_URL, title="文件定位"
        )
        file_path = self.write_file("downloads/movie.mp4", b"movie")
        store.bind_task(history_id=history_id, task_id="movie-task")
        self.assertEqual(
            store.record_completed(
                source="baidu", task_id="movie-task", file_path=file_path,
                completed_at=T1,
            ),
            "recorded",
        )
        self.assertEqual(file_status(file_path), "present")

        store.close()
        reopened = self.make_store()
        entry = reopened.search("movie.mp4")[0]
        self.assertEqual(entry.files[0].path, file_path)
        self.assertEqual(file_status(entry.files[0].path), "present")

        moved = file_path.rename(self.root / "downloads" / "moved.mp4")
        self.assertEqual(file_status(file_path), "missing")
        entry = reopened.search("movie.mp4")[0]
        self.assertEqual(entry.files[0].path, file_path)
        self.assertEqual(entry.reopen_url, BAIDU_URL)
        moved.unlink()

        file_path.mkdir()
        self.assertEqual(file_status(file_path), "unavailable")
        self.assertEqual(reopened.search("文件定位")[0].files[0].path, file_path)
        file_path.rmdir()

        nested = self.write_file("gone/inside/nested.mp4")
        shutil.rmtree(self.root / "gone")
        self.assertEqual(file_status(nested), "missing")

        with mock.patch.object(Path, "stat", side_effect=PermissionError("denied")):
            self.assertEqual(file_status(file_path), "unavailable")

    def test_b5_injected_write_failure_keeps_committed_rows(self):
        store = self.make_store()
        committed_id = store.record_parsed(
            source="baidu", reopen_url=BAIDU_URL, title="已提交"
        )
        committed_file = self.write_file("downloads/committed.mp4")
        store.bind_task(history_id=committed_id, task_id="committed-task")
        store.record_completed(
            source="baidu", task_id="committed-task", file_path=committed_file,
            completed_at=T1,
        )
        parsed_only_id = store.record_parsed(
            source="video", reopen_url=VIDEO_URL, title="只有解析"
        )

        failed_id = store.record_parsed(
            source="quark", reopen_url=QUARK_URL, title="失败候选"
        )
        store.bind_task(history_id=failed_id, task_id="failed-task")
        failed_file = self.write_file("downloads/failed.mp4")

        raw = sqlite3.connect(str(self.db))
        try:
            raw.execute(
                "CREATE TRIGGER fail_completed_files"
                " BEFORE INSERT ON completed_files"
                " BEGIN SELECT RAISE(ABORT, 'injected write failure'); END"
            )
            raw.commit()
        finally:
            raw.close()

        with self.assertRaises(HistoryStorageError):
            store.record_completed(
                source="quark", task_id="failed-task", file_path=failed_file,
                completed_at=T2,
            )

        entries = store.search()
        self.assertEqual(len(entries), 3)
        self.assertEqual(
            sum(len(entry.files) for entry in entries), 1
        )
        failed_entry = store.search("失败候选")[0]
        self.assertEqual(failed_entry.files, ())
        self.assertEqual(
            store.search("已提交")[0].files[0].path, committed_file
        )

        from_new_process = self.new_process(_SEARCH_BODY, query="")
        self.assertEqual(len(from_new_process), 3)
        self.assertEqual(
            sum(len(item["files"]) for item in from_new_process), 1
        )
        self.assertIn(committed_id, {item["history_id"] for item in from_new_process})
        self.assertIn(parsed_only_id, {item["history_id"] for item in from_new_process})
        self.assertNotIn(
            "failed-task",
            {file["task_id"] for item in from_new_process for file in item["files"]},
        )

        raw = sqlite3.connect(str(self.db))
        try:
            raw.execute("DROP TRIGGER fail_completed_files")
            raw.commit()
        finally:
            raw.close()

        self.assertEqual(
            store.record_completed(
                source="quark", task_id="failed-task", file_path=failed_file,
                completed_at=T2,
            ),
            "recorded",
        )
        self.assertEqual(len(store.search("失败候选")[0].files), 1)
        after_retry = self.new_process(_SEARCH_BODY, query="")
        self.assertEqual(
            sum(len(item["files"]) for item in after_retry), 2
        )

    def test_b5_corrupt_or_newer_database_is_reported(self):
        corrupt = self.root / "corrupt.sqlite3"
        corrupt.write_bytes(b"\x00not a sqlite database" * 20)
        original = corrupt.read_bytes()
        with self.assertRaises(HistoryStorageError):
            HistoryStore(corrupt)
        self.assertEqual(corrupt.read_bytes(), original)

        newer = self.root / "newer.sqlite3"
        store = HistoryStore(newer)
        store.close()
        raw = sqlite3.connect(str(newer))
        try:
            raw.execute("PRAGMA user_version = 99")
            raw.commit()
        finally:
            raw.close()
        original = newer.read_bytes()
        with self.assertRaises(HistoryStorageError):
            HistoryStore(newer)
        self.assertEqual(newer.read_bytes(), original)
        raw = sqlite3.connect(str(newer))
        try:
            self.assertEqual(
                raw.execute("PRAGMA user_version").fetchone()[0], 99
            )
        finally:
            raw.close()

    def test_b6_share_history_and_no_password_leak(self):
        store = self.make_store()
        candidates = [
            {
                "source": "baidu",
                "url": BAIDU_URL,
                "password": "Ab12",
                "title": "百度分享",
            },
            {
                "source": "quark",
                "url": QUARK_URL,
                "password": "Qk34",
                "title": "夸克分享",
            },
        ]
        history_ids = {}
        for candidate in candidates:
            history_id = store.record_parsed(
                source=candidate["source"],
                reopen_url=candidate["url"],
                title=candidate["title"],
            )
            history_ids[candidate["source"]] = history_id
            store.bind_task(
                history_id=history_id, task_id=f"{candidate['source']}-task-1"
            )
            file_path = self.write_file(
                f"downloads/{candidate['source']}.mp4", candidate["source"].encode()
            )
            store.record_completed(
                source=candidate["source"],
                task_id=f"{candidate['source']}-task-1",
                file_path=file_path,
                completed_at=T1,
            )
        self.assertNotEqual(history_ids["baidu"], history_ids["quark"])

        none_id = store.record_parsed(
            source="video", reopen_url=None, title="直链下载"
        )
        none_again = store.record_parsed(
            source="video", reopen_url=None, title="直链下载"
        )
        self.assertNotEqual(none_id, none_again)
        store.bind_task(history_id=none_id, task_id="none-task")
        none_file = self.write_file("downloads/direct.mp4")
        store.record_completed(
            source="video", task_id="none-task", file_path=none_file,
            completed_at=T2,
        )

        store.close()

        entries = self.new_process(_SEARCH_BODY, query="")
        by_id = {item["history_id"]: item for item in entries}
        baidu = by_id[history_ids["baidu"]]
        quark = by_id[history_ids["quark"]]
        self.assertEqual(baidu["reopen_url"], BAIDU_URL)
        self.assertEqual(quark["reopen_url"], QUARK_URL)
        self.assertEqual(baidu["source"], "baidu")
        self.assertEqual(quark["source"], "quark")
        self.assertEqual(len(baidu["files"]), 1)
        self.assertEqual(len(quark["files"]), 1)

        reopens = [item for item in entries if item["reopen_url"]]
        for item in reopens:
            self.assertNotIn("pwd", item["reopen_url"].lower())
            self.assertIn(
                urlsplit(item["reopen_url"]).hostname,
                ("pan.baidu.com", "pan.quark.cn"),
            )

        visible = json.dumps(entries, ensure_ascii=False)
        self.assertNotIn("Ab12", visible)
        self.assertNotIn("Qk34", visible)
        raw_database = self.db.read_bytes()
        self.assertNotIn(b"Ab12", raw_database)
        self.assertNotIn(b"Qk34", raw_database)

        located = self.new_process(_SEARCH_BODY, query="direct.mp4")
        self.assertEqual([item["history_id"] for item in located], [none_id])
        self.assertIsNone(located[0]["reopen_url"])
        self.assertEqual(located[0]["files"][0]["path"], str(none_file))

        self.assertEqual(
            len(self.new_process(_SEARCH_BODY, query="", source="video")), 2
        )

    def test_b6_rejects_userinfo_and_netdisk_password_before_write(self):
        store = self.make_store()
        rejected = (
            ("baidu", "https://pan.baidu.com/s/1Fixture?pwd=Ab12", "Ab12", "pan.baidu.com"),
            ("quark", "https://pan.quark.cn/s/fixture?pwd=Qk34", "Qk34", "pan.quark.cn"),
            ("baidu", "https://pan.baidu.com/s/1Fixture?%70wd=En12", "En12", "pan.baidu.com"),
            ("quark", "https://pan.quark.cn/s/fixture?p%77d=Qk99", "Qk99", "pan.quark.cn"),
            (
                "baidu",
                "https://user:u5erPw@pan.baidu.com/s/1Fixture",
                "u5erPw",
                "pan.baidu.com",
            ),
            (
                "video",
                "https://user:u5erPw@www.bilibili.com/video/BV1Fixture/?p=2",
                "u5erPw",
                "www.bilibili.com",
            ),
        )
        for source, url, secret, host in rejected:
            with self.assertRaises(ValueError) as caught:
                store.record_parsed(source=source, reopen_url=url, title="不应写入")
            message = str(caught.exception)
            self.assertNotIn(secret, message)
            self.assertNotIn(host, message)
            self.assertNotIn("1Fixture", message)
        self.assertEqual(store.search(), ())

        baidu_id = store.record_parsed(
            source="baidu",
            reopen_url="https://pan.baidu.com/s/1Fixture?shareid=42",
            title="合法分享参数",
        )
        video_id = store.record_parsed(
            source="video", reopen_url=VIDEO_URL, title="合法视频参数"
        )
        encoded_id = store.record_parsed(
            source="quark",
            reopen_url="https://pan.quark.cn/s/fixture?%73hareid=42",
            title="编码参数名",
        )
        entries = store.search()
        self.assertEqual(len(entries), 3)
        by_id = {entry.history_id: entry for entry in entries}
        self.assertEqual(
            by_id[baidu_id].reopen_url,
            "https://pan.baidu.com/s/1Fixture?shareid=42",
        )
        self.assertEqual(by_id[video_id].reopen_url, VIDEO_URL)
        self.assertEqual(
            by_id[encoded_id].reopen_url,
            "https://pan.quark.cn/s/fixture?%73hareid=42",
        )

        store.close()
        raw_database = self.db.read_bytes()
        for secret in ("Ab12", "Qk34", "En12", "Qk99", "u5erPw"):
            self.assertNotIn(secret.encode(), raw_database)


if __name__ == "__main__":
    unittest.main()
