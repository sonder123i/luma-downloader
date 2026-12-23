"""One entry for pasted video and cloud-drive links.

Paste any mix of video, Baidu and Quark links (with or without access codes).
Each line is routed to its existing parser; failures stay readable and do not
stop the remaining lines. A parsed video can be queued here, a parsed share is
handed to the cloud page for file selection.
"""

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit

from PySide6.QtCore import QStandardPaths, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QInputDialog,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import bilibili, bilibili_collection, bilibili_favorites, bilibili_space, clip_download, domestic_short_links, douyin_gallery, instagram_gallery, kuaishou_gallery, subtitle_download, web_media, x_gallery, xiaohongshu_gallery, youtube_playlist
from .bilibili_login_page import BilibiliLoginDialog
from .batch_quality import LIMITS, limit_options
from . import douyin_series, live_capture, domestic_share, gallery_batch, bili_batch
from dataclasses import replace as replace_candidate
from . import episode_bridge, gallery_bridge, nested_parts
from .download_job import DownloadJob
from . import output_plan, comment_export, video_output, danmaku_ass, source_choice, queue_privacy
from .preview_service import PreviewService, presentation
from .media_binding import BoundCard, set_thumbnail, with_quality
from .import_links import collect_dropped, read_qr_links
from .result_tools import corrected_candidate, recovery
from .history_bridge import reopen_url_for
from .youtube_login_page import YouTubeLoginDialog
from .link_input import (
    InputIssue,
    LinkCandidate,
    mega_parts,
    mega_single_share,
    parse_with_bt,
)
from .pan_dialogs import plain_label
from .pan_engine import PROVIDERS, error_text
from .ui.components import Card, EmptyState
from .ui.gemini_workspace import (
    ComposerShell,
    SectionHeader,
    WorkspaceHeroBanner,
    style_clipboard_banner,
)
from .ui.icons import icon
from .ui.theme import LIGHT


USER_ROLE = Qt.ItemDataRole.UserRole
SOURCE_LABELS = {
    "telegram": "Telegram",
    "pikpak": "PikPak",
    "torrent": "BT",
    "video": "视频",
    "baidu": "百度网盘",
    "quark": "夸克网盘",
    "pan123": "123云盘",
    "mega": "Mega",
}
NO_SUBTITLE = "这条视频没有可用字幕，无法仅下载字幕。"


class OutputModeCombo(QComboBox):
    """An output-mode combo whose single entries can be disabled.

    The clip mode is only offered for a parsed single video with a trusted
    duration, so the entry itself carries the enabled state.
    """

    def isItemEnabled(self, index):
        item = self.model().item(index)
        return True if item is None else item.isEnabled()

    def setItemEnabled(self, index, enabled):
        item = self.model().item(index)
        if item is not None:
            item.setEnabled(enabled)


class LinkTextEdit(QPlainTextEdit):
    """Paste box that also accepts dropped link text or text files."""

    dropped = Signal(list, str)
    image_received = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    @staticmethod
    def _payload(event):
        mime = event.mimeData()
        paths = []
        if mime.hasUrls():
            paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
        text = mime.text() if not paths and mime.hasText() else ""
        return paths, text

    def canInsertFromMimeData(self, source):
        return source.hasImage() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        paths = [url.toLocalFile() for url in source.urls() if url.isLocalFile()]
        if paths:
            self.dropped.emit(paths, "")
        elif source.hasImage():
            self.image_received.emit(source.imageData())
        else:
            super().insertFromMimeData(source)

    def dragEnterEvent(self, event):
        paths, text = self._payload(event)
        if paths or text.strip() or event.mimeData().hasImage():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        paths, text = self._payload(event)
        if paths or text.strip() or event.mimeData().hasImage():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        paths, text = self._payload(event)
        if not paths and event.mimeData().hasImage():
            event.acceptProposedAction()
            self.image_received.emit(event.mimeData().imageData())
        elif paths or text.strip():
            event.acceptProposedAction()
            self.dropped.emit(paths, text)
        else:
            super().dropEvent(event)


def page_reopen_url(url):
    """Keep an ordinary query, strip tracking fields on supported social pages."""
    site = web_media.social_site(url)
    if site:
        return web_media.social_media.page_key(url, site) or url.split("?")[0].split("#")[0]
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


