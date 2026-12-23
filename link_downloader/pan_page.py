"""Cloud share browsing and download controls for Baidu, Quark and 123."""

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView,
    QLineEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import torrent_input, share_index
from .share_search import ShareSearch
from .torrent_verify import VerifyButton
from .download_queue import size_text
from .link_input import (
    mega_share_input,
    mega_single_share,
    mega_typed_key,
    pan123_canonical,
    pan123_share_input,
    pikpak_url,
    parse_links,
)
from .pan_dialogs import CaptchaDialog, LoginDialog, plain_label
from .pan_engine import engine_events, PROVIDERS, PanEngine, error_text, is_loginless
from .storage import PAN_STORAGE_ERROR
from .ui.components import Card
from .ui.gemini_workspace import SectionHeader
from .ui.icons import icon
from .ui.theme import LIGHT


USER_ROLE = Qt.ItemDataRole.UserRole
class PanPage(QWidget):
    added = Signal(list)
    share_parsed = Signal(str, str, str)

    def __init__(self, download_dir, parent=None, *, engine=None):
        super().__init__(parent)
        self.engine = engine if engine is not None else PanEngine(download_dir, self)
        self.engine.ready.connect(self.engine_ready)
        self.engine.stopped.connect(self.engine_stopped)
        engine_events(self.engine).connect(self.engine_event)
        self.started = False
        self.submission = None
        self.operation = ""
        self.session = ""
        self.provider = ""
        self.canonical_url = ""
        self.candidate_url = ""
        self.candidate_password = ""
        self.mega_candidate = None
        self.expected_source = ""
        self.torrent_candidate = None
        self.torrent_request = 0
        self.from_history = False
        self.key_supplied = False
        # Bumped whenever the share inputs are reset; replies from an older
        # share must not bind the new one.
        self.generation = 0
        self.folders = []
        self.accounts = {}
        self.login_dialog = None
        self.captcha_dialog = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.accounts_card = Card(self, padding=16, spacing=8)
        self.accounts_card.add(SectionHeader("云盘账号", "登录与匿名配额"))
        account_fields = QFormLayout()
        account_fields.setContentsMargins(0, 0, 0, 0)
        account_fields.setSpacing(8)
        self.account_labels = {}
        self.login_buttons = {}
        for provider, name in PROVIDERS.items():
            if provider in ("torrent", "pikpak"):
                continue
            row = QHBoxLayout()
            label = plain_label("等待连接")
            button = QPushButton("扫码登录")
            button.setObjectName("chipButton")
            button.setAccessibleName(f"{name}扫码登录")
            button.clicked.connect(lambda _checked, key=provider: self.open_login(key))
            if is_loginless(provider):
                button.hide()
            row.addWidget(label, 1)
            row.addWidget(button)
            self.account_labels[provider] = label
            self.login_buttons[provider] = button
            account_fields.addRow(name, row)
        self.accounts_card.add_layout(account_fields)
        layout.addWidget(self.accounts_card)

        self.shares_card = Card(self, padding=16, spacing=10)
        self.shares_card.add(SectionHeader("分享文件与目录"))
        share_layout = self.shares_card.body
        self.link = QLineEdit(placeholderText="网盘分享、磁力、40 位 BTIH 或迅雷磁力链接")
        self.link.setAccessibleName("网盘分享链接")
        self.link.setClearButtonEnabled(True)
        self.password = QLineEdit(placeholderText="提取码")
        self.password.setAccessibleName("提取码")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setMaximumWidth(120)
        self.parse_button = QPushButton("解析分享")
        self.parse_button.setObjectName("primary")
        self.parse_button.setIcon(icon("search", LIGHT.accent_text, 15, disabled=LIGHT.text_faint))
        self.torrent_button = QPushButton("打开种子")
        self.torrent_button.setObjectName("chipButton")
        self.torrent_button.setIcon(icon("file", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        self.torrent_button.clicked.connect(self.choose_torrent)
        self.reconnect = QPushButton("重新连接")
        self.reconnect.setObjectName("tonal")
        self.reconnect.hide()
        inputs = QHBoxLayout()
        inputs.setSpacing(6)
        inputs.addWidget(self.link, 1)
        inputs.addWidget(self.password)
        inputs.addWidget(self.parse_button)
        inputs.addWidget(self.torrent_button)
        self.verify_button = VerifyButton(self)
        inputs.addWidget(self.verify_button)
        inputs.addWidget(self.reconnect)
        share_layout.addLayout(inputs)
        share_layout.addWidget(self.verify_button.note)

        browse = QHBoxLayout()
        browse.setSpacing(6)
        self.back = QPushButton("返回上一级")
        self.back.setObjectName("ghost")
        self.open_folder_button = QPushButton("打开文件夹")
        self.open_folder_button.setObjectName("chipButton")
        self.open_folder_button.setIcon(icon("open", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        self.folder_label = plain_label("分享目录")
        browse.addWidget(self.folder_label, 1)
        browse.addWidget(self.back)
        browse.addWidget(self.open_folder_button)
        share_layout.addLayout(browse)

        self.search = ShareSearch(self, share_layout)
        self.search.go.setObjectName("tonal")
        for button in (self.search.all, self.search.none, self.search.close):
            button.setObjectName("ghost")
        self.files = QTreeWidget()
        self.files.setHeaderLabels(["文件名", "大小"])
        self.files.setRootIsDecorated(False)
        self.files.setUniformRowHeights(True)
        self.files.setAlternatingRowColors(True)
        self.files.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.files.header().setStretchLastSection(False)
        self.files.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.files.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.files.setMinimumHeight(110)
        share_layout.addWidget(self.files, 1)

        self.directory = QLineEdit(download_dir)
        self.directory.setReadOnly(True)
        self.directory.setAccessibleName("网盘保存目录")
        self.choose_button = QPushButton("选择目录")
        self.choose_button.setObjectName("chipButton")
        self.choose_button.setIcon(icon("folder", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        self.download_button = QPushButton("下载所选")
        self.download_button.setObjectName("primary")
        self.download_button.setIcon(icon("download", LIGHT.accent_text, 15, disabled=LIGHT.text_faint))
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self.directory, 1)
        actions.addWidget(self.choose_button)
        actions.addWidget(self.download_button)
        share_layout.addLayout(actions)
        layout.addWidget(self.shares_card, 2)
        self.notice = plain_label("正在连接网盘引擎…")
        self.notice.setObjectName("status")
        self.notice.setProperty("pill", "true")
        layout.addWidget(self.notice)

        self.link.textChanged.connect(self.link_changed)
        self.link.returnPressed.connect(self.parse_share)
        self.password.returnPressed.connect(self.parse_share)
        self.parse_button.clicked.connect(self.parse_share)
        self.reconnect.clicked.connect(self.start_engine)
        self.back.clicked.connect(self.go_back)
        self.open_folder_button.clicked.connect(self.open_selected_folder)
        self.files.itemDoubleClicked.connect(self.open_folder)
        self.files.itemSelectionChanged.connect(self.update_controls)
        self.choose_button.clicked.connect(self.choose_directory)
        self.download_button.clicked.connect(self.download)
        self.search.bind()
        self.update_controls()

    def showEvent(self, event):
        super().showEvent(event)
        self.ensure_started()

    def apply_palette(self, palette):
        self.parse_button.setIcon(icon("search", palette.accent_text, 15, disabled=palette.text_faint))
        self.torrent_button.setIcon(icon("file", palette.text_muted, 15, disabled=palette.text_faint))
        self.open_folder_button.setIcon(icon("open", palette.text_muted, 15, disabled=palette.text_faint))
        self.choose_button.setIcon(icon("folder", palette.text_muted, 15, disabled=palette.text_faint))
        self.download_button.setIcon(icon("download", palette.accent_text, 15, disabled=palette.text_faint))

    def ensure_started(self):
        if not self.started:
            self.started = True
            self.start_engine()

    def set_notice(self, text, *, error=False):
        self.notice.setText(text)
        self.notice.setProperty("state", "error" if error else "")
        self.notice.style().unpolish(self.notice)
        self.notice.style().polish(self.notice)

    def start_engine(self):
        self.reconnect.hide()
        self.set_notice("正在连接网盘引擎…")
        self.engine.start()

    def engine_ready(self):
        self.set_notice("粘贴分享链接后，点击解析分享。")
        self.engine.request("accounts", callback=self.show_accounts)
        self.engine.request("pendingCaptchas", callback=self.show_captcha)
        self.update_controls()

    def engine_stopped(self, failure):
        if self.login_dialog is not None:
            self.login_dialog.reject()
        if self.captcha_dialog is not None:
            self.captcha_dialog.reject()
        self.clear_share()
        self.operation = ""
        self.accounts.clear()
        for label in self.account_labels.values():
            label.setText("未连接")
        self.reconnect.setVisible(bool(failure))
        if failure:
            self.set_notice(failure, error=True)
        self.update_controls()

    def update_controls(self):
        online = self.engine.online and not self.engine.closing
        idle = online and not self.operation
        for provider, button in self.login_buttons.items():
            if is_loginless(provider):
                button.hide()
                continue
            button.setEnabled(idle)
        self.link.setEnabled(idle)
        bt = torrent_input.looks_like_bt(self.link.text())
        self.password.setEnabled(idle and not bt)
        self.torrent_button.setEnabled(idle or bool(self.torrent_request))
        self.torrent_button.setText("停止解析" if self.torrent_request else "打开种子")
        self.parse_button.setText("解析 BT" if bt else "解析分享")
        self.parse_button.setEnabled(idle and bool(self.link.text().strip()))
        self.choose_button.setEnabled(idle)
        selected = self.files.selectedItems()
        self.files.setEnabled(idle and bool(self.session))
        self.back.setEnabled(idle and len(self.folders) > 1)
        self.open_folder_button.setEnabled(
            idle and len(selected) == 1 and bool(selected[0].data(0, USER_ROLE).get("isDir"))
        )
        self.search.refresh()
        if self.search.active:
            self.back.setEnabled(False)
            self.open_folder_button.setEnabled(False)
            selected=self.search.checked
        self.download_button.setEnabled(idle and bool(self.session and selected))

    def show_accounts(self, accounts, error):
        if not error:
            for account in accounts or []:
                self.show_account(account)

    def show_account(self, account):
        provider = account.get("provider")
        if provider not in self.account_labels:
            return
        self.accounts[provider] = account
        if is_loginless(provider):
            self.account_labels[provider].setText("无需登录（匿名配额）")
            self.login_buttons[provider].hide()
            return
        logged_in = account.get("loggedIn")
        name = account.get("nickname")
        if logged_in and name and provider != "pan123":
            self.account_labels[provider].setText(f"已登录 · {name}")
        else:
            # A 123 nickname can be the account's phone number; never show it.
            self.account_labels[provider].setText("已登录" if logged_in else "未登录")
        self.login_buttons[provider].setText("重新扫码" if logged_in else "扫码登录")

    def open_login(self, provider):
        if provider == "pikpak":
            self.set_notice("PikPak 当前仅支持匿名下载。")
            return
        if provider == "torrent":
            self.set_notice("BT 下载无需登录。")
            return
        if is_loginless(provider):
            self.set_notice("MEGA 分享不需要登录，请直接下载。")
            return
        if self.login_dialog is None and self.engine.online:
            self.login_dialog = LoginDialog(self.engine, provider, self)
            self.login_dialog.logged_in.connect(self.show_account)
            self.login_dialog.finished.connect(self.login_closed)
            self.login_dialog.open()
            self.login_dialog.generate()

    def login_closed(self):
        self.login_dialog = None
        self.engine.request("accounts", callback=self.show_accounts)
        if self.engine.online:
            self.engine.request("pendingCaptchas", callback=self.show_captcha)

    def set_password_hint(self, provider=""):
        if provider == "mega":
            self.password.setPlaceholderText("解密密钥（# 后的部分）")
            self.password.setAccessibleName("解密密钥")
        elif provider == "pan123":
            self.password.setPlaceholderText("提取码")
            self.password.setAccessibleName("提取码")
        else:
            self.password.setPlaceholderText("提取码")
            self.password.setAccessibleName("提取码")

    def clear_share(self):
        self.generation += 1
        self.submission = None
        self.search.reset()
        self.torrent_candidate = None
        self.torrent_request = 0
        if self.session:
            self.engine.request("closeShare", {"sessionId": self.session})
        self.session = ""
        self.provider = ""
        self.canonical_url = ""
        self.candidate_url = ""
        self.candidate_password = ""
        self.mega_candidate = None
        self.key_supplied = False
        self.folders.clear()
        self.folder_label.setText("分享目录")
        self.files.clear()

    def link_changed(self):
        self.clear_share()
        self.expected_source = ""
        self.from_history = False
        self.set_password_hint()
        # A hand-typed code belongs only to the share that is in the field now.
        # Replacing the link must drop it so a new share's own code applies.
        self.password.clear()
        if torrent_input.looks_like_bt(self.link.text()):
            self.set_notice("解析磁力链接会连接其他节点并暴露网络地址，下载期间可能上传分块。")
        else:
            self.set_notice("点击解析分享以读取文件列表。")
        self.update_controls()

    def begin(self, operation, status):
        self.operation = operation
        self.set_notice(status)
        self.update_controls()

    def end(self, status, *, error=False):
        if self.operation == "add":
            self.submission = None
        self.operation = ""
        self.set_notice(status, error=error)
        self.update_controls()

    def choose_torrent(self):
        if self.torrent_request:
            self.engine.cancel(self.torrent_request)
            self.clear_share()
            self.end("已停止读取种子。")
            return
        path, _ = QFileDialog.getOpenFileName(self, "打开 BT 种子", "", "BT 种子 (*.torrent)")
        if path:
            self.link.setText(path)
            self.password.clear()
            self.set_notice("点击解析 BT 查看文件。BT 会连接其他节点，下载期间可能上传已取得的分块。")

    def parse_share(self):
        if not self.parse_button.isEnabled():
            return
        self.clear_share()
        text = self.link.text().strip()
        locator = pikpak_url(text)
        if self.expected_source == "pikpak" or locator:
            if not locator or self.password.text().strip() or self.expected_source not in ("", "pikpak"):
                self.end("请仅粘贴一条不含提取码和参数的 PikPak 分享链接。", error=True)
                return
            self.candidate_url = locator
            generation = self.generation
            self.begin("open", "正在识别 PikPak 分享…")
            self.engine.request("detect", {"text": locator},
                                lambda result, error: self.detected(result, error, generation))
            return
        try:
            self.torrent_candidate = torrent_input.candidate(text)
        except ValueError as error:
            # Only fixed input-guard wording is shown; any other detail falls
            # back to the generic torrent message instead of echoing raw text.
            # Only fixed input-guard wording is shown; any other detail falls
            # back to the generic torrent message instead of echoing raw text.
            fixed = {torrent_input.INVALID, torrent_input.V2, torrent_input.PRIVATE,
                     torrent_input.BAD_MAGNET,
                     "仅支持封装磁力链接或 40 位 BTIH 的迅雷链接。"}
            detail = str(error)
            self.end(detail if detail in fixed else "种子链接或文件无效，请检查后重试。", error=True)
            return
        if self.torrent_candidate:
            if self.expected_source and self.expected_source != "torrent":
                self.end("链接来源与输入不一致。", error=True)
                return
            self.password.clear()
            generation = self.generation
            self.begin("open", "正在识别 BT 种子…")
            self.engine.request("detect", {"text": self.torrent_candidate[1]},
                                lambda result, error: self.detected(result, error, generation))
            return
        candidate = None
        mega_candidate, mega_problem = mega_share_input(text)
        if mega_problem:
            self.end(mega_problem, error=True)
            return
        if mega_candidate is not None:
            candidate = mega_candidate
            self.mega_candidate = candidate
        else:
            candidate, problem = pan123_share_input(text)
            if problem:
                self.end(problem, error=True)
                return
        if candidate is not None:
            # Detect gets the canonical address the engine recognizes; the
            # key travels separately and a typed key still overrides it.
            self.candidate_url = candidate.url
            self.candidate_password = candidate.password or ""
            self.set_password_hint(candidate.source)
        generation = self.generation
        self.begin("open", "正在识别分享链接…")
        self.engine.request(
            "detect",
            {"text": self.candidate_url or text},
            lambda result, error: self.detected(result, error, generation),
        )

    def detected(self, result, error, generation):
        if generation != self.generation:
            return
        if error:
            self.end("无法识别分享链接，请重试。", error=True)
            return
        if self.torrent_candidate:
            link = torrent_input.matched(self.torrent_candidate, result)
            if not link:
                self.end("种子识别失败，请检查文件或磁力链接是否完整。", error=True)
                return
        elif self.mega_candidate is not None:
            # One shared guard: exactly one share in the raw response, echoed
            # field for field from the locator this client normalized. A second
            # share of any provider fails closed instead of being filtered away.
            link = self.mega_link(result)
            if link is None:
                self.end("链接来源与识别结果不一致，请检查链接。", error=True)
                return
        else:
            raw_shares = list((result or {}).get("shares") or [])
            links = [item for item in raw_shares if isinstance(item, dict)
                     and item.get("provider") in PROVIDERS and item.get("provider") != "torrent"]
            if len(links) != 1:
                message = "一次请粘贴一条网盘分享。" if links else "没有找到可用的网盘分享链接。"
                self.end(message, error=True)
                return
            if self.expected_source and links[0]["provider"] != self.expected_source:
                self.end("链接来源与识别结果不一致，请检查链接。", error=True)
                return
            if links[0]["provider"] == "pan123" and not self.pan123_matches(links[0]):
                # detect works on the canonical address; re-check that the share it
                # found is the fully validated one from this input, not a prefix.
                self.end("123 云盘分享链接无效，请检查分享标识后重试。", error=True)
                return
            link = links[0]
            locator = pikpak_url(self.candidate_url)
            if locator or link["provider"] == "pikpak":
                if (not locator or len(raw_shares) != 1 or link["provider"] != "pikpak"
                        or link.get("url") != locator or link.get("id") != locator.rsplit("/", 1)[1]
                        or link.get("pwd")):
                    self.end("PikPak 分享编号不一致，请检查标准分享链接。", error=True)
                    return
        self.provider = link["provider"]
        self.canonical_url = link.get("url") or ""
        self.set_password_hint(self.provider)
        self.set_notice(f"正在读取{PROVIDERS[self.provider]}分享…")
        password = "" if self.provider in ("torrent", "pikpak") else self.password.text().strip()
        if self.provider == "mega":
            # A hand-typed key may carry one leading '#'; only the box keeps it.
            password = mega_typed_key(password)
        if not password and self.provider in {"pan123", "mega"}:
            password = self.candidate_password
        self.key_supplied = bool(password)
        request_id = self.engine.request(
            "openShare",
            {"link": link, "pwd": password},
            lambda opened, failure: self.share_opened(opened, failure, generation),
        )
        if self.provider == "torrent" and self.operation == "open" and generation == self.generation:
            self.torrent_request = request_id
            self.update_controls()

    def pan123_matches(self, link):
        expected = self.candidate_url or pan123_canonical(self.link.text())
        if not expected:
            return False
        expected_id = expected.rsplit("/s/", 1)[-1]
        actual_id = link.get("id") or ""
        if actual_id:
            return actual_id == expected_id
        return (link.get("url") or "") == expected

    def mega_link(self, result):
        """Detect's only share if it is the exact echo of this candidate."""
        candidate = self.mega_candidate
        if candidate is None:
            return None
        return mega_single_share(result, candidate.url)

    def share_opened(self, result, error, generation=None):
        if generation is not None and generation != self.generation:
            # The link was replaced while openShare was in flight; this reply
            # belongs to the old share and must not bind a session or key.
            return
        self.torrent_request = 0
        if error or not result:
            if self.provider == "torrent":
                self.end("未能读取种子，请检查文件或磁力链接的可用节点。", error=True)
                return
            self.end(error_text(error, "分享解析失败，请检查链接或提取码后重试。", provider=self.provider), error=True)
            return
        if result.get("needPassword"):
            self.end(self.password_problem(result), error=True)
            self.password.setFocus()
            self.password.selectAll()
            return
        self.session = result.get("sessionId", "")
        if not self.session:
            self.end("网盘没有返回有效的分享目录。", error=True)
            return
        roots = result.get("entries")
        if not share_index.directory_list(roots):
            self.clear_share()
            self.end("分享目录返回异常，请重新解析。", error=True)
            return
        self.folders.append((result.get("title") or PROVIDERS[self.provider], roots or []))
        self.render_folder()
        self.end(self.opened_hint(result))
        self.share_parsed.emit(
            self.provider, self.reopen_url(), result.get("title") or ""
        )

    def password_problem(self, result):
        label = result.get("passwordLabel") or ("解密密钥" if self.provider == "mega" else "")
        if label == "解密密钥":
            if result.get("wrongPassword"):
                return "解密密钥不正确，请核对链接 # 后的内容或重新粘贴。"
            if self.from_history and not self.key_supplied:
                return "该记录不含解密密钥，请在右侧粘贴 # 后的密钥。"
            return "此分享需要解密密钥（# 后的部分），请粘贴后重试。"
        return "提取码不正确，请重新输入。" if result.get("wrongPassword") else "此分享需要提取码。"

    def opened_hint(self, result):
        hint = self.selection_hint()
        if self.provider == "pan123":
            note = (result.get("downloadNote") or "").strip()
            if note:
                # Known 123 notes keep their actionable wording; any other
                # engine detail (paths, URLs, markers) is never echoed raw.
                shown = error_text(note, "")
                hint = f"{hint} {shown or '123 云盘提示：分享暂不可直接下载，请稍后重试或先登录。'}"
        return hint

    def reopen_url(self):
        """Return the pasted share address without a net-disk password."""
        if self.provider == "torrent":
            return ""
        if self.provider == "mega" and self.candidate_url:
            # The canonical locator (including any sub-node) is the only
            # reopen address; the engine echo may still carry a key.
            return self.candidate_url
        if self.provider == "pan123" and self.canonical_url:
            # The engine already dropped the access code and normalized the
            # host, so history reopens the exact share it opened here.
            return self.canonical_url
        for item in parse_links(self.link.text()):
            if getattr(item, "source", None) == self.provider:
                return item.url
        return ""

    def load_candidate(self, source, url, password="", *, from_history=False):
        """Fill the share inputs from the unified entry and start parsing."""
        if self.operation:
            self.set_notice("请先完成当前的网盘操作，再处理下一条。", error=True)
            return False
        self.clear_share()
        self.link.setText(url)
        self.password.setText(password or "")
        self.expected_source = source
        self.from_history = from_history
        self.set_password_hint(source)
        self.update_controls()
        if not (self.engine.online and not self.engine.closing):
            self.set_notice("正在连接网盘引擎，连接后请点击解析分享。", error=True)
            self.ensure_started()
            return False
        if not self.parse_button.isEnabled():
            return False
        self.parse_share()
        return True

    def selection_hint(self):
        if self.provider == "pikpak":
            return "PikPak 匿名下载仅适用于公开图片、音频和两分钟以内的视频，实际以平台权限为准。"
        if self.provider == "torrent":
            return "选择文件或文件夹后下载。BT 下载期间可能上传分块，完成后不持续做种。"
        if not self.folders[-1][1]:
            return "此目录为空。"
        if self.provider == "quark":
            return "选择文件或文件夹后下载。夸克下载会临时转存到你的网盘。"
        if self.provider == "pan123":
            return ("选择文件或文件夹后下载。123 云盘下载前需要扫码登录；"
                    "分享者流量不足时会先临时转存到你的网盘并自动清理。")
        if self.provider == "mega":
            return "选择文件或文件夹后下载。Mega 分享无需登录，可直接开始下载。"
        return "选择文件或文件夹后下载。"

    def render_folder(self):
        self.files.clear()
        self.folder_label.setText(" / ".join(name for name, _ in self.folders))
        for entry in self.folders[-1][1]:
            item = QTreeWidgetItem([entry["name"], "文件夹" if entry.get("isDir") else size_text(entry.get("size", -1))])
            item.setData(0, USER_ROLE, entry)
            item.setToolTip(0, entry["name"])
            self.files.addTopLevelItem(item)
        if self.files.topLevelItemCount() == 1:
            self.files.setCurrentItem(self.files.topLevelItem(0))

    def open_selected_folder(self):
        if self.open_folder_button.isEnabled():
            self.open_folder(self.files.selectedItems()[0])

    def open_folder(self, item):
        entry = item.data(0, USER_ROLE)
        if self.search.active or self.operation or not self.session or not entry.get("isDir"):
            return
        generation = self.generation
        self.begin("list", "正在读取文件夹…")
        self.engine.request(
            "listDir",
            {"sessionId": self.session, "dirId": entry["id"]},
            lambda entries, error: self.folder_opened(entry["name"], entries, error, generation),
        )

    def folder_opened(self, name, entries, error, generation=None):
        if generation is not None and generation != self.generation:
            return
        if error:
            self.end(error_text(error, "无法读取此文件夹，请重试。", provider=self.provider), error=True)
        else:
            if not share_index.directory_list(entries):
                self.end("文件夹返回异常，已保留原目录。", error=True)
                return
            self.folders.append((name, entries or []))
            self.render_folder()
            self.end(self.selection_hint())

    def go_back(self):
        if self.back.isEnabled():
            self.folders.pop()
            self.render_folder()
            self.end(self.selection_hint())

    def choose_directory(self):
        folder = QFileDialog.getExistingDirectory(self, "选择网盘文件保存目录", self.directory.text())
        if folder:
            self.directory.setText(folder)

    def download(self):
        if not self.download_button.isEnabled():
            return
        if self.provider != "pikpak" and not is_loginless(self.provider) and not self.accounts.get(self.provider, {}).get("loggedIn"):
            if self.provider == "pan123":
                self.set_notice("123 云盘需要登录后才能下载，请用 App 或微信扫码；登录完成后重试。")
            self.open_login(self.provider)
            return
        try:
            destination = Path(self.directory.text()).resolve(strict=True)
            if not destination.is_dir():
                raise OSError
        except OSError:
            self.set_notice("请选择一个存在的保存目录。", error=True)
            return
        entries = (self.search.selected() if self.search.active else
                   [item.data(0, USER_ROLE) for item in self.files.selectedItems()])
        if not entries:
            return
        if self.search.active and share_index.conflict(entries):
            self.set_notice("已选文件的保存路径冲突，请分开选择并使用不同目录。", error=True)
            return
        self.search.space()
        size, _ = share_index.estimate(entries)
        if self.search.free is not None and size > self.search.free:
            self.set_notice(f"保存空间不足，已知文件至少需要 {size_text(size)}。", error=True)
            return
        params = {"sessionId": self.session, "saveDir": str(destination), "entries": entries}
        self.submission = params
        self.search.stop_add = False
        if is_loginless(self.provider):
            # MEGA downloads anonymously: no account refresh and no login gate.
            self.begin("add", "正在添加下载…")
            self.add_tasks(None, "", params)
            return
        self.begin("add", "正在检查网盘登录状态…")
        received = False
        generation = self.generation
        def refreshed(account, error):
            nonlocal received
            if received or generation != self.generation:
                return
            received = True
            self.add_tasks(account, error, params)
        if self.provider == "pikpak":
            self.engine.request("accounts", callback=refreshed)
        else:
            self.engine.request("refreshAccount", {"provider": self.provider}, refreshed)

    def add_tasks(self, account, error, params):
        if self.submission is not params or self.session != params["sessionId"] or self.operation != "add":
            return
        if self.search.active and self.search.stop_add:
            self.end("已停止，尚未提交任何文件，勾选已保留。")
            return
        if self.provider == "pikpak":
            rows = [row for row in (account if isinstance(account, list) else [])
                    if isinstance(row, dict) and row.get("provider") == "pikpak"]
            if error or len(rows) != 1 or rows[0].get("loggedIn") is not False:
                self.end("无法确认 PikPak 处于匿名状态。为避免临时转存，未提交下载。", error=True)
                return
        elif not is_loginless(self.provider):
            if (error or not isinstance(account, dict) or account.get("loggedIn") is not True
                    or account.get("provider", self.provider) != self.provider):
                self.engine.request("accounts", callback=self.show_accounts)
                self.end(error_text(error, "无法确认登录状态，请重新扫码或稍后重试。"), error=True)
                return
            self.show_account(account)
        self.set_notice("正在添加下载…")
        if self.search.active:
            self.submit_files(params, self.generation, 0, set())
        else:
            generation=self.generation
            def received(result,error):
                if self.submission is params and generation==self.generation and self.operation=="add":
                    self.tasks_added(result,error)
            self.engine.request("addShareTasks", params, received)

    def submit_files(self, params, generation, offset, task_ids):
        if self.submission is not params:
            return
        if generation != self.generation or self.operation != "add" or self.session != params["sessionId"]:
            return
        entries = params["entries"]
        if self.search.stop_add:
            self.search.retain(entries[offset:])
            self.end(f"已添加 {offset} 个任务，后续 {len(entries)-offset} 项未提交，已保留勾选。")
            return
        chunk = entries[offset:offset+100]
        self.set_notice(f"正在添加第 {offset+1}–{offset+len(chunk)} 项，共 {len(entries)} 项…")
        called = False
        def complete(result,error):
            nonlocal called
            if called or self.submission is not params or generation != self.generation or self.operation != "add":
                return
            called = True
            result = result if isinstance(result,dict) else {}
            added, valid = share_index.receipt(result.get("added"), task_ids, len(chunk))
            confirmed = valid and not error and not result.get("errors")
            self.search.acknowledge(chunk, confirmed)
            done = offset + len(added)
            if added:
                self.added.emit(added)
                if self.submission is not params or self.generation != generation:
                    return
            # A partial reply does not reliably identify failed files. Never
            # automatically enqueue the same request again.
            if not confirmed:
                remaining=entries[offset+len(chunk):]
                self.search.retain(remaining)
                self.end(f"已添加 {done} 个任务，本批未全部确认，请先核对队列。"
                         f"后续 {len(remaining)} 项未提交，已保留勾选。",error=True)
                return
            if done == len(entries):
                self.search.select(False)
                self.end(f"已添加 {done} 个任务，可在下载队列查看进度。")
            else:
                QTimer.singleShot(0,lambda:self.submit_files(params,generation,done,task_ids))
        self.engine.request("addShareTasks",dict(params,entries=chunk),complete)

    def tasks_added(self, result, error):
        if error or not result:
            self.end(error_text(error, "无法添加下载，请重试。", provider=self.provider), error=True)
            return
        added, failed = result.get("added") or [], result.get("errors") or []
        self.added.emit(added)
        if added:
            notice = f"已添加 {len(added)} 个任务，可在下载队列查看进度。"
            if failed:
                notice += f"另有 {len(failed)} 个文件未能添加。"
            self.end(notice, error=bool(failed))
        else:
            self.end("所选内容未添加任务，请检查文件夹是否为空，或任务是否已存在。", error=True)

    def engine_event(self, name, data):
        if name == "captcha":
            if self.captcha_dialog is None:
                self.engine.request("pendingCaptchas", callback=self.show_captcha)
            return
        if name == "storageError":
            # Storage detail may carry local paths; show a fixed message.
            self.set_notice(PAN_STORAGE_ERROR, error=True)
            return
        data = data or {}
        if name in {"addProgress", "listProgress"} and self.session and data.get("sessionId") == self.session:
            if name == "addProgress" and self.operation == "add":
                self.set_notice(f"正在整理下载，已找到 {data.get('files', 0)} 个文件…")
            elif name == "listProgress" and self.operation == "list":
                self.set_notice(f"正在读取文件夹，已读取 {data.get('loaded', 0)} 项…")

    def show_captcha(self, challenges, error):
        if error or not challenges or self.captcha_dialog is not None or self.login_dialog is not None:
            return
        challenge = challenges[0]
        dialog = CaptchaDialog(challenge, self)
        self.captcha_dialog = dialog

        def done(result):
            self.captcha_dialog = None
            if self.engine.closing or not self.engine.online:
                return
            method = "submitCaptcha" if result else "cancelCaptcha"
            params = {"id": challenge["id"], "code": dialog.code.text().strip() if result else ""}

            def answered(_result, error):
                if error:
                    self.set_notice("验证码已过期，请等待新验证码或重试。", error=True)
                QTimer.singleShot(200, self, lambda: self.engine.request("pendingCaptchas", callback=self.show_captcha))

            self.engine.request(method, params, answered)

        dialog.finished.connect(done)
        dialog.open()

    def shutdown(self):
        self.generation += 1
        self.search.invalidate()
        self.verify_button.cancel()
        self.engine.shutdown()
        if self.login_dialog is not None:
            self.login_dialog.reject()
        if self.captcha_dialog is not None:
            self.captcha_dialog.reject()
