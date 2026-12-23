"""The Bilibili QR login dialog and its Qt-side polling controller.

The dialog only displays what the controller reports.  The controller owns one
:class:`~link_downloader.bilibili_login.QrLoginClient` per attempt, polls it
from a thread pool so the Qt event loop never blocks, and saves the session
only after a confirmed success.  Closing the dialog or clicking the local exit
invalidates every response that is still in flight, so a late confirmation can
never resurrect a cleared login.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .bilibili_login import (
    ERROR,
    EXPIRED,
    SCANNED,
    SUCCESS,
    WAITING,
    QrLoginClient,
    QrLoginError,
    QrUrl,
    SessionStore,
    SessionStoreError,
    session_is_valid,
)

try:  # a local, pure-Python encoder; the address is never sent anywhere
    import qrcode
except Exception:  # noqa: BLE001 - the dialog reports it instead of crashing
    qrcode = None


_TEXT = {
    WAITING: "等待扫码：请用哔哩哔哩手机客户端扫描二维码。",
    SCANNED: "已扫码，请在手机上确认登录。",
    EXPIRED: "二维码已过期，请重新扫码。",
    ERROR: "登录失败，请重试。",
    SUCCESS: "已登录 B 站。",
}
_IDLE = "未登录 B 站，点击“获取二维码”开始登录。"
_GENERATING = "正在获取二维码…"
_LOGGED_OUT = "已退出 B 站登录。"


def _error_text(value) -> str:
    if isinstance(value, (QrLoginError, SessionStoreError)):
        text = str(value)
        if "失败" in text:
            return text
        return f"登录失败：{text}" if text else _TEXT[ERROR]
    return _TEXT[ERROR]


class _TaskSignals(QObject):
    qr = Signal(int, object)
    done = Signal(int, str, object)


class _Task(QRunnable):
    def __init__(self, signals: _TaskSignals, epoch: int, kind: str, work):
        super().__init__()
        self.signals = signals
        self.epoch = epoch
        self.kind = kind
        self.work = work

    def run(self):
        def report(value):
            try:
                self.signals.qr.emit(self.epoch, value)
            except RuntimeError:
                pass

        try:
            result = self.work(report)
        except Exception as error:  # noqa: BLE001 - reported as a fixed message
            result = error
        try:
            self.signals.done.emit(self.epoch, self.kind, result)
        except RuntimeError:
            # The dialog was destroyed while the request was in flight.
            pass


class QrLoginController(QObject):
    """Qt-friendly, non-blocking driver for one QR login attempt."""

    state_changed = Signal(str, str)
    qr_ready = Signal(str)
    qr_cleared = Signal()
    logged_in_changed = Signal(bool)
    busy_changed = Signal(bool)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        client: QrLoginClient | None = None,
        client_factory: Callable[[], QrLoginClient] | None = None,
        store: SessionStore | None = None,
        poll_interval_ms: int = 1500,
    ):
        super().__init__(parent)
        # ``client`` is the compatibility entry for an explicitly injected
        # client (the offline fixture).  Production has neither, so each
        # start builds its own client through ``_make_client``.
        self.client = client
        self._injected_client = client
        self._client_factory = client_factory
        self.store = store if store is not None else SessionStore()
        self.poll_interval_ms = poll_interval_ms
        self._timer = QTimer(self)
        self._timer.setInterval(poll_interval_ms)
        self._timer.timeout.connect(self._poll_tick)
        self._signals = _TaskSignals(self)
        self._signals.done.connect(self._task_done)
        self._signals.qr.connect(self._qr_available)
        self._epoch = 0
        self._closed = False
        self._busy = False
        self._polling = False
        self._challenge = False
        self._attempt: QrLoginClient | None = None
        self._retired: list[QrLoginClient] = []
        self.state = "idle"
        self.logged_in = False

    def open(self):
        """Show the current local state and start a code only when needed."""
        if self._closed:
            return
        status = self._local_status()
        if status == "valid":
            self._set_logged_in(True)
            self._emit(SUCCESS, _TEXT[SUCCESS])
            return
        self._set_logged_in(False)
        if status == "expired":
            self._emit(EXPIRED, "登录信息已过期，请重新扫码。")
            return
        self.start()

    def _local_status(self) -> str:
        """Prefer ``SessionStore.status``; any contract store still works."""
        status = getattr(self.store, "status", None)
        if callable(status):
            try:
                return str(status())
            except SessionStoreError:
                return "missing"
        try:
            return "valid" if self.store.load() is not None else "missing"
        except SessionStoreError:
            return "missing"

    def start(self):
        """Request a fresh QR code (also used by the retry button)."""
        if self._closed:
            return
        self._epoch += 1
        epoch = self._epoch
        self._stop_timer()
        self._challenge = False
        self._polling = False
        self._set_busy(True)
        self._emit(WAITING, _GENERATING)
        try:
            client = self._begin_attempt()
        except Exception:  # noqa: BLE001 - a factory failure must stay offline
            # No client means no request: end with a fixed, redacted message
            # instead of silently falling back to a real network client.
            self._polling = False
            self._set_busy(False)
            self.qr_cleared.emit()
            self.state = ERROR
            self.state_changed.emit(ERROR, _TEXT[ERROR])
            return
        self._polling = True

        def first_wait(report):
            # Generate and the first poll run together off the Qt thread, so a
            # caller that is not draining events still gets a live challenge.
            # The closure holds this attempt's client: a later attempt can
            # neither redirect these calls nor mix its cookies in.
            url = client.generate()
            report(url)
            return client.poll()

        self._submit(epoch, "start", first_wait)

    def logout(self):
        """Local exit: clear the saved session and invalidate any callback."""
        if self._closed:
            return
        self._epoch += 1
        self._stop_timer()
        self._challenge = False
        self._polling = False
        self._set_busy(False)
        self._retire_attempt()
        try:
            self.store.clear()
        except SessionStoreError as error:
            self._set_logged_in(False)
            self._emit(ERROR, str(error))
            return
        self._set_logged_in(False)
        self.qr_cleared.emit()
        self.state = "missing"
        self.state_changed.emit("missing", _LOGGED_OUT)

    def shutdown(self):
        """The dialog/window is going away: late answers must stay stale."""
        self._closed = True
        self._epoch += 1
        self._stop_timer()
        self._challenge = False
        self._polling = False
        self._retire_attempt()
        closed: list[QrLoginClient] = []
        for client in [self.client, *self._retired]:
            if client is None or any(item is client for item in closed):
                continue
            closed.append(client)
            try:
                client.close()
            except Exception:  # noqa: BLE001 - closing must not fail the UI
                pass
        self._retired = []

    def _submit(self, epoch: int, kind: str, work):
        pool = QThreadPool.globalInstance()
        pool.start(_Task(self._signals, epoch, kind, work))

    def _begin_attempt(self) -> QrLoginClient:
        """Return the client for a new attempt, isolating it from the last one."""
        previous = self.client
        if previous is not None:
            # A superseded attempt is stale even when the new one cannot
            # start, so its late answers can never be taken as current.
            self._invalidate(previous)
        client = self._make_client(previous)
        self.client = client
        self._attempt = client
        if previous is not None and previous is not client:
            self._retire(previous)
        return client

    def _make_client(self, current: QrLoginClient | None) -> QrLoginClient:
        if self._client_factory is not None:
            # Exactly one factory call per start; a failure propagates so the
            # caller never substitutes a real network client.
            return self._client_factory()
        if current is None:
            return QrLoginClient()
        if current is self._injected_client and current is not self._attempt:
            # The single-client compatibility entry is adopted exactly once,
            # only for a caller that injected it deliberately.
            return current
        fork = getattr(current, "fork", None)
        if callable(fork):
            return fork()
        return current

    def _retire_attempt(self) -> None:
        client, self._attempt = self._attempt, None
        if client is not None:
            self._retire(client)

    def _retire(self, client: QrLoginClient) -> None:
        """Cancel a superseded client; its transport closes with the dialog."""
        self._invalidate(client)
        if not any(item is client for item in self._retired):
            self._retired.append(client)

    @staticmethod
    def _invalidate(client: QrLoginClient | None) -> None:
        cancel = getattr(client, "cancel", None) if client is not None else None
        if callable(cancel):
            try:
                cancel()
            except Exception:  # noqa: BLE001 - a foreign client may not cancel
                pass

    def _task_done(self, epoch: int, kind: str, result):
        if self._closed or epoch != self._epoch:
            return
        if kind == "start":
            self._polling = False
            self._set_busy(False)
            if isinstance(result, Exception):
                self.state = ERROR
                self.state_changed.emit(ERROR, _error_text(result))
                return
            self._poll_done(result)
        elif kind == "poll":
            self._polling = False
            self._poll_done(result)

    def _qr_available(self, epoch: int, url):
        if self._closed or epoch != self._epoch:
            return
        if not isinstance(url, QrUrl):
            return
        self._challenge = True
        self._set_busy(False)
        self.qr_ready.emit(str(url))
        if self.state not in (SUCCESS, ERROR, EXPIRED):
            self.state = WAITING
            self.state_changed.emit(WAITING, _TEXT[WAITING])

    def _poll_tick(self):
        if self._closed or not self._challenge or self._busy or self._polling:
            return
        client = self._attempt
        if client is None:
            return
        self._polling = True
        self._submit(self._epoch, "poll", lambda report: client.poll())

    def _poll_done(self, status):
        if status is None:
            return
        state = getattr(status, "state", "")
        if state in (WAITING, SCANNED):
            self.state = state
            self.state_changed.emit(state, _TEXT[state])
            if self._challenge and not self._timer.isActive():
                self._timer.start()
            return
        self._stop_timer()
        self._challenge = False
        if state == EXPIRED:
            self.state = EXPIRED
            self.qr_cleared.emit()
            self.state_changed.emit(EXPIRED, _TEXT[EXPIRED])
            return
        if state == SUCCESS:
            client = self._attempt if self._attempt is not None else self.client
            take = getattr(client, "take_session", None)
            session = take() if callable(take) else None
            if session is None or not session_is_valid(session):
                self.state = ERROR
                self.qr_cleared.emit()
                self.state_changed.emit(ERROR, _TEXT[ERROR])
                return
            try:
                self.store.save(session)
            except SessionStoreError as error:
                self._set_logged_in(False)
                self.state = ERROR
                self.qr_cleared.emit()
                self.state_changed.emit(ERROR, _error_text(error))
                return
            self._set_logged_in(True)
            self.state = SUCCESS
            self.qr_cleared.emit()
            self.state_changed.emit(SUCCESS, _TEXT[SUCCESS])
            return
        self.state = ERROR
        self.qr_cleared.emit()
        self.state_changed.emit(
            ERROR,
            _error_text(getattr(status, "message", "") or _TEXT[ERROR]),
        )

    def _emit(self, state: str, text: str):
        self.state = state
        self.state_changed.emit(state, text)

    def _set_busy(self, busy: bool):
        if self._busy != busy:
            self._busy = busy
            self.busy_changed.emit(busy)

    def _set_logged_in(self, value: bool):
        if self.logged_in != value:
            self.logged_in = value
            self.logged_in_changed.emit(value)

    def _stop_timer(self):
        if self._timer.isActive():
            self._timer.stop()


def qr_pixmap(url: str, *, size: int = 240) -> QPixmap:
    """Render the QR address locally; no image or address leaves the process."""
    if qrcode is None:
        raise RuntimeError("缺少本地二维码生成组件。")
    code = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=1,
        border=4,
    )
    code.add_data(url)
    code.make(fit=True)
    matrix = code.get_matrix()
    modules = len(matrix)
    image = QImage(modules, modules, QImage.Format.Format_Grayscale8)
    image.fill(255)
    black = QColor(0, 0, 0).rgb()
    white = QColor(255, 255, 255).rgb()
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            image.setPixel(x, y, black if dark else white)
    scale = max(1, size // modules)
    scaled = image.scaled(
        modules * scale,
        modules * scale,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    return QPixmap.fromImage(scaled)


class BilibiliLoginDialog(QDialog):
    """Waiting / scanned / expired / failed / logged-in, with retry and exit."""

    session_state_changed = Signal(str)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        controller: QrLoginController | None = None,
        client: QrLoginClient | None = None,
        store: SessionStore | None = None,
        poll_interval_ms: int = 1500,
    ):
        super().__init__(parent)
        self.setWindowTitle("B 站登录")
        self.setModal(False)
        self.setMinimumWidth(340)
        self.controller = controller if controller is not None else QrLoginController(
            self, client=client, store=store, poll_interval_ms=poll_interval_ms
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        self.qr_label = QLabel()
        self.qr_label.setAccessibleName("B 站登录二维码")
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_label.setMinimumSize(240, 240)
        self.qr_label.setStyleSheet("background: #ffffff; border: 1px solid #dce3ed;")
        layout.addWidget(self.qr_label, 0, Qt.AlignmentFlag.AlignHCenter)

        self.status = QLabel(_IDLE)
        self.status.setObjectName("status")
        self.status.setAccessibleName("B 站登录状态")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.retry_button = QPushButton("获取二维码")
        self.logout_button = QPushButton("取消登录")
        self.close_button = QPushButton("关闭")
        buttons.addWidget(self.retry_button)
        buttons.addWidget(self.logout_button)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

        self.retry_button.clicked.connect(self.controller.start)
        self.logout_button.clicked.connect(self.controller.logout)
        self.close_button.clicked.connect(self.close)
        self.controller.state_changed.connect(self.show_state)
        self.controller.qr_ready.connect(self.show_qr)
        self.controller.qr_cleared.connect(self.clear_qr)
        self.controller.busy_changed.connect(self.show_busy)
        self.controller.logged_in_changed.connect(self.show_logged_in)
        self._qr_source = ""

    def open_login(self):
        self.show_qr_placeholder()
        self.controller.open()
        self.show()
        self.raise_()
        self.activateWindow()

    def show_state(self, state: str, text: str):
        self.status.setText(text)
        self.status.setProperty("state", "error" if state == ERROR else
                                "success" if state == SUCCESS else "")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.retry_button.setText(
            "重新登录" if self.controller.logged_in else
            "重新获取二维码" if state in (EXPIRED, ERROR, SUCCESS) else
            "获取二维码"
        )
        self.session_state_changed.emit(state)

    def show_qr(self, url: str):
        self._qr_source = url
        try:
            pixmap = qr_pixmap(url)
        except RuntimeError:
            self._qr_source = ""
            self.qr_label.setText("二维码生成失败")
            self.status.setText("无法在本地生成二维码，请重试。")
            return
        self.qr_label.setPixmap(pixmap)
        self.qr_label.setText("")

    def clear_qr(self):
        self._qr_source = ""
        self.qr_label.setPixmap(QPixmap())
        self.qr_label.setText("")

    def show_qr_placeholder(self):
        self.clear_qr()
        self.qr_label.setText("二维码将在这里显示")

    def show_busy(self, busy: bool):
        # Retry stays usable while a request is in flight: the click starts a
        # new challenge and invalidates the old one.
        self.retry_button.setEnabled(True)
        self.logout_button.setEnabled(True)

    def show_logged_in(self, logged_in: bool):
        self.logout_button.setText("退出登录" if logged_in else "取消登录")
        if logged_in:
            self.retry_button.setText("重新登录")

    def closeEvent(self, event):
        self.controller.shutdown()
        super().closeEvent(event)
