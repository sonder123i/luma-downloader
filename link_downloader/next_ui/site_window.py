"""Run one site-scoped browser. Never give QML browser state or signed URLs."""
import json

from PySide6.QtCore import QProcess

from .. import site_media, domestic_short_links, xiaohongshu_gallery


class SiteWindow:
    def __init__(self, accounts):
        self.accounts = accounts
        self.stage = accounts.stage
        self.process = None
        self.entries = {}

    def close(self, previews_only=False):
        proc = self.process
        if proc is None or (previews_only and not proc.property("entry")):
            return
        self.process = None
        proc.kill()
        proc.waitForFinished(1500)
        proc.deleteLater()

    def notify(self, message, level="warning"):
        if self.accounts.visible:
            self.accounts._notice = message
            self.accounts.changed.emit()
        else:
            self.stage.toast.emit(message, level)

    def launch(self, site, action, *, entry="", task="", folder=""):
        if self.process is not None:
            self.notify("请先完成已打开的网页操作。")
            return
        if site not in site_media.NAMES or action not in ("pick", "login", "clear"):
            return
        if not site_media.HELPER.is_file():
            self.notify("缺少网页登录组件，请安装完整的 Windows 版。")
            return
        original = ""
        url = "https://www." + site + ".com/"
        if action == "pick":
            original = (self.stage._private_urls.get(entry, "") if entry else
                        self.stage._video_queue.tasks.get(task, {}).get("url", ""))
            platform, canonical = site_media.identify(original)
            if platform != site:
                return
            url = canonical or domestic_short_links.short_ref(original).url
            if site == "xiaohongshu" and canonical:
                url = xiaohongshu_gallery.share_context(original) or canonical

        proc = self.process = QProcess(self.accounts)
        proc.setProperty("entry", entry)

        def started():
            proc.write((json.dumps(dict(site=site, action=action, url=url)) + "\n").encode("ascii"))
            proc.closeWriteChannel()

        def finished(code, *args):
            if self.process is not proc:
                return
            self.process = None
            result = bytes(proc.readAllStandardOutput())
            proc.deleteLater()
            if code == 1:
                return
            if code != 0:
                self.notify("网页操作未完成，请检查 Microsoft Edge WebView2 运行时。")
                return
            if action == "pick":
                self.consume(original, result, entry, task, folder)
                return
            self.stage.authorization_changed(site)
            if action == "clear":
                self.revoke(site)
            if self.accounts.page in (site, "remove-" + site):
                self.accounts.back()
            self.notify(site_media.NAMES[site] + ("本机网页数据已清除。" if action == "clear"
                        else "网页已关闭。登录状态以官网显示为准。"), "info")

        proc.started.connect(started)
        proc.finished.connect(finished)
        proc.errorOccurred.connect(lambda e: finished(3) if e == QProcess.ProcessError.FailedToStart else None)
        proc.start(str(site_media.HELPER), [])

    def revoke(self, site):
        queue = self.stage._video_queue
        for sources in (self.entries, queue.site_sources):
            for key, source in list(sources.items()):
                if site_media.identify(source["page"])[0] == site:
                    sources.pop(key)
                    if sources is self.entries:
                        self.stage._preview_bridge.cancel_entry(key)
                        self.stage._on_preview_failed(key, "已清除网页数据，请重新读取。")

    def consume(self, original, result, entry="", task="", folder=""):
        stage = self.stage
        try:
            data = site_media.clean(original, json.loads(result)) if len(result) <= 32768 else None
        except (ValueError, RecursionError):
            data = None
        if not data:
            self.notify("作品不匹配或未提供支持的 MP4 地址。请核对作品后再试。")
            return
        if task:
            queue = stage._video_queue
            row = queue.tasks.get(task, {})
            if (row.get("site_video") and row.get("url") == original == data["page"]
                    and row.get("status") in ("paused", "failed", "cancelled")):
                queue.site_sources[task] = data
                if folder:
                    if not queue.retry_in_directory(task, folder):
                        queue.site_sources.pop(task, None)
                        self.notify("目录不可写或任务状态已变化，请重新选择。")
                else:
                    queue.retry(task)
        elif (original == stage._private_urls.get(entry) and
              (stage._parsed_model.get_entry(entry) or {}).get("status") in ("ready", "failed")):
            stage._on_canonical_video(entry, data["page"])
            stage._start_entry_inspect(entry, data["page"], channel_source=data)
