"""Qt-free selection state for the gallery picker.

The controller owns the row data and the stable ``uid`` identities. This module
only keeps selection, filters and totals so the rules can be tested without a
QApplication. Nothing here touches the network, files or Qt widgets; no image
or address is ever stored or reconstructed.
"""

from __future__ import annotations

from dataclasses import dataclass

KINDS = ("image", "live", "video", "audio")
KIND_LABELS = {
    "image": "图片",
    "live": "实况",
    "video": "视频",
    "audio": "音频",
}
KIND_ORDER = {kind: index for index, kind in enumerate(KINDS)}


@dataclass(frozen=True, slots=True)
class GalleryRow:
    """One media item exactly as the controller describes it.

    Field order is part of the frozen interface: uid, number, kind, title,
    duration_ms, size_bytes, reason. A non-empty ``reason`` marks the row as
    unselectable (for example "已入队" or "来源不可用").
    """

    uid: str
    number: int
    kind: str
    title: str
    duration_ms: int | None = None
    size_bytes: int | None = None
    reason: str = ""

    @property
    def selectable(self) -> bool:
        return not self.reason


@dataclass(frozen=True, slots=True)
class GalleryStats:
    """Counts used by the status line; unknown sizes never become zero."""

    total: int
    selectable: int
    selected: int
    filtered: int
    hidden_selected: int
    known_size_bytes: int
    unknown_size: int
    selected_image: int
    selected_live: int
    selected_video: int
    selected_audio: int


def normalize_rows(rows) -> tuple[GalleryRow, ...]:
    """Validate a batch and return it as an immutable tuple.

    Duplicate uids are always an error: keeping one silently would make the
    checked set ambiguous. Unknown kinds are rejected instead of being lumped
    into a generic bucket. On any error the caller keeps its previous batch.
    """
    if rows is None:
        return ()
    result = []
    positions: dict[str, int] = {}
    for position, row in enumerate(rows):
        if not isinstance(row, GalleryRow):
            raise TypeError(f"第 {position + 1} 行不是 GalleryRow：{type(row).__name__}")
        if not isinstance(row.uid, str) or not row.uid:
            raise ValueError(f"第 {position + 1} 行的 uid 为空")
        if row.uid in positions:
            first = positions[row.uid] + 1
            raise ValueError(f"uid 重复：{row.uid!r}（第 {first} 行与第 {position + 1} 行）")
        if row.kind not in KINDS:
            raise ValueError(f"第 {position + 1} 行的 kind 无效：{row.kind!r}")
        if isinstance(row.number, bool) or not isinstance(row.number, int):
            raise ValueError(f"第 {position + 1} 行的序号必须是整数")
        positions[row.uid] = position
        result.append(row)
    return tuple(result)


def _valid_size(value) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


class GallerySelection:
    """Selection, filtering and statistics for one loaded gallery batch."""

    def __init__(self, rows=(), checked=()):
        self._rows: tuple[GalleryRow, ...] = ()
        self._by_uid: dict[str, GalleryRow] = {}
        self._checked: set[str] = set()
        self._query = ""
        self._kind = "all"
        self._hide_selected = False
        self._filtered: tuple[int, ...] = ()
        self.set_rows(rows, checked)

    # -- data ----------------------------------------------------------
    def set_rows(self, rows, checked=()) -> None:
        """Replace the batch, keeping only still-valid selectable uids.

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

    def rows(self) -> tuple[GalleryRow, ...]:
        return self._rows

    def by_uid(self) -> dict[str, GalleryRow]:
        """Read-only-by-convention lookup used by thumbnail delivery."""
        return self._by_uid

    def row(self, uid: str) -> GalleryRow | None:
        return self._by_uid.get(uid)

    def checked_ids(self) -> tuple[str, ...]:
        """Checked uids in the original batch order, not click order."""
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

    def set_kind(self, kind) -> bool:
        kind = kind if kind in KINDS else "all"
        if kind == self._kind:
            return False
        self._kind = kind
        self._rebuild_filter()
        return True

    def set_hide_selected(self, value) -> bool:
        value = bool(value)
        if value == self._hide_selected:
            return False
        self._hide_selected = value
        self._rebuild_filter()
        return True

    def query(self) -> str:
        return self._query

    def kind(self) -> str:
        return self._kind

    def hide_selected(self) -> bool:
        return self._hide_selected

    def filtered_rows(self) -> tuple[GalleryRow, ...]:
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
        self._after_selection_change()
        return True

    def select_all_filtered(self) -> bool:
        targets = {row.uid for row in self.filtered_rows() if row.selectable}
        added = targets - self._checked
        self._checked |= targets
        if added:
            self._after_selection_change()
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
        if changed:
            self._after_selection_change()
        return changed

    def clear(self) -> bool:
        """Clear every check, including rows hidden by the current filter."""
        if not self._checked:
            return False
        self._checked.clear()
        self._after_selection_change()
        return True

    # -- totals --------------------------------------------------------
    def stats(self) -> GalleryStats:
        selected = [row for row in self._rows if row.uid in self._checked]
        known = 0
        unknown = 0
        by_kind = {kind: 0 for kind in KINDS}
        for row in selected:
            by_kind[row.kind] = by_kind[row.kind] + 1
            size = _valid_size(row.size_bytes)
            if size is None:
                unknown += 1
            else:
                known += size
        filtered_uids = {self._rows[index].uid for index in self._filtered}
        hidden = sum(1 for row in selected if row.uid not in filtered_uids)
        return GalleryStats(
            total=len(self._rows),
            selectable=sum(1 for row in self._rows if row.selectable),
            selected=len(selected),
            filtered=len(self._filtered),
            hidden_selected=hidden,
            known_size_bytes=known,
            unknown_size=unknown,
            selected_image=by_kind["image"],
            selected_live=by_kind["live"],
            selected_video=by_kind["video"],
            selected_audio=by_kind["audio"],
        )

    # -- internals -----------------------------------------------------
    def _after_selection_change(self) -> None:
        if self._hide_selected:
            self._rebuild_filter()

    def _rebuild_filter(self) -> None:
        if self._hide_selected and self._checked:
            uids = self._checked
        else:
            uids = ()
        self._filtered = tuple(
            index
            for index, row in enumerate(self._rows)
            if row.uid not in uids
            and (self._kind == "all" or row.kind == self._kind)
            and (not self._query or self._query in row.title.casefold())
        )
