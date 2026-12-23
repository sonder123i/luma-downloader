"""Interactive login and verification prompts for the cloud drives."""

import base64
import binascii

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QVBoxLayout

from .pan_engine import PROVIDERS, error_text


def plain_label(text=""):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def decode_image(encoded):
    pixmap = QPixmap()
    if isinstance(encoded, str) and len(encoded) < 2_000_000:
        try:
            data = base64.b64decode(encoded.split(",", 1)[-1], validate=True)
        except (ValueError, binascii.Error):
            return pixmap
        pixmap.loadFromData(data)
    return pixmap


class LoginDialog(QDialog):
    logged_in = Signal(dict)

    def __init__(self, engine, provider, parent):
        super().__init__(parent)
        self.setWindowTitle(f"{PROVIDERS[provider]}扫码登录")
        self.setMinimumWidth(350)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.engine = engine
        self.provider = provider
        self.request_id = 0
        self.qr_id = ""
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.poll)
        self.finished.connect(self.stop_polling)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        self.instruction = plain_label()
        layout.addWidget(self.instruction)
        self.image = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.image.setMinimumHeight(256)
        self.image.setAccessibleName("网盘登录二维码")
        layout.addWidget(self.image)
        self.status = plain_label()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.refresh = buttons.addButton("换一张二维码", QDialogButtonBox.ButtonRole.ActionRole)
        self.refresh.clicked.connect(self.generate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def stop_polling(self):
        self.timer.stop()
        self.engine.cancel(self.request_id)
        self.request_id = 0

    def generate(self):
        self.stop_polling()
        self.image.clear()
        self.instruction.clear()
        self.status.setText("正在获取二维码…")
        self.refresh.setEnabled(False)
        self.request_id = self.engine.request("startQR", {"provider": self.provider}, self.show_code)

    def show_code(self, code, error):
        self.request_id = 0
        self.refresh.setEnabled(True)
        if error or not code:
            self.status.setText("二维码获取失败，请检查网络后重试。")
            return
        image = decode_image(code.get("image"))
        self.qr_id = code.get("id", "")
        if image.isNull() or not self.qr_id:
            self.status.setText("未收到有效二维码，请重新获取。")
            return
        self.image.setPixmap(image.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio))
        if self.provider == "quark":
            self.instruction.setText("打开夸克 App，使用扫一扫并在手机上确认登录。")
        elif self.provider == "pan123":
            self.instruction.setText(
                "打开 123云盘 App 或使用微信扫一扫，并在手机上确认登录。"
            )
        else:
            self.instruction.setText("打开百度网盘 App，使用首页的扫码功能并确认登录。")
        self.status.setText("等待扫码…")
        self.timer.start(500)

    def poll(self):
        self.request_id = self.engine.request(
            "pollQR", {"provider": self.provider, "qrId": self.qr_id}, self.poll_result
        )

    def poll_result(self, result, error):
        self.request_id = 0
        state = (result or {}).get("state")
        if error:
            self.status.setText(error_text(error, "暂时无法确认扫码结果，请重新获取二维码。"))
        elif state == "confirmed" and (account := result.get("account")):
            self.logged_in.emit(account)
            self.accept()
        elif state in {"waiting", "scanned"}:
            self.status.setText("已扫码，请在手机上确认。" if state == "scanned" else "等待扫码…")
            self.timer.start(1200)
        else:
            self.image.clear()
            self.status.setText("二维码已过期，请重新获取。" if state == "expired" else "登录未完成，请重新获取二维码。")


class CaptchaDialog(QDialog):
    def __init__(self, challenge, parent):
        super().__init__(parent)
        self.setWindowTitle("网盘验证码")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(self)
        layout.addWidget(plain_label("请输入网盘返回的图片验证码。"))
        image = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        image.setPixmap(decode_image(challenge.get("image")))
        layout.addWidget(image)
        self.code = QLineEdit()
        self.code.setMaxLength(32)
        self.code.setAccessibleName("验证码")
        layout.addWidget(self.code)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        confirm = buttons.button(QDialogButtonBox.StandardButton.Ok)
        confirm.setEnabled(False)
        self.code.textChanged.connect(lambda text: confirm.setEnabled(bool(text.strip())))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
