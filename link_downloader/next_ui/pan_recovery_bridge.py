"""Manual, serial recovery of existing cloud tasks. Never issues cleanup requests."""
from collections import deque

from PySide6.QtCore import QObject, Property, QTimer, Signal, Slot

from ..history import _safe_title
from ..pan_engine import PROVIDERS
from ..pan_recovery import cleanup_summary, eligible


class PanRecoveryBridge(QObject):
    changed = Signal()

    def __init__(self, stage):
        super().__init__(stage)
        self.stage = stage
        self._visible = self._busy = False
        self._rows = []
        self._keys = []
        self._pending = deque()
        self._attempts = {}
        self._epoch = 0
        self._note = self._message = ""

    visible = Property(bool, lambda self: self._visible, notify=changed)
    busy = Property(bool, lambda self: self._busy, notify=changed)
    message = Property(str, lambda self: self._message, notify=changed)
    cleanupNote = Property(str, lambda self: self._note, notify=changed)
    rows = Property("QVariantList", lambda self: [dict(r) for r in self._rows], notify=changed)

    def reset(self):
        self._attempts.clear()
        self.close()

    @Slot()
    def close(self):
        self._epoch += 1
        self._pending.clear()
        self._keys.clear()
        self._rows.clear()
        self._visible = self._busy = False
        self._note = self._message = ""
        self.changed.emit()

    def observe(self, key, task):
        # Keep unacknowledged submissions guarded across dialog reopenings.
        if not eligible(task) or self._attempts.get(key) != (task["provider"], task["status"]):
            self._attempts.pop(key, None)

    def submitted(self, key):
        return key in self._attempts

    def open(self):
        if self._visible or not self.stage._pan_engine_available():
            return
        self._visible = self._busy = True
        self._message = "正在核对网盘任务…"
        self._note = cleanup_summary(getattr(self.stage._engine, "data_dir", None))
        self._epoch += 1
        epoch = self._epoch
        self.changed.emit()

        def listed(result, error):
            if epoch != self._epoch or not self._busy:
                return
            self._busy = False
            tasks = result.get("tasks") if isinstance(result, dict) else result
            if error or not isinstance(tasks, list):
                self._message = "无法核对任务，请关闭后重试。"
                self.changed.emit()
                return
            seen = set()
            for task in tasks:
                if not isinstance(task, dict) or not eligible(task):
                    continue
                key = task["id"]
                if key in seen:
                    continue
                seen.add(key)
                signature = (task["provider"], task["status"])
                if not self._matches(key, signature):
                    continue
                self._keys.append((key, signature))
                paused = task["status"] == "paused"
                blocked = self.submitted(key)
                self._rows.append(dict(name=_safe_title(task.get("name")) or "未命名任务",
                                       source=PROVIDERS[task["provider"]], paused=paused,
                                       state="待核对" if blocked else ("已暂停" if paused else "失败"),
                                       checked=False, enabled=not blocked))
            self._message = f"共 {len(self._rows)} 项。已提交的任务请在队列中核对。" if self._rows else "没有暂停或失败的网盘任务。"
            self.changed.emit()

        self.stage._engine.request("listTasks", {}, listed)

    def _matches(self, key, signature):
        task = self.stage._pan_tasks_raw.get(key, {})
        return task.get("id") == key and (task.get("provider"), task.get("status")) == signature

    @Slot(int)
    def toggle(self, index):
        if not self._busy and 0 <= index < len(self._rows) and self._rows[index]["enabled"]:
            row = self._rows[index]
            row["checked"] = not row["checked"]
            self.changed.emit()

    @Slot()
    def selectPaused(self):
        if not self._busy:
            for row in self._rows:
                row["checked"] = row["paused"] and row["enabled"]
            self.changed.emit()

    @Slot()
    def submit(self):
        if not self._visible or self._busy:
            return
        self._pending = deque(i for i, r in enumerate(self._rows) if r["checked"] and r["enabled"])
        if self._pending:
            self._epoch += 1
            self._busy = True
            self._success = self._skipped = 0
            self._advance(self._epoch)

    def _advance(self, epoch):
        if epoch != self._epoch:
            return
        if not self.stage._pan_engine_available():
            self.close()
            return
        while self._pending:
            i = self._pending.popleft()
            key, signature = self._keys[i]
            row = self._rows[i]
            row.update(checked=False, enabled=False)
            if self.submitted(key) or not self._matches(key, signature):
                row["state"] = "已跳过"
                self._skipped += 1
                continue
            self._attempts[key] = signature
            row["state"] = "提交中"
            self._message = f"已提交 {self._success} 项，正在等待确认…"
            self.changed.emit()

            def reply(_result, error):
                if epoch != self._epoch or row["state"] != "提交中":
                    return
                if error:
                    row["state"] = "未确认"
                    self._busy = False
                    self._message = "此项未确认，已停止。请核对队列及账号，未提交项仍保留勾选。"
                else:
                    row["state"] = "已提交"
                    self._success += 1
                    QTimer.singleShot(0, lambda: self._advance(epoch))
                self.changed.emit()

            self.stage._engine.request("resume", {"id": key}, reply)
            return
        self._busy = False
        self._message = f"已提交 {self._success} 项，跳过 {self._skipped} 项。请在队列中查看进度。"
        self.changed.emit()
