# 媒体卡片接口需求（提交给核心/页面负责人）

本批只新增 `link_downloader/ui/media_card*.py`，未改共享页、主题、依赖和既有测试。以下接口需要核心方接一行或补字段才能生效；不需要改 `ui/__init__.py`。

## 1 补齐展示字段（`preview_service.presentation`）

现状（`link_downloader/preview_service.py:104`）只回传 title/platform/author/published/duration_ms/cover_state，质量与大小恒缺。建议：

```python
def presentation(frame, revision):
    return MediaPresentation(
        row_id=str(revision), revision=revision, state="ready",
        title=frame.get("title") or "未命名视频",
        platform=frame.get("platform", ""), author=frame.get("author", ""),
        published=frame.get("published", ""), duration_ms=frame.get("duration_ms"),
        quality=frame.get("quality", ""),          # 已选定的单个画质，不传全部候选
        size_bytes=frame.get("size_bytes"),        # 精确值；未知留 None
        estimated=bool(frame.get("size_estimated")),
        cover_state="loading" if frame.get("cover_key") else "empty",
        status_text=frame.get("status_text", ""),  # 原样展示，卡片不解析中文错误
    )
```

- 质量为空时卡片整块隐藏；大小为 `None` 显示“大小未知”；`estimated=True` 前缀“约”。不要用 0 代替未知。
- 不传原始请求、凭据、签名链接或本地私密路径；卡片只读这些展示字段。

## 2 封面投递（主线程）

`set_cover(row_id, revision, image: QImage) -> bool` 必须在 GUI 线程调用：

```python
image = self.previews.images.get(key)
if image is not None and card is not None:
    card.set_cover(row_id, revision, image)   # 迟到/串行返回 False，直接忽略
```

- 只投递已解码的缩略图；沿用 `preview_service.decode_pixels` 的 384px 上限与超时占位。
- 同一 `row_id + revision` 的进度刷新会保留已显示图片；重新解析必须递增 `revision`，旧图自动清除。
- 空 `QImage` 会显示占位并返回 True；封面失败不影响入队/重试。

## 3 动作接线与复核

```python
card.action_requested.connect(self.on_card_action)

def on_card_action(self, row_id: str, revision: int, action: str):
    item = self.rows.get(row_id)
    if item is None or item.revision != revision:
        return                                # 旧行/旧解析，丢弃
    if action == "enqueue": ...
    elif action == "retry": ...
    elif action in {"pause", "resume"}: ...
    elif action == "open": ...
    elif action == "locate": ...
    elif action == "relink": ...
    elif action == "login": ...
```

- 允许值：preview、enqueue、retry、login、pause、resume、open、locate、relink；卡片按状态与模式只显示适用的按钮。
- 卡片只发信号，不打开文件、不删除、不重试、不改队列；控制器合入时按当前任务状态复核。
- `preview` 目前只发意图，大图预览由页面复用现有实现（不传私密路径）。

## 4 登录过期

```python
card.set_login_required(True)   # 在 bind 之后调用；换行/换 revision 自动重置
```

失败且过期时主操作变为“重新登录”，状态行显示“登录已过期，请重新登录”；控制器在登录成功后重新 bind 即可恢复。

## 5 队列页与历史页替换

```python
from link_downloader.ui.media_card_list import VirtualMediaList

self.task_list = VirtualMediaList("queue")      # 或 "history"
self.task_list.action_requested.connect(self.on_card_action)
self.task_list.set_items(items)                 # 只创建可视行 + 2 行缓冲
self.task_list.set_cover(row_id, revision, image)
self.task_list.replace_item(index, item)        # 进度刷新，不清图
self.task_list.clear()
```

- 键盘沿用列表自身：↑↓/PageUp/PageDown/Home/End 选择，Enter 触发当前行主操作；Tab 可进入行内按钮。
- 旧记录缺字段直接按默认值构造 `MediaPresentation` 即可渲染（大小未知、质量隐藏、进度未知）。
- 现有 QTreeWidget 的筛选、双击、右键等交互保留在页面侧；列表只负责展示与发信号。
- 主题切换时调用 `card.refresh(palette)` 或 `list.refresh(palette)`（与现有组件同一约定），卡片自绘文字与封面占位才会换色。

## 6 无需改动

- 主题：卡片复用 `card`、`badge`、`status`、`primary`、`ghost` 等既有 objectName，未新增全局样式。
- `ui/__init__.py`：按冻结接口直接 `from link_downloader.ui.media_card import MediaCard`。
- 队列/历史数据层：不要求新增查询接口，页面把现有记录映射成 `MediaPresentation` 即可。

## 7 分集选择（O05–O08，新增组件）

本批只新增 `link_downloader/ui/episode_picker.py` 与 `episode_picker_model.py`，未改共享页、MediaCard、主题、依赖和核心。组件只维护勾选和展示，不下载、不解析画质、不访问网络/账号/剪贴板。

