"""Explicit, session-only retries for failed local network transfers."""
import time

from PySide6.QtCore import QTimer

from .. import channels, failure_help


def needs_repaste(queue, task):
    """Only a fresh transfer needs the private URL. Preserve publish recovery."""
    if not task or not task.get("authRequired") or task.get("site_video"):
        return False
    tid = task["id"]
    if tid in queue.private_urls or channels.code(task.get("url")):
        return False
    # Qt signals omit internal stage and publication records.
    return not queue._recovery_hold(tid, queue.tasks.get(tid, task))


def eligible(task):
    if (not task or task.get("status") != "failed" or task.get("site_video")
            or task.get("parent_id")
            or (task.get("operation", "download") == "download" and channels.code(task.get("url")))
            or task.get("operation", "download") not in ("download", "download_web_media")):
        return False
    error = task.get("error")
    if not isinstance(error, str) or any(s in error.lower() for s in (
        "403", "429", "证书", "安全连接", "过期", "失效", "授权", "重试会重新", "配额", "验证码", "限流",
        "写入", "目录", "清理", "清除", "权限", "登录", "forbidden", "drm",
    )):
        return False
    return failure_help.classify(task)[0] == "网络连接"


class NetworkRetries:
    delays = (10, 30, 90)

    def __init__(self, owner, queue, refresh):
        self.queue = queue
        self.refresh = refresh
        self.plans = {}  # task id -> (1-based attempt, monotonic deadline or None while in flight)
        self.timer = QTimer(owner)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.fire)

    def shutdown(self):
        self.plans.clear()
        self.timer.stop()

    def _arm(self):
        pending = [due for _, due in self.plans.values() if due is not None]
        if pending:
            self.timer.start(max(1, int((min(pending) - time.monotonic()) * 1000)))
        else:
            self.timer.stop()

    def can_retry(self, task):
        return eligible(task) and not needs_repaste(self.queue, task)

    def toggle(self, tid):
        if tid in self.plans:
            del self.plans[tid]
        elif self.can_retry(self.queue.tasks.get(tid)):
            self.plans[tid] = (1, time.monotonic() + self.delays[0])
        else:
            return
        self._arm()
        self.refresh()

    def observe(self, task):
        tid = task["id"]
        if tid not in self.plans:
            return
        number, due = self.plans[tid]
        if due is not None and self.can_retry(task):
            return
        if due is None:
            if task["status"] in ("queued", "running"):
                return
            if number < len(self.delays) and self.can_retry(task):
                self.plans[tid] = (number + 1, time.monotonic() + self.delays[number])
                self._arm()
                return
        del self.plans[tid]
        self._arm()

    def fire(self):
        now = time.monotonic()
        for tid, (number, due) in list(self.plans.items()):
            if due is None or due > now or self.plans.get(tid) != (number, due):
                continue
            task = self.queue.tasks.get(tid)
            if self.queue.closing or not self.can_retry(task):
                self.plans.pop(tid, None)
                continue
            self.plans[tid] = (number, None)
            self.queue.retry(tid)
            # A storage error can prevent the transition to queued.
            if self.queue.tasks.get(tid, {}).get("status") == "failed":
                self.plans.pop(tid, None)
        self._arm()
        self.refresh()
