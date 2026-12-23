"""Session controls for local lanes and the separate native task scheduler."""
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QSpinBox


class ScheduleDialog(QDialog):
    def __init__(self, panel):
        super().__init__(panel)
        self.setWindowTitle("下载调度")
        self.panel = panel
        self.closed = False
        self.original = None
        self.form = QFormLayout(self)
        self.local = self.number("视频和直链合计（本次运行）", 1, 2)
        self.local.setValue(panel.video.max_active)
        self.native = self.number("网盘、BT 和 Telegram 合计", 1, 20)
        self.speed = self.number("引擎限速（KiB/s）", 0, 1048576)
        self.speed.setSpecialValueText("不限速")
        self.retries = self.number("引擎自动重试次数", 0, 20)
        self.fields = {"maxConcurrent": self.native, "speedLimitKB": self.speed,
                       "maxAutoRetries": self.retries}
        self.note = QLabel("网盘引擎未连接，仅调整本地调度。")
        self.note.setWordWrap(True)
        self.form.addRow(self.note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                        QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.apply)
        self.buttons.rejected.connect(self.reject)
        self.form.addRow(self.buttons)
        for field in self.fields.values():
            field.setEnabled(False)
        if panel.engine.online and not panel.engine.closing:
            self.note.setText("正在读取网盘引擎配置…")
            panel.engine.request("getSettings", callback=self.loaded)

    def done(self, result):
        self.closed = True
        super().done(result)

    def number(self, label, low, high):
        field = QSpinBox()
        field.setRange(low, high)
        self.form.addRow(label, field)
        return field

    def loaded(self, settings, error):
        if self.closed:
            return
        if error or not isinstance(settings, dict) or any(
                type(settings.get(key)) is not int
                or not field.minimum() <= settings[key] <= field.maximum()
                for key, field in self.fields.items()):
            self.note.setText("引擎配置不可用，仅调整本地调度。")
            return
        self.original = dict(settings)
        for key, field in self.fields.items():
            field.setValue(settings[key])
            field.setEnabled(True)
        self.note.setText("减少并发不会中断运行中的任务。网盘、BT 与 Telegram 共用任务名额，"
                          "引擎配置会保存。BT 传输速率取决于内核支持。")

    def apply(self):
        changes = {k: field.value() for k, field in self.fields.items()
                   if self.original and field.value() != self.original[k]}
        if not changes:
            self.saved(None, "")
            return
        self.buttons.setEnabled(False)
        self.note.setText("正在保存…")
        def merge(current, error):
            if self.closed:
                return
            if error or not isinstance(current, dict) or not self.original.keys() <= current.keys():
                self.saved(None, "读取失败")
                return
            self.panel.engine.request("saveSettings", {"settings": {**current, **changes}}, self.saved)
        self.panel.engine.request("getSettings", callback=merge)

    def saved(self, result, error):
        if self.closed:
            return
        if error:
            self.buttons.setEnabled(True)
            self.note.setText("保存失败，请检查网盘引擎连接后重试。")
            return
        self.panel.video.max_active = self.local.value()
        self.panel.video.schedule()
        self.accept()
