"""Windows global hotkey that brings the window forward.

Registration uses the Win32 hotkey table, so it works while the window is
hidden in the tray. On other platforms, or when the combination is already
taken by another program, `register` reports the reason and the app keeps
working without a shortcut.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
HOTKEY_ID = 0xB17

_MODIFIERS = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "meta": MOD_WIN,
    "super": MOD_WIN,
}

_VIRTUAL_KEYS = {f"f{number}": 0x70 + number - 1 for number in range(1, 25)}


def parse_sequence(text: str) -> tuple[int, int]:
    """Translate 'Ctrl+Alt+D' into (modifier flags, virtual key)."""
    parts = [part.strip().lower() for part in str(text or "").split("+") if part.strip()]
    if not parts:
        raise ValueError("快捷键为空")
    modifiers = 0
    key = 0
    for part in parts:
        if part in _MODIFIERS:
            modifiers |= _MODIFIERS[part]
        elif len(part) == 1 and (part.isalpha() or part.isdigit()):
            key = ord(part.upper())
        elif part in _VIRTUAL_KEYS:
            key = _VIRTUAL_KEYS[part]
        else:
            raise ValueError(f"无法识别的按键：{part}")
    if not key:
        raise ValueError("快捷键需要包含一个字母、数字或功能键")
    if not modifiers:
        raise ValueError("快捷键需要包含 Ctrl、Alt、Shift 或 Win")
    return modifiers | MOD_NOREPEAT, key


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):
        try:
            if bytes(event_type) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    self.callback()
        except (TypeError, ValueError, OSError):
            return False, 0
        return False, 0


class GlobalHotkey(QObject):
    activated = Signal()

    def __init__(self, sequence: str = "Ctrl+Alt+D", parent=None):
        super().__init__(parent)
        self.sequence = sequence
        self.registered = False
        self.error = ""
        self._filter = None
        self._app = None

    @staticmethod
    def supported() -> bool:
        return sys.platform.startswith("win")

    def register(self, sequence: str | None = None) -> bool:
        from PySide6.QtWidgets import QApplication

        if sequence is not None:
            self.sequence = sequence
        self.unregister()
        if not self.supported():
            self.error = "全局快捷键仅支持 Windows"
            return False
        try:
            modifiers, key = parse_sequence(self.sequence)
        except ValueError as error:
            self.error = str(error)
            return False
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, HOTKEY_ID, modifiers, key):
            self.error = "快捷键已被其他程序占用，请换一个组合"
            return False
        self.registered = True
        self.error = ""
        self._app = QApplication.instance()
        if self._app is not None:
            self._filter = _Filter(self.activated.emit)
            self._app.installNativeEventFilter(self._filter)
        return True

    def unregister(self) -> None:
        if self.registered and self.supported():
            try:
                ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_ID)
            except OSError:
                pass
        self.registered = False
        if self._filter is not None and self._app is not None:
            try:
                self._app.removeNativeEventFilter(self._filter)
            except (RuntimeError, TypeError):
                pass
        self._filter = None
        self._app = None
