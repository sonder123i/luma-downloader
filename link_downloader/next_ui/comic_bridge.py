"""Windows Workbench bridge for comic import, chapter selection, download and books.

Mounted as context property `comic` in next_ui/app.py (and constructed by
RealStageController as a child object for lifecycle cleanliness).
All network/download work runs on background Python threads; Qt model updates
are marshalled onto the main thread via QTimer.singleShot.
"""

from __future__ import annotations

import json
import os
import uuid
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractListModel, QByteArray, QModelIndex, QObject, Property, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog

from ..comics.cbz import verify_cbz
from ..comics.download import ComicDownloadTask, DownloadHistory
from ..comics.epub import verify_epub
from ..comics.errors import ComicError
from ..comics.importer import ImportRejected, scan_local_directory
from ..comics.model import ComicBook, ComicChapter
from ..comics.naming import natural_key
from ..comics.plan import build_output_plan
from ..comics.runner import ExportRunner
from ..comics.selection import ChapterSelection
from ..comics.sources.base import SourceRegistry
from ..comics.sources.mangadex import MangaDexSource, default_transport


class ComicChapterModel(QAbstractListModel):
    RoleChapterId = Qt.ItemDataRole.UserRole + 1
    RoleGroupId = Qt.ItemDataRole.UserRole + 2
    RoleTitle = Qt.ItemDataRole.UserRole + 3
    RoleGroupTitle = Qt.ItemDataRole.UserRole + 4
    RolePages = Qt.ItemDataRole.UserRole + 5
    RoleChecked = Qt.ItemDataRole.UserRole + 6
    RolePreviewed = Qt.ItemDataRole.UserRole + 7
    RoleDownloaded = Qt.ItemDataRole.UserRole + 8
    RoleKey = Qt.ItemDataRole.UserRole + 9
    RoleDeclaredTotal = Qt.ItemDataRole.UserRole + 10

    _roles = {
        RoleChapterId: b"chapterId",
        RoleGroupId: b"groupId",
        RoleTitle: b"title",
        RoleGroupTitle: b"groupTitle",
        RolePages: b"pageCount",
        RoleChecked: b"checked",
        RolePreviewed: b"previewed",
        RoleDownloaded: b"downloaded",
        RoleKey: b"key",
        RoleDeclaredTotal: b"declaredTotal",
    }

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []

    def roleNames(self) -> dict[int, QByteArray]:
        return {k: QByteArray(v) for k, v in self._roles.items()}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        return self._rows[index.row()].get(self._roles.get(role, b"").decode(), None)

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()


class ComicTaskModel(QAbstractListModel):
    Roles = {
        Qt.ItemDataRole.UserRole + 1: "taskId",
        Qt.ItemDataRole.UserRole + 2: "title",
        Qt.ItemDataRole.UserRole + 3: "subtitle",
        Qt.ItemDataRole.UserRole + 4: "status",
        Qt.ItemDataRole.UserRole + 5: "statusText",
        Qt.ItemDataRole.UserRole + 6: "currentChapter",
        Qt.ItemDataRole.UserRole + 7: "completedPages",
        Qt.ItemDataRole.UserRole + 8: "totalPages",
        Qt.ItemDataRole.UserRole + 9: "failedPages",
        Qt.ItemDataRole.UserRole + 10: "speedText",
        Qt.ItemDataRole.UserRole + 11: "canPause",
        Qt.ItemDataRole.UserRole + 12: "canResume",
        Qt.ItemDataRole.UserRole + 13: "canCancel",
        Qt.ItemDataRole.UserRole + 14: "canOpen",
        Qt.ItemDataRole.UserRole + 15: "canRetry",
        Qt.ItemDataRole.UserRole + 16: "productPath",
        Qt.ItemDataRole.UserRole + 17: "outputDir",
        Qt.ItemDataRole.UserRole + 18: "formatLabel",
    }
    _map = {v: v for v in Roles.values()}

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []

    def roleNames(self) -> dict[int, QByteArray]:
        return {k: QByteArray(v) for k, v in self.Roles.items()}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        return self._rows[index.row()].get(self.Roles.get(role, ""), None)

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()


class _UiInvoker(QObject):
    post = Signal(str)


