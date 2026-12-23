"""First-run guide shown once per installation."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from .brand import DISPLAY_NAME, app_icon
from .ui.components import Card
from .ui.icons import icon
from .ui.theme import LIGHT

STEPS = (
    ("link", "粘贴链接", "每行一条，视频和网盘链接可以混在一起；识别后逐条显示结果。"),
    ("download", "选择保存位置", "解析成功后选择清晰度或网盘文件，任务会进入统一下载队列。"),
    ("tray", "留在托盘", "关闭窗口时缩到托盘继续下载，完成后弹出桌面通知。"),
)


class OnboardingDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"欢迎使用 {DISPLAY_NAME}")
        self.setMinimumWidth(540)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)

        hero = QFrame()
        hero.setObjectName("heroBanner")
        hero_row = QHBoxLayout(hero)
        hero_row.setContentsMargins(16, 14, 16, 14)
        hero_row.setSpacing(12)
        emblem = QLabel()
        emblem.setObjectName("brandEmblem")
        emblem.setAlignment(Qt.AlignmentFlag.AlignCenter)
        emblem.setFixedSize(40, 40)
        emblem.setPixmap(app_icon().pixmap(40, 40))
        hero_row.addWidget(emblem)
        hero_text = QVBoxLayout()
        hero_text.setSpacing(2)
        title = QLabel(f"欢迎使用 {DISPLAY_NAME}")
        title.setObjectName("pageTitle")
        subtitle = QLabel("三步开始，之后随时可以在设置中心调整。")
        subtitle.setObjectName("pageSubtitle")
        hero_text.addWidget(title)
        hero_text.addWidget(subtitle)
        hero_row.addLayout(hero_text, 1)
        layout.addWidget(hero)

        for glyph, heading, body in STEPS:
            card = Card(padding=14, spacing=4)
            card_row = QHBoxLayout()
            card_row.setContentsMargins(0, 0, 0, 0)
            card_row.setSpacing(12)
            mark = QLabel()
            mark.setObjectName("brandEmblem")
            mark.setFixedSize(34, 34)
            mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
            mark.setPixmap(icon(glyph, LIGHT.accent, 18).pixmap(18, 18))
            text = QVBoxLayout()
            text.setSpacing(2)
            head = QLabel(heading)
            head.setObjectName("sectionTitle")
            detail = QLabel(body)
            detail.setObjectName("hint")
            detail.setWordWrap(True)
            text.addWidget(head)
            text.addWidget(detail)
            card_row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
            card_row.addLayout(text, 1)
            card.add_layout(card_row)
            layout.addWidget(card)

        self.hide_next = QCheckBox("以后启动时不再显示")
        self.hide_next.setAccessibleName("不再显示首次引导")
        layout.addWidget(self.hide_next)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.skip_button = QPushButton("跳过")
        self.skip_button.setObjectName("ghost")
        self.start_button = QPushButton("开始使用")
        self.start_button.setObjectName("primary")
        buttons.addWidget(self.skip_button)
        buttons.addWidget(self.start_button)
        layout.addLayout(buttons)

        self.skip_button.clicked.connect(self.accept)
        self.start_button.clicked.connect(self.accept)