```python
from link_downloader.ui.episode_picker import EpisodePicker, EpisodeRow

rows = [
    EpisodeRow(uid=stable_id, number=original_1_based, title=plain_title,
               duration_ms=duration_or_none, size_bytes=size_or_none,
               reason=why_not_selectable_or_empty),
    ...
]
picker = EpisodePicker(parent)
picker.set_rows(rows, checked=controller_checked_uids)  # 每次传完整批次
picker.selection_changed.connect(on_picker_selection)

def on_picker_selection(uids: tuple[str, ...]):
    controller.checked = set(uids)  # 含筛选外仍勾选的项
```

- `uid` 必须是跨刷新稳定的不透明标识，`number` 为从 1 开始的原始序号；重复 uid 会抛 ValueError，未知 uid 与 reason 非空的项不会进入勾选集。
- `set_rows` 传入完整序列且不发信号；翻页/展开合集后再次调用并把旧 `checked_ids()` 传回去，组件按 uid 保留仍存在且可选中的项。
- 标题搜索为纯文本、大小写不敏感；序号范围用 `number`（如 `1-3,5,8`）并与当前筛选求交，越界/倒序/格式错误整批拒绝且显示原因，不改变勾选。
- 统计区显示已选数、已知大小合计、未知大小项数；筛选外仍勾选的项在提示行明确计数，真正执行下载时仍以 `checked_ids()` 为准。
- 主题切换时调用 `picker.refresh(palette)`，与现有卡片约定一致；列表行由 QPainter 绘制，不创建逐行 QWidget。
- 画质选择、缺项回退（C02）、批量队列、成品校验与真实下载仍由核心方负责；控制器按 uid 找到对应分集和画质，禁止用行号或标题回写。
- 离屏示例与证据：`tests/test_orca_picker_*.py`、`scripts/orca_picker_demo.py`，结果在 `.tmp/orca-picker/`；这些脚本自行加载中文字体，页面本身无需改动。

## 8 图文与混合媒体预览（O09–O12，新增组件）

本批只新增 `link_downloader/ui/gallery_picker.py` 与 `gallery_picker_model.py`，未改共享页、MediaCard、分集选择、主题、依赖、核心。组件只维护勾选、筛选、展示与意图信号，不下载、不解析站点、不访问网络/账号/剪贴板/真实媒体目录。

```python
from link_downloader.ui.gallery_picker import GalleryPicker, GalleryRow

rows = [GalleryRow(uid=stable_id, number=original_1_based,
                   kind="image|live|video|audio", title=plain_title,
                   duration_ms=duration_or_none, size_bytes=size_or_none,
                   reason=why_not_selectable_or_empty), ...]
gallery = GalleryPicker(parent)
gallery.set_rows(rows, checked=controller_checked_uids, revision=controller_revision)
gallery.selection_changed.connect(on_gallery_selection)       # uid 元组，按原始顺序
gallery.visible_requested.connect(on_need_thumbnails)         # (revision, uid 元组)
gallery.preview_requested.connect(on_preview)                 # (uid, revision)
```

- `uid` 必须在同一批次内唯一且跨刷新稳定；重复 uid 抛 ValueError 且保留旧列表。切换帖子或重新解析时递增 `revision`，组件据此清空旧图、挂起请求与迟到保护状态；同一 revision 内再次 `set_rows` 按 uid 保留仍存在的图片和勾选。
- `checked_ids()` 是执行下载的唯一依据，含被筛选或“隐藏已选”遮蔽的项。`clear()` 是程序化全清（行、勾选、图片一起清），不发选择信号；界面工具栏“清空已选”只清勾选并最多发一次选择信号。
- `visible_requested` 只在滚动、缩放、筛选或换批时按“可见区域 + 一行缓冲”批量发出，同一 revision 每个 uid 至多一次；核心据此只取缩略图并去重，音频不索取图片。
- 主线程投递：`gallery.set_thumbnail(uid, revision, qimage)` 返回 False 表示旧批次或未知 uid，直接丢弃；传空 `QImage` 表示失败，组件显示失败占位且不自动重试。核心需自行限制缩略图来源、重定向、大小和解码像素，签名地址与凭据不得进入组件。
- `preview_requested` 只是打开大图的意图；组件不做网络请求、不保存原图、不判断预览成败。合入时按 `(uid, revision)` 查当前控制器数据，预览失败不应改变该项可勾选性。
- 已入队或不可下载的项用非空 `reason` 表达，界面显示“禁选：原因”且不接受勾选；同名同序号的图片与实况必须用不同 uid。主题切换调用 `gallery.refresh(palette)`。

