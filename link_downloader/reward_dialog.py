"""Optional local support image. No browser, payment API, or remote content."""
from pathlib import Path

from PySide6.QtCore import Qt, QBuffer, QIODevice
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout

FOLDER = Path(__file__).resolve().parent
EXTENSIONS = ("png", "jpg", "jpeg", "webp")
MAX_BYTES = 4 * 1024 * 1024


def load_code(folder=None):
    root = FOLDER if folder is None else Path(folder)
    try:
        choices = [root / ("reward-code." + ext) for ext in EXTENSIONS]
        files = [p for p in choices if p.is_file()]
        if len(files) != 1 or files[0].is_symlink():
            return None
        path = files[0]
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if not raw or len(raw) > MAX_BYTES:
            return None
        buf = QBuffer()
        buf.setData(raw)
        if not buf.open(QIODevice.OpenModeFlag.ReadOnly):
            return None
        fmt = path.suffix[1:].replace("jpg", "jpeg").encode("ascii")
        reader = QImageReader(buf, fmt)
        reader.setAutoDetectImageFormat(False)
        reader.setAutoTransform(True)
        size = reader.size()
        if min(size.width(), size.height()) < 96 or max(size.width(), size.height()) > 4096:
            return None
        if reader.imageCount() != 1:
            return None
        image = reader.read()
        return None if image.isNull() else QPixmap.fromImage(image)
    except (OSError, ValueError):
        return None


class RewardDialog(QDialog):
    def __init__(self, code, parent=None):
        super().__init__(parent)
        self.setWindowTitle("赞赏作者")
        self.code = code
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20,18,20,16)
        layout.setSpacing(10)
        title = QLabel("感谢你的支持")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        subtitle = QLabel("赞赏完全自愿，不影响任何下载功能。")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)
        self.picture = QLabel()
        self.picture.setAccessibleName("作者赞赏码")
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setStyleSheet("background: white; border-radius: 10px;")
        self.picture.setMinimumSize(160,160)
        self.picture.setSizePolicy(QSizePolicy.Policy.Ignored,
                                   QSizePolicy.Policy.Ignored)
        layout.addWidget(self.picture,1)
        tip = QLabel("请用手机扫码，并在付款前核对收款人。")
        tip.setWordWrap(True)
        layout.addWidget(tip)
        row = QHBoxLayout()
        self.zoom = QPushButton("放大查看")
        self.zoom.clicked.connect(self.toggle_zoom)
        row.addWidget(self.zoom)
        row.addStretch()
        close = QPushButton("关闭")
        close.setDefault(True)
        close.clicked.connect(self.reject)
        row.addWidget(close)
        layout.addLayout(row)
        self.resize(410,550)

    def toggle_zoom(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.zoom.setText("还原" if self.isMaximized() else "放大查看")
        ratio = self.devicePixelRatioF()
        pix = self.code.scaled(max(1,int((self.picture.width()-24)*ratio)),
                               max(1,int((self.picture.height()-24)*ratio)),
                               Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
        pix.setDevicePixelRatio(ratio)
        self.picture.setPixmap(pix)
