"""Zero-dependency native Windows 11 single-row integrated title bar helper.

Subclasses the window's ``WndProc`` synchronously via ``SetWindowLongPtrW``
(the exact Win32 mechanism used by QWindowKit, Electron and VS Code) because
``QAbstractNativeEventFilter`` only sees queued messages and misses synchronous
``WM_NCCALCSIZE`` calls.

Preserves native Windows 11 drop shadows, rounded corners, 8-direction resize
edges, animations, Alt+Space system menu and Snap Layouts when hovering the
custom maximize button (``HTMAXBUTTON``).

Safely no-ops on non-Windows platforms, under ``QT_QPA_PLATFORM=offscreen``,
or when ``LUMA_NATIVE_TITLEBAR=1``.
"""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtGui import QWindow

WM_DESTROY = 0x0002
WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCMOUSEMOVE = 0x00A0
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_NCMOUSELEAVE = 0x02A2

HTMINBUTTON = 8
HTMAXBUTTON = 9
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17
HTCLOSE = 20

SM_CXSIZEFRAME = 32
SM_CYSIZEFRAME = 33
SM_CXPADDEDBORDER = 92

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

GWL_STYLE = -16
GWLP_WNDPROC = -4
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_COLOR_NONE = 0xFFFFFFFE
DWMWCP_ROUND = 2

if sys.platform == "win32":
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    _user32 = ctypes.windll.user32
    _user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.CallWindowProcW.restype = LRESULT
    _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    _user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongPtrW.restype = ctypes.c_void_p
    _user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.DefWindowProcW.restype = LRESULT


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [("rgrc", _RECT * 3), ("lppos", ctypes.c_void_p)]


def _supported() -> bool:
    return (
        sys.platform == "win32"
        and os.environ.get("QT_QPA_PLATFORM", "windows").lower() != "offscreen"
        and os.environ.get("LUMA_NATIVE_TITLEBAR", "") != "1"
    )


