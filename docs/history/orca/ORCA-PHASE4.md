# Link 第四批 · 下载前确认与输出选择

在 . 连续完成 O13 至 O16。先读 docs/Link-Parity-Plan.md 的 B05、D01、D02、G01、G02 和现有主题、下载选项。只做独立 PySide6 组件、测试和演示。核心方负责真实资源探测、文件名清理、路径与空间校验、冲突决策、页面接线、队列、FFmpeg、成品检查及打包。缺少数据时展示未知或不可用，在交接中写明原因，继续其他项。

仅新增 link_downloader/ui/output_options.py、同目录 output_options_*.py、tests/test_orca_output_*.py、scripts/orca_output_demo.py、.tmp/orca-output/。仅追加 docs/ORCA-NEXT.md 与 docs/ORCA-REQUESTS.md。其余代码、依赖和主题只读。全程使用模拟数据，不访问网络、账号、剪贴板或真实下载目录。

## O13 固定接口

从 link_downloader.ui.output_options 导出 OutputOptions(QWidget) 和以下 frozen dataclass。字段按列出顺序，序列用 tuple。
- Resource(key: str, label: str, reason: str = "")。key 为 video、audio、cover、subtitle、danmaku、clip，reason 非空禁用，缺项不可选。
- OutputChoice(primary: str, extras: tuple[str, ...], template: str, conflict: str)。primary 无可用值时为空串。conflict 仅 rename 或 skip。
- OutputPreview(directory: str, names: tuple[str, ...], count: int, required_bytes: int | None, free_bytes: int | None, warning: str = "", error: str = "")。names 为核心给出的最终示例名称，count 为文件总数。
- OutputOptions(parent=None) 提供 set_options(resources, choice, revision)、choice()、set_preview(revision, choice, preview) -> bool、refresh(palette)。信号 changed(int, object) 携带 revision 与新 OutputChoice，browse_requested(int) 请求外部选择目录。设置初始值不发 changed，用户有效修改一次只发一次。切批清旧预览，revision 或 choice 不匹配的迟到结果返回 False。目录变化由调用方递增 revision 重置。

## O14 输出与附加文件

主输出单选。仅完整视频可附带封面、字幕、弹幕，按上述顺序去重。切换主输出清除不兼容选择，禁止提交禁用项。无效初始值回退到首个可用项，全部禁用时显示原因。片段时间、字幕语种、音轨和画质沿用外部页面，组件仅展示资源可用性。提供键盘操作、焦点提示和可读禁用说明。

## O15 成品预览

预设 {title}、{author} - {title}、{collection} - {index} - {title}，支持自定义文本和插入字段。原样传递模板，核心决定是否合法。展示保存目录、选择目录按钮、重名策略（默认自动改名）、文件总数、最多三条文件名、预计大小、可用空间、警告与错误。未知与零分开，长路径可查看全文。等待预览时清掉旧结果。不得自行生成最终文件名、读取磁盘或执行覆盖操作。

## O16 验收与交接

用 unittest 覆盖全可用、全禁用、单资源、附加项清除、跳过重名、空模板、超长中英文、未知大小、空间不足、快速改名后乱序返回、切批、键盘操作和信号次数。运行 .\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_orca_output_*.py" 及 -m scripts.orca_output_demo。离屏输出 900×560 和 1200×800 浅色、深色、150% 示例，含错误态。检查文字裁切、滚动与焦点。交接列实际测试数、截图路径、接口、未测项和改动清单。不要改动主页面或打包。完成后停在交接点。
