"""Optional, user-selected official CLI. Only request share metadata."""
import json
from pathlib import Path
import re
from PySide6.QtCore import QProcess,QTimer,Qt
from PySide6.QtWidgets import QDialog,QFileDialog,QTreeWidget,QTreeWidgetItem,QVBoxLayout,QHBoxLayout,QPushButton
from .pan_dialogs import plain_label
from .download_queue import size_text

IDENT=re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_-]{0,191}")
LIMIT=4*1024*1024


def arguments(share,parent="",token=""):
    if not IDENT.fullmatch(share) or (parent and not IDENT.fullmatch(parent)):
        raise ValueError
    if token and not re.fullmatch(r"[A-Za-z0-9_+/=.~-]{1,2048}",token):
        raise ValueError
    args=["share","get",share,"-F","json","-l","100"]
    if parent:
        args+=["--parent",parent]
    if token:
        args+=["--token",token]
    return args


def decode(raw):
    if len(raw)>LIMIT:
        raise ValueError
    data=json.loads(raw)
    if not isinstance(data,dict) or not isinstance(data.get("file_list"),list):
        raise ValueError
    files=[]
    for item in data["file_list"]:
        if not isinstance(item,dict):
            raise ValueError
        key,name=item.get("id"),item.get("name")
        if not isinstance(key,str) or not IDENT.fullmatch(key) or not isinstance(name,str):
            raise ValueError
        folder=item.get("kind") in ("drive#folder","folder")
        size=str(item.get("size"))
        label="文件夹" if folder else size_text(int(size)) if re.fullmatch("[0-9]{1,19}",size) else "—"
        files.append((key," ".join(name.split())[:400],folder,label))
    token=data.get("next_page_token") or ""
    if not isinstance(token,str):
        raise ValueError
    arguments("check",token=token)
    return files,token


class Preview(QDialog):
    def __init__(self,share,parent=None):
        super().__init__(parent)
        self.share=share
        self.binary=""
        self.stack=[("","分享目录")]
        self.token=""
        self.seen=set()
        self.busy=False
        self.setWindowTitle("PikPak · 只读预览")
        self.resize(600,400)
        layout=QVBoxLayout(self)
        layout.addWidget(plain_label("仅运行你选择的官方 PikPak CLI，使用其现有登录状态。仅列出文件，不转存或下载。请勿运行来源不明的程序。"))
        self.info=plain_label("选择已安装的 pikpak.exe 后读取分享。暂不支持需提取码的分享。")
        layout.addWidget(self.info)
        self.tree=QTreeWidget()
        self.tree.setHeaderLabels(["名称","大小"])
        self.tree.setColumnWidth(0,420)
        self.tree.setRootIsDecorated(False)
        self.tree.itemDoubleClicked.connect(self.enter)
        layout.addWidget(self.tree)
        bar=QHBoxLayout()
        self.load=QPushButton("选择 CLI 并读取")
        self.back=QPushButton("上一级")
        self.more=QPushButton("下一页")
        for widget in (self.load,self.back,self.more):
            widget.setAutoDefault(False)
            bar.addWidget(widget)
        layout.addLayout(bar)
        self.load.clicked.connect(self.pick)
        self.back.clicked.connect(lambda:self.fetch(self.stack[:-1]))
        self.more.clicked.connect(lambda:self.fetch(self.stack,self.token))
        self.proc=QProcess(self)
        self.proc.readyReadStandardOutput.connect(self.consume)
        self.proc.readyReadStandardError.connect(self.proc.readAllStandardError)
        self.proc.finished.connect(self.finished)
        self.proc.errorOccurred.connect(self.failed)
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.proc.kill)
        self.controls()

    def controls(self):
        self.load.setEnabled(not self.busy)
        self.back.setEnabled(not self.busy and len(self.stack)>1)
        self.more.setEnabled(not self.busy and bool(self.token))

    def pick(self):
        name,_=QFileDialog.getOpenFileName(self,"选择已验证来源的 PikPak CLI","","PikPak CLI (pikpak.exe pikpak)")
        if not name:
            return
        file=Path(name)
        if not file.is_absolute() or file.name.lower() not in ("pikpak.exe","pikpak") or not file.is_file():
            self.info.setText("请选择本机官方 PikPak CLI。")
            return
        self.binary=str(file)
        self.fetch([("","分享目录")])

    def enter(self,row,*_):
        key=row.data(0,Qt.ItemDataRole.UserRole)
        if key and not self.busy and key not in {k for k,_ in self.stack}:
            self.fetch(self.stack+[(key,row.text(0))])

    def fetch(self,stack,token=""):
        if self.busy or not stack or not self.binary:
            return
        args=arguments(self.share,stack[-1][0],token)
        self.request=(stack,token)
        self.busy=True
        self.controls()
        self.raw=bytearray()
        self.info.setText("正在读取分享目录…")
        self.timer.start(30000)
        self.proc.start(self.binary,args)
        self.proc.closeWriteChannel()

    def consume(self):
        chunk=bytes(self.proc.readAllStandardOutput())
        if len(self.raw)+len(chunk)>LIMIT:
            self.raw.clear()
            self.proc.kill()
            return
        self.raw.extend(chunk)

    def failed(self,error):
        if error==QProcess.ProcessError.FailedToStart:
            self.finished(1,None)

    def finished(self,code,status):
        if not self.busy:
            return
        self.timer.stop()
        self.consume()
        self.busy=False
        try:
            if code or status!=QProcess.ExitStatus.NormalExit:
                raise ValueError
            files,next_token=decode(self.raw)
            stack,token=self.request
            if not token:
                self.seen.clear()
                self.tree.clear()
                self.tokens=set()
            self.tokens.add(token)
            self.stack=stack
            self.token=next_token if next_token not in self.tokens else ""
            for key,name,folder,size in files:
                if key in self.seen:
                    continue
                self.seen.add(key)
                row=QTreeWidgetItem([name,size])
                if folder:
                    row.setData(0,Qt.ItemDataRole.UserRole,key)
                self.tree.addTopLevelItem(row)
            self.info.setText(f"{stack[-1][1]} · 已读取 {len(self.seen)} 项，双击文件夹进入。"+
                              ("分页重复，已停止。" if next_token and not self.token else ""))
        except (ValueError,RecursionError):
            self.info.setText("读取失败，请检查 CLI 版本、登录和分享权限。")
        finally:
            self.raw.clear()
            self.controls()

    def done(self,result):
        self.timer.stop()
        self.busy=False
        if self.proc.state()!=QProcess.ProcessState.NotRunning:
            self.proc.kill()
            self.proc.waitForFinished(1000)
        super().done(result)