**缺字段 / 需核心补充的约定**（组件按现有接口留占位，未改变签名）：
1. `GalleryRow` 没有平台/站点字段，现由控制器把站点前缀写进 `title`；若需独立站点角标，需新增字段后再扩展组件。
2. 没有“已入队”布尔字段，统一用 `reason="已入队"` 表达；核心需要在入队后重新 `set_rows` 并递增 revision，避免旧勾选残留。
3. 没有缩略图加载状态的显式字段：组件按 `visible_requested` 标“加载中”，只能由核心用 `set_thumbnail(uid, rev, QImage())` 通知失败；若核心有独立超时/失败事件，需增加对应接口。
4. 没有“每种类型总数”字段，统计区只给已选分类计数、已知大小与未知项数；需要类型总数时由控制器自行汇总。
5. 没有预览失败回传信号；预览窗口与失败提示由核心/页面实现，组件只发意图。
6. 150% 截图是离屏 1.5 倍渲染模拟，不等于真实高分屏设置；需要在可见桌面另验 DPR>1 与主操作可达性（G01）。
7. 真实五站解析、缩略图网络缓存、来源校验、真实下载与成品检查仍由核心负责；本批数字全部来自本地模拟，不得计为真实站点实测或对标证据。

离屏证据：`tests/test_orca_gallery_{model,widget,scale}.py`、`scripts/orca_gallery_demo.py`，产物在 `.tmp/orca-gallery/`（截图、索引、性能与信号汇总）。

## 9 下载前确认与输出选择（O13–O16，新增组件）

本批只新增 `link_downloader/ui/output_options.py` 与 `output_options_model.py`，未改共享页、主题、核心、上一批组件、依赖与既有测试。组件只维护选择、展示与意图信号，不探测资源、不清理文件名、不读磁盘、不判冲突、不生成最终名、不下载。

```python
from link_downloader.ui.output_options import (
    OutputOptions, Resource, OutputChoice, OutputPreview,
)

resources = [
    Resource(key="video", label="完整视频（1080P · MP4）"),
    Resource(key="audio", label="仅音频（MP3）"),
    Resource(key="cover", label="封面"),
    Resource(key="subtitle", label="字幕", reason="本条视频没有可用字幕"),
    Resource(key="danmaku", label="弹幕"),
    Resource(key="clip", label="视频片段", reason="需在页面设置时间"),
]
options = OutputOptions(parent)
options.set_options(resources, controller_choice, revision)
options.changed.connect(on_output_change)
options.browse_requested.connect(on_browse_dir)
```

- 数据不可变且字段有序：`Resource(key,label,reason="")`、`OutputChoice(primary,extras: tuple,template,conflict)`、`OutputPreview(directory,names: tuple,count,required_bytes,free_bytes,warning="",error="")`。`key` 取 video/audio/cover/subtitle/danmaku/clip；`reason` 非空禁用，`extras` 仅在 video 下有效（cover/subtitle/danmaku 固定顺序去重）；`conflict` 仅 rename/skip；`primary` 无可用值时为空串。
- `set_options` 为程序化设置，不触发 `changed`；每次安装完整批次（资源、选择、revision），切批会清空预览。选择无效时组件按首个可用项规范化（不告知核心，直到用户真正改动才发 `changed`）。
- `changed(revision, OutputChoice)` 在每次有效用户修改后发一次，携带当前 revision 与新选择。`browse_requested(revision)` 仅请求核心打开自己的目录选择器；核心选完目录后递增 revision 并重新 `set_options`（清旧预览）或回写新预览。
- 预览回写：`ok = options.set_preview(revision, choice, preview)`。只有 revision 与当前 `choice()` 同时匹配才接受并返回 True；改名、切主输出或切批后到达的旧预览返回 False 被丢弃。核心负责用当前 `(revision,choice)` 计算 `names`（核心给出的最终示例名）、`count`（文件总数）、`required_bytes`/`free_bytes`（未知传 None，禁止用 0 代替）、`warning`/`error` 原文。
- 空间提示：当 `required_bytes`/`free_bytes` 均为已知整数且可用不足时，组件在核心未给 warning/error 的情况下补一行“可用空间不足，请更换目录”；核心消息优先，原样展示。
- 只读边界：目录与名称展示控件只读；模板原样传递并由核心判合法性；资源探测、文件名清理、路径越界与非法字符、冲突决策、队列、FFmpeg 与成品检查均由核心负责，组件不得访问网络/账号/剪贴板/真实目录。
- 命名模板预设为 `{title}`、`{author} - {title}`、`{collection} - {index} - {title}`；用户可编辑或插入 `{title}/{author}/{collection}/{index}`。片段时间、字幕语种、音轨、画质沿用主页面设置，组件仅标注这些项“需在页面设置”类原因。
- 主题切换调用 `options.refresh(palette)`；组件复用 card/badge/status/hint/ghost 等既有 objectName，未新增全局样式，无需改 `ui/__init__.py`（按冻结接口直接导入）。
- 离屏证据：`tests/test_orca_output_{model,widget,states}.py`、`scripts/orca_output_demo.py`，9 张截图与汇总在 `.tmp/orca-output/`（截图、INDEX、demo-summary）；77 项测试通过。
- 未验：真实资源探测与缺项原因、真实命名清理与冲突、真实空间/成品检查、可见桌面高分屏 DPR>1 与主操作可达性、真实下载与打包均未测；150% 为离屏 1.5 倍渲染，不代表真实高分屏窗口。
