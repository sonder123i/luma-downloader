"""About box with the version and the third-party components in use."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QTextBrowser,
    QPushButton,
    QHBoxLayout,
    QVBoxLayout,
)

from .brand import DISPLAY_NAME, TAGLINE

VERSION = "0.0.0"

COMPONENTS = (
    ("PySide6 (Qt 6)", "LGPL-3.0", "窗口、控件与绘制"),
    ("yt-dlp", "Unlicense", "站点解析与视频下载"),
    ("FFmpeg / FFprobe", "LGPL / GPL", "合并、转码与探测"),
    ("Deno", "MIT", "网页媒体解析运行时"),
    ("pan-engine", "见随包许可文件", "网盘协议与传输"),
)

NOTICE = (
    "本程序按现状提供，用于下载你有权访问的内容。"
    "第三方组件的版权归各自作者所有，完整许可文本随发行包提供。"
)


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"关于 {DISPLAY_NAME}")
        self.setMinimumSize(460, 420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)
        title = QLabel(DISPLAY_NAME)
        title.setObjectName("pageTitle")
        version_pill = QLabel(f"v{VERSION}")
        version_pill.setObjectName("headerBadge")
        title_row.addWidget(title)
        title_row.addWidget(version_pill)
        title_row.addStretch(1)
        subtitle = QLabel(TAGLINE)
        subtitle.setObjectName("pageSubtitle")
        layout.addLayout(title_row)
        layout.addWidget(subtitle)

        self.body = QTextBrowser()
        self.body.setOpenExternalLinks(False)
        self.body.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.body.setAccessibleName("第三方组件声明")
        rows = "".join(
            f"<tr><td style='padding:3px 10px 3px 0'>{name}</td>"
            f"<td style='padding:3px 10px 3px 0'>{license_name}</td>"
            f"<td style='padding:3px 0'>{purpose}</td></tr>"
            for name, license_name, purpose in COMPONENTS
        )
        self.body.setHtml(
            "<p style='line-height:1.5'>一个把视频与网盘链接放进同一队列的桌面下载工具。</p>"
            "<p><b>第三方组件</b></p>"
            f"<table cellspacing='0'>{rows}</table>"
            f"<p style='margin-top:10px'>{NOTICE}</p>"
        )
        layout.addWidget(self.body, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        from .reward_dialog import load_code, RewardDialog
        row = QHBoxLayout()
        code = load_code()
        if code is not None:
            self.reward_button = QPushButton("赞赏作者")
            self.reward_button.setAutoDefault(False)
            def show_reward():
                dialog = RewardDialog(code, self)
                try:
                    dialog.exec()
                finally:
                    dialog.deleteLater()
            self.reward_button.clicked.connect(show_reward)
            row.addWidget(self.reward_button)
        row.addStretch()
        row.addWidget(buttons)
        layout.addLayout(row)
