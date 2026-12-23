"""Run the existing offline verifier independently of the network engine."""
import json
import sys
from pathlib import Path
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QFileDialog,QPushButton
from . import torrent_input
from .pan_dialogs import plain_label


class VerifyButton(QPushButton):
    def __init__(self,page):
        super().__init__("离线校验",page)
        self.setToolTip("选择本地 v1 种子与已下载的完整文件或目录，逐块校验，不连接其他节点。")
        self.note=plain_label()
        self.note.hide()
        self.process=QProcess(self)
        self.process.readyReadStandardOutput.connect(self.consume)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)
        self.clicked.connect(self.choose)
        self.running=False

    def choose(self):
        if self.running:
            self.cancel()
            return
        filename,_=QFileDialog.getOpenFileName(self,"选择校验用 BT v1 种子","","种子 (*.torrent)")
        if not filename:
            return
        try:
            info,identity=torrent_input._read_metadata(Path(filename))
        except ValueError as error:
            self.note.setText(str(error))
            self.note.show()
            return
        if b"files" in info:
            target=QFileDialog.getExistingDirectory(self,"选择包含全部种子文件的根目录")
        else:
            target,_=QFileDialog.getOpenFileName(self,"选择要校验的完整文件")
        if target:
            self.start(filename,target,identity)

    def start(self,filename,target,identity):
        if self.running:
            return
        self.running=True
        self.cancelled=False
        self.result={}
        self.buffer=b""
        self.note.setText("正在离线校验分块…")
        self.note.show()
        self.setText("停止校验")
        self.process.setWorkingDirectory(str(Path(__file__).resolve().parents[1]))
        python=Path(sys.executable)
        if python.name.lower()=="pythonw.exe":
            python=python.with_name("python.exe")
        self.process.start(str(python),["-m","link_downloader.torrent_input",
                           "--identity",identity.hex(),str(filename),str(target)])

    def cancel(self):
        if self.running:
            self.cancelled=True
            self.process.kill()

    def consume(self):
        self.buffer+=bytes(self.process.readAllStandardOutput())
        *lines,self.buffer=self.buffer.split(b"\n")
        for line in lines:
            try:
                frame=json.loads(line)
            except ValueError:
                continue
            if not isinstance(frame,dict):
                continue
            if "pct" in frame:
                self.note.setText(f"正在离线校验 · {frame['pct']}%")
            else:
                self.result=frame

    def failed(self,error):
        if error==QProcess.ProcessError.FailedToStart:
            self.finished(1,None)

    def finished(self,code,status):
        self.consume()
        self.running=False
        self.setText("离线校验")
        if self.cancelled:
            self.note.setText("已停止校验，未修改本地文件。")
        elif not code and status==QProcess.ExitStatus.NormalExit and self.result.get("verified"):
            self.note.setText(f"离线校验通过 · {self.result['verified']} 个分块一致。")
        else:
            self.note.setText(self.result.get("error") or "离线校验未完成，请检查文件和目录。")
