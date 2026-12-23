"""Qt-free selection state for the episode picker.

The controller owns the row data; this module only keeps identities. Every
selection decision is keyed by `EpisodeRow.uid` so duplicate titles, filtering
and batch refreshes can never move a check onto a different episode. Nothing
here touches the network, files or Qt widgets, which keeps the rules testable
without a QApplication.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_RANGE_TOKEN = re.compile(r"^(\d+)(?:\s*[-–—]\s*(\d+))?$")


@dataclass(frozen=True, slots=True)
class EpisodeRow:
    """One episode exactly as the controller describes it.

    `uid` is the controller's stable opaque identity, `number` is the original
    1-based position and a non-empty `reason` marks the row as unselectable.
    """

    uid: str
    number: int
    title: str
    duration_ms: int | None = None
    size_bytes: int | None = None
    reason: str = ""

    @property
    def selectable(self) -> bool:
        return not self.reason


@dataclass(frozen=True, slots=True)
class SelectionStats:
    total: int
    selectable: int
    selected: int
    filtered: int
    hidden_selected: int
    known_size_bytes: int
    unknown_size: int


def normalize_rows(rows) -> tuple[EpisodeRow, ...]:
    """Validate a batch and return it as an immutable tuple.

    Duplicate uids are always an error: silently keeping one of them would make
    the checked set ambiguous. Rows stay in the order the controller sent.
    """
    if rows is None:
        return ()
    result = []
    positions: dict[str, int] = {}
    for position, row in enumerate(rows):
        if not isinstance(row, EpisodeRow):
            raise TypeError(f"第 {position + 1} 行不是 EpisodeRow：{type(row).__name__}")
        if not isinstance(row.uid, str) or not row.uid:
            raise ValueError(f"第 {position + 1} 行的 uid 为空")
        if row.uid in positions:
            first = positions[row.uid] + 1
            raise ValueError(f"uid 重复：{row.uid!r}（第 {first} 行与第 {position + 1} 行）")
        positions[row.uid] = position
        result.append(row)
    return tuple(result)


def _valid_size(value) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _intervals(text, limit: int) -> list[tuple[int, int]]:
    """Validate ranges without expanding gaps in site-provided numbering.

    Any malformed or out-of-range token rejects the whole input, so a typo can
    never partially change the selection. `limit` is the largest original
    number currently loaded.
    """
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("请输入序号范围，例如 1-3,5,8")
    if limit < 1:
        raise ValueError("当前没有可选择的条目")
    intervals = []
    for part in raw.replace("，", ",").split(","):
        token = part.strip()
        if not token:
            raise ValueError("范围中有空项，请检查逗号")
        match = _RANGE_TOKEN.match(token)
        if match is None:
            raise ValueError(f"无法识别“{token}”，请使用 1-3,5,8 这样的格式")
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) is not None else start
        if start < 1 or end < 1:
            raise ValueError(f"序号从 1 开始，“{token}”无效")
        if start > end:
            raise ValueError(f"范围倒序：“{token}”")
        if end > limit:
            raise ValueError(f"序号超出范围：“{token}”（当前最大 {limit}）")
        intervals.append((start, end))
    return intervals


def parse_number_ranges(text, limit: int) -> tuple[int, ...]:
    numbers = set()
    for start, end in _intervals(text, limit):
        numbers.update(range(start, end + 1))
    return tuple(sorted(numbers))


class EpisodeSelection:
    """Selection, filtering and totals for one loaded episode batch."""

    def __init__(self, rows=(), checked=()):
        self._rows: tuple[EpisodeRow, ...] = ()
        self._by_uid: dict[str, EpisodeRow] = {}
        self._checked: set[str] = set()
        self._query = ""
        self._filtered: tuple[int, ...] = ()
        self.set_rows(rows, checked)

    # -- data ----------------------------------------------------------
    def set_rows(self, rows, checked=()) -> None:
        """Replace the batch, keeping only still-valid uids from `checked`.

        No change notification is produced: the caller refreshes its view and
        waits for a real user action before emitting a selection signal.
        """
        if isinstance(checked, str):
            raise TypeError("checked 需要 uid 可迭代对象，不能是单个字符串")
        prepared = normalize_rows(rows)
        wanted = {uid for uid in (checked or ()) if isinstance(uid, str)}
        self._rows = prepared
        self._by_uid = {row.uid: row for row in prepared}
        self._checked = {
            row.uid for row in prepared if row.selectable and row.uid in wanted
        }
        self._rebuild_filter()

    def rows(self) -> tuple[EpisodeRow, ...]:
        return self._rows

    def checked_ids(self) -> tuple[str, ...]:
        """Checked uids in the original batch order."""
        return tuple(row.uid for row in self._rows if row.uid in self._checked)

    def is_checked(self, uid: str) -> bool:
        return uid in self._checked

    # -- filtering -----------------------------------------------------
    def set_query(self, text) -> bool:
        query = " ".join(str(text or "").split()).casefold()
        if query == self._query:
            return False
        self._query = query
        self._rebuild_filter()
        return True

    def query(self) -> str:
        return self._query

    def filtered_rows(self) -> tuple[EpisodeRow, ...]:
        return tuple(self._rows[index] for index in self._filtered)

    def filtered_indices(self) -> tuple[int, ...]:
        return self._filtered

    def filtered_count(self) -> int:
        return len(self._filtered)

    # -- selection -----------------------------------------------------
    def toggle(self, uid: str) -> bool:
        row = self._by_uid.get(uid)
        if row is None or not row.selectable:
            return False
        if uid in self._checked:
            self._checked.discard(uid)
        else:
            self._checked.add(uid)
        return True

    def select_all_filtered(self) -> bool:
        targets = {
            row.uid for row in self.filtered_rows() if row.selectable
        }
        added = targets - self._checked
        self._checked |= targets
        return bool(added)

    def invert_filtered(self) -> bool:
        changed = False
        for row in self.filtered_rows():
            if not row.selectable:
                continue
            if row.uid in self._checked:
                self._checked.discard(row.uid)
            else:
                self._checked.add(row.uid)
            changed = True
        return changed

    def clear(self) -> bool:
        if not self._checked:
            return False
        self._checked.clear()
        return True

    def select_numbers(self, text) -> int:
        """Add rows whose original number is in `text` and passes the filter.

        Raises ValueError for malformed input before touching the selection.
        Returns how many new uids were added (0 is a valid no-op).
        """
        limit = max((row.number for row in self._rows), default=0)
        intervals = sorted(_intervals(text, limit))
        # Scan actual rows only, even for sparse or very large part numbers.
        targets = set()
        pos = 0
        for row in sorted(self.filtered_rows(), key=lambda r: r.number):
            while pos < len(intervals) and intervals[pos][1] < row.number:
                pos += 1
            if pos == len(intervals):
                break
            if row.selectable and intervals[pos][0] <= row.number:
                targets.add(row.uid)
        added = targets - self._checked
        self._checked |= targets
        return len(added)

    # -- totals --------------------------------------------------------
    def stats(self) -> SelectionStats:
        checked_rows = [row for row in self._rows if row.uid in self._checked]
        known = 0
        unknown = 0
        for row in checked_rows:
            size = _valid_size(row.size_bytes)
            if size is None:
                unknown += 1
            else:
                known += size
        filtered_uids = {row.uid for row in self.filtered_rows()}
        hidden = sum(1 for row in checked_rows if row.uid not in filtered_uids)
        return SelectionStats(
            total=len(self._rows),
            selectable=sum(1 for row in self._rows if row.selectable),
            selected=len(checked_rows),
            filtered=len(self._filtered),
            hidden_selected=hidden,
            known_size_bytes=known,
            unknown_size=unknown,
        )

    # -- internals -----------------------------------------------------
    def _rebuild_filter(self) -> None:
        query = self._query
        if not query:
            self._filtered = tuple(range(len(self._rows)))
            return
        self._filtered = tuple(
            index
            for index, row in enumerate(self._rows)
            if query in row.title.casefold()
        )
