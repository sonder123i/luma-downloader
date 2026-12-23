"""Incremental traversal using the existing authenticated share session."""
from PySide6.QtCore import QTimer,Qt
from PySide6.QtWidgets import QAbstractItemView,QCheckBox,QWidget,QHBoxLayout,QPushButton,QLineEdit,QTreeWidgetItem
from .share_index import Index,estimate,free_bytes,size_of,normalized
from .download_queue import size_text
from .pan_dialogs import plain_label

CHECKED=Qt.CheckState.Checked
EMPTY=Qt.CheckState.Unchecked
ROLE=Qt.ItemDataRole.UserRole


class ShareSearch:
    def __init__(self,page,layout):
        self.page=page
        self.active=False
        self.token=0
        self.request_id=0
        self.index=None
        self.rows=[]
        self.checked=set()
        self.visible=set()
        self.cursor=None
        self.unread=[]
        self.stopped=False
        self.stop_add=False
        self.locked=set()
        self.positions={}
        self.bar=QWidget()
        row=QHBoxLayout(self.bar)
        row.setContentsMargins(0,0,0,0)
        self.query=QLineEdit()
        self.query.setAccessibleName("搜索整个分享")
        self.query.setPlaceholderText("文件名或目录 · 空格分词，留空列出全部文件")
        self.query.setClearButtonEnabled(True)
        self.go=QPushButton("跨目录搜索")
        self.all=QPushButton("全选结果")
        self.none=QPushButton("清空勾选")
        self.close=QPushButton("返回目录")
        row.addWidget(self.query,1)
        for button in (self.go,self.all,self.none,self.close):
            row.addWidget(button)
        layout.addWidget(self.bar)
        self.summary=plain_label()
        status=QHBoxLayout()
        self.keep=QCheckBox("跨筛选保留勾选")
        self.keep.setToolTip("开启后，隐藏的已勾选文件也会下载。关闭后仅保留当前筛选内的勾选。")
        self.keep.toggled.connect(self.filter)
        status.addWidget(self.summary,1)
        status.addWidget(self.keep)
        layout.addLayout(status)
        self.query.returnPressed.connect(self.start)
        self.query.textChanged.connect(self.filter)
        self.go.clicked.connect(self.start)
        self.all.clicked.connect(lambda: self.select(True))
        self.none.clicked.connect(lambda: self.select(False))
        self.close.clicked.connect(self.leave)

    def bind(self):
        self.page.files.itemChanged.connect(self.changed)
        self.page.directory.textChanged.connect(self.space)
        self.space()

    def space(self,*_):
        self.free=free_bytes(self.page.directory.text())
        self.refresh()

    def refresh(self):
        p=self.page
        cloud=bool(p.session and p.provider in ("baidu","quark","mega","pan123","torrent"))
        self.bar.setVisible(cloud)
        scanning=p.operation=="scan"
        idle=bool(cloud and p.engine.online and not p.engine.closing and not p.operation)
        self.query.setEnabled(idle or scanning)
        adding=self.active and p.operation=="add"
        self.keep.setVisible(cloud and self.active)
        self.keep.setEnabled(idle)
        self.go.setEnabled(idle or scanning or (adding and not self.stop_add))
        self.go.setText("等待本批回执" if adding and self.stop_add else "停止后续提交" if adding
                        else "停止搜索" if scanning else "继续搜索" if self.stopped
                        else f"重试 {len(self.unread)} 个目录" if self.unread
                        else "重新扫描" if self.active else "跨目录搜索")
        for button in (self.all,self.none,self.close):
            button.setVisible(self.active)
            button.setEnabled(idle)
        self.summary.setVisible(cloud)
        if not cloud:
            return
        if self.active:
            entries=self.selected()
            prefix=f"匹配 {len(self.visible)} / {len(self.rows)} · "
            hidden=len(self.checked-self.visible)
            if hidden:
                prefix+=f"含隐藏勾选 {hidden} 项 · "
            self.all.setEnabled(idle and bool(self.visible-self.locked))
            self.none.setEnabled(idle and bool(self.checked))
        else:
            entries=[i.data(0,ROLE) for i in p.files.selectedItems()]
            prefix=""
        size,unknown=estimate(entries)
        label=f"{prefix}已选 {len(entries)} 项 · {'至少 ' if unknown else ''}{size_text(size)}"
        if unknown:
            label+=f" · {unknown} 项大小待确认"
        if self.free is not None:
            label+=f" · 可用 {size_text(self.free)}"
            if size>self.free:
                label+=" · 空间不足"
        self.summary.setText(label)

    def selected(self):
        chosen=self.checked if self.keep.isChecked() else self.checked & self.visible
        return [self.index.files[i][0] for i in sorted(chosen-self.locked)]

    def invalidate(self):
        self.token+=1
        request,self.request_id=self.request_id,0
        if request and hasattr(self.page.engine,"cancel"):
            self.page.engine.cancel(request)

    def reset(self):
        self.invalidate()
        if self.page.operation=="scan":
            self.page.operation=""
        self.active=False
        self.keep.setChecked(False)
        self.cursor=None
        self.unread.clear()
        self.locked.clear()
        self.positions.clear()
        self.stop_add=self.stopped=False
        self.rows.clear()
        self.checked.clear()
        self.visible.clear()
        self.index=None
        self.query.clear()
        self.page.files.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.page.files.setHeaderLabels(["文件名","大小"])

    def leave(self):
        if self.page.operation or not self.active:
            return
        self.reset()
        self.page.render_folder()
        self.page.end(self.page.selection_hint())

    def start(self):
        p=self.page
        if p.operation=="add" and self.active:
            self.stop_add=True
            p.set_notice("已请求停止后续提交，正在等待本次请求返回。")
            self.refresh()
            return
        if p.operation=="scan":
            self.invalidate()
            self.finish(True)
            return
        if not self.go.isEnabled() or p.operation or not p.session or not p.folders:
            return
        self.invalidate()
        if self.active and (self.stopped or self.unread):
            if not self.stopped:
                self.index.pending.extend(self.unread)
                self.unread.clear()
            self.stopped=False
            p.begin("scan","正在继续检索，原有勾选已保留…")
            if self.cursor is not None:
                self.read(self.token,*self.cursor)
            elif self.index.pending:
                self.next_dir(self.token)
            else:
                self.finish(False)
            return
        self.locked.clear()
        self.positions.clear()
        self.active=True
        self.index=Index()
        self.rows.clear()
        self.visible.clear()
        self.checked.clear()
        p.files.clear()
        p.files.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        p.files.setHeaderLabels(["分享内路径","大小"])
        p.folder_label.setText("全部分享文件")
        p.begin("scan","正在检索分享目录…")
        self.read(self.token,(),iter(p.folders[0][1]))

    def read(self,token,parent,items):
        if token!=self.token or self.page.operation!="scan":
            return
        self.cursor=(parent,items)
        tree=self.page.files
        old=tree.blockSignals(True)
        exhausted=False
        words=self.words()
        try:
            for _ in range(200):
                try:
                    value=next(items)
                except StopIteration:
                    exhausted=True
                    break
                self.index.add(value,parent)
                i=len(self.rows)
                if len(self.index.files)==i:
                    continue
                entry,label=self.index.files[i]
                size=size_of(entry)
                row=QTreeWidgetItem([entry["path"],size_text(size if size is not None else -1)])
                row.setData(0,ROLE,entry)
                row.setData(0,int(ROLE)+1,i)
                row.setCheckState(0,EMPTY)
                row.setToolTip(0,entry["path"])
                tree.addTopLevelItem(row)
                self.rows.append(row)
                self.positions[str(entry["id"])]=i
                if all(word in label for word in words):
                    self.visible.add(i)
                else:
                    row.setHidden(True)
        finally:
            tree.blockSignals(old)
        self.refresh()
        if exhausted:
            self.cursor=None
        if not exhausted:
            QTimer.singleShot(0,lambda:self.read(token,parent,items))
        elif self.index.pending:
            QTimer.singleShot(0,lambda:self.next_dir(token))
        else:
            self.finish(False)

    def next_dir(self,token):
        if token!=self.token or self.page.operation!="scan":
            return
        key,parent=self.index.pending[0]
        self.index.visited+=1
        self.page.set_notice(f"正在读取第 {self.index.visited} 个子目录，已发现 {len(self.rows)} 个文件…")
        replied=False
        def received(entries,error):
            nonlocal replied
            if replied or token!=self.token or self.page.operation!="scan":
                return
            replied=True
            self.request_id=0
            self.index.pending.popleft()
            if error or not isinstance(entries,list):
                self.unread.append((key,parent))
                entries=[]
            self.read(token,parent,iter(entries))
        request=self.page.engine.request("listDir",dict(sessionId=self.page.session,dirId=key),received)
        if not replied and token==self.token:
            self.request_id=request

    def finish(self,stopped):
        self.stopped=stopped
        failures=self.index.failures+len(self.unread)
        label="已停止，仅显示已读取内容" if stopped else f"已读取 {self.index.visited} 个子目录"
        if failures:
            label+=f"，{failures} 个目录或条目未能读取，结果不完整"
        hint="仅下载勾选的文件，保留分享内目录。"
        if self.unread:
            hint+=f"可在搜索栏重试 {len(self.unread)} 个目录。"
        if stopped:
            hint+="点击继续搜索可从中断处接着读取。"
        if self.page.provider=="torrent":
            hint+="BT 下载期间可能上传分块。"
        self.page.end(label+"。"+hint,error=bool(failures))

    def words(self):
        return normalized(self.query.text()).split()

    def filter(self,*_):
        if not self.active:
            return
        words=self.words()
        self.visible={i for i,(_,label) in enumerate(self.index.files) if all(w in label for w in words)}
        tree=self.page.files
        old=tree.blockSignals(True)
        try:
            for i,row in enumerate(self.rows):
                row.setHidden(i not in self.visible)
                if not self.keep.isChecked() and i not in self.visible and i in self.checked:
                    row.setCheckState(0,EMPTY)
            if not self.keep.isChecked():
                self.checked.intersection_update(self.visible)
        finally:
            tree.blockSignals(old)
        self.page.update_controls()

    def changed(self,item,column):
        if not self.active or column!=0:
            return
        i=item.data(0,int(ROLE)+1)
        if i in self.visible and i not in self.locked and item.checkState(0)==CHECKED:
            self.checked.add(i)
        else:
            self.checked.discard(i)
        self.page.update_controls()

    def select(self,yes):
        if not self.active:
            return
        keep=self.checked if self.keep.isChecked() else set()
        self.mark((self.visible|keep)-self.locked if yes else set())

    def retain(self,entries):
        ids={str(e["id"]) for e in entries}
        self.mark({self.positions[key] for key in ids if key in self.positions}-self.locked)

    def acknowledge(self,entries,confirmed):
        tree=self.page.files
        old=tree.blockSignals(True)
        try:
            for entry in entries:
                i=self.positions.get(str(entry["id"]))
                if i is None or i in self.locked:
                    continue
                self.locked.add(i)
                self.checked.discard(i)
                row=self.rows[i]
                row.setCheckState(0,EMPTY)
                row.setDisabled(True)
                row.setText(0,entry["path"]+("（已提交）" if confirmed else "（待核对队列）"))
        finally:
            tree.blockSignals(old)
        self.refresh()

    def mark(self,indices):
        changed=self.checked ^ indices
        self.checked=indices
        tree=self.page.files
        old=tree.blockSignals(True)
        try:
            for i in changed:
                self.rows[i].setCheckState(0,CHECKED if i in indices else EMPTY)
        finally:
            tree.blockSignals(old)
        self.page.update_controls()
