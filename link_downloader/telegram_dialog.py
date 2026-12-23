"""Telegram client for the bundled engine. Account state stays in the engine."""
import re
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLineEdit, QMessageBox,
    QPushButton, QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .pan_dialogs import decode_image, plain_label
from .share_index import normalized, free_bytes

KINDS = {"video": "视频", "audio": "音频", "voice": "语音", "round": "圆形视频", "file": "文件"}
CHECKED = Qt.CheckState.Checked
ROLE = Qt.ItemDataRole.UserRole


def button(text, action):
    widget = QPushButton(text)
    widget.setAutoDefault(False)
    widget.clicked.connect(action)
    return widget


def field(hint, hidden=False):
    widget = QLineEdit()
    widget.setPlaceholderText(hint)
    widget.setAccessibleName(hint)
    if hidden:
        widget.setEchoMode(QLineEdit.EchoMode.Password)
    return widget


def row(layout, *widgets):
    line = QHBoxLayout()
    for widget in widgets:
        line.addWidget(widget)
    layout.addLayout(line)


class TelegramDialog(QDialog):
    added = Signal(list)

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.closed = False
        self.serial = 0
        self.pending = None
        self.request_id = 0
        self.session = ""
        self.stage = ""
        self.attempt = False
        self.seen = set()
        self.exhausted = set()
        self.automatic = False
        self.stalled = 0
        self.batch = None
        self.stop_after = False
        self.sizes = {}
        self.poll = QTimer(self, singleShot=True)
        self.poll.timeout.connect(self.poll_login)
        self.cooldown = QTimer(self, singleShot=True)
        self.cooldown.timeout.connect(lambda: self.resend.setEnabled(True))
        self.setWindowTitle("Telegram · 媒体下载")
        self.resize(720, 560)
        layout = QVBoxLayout(self)
        self.notice = plain_label()
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        layout.addWidget(self.notice)
        self.stop = button("停止请求", self.cancel_request)
        self.stop.hide()
        self.close_button = button("关闭", self.reject)
        row(layout, self.stop, self.close_button)

        self.auth = QWidget()
        self.pages.addWidget(self.auth)
        login = QVBoxLayout(self.auth)
        login.addWidget(plain_label("登录自己的 Telegram 账号，仅下载获授权的内容。登录会话由本机引擎保存。"))
        self.api_id = field("API ID")
        self.api_hash = field("API Hash", True)
        self.save_api = button("保存 API 凭据", self.configure)
        row(login, self.api_id, self.api_hash, self.save_api)
        self.qr = plain_label()
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        login.addWidget(self.qr, 1)
        self.start_qr = button("扫码登录", self.login_qr)
        self.phone = field("国际区号和手机号，如 +8613800000000", True)
        self.send_code = button("发送验证码", self.login_phone)
        row(login, self.start_qr, self.phone, self.send_code)
        self.secret = field("验证码", True)
        self.submit = button("确认登录", self.sign_in)
        self.resend = button("重新发送", self.resend_code)
        self.reset = button("取消登录", self.cancel_login)
        self.refresh = button("刷新状态", self.start)
        row(login, self.secret, self.submit, self.resend, self.reset, self.refresh)
        self.secret.returnPressed.connect(self.sign_in)
        self._auth_controls("loading")

        self.browser = QWidget()
        self.pages.addWidget(self.browser)
        view = QVBoxLayout(self.browser)
        self.channels = QComboBox()
        self.channels.setAccessibleName("Telegram 对话列表")
        self.channels.setMinimumContentsLength(12)
        self.channels.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.channels.addItem("选择对话", "")
        self.channels.activated.connect(self.select_channel)
        self.list_button = button("加载对话", self.list_channels)
        self.logout = button("退出账号", self.confirm_logout)
        row(view, self.channels, self.list_button, self.logout)
        self.address = field("粘贴 t.me 频道或消息链接")
        self.open_button = button("打开", self.open_channel)
        self.address.returnPressed.connect(self.open_channel)
        self.address.textChanged.connect(self.invalidate)
        row(view, self.address, self.open_button)
        self.title = plain_label("尚未打开频道")
        view.addWidget(self.title)
        self.kind = QComboBox()
        self.kind.setAccessibleName("媒体类型")
        for key, label in KINDS.items():
            self.kind.addItem(label, key)
        self.kind.currentIndexChanged.connect(self.controls)
        self.more = button("扫描下一页", self.scan)
        self.check_all = button("全选已加载项", self.toggle_all)
        self.scan_all = button("连续扫描此类型", self.auto_scan)
        self.check_all.setText("全选匹配项")
        row(view, self.kind, self.more, self.scan_all, self.check_all)
        self.query = field("筛选已加载项 · 文件名、类型、消息 ID，空格分词")
        self.query.setClearButtonEnabled(True)
        self.filter_kind = QComboBox()
        self.filter_kind.setAccessibleName("筛选已加载的媒体类型")
        self.filter_kind.addItem("全部类型", "")
        for key,label in KINDS.items():
            self.filter_kind.addItem(label,key)
        row(view,self.query,self.filter_kind)
        self.summary = plain_label()
        self.items = QTreeWidget()
        self.items.setHeaderLabels(["文件名", "类型", "大小", "消息 ID"])
        self.items.setRootIsDecorated(False)
        self.items.setUniformRowHeights(True)
        self.items.setAccessibleName("已加载的媒体")
        self.items.header().setStretchLastSection(False)
        self.items.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3):
            self.items.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        view.addWidget(self.items, 1)
        view.addWidget(self.summary)
        self.query.textChanged.connect(self.apply_filter)
        self.filter_kind.currentIndexChanged.connect(self.apply_filter)
        self.directory = field("留空使用引擎默认下载目录")
        self.browse = button("选择目录", self.choose_folder)
        self.add_button = button("加入下载队列", self.enqueue)
        row(view, self.directory, self.browse, self.add_button)
        self.items.itemChanged.connect(self.controls)
        self.controls()

    def request(self, method, params, callback):
        if self.closed or self.pending:
            return
        self.serial += 1
        seq = self.serial
        self.pending = method
        self.pages.setEnabled(False)
        self.stop.setVisible(method in {"tgOpen", "tgDialogs", "tgScan"} or bool(self.batch))
        self.stop.setText("停止后续批次" if self.batch else "停止请求")
        self.close_button.setEnabled(method != "tgDownload")
        if method != "tgLoginState":
            self.notice.setText("正在处理请求…")

        def done(result, error):
            if seq != self.serial or self.closed or self.pending != method:
                return
            self.pending = None
            self.request_id = 0
            self.stop.hide()
            self.close_button.setEnabled(True)
            self.pages.setEnabled(True)
            invalid = (method not in {"tgCancelLogin", "tgLogout", "tgDialogs"}
                       and not isinstance(result, dict))
            if error or invalid:
                self.notice.setText({
                    "tgSignIn": "验证码未通过，请核对验证码或重新登录。",
                    "tgPassword": "两步验证未通过，请检查密码或稍后重试。",
                    "tgOpen": "无法打开该链接，请核对地址和账号访问权限。",
                    "tgDownload": "未能确认任务是否已添加，请先查看下载队列。",
                }.get(method, "Telegram 请求失败，请检查连接、登录状态或稍后重试。"))
                if method in {"tgStatus", "tgLoginState", "tgLoginQR", "tgSendCode"}:
                    self._auth_controls("retry")
                if method == "tgDownload" and self.batch:
                    self.end_batch([], False)
                if method == "tgScan" and self.automatic:
                    self.automatic=False
                    self.controls()
                    self.notice.setText("扫描中断，已保留现有结果。请稍后重试。")
                    return
                if method == "tgScan":
                    self.invalidate()
                    self.notice.setText("扫描中断，请稍后重新打开频道。")
                return
            callback(result)

        rid = self.engine.request(method, params, done)
        if self.serial == seq and self.pending == method:
            self.request_id = rid

    def cancel_request(self):
        if self.batch and not self.closed:
            self.stop_after=True
            self.stop.hide()
            self.notice.setText("等待当前批次确认，后续批次将保留勾选。")
            return
        keep = self.automatic
        self.automatic=False
        self.serial += 1
        method = self.pending
        self.pending = None
        if self.request_id:
            self.engine.cancel(self.request_id)
            self.request_id = 0
        self.stop.hide()
        self.pages.setEnabled(True)
        if keep:
            self.controls()
            self.notice.setText("已停止连续扫描，已加载项和勾选已保留。")
            return
        if method == "tgScan":
            self.invalidate()
        self.notice.setText("已停止请求。" if method != "tgScan" else "已停止扫描，请重新打开频道。")

    def start(self):
        self.request("tgStatus", {}, self.status)

    def _auth_controls(self, stage):
        self.stage = stage
        for widget in (self.api_id, self.api_hash, self.save_api):
            widget.setVisible(stage == "api")
        for widget in (self.start_qr, self.phone, self.send_code):
            widget.setVisible(stage == "ready")
        self.secret.setVisible(stage in ("code", "password"))
        self.submit.setVisible(stage in ("code", "password"))
        self.resend.hide()
        self.cooldown.stop()
        self.reset.setVisible(self.attempt)
        self.refresh.setVisible(stage == "retry")
        if stage != "qr":
            self.qr.clear()

    def status(self, state):
        state = state or {}
        if state.get("loggedIn"):
            self.attempt = False
            self.poll.stop()
            self.clear_fields()
            self._auth_controls("done")
            self.pages.setCurrentWidget(self.browser)
            self.notice.setText("已登录。可加载频道列表，或直接打开消息链接。")
            return
        self.pages.setCurrentWidget(self.auth)
        if state.get("login"):
            self.attempt = True
            self.poll_login()
        elif state.get("hasApi"):
            self._auth_controls("ready")
            self.notice.setText("请扫码或使用手机号登录。")
        else:
            self._auth_controls("api")
            self.notice.setText("请填写自己的 Telegram API ID 和 API Hash。凭据会交由本机引擎保存。")

    def configure(self):
        number, key = self.api_id.text().strip(), self.api_hash.text().strip()
        if (not re.fullmatch(r"[1-9][0-9]{0,9}", number) or int(number) > 2147483647
                or not re.fullmatch(r"[0-9a-fA-F]{32}", key)):
            self.notice.setText("请检查 API ID 和 32 位 API Hash。")
            return
        self.api_hash.clear()
        self.request("tgSetApi", {"apiId": int(number), "apiHash": key}, self.status)

    def login_qr(self):
        self.attempt = True
        self.request("tgLoginQR", {}, self.login_state)

    def login_phone(self):
        phone = self.phone.text().strip()
        if not re.fullmatch(r"\+[1-9][0-9]{5,14}", phone):
            self.notice.setText("请输入带 + 和国际区号的手机号。")
            return
        self.attempt = True
        self.phone.clear()
        self.request("tgSendCode", {"phone": phone}, self.login_state)

    def poll_login(self):
        if self.attempt and not self.closed:
            self.request("tgLoginState", {}, self.login_state)

    def resend_code(self):
        if self.stage == "code" and not self.cooldown.isActive():
            self.secret.clear()
            self.request("tgResendCode", {}, self.login_state)

    def login_state(self, state):
        self.poll.stop()
        state = state or {}
        stage = state.get("stage")
        if stage == "done":
            self.status({"loggedIn": True})
            return
        if stage not in ("qr", "code", "password"):
            self._auth_controls("retry")
            self.notice.setText("登录未完成，请取消后重新登录。")
            return
        self._auth_controls(stage)
        if stage == "qr":
            image = decode_image(state.get("qrImage"))
            uri = state.get("qr")
            if (image.isNull() and isinstance(uri, str) and len(uri) <= 512
                    and uri.startswith("tg://login?token=")):
                from .bilibili_login_page import qr_pixmap
                try:
                    image = qr_pixmap(uri)
                except (RuntimeError, ValueError):
                    self.qr.clear()
                    self.notice.setText("本地二维码生成失败，请取消登录后使用手机号登录。")
                    return
            if image.isNull():
                self.qr.clear()
                self.notice.setText("二维码不可用，请取消登录后重试。")
                return
            self.qr.setPixmap(image.scaledToWidth(240, Qt.TransformationMode.FastTransformation))
            self.notice.setText("在手机 Telegram 的设备管理中扫描二维码。")
            self.poll.start(2000)
        else:
            if stage == "code" and state.get("nextVia"):
                self.resend.show()
                seconds = min(86400, max(0, int(state.get("timeout") or 0)))
                self.resend.setEnabled(not seconds)
                if seconds:
                    self.cooldown.start(seconds * 1000)
            self.secret.clear()
            text = "两步验证密码" if stage == "password" else "验证码"
            self.secret.setPlaceholderText(text)
            self.secret.setAccessibleName(text)
            self.secret.setFocus()
            self.notice.setText("请输入" + text + "。")

    def sign_in(self):
        if self.pending or self.stage not in ("password", "code") or not self.secret.text():
            return
        value = self.secret.text()
        self.secret.clear()
        if self.stage == "code":
            self.request("tgSignIn", {"code": value.strip()}, self.login_state)
        else:
            self.request("tgPassword", {"password": value}, self.login_state)

    def clear_fields(self):
        self.qr.clear()
        for widget in (self.phone, self.api_hash, self.api_id, self.secret):
            widget.clear()

    def cancel_login(self):
        self.poll.stop()
        self.clear_fields()
        self.attempt = False
        self._auth_controls("retry")
        self.request("tgCancelLogin", {}, lambda _: self.start())

    def list_channels(self):
        def loaded(records):
            self.channels.clear()
            self.channels.addItem("选择对话", "")
            known=set()
            for item in records or []:
                url=item.get("url") if isinstance(item,dict) else None
                if not isinstance(url,str) or not url or url in known:
                    continue
                known.add(url)
                self.channels.addItem(str(item.get("title") or "未命名对话"),url)
            self.notice.setText(f"已加载 {self.channels.count()-1} 个可用对话。")
        self.request("tgDialogs", {}, loaded)

    def select_channel(self, index):
        url = self.channels.itemData(index)
        if url:
            self.address.setText(url)
            self.open_channel()

    def invalidate(self):
        if self.session:
            sid, self.session = self.session, ""
            if self.engine.online and not self.engine.closing:
                self.engine.request("tgClose", {"sessionId": sid})
        self.automatic=False
        self.batch=None
        self.sizes.clear()
        self.seen.clear()
        self.exhausted.clear()
        self.items.clear()
        self.query.clear()
        self.filter_kind.setCurrentIndex(0)
        self.title.setText("尚未打开频道")
        self.controls()

    def open_channel(self):
        url = self.address.text().strip()
        if not url or self.pending:
            return
        self.invalidate()
        self.request("tgOpen", {"url": url}, self.opened)

    def opened(self, result):
        result = result or {}
        self.session = result.get("sessionId") or ""
        if not self.session or result.get("noforwards"):
            self.invalidate()
            self.notice.setText("该频道限制保存，无法添加下载。" if result.get("noforwards")
                                else "未能打开频道，请检查链接和访问权限。")
            return
        self.title.setText(result.get("title") or "已打开频道")
        self.append(result.get("postItems") or [])
        self.notice.setText("消息不可用，请检查权限。" if result.get("postError")
                            else "已打开。扫描每次最多读取 100 条，切换类型会保留已加载项。")
        self.controls()

    def auto_scan(self):
        if not self.session or self.pending or self.batch:
            return
        self.automatic=True
        self.stalled=0
        self.scan()

    def scan(self):
        kind=self.kind.currentData()
        if not self.session or self.pending or kind in self.exhausted:
            self.automatic=False
            return
        sid=self.session
        def loaded(result):
            if sid!=self.session:
                return
            if not result or result.get("kind")!=kind or result.get("noforwards"):
                self.invalidate()
                self.notice.setText("扫描结果不匹配或频道限制保存，请重新打开。")
                return
            if result.get("done"):
                self.exhausted.add(kind)
            before=len(self.seen)
            self.append(result.get("items") or [])
            self.stalled=self.stalled+1 if before==len(self.seen) else 0
            if self.automatic and kind not in self.exhausted and self.stalled<2:
                self.pages.setEnabled(False)
                self.stop.show()
                self.notice.setText(f"连续扫描中，已加载 {len(self.seen)} 项。")
                seq=self.serial
                def next_page():
                    if self.automatic and self.session==sid and self.serial==seq and not self.closed:
                        self.scan()
                QTimer.singleShot(180,next_page)
                return
            self.automatic=False
            end="，该类型已扫完" if kind in self.exhausted else (
                "，连续两页没有新增，已暂停" if self.stalled>=2 else "")
            self.notice.setText(f"共加载 {len(self.seen)} 个不同文件{end}。")
            self.controls()
        self.request("tgScan",{"sessionId":sid,"kind":kind,"limit":100},loaded)

    def append(self,records):
        from .download_queue import size_text
        words=normalized(self.query.text()).split()
        selected_kind=self.filter_kind.currentData()
        self.items.blockSignals(True)
        try:
            for item in records:
                if not isinstance(item,dict):
                    continue
                key=item.get("id")
                if not isinstance(key,str) or not re.fullmatch("[1-9][0-9]{0,18}",key) or key in self.seen:
                    continue
                self.seen.add(key)
                size=item.get("size")
                self.sizes[key]=size if type(size) is int and size>=0 else -1
                kind=item.get("kind")
                kind=kind if isinstance(kind,str) and kind in KINDS else "file"
                r=QTreeWidgetItem([str(item.get("name") or "未命名文件"),KINDS[kind],
                                   size_text(self.sizes[key]),key])
                r.setData(0,ROLE,key)
                r.setData(0,int(ROLE)+1,kind)
                r.setCheckState(0,Qt.CheckState.Unchecked)
                self.items.addTopLevelItem(r)
                r.setHidden(not self.matches(r,selected_kind,words))
        finally:
            self.items.blockSignals(False)
        if not self.automatic:
            self.controls()

    @staticmethod
    def matches(r,kind,words):
        if kind and kind!=r.data(0,int(ROLE)+1):
            return False
        if not words:
            return True
        label=normalized(" ".join(r.text(i) for i in (0,1,3)))
        return all(w in label for w in words)

    def rows(self):
        return [self.items.topLevelItem(i) for i in range(self.items.topLevelItemCount())]

    def apply_filter(self,*_):
        words=normalized(self.query.text()).split()
        kind=self.filter_kind.currentData()
        self.items.blockSignals(True)
        try:
            for r in self.rows():
                visible=self.matches(r,kind,words)
                r.setHidden(not visible)
                if not visible:
                    r.setCheckState(0,Qt.CheckState.Unchecked)
        finally:
            self.items.blockSignals(False)
        self.controls()

    def selectable(self):
        return [r for r in self.rows() if not r.isHidden() and not r.isDisabled()]

    def checked(self):
        return [r for r in self.selectable() if r.checkState(0)==CHECKED]

    def totals(self,chosen):
        sizes=[self.sizes[r.data(0,ROLE)] for r in chosen]
        return sum(max(v,0) for v in sizes),sizes.count(-1)

    def controls(self,*_):
        from .download_queue import size_text
        scan=bool(self.session and self.kind.currentData() not in self.exhausted)
        self.more.setEnabled(scan)
        self.scan_all.setEnabled(scan)
        rows=self.selectable()
        selected=[r for r in rows if r.checkState(0)==CHECKED]
        count=len(selected)
        self.check_all.setEnabled(bool(rows))
        self.check_all.setText("取消全选" if rows and len(rows)==count else "全选匹配项")
        self.add_button.setEnabled(bool(self.session and count))
        self.add_button.setText(f"加入队列（{count}）")
        total,unknown=self.totals(selected)
        duplicates=count-len({normalized(r.text(0)) for r in selected})
        label=f"已加载 {len(self.seen)} · 可选 {len(rows)} · 已勾选 {count} · {size_text(total)}"
        if unknown:
            label+=f" + {unknown} 项大小未知"
        if duplicates:
            label+=f" · {duplicates} 项重名，按消息 ID 区分"
        self.summary.setText(label)

    def toggle_all(self):
        rows=self.selectable()
        state=Qt.CheckState.Unchecked if all(r.checkState(0)==CHECKED for r in rows) else CHECKED
        self.items.blockSignals(True)
        try:
            for r in rows:
                r.setCheckState(0,state)
        finally:
            self.items.blockSignals(False)
        self.controls()

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "保存媒体到", self.directory.text())
        if path:
            self.directory.setText(path)

    def enqueue(self):
        chosen=self.checked()
        if not chosen or not self.session or self.pending or self.batch:
            return
        destination=self.directory.text().strip()
        if destination and (not Path(destination).is_absolute() or not Path(destination).is_dir()):
            self.notice.setText("请选择存在的保存目录。")
            return
        folder=destination or getattr(self.engine,"download_dir","")
        free=free_bytes(folder) if isinstance(folder,str) and folder else None
        if free is not None and self.totals(chosen)[0]>free:
            self.notice.setText("可用空间不足，请减少勾选或更换目录。")
            return
        self.batch=dict(rows=chosen,at=0,directory=destination,session=self.session)
        self.stop_after=False
        self.submit_batch()

    def submit_batch(self):
        batch=self.batch
        if not batch or self.closed or self.session!=batch["session"]:
            return
        if self.stop_after:
            self.batch=None
            self.pages.setEnabled(True)
            self.close_button.setEnabled(True)
            self.stop.hide()
            self.controls()
            self.notice.setText("已停止，未提交的文件保留勾选。")
            return
        pos=batch["at"]
        rows=batch["rows"][pos:pos+100]
        def complete(result):
            if self.batch is not batch or self.session!=batch["session"]:
                return
            tasks=result.get("added")
            tasks=list({t["id"]:t for t in tasks if isinstance(t,dict) and isinstance(t.get("id"),str)
                        and t["id"] and t.get("provider")=="telegram"}.values()) if isinstance(tasks,list) else []
            self.end_batch(tasks,len(tasks)==len(rows) and not result.get("errors"))
        self.request("tgDownload",{"sessionId":self.session,"saveDir":batch["directory"],
                                  "ids":[r.data(0,ROLE) for r in rows]},complete)

    def end_batch(self,tasks,confirmed):
        batch=self.batch
        if not batch:
            return
        if tasks:
            self.added.emit(tasks)
        pos=batch["at"]
        chosen=batch["rows"]
        self.items.blockSignals(True)
        try:
            for r in chosen[pos:pos+100]:
                r.setCheckState(0,Qt.CheckState.Unchecked)
                if confirmed:
                    r.setDisabled(True)
        finally:
            self.items.blockSignals(False)
        done=pos+len(tasks)
        if confirmed and done<len(chosen) and not self.stop_after:
            batch["at"]=done
            self.pages.setEnabled(False)
            self.close_button.setEnabled(False)
            self.stop.show()
            self.notice.setText(f"已提交 {done} / {len(chosen)}，正在分批添加…")
            QTimer.singleShot(0,lambda:self.submit_batch() if self.batch is batch else None)
            return
        self.batch=None
        self.controls()
        self.notice.setText(f"已添加 {done} / {len(chosen)} 个任务。"+(
            "本批未全部确认，请核对队列，只重选未加入的文件。后续批次保留勾选。" if not confirmed
            else "已停止，后续批次保留勾选。" if done<len(chosen) else ""))

    def confirm_logout(self):
        if QMessageBox.question(self, "退出 Telegram", "退出当前账号并清除引擎登录会话？",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.invalidate()
            self.request("tgLogout", {}, self.logged_out)

    def logged_out(self, _):
        self.channels.clear()
        self.address.clear()
        self.start()

    def done(self, result):
        if self.closed:
            return
        self.closed = True
        self.poll.stop()
        self.cooldown.stop()
        self.cancel_request()
        self.clear_fields()
        if self.attempt and self.engine.online and not self.engine.closing:
            self.engine.request("tgCancelLogin")
        self.invalidate()
        super().done(result)
