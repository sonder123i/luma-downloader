"""Pure chapter selection state for comic UI (Windows & parity reference).

Rules follow LUMA-EXPERIENCE and prompt 11.3:
- Clicking title only previews; ticking changes selection.
- Filtering never mutates selection; hidden selected count is reported.
- Clearing the last item leaves zero selected.
- Batch actions (all/invert/range) are undoable (1 level).
- Catalog refresh preserves selection by stable (groupId, chapterId) key.
- Downloaded detection only uses verified receipt keys, never filenames.
"""

from __future__ import annotations

import re


class ChapterSelection:
    def __init__(self) -> None:
        self._all_keys: list[tuple[str, str]] = []
        self._selected: list[tuple[str, str]] = []
        self._undo: list[tuple[str, str]] | None = None
        self.preview_key: tuple[str, str] | None = None
        self._downloaded_keys: set[tuple[str, str]] = set()

    @staticmethod
    def key_of(ch: dict) -> tuple[str, str]:
        return (str(ch.get("groupId", "main")), str(ch.get("chapterId", "")))

    def set_catalog(self, chapters: list[dict]) -> None:
        valid = {self.key_of(c) for c in chapters}
        self._all_keys = [self.key_of(c) for c in chapters]
        self._selected = [k for k in self._selected if k in valid]
        self._undo = None
        if self.preview_key is not None and self.preview_key not in valid:
            self.preview_key = None

    def click_title(self, group_id: str, chapter_id: str) -> None:
        key = (group_id, chapter_id)
        if key in self._all_keys:
            self.preview_key = key

    def set_checked(self, group_id: str, chapter_id: str, checked: bool) -> None:
        key = (group_id, chapter_id)
        if key not in self._all_keys:
            return
        if checked and key not in self._selected:
            self._selected.append(key)
        elif not checked and key in self._selected:
            self._selected.remove(key)

    def _snapshot(self) -> None:
        self._undo = list(self._selected)

    def select_all_visible(self, visible_keys: list[tuple[str, str]]) -> None:
        self._snapshot()
        valid = [k for k in visible_keys if k in self._all_keys]
        if valid and all(k in self._selected for k in valid):
            self._selected = [k for k in self._selected if k not in set(valid)]
        else:
            for k in valid:
                if k not in self._selected:
                    self._selected.append(k)

    def invert_visible(self, visible_keys: list[tuple[str, str]]) -> None:
        self._snapshot()
        for k in visible_keys:
            if k not in self._all_keys:
                continue
            if k in self._selected:
                self._selected.remove(k)
            else:
                self._selected.append(k)

    def apply_range(self, text: str, visible_keys: list[tuple[str, str]]) -> int:
        if not text or len(text) > 200:
            return 0
        self._snapshot()
        added = 0
        for token in text.split(","):
            token = token.strip()
            m = re.fullmatch(r"(\d+)(?:-(\d+))?", token)
            if not m:
                continue
            a = int(m.group(1))
            b = int(m.group(2)) if m.group(2) else a
            if a > b:
                a, b = b, a
            for idx in range(a, b + 1):
                if 1 <= idx <= len(visible_keys):
                    k = visible_keys[idx - 1]
                    if k in self._all_keys and k not in self._selected:
                        self._selected.append(k)
                        added += 1
        return added

    def clear(self) -> None:
        self._snapshot()
        self._selected.clear()

    def undo(self) -> bool:
        if self._undo is None:
            return False
        self._selected = list(self._undo)
        self._undo = None
        return True

    def set_downloaded_keys(self, keys: set[tuple[str, str]]) -> None:
        self._downloaded_keys = set(keys)

    def select_only_not_downloaded(self, all_keys: list[tuple[str, str]] | None = None) -> int:
        self._snapshot()
        before = len(self._selected)
        self._selected = [k for k in self._selected if k not in self._downloaded_keys]
        return before - len(self._selected)

    def selected_ordered(self, ordered_all_keys: list[tuple[str, str]] | None = None) -> list[tuple[str, str]]:
        if ordered_all_keys is None:
            return list(self._selected)
        chosen = set(self._selected)
        # Preserve canonical chapter order for book assembly (display reversal doesn't flip page order).
        return [k for k in ordered_all_keys if k in chosen]

    def summary(self, visible_keys: list[tuple[str, str]]) -> dict:
        vis = sum(1 for k in visible_keys if k in self._selected)
        return {
            "selectedCount": len(self._selected),
            "visibleSelectedCount": vis,
            "hiddenSelectedCount": len(self._selected) - vis,
            "visibleAllSelected": bool(visible_keys) and all(k in self._selected for k in visible_keys),
            "canUndo": self._undo is not None,
            "previewKey": "/".join(self.preview_key) if self.preview_key else "",
        }