class ComicBridge(QObject):
    enabledChanged = Signal()
    onlineEnabledChanged = Signal()
    sourceChanged = Signal()
    busyChanged = Signal()
    workChanged = Signal()
    errorTextChanged = Signal()
    noticeTextChanged = Signal()
    chaptersChanged = Signal()
    selectionSummaryChanged = Signal()
    previewChanged = Signal()
    outputPreviewChanged = Signal()
    tasksChanged = Signal()
    historyChanged = Signal()
    sourcesChanged = Signal()
    localPathChanged = Signal()
    outputDirChanged = Signal()
    formatChanged = Signal()
    unitModeChanged = Signal()
    directionChanged = Signal()
    sortDescChanged = Signal()
    groupFilterChanged = Signal()
    groupsChanged = Signal()

    def __init__(self, data_dir: Path | None = None, *, settings=None, enable_offline_jobs: bool = True, parent=None) -> None:
        super().__init__(parent)
        self._data_dir = Path(data_dir or Path.home() / ".luma")
        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._comic_dir = self._data_dir / "comics"
        self._comic_dir.mkdir(parents=True, exist_ok=True)
        self._settings = settings
        self._pref_key = "comic_settings"

        prefs = {}
        if self._settings is not None:
            try:
                prefs = self._settings.get(self._pref_key) or {}
            except Exception:
                prefs = {}
        self._enabled = bool(prefs.get("enabled", True))
        self._online_enabled = bool(prefs.get("onlineEnabled", True))
        self._source_id = prefs.get("sourceId") or "mangadex"
        self._format = prefs.get("format") or "cbz"
        self._unit_mode = prefs.get("unitMode") or "chapter"
        self._direction = prefs.get("direction") or "rtl"
        self._conflict = prefs.get("conflict") or "rename"
        self._output_dir = prefs.get("outputDir") or str(Path.home() / "Downloads" / "LumaComics")
        self._local_path = ""

        self._registry = SourceRegistry()
        self._mangadex = MangaDexSource(transport=default_transport)
        self._registry.register(self._mangadex, enabled=self._online_enabled)

        self._book: ComicBook | None = None
        self._is_local = True
        self._sel = ChapterSelection()
        self._sort_desc = False
        self._group_filter = "all"
        self._search_filter = ""

        self._chapter_model = ComicChapterModel(self)
        self._task_model = ComicTaskModel(self)
        self._history_model = ComicTaskModel(self)

        self._busy = False
        self._error_text = ""
        self._notice_text = ""
        self._selection_summary = {"selectedCount": 0, "visibleSelectedCount": 0, "hiddenSelectedCount": 0,
                                   "visibleAllSelected": False, "canUndo": False}
        self._output_preview = {}
        self._preview_text = ""
        self._tasks: dict[str, dict] = {}  # taskId -> {job, kind, plan, book, selected, info}
        self._history = DownloadHistory(self._comic_dir / "comic-history.json")
        self._invoker = _UiInvoker(self)
        self._callbacks: dict[str, object] = {}
        self._invoker.post.connect(self._invoke_on_main)
        self._lock = threading.RLock()
        self._last_enqueue_error = ""
        self._smart_event_sink = None
        self._refresh_history_model()

    # ---------- basic properties ----------
    @Property(bool, notify=enabledChanged)
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self.setComicEnabled(bool(value))

    @Property(bool, notify=onlineEnabledChanged)
    def onlineEnabled(self) -> bool:
        return self._online_enabled

    @onlineEnabled.setter
    def onlineEnabled(self, value: bool) -> None:
        self.setOnlineEnabled(bool(value))

    @Property(str, notify=sourceChanged)
    def sourceId(self) -> str:
        return self._source_id

    @Property(str, notify=workChanged)
    def workTitle(self) -> str:
        return self._book.title if self._book else ""

    @Property(str, notify=workChanged)
    def workAuthor(self) -> str:
        return (self._book.author or "未知") if self._book else ""

    @Property(str, notify=workChanged)
    def workDescription(self) -> str:
        return self._book.description if self._book else ""

    @Property(str, notify=workChanged)
    def workStatusText(self) -> str:
        return self._book.status_text if self._book else ""

    @Property(int, notify=workChanged)
    def chapterTotal(self) -> int:
        return self._book.chapter_count if self._book else 0

    @Property(bool, notify=workChanged)
    def isLocalBook(self) -> bool:
        return self._is_local

    @Property(str, notify=workChanged)
    def workSourceLabel(self) -> str:
        if self._book is None:
            return ""
        return "本地目录" if self._is_local else "MangaDex（公开 API）"

    @Property(str, notify=localPathChanged)
    def localPath(self) -> str:
        return self._local_path

    @Property(str, notify=outputDirChanged)
    def outputDir(self) -> str:
        return self._output_dir

    @Property(str, notify=formatChanged)
    def format(self) -> str:
        return self._format

    @Property(str, notify=unitModeChanged)
    def unitMode(self) -> str:
        return self._unit_mode

    @Property(str, notify=directionChanged)
    def direction(self) -> str:
        return self._direction

    @Property(bool, notify=sortDescChanged)
    def sortDesc(self) -> bool:
        return self._sort_desc

    @Property(str, notify=groupFilterChanged)
    def groupFilter(self) -> str:
        return self._group_filter

    @Property(bool, notify=busyChanged)
    def busy(self) -> bool:
        return self._busy

    @Property(str, notify=errorTextChanged)
    def errorText(self) -> str:
        return self._error_text

    @Property(str, notify=noticeTextChanged)
    def noticeText(self) -> str:
        return self._notice_text

    @Property(QObject, constant=True)
    def chapterModel(self) -> ComicChapterModel:
        return self._chapter_model

    @Property(QObject, constant=True)
    def taskModel(self) -> ComicTaskModel:
        return self._task_model

    @Property(QObject, constant=True)
    def historyModel(self) -> ComicTaskModel:
        return self._history_model

    @Property("QVariantMap", notify=selectionSummaryChanged)
    def selectionSummary(self) -> dict:
        return self._selection_summary

    @Property("QVariantMap", notify=outputPreviewChanged)
    def outputPreview(self) -> dict:
        return self._output_preview

    @Property(str, notify=previewChanged)
    def previewText(self) -> str:
        return self._preview_text

    @Property("QVariantList", notify=groupsChanged)
    def groups(self) -> list:
        if self._book is None:
            return []
        return list(self._book.groups)

    @Property("QVariantList", notify=sourcesChanged)
    def sourceStatuses(self) -> list:
        out = []
        for s in self._registry.list_status():
            h = s.health or {}
            out.append({
                "id": s.source_id,
                "name": s.name,
                "version": s.version,
                "enabled": s.enabled,
                "note": "官方公开 API · 无需登录" if s.source_id == "mangadex" else "",
                "healthState": h.get("state", "unknown"),
                "healthLabel": h.get("stateLabel", "未检测"),
                "cooldownRemainingSec": h.get("cooldownRemainingSec", 0.0),
                "lastErrorCode": h.get("lastErrorCode", ""),
                "recoveryHint": h.get("recoveryHint", ""),
                "okCount": h.get("okCount", 0),
                "failCount": h.get("failCount", 0),
            })
        return out

    @Slot(str, bool)
    def setSourceEnabled(self, source_id: str, enabled: bool) -> None:
        sid = str(source_id or "").strip()
        try:
            self._registry.set_enabled(sid, bool(enabled))
        except KeyError:
            return
        if sid == "mangadex":
            self._online_enabled = bool(enabled)
            self._save_prefs()
            self.onlineEnabledChanged.emit()
        self.sourcesChanged.emit()

    @Slot(str)
    def resetSourceCooldown(self, source_id: str) -> None:
        self._registry.health.reset_cooldown(str(source_id or "").strip())
        self.sourcesChanged.emit()

    @Slot()
    def refreshSourceStatuses(self) -> None:
        self.sourcesChanged.emit()

    @Slot(str, str)
    def switchSourceSafely(self, new_source_id: str, new_work_id: str) -> None:
        """Manually switch source/work while clearing old book, selection, preview and errors (H03)."""
        if self._busy:
            self._set_error("当前正在加载目录，请稍后再切换来源。")
            return
        sid = str(new_source_id or "").strip()
        try:
            self._registry.get(sid, require_enabled=False)
        except ComicError as exc:
            self._set_error(exc.message)
            return
        old_work_id = self._book.work_id if self._book is not None else ""
        check = self._registry.validate_manual_source_switch(
            self._source_id, old_work_id, sid, str(new_work_id or "")
        )
        if not check["changed"]:
            return
        self._book = None
        self._is_local = False
        self._sel = ChapterSelection()
        self._group_filter = "all"
        self._search_filter = ""
        self._preview_text = ""
        self._error_text = ""
        self._source_id = sid
        self._set_notice(check["notice"])
        self._refresh_chapter_rows(recompute_preview=True)
        self.sourceChanged.emit()
        self.workChanged.emit()
        self.groupsChanged.emit()
        self.groupFilterChanged.emit()
        self.previewChanged.emit()
        self.errorTextChanged.emit()
        self.selectionSummaryChanged.emit()
        self.outputPreviewChanged.emit()
        self.sourcesChanged.emit()

    # ---------- settings ----------
    def _save_prefs(self) -> None:
        if self._settings is not None:
            try:
                self._settings.set(self._pref_key, {
                    "enabled": self._enabled,
                    "onlineEnabled": self._online_enabled,
                    "sourceId": self._source_id,
                    "format": self._format,
                    "unitMode": self._unit_mode,
                    "direction": self._direction,
                    "conflict": self._conflict,
                    "outputDir": self._output_dir,
                })
            except Exception:
                pass

    @Slot(bool)
    def setComicEnabled(self, value: bool) -> None:
        value = bool(value)
        if self._enabled == value:
            return
        self._enabled = value
        self._save_prefs()
        self.enabledChanged.emit()

    @Slot(bool)
    def setOnlineEnabled(self, value: bool) -> None:
        self._online_enabled = bool(value)
        try:
            self._registry.set_enabled("mangadex", self._online_enabled)
        except KeyError:
            pass
        self._save_prefs()
        self.onlineEnabledChanged.emit()
        self.sourcesChanged.emit()

    @Slot(str)
    def setFormat(self, fmt: str) -> None:
        if fmt in ("cbz", "epub"):
            self._format = fmt
            self._save_prefs()
            self.formatChanged.emit()
            self._recompute_plan_preview()

    @Slot(str)
    def setUnitMode(self, mode: str) -> None:
        if mode in ("chapter", "selection", "volume1", "volume2"):
            self._unit_mode = mode
            self._save_prefs()
            self.unitModeChanged.emit()
            self._recompute_plan_preview()

    @Slot(str)
    def setDirection(self, d: str) -> None:
        if d in ("ltr", "rtl"):
            self._direction = d
            self._save_prefs()
            self.directionChanged.emit()
            self._recompute_plan_preview()

    @Slot(str)
    def setOutputDir(self, path: str) -> None:
        p = Path(path).expanduser()
        if not path.strip():
            return
        self._output_dir = str(p)
        self._save_prefs()
        self.outputDirChanged.emit()
        self._recompute_plan_preview()

    @Slot()
    def chooseOutputDir(self) -> None:
        folder = QFileDialog.getExistingDirectory(None, "选择漫画保存目录", self._output_dir)
        if folder:
            self.setOutputDir(folder)

    @Slot()
    def chooseLocalDirectory(self) -> None:
        folder = QFileDialog.getExistingDirectory(None, "选择包含漫画图片的本地目录", self._local_path or str(Path.home()))
        if folder:
            self.importLocalPath(folder)

    @Slot(str)
    def importLocalPath(self, path: str) -> None:
        if self._busy:
            return
        p = Path(path)
        if not p.is_dir():
            self._set_error("所选路径不是本地文件夹。")
            return
        # Avoid output dir inside input dir
        if Path(self._output_dir).resolve() == p.resolve() or Path(self._output_dir).resolve().is_relative_to(p.resolve()):
            self.setOutputDir(str(p.parent / (p.name + "-成品")))
        self._set_busy(True)
        self._clear_error()

        def work() -> None:
            try:
                book = scan_local_directory(p, title=p.name, direction="ltr", decode_check=False)
                self._post_to_ui(lambda: self._apply_book(book, is_local=True, notice=f"已导入 {book.chapter_count} 个目录章节，请选择格式并导出。"))
            except (ImportRejected, Exception) as exc:
                msg = exc.message if isinstance(exc, ImportRejected) else f"导入失败：{exc}"
                self._post_to_ui(lambda: (self._set_error(msg), self._set_busy(False)))

        threading.Thread(target=work, daemon=True, name="comic-local-import").start()

    # ---------- online source ----------
    @Slot(str)
    def searchOrOpen(self, text: str) -> None:
        text = (text or "").strip()
        if self._busy or not text:
            return
        if not self._online_enabled:
            self._set_error("在线漫画来源已停用，可在本页开启或改用本地图片目录成书。")
            return
        self._set_busy(True)
        self._clear_error()

        def work() -> None:
            t0 = time.monotonic()
            sid = "mangadex"
            try:
                cooling, rem = self._registry.health.is_cooling_down(sid)
                if cooling:
                    self._post_to_ui(lambda rem=rem: (
                        self._set_error(f"来源冷却中，请等待约 {max(1, int(rem))} 秒后再试。"),
                        self.sourcesChanged.emit(),
                        self._set_busy(False),
                    ))
                    return
                src = self._registry.get(sid)
                if src.can_handle(text):
                    book = src.get_catalog(text)
                    self._registry.health.record_success(sid, latency_ms=(time.monotonic() - t0) * 1000.0)
                    self._post_to_ui(lambda: (
                        self.sourcesChanged.emit(),
                        self._apply_book(book, is_local=False, notice=f"已加载《{book.title}》目录，共 {book.chapter_count} 条。"),
                    ))
                else:
                    results = src.search(text, limit=20)
                    if not results:
                        self._registry.health.record_success(sid, latency_ms=(time.monotonic() - t0) * 1000.0)
                        self._post_to_ui(lambda: (
                            self.sourcesChanged.emit(),
                            self._set_notice("未找到匹配作品，请尝试更换关键词。"),
                            self._set_busy(False),
                        ))
                        return
                    # Load top result detail for immediate preview, keep search candidates in notice
                    book = src.get_catalog(results[0]["workId"])
                    self._registry.health.record_success(sid, latency_ms=(time.monotonic() - t0) * 1000.0)
                    msg = f"找到 {len(results)} 部作品，已显示第 1 部《{book.title}》。" + (
                        f"其他：{'、'.join(r['title'] for r in results[1:4])}" if len(results) > 1 else "")
                    self._post_to_ui(lambda: (
                        self.sourcesChanged.emit(),
                        self._apply_book(book, is_local=False, notice=msg),
                    ))
            except ComicError as exc:
                self._registry.health.record_failure(sid, exc.code, http_status=exc.http_status,
                                                     latency_ms=(time.monotonic() - t0) * 1000.0)
                self._post_to_ui(lambda exc=exc: (
                    self.sourcesChanged.emit(),
                    self._set_error(exc.message),
                    self._set_busy(False),
                ))
            except Exception as exc:
                self._registry.health.record_failure(sid, "source_unavailable",
                                                     latency_ms=(time.monotonic() - t0) * 1000.0)
                self._post_to_ui(lambda exc=exc: (
                    self.sourcesChanged.emit(),
                    self._set_error(f"解析失败：{type(exc).__name__}"),
                    self._set_busy(False),
                ))

        threading.Thread(target=work, daemon=True, name="comic-online-search").start()

    def _apply_book(self, book: ComicBook, *, is_local: bool, notice: str) -> None:
        self._book = book
        self._is_local = is_local
        self._group_filter = "all"
        self._sort_desc = False
        self._groupFilterEmit()

        # Default selection: local = all complete chapters, online = none (explicit user choice, preview rule)
        self._sel = ChapterSelection()
        self._sel.set_catalog(self._chapter_dicts())
        if is_local:
            for c in book.chapters:
                if c.complete:
                    self._sel.set_checked(c.group_id, c.chapter_id, True)
        if not is_local:
            src = self._registry.get("mangadex", require_enabled=False)
            keys = self._history.downloaded_chapter_keys(src.source_id, book.work_id)
            self._sel.set_downloaded_keys({(k.split("/", 1)[0], k.split("/", 1)[1]) for k in keys})
        self._refresh_chapter_rows()
        self.workChanged.emit()
        self.groupsChanged.emit()
        self._groupFilterEmit()
        self.localPathChanged.emit() if is_local else None
        self._local_path = next((c.source_dir or "" for c in book.chapters if c.source_dir), "") if is_local else ""
        self.localPathChanged.emit()
        self._recompute_plan_preview()
        self._set_busy(False)
        self._set_notice(notice)

    def _groupFilterEmit(self) -> None:
        self.groupFilterChanged.emit()
        self.sortDescChanged.emit()

    def _chapter_dicts(self) -> list[dict]:
        if self._book is None:
            return []
        group_titles = {g["groupId"]: g.get("title") or g["groupId"] for g in self._book.groups}
        ordered = self._book.chapters
        if self._sort_desc:
            # Reverse display order per group, keep groups in order
            out: list[ComicChapter] = []
            groups: dict[str, list[ComicChapter]] = {}
            for ch in ordered:
                groups.setdefault(ch.group_id, []).append(ch)
            for gid in [g["groupId"] for g in self._book.groups]:
                out.extend(reversed(groups.get(gid, [])))
            ordered = out
        rows = []
        for c in ordered:
            if self._group_filter != "all" and c.group_id != self._group_filter:
                continue
            if self._search_filter and self._search_filter.casefold() not in c.title.casefold():
                continue
            rows.append({
                "chapterId": c.chapter_id, "groupId": c.group_id, "title": c.title,
                "groupTitle": group_titles.get(c.group_id, c.group_id),
                "pageCount": len(c.pages), "checked": (c.group_id, c.chapter_id) in self._sel._selected,
                "previewed": self._sel.preview_key == (c.group_id, c.chapter_id),
                "downloaded": (c.group_id, c.chapter_id) in self._sel._downloaded_keys,
                "key": f"{c.group_id}/{c.chapter_id}",
                "declaredTotal": c.declared_total,
                "complete": c.complete,
            })
        return rows

    def _refresh_chapter_rows(self, *, recompute_preview: bool = True) -> None:
        rows = self._chapter_dicts()
        self._chapter_model.set_rows(rows)
        visible_keys = [(r["groupId"], r["chapterId"]) for r in rows]
        self._selection_summary = self._sel.summary(visible_keys)
        self.selectionSummaryChanged.emit()
        self.chaptersChanged.emit()
        if recompute_preview:
            self._recompute_plan_preview()

    # ---------- selection slots ----------
    @Slot(str)
    def setGroupFilter(self, group_id: str) -> None:
        self._group_filter = group_id or "all"
        self.groupFilterChanged.emit()
        self._refresh_chapter_rows()

    @Slot(str)
    def setSearchFilter(self, text: str) -> None:
        self._search_filter = text or ""
        self._refresh_chapter_rows()

    @Slot(bool)
    def setSortDesc(self, desc: bool) -> None:
        self._sort_desc = bool(desc)
        self.sortDescChanged.emit()
        self._refresh_chapter_rows()

    @Slot(str, str)
    def previewChapter(self, group_id: str, chapter_id: str) -> None:
        self._sel.click_title(group_id, chapter_id)
        if self._book is not None:
            ch = self._book.find_chapter(group_id, chapter_id)
            if ch is not None:
                self._preview_text = f"预览：{ch.title} · 页数 {len(ch.pages) if ch.pages else (ch.declared_total if ch.declared_total is not None else '待定')} · 点击勾选框决定是否下载"
        self._refresh_chapter_rows()
        self.previewChanged.emit()

    @Slot(str, str, bool)
    def setChapterChecked(self, group_id: str, chapter_id: str, checked: bool) -> None:
        self._sel.set_checked(group_id, chapter_id, checked)
        self._refresh_chapter_rows()

    @Slot()
    def selectAllVisible(self) -> None:
        keys = [(r["chapterId"], r["groupId"]) for r in []]
        vis = [(r["groupId"], r["chapterId"]) for r in self._chapter_model._rows]
        self._sel.select_all_visible(vis)
        self._refresh_chapter_rows()

    @Slot()
    def invertVisible(self) -> None:
        vis = [(r["groupId"], r["chapterId"]) for r in self._chapter_model._rows]
        self._sel.invert_visible(vis)
        self._refresh_chapter_rows()

    @Slot(str)
    def selectRange(self, text: str) -> None:
        vis = [(r["groupId"], r["chapterId"]) for r in self._chapter_model._rows]
        n = self._sel.apply_range(text, vis)
        self._refresh_chapter_rows()
        self._set_notice(f"范围选择已勾选 {n} 个章节。")

    @Slot()
    def clearSelection(self) -> None:
        self._sel.clear()
        self._refresh_chapter_rows()

    @Slot()
    def undoSelection(self) -> None:
        if self._sel.undo():
            self._refresh_chapter_rows()

    @Slot()
    def selectOnlyNotDownloaded(self) -> None:
        if self._book is None:
            return
        all_k = [(c.group_id, c.chapter_id) for c in self._book.chapters]
        for k in all_k:
            if k not in self._sel._selected:
                self._sel.set_checked(k[0], k[1], True)
        self._sel.select_only_not_downloaded()
        self._refresh_chapter_rows()

    @Slot()
    def refreshCatalog(self) -> None:
        if self._book is None or self._busy or self._is_local:
            return
        old_selected = list(self._sel._selected)
        wid = self._book.work_id
        self._set_busy(True)

        def work() -> None:
            t0 = time.monotonic()
            sid = "mangadex"
            try:
                cooling, rem = self._registry.health.is_cooling_down(sid)
                if cooling:
                    self._post_to_ui(lambda rem=rem: (
                        self._set_error(f"来源冷却中，请等待约 {max(1, int(rem))} 秒后再试。"),
                        self.sourcesChanged.emit(),
                        self._set_busy(False),
                    ))
                    return
                src = self._registry.get(sid)
                fresh = src.get_catalog(wid)
                self._registry.health.record_success(sid, latency_ms=(time.monotonic() - t0) * 1000.0)
                def apply():
                    self._book = fresh
                    self._sel.set_catalog(self._chapter_dicts())
                    self._sel._selected = [k for k in old_selected if k in self._sel._all_keys]
                    keys = self._history.downloaded_chapter_keys(src.source_id, fresh.work_id)
                    self._sel.set_downloaded_keys({(k.split("/", 1)[0], k.split("/", 1)[1]) for k in keys})
                    self._refresh_chapter_rows()
                    self.sourcesChanged.emit()
                    self.workChanged.emit()
                    self.groupsChanged.emit()
                    self._set_busy(False)
                    self._set_notice("目录已刷新，有效勾选按章节 ID 保留。")
                self._post_to_ui(apply)
            except ComicError as exc:
                self._registry.health.record_failure(sid, exc.code, http_status=exc.http_status,
                                                     latency_ms=(time.monotonic() - t0) * 1000.0)
                self._post_to_ui(lambda exc=exc: (
                    self.sourcesChanged.emit(),
                    self._set_error(exc.message),
                    self._set_busy(False),
                ))
            except Exception as exc:
                self._registry.health.record_failure(sid, "source_unavailable",
                                                     latency_ms=(time.monotonic() - t0) * 1000.0)
                self._post_to_ui(lambda exc=exc: (
                    self.sourcesChanged.emit(),
                    self._set_error(f"刷新失败：{type(exc).__name__}"),
                    self._set_busy(False),
                ))

        threading.Thread(target=work, daemon=True, name="comic-catalog-refresh").start()

    # ---------- output plan preview & submit ----------
    def _volume_groups(self) -> list[list[tuple[str, str]]] | None:
        if self._unit_mode not in ("volume1", "volume2") or not self._sel._selected:
            return None
        keys = [(g, c) for (g, c) in self._sel._selected]
        # Explicit user draft split: first half vs second half of selected chapters in canonical order
        mid = (len(keys) + 1) // 2
        groups = [keys[:mid]]
        if self._unit_mode == "volume2" and keys[mid:]:
            groups.append(keys[mid:])
        return groups

    def _effective_unit_mode(self) -> str:
        return {"volume1": "selection", "volume2": "selection"}.get(self._unit_mode, self._unit_mode)

    def _vgroups_for(self, selected):
        if self._unit_mode not in ("volume1", "volume2") or not selected:
            return None
        keys = [(g, c) for (g, c) in selected]
        mid = (len(keys) + 1) // 2
        vgroups = [keys[:mid]]
        if self._unit_mode == "volume2" and keys[mid:]:
            vgroups.append(keys[mid:])
        return vgroups

    def _plan_for_selection(self, book: ComicBook, selected):
        unit_mode = self._effective_unit_mode()
        return build_output_plan(
            book, selected=list(selected), output_format=self._format,
            unit_mode=unit_mode, volume_groups=self._vgroups_for(selected),
            direction=self._direction, output_dir=self._output_dir, conflict=self._conflict,
        )

    def _preview_from_plan(self, plan, fmt: str) -> dict:
        s = plan.summary()
        probs = list(dict.fromkeys(p for u in s["products"] for p in u["problems"]))[:3]
        return {
            "ready": s["allReady"],
            "chapterCount": s["chapterCount"],
            "productCount": s["productCount"],
            "format": str(fmt).upper(),
            "saveDir": s["outputDir"],
            "sampleName": s["products"][0]["filename"] if s["products"] else "—",
            "sizeText": (f"约 {s['estimatedBytes'] / 1048576:.2f} MB" if s["estimatedBytes"] >= 1048576 else f"约 {max(1, s['estimatedBytes'] // 1024)} KB") if s["estimatedBytes"] else "待定",
            "conflictText": "自动编号避让（不覆盖已有文件）" if plan.conflict == "rename" else "跳过同名文件",
            "directionLabel": "从右向左（不改变页序）" if plan.direction == "rtl" else "从左向右",
            "problems": probs,
        }

    def _recompute_plan_preview(self) -> None:
        if self._book is None or not self._sel._selected:
            self._output_preview = {
                "ready": False, "chapterCount": 0, "productCount": 0, "format": self._format,
                "saveDir": self._output_dir, "sampleName": "—", "sizeText": "待定",
                "conflictText": "自动编号避让" if self._conflict == "rename" else "跳过同名",
                "directionLabel": "从右向左" if self._direction == "rtl" else "从左向右",
                "problems": [],
            }
            self.outputPreviewChanged.emit()
            return
        try:
            plan = self._plan_for_selection(self._book, self._sel._selected)
            self._output_preview = self._preview_from_plan(plan, self._format)
        except ComicError as exc:
            self._output_preview = {"ready": False, "problems": [exc.message], "chapterCount": len(self._sel._selected),
                                    "productCount": 0, "format": self._format.upper(), "saveDir": self._output_dir,
                                    "sampleName": "—", "sizeText": "待定", "conflictText": "", "directionLabel": ""}
        self.outputPreviewChanged.emit()

    def _enqueue_task(self, book_snapshot, selected_snapshot, plan, *, fmt: str = "",
                      direction: str = "", out_dir: str = "", conflict: str = "",
                      volume_groups=None) -> str | None:
        """Create and start one task from an already frozen output plan.

        Preview and submission therefore share the exact same plan object, and
        cancel/failure before this point enqueues nothing.
        """
        self._last_enqueue_error = ""
        if self._busy:
            self._last_enqueue_error = "漫画页正在解析目录或准备任务，未提交下载"
            return None
        selected_snapshot = list(selected_snapshot or [])
        if not selected_snapshot:
            self._last_enqueue_error = "尚未选择任何章节"
            return None
        is_local = book_snapshot.source_id == "local"
        if not is_local and not self._online_enabled:
            self._last_enqueue_error = "在线漫画来源已停用，未提交下载"
            self._set_error(self._last_enqueue_error + "（不会切换其他来源）。")
            return None
        fmt = fmt or plan.format
        direction = direction or plan.direction
        out_dir = out_dir or str(plan.output_dir)
        conflict = conflict or plan.conflict
        task_id = f"cb-{int(time.time() * 1000)}-{uuid.uuid4().hex[:4]}"
        row = {
            "taskId": task_id, "title": book_snapshot.title,
            "subtitle": f"{len(selected_snapshot)} 话 · {fmt.upper()}",
            "status": "queued", "statusText": "等待", "currentChapter": "",
            "completedPages": 0, "totalPages": 0, "failedPages": 0, "speedText": "",
            "canPause": False, "canResume": False, "canCancel": True,
            "canOpen": False, "canRetry": False, "productPath": "", "outputDir": out_dir,
            "formatLabel": fmt.upper(),
        }
        entry = {
            "id": task_id, "row": row, "runner": None, "job": None, "book": book_snapshot,
            "selected": selected_snapshot, "format": fmt, "unitMode": plan.unit_mode,
            "volumeGroups": volume_groups, "direction": direction, "outDir": out_dir,
            "stateDir": self._comic_dir / "tasks" / task_id,
            "kind": "local" if is_local else "online", "plan": plan, "conflict": conflict,
        }
        with self._lock:
            self._tasks[task_id] = entry
        self._refresh_tasks_model()
        if is_local:
            runner = ExportRunner(book_snapshot, plan, state_dir=entry["stateDir"])
            entry["runner"] = runner
            self._start_worker(task_id, lambda: runner.run(), local_runner=runner)
        else:
            try:
                job = ComicDownloadTask(
                    self._mangadex, book_snapshot, selected_snapshot, output_format=fmt,
                    unit_mode=plan.unit_mode, volume_groups=None, direction=direction,
                    output_dir=out_dir, cache_dir=self._comic_dir / "cache",
                    state_dir=entry["stateDir"], max_retries=3, conflict=conflict,
                    shared_history=self._history, output_plan=plan,
                )
            except Exception as exc:  # noqa: BLE001
                self._tasks.pop(task_id, None)
                self._refresh_tasks_model()
                self._last_enqueue_error = f"创建漫画任务失败：{type(exc).__name__}"
                self._set_error(self._last_enqueue_error)
                return None
            entry["job"] = job
            self._start_worker(task_id, lambda: job.run(), job=job)
        return task_id

    @Slot()
    def startSelected(self) -> None:
        if self._book is None or self._busy:
            if self._busy:
                self._set_notice("已有解析或本地任务正在准备中，请稍候。")
            return
        if not self._sel._selected:
            self._set_error("尚未勾选任何章节。")
            return
        try:
            plan = self._plan_for_selection(self._book, list(self._sel._selected))
        except ComicError as exc:
            self._set_error(exc.message)
            return
        task_id = self._enqueue_task(self._book, list(self._sel._selected), plan,
                                     fmt=self._format, direction=self._direction,
                                     out_dir=str(plan.output_dir), conflict=self._conflict,
                                     volume_groups=self._vgroups_for(list(self._sel._selected)))
        if task_id is None and self._last_enqueue_error:
            self._set_error(self._last_enqueue_error)

    # ---------- bookshelf one-click exact-key push (S05 -> M07) ----------
    def selectChaptersByKeys(self, source_id: str, work_key: str, keys) -> str:
        """Select exact (groupId, chapterId) keys from the loaded online catalog and submit.

        Never matches by title, never switches source, never enqueues when any
        requested key vanished from the current catalog. Preview and submission
        use the same frozen output plan; any refusal/error leaves the shelf's
        user selection untouched and enqueues nothing.
        """
        self._last_enqueue_error = ""
        if not self._enabled:
            msg = "漫画功能已关闭，未提交下载（书架选择已保留）。"
            self._set_notice(msg)
            return msg
        if str(source_id or "") == "local":
            msg = "本地作品没有在线章节可补下；请在「漫画」页导入本地目录重新成书（未入队）。"
            self._set_notice(msg)
            return msg
        if not self._online_enabled:
            msg = "在线漫画来源已关闭，未提交下载（书架选择已保留）。"
            self._set_notice(msg)
            return msg
        if isinstance(keys, str):
            keys = [keys]
        if not isinstance(keys, (list, tuple)) or not keys:
            msg = "书架补下计划为空：没有需要补下的章节（未入队）。"
            self._set_notice(msg)
            return msg
        pairs = []
        seen = set()
        for k in keys:
            if isinstance(k, (list, tuple)) and len(k) == 2:
                gid, cid = str(k[0]), str(k[1])
            else:
                gid, sep, cid = str(k or "").partition("/")
                if not sep:
                    continue
            if not gid or not cid:
                continue
            if (gid, cid) not in seen:
                seen.add((gid, cid))
                pairs.append((gid, cid))
        if not pairs:
            msg = "书架补下计划中的章节键无效，未提交下载（书架选择已保留）。"
            self._set_notice(msg)
            return msg
        try:
            src = self._registry.get(str(source_id), require_enabled=False)
        except ComicError:
            src = None
        if src is None:
            msg = f"来源「{source_id}」尚未加载，禁止换源下载；未提交（书架选择已保留）。"
            self._set_notice(msg)
            return msg
        if not self._registry.is_enabled(str(source_id)):
            msg = f"来源「{source_id}」已停用，未提交下载（书架选择已保留）。"
            self._set_notice(msg)
            return msg
        if str(source_id) != str(getattr(self._mangadex, "source_id", "")):
            msg = f"当前漫画页在线来源与书架作品来源「{source_id}」不一致，禁止跨来源下载（未入队，书架选择已保留）。"
            self._set_notice(msg)
            return msg
        book = self._book
        if (book is None or self._is_local or str(book.source_id) != str(source_id)
                or str(book.work_id) != str(work_key)):
            msg = "当前漫画页未加载该书目（或加载的是其他作品），未提交下载；请先在「漫画」页打开该作品后重试（书架选择已保留）。"
            self._set_notice(msg)
            return msg
        if self._busy:
            msg = "漫画页正在解析目录或准备任务，未提交下载；请稍后重试（书架选择已保留）。"
            self._set_notice(msg)
            return msg
        missing = []
        selected = []
        for gid, cid in pairs:
            matches = [c for c in book.chapters if c.group_id == gid and c.chapter_id == cid]
            if len(matches) != 1:
                missing.append(f"{gid}/{cid}")
            else:
                selected.append((gid, cid))
        if missing:
            msg = (f"有 {len(missing)} 个章节已从当前来源目录消失或身份不唯一（{'、'.join(missing[:3])}"
                   f"{'…' if len(missing) > 3 else ''}），已取消本次直推且未换源（书架选择已保留），请刷新目录后重试。")
            self._set_notice(msg)
            return msg
        try:
            plan = self._plan_for_selection(book, selected)
        except ComicError as exc:
            msg = f"输出计划未就绪：{exc.message}；未提交下载（书架选择已保留）。"
            self._set_error(msg)
            return msg
        summary = plan.summary()
        if not summary.get("allReady"):
            probs = list(dict.fromkeys(p for u in summary["products"] for p in u.get("problems", [])))[:3]
            msg = f"输出预览未就绪：{'；'.join(probs) or '存在不可用章节'}；未提交下载（书架选择已保留）。"
            self._set_error(msg)
            return msg
        # Submit first; only commit browse selection/preview after the task exists
        # so a failed/refused submit leaves the user's current selection untouched.
        task_id = self._enqueue_task(book, selected, plan, fmt=self._format,
                                     direction=self._direction, out_dir=str(plan.output_dir),
                                     conflict=self._conflict,
                                     volume_groups=self._vgroups_for(selected))
        if not task_id:
            msg = f"未能提交下载：{self._last_enqueue_error or '漫画下载器繁忙'}（书架选择已保留）。"
            self._set_error(msg)
            return msg
        self._sel = ChapterSelection()
        self._sel.set_catalog(self._chapter_dicts())
        for gid, cid in selected:
            self._sel.set_checked(gid, cid, True)
        self._refresh_chapter_rows(recompute_preview=False)
        self._output_preview = self._preview_from_plan(plan, self._format)
        self.outputPreviewChanged.emit()
        names = "、".join(u.filename for u in plan.units[:3]) + ("…" if len(plan.units) > 3 else "")
        msg = (f"已按书架补下计划提交 {len(selected)} 话（{self._format.upper()}，{len(plan.units)} 个成品，"
               f"保存到 {plan.output_dir}）：{names}。")
        self._set_notice(msg)
        return msg

    def enqueueSmartItem(self, item: dict, opts: dict | None = None) -> dict | None:
        """Enqueue one comic chapter from a subscription/automation item without touching browse state."""
        self._last_enqueue_error = ""
        opts = dict(opts or {})
        if not self._enabled:
            self._last_enqueue_error = "漫画功能已关闭"
            return None
        if not self._online_enabled:
            self._last_enqueue_error = "在线漫画来源已关闭"
            return None
        if not isinstance(item, dict):
            self._last_enqueue_error = "漫画入队条目无效"
            return None
        cid = str(item.get("chapterId") or "").strip().lower()
        gid = str(item.get("groupId") or "main").strip()
        work_id = str(item.get("workId") or item.get("workKey") or "").strip()
        if not cid or not work_id:
            self._last_enqueue_error = "漫画条目缺少章节或作品身份，未入队"
            return None
        if (len(work_id) > 200 or any(ord(ch) < 32 for ch in work_id)
                or any(tok in work_id for tok in ("/", "\\", ".."))
                or len(cid) > 200 or any(ord(ch) < 32 for ch in cid)
                or len(gid) > 100 or any(ord(ch) < 32 for ch in gid)):
            self._last_enqueue_error = "漫画条目身份包含非法路径字符，已拒绝入队"
            return None
        item_src = str(item.get("sourceId") or "").lower()
        if item_src and item_src not in ("mangadex", "mangadex.org", "www.mangadex.org", "api.mangadex.org"):
            self._last_enqueue_error = f"来源 {item_src} 与当前在线漫画来源不一致，禁止跨来源入队"
            return None
        preset = opts.get("preset") if isinstance(opts.get("preset"), dict) else {}
        out_fmt = str(preset.get("outputFormat") or "").lower()
        if out_fmt in ("cbz", "epub"):
            fmt = out_fmt
        elif out_fmt in ("", "original"):
            fmt = self._format
        else:
            self._last_enqueue_error = f"漫画方案不支持输出格式 {out_fmt}"
            return None
        direction = preset.get("direction") or self._direction
        if direction not in ("ltr", "rtl"):
            self._last_enqueue_error = "漫画阅读方向无效"
            return None
        conflict = preset.get("conflict") or self._conflict
        if conflict not in ("rename", "skip"):
            conflict = self._conflict
        out_dir = str(opts.get("directory") or preset.get("saveDir") or self._output_dir)
        if not out_dir.strip():
            self._last_enqueue_error = "未配置漫画保存目录"
            return None
        unit_mode = preset.get("unitMode") or "chapter"
        if unit_mode not in ("chapter", "selection", "groups"):
            unit_mode = "chapter"
        if preset.get("skipDownloaded", True):
            try:
                keys = self._history.downloaded_chapter_keys(self._mangadex.source_id, work_id)
            except Exception:
                keys = set()
            if f"{gid}/{cid}" in keys:
                self._last_enqueue_error = "该章节已有已验证成品，按方案跳过"
                return None
        title = str(item.get("workTitle") or item.get("title") or work_id)
        chapter_title = str(item.get("chapterTitle") or item.get("title") or cid)
        raw_declared = item.get("pageCount")
        declared_total = (int(raw_declared)
                          if isinstance(raw_declared, (int, float)) and not isinstance(raw_declared, bool)
                          and int(raw_declared) > 0 else None)
        raw_order = item.get("order")
        order = int(raw_order) if isinstance(raw_order, (int, float)) and not isinstance(raw_order, bool) and raw_order > 0 else 1
        chapter = ComicChapter(chapter_id=cid, group_id=gid, title=chapter_title,
                               order=order, declared_total=declared_total)
        book = ComicBook(
            work_id=work_id, title=title, source_id=self._mangadex.source_id,
            source_version=getattr(self._mangadex, "version", "1.0.0"),
            author=str(item.get("author") or ""), language=str(item.get("language") or "zh"),
            direction=direction, groups=[{"groupId": gid, "title": gid}], chapters=[chapter],
        )
        try:
            plan = build_output_plan(
                book, selected=[(gid, cid)], output_format=fmt,
                unit_mode="selection" if unit_mode != "chapter" else "chapter",
                volume_groups=None, direction=direction, output_dir=out_dir, conflict=conflict,
            )
        except ComicError as exc:
            self._last_enqueue_error = exc.message
            return None
        summary = plan.summary()
        if not summary.get("allReady"):
            probs = list(dict.fromkeys(p for u in summary["products"] for p in u.get("problems", [])))
            self._last_enqueue_error = "；".join(probs) or "漫画输出计划未就绪"
            return None
        task_id = self._enqueue_task(book, [(gid, cid)], plan, fmt=fmt, direction=direction,
                                     out_dir=str(plan.output_dir), conflict=conflict)
        if not task_id:
            return None
        return {"id": task_id, "taskId": task_id}

    def _start_worker(self, task_id: str, fn, *, local_runner=None, job=None) -> None:
        def run() -> None:
            t = self._tasks[task_id]
            t["row"].update({"status": "running", "statusText": "解析中", "canPause": True})
            self._post_to_ui(self._refresh_tasks_model)
            timer_stop = threading.Event()

            def poll() -> None:
                while not timer_stop.is_set():
                    time.sleep(0.25)
                    r = local_runner or job
                    if r is None:
                        continue
                    if local_runner is not None:
                        p = local_runner.progress
                        status = local_runner.status
                        row_update = {
                            "status": status,
                            "statusText": p.get("phase", status),
                            "currentChapter": p.get("currentChapter", ""),
                            "completedPages": p.get("completedPages", 0),
                            "totalPages": p.get("totalPagesInUnit", 0) or t["row"]["totalPages"],
                            "failedPages": len(p.get("failedProducts", [])),
                            "speedText": "",
                        }
                    else:
                        labels = {"resolving": "解析中", "queued": "等待", "downloading": "下载中", "paused": "暂停",
                                  "packaging": "成书中", "verifying": "校验中", "completed": "已完成",
                                  "partial_failed": "部分失败", "failed": "失败", "cancelled": "已取消"}
                        status = r.status
                        rate = getattr(r, "byte_rate", 0) / 1048576
                        row_update = {
                            "status": status,
                            "statusText": labels.get(status, status),
                            "currentChapter": getattr(r, "current_chapter", ""),
                            "completedPages": getattr(r, "completed_pages", 0),
                            "totalPages": getattr(r, "total_pages", 0),
                            "failedPages": getattr(r, "failed_pages", 0),
                            "speedText": f"{rate:.1f} MB/s" if status == "downloading" and rate > 0.01 else "",
                        }
                    with self._lock:
                        t["row"].update(row_update)
                    self._post_to_ui(self._refresh_tasks_model)

            pt = threading.Thread(target=poll, daemon=True)
            pt.start()
            try:
                res = fn()
            except Exception as exc:
                res = {"status": "failed", "progress": {"completedProducts": [], "failedProducts": [{"reason": f"任务执行异常（{type(exc).__name__}），请重试。"}]}}
            timer_stop.set()
            pt.join(timeout=1.0)

            def finish() -> None:
                status = res.get("status", "failed")
                labels = {"completed": "已完成", "partial_failed": "部分失败", "failed": "失败", "cancelled": "已取消"}
                products = res.get("products") or (res.get("progress", {}) or {}).get("completedProducts", [])
                path = products[0]["path"] if products else ""
                with self._lock:
                    if (t.get("row") or {}).get("status") == "cancelled" and status == "completed":
                        pass  # never let an old cancelled task flip back to completed in the UI list
                    t["row"].update({
                        "status": status, "statusText": labels.get(status, status),
                        "canPause": False, "canResume": False, "canCancel": False,
                        "canOpen": bool(path), "canRetry": status in ("failed", "partial_failed", "cancelled"),
                        "productPath": path,
                    })
                self._refresh_tasks_model()
                self._refresh_history_model()
                # Update 已下载 markers on current open online work from verified receipts.
                if self._book is not None and not self._is_local:
                    keys = self._history.downloaded_chapter_keys(self._mangadex.source_id, self._book.work_id)
                    self._sel.set_downloaded_keys({(k.split("/", 1)[0], k.split("/", 1)[1]) for k in keys})
                    self._refresh_chapter_rows()
                try:
                    sel = t.get("selected") or []
                    self._emit_smart_event({
                        "taskId": task_id, "status": status, "title": t["book"].title,
                        "sourceId": t["book"].source_id, "workId": t["book"].work_id,
                        "chapterId": sel[0][1] if sel else "", "groupId": sel[0][0] if sel else "",
                        "format": t["format"], "products": products,
                        "verified": bool(products) and status in ("completed", "partial_failed"),
                        "error": (res.get("error") or "") if isinstance(res, dict) else "",
                    })
                except Exception:
                    pass
            self._post_to_ui(finish)

        threading.Thread(target=run, daemon=True, name=f"comic-run-{task_id}").start()

    @Slot(str)
    def pauseTask(self, task_id: str) -> None:
        t = self._tasks.get(task_id)
        if not t:
            return
        obj = t.get("runner") or t.get("job")
        if obj is not None:
            obj.pause()
        t["row"].update({"status": "paused", "statusText": "暂停", "canPause": False, "canResume": True})
        self._refresh_tasks_model()

    @Slot(str)
    def resumeTask(self, task_id: str) -> None:
        t = self._tasks.get(task_id)
        if not t:
            return
        obj = t.get("runner") or t.get("job")
        if obj is not None:
            obj.resume()
        t["row"].update({"status": "downloading", "statusText": "下载中", "canPause": True, "canResume": False})
        self._refresh_tasks_model()

    @Slot(str)
    def cancelTask(self, task_id: str) -> None:
        t = self._tasks.get(task_id)
        if not t:
            return
        obj = t.get("runner") or t.get("job")
        if obj is not None:
            obj.cancel()
        t["row"].update({"statusText": "取消中…"})
        self._refresh_tasks_model()

    @Slot(str)
    def retryTask(self, task_id: str) -> None:
        t = self._tasks.get(task_id)
        if not t:
            return
        prev_row = t["row"]
        if prev_row.get("status") in ("downloading", "running", "packaging", "queued"):
            self.cancelTask(task_id)
            self._set_notice("任务正在停止，请稍候再重试。")
            return
        # Retry replaces the old attempt: cancel a paused/running old task so it can
        # never resume concurrently with the new task on the same cache/state dirs.
        if prev_row.get("status") == "paused":
            for key in ("job", "runner"):
                obj = t.get(key)
                if obj is not None and hasattr(obj, "cancel"):
                    try:
                        obj.cancel()
                    except Exception:
                        pass
            prev_row.update({"status": "cancelled", "statusText": "已取消（重试替换）",
                             "canPause": False, "canResume": False, "canCancel": False})
            self._refresh_tasks_model()
        # Create a fresh task object using stored parameters; never mutate the user's current browse state.
        fmt, unit_mode, vgroups, direction, out_dir = t["format"], t.get("unitMode", "chapter"), t.get("volumeGroups"), t["direction"], t["outDir"]
        conflict = t.get("conflict") or self._conflict
        book_snap, selected_snap = t["book"], list(t["selected"])
        try:
            plan = build_output_plan(
                book_snap, selected=selected_snap, output_format=fmt,
                unit_mode=unit_mode, volume_groups=vgroups, direction=direction,
                output_dir=out_dir, conflict=conflict,
            )
        except ComicError as exc:
            self._set_error(exc.message)
            return
        new_id = self._enqueue_task(book_snap, selected_snap, plan, fmt=fmt, direction=direction,
                                    out_dir=out_dir, conflict=conflict, volume_groups=vgroups)
        if new_id and new_id in self._tasks:
            self._tasks[new_id]["row"]["statusText"] = "等待重试"
            self._refresh_tasks_model()

    @Slot(str)
    def openTaskProduct(self, task_id: str) -> None:
        t = self._tasks.get(task_id)
        path = t["row"].get("productPath") if t else task_id
        self._open_file(path)

    @Slot(str)
    def openProductPath(self, path: str) -> None:
        self._open_file(path)

    def _open_file(self, path: str) -> None:
        p = Path(path or "")
        if not p.is_file():
            self._set_error("文件已被移动或删除，请在文件管理器中定位或重新导出。")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))):
            self._set_error("已保存成品，但系统中没有可打开它的阅读器，可前往保存目录手动选择阅读器。")

    @Slot(str)
    def revealTaskProduct(self, task_id: str) -> None:
        t = self._tasks.get(task_id)
        folder = t["row"].get("outputDir") if t else self._output_dir
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    _ACTIVE_TASK_STATUSES = frozenset({
        "queued", "running", "downloading", "packaging", "exporting", "cancelling",
    })

    def active_task_count(self) -> int:
        """Count active or queued comic download/export tasks."""
        with self._lock:
            count = 0
            for t in self._tasks.values():
                row = t.get("row") or {}
                status = str(row.get("status") or "")
                thread = t.get("thread")
                if status in self._ACTIVE_TASK_STATUSES or (
                    thread is not None
                    and getattr(thread, "is_alive", lambda: False)()
                    and status not in ("paused", "completed", "failed", "partial_failed", "cancelled")
                ):
                    count += 1
            return count

    def shutdown(self) -> None:
        """Best-effort pause active comic jobs on app exit without discarding checkpoints."""
        with self._lock:
            items = list(self._tasks.values())
        for t in items:
            row = t.get("row") or {}
            if str(row.get("status") or "") in self._ACTIVE_TASK_STATUSES:
                obj = t.get("runner") or t.get("job")
                if obj is not None and hasattr(obj, "pause"):
                    try:
                        obj.pause()
                    except Exception:
                        pass

    def _refresh_tasks_model(self) -> None:
        rows = []
        with self._lock:
            for t in list(self._tasks.values()):
                r = dict(t.get("row") or {})
                rows.append(r)
        self._task_model.set_rows(list(reversed(rows)))

    def _refresh_history_model(self) -> None:
        recs = self._history.list_records()
        # Aggregate by task products to avoid duplicate rows
        seen_paths = set()
        rows = []
        for rec in recs:
            for p in rec.get("products") or []:
                fp = p.get("path") or ""
                if fp in seen_paths:
                    continue
                seen_paths.add(fp)
                exists = Path(fp).is_file()
                rows.append({
                    "taskId": fp, "title": rec.get("title") or "未命名",
                    "subtitle": f"{rec.get('chapterTitle') or ''} · {(rec.get('format') or '').upper()}",
                    "status": "completed" if exists else "missing",
                    "statusText": "已完成" if exists else "文件已移动/删除",
                    "currentChapter": rec.get("chapterTitle") or "",
                    "completedPages": 0, "totalPages": 0, "failedPages": 0, "speedText": "",
                    "canPause": False, "canResume": False, "canCancel": False,
                    "canOpen": exists, "canRetry": False, "productPath": fp,
                    "outputDir": str(Path(fp).parent), "formatLabel": (rec.get("format") or "").upper(),
                })
        # Also include local ExportRunner tasks persisted in per-task ledger.json
        tasks_root = self._comic_dir / "tasks"
        if tasks_root.is_dir():
            for lp in sorted(tasks_root.glob("*/ledger.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                try:
                    data = json.loads(lp.read_text(encoding="utf-8"))
                except Exception:
                    continue
                for u in (data.get("units") or {}).values():
                    fp = u.get("path", "")
                    if not fp or fp in seen_paths:
                        continue
                    seen_paths.add(fp)
                    exists = Path(fp).is_file()
                    rows.append({
                        "taskId": fp, "title": Path(fp).stem, "subtitle": f"本地成书 · {Path(fp).suffix.upper().lstrip('.')}",
                        "status": "completed" if exists else "missing",
                        "statusText": "已完成" if exists else "文件已移动/删除",
                        "currentChapter": "", "completedPages": 0, "totalPages": 0, "failedPages": 0,
                        "speedText": "", "canPause": False, "canResume": False, "canCancel": False,
                        "canOpen": exists, "canRetry": False, "productPath": fp,
                        "outputDir": str(Path(fp).parent), "formatLabel": Path(fp).suffix.upper().lstrip("."),
                    })
        self._history_model.set_rows(rows[:200])

    # ---------- host event bridge (automation bus) ----------
    def set_smart_event_sink(self, sink) -> None:
        """Optional callback receiving terminal task snapshots for automation."""
        self._smart_event_sink = sink if callable(sink) else None

    def _emit_smart_event(self, payload: dict) -> None:
        sink = self._smart_event_sink
        if sink is None:
            return
        try:
            sink(payload)
        except Exception:
            pass

    # ---------- helpers ----------
    @Slot()
    def clearNotice(self) -> None:
        self._set_error("")
        self._set_notice("")

    def _set_busy(self, v: bool) -> None:
        if self._busy != v:
            self._busy = v
            self.busyChanged.emit()

    def _set_error(self, msg: str) -> None:
        self._error_text = msg or ""
        self.errorTextChanged.emit()

    def _clear_error(self) -> None:
        self._set_error("")

    def _set_notice(self, msg: str) -> None:
        self._notice_text = msg or ""
        self.noticeTextChanged.emit()

    def _invoke_on_main(self, key: str) -> None:
        fn = self._callbacks.pop(str(key), None)
        if callable(fn):
            fn()

    def _post_to_ui(self, fn) -> None:
        # Pass only a string key across threads; closures stay in Python memory.
        key = uuid.uuid4().hex
        self._callbacks[key] = fn
        self._invoker.post.emit(key)
