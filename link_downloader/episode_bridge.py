"""Map an episode picker snapshot to the page's validated, original entries."""
from hashlib import sha256
from importlib.util import find_spec

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPushButton, QVBoxLayout

COLLECTIONS = {"collection", "playlist", "space", "favorites", "douyin_series"}


def available():
    return find_spec("link_downloader.ui.episode_picker") is not None


def snapshot(entry, row_type):
    parts = len(entry.get("parts") or ()) > 1 and entry.get("mode") not in COLLECTIONS
    if not parts and entry.get("mode") not in COLLECTIONS:
        return (), {}, ()
    records = entry["parts" if parts else "collection"]
    states = entry.get("part_states" if parts else "entry_states") or {}
    checked = entry.get("checked_pages" if parts else "checked_indexes") or set()
    rows, numbers, initial = [], {}, []
    for record in records:
        number = record["page" if parts else "index"]
        # Never pass a share URL, access code or task record to the widget.
        uid = sha256(f"{entry.get('mode')}:{number}:{record['url']}".encode()).hexdigest()
        disabled = states.get(number) == "done"
        rows.append(row_type(uid=uid, number=number, title=record["title"],
                             duration_ms=record.get("duration_ms"), size_bytes=record.get("size_bytes"),
                             reason="已加入队列" if disabled else ""))
        if not disabled:
            numbers[uid] = number
            if number in checked:
                initial.append(uid)
    return tuple(rows), numbers, tuple(initial)


class SelectionDialog(QDialog):
    def keyPressEvent(self, event):
        # A QLineEdit emits returnPressed and propagates Return to QDialog.
        # Never let QDialogButtonBox also commit the selection on this key.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            if isinstance(self.focusWidget(), QPushButton):
                self.focusWidget().click()
            return
        super().keyPressEvent(event)


def choose(page):
    from .ui.episode_picker import EpisodeRow, EpisodePicker
    entry = page.selected_entry()
    if not entry or entry["status"] != "ready":
        return
    rows, numbers, checked = snapshot(entry, EpisodeRow)
    if not rows:
        return
    dialog = SelectionDialog(page)
    dialog.setWindowTitle("筛选与选集")
    dialog.resize(880, 520)
    layout = QVBoxLayout(dialog)
    picker = EpisodePicker(parent=dialog)
    palette = getattr(page.window(), "palette", None)
    if hasattr(palette, "accent") and hasattr(picker, "refresh"):
        picker.refresh(palette)
    picker.set_rows(rows, checked=checked)
    layout.addWidget(picker)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText("应用选择")
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    # Return applies the range only. Confirm the modal through its explicit action.
    for button in dialog.findChildren(QPushButton):
        button.setAutoDefault(False)
        button.setDefault(False)
    try:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if (page.selected_entry() is not entry or entry["status"] != "ready"
                or snapshot(entry, EpisodeRow)[1] != numbers):
            page.set_notice("列表已变化，请重新选集。", error=True)
            return
        selected = {numbers[uid] for uid in picker.checked_ids() if uid in numbers}
        if entry.get("mode") in COLLECTIONS:
            entry["checked_indexes"] = selected
            page.fill_collection(entry)
        else:
            entry["checked_pages"] = selected
            page.fill_parts(entry)
    finally:
        dialog.deleteLater()
