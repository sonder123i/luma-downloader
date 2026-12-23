"""Virtualised list of media cards.

Only the visible rows plus a small buffer own widgets, so a 500 item batch
creates the same handful of cards as a 5 item batch. Cards are reused as the
scroll position changes; a reused card rebinds to its new row and drops the
previous image, which keeps late covers from landing on the wrong row.
"""

from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QAbstractScrollArea, QFrame

from ..media_presentation import MediaPresentation
from . import theme as theme_module
from .media_card import MediaCard
from .media_card_format import MODES, ROW_HEIGHT

GAP = 6
PADDING = 8
COVER_CACHE = 24


class VirtualMediaList(QAbstractScrollArea):
    """Scrollable stack of `MediaCard`s that only realises visible rows."""

    action_requested = Signal(str, int, str)
    currentChanged = Signal(int)

    def __init__(self, mode: str = "compact", parent=None, *, buffer: int = 2,
                 row_height: int | None = None):
        super().__init__(parent)
        if mode not in MODES:
            raise ValueError(f"unknown media list mode: {mode!r}")
        self._mode = mode
        self._buffer = max(0, int(buffer))
        self._row_height = int(row_height or ROW_HEIGHT[mode])
        self._items: tuple[MediaPresentation, ...] = ()
        self._pool: list[MediaCard] = []
        self._current = -1
        self._rendered = (0, -1)
        self._bound: dict[int, MediaCard] = {}
        self._covers: OrderedDict[tuple[str, int], object] = OrderedDict()
        self._palette = theme_module.LIGHT
        self._syncing = False

        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("媒体列表")
        self.viewport().setAutoFillBackground(False)

        self._ring = QFrame(self.viewport())
        self._ring.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._ring.hide()

        self.verticalScrollBar().valueChanged.connect(lambda _value: self._sync())
        self.refresh(self._palette)

    # -- data ----------------------------------------------------------
    def set_items(self, items) -> None:
        """Replace the whole batch; scroll position resets to the top."""
        self._items = tuple(items or ())
        self.verticalScrollBar().setValue(0)
        self._current = 0 if self._items else -1
        self._sync(force=True)
        self.currentChanged.emit(self._current)

    def items(self) -> tuple[MediaPresentation, ...]:
        return self._items

    def replace_item(self, index: int, item: MediaPresentation) -> None:
        """Update one row in place, e.g. a progress tick."""
        if not (0 <= index < len(self._items)):
            return
        rows = list(self._items)
        rows[index] = item
        self._items = tuple(rows)
        card = self.card_for_row(index)
        if card is not None:
            card.bind(item)
            self._apply_cached(card)

    def clear(self) -> None:
        self._items = ()
        self._current = -1
        self._rendered = (0, -1)
        self._bound.clear()
        self._covers.clear()
        for card in self._pool:
            card.clear()
            card.hide()
        self.verticalScrollBar().setRange(0, 0)
        self._ring.hide()
        self.currentChanged.emit(-1)
        self.viewport().update()

    def set_cover(self, row_id: str, revision: int, image) -> bool:
        """Route a decoded cover to the card that owns the row.

        Bound cards are matched even while hidden, so a cover that arrives
        before the first layout is kept for the row instead of being dropped.
        """
        for card in self._pool:
            item = card.item
            if item is not None and item.accepts_cover(row_id, revision):
                accepted = card.set_cover(row_id, revision, image)
                if accepted and image is not None and not image.isNull():
                    key = (row_id, revision)
                    self._covers[key] = image
                    self._covers.move_to_end(key)
                    while len(self._covers) > COVER_CACHE:
                        self._covers.popitem(last=False)
                return accepted
        return False

    # -- inspection ----------------------------------------------------
    def rendered_range(self) -> tuple[int, int]:
        return self._rendered

    def visible_rows(self) -> list[int]:
        start, end = self._rendered
        return list(range(start, end + 1)) if end >= start else []

    def cards(self) -> list[MediaCard]:
        return [card for card in self._pool if card.isVisible()]

    def card_for_row(self, index: int) -> MediaCard | None:
        card = self._bound.get(index)
        if card is not None and card.isVisible():
            return card
        return None

    def created_cards(self) -> int:
        return len(self._pool)

    def current_row(self) -> int:
        return self._current

    def row_height(self) -> int:
        return self._row_height

    def focus_ring_visible(self) -> bool:
        return self._ring.isVisible()

    # -- navigation ----------------------------------------------------
    def set_current(self, index: int) -> None:
        if not self._items:
            self._current = -1
        else:
            self._current = max(0, min(len(self._items) - 1, int(index)))
        self._ensure_current_visible()
        self._update_ring()
        self.currentChanged.emit(self._current)

    def _ensure_current_visible(self) -> None:
        if self._current < 0:
            return
        pitch = self._row_height + GAP
        top = PADDING + self._current * pitch
        bar = self.verticalScrollBar()
        viewport = self.viewport().height()
        if top < bar.value():
            bar.setValue(max(0, top - PADDING))
        elif top + self._row_height > bar.value() + viewport:
            bar.setValue(min(bar.maximum(), top + self._row_height - viewport + PADDING))

    # -- layout --------------------------------------------------------
    def _content_height(self) -> int:
        if not self._items:
            return 0
        pitch = self._row_height + GAP
        return PADDING * 2 + len(self._items) * pitch - GAP

    def _apply_cached(self, card: MediaCard) -> None:
        item = card.item
        if item is None or card.has_cover():
            return
        image = self._covers.get((item.row_id, item.revision))
        if image is not None:
            card.set_cover(item.row_id, item.revision, image)

    def _ensure_pool(self, count: int) -> None:
        while len(self._pool) < count:
            card = MediaCard(self._mode, self.viewport())
            card.action_requested.connect(self.action_requested)
            self._pool.append(card)
            if self._palette is not None:
                card.refresh(self._palette)

    def _sync(self, force: bool = False) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self._sync_rows(force)
        finally:
            self._syncing = False

    def _sync_rows(self, force: bool) -> None:
        bar = self.verticalScrollBar()
        content = self._content_height()
        viewport_height = self.viewport().height()
        bar.setRange(0, max(0, content - viewport_height))
        bar.setPageStep(max(1, viewport_height))
        bar.setSingleStep(self._row_height)

        if not self._items:
            for card in self._pool:
                card.hide()
            self._rendered = (0, -1)
            self._bound.clear()
            self._ring.hide()
            return

        pitch = self._row_height + GAP
        scroll = bar.value()
        first = max(0, (scroll - PADDING) // pitch)
        last = min(len(self._items) - 1, (scroll + viewport_height - PADDING) // pitch + 1)
        start = max(0, first - self._buffer)
        end = min(len(self._items) - 1, last + self._buffer)
        needed = end - start + 1
        self._ensure_pool(needed)

        width = max(40, self.viewport().width() - PADDING * 2)
        for slot in range(needed):
            index = start + slot
            card = self._pool[slot]
            item = self._items[index]
            if card.item is not item:
                card.bind(item)
                self._apply_cached(card)
            card.setGeometry(QRect(PADDING, PADDING + index * pitch - scroll, width, self._row_height))
            card.show()
        for card in self._pool[needed:]:
            card.hide()

        self._rendered = (start, end)
        self._bound = {start + slot: self._pool[slot] for slot in range(needed)}
        self._update_ring()

    def resizeEvent(self, event):  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._sync(force=True)

    def showEvent(self, event):  # noqa: N802 - Qt naming
        super().showEvent(event)
        self._sync(force=True)

    def refresh(self, palette) -> None:
        self._palette = palette
        self._ring.setStyleSheet(
            "QFrame { border: 2px solid %s; border-radius: 10px; background: transparent; }"
            % palette.accent
        )
        for card in self._pool:
            card.refresh(palette)
        self._update_ring()

    # -- keyboard ------------------------------------------------------
    def keyPressEvent(self, event: QKeyEvent):  # noqa: N802 - Qt naming
        if not self._items:
            super().keyPressEvent(event)
            return
        key = event.key()
        page = max(1, self.viewport().height() // (self._row_height + GAP))
        if key == Qt.Key.Key_Down:
            self.set_current(self._current + 1)
        elif key == Qt.Key.Key_Up:
            self.set_current(self._current - 1)
        elif key == Qt.Key.Key_PageDown:
            self.set_current(self._current + page)
        elif key == Qt.Key.Key_PageUp:
            self.set_current(self._current - page)
        elif key == Qt.Key.Key_Home:
            self.set_current(0)
        elif key == Qt.Key.Key_End:
            self.set_current(len(self._items) - 1)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            card = self.card_for_row(self._current)
            if card is not None:
                card.trigger_action(card.primary_action())
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def focusInEvent(self, event):  # noqa: N802 - Qt naming
        super().focusInEvent(event)
        self._update_ring()

    def focusOutEvent(self, event):  # noqa: N802 - Qt naming
        super().focusOutEvent(event)
        self._update_ring()

    def _update_ring(self) -> None:
        card = self.card_for_row(self._current)
        if card is None or not self.hasFocus():
            self._ring.hide()
            return
        self._ring.setGeometry(card.geometry().adjusted(-2, -2, 1, 1))
        self._ring.show()
        self._ring.raise_()
