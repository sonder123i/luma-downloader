"""A snapshot of an already decoded preview. No network or queue access."""
from PySide6.QtCore import Qt, QIODevice, QSaveFile
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout,
                               QLabel, QPlainTextEdit, QPushButton, QVBoxLayout)
from .result_tools import detail_text
from .ui.media_card_format import format_duration, format_size


def save_png(image, path):
    stream = QSaveFile(path)
    if not stream.open(QIODevice.OpenModeFlag.WriteOnly):
        return False
    if not image.save(stream, "PNG"):
        stream.cancelWriting()
        return False
    return stream.commit()


class ResultDialog(QDialog):
    def __init__(self, parent, item, image):
        super().__init__(parent)
        self.setWindowTitle("媒体详情")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(580, 500 if image is not None else 300)
        layout = QVBoxLayout(self)
        self.image = image
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if self.image is not None:
            pixmap = QPixmap.fromImage(image)
            self.picture.setPixmap(pixmap.scaled(
                520, 240, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        layout.addWidget(self.picture)
        self.details = detail_text(item, format_duration(item.duration_ms),
                                   format_size(item.size_bytes, item.estimated))
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(self.details)
        layout.addWidget(text, 1)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setText(
            f"预览图 {image.width()} × {image.height()}，需要原图请使用「仅封面」下载。"
            if image is not None else "当前没有可用的封面预览。")
        layout.addWidget(self.note)
        row = QHBoxLayout()
        layout.addLayout(row)
        for label, handler in (("复制详情", self.copy_details), ("复制预览图", self.copy_image),
                               ("保存预览图", self.save_image), ("关闭", self.close)):
            button = QPushButton(label)
            button.clicked.connect(handler)
            button.setEnabled(image is not None or label in ("复制详情", "关闭"))
            row.addWidget(button)

    def copy_details(self):
        QApplication.clipboard().setText(self.details)
        self.note.setText("已复制详情。")

    def copy_image(self):
        QApplication.clipboard().setImage(self.image)
        self.note.setText("已复制预览图。")

    def save_image(self):
        path, _ = QFileDialog.getSaveFileName(self, "保存预览图", "封面预览.png", "PNG (*.png)")
        if not path:
            return
        if not path.lower().endswith(".png"):
            self.note.setText("请使用 .png 扩展名。")
            return
        self.note.setText("已保存预览图。" if save_png(self.image, path)
                          else "保存失败，请检查目录权限和可用空间。")
