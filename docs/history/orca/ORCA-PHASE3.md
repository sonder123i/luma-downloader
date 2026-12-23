# Link 第三批 · 图文和混合媒体预览

直接连续完成 O09 至 O12。先读本文及 docs/Link-Parity-Plan.md 的 C03 和 G01–G02。此前的分集选择已由核心方完成接入，保留当前代码。只做独立组件、测试与演示，常规细节自主决定。需要额外字段先保留占位，在 docs/ORCA-REQUESTS.md 里记录，继续做其他独立项。

## 分工与改动范围

核心方负责五站解析、授权状态、缩略图请求与缓存、来源校验、真实页面接入、任务映射、命名与成品检查。Orca 负责可复用的图集选择界面。参考现有 ui/theme.py、media_card_format.py 和 episode_picker.py，复用成熟的样式与选择逻辑。

Orca 可新增 link_downloader/ui/gallery_picker.py、同目录 gallery_picker_*.py、tests/test_orca_gallery_*.py、scripts/orca_gallery_demo.py、.tmp/orca-gallery/。交接只更新 docs/ORCA-NEXT.md 和 docs/ORCA-REQUESTS.md。其他文件只读，尤其不改 link_page.py、worker.py、下载队列、站点解析、已交付的两批组件及全局样式。不打包、不读取账号、剪贴板和真实媒体目录。

## O09 数据与信号

从 link_downloader.ui.gallery_picker 导出不可变 GalleryRow 与 GalleryPicker(QWidget)。GalleryRow 按顺序接收 uid: str、number: int、kind: str、title: str、duration_ms: int | None = None、size_bytes: int | None = None、reason: str = ""。kind 为 image、live、video、audio。reason 非空则禁选。uid 由核心方提供，界面不读取或拼接任何网络地址。

- GalleryPicker(parent=None) 提供 set_rows(rows, checked=(), *, revision: int)、checked_ids()、clear()、refresh(palette)。同一 revision 内按 uid 识别，切换 revision 时清掉旧图和挂起状态。重复 uid 先报错再替换，错误输入保留旧列表。
- checked_ids() 返回按原始顺序排列的 uid 元组。selection_changed = Signal(object) 仅在用户改变勾选时发送，同一批量操作最多一次。set_rows 和 clear 不发送选择信号。
- visible_requested = Signal(int, object) 发送 revision 和可见区域及紧邻缓冲区域需要的 uid 元组。批量去重，不逐帧重复索取。音频使用独立占位，不索取图片。set_thumbnail(uid: str, revision: int, image: QImage) -> bool 在主线程投图，拒绝旧版本及未知 ID。空图显示失败占位，不自动循环重试。
- preview_requested = Signal(str, int) 由放大按钮或双击发出 uid、revision，由核心方控制大图加载。组件不发网络请求，不接管下载，也不把缩略图当作原图保存。

## O10 图集预览

使用自适应网格，横竖图、方图完整显示且不拉伸。图片、实况、视频、背景音乐各有清晰标记。卡片保留原始序号，视频显示可用时长。标题纯文本省略，工具提示可查看全文。区分未载入、加载中、加载失败、禁选和已勾选。暗色与浅色均可读。鼠标点选与放大入口分开，避免预览误选。

## O11 选择与统计

按类型筛选、标题搜索、筛选内全选和反选、全局清空，隐藏已选条目不丢失。显示图片、视频、实况和音频的已选数量、已知大小小计及未知项数量。未知大小不写成 0 字节。相同标题、同一序号的图片与实况以不同 uid 独立勾选。方向键移动，Space 勾选，Enter 预览。放在 QDialog 内按回车不得误提交。预览失败仍可勾选，已入队项明确禁选。

## O12 离屏验收

用本地生成的 QImage 测试横屏、竖屏、超长标题、无图、乱序、快速滚动后迟到图、重复 UID、换批清空、全禁选和单项失败。分别构造抖音图片/实况/音频、快手图片/音频、X 和 Instagram 图片/视频、小红书图片/实况。测试 1、20、100、500 和 2000 项。避免为每条创建 QWidget 或预解码所有图片。记录可见请求数、控件数、内存与滚动耗时。

在 940×620 和 1200×880 各测浅深色，补一组 150% 缩放。截图、索引和性能数据写入 .tmp/orca-gallery/。以 PowerShell 运行下列命令。

~~~powershell
$env:QT_QPA_PLATFORM='offscreen'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_orca_gallery_*.py'
.\.venv\Scripts\python.exe -m scripts.orca_gallery_demo
~~~

交接写明新增文件、接口变动、通过/失败/跳过/未测、演示位置和已知限制。不得用模拟数据宣称真实站点已验收。完成 O12 后停止，不自行修改共享页面。
