# 图文选择交接（O09–O12）
- 入口：`link_downloader/ui/gallery_picker.py` 导出不可变 `GalleryRow(uid,number,kind,title,duration_ms=None,size_bytes=None,reason="")` 与 `GalleryPicker(parent=None)`；纯规则在 `gallery_picker_model.py`。
- 接口：`set_rows(rows, checked=(), *, revision)` / `checked_ids()` / `clear()`（程序化全清，不发信号）/ `refresh(palette)` / `set_thumbnail(uid,revision,image)->bool`；信号 `selection_changed(object)`、`visible_requested(revision,uids)`、`preview_requested(uid,revision)`。
- 行为：自适应网格按 uid 归位，横竖方图完整显示不拉伸；图片/实况/视频/音频角标、原始序号、视频时长、纯文本省略与全文提示、未载入/加载中/失败/禁选/已勾选状态；点方框勾选，放大按钮、双击、方向键+Space/Enter 操作，QDialog 回车不提交。
- 缩略图：可见区域加一行缓冲批量去重索取，音频不索取；切 revision 清旧图与挂起态，旧批次或未知 uid 返回 False，空图显示失败且不重试；快速滚动后迟到图按 uid 归位。
- 统计：类型筛选、标题搜索、隐藏已选、筛选内全选反选、全局清空；图片/视频/实况/音频已选数、已知大小小计、未知项数，0 字节不等于未知。
- 验收：`QT_QPA_PLATFORM=offscreen` 下 `unittest discover -s tests -p 'test_orca_gallery_*.py'` 63 项：通过 63、失败 0、跳过 0、未执行 0。
- 演示：`python -m scripts.orca_gallery_demo` 12 张截图与 `demo-summary.json`，五站模拟五档 1/20/100/500/2000；控件恒 5、可见卡片 20、构建 7–18 ms、滚到底 0–7 ms、可见请求 0–3 批（至多 41 uid）。
- 截图：`.tmp/orca-gallery/shots/gallery-{940x620,1200x880}-{light,dark}.png`、`gallery-{940x620,1200x880}-light-150.png`、`scale-{1,20,100,500,2000}-940x620-light.png`、`late-image-940x620-light.png`，索引 `shots/INDEX.md`。
- 文件：新增 `gallery_picker.py`、`gallery_picker_model.py`、`tests/test_orca_gallery_{model,widget,scale}.py`、`scripts/orca_gallery_demo.py`、`.tmp/orca-gallery/`；未改共享页、主题、核心、前两批组件与依赖。
- 接线与缺字段：`docs/ORCA-REQUESTS.md` 第 8 节；核心需提供稳定 uid、递增 revision、按 uid 回写勾选、主线程投递缩略图、禁选原因与预览大图加载。
- 限制：全部是本地模拟与离屏渲染，不代表真实站点解析或下载；150% 为离屏 1.5 倍渲染，不是真实高分屏窗口；可见桌面观感、DPR>1、打包、真实站点、账号/剪贴板/媒体目录未测。
- 回退：删除以上新增文件与 `.tmp/orca-gallery/`，还原本文件及 `ORCA-REQUESTS.md` 第 8 节即可，既有实现不受影响。

## 下载前确认与输出选择（O13–O16）
- 入口：`link_downloader/ui/output_options.py` 导出 `OutputOptions(QWidget)` 及 frozen `Resource(key,label,reason="")`、`OutputChoice(primary,extras,template,conflict)`、`OutputPreview(directory,names,count,required_bytes,free_bytes,warning="",error="")`；纯规则在 `output_options_model.py`。所有序列为 tuple。
- 接口：`set_options(resources,choice,revision)` / `choice()` / `set_preview(revision,choice,preview)->bool` / `refresh(palette)`；信号 `changed(int,object)` 携带 revision 与新的 `OutputChoice`，`browse_requested(int)` 请求外部选目录。设置初始值不发 changed；用户有效修改一次只发一次；切批清旧预览；revision 或 choice 不匹配的迟到预览返回 False；目录变化由调用方递增 revision 重置。
- 行为：主输出单选（video/audio/cover/subtitle/danmaku/clip），仅完整视频可附带封面、字幕、弹幕（按此顺序去重），切换主输出清除不兼容 extras 并禁用；reason 非空或资源缺失即不可选并显示原因；无效初始值回退首个可用项，全部禁用显示聚合原因。片段时间/字幕语种/音轨/画质沿用外部页面，组件仅展示可用性。预设三种命名模板、可编辑模板与插入字段；原样传递模板，由核心判合法性。展示目录、选目录按钮、重名策略（默认自动改名）、文件总数、最多三条名称、预计大小/可用空间（未知与 0 分开）、警告与错误、长路径全文（tooltip + 展开）；只读目录与名称，不生成最终名、不读盘、不判冲突。
- 验收：`QT_QPA_PLATFORM=offscreen` 下 `unittest discover -s tests -p 'test_orca_output_*.py'` 共 77 项：通过 77、失败 0、错误 0。覆盖全可用/全禁用/单资源、附加项清除与重排、跳过重名、空模板、超长中英文、未知大小、空间不足、快速改名乱序返回、切批与信号次数、键盘/读屏名称/主题刷新。
- 演示：`python -m scripts.orca_output_demo` 生成 9 张截图与 `demo-summary.json`、`shots/INDEX.md`。
- 截图：`.tmp/orca-output/shots/output-{900x560,1200x800}-{light,dark}.png`、两档 `*-light-150.png`（1350×840、1800×1200，为 1.5 倍渲染）、`output-900x560-light-error.png`、`output-1200x800-dark-error.png`、`output-900x560-light-error-150.png`。窗口固定尺寸 + 滚动区，错误态截图已滚动到可见错误与警告；中文用本机 msyh/simhei 加载后可读。
- 文件：新增 `output_options.py`、`output_options_model.py`、`tests/test_orca_output_{model,widget,states}.py`、`scripts/orca_output_demo.py`、`.tmp/orca-output/`；未改主页面、主题、核心、其他组件、依赖与既有测试。
- 接线与缺字段：`docs/ORCA-REQUESTS.md` 第 9 节；核心需提供资源可用性/原因、递增 revision、按 `(revision,choice)` 回写预览、外部目录选择后递增 revision 与判冲突。
- 限制：全部为本地模拟与离屏渲染，不代表真实资源探测、文件名清理、空间/冲突判定或真实下载；150% 为离屏 1.5 倍渲染，不是真实高分屏；可见桌面观感、真实站点、账号/剪贴板/媒体目录、打包未测。
- 回退：删除以上新增文件与 `.tmp/orca-output/`，还原本文件及 `ORCA-REQUESTS.md` 第 9 节即可，既有实现不受影响。