class LinkPage(QWidget):
    pan_requested = Signal(str, str, str)

    def __init__(self, video, pan, history, parent=None, *, job=None, download_dir=None):
        super().__init__(parent)
        self.video = video
        self.pan = pan
        self.engine = pan.engine
        self.history = history
        self.job = job if job is not None else DownloadJob(self)
        self.previews = PreviewService(self.job)
        self.preview_revision = 0
        self.previews.clear()
        self.entries = []
        self.parsing = False
        self.advancing = False
        self.closing = False
        self.index = 0
        self.waiting_engine = False
        self.current_video = None
        self.current_pan = None
        self.filling_parts = False
        self.filling_collection = False
        self.login_dialog = None
        self.youtube_login_dialog = None
        # The entry whose clip interval text is currently on screen.
        self.clip_owner = None
        self.error_color = QColor(LIGHT.danger)
        self.success_color = QColor(LIGHT.success)
        self.neutral_color = QColor(LIGHT.text)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)
        holder = QWidget()
        holder.setObjectName("pageScroll")
        self.scroll.setWidget(holder)
        layout.addWidget(self.scroll, 1)
        self.outer_layout = layout
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 8, 4)
        layout.setSpacing(14)

        self.clip_banner = QFrame()
        banner = QHBoxLayout(self.clip_banner)
        banner.setContentsMargins(16, 10, 14, 10)
        banner.setSpacing(10)
        self.clip_icon = QLabel()
        self.clip_icon.setPixmap(icon("clipboard", LIGHT.accent, 18).pixmap(18, 18))
        self.clip_text = QLabel("剪贴板中有可导入的链接。")
        self.clip_import = QPushButton("导入")
        self.clip_import.setAccessibleName("导入剪贴板链接")
        self.clip_dismiss = QPushButton("忽略")
        self.clip_dismiss.setAccessibleName("忽略剪贴板链接")
        style_clipboard_banner(self.clip_banner, self.clip_text, self.clip_dismiss, self.clip_import)
        banner.addWidget(self.clip_icon)
        banner.addWidget(self.clip_text, 1)
        banner.addWidget(self.clip_dismiss)
        banner.addWidget(self.clip_import)
        self.clip_banner.hide()
        layout.addWidget(self.clip_banner)
        self.pending_clipboard = ""
        self.setAcceptDrops(True)

        self.hero_banner = WorkspaceHeroBanner(holder)
        layout.addWidget(self.hero_banner)

        self.text = LinkTextEdit()
        self.text.setPlaceholderText(
            "粘贴或拖入链接、分享口令或二维码截图。每行一条，可混合视频、YouTube 播放列表、"
            "B 站合集/收藏夹/UP 主主页、百度/夸克/123 云盘与 Mega（提取码可随分享文字粘贴）。"
        )
        self.text.setAccessibleName("链接文本")
        self.text.setMinimumHeight(96)
        self.text.setMaximumHeight(150)
        self.buttons_row1 = QWidget()
        self.buttons_row1_layout = QHBoxLayout(self.buttons_row1)
        self.buttons_row1_layout.setContentsMargins(0, 0, 0, 0)
        self.buttons_row1_layout.setSpacing(6)
        self.buttons_row2 = QWidget()
        self.buttons_row2_layout = QHBoxLayout(self.buttons_row2)
        self.buttons_row2_layout.setContentsMargins(0, 0, 0, 0)
        self.buttons_row2_layout.setSpacing(6)
        self._buttons_compact = None
        self.login_button = QPushButton("B站登录")
        self.login_button.setObjectName("chipButton")
        self.youtubeLoginButton = QPushButton("YouTube 会话")
        self.youtubeLoginButton.setObjectName("youtubeLoginButton")
        self.youtubeLoginButton.setAccessibleName("YouTube 会话")
        self.parse_button = QPushButton("识别并解析")
        self.parse_button.setObjectName("primary")
        self.inspect_web_button = QPushButton("识别网页媒体")
        self.inspect_web_button.setObjectName("inspectWebMediaButton")
        self.inspect_web_button.setAccessibleName("识别网页媒体")
        self.import_button = QPushButton("导入文件")
        self.import_button.setObjectName("importTextButton")
        self.import_button.setAccessibleName("导入链接文本或二维码图片")
        self.import_button.setIcon(icon("file", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        self.import_button.setToolTip("导入文本或二维码图片，也可拖入文件或粘贴截图")
        self.bulk_button = QPushButton("全部加入队列")
        self.bulk_button.setObjectName("bulkAddButton")
        self.bulk_button.setAccessibleName("把所有已解析条目加入下载队列")
        self.bulk_button.setToolTip("按批量画质下载完整视频，不沿用单条的音频、字幕或片段设置")
        self.bulk_button.setIcon(icon("plus", LIGHT.selection_text, 15, disabled=LIGHT.text_faint))
        self.clear_button = QPushButton("清空")
        self.clear_button.setObjectName("ghost")
        self.parse_button.setIcon(icon("search", LIGHT.accent_text, 15, disabled=LIGHT.text_faint))
        self.inspect_web_button.setIcon(icon("globe", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        self.clear_button.setIcon(icon("close", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        self.arrange_buttons(False)
        self.composer = ComposerShell(self.text, self.buttons_row1, self.buttons_row2, holder)
        layout.addWidget(self.composer)

        self.results_card = Card(holder, padding=18, spacing=10)
        results_layout = self.results_card.body
        self.results_header = SectionHeader("解析结果", "")
        results_layout.addWidget(self.results_header)
        self.items = QTreeWidget()
        self.items.setAccessibleName("链接解析结果")
        self.items.setHeaderLabels(["行", "来源", "标题 / 链接", "状态"])
        self.items.setRootIsDecorated(False)
        self.items.setUniformRowHeights(True)
        self.items.setAlternatingRowColors(True)
        self.items.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        header = self.items.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.items.setMinimumHeight(120)
        self.items.setMaximumHeight(280)
        self.batch_quality = QComboBox()
        self.batch_quality.setAccessibleName("全部加入、分 P 和合集的画质上限")
        self.batch_quality.addItem("全部加入 / 分 P / 合集 · 各自最佳画质", None)
        for limit in LIMITS:
            self.batch_quality.addItem(f"全部加入 / 分 P / 合集 · 不高于 {limit}p", limit)
        self.batch_quality.setToolTip("仅影响全部加入、分 P 和合集。每条下载完整视频，按上限选可用画质；无匹配时不超限下载。")
        self.batch_quality.hide()
        self.retry_failed_button = QPushButton("重试失败项")
        self.retry_failed_button.setObjectName("retryFailedButton")
        self.retry_failed_button.setToolTip("仅重新解析失败的链接，保留成功项和手动取消项")
        self.retry_failed_button.hide()
        self.retry_failed_button.clicked.connect(self.retry_failed)
        self.results_header.add_action(self.retry_failed_button)
        batch_row = QHBoxLayout()
        batch_row.addWidget(self.batch_quality, 1)
        self.batch_policy = self.policy_box("批量")
        batch_row.addWidget(self.batch_policy)
        self.gallery_batch = QPushButton("图集批量补下")
        self.gallery_batch.hide()
        self.gallery_batch.clicked.connect(lambda: gallery_batch.choose(self))
        batch_row.addWidget(self.gallery_batch)
        self.bili_settings = {}
        self.bili_button = QPushButton("B 站批量设置")
        self.bili_button.hide()
        self.bili_button.clicked.connect(lambda: bili_batch.edit(self))
        batch_row.addWidget(self.bili_button)
        results_layout.addLayout(batch_row)
        self.number_files = QCheckBox("分 P / 合集按原序号、合集名和标题命名")
        self.number_files.hide()
        results_layout.addWidget(self.number_files)
        from .ui.batch_naming import BatchNaming
        self.batch_naming = BatchNaming()
        self.batch_naming.hide()
        results_layout.addWidget(self.batch_naming)
        self.batch_example = plain_label()
        self.batch_example.hide()
        results_layout.addWidget(self.batch_example)
        self.batch_naming.changed.connect(self.update_batch_example)
        results_layout.addWidget(self.items, 1)
        self.empty_results = EmptyState(
            "还没有解析结果",
            "在上方工作台粘贴链接或拖入二维码，点击“识别并解析”。",
            glyph="sparkles",
        )
        self.empty_results.setMinimumHeight(120)
        results_layout.addWidget(self.empty_results, 1)
        layout.addWidget(self.results_card, 1)
        self.detail = Card(holder, padding=18, spacing=10)
        detail_layout = self.detail.body
        self.detail_header = SectionHeader("当前条目配置")
        detail_layout.addWidget(self.detail_header)
        self.detail_message = plain_label("选择上方条目查看可调画质、格式与输出选项。")
        detail_layout.addWidget(self.detail_message)

        self.video_box = QWidget()
        video_layout = QVBoxLayout(self.video_box)
        video_layout.setContentsMargins(0, 0, 0, 0)
        self.video_title = QLabel()
        self.video_title.setObjectName("videoTitle")
        self.video_title.setTextFormat(Qt.TextFormat.PlainText)
        self.video_title.setWordWrap(True)
        video_layout.addWidget(self.video_title)
        self.preview_strip = BoundCard("detail", self.previews, self.history)
        video_layout.addWidget(self.preview_strip)
        self.parts_label = QLabel("勾选要下载的分 P，按批量画质设置入队：")
        self.parts_label.setTextFormat(Qt.TextFormat.PlainText)
        self.parts_label.setWordWrap(True)
        video_layout.addWidget(self.parts_label)
        self.parts_tree = QTreeWidget()
        self.parts_tree.setAccessibleName("分 P 列表")
        self.parts_tree.setHeaderLabels(["分 P", "标题"])
        self.parts_tree.setRootIsDecorated(False)
        self.parts_tree.setUniformRowHeights(True)
        parts_header = self.parts_tree.header()
        parts_header.setStretchLastSection(False)
        parts_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        parts_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.parts_tree.setMinimumHeight(120)
        video_layout.addWidget(self.parts_tree)
        self.parts_tools = QWidget()
        parts_tools_row = QHBoxLayout(self.parts_tools)
        parts_tools_row.setContentsMargins(0, 0, 0, 0)
        parts_tools_row.setSpacing(8)
        self.parts_all_button = QPushButton("全选")
        self.parts_all_button.setObjectName("ghost")
        self.parts_none_button = QPushButton("全不选")
        self.parts_none_button.setObjectName("ghost")
        self.parts_picker = QPushButton("筛选与选集")
        self.parts_picker.setVisible(episode_bridge.available())
        self.parts_picker.clicked.connect(lambda: episode_bridge.choose(self))
        parts_tools_row.addWidget(self.parts_picker)
        parts_tools_row.addStretch(1)
        parts_tools_row.addWidget(self.parts_all_button)
        parts_tools_row.addWidget(self.parts_none_button)
        video_layout.addWidget(self.parts_tools)
        self.parts_tools.hide()
        self.quality_note = QLabel("每个分 P 按上方批量画质设置独立选择，缺少匹配画质时不会超限。")
        self.quality_note.setTextFormat(Qt.TextFormat.PlainText)
        self.quality_note.setWordWrap(True)
        video_layout.addWidget(self.quality_note)
        self.collection_label = QLabel("勾选要下载的投稿，按批量画质设置入队：")
        self.collection_label.setTextFormat(Qt.TextFormat.PlainText)
        self.collection_label.setWordWrap(True)
        video_layout.addWidget(self.collection_label)
        self.collection_tree = QTreeWidget()
        self.collection_tree.setAccessibleName("合集列表")
        self.collection_tree.setHeaderLabels(["序号", "标题"])
        self.collection_tree.setRootIsDecorated(False)
        self.collection_tree.setUniformRowHeights(True)
        collection_header = self.collection_tree.header()
        collection_header.setStretchLastSection(False)
        collection_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        collection_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.collection_tree.setMinimumHeight(120)
        video_layout.addWidget(self.collection_tree)
        self.collection_tools = QWidget()
        collection_tools_row = QHBoxLayout(self.collection_tools)
        collection_tools_row.setContentsMargins(0, 0, 0, 0)
        collection_tools_row.setSpacing(8)
        self.collection_all_button = QPushButton("全选")
        self.collection_all_button.setObjectName("ghost")
        self.collection_none_button = QPushButton("全不选")
        self.collection_none_button.setObjectName("ghost")
        collection_tools_row.addStretch(1)
        self.collection_picker = QPushButton("筛选与选集")
        self.collection_picker.hide()
        self.collection_picker.clicked.connect(lambda: episode_bridge.choose(self))
        collection_tools_row.insertWidget(0, self.collection_picker)
        self.nested_request = None
        self.expand_button = QPushButton("展开选中投稿的分 P")
        self.expand_button.hide()
        self.expand_button.clicked.connect(self.expand_submission)
        collection_tools_row.insertWidget(0, self.expand_button)
        self.animation_format = QComboBox()
        self.animation_format.setAccessibleName("X 动图格式")
        self.animation_format.addItem("动图 · GIF ≤ 1 MB", "gif")
        self.animation_format.addItem("动图 · 原始 MP4", "mp4")
        self.animation_format.hide()
        self.animation_format.currentIndexChanged.connect(self.animation_changed)
        collection_tools_row.insertWidget(0, self.animation_format)
        self.gallery_picker = QPushButton("图集预览与选择")
        self.gallery_picker.hide()
        self.gallery_picker.clicked.connect(lambda: gallery_bridge.choose(self))
        collection_tools_row.insertWidget(0, self.gallery_picker)
        collection_tools_row.addWidget(self.collection_all_button)
        collection_tools_row.addWidget(self.collection_none_button)
        video_layout.addWidget(self.collection_tools)
        self.collection_tools.hide()
        self.collection_note = QLabel(
            "每条投稿独立入队；投稿自身多 P 时按既有单投稿默认下载 P1，长标题保留序号。"
        )
        self.collection_note.setTextFormat(Qt.TextFormat.PlainText)
        self.collection_note.setWordWrap(True)
        video_layout.addWidget(self.collection_note)
        self.parts_label.hide()
        self.parts_tree.hide()
        self.parts_tools.hide()
        self.quality_note.hide()
        self.collection_label.hide()
        self.collection_tree.hide()
        self.collection_tools.hide()
        self.collection_note.hide()
        self.season_button = QPushButton("查看合集")
        self.season_button.clicked.connect(self.toggle_season)
        self.season_button.hide()
        video_layout.addWidget(self.season_button)
        self.quality = QComboBox()
        self.quality.currentIndexChanged.connect(self.sync_card_quality)
        self.quality.setAccessibleName("清晰度")
        self.quality_field = self.field_block("清晰度", self.quality)
        video_layout.addWidget(self.quality_field)
        self.default_output = "video"
        self.output_mode = OutputModeCombo()
        self.output_mode.setObjectName("videoOutputModeCombo")
        self.output_mode.setAccessibleName("输出格式")
        self.output_mode.addItem("视频", "video")
        self.output_mode.addItem("仅音频（MP3）", "audio")
        self.output_mode.addItem("仅封面", "cover")
        self.output_mode.addItem("仅字幕", "subtitle")
        self.output_mode.addItem("仅弹幕", "danmaku")
        # The clip mode is appended last and stays the last entry, even when
        # the B站-only danmaku mode is removed and added again.
        self.output_mode.addItem("视频片段", "clip")
        self.output_field = self.field_block("输出格式", self.output_mode)
        video_layout.addWidget(self.output_field)
        self.naming = QComboBox()
        self.naming.setAccessibleName("文件命名与预览")
        self.naming.addItems(["默认命名 · 标题 [视频 ID]", "标题", "作者 - 标题"])
        self.naming.hide()
        self.naming.setMinimumWidth(0)
        self.naming.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        video_layout.addWidget(self.naming)
        source_row = QHBoxLayout()
        self.policy = self.policy_box("单条")
        self.source_hint = QLabel()
        self.source_hint.setWordWrap(True)
        self.source_hint.hide()
        source_row.addWidget(self.policy)
        source_row.addWidget(self.source_hint, 1)
        video_layout.addLayout(source_row)
        self.resources = QWidget()
        extras = QHBoxLayout(self.resources)
        extras.setContentsMargins(0, 0, 0, 0)
        self.video_codec = QComboBox()
        self.video_codec.setAccessibleName("视频编码")
        self.video_codec.currentIndexChanged.connect(self.refresh_source)
        self.policy.currentIndexChanged.connect(self.refresh_source)
        self.with_cover = QCheckBox("附封面")
        self.with_subs = QCheckBox("附字幕")
        self.with_danmaku = QCheckBox("附弹幕")
        for widget in (self.video_codec, self.with_cover, self.with_subs, self.with_danmaku):
            extras.addWidget(widget)
        self.skip_existing = QCheckBox("同名跳过")
        self.skip_existing.setToolTip("只跳过已验证且匹配的成品，其他同名文件自动编号另存")
        extras.addWidget(self.skip_existing)
        self.resources.hide()
        video_layout.addWidget(self.resources)
        self.embed = QCheckBox("内嵌可切换字幕（另存 MKV，保留原视频）")
        self.area = QComboBox()
        self.area.setAccessibleName("弹幕显示范围")
        self.area.addItem("原始弹幕 XML", None)
        for percent in danmaku_ass.AREAS:
            self.area.addItem(f"ASS 弹幕 · 顶部 {percent}%", percent)
        for widget in (self.embed, self.area):
            video_layout.addWidget(widget)
            widget.hide()
        self.with_subs.toggled.connect(self.refresh_subtitle_options)
        self.with_subs.toggled.connect(self.refresh_extras)
        self.with_danmaku.toggled.connect(self.refresh_extras)
        self.quality.currentIndexChanged.connect(self.refresh_codecs)
        self.record_time = QComboBox()
        self.record_time.setAccessibleName("直播录制时长")
        for minutes in (1, 5, 15, 30, 60, 120, 180, 360):
            self.record_time.addItem(f"定时录制 · {minutes} 分钟", minutes * 60)
        self.record_time.setCurrentIndex(1)
        self.record_time.currentIndexChanged.connect(self.remember_live_duration)
        self.record_time.hide()
        video_layout.addWidget(self.record_time)
        self.clip_start = QLineEdit()
        self.clip_start.setObjectName("clipStartInput")
        self.clip_start.setAccessibleName("片段开始时间")
        self.clip_start.setPlaceholderText("开始，例如 12.5 或 00:00:12.500")
        self.clip_end = QLineEdit()
        self.clip_end.setObjectName("clipEndInput")
        self.clip_end.setAccessibleName("片段结束时间")
        self.clip_end.setPlaceholderText("结束，例如 20 或 00:00:20")
        clip_row = QHBoxLayout()
        clip_row.addWidget(self.clip_start)
        clip_row.addWidget(self.clip_end)
        video_layout.addLayout(clip_row)
        self.clip_start.hide()
        self.clip_end.hide()
        self.subtitle_track = QComboBox()
        self.subtitle_track.setObjectName("subtitleTrackCombo")
        self.subtitle_track.setAccessibleName("字幕轨道")
        self.subtitle_track.hide()
        video_layout.addWidget(self.subtitle_track)
        self.directory = QLineEdit(
            download_dir or QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.DownloadLocation
            )
        )
        self.directory.setReadOnly(True)
        self.directory.textChanged.connect(self.update_batch_example)
        self.directory.setAccessibleName("视频保存到")
        self.choose_button = QPushButton("选择目录")
        self.choose_button.setIcon(icon("folder", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        directory_row = QHBoxLayout()
        directory_row.setSpacing(8)
        directory_row.addWidget(self.directory, 1)
        directory_row.addWidget(self.choose_button)
        self.add_button = QPushButton("加入下载队列")
        self.add_button.setObjectName("primary")
        self.add_button.setIcon(icon("download", LIGHT.accent_text, 15, disabled=LIGHT.text_faint))
        self.output_palette = LIGHT
        self.confirm_output = QPushButton("自定义输出…")
        self.confirm_output.setToolTip("自定义命名、重名处理及随视频保存的附加文件")
        self.confirm_output.clicked.connect(self.open_output_confirmation)
        self.confirm_output.hide()
        directory_row.addWidget(self.confirm_output)
        directory_row.addWidget(self.add_button)
        video_layout.addLayout(directory_row)
        self.video_box.hide()
        detail_layout.addWidget(self.video_box)

        self.pan_box = QWidget()
        pan_layout = QVBoxLayout(self.pan_box)
        pan_layout.setContentsMargins(0, 0, 0, 0)
        self.pan_message = plain_label()
        self.pan_button = QPushButton("在网盘页选择文件")
        pan_layout.addWidget(self.pan_message)
        pan_layout.addWidget(self.pan_button)
        self.pikpak_preview = QPushButton("用官方 CLI 只读预览")
        self.pikpak_preview.hide()
        self.pikpak_preview.clicked.connect(self.preview_pikpak)
        pan_layout.addWidget(self.pikpak_preview)
        self.pan_box.hide()
        detail_layout.addWidget(self.pan_box)

        self.retry_button = QPushButton("重试此条")
        self.retry_button.hide()
        self.recovery_button = QPushButton()
        self.recovery_button.setObjectName("resolveParseFailure")
        self.recovery_button.hide()
        self.recovery_button.clicked.connect(self.resolve_failure)
        detail_layout.addWidget(self.recovery_button)
        detail_layout.addWidget(self.retry_button)
        layout.addWidget(self.detail)

        self.notice = plain_label()
        self.notice.setObjectName("status")
        self.notice.setProperty("pill", "true")
        self.notice.setContentsMargins(0, 0, 0, 0)
        self.notice.hide()
        self.outer_layout.addWidget(self.notice)

        for keys, slot in (
            ("Ctrl+Return", self.identify),
            ("Ctrl+I", self.import_files),
            ("Ctrl+L", self.text.setFocus),
        ):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(slot)
        self.text.dropped.connect(self.accept_drop)
        self.text.image_received.connect(self.accept_image)
        self.import_button.clicked.connect(self.import_files)
        self.bulk_button.clicked.connect(self.add_all_ready)
        self.clip_import.clicked.connect(self.import_clipboard)
        self.clip_dismiss.clicked.connect(self.dismiss_clipboard)
        self.parse_button.clicked.connect(self.identify)
        self.inspect_web_button.clicked.connect(self.inspect_web_media)
        self.clear_button.clicked.connect(self.clear)
        self.items.currentItemChanged.connect(lambda *_: self.show_detail())
        self.parts_tree.itemChanged.connect(self.part_checked)
        self.parts_all_button.clicked.connect(lambda: self.check_all(self.parts_tree, True))
        self.parts_none_button.clicked.connect(lambda: self.check_all(self.parts_tree, False))
        self.collection_all_button.clicked.connect(lambda: self.check_all(self.collection_tree, True))
        self.collection_none_button.clicked.connect(lambda: self.check_all(self.collection_tree, False))
        self.collection_tree.itemChanged.connect(self.collection_checked)
        self.choose_button.clicked.connect(self.choose_directory)
        self.directory.textChanged.connect(self.refresh_names)
        self.output_mode.currentIndexChanged.connect(self.refresh_names)
        self.naming.currentIndexChanged.connect(self.refresh_names)
        self.preview_strip.targets = {"enqueue": self.add_button}
        self.previews.changed.connect(self.refresh_thumbnails)
        self.add_button.clicked.connect(self.add_video)
        self.output_mode.currentIndexChanged.connect(self.refresh_subtitle_options)
        self.output_mode.currentIndexChanged.connect(self.refresh_clip_options)
        self.output_mode.currentIndexChanged.connect(self.sync_card_quality)
        self.text.textChanged.connect(self.expand_input)
        self.pan_button.clicked.connect(self.open_in_pan)
        self.retry_button.clicked.connect(self.retry_selected)
        self.login_button.clicked.connect(self.open_bilibili_login)
        self.youtubeLoginButton.clicked.connect(self.open_youtube_login)
        self.job.completed.connect(self.video_parsed)
        self.engine.ready.connect(self.engine_ready)
        self.engine.stopped.connect(self.engine_stopped)
        self.history.failed.connect(self.show_history_error)
        if self.history.error:
            self.set_notice(self.history.error, error=True)
        self.update_empty_state()
        self.update_controls()

    def arrange_buttons(self, compact):
        """Wrap the action row at narrow widths without dropping any entry."""
        for row in (self.buttons_row1_layout, self.buttons_row2_layout):
            while row.count():
                item = row.takeAt(0)
                if item.widget() is not None:
                    item.widget().setParent(self.buttons_row1.parentWidget())
        self._buttons_compact = compact
        first = (
            self.login_button, self.youtubeLoginButton, self.import_button
        )
        if compact:
            for button in first:
                self.buttons_row1_layout.addWidget(button)
            self.buttons_row1_layout.addStretch(1)
            for button in (self.bulk_button, self.clear_button):
                self.buttons_row2_layout.addWidget(button)
            self.buttons_row2_layout.addStretch(1)
            self.buttons_row2_layout.addWidget(self.inspect_web_button)
            self.buttons_row2_layout.addWidget(self.parse_button)
        else:
            for button in first:
                self.buttons_row1_layout.addWidget(button)
            self.buttons_row1_layout.addStretch(1)
            for button in (
                self.bulk_button, self.clear_button,
                self.inspect_web_button, self.parse_button,
            ):
                self.buttons_row1_layout.addWidget(button)
        self.buttons_row2.setVisible(compact)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 920
        if compact != self._buttons_compact:
            self.arrange_buttons(compact)

    @staticmethod
    def field_block(title, widget):
        """Stack a small caption above a field so combos stay self-explanatory."""
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        caption = QLabel(title)
        caption.setObjectName("fieldLabel")
        caption.setBuddy(widget)
        column.addWidget(caption)
        column.addWidget(widget)
        return holder

    def set_quality_visible(self, visible):
        self.quality_field.setVisible(visible)
        self.quality.setVisible(visible)

    def set_output_visible(self, visible):
        self.confirm_output.setVisible(visible)
        self.output_field.setVisible(visible)
        self.output_mode.setVisible(visible)
        self.refresh_names()

    def planned_name(self, entry, index):
        author = getattr(entry.get("presentation"), "author", "") if index == 2 else ""
        return output_plan.stem(entry.get("title") or "未命名视频", author, self.directory.text())

    @staticmethod
    def policy_box(scope):
        box = QComboBox()
        box.setAccessibleName(scope + "视频优先策略")
        box.addItem(scope + " · 自动选择", None)
        for key, label in source_choice.POLICIES.items():
            box.addItem(scope + " · " + label, key)
        box.setToolTip("画质优先按分辨率、帧率和码率排序。体积优先尽量保留 720p。兼容优先倾向 H.264 和 AAC。指定画质与编码始终优先。")
        box.hide()
        return box

    def refresh_source(self, *_):
        entry = self.selected_entry() or {}
        options = (entry.get("source_choices") or {}).get(str(self.quality.currentData() or "auto"), {})
        key = self.policy.currentData()
        suffix = "-" + self.video_codec.currentData() if self.video_codec.currentData() else ""
        labels = list(dict.fromkeys(options.get(p + suffix) for p in source_choice.POLICIES if options.get(p + suffix)))
        if key:
            text = options.get(key + suffix)
            self.source_hint.setText("预计 " + text if text else "暂无匹配的格式信息")
        else:
            self.source_hint.setText(("可选 " + labels[0] + (" 等" if len(labels)>1 else "")) if labels else "由下载引擎选择")
        self.source_hint.setToolTip("\n".join(labels))

    def refresh_codecs(self, *_):
        entry = self.selected_entry() or {}
        key = str(self.quality.currentData() or "auto")
        choices = (entry.get("video_codecs") or {}).get(key, [])
        old = self.video_codec.currentData()
        self.video_codec.clear()
        self.video_codec.addItem("自动编码", None)
        for code, (label, _) in video_output.CODECS.items():
            if code in choices:
                self.video_codec.addItem(label, code)
        if old in choices:
            self.video_codec.setCurrentIndex(self.video_codec.findData(old))
        self.video_codec.setEnabled(self.video_codec.count() > 1)

    def refresh_extras(self, *_):
        video = not self.resources.isHidden()
        self.embed.setVisible(video and self.with_subs.isChecked() and not self.with_subs.isHidden())
        self.area.setVisible((not self.output_field.isHidden() and self.output_mode.currentData() == "danmaku")
                             or (video and self.with_danmaku.isChecked() and not self.with_danmaku.isHidden()))

    def refresh_names(self, *_):
        entry = self.selected_entry()
        visible = bool(entry and not self.output_field.isHidden() and self.output_mode.currentData() == "video")
        self.naming.setVisible(visible)
        self.resources.setVisible(visible)
        self.policy.setVisible(visible)
        self.source_hint.setVisible(visible)
        if visible:
            self.with_subs.setVisible(bool(self._clean_subtitle_tracks(entry.get("subtitle_tracks"))))
            self.with_danmaku.setVisible(self.danmaku_enabled(entry))
            self.refresh_codecs()
        self.refresh_extras()
        if not visible:
            return
        for index, label in ((1, "标题"), (2, "作者 - 标题")):
            try:
                preview = self.planned_name(entry, index)
            except ValueError as error:
                preview = str(error)
            self.naming.setItemText(index, f"{label} · {preview}")
        self.naming.setToolTip(self.naming.currentText() + "（扩展名由成品决定，重名自动编号）")

    def set_notice(self, text, *, error=False):
        self.notice.setText(text)
        self.notice.setProperty("state", "error" if error else "")
        self.notice.style().unpolish(self.notice)
        self.notice.style().polish(self.notice)
        self.notice.setVisible(bool(str(text or "").strip()))

    def update_empty_state(self):
        """Show the placeholder only while the result list has no rows."""
        empty = not self.entries
        self.hero_banner.setVisible(empty)
        self.results_header.set_badge("" if empty else f"{len(self.entries)} 条")
        self.empty_results.setVisible(empty)
        self.items.setVisible(not empty)
        self.detail.setVisible(not empty)

    def apply_palette(self, palette):
        self.output_palette = palette
        """Re-tint row colours and action icons for the active theme."""
        self.error_color = QColor(palette.danger)
        self.success_color = QColor(palette.success)
        self.neutral_color = QColor(palette.text)
        self.hero_banner.refresh(palette)
        self.empty_results.refresh(palette)
        self.parse_button.setIcon(icon("search", palette.accent_text, 15, disabled=palette.text_faint))
        self.inspect_web_button.setIcon(icon("globe", palette.text_muted, 15, disabled=palette.text_faint))
        self.clear_button.setIcon(icon("close", palette.text_muted, 15, disabled=palette.text_faint))
        self.choose_button.setIcon(icon("folder", palette.text_muted, 15, disabled=palette.text_faint))
        self.add_button.setIcon(icon("download", palette.accent_text, 15, disabled=palette.text_faint))
        self.import_button.setIcon(icon("file", palette.text_muted, 15, disabled=palette.text_faint))
        self.bulk_button.setIcon(icon("plus", palette.selection_text, 15, disabled=palette.text_faint))
        self.clip_icon.setPixmap(icon("clipboard", palette.accent, 18).pixmap(18, 18))
        for entry in self.entries:
            row = entry.get("row")
            if row is None:
                continue
            status = entry.get("status")
            if status in {"issue", "failed"}:
                row.setForeground(3, self.error_color)
            elif status in {"ready", "queued"}:
                row.setForeground(3, self.success_color)
            else:
                row.setForeground(3, self.neutral_color)

    def show_history_error(self, message):
        if message:
            self.set_notice(message, error=True)

    def update_controls(self):
        busy = self.parsing or self.job.active
        self.gallery_batch.setVisible(not busy and any(gallery_batch.eligible(e) for e in self.entries))
        self.gallery_batch.setEnabled(self.video.writable and bool(self.directory.text()))
        self.bili_button.setEnabled(not busy)
        self.parse_button.setEnabled(not busy)
        self.inspect_web_button.setEnabled(not busy)
        self.expand_button.setEnabled(not busy)
        self.season_button.setEnabled(not busy)
        self.retry_button.setEnabled(not busy)
        self.recovery_button.setEnabled(not busy)
        self.retry_failed_button.setEnabled(not busy)
        if not busy:
            count = len(self.failed_indexes())
            self.retry_failed_button.setText(f"重试失败的 {count} 条")
            self.retry_failed_button.setVisible(count > 0)
        self.pan_button.setEnabled(not busy)
        self.pikpak_preview.setEnabled(not busy)
        self.bulk_button.setEnabled(not busy and self.video.writable and bool(self.directory.text()))
        self.add_button.setEnabled(
            not busy and self.video.writable and bool(self.directory.text())
        )

        self.confirm_output.setEnabled(self.add_button.isEnabled())
        self.preview_strip.sync_buttons()

    def sync_card_quality(self):
        if self.preview_strip.item:
            self.preview_strip.quality_changed(self.quality.currentData(), self.output_mode.currentData())

    def expand_input(self):
        self.text.setMinimumHeight(96)
        self.text.setMaximumHeight(150)
        self.items.setMinimumHeight(120)
        self.items.setMaximumHeight(280)

    def refresh_thumbnails(self, key):
        for entry in self.entries:
            k = entry.get("cover_key")
            if k and (not key or key == k):
                set_thumbnail(entry["row"], self.previews.images.get(k), 2)

    def clear(self):
        if self.parsing or self.job.active:
            self.set_notice("正在解析，请稍后再清空。", error=True)
            return
        self.text.clear()
        self.previews.clear()
        self.entries = []
        self.retry_failed_button.hide()
        self.bili_settings = {}
        self.bili_button.hide()
        self.bili_button.setText("B 站批量设置")
        self.gallery_batch.hide()
        self.batch_quality.hide()
        self.number_files.hide()
        self.number_files.setChecked(False)
        self.batch_quality.setCurrentIndex(0)
        self.batch_example.hide()
        self.batch_naming.reset()
        self.batch_naming.hide()
        self.batch_policy.hide()
        self.batch_policy.setCurrentIndex(0)
        self.items.clear()
        self.update_empty_state()
        self.show_detail(None)
        self.set_notice("")

    def append_links(self, text, note=""):
        """Append imported link text without touching an in-flight parse."""
        if self.parsing or self.job.active:
            self.set_notice("正在解析，请稍后再导入。", error=True)
            return False
        text = (text or "").strip()
        if not text:
            self.set_notice("没有可导入的链接。", error=True)
            return False
        current = self.text.toPlainText().strip()
        merged = f"{current}\n{text}" if current else text
        self.text.setPlainText(merged)
        self.set_notice(note or "已导入链接，点击“识别并解析”开始。")
        self.text.setFocus()
        return True

    def import_files(self):
        paths, _filter = QFileDialog.getOpenFileNames(
            self,
            "导入链接文本或二维码图片",
            "",
            "文本和二维码图片 (*.txt *.text *.md *.csv *.list *.png *.jpg *.jpeg *.bmp *.webp);;所有文件 (*)",
        )
        if paths:
            self.accept_drop(paths, "")

    def accept_image(self, image):
        if self.parsing or self.job.active:
            self.set_notice("正在解析，请稍后再导入。", error=True)
            return
        text, error = read_qr_links(image)
        if error:
            self.set_notice(error, error=True)
            return
        self.append_links(text, "已识别二维码，请核对链接后点击“识别并解析”。")

    def accept_drop(self, paths, text):
        if self.parsing or self.job.active:
            self.set_notice("正在解析，请稍后再导入。", error=True)
            return
        merged, notes, errors = collect_dropped(paths, text)
        if not merged:
            self.set_notice("；".join(errors) or "没有可导入的文本。", error=True)
            return
        note = "已导入 " + "、".join(notes)
        if errors:
            note = f"{note}；" + "；".join(errors)
        self.append_links(merged, note)

    def offer_clipboard(self, text, count):
        """Ask before importing a copied link; the text stays in memory."""
        if self.parsing or self.job.active or not str(text or "").strip():
            return
        self.pending_clipboard = text
        self.clip_text.setText(f"剪贴板中有 {count} 条链接，导入到输入框？")
        self.clip_banner.show()

    def import_clipboard(self):
        text, self.pending_clipboard = self.pending_clipboard, ""
        self.clip_banner.hide()
        if text:
            self.append_links(text, "已从剪贴板导入链接。")

    def dismiss_clipboard(self):
        self.pending_clipboard = ""
        self.clip_banner.hide()

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if mime.hasImage() or mime.hasUrls() or (mime.hasText() and mime.text().strip()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        mime = event.mimeData()
        paths, text = LinkTextEdit._payload(event)
        if not paths and mime.hasImage():
            event.acceptProposedAction()
            self.accept_image(mime.imageData())
        elif paths or text.strip():
            event.acceptProposedAction()
            self.accept_drop(paths, text)
        else:
            super().dropEvent(event)

    def identify(self):
        if self.parsing or self.job.active:
            self.set_notice("正在解析，请稍候…")
            return
        text = self.text.toPlainText()
        results = parse_with_bt(text)
        self.previews.clear()
        self.entries = []
        self.retry_failed_button.hide()
        self.bili_settings = {}
        self.bili_button.hide()
        self.bili_button.setText("B 站批量设置")
        self.gallery_batch.hide()
        self.batch_quality.hide()
        self.number_files.hide()
        self.number_files.setChecked(False)
        self.batch_quality.setCurrentIndex(0)
        self.batch_example.hide()
        self.batch_naming.reset()
        self.batch_naming.hide()
        self.batch_policy.hide()
        self.batch_policy.setCurrentIndex(0)
        self.items.clear()
        self.index = 0
        self.update_empty_state()
        self.current_video = None
        self.current_pan = None
        self.show_detail(None)
        if not results:
            self.set_notice(
                "没有找到可识别的链接，请检查粘贴内容。" if text.strip() else "请先粘贴链接。",
                error=bool(text.strip()),
            )
            self.update_controls()
            return
        for result in results:
            self.add_result(result)
        self.parsing = True
        self.set_notice(f"正在解析 {len(self.entries)} 条结果…")
        self.update_controls()
        self.advance()

    def inspect_web_media(self):
        """Scan ordinary pages in the shared input for declared media.

        Only this explicit button routes an ordinary URL to the web-media
        worker; the existing 识别并解析 path keeps its original routing. Net
        disk shares and the recognised Bilibili/YouTube collection pages stay
        on their dedicated flows and are reported here as not applicable.
        """
        if self.parsing or self.job.active:
            self.set_notice("正在解析，请稍候…")
            return
        text = self.text.toPlainText()
        results = parse_with_bt(text)
        self.previews.clear()
        self.entries = []
        self.retry_failed_button.hide()
        self.bili_settings = {}
        self.bili_button.hide()
        self.bili_button.setText("B 站批量设置")
        self.gallery_batch.hide()
        self.batch_quality.hide()
        self.number_files.hide()
        self.number_files.setChecked(False)
        self.batch_quality.setCurrentIndex(0)
        self.batch_example.hide()
        self.batch_naming.reset()
        self.batch_naming.hide()
        self.batch_policy.hide()
        self.batch_policy.setCurrentIndex(0)
        self.items.clear()
        self.index = 0
        self.update_empty_state()
        self.current_video = None
        self.current_pan = None
        self.show_detail(None)
        if not results:
            self.set_notice(
                "没有找到可识别的链接，请检查粘贴内容。" if text.strip() else "请先粘贴链接。",
                error=bool(text.strip()),
            )
            self.update_controls()
            return
        for result in results:
            self.add_result(result, web=True)
        self.parsing = True
        self.set_notice(f"正在识别 {len(self.entries)} 条链接的网页媒体…")
        self.update_controls()
        self.advance()

    @staticmethod
    def web_page(url):
        """True when the address is an ordinary page the web scan may read."""
        try:
            if domestic_short_links.short_ref(url) is not None:
                # Official short share links belong to the platform reader;
                # the ordinary-page scan never takes them over.
                return False
            if douyin_gallery.gallery_ref(url) is not None:
                # A Douyin image post is read through its own share page; the
                # ordinary-page scan never fetches it.
                return False
            if kuaishou_gallery.gallery_ref(url) is not None:
                # A Kuaishou post is read through its own mobile share page;
                # the ordinary-page scan never fetches it.
                return False
            if x_gallery.gallery_ref(url) is not None:
                # An X post is read through the locked extractor's own access
                # path; the ordinary-page scan never fetches it.
                return False
            if instagram_gallery.gallery_ref(url) is not None:
                # An Instagram post is read through the locked extractor's own
                # access path; the ordinary-page scan never fetches it.
                return False
            if xiaohongshu_gallery.gallery_ref(url) is not None:
                # A Xiaohongshu note is read through its own gallery path; the
                # ordinary-page scan never takes it over.
                return False
            if youtube_playlist.playlist_ref(url) is not None:
                return False
            if bilibili_favorites.favorites_ref(url) is not None:
                return False
            if bilibili_collection.collection_ref(url) is not None:
                return False
            if bilibili_space.space_ref(url) is not None:
                return False
        except ValueError:
            return False
        return True

    def add_result(self, result, *, web=False):
        candidate = result if isinstance(result, LinkCandidate) else None
        issue = result if isinstance(result, InputIssue) else None
        status = "issue" if issue is not None else "pending"
        message = issue.message if issue is not None else "等待解析"
        via_web = web and candidate is not None and candidate.source == "video"
        if web and candidate is not None:
            label = SOURCE_LABELS.get(candidate.source, "该")
            if candidate.source != "video":
                status = "issue"
                message = (
                    f"第 {result.line} 行是{label}链接，网页识别不支持，"
                    "请用“识别并解析”。"
                )
                via_web = False
            elif not self.web_page(candidate.url):
                status = "issue"
                if domestic_short_links.short_ref(candidate.url) is not None:
                    message = f"第 {result.line} 行是短视频分享链接，请用“识别并解析”。"
                elif douyin_gallery.gallery_ref(candidate.url) is not None:
                    message = f"第 {result.line} 行是抖音图文，请用“识别并解析”。"
                elif kuaishou_gallery.gallery_ref(candidate.url) is not None:
                    message = f"第 {result.line} 行是快手图文，请用“识别并解析”。"
                elif x_gallery.gallery_ref(candidate.url) is not None:
                    message = f"第 {result.line} 行是 X 帖子，请用“识别并解析”。"
                elif instagram_gallery.gallery_ref(candidate.url) is not None:
                    message = f"第 {result.line} 行是 Instagram 帖子，请用“识别并解析”。"
                elif xiaohongshu_gallery.gallery_ref(candidate.url) is not None:
                    message = f"第 {result.line} 行是小红书笔记，请用“识别并解析”。"
                else:
                    message = f"第 {result.line} 行是专用集合页面，请用“识别并解析”。"
                via_web = False
            else:
                message = "等待识别网页媒体"
        entry = {
            "candidate": candidate,
            "issue": issue,
            "status": status,
            "title": "",
            "heights": [],
            "duration_ms": None,
            "is_live": False,
            "history_id": None,
            "canonical_url": "",
            "message": message,
            "row": None,
            "parts": [],
            "checked_pages": set(),
            "mode": "single",
            "enqueue_url": "",
            "part_states": {},
            "collection": [],
            "checked_indexes": set(),
            "entry_states": {},
            "via_web": via_web,
        }
        source = entry["candidate"].source if entry["candidate"] else ""
        url = entry["candidate"].url if entry["candidate"] else "—"
        # The editable input keeps the pasted text; every result row and its
        # tooltip only show a secret-free canonical/placeholder address.
        display_url = queue_privacy.display_url(url)
        if source == "video" and web_media.social_site(url):
            display_url = page_reopen_url(url)
        if source == "video" and domestic_share.platform(url):
            display_url = domestic_share.platform(url) + "分享链接"
        if source in ("telegram","pikpak"):
            display_url=SOURCE_LABELS[source]+" 链接（已隐藏参数）"
            if not web:
                entry.update(status="ready",title=SOURCE_LABELS[source],
                             message="待打开 Telegram 选择媒体" if source=="telegram" else "已识别 PikPak 分享，可到网盘页选择文件。")
        if source == "torrent":
            display_url = "BT 磁力链接（隐藏参数）"
            if not web:
                entry.update(status="ready", title="BT 磁力链接", message="已识别，点选后到网盘页解析")
        if candidate is not None and candidate.source == "video":
            # A pasted share context stays in the editable input; result rows
            # only ever show the canonical note address.
            ref = xiaohongshu_gallery.gallery_ref(candidate.url)
            if ref is not None:
                display_url = ref.canonical_url
        row = QTreeWidgetItem([
            str(result.line),
            SOURCE_LABELS.get(source, "无效"),
            display_url,
            entry["message"],
        ])
        row.setData(0, USER_ROLE, len(self.entries))
        row.setToolTip(2, display_url)
        if entry["candidate"] is None or entry["status"] == "issue":
            row.setForeground(3, self.error_color)
        entry["row"] = row
        self.items.addTopLevelItem(row)
        self.entries.append(entry)
        self.update_empty_state()

    def advance(self):
        if self.closing or self.advancing:
            return
        self.advancing = True
        try:
            while self.index < len(self.entries):
                entry = self.entries[self.index]
                if entry["status"] != "pending" or entry["candidate"] is None:
                    self.index += 1
                    continue
                if entry["candidate"].source == "video":
                    self.start_video(entry)
                    if self.current_video is not None or entry["status"] == "pending":
                        return
                    continue
                outcome = self.start_pan(entry)
                if outcome in {"started", "waiting"}:
                    return
                if outcome == "advanced":
                    continue
                self.index += 1
            self.parsing = False
            self.waiting_engine = False
            self.update_controls()
            if len(self.entries) == 1 and self.entries[0].get("presentation"):
                self.text.setFixedHeight(56)
                self.items.setFixedHeight(88)
            self.summarize()
        finally:
            self.advancing = False

    def summarize(self):
        self.bili_button.setVisible(any(
            e["status"] == "ready" and e.get("candidate") and (
                e.get("mode") in {"space", "collection", "favorites"}
                or bili_batch.supported(e["candidate"].url))
            for e in self.entries))
        self.batch_quality.setVisible(
            any(e["status"] == "ready" and e.get("candidate") is not None
                and e["candidate"].source == "video"
                and (e.get("mode") in {"single", "parts"} or len(e.get("parts") or []) > 1
                       or e.get("mode") in episode_bridge.COLLECTIONS)
                for e in self.entries))
        self.batch_naming.setVisible(not self.batch_quality.isHidden())
        self.batch_policy.setVisible(not self.batch_quality.isHidden())
        self.number_files.setVisible(any(e["status"] == "ready" and
            (len(e.get("parts") or []) > 1 or e.get("mode") in episode_bridge.COLLECTIONS)
            for e in self.entries))
        self.update_batch_example()
        ready = sum(1 for entry in self.entries if entry["status"] in {"ready", "queued"})
        failed = sum(1 for entry in self.entries if entry["status"] == "failed")
        issues = sum(1 for entry in self.entries if entry["status"] == "issue")
        if not ready and not failed and not issues:
            return
        parts = [f"{ready} 条可用"]
        if failed:
            parts.append(f"{failed} 条解析失败")
        if issues:
            parts.append(f"{issues} 条无效")
        self.set_notice("解析完成：" + "，".join(parts) + "。", error=not ready)

    def start_video(self, entry):
        if self.closing:
            return
        url = entry["candidate"].url
        if entry.get("via_web"):
            entry["status"] = "parsing"
            entry["mode"] = "web"
            self.current_video = entry
            self.set_row_status(entry, "正在识别网页媒体…")
            self.update_controls()
            self.job.start("inspect_web_media", url)
            return
        site = domestic_share.platform(url)
        if site and not entry.get("share_checked") and callable(getattr(self.job, "start_share", None)):
            entry.update(status="parsing", mode="share")
            self.current_video = entry
            self.set_row_status(entry, f"正在展开{site}分享链接…")
            self.update_controls()
            self.job.start_share(url)
            return
        short = domestic_short_links.short_ref(url)
        if short is not None and not entry.get("share_checked"):
            # Fallback for workers without the shared expand_share operation
            # (and for short-link hosts not covered by domestic_share above).
            route = {
                "douyin": ("gallery", "inspect_douyin_gallery", "正在展开抖音分享链接…"),
                "kuaishou": ("kuaishou", "inspect_kuaishou_gallery", "正在展开快手分享链接…"),
                "xiaohongshu": ("xiaohongshu", "inspect_xiaohongshu_gallery", "正在展开小红书分享链接…"),
            }[short.platform]
            entry["status"] = "parsing"
            entry["mode"] = route[0]
            self.current_video = entry
            self.set_row_status(entry, route[2])
            self.update_controls()
            self.job.start(route[1], url)
            return
        series = douyin_series.reference(url)
        if series:
            entry.update(status="parsing", mode="douyin_series")
            self.current_video = entry
            self.set_row_status(entry, f"正在读取抖音{series[0]}…")
            self.update_controls()
            self.job.start("inspect_douyin_series", series[2])
            return
        ref = douyin_gallery.gallery_ref(url)
        if ref is not None:
            # A public Douyin image post is read through its own operation; its
            # images, live photos and music are only downloaded after the user
            # picks them, so nothing is requested for an unchecked item.
            entry["status"] = "parsing"
            entry["mode"] = "gallery"
            self.current_video = entry
            self.set_row_status(entry, "正在读取抖音图文…")
            self.update_controls()
            start = getattr(self.job, "start_douyin_gallery", None)
            if callable(start):
                start(url)
            else:
                self.job.start("inspect_douyin_gallery", url)
            return
        ref = kuaishou_gallery.gallery_ref(url)
        if ref is not None:
            # A public Kuaishou post is read through its own operation: the
            # worker first tells a gallery from a trusted ordinary video, so
            # only a recognised direct work reaches this probe. Selected media
            # are downloaded only after the user picks them.
            entry["status"] = "parsing"
            entry["mode"] = "kuaishou"
            self.current_video = entry
            self.set_row_status(entry, "正在读取快手图文…")
            self.update_controls()
            self.job.start("inspect_kuaishou_gallery", url)
            return
        ref = x_gallery.gallery_ref(url)
        if ref is not None:
            # A public X post is read through its own operation: the worker
            # first tells a gallery from a trusted ordinary video, so only a
            # recognised direct post reaches this probe. Selected media are
            # downloaded only after the user picks them.
            entry["status"] = "parsing"
            entry["mode"] = "x"
            self.current_video = entry
            self.set_row_status(entry, "正在读取 X 帖子…")
            self.update_controls()
            self.job.start("inspect_x_gallery", url)
            return
        ref = instagram_gallery.gallery_ref(url)
        if ref is not None:
            # A public Instagram post is read through its own operation: the
            # worker first tells a gallery from a trusted ordinary video, so
            # only a recognised direct post reaches this probe. Selected media
            # are downloaded only after the user picks them.
            entry["status"] = "parsing"
            entry["mode"] = "instagram"
            self.current_video = entry
            self.set_row_status(entry, "正在读取 Instagram 帖子…")
            self.update_controls()
            self.job.start("inspect_instagram_gallery", url)
            return
        ref = xiaohongshu_gallery.gallery_ref(url)
        if ref is not None:
            # A public Xiaohongshu note is read through its own gallery path.
            # Legal pasted share parameters travel as a separate context_url
            # field through the worker's existing stdin; the main url stays
            # canonical so no parameter can reach a result table, a queue
            # record, a history row or a media request.  The same context is
            # kept in memory for the first and any later download attempt.
            remember = getattr(self.video, "remember_context", None)
            if callable(remember):
                remember(ref.canonical_url, url)
            entry["status"] = "parsing"
            entry["mode"] = "xiaohongshu"
            self.current_video = entry
            self.set_row_status(entry, "正在读取小红书图文…")
            self.update_controls()
            if xiaohongshu_gallery.share_context(url) is not None:
                self.job.start("inspect_xiaohongshu_gallery", ref.canonical_url,
                               context_url=url)
            else:
                self.job.start("inspect_xiaohongshu_gallery", ref.canonical_url)
            return
        if youtube_playlist.playlist_ref(url) is not None:
            # A public playlist is read through its own flat metadata
            # operation; its videos are only inspected after the user picks
            # them, so nothing is queued implicitly.
            entry["status"] = "parsing"
            entry["mode"] = "playlist"
            self.current_video = entry
            self.set_row_status(entry, "正在读取播放列表…")
            self.update_controls()
            start = getattr(self.job, "start_youtube_playlist", None)
            if callable(start):
                start(url)
            else:
                self.job.start("inspect_youtube_playlist", url)
            return
        if bilibili_favorites.favorites_ref(url) is not None:
            # A favourites folder is read through its own metadata operation;
            # the submissions themselves are only inspected after the user
            # picks them, so nothing is queued implicitly.
            entry["status"] = "parsing"
            entry["mode"] = "favorites"
            self.current_video = entry
            self.set_row_status(entry, "正在读取收藏夹列表…")
            self.update_controls()
            start = getattr(self.job, "start_favorites", None)
            if callable(start):
                start(url)
            else:
                self.job.start("inspect_favorites", url)
            return
        if bilibili_collection.collection_ref(url) is not None:
            # A collection is read through its own metadata operation; the
            # submissions themselves are only inspected after the user picks
            # them, so nothing is queued implicitly.
            entry["status"] = "parsing"
            entry["mode"] = "collection"
            self.current_video = entry
            self.set_row_status(entry, "正在读取合集列表…")
            self.update_controls()
            start = getattr(self.job, "start_collection", None)
            if callable(start):
                start(url)
            else:
                self.job.start("inspect_collection", url)
            return
        if bilibili_space.space_ref(url) is not None:
            # A creator home is read through its own upload metadata
            # operation; submissions are only inspected after the user picks
            # them, so nothing is queued implicitly.
            entry["status"] = "parsing"
            entry["mode"] = "space"
            self.current_video = entry
            self.set_row_status(entry, "正在读取主页投稿列表…")
            self.update_controls()
            start = getattr(self.job, "start_space", None)
            if callable(start):
                start(url)
            else:
                self.job.start("inspect_space", url)
            return
        try:
            ref = bilibili.video_ref(url)
        except bilibili.PartError as error:
            # An unusable p value must fail this line instead of becoming P1.
            self.video_failed(entry, str(error))
            return
        entry["status"] = "parsing"
        entry["mode"] = "single"
        self.current_video = entry
        self.update_controls()
        if ref is not None and callable(getattr(self.job, "start_parts", None)):
            entry.pop("parts_fallback", None)
            entry.pop("season", None)
            entry["mode"] = "parts"
            self.set_row_status(entry, "正在读取分 P 列表…")
            self.job.start_parts(url)
        else:
            self.set_row_status(entry, "正在解析视频…")
            self.job.start("inspect", url)

    def video_failed(self, entry, message, status="failed"):
        entry.update(status=status, message=message)
        self.set_row_status(entry, message, error=True)
        self.index += 1
        if self.selected_entry() is entry:
            self.show_detail(entry)

    def video_ready(self, entry, outcome):
        self.preview_revision += 1
        entry["presentation"] = presentation(outcome, self.preview_revision)
        entry["cover_key"] = outcome.get("cover_key", "")
        entry["public_cover"] = outcome.get("public_cover") is True
        entry["collection_title"] = outcome.get("collection_title")
        entry["index_for_output"] = outcome.get("output_index")
        entry["audio_available"] = outcome.get("audio_available", True)
        entry["sizes"] = outcome.get("sizes") or {}
        entry["row"].setText(2, entry["presentation"].title)
        set_thumbnail(entry["row"], self.previews.images.get(entry["cover_key"]), 2)
        title = outcome.get("title") or "未命名视频"
        raw_url = entry.get("enqueue_url") or entry["candidate"].url
        url = queue_privacy.stored_url(raw_url)
        entry["source_url"] = raw_url
        entry.update(status="ready", title=title, heights=outcome.get("heights") or [],
                     enqueue_url=url, parts=[], checked_pages=set(), part_states={},
                     source_choices=outcome.get("source_choices") or {},
                     video_codecs=outcome.get("video_codecs") or {},
                     subtitle_tracks=outcome.get("subtitle_tracks") or [],
                     duration_ms=clip_download.duration_from_request(outcome.get("duration_ms")),
                     is_live=bool(outcome.get("is_live")))
        entry["history_id"] = self.history.record_parsed(
            "video", reopen_url_for("video", url), title
        )
        self.preview_strip.media.remember("history", entry["history_id"], entry["presentation"],
                                          entry["cover_key"], self.previews, entry["public_cover"])
        self.set_row_status(entry, "分 P 列表不可用，已解析 P1，可选择清晰度。"
                            if entry.get("parts_fallback") else "解析成功，可选择清晰度加入队列。")

    def web_ready(self, entry, title, entries):
        """Keep a scanned page's media list ready; nothing is queued or requested."""
        entry.update(status="ready", title=title, heights=[], parts=[],
                     enqueue_url="", collection=entries, checked_indexes=set(),
                     entry_states={})
        # One history record for the page: every selected task binds to it so a
        # restart can find all finished files under that page entry.
        entry["history_id"] = self.history.record_parsed(
            "video", reopen_url_for("video", page_reopen_url(entry["candidate"].url)), title
        )
        self.set_row_status(
            entry, f"识别成功，共 {len(entries)} 个媒体，可勾选后加入队列。"
        )

    def clean_web_media(self, entry, raw):
        """Re-validate worker entries: same origin, direct, known kind, ordered.

        The worker already guarantees all of this; the entry page re-checks it
        anyway and renumbers the accepted items continuously from 1.
        """
        if not isinstance(raw, list):
            return []
        page_url = entry["candidate"].url
        items = []
        seen = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            kind = item.get("media_kind")
            url = web_media.normalize_media_url(item.get("url"), kind, page_url)
            if url is None or url in seen:
                continue
            seen.add(url)
            title = web_media.clean_title(item.get("title"))
            items.append({
                "index": len(items) + 1,
                "title": title or ("视频" if kind == "video" else "音频"),
                "url": url,
                "media_kind": kind,
            })
            if len(items) >= web_media.MAX_ENTRIES:
                break
        return items

    def clean_gallery(self, raw):
        """Re-validate the worker's Douyin entries and renumber them from 1.

        The worker already orders and numbers its result; the entry page never
        trusts that: only the three media kinds with a URL-free selection are
        kept, repeats are dropped and the rest are numbered continuously.
        """
        if not isinstance(raw, list):
            return []
        items = []
        seen = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            kind = item.get("media_kind")
            selection = item.get("selection")
            if kind not in douyin_gallery.MEDIA_KINDS:
                continue
            if not douyin_gallery.is_selection(selection) or not selection.startswith(f"{kind}."):
                continue
            if selection in seen:
                continue
            seen.add(selection)
            title = web_media.clean_title(item.get("title"))
            if not title:
                title = "背景音乐" if kind == "audio" else (
                    f"{douyin_gallery.KIND_LABELS[kind]} {len(items) + 1}"
                )
            items.append({
                "index": len(items) + 1,
                "title": title,
                "media_kind": kind,
                "selection": selection,
            })
            if len(items) >= douyin_gallery.MAX_ITEMS:
                break
        return items

    def gallery_ready(self, entry, title, entries, canonical_url=""):
        """Keep one Douyin image post's media list ready; nothing is queued."""
        ref = (douyin_gallery.gallery_ref(canonical_url) if canonical_url
               else douyin_gallery.gallery_ref(entry["candidate"].url))
        canonical = (ref.canonical_url if ref is not None
                     else entry["candidate"].url)
        entry.update(status="ready", title=title, heights=[], parts=[],
                     enqueue_url="", canonical_url=canonical, collection=entries,
                     checked_indexes=set(), entry_states={})
        # One history record for the post: every selected media task binds to
        # it, so a restart lists all finished files under that post.
        entry["history_id"] = self.history.record_parsed(
            "video", reopen_url_for("video", canonical), title
        )
        self.set_row_status(
            entry, f"识别成功，共 {len(entries)} 个媒体，可勾选后加入队列。"
        )

    def kuaishou_ready(self, entry, title, entries, canonical_url=""):
        """Keep one Kuaishou image post's media list ready; nothing is queued."""
        ref = (kuaishou_gallery.gallery_ref(canonical_url) if canonical_url
               else kuaishou_gallery.gallery_ref(entry["candidate"].url))
        canonical = (ref.canonical_url if ref is not None
                     else entry["candidate"].url)
        entry.update(status="ready", title=title, heights=[], parts=[],
                     enqueue_url="", canonical_url=canonical, collection=entries,
                     checked_indexes=set(), entry_states={})
        # One history record for the post: every selected media task binds to
        # it, so a restart lists all finished files under that post.
        entry["history_id"] = self.history.record_parsed(
            "video", reopen_url_for("video", canonical), title
        )
        self.set_row_status(
            entry, f"识别成功，共 {len(entries)} 个媒体，可勾选后加入队列。"
        )

    def clean_kuaishou_gallery(self, raw):
        """Re-validate the worker's Kuaishou entries and renumber them from 1.

        The worker already orders and numbers its result; the entry page never
        trusts that: only the two media kinds with a URL-free selection are
        kept, repeats are dropped and the rest are numbered continuously.
        """
        if not isinstance(raw, list):
            return []
        items = []
        seen = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            kind = item.get("media_kind")
            selection = item.get("selection")
            if kind not in kuaishou_gallery.MEDIA_KINDS:
                continue
            if not kuaishou_gallery.is_selection(selection) or not selection.startswith(f"{kind}."):
                continue
            if selection in seen:
                continue
            seen.add(selection)
            title = web_media.clean_title(item.get("title"))
            if not title:
                title = "背景音乐" if kind == "audio" else (
                    f"{kuaishou_gallery.KIND_LABELS[kind]} {len(items) + 1}"
                )
            items.append({
                "index": len(items) + 1,
                "title": title,
                "media_kind": kind,
                "selection": selection,
            })
            if len(items) >= kuaishou_gallery.MAX_ITEMS:
                break
        return items

    def x_gallery_ready(self, entry, title, entries, unavailable=0):
        """Keep one X post's media list ready; nothing is queued."""
        ref = x_gallery.gallery_ref(entry["candidate"].url)
        canonical = ref.canonical_url if ref is not None else entry["candidate"].url
        entry.update(status="ready", title=title, heights=[], parts=[],
                     enqueue_url="", canonical_url=canonical, collection=entries,
                     checked_indexes=set(), entry_states={},
                     unavailable_count=int(unavailable or 0))
        # One history record for the post: every selected media task binds to
        # it, so a restart lists all finished files under that post.
        entry["history_id"] = self.history.record_parsed(
            "video", reopen_url_for("video", canonical), title
        )
        if unavailable:
            # The visible list is not the whole post: say so instead of
            # presenting a partial list as a complete one.
            self.set_row_status(
                entry,
                f"识别成功，共 {len(entries)} 个媒体，另有 {unavailable} 个暂不支持，"
                "可勾选后加入队列。",
            )
            return
        self.set_row_status(
            entry, f"识别成功，共 {len(entries)} 个媒体，可勾选后加入队列。"
        )

    def clean_x_gallery(self, raw):
        """Re-validate the worker's X entries and renumber them from 1.

        The worker already orders and numbers its result; the entry page never
        trusts that: only the two media kinds with a URL-free selection are
        kept, repeats are dropped and the rest are numbered continuously.
        """
        if not isinstance(raw, list):
            return []
        items = []
        seen = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            kind = item.get("media_kind")
            selection = item.get("selection")
            if kind not in x_gallery.MEDIA_KINDS:
                continue
            if not x_gallery.is_selection(selection) or not selection.startswith(f"{kind}."):
                continue
            if selection in seen:
                continue
            seen.add(selection)
            title = web_media.clean_title(item.get("title"))
            if not title:
                title = f"{x_gallery.KIND_LABELS[kind]} {len(items) + 1}"
            items.append({
                "index": len(items) + 1,
                "title": title,
                "media_kind": kind,
                "selection": selection,
            })
            if kind == "video" and item.get("animated") is True:
                items[-1]["animated"] = True
            if len(items) >= x_gallery.MAX_ITEMS:
                break
        return items

    def instagram_gallery_ready(self, entry, title, entries, unavailable=0):
        """Keep one Instagram post's media list ready; nothing is queued."""
        ref = instagram_gallery.gallery_ref(entry["candidate"].url)
        canonical = ref.canonical_url if ref is not None else entry["candidate"].url
        entry.update(status="ready", title=title, heights=[], parts=[],
                     enqueue_url="", canonical_url=canonical, collection=entries,
                     checked_indexes=set(), entry_states={},
                     unavailable_count=int(unavailable or 0))
        # One history record for the post: every selected media task binds to
        # it, so a restart lists all finished files under that post.
        entry["history_id"] = self.history.record_parsed(
            "video", reopen_url_for("video", canonical), title
        )
        if unavailable:
            # The visible list is not the whole post: say so instead of
            # presenting a partial list as a complete one.
            self.set_row_status(
                entry,
                f"识别成功，共 {len(entries)} 个媒体，另有 {unavailable} 个暂不支持，"
                "可勾选后加入队列。",
            )
            return
        self.set_row_status(
            entry, f"识别成功，共 {len(entries)} 个媒体，可勾选后加入队列。"
        )

    def clean_instagram_gallery(self, raw):
        """Re-validate the worker's Instagram entries and renumber them from 1.

        The worker already orders and numbers its result; the entry page never
        trusts that: only the two media kinds with a URL-free selection are
        kept, repeats are dropped and the rest are numbered continuously.
        """
        if not isinstance(raw, list):
            return []
        items = []
        seen = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            kind = item.get("media_kind")
            selection = item.get("selection")
            if kind not in instagram_gallery.MEDIA_KINDS:
                continue
            if not instagram_gallery.is_selection(selection) or not selection.startswith(f"{kind}."):
                continue
            if selection in seen:
                continue
            seen.add(selection)
            title = web_media.clean_title(item.get("title"))
            if not title:
                title = f"{instagram_gallery.KIND_LABELS[kind]} {len(items) + 1}"
            items.append({
                "index": len(items) + 1,
                "title": title,
                "media_kind": kind,
                "selection": selection,
            })
            if len(items) >= instagram_gallery.MAX_ITEMS:
                break
        return items

    def clean_xiaohongshu_gallery(self, raw):
        """Re-validate the worker's note entries and renumber them from 1.

        Only the declared image/live kinds with URL-free selections are kept;
        repeats are dropped and the rest are numbered continuously.  No
        resource address or share parameter is accepted from the worker.
        """
        if not isinstance(raw, list):
            return []
        items = []
        seen = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            kind = item.get("media_kind")
            selection = item.get("selection")
            if kind not in xiaohongshu_gallery.MEDIA_KINDS:
                continue
            if not xiaohongshu_gallery.is_selection(selection) or not selection.startswith(f"{kind}."):
                continue
            if selection in seen:
                continue
            seen.add(selection)
            title = web_media.clean_title(item.get("title"))
            if not title:
                title = f"{xiaohongshu_gallery.KIND_LABELS[kind]} {len(items) + 1}"
            items.append({
                "index": len(items) + 1,
                "title": title,
                "media_kind": kind,
                "selection": selection,
            })
            if len(items) >= xiaohongshu_gallery.MAX_ITEMS:
                break
        return items

    def xiaohongshu_ready(self, entry, title, entries, canonical_url="", context_url=None):
        """Keep one note's media list ready; nothing is queued or requested."""
        ref = (xiaohongshu_gallery.gallery_ref(canonical_url) if canonical_url
               else xiaohongshu_gallery.gallery_ref(entry["candidate"].url))
        canonical = (ref.canonical_url if ref is not None
                     else entry["candidate"].url)
        if ref is not None and context_url:
            # The worker returns a validated share context only for the same
            # note.  It stays in memory so a later download can reuse it; the
            # history and queue still receive the token-free canonical URL.
            try:
                if self.video.remember_context(canonical, context_url):
                    entry["context_url"] = xiaohongshu_gallery.share_context(context_url)
            except (ValueError, AttributeError):
                pass
        entry.update(status="ready", title=title, heights=[], parts=[],
                     enqueue_url="", canonical_url=canonical, collection=entries,
                     checked_indexes=set(), entry_states={})
        entry["history_id"] = self.history.record_parsed(
            "video", reopen_url_for("video", canonical), title
        )
        self.set_row_status(
            entry, f"识别成功，共 {len(entries)} 个媒体，可勾选后加入队列。"
        )

    def collection_ready(self, entry, title, entries):
        """Keep a collection, creator-home, favourites or playlist list ready; nothing is queued."""
        url = entry["candidate"].url
        playlist = youtube_playlist.playlist_ref(url)
        if series := douyin_series.reference(url):
            reopen = series[2]
        elif playlist is not None:
            reopen = playlist.canonical_url
        else:
            ref = bilibili_collection.collection_ref(url)
            if ref is not None:
                reopen = ref.canonical_url
            else:
                favorites = bilibili_favorites.favorites_ref(url)
                if favorites is not None:
                    reopen = favorites.canonical_url
                else:
                    space = bilibili_space.space_ref(url)
                    reopen = space.canonical_url if space is not None else url
        entry.update(status="ready", title=title, heights=[], parts=[],
                     enqueue_url="", collection=entries, checked_indexes=set(),
                     entry_states={})
        entry["history_id"] = self.history.record_parsed(
            "video", reopen_url_for("video", reopen), title
        )
        label = "条视频" if entry.get("mode") == "playlist" else "条投稿"
        self.set_row_status(
            entry, f"解析成功，共 {len(entries)} {label}，可勾选后加入队列。"
        )

    def remember_live_duration(self, *_):
        entry = self.selected_entry()
        if entry and entry.get("is_live"):
            entry["live_seconds"] = self.record_time.currentData()

    def animation_changed(self, *_):
        entry = self.selected_entry()
        if entry and entry.get("mode") == "x":
            entry["animation_format"] = self.animation_format.currentData()

    def expand_submission(self):
        entry = self.selected_entry()
        row = self.collection_tree.currentItem()
        if (not entry or self.parsing or self.job.active or self.closing
                or entry["status"] != "ready" or entry["mode"] not in {"collection", "space", "favorites"}):
            return
        selected = next((item for item in entry["collection"]
                         if row and item["index"] == row.data(0, USER_ROLE)), None)
        if not selected:
            self.set_notice("请先点选列表中的一条 B 站投稿。")
            return
        if selected.get("expanded"):
            self.set_notice("该投稿已展开。")
            return
        self.nested_request = (entry, selected)
        self.parsing = True
        self.update_controls()
        self.set_notice("正在读取所选投稿的分 P…")
        self.job.start_parts(selected["url"])

    def finish_submission(self, outcome):
        entry, selected = self.nested_request
        self.nested_request = None
        self.parsing = False
        self.update_controls()
        if self.closing or not any(row is entry for row in self.entries):
            return
        if outcome.get("kind") != "result":
            self.set_notice("未读取到分 P，原列表和勾选已保留。", error=True)
            return
        try:
            count = nested_parts.expand(entry, selected, outcome.get("parts"))
        except (ValueError, bilibili.PartError) as error:
            self.set_notice(str(error), error=True)
            return
        if self.selected_entry() is entry:
            self.fill_collection(entry)
            target = bilibili.video_ref(selected["url"]).canonical_url()
            pos = next(i for i, row in enumerate(entry["collection"]) if row["url"] == target)
            self.collection_tree.setCurrentItem(self.collection_tree.topLevelItem(pos))
        self.set_notice(f"该投稿共 {count} 个分 P。新增分 P 请单独勾选。")

    def video_parsed(self, outcome):
        if self.nested_request is not None:
            self.finish_submission(outcome)
            return
        entry = self.current_video
        self.current_video = None
        if entry is None or entry["status"] != "parsing":
            return
        kind = outcome["kind"]
        if kind == "result" and entry.get("mode") == "share":
            raw = entry["candidate"]
            target = outcome.get("expanded_url")
            site = domestic_share.platform(raw.url)
            checked = domestic_share.destination(site, target)
            if target != "" and not checked:
                self.video_failed(entry, domestic_share.ERROR)
                self.advance()
                return
            entry.update(mode="single", share_checked=True)
            if checked:
                entry["original_share"] = raw
                entry["candidate"] = replace_candidate(raw, url=checked)
                entry["row"].setText(2, checked.split("?")[0])
                entry["row"].setToolTip(2, checked.split("?")[0])
            self.start_video(entry)
            return
        if (kind == "error" and entry.get("mode") == "single"
                and web_media.social_site(entry["candidate"].url)):
            site = web_media.social_site(entry["candidate"].url)
            entry.update(mode="web", channels_fallback=True, social_site=site)
            self.current_video = entry
            self.set_row_status(entry, f"正在检查{site}公开网页媒体…")
            self.job.start("inspect_web_media", entry["candidate"].url)
            return
        if kind == "result" and entry.get("mode") == "web":
            entries = self.clean_web_media(entry, outcome.get("entries"))
            title = web_media.clean_title(outcome.get("title")) or "未命名网页"
            if not entries:
                self.video_failed(entry, f"{entry.get('social_site', '视频号')}页面未提供可用的公开直链，请检查分享链接和访问权限。"
                                  if entry.get("channels_fallback") else "这个网页没有找到可下载的视频或音频。")
            else:
                self.web_ready(entry, title, entries)
                self.index += 1
        elif kind == "result" and entry.get("mode") == "gallery":
            if outcome.get("media_type") == "video":
                # A short share link may identify an ordinary video.  The
                # worker returns only its canonical video address; fall back to
                # the existing video reader once, never to the short link.
                target = entry["candidate"].url
                returned = outcome.get("inspect_url")
                if isinstance(returned, str):
                    try:
                        verified = domestic_short_links.resolve_url("douyin", returned)
                    except web_media.WebMediaError:
                        verified = None
                    if verified is not None and verified.media_type == "video":
                        target = verified.canonical_url
                entry["mode"] = "single"
                entry["enqueue_url"] = target
                self.set_row_status(entry, "正在解析视频…")
                self.current_video = entry
                self.update_controls()
                self.job.start("inspect", target)
                return
            entries = self.clean_gallery(outcome.get("entries"))
            title = web_media.clean_title(outcome.get("title")) or "抖音图文"
            if not entries:
                self.video_failed(entry, "这个作品没有可下载的图片、实况或背景音乐。")
            else:
                self.gallery_ready(entry, title, entries,
                                   outcome.get("canonical_url", ""))
                self.index += 1
        elif kind == "result" and entry.get("mode") == "kuaishou":
            if outcome.get("media_type") == "video":
                # The worker recognised a trusted, ordinary video. Run the
                # existing single-video inspection once on its canonical
                # address (or the original address when no short link was
                # expanded); a failure ends this entry instead of probing
                # again.
                target = entry["candidate"].url
                returned = outcome.get("inspect_url")
                if isinstance(returned, str):
                    verified = kuaishou_gallery.gallery_ref(returned)
                    if verified is not None:
                        target = verified.canonical_url
                entry["enqueue_url"] = target
                entry["mode"] = "single"
                self.set_row_status(entry, "正在解析视频…")
                self.current_video = entry
                self.update_controls()
                self.job.start("inspect", target)
                return
            entries = self.clean_kuaishou_gallery(outcome.get("entries"))
            title = web_media.clean_title(outcome.get("title")) or "快手图文"
            if not entries:
                self.video_failed(entry, "这个作品没有可下载的图片或背景音乐。")
            else:
                self.kuaishou_ready(entry, title, entries,
                                    outcome.get("canonical_url", ""))
                self.index += 1
        elif kind == "result" and entry.get("mode") == "x":
            if outcome.get("media_type") == "video":
                # The worker recognised a trusted, ordinary video. Run the
                # existing single-video inspection once on the original
                # address; a failure ends this entry instead of probing again.
                entry["mode"] = "single"
                self.set_row_status(entry, "正在解析视频…")
                self.current_video = entry
                self.update_controls()
                self.job.start("inspect", entry["candidate"].url)
                return
            entries = self.clean_x_gallery(outcome.get("entries"))
            title = web_media.clean_title(outcome.get("title")) or "X 图文"
            unavailable = outcome.get("unavailable_count")
            unavailable = int(unavailable) if isinstance(unavailable, int) else 0
            if not entries:
                self.video_failed(entry, "这个帖子没有可下载的图片或视频。")
            else:
                self.x_gallery_ready(entry, title, entries, unavailable)
                self.index += 1
        elif kind == "result" and entry.get("mode") == "instagram":
            if outcome.get("media_type") == "video":
                # The worker recognised a trusted, ordinary video. Run the
                # existing single-video inspection once on the original
                # address; a failure ends this entry instead of probing again.
                entry["mode"] = "single"
                self.set_row_status(entry, "正在解析视频…")
                self.current_video = entry
                self.update_controls()
                self.job.start("inspect", entry["candidate"].url)
                return
            entries = self.clean_instagram_gallery(outcome.get("entries"))
            title = web_media.clean_title(outcome.get("title")) or "Instagram 图文"
            unavailable = outcome.get("unavailable_count")
            unavailable = int(unavailable) if isinstance(unavailable, int) else 0
            if not entries:
                self.video_failed(entry, "这个帖子没有可下载的图片或视频。")
            else:
                self.instagram_gallery_ready(entry, title, entries, unavailable)
                self.index += 1
        elif kind == "result" and entry.get("mode") == "xiaohongshu":
            if outcome.get("media_type") == "video":
                # A trusted, same-id ordinary video falls back exactly once.
                # The mode changes here so a second result cannot fall back
                # again; the canonical address is used, never a pasted URL.
                target = outcome.get("inspect_url") or outcome.get("canonical_url")
                ref = xiaohongshu_gallery.gallery_ref(target) if isinstance(target, str) else None
                if ref is None:
                    ref = xiaohongshu_gallery.gallery_ref(entry["candidate"].url)
                target = ref.canonical_url if ref is not None else entry["candidate"].url
                entry["mode"] = "single"
                entry["enqueue_url"] = target
                self.set_row_status(entry, "正在解析视频…")
                self.current_video = entry
                self.update_controls()
                self.job.start("inspect", target)
                return
            entries = self.clean_xiaohongshu_gallery(outcome.get("entries"))
            title = web_media.clean_title(outcome.get("title")) or "小红书图文"
            if not entries:
                self.video_failed(entry, "这篇笔记没有可下载的图片或实况。")
            else:
                self.xiaohongshu_ready(entry, title, entries,
                                       outcome.get("canonical_url", ""),
                                       outcome.get("context_url"))
                self.index += 1
        elif kind == "result" and entry.get("mode") in {"collection", "space", "favorites", "playlist", "douyin_series"}:
            mode = entry.get("mode")
            playlist = mode == "playlist"
            entries = (
                douyin_series.clean_rows(outcome.get("entries")) if mode == "douyin_series" else
                self.clean_youtube_playlist(outcome.get("entries"))
                if playlist else self.clean_collection(outcome.get("entries"))
            )
            space = mode == "space"
            favorites = mode == "favorites"
            if playlist:
                empty = "播放列表没有可下载的公开视频。"
            elif favorites:
                empty = "收藏夹没有可用的公开投稿。"
            elif space:
                empty = "主页没有可下载的投稿。"
            else:
                empty = "合集没有可下载的投稿。"
            if playlist:
                fallback = "未命名播放列表"
            else:
                fallback = "未命名收藏夹" if favorites else (
                    "未命名主页" if space else "未命名合集"
                )
            title = outcome.get("title") or fallback
            if not entries:
                self.video_failed(entry, empty)
            else:
                self.collection_ready(entry, title, entries)
                self.index += 1
        elif kind == "error" and entry.get("mode") == "parts" and outcome.get("try_single") is True:
            ref = self.video_ref_for(entry)
            if ref and ref.page in (None, 1):
                entry.update(mode="single", enqueue_url=ref.canonical_url(), parts_fallback=True)
                self.current_video = entry
                self.set_row_status(entry, "分 P 列表不可用，正在单独解析 P1…")
                self.job.start("inspect", entry["enqueue_url"])
                return
            self.video_failed(entry, outcome.get("text") or "无法确认指定分 P。")
        elif kind == "result" and entry.get("mode") == "parts":
            parts = self.clean_parts(entry, outcome.get("parts"))
            title = outcome.get("title") or entry.get("title") or "未命名视频"
            if not parts:
                self.video_failed(entry, "分 P 列表解析失败，请重试。")
            else:
                ref = self.video_ref_for(entry)
                requested = ref.page if ref is not None else None
                if requested is not None and all(part["page"] != requested for part in parts):
                    self.video_failed(
                        entry, f"请求的分 P 不存在，共 {len(parts)} 个分 P。"
                    )
                elif len(parts) == 1:
                    self.attach_season(entry, outcome, ref, parts)
                    # One part keeps the ordinary quality-and-enqueue flow.
                    part = parts[0]
                    entry.update(title=title, parts=parts, enqueue_url=part["url"],
                                 mode="single")
                    self.current_video = entry
                    self.set_row_status(entry, "正在读取清晰度…")
                    self.update_controls()
                    self.job.start("inspect", part["url"])
                    return
                else:
                    entry.update(status="ready", title=title, heights=[], parts=parts,
                                 enqueue_url="", history_id=None, part_states={})
                    self.pick_default_parts(entry, requested)
                    self.attach_season(entry, outcome, ref, parts)
                    self.set_row_status(
                        entry, f"解析成功，共 {len(parts)} 个分 P，可勾选后加入队列。"
                    )
                    self.index += 1
        elif kind == "result":
            self.video_ready(entry, outcome)
            self.index += 1
        elif kind == "cancelled":
            entry.update(status="cancelled", message="已取消解析，可重试。")
            self.set_row_status(entry, entry["message"])
            self.index += 1
        else:
            entry.update(status="failed", message=outcome.get("text") or "解析失败。")
            if entry.get("parts_fallback"):
                entry["message"] = "分 P 列表不可用，P1 " + entry["message"]
            self.set_row_status(entry, entry["message"], error=True)
            self.index += 1
        if self.selected_entry() is entry:
            self.show_detail(entry)
        self.advance()

    @staticmethod
    def video_ref_for(entry):
        try:
            return bilibili.video_ref(entry["candidate"].url)
        except bilibili.PartError:
            return None

    @classmethod
    def danmaku_enabled(cls, entry):
        """Only a ready, single-video B 站 BV/av entry offers raw danmaku."""
        if (not isinstance(entry, dict) or entry.get("status") != "ready"
                or entry.get("mode") not in (None, "single")
                or len(entry.get("parts") or []) > 1
                or entry.get("candidate") is None):
            return False
        return cls.video_ref_for(entry) is not None

    def refresh_output_modes(self, entry):
        """Offer the B 站-only danmaku mode on eligible single-video entries."""
        original_index = self.output_mode.findData("original_audio")
        original = (entry and entry.get("status") == "ready" and not entry.get("is_live")
                    and entry.get("mode") in (None, "single") and len(entry.get("parts") or []) <= 1)
        if original and original_index < 0:
            self.output_mode.insertItem(self.output_mode.findData("clip"), "仅原音轨（不转码）", "original_audio")
        elif not original and original_index >= 0:
            self.output_mode.removeItem(original_index)
        comment_index = self.output_mode.findData("comments")
        available = (entry and entry.get("status") == "ready" and not entry.get("is_live")
                     and entry.get("mode") in (None, "single") and len(entry.get("parts") or []) <= 1
                     and comment_export.supported(entry.get("enqueue_url") or getattr(entry.get("candidate"), "url", None)))
        if available and comment_index < 0:
            self.output_mode.insertItem(self.output_mode.findData("clip"), "公开评论样本（JSON，最多 100 条）", "comments")
        elif not available and comment_index >= 0:
            self.output_mode.removeItem(comment_index)
        index = self.output_mode.findData("danmaku")
        enabled = self.danmaku_enabled(entry)
        if enabled and index < 0:
            # The clip mode stays the last entry, so 仅弹幕 is inserted before it.
            clip_index = self.output_mode.findData("clip")
            if clip_index >= 0:
                self.output_mode.insertItem(clip_index, "仅弹幕", "danmaku")
            else:
                self.output_mode.addItem("仅弹幕", "danmaku")
        elif not enabled and index >= 0:
            self.output_mode.removeItem(index)

    @staticmethod
    def clip_usable(entry):
        """The clip mode needs a parsed, trusted-duration, non-live single video."""
        if (not isinstance(entry, dict) or entry.get("status") != "ready"
                or entry.get("mode") not in (None, "single")
                or len(entry.get("parts") or []) > 1
                or entry.get("candidate") is None):
            return False
        if entry.get("is_live"):
            return False
        return clip_download.duration_from_request(entry.get("duration_ms")) is not None

    def refresh_clip_options(self, *_args, entry=None):
        """Enable the clip mode only where a range can be validated."""
        index = self.output_mode.findData("clip")
        if index < 0:
            return
        if entry is None:
            entry = self.selected_entry()
        usable = self.clip_usable(entry)
        self.output_mode.setItemEnabled(index, usable)
        active = usable and self.output_mode.currentData() == "clip"
        for field in (self.clip_start, self.clip_end):
            field.setVisible(active)

    def clean_parts(self, entry, raw):
        """Accept only usable part entries; rebuild a non-canonical address."""
        if not isinstance(raw, list):
            return []
        ref = self.video_ref_for(entry)
        parts = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            page = item.get("page")
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                continue
            if page in parts:
                continue
            title = item.get("title")
            title = title.strip() if isinstance(title, str) else ""
            url = item.get("url")
            if not (isinstance(url, str) and self.part_url_matches(ref, url, page)):
                if ref is None:
                    continue
                url = bilibili.canonical_part_url(ref.vid, page)
            parts[page] = {"page": page, "title": title or f"P{page}", "url": url}
            if duration := clip_download.duration_from_request(item.get("duration_ms")):
                parts[page]["duration_ms"] = duration
        return [parts[number] for number in sorted(parts)]

    @staticmethod
    def part_url_matches(ref, url, page):
        try:
            other = bilibili.video_ref(url)
        except bilibili.PartError:
            return False
        if other is None or other.page != page:
            return False
        return ref is None or other.vid == ref.vid

    @staticmethod
    def pick_default_parts(entry, requested):
        """Select only the requested part; without p that is the first part."""
        pages = [part["page"] for part in entry["parts"]]
        if requested in pages:
            entry["checked_pages"] = {requested}
        else:
            entry["checked_pages"] = {pages[0]}

    def clean_collection(self, raw, *, season=False):
        """Accept only usable submissions; rebuild canonical addresses.

        The worker already numbers and deduplicates its result, but the entry
        page never trusts that: it keeps the received order, rebuilds every
        address from the parsed id, drops repeats and numbers the rest from 1.
        """
        if not isinstance(raw, list):
            return []
        entries = []
        seen = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            try:
                ref = bilibili.video_ref(url) if isinstance(url, str) else None
            except bilibili.PartError:
                ref = None
            if ref is None or (not season and ref.page is not None and ref.page != 1):
                # A submission address never names another part; an explicit
                # part other than P1 is not something this list can offer.
                continue
            canonical = ref.canonical_url() if season else f"https://www.bilibili.com/video/{ref.vid}"
            if canonical in seen:
                continue
            seen.add(canonical)
            title = item.get("title")
            title = title.strip() if isinstance(title, str) else ""
            entries.append({
                "index": len(entries) + 1,
                "title": title or "未命名投稿",
                "url": canonical,
            })
            if duration := clip_download.duration_from_request(item.get("duration_ms")):
                entries[-1]["duration_ms"] = duration
        return entries

    def clean_youtube_playlist(self, raw):
        """Accept only canonical YouTube single-video entries; renumber them.

        The worker already validates and numbers its result, but the entry
        page never trusts that: a nested playlist, a duplicate video id or an
        address that is not a canonical ``watch?v=...`` is dropped, and the
        remaining videos are numbered continuously from 1.
        """
        if not isinstance(raw, list):
            return []
        entries = []
        seen = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            vid = youtube_playlist.video_id(item.get("url"))
            if vid is None or vid in seen:
                continue
            seen.add(vid)
            title = item.get("title")
            title = title.strip() if isinstance(title, str) else ""
            entries.append({
                "index": len(entries) + 1,
                "title": title or "未命名视频",
                "url": youtube_playlist.video_url(vid),
            })
            if duration := clip_download.duration_from_request(item.get("duration_ms")):
                entries[-1]["duration_ms"] = duration
        return entries

    @staticmethod
    def check_all(tree, checked):
        """Tick or clear every selectable row of a parts or collection list."""
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for index in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(index)
            if (item.flags() & Qt.ItemFlag.ItemIsUserCheckable
                    and item.flags() & Qt.ItemFlag.ItemIsEnabled):
                item.setCheckState(0, state)

    def part_checked(self, item, _column):
        if self.filling_parts:
            return
        entry = self.selected_entry()
        if entry is None or len(entry.get("parts") or []) < 2:
            return
        page = item.data(0, USER_ROLE)
        if not isinstance(page, int):
            return
        if item.checkState(0) == Qt.CheckState.Checked:
            entry["checked_pages"].add(page)
        else:
            entry["checked_pages"].discard(page)

    def collection_checked(self, item, _column):
        if self.filling_collection:
            return
        entry = self.selected_entry()
        if entry is None or entry.get("mode") not in {"collection", "space", "favorites", "playlist", "douyin_series", "web", "gallery", "kuaishou", "x", "instagram", "xiaohongshu"}:
            return
        index = item.data(0, USER_ROLE)
        if not isinstance(index, int) or isinstance(index, bool):
            return
        if item.checkState(0) == Qt.CheckState.Checked:
            entry["checked_indexes"].add(index)
        else:
            entry["checked_indexes"].discard(index)

    def start_pan(self, entry):
        """Start one cloud item; return started/waiting/advanced/skipped.

        ``advanced`` means a synchronous engine callback already resolved the
        item and moved the index; ``skipped`` means this item failed with a
        readable message and the caller should move to the next line. Waiting
        for the engine is only allowed while a start is actually in progress.
        """
        if self.closing:
            return "skipped"
        if not (self.engine.online and not self.engine.closing):
            return self.prepare_engine(entry)
        return self.request_pan(entry)

    def request_pan(self, entry):
        entry["status"] = "parsing"
        self.current_pan = entry
        self.set_row_status(entry, "正在识别分享链接…")
        self.engine.request(
            "detect",
            {"text": entry["candidate"].url},
            lambda result, error: self.pan_detected(entry, result, error),
        )
        if self.current_pan is None:
            # A synchronous engine callback already resolved this item and
            # advanced the index; do not skip the next entry.
            return "advanced"
        return "started"

    def prepare_engine(self, entry):
        if self.engine.running and not self.engine.closing:
            return self.wait_for_engine(entry)
        if not getattr(self.pan, "started", False):
            self.wait_for_engine(entry)
            self.pan.ensure_started()
            if self.engine.online and not self.engine.closing:
                self.waiting_engine = False
                if entry["status"] == "waiting":
                    entry["status"] = "pending"
                if entry["status"] == "pending":
                    return self.request_pan(entry)
                return "skipped"
            if self.engine.running:
                return "waiting"
            return self.fail_pan_engine(entry, "网盘引擎未能启动，请检查引擎文件后重试。")
        return self.fail_pan_engine(
            entry, "网盘引擎未连接，请在网盘页重新连接后再试。"
        )

    def wait_for_engine(self, entry):
        entry["status"] = "waiting"
        entry["message"] = "等待网盘引擎连接…"
        self.waiting_engine = True
        self.set_row_status(entry, entry["message"])
        self.set_notice("正在连接网盘引擎…")
        return "waiting"

    def fail_pan_engine(self, entry, message):
        if entry["status"] != "failed":
            entry.update(status="failed", message=message)
            self.set_row_status(entry, message, error=True)
        if self.selected_entry() is entry:
            self.show_detail(entry)
        return "skipped"

    def pan_detected(self, entry, result, error):
        if entry["status"] != "parsing" or self.current_pan is not entry:
            return
        if error:
            self.pan_failed(
                entry,
                error_text(
                    error, "无法识别分享链接，请重试。",
                    provider=entry["candidate"].source,
                ),
            )
            return
        source = entry["candidate"].source
        if source == "mega":
            # The unified entry and the cloud page share one strict guard: the
            # locator is the only text sent, and detect must echo it exactly
            # with no password and no unexpected key. The shared guard needs
            # exactly one raw share, so a second share of any provider fails
            # this item instead of being filtered away.
            link = mega_single_share(result, entry["candidate"].url)
            if link is None:
                self.pan_failed(entry, "链接来源与识别结果不一致，请检查链接。")
                return
            entry["canonical_url"] = entry["candidate"].url
        else:
            shares = [
                item for item in (result or {}).get("shares", [])
                if isinstance(item, dict) and item.get("provider") == source
            ]
            if not shares:
                self.pan_failed(entry, "没有找到对应的网盘分享链接，请检查链接。")
                return
            link = shares[0]
            entry["canonical_url"] = link.get("url") or ""
        self.set_row_status(entry, f"正在读取{PROVIDERS[source]}分享…")
        self.engine.request(
            "openShare",
            {"link": link, "pwd": entry["candidate"].password or ""},
            lambda opened, failure: self.pan_opened(entry, opened, failure),
        )

    def pan_opened(self, entry, result, error):
        if entry["status"] != "parsing" or self.current_pan is not entry:
            return
        self.current_pan = None
        source = entry["candidate"].source
        if error:
            self.pan_failed(
                entry,
                error_text(error, "分享解析失败，请检查链接或提取码后重试。", provider=source),
            )
            return
        if not result:
            self.pan_failed(entry, "分享解析失败，请检查链接或提取码后重试。")
            return
        if result.get("needPassword"):
            label = result.get("passwordLabel") or ("解密密钥" if source == "mega" else "")
            if label == "解密密钥":
                message = (
                    "解密密钥不正确，请核对链接 # 后的内容或重新粘贴。"
                    if result.get("wrongPassword")
                    else "此分享需要解密密钥（# 后的部分），请粘贴后重试。"
                )
            else:
                message = (
                    "提取码不正确，请重新输入。"
                    if result.get("wrongPassword")
                    else "此分享需要提取码。"
                )
            self.pan_failed(entry, message)
            return
        session = result.get("sessionId", "")
        if not session:
            self.pan_failed(entry, "网盘没有返回有效的分享目录。")
            return
        self.engine.request("closeShare", {"sessionId": session})
        title = result.get("title") or PROVIDERS[source]
        count = len(result.get("entries") or [])
        entry.update(status="ready", title=title, message="解析成功")
        reopen = entry["candidate"].url
        if source == "pan123" and entry.get("canonical_url"):
            # Reopen the normalized share address the engine actually opened.
            reopen = entry["canonical_url"]
        entry["history_id"] = self.history.record_parsed(
            source, reopen_url_for(source, reopen), title
        )
        self.set_row_status(entry, f"解析成功，共 {count} 项，可在网盘页选择文件。")
        self.index += 1
        if self.selected_entry() is entry:
            self.show_detail(entry)
        self.advance()

    def pan_failed(self, entry, message):
        self.current_pan = None
        entry.update(status="failed", message=message)
        self.set_row_status(entry, message, error=True)
        self.index += 1
        if self.selected_entry() is entry:
            self.show_detail(entry)
        self.advance()

    def engine_ready(self):
        if not self.waiting_engine:
            return
        self.waiting_engine = False
        for entry in self.entries:
            if entry["status"] == "waiting":
                entry["status"] = "pending"
                self.set_row_status(entry, "等待解析")
        self.advance()

    def engine_stopped(self, message):
        if not self.waiting_engine and self.current_pan is None:
            return
        self.waiting_engine = False
        self.current_pan = None
        text = message or "网盘引擎已退出，请重新连接后重试。"
        for entry in self.entries:
            if entry["candidate"] and entry["candidate"].source != "video" and entry["status"] in {
                "waiting",
                "parsing",
            }:
                entry.update(status="failed", message=text)
                self.set_row_status(entry, text, error=True)
        self.parsing = True
        self.advance()

    def set_row_status(self, entry, text, *, error=False):
        row = entry["row"]
        row.setText(3, text)
        row.setToolTip(3, text)
        row.setForeground(
            3,
            self.error_color if error
            else self.success_color if entry["status"] == "ready"
            else self.neutral_color,
        )

    def selected_entry(self):
        row = self.items.currentItem()
        if row is None:
            return None
        index = row.data(0, USER_ROLE)
        if not isinstance(index, int) or not 0 <= index < len(self.entries):
            return None
        return self.entries[index]

    @staticmethod
    def _clean_subtitle_tracks(value):
        """Keep only safe, distinct track metadata and order manual first."""
        found = {}
        for item in value if isinstance(value, (list, tuple)) else ():
            if not isinstance(item, dict):
                continue
            track = subtitle_download.normalize_track(
                {"language": item.get("language"), "kind": item.get("kind")}
            )
            if track is None:
                continue
            title = item.get("title")
            found.setdefault((track["language"], track["kind"]),
                             title.strip() if isinstance(title, str) else "")
        ordered = []
        for language in dict.fromkeys(lang for lang, _kind in found):
            for kind in ("manual", "automatic"):
                if (language, kind) in found:
                    ordered.append({
                        "language": language,
                        "kind": kind,
                        "title": found[(language, kind)],
                    })
        return ordered

    @staticmethod
    def _subtitle_label(track):
        source = subtitle_download.KIND_LABELS[track["kind"]]
        title = track.get("title") or track["language"]
        return title if source in title else f"{title}（{source}）"

    def refresh_subtitle_options(self, *_args, entry=None):
        """Show the track chooser only for a single video in subtitle mode."""
        if entry is None:
            entry = self.selected_entry()
        enabled = self.output_mode.currentData() == "subtitle" or (
            self.output_mode.currentData() == "video" and self.with_subs.isChecked())
        if (not enabled or entry is None
                or entry["status"] != "ready"
                or entry.get("mode") not in (None, "single")
                or len(entry.get("parts") or []) > 1):
            self.subtitle_track.clear()
            self.subtitle_track.hide()
            if self.notice.text() == NO_SUBTITLE:
                self.set_notice("")
            return
        tracks = self._clean_subtitle_tracks(entry.get("subtitle_tracks"))
        self.subtitle_track.clear()
        if not tracks:
            self.subtitle_track.hide()
            self.set_notice(NO_SUBTITLE)
            return
        for track in tracks:
            self.subtitle_track.addItem(
                self._subtitle_label(track),
                {"language": track["language"], "kind": track["kind"]},
            )
        self.subtitle_track.show()

    def attach_season(self, entry, outcome, ref, parts):
        season = self.clean_collection(outcome.get("season"), season=True)
        if not ref or not 1 < len(season) <= 1000:
            return
        current = next((item for item in season if item["url"] == ref.canonical_url(1)), None)
        if current is None:
            return
        temp = dict(collection=season)
        if len(parts) > 1:
            try:
                nested_parts.expand(temp, current, parts)
            except (ValueError, bilibili.PartError):
                return
        entry.update(season=temp["collection"], checked_indexes=set(), entry_states={})

    def toggle_season(self):
        entry = self.selected_entry()
        if not entry or not entry.get("season") or entry["status"] != "ready":
            return
        if entry["mode"] in {"single", "parts"}:
            entry["before_season"] = entry["mode"]
            entry["single_height"] = self.quality.currentData()
            entry.update(mode="collection", collection=entry["season"])
        else:
            entry.update(mode=entry.get("before_season", "single"), collection=[])
        self.show_detail(entry)
        if entry["mode"] == "single":
            self.quality.setCurrentIndex(max(0, self.quality.findData(entry.get("single_height"))))
        self.update_controls()

    def show_detail(self, entry=None):
        self.update_batch_example()
        self.preview_strip.bind_result()
        self.video_title.show()
        if entry is None:
            entry = self.selected_entry()
        self.video_box.hide()
        self.season_button.hide()
        self.pan_box.hide()
        self.retry_button.hide()
        self.retry_button.setText("重试此条")
        self.recovery_button.hide()
        self.parts_label.hide()
        self.parts_tree.hide()
        self.quality_note.hide()
        self.collection_label.hide()
        self.collection_tree.hide()
        self.collection_note.hide()
        # Only the visible mode's list may hold rows: a hidden list from a
        # previous entry must never be mistaken for the current selection.
        self.parts_tree.clear()
        self.collection_tree.clear()
        # A newly identified link or a different row must start from the
        # default video output; an earlier row's audio/cover choice never carries.
        self.output_mode.setCurrentIndex(0)
        self.set_output_visible(False)
        self.naming.setCurrentIndex(0)
        self.video_codec.clear()
        self.policy.setCurrentIndex(0)
        self.area.setCurrentIndex(0)
        for control in (self.with_cover, self.with_subs, self.with_danmaku, self.embed, self.skip_existing):
            control.setChecked(False)
        self.record_time.hide()
        self.add_button.setText("加入下载队列")
        self.refresh_output_modes(entry)
        if entry is not self.clip_owner:
            # Switching entries never reuses an earlier row's interval text.
            self.clip_owner = entry
            self.clip_start.clear()
            self.clip_end.clear()
        self.refresh_clip_options(entry=entry)
        self.subtitle_track.clear()
        self.subtitle_track.hide()
        self.set_quality_visible(True)
        if entry is None:
            self.detail_message.setText("选择上方条目查看选项。")
            return
        if entry["status"] == "issue":
            self.detail_message.setText(entry["message"])
            return
        if entry["candidate"] is None:
            self.detail_message.setText(entry["issue"].message)
            return
        status = entry["status"]
        retryable = status in {"failed", "cancelled"}
        if status == "failed":
            action, label = recovery(entry["candidate"], entry.get("message", ""))
            if action in ("network", "wait"):
                self.retry_button.setText(label)
            elif action and action != "pan":
                self.recovery_button.setText(label)
                self.recovery_button.show()
        if entry["candidate"].source == "video":
            if status == "ready" and entry.get("season"):
                self.season_button.setText("返回当前视频" if entry["mode"] == "collection"
                                           else f"合集选集（共 {len(entry['season'])} 集）")
                self.season_button.show()
            if entry.get("mode") in {"collection", "space", "favorites", "playlist", "douyin_series", "web", "gallery", "kuaishou", "x", "instagram", "xiaohongshu"}:
                self.show_collection_detail(entry)
                self.retry_button.setVisible(retryable)
                return
            multi = len(entry.get("parts") or []) > 1
            if status == "ready":
                self.video_title.setText(entry["title"])
                if not multi:
                    self.preview_strip.bind_result(entry.get("presentation"), entry.get("cover_key", ""),
                                                   entry.get("sizes"))
                    self.video_title.setVisible(not entry.get("presentation"))
                if multi:
                    states = entry.get("part_states") or {}
                    if any(state == "failed" for state in states.values()):
                        self.detail_message.setText(
                            "部分分 P 未加入队列，已保留勾选，可再次加入。"
                        )
                    elif states:
                        self.detail_message.setText(
                            "已加入部分分 P，勾选其他分 P 可继续加入。"
                        )
                    else:
                        self.detail_message.setText("解析成功，勾选分 P 后加入下载队列。")
                    self.fill_parts(entry)
                    self.parts_label.show()
                    self.parts_tree.show()
                    self.parts_tools.show()
                    self.quality_note.show()
                    self.set_quality_visible(False)
                else:
                    self.detail_message.setText("解析成功，选择清晰度后加入下载队列。")
                    self.quality.clear()
                    heights = entry["heights"]
                    self.quality.addItem(
                        "自动选择最佳清晰度" if heights else "自动选择（未提供分辨率）", None
                    )
                    for height in heights:
                        self.quality.addItem(f"{height}p", height)
                    if entry.get("is_live"):
                        self.detail_message.setText("直播按队列顺序录制。断流时尝试保留可播放片段，主动取消会丢弃本次录制。重试将从当前直播开始。")
                        self.add_button.setText("加入录制队列")
                        self.record_time.setCurrentIndex(
                            self.record_time.findData(entry.get("live_seconds", 300)))
                        self.record_time.show()
                    else:
                        if self.default_output in ("audio", "cover"):
                            self.output_mode.setCurrentIndex(self.output_mode.findData(self.default_output))
                        self.set_output_visible(True)
                        self.refresh_subtitle_options(entry=entry)
                self.video_box.show()
            elif status == "queued":
                self.detail_message.setText(
                    entry["message"] or "已加入下载队列，可在下载队列查看进度。"
                )
            elif status == "parsing":
                self.detail_message.setText("正在解析视频…")
            else:
                self.detail_message.setText(entry["message"])
        else:
            source = entry["candidate"].source
            self.pikpak_preview.setVisible(source == "pikpak" and status == "ready")
            self.pan_button.setText("打开 Telegram" if source == "telegram" else "在网盘页选择文件")
            if status == "ready":
                if source in ("telegram","pikpak"):
                    self.detail_message.setText(entry["message"])
                    self.pan_message.setText("登录后点击打开，仅加载有权限的媒体。" if source=="telegram"
                                             else "仅支持匿名下载公开图片、音频和短视频。也可用已安装的 CLI 预览目录。")
                elif source == "torrent":
                    self.detail_message.setText("已识别 BT，尚未连接其他节点。")
                    self.pan_message.setText("转到网盘页会开始磁力解析，其他节点可见网络地址。下载时可能上传分块。")
                elif source == "mega":
                    parts = mega_parts(entry["candidate"].url)
                    sub_note = (
                        "将请求打开该子节点；实际显示以引擎返回的标题和条目为准。"
                        if parts and parts[3] else ""
                    )
                    self.detail_message.setText(
                        "分享已解析，到网盘页选择文件后开始下载。" + sub_note
                    )
                    self.pan_message.setText(
                        f"{entry['title']}：无需登录；需要解密密钥时在网盘页粘贴 # 后的内容。"
                    )
                else:
                    self.detail_message.setText("分享已解析，到网盘页选择文件后开始下载。")
                    if source == "pan123":
                        self.pan_message.setText(
                            f"{entry['title']}：可先浏览目录；下载前需用 123 云盘 App 或微信扫码登录，"
                            "提取码需要时在网盘页重新输入。"
                        )
                    else:
                        self.pan_message.setText(f"{entry['title']}：提取码需要时在网盘页重新输入。")
                self.pan_box.show()
            elif status == "parsing":
                self.detail_message.setText("正在读取网盘分享…")
            else:
                self.detail_message.setText(entry["message"])
                if source == "mega":
                    self.pan_message.setText("可在网盘页粘贴 # 后的解密密钥后重新解析并选择文件。")
                else:
                    self.pan_message.setText("可在网盘页输入提取码后重新解析并选择文件。")
                self.pan_box.show()
        self.retry_button.setVisible(retryable)

    def show_collection_detail(self, entry):
        """Show a collection's, creator home's, favourites or playlist list; nothing is checked."""
        status = entry["status"]
        mode = entry.get("mode")
        space = mode == "space"
        favorites = mode == "favorites"
        playlist = mode == "playlist"
        web = mode == "web"
        gallery = mode == "gallery"
        kuaishou = mode == "kuaishou"
        xpost = mode == "x"
        instag = mode == "instagram"
        xhs = mode == "xiaohongshu"
        self.video_title.setText(entry["title"])
        if xhs:
            self.collection_tree.setAccessibleName("小红书图文媒体列表")
            self.collection_label.setText(
                "勾选要下载的图片或实况视频，仅勾选的条目会加入下载队列："
            )
            self.collection_note.setText(
                "按笔记顺序排列：一张图只算一项，实况视频紧跟对应图片；"
                "默认不勾选。打开图集时会读取预览，仅勾选项加入下载队列。"
            )
        elif xpost or instag:
            self.collection_tree.setAccessibleName(
                "Instagram 帖子媒体列表" if instag else "X 帖子媒体列表"
            )
            self.collection_label.setText(
                "勾选要下载的图片或视频，仅勾选的条目会加入下载队列："
            )
            self.collection_note.setText(
                "按原帖媒体顺序排列：图片与视频按原帖顺序；"
                "默认不勾选。打开图集时会读取预览，仅勾选项加入下载队列。"
            )
        elif gallery or kuaishou:
            self.collection_tree.setAccessibleName(
                "快手图文媒体列表" if kuaishou else "抖音图文媒体列表"
            )
            self.collection_label.setText(
                "勾选要下载的图片或背景音乐，仅勾选的条目会加入下载队列："
                if kuaishou else
                "勾选要下载的图片、实况视频或背景音乐，仅勾选的条目会加入下载队列："
            )
            self.collection_note.setText(
                "按图文顺序排列：图片按作品顺序，背景音乐在末尾；"
                "默认不勾选。打开图集时会读取预览，仅勾选项加入下载队列。"
                if kuaishou else
                "按图文顺序排列：一张图只算一项，实况视频紧跟对应图片，背景音乐在末尾；"
                "默认不勾选。打开图集时会读取预览，仅勾选项加入下载队列。"
            )
        elif web:
            self.collection_tree.setAccessibleName("网页媒体列表")
            self.collection_label.setText(
                "勾选要下载的视频或音频，仅勾选的条目会加入下载队列："
            )
            self.collection_note.setText(
                "只列出网页中直接声明的同源视频或音频直链；默认不勾选，"
                "未勾选的媒体不会被请求。"
            )
            if web_media.social_site(entry["candidate"].url):
                self.collection_note.setText("仅列出页面公开声明的音视频。带临时签名或指定跨域来源的媒体在下载时会重新读取页面。")
        elif mode == "douyin_series":
            self.collection_tree.setAccessibleName("抖音分集列表")
            self.collection_label.setText("勾选抖音作品，按批量画质上限下载：")
            self.collection_note.setText("仅列出页面公开且可验证的分集，可能不完整。未展开的分页和受限作品不会自动请求。")
        elif playlist:
            self.collection_tree.setAccessibleName("YouTube 播放列表")
            self.collection_label.setText(
                "勾选要下载的视频，按批量画质设置入队："
            )
            self.collection_note.setText(
                "只列出可用的公开视频；私密、已删除和不可用视频不会显示。"
                "每条视频独立入队；长标题保留序号。"
            )
        elif favorites:
            self.collection_tree.setAccessibleName("收藏夹列表")
            self.collection_label.setText(
                "勾选要下载的收藏投稿，按批量画质设置入队："
            )
            self.collection_note.setText(
                "只列出可用的公开视频投稿；失效、不可用和非视频条目不会显示。"
                "每条投稿独立入队；投稿自身多 P 时按既有单投稿默认下载 P1，长标题保留序号。"
            )
        else:
            self.collection_tree.setAccessibleName("主页投稿列表" if space else "合集列表")
            self.collection_label.setText(
                "勾选要下载的投稿，按批量画质设置入队："
            )
            self.collection_note.setText(
                "每条投稿独立入队；投稿自身多 P 时按既有单投稿默认下载 P1，长标题保留序号。"
            )
        if status == "ready":
            states = entry.get("entry_states") or {}
            noun = "媒体" if web or gallery or kuaishou or xpost or instag or xhs else "投稿"
            unavailable = int(entry.get("unavailable_count") or 0)
            if unavailable and (xpost or instag):
                # Never present a partial list as the whole post.
                self.collection_note.setText(
                    f"按原帖媒体顺序排列：图片与视频按原帖顺序；"
                    f"另有 {unavailable} 个媒体暂不支持（如仅有流媒体地址），"
                    "默认不勾选。打开图集时会读取预览，仅勾选项加入下载队列。"
                )
            if any(state == "failed" for state in states.values()):
                self.detail_message.setText(f"部分{noun}未加入队列，已保留勾选，可再次加入。")
            elif states:
                self.detail_message.setText(f"已加入部分{noun}，勾选其他{noun}可继续加入。")
            else:
                self.detail_message.setText(f"识别成功，勾选{noun}后加入下载队列。")
            self.fill_collection(entry)
            self.collection_label.show()
            self.collection_tree.show()
            self.collection_picker.setVisible(mode in episode_bridge.COLLECTIONS and episode_bridge.available())
            self.gallery_picker.setVisible(mode in gallery_bridge.MODES and gallery_bridge.available())
            nested = mode in {"collection", "space", "favorites"}
            self.expand_button.setVisible(nested)
            if nested:
                self.collection_note.setText("点选投稿可展开分 P。未展开时只下载该行对应的分 P，普通投稿默认为 P1。")
            animated = xpost and any(row.get("animated") for row in entry["collection"])
            self.animation_format.setVisible(animated)
            if animated:
                self.animation_format.setCurrentIndex(1 if entry.get("animation_format") == "mp4" else 0)
            self.collection_tools.show()
            self.collection_note.show()
            self.set_quality_visible(False)
            self.video_box.show()
        elif status == "queued":
            self.detail_message.setText(
                entry["message"] or "已加入下载队列，可在下载队列查看进度。"
            )
        elif status == "parsing":
            self.detail_message.setText(
                "正在读取小红书图文…" if xhs else (
                    "正在读取 Instagram 帖子…" if instag else (
                        "正在读取 X 帖子…" if xpost else (
                            "正在读取快手图文…" if kuaishou else (
                                "正在读取抖音图文…" if gallery else (
                                    "正在识别网页媒体…" if web else (
                                        "正在读取播放列表…" if playlist else (
                                            "正在读取收藏夹列表…" if favorites else (
                                                "正在读取主页投稿列表…" if space else "正在读取合集列表…"
                                            )
                                        )
                                    )
                                )
                            )
                        )
                    )
                )
            )
        else:
            self.detail_message.setText(entry["message"])

    def fill_parts(self, entry):
        self.filling_parts = True
        try:
            self.parts_tree.clear()
            checked = set(entry.get("checked_pages") or ())
            states = entry.get("part_states") or {}
            for part in entry["parts"]:
                state = states.get(part["page"])
                if state == "done":
                    suffix = "（已加入队列）"
                elif state == "failed":
                    suffix = "（上次未加入）"
                else:
                    suffix = ""
                item = QTreeWidgetItem([f"P{part['page']}", part["title"] + suffix])
                item.setData(0, USER_ROLE, part["page"])
                flags = item.flags() | Qt.ItemFlag.ItemIsUserCheckable
                if state == "done":
                    # A part that is already queued stays listed but cannot be
                    # selected again for this parse result.
                    flags &= ~Qt.ItemFlag.ItemIsEnabled
                item.setFlags(flags)
                item.setCheckState(
                    0,
                    Qt.CheckState.Checked if part["page"] in checked else Qt.CheckState.Unchecked,
                )
                self.parts_tree.addTopLevelItem(item)
        finally:
            self.filling_parts = False

    def fill_collection(self, entry):
        self.filling_collection = True
        try:
            self.collection_tree.clear()
            checked = set(entry.get("checked_indexes") or ())
            states = entry.get("entry_states") or {}
            for item in entry["collection"]:
                state = states.get(item["index"])
                if state == "done":
                    suffix = "（已加入队列）"
                elif state == "failed":
                    suffix = "（上次未加入）"
                else:
                    suffix = ""
                title = item["title"]
                if entry.get("mode") == "web" and item.get("media_kind"):
                    label = "视频" if item["media_kind"] == "video" else "音频"
                    title = f"{label} {title}"
                row = QTreeWidgetItem([str(item["index"]), title + suffix])
                row.setData(0, USER_ROLE, item["index"])
                flags = row.flags() | Qt.ItemFlag.ItemIsUserCheckable
                if state == "done":
                    # A submission that already has a task stays listed but
                    # cannot be selected again for this parse result.
                    flags &= ~Qt.ItemFlag.ItemIsEnabled
                row.setFlags(flags)
                row.setCheckState(
                    0,
                    Qt.CheckState.Checked
                    if item["index"] in checked else Qt.CheckState.Unchecked,
                )
                self.collection_tree.addTopLevelItem(row)
        finally:
            self.filling_collection = False

    def choose_directory(self):
        folder = QFileDialog.getExistingDirectory(self, "选择视频保存目录", self.directory.text())
        if folder:
            self.directory.setText(folder)

    def open_output_confirmation(self):
        entry = self.selected_entry()
        if not entry or entry["status"] != "ready" or self.output_field.isHidden():
            return
        from .output_confirmation import Confirmation
        dialog = Confirmation(self, entry)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def update_batch_example(self, *_):
        self.batch_example.hide()
        if self.batch_naming.isHidden() or not self.batch_naming.selection():
            return
        entry = self.selected_entry()
        if not entry or entry["status"] != "ready":
            return
        rows = entry.get("parts") or []
        if entry.get("mode") in episode_bridge.COLLECTIONS:
            rows = entry.get("collection") or []
        elif entry.get("mode") not in {"single", "parts"}:
            return
        item = rows[0] if rows else None
        try:
            stem = self.batch_options(entry, item)["output"]["stem"]
            text = f"批量命名示例（仅视频）  {stem}  ·  扩展名按成品确定"
        except ValueError as error:
            text = str(error)
        self.batch_example.setText(text)
        self.batch_example.show()

    def batch_options(self, entry, item=None):
        from .output_plan import batch_output
        row = item if item is not None else entry
        candidate = entry.get("candidate")
        url = row.get("url") or entry.get("enqueue_url") or (
            candidate.url if candidate is not None else None)
        options = limit_options(self.batch_quality.currentData())
        if url:
            options.update(bili_batch.options(self.bili_settings, url))
        if self.batch_policy.currentData():
            options["policy"] = self.batch_policy.currentData()
        if self.number_files.isChecked() and item is not None:
            options["output_stem"] = video_output.numbered(entry, row, self.directory.text())
        options.update(batch_output(self.batch_naming.selection(), self.directory.text(), entry, item))
        return options

    def add_video(self):
        """Queue the selected entry. Bound directly to a button, so no args."""
        self.add_entry(self.selected_entry())

    def add_entry(self, entry, *, bulk=False):
        """Queue one entry; shared by the button and the bulk action."""
        if entry is None or entry["status"] != "ready":
            return
        if entry.get("mode") == "gallery":
            self.add_gallery(entry)
            return
        if entry.get("mode") == "kuaishou":
            self.add_kuaishou_gallery(entry)
            return
        if entry.get("mode") == "x":
            self.add_x_gallery(entry)
            return
        if entry.get("mode") == "instagram":
            self.add_instagram_gallery(entry)
            return
        if entry.get("mode") == "xiaohongshu":
            self.add_xiaohongshu_gallery(entry)
            return
        if entry.get("mode") == "web":
            self.add_web_media(entry)
            return
        if entry.get("mode") in {"collection", "space", "favorites", "playlist", "douyin_series"}:
            self.add_collection(entry)
            return
        if len(entry.get("parts") or []) > 1:
            self.add_parts(entry)
            return
        url = entry.get("enqueue_url") or entry["candidate"].url
        # The queue keeps the original private URL only in a process-private
        # map; the entry itself stores the safe canonical/reopen URL.
        enqueue_target = entry.get("source_url") or url
        mode = "video" if bulk else self.output_mode.currentData()
        audio = mode in ("audio", "original_audio")
        cover = mode == "cover"
        subtitle = mode == "subtitle"
        danmaku = mode == "danmaku"
        clip = mode == "clip"
        if danmaku and not self.danmaku_enabled(entry):
            self.set_notice("该条目不支持仅弹幕下载。", error=True)
            return
        clip_range = None
        if clip:
            if not self.clip_usable(entry):
                self.set_notice("这条视频暂时不能下载片段，请选择其他输出方式。", error=True)
                return
            try:
                clip_range = clip_download.parse_range(
                    self.clip_start.text(), self.clip_end.text(),
                    duration_ms=clip_download.duration_from_request(entry.get("duration_ms")),
                )
            except clip_download.ClipError as error:
                # The typed text is left exactly as the user wrote it.
                self.set_notice(str(error), error=True)
                return
        name = entry["title"] or "未命名视频"
        if audio:
            # Only this new task's queue name advertises MP3; the history
            # record stays bound to the original video address below.
            name += "（原音轨）" if mode == "original_audio" else "（MP3音频）"
        elif cover:
            # The cover task is marked as such; its history record and the
            # queued address remain the original canonical video link.
            name = f"{name}（封面）"
        elif subtitle:
            name = f"{name}（字幕）"
        elif danmaku:
            name = f"{name}（弹幕）"
        elif clip:
            # The new task carries the selected interval; its history record
            # still stays bound to the original canonical video address.
            name = f"{name}（{clip_download.name_label(clip_range)}）"
        try:
            extra = self.batch_options(entry) if bulk else {}
        except ValueError as error:
            self.set_notice(str(error), error=True)
            return
        if bulk:
            extra.update(bili_batch.options(self.bili_settings, url))
        if bulk and self.batch_policy.currentData():
            extra["policy"] = self.batch_policy.currentData()
        if entry.get("is_live"):
            if bulk or not live_capture.site(url):
                self.set_notice("请单独选择支持的直播链接和录制时长。", error=True)
                return
            seconds = self.record_time.currentData()
            name = f"{name}（直播录制 {seconds // 60} 分钟）"
            extra = dict(operation="record_live", live_seconds=seconds)
        elif mode == "comments":
            name += "（公开评论样本）"
            extra["operation"] = "download_comments"
        elif mode == "video" and not bulk:
            if self.policy.currentData():
                extra["policy"] = self.policy.currentData()
            codec = self.video_codec.currentData()
            if codec:
                extra["video_codec"] = codec
            if self.skip_existing.isChecked():
                extra["skip_existing"] = True
            attachments = {}
            if self.with_cover.isChecked():
                attachments["download_cover"] = True
            if self.with_danmaku.isChecked() and self.danmaku_enabled(entry):
                attachments["download_danmaku"] = True
                if self.area.currentData():
                    extra["area"] = self.area.currentData()
            if self.with_subs.isChecked():
                track = subtitle_download.normalize_track(self.subtitle_track.currentData())
                if not track:
                    self.set_notice("请先选择附带的字幕轨道。", error=True)
                    return
                attachments["download_subtitle"] = track
                if self.embed.isChecked():
                    extra["embed"] = True
            if attachments:
                extra["attachments"] = attachments
            if self.naming.currentIndex() > 0:
                try:
                    extra["output_stem"] = self.planned_name(entry, self.naming.currentIndex())
                except ValueError as error:
                    self.set_notice(str(error), error=True)
                    return
            size = (entry.get("sizes") or {}).get(str(self.quality.currentData() or "auto"))
            if not codec and "policy" not in extra and type(size) is int and 0 < size < 2**63:
                extra["expected_size"] = size
        elif audio:
            extra["operation"] = "download_original_audio" if mode == "original_audio" else "download_audio"
        elif cover:
            extra["operation"] = "download_cover"
        elif subtitle:
            track = subtitle_download.normalize_track(self.subtitle_track.currentData())
            if track is None:
                self.set_notice("请选择有效的字幕轨道后再加入队列。", error=True)
                return
            extra["operation"] = "download_subtitle"
            extra["subtitle_track"] = track
        elif danmaku:
            extra["operation"] = "download_danmaku"
            if self.area.currentData():
                extra["area"] = self.area.currentData()
                name += f" ASS {self.area.currentData()}%"
        elif clip:
            extra["operation"] = "download_clip"
            extra["clip_range"] = clip_range
        task = self.video.enqueue(
            url=enqueue_target,
            name=name,
            directory=self.directory.text(),
            # A clip keeps the chosen clarity; audio/cover/subtitle/danmaku ignore it.
            height=None if bulk or audio or cover or subtitle or danmaku or mode == "comments" else self.quality.currentData(),
            **extra,
        )
        if task is None:
            self.set_notice(self.video.error or "无法加入下载队列。", error=True)
            return
        card = self.preview_strip
        snapshot = with_quality(entry.get("presentation"), task.get("height"), entry.get("sizes", {}))
        if mode in {"audio", "original_audio", "cover", "subtitle", "danmaku", "clip", "comments"}:
            snapshot = entry.get("presentation")
        card.media.remember("task", task["id"], snapshot, entry.get("cover_key", ""), self.previews,
                            entry.get("public_cover"))
        if entry["history_id"]:
            self.history.bind(entry["history_id"], task["id"])
        entry.update(status="queued", message="已加入下载队列")
        self.set_row_status(entry, "已加入下载队列。")
        if not bulk:
            self.show_detail(entry)
        self.set_notice("已加入下载队列，可在下载队列查看进度。")

    def add_all_ready(self):
        """Queue every entry that is already parsed and still waiting.

        Entries that need a net-disk page, a manual selection or a retry are
        left untouched and reported, so one bulk run never hides a problem.
        """
        if self.parsing or self.job.active:
            self.set_notice("正在解析，请稍后再批量加入。", error=True)
            return
        if not self.video.writable or not self.directory.text():
            self.set_notice("无法批量加入：保存目录不可用。", error=True)
            return
        queued = 0
        skipped = []
        if self.batch_naming.selection() and any(
                e.get("mode") == "single" and e["status"] == "ready" for e in self.entries):
            try:
                self.batch_options({})
            except ValueError as error:
                self.set_notice(str(error), error=True)
                return
        for entry in list(self.entries):
            if entry["candidate"] is None:
                continue
            if entry["candidate"].source != "video":
                skipped.append("网盘分享")
                continue
            if entry["status"] != "ready":
                skipped.append("未解析成功")
                continue
            if entry.get("mode") in {"collection", "space", "favorites", "playlist", "douyin_series"}:
                skipped.append("合集类")
                continue
            if entry.get("is_live"):
                skipped.append("直播须单独选择时长")
                continue
            if len(entry.get("parts") or []) > 1:
                skipped.append("多 P 视频")
                continue
            if entry.get("mode") != "single":
                if entry.get("checked_indexes"):
                    self.add_entry(entry, bulk=True)
                    if entry["status"] == "queued":
                        queued += 1
                        continue
                skipped.append("需单独勾选的媒体")
                continue
            limit = self.batch_quality.currentData()
            heights = entry.get("heights") or []
            if limit and heights and not any(type(h) is int and 0 < h <= limit for h in heights):
                skipped.append(f"无 {limit}p 以内画质")
                continue
            self.add_entry(entry, bulk=True)
            if entry["status"] == "queued":
                queued += 1
            else:
                skipped.append(self.video.error or "入队失败")
        self.show_detail()
        if queued:
            message = f"已加入 {queued} 条到下载队列。"
            if skipped:
                unique = "、".join(sorted(set(skipped)))
                message += f"未处理：{unique}，请单独勾选后加入。"
                self.set_notice(message, error=True)
            else:
                self.set_notice(message)
        else:
            reason = "、".join(sorted(set(skipped))) or "请先解析并选择具体分 P"
            self.set_notice(f"没有可批量加入的条目：{reason}。", error=True)

    def add_parts(self, entry):
        """Queue each checked part as its own task; one failure keeps the rest.

        A part that was already queued for this parse result is skipped, so a
        retry after a partial failure only adds the missing parts. The entry
        stays ``ready`` while any checked part is still missing, which keeps
        the failed selection reusable; it becomes ``queued`` only once every
        checked part has a task.
        """
        checked = set(entry.get("checked_pages") or ())
        states = entry.setdefault("part_states", {})
        selected = [
            part for part in entry["parts"]
            if part["page"] in checked and states.get(part["page"]) != "done"
        ]
        if not selected:
            if checked and all(states.get(page) == "done" for page in checked):
                entry.update(status="queued", message="选定的分 P 已全部加入下载队列")
                self.set_row_status(entry, entry["message"] + "。")
                self.set_notice(entry["message"] + "。")
                self.show_detail(entry)
            else:
                self.set_notice("请先勾选至少一个分 P。", error=True)
            return
        added = 0
        failures = []
        try:
            options = [self.batch_options(entry, row) for row in selected]
        except ValueError as error:
            self.set_notice(str(error), error=True)
            return
        for part, extra in zip(selected, options, strict=True):
            name = self.part_name(entry, part)
            task = self.video.enqueue(
                url=part["url"], name=name, directory=self.directory.text(), height=None,
                **extra
            )
            if task is None:
                # Capture the reason now: a later successful commit clears the
                # queue's shared error field.
                reason = self.video.error or "请检查保存目录和可用空间。"
                states[part["page"]] = "failed"
                failures.append((part["page"], reason))
                continue
            states[part["page"]] = "done"
            added += 1
            history_id = self.history.record_parsed(
                "video", reopen_url_for("video", part["url"]), name
            )
            if history_id:
                self.history.bind(history_id, task["id"])
        pending = [page for page in checked if states.get(page) != "done"]
        if pending:
            entry.update(
                status="ready",
                message=f"已加入 {added} 个分 P，还有 {len(pending)} 个未加入",
            )
        else:
            entry.update(status="queued",
                         message=f"已加入 {len(checked)} 个分 P 下载队列")
        if failures:
            reasons = []
            for _page, reason in failures:
                if reason not in reasons:
                    reasons.append(reason)
            text = f"{len(failures)} 个分 P 未能加入队列：" + "；".join(reasons)
            if added:
                text += f"（本次已加入 {added} 个）"
            self.set_notice(text, error=True)
        elif added:
            self.set_notice(f"已将 {added} 个分 P 加入下载队列，可在下载队列查看各自进度。")
        self.set_row_status(entry, entry["message"] + "。", error=bool(failures))
        self.show_detail(entry)

    def part_name(self, entry, part):
        # The page marker leads the name so the 160-character limit can never
        # cut it off; long titles and same-named parts stay distinguishable.
        name = f"P{part['page']} {entry['title']} {part['title']}".strip()
        return name[:160].rstrip()

    def add_collection(self, entry):
        """Queue each checked submission as its own single-video task.

        Mirrors :meth:`add_parts`: a submission that already has a task is
        skipped so a retry after a partial failure only adds the missing ones,
        and every accepted task gets its own history record and binding. Each
        submission observes the selected resolution ceiling. Expanded rows carry
        explicit part URLs. Unexpanded ordinary submissions default to P1.
        """
        checked = set(entry.get("checked_indexes") or ())
        states = entry.setdefault("entry_states", {})
        selected = [
            item for item in entry["collection"]
            if item["index"] in checked and states.get(item["index"]) != "done"
        ]
        if not selected:
            if checked and all(states.get(index) == "done" for index in checked):
                entry.update(status="queued", message="选定的投稿已全部加入下载队列")
                self.set_row_status(entry, entry["message"] + "。")
                self.set_notice(entry["message"] + "。")
                self.show_detail(entry)
            else:
                self.set_notice("请先勾选至少一条投稿。", error=True)
            return
        added = 0
        failures = []
        try:
            options = [self.batch_options(entry, row) for row in selected]
        except ValueError as error:
            self.set_notice(str(error), error=True)
            return
        for item, extra in zip(selected, options, strict=True):
            name = self.collection_name(entry, item)
            task = self.video.enqueue(
                url=item["url"], name=name, directory=self.directory.text(), height=None,
                **extra
            )
            if task is None:
                # Capture the reason now: a later successful commit clears the
                # queue's shared error field.
                reason = self.video.error or "请检查保存目录和可用空间。"
                states[item["index"]] = "failed"
                failures.append((item["index"], reason))
                continue
            states[item["index"]] = "done"
            added += 1
            history_id = self.history.record_parsed(
                "video", reopen_url_for("video", item["url"]), name
            )
            if history_id:
                self.history.bind(history_id, task["id"])
        pending = [index for index in checked if states.get(index) != "done"]
        if pending:
            entry.update(
                status="ready",
                message=f"已加入 {added} 条投稿，还有 {len(pending)} 条未加入",
            )
        else:
            entry.update(status="queued",
                         message=f"已加入 {len(checked)} 条投稿下载队列")
        if failures:
            reasons = []
            for _index, reason in failures:
                if reason not in reasons:
                    reasons.append(reason)
            text = f"{len(failures)} 条投稿未能加入队列：" + "；".join(reasons)
            if added:
                text += f"（本次已加入 {added} 条）"
            self.set_notice(text, error=True)
        elif added:
            self.set_notice(f"已将 {added} 条投稿加入下载队列，可在下载队列查看各自进度。")
        self.set_row_status(entry, entry["message"] + "。", error=bool(failures))
        self.show_detail(entry)

    def collection_name(self, entry, item):
        # The list index leads the name so the 160-character limit can never
        # cut it off; long titles stay identifiable by their position.
        name = f"{item['index']} {entry['title']} {item['title']}".strip()
        return name[:160].rstrip()

    def add_web_media(self, entry):
        """Queue each checked media link of one page as its own web download.

        Every accepted task binds to the page's single history record, so a
        restart lists all finished files under that page. A media item that
        already has a task is never queued twice, and only checked items are
        passed to the worker; nothing else is requested.
        """
        checked = set(entry.get("checked_indexes") or ())
        states = entry.setdefault("entry_states", {})
        selected = [
            item for item in entry["collection"]
            if item["index"] in checked and states.get(item["index"]) != "done"
        ]
        if not selected:
            if checked and all(states.get(index) == "done" for index in checked):
                entry.update(status="queued", message="选定的媒体已全部加入下载队列")
                self.set_row_status(entry, entry["message"] + "。")
                self.set_notice(entry["message"] + "。")
                self.show_detail(entry)
            else:
                self.set_notice("请先勾选至少一个媒体。", error=True)
            return
        added = 0
        failures = []
        for item in selected:
            name = self.collection_name(entry, item)
            task = self.video.enqueue(
                url=item["url"], name=name, directory=self.directory.text(),
                height=None, operation="download_web_media",
            )
            if task is None:
                reason = self.video.error or "请检查保存目录和可用空间。"
                states[item["index"]] = "failed"
                failures.append((item["index"], reason))
                continue
            states[item["index"]] = "done"
            added += 1
            if entry["history_id"]:
                self.history.bind(entry["history_id"], task["id"])
        pending = [index for index in checked if states.get(index) != "done"]
        if pending:
            entry.update(
                status="ready",
                message=f"已加入 {added} 个媒体，还有 {len(pending)} 个未加入",
            )
        else:
            entry.update(status="queued",
                         message=f"已加入 {len(checked)} 个媒体下载队列")
        if failures:
            reasons = []
            for _index, reason in failures:
                if reason not in reasons:
                    reasons.append(reason)
            text = f"{len(failures)} 个媒体未能加入队列：" + "；".join(reasons)
            if added:
                text += f"（本次已加入 {added} 个）"
            self.set_notice(text, error=True)
        elif added:
            self.set_notice(f"已将 {added} 个媒体加入下载队列，可在下载队列查看各自进度。")
        self.set_row_status(entry, entry["message"] + "。", error=bool(failures))
        self.show_detail(entry)

    def add_gallery(self, entry):
        """Queue each checked media of one Douyin post as its own task.

        The queue address is the canonical post address plus its internal
        ``#media=`` selection, so no CDN query or media address is ever stored
        in the queue or history; the worker re-reads the post when the task
        runs.  Every accepted task binds to the post's single history record,
        and an item that already has a task is never queued twice, which keeps
        a partial failure re-usable.
        """
        checked = set(entry.get("checked_indexes") or ())
        states = entry.setdefault("entry_states", {})
        selected = [
            item for item in entry["collection"]
            if item["index"] in checked and states.get(item["index"]) != "done"
        ]
        if not selected:
            if checked and all(states.get(index) == "done" for index in checked):
                entry.update(status="queued", message="选定的媒体已全部加入下载队列")
                self.set_row_status(entry, entry["message"] + "。")
                self.set_notice(entry["message"] + "。")
                self.show_detail(entry)
            else:
                self.set_notice("请先勾选至少一个媒体。", error=True)
            return
        post_url = entry.get("canonical_url") or entry["candidate"].url
        added = 0
        failures = []
        for item in selected:
            name = self.collection_name(entry, item)
            try:
                url = douyin_gallery.selection_url(post_url, item["selection"])
            except douyin_gallery.GalleryError:
                states[item["index"]] = "failed"
                failures.append((item["index"], "媒体选择无效，请重新识别作品。"))
                continue
            task = self.video.enqueue(
                url=url, name=name, directory=self.directory.text(),
                height=None, operation="download_douyin_media",
            )
            if task is None:
                reason = self.video.error or "请检查保存目录和可用空间。"
                states[item["index"]] = "failed"
                failures.append((item["index"], reason))
                continue
            states[item["index"]] = "done"
            gallery_bridge.remember_task(self, entry, item, task)
            added += 1
            if entry["history_id"]:
                self.history.bind(entry["history_id"], task["id"])
        pending = [index for index in checked if states.get(index) != "done"]
        if pending:
            entry.update(
                status="ready",
                message=f"已加入 {added} 个媒体，还有 {len(pending)} 个未加入",
            )
        else:
            entry.update(status="queued",
                         message=f"已加入 {len(checked)} 个媒体下载队列")
        if failures:
            reasons = []
            for _index, reason in failures:
                if reason not in reasons:
                    reasons.append(reason)
            text = f"{len(failures)} 个媒体未能加入队列：" + "；".join(reasons)
            if added:
                text += f"（本次已加入 {added} 个）"
            self.set_notice(text, error=True)
        elif added:
            self.set_notice(f"已将 {added} 个媒体加入下载队列，可在下载队列查看各自进度。")
        self.set_row_status(entry, entry["message"] + "。", error=bool(failures))
        self.show_detail(entry)

    def add_kuaishou_gallery(self, entry):
        """Queue each checked media of one Kuaishou post as its own task.

        The queue address is the canonical post address plus its internal
        ``#media=`` selection, so no CDN query or media address is ever stored
        in the queue or history; the worker re-reads the post when the task
        runs.  Every accepted task binds to the post's single history record,
        and an item that already has a task is never queued twice, which keeps
        a partial failure re-usable.
        """
        checked = set(entry.get("checked_indexes") or ())
        states = entry.setdefault("entry_states", {})
        selected = [
            item for item in entry["collection"]
            if item["index"] in checked and states.get(item["index"]) != "done"
        ]
        if not selected:
            if checked and all(states.get(index) == "done" for index in checked):
                entry.update(status="queued", message="选定的媒体已全部加入下载队列")
                self.set_row_status(entry, entry["message"] + "。")
                self.set_notice(entry["message"] + "。")
                self.show_detail(entry)
            else:
                self.set_notice("请先勾选至少一个媒体。", error=True)
            return
        post_url = entry.get("canonical_url") or entry["candidate"].url
        added = 0
        failures = []
        for item in selected:
            name = self.collection_name(entry, item)
            try:
                url = kuaishou_gallery.selection_url(post_url, item["selection"])
            except kuaishou_gallery.KuaishouError:
                states[item["index"]] = "failed"
                failures.append((item["index"], "媒体选择无效，请重新识别作品。"))
                continue
            task = self.video.enqueue(
                url=url, name=name, directory=self.directory.text(),
                height=None, operation="download_kuaishou_media",
            )
            if task is None:
                reason = self.video.error or "请检查保存目录和可用空间。"
                states[item["index"]] = "failed"
                failures.append((item["index"], reason))
                continue
            states[item["index"]] = "done"
            gallery_bridge.remember_task(self, entry, item, task)
            added += 1
            if entry["history_id"]:
                self.history.bind(entry["history_id"], task["id"])
        pending = [index for index in checked if states.get(index) != "done"]
        if pending:
            entry.update(
                status="ready",
                message=f"已加入 {added} 个媒体，还有 {len(pending)} 个未加入",
            )
        else:
            entry.update(status="queued",
                         message=f"已加入 {len(checked)} 个媒体下载队列")
        if failures:
            reasons = []
            for _index, reason in failures:
                if reason not in reasons:
                    reasons.append(reason)
            text = f"{len(failures)} 个媒体未能加入队列：" + "；".join(reasons)
            if added:
                text += f"（本次已加入 {added} 个）"
            self.set_notice(text, error=True)
        elif added:
            self.set_notice(f"已将 {added} 个媒体加入下载队列，可在下载队列查看各自进度。")
        self.set_row_status(entry, entry["message"] + "。", error=bool(failures))
        self.show_detail(entry)

    def add_x_gallery(self, entry):
        """Queue each checked media of one X post as its own task.

        The queue address is the canonical post address plus its internal
        ``#media=`` selection, so no CDN query or media address is ever stored
        in the queue or history; the worker re-reads the post when the task
        runs.  Every accepted task binds to the post's single history record,
        and an item that already has a task is never queued twice, which keeps
        a partial failure re-usable.
        """
        checked = set(entry.get("checked_indexes") or ())
        states = entry.setdefault("entry_states", {})
        selected = [
            item for item in entry["collection"]
            if item["index"] in checked and states.get(item["index"]) != "done"
        ]
        if not selected:
            if checked and all(states.get(index) == "done" for index in checked):
                entry.update(status="queued", message="选定的媒体已全部加入下载队列")
                self.set_row_status(entry, entry["message"] + "。")
                self.set_notice(entry["message"] + "。")
                self.show_detail(entry)
            else:
                self.set_notice("请先勾选至少一个媒体。", error=True)
            return
        post_url = entry.get("canonical_url") or entry["candidate"].url
        added = 0
        failures = []
        for item in selected:
            name = self.collection_name(entry, item)
            try:
                url = x_gallery.selection_url(post_url, item["selection"])
                if item.get("animated") and entry.get("animation_format", "gif") == "gif":
                    url += ".gif"
                    name = "GIF · " + name[:154]
            except x_gallery.GalleryError:
                states[item["index"]] = "failed"
                failures.append((item["index"], "媒体选择无效，请重新识别帖子。"))
                continue
            task = self.video.enqueue(
                url=url, name=name, directory=self.directory.text(),
                height=None, operation="download_x_media",
            )
            if task is None:
                reason = self.video.error or "请检查保存目录和可用空间。"
                states[item["index"]] = "failed"
                failures.append((item["index"], reason))
                continue
            states[item["index"]] = "done"
            gallery_bridge.remember_task(self, entry, item, task)
            added += 1
            if entry["history_id"]:
                self.history.bind(entry["history_id"], task["id"])
        pending = [index for index in checked if states.get(index) != "done"]
        if pending:
            entry.update(
                status="ready",
                message=f"已加入 {added} 个媒体，还有 {len(pending)} 个未加入",
            )
        else:
            entry.update(status="queued",
                         message=f"已加入 {len(checked)} 个媒体下载队列")
        if failures:
            reasons = []
            for _index, reason in failures:
                if reason not in reasons:
                    reasons.append(reason)
            text = f"{len(failures)} 个媒体未能加入队列：" + "；".join(reasons)
            if added:
                text += f"（本次已加入 {added} 个）"
            self.set_notice(text, error=True)
        elif added:
            self.set_notice(f"已将 {added} 个媒体加入下载队列，可在下载队列查看进度。")
        self.set_row_status(entry, entry["message"] + "。", error=bool(failures))
        self.show_detail(entry)

    def add_instagram_gallery(self, entry):
        """Queue each checked media of one Instagram post as its own task.

        The queue address is the canonical post address plus its internal
        ``#media=`` selection, so no CDN query or media address is ever stored
        in the queue or history; the worker re-reads the post when the task
        runs.  Every accepted task binds to the post's single history record,
        and an item that already has a task is never queued twice, which keeps
        a partial failure re-usable.
        """
        checked = set(entry.get("checked_indexes") or ())
        states = entry.setdefault("entry_states", {})
        selected = [
            item for item in entry["collection"]
            if item["index"] in checked and states.get(item["index"]) != "done"
        ]
        if not selected:
            if checked and all(states.get(index) == "done" for index in checked):
                entry.update(status="queued", message="选定的媒体已全部加入下载队列")
                self.set_row_status(entry, entry["message"] + "。")
                self.set_notice(entry["message"] + "。")
                self.show_detail(entry)
            else:
                self.set_notice("请先勾选至少一个媒体。", error=True)
            return
        post_url = entry.get("canonical_url") or entry["candidate"].url
        added = 0
        failures = []
        for item in selected:
            name = self.collection_name(entry, item)
            try:
                url = instagram_gallery.selection_url(post_url, item["selection"])
            except instagram_gallery.GalleryError:
                states[item["index"]] = "failed"
                failures.append((item["index"], "媒体选择无效，请重新识别帖子。"))
                continue
            task = self.video.enqueue(
                url=url, name=name, directory=self.directory.text(),
                height=None, operation="download_instagram_media",
            )
            if task is None:
                reason = self.video.error or "请检查保存目录和可用空间。"
                states[item["index"]] = "failed"
                failures.append((item["index"], reason))
                continue
            states[item["index"]] = "done"
            gallery_bridge.remember_task(self, entry, item, task)
            added += 1
            if entry["history_id"]:
                self.history.bind(entry["history_id"], task["id"])
        pending = [index for index in checked if states.get(index) != "done"]
        if pending:
            entry.update(
                status="ready",
                message=f"已加入 {added} 个媒体，还有 {len(pending)} 个未加入",
            )
        else:
            entry.update(status="queued",
                         message=f"已加入 {len(checked)} 个媒体下载队列")
        if failures:
            reasons = []
            for _index, reason in failures:
                if reason not in reasons:
                    reasons.append(reason)
            text = f"{len(failures)} 个媒体未能加入队列：" + "；".join(reasons)
            if added:
                text += f"（本次已加入 {added} 个）"
            self.set_notice(text, error=True)
        elif added:
            self.set_notice(f"已将 {added} 个媒体加入下载队列，可在下载队列查看进度。")
        self.set_row_status(entry, entry["message"] + "。", error=bool(failures))
        self.show_detail(entry)

    def add_xiaohongshu_gallery(self, entry):
        """Queue each checked media of one note as its own task.

        The queue address is the canonical note address plus its internal
        ``#media=`` selection, so no CDN signature, resource address or share
        parameter is ever stored in the queue or history.  Every accepted task
        binds to the note's single history record; an item that already has a
        task is never queued twice, which keeps a partial failure re-usable.
        """
        checked = set(entry.get("checked_indexes") or ())
        states = entry.setdefault("entry_states", {})
        selected = [
            item for item in entry["collection"]
            if item["index"] in checked and states.get(item["index"]) != "done"
        ]
        if not selected:
            if checked and all(states.get(index) == "done" for index in checked):
                entry.update(status="queued", message="选定的媒体已全部加入下载队列")
                self.set_row_status(entry, entry["message"] + "。")
                self.set_notice(entry["message"] + "。")
                self.show_detail(entry)
            else:
                self.set_notice("请先勾选至少一个媒体。", error=True)
            return
        post_url = entry.get("canonical_url") or xiaohongshu_gallery.gallery_ref(
            entry["candidate"].url).canonical_url
        added = 0
        failures = []
        for item in selected:
            name = self.collection_name(entry, item)
            try:
                url = xiaohongshu_gallery.selection_url(post_url, item["selection"])
            except xiaohongshu_gallery.GalleryError:
                states[item["index"]] = "failed"
                failures.append((item["index"], "媒体选择无效，请重新识别笔记。"))
                continue
            task = self.video.enqueue(
                url=url, name=name, directory=self.directory.text(),
                height=None, operation="download_xiaohongshu_media",
            )
            if task is None:
                reason = self.video.error or "请检查保存目录和可用空间。"
                states[item["index"]] = "failed"
                failures.append((item["index"], reason))
                continue
            states[item["index"]] = "done"
            gallery_bridge.remember_task(self, entry, item, task)
            added += 1
            if entry["history_id"]:
                self.history.bind(entry["history_id"], task["id"])
        pending = [index for index in checked if states.get(index) != "done"]
        if pending:
            entry.update(
                status="ready",
                message=f"已加入 {added} 个媒体，还有 {len(pending)} 个未加入",
            )
        else:
            entry.update(status="queued",
                         message=f"已加入 {len(checked)} 个媒体下载队列")
        if failures:
            reasons = []
            for _index, reason in failures:
                if reason not in reasons:
                    reasons.append(reason)
            text = f"{len(failures)} 个媒体未能加入队列：" + "；".join(reasons)
            if added:
                text += f"（本次已加入 {added} 个）"
            self.set_notice(text, error=True)
        elif added:
            self.set_notice(f"已将 {added} 个媒体加入下载队列，可在下载队列查看各自进度。")
        self.set_row_status(entry, entry["message"] + "。", error=bool(failures))
        self.show_detail(entry)

    def preview_pikpak(self):
        entry = self.selected_entry()
        candidate = entry.get("candidate") if entry else None
        if candidate and candidate.source == "pikpak" and not self.parsing:
            from .pikpak_preview import Preview
            dialog = Preview(candidate.url.rsplit("/", 1)[-1], self)
            dialog.finished.connect(dialog.deleteLater)
            dialog.open()

    def open_in_pan(self):
        entry = self.selected_entry()
        if entry is None or entry["candidate"] is None or self.parsing:
            return
        candidate = entry["candidate"]
        if candidate.source == "video":
            return
        if candidate.source=="telegram":
            self.pan_requested.emit("telegram",candidate.url,"")
            return
        if getattr(self.pan, "operation", ""):
            self.set_notice("网盘页还有未完成的操作，请先完成后再试。", error=True)
            return
        self.set_row_status(entry, "已转到网盘页选择文件。")
        self.pan_requested.emit(candidate.source, candidate.url, candidate.password or "")

    def resolve_failure(self):
        entry = self.selected_entry()
        if (self.parsing or self.closing or self.advancing or self.job.active
                or not entry or entry["status"] != "failed" or not entry["candidate"]):
            return
        candidate = entry["candidate"]
        action, label = recovery(candidate, entry["message"])
        if action == "bili":
            self.open_bilibili_login()
        elif action == "youtube":
            self.open_youtube_login()
        elif action == "edit":
            self.expand_input()
            self.text.setFocus()
            cursor = self.text.textCursor()
            block = self.text.document().findBlockByNumber(candidate.line - 1)
            if block.isValid():
                cursor.setPosition(block.position())
                cursor.setPosition(block.position() + block.length() - 1,
                                   type(cursor).MoveMode.KeepAnchor)
                self.text.setTextCursor(cursor)
        elif action == "code":
            prompt = "解密密钥" if candidate.source == "mega" else "提取码"
            value, accepted = QInputDialog.getText(
                self, label, prompt, QLineEdit.EchoMode.Password)
            if (not accepted or self.selected_entry() is not entry or self.closing
                    or self.parsing or self.job.active or entry["status"] != "failed"
                    or entry["candidate"] is not candidate):
                return
            try:
                entry["candidate"] = corrected_candidate(candidate, value)
            except ValueError as error:
                self.set_notice(str(error), error=True)
                return
            self.retry_selected()

    def failed_indexes(self):
        return [i for i, entry in enumerate(self.entries)
                if entry["status"] == "failed" and entry["candidate"] is not None]

    def retry_failed(self):
        self._retry_indexes(self.failed_indexes())

    def retry_selected(self):
        entry = self.selected_entry()
        if (entry is not None and entry["candidate"] is not None
                and entry["status"] in {"failed", "cancelled"}):
            self._retry_indexes([self.entries.index(entry)])

    def _retry_indexes(self, indexes):
        if (not indexes or self.closing or self.parsing or self.advancing
                or self.job.active):
            return
        self.parsing = True
        self.index = indexes[0]
        self.update_controls()
        for index in indexes:
            entry = self.entries[index]
            entry.pop("channels_fallback", None)
            entry.pop("share_checked", None)
            if "original_share" in entry:
                entry["candidate"] = entry.pop("original_share")
            entry.pop("is_live", None)
            entry.update(status="pending", message="等待重新解析", parts=[],
                         checked_pages=set(), heights=[], mode="single", enqueue_url="",
                         part_states={}, collection=[], checked_indexes=set(),
                         entry_states={})
            self.set_row_status(entry, "等待重新解析…")
        # Existing dispatcher skips ready/queued rows and respects via_web.
        self.advance()

    def open_url(self, source, url):
        if self.parsing or self.job.active:
            self.set_notice("正在解析，请稍后重试。", error=True)
            return False
        self.text.setPlainText(url)
        self.identify()
        return True

    def clear_private_artwork(self):
        cleared = self.preview_strip.media.clear()
        self.previews.clear()
        other = getattr(self.window(), "previews", None)
        if other is not None and other is not self.previews:
            other.clear()
        return cleared

    def open_bilibili_login(self):
        """Open one login dialog; the previous one must not keep polling."""
        if self.login_dialog is not None:
            self.login_dialog.close()
            self.login_dialog.deleteLater()
            self.login_dialog = None
        self.clear_private_artwork()
        dialog = BilibiliLoginDialog(self)
        dialog.controller.logged_in_changed.connect(self.show_bilibili_login)
        self.login_dialog = dialog
        dialog.open_login()

    def open_youtube_login(self):
        """Open the local YouTube session dialog (import or clear a cookies.txt)."""
        if self.youtube_login_dialog is not None:
            self.youtube_login_dialog.close()
            self.youtube_login_dialog.deleteLater()
            self.youtube_login_dialog = None
        self.clear_private_artwork()
        dialog = YouTubeLoginDialog(self)
        self.youtube_login_dialog = dialog
        dialog.exec()

    def show_bilibili_login(self, logged_in):
        self.login_button.setText("B站已登录" if logged_in else "B站登录")

    def shutdown(self):
        self.previews.clear()
        self.closing = True
        if self.login_dialog is not None:
            self.login_dialog.close()
            self.login_dialog = None
        if self.youtube_login_dialog is not None:
            self.youtube_login_dialog.close()
            self.youtube_login_dialog = None
        if self.job.active:
            self.job.cancel()
