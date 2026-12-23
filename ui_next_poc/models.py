"""Five QAbstractListModel implementations matching bridge_contract Section 3."""

from __future__ import annotations

import copy
from datetime import datetime
from typing import Any

from PySide6.QtCore import QAbstractListModel, QByteArray, QModelIndex, QObject, Property, Qt, Signal

from .theme_tokens import (
    HISTORY_SOURCE_LABELS,
    OPERATION_LABELS,
    QUEUE_STATUS_LABELS,
    SOURCE_LABELS,
    SOURCE_TO_ACCENT_ROLE,
)


def format_size_bytes(size: int) -> str:
    if size < 0:
        return "—"
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024.0 or unit == "TiB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return "—"


def format_duration_ms(duration_ms: int) -> str:
    if duration_ms < 0:
        return ""
    total_sec = max(0, int(duration_ms // 1000))
    hours, rem = divmod(total_sec, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_timestamp_ms(ts_ms: int) -> str:
    if ts_ms <= 0:
        return "—"
    try:
        return datetime.fromtimestamp(ts_ms / 1000.0).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return "—"


class _BaseListModel(QAbstractListModel):
    _ROLES: tuple[str, ...] = ()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._role_to_key: dict[int, str] = {
            int(Qt.ItemDataRole.UserRole) + idx: name for idx, name in enumerate(self._ROLES)
        }
        self._key_to_role: dict[str, int] = {name: role for role, name in self._role_to_key.items()}
        self._role_names_map: dict[int, QByteArray] = {
            role: QByteArray(name.encode("utf-8")) for role, name in self._role_to_key.items()
        }

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:  # type: ignore[override]
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled

    def roleNames(self) -> dict[int, QByteArray]:  # type: ignore[override]
        return dict(self._role_names_map)


class ParsedEntriesModel(_BaseListModel):
    """Contract 3.1: Mixed parsed cards with subItems, coverState, passwordState."""

    _ROLES = (
        "entryKey",
        "line",
        "source",
        "sourceLabel",
        "displayHost",
        "title",
        "subtitle",
        "status",
        "statusText",
        "statusLevel",
        "issueCode",
        "mode",
        "cardKind",
        "coverState",
        "coverKey",
        "accentRole",
        "durationMs",
        "isLive",
        "platform",
        "author",
        "published",
        "qualities",
        "audioStreams",
        "audioAvailable",
        "lockedQualities",
        "partCount",
        "collectionCount",
        "selectedCount",
        "selectionSummary",
        "subItems",
        "passwordState",
        "passwordLabel",
        "canEnqueue",
        "canReopen",
        "historyId",
        "updatedAtMs",
        "active",
    )

    countChanged = Signal()
    readyCountChanged = Signal()
    failedCountChanged = Signal()
    issueCountChanged = Signal()
    parsingCountChanged = Signal()
    queuedCountChanged = Signal()
    selectedEntryIndexChanged = Signal()
    selectedSubSummaryChanged = Signal()
    hasEntriesChanged = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[dict[str, Any]] = []
        self._selected_key: str = ""

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # type: ignore[override]
        if parent.isValid():
            return 0
        return len(self._items)

    def data(self, index: QModelIndex, role: int = int(Qt.ItemDataRole.DisplayRole)) -> Any:  # type: ignore[override]
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        key = self._role_to_key.get(role)
        if not key:
            return None
        return self._items[index.row()].get(key)

    @Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._items)

    @Property(int, notify=readyCountChanged)
    def readyCount(self) -> int:
        return sum(1 for e in self._items if e.get("status") == "ready")

    @Property(int, notify=failedCountChanged)
    def failedCount(self) -> int:
        return sum(1 for e in self._items if e.get("status") == "failed")

    @Property(int, notify=issueCountChanged)
    def issueCount(self) -> int:
        return sum(1 for e in self._items if e.get("status") == "issue")

    @Property(int, notify=parsingCountChanged)
    def parsingCount(self) -> int:
        return sum(1 for e in self._items if e.get("status") in {"pending", "parsing", "waiting"})

    @Property(int, notify=queuedCountChanged)
    def queuedCount(self) -> int:
        return sum(1 for e in self._items if e.get("status") == "queued")

    @Property(int, notify=selectedEntryIndexChanged)
    def selectedEntryIndex(self) -> int:
        for i, e in enumerate(self._items):
            if e.get("entryKey") == self._selected_key:
                return i
        return -1

    @Property("QVariantMap", notify=selectedSubSummaryChanged)
    def selectedSubSummary(self) -> dict[str, Any]:
        entry = self.get_entry(self._selected_key)
        if not entry or not entry.get("subItems"):
            return {
                "checkedCount": 0,
                "selectableCount": 0,
                "knownBytes": 0,
                "unknownCount": 0,
                "estimateText": "",
            }
        subs = entry["subItems"]
        checked_items = [s for s in subs if s.get("checked") and s.get("selectable", True)]
        selectable_items = [s for s in subs if s.get("selectable", True)]
        known = sum(int(s["sizeBytes"]) for s in checked_items if int(s.get("sizeBytes", -1)) >= 0)
        unknown = sum(1 for s in checked_items if int(s.get("sizeBytes", -1)) < 0)
        parts: list[str] = []
        if known > 0:
            parts.append(f"约 {format_size_bytes(known)}")
        if unknown > 0:
            parts.append(f"{unknown} 项大小未知")
        return {
            "checkedCount": len(checked_items),
            "selectableCount": len(selectable_items),
            "knownBytes": known,
            "unknownCount": unknown,
            "estimateText": " · ".join(parts),
        }

    @Property(bool, notify=hasEntriesChanged)
    def hasEntries(self) -> bool:
        return bool(self._items)

    def _normalize_entry(self, raw: dict[str, Any]) -> dict[str, Any]:
        e = copy.deepcopy(raw)
        src = str(e.get("source", "video"))
        e["sourceLabel"] = str(e.get("sourceLabel") or SOURCE_LABELS.get(src, src))
        e["accentRole"] = str(e.get("accentRole") or SOURCE_TO_ACCENT_ROLE.get(src, "src-video"))
        subs = list(e.get("subItems", []))
        e["subItems"] = subs
        self._recompute_sub_summary(e)
        e["active"] = (e.get("entryKey") == self._selected_key)
        return e

    @staticmethod
    def _recompute_sub_summary(entry: dict[str, Any]) -> None:
        subs = entry.get("subItems") or []
        if not subs:
            entry["selectedCount"] = 0
            entry["selectionSummary"] = ""
            return
        selectable = [s for s in subs if s.get("selectable", True)]
        checked_sel = [s for s in selectable if s.get("checked")]
        done_count = sum(1 for s in subs if s.get("state") == "done")
        entry["selectedCount"] = len(checked_sel)
        if any(s.get("mediaKind") in {"image", "live"} for s in subs):
            img_c = sum(1 for s in checked_sel if s.get("mediaKind") == "image")
            live_c = sum(1 for s in checked_sel if s.get("mediaKind") == "live")
            vid_c = sum(1 for s in checked_sel if s.get("mediaKind") == "video")
            chunks = [f"已选 {len(checked_sel)} 项"]
            if img_c:
                chunks.append(f"图片 {img_c}")
            if live_c:
                chunks.append(f"实况 {live_c}")
            if vid_c:
                chunks.append(f"视频 {vid_c}")
            entry["selectionSummary"] = " · ".join(chunks)
        elif entry.get("mode") == "parts":
            suffix = f"（{done_count} 集已入队）" if done_count else ""
            entry["selectionSummary"] = f"已选 {len(checked_sel)} / {len(selectable)} 可选集{suffix}"
        else:
            entry["selectionSummary"] = f"已选 {len(checked_sel)} / {len(subs)} 项"

    def _emit_summary_signals(self) -> None:
        self.countChanged.emit()
        self.readyCountChanged.emit()
        self.failedCountChanged.emit()
        self.issueCountChanged.emit()
        self.parsingCountChanged.emit()
        self.queuedCountChanged.emit()
        self.selectedEntryIndexChanged.emit()
        self.selectedSubSummaryChanged.emit()
        self.hasEntriesChanged.emit()

    def load_entries(self, items: list[dict[str, Any]], selected_key: str = "") -> None:
        self.beginResetModel()
        if selected_key:
            self._selected_key = selected_key
        else:
            active_found = next((str(i["entryKey"]) for i in items if i.get("active")), "")
            self._selected_key = active_found or (str(items[0]["entryKey"]) if items else "")
        self._items = [self._normalize_entry(item) for item in items]
        self.endResetModel()
        self._emit_summary_signals()

    def append_entries(self, items: list[dict[str, Any]]) -> None:
        if not items:
            return
        start = len(self._items)
        end = start + len(items) - 1
        self.beginInsertRows(QModelIndex(), start, end)
        for raw in items:
            self._items.append(self._normalize_entry(raw))
        self.endInsertRows()
        if not self._selected_key and self._items:
            self.set_active_key(str(self._items[0]["entryKey"]))
        self._emit_summary_signals()

    def clear(self) -> None:
        if not self._items:
            return
        self.beginResetModel()
        self._items = []
        self._selected_key = ""
        self.endResetModel()
        self._emit_summary_signals()

    def set_active_key(self, entry_key: str) -> None:
        if self._selected_key == entry_key:
            return
        old_key = self._selected_key
        self._selected_key = entry_key
        role_active = self._key_to_role["active"]
        for i, item in enumerate(self._items):
            ek = item.get("entryKey")
            should_be = ek == entry_key
            if item.get("active") != should_be or ek in {old_key, entry_key}:
                item["active"] = should_be
                idx = self.index(i, 0)
                self.dataChanged.emit(idx, idx, [role_active])
        self.selectedEntryIndexChanged.emit()
        self.selectedSubSummaryChanged.emit()

    def get_entry(self, entry_key: str) -> dict[str, Any] | None:
        for item in self._items:
            if item.get("entryKey") == entry_key:
                return copy.deepcopy(item)
        return None

    def all_entries(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._items)

    def update_entry(self, entry_key: str, patch: dict[str, Any], role_names: list[str] | None = None) -> bool:
        for i, item in enumerate(self._items):
            if item.get("entryKey") != entry_key:
                continue
            item.update(copy.deepcopy(patch))
            self._recompute_sub_summary(item)
            roles = [self._key_to_role[r] for r in (role_names or list(patch.keys())) if r in self._key_to_role]
            idx = self.index(i, 0)
            self.dataChanged.emit(idx, idx, roles)
            self._emit_summary_signals()
            return True
        return False


class PanBrowserModel(_BaseListModel):
    """Contract 3.2: Pan share tree/search/selection/verify model."""

    _ROLES = (
        "rowKey",
        "rowType",
        "entryId",
        "parentId",
        "name",
        "path",
        "isDir",
        "sizeBytes",
        "sizeKnown",
        "checked",
        "selectable",
        "locked",
        "lockState",
        "statusText",
        "depth",
        "verifyState",
        "verifyText",
        "transferState",
        "transferText",
    )

    providerChanged = Signal()
    providerLabelChanged = Signal()
    accountStateChanged = Signal()
    accountLabelChanged = Signal()
    needsLoginChanged = Signal()
    guideTextChanged = Signal()
    sessionActiveChanged = Signal()
    shareTitleChanged = Signal()
    viewModeChanged = Signal()
    breadcrumbsChanged = Signal()
    searchQueryChanged = Signal()
    keepAcrossFiltersChanged = Signal()
    scanStateChanged = Signal()
    scannedDirsChanged = Signal()
    unreadDirsChanged = Signal()
    scanTextChanged = Signal()
    checkedCountChanged = Signal()
    visibleCheckedCountChanged = Signal()
    selectedCountChanged = Signal()
    selectedBytesChanged = Signal()
    selectedUnknownCountChanged = Signal()
    freeBytesChanged = Signal()
    spaceSufficientChanged = Signal()
    operationChanged = Signal()
    addDoneChanged = Signal()
    addTotalChanged = Signal()
    addStoppedChanged = Signal()
    canAddChanged = Signal()
    verifyActiveChanged = Signal()
    verifyPercentChanged = Signal()
    verifyTextChanged = Signal()
    verifyStateChanged = Signal()
    rowCountChanged = Signal()
    rowsRevisionChanged = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._all_rows: list[dict[str, Any]] = []
        self._visible_rows: list[dict[str, Any]] = []
        self._provider: str = ""
        self._account_state: str = "unknown"
        self._account_label: str = "等待连接"
        self._needs_login: bool = False
        self._guide_text: str = ""
        self._session_active: bool = False
        self._share_title: str = ""
        self._breadcrumbs: list[dict[str, Any]] = []
        self._search_query: str = ""
        self._keep_across_filters: bool = True
        self._scan_state: str = "idle"
        self._scanned_dirs: int = 0
        self._unread_dirs: int = 0
        self._scan_text: str = ""
        self._destination: str = "C:/mock/Downloads"
        self._free_bytes: int = -1
        self._operation: str = "idle"
        self._add_done: int = 0
        self._add_total: int = 0
        self._add_stopped: bool = False
        self._verify_active: bool = False
        self._verify_percent: int = -1
        self._verify_text: str = ""
        self._verify_state: str = "none"
        self._rows_revision: int = 0

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # type: ignore[override]
        if parent.isValid():
            return 0
        return len(self._visible_rows)

    def data(self, index: QModelIndex, role: int = int(Qt.ItemDataRole.DisplayRole)) -> Any:  # type: ignore[override]
        if not index.isValid() or not (0 <= index.row() < len(self._visible_rows)):
            return None
        key = self._role_to_key.get(role)
        if not key:
            return None
        return self._visible_rows[index.row()].get(key)

    @Property(str, notify=providerChanged)
    def provider(self) -> str:
        return self._provider

    @Property(str, notify=providerLabelChanged)
    def providerLabel(self) -> str:
        return SOURCE_LABELS.get(self._provider, self._provider)

    @Property(str, notify=accountStateChanged)
    def accountState(self) -> str:
        return self._account_state

    @Property(str, notify=accountLabelChanged)
    def accountLabel(self) -> str:
        return self._account_label

    @Property(bool, notify=needsLoginChanged)
    def needsLogin(self) -> bool:
        return self._needs_login

    @Property(str, notify=guideTextChanged)
    def guideText(self) -> str:
        return self._guide_text

    @Property(bool, notify=sessionActiveChanged)
    def sessionActive(self) -> bool:
        return self._session_active

    @Property(str, notify=shareTitleChanged)
    def shareTitle(self) -> str:
        return self._share_title

    @Property(str, notify=viewModeChanged)
    def viewMode(self) -> str:
        return "search" if self._search_query.strip() else "browse"

    @Property("QVariantList", notify=breadcrumbsChanged)
    def breadcrumbs(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._breadcrumbs)

    @Property(str, notify=searchQueryChanged)
    def searchQuery(self) -> str:
        return self._search_query

    @searchQuery.setter
    def searchQuery(self, value: str) -> None:
        text = str(value or "")
        if self._search_query == text:
            return
        self._search_query = text
        self._rebuild_visible(reset=True)
        self.searchQueryChanged.emit()
        self.viewModeChanged.emit()
        self._emit_selection_metrics()

    @Property(bool, notify=keepAcrossFiltersChanged)
    def keepAcrossFilters(self) -> bool:
        return self._keep_across_filters

    @keepAcrossFilters.setter
    def keepAcrossFilters(self, value: bool) -> None:
        b = bool(value)
        if self._keep_across_filters == b:
            return
        self._keep_across_filters = b
        if not b:
            visible_keys = {r["rowKey"] for r in self._visible_rows}
            for row in self._all_rows:
                if row["rowKey"] not in visible_keys and row.get("checked"):
                    row["checked"] = False
        self.keepAcrossFiltersChanged.emit()
        self._emit_selection_metrics()

    @Property(str, notify=scanStateChanged)
    def scanState(self) -> str:
        return self._scan_state

    @Property(int, notify=scannedDirsChanged)
    def scannedDirs(self) -> int:
        return self._scanned_dirs

    @Property(int, notify=unreadDirsChanged)
    def unreadDirs(self) -> int:
        return self._unread_dirs

    @Property(str, notify=scanTextChanged)
    def scanText(self) -> str:
        return self._scan_text

    def _effective_checked_rows(self) -> list[dict[str, Any]]:
        if self._keep_across_filters:
            return [r for r in self._all_rows if r.get("checked") and not r.get("locked") and r.get("rowType") == "file"]
        return [r for r in self._visible_rows if r.get("checked") and not r.get("locked") and r.get("rowType") == "file"]

    @Property(int, notify=checkedCountChanged)
    def checkedCount(self) -> int:
        return sum(1 for r in self._all_rows if r.get("checked") and not r.get("locked"))

    @Property(int, notify=visibleCheckedCountChanged)
    def visibleCheckedCount(self) -> int:
        return sum(1 for r in self._visible_rows if r.get("checked") and not r.get("locked"))

    @Property(int, notify=selectedCountChanged)
    def selectedCount(self) -> int:
        return len(self._effective_checked_rows())

    @Property("qint64", notify=selectedBytesChanged)
    def selectedBytes(self) -> int:
        return sum(int(r["sizeBytes"]) for r in self._effective_checked_rows() if int(r.get("sizeBytes", -1)) >= 0)

    @Property(int, notify=selectedUnknownCountChanged)
    def selectedUnknownCount(self) -> int:
        return sum(1 for r in self._effective_checked_rows() if int(r.get("sizeBytes", -1)) < 0)

    @Property("qint64", notify=freeBytesChanged)
    def freeBytes(self) -> int:
        return self._free_bytes

    @Property(bool, notify=spaceSufficientChanged)
    def spaceSufficient(self) -> bool:
        if self._free_bytes < 0:
            return True
        return self.selectedBytes <= self._free_bytes

    @Property(str, notify=operationChanged)
    def operation(self) -> str:
        return self._operation

    @Property(int, notify=addDoneChanged)
    def addDone(self) -> int:
        return self._add_done

    @Property(int, notify=addTotalChanged)
    def addTotal(self) -> int:
        return self._add_total

    @Property(bool, notify=addStoppedChanged)
    def addStopped(self) -> bool:
        return self._add_stopped

    @Property(bool, notify=canAddChanged)
    def canAdd(self) -> bool:
        if not self._session_active or self.selectedCount <= 0 or self._operation != "idle":
            return False
        if not self._needs_login:
            return True
        return self._account_state == "logged_in"

    @Property(bool, notify=verifyActiveChanged)
    def verifyActive(self) -> bool:
        return self._verify_active

    @Property(int, notify=verifyPercentChanged)
    def verifyPercent(self) -> int:
        return self._verify_percent

    @Property(str, notify=verifyTextChanged)
    def verifyText(self) -> str:
        return self._verify_text

    @Property(str, notify=verifyStateChanged)
    def verifyState(self) -> str:
        return self._verify_state

    @Property(int, notify=rowCountChanged)
    def rowCountProp(self) -> int:  # alias if queried as prop; `rowCount` Q_PROPERTY below
        return len(self._visible_rows)

    @Property(int, notify=rowCountChanged)
    def rowCountModel(self) -> int:
        return len(self._visible_rows)

    @Property(int, notify=rowCountChanged)
    def count(self) -> int:
        return len(self._visible_rows)

    @Property(int, notify=rowsRevisionChanged)
    def rowsRevision(self) -> int:
        return self._rows_revision

    def _current_dir_id(self) -> str:
        if self._breadcrumbs:
            return str(self._breadcrumbs[-1].get("id", ""))
        return ""

    def _normalize_row(self, raw: dict[str, Any]) -> dict[str, Any]:
        r = copy.deepcopy(raw)
        sb = int(r.get("sizeBytes", -1))
        r["sizeBytes"] = sb
        r["sizeKnown"] = (not r.get("isDir", False)) and sb >= 0
        if r.get("locked") or r.get("isDir") or r.get("rowType") == "breadcrumb":
            r["selectable"] = False
            if r.get("locked"):
                r["checked"] = False
        else:
            r["selectable"] = bool(r.get("selectable", True))
        return r

    def _rebuild_visible(self, reset: bool = True) -> None:
        if reset:
            self.beginResetModel()
        q = self._search_query.strip().casefold()
        current_dir = self._current_dir_id()
        crumbs = [r for r in self._all_rows if r.get("rowType") == "breadcrumb" and int(r.get("depth", -1)) < len(self._breadcrumbs)]
        entries = [r for r in self._all_rows if r.get("rowType") != "breadcrumb"]
        if q:
            filtered = [
                r for r in entries
                if q in str(r.get("name", "")).casefold() or q in str(r.get("path", "")).casefold()
            ]
            self._visible_rows = crumbs + filtered
            non_dirs = [r for r in entries if not r.get("isDir")]
            self._scan_state = "done"
            self._scan_text = f"匹配 {len(filtered)} / {len(non_dirs)} 项"
        else:
            filtered = [
                r for r in entries
                if (not current_dir) or (r.get("parentId", "") == current_dir)
            ]
            self._visible_rows = crumbs + filtered
            self._scan_state = "idle"
            self._scan_text = ""
        if not self._keep_across_filters and q:
            vis_keys = {r["rowKey"] for r in self._visible_rows}
            for r in self._all_rows:
                if r["rowKey"] not in vis_keys and r.get("checked"):
                    r["checked"] = False
        if reset:
            self._rows_revision += 1
            self.endResetModel()
            self.rowCountChanged.emit()
            self.rowsRevisionChanged.emit()
            self.scanStateChanged.emit()
            self.scanTextChanged.emit()

    def _emit_selection_metrics(self) -> None:
        self.checkedCountChanged.emit()
        self.visibleCheckedCountChanged.emit()
        self.selectedCountChanged.emit()
        self.selectedBytesChanged.emit()
        self.selectedUnknownCountChanged.emit()
        self.spaceSufficientChanged.emit()
        self.canAddChanged.emit()

    def load_pan(self, pan: dict[str, Any] | None) -> None:
        self.beginResetModel()
        if not pan:
            self._all_rows = []
            self._visible_rows = []
            self._provider = ""
            self._account_state = "unknown"
            self._account_label = "等待连接"
            self._needs_login = False
            self._guide_text = ""
            self._session_active = False
            self._share_title = ""
            self._breadcrumbs = []
            self._search_query = ""
            self._scan_state = "idle"
            self._scanned_dirs = 0
            self._unread_dirs = 0
            self._scan_text = ""
            self._free_bytes = -1
            self._operation = "idle"
            self._add_done = 0
            self._add_total = 0
            self._add_stopped = False
            self._verify_active = False
            self._verify_percent = -1
            self._verify_text = ""
            self._verify_state = "none"
        else:
            self._provider = str(pan.get("provider", ""))
            self._account_state = str(pan.get("accountState", "unknown"))
            # Rule 123 never exposes nickname
            if self._provider == "pan123" and self._account_state == "logged_in":
                self._account_label = "已登录"
            else:
                self._account_label = str(pan.get("accountLabel", ""))
            self._needs_login = bool(pan.get("needsLogin", False))
            self._guide_text = str(pan.get("guideText", ""))
            self._session_active = True
            self._share_title = str(pan.get("shareTitle", ""))
            self._breadcrumbs = copy.deepcopy(pan.get("breadcrumbs", []))
            search = pan.get("search") or {}
            self._search_query = str(search.get("query", ""))
            self._scan_state = str(search.get("scanState", "idle"))
            self._scanned_dirs = int(search.get("scannedDirs", 0))
            self._unread_dirs = int(search.get("unreadDirs", 0))
            self._scan_text = str(search.get("scanText", ""))
            self._destination = str(pan.get("destination", "C:/mock/Downloads"))
            self._free_bytes = int(pan.get("freeBytes", -1))
            verify = pan.get("verify") or {}
            self._verify_active = bool(verify.get("active", False))
            self._verify_percent = int(verify.get("percent", -1))
            self._verify_state = str(verify.get("state", "none"))
            self._verify_text = str(verify.get("text", ""))
            self._all_rows = [self._normalize_row(r) for r in pan.get("rows", [])]
            self._rebuild_visible(reset=False)
        self._rows_revision += 1
        self.endResetModel()
        for sig in (
            self.providerChanged,
            self.providerLabelChanged,
            self.accountStateChanged,
            self.accountLabelChanged,
            self.needsLoginChanged,
            self.guideTextChanged,
            self.sessionActiveChanged,
            self.shareTitleChanged,
            self.viewModeChanged,
            self.breadcrumbsChanged,
            self.searchQueryChanged,
            self.scanStateChanged,
            self.scannedDirsChanged,
            self.unreadDirsChanged,
            self.scanTextChanged,
            self.freeBytesChanged,
            self.operationChanged,
            self.addDoneChanged,
            self.addTotalChanged,
            self.addStoppedChanged,
            self.verifyActiveChanged,
            self.verifyPercentChanged,
            self.verifyTextChanged,
            self.verifyStateChanged,
            self.rowCountChanged,
            self.rowsRevisionChanged,
        ):
            sig.emit()
        self._emit_selection_metrics()

    def set_row_checked(self, row_key: str, checked: bool) -> bool:
        for row in self._all_rows:
            if row["rowKey"] != row_key:
                continue
            if not row.get("selectable") or row.get("locked"):
                return False
            if row.get("checked") == bool(checked):
                return True
            row["checked"] = bool(checked)
            for v_idx, v_row in enumerate(self._visible_rows):
                if v_row["rowKey"] == row_key:
                    idx = self.index(v_idx, 0)
                    self.dataChanged.emit(idx, idx, [self._key_to_role["checked"]])
                    break
            self._emit_selection_metrics()
            return True
        return False

    def select_all_visible(self, checked: bool) -> None:
        changed = False
        role_chk = self._key_to_role["checked"]
        for v_idx, row in enumerate(self._visible_rows):
            if row.get("selectable") and not row.get("locked") and row.get("checked") != bool(checked):
                row["checked"] = bool(checked)
                idx = self.index(v_idx, 0)
                self.dataChanged.emit(idx, idx, [role_chk])
                changed = True
        if changed:
            self._emit_selection_metrics()

    def activate_row(self, row_key: str) -> str:
        target = next((r for r in self._visible_rows if r["rowKey"] == row_key), None)
        if not target:
            return ""
        rtype = target.get("rowType")
        if rtype == "breadcrumb":
            self.jump_breadcrumb(int(target.get("depth", 0)))
            return "breadcrumb"
        if rtype == "folder":
            folder_id = str(target.get("entryId", ""))
            new_depth = len(self._breadcrumbs)
            self._breadcrumbs.append({"index": new_depth, "id": folder_id, "name": str(target.get("name", ""))})
            if not any(r.get("rowKey") == f"crumb:{new_depth}" for r in self._all_rows):
                self._all_rows.insert(
                    new_depth,
                    self._normalize_row(
                        {
                            "rowKey": f"crumb:{new_depth}",
                            "rowType": "breadcrumb",
                            "entryId": folder_id,
                            "parentId": target.get("parentId", ""),
                            "name": target.get("name", ""),
                            "path": "",
                            "isDir": True,
                            "sizeBytes": -1,
                            "checked": False,
                            "selectable": False,
                            "locked": False,
                            "lockState": "none",
                            "statusText": "",
                            "depth": new_depth,
                            "verifyState": "none",
                            "verifyText": "",
                            "transferState": "none",
                            "transferText": "",
                        }
                    ),
                )
            self._search_query = ""
            self._rebuild_visible(reset=True)
            self.breadcrumbsChanged.emit()
            self.searchQueryChanged.emit()
            self.viewModeChanged.emit()
            self._emit_selection_metrics()
            return "folder"
        if rtype == "file":
            if target.get("selectable") and not target.get("locked"):
                self.set_row_checked(row_key, not bool(target.get("checked")))
                return "file"
        return ""

    def jump_breadcrumb(self, index: int) -> bool:
        if index < 0 or index >= len(self._breadcrumbs):
            return False
        self._breadcrumbs = self._breadcrumbs[: index + 1]
        self._rebuild_visible(reset=True)
        self.breadcrumbsChanged.emit()
        self._emit_selection_metrics()
        return True

    def go_back(self) -> bool:
        if len(self._breadcrumbs) <= 1:
            return False
        return self.jump_breadcrumb(len(self._breadcrumbs) - 2)

    def submit_selected_rows(self) -> list[dict[str, Any]]:
        selected = self._effective_checked_rows()
        submitted: list[dict[str, Any]] = []
        for row in selected:
            row["checked"] = False
            row["locked"] = True
            row["selectable"] = False
            row["lockState"] = "submitted"
            row["statusText"] = "已提交"
            submitted.append(copy.deepcopy(row))
        self._rebuild_visible(reset=True)
        self._emit_selection_metrics()
        return submitted

    def set_account_logged_in(self) -> None:
        self._account_state = "logged_in"
        self._account_label = "已登录"
        self.accountStateChanged.emit()
        self.accountLabelChanged.emit()
        self.canAddChanged.emit()


class DownloadQueueModel(_BaseListModel):
    """Contract 3.3: Multi-engine queue with honest waveforms, chunkMap & stage LEDs."""

    _ROLES = (
        "taskKey",
        "taskId",
        "engine",
        "provider",
        "providerLabel",
        "lane",
        "name",
        "status",
        "statusLabel",
        "phase",
        "statusText",
        "progress",
        "progressText",
        "downloadedBytes",
        "totalBytes",
        "totalEstimated",
        "speedBytesPerSec",
        "etaSeconds",
        "transferText",
        "quality",
        "operation",
        "operationLabel",
        "saveDir",
        "filePath",
        "locationText",
        "resumable",
        "priority",
        "verified",
        "skipped",
        "errorText",
        "errorCategory",
        "errorHint",
        "diagnosticText",
        "recoveryText",
        "stageHold",
        "activityAtMs",
        "retryAtMs",
        "chunkMap",
        "waveform",
        "stages",
        "mediaHeight",
        "mediaCodec",
        "mediaFps",
        "dynamicRange",
        "canPause",
        "canResume",
        "canCancel",
        "canRetry",
        "canPrioritize",
        "canRemoveCompleted",
        "canRetryInDirectory",
        "canOpenLocation",
        "focused",
        "updatedAtMs",
        "queueGroup",
        "recoveryAction",
        "canAutoRetry",
        "autoAttempt",
        "canLimit",
        "limitKiB",
        "transportText",
        "throttledHint",
    )

    totalCountChanged = Signal()
    visibleCountChanged = Signal()
    activeCountChanged = Signal()
    queuedCountChanged = Signal()
    pausedCountChanged = Signal()
    failedCountChanged = Signal()
    completedCountChanged = Signal()
    totalSpeedBytesPerSecChanged = Signal()
    retryableFailedCountChanged = Signal()
    queryChanged = Signal()
    sourceFilterChanged = Signal()
    statusFilterChanged = Signal()
    hasActiveChanged = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._all_tasks: list[dict[str, Any]] = []
        self._visible_tasks: list[dict[str, Any]] = []
        self._query: str = ""
        self._source_filter: str = "all"
        self._status_filter: str = "all"
        self._selected_key: str = ""

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # type: ignore[override]
        if parent.isValid():
            return 0
        return len(self._visible_tasks)

    def data(self, index: QModelIndex, role: int = int(Qt.ItemDataRole.DisplayRole)) -> Any:  # type: ignore[override]
        if not index.isValid() or not (0 <= index.row() < len(self._visible_tasks)):
            return None
        key = self._role_to_key.get(role)
        if not key:
            return None
        return self._visible_tasks[index.row()].get(key)

    @Property(int, notify=totalCountChanged)
    def totalCount(self) -> int:
        return len(self._all_tasks)

    @Property(int, notify=visibleCountChanged)
    def visibleCount(self) -> int:
        return len(self._visible_tasks)

    @Property(int, notify=activeCountChanged)
    def activeCount(self) -> int:
        return sum(1 for t in self._all_tasks if t.get("status") in {"running", "cancelling"})

    @Property(int, notify=queuedCountChanged)
    def queuedCount(self) -> int:
        return sum(1 for t in self._all_tasks if t.get("status") == "queued")

    @Property(int, notify=pausedCountChanged)
    def pausedCount(self) -> int:
        return sum(1 for t in self._all_tasks if t.get("status") == "paused")

    @Property(int, notify=failedCountChanged)
    def failedCount(self) -> int:
        return sum(1 for t in self._all_tasks if t.get("status") == "failed")

    @Property(int, notify=completedCountChanged)
    def completedCount(self) -> int:
        return sum(1 for t in self._all_tasks if t.get("status") == "completed")

    @Property(float, notify=totalSpeedBytesPerSecChanged)
    def totalSpeedBytesPerSec(self) -> float:
        return sum(
            float(t.get("speedBytesPerSec", 0.0))
            for t in self._all_tasks
            if t.get("status") == "running"
        )

    @Property(int, notify=retryableFailedCountChanged)
    def retryableFailedCount(self) -> int:
        return sum(1 for t in self._visible_tasks if t.get("status") == "failed")

    @Property(str, notify=queryChanged)
    def query(self) -> str:
        return self._query

    @query.setter
    def query(self, value: str) -> None:
        val = str(value or "")
        if self._query == val:
            return
        self._query = val
        self._apply_filters()
        self.queryChanged.emit()

    @Property(str, notify=sourceFilterChanged)
    def sourceFilter(self) -> str:
        return self._source_filter

    @sourceFilter.setter
    def sourceFilter(self, value: str) -> None:
        val = str(value or "all")
        if self._source_filter == val:
            return
        self._source_filter = val
        self._apply_filters()
        self.sourceFilterChanged.emit()

    @Property(str, notify=statusFilterChanged)
    def statusFilter(self) -> str:
        return self._status_filter

    @statusFilter.setter
    def statusFilter(self, value: str) -> None:
        val = str(value or "all")
        if self._status_filter == val:
            return
        self._status_filter = val
        self._apply_filters()
        self.statusFilterChanged.emit()

    @Property(bool, notify=hasActiveChanged)
    def hasActive(self) -> bool:
        return any(t.get("status") in {"running", "cancelling", "queued"} for t in self._all_tasks)

    def _normalize_task(self, raw: dict[str, Any]) -> dict[str, Any]:
        t = copy.deepcopy(raw)
        prov = str(t.get("provider", "video"))
        op = str(t.get("operation", "download"))
        st = str(t.get("status", "queued"))
        t["queueGroup"] = {"cancelling": "running", "cancelled": "ended", "skipped": "ended"}.get(st, st)
        t.setdefault("recoveryAction", "")
        t.setdefault("canAutoRetry", False)
        t.setdefault("autoAttempt", 0)
        t.setdefault("canLimit", False)
        t.setdefault("limitKiB", 0)
        t.setdefault("transportText", "")
        t.setdefault("throttledHint", "")
        t["providerLabel"] = str(t.get("providerLabel") or SOURCE_LABELS.get(prov, prov))
        t["statusLabel"] = str(t.get("statusLabel") or QUEUE_STATUS_LABELS.get(st, st))
        t["operationLabel"] = str(t.get("operationLabel") or OPERATION_LABELS.get(op, op))
        if not t.get("lane"):
            if op == "download_web_media":
                t["lane"] = "web"
            elif prov == "video":
                t["lane"] = "local"
            else:
                t["lane"] = "engine"
        t["locationText"] = str(t.get("locationText") or t.get("filePath") or t.get("saveDir") or "")
        # Strict completed invariant (Contract 3.3)
        if st == "completed":
            t["speedBytesPerSec"] = 0.0
            t["etaSeconds"] = -1
            t["transferText"] = ""
            t["chunkMap"] = []
            t["waveform"] = []
        elif st != "running":
            t["speedBytesPerSec"] = 0.0
            if st in {"failed", "cancelled", "skipped"}:
                t["transferText"] = ""
                t["waveform"] = []
        t["focused"] = (t.get("taskKey") == self._selected_key)
        return t

    def _matches(self, t: dict[str, Any]) -> bool:
        if self._source_filter != "all" and t.get("provider") != self._source_filter:
            return False
        if self._status_filter != "all" and t.get("status") != self._status_filter:
            return False
        q = self._query.strip().casefold()
        if q and q not in str(t.get("name", "")).casefold() and q not in str(t.get("providerLabel", "")).casefold():
            return False
        return True

    def _apply_filters(self) -> None:
        self.beginResetModel()
        self._visible_tasks = [t for t in self._all_tasks if self._matches(t)]
        self.endResetModel()
        self._emit_all_counts()

    def _emit_all_counts(self) -> None:
        self.totalCountChanged.emit()
        self.visibleCountChanged.emit()
        self.activeCountChanged.emit()
        self.queuedCountChanged.emit()
        self.pausedCountChanged.emit()
        self.failedCountChanged.emit()
        self.completedCountChanged.emit()
        self.totalSpeedBytesPerSecChanged.emit()
        self.retryableFailedCountChanged.emit()
        self.hasActiveChanged.emit()

    def load_tasks(self, tasks: list[dict[str, Any]], selected_key: str = "") -> None:
        self.beginResetModel()
        if selected_key:
            self._selected_key = selected_key
        else:
            focused = next((str(t["taskKey"]) for t in tasks if t.get("focused")), "")
            self._selected_key = focused or (str(tasks[0]["taskKey"]) if tasks else "")
        self._all_tasks = [self._normalize_task(t) for t in tasks]
        self._visible_tasks = [t for t in self._all_tasks if self._matches(t)]
        self.endResetModel()
        self._emit_all_counts()

    def prepend_task(self, task: dict[str, Any]) -> None:
        norm = self._normalize_task(task)
        self._all_tasks.insert(0, norm)
        if self._matches(norm):
            self.beginInsertRows(QModelIndex(), 0, 0)
            self._visible_tasks.insert(0, norm)
            self.endInsertRows()
        self._emit_all_counts()

    def update_task(self, task_key: str, patch: dict[str, Any]) -> bool:
        for i, t in enumerate(self._all_tasks):
            if t.get("taskKey") != task_key:
                continue
            merged = dict(t)
            merged.update(copy.deepcopy(patch))
            norm = self._normalize_task(merged)
            self._all_tasks[i] = norm
            for vi, vt in enumerate(self._visible_tasks):
                if vt.get("taskKey") == task_key:
                    if self._matches(norm):
                        self._visible_tasks[vi] = norm
                        idx = self.index(vi, 0)
                        self.dataChanged.emit(idx, idx, [])
                    else:
                        self._apply_filters()
                        return True
                    break
            else:
                if self._matches(norm):
                    self._apply_filters()
                    return True
            self._emit_all_counts()
            return True
        return False

    def remove_task(self, task_key: str) -> bool:
        idx_all = next((i for i, t in enumerate(self._all_tasks) if t.get("taskKey") == task_key), -1)
        if idx_all < 0:
            return False
        self._all_tasks.pop(idx_all)
        idx_vis = next((i for i, t in enumerate(self._visible_tasks) if t.get("taskKey") == task_key), -1)
        if idx_vis >= 0:
            self.beginRemoveRows(QModelIndex(), idx_vis, idx_vis)
            self._visible_tasks.pop(idx_vis)
            self.endRemoveRows()
        self._emit_all_counts()
        return True

    def set_selected_key(self, task_key: str) -> None:
        if self._selected_key == task_key:
            return
        old = self._selected_key
        self._selected_key = task_key
        role_focused = self._key_to_role["focused"]
        for t in self._all_tasks:
            t["focused"] = t.get("taskKey") == task_key
        for vi, vt in enumerate(self._visible_tasks):
            if vt.get("taskKey") in {old, task_key}:
                vt["focused"] = vt.get("taskKey") == task_key
                idx = self.index(vi, 0)
                self.dataChanged.emit(idx, idx, [role_focused])

    def get_task(self, task_key: str) -> dict[str, Any] | None:
        for t in self._all_tasks:
            if t.get("taskKey") == task_key:
                return copy.deepcopy(t)
        return None

    def all_tasks(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._all_tasks)

    def visible_tasks(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._visible_tasks)


class HistoryArchiveModel(_BaseListModel):
    """Contract 3.4: Deduplicated activity-ordered history with present/missing file states."""

    _ROLES = (
        "historyId",
        "source",
        "sourceLabel",
        "title",
        "displayTitle",
        "reopenDisplay",
        "canReopen",
        "lastParsedAtMs",
        "lastParsedText",
        "fileCount",
        "presentCount",
        "missingCount",
        "unavailableCount",
        "status",
        "statusText",
        "files",
        "hasFiles",
        "hasMissing",
        "coverKey",
        "coverState",
        "active",
        "activityAtMs",
    )

    queryChanged = Signal()
    sourceFilterChanged = Signal()
    fileFilterChanged = Signal()
    visibleCountChanged = Signal()
    totalCountChanged = Signal()
    availableChanged = Signal()
    errorTextChanged = Signal()
    lastRefreshedAtMsChanged = Signal()
    hasMissingVisibleChanged = Signal()

    _FILE_STATUS_TEXT = {
        "present": "存在",
        "missing": "文件已移动或删除",
        "unavailable": "无法访问",
    }

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._all_entries: list[dict[str, Any]] = []
        self._visible_entries: list[dict[str, Any]] = []
        self._query: str = ""
        self._source_filter: str = "all"
        self._file_filter: str = "all"
        self._selected_id: str = ""
        self._available: bool = True
        self._error_text: str = ""
        self._last_refreshed_at_ms: int = 0

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # type: ignore[override]
        if parent.isValid():
            return 0
        return len(self._visible_entries)

    def data(self, index: QModelIndex, role: int = int(Qt.ItemDataRole.DisplayRole)) -> Any:  # type: ignore[override]
        if not index.isValid() or not (0 <= index.row() < len(self._visible_entries)):
            return None
        key = self._role_to_key.get(role)
        if not key:
            return None
        return self._visible_entries[index.row()].get(key)

    @Property(str, notify=queryChanged)
    def query(self) -> str:
        return self._query

    @query.setter
    def query(self, value: str) -> None:
        val = str(value or "")
        if self._query == val:
            return
        self._query = val
        self._apply_filters()
        self.queryChanged.emit()

    @Property(str, notify=sourceFilterChanged)
    def sourceFilter(self) -> str:
        return self._source_filter

    @sourceFilter.setter
    def sourceFilter(self, value: str) -> None:
        val = str(value or "all")
        if self._source_filter == val:
            return
        self._source_filter = val
        self._apply_filters()
        self.sourceFilterChanged.emit()

    @Property(str, notify=fileFilterChanged)
    def fileFilter(self) -> str:
        return self._file_filter

    @fileFilter.setter
    def fileFilter(self, value: str) -> None:
        val = str(value or "all")
        if self._file_filter == val:
            return
        self._file_filter = val
        self._apply_filters()
        self.fileFilterChanged.emit()

    @Property(int, notify=visibleCountChanged)
    def visibleCount(self) -> int:
        return len(self._visible_entries)

    @Property(int, notify=totalCountChanged)
    def totalCount(self) -> int:
        return len(self._all_entries)

    @Property(bool, notify=availableChanged)
    def available(self) -> bool:
        return self._available

    @Property(str, notify=errorTextChanged)
    def errorText(self) -> str:
        return self._error_text

    @Property("qint64", notify=lastRefreshedAtMsChanged)
    def lastRefreshedAtMs(self) -> int:
        return self._last_refreshed_at_ms

    @Property(bool, notify=hasMissingVisibleChanged)
    def hasMissingVisible(self) -> bool:
        return any(e.get("hasMissing") for e in self._visible_entries)

    def _normalize_item(self, raw: dict[str, Any]) -> dict[str, Any]:
        h = copy.deepcopy(raw)
        src = str(h.get("source", "video"))
        h["sourceLabel"] = HISTORY_SOURCE_LABELS.get(src, SOURCE_LABELS.get(src, src))
        title = str(h.get("title", ""))
        reopen = str(h.get("reopenDisplay", ""))
        h["displayTitle"] = title or reopen or "（无标题）"
        last_ms = int(h.get("lastParsedAtMs", 0))
        h["lastParsedText"] = format_timestamp_ms(last_ms)

        norm_files: list[dict[str, Any]] = []
        present_c = missing_c = unavail_c = 0
        for f in h.get("files", []):
            fd = copy.deepcopy(f)
            fst = str(fd.get("status", "present"))
            if fst == "present":
                present_c += 1
            elif fst == "missing":
                missing_c += 1
            else:
                unavail_c += 1
            fd["statusText"] = self._FILE_STATUS_TEXT.get(fst, fst)
            fd["completedText"] = format_timestamp_ms(int(fd.get("completedAtMs", 0)))
            fd["canOpen"] = fst == "present"
            fd["canCopyPath"] = fst == "present"
            fd["canRelocate"] = fst == "missing"
            norm_files.append(fd)

        h["files"] = norm_files
        fc = len(norm_files)
        h["fileCount"] = fc
        h["presentCount"] = present_c
        h["missingCount"] = missing_c
        h["unavailableCount"] = unavail_c
        h["hasFiles"] = fc > 0
        h["hasMissing"] = (missing_c + unavail_c) > 0

        if fc == 0:
            h["status"] = "parsed"
            h["statusText"] = "已解析"
        elif missing_c == 0 and unavail_c == 0:
            h["status"] = "downloaded"
            h["statusText"] = f"已下载 {present_c} 个文件"
        elif missing_c > 0 and present_c > 0:
            h["status"] = "partial_missing"
            h["statusText"] = f"{missing_c} 个文件缺失"
        elif missing_c > 0:
            h["status"] = "missing"
            h["statusText"] = f"{missing_c} 个文件缺失"
        else:
            h["status"] = "unavailable"
            h["statusText"] = "无法访问"

        h["coverKey"] = str(h.get("coverKey", ""))
        h["coverState"] = str(h.get("coverState") or ("ready" if h["coverKey"] else "empty"))
        h["active"] = h.get("historyId") == self._selected_id
        return h

    def _matches(self, h: dict[str, Any]) -> bool:
        if self._source_filter != "all" and h.get("source") != self._source_filter:
            return False
        if self._file_filter == "present" and int(h.get("presentCount", 0)) <= 0:
            return False
        if self._file_filter == "missing" and not h.get("hasMissing"):
            return False
        q = self._query.strip().casefold()
        if q:
            hay = " ".join(
                [
                    str(h.get("displayTitle", "")),
                    str(h.get("reopenDisplay", "")),
                    " ".join(str(f.get("path", "")) for f in h.get("files", [])),
                ]
            ).casefold()
            if q not in hay:
                return False
        return True

    def _apply_filters(self) -> None:
        self.beginResetModel()
        self._visible_entries = [h for h in self._all_entries if self._matches(h)]
        self.endResetModel()
        self.visibleCountChanged.emit()
        self.totalCountChanged.emit()
        self.hasMissingVisibleChanged.emit()

    def load_history(self, items: list[dict[str, Any]], selected_id: str = "", now_ms: int = 0) -> None:
        deduped: dict[tuple[str, str], dict[str, Any]] = {}
        for raw in items:
            key = (str(raw.get("source", "")), str(raw.get("reopenDisplay", "") or raw.get("historyId", "")))
            prev = deduped.get(key)
            if prev is None or int(raw.get("activityAtMs", 0)) >= int(prev.get("activityAtMs", 0)):
                deduped[key] = raw
        sorted_items = sorted(deduped.values(), key=lambda x: int(x.get("activityAtMs", 0)), reverse=True)
        if selected_id:
            self._selected_id = selected_id
        elif sorted_items and not self._selected_id:
            self._selected_id = str(sorted_items[0].get("historyId", ""))
        self._all_entries = [self._normalize_item(item) for item in sorted_items]
        self._last_refreshed_at_ms = now_ms or int(datetime.now().timestamp() * 1000)
        self._apply_filters()
        self.lastRefreshedAtMsChanged.emit()

    def set_selected_id(self, history_id: str) -> None:
        if self._selected_id == history_id:
            return
        old = self._selected_id
        self._selected_id = history_id
        role_active = self._key_to_role["active"]
        for item in self._all_entries:
            item["active"] = item.get("historyId") == history_id
        for vi, item in enumerate(self._visible_entries):
            if item.get("historyId") in {old, history_id}:
                item["active"] = item.get("historyId") == history_id
                idx = self.index(vi, 0)
                self.dataChanged.emit(idx, idx, [role_active])

    def get_entry(self, history_id: str) -> dict[str, Any] | None:
        for h in self._all_entries:
            if h.get("historyId") == history_id:
                return copy.deepcopy(h)
        return None

    def relocate_file(self, history_id: str, file_task_id: str, new_path: str | None = None) -> bool:
        for i, h in enumerate(self._all_entries):
            if h.get("historyId") != history_id:
                continue
            for f in h.get("files", []):
                if f.get("taskId") != file_task_id or f.get("status") != "missing":
                    continue
                f["status"] = "present"
                if new_path:
                    f["path"] = new_path
                else:
                    f["path"] = f"C:/mock/Downloads/{f.get('name', 'relocated.bin')}"
                if int(f.get("sizeBytes", -1)) < 0:
                    f["sizeBytes"] = 1048576
                self._all_entries[i] = self._normalize_item(h)
                self._apply_filters()
                return True
        return False


class PostProcessStagesModel(_BaseListModel):
    """Contract 3.5: 6-step postprocess stage beads synced to focused task."""

    _ROLES = ("stageKey", "label", "state", "order", "detail")
    _DEFAULT_ORDER = ("download", "merge", "extract", "mux", "verify", "publish")
    _DEFAULT_LABELS = {
        "download": "下载",
        "merge": "合并音视频",
        "extract": "提取音频",
        "mux": "封装字幕轨",
        "verify": "校验成品",
        "publish": "落盘",
    }

    taskKeyChanged = Signal()
    countChanged = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._task_key: str = ""
        self._stages: list[dict[str, Any]] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # type: ignore[override]
        if parent.isValid():
            return 0
        return len(self._stages)

    def data(self, index: QModelIndex, role: int = int(Qt.ItemDataRole.DisplayRole)) -> Any:  # type: ignore[override]
        if not index.isValid() or not (0 <= index.row() < len(self._stages)):
            return None
        key = self._role_to_key.get(role)
        if not key:
            return None
        return self._stages[index.row()].get(key)

    @Property(str, notify=taskKeyChanged)
    def taskKey(self) -> str:
        return self._task_key

    @Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._stages)

    def bind_task(self, task: dict[str, Any] | None) -> None:
        self.beginResetModel()
        if not task:
            self._task_key = ""
            self._stages = []
        else:
            self._task_key = str(task.get("taskKey", ""))
            raw_stages = task.get("stages") or []
            by_key = {str(s.get("stageKey", "")): s for s in raw_stages}
            ordered: list[dict[str, Any]] = []
            for idx, sk in enumerate(self._DEFAULT_ORDER):
                src = by_key.get(sk)
                ordered.append(
                    {
                        "stageKey": sk,
                        "label": str(src.get("label") if src else self._DEFAULT_LABELS[sk]),
                        "state": str(src.get("state", "pending") if src else "skipped"),
                        "order": idx,
                        "detail": str(src.get("detail", "") if src else ""),
                    }
                )
            self._stages = ordered
        self.endResetModel()
        self.taskKeyChanged.emit()
        self.countChanged.emit()