class WinFrameController(QObject):
    """QML-facing state bridge for the integrated single-row caption controls."""

    activeChanged = Signal()
    maximizedChanged = Signal()
    hoveredButtonChanged = Signal()

    def __init__(self, window: QWindow | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._window = window
        self._hwnd = 0
        self._active = False
        self._maximized = False
        self._hovered = ""
        self._pressed = ""
        self._rects: dict[str, tuple[float, float, float, float]] = {}
        self._old_wndproc: int = 0
        self._new_wndproc = None  # Keep strong reference to prevent GC!

    @Property(bool, notify=activeChanged)
    def active(self) -> bool:
        return self._active

    @Property(bool, notify=maximizedChanged)
    def maximized(self) -> bool:
        return self._maximized

    @Property(str, notify=hoveredButtonChanged)
    def hoveredButton(self) -> str:
        return self._hovered

    def _set_hovered(self, name: str) -> None:
        if self._hovered != name:
            self._hovered = name
            self.hoveredButtonChanged.emit()

    def _sync_maximized(self) -> None:
        if not self._window:
            return
        z = bool(self._window.windowState() & Qt.WindowState.WindowMaximized)
        if z != self._maximized:
            self._maximized = z
            self.maximizedChanged.emit()

    @Slot(float, float, float, float, float, float, float, float, float, float, float, float)
    def setCaptionRects(
        self,
        min_x: float, min_y: float, min_w: float, min_h: float,
        max_x: float, max_y: float, max_w: float, max_h: float,
        cls_x: float, cls_y: float, cls_w: float, cls_h: float,
    ) -> None:
        self._rects = {
            "min": (min_x, min_y, min_x + min_w, min_y + min_h),
            "max": (max_x, max_y, max_x + max_w, max_y + max_h),
            "close": (cls_x, cls_y, cls_x + cls_w, cls_y + cls_h),
        }

    @Slot()
    def minimizeWindow(self) -> None:
        if self._window:
            self._window.showMinimized()

    @Slot()
    def toggleMaximize(self) -> None:
        if not self._window:
            return
        if self._is_zoomed():
            self._window.showNormal()
        else:
            self._window.showMaximized()

    @Slot()
    def closeWindow(self) -> None:
        if self._window:
            self._window.close()

    def _is_zoomed(self) -> bool:
        if sys.platform != "win32" or not self._hwnd:
            return False
        try:
            return bool(_user32.IsZoomed(self._hwnd))
        except Exception:
            return False

    def _handle_wndproc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_NCCALCSIZE and wparam == 1:
            try:
                if _user32.IsZoomed(hwnd):
                    try:
                        dpi = int(_user32.GetDpiForWindow(hwnd) or 96)
                        pad_x = int(_user32.GetSystemMetricsForDpi(SM_CXSIZEFRAME, dpi)) + int(
                            _user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi)
                        )
                        pad_y = int(_user32.GetSystemMetricsForDpi(SM_CYSIZEFRAME, dpi)) + int(
                            _user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi)
                        )
                    except Exception:
                        pad_x = int(_user32.GetSystemMetrics(SM_CXSIZEFRAME)) + int(
                            _user32.GetSystemMetrics(SM_CXPADDEDBORDER)
                        )
                        pad_y = int(_user32.GetSystemMetrics(SM_CYSIZEFRAME)) + int(
                            _user32.GetSystemMetrics(SM_CXPADDEDBORDER)
                        )
                    params = ctypes.cast(lparam, ctypes.POINTER(_NCCALCSIZE_PARAMS)).contents
                    params.rgrc[0].left += pad_x
                    params.rgrc[0].top += pad_y
                    params.rgrc[0].right -= pad_x
                    params.rgrc[0].bottom -= pad_y
            except Exception:
                pass
            return 0

        if msg == WM_NCHITTEST:
            sx = ctypes.c_short(lparam & 0xFFFF).value
            sy = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            ht = self._hit_test(sx, sy)
            if ht is not None:
                if ht == HTMINBUTTON:
                    self._set_hovered("min")
                elif ht == HTMAXBUTTON:
                    self._set_hovered("max")
                elif ht == HTCLOSE:
                    self._set_hovered("close")
                else:
                    self._set_hovered("")
                return ht
            if self._hovered:
                self._set_hovered("")
            return _user32.CallWindowProcW(self._old_wndproc, hwnd, msg, wparam, lparam)

        if msg == WM_NCMOUSEMOVE:
            if wparam == HTMINBUTTON:
                self._set_hovered("min")
            elif wparam == HTMAXBUTTON:
                self._set_hovered("max")
            elif wparam == HTCLOSE:
                self._set_hovered("close")
            else:
                self._set_hovered("")
            return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        if msg == WM_NCMOUSELEAVE:
            self._set_hovered("")
            self._pressed = ""
            return _user32.CallWindowProcW(self._old_wndproc, hwnd, msg, wparam, lparam)

        if msg == WM_NCLBUTTONDOWN:
            if wparam in (HTMINBUTTON, HTMAXBUTTON, HTCLOSE):
                self._pressed = {HTMINBUTTON: "min", HTMAXBUTTON: "max", HTCLOSE: "close"}[wparam]
                return 0

        if msg == WM_NCLBUTTONUP:
            if wparam in (HTMINBUTTON, HTMAXBUTTON, HTCLOSE):
                target = {HTMINBUTTON: "min", HTMAXBUTTON: "max", HTCLOSE: "close"}[wparam]
                pressed = self._pressed
                self._pressed = ""
                if pressed == target:
                    if target == "min":
                        self.minimizeWindow()
                    elif target == "max":
                        self.toggleMaximize()
                    elif target == "close":
                        self.closeWindow()
                return 0
            self._pressed = ""

        if msg == WM_DESTROY:
            old = self._old_wndproc
            self.detach()
            if old:
                return _user32.CallWindowProcW(old, hwnd, msg, wparam, lparam)

        if self._old_wndproc:
            return _user32.CallWindowProcW(self._old_wndproc, hwnd, msg, wparam, lparam)
        return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def detach(self) -> None:
        if sys.platform == "win32" and self._hwnd and self._old_wndproc:
            try:
                _user32.SetWindowLongPtrW(self._hwnd, GWLP_WNDPROC, ctypes.c_void_p(self._old_wndproc))
            except Exception:
                pass
        self._old_wndproc = 0
        self._new_wndproc = None

    def is_supported(self) -> bool:
        return _supported()

    def attach(self, app, window: QWindow, theme_tier: str = "night") -> bool:
        self._window = window
        if not _supported():
            return False
        try:
            hwnd = int(window.winId())
            if not hwnd:
                return False
            if self._hwnd == hwnd and self._old_wndproc:
                self.apply_theme(theme_tier)
                return True
            self._hwnd = hwnd
            dwmapi = ctypes.windll.dwmapi
            style = _user32.GetWindowLongW(hwnd, GWL_STYLE)
            want = WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU
            if (style & want) != want:
                _user32.SetWindowLongW(hwnd, GWL_STYLE, style | want)

            # Subclass WndProc synchronously so WM_NCCALCSIZE removes the 32px native strip!
            cb = WNDPROC(self._handle_wndproc)
            old = _user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.cast(cb, ctypes.c_void_p))
            if not old:
                return False
            self._new_wndproc = cb
            self._old_wndproc = int(old)

            margins = _MARGINS(0, 0, 1, 0)
            dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
            corner = ctypes.c_int(DWMWCP_ROUND)
            dwmapi.DwmSetWindowAttribute(
                hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner)
            )
            self.apply_theme(theme_tier)
            # Trigger synchronous WM_NCCALCSIZE immediately!
            _user32.SetWindowPos(
                hwnd, 0, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
            if not self._active:
                self._active = True
                self.activeChanged.emit()
            window.windowStateChanged.connect(lambda *_: self._sync_maximized())
            self._sync_maximized()
            return True
        except Exception:
            self.detach()
            return False

    def apply_theme(self, theme_tier: str) -> None:
        if not self._hwnd or sys.platform != "win32":
            return
        try:
            dwmapi = ctypes.windll.dwmapi
            is_day = (theme_tier == "day")
            is_contrast = (theme_tier == "contrast")
            dark = ctypes.c_int(0 if is_day else 1)
            hr = dwmapi.DwmSetWindowAttribute(
                self._hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark), ctypes.sizeof(dark)
            )
            if hr != 0:
                dwmapi.DwmSetWindowAttribute(self._hwnd, 19, ctypes.byref(dark), ctypes.sizeof(dark))
            border = ctypes.c_uint(0x00FFFFFF if is_contrast else DWMWA_COLOR_NONE)
            dwmapi.DwmSetWindowAttribute(
                self._hwnd, DWMWA_BORDER_COLOR, ctypes.byref(border), ctypes.sizeof(border)
            )
        except Exception:
            pass

    def _hit_test(self, sx: int, sy: int) -> int | None:
        if not self._hwnd or not self._window:
            return None
        rc = _RECT()
        if not _user32.GetWindowRect(self._hwnd, ctypes.byref(rc)):
            return None
        dpi = 96
        try:
            dpi = int(_user32.GetDpiForWindow(self._hwnd) or 96)
        except Exception:
            pass
        scale = max(1.0, dpi / 96.0)
        zoomed = bool(_user32.IsZoomed(self._hwnd))

        if not zoomed:
            pad = max(6, int(round(6 * scale)))
            on_l = sx < rc.left + pad
            on_r = sx >= rc.right - pad
            on_t = sy < rc.top + pad
            on_b = sy >= rc.bottom - pad
            if on_t and on_l:
                return HTTOPLEFT
            if on_t and on_r:
                return HTTOPRIGHT
            if on_b and on_l:
                return HTBOTTOMLEFT
            if on_b and on_r:
                return HTBOTTOMRIGHT
            if on_t:
                return HTTOP
            if on_b:
                return HTBOTTOM
            if on_l:
                return HTLEFT
            if on_r:
                return HTRIGHT

        frame_inset = 0
        if zoomed:
            try:
                frame_inset = int(_user32.GetSystemMetricsForDpi(SM_CXSIZEFRAME, dpi)) + int(
                    _user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi)
                )
            except Exception:
                frame_inset = int(_user32.GetSystemMetrics(SM_CXSIZEFRAME)) + int(
                    _user32.GetSystemMetrics(SM_CXPADDEDBORDER)
                )
        lx = (sx - (rc.left + frame_inset)) / scale
        ly = (sy - (rc.top + frame_inset)) / scale

        for name, code in (("min", HTMINBUTTON), ("max", HTMAXBUTTON), ("close", HTCLOSE)):
            box = self._rects.get(name)
            if box and box[0] <= lx <= box[2] and box[1] <= ly <= box[3]:
                return code
        return None
