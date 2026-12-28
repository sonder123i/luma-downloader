"""Five QAbstractListModel implementations matching bridge_contract Section 3."""

from __future__ import annotations

import copy
import math
import re
import time
from datetime import datetime
from typing import Any

from PySide6.QtCore import QAbstractListModel, QByteArray, QModelIndex, QObject, Property, Qt, QTimer, Signal, Slot

from .receipt_ledger import ReceiptLedger
from .tokens import (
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


_SCALAR_TYPES = (str, bool, int, float, type(None))


def _fast_clone(value: Any) -> Any:
    """Deep-copy plain JSON-like structures without copy.deepcopy memo overhead."""
    t = type(value)
    if t in _SCALAR_TYPES:
        return value
    if t is list:
        return [_fast_clone(v) for v in value]
    if t is dict:
        return {k: _fast_clone(v) for k, v in value.items()}
    return copy.deepcopy(value)


def _entry_snapshot(row: dict[str, Any]) -> dict[str, Any]:
    """Copy mutable episode metadata without rewalking thousands of scalar fields."""
    subs = row.get("subItems")
    if not isinstance(subs, list) or len(subs) < 32:
        return _fast_clone(row)
    result = {k: _fast_clone(v) for k, v in row.items() if k != "subItems"}
    items = []
    for sub in subs:
        if type(sub) is dict:
            item = {k: (v if type(v) in _SCALAR_TYPES else _fast_clone(v)) for k, v in sub.items()}
        else:
            item = _fast_clone(sub)
        items.append(item)
    result["subItems"] = items
    return result


class EpisodeListModel(_BaseListModel):
    """Virtualized QAbstractListModel for active parts/collection episodes.

    Avoids marshalling a 1,000-dict ``subItems`` QVariantList across the
    Python/QML boundary on every single checkbox toggle.
    """

    _ROLES = (
        "itemKey",
        "number",
        "group",
        "title",
        "durationMs",
        "mediaKind",
        "current",
        "checked",
        "selectable",
        "epState",
        "qualityState",
        "reason",
    )
    summaryChanged = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._entry_key = ""
        self._all: list[dict[str, Any]] = []
        self._groups: list[str] = []
        self._view: list[int] = []
        self._view_keys: tuple[tuple[str, str, str], ...] = ()
        self._index_by_key: dict[str, int] = {}
        self._view_pos: dict[int, int] = {}
        self._group = ""
        self._query = ""
        self._hide_selected = False
        self._reviewing = False
        self._checked_role = self._key_to_role["checked"]
        self._stats: dict[str, Any] = {
            "total": 0, "selectable": 0, "selected": 0, "here": 0,
            "filtered": 0, "hidden": 0, "canCheck": False, "canInvert": False,
            "selectionSummary": "",
        }

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # type: ignore[override]
        return 0 if parent.isValid() else len(self._view)

    def data(self, index: QModelIndex, role: int = int(Qt.ItemDataRole.DisplayRole)) -> Any:  # type: ignore[override]
        if not index.isValid():
            return None
        row_idx = index.row()
        if not (0 <= row_idx < len(self._view)):
            return None
        item = self._all[self._view[row_idx]]
        key = self._role_to_key.get(role)
        if key is None:
            return None
        if key == "selectable":
            return item.get("selectable", True) is not False
        if key == "checked":
            return bool(item.get("checked"))
        if key == "current":
            return bool(item.get("current"))
        if key == "durationMs":
            val = item.get("durationMs", -1)
            return val if type(val) is int else -1
        if key == "number":
            return int(item.get("number") or 0)
        if key == "epState":
            return str(item.get("state") or "")
        return item.get(key, "")

    @staticmethod
    def _orig_number(item: dict[str, Any]) -> int:
        key = str(item.get("itemKey") or "")
        m = re.search(r"(\d+)$", key)
        if m:
            return int(m.group(1))
        try:
            return int(item.get("number") or 0)
        except (TypeError, ValueError):
            return 0

    @classmethod
    def _compact_summary(cls, items: list[dict[str, Any]]) -> str:
        nums = sorted(cls._orig_number(s) for s in items if s.get("checked") and s.get("selectable", True) is not False)
        if not nums:
            return ""
        parts: list[str] = []
        start = prev = nums[0]
        for n in nums[1:]:
            if n == prev + 1:
                prev = n
                continue
            parts.append(str(start) if start == prev else f"{start}-{prev}")
            start = prev = n
        parts.append(str(start) if start == prev else f"{start}-{prev}")
        return ",".join(parts)

    def _recompute_stats(self) -> None:
        all_items = self._all
        selectable = 0
        selected_all = 0
        for a in all_items:
            if a.get("selectable", True) is not False:
                selectable += 1
                if a.get("checked"):
                    selected_all += 1
        here_n = 0
        can_check = False
        can_invert = False
        for idx in self._view:
            s = all_items[idx]
            if s.get("selectable", True) is False:
                continue
            can_invert = True
            if s.get("checked"):
                here_n += 1
            else:
                can_check = True
        self._stats = {
            "total": len(all_items),
            "selectable": selectable,
            "selected": selected_all,
            "here": here_n,
            "filtered": len(self._view),
            "hidden": max(0, selected_all - here_n),
            "canCheck": can_check,
            "canInvert": can_invert,
            "selectionSummary": self._compact_summary(all_items),
        }

    def _rebuild_view(self, *, reset: bool = True) -> None:
        if reset:
            self.beginResetModel()
        q = self._query
        g = self._group
        multi = len(self._groups) > 1
        hide_sel = self._hide_selected
        view: list[int] = []
        view_pos: dict[int, int] = {}
        for idx, s in enumerate(self._all):
            if self._reviewing:
                if not s.get("checked") or s.get("selectable", True) is False:
                    continue
            elif q:
                if q not in str(s.get("title") or "").lower():
                    continue
            elif multi and str(s.get("group") or "") != g:
                continue
            if not self._reviewing and hide_sel and s.get("checked"):
                continue
            view_pos[idx] = len(view)
            view.append(idx)
        self._view = view
        self._view_pos = view_pos
        self._recompute_stats()
        if reset:
            self.endResetModel()
        self.summaryChanged.emit()

    @staticmethod
    def _view_signature(items):
        # The controller can mutate shared dictionaries before notifying us.
        # Capture values, not references to the rows.
        return tuple((str(s.get("itemKey") or ""), str(s.get("title") or ""),
                      str(s.get("group") or "")) for s in items)

    def _index_rows(self, signature):
        self._view_keys = signature
        self._index_by_key = {key: i for i, (key, _, _) in enumerate(signature) if key}

    def load_entry(self, entry_key: str, items: list[dict[str, Any]], groups: list[str] | None = None,
                   default_group: str = "") -> None:
        self._entry_key = str(entry_key or "")
        self._all = items if isinstance(items, list) else []
        self._groups = list(groups or [])
        self._index_rows(self._view_signature(self._all))
        self._group = str(default_group or (self._groups[0] if self._groups else ""))
        self._reviewing = False
        self._query = ""
        self._hide_selected = False
        self._rebuild_view(reset=True)

    def clear(self) -> None:
        self.load_entry("", [], [], "")

    @Property(bool, notify=summaryChanged)
    def reviewing(self) -> bool:
        return self._reviewing

    @Slot(bool)
    def reviewSelection(self, enabled: bool) -> None:
        if self._reviewing != enabled:
            self._reviewing = enabled
            self._rebuild_view()

    @Slot(str, str, bool)
    def setFilter(self, group: str, query: str, hide_selected: bool) -> None:
        g = str(group or "")
        q = str(query or "").strip().lower()
        h = bool(hide_selected)
        if g == self._group and q == self._query and h == self._hide_selected:
            return
        self._group = g
        self._query = q
        self._hide_selected = h
        self._rebuild_view(reset=True)

    def sync_checked(self, entry_key: str, item_key: str, checked: bool) -> bool:
        if entry_key != self._entry_key:
            return False
        idx = self._index_by_key.get(item_key)
        if idx is None:
            return False
        self._all[idx]["checked"] = bool(checked)
        if self._hide_selected or self._reviewing:
            self._rebuild_view(reset=True)
            return True
        pos = self._view_pos.get(idx)
        if pos is not None:
            qidx = self.index(pos, 0)
            self.dataChanged.emit(qidx, qidx, [self._checked_role])
        self._recompute_stats()
        self.summaryChanged.emit()
        return True

    def sync_items(self, entry_key: str, items: list[dict[str, Any]], groups: list[str] | None = None,
                   default_group: str = "") -> None:
        if entry_key != self._entry_key:
            self.load_entry(entry_key, items, groups, default_group)
            return
        signature = self._view_signature(items)
        next_groups = self._groups if groups is None else list(groups)
        self._all = items
        if signature != self._view_keys or next_groups != self._groups:
            self._index_rows(signature)
            self._groups = next_groups
            if self._group not in next_groups:
                self._group = (default_group if default_group in next_groups
                               else next_groups[0] if next_groups else "")
            self._rebuild_view(reset=True)
            return
        if self._hide_selected or self._reviewing:
            self._rebuild_view(reset=True)
            return
        if self._view:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._view) - 1, 0),
                                  [self._checked_role, self._key_to_role["selectable"],
                                   self._key_to_role["epState"], self._key_to_role["qualityState"],
                                   self._key_to_role["reason"]])
        self._recompute_stats()
        self.summaryChanged.emit()

    @Property(str, notify=summaryChanged)
    def entryKey(self) -> str:
        return self._entry_key

    @Property(int, notify=summaryChanged)
    def totalCount(self) -> int:
        return int(self._stats["total"])

    @Property(int, notify=summaryChanged)
    def selectableCount(self) -> int:
        return int(self._stats["selectable"])

    @Property(int, notify=summaryChanged)
    def selectedCount(self) -> int:
        return int(self._stats["selected"])

    @Property(int, notify=summaryChanged)
    def hereSelected(self) -> int:
        return int(self._stats["here"])

    @Property(int, notify=summaryChanged)
    def filteredCount(self) -> int:
        return int(self._stats["filtered"])

    @Property(int, notify=summaryChanged)
    def hiddenSelected(self) -> int:
        return int(self._stats["hidden"])

    @Property(bool, notify=summaryChanged)
    def canCheck(self) -> bool:
        return bool(self._stats["canCheck"])

    @Property(bool, notify=summaryChanged)
    def canInvert(self) -> bool:
        return bool(self._stats["canInvert"])

    @Property(str, notify=summaryChanged)
    def selectionSummary(self) -> str:
        return str(self._stats["selectionSummary"])

    @Slot(result="QVariantList")
    def visibleKeys(self) -> list[str]:
        return [str(self._all[i].get("itemKey") or "") for i in self._view]

    @Slot(result="QVariantList")
    def visibleUncheckedKeys(self) -> list[str]:
        return [str(self._all[i].get("itemKey") or "") for i in self._view
                if self._all[i].get("selectable", True) is not False and not self._all[i].get("checked")]

    @Slot(result="QVariantList")
    def visibleSelectableKeys(self) -> list[str]:
        return [str(self._all[i].get("itemKey") or "") for i in self._view
                if self._all[i].get("selectable", True) is not False]

    @Slot(str, result="QVariantList")
    def groupUncheckedKeys(self, group: str) -> list[str]:
        g = str(group or "")
        return [str(s.get("itemKey") or "") for s in self._all
                if (not g or str(s.get("group") or "") == g)
                and s.get("selectable", True) is not False and not s.get("checked")]

    @Slot(result="QVariantList")
    def allUncheckedKeys(self) -> list[str]:
        return [str(s.get("itemKey") or "") for s in self._all
                if s.get("selectable", True) is not False and not s.get("checked")]

    @Slot(result="QVariantList")
    def visibleCheckedKeys(self) -> list[str]:
        return [str(self._all[i].get("itemKey") or "") for i in self._view
                if self._all[i].get("selectable", True) is not False and self._all[i].get("checked")]

    @Slot(str, result="QVariantMap")
    def rangeSelection(self, range_text: str) -> dict[str, Any]:
        try:
            return {"keys": self.rangeUncheckedKeys(range_text), "error": ""}
        except ValueError as exc:
            return {"keys": [], "error": str(exc)}

    @Slot(str, result="QVariantList")
    def rangeUncheckedKeys(self, range_text: str) -> list[str]:
        if not self._all:
            raise ValueError("当前没有可选择的条目")
        limit = max((self._orig_number(s) for s in self._all), default=0)
        from .batch_parity import parse_number_ranges
        visible = (self._orig_number(self._all[i]) for i in self._view)
        numbers = set(parse_number_ranges(range_text, limit, available=visible))
        return [str(self._all[i].get("itemKey") or "") for i in self._view
                if self._all[i].get("selectable", True) is not False
                and not self._all[i].get("checked")
                and self._orig_number(self._all[i]) in numbers]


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
    activeEntryChanged = Signal()
    activeSummaryChanged = Signal()
    subItemsReplaced = Signal(str)
    duplicateSummaryChanged = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[dict[str, Any]] = []
        self._selected_key: str = ""
        self._active_entry: dict[str, Any] = {}
        self._active_summary: dict[str, Any] = {}
        self._duplicate_summary = ""

    @Property(str, notify=duplicateSummaryChanged)
    def duplicateSummary(self) -> str:
        return self._duplicate_summary

    def set_duplicate_lines(self, lines: list[int]) -> None:
        # Report only line numbers from the latest input, never link or credential text.
        numbers = sorted(set(lines))
        summary = ""
        if numbers:
            shown = "、".join(map(str, numbers[:3]))
            summary = f"重复 {len(lines)} 条 · 第 {shown} 行" + ("等" if len(numbers) > 3 else "")
        if summary != self._duplicate_summary:
            self._duplicate_summary = summary
            self.duplicateSummaryChanged.emit()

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
        entry = self._active_entry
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

    @Property("QVariantMap", notify=activeEntryChanged)
    def activeEntry(self) -> dict[str, Any]:
        return self._active_entry

    @Property("QVariantMap", notify=activeSummaryChanged)
    def activeSummary(self) -> dict[str, Any]:
        return self._active_summary

    @staticmethod
    def _build_active_summary(item: dict[str, Any] | None) -> dict[str, Any]:
        if not item:
            return {"entryKey": "", "selectedCount": 0, "selectionSummary": "",
                    "focusItemKey": "", "focusHint": "", "otherEpisodes": False,
                    "needsCheck": False, "hasFailedEpisode": False, "hasLoadingEpisode": False}
        subs = item.get("subItems") or []
        is_ep = item.get("mode") in {"parts", "collection"}
        other = needs = failed = loading = False
        if is_ep:
            for s in subs:
                if s.get("checked") and s.get("selectable", True) is not False:
                    if not s.get("current"):
                        other = True
                    qs = s.get("qualityState")
                    if qs != "ready":
                        needs = True
                    if qs == "failed":
                        failed = True
                    elif qs == "loading":
                        loading = True
        return {
            "entryKey": str(item.get("entryKey") or ""),
            "selectedCount": int(item.get("selectedCount") or 0),
            "selectionSummary": str(item.get("selectionSummary") or ""),
            "focusItemKey": str(item.get("focusItemKey") or ""),
            "focusHint": str(item.get("focusHint") or ""),
            "otherEpisodes": other,
            "needsCheck": needs,
            "hasFailedEpisode": failed,
            "hasLoadingEpisode": loading,
        }

    def _refresh_active_entry(self) -> None:
        item = next((i for i in self._items if i.get("entryKey") == self._selected_key), None)
        self._active_entry = _entry_snapshot(item) if item is not None else {}
        self._active_summary = self._build_active_summary(item)
        self.activeEntryChanged.emit()
        self.activeSummaryChanged.emit()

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
        self.set_duplicate_lines([])
        self.beginResetModel()
        if selected_key:
            self._selected_key = selected_key
        else:
            active_found = next((str(i["entryKey"]) for i in items if i.get("active")), "")
            self._selected_key = active_found or (str(items[0]["entryKey"]) if items else "")
        self._items = [self._normalize_entry(item) for item in items]
        self.endResetModel()
        self._refresh_active_entry()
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
        else:
            self._refresh_active_entry()
        self._emit_summary_signals()

    def clear(self) -> None:
        self.set_duplicate_lines([])
        if not self._items:
            return
        self.beginResetModel()
        self._items = []
        self._selected_key = ""
        self.endResetModel()
        self._refresh_active_entry()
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
        self._refresh_active_entry()
        self.selectedEntryIndexChanged.emit()
        self.selectedSubSummaryChanged.emit()

    def get_entry(self, entry_key: str) -> dict[str, Any] | None:
        for item in self._items:
            if item.get("entryKey") == entry_key:
                return _entry_snapshot(item)
        return None

    def all_entries(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._items)

    def batch_headers(self) -> list[dict[str, Any]]:
        """The bulk preview needs counts, not copies of every episode's metadata."""
        fields = ("entryKey", "mode", "source", "status", "isLive", "canEnqueue",
                  "title", "author", "outputIndex", "episodeTitle", "outputCollection",
                  "qualities", "channelVideo", "part", "selectedCount")
        headers = []
        for row in self._items:
            header = {k: row[k] for k in fields if k in row}
            subs = row.get("subItems") or []
            header["subItemCount"] = len(subs)
            if row.get("mode") == "parts" and row.get("selectedCount") == 1:
                header["subItems"] = [s for s in subs if s.get("checked") and s.get("selectable", True)]
            headers.append(header)
        return headers

    def update_entry(self, entry_key: str, patch: dict[str, Any], role_names: list[str] | None = None) -> bool:
        for i, item in enumerate(self._items):
            if item.get("entryKey") != entry_key:
                continue
            item.update(_entry_snapshot(patch))
            self._recompute_sub_summary(item)
            roles = [self._key_to_role[r] for r in (role_names or list(patch.keys())) if r in self._key_to_role]
            idx = self.index(i, 0)
            self.dataChanged.emit(idx, idx, roles)
            if entry_key == self._selected_key:
                self._refresh_active_entry()
            if "subItems" in patch:
                self.subItemsReplaced.emit(entry_key)
            self._emit_summary_signals()
            return True
        return False

    def raw_entry(self, entry_key: str) -> dict[str, Any] | None:
        for item in self._items:
            if item.get("entryKey") == entry_key:
                return item
        return None

    def update_entry_quiet(self, entry_key: str, patch: dict[str, Any], role_names: list[str] | None = None) -> bool:
        """Update an entry without re-emitting the giant activeEntry QVariantList."""
        for i, item in enumerate(self._items):
            if item.get("entryKey") != entry_key:
                continue
            item.update(patch)
            self._recompute_sub_summary(item)
            roles = [self._key_to_role[r] for r in (role_names or list(patch.keys()))
                     if r in self._key_to_role and r != "subItems"]
            if roles:
                idx = self.index(i, 0)
                self.dataChanged.emit(idx, idx, roles)
            if entry_key == self._selected_key:
                self._active_entry = item
                self._active_summary = self._build_active_summary(item)
                self.activeSummaryChanged.emit()
            self._emit_summary_signals()
            return True
        return False


