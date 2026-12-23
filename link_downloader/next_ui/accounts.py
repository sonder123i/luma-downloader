"""Workbench account actions. QML gets status flags and opaque image keys only."""
from pathlib import Path

from PySide6.QtCore import QObject, Property, Signal, Slot, Qt
from PySide6.QtWidgets import QFileDialog

from .. import bilibili_login, youtube_login, site_media
from .site_window import SiteWindow
from ..bilibili_login_page import QrLoginController, qr_pixmap

DRIVES = ("baidu", "quark", "pan123")


class AccountCenter(QObject):
    changed = Signal()
    visibilityChanged = Signal()

    def __init__(self, stage):
        super().__init__(stage)
        self.stage = stage
        self.sites = SiteWindow(self)
        # Use the very same Windows session stores as the worker and classic UI.
        self.bili = bilibili_login.SessionStore()
        self.youtube = youtube_login.SessionStore()
        self._visible = False
        self._page = ""
        self._notice = ""
        self._states = {}
        self._qr = None
        self._key = ""
        self._tg = None
        self._signing_out = ""
        self._generation = 0
        self._target = None
        stage.engineOnlineChanged.connect(self._engine_changed)

    @Property(bool, notify=visibilityChanged)
    def visible(self):
        return self._visible

    @Property(str, notify=changed)
    def page(self):
        return self._page

    @Property(str, notify=changed)
    def notice(self):
        return self._notice

    @Property(str, notify=changed)
    def imageKey(self):
        return self._key

    @Property("QVariantMap", notify=changed)
    def states(self):
        return dict(self._states)

    def _local(self):
        try:
            b = self.bili.status()
            if b == "missing" and self.bili.path.is_file():
                b = "invalid"
        except (OSError, bilibili_login.SessionStoreError):
            b = "invalid"
        try:
            y = "imported" if self.youtube.load() else ("invalid" if self.youtube.path.is_file() else "missing")
        except (OSError, youtube_login.SessionError):
            y = "invalid"
        self._states.update(bilibili=b, youtube=y)

    def _engine_changed(self):
        self._generation += 1
        if not self.visible:
            return
        self._states["telegram"] = "unknown"
        self.changed.emit()
        if not self.stage.engineOnline:
            return
        generation = self._generation

        def loaded(data, error):
            if generation != self._generation or not self.visible:
                return
            if not error and isinstance(data, dict):
                self._states["telegram"] = ("valid" if data.get("loggedIn") else
                                            "missing" if data.get("hasApi") else "setup")
            else:
                self._states["telegram"] = "unavailable"
            self.changed.emit()

        self.stage._engine.request("tgStatus", {}, loaded)

    @Slot()
    def open(self):
        if self.visible or self.stage.modalOpen:
            return
        self.stage.setInspectorOpen(False)
        self.stage.setIslandExpanded(False)
        self._visible = True
        self._page = self._notice = ""
        self._local()
        self.visibilityChanged.emit()
        self._engine_changed()
        self.stage.panRefreshAccounts()

    def _drop_image(self):
        if self._key and self.stage._image_provider is not None:
            self.stage._image_provider.put_image(self._key, None)
        self._key = ""

    def _stop_scan(self):
        qr, self._qr = self._qr, None
        if qr:
            qr.shutdown()
            qr.deleteLater()
        self._drop_image()

    @Slot()
    def back(self):
        self._stop_scan()
        self._page = self._notice = ""
        self._target = None
        self.changed.emit()

    @Slot()
    def close(self):
        if not self.visible:
            return
        self._generation += 1
        self._visible = False
        self.back()
        self.visibilityChanged.emit()

    def shutdown(self):
        self.sites.close()
        self.sites.entries.clear()
        self.close()
        if self._tg is not None:
            self._tg.reject()

    def _current(self, platform):
        stage = self.stage
        key = stage.selectedEntryKey
        row = stage._parsed_model.get_entry(key) or {}
        url = stage._private_urls.get(key, "")
        if (stage.activeRoute == "entry" and row.get("status") in ("ready", "failed")
                and row.get("source") == "video" and
                ((platform == "bilibili" and bilibili_login.trusted_url(url))
                 or (platform == "youtube" and youtube_login.trusted_url(url)))):
            return key, url

    def _completed(self, platform, message):
        target = self._target
        self.stage.authorization_changed(platform)
        self._local()
        if target and self._current(platform) == target:
            self.close()
            self.stage.triggerParse(target[0])
            self.stage.toast.emit(message + "，正在重新读取当前视频。", "success")
        else:
            self.back()
            self._notice = message
            self.changed.emit()

    @Slot(str)
    def choose(self, platform):
        if not self.visible or self.stage.panAuthOpen:
            return
        if platform in DRIVES:
            if self._signing_out == platform:
                return
            if self.stage.panLoginStates.get(platform) in ("valid", "expired"):
                self._page, self._notice = platform, ""
                self.changed.emit()
            elif self.stage.engineOnline:
                self.stage.panLogin(platform)
            return
        if platform == "telegram":
            self._telegram()
            return
        if platform not in ("bilibili", "youtube", "channels", *site_media.NAMES):
            return
        self._stop_scan()
        self._target = self._current(platform)
        self._page = platform
        self._notice = ""
        self.changed.emit()
        if platform == "bilibili" and self._states.get(platform) == "missing":
            self.scan()

    @Slot(str, result=str)
    def webSite(self, key):
        return site_media.identify(self.stage._private_urls.get(key, ""))[0]

    @Slot(str)
    def pickVideo(self, key):
        row = self.stage._parsed_model.get_entry(key) or {}
        if (not self.stage.modalOpen and self.stage.selectedEntryKey == key and
                row.get("status") in ("failed", "ready") and not row.get("subItems")):
            self.sites.launch(self.webSite(key), "pick", entry=key)

    @Slot()
    def webLogin(self):
        if self.visible:
            self.sites.launch(self.page, "login")

    @Slot(str, result=str)
    def entryPlatform(self, key):
        return self.videoPlatform(self.stage._private_urls.get(key, ""))

    @staticmethod
    def videoPlatform(url):
        if not isinstance(url, str):
            return ""
        if bilibili_login.trusted_url(url):
            return "bilibili"
        if youtube_login.trusted_url(url):
            return "youtube"
        return ""

    @Slot(str)
    def forEntry(self, key):
        if self.stage.modalOpen or key != self.stage.selectedEntryKey:
            return
        for platform in ("bilibili", "youtube"):
            if self._current(platform):
                self.open()
                self.choose(platform)
                break

    @Slot()
    def scan(self):
        if self._page not in ("bilibili", "scan") or self.stage.panAuthOpen:
            return
        self._stop_scan()
        self._page = "scan"
        self._notice = "正在生成二维码…"
        self.changed.emit()
        qr = self._qr = QrLoginController(self, store=self.bili)

        def image(url):
            if self._qr is not qr:
                return
            try:
                pix = qr_pixmap(url)
            except RuntimeError:
                self._stop_scan()
                self._notice = "二维码生成失败，请重新获取。"
                self.changed.emit()
                return
            self.stage._seq += 1
            self._key = f"account-qr-{self.stage._seq}"
            if self.stage._image_provider is not None:
                self.stage._image_provider.put_image(self._key, pix.toImage())
            self.changed.emit()

        def state(value, message):
            if self._qr is not qr:
                return
            if value == bilibili_login.SUCCESS:
                self._completed("bilibili", "哔哩哔哩已登录")
                return
            self._notice = message
            self.changed.emit()

        qr.qr_ready.connect(image)
        qr.qr_cleared.connect(self._drop_image)
        qr.state_changed.connect(state)
        qr.start()

    @Slot()
    def importSession(self):
        if self._page != "youtube":
            return
        path, _ = QFileDialog.getOpenFileName(None, "选择 YouTube 会话文件", "", "Cookies 文件 (*.txt)")
        if not path or self._page != "youtube":
            return
        try:
            self.youtube.import_file(Path(path))
        except (OSError, youtube_login.SessionError):
            self._notice = "无法导入，请检查文件格式和会话有效期。"
            self.changed.emit()
            return
        self._completed("youtube", "已导入 YouTube 本机会话")

    @Slot()
    def confirmRemoval(self):
        if self._page in ("bilibili", "youtube", *DRIVES, *site_media.NAMES):
            self._page = "remove-" + self._page
            self._notice = ""
            self.changed.emit()

    @Slot()
    def removeLocal(self):
        if self._page.startswith("remove-") and self._page[7:] in site_media.NAMES:
            self.sites.launch(self._page[7:], "clear")
            return
        if self._page.startswith("remove-") and self._page[7:] in DRIVES:
            self._remove_drive(self._page[7:])
            return
        if self._page not in ("remove-bilibili", "remove-youtube"):
            return
        try:
            (self.bili if self._page == "remove-bilibili" else self.youtube).clear()
        except (OSError, bilibili_login.SessionStoreError, youtube_login.SessionError):
            self._notice = "清除失败，请检查本机文件权限。"
            self.changed.emit()
            return
        self.stage.authorization_changed(self._page[7:])
        self._local()
        self.back()
        self._notice = "本机会话已清除"
        self.changed.emit()

    @Slot()
    def switchDrive(self):
        if self._page in DRIVES and self.stage.engineOnline:
            drive = self._page
            self.back()
            self.stage.panLogin(drive)

    def _remove_drive(self, provider):
        stage = self.stage
        if self._signing_out or not stage.engineOnline:
            self._notice = "请等待当前操作完成，或重新连接引擎。"
            self.changed.emit()
            return
        self._signing_out = provider
        self._notice = "正在退出…"
        self.changed.emit()

        def done(_data, error):
            self._signing_out = ""
            if not error:
                stage._accounts_epoch += 1
                stage._set_pan_login(provider, False)
                # A logged-out platform must not keep serving its old share
                # session in the workbench.
                stage._invalidate_platform_share(provider)
                stage.panAccountsChanged.emit()
            if self._page == "remove-" + provider:
                if not error:
                    self.back()
                self._notice = "退出失败，请检查引擎连接。" if error else "已退出本机网盘账号"
                self.changed.emit()

        stage._engine.request("logout", {"provider": provider}, done)

    @Slot()
    def channels(self):
        if self._page != "channels":
            return
        stage = self.stage
        key = stage.selectedEntryKey
        current = stage._parsed_model.get_entry(key) or {}
        self.close()
        stage.navigate("entry")
        if current.get("canAuthorize") and current.get("status") == "failed":
            stage.authorizeChannels(key)
        else:
            stage.toast.emit("请先在工作台粘贴并解析视频号分享链接。", "info")

    def _telegram(self, address=""):
        if self._tg is not None:
            self._tg.raise_()
            self._tg.activateWindow()
            return
        if not self.stage.engineOnline:
            if not self.visible:
                self.open()
            self._notice = "连接下载引擎后即可使用 Telegram"
            self.changed.emit()
            return
        from ..telegram_dialog import TelegramDialog
        dlg = self._tg = TelegramDialog(self.stage._engine)
        if address:
            dlg.address.setText(address)
        dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
        dlg.added.connect(lambda tasks: self.stage._on_pan_list_tasks({"tasks": tasks}, ""))

        def finished(_result):
            self._tg = None
            dlg.deleteLater()
            if self.visible:
                self._engine_changed()

        dlg.finished.connect(finished)
        dlg.show()
        dlg.start()
