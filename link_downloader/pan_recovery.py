"""Manual recovery via existing task IDs. No remote delete or transfer RPCs."""
from collections import deque
import json
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog,QHBoxLayout,QPushButton,QTreeWidget,QTreeWidgetItem,QVBoxLayout
from .pan_dialogs import plain_label
from .pan_engine import PROVIDERS

CLOUD={"baidu","quark","pan123","mega"}
CHECK=Qt.CheckState.Checked
EMPTY=Qt.CheckState.Unchecked


def cleanup_summary(directory):
    """Treat the engine snapshot as read-only and never display raw IDs or paths."""
    unknown="无法确认临时转存清理状态。请核对网盘，勿手动删除归属不明的文件。"
    if not isinstance(directory,(str,Path)):
        return unknown
    path=Path(directory)/"tasks.json"
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size>16*1024*1024:
            return unknown
        with path.open("rb") as stream:
            data=json.loads(stream.read(16*1024*1024+1))
        pending=data.get("cleanups")
        if not isinstance(pending,(dict,list)):
            return unknown
        if not pending:
            return "当前快照没有待清理记录。实际状态以网盘为准。"
        return f"快照含 {len(pending)} 条清理记录。由引擎处理，本窗口不删除云端文件。"
    except (OSError,ValueError,AttributeError,RecursionError):
        return unknown


def eligible(task):
    return (task.get("provider") in CLOUD and task.get("status") in {"paused","failed"}
            and isinstance(task.get("id"),str) and bool(task["id"]))


class RecoveryDialog(QDialog):
    def __init__(self,panel):
        super().__init__(panel)
        self.setWindowTitle("网盘任务恢复")
        self.resize(620,390)
        self.panel=panel
        self.engine=panel.engine
        self.epoch=panel.recovery_epoch
        self.closed=False
        self.busy=False
        self.attempted=set()
        self.rows={}
        layout=QVBoxLayout(self)
        layout.addWidget(plain_label("仅继续已暂停或失败的网盘任务。重试可能重新转存，请先核对网盘账号。"))
        self.tree=QTreeWidget()
        self.tree.setHeaderLabels(["任务","来源","状态"])
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(0,305)
        layout.addWidget(self.tree)
        self.note=plain_label(cleanup_summary(getattr(self.engine,"data_dir",None)))
        layout.addWidget(self.note)
        self.status=plain_label()
        layout.addWidget(self.status)
        bar=QHBoxLayout()
        self.all=QPushButton("全选暂停项")
        self.start=QPushButton("恢复勾选任务")
        self.stop=QPushButton("关闭")
        for button in (self.all,self.start,self.stop):
            bar.addWidget(button)
        layout.addLayout(bar)
        for (kind,key),(task,_) in panel.rows.items():
            if kind!="pan" or not eligible(task) or task["id"]!=key:
                continue
            status=task["status"]
            row=QTreeWidgetItem([task.get("name") or "未命名",PROVIDERS[task["provider"]],
                                 "已暂停" if status=="paused" else "失败"])
            row.setCheckState(0,EMPTY)
            self.tree.addTopLevelItem(row)
            self.rows[key]=(row,task["provider"],status)
        self.status.setText(f"可恢复 {len(self.rows)} 项。已完成、运行中和已取消的任务不参与。")
        self.all.clicked.connect(self.select_paused)
        self.start.clicked.connect(self.resume)
        self.stop.clicked.connect(self.reject)
        self.tree.itemChanged.connect(self.buttons)
        self.buttons()

    def buttons(self,*_):
        self.tree.setEnabled(not self.busy)
        self.all.setEnabled(not self.busy)
        self.stop.setText("停止后续恢复" if self.busy else "关闭")
        self.start.setEnabled(not self.busy and any(key not in self.attempted and row.checkState(0)==CHECK
                              for key,(row,_,_) in self.rows.items()))

    def select_paused(self):
        self.tree.blockSignals(True)
        for key,(row,_,status) in self.rows.items():
            row.setCheckState(0,CHECK if status=="paused" and key not in self.attempted else EMPTY)
        self.tree.blockSignals(False)
        self.buttons()

    def done(self,result):
        self.closed=True
        super().done(result)

    def resume(self):
        if self.busy or self.closed:
            return
        self.pending=deque(k for k,(row,_,_) in self.rows.items()
                           if k not in self.attempted and row.checkState(0)==CHECK)
        self.success=self.skipped=0
        self.busy=True
        self.buttons()
        self.advance()

    def advance(self):
        if self.closed:
            return
        if self.epoch!=self.panel.recovery_epoch or not self.engine.online or self.engine.closing:
            self.reject()
            return
        while self.pending:
            key=self.pending.popleft()
            row,provider,state=self.rows[key]
            current=self.panel.rows.get(("pan",key),({},None))[0]
            if (not eligible(current) or current["id"]!=key or current["provider"]!=provider
                    or current["status"]!=state):
                self.skipped+=1
                row.setText(2,"状态已变化")
                row.setCheckState(0,EMPTY)
                continue
            self.attempted.add(key)
            self.status.setText(f"已接受 {self.success} 项，正在提交下一项…")
            answered=False
            def reply(_result,error):
                nonlocal answered
                if answered or self.closed or self.epoch!=self.panel.recovery_epoch:
                    return
                answered=True
                row.setCheckState(0,EMPTY)
                row.setDisabled(True)
                if error:
                    row.setText(2,"未确认")
                    self.busy=False
                    self.status.setText("此项未确认，已停止。请核对队列和登录状态。未提交项仍保留勾选。")
                    self.buttons()
                    return
                self.success+=1
                row.setText(2,"已提交")
                QTimer.singleShot(0,self.advance)
            self.engine.request("resume",{"id":key},reply)
            return
        self.busy=False
        self.status.setText(f"已提交 {self.success} 项，跳过 {self.skipped} 项。实际进度请查看队列。")
        self.buttons()