class PanBrowserModel(_BaseListModel):
    """Contract 3.2: Pan share tree/search/selection/verify model."""

    _UNKNOWN_TEXT = "结果未知，请先核对下载队列"
    _RESTORED_UNKNOWN_TEXT = "上次提交回执不明，重启后仍锁定，请先核对"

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
    unknownRowCountChanged = Signal()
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
    receiptWarningChanged = Signal()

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
        self._destination: str = ""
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
        # Submission state that must survive row rebuilds, keyed by
        # (share key, entry id) so it never depends on a row instance.
        self._state_share: str = ""
        self._entry_state: dict[tuple[str, str], dict[str, str]] = {}
        # Entries whose unknown marker was restored from the persisted receipt
        # ledger (app restarted); they keep a "last receipt unknown" status.
        self._restored_unknown: dict[tuple[str, str], dict[str, str]] = {}
        # Optional persistent ledger for unresolved receipts. Attached by the
        # controller when a data directory is available; None keeps the model
        # purely in-memory (e.g. the mock fixture controller).
        self._receipt_ledger: ReceiptLedger | None = None
        self._receipt_warning: str = ""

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
            return [
                r
                for r in self._all_rows
                if r.get("checked") and not r.get("locked")
                and r.get("lockState") != "unknown" and r.get("rowType") == "file"
            ]
        return [
            r
            for r in self._visible_rows
            if r.get("checked") and not r.get("locked")
            and r.get("lockState") != "unknown" and r.get("rowType") == "file"
        ]

    @Property(int, notify=checkedCountChanged)
    def checkedCount(self) -> int:
        return sum(
            1
            for r in self._all_rows
            if r.get("checked") and not r.get("locked") and r.get("lockState") != "unknown"
        )

    @Property(int, notify=visibleCheckedCountChanged)
    def visibleSelectableCount(self) -> int:
        return sum(1 for row in self._visible_rows if row.get("selectable")
                   and not row.get("locked") and row.get("lockState") not in ("unknown", "pending"))

    @Property(int, notify=rowCountChanged)
    def visibleEntryCount(self) -> int:
        return sum(1 for row in self._visible_rows if row.get("rowType") != "breadcrumb")

    @Property(int, notify=visibleCheckedCountChanged)
    def visibleCheckedCount(self) -> int:
        return sum(
            1
            for r in self._visible_rows
            if r.get("checked") and not r.get("locked") and r.get("lockState") != "unknown"
        )

    @Property(int, notify=selectedCountChanged)
    def selectedCount(self) -> int:
        return len(self._effective_checked_rows())

    @Property("qint64", notify=selectedBytesChanged)
    def selectedBytes(self) -> int:
        return sum(int(r["sizeBytes"]) for r in self._effective_checked_rows() if int(r.get("sizeBytes", -1)) >= 0)

    @Property(int, notify=selectedUnknownCountChanged)
    def selectedUnknownCount(self) -> int:
        return sum(1 for r in self._effective_checked_rows() if int(r.get("sizeBytes", -1)) < 0)

    @Property(int, notify=unknownRowCountChanged)
    def unknownRowCount(self) -> int:
        """Entries of this share whose last submission result is unknown."""
        return len(self.unknown_entries())

    @Property(int, notify=unknownRowCountChanged)
    def pendingRowCount(self) -> int:
        """Entries of this share whose request was sent but not answered."""
        return len(self.pending_entries())

    @Property(int, notify=unknownRowCountChanged)
    def restoredUnknownRowCount(self) -> int:
        """Unknown entries of this share restored from the persisted ledger."""
        return len(self._restored_unknown_entries())

    @Property(str, notify=receiptWarningChanged)
    def receiptWarning(self) -> str:
        """Readable warning when the persisted receipt ledger degraded."""
        ledger = self._receipt_ledger
        return str(ledger.warning if ledger is not None else self._receipt_warning)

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
        # The submission state is keyed by the share and the entry, not by the
        # row object, so a rebuild (scan/search/directory) cannot clear it.
        state = self._entry_state.get((self._state_share, str(r.get("entryId", ""))))
        if state:
            r["lockState"] = state.get("lockState", r.get("lockState", "none"))
            r["statusText"] = state.get("statusText", r.get("statusText", ""))
            if state.get("lockState") == "submitted":
                r["locked"] = True
                r["checked"] = False
                r["selectable"] = False
            elif state.get("lockState") in ("unknown", "pending"):
                r["locked"] = False
                r["checked"] = False
                r["selectable"] = False
        if (self._state_share, str(r.get("entryId", ""))) in self._restored_unknown:
            r["lockState"] = "unknown"
            r["locked"] = False
            r["checked"] = False
            r["selectable"] = False
            r["statusText"] = self._RESTORED_UNKNOWN_TEXT
        if r.get("locked") or r.get("isDir") or r.get("rowType") == "breadcrumb":
            r["selectable"] = False
            if r.get("locked"):
                r["checked"] = False
        else:
            r["selectable"] = bool(r.get("selectable", True))
        return r

    # ---- share/entry scoped submission state ---------------------------
    def attach_receipt_ledger(self, ledger: ReceiptLedger | None) -> None:
        """Attach the persisted receipt ledger (``None`` keeps memory-only mode)."""
        self._receipt_ledger = ledger
        self.receiptWarningChanged.emit()

    def _persist_warning_changed(self) -> None:
        self.receiptWarningChanged.emit()

    def _restored_unknown_for_share(self, share_key: str) -> dict[str, dict[str, str]]:
        share = str(share_key or "")
        return {
            entry: value for (s, entry), value in self._restored_unknown.items() if s == share
        }

    def _restore_share_receipts(self, share_key: str) -> None:
        """Restore persisted unresolved receipts when a share is opened.

        ``unknown`` and pre-restart ``pending`` records both come back as
        locked ``unknown`` entries: a request that was sent before the app
        exited can never receive its receipt in this process, so treating it
        as unknown is the conservative choice that blocks a blind retry. A
        live state of this run always wins over a persisted record.
        """
        ledger = self._receipt_ledger
        key = str(share_key or "")
        if ledger is None or not key:
            return
        records = ledger.unknown_records(key)
        for entry_id, record in records.items():
            if (key, entry_id) in self._entry_state:
                continue
            state = str((record or {}).get("state", "unknown"))
            if state not in ("unknown", "pending"):
                continue
            self._restored_unknown[(key, entry_id)] = {
                "lockState": "unknown",
                "statusText": self._RESTORED_UNKNOWN_TEXT,
                "restoredFrom": state,
            }
        if not ledger.warning:
            # A readable ledger is the source of truth for this share: drop
            # restored entries another writer already acknowledged. While the
            # ledger is degraded (warning set) keep memory-only entries.
            for entry_id in list(self._restored_unknown_for_share(key)):
                if entry_id not in records and (key, entry_id) not in self._entry_state:
                    self._restored_unknown.pop((key, entry_id), None)
        self._persist_warning_changed()

    def _refresh_restored_from_ledger(self) -> None:
        """Sync restored entries with the current state of the share ledger.

        Directory changes happen in this process, so an entry whose record
        was acknowledged earlier must not come back with the "last receipt"
        wording; only records that are still persisted stay restored.
        """
        ledger = self._receipt_ledger
        share = self._state_share
        if ledger is None or not share or ledger.warning:
            return
        warning_before = ledger.warning
        records = ledger.unknown_records(share)
        for entry_id in list(self._restored_unknown_for_share(share)):
            if entry_id not in records and (share, entry_id) not in self._entry_state:
                self._restored_unknown.pop((share, entry_id), None)
        for entry_id, record in records.items():
            if (share, entry_id) in self._entry_state:
                continue
            state = str((record or {}).get("state", "unknown"))
            if state not in ("unknown", "pending"):
                continue
            if (share, entry_id) in self._restored_unknown:
                continue
            self._restored_unknown[(share, entry_id)] = {
                "lockState": "unknown",
                "statusText": self._RESTORED_UNKNOWN_TEXT,
                "restoredFrom": state,
            }
        if ledger.warning != warning_before:
            self._persist_warning_changed()

    def _restored_unknown_entries(self, share_key: str | None = None) -> set[str]:
        share = self._state_share if share_key is None else str(share_key)
        return {
            entry
            for (s, entry) in self._restored_unknown
            if s == share and (s, entry) not in self._entry_state
        }

    def restored_unknown(self, share_key: str | None = None) -> dict[str, str]:
        """Restored unknown entries of a share mapped to their recorded state."""
        share = self._state_share if share_key is None else str(share_key)
        return {
            entry: str(value.get("restoredFrom", "unknown"))
            for (s, entry), value in self._restored_unknown.items()
            if s == share and (s, entry) not in self._entry_state
        }

    def set_state_share(self, share_key: str) -> None:
        """Switch to another share; the previous share's states are kept."""
        key = str(share_key or "")
        self._state_share = key
        self._restore_share_receipts(key)
        self.unknownRowCountChanged.emit()

    def clear_state_share(self, share_key: str) -> None:
        """Forget the share-scoped state when a share page is closed.

        The persisted receipt ledger is deliberately NOT touched: unresolved
        ``unknown`` entries must survive closing the share page and restarting
        the app so a duplicate submission stays blocked. In-memory unresolved
        states of the closed share move to the restored set so reopening the
        same share in this process still shows them locked as unknown, with
        the "last receipt unknown" wording.
        """
        key = str(share_key or "")
        if not key:
            return
        ledger_ok = self._receipt_ledger is not None and not self._receipt_ledger.warning
        for (share, entry), value in list(self._entry_state.items()):
            if share != key:
                continue
            if value.get("lockState") in ("unknown", "pending") and not ledger_ok:
                # Degraded (memory-only) ledger: keep the guard in memory so
                # closing the page cannot unlock an unresolved receipt.
                self._restored_unknown[(share, entry)] = {
                    "lockState": "unknown",
                    "statusText": self._RESTORED_UNKNOWN_TEXT,
                    "restoredFrom": value.get("lockState", "unknown"),
                }
            self._entry_state.pop((share, entry), None)
        if self._state_share == key:
            self._state_share = ""
        for row in self._all_rows:
            if row.get("lockState") in ("unknown", "pending"):
                row["lockState"] = "none"
                row["statusText"] = ""
                row["selectable"] = bool(not row.get("isDir"))
        self.unknownRowCountChanged.emit()

    def mark_pending_rows(self, entry_ids: set[str], share_key: str | None = None) -> bool:
        """Persist pending entries before a request is sent.

        Returns True only when the pending markers are durable on disk.  On
        failure nothing is marked as sent or unknown: the caller must keep
        the entries selected and retryable and must not send the request.
        """
        keys = {str(e) for e in entry_ids}
        if not keys:
            return False
        share = self._state_share if share_key is None else str(share_key)
        ledger = self._receipt_ledger
        if ledger is None or not share or not ledger.mark_pending(share, keys):
            self._persist_warning_changed()
            return False
        self._persist_warning_changed()
        for entry_id in keys:
            self._entry_state[(share, entry_id)] = {
                "lockState": "pending",
                "statusText": "已发送，等待回执",
            }
            self._restored_unknown.pop((share, entry_id), None)
        changed = False
        for row in self._all_rows:
            if row.get("rowType") != "file" or str(row.get("entryId", "")) not in keys:
                continue
            row["locked"] = False
            row["selectable"] = False
            row["checked"] = False
            row["lockState"] = "pending"
            row["statusText"] = "已发送，等待回执"
            changed = True
        if changed:
            self._rebuild_visible(reset=True)
            self._emit_selection_metrics()
        self.unknownRowCountChanged.emit()
        return True

    def clear_pending_rows(self, entry_ids: set[str], share_key: str | None = None) -> None:
        """Clear the in-flight marker of entries the engine refused.

        A protocol rejection means nothing was queued, so the entries become
        selectable again and stay retryable.
        """
        keys = {str(e) for e in entry_ids}
        if not keys:
            return
        share = self._state_share if share_key is None else str(share_key)
        changed = False
        for entry_id in keys:
            state = self._entry_state.get((share, entry_id))
            if state and state.get("lockState") == "pending":
                self._entry_state.pop((share, entry_id), None)
        if self._receipt_ledger is not None and share:
            # Only still-pending records are dropped; an unknown marker is
            # never cleared by a refused request.
            self._receipt_ledger.clear_pending(share, keys)
            self._persist_warning_changed()
        for row in self._all_rows:
            if row.get("rowType") != "file" or str(row.get("entryId", "")) not in keys:
                continue
            if row.get("lockState") != "pending":
                continue
            row["locked"] = False
            row["selectable"] = True
            row["checked"] = True
            row["lockState"] = "none"
            row["statusText"] = ""
            changed = True
        if changed:
            self._rebuild_visible(reset=True)
            self._emit_selection_metrics()
        self.unknownRowCountChanged.emit()

    def pending_entries(self, share_key: str | None = None) -> set[str]:
        share = self._state_share if share_key is None else str(share_key)
        return {
            entry
            for (s, entry), value in self._entry_state.items()
            if s == share and value.get("lockState") == "pending"
        }

    def entry_states(self, share_key: str | None = None) -> dict[str, str]:
        share = self._state_share if share_key is None else str(share_key)
        states = {
            entry: value.get("lockState", "none")
            for (s, entry), value in self._entry_state.items()
            if s == share
        }
        # Entries restored from the persisted ledger are still locked unknown
        # even before their directory is loaded again.
        for s, entry in self._restored_unknown:
            if s == share and entry not in states:
                states[entry] = "unknown"
        return states

    def unknown_entries(self, share_key: str | None = None) -> set[str]:
        share = self._state_share if share_key is None else str(share_key)
        live = {
            entry
            for (s, entry), value in self._entry_state.items()
            if s == share and value.get("lockState") == "unknown"
        }
        # Restored (previous run) unknowns count as unknown for the guard,
        # the final submit boundary and the right-column counter.
        return live | self._restored_unknown_entries(share)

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
        self.unknownRowCountChanged.emit()
        self.spaceSufficientChanged.emit()
        self.canAddChanged.emit()

    def load_pan(self, pan: dict[str, Any] | None) -> None:
        self._refresh_restored_from_ledger()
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
            self._destination = str(pan.get("destination", ""))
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
            if row.get("lockState") in ("unknown", "pending"):
                # An unknown or in-flight result must be checked against the
                # download queue first: the engine may already have created
                # the task, so a plain click must not queue it again. The row
                # stays unselected and becomes selectable again only after an
                # explicit acknowledgement.
                return False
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
            if row.get("lockState") in ("unknown", "pending"):
                # Unknown and in-flight rows stay out of a bulk selection:
                # they need a deliberate, per-row decision after the queue
                # was checked.
                continue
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

    def selected_submit_rows(self) -> list[dict[str, Any]]:
        blocked = self.unknown_entries() | self.pending_entries()
        return [
            copy.deepcopy(row)
            for row in self._effective_checked_rows()
            if row.get("rowType") == "file" and row.get("selectable") and not row.get("locked")
            and str(row.get("entryId", "")) not in blocked
        ]

    def lock_submitted_rows(self, entry_ids: set[str], share_key: str | None = None) -> None:
        """Record confirmed entries in the share ledger, visible rows or not.

        The ledger is the authority: an entry that already left the current
        view (different directory, search or scan result) must still be known
        as confirmed, otherwise it could be sent a second time.
        """
        keys = {str(e) for e in entry_ids}
        if not keys:
            return
        share = self._state_share if share_key is None else str(share_key)
        changed = False
        for entry_id in keys:
            self._entry_state[(share, entry_id)] = {
                "lockState": "submitted",
                "statusText": "已提交",
            }
            self._restored_unknown.pop((share, entry_id), None)
        if self._receipt_ledger is not None and share:
            # A confirmed submission is no longer an unresolved receipt.
            self._receipt_ledger.clear_entries(share, keys)
            self._persist_warning_changed()
        for row in self._all_rows:
            if row.get("rowType") != "file" or str(row.get("entryId", "")) not in keys:
                continue
            row["checked"] = False
            row["locked"] = True
            row["selectable"] = False
            row["lockState"] = "submitted"
            row["statusText"] = "已提交"
            changed = True
        if changed:
            self._rebuild_visible(reset=True)
            self._emit_selection_metrics()
        self.unknownRowCountChanged.emit()

    def retain_submit_rows(self, entry_ids: set[str]) -> None:
        keys = {str(e) for e in entry_ids}
        if not keys:
            return
        changed = False
        for row in self._all_rows:
            if row.get("rowType") != "file" or str(row.get("entryId", "")) not in keys:
                continue
            if row.get("isDir"):
                continue
            row["locked"] = False
            row["selectable"] = True
            row["checked"] = True
            row["lockState"] = "none"
            row["statusText"] = ""
            entry_id = str(row.get("entryId", ""))
            self._entry_state.pop((self._state_share, entry_id), None)
            self._restored_unknown.pop((self._state_share, entry_id), None)
            changed = True
        if self._receipt_ledger is not None and self._state_share:
            # Entries that were never sent are explicitly retryable, so their
            # in-flight marker must not be restored as unknown after restart.
            self._receipt_ledger.clear_pending(self._state_share, keys)
            self._persist_warning_changed()
        if changed:
            self._rebuild_visible(reset=True)
            self._emit_selection_metrics()

    def release_unknown_rows(self, entry_ids: set[str], share_key: str | None = None) -> None:
        """Mark rows whose submission result is unknown, without re-checking.

        The engine may already have created the task, so the row must not stay
        selected and must not be selectable again: a blind retry would
        download the same file twice. The row stays visible with its own
        status text so the user can check the download queue first and then
        acknowledge the row explicitly.
        """
        keys = {str(e) for e in entry_ids}
        if not keys:
            return
        share = self._state_share if share_key is None else str(share_key)
        changed = False
        for entry_id in keys:
            self._entry_state[(share, entry_id)] = {
                "lockState": "unknown",
                "statusText": self._UNKNOWN_TEXT,
            }
            self._restored_unknown.pop((share, entry_id), None)
        if self._receipt_ledger is not None and share:
            # Persist immediately: an explicit close or an app restart must
            # not turn an unresolved receipt back into an untouched entry.
            self._receipt_ledger.mark_unknown(share, keys)
            self._persist_warning_changed()
        for row in self._all_rows:
            if row.get("rowType") != "file" or str(row.get("entryId", "")) not in keys:
                continue
            if row.get("isDir"):
                continue
            row["locked"] = False
            row["selectable"] = False
            row["checked"] = False
            row["lockState"] = "unknown"
            row["statusText"] = self._UNKNOWN_TEXT
            changed = True
        if changed:
            self._rebuild_visible(reset=True)
            self._emit_selection_metrics()
        self.unknownRowCountChanged.emit()

    def acknowledge_unknown_rows(self, entry_ids: set[str]) -> int:
        """Clear the unknown state of rows the user checked against the queue.

        Only an explicit acknowledgement makes the row selectable again, so a
        retry is always a deliberate act. The persisted ledger drops only the
        entries actually released here; unknown entries that are not loaded
        (another directory, search or share) keep their marker on disk.
        """
        keys = {str(e) for e in entry_ids}
        if not keys:
            return 0
        changed = 0
        released: set[str] = set()
        for row in self._all_rows:
            if row.get("rowType") != "file" or str(row.get("entryId", "")) not in keys:
                continue
            if row.get("lockState") != "unknown":
                continue
            row["lockState"] = "none"
            row["statusText"] = ""
            row["selectable"] = True
            entry_id = str(row.get("entryId", ""))
            self._entry_state.pop((self._state_share, entry_id), None)
            self._restored_unknown.pop((self._state_share, entry_id), None)
            released.add(entry_id)
            changed += 1
        if released and self._receipt_ledger is not None and self._state_share:
            self._receipt_ledger.clear_entries(self._state_share, released)
            self._persist_warning_changed()
        if changed:
            self._rebuild_visible(reset=True)
            self._emit_selection_metrics()
            self.unknownRowCountChanged.emit()
        return changed

    def submit_selected_rows(self) -> list[dict[str, Any]]:
        rows = self.selected_submit_rows()
        self.lock_submitted_rows({str(row.get("entryId", "")) for row in rows})
        return rows

    def set_account_logged_in(self) -> None:
        self._account_state = "logged_in"
        self._account_label = "已登录"
        self.accountStateChanged.emit()
        self.accountLabelChanged.emit()
        self.canAddChanged.emit()

    def set_account_status(self, state: str, label: str) -> None:
        self._account_state = state
        # Rule 123 never exposes nickname
        self._account_label = "已登录" if (self._provider == "pan123" and state == "logged_in") else label
        self.accountStateChanged.emit()
        self.accountLabelChanged.emit()
        self.canAddChanged.emit()

    def set_scan_state(
        self,
        *,
        scan_state: str | None = None,
        scanned_dirs: int | None = None,
        unread_dirs: int | None = None,
        scan_text: str | None = None,
        rows: list[dict[str, Any]] | None = None,
        query: str | None = None,
    ) -> None:
        if query is not None and self._search_query != query:
            self._search_query = query
            self.searchQueryChanged.emit()
        if rows is not None:
            self.beginResetModel()
            self._all_rows = [self._normalize_row(r) for r in rows]
            self._rebuild_visible(reset=False)
            self._rows_revision += 1
            self.endResetModel()
            self.rowCountChanged.emit()
            self.rowsRevisionChanged.emit()
            self.viewModeChanged.emit()
            self._emit_selection_metrics()
        if scan_state is not None:
            self._scan_state = scan_state
            self.scanStateChanged.emit()
        if scanned_dirs is not None:
            self._scanned_dirs = scanned_dirs
            self.scannedDirsChanged.emit()
        if unread_dirs is not None:
            self._unread_dirs = unread_dirs
            self.unreadDirsChanged.emit()
        if scan_text is not None:
            self._scan_text = scan_text
            self.scanTextChanged.emit()

    def set_verify_state(self, *, active: bool, percent: int = -1, state: str = "none", text: str = "") -> None:
        self._verify_active = bool(active)
        self._verify_percent = int(percent)
        self._verify_state = str(state)
        self._verify_text = str(text)
        self.verifyActiveChanged.emit()
        self.verifyPercentChanged.emit()
        self.verifyStateChanged.emit()
        self.verifyTextChanged.emit()

    def set_submit_progress(self, *, operation: str, done: int = 0, total: int = 0, stopped: bool = False) -> None:
        self._operation = operation
        self._add_done = int(done)
        self._add_total = int(total)
        self._add_stopped = bool(stopped)
        self.operationChanged.emit()
        self.addDoneChanged.emit()
        self.addTotalChanged.emit()
        self.addStoppedChanged.emit()
        self.canAddChanged.emit()

    @property
    def destination(self) -> str:
        return self._destination

    def set_destination(self, path: str, free_bytes: int) -> None:
        self._destination = path
        self._free_bytes = int(free_bytes)
        self.freeBytesChanged.emit()
        self._emit_selection_metrics()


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
    failureFilterChanged = Signal()
    hasActiveChanged = Signal()
    speedHistoryChanged = Signal()
    scopeChanged = Signal()
    windowChanged = Signal()
    picksChanged = Signal()
    batchChanged = Signal()
    sampling = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._all_tasks: list[dict[str, Any]] = []
        self._visible_tasks: list[dict[str, Any]] = []
        self._samples: list[tuple[float, float, float, float]] = []
        self._byte_windows: dict[str, list[tuple[float, int]]] = {}
        self._last_nonzero_speed: dict[str, tuple[float, float]] = {}
        self._scope = "all"
        self._seconds = 60
        self._picking = False
        self._picked: set[str] = set()
        self._sample_timer = QTimer(self)
        self._sample_timer.setInterval(1000)
        self._sample_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._sample_timer.timeout.connect(self._sample_speed)
        self._query: str = ""
        self._source_filter: str = "all"
        self._status_filter: str = "all"
        self._failure_filter = ""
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

    @Property(int, notify=batchChanged)
    def visibleCompletedCount(self) -> int:
        return sum(t.get("status") == "completed" for t in self._visible_tasks)

    def visible_completed_keys(self):
        return [t["taskKey"] for t in self._visible_tasks if t.get("status") == "completed"]

    @Slot(result="QStringList")
    def completedTaskKeys(self) -> list[str]:
        return [
            str(t.get("taskKey") or "")
            for t in self._all_tasks
            if t.get("status") in {"completed", "cancelled", "skipped"} and t.get("taskKey")
        ]

    @Slot(result="QStringList")
    def failedTaskKeys(self) -> list[str]:
        return [
            str(t.get("taskKey") or "")
            for t in self._all_tasks
            if t.get("status") == "failed" and t.get("taskKey")
        ]

    @Property(float, notify=totalSpeedBytesPerSecChanged)
    def totalSpeedBytesPerSec(self) -> float:
        return sum(
            float(t.get("speedBytesPerSec", 0.0))
            for t in self._all_tasks
            if t.get("status") == "running"
        )

    @Property(int, notify=retryableFailedCountChanged)
    def retryableFailedCount(self) -> int:
        return self.batchCounts["retry"]

    @Property(bool, notify=picksChanged)
    def picking(self):
        return self._picking

    @picking.setter
    def picking(self, value):
        if self._picking != value:
            self._picking = value
            self._set_picks(set(), force=True)

    @Property("QVariantMap", notify=picksChanged)
    def pickedKeys(self):
        return dict.fromkeys(self._picked, True)

    @Property(int, notify=picksChanged)
    def pickedCount(self):
        return len(self._picked)

    def _set_picks(self, keys, force=False):
        if force or self._picked != keys:
            self._picked = keys
            self.picksChanged.emit()
            self.batchChanged.emit()
            self.retryableFailedCountChanged.emit()

    @Slot(str)
    def togglePick(self, key):
        if self._picking and any(t["taskKey"] == key for t in self._visible_tasks):
            self._set_picks(self._picked ^ {key})

    @Slot()
    def toggleVisible(self):
        if self._picking:
            self._set_picks(set() if self.pickedCount == self.visibleCount else
                            {t["taskKey"] for t in self._visible_tasks})

    def batch_rows(self, action):
        # Do not broaden an empty selection to all tasks, even during a reload.
        states = {"pause": ("running", "queued"), "resume": ("paused",), "retry": ("failed",)}
        return [t for t in self._visible_tasks if t["status"] in states.get(action, ())
                and (not self._picking or t["taskKey"] in self._picked)
                and not (action == "resume" and t.get("stageHold"))
                and t.get("can" + action.title()) and not t["recoveryAction"]]

    @Property("QVariantMap", notify=batchChanged)
    def batchCounts(self) -> dict[str, int]:
        return {k: len(self.batch_rows(k)) for k in ("pause", "resume", "retry")}

    @Property(int, notify=batchChanged)
    def removableCount(self):
        return len(self.removable_ids())

    def removable_ids(self):
        return [t["taskId"] for t in self._visible_tasks if self._picking
                and t["taskKey"] in self._picked and t.get("canRemoveCompleted")
                and t.get("engine") == "video" and t["status"] == "completed"]

    _REMOVABLE_STATUSES = frozenset({"completed", "failed", "cancelled", "paused", "skipped"})

    @Property(int, notify=batchChanged)
    def pickedRemovableCount(self):
        return len(self.picked_removable_keys())

    def picked_removable_keys(self):
        return [t["taskKey"] for t in self._visible_tasks if self._picking
                and t["taskKey"] in self._picked
                and t.get("status") in self._REMOVABLE_STATUSES]

    @Property(int, notify=batchChanged)
    def manualCount(self):
        return sum(1 for t in self._visible_tasks if t["recoveryAction"] and
                   (not self._picking or t["taskKey"] in self._picked))

    @Property(str, notify=scopeChanged)
    def scope(self):
        return self._scope

    @scope.setter
    def scope(self, value):
        if value in ("all", "video", "pan") and value != self._scope:
            self._scope = value
            self._apply_filters()
            self.scopeChanged.emit()
            self.speedHistoryChanged.emit()

    @Property(int, notify=windowChanged)
    def windowSeconds(self):
        return self._seconds

    @windowSeconds.setter
    def windowSeconds(self, value):
        if value in (60, 300) and value != self._seconds:
            self._seconds = value
            self.windowChanged.emit()
            self.speedHistoryChanged.emit()

    @Property("QVariantMap", notify=visibleCountChanged)
    def overview(self):
        result = dict(all=0, running=0, failed=0, paused=0, queued=0, completed=0, ended=0, attention=0, rate=0.0)
        for t in self._all_tasks:
            if self._scope != "all" and t.get("engine") != self._scope:
                continue
            result["rate"] += t["speedBytesPerSec"]
            # The speed chart remains scope-wide. Status counters follow the source filter.
            if self._source_filter != "all" and t.get("provider") != self._source_filter:
                continue
            group = t["queueGroup"]
            result["all"] += 1
            result[group] = result.get(group, 0) + 1
            if t.get("status") in {"failed", "paused"} or bool(t.get("recoveryAction")):
                result["attention"] += 1
        return result

    @Property("QVariantList", notify=speedHistoryChanged)
    def speedHistory(self) -> list[dict[str, float]]:
        column = {"all": 1, "video": 2, "pan": 3}[self._scope]
        return [{"time": p[0], "speed": p[column]} for p in self._samples
                if self._samples[-1][0] - p[0] <= self._seconds]

    def _sample_speed(self) -> None:
        # The horizontal scale is elapsed time, independent of engine event frequency.
        now = time.monotonic()
        self.sampling.emit()
        self._samples = [p for p in self._samples if now - p[0] <= 300]
        if self.totalCount and (self.activeCount or any(p[1] and now-p[0] <= self._seconds for p in self._samples)):
            total = self.totalSpeedBytesPerSec
            pan = sum(t["speedBytesPerSec"] for t in self._all_tasks if t.get("engine") == "pan")
            self._samples.append((now, total, max(0.0, total-pan), pan))
        else:
            self._samples.clear()
            self._sample_timer.stop()
        self.speedHistoryChanged.emit()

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

    @Property("QVariantMap", constant=True)
    def queueSources(self):
        return {"all": "全部来源", **{k: v for k, v in SOURCE_LABELS.items() if k != "invalid"}}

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
        self._failure_filter = ""
        self._apply_filters()
        self.failureFilterChanged.emit()
        self.statusFilterChanged.emit()

    @Property("QStringList", notify=batchChanged)
    def failureCategories(self):
        # Keep an empty active category selected after retry. Never silently
        # expand the next batch to all failures.
        categories = {t.get("errorCategory") or "未分类" for t in self._all_tasks
                      if t.get("status") == "failed" and self._matches(t, ignore_failure=True)}
        if self._failure_filter:
            categories.add(self._failure_filter)
        return [""] + sorted(categories)

    @Property(str, notify=failureFilterChanged)
    def failureFilter(self):
        return self._failure_filter

    @failureFilter.setter
    def failureFilter(self, value):
        if self._status_filter == "failed" and value != self._failure_filter and value in self.failureCategories:
            self._failure_filter = value
            self._apply_filters()
            self.failureFilterChanged.emit()

    @Property(bool, notify=hasActiveChanged)
    def hasActive(self) -> bool:
        return any(t.get("status") in {"running", "cancelling", "queued"} for t in self._all_tasks)

    def _normalize_task(self, raw: dict[str, Any]) -> dict[str, Any]:
        t = copy.deepcopy(raw)
        prov = str(t.get("provider", "video"))
        op = str(t.get("operation", "download"))
        st = str(t.get("status", "queued"))
        t["queueGroup"] = {"cancelling": "running", "cancelled": "ended", "skipped": "ended"}.get(st, st)
        t["recoveryAction"] = str(t.get("recoveryAction") or "") if st in {"failed", "paused", "cancelled"} else ""
        t.setdefault("canAutoRetry", False)
        t.setdefault("autoAttempt", 0)
        t.setdefault("canLimit", False)
        t.setdefault("limitKiB", 0)
        t.setdefault("transportText", "")
        t.setdefault("throttledHint", "")
        try:
            rate = float(t.get("speedBytesPerSec") or 0)
        except (TypeError, ValueError, OverflowError):
            rate = 0.0
        t["speedBytesPerSec"] = rate if math.isfinite(rate) and rate > 0 else 0.0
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
        tk = str(t.get("taskKey") or "")
        # Strict completed invariant (Contract 3.3)
        if st == "completed":
            t["speedBytesPerSec"] = 0.0
            t["etaSeconds"] = -1
            t["transferText"] = ""
            t["chunkMap"] = []
            t["waveform"] = []
            self._byte_windows.pop(tk, None)
            self._last_nonzero_speed.pop(tk, None)
        elif st != "running":
            t["speedBytesPerSec"] = 0.0
            if st in {"failed", "cancelled", "skipped"}:
                t["transferText"] = ""
                t["waveform"] = []
            self._byte_windows.pop(tk, None)
            self._last_nonzero_speed.pop(tk, None)
        elif tk:
            raw_spd = float(t.get("speedBytesPerSec") or 0.0)
            dl_b = int(t.get("downloadedBytes") if isinstance(t.get("downloadedBytes"), (int, float)) else -1)
            now = time.monotonic()
            if raw_spd > 0.0:
                self._last_nonzero_speed[tk] = (now, raw_spd)
            if dl_b >= 0:
                win = self._byte_windows.setdefault(tk, [])
                if win and dl_b < win[-1][1]:
                    win.clear()
                    self._last_nonzero_speed.pop(tk, None)
                if not win or dl_b != win[-1][1]:
                    win.append((now, dl_b))
                # Keep points in the last 12s plus one anchor point before the
                # cutoff so a bursty transfer (e.g. Baidu free-tier 3–6s sleeps)
                # never collapses to len(win) == 1 and flashes 0 B/s.
                cutoff = now - (12.0 if t.get("engine") == "pan" else 4.0)
                recent = [p for p in win if p[0] >= cutoff]
                older = [p for p in win if p[0] < cutoff]
                if older and len(recent) < 2:
                    win[:] = [older[-1], *recent]
                elif older:
                    win[:] = [older[-1], *recent] if recent[0][1] == win[-1][1] else recent
                else:
                    win[:] = recent
                smoothed = raw_spd
                if len(win) >= 2 and win[-1][1] > win[0][1]:
                    dt = win[-1][0] - win[0][0]
                    age = now - win[-1][0]
                    if dt >= 0.5 and age <= 8.0:
                        rolling = (win[-1][1] - win[0][1]) / max(dt, 0.5)
                        if raw_spd <= 0.0:
                            smoothed = rolling
                        elif dt >= 1.0:
                            smoothed = 0.6 * rolling + 0.4 * raw_spd if t.get("engine") == "pan" else rolling
                    elif raw_spd <= 0.0 and age > 8.0:
                        smoothed = 0.0
                elif raw_spd <= 0.0:
                    last_nz = self._last_nonzero_speed.get(tk)
                    if last_nz and now - last_nz[0] <= 3.5:
                        smoothed = last_nz[1]
                t["speedBytesPerSec"] = smoothed
                is_throttled = (
                    t.get("engine") == "pan"
                    and 0.0 < smoothed <= 260_000.0
                    and len(win) >= 2
                    and (win[-1][0] - win[0][0]) >= 6.0
                )
                t["throttledHint"] = "平台限速 · 可后台运行" if is_throttled else ""
            else:
                t["throttledHint"] = ""
        if st != "running":
            t["throttledHint"] = ""
        t["focused"] = (t.get("taskKey") == self._selected_key)
        return t

    def _matches(self, t: dict[str, Any], *, ignore_failure=False) -> bool:
        if not ignore_failure and self._failure_filter and (t.get("errorCategory") or "未分类") != self._failure_filter:
            return False
        if self._scope != "all" and t.get("engine") != self._scope:
            return False
        if self._source_filter != "all" and t.get("provider") != self._source_filter:
            return False
        if self._status_filter == "attention":
            if not (t.get("status") in {"failed", "paused"} or bool(t.get("recoveryAction"))):
                return False
        elif self._status_filter not in ("all", t.get("status"), t.get("queueGroup")):
            return False
        q = self._query.strip().casefold()
        if q and q not in str(t.get("name", "")).casefold() and q not in str(t.get("providerLabel", "")).casefold():
            return False
        return True

    def _apply_filters(self) -> None:
        order = {"running": 0, "failed": 1, "queued": 2, "paused": 3, "completed": 4, "ended": 5}
        rows = sorted((t for t in self._all_tasks if self._matches(t)),
                      key=lambda t: order.get(t["queueGroup"], 6))
        old = self._visible_tasks
        if len(old) != len(rows) or any(a["taskKey"] != b["taskKey"] for a, b in zip(old, rows)):
            self.beginResetModel()
            self._visible_tasks = rows
            self.endResetModel()
        else:
            self._visible_tasks = rows
            for i, (before, after) in enumerate(zip(old, rows)):
                if before is after:
                    continue
                roles = [role for key, role in self._key_to_role.items() if before.get(key) != after.get(key)]
                if roles:
                    idx = self.index(i, 0)
                    self.dataChanged.emit(idx, idx, roles)
        self._emit_all_counts()

    def _emit_all_counts(self) -> None:
        if self._picked:
            self._set_picks(self._picked.intersection(t["taskKey"] for t in self._visible_tasks))
        self.batchChanged.emit()
        if self.activeCount and not self._sample_timer.isActive():
            self._sample_timer.start()
            self._sample_speed()
        elif self._samples and (not self.totalCount or (not self.activeCount and self._samples[-1][1] > 0)):
            self._sample_speed()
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
        if selected_key:
            self._selected_key = selected_key
        else:
            focused = next((str(t["taskKey"]) for t in tasks if t.get("focused")), "")
            self._selected_key = focused or (str(tasks[0]["taskKey"]) if tasks else "")
        self._all_tasks = [self._normalize_task(t) for t in tasks]
        live_keys = {str(t.get("taskKey") or "") for t in self._all_tasks if t.get("status") == "running"}
        if self._byte_windows:
            self._byte_windows = {k: v for k, v in self._byte_windows.items() if k in live_keys}
        if self._last_nonzero_speed:
            self._last_nonzero_speed = {k: v for k, v in self._last_nonzero_speed.items() if k in live_keys}
        self._apply_filters()

    def prepend_task(self, task: dict[str, Any]) -> None:
        norm = self._normalize_task(task)
        self._all_tasks.insert(0, norm)
        self._apply_filters()

    def update_task(self, task_key: str, patch: dict[str, Any]) -> bool:
        for i, t in enumerate(self._all_tasks):
            if t.get("taskKey") != task_key:
                continue
            merged = dict(t)
            merged.update(copy.deepcopy(patch))
            if merged.get("status") != t.get("status") and "statusLabel" not in patch:
                merged.pop("statusLabel", None)
            norm = self._normalize_task(merged)
            self._all_tasks[i] = norm
            self._apply_filters()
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

    def invalidate_speed_sample(self, task_key: str) -> None:
        """A confirmed disconnect or expiry supersedes burst smoothing."""
        self._byte_windows.pop(task_key, None)
        self._last_nonzero_speed.pop(task_key, None)

    @Slot(str, result=int)
    def receiptRow(self, task_key: str) -> int:
        return next((i for i, task in enumerate(self._visible_tasks)
                     if task_key and task.get("taskKey") == task_key), -1)

    @Slot(str, result=str)
    def receiptName(self, task_key: str) -> str:
        return next((str(t.get("name") or "") for t in self._all_tasks
                     if task_key and t.get("taskKey") == task_key), "")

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

    pageChanged = Signal()
    pageRequested = Signal()
    selectionChanged = Signal()
    queryChanged = Signal()
    sourceFilterChanged = Signal()
    fileFilterChanged = Signal()
    visibleCountChanged = Signal()
    totalCountChanged = Signal()
    availableChanged = Signal()
    errorTextChanged = Signal()
    lastRefreshedAtMsChanged = Signal()
    hasMissingVisibleChanged = Signal()
    recentEntriesChanged = Signal()

    _FILE_STATUS_TEXT = {
        "present": "存在",
        "missing": "文件缺失或已删除",
        "moved": "已移动",
        "replaced": "已替换",
        "unavailable": "无法访问",
    }

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.page_size = 60
        self._total = None
        self._matches_count = self._page = 0
        self._sites = []
        self._kind = self._date = ""
        self._all_entries: list[dict[str, Any]] = []
        self._recent_shares: list[dict[str, Any]] = []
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
        self._request()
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
        self._request()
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
        self._request()
        self.fileFilterChanged.emit()

    @Property(int, notify=visibleCountChanged)
    def visibleCount(self) -> int:
        return len(self._visible_entries)

    @Property(int, notify=totalCountChanged)
    def totalCount(self) -> int:
        return len(self._all_entries) if self._total is None else self._total

    def _request(self):
        if self._total is None:
            self._apply_filters()
        else:
            self._page = 0
            self.pageRequested.emit()

    @Property("QVariantList", notify=pageChanged)
    def sites(self):
        return self._sites

    @Property(int, notify=pageChanged)
    def pageIndex(self):
        return self._page

    @Property(int, notify=pageChanged)
    def pageCount(self):
        return max(1, math.ceil(self._matches_count / self.page_size))

    @Property(int, notify=pageChanged)
    def matchCount(self):
        return self._matches_count

    @Property("QVariantMap", notify=selectionChanged)
    def selected(self):
        return self.get_entry(self._selected_id) or {}

    @Slot(int)
    def goToPage(self, index):
        if 0 <= index < self.pageCount and index != self._page:
            self._page = index
            self.pageRequested.emit()

    @Slot(str, str, str, str)
    def filterLibrary(self, site, kind, state, date):
        self._source_filter, self._kind, self._file_filter, self._date = site or "all", kind, state or "all", date
        self.sourceFilterChanged.emit()
        self.fileFilterChanged.emit()
        self._request()

    @Slot(int, result=str)
    def heading(self, index):
        if not 0 <= index < len(self._visible_entries):
            return ""
        day = self._visible_entries[index]["day"]
        return day if not index or self._visible_entries[index - 1]["day"] != day else ""

    def filters(self):
        return dict(site="" if self._source_filter == "all" else self._source_filter,
                    kind=self._kind, status="" if self._file_filter == "all" else self._file_filter,
                    query=self._query, offset=self._page * self.page_size, limit=self.page_size), self._date

    def load_page(self, rows, total, count, sites, shares, selected_id):
        self._total, self._matches_count, self._sites = total, count, sites
        self._page = min(self._page, self.pageCount - 1)
        self._selected_id = selected_id
        self._load_shares(shares)
        self._all_entries = [self._normalize_item(item) for item in rows]
        self._last_refreshed_at_ms = int(datetime.now().timestamp() * 1000)
        self._apply_filters()
        self.pageChanged.emit()
        self.lastRefreshedAtMsChanged.emit()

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

    @Property("QVariantList", notify=recentEntriesChanged)
    def recentEntries(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._visible_entries[:3])

    @Property("QVariantList", notify=recentEntriesChanged)
    def recentShares(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._recent_shares)

    def _normalize_item(self, raw: dict[str, Any]) -> dict[str, Any]:
        h = copy.deepcopy(raw)
        src = str(h.get("source", "video"))
        h["sourceLabel"] = {"bilibili": "哔哩哔哩", "douyin": "抖音", "xiaohongshu": "小红书",
                            "kuaishou": "快手", "youtube": "YouTube"}.get(
                                h.get("site"), HISTORY_SOURCE_LABELS.get(src, SOURCE_LABELS.get(src, src)))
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
            elif fst in ("missing", "moved", "replaced"):
                missing_c += 1
            else:
                unavail_c += 1
            fd["statusText"] = self._FILE_STATUS_TEXT.get(fst, fst)
            fd["completedText"] = format_timestamp_ms(int(fd.get("completedAtMs", 0)))
            fd["canOpen"] = fst == "present"
            fd["canCopyPath"] = fst == "present"
            fd["canRelocate"] = fst in ("missing", "moved", "replaced")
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

        if fc == 1 and h["hasMissing"]:
            h["statusText"] = norm_files[0]["statusText"]
        elif missing_c:
            h["statusText"] = f"{missing_c} 个文件需核对"
        h["day"] = datetime.fromtimestamp(h.get("activityAtMs", last_ms) / 1000).strftime("%Y-%m-%d")
        h["coverSource"] = h.get("coverSource", "")
        h["coverKey"] = h["coverSource"] or str(h.get("coverKey", ""))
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
        self._visible_entries = self._all_entries if self._total is not None else [h for h in self._all_entries if self._matches(h)]
        self.endResetModel()
        self.visibleCountChanged.emit()
        self.totalCountChanged.emit()
        self.hasMissingVisibleChanged.emit()
        self.recentEntriesChanged.emit()
        self.selectionChanged.emit()

    def load_history(self, items: list[dict[str, Any]], selected_id: str = "", now_ms: int = 0) -> None:
        self._total = None
        self._load_shares(items)
        self._load_items(items, selected_id, now_ms)

    def _load_shares(self, items):
        shares = [r for r in items if r.get("source") in ("baidu", "quark", "pan123", "mega")]
        shares.sort(key=lambda r: int(r.get("lastParsedAtMs", 0)), reverse=True)
        self._recent_shares = [
            {
                "historyId": r["historyId"],
                "sourceLabel": HISTORY_SOURCE_LABELS.get(r["source"], r["source"]),
                "displayTitle": r.get("title") or r.get("reopenDisplay") or "网盘分享",
                "lastParsedText": format_timestamp_ms(int(r.get("lastParsedAtMs", 0))),
                "canReopen": bool(r.get("canReopen")),
            }
            for r in shares[:30]
        ]

    def _load_items(self, items, selected_id, now_ms):
        deduped = {r["historyId"]: r for r in items}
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
        self.selectionChanged.emit()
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
        target = new_path.strip() if isinstance(new_path, str) else ""
        if not target:
            return False
        for i, h in enumerate(self._all_entries):
            if h.get("historyId") != history_id:
                continue
            for f in h.get("files", []):
                if f.get("taskId") != file_task_id or f.get("status") != "missing":
                    continue
                f["status"] = "present"
                f["path"] = target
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
