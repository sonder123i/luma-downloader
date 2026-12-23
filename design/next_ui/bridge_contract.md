# Python ↔ QML 桥接接口契约（bridge_contract）

- 文件：`design/next_ui/bridge_contract.md`
- 版本：P2 草案 v0.1（2026-12-19）
- 归属：独立原型轨 P2。P3 用本文档的 Mock JSON 在 `ui_next_poc/` 做原型；阶段二迁移时以同一接口实现真实适配器。视觉/令牌见 [`DESIGN_SYSTEM.md`](DESIGN_SYSTEM.md)。
- 事实基线：本文件所有现网字段、状态枚举、事件结构均**只读核对** `.\link_downloader\` 真实代码；引用标注 `文件:行号`。未改动任何源码、测试、`.tmp/c39/`、`build/c38/`、`build/a10/`。
- 当前环境（2026-12-19 实测，与 P1 `research/qt_qml_env.md` 复核一致）：PySide6-Essentials `6.12.0`，`QtQml/QtQuick/QtQuickWidgets` 可用，QML `QtQuick.Effects`（`MultiEffect`）可用但**仅 RHI 后端生效**；**无原生 `qsb.exe`（`pyside6-qsb` 包装器运行报 `FileNotFoundError`）、无 `PySide6.QtShaderTools`、无 `Qt6ShaderTools.dll`**；内联 GLSL 字符串 `ShaderEffect` 在所有后端静默不出图。`offscreen` 一律 `GraphicsApi.Software`，且 `QtQuick.Controls` 默认样式不绘制（需 `QT_QUICK_CONTROLS_STYLE=Basic`）。因此契约不依赖 `qsb`，也不使用内联文本着色器；`renderTier` 三档定义见 `DESIGN_SYSTEM.md` 2.5。

---

## 0. 契约原则（硬约束）

1. **单向数据流**：QML → Python 只调用 `AppStageController` 的 Slot（`Q_INVOKABLE`）与模型的可写过滤属性；Python → QML 只通过 `Q_PROPERTY`、五个 `QAbstractListModel` 的 role、少量信号。QML 不直接 import `link_downloader` 内部模块，不读全局状态。
2. **不暴露敏感数据**：提取码、解密密钥、带签名参数的完整 URL、原始异常文本、Cookie/令牌、完整任务 dict 不得进入任何 property/role/signal。`provideSecret` / `panLoadShare(password)` 是只写通道；结果只回 `passwordState`/`statusText`。
3. **稳定不透明 ID**：QML 永不解析 ID 结构；跨 `entryKey`/`rowKey`/`taskKey`/`historyId` 的绑定只在 controller 内部。所有 ID 不得包含 URL、密钥或文件名原文。
4. **所有模型与属性只在 GUI 线程读写**；阻塞操作（文件 `stat`、封面解码、网盘引擎 IO、下载子进程）在后台或既有 QProcess/异步回调中执行后再投递回 GUI 线程。
5. **诚实空值**：未知大小/进度/剩余时间用 `-1` 或 `""`（配合 `*Known` bool），绝不以 `0` 冒充（对应现网 `media_binding.progress_ratio` 与 `output_options_model.display_size` 的原则）。
6. **可 mock**：`MockStageController`（P3）与真实 adapter（阶段二）必须暴露**完全相同的属性名、Slot 签名、信号签名与角色名**（见 5.5 `Z6`）。QML 代码不因数据源不同改一行。
7. **最小依赖**：只依赖 `QtCore/QtQml/QtQuick/QtQuickWidgets`；渲染档 `full` 的增强（MultiEffect 等）由 QML 侧降级，不进入 controller。

---

## 1. 现网数据模型核对表（只读出处）

### 1.1 输入与路由（`link_input.py` / `link_page.py`）

| 概念 | 真实出处 | 真实字段 / 取值 | 新契约映射 |
|---|---|---|---|
| 来源枚举 | `link_input.py:15` | `Source = Literal["video","baidu","quark","pan123","mega","torrent","telegram","pikpak"]` | `source` role（另加仅用于无效行的 `"invalid"` 桶） |
| 输入问题码 | `link_input.py:16-18` | `IssueCode = Literal["no_url","invalid_url","unsupported_scheme","conflicting_password"]` | `issueCode` role |
| 候选 | `link_input.py:21-26` | `LinkCandidate(line:int, source:Source, url:str, password:str/None)`（`password` 为 `repr=False`） | `entryKey`/`line`/`source`/`displayHost`；`url`/`password` 留在 Python |
| 输入问题 | `link_input.py:29-32` | `InputIssue(line:int, code:IssueCode, message:str)` | `line`/`issueCode`/`statusText`（无效行 `mode="invalid"` 或 `cardKind="issue"`） |
| 混合解析入口 | `link_input.py:130-162, 165-196` | `parse_with_bt(text)`（先保留独立 BT 行，再转 `telegram`/`pikpak`）、`parse_links(text)`；返回按原始行序的元组 | `submitMixedText` / `appendMixedText` |
| 协议/标签 | `link_input.py:79-84`、`link_page.py:69-78`、`pan_engine.py:14-21` | `PROVIDER_LABELS`（百度/夸克/123/Mega）、`SOURCE_LABELS`（含 Telegram/PikPak/BT/视频）、`PROVIDERS`（含 `pikpak: "PikPak"`、`torrent: "BT 种子"`） | `sourceLabel`；`branch` 见 1.2 |
| 解析条目 dict | `link_page.py:1167-1188` | 初始键：`candidate, issue, status, title, heights, duration_ms, is_live, history_id, canonical_url, message, row, parts, checked_pages(set), mode, enqueue_url, part_states(dict), collection, checked_indexes(set), entry_states(dict), via_web` | `ParsedEntriesModel` 全部角色 |
| 解析后补充字段 | `link_page.py:1497-1503, 1507-1519, 1525-1532, 1611-1618` | `presentation, cover_key, public_cover, collection_title, index_for_output, audio_available, sizes, title, heights, status, history_id, message` | `title/subtitle/qualities/coverKey/coverState/statusText/historyId` |
| 条目状态取值 | `link_page.py:1136, 1199-1204, 1291-1475, 1489, 2177-2196, 2567, 3330` | `issue, pending, parsing, waiting, ready, queued, failed, cancelled`（`add_result` 初始 `pending`/`issue`） | `status`（同名，加显示层级 `statusLevel`） |
| 条目模式 | `link_page.py:1292-1475, 2114, 2410-2422`；`episode_bridge.py:8` | `single, parts, collection, playlist, space, favorites, douyin_series, web, gallery, kuaishou, x, instagram, xiaohongshu, share`；`COLLECTIONS={"collection","playlist","space","favorites","douyin_series"}` | `mode` + 简化 `cardKind` |
| 分集（parts） | `link_page.py:2273-2297, 3048-3076` | `parts: [{page:int, title:str, url:str, duration_ms?}]`；`checked_pages:set[int]`；`part_states: {page: "done"/"failed"}` | `subItems`（`itemKey` 为不透明哈希；不暴露 `url`） |
| 合集/播放列表/主页/收藏夹 | `link_page.py:2318-2384, 3078-3111` | `collection: [{index:int, title:str, url:str, duration_ms?}]`；`checked_indexes:set[int]`；`entry_states: {index: "done"/"failed"}` | `subItems` |
| 图集/网页媒体 | `link_page.py:1537-1603`；`gallery_bridge.py:20, 29-44`；`ui/gallery_picker_model.py:13-21` | web/图集项：`{index, title, media_kind, selection?, url?}`；`media_kind ∈ {image, live, video, audio}`；`uid = sha256(f"{mode}:{canonical_url}:{token}")`（`gallery_bridge.py:34`）；`PLATFORMS = {gallery:"抖音", kuaishou:"快手", instagram:"Instagram", x:"X", xiaohongshu:"小红书"}` | `subItems[].mediaKind`；`title/platform` |
| 选集行字段 | `ui/episode_picker_model.py:18-35, 39-46, 78-115`；`episode_bridge.py:26-35` | `EpisodeRow(uid, number, title, duration_ms, size_bytes, reason)`；`reason` 非空即不可选（如“已加入队列”）；范围语法 `1-3,5,8` | `subItems[]`：`itemKey/number/label/title/durationMs/sizeBytes/state/selectable/reason` |
| 图集行字段 | `ui/gallery_picker_model.py:23-42` | `GalleryRow(uid, number, kind, title, duration_ms, size_bytes, reason)` | 同上 |
| 入队后状态 | `link_page.py:3330`、`link_page.py:3406-3478` | 条目 `status="queued"`；分 P 每项 `part_states[page]="done"`，未成功 `"failed"`；部分未入队时条目保持 `"ready"` 且 `message` 说明 | `status`/`statusText`/`subItems[].state` |
| 网盘解析 | `link_page.py:2489-2579`、`pan_page.py:439-568` | `detect` → `{shares:[{provider,url,id,pwd,extra}]}`；`openShare` → `{sessionId, title, entries, needPassword, wrongPassword, passwordLabel, downloadNote}`；错误经 `pan_engine.error_text` 映射为中文 | `entry` 网盘卡 / `PanBrowserModel` 会话 |

### 1.2 来源归类（新契约定义，派生自现网枚举）

- `branch`（新派生字段，供主色/接口用）：`"video"`（`source=="video"` 再按主色细分 `accentRole`：`src-video`/`src-bilibili`/`src-youtube`，B站/YouTube 由 `link_page.py:1299-1307` 的 `domestic_share`/`youtube_playlist` 路由与 URL 宿主判定）、`"baidu"`、`"quark"`、`"pan123"`、`"mega"`、`"torrent"`、`"telegram"`、`"pikpak"`。
- `cardKind` 映射：`mode=="issue"`→`issue`；`source=="torrent"`→`torrent`；`source=="telegram"`→`telegram`；`source=="pikpak"`→`pikpak`；网盘非 video → `panShare`；`mode=="parts"` 或多 part → `episodeList`；`mode∈COLLECTIONS`→`collectionList`；`mode∈{gallery,kuaishou,x,instagram,xiaohongshu}`→`galleryGrid`；`mode=="web"`→`webMedia`；其余 `poster`。

### 1.3 网盘引擎与浏览（`pan_engine.py` / `pan_page.py` / `share_index.py` / `share_search.py`）

| 概念 | 真实出处 | 真实字段 / 取值 | 新契约映射 |
|---|---|---|---|
| 引擎提供方 | `pan_engine.py:14-23` | `PROVIDERS`：`baidu, quark, pan123, mega, pikpak, torrent`；`LOGINLESS_PROVIDERS={"mega","torrent"}` | `PanBrowserModel.provider`、queue `provider` |
| 传输协议 | `pan_engine.py:192-240` | stdin/stdout 行 JSON：请求 `{id, method, params}`；回复 `{id, result}` 或 `{id, error}`；事件 `{event: name, data}`；事件 `ready, fatal, storageError`；方法：`accounts, pendingCaptchas, refreshAccount, detect, openShare, listDir, closeShare, addShareTasks, listTasks, pauseMany, resumeMany, pause, resume, getSettings, saveSettings, cancel, shutdown` | 全部封装在真实 adapter 内；QML 不见协议 |
| 账号对象 | `pan_page.py:267-288` | `{provider, loggedIn, nickname}`；123 不显示昵称；`is_loginless` 显示“无需登录（匿名配额）” | `accountState ∈ {loginless, logged_in, logged_out, unknown}`、`accountLabel` |
| 资产目录项 | `share_index.py:21-23, 85-89`；`pan_page.py:624-633` | `{id, name, isDir, size?}`；`size` 仅非目录且 int≥0 才有效 | `PanBrowserModel` 文件/文件夹行 |
| 目录搜索索引 | `share_index.py:26-34, 44-82, 92-118`；`share_search.py:187-267` | 索引文件 `(entry{..., path}, label)`；`estimate` 返 `(total, unknown)`；`receipt` 校验回执；`conflict` 检测 Windows 路径冲突 | 搜索行 `path`、`selectedBytes`、`selectedUnknownCount`、`spaceSufficient` |
| 添加进度事件 | `pan_page.py:818-822` | `addProgress {sessionId, files}`、`listProgress {sessionId, loaded}` | `operation`/`addDone`/`addTotal`/`scanText`（节流） |
| 添加分批与锁定 | `pan_page.py:763-793`；`share_search.py:300-337` | 每批 100 项；`locked` 行文案“（已提交）/（待核对队列）”；勾选保留开关 `keep` | `locked`、`lockState`、`keepAcrossFilters` |
| 打开分享口令 | `pan_page.py:530-560` | `needPassword/wrongPassword/passwordLabel`（“提取码”或“解密密钥”）；同 `link_page.py:2544-2558` | `passwordState`/`passwordLabel` |
| 选择提示 | `pan_page.py:608-622` | 各 provider 差异提示（PikPak 匿名限制、BT 上传提示、夸克临时转存、123 需扫码+临时转存清理、Mega 免登录） | `guideText` 模型属性 |
| 离线校验 | `torrent_verify.py:11-94`；`torrent_input.py:176-260` | 校验中 `pct`；通过 `verified` 分块数（“离线校验通过 · N 个分块一致。”）；失败 `error`；`candidate` 返回 `("magnet", text, hash)` / `("file", path, identity)` | `verifyState/verifyPercent/verifyText`；BT 候选密钥不进模型 |

### 1.4 队列任务与进度（`video_queue.py` / `download_queue.py` / `download_job.py` / `worker.py` / `transfer_metrics.py`）

| 概念 | 真实出处 | 真实字段 / 取值 | 新契约映射 |
|---|---|---|---|
| 队列键 | `download_queue.py:636-647` | `key = ("video", id)` 或 `("pan", id)` | `taskKey = "video:<id>"` / `"pan:<id>"` |
| Provider 合并表 | `download_queue.py:28` | `PROVIDERS = {**SHARE_PROVIDERS, "telegram": "Telegram"}`（含 `video` 之外 7 类） | `provider`、`providerLabel` |
| 状态枚举 | `download_queue.py:29-30` | `skipped 同名已跳过 / queued 等待中 / running 下载中 / paused 已暂停 / completed 已完成 / failed 失败 / cancelled 已取消 / cancelling 正在取消` | `status`（同名）、`statusLabel` |
| 进度比 | `media_binding.py:307-322` | `progress_ratio(task)`：`completed→1.0`；video 的 `paused/failed/cancelled/skipped` 或非数值 → `None`；网盘 `min(0.99, downloaded/size)` | `progress`（`qreal`，`-1` 代替 `None`） |
| 进度文案 | `download_queue.py:46-57` | `completed`+`verified` → `"100% · 校验通过"`；有 ratio → `"68%"`；网盘有 downloaded 无 total → `size_text(downloaded)`；否则 `"—"` | `progressText`（原样复用，QML 不重算） |
| 尺寸文案 | `download_queue.py:33-39`、`transfer_metrics.py:18-22` | `size_text(size)`（B/KiB/MiB/GiB/TiB）；`amount(value)` | `progressText`/`transferText` 内部；QML 仅 `tnum` 排版 |
| 传输文案 | `download_queue.py:60-71`、`transfer_metrics.py:25-45` | `describe({downloaded_bytes,total_bytes,total_bytes_estimate,speed,eta})`；`transfer_text(task)`：`completed` 返回 `""`；video 取 `task["transfer"]`；网盘取 `{downloaded_bytes:downloaded,total_bytes:size,speed}` | `transferText` |
| 实时传输字段 | `transfer_metrics.py:5-15`、`download_job.py:208-226`、`video_queue.py:545-547` | `metrics` 过滤 `downloaded_bytes, total_bytes, total_bytes_estimate, speed, eta`；`transfer` 只在内存事件附加，不写盘 | `downloadedBytes`/`totalBytes`/`totalEstimated`/`speedBytesPerSec`/`etaSeconds` |
| 视频任务创建字段 | `video_queue.py:256-339` | `id, provider:"video", url, name, saveDir, height, status:"queued", percent:0, output{stem,conflict,required_bytes}, height_limit, skip_existing, area, policy, video_codec, output_stem, expected_size, live_seconds, operation, subtitle_track, clip_range, parent_id(附件子任务), embed` | `params`、`quality`、`operation`、队列行 |
| 操作类型 | `video_queue.py:19-24` | `QUEUE_OPERATIONS`：`download, download_audio, download_original_audio, download_cover, download_subtitle, download_danmaku, download_comments, record_live, download_clip, download_web_media, download_douyin_media, download_kuaishou_media, download_x_media, download_instagram_media, download_xiaohongshu_media` | `operation`（原值）；`lane` 派生：`download_web_media→"web"`，其余 video→`"local"`，网盘/BT/Telegram→`"engine"` |
| 完成态字段 | `video_queue.py:561-598` | `status=completed, percent=100, filePath, verified=True, media{height,codec,fps,dynamic}, fileStamp, original_audio{codec,rate,channels}, skipped, partialPath`；失败 `error`；暂停 `phase` 文案来自 `paused_label` | `verified`/`mediaHeight`/`mediaCodec`/`mediaFps`/`dynamicRange`/`quality`/`statusText` |
| 网盘任务字段 | `download_queue.py:636-681`、`pan_engine.py:95-101` | `id, provider, name, status, phase, error, retryAt(UnixMilli 或秒), downloaded, size, speed, filePath, saveDir`；`progress_events` 仅更新 `running` 行 | `downloadedBytes`/`totalBytes`/`retryAtMs`/`speedBytesPerSec` |
| 阶段/恢复文案 | `download_queue.py:75-139`、`video_queue.py:60-68` | `recovery_text(task)` 返回一句话（断点检测/源变更/重新解析/从头下载）；`paused_label(task)` | `recoveryText` |
| 失败诊断 | `failure_help.py:3-34` | 规则类别：`存储空间/请求受限/登录或权限/网络连接/写入受限/资源失效/未分类`；返回 `(hint, "任务类型 … 状态 失败 可能原因 …")` | `errorCategory/errorHint/diagnosticText` |
| 诊断复制 | `download_queue.py:802-813` | 仅复制 `details + hint`（脱敏） | `copyDiagnostic(taskKey)` |
| 下载阶段文案 | `worker.py:186-209, 296-314, 758-761, 964-967`；`video_queue.py:565-580` | 真实 progress 文本：`正在下载视频…/正在下载音频…/正在处理文件…/正在合并音视频…/正在提取音频…/正在校验成品…/正在封装并校验字幕轨…/正在核对成品画质与音轨…/从第 N 个分片继续…` | `stages[]`（仅由这些文本驱动）；`DownloadQueueModel` 见 3.3 |
| 任务能力条件 | `download_queue.py:699-740`、`video_queue.py:641-724` | `can_pause/can_resume/can_cancel/...` 现网由 `update_controls` 推导（`resumable = web or dashReady`、`paused_label`、`video.writable` 等） | `canPause/canResume/canCancel/...` 由 Python 计算好给 QML，禁止 QML 重推 |
| 并发/限速 | `media_ranges.py:7-9`、`video_queue.py:46`、`download_queue.py:291-300, 464-471`、`scheduler.py:14-20` | 直链 `MAX_CONNECTIONS=4`、限速 `0..1048576 KiB/s`（>0 时连接数禁用并单连接）；本地 `max_active` 默认 2；引擎 `maxConcurrent 1..20 / speedLimitKB 0..1048576 / maxAutoRetries 0..20` | `params` 的并发/限速键（见 2.2） |
| 进度采样频率 | `worker.py:197-199` | 同一流两次上报最少间隔 `0.15s` | 模型输出节流到 ≤4 Hz（见 3.3） |

### 1.5 历史（`history.py` / `history_bridge.py` / `history_page.py`）

| 概念 | 真实出处 | 真实字段 / 取值 | 新契约映射 |
|---|---|---|---|
| 来源 | `history.py:18, 22` | `Source = Literal["video","baidu","quark","pan123","mega"]`；`SOURCES` 同 | `HistoryArchiveModel.source` |
| 文件状态 | `history.py:19, 179-191`；`history_page.py:42-46` | `FileStatus = Literal["present","missing","unavailable"]`；`FILE_STATUS` 中文：存在/文件已移动或删除/无法访问 | `files[].status/statusText`、`presentCount/missingCount/unavailableCount` |
| 记录对象 | `history.py:44-58` | `HistoryEntry(history_id, source, reopen_url, title, last_parsed_at, files)`；`HistoryFile(task_id, path, completed_at)`；`HistoryFile` 路径绝对 | `historyId/source/title/lastParsedAtMs/files[]` |
| 去重 | `history.py:61-76, 279-317, 400-466` | `UNIQUE(source, reopen_key)`；`record_parsed` 同键更新 `last_parsed_at/title`；`search` 按活动时间（`max(last_parsed_at, 最新 first_seen_at)`）倒序 | 一帧一 `historyId`；`activityAtMs` 排序 |
| 重开地址去敏 | `history_bridge.py:32-84, 117-141` | `reopen_url_for(source, url)` 丢弃密钥/提取码/签名参数；`MEDIA_SUFFIXES`、`SIGNATURE_PARAMS`；MEGA 仅规范 locator | `reopenDisplay` 只显示脱敏后的宿主/路径；`canReopen` |
| 写入边界 | `history_bridge.py:87-244` | `record_parsed/bind/observe/backfill/relocate/search`；`changed` / `failed(str)` 信号；`error` 文本（`HISTORY_UNAVAILABLE`，`history_bridge.py:28`） | `historyError`、`available`；模型在 `changed` 后刷新 |
| 重新定位 | `history.py:385-398`；`history_page.py:447-495` | 仅 `missing` 且同名现有文件可改；只改历史路径，不移动文件；失败不改动 | `historyRelocate(historyId, fileTaskId)` |
| 复制路径 | `history_page.py:429-445` | 只复制选中的本地路径，不复制链接/提取码 | `historyCopyPath` |

### 1.6 设置、主题与输出选项（`settings.py` / `ui/theme.py` / `output_*.py`）

| 概念 | 真实出处 | 真实字段 / 取值 | 新契约映射 |
|---|---|---|---|
| 设置键 | `settings.py:22-33` | `theme(system/light/dark), clipboard_watch, minimize_to_tray, notify_on_complete, default_download_dir, video_download_dir, video_default_output(video/audio/cover), hotkey_enabled, hotkey(Ctrl+Alt+D), first_run_done` | `themeTier` 映射 `theme`（见 2.2）；`params` 的目录；不新增未定义 key（代理见开放点） |
| 主题档 | `ui/theme.py:139-142, 166-168` | `normalize_mode` → `light/dark/system`；`resolved_mode` 读系统 | `themeTier ∈ {night, day, contrast}`：`dark→night`、`light→day`、`system→按系统解析`；`contrast` 为新增待拍板 |
| 字体回退 | `ui/theme.py:20-29` | `FONT_FAMILIES = ("Microsoft YaHei UI","Microsoft YaHei","Segoe UI Variable","Segoe UI","Noto Sans SC","DengXian","Noto Sans CJK SC","sans-serif")` | QML 字体族；offscreen 必须显式加载字体 |
| 输出主/附类型 | `ui/output_options_model.py:18-20` | `PRIMARY_KEYS=("video","audio","cover","subtitle","danmaku","clip")`；`EXTRA_KEYS=("cover","subtitle","danmaku")` | `paramOptions.outputModes[]` / `withCover/withSubtitle/withDanmaku` |
| 输出资源与原因 | `ui/output_options_model.py:34-50, 91-106` | `Resource(key, label, reason)`；`reason` 非空表示不可用 | `paramOptions.outputModes[].enabled/reason` |
| 模板/重名 | `ui/output_options_model.py:22-31` | `TEMPLATES`：`{title}` / `{author} - {title}` / `{collection} - {index} - {title}`；`TEMPLATE_FIELDS=(title,author,collection,index)`；`CONFLICTS=(rename, skip)` | `namingTemplate` / `conflict` |
| 输出规格校验 | `output_plan.py:65-86` | `EXTENSIONS`（按 operation）；`output` spec 必须恰为 `{stem, conflict, required_bytes}` | `params`/`enqueue` 由 Python 构造 `output`，QML 不直接拼 spec |
| 画质/编码/策略 | `batch_quality.py:2, 13-14`；`video_output.py:4-8`；`source_choice.py:4` | `LIMITS=(2160,1440,1080,720,480,360)`；`CODECS`：`h264→H.264, hevc→H.265, av1→AV1, vp9→VP9`；`POLICIES`：`quality→画质优先, compact→体积优先, compatible→兼容优先` | `heightLimit`、`videoCodec`、`policy`、`qualities[]` |
| 清晰度详情 | `quality_details.py:35-37`；`preview_worker.py:72-86` | `SIZE_UNKNOWN=0 / SIZE_ESTIMATED=1 / SIZE_EXACT=2`；`cover_key`、`sizes`（按 `"auto"` 或高度字符串索引） | `qualities[].estimated`（`size_kind != SIZE_EXACT`） |

### 1.7 引擎事件汇总（供真实 adapter 实现）

| 事件名 / 信号 | 出处 | data 结构（真实） | adapter 处理 |
|---|---|---|---|
| `PanEngine.ready` / `started` | `pan_engine.py:114-116, 228-231` | 无 | `engineState="online"`, `engineOnline=true` |
| `PanEngine.stopped(str)` | `pan_engine.py:114-116, 302-316` | 失败原因字符串（可能为空） | `engineState="stopped"`, `toast(level="error")`（若非主动退出） |
| `engine_event("storageError", str)` | `download_queue.py:527-528`、`pan_page.py:814-816` | 文案 | `historyError`? 不：toast + 队列行错误 |
| `engine_event("tasks", {updated:[task], removed:[id]})` | `download_queue.py:529-533` | 任务快照数组 | upsert/remove `DownloadQueueModel` 行；`completed` 转移触发历史/岛动画 |
| `engine_event("progress", {items:[{id, downloaded?, speed?, status?, ...}]})` | `download_queue.py:534-538` | 只更新 running 行的增量字段 | 合并到现有任务快照后节流更新 |
| `engine_event("captcha", ...)` / `pendingCaptchas` / `submitCaptcha` / `cancelCaptcha` | `pan_page.py:809-843` | `{id, ...}` 挑战对象 | `panChallenges` 属性/信号（见 2.3） |
| `engine_event("addProgress" / "listProgress", {sessionId, files/loaded})` | `pan_page.py:818-822` | 计数 | `operation`/`addDone`/`addTotal`/`scanText` |
| `VideoQueue.changed(task)` | `video_queue.py:27-31, 432-448, 536-547` | 任务 dict（进度态可能带 `transfer`）；`removed(task_id)`、`storage_error(str)`、`idle()` | 合并进 `DownloadQueueModel` |
| `HistoryBridge.changed` / `failed(str)` | `history_bridge.py:87-91` | 无 / 错误文案 | `historyRefresh`（去抖 ≤100ms）、`historyError` |

---

## 2. 顶层控制器 `AppStageController`

`QObject`，在 `QGuiApplication`/`QQmlApplicationEngine` 创建后由 `engine.rootContext().setContextProperty("stage", controller)`（或 `qmlRegisterSingletonInstance`）注入。P3 由 `ui_next_poc` 的 `MockStageController` 实现同一接口；阶段二由 `link_downloader` 侧新增 adapter（不修改既有 `LinkPage/PanPage/DownloadQueue/HistoryPage` 公共行为，只做旁路复用）。

### 2.1 模型属性与状态属性（`Q_PROPERTY`）

| 属性 | 类型 | 读写 | 默认 | 语义 | 现网真实来源 / P3 mock |
|---|---|---|---|---|---|
| `parsedEntriesModel` | `ParsedEntriesModel*` | 只读 CONSTANT | 实例 | 混合解析裂变卡片（3.1） | 真实：controller 内维护（`parse_with_bt`/`parse_links` 结果 + 解析回调）；mock：fixture `entries` |
| `panBrowserModel` | `PanBrowserModel*` | 只读 CONSTANT | 实例 | 网盘浏览/搜索/选择托盘（3.2） | 真实：`PanEngine` 事件 + `pan_page` 规则迁移；mock：fixture `pan` |
| `downloadQueueModel` | `DownloadQueueModel*` | 只读 CONSTANT | 实例 | 跨引擎任务队列（3.3） | 真实：`VideoQueue` + `PanEngine` 事件合并；mock：fixture `tasks` |
| `historyArchiveModel` | `HistoryArchiveModel*` | 只读 CONSTANT | 实例 | 历史胶片（3.4） | 真实：`HistoryBridge.search` + `file_status`；mock：fixture `history` |
| `focusedTaskStagesModel` | `PostProcessStagesModel*` | 只读 CONSTANT | 实例 | 当前聚焦任务的后处理阶段（3.5） | 真实：绑定 `selectedTaskKey`（空时取最近 running）；mock：同 |
| `themeTier` | `QString` | 可写 | `"night"` | 主题档：`night` 深色主舞台 / `day` 浅色 / `contrast` 高对比 | `settings.theme` 映射（1.6）；写入时持久化（`contrast` 待拍板前可只在会话生效） |
| `renderTier` | `QString` | 可写 | 自动（`safe`/`full`/`balanced`） | 渲染档：`full` / `balanced` / `safe` | 自动检测规则见 DESIGN 2.5；环境变量 `LINK_RENDER_TIER` 或显式写入后锁定；P3 可写切换 |
| `ambientPalette` | `QVariantMap` | 只读 | fallback | 当前舞台封面取色结果：`dominant, secondary, accent, onAccent, surfaceTint, scrim, source(cover/source/fallback), contrastPassed(bool), coverKey` | 真实：封面交付后取色与对比度校验（DESIGN 2.1.3）；mock：fixture 顶层给值 |
| `activeRoute` | `QString` | 可写 | `"entry"` | `entry` / `pan` / `queue` / `history` | 现网 `__main__.PAGES` 5 页合并为 4 路由 + 设置浮层（映射见 2.6） |
| `settingsOpen` | `bool` | 可写 | `false` | 设置浮层是否打开 | 现网 `settings_page.SettingsDialog` |
| `inspectorOpen` | `bool` | 可写 | `false` | 磁吸参数舱开合 | 新 UI 态 |
| `islandExpanded` | `bool` | 可写 | `false` | 悬浮队列岛展开态 | 新 UI 态 |
| `selectedEntryKey` | `QString` | 可写 | `""` | 当前舞台主角条目 | 现网 `selected_entry()` 语义；触发 `ambientPalette`/`params` 更新 |
| `selectedTaskKey` | `QString` | 可写 | `""` | 当前聚焦任务（`video:<id>`/`pan:<id>`） | 现网 `DownloadQueue.selected()` |
| `selectedHistoryId` | `QString` | 可写 | `""` | 当前聚焦历史帧 | 现网 `HistoryPage.selection()` 的 entry |
| `selectedHistoryTaskId` | `QString` | 可写 | `""` | 当前聚焦历史文件（可空） | 同上 file |
| `totalSpeedBytesPerSec` | `qreal` | 只读 | `0.0` | 所有运行任务实时速率之和（字节/秒） | 真实：video `transfer.speed` + pan `speed`；2 Hz 节流 |
| `activeTaskCount` | `int` | 只读 | `0` | `status` 为 `running` 或 `cancelling` 的数量 | 模型汇总 |
| `queuedTaskCount` | `int` | 只读 | `0` | `status=="queued"` 数量 | 模型汇总 |
| `failedTaskCount` | `int` | 只读 | `0` | `status=="failed"` 数量 | 模型汇总 |
| `islandSummary` | `QVariantMap` | 只读 | `{activeCount:0, queuedCount:0, failedCount:0, totalSpeed:0.0, focusedTaskKey:"", focusedTitle:"", focusedStageKey:"", focusedStageLabel:"", focusedProgress:-1.0, focusedStatusText:""}` | 收起态岛直接渲染的聚合 | 派生 |
| `engineOnline` | `bool` | 只读 | `false` | 网盘引擎在线（`PanEngine.online && !closing`） | `pan_engine.py:135-136, 229-231` |
| `engineState` | `QString` | 只读 | `"connecting"` | `connecting` / `online` / `stopped` / `missing` | `PanEngine.ready/stopped/failure` |
| `historyError` | `QString` | 只读 | `""` | 历史不可用/写入失败文案（`HistoryBridge.error`） | `history_bridge.py:96-102, 28` |
| `busyOperation` | `QString` | 只读 | `""` | 当前互斥操作：`""` / `"parsing"` / `"opening"` / `"scanning"` / `"adding"` | 对应现网 `LinkPage.parsing`、`PanPage.operation` |
| `params` | `QVariantMap` | 只读 | 见 2.2 | 当前选中条目/队列的参数值（唯一写入口 `updateParams`） | 现网 `link_page` 各控件值 + `DownloadQueue` 连接/限速 + `VideoQueue.max_active` + 引擎设置 |
| `paramOptions` | `QVariantMap` | 只读 | `{}` | 当前条目可用选项与禁用原因：`outputModes:[{key,label,enabled,reason}]`、`qualities:[{value,label,sizeBytes,estimated}]`、`codecs:[{value,label}]`、`policies:[{value,label}]`、`subtitleTracks:[{value,label}]`、`clipUsable:bool`、`isLive:bool`、`engineSettingsEditable:bool` | 派生自 `worker inspect` + `output_options_model` + `bilibili` 能力 |
| `paramsError` | `QString` | 只读 | `""` | 最近一次 `updateParams` 被拒原因（空为通过） | 新 |
| `focusRegion` | `QString` | 可写 | `"dock"` | 键盘焦点区域：`dock` / `results` / `stage` / `island` / `inspector` / `panFiles` / `history` / `queue` | 新（QML 维护可视焦点，controller 记录语义区域） |
| `clipboardOfferVisible` | `bool` | 只读 | `false` | 剪贴板监听提示是否出现 | 现网 `ClipboardWatcher.found` → `link_page.offer_clipboard`（`__main__.py:317-320`） |
| `clipboardOfferCount` | `int` | 只读 | `0` | 剪贴板中识别到的链接数 | 同上 |
| `clipboardOfferPreview` | `QString` | 只读 | `""` | 脱敏摘要（如“1 条链接 · bilibili.com”） | 新（不显示原始文本） |
| `canEnqueueSelected` | `bool` | 只读 | `false` | 当前选中条目是否可入队（`status=="ready"` 且有勾选/可用） | 现网 `add_entry`/`add_parts` 条件 |

> 所有属性必须带 `NOTIFY <name>Changed`。属性只读与否指 QML 赋值；内部 Python adapter 可更新。

### 2.2 `params` 键表（`updateParams(patch)` 的白名单）

只接受下表中的键；未知键、类型错误、越界或不满足耦合条件时整次 patch 拒绝（原子），返回 `false` 并写 `paramsError` + 发 `paramRejected(key, reason)`。

| 键 | 类型 | 取值 / 范围 | 对应现网字段或规则 |
|---|---|---|---|
| `outputMode` | `QString` | `video` / `audio` / `original_audio` / `cover` / `subtitle` / `danmaku` / `clip` | `link_page.py:3198-3317` 的 `output_mode` 分支与 `operation` 映射 |
| `qualityHeight` | `int` | `-1`=自动；或 `qualities[].value` | `entry.heights` / `task.height` |
| `heightLimit` | `int` | `0`=无；`2160/1440/1080/720/480/360` | `batch_quality.LIMITS`、`limit_options` |
| `videoCodec` | `QString` | `""` / `h264` / `hevc` / `av1` / `vp9` | `video_output.CODECS` |
| `policy` | `QString` | `""` / `quality` / `compact` / `compatible` | `source_choice.POLICIES` |
| `skipExisting` | `bool` | | `enqueue(skip_existing=True)` |
| `withCover` / `withSubtitle` / `withDanmaku` | `bool` | 仅 `outputMode=="video"` 有意义 | `attachments.download_cover/download_subtitle/download_danmaku`（`link_page.py:3266-3282`） |
| `subtitleTrack` | `QString` | 来自 `paramOptions.subtitleTracks[].value`（不透明轨道串） | `subtitle_download.normalize_track` |
| `embedSubtitle` | `bool` | 仅 `withSubtitle` | 子任务 `embed=True`、`parent_id`（`video_queue.py:357-364`） |
| `danmakuArea` | `int` | `0`=默认；或 `danmaku_ass.AREAS` 中值 | `area` |
| `clipStart` / `clipEnd` | `QString` | 时间文本，由 Python `clip_download.parse_range` 校验 | `clip_range`（`link_page.py:3209-3221`） |
| `namingTemplate` | `QString` | `""`=默认；或 `TEMPLATES` 的模板串 | `output_plan.render_stem` |
| `conflict` | `QString` | `rename` / `skip` | `output_plan.CONFLICTS` |
| `numberFiles` | `bool` | 批量编号 | `video_output.numbered` |
| `saveDirectory` | `QString` | 绝对存在目录（`chooseDirectory` 校验） | `link_page.directory` / `PanPage.directory` |
| `localConcurrency` | `int` | `1..2` | `video_queue.max_active`（默认 2，`video_queue.py:46`） |
| `engineMaxConcurrent` | `int` | `1..20` | `scheduler.py:14-20` → `saveSettings.maxConcurrent`；离线时 `paramOptions.engineSettingsEditable=false` |
| `engineSpeedLimitKB` | `int` | `0..1048576` | `saveSettings.speedLimitKB` |
| `engineMaxAutoRetries` | `int` | `0..20` | `saveSettings.maxAutoRetries` |
| `webConnections` | `int` | `1..4`（`webSpeedLimitKiB>0` 时必须为 1，冲突则拒绝） | `media_ranges.MAX_CONNECTIONS`；`download_queue.py:464-471` |
| `webSpeedLimitKiB` | `int` | `0..1048576`；`>0` 时 `webConnections` 强制 1 并在 `paramOptions` 提示 | 同上 |
| `proxyMode` | `QString` | 仅 `"system-readonly"`（当前现网无独立代理字段；可写代理为开放点） | 见第 6 节 #1 |

> `params` 返回的是**当前生效值**；`paramOptions` 给出可选项与不可用原因。真实 adapter 中引擎设置通过 `getSettings/saveSettings` 读写，离线时只保留本地值并标注不可写；P3 mock 直接改内存。

### 2.3 Slot 动作表

> 签名均为 Qt Slot / `Q_INVOKABLE`。`taskKey`、`entryKey`、`rowKey` 规则见 3 节。所有动作在参数无效/对象不存在时应静默拒绝或发 `toast`，不得抛异常到 QML。
>
> **调用约定**：本表的 `= QString()` / `= false` 仅为可读性；QML 调用时**一律显式传全参数**（PySide6 的 Slot 元方法可能按完整参数个数校验；需要省略时由真实 adapter 与 Mock 同时注册重载，保持两边一致）。所有 Slot 名称、参数顺序与类型在 Mock 与真实 adapter 必须逐字相同（`Z6`）。

#### A. 输入、解析与入队

| Slot | 真实底层映射 | P3 mock 行为 |
|---|---|---|
| `void submitMixedText(QString text)` | `parse_with_bt(text)`（`link_input.py:130`）；清空旧结果（或追加见下）；非空则自动开始解析（保留现网“逐条解析、失败不阻塞其余”语义） | 文本匹配 fixture 关键词/或把 `text` 行数映射到 fixture 场景 |
| `void appendMixedText(QString text)` | 同上但追加到现有条目末尾 | 追加 |
| `void clearEntries()` | 清空结果；取消进行中的解析 `export` | 复位到空态 |
| `void triggerParseAll()` / `void triggerParse(QString entryKey)` / `void retryEntry(QString entryKey)` | `LinkPage.identify()` / `start_video` / `start_pan` 逐条路由（`link_page.py:1002-1044, 1287-1476`）；`retry_selected` | 将条目状态从 `pending/failed` 推到 `ready`（延迟由 fixture `timeline` 或定时器模拟） |
| `void cancelParsing()` | 现网取消解析（`cancelled` 状态，`link_page.py:2188-2191`） | 状态置 `cancelled` |
| `void activateEntry(QString entryKey)` | 设 `selectedEntryKey`；更新 `params`/`paramOptions`/`ambientPalette`；对应 `show_detail` | 从 fixture 取条目；更新 `ambientPalette` |
| `void setSubItemChecked(QString entryKey, QString itemKey, bool checked)` | 分 P：`checked_pages`；合集/图集：`checked_indexes`（`link_page.py:2396-2422`）；`done` 项不可勾 | 改 subItems 对应项 `checked`，重算 `selectedCount/selectionSummary/canEnqueueSelected` |
| `void setAllSubItemsChecked(QString entryKey, bool checked)` | `check_all(tree, checked)`（`link_page.py:2386-2393`）：只作用于可选且非 `done` 项 | 同上批量 |
| `void provideSecret(QString entryKey, QString secret)` | 只写：提交提取码/解密密钥重新校验（`pan_detect`/`detect` 的 `pwd`，`link_page.py:2524-2527`）；不回显 | 更新 `passwordState`（`provided`→`ready` 或 `rejected`） |
| `bool enqueueEntry(QString entryKey)` | `add_entry(entry)`（`link_page.py:3170-3334`）；成功返回 true 并绑定历史、发 `entryEnqueued` | 若 `canEnqueue`：状态→`queued`，向 `tasks` 追加一条 queued 任务，`historyId` 绑定，发 `entryEnqueued(entryKey, taskKey)` |
| `int enqueueSelected()` | 对当前勾选/选中的可入队项执行 `enqueueEntry`；返回入队条数 | 同上，返回新增任务数 |
| `void addAllReady()` | `add_all_ready()`（`link_page.py:3336-3404`）：只加单条已就绪视频，合集/直播/多P/网盘提示跳过原因 | mock：toast 汇总 |
| `void openInPan(QString entryKey)` | 网盘/磁力/Telegram 分享 → `PanPage.load_candidate(source,url,password,from_history)`（`pan_page.py:587-606`，`__main__.py:683-689`）；Telegram 打开 Telegram 对话框 | 切 `panBrowserModel` 到 fixture 对应分享，或 toast（无 pan fixture 时） |
| `void openInDetail(QString entryKey)` | 舞台 `selectedEntryKey`；若为图集/合集可展开胶片（QML 内由 `selectedEntryKey` 驱动） | 同上 |

#### B. 参数舱、目录与主题/渲染

| Slot | 真实底层映射 | P3 mock 行为 |
|---|---|---|
| `void setInspectorOpen(bool open)` / `void toggleInspector()` | 更新 `inspectorOpen`；打开时若岛展开可按铁律收岛（见 DESIGN 2.3） | 更新属性 |
| `bool updateParams(QVariantMap patch)` | 校验并应用 2.2 白名单；写 `link_page` 对应值 / `VideoQueue.max_active` / `web_worker.web_connections/web_limit_kib` / 引擎 `saveSettings`；成功后更新 `params` | 校验白名单后合并到 `params`；`paramRejected`/`paramsError` 同真实 |
| `void resetParams()` | 回到当前条目默认值（`outputMode="video"`、自动清晰度、默认模板等） | 同 |
| `void chooseDirectory(QString target)` | `target ∈ {video, pan, default}`；原生目录选择（`QFileDialog.getExistingDirectory`），成功后写 `params.saveDirectory` 或 settings 目录；对应 `link_page.choose_directory` / `pan_page.choose_directory` | mock 直接设合成目录路径，不弹原生框 |
| `void setThemeTier(QString tier)` | `night` / `day` / `contrast`；写 `settings.theme`（`dark` / `light`；`contrast` 待拍板）并刷新令牌 | 切换 fixture 主题/属性 |
| `void setRenderTier(QString tier)` | `full` / `balanced` / `safe`；显式设置锁定，不再被自动检测覆盖；QML 监听属性切换效果层 | 同（QML 读属性切换） |
| `void navigate(QString route)` | `entry` / `pan` / `queue` / `history`；对应现网 `tabs.setCurrentIndex` 与 `sidebar.navigate`（`__main__.py:155-163`） | 切换 `activeRoute` |
| `void openSettings()` / `void closeSettings()` | 设置浮层；真实 adapter 可复用 `SettingsDialog` 或 QML 版设置 | 切 `settingsOpen` |
| `void setFocusRegion(QString region)` | 更新 `focusRegion`（供键盘路由） | 同 |

#### C. 队列与悬浮岛

| Slot | 真实底层映射 | P3 mock 行为 |
|---|---|---|
| `void setSelectedTask(QString taskKey)` | 设 `selectedTaskKey`；绑定 `focusedTaskStagesModel`；对应 `DownloadQueue.tasks.currentItemChanged` | 设置属性并重绑阶段模型 |
| `void pauseTask(QString taskKey)` | video：`video_queue.pause(id)`（仅 queued 或可续传运行中）；pan：`engine.request("pause", {"id": id})`（`download_queue.py:759-764, 838-845`） | 按 `canPause` 把状态置 `paused`，停波形/速率 |
| `void resumeTask(QString taskKey)` | video：`video_queue.retry(id)`（`download_queue.py:766-769`）；pan：`engine.request("resume", {"id": id})` | 按 `canResume` → `running`/`queued` |
| `void retryTask(QString taskKey)` | 失败/取消/暂停 → 继续/重试（`resume_button` 语义，`download_queue.py:734-740`）；video 调 `retry`，pan 调 `resume` | 失败 → `queued`/`running`；清 error |
| `void cancelTask(QString taskKey)` | video：`video_queue.cancel(id)`；pan 无取消接口仅暂停/重试（契约：pan 上 `canCancel=false`） | 按 `canCancel` → `cancelled` |
| `void setTaskPriority(QString taskKey, int level)` | video 且状态 ∈ queued/paused/failed：`video_queue.set_priority(id, 0或1)`（`video_queue.py:393-408`） | 改 `priority` |
| `void removeCompletedTask(QString taskKey)` | video 且 completed：`video_queue.remove_completed(id)`（只移除行，保留文件与历史；QML 先确认） | 从 `tasks` 移除该行 |
| `void retryTaskInDirectory(QString taskKey)` | video 且 failed：选目录 → `video_queue.retry_in_directory(id, folder)`（旧目录文件/断点保留；`video_queue.py:691-724`） | mock：改 `saveDir` 并重排队 |
| `void openSaveLocation(QString taskKey)` | `DownloadQueue.open_location`（`download_queue.py:828-836`，`QDesktopServices.openUrl`） | toast（或置 `lastOpened`） |
| `void relinkTask(QString taskKey)` | 已失效/需重新解析：通过历史/源地址重新解析（现网恢复路径，`download_queue.py:78-83`；`historyReopen`） | toast“已请求重新解析” |
| `void toggleBatch()` | `DownloadQueue.toggle_batch`（`download_queue.py:419-462`：`pauseMany`/`resumeMany` 或 `video_queue.batch_waiting`） | 批量切换 queued/running ↔ paused |
| `void retryFailedTasks()` | `retry_filtered`（`download_queue.py:581-605`：本地 `retry_failed` + 引擎 `resumeMany`） | 当前筛选内 failed → queued |
| `void openPanRecovery()` | `DownloadQueue.open_recovery`（`PanEngine` + `RecoveryDialog`，`download_queue.py:485-495`） | toast |
| `void openTelegram()` | `DownloadQueue.open_telegram`（`download_queue.py:391-412`） | toast |
| `void copyDiagnostic(QString taskKey)` | 复制脱敏诊断（`download_queue.py:802-813`） | toast“已复制” |
| `void setIslandExpanded(bool expanded)` / `void toggleIsland()` | 新 UI 态 | 更新属性 |
| `bool handleKey(QString key, QString modifiers)` | 见 2.4 | 同真实规则（P3 用同一实现逻辑） |

#### D. 网盘

| Slot | 真实底层映射 | P3 mock 行为 |
|---|---|---|
| `bool panLoadShare(QString provider, QString url, QString password = QString(), bool fromHistory = false)` | `PanPage.load_candidate(source, url, password, from_history)`（`pan_page.py:587-606`，`__main__.py:691-702`）；`provider=="auto"` 时先用 `link_input` 识别唯一分享 | 查 fixture `pan`；成功加载行与面包屑 |
| `void panActivateRow(QString rowKey)` | 文件/文件夹：`open_folder` → `engine.request("listDir", {sessionId, dirId})`（`pan_page.py:639-662`）；面包屑：回到对应层（`go_back` 多次/切片）；文件：切换勾选 | 本地切换目录/面包屑/勾选 |
| `void panGoBack()` | `go_back()`（`pan_page.py:664-668`） | 栈回退 |
| `void panJumpBreadcrumb(int index)` | 新接口：把 `folders` 截到 `index`（`pan_page.py:545, 660` 的栈） | 同 |
| `void panSetChecked(QString rowKey, bool checked)` | 勾选行（`share_search.changed`，`share_search.py:290-298`）；`locked` 行不可改 | 改 `checked`，重算汇总 |
| `void panSelectAllVisible(bool checked)` | `search.select(True/False)` / 普通浏览时全选可选行（`share_search.py:300-304`） | 同 |
| `void panClearChecked()` | `panSelectAllVisible(false)` | 同 |
| `void panSetKeepAcrossFilters(bool keep)` | `keep` 复选框（`share_search.py:46-48`；关闭时 `checked &= visible`） | 同 |
| `void panSearch(QString query)` | `ShareSearch.start()` / `filter()`（`share_search.py:146-185, 272-288`）；跨目录遍历，每轮读取 ≤200 行 | mock 对 fixture 行做子串/分词过滤，流式追加（定时分批） |
| `void panStopSearch()` / `void panContinueSearch()` / `void panRetryUnreadDirs()` | `ShareSearch.start()`（停止/继续/重试分支，`share_search.py:146-172`） | mock 切换 `scanState` |
| `void panCloseSearch()` | `ShareSearch.leave()`（`share_search.py:139-144`） | 回到浏览模式 |
| `void panChooseDestination()` | 原生目录选择 → `directory`（`pan_page.py:670-673`） | mock 设合成目录 |
| `void panDownloadSelected()` | `PanPage.download()`（登录态校验/路径冲突/空间检查 → `addShareTasks`；`pan_page.py:675-793`） | 把选中行变 `locked` + `lockState="submitted"`，向 tasks 加对应任务（若 fixture 有 tasks） |
| `void panStopSubmitting()` | `stop_add=True` 停止后续批次（`pan_page.py:759-762`） | 置 `addStopped=true` |
| `void panRefreshAccounts()` | `engine.request("accounts")`（`pan_page.py:267-288`） | mock 不改 |
| `void panLogin(QString provider)` | `PanPage.open_login`（扫码对话框；登录态刷新 `refreshAccount`） | mock：`accountState` → `logged_in` |
| `void panReconnect()` | `PanPage.start_engine`（`pan_page.py:212-215`） | mock：`engineOnline` → true |
| `void panSubmitCaptcha(QString challengeId, QString code)` / `void panCancelCaptcha(QString challengeId)` | `submitCaptcha` / `cancelCaptcha`（`pan_page.py:824-843`） | mock 无挑战（no-op + toast） |
| `void panChooseTorrentFile()` | 原生选 `.torrent` → `torrent_input.inspect_file`（`pan_page.py:369-380`，`torrent_input.py:176-223`） | mock toast |
| `void panStartOfflineVerify()` / `void panCancelOfflineVerify()` | `VerifyButton.start/cancel`（`torrent_verify.py:11-94`） | mock 按 fixture 推进 `verifyPercent`→`passed` |
| `void panCloseShare()` | `clear_share()`（`pan_page.py:324-341`） | 清空会话行 |

#### E. 历史

| Slot | 真实底层映射 | P3 mock 行为 |
|---|---|---|
| `void historyReopen(QString historyId)` | `HistoryPage.reopen_selected` → `reopen` 信号 → `__main__.reopen_history`（`history_page.py:398-403`，`__main__.py:691-702`）：video 进入口重新解析，网盘进 `PanPage.load_candidate`（MEGA 不带密钥） | 选中条目/条目卡，toast |
| `void historyOpenFile(QString historyId, QString fileTaskId)` | `open_file()`（仅 `present` 可开，`history_page.py:405-416`） | toast；`canOpen=false` 时拒绝 |
| `void historyOpenFolder(QString historyId, QString fileTaskId)` | `open_folder()`（`history_page.py:418-427`） | toast |
| `void historyCopyPath(QString historyId, QString fileTaskId)` | `copy_path()`（只复制本地路径，`history_page.py:429-445`） | toast“已复制路径（mock）” |
| `void historyRelocate(QString historyId, QString fileTaskId)` | 原生选同名现有文件 + 确认 → `HistoryBridge.relocate`（`history_page.py:447-495`）；仅 missing 可改 | mock：把该文件状态改 `present`、更新路径 |
| `void historyRefresh()` | `HistoryPage.refresh()`（`history_page.py:280-320`） | 重读 fixture |
| `void clearCoverCache()` | `VideoWindow.clear_cover_cache`（`__main__.py:523-546`） | toast |

#### F. 剪贴板

| Slot | 说明 |
|---|---|
| `void acceptClipboardOffer()` | 把剪贴板中识别到的链接加入入口命令坞（现网 `offer_clipboard` → 导入） |
| `void dismissClipboardOffer()` | 忽略本次提示；`clipboardOfferVisible=false` |

### 2.4 键盘动作 `handleKey(key, modifiers) -> bool`

`key` 取值：`"Return"`, `"Enter"`, `"Escape"`, `"Space"`, `"Up"`, `"Down"`, `"Left"`, `"Right"`, `"Tab"`, `"Backtab"`；`modifiers` 为 `""` 或 `"Ctrl"` / `"Ctrl+Shift"` 等（`+` 连接，顺序 `Ctrl,Shift,Alt,Meta`）。返回 true 表示已消费。

| 输入 | 行为（按 `focusRegion`/当前层栈） | 现网对应 |
|---|---|---|
| `Ctrl+V`（QML 快捷键在非文本编辑焦点触发） | 入口：展开命令坞并粘贴；其他：若不在文本输入则 `toast` 提示或触发剪贴板提示 | `ClipboardWatcher` / `Ctrl+V` |
| `Up` / `Down` | `results`：在 `ParsedEntriesModel` 可见行间移动 `selectedEntryKey`；`panFiles`：在文件行移动；`history`：在历史帧移动；`queue`/`island`：在任务行移动 `selectedTaskKey` | 现网 `QTreeWidget` 键盘选择 |
| `Space` | `results`/`stage`：切换当前条目或聚焦 `subItem` 的勾选；`panFiles`：切换当前行勾选；`island`（收起）：`islandExpanded=true`；任务行：`pauseTask`/`resumeTask` 切换（仅当 `canPause`/`canResume`） | 勾选/展开 |
| `Return` / `Enter` | 按当前区域执行主操作：`dock`→`triggerParseAll()`；`results`→`enqueueEntry(selectedEntryKey)`；`panFiles`→`panActivateRow`；`history`→`historyReopen`/`historyOpenFile`；`island`→`setIslandExpanded(true)` | 现网回车/主按钮 |
| `Escape` | 按层栈依次关闭：弹出菜单/密钥输入 → `inspectorOpen=false` → `islandExpanded=false` → 退出搜索/清筛选 → 焦点回舞台；**永不退出应用** | 现网 `Esc` 关弹窗（`ui/qt_labels.py` 规则） |
| `Ctrl+Return` | 同 `Return`（在输入编辑时仍触发解析，沿用现网 `Ctrl+Return`；`link_page.py:623`） | `link_page.identify` |
| `Ctrl+1..4` | `navigate("entry" / "pan" / "queue" / "history")` | 现网 `Ctrl+1..5` 映射（见 2.6） |
| `Ctrl+I` / `Ctrl+L` / `Ctrl+F` | 导入文件/二维码；聚焦命令坞；聚焦当前路由搜索 | `link_page.py:624-625`、`history_page.py:193` |
| `Left` / `Right` | 分集带/图集/胶片前后移动；参数舱内步进器微调；`Alt+Left` 面包屑上一级 | 新 |

### 2.5 信号

| 信号 | 参数 | 语义 |
|---|---|---|
| `toast(QString text, QString level)` | `level ∈ {info, success, warning, error}` | 轻提示（复用现网 `set_notice`/`show_notice` 文案，不在此重复敏感数据） |
| `entryEnqueued(QString entryKey, QString taskKey)` | | 入队成功：QML 据此播放共享元素飞入队列岛（源卡 `entryKey` → 岛；`safe` 档淡入） |
| `paramRejected(QString key, QString reason)` | | `updateParams` 拒绝某键时（与 `paramsError` 同步） |
| `secretRejected(QString entryKey, QString reason)` | | `provideSecret` 校验失败（同时模型 `passwordState="rejected"`） |
| `focusTaskRequested(QString taskKey)` | | 从历史/错误提示跳转到队列中的某任务（切 `queue` 路由并选中） |

（属性变更信号按 `Q_PROPERTY` 自动生成，不在此表重复。）

### 2.6 路由与快捷键映射（现网 → 新）

| 现网页（`__main__.py:48-54`） | 现网快捷键（`__main__.py:160-163`） | 新 `activeRoute` | 说明 |
|---|---|---|---|
| `link` 统一入口（`LinkPage`） | `Ctrl+1` | `entry` | 命令坞 + 海报舞台；单视频不再单独占一个路由，由 `entry` 舞台承载 |
| `video` 视频下载（`__main__.py:180-261`） | `Ctrl+2` | `entry`（无独立路由） | 旧单链接表单能力并入命令坞/海报舞台/参数舱 |
| `cloud` 网盘下载（`PanPage`） | `Ctrl+3` | `pan` | 光轴面包屑分栏 |
| `queue` 下载队列（`DownloadQueue`） | `Ctrl+4` | `queue` | 全局队列路由 + 常驻队列岛 |
| `history` 历史记录（`HistoryPage`） | `Ctrl+5` | `history` | 时间胶片 |
| 设置弹窗（`__main__.py:408-416`） | 无（底栏按钮） | `settingsOpen=true`（浮层） | 是否保留 `Ctrl+5`/新增 `Ctrl+,` 待拍板（DESIGN 第 8 节 #4） |

### 2.7 属性与模型更新节流策略（全局）

| 数据 | 频率 / 策略 | 说明 |
|---|---|---|
| 任务状态迁移（queued/running/paused/completed/failed/cancelled/skipped） | 立即 | 每次迁移只对变化行发一次 `dataChanged` |
| 单任务进度 `progress/progressText/downloaded/total/speed/eta/transferText` | 每任务 ≤ 4 Hz，且仅在值变化时发 | 源事件可达约 6.7 Hz（`worker.py:197-199` 0.15s），模型合并 |
| `waveform` 采样 | 1–2 Hz；每任务 64 点滚动窗口 | 只存真实速度样本；任务非 running 时停止追加并清零（`safe` 档仅保留静态快照） |
| `chunkMap` | ≤ 4 Hz；只在真实分块数据到达时发 | 无数据时为空 `[]`（禁止伪造） |
| `stages[]` | 阶段切换立即；`detail` ≤ 2 Hz | 阶段只从真实 progress 文本映射 |
| `totalSpeedBytesPerSec` / `islandSummary` | ≤ 2 Hz；1 秒滑动窗口平滑；变化 <1% 且 <16 KiB/s 不发 | 由所有 running 任务真实速率求和 |
| `ParsedEntriesModel` 解析状态/口令状态/勾选 | 立即 | 解析中的流式消息（如“已找到 N 个文件”）≤ 10 Hz |
| `PanBrowserModel` 扫描追加行 | 每个事件循环轮次 ≤ 200 行（对齐 `share_search.read` 的 200 步上限） | 汇总属性 ≤ 10 Hz；`scanText` ≤ 5 Hz |
| `HistoryArchiveModel` 查询 | 输入去抖 250 ms（对齐 `history_page.search_timer`） | `HistoryBridge.changed` 后刷新去抖 ≤ 100 ms；`file_status` 批量检查可离线/后台（见开放点 #8） |
| `ambientPalette` 主色切换 | 封面就绪后一次计算；2 次快速切封面去抖 120 ms | 结果缓存于 `coverKey` |

---

## 3. 五个 `QAbstractListModel` 契约

通用约定：
- 角色编号从 `Qt.UserRole + 0` 起连续分配；`roleNames()` 必须精确返回下表的 camelCase 名（QML 以名字访问）。角色编号在同一版本内不可重排；新增角色只能追加。
- 所有模型 `rowCount` / `data` / `roleNames` / `flags` 只读（`flags` 返回 `ItemIsEnabled`，不提供 setData）；写操作一律走 controller Slot 或模型可写过滤属性。
- 未列出的变更只在必要时 `dataChanged`（精确到变更角色）；批量重建用 `beginResetModel/endResetModel`，禁止冲刷式 `dataChanged(all)`。
- `*Ms` 均为 Unix 毫秒（`qint64`）；`*Bytes` 为字节（`qint64`），未知用 `-1`（同时给 `*Known`/`totalEstimated` 布尔）。

### 3.1 `ParsedEntriesModel`（混合解析裂变卡片 + 选集/图集/提取码状态）

**角色表**

| # | 角色名 | 类型 | 中文显示语义 / 取值 | 映射的真实字段 |
|---|---|---|---|---|
| 0 | `entryKey` | `QString` | 不透明条目 ID（如 `e:` + 8–12 位哈希/序号），QML 只作键 | 新 |
| 1 | `line` | `int` | 原始行号（1 起）；`0`=非行输入（如程序合成） | `LinkCandidate.line` / `InputIssue.line` |
| 2 | `source` | `QString` | `video/baidu/quark/pan123/mega/torrent/telegram/pikpak/invalid` | `link_input.Source` + `invalid` |
| 3 | `sourceLabel` | `QString` | 视频/百度网盘/夸克网盘/123云盘/Mega/BT/PikPak/Telegram/无效 | `PROVIDER_LABELS`、`SOURCE_LABELS` |
| 4 | `displayHost` | `QString` | 脱敏显示：宿主名或“抖音分享链接”“BT 磁力链接（隐藏参数）”等；**不含 query/fragment/提取码** | `link_page.py:1191-1204` 规则 |
| 5 | `title` | `QString` | 解析后的标题；未解析为 `""` | `entry.title` / `presentation.title` |
| 6 | `subtitle` | `QString` | 副标题行：作者 · 平台 · 发布时间/合集名 | `presentation.author/platform/published`、`collection_title` |
| 7 | `status` | `QString` | `issue / pending / parsing / waiting / ready / queued / failed / cancelled` | `entry.status` |
| 8 | `statusText` | `QString` | 中文状态/原因（“等待解析”“解析成功，共 3 个分 P，可勾选后加入队列。”“提取码不正确”等） | `entry.message`、`error_text`、`input_issue.message` |
| 9 | `statusLevel` | `QString` | `info / busy / success / warning / error`（配色/图标用） | 派生 |
| 10 | `issueCode` | `QString` | `""` 或 `no_url / invalid_url / unsupported_scheme / conflicting_password` | `InputIssue.code` |
| 11 | `mode` | `QString` | `single/parts/collection/playlist/space/favorites/douyin_series/web/gallery/kuaishou/x/instagram/xiaohongshu/share/torrent/telegram/pikpak` | `entry.mode` + 特殊来源 |
| 12 | `cardKind` | `QString` | `poster / episodeList / collectionList / galleryGrid / webMedia / panShare / torrent / telegram / pikpak / issue` | 1.2 的派生映射 |
| 13 | `coverState` | `QString` | `empty / loading / ready / failed` | `MediaPresentation.cover_state` |
| 14 | `coverKey` | `QString` | 封面图片键（`image://stage/cover/<coverKey>`）；非 URL | `entry.cover_key`（`link_page.py:1498`） |
| 15 | `accentRole` | `QString` | 来源主色令牌名：`src-video/src-bilibili/src-youtube/src-baidu/src-quark/src-pan123/src-mega/src-torrent/src-telegram/src-pikpak` | 1.2 派生 |
| 16 | `durationMs` | `int` | 时长毫秒；`-1` 未知 | `entry.duration_ms` |
| 17 | `isLive` | `bool` | 是否直播 | `entry.is_live` |
| 18 | `platform` | `QString` | 平台名（如 `bilibili` / `youtube` / `抖音`） | `presentation.platform`、`gallery_bridge.PLATFORMS` |
| 19 | `author` | `QString` | 作者/UP 主 | `presentation.author` |
| 20 | `published` | `QString` | 发布时间文本 | `presentation.published` |
| 21 | `qualities` | `QVariantList` | 清晰度选项：`[{value:int(-1=自动), label:"1080p"/"自动最佳", sizeBytes:qint64(-1 未知), estimated:bool}]` | `entry.heights`、`entry.sizes`、`quality_details`、`quality_details.SIZE_EXACT` |
| 22 | `partCount` | `int` | 分 P 数；非分 P 为 `0` | `len(entry.parts)` 当 `parts` 模式/多 P |
| 23 | `collectionCount` | `int` | 合集/播放列表/图集/网页媒体条目数；否则 `0` | `len(entry.collection)` |
| 24 | `selectedCount` | `int` | 已勾选子项数（合集/图集为勾选索引数；分 P 为 `checked_pages` 中可计数的项；单条就绪为 `0`） | `checked_pages` / `checked_indexes` |
| 25 | `selectionSummary` | `QString` | 如“已选 2 / 3 集”“已选 4 项 · 图片 3 · 实况 1”；无选集时 `""` | 派生（`EpisodeSelection.stats`/`GalleryStats` 同口径） |
| 26 | `subItems` | `QVariantList` | 嵌套行（见下表），无子项为 `[]` | `parts`/`collection` + states + checked |
| 27 | `passwordState` | `QString` | `none / required / provided / rejected / conflict` | `needPassword/wrongPassword/passwordLabel`、`conflicting_password` |
| 28 | `passwordLabel` | `QString` | `""` / `提取码` / `解密密钥` | `passwordLabel`、`error_text` 判断（MEGA） |
| 29 | `canEnqueue` | `bool` | 当前可入队（就绪且非仅网盘页/直播等限制；纯提示型 `canEnqueue`，最终以 `enqueueEntry` 返回为准） | `status`、`mode`、`is_live` 派生 |
| 30 | `canReopen` | `bool` | 是否可在网盘页打开（网盘/磁力/Telegram） | `source` 派生 |
| 31 | `historyId` | `QString` | 已记录历史的 ID；无则 `""` | `entry.history_id` |
| 32 | `updatedAtMs` | `qint64` | 最近状态变更时间（ms） | 新 |
| 33 | `active` | `bool` | 是否为当前舞台主角（`entryKey == selectedEntryKey`） | 派生 |

**`subItems` 元素结构（`QVariantMap`）**

| 键 | 类型 | 语义 | 真实映射 |
|---|---|---|---|
| `itemKey` | `QString` | 不透明项 ID，如 `sha1("part:3")`（不携带 URL；对齐 `episode_bridge.py:26` / `gallery_bridge.py:34` 的哈希思路） | 新 |
| `number` | `int` | 原始序号（分 P 为 `page`，合集为 `index`，图集/网页为 `index`） | `part.page` / `item.index` |
| `label` | `QString` | 短标签：`P1`、`1`、`图 1`、`实况`、`音频` 等 | 派生（`media_kind` 映射） |
| `title` | `QString` | 标题 | `part.title` / `item.title` |
| `durationMs` | `int` | 时长；`-1` 未知 | `duration_ms` |
| `sizeBytes` | `int64` | 大小；`-1` 未知 | `size_bytes`（图集/选集快照） |
| `state` | `QString` | `todo / done / failed / unavailable` | `part_states`/`entry_states`（`done`/`failed`） |
| `checked` | `bool` | 是否在 `checked_pages`/`checked_indexes`（`done` 项可保持 true 但不可改） | 勾选集合 |
| `selectable` | `bool` | 是否可勾选（`state=="done"` 或 `reason` 非空 → false） | `EpisodeRow.selectable`（`not reason`）规则 + `link_page.py:3065-3068, 3099-3102` |
| `reason` | `QString` | 不可选原因：“已加入队列”“上次未加入”“来源不可用”；可选时 `""` | `EpisodeRow.reason`、`fill_parts/fill_collection` 文案 |
| `mediaKind` | `QString` | `video / audio / image / live / ""`（分 P/合集为 `video`；图集/网页取 `media_kind`） | `clean_gallery`/`clean_web_media`（`link_page.py:1551-1561, 1581-1599`） |

**模型属性**

| 属性 | 类型 | 语义 |
|---|---|---|
| `count` | `int` | 总条目（含无效/失败） |
| `readyCount` / `failedCount` / `issueCount` / `parsingCount` | `int` | 状态计数（对应现网 `summarize` 的 `ready/failed/issues`，`link_page.py:1275-1277`） |
| `queuedCount` | `int` | 已入队条目数 |
| `selectedEntryIndex` | `int` | 当前 `selectedEntryKey` 的行号，无则 `-1` |
| `selectedSubSummary` | `QVariantMap` | 当前条目选集汇总：`{checkedCount, selectableCount, knownBytes, unknownCount, estimateText}` |
| `hasEntries` | `bool` | `count > 0` |

**更新策略**：条目解析状态/口令状态/`subItems` 勾选立即更新；同一条目内的批量勾选（全选/清空）合并为一次 `dataChanged`（仅 `subItems/selectedCount/selectionSummary` 角色）；封面就绪只更新 `coverState/coverKey` 两角色。

### 3.2 `PanBrowserModel`（网盘目录/文件/面包屑/校验状态/登录与转存）

**角色表**

| # | 角色名 | 类型 | 语义 | 真实映射 |
|---|---|---|---|---|
| 0 | `rowKey` | `QString` | 行键：`crumb:<index>` / `entry:<id>`（列表内唯一） | 新 |
| 1 | `rowType` | `QString` | `breadcrumb / folder / file` | 派生 |
| 2 | `entryId` | `QString` | 引擎条目 `id`（字符串化）；面包屑为该层目录 id 或根 `""` | `entry["id"]`（`share_index.py:57-59`） |
| 3 | `parentId` | `QString` | 父目录 id（搜索模式为所属目录 id） | `listDir` 上下文/`Index.parent` |
| 4 | `name` | `QString` | 文件/文件夹/层级名 | `entry["name"]`、`folders[i][0]` |
| 5 | `path` | `QString` | 搜索模式下的分享内相对路径（如 `合集/P1.mp4`）；浏览模式 `""` | `Index.files[].path`（`share_index.py:66-78`） |
| 6 | `isDir` | `bool` | 是否文件夹 | `entry.get("isDir", False)` |
| 7 | `sizeBytes` | `qint64` | 非目录且 `size` 为 int≥0 时为字节数，否则 `-1` | `share_index.size_of`（`share_index.py:21-23`） |
| 8 | `sizeKnown` | `bool` | `sizeBytes >= 0` | 派生 |
| 9 | `checked` | `bool` | 是否勾选（`locked` 后不再为勾选；已提交行解锁为锁定态） | `ShareSearch.checked` |
| 10 | `selectable` | `bool` | 是否可选（文件夹不可选；`locked` 不可选） | 派生 |
| 11 | `locked` | `bool` | 本批次已提交/待核对，禁止再勾 | `ShareSearch.locked`（`share_search.py:310-337`） |
| 12 | `lockState` | `QString` | `none / submitted / pending_confirm` | “（已提交）/（待核对队列）” |
| 13 | `statusText` | `QString` | 锁定态文案（“已提交”“待核对队列”）或 `""` | 同上 |
| 14 | `depth` | `int` | 面包屑深度（0 起）或所在深度；非面包屑为 `-1` | 派生 |
| 15 | `verifyState` | `QString` | `none / verifying / passed / failed`（离线校验仅作用于 BT 文件/种子；普通行 `none`） | `torrent_verify.py:70-92` |
| 16 | `verifyText` | `QString` | 校验详情：百分比 / “N 个分块一致” / 错误文案 / `""` | 同上 |
| 17 | `transferState` | `QString` | `none / temporary / transferred / cleanup_pending / cleaned / failed`（结构化转存清理态；**现网无结构化字段，阶段二由引擎扩展或文本映射，见开放点 #4**） | `downloadNote`/`error_text` 文本或新引擎字段 |
| 18 | `transferText` | `QString` | 面向用户的中文说明（如“夸克下载会临时转存到你的网盘”“123 临时转存后自动清理”） | `pan_page.py:608-622` 文案 |

**模型属性**

| 属性 | 类型 | 语义 |
|---|---|---|
| `provider` | `QString` | 当前分享来源：`baidu/quark/pan123/mega/pikpak/torrent`（`pan_engine.PROVIDERS`） |
| `providerLabel` | `QString` | 中文名 |
| `accountState` | `QString` | `unknown / loginless / logged_in / logged_out`（`is_loginless` 优先） |
| `accountLabel` | `QString` | “已登录”/“未登录”/“无需登录（匿名配额）”/“等待连接”；**123 永不显示昵称** |
| `needsLogin` | `bool` | 下载前是否需要登录（`pan_page.py:678-682`） |
| `guideText` | `QString` | 当前分享的选择提示（`pan_page.py:608-622` 原文） |
| `sessionActive` | `bool` | 已打开分享（`session != ""`） |
| `shareTitle` | `QString` | 分享标题 |
| `viewMode` | `QString` | `browse / search` |
| `breadcrumbs` | `QVariantList` | `[{index:int, id:QString, name:QString}]` |
| `searchQuery` | `QString`（可写） | 搜索词；写入触发过滤（空搜索列出全部） |
| `keepAcrossFilters` | `bool`（可写） | 跨筛选保留勾选（`keep` 复选框） |
| `scanState` | `QString` | `idle / scanning / stopped / done` |
| `scannedDirs` / `unreadDirs` | `int` | 已读子目录数 / 未读失败目录数（`Index.visited/unread`） |
| `scanText` | `QString` | 搜索摘要（“匹配 M / N …”等，对齐 `share_search.py:89-108, 257-267`） |
| `checkedCount` | `int` | 全部已勾选行数 |
| `visibleCheckedCount` | `int` | 当前可见的已勾选行数 |
| `selectedCount` | `int` | 生效选择数（`keepAcrossFilters ? checked : checked∩visible`，不含 `locked`） |
| `selectedBytes` | `qint64` | 生效选择的已知大小合计（未知项不计） |
| `selectedUnknownCount` | `int` | 生效选择中大小未知的项数 |
| `freeBytes` | `qint64` | 目标目录可用空间；`-1` 未知（`share_index.free_bytes`） |
| `spaceSufficient` | `bool` | `freeBytes >= 0` 时 `selectedBytes <= freeBytes`；否则 true（未知不报假警） |
| `operation` | `QString` | `idle / opening / listing / scanning / adding` |
| `addDone` / `addTotal` | `int` | 添加进度（每批 100；`pan_page.py:763-793`） |
| `addStopped` | `bool` | 正在停止后续提交（`stop_add`） |
| `canAdd` | `bool` | `sessionActive 且 selectedCount > 0 且 operation=="idle" 且（!needsLogin 或已登录）` |
| `verifyActive` | `bool` / `verifyPercent` `int`（`-1` 未知） / `verifyText` `QString` / `verifyState` `QString` | 离线校验状态（BT） |
| `rowCount` | `int` | 行数（含面包屑行） |
| `rowsRevision` | `int` | 每次 `modelReset`/追加自增（QML 滚动复位用） |

**更新策略**：目录切换/离开搜索用 `modelReset`（或精确 remove+insert）；扫描中以每轮 ≤200 行 append（`beginInsertRows`），汇总属性按 2.7 节流；`checked/locked/statusText` 单行 `dataChanged`。

### 3.3 `DownloadQueueModel`（跨引擎任务、分片位图/波形、实时速率、阶段灯珠、失败诊断）

**角色表**

| # | 角色名 | 类型 | 语义 / 取值 | 真实映射 |
|---|---|---|---|---|
| 0 | `taskKey` | `QString` | `video:<id>` 或 `pan:<id>` | `("video"/"pan", id)`（`download_queue.py:640`） |
| 1 | `taskId` | `QString` | 引擎原始任务 id | `task["id"]` |
| 2 | `engine` | `QString` | `video / pan` | `provider=="video"` 判定 |
| 3 | `provider` | `QString` | `video/baidu/quark/pan123/mega/pikpak/torrent/telegram` | `download_queue.PROVIDERS` |
| 4 | `providerLabel` | `QString` | 中文名（视频/百度网盘/…/Telegram） | 同上 |
| 5 | `lane` | `QString` | `local / web / engine` | `download_web_media→web`，其他 video→`local`，网盘系→`engine` |
| 6 | `name` | `QString` | 文件名/任务名 | `task["name"]` |
| 7 | `status` | `QString` | `queued/running/paused/completed/failed/cancelled/cancelling/skipped` | `download_queue.STATUSES` 键 |
| 8 | `statusLabel` | `QString` | 中文状态名（`STATUSES` 值） | 同上 |
| 9 | `phase` | `QString` | 原始阶段/错误短句（如“正在合并音视频…”“已暂停，继续时核对视频分片”） | `task.phase` / `paused_label` |
| 10 | `statusText` | `QString` | 最终展示文案（phase / 映射后的错误 / “优先 · …”；与现网 `update_task` 同逻辑） | `download_queue.py:650-668` |
| 11 | `progress` | `qreal` | 0.0–1.0；`-1.0` 未知/不可测 | `media_binding.progress_ratio`（`None→-1`） |
| 12 | `progressText` | `QString` | “68%”“100% · 校验通过”“12.3 MiB”“—” | `download_queue.progress_text` |
| 13 | `downloadedBytes` | `qint64` | 已下载字节；`-1` 未知 | video `transfer.downloaded_bytes`；pan `downloaded` |
| 14 | `totalBytes` | `qint64` | 总字节；`-1` 未知（video 用 `total_bytes`，否则 `total_bytes_estimate`） | `transfer.total_bytes / total_bytes_estimate`；pan `size` |
| 15 | `totalEstimated` | `bool` | 总大小是否为估算 | `total_bytes` 缺失而有 `total_bytes_estimate` |
| 16 | `speedBytesPerSec` | `qreal` | 实时速率（字节/秒）；非 running/未知为 `0` | video `transfer.speed`；pan `speed` |
| 17 | `etaSeconds` | `qint64` | 预计剩余秒；`-1` 未知（`transfer.eta` 或 `(total-done)/speed` 推得） | `transfer_metrics.describe` 同口径 |
| 18 | `transferText` | `QString` | 已下/总量/速率/ETA 组合文案；**完成/失败/取消后为 `""`** | `download_queue.transfer_text` |
| 19 | `quality` | `QString` | “1080p”“≤ 720p”“自动最佳”“仅音频/封面/字幕/弹幕/片段” | `media_binding.task_quality` |
| 20 | `operation` | `QString` | 真实 operation 枚举 | `video_queue.QUEUE_OPERATIONS`；pan 为 `"download"` |
| 21 | `operationLabel` | `QString` | 视频/音频/原音轨/封面/字幕/弹幕/片段/网页媒体/直播/评论/网盘/种子/Telegram | 派生 |
| 22 | `saveDir` | `QString` | 保存目录 | `task.saveDir` |
| 23 | `filePath` | `QString` | 完成文件路径（未完成 `""`） | `task.filePath` |
| 24 | `locationText` | `QString` | 展示用位置（`filePath or saveDir`） | `download_queue.py:669` |
| 25 | `resumable` | `bool` | 是否可断点/可暂停（`download_web_media` 或 `dashReady`） | `download_queue.py:724-726` |
| 26 | `priority` | `int` | `0` 普通 / `1` 优先（video 可设） | `task.priority` |
| 27 | `verified` | `bool` | 已完成且校验通过 | `task.verified` |
| 28 | `skipped` | `bool` | 同名已跳过 | `task.skipped` / `status=="skipped"` |
| 29 | `errorText` | `QString` | 面向用户的失败原因（已映射中文；非失败为 `""`） | `download_queue.py:650-665`、`pan_engine.error_text` |
| 30 | `errorCategory` | `QString` | `""` 或 `存储空间/请求受限/登录或权限/网络连接/写入受限/资源失效/未分类` | `failure_help.failure_help` 第一返回 |
| 31 | `errorHint` | `QString` | 处置建议（“清理空间或更换保存目录后重试。”等） | 同上第二返回 |
| 32 | `diagnosticText` | `QString` | 脱敏诊断（“任务类型 … 状态 失败 可能原因 …”）；仅失败时非空 | `failure_help` details |
| 33 | `recoveryText` | `QString` | 断点/继续/重试的一句话诚实提示 | `download_queue.recovery_text` |
| 34 | `retryAtMs` | `qint64` | 计划自动重试时间（ms）；`0` 无 | `task.retryAt`（UnixMilli 或秒，按 `pan_engine.py:94-101` 归一） |
| 35 | `chunkMap` | `QVariantList`（`qreal` 0.0–1.0） | 真实分块/分段填充度数组（长度 ≤64；**无真实分块数据时为空 `[]`，不得合成**） | 现阶段：`media_ranges.ordered_blocks` 的 `on_window` 未接入 UI → 恒为 `[]`（开放点 #5）；P3 fixture 给定 |
| 36 | `waveform` | `QVariantList`（`qreal` 0.0–1.0） | 最近吞吐采样（64 点，最新在末尾）；非 running 清零/空 | 由 `speedBytesPerSec` 1–2 Hz 采样归一化（`max` 归一或对数，P1/负责人确认；mock 给定） |
| 37 | `stages` | `QVariantList` | 阶段灯珠数组：`[{stageKey, label, state}]`（见下） | `worker.py` 真实阶段文案 + `video_queue.finished` |
| 38 | `mediaHeight` | `int` | 成品高度（`task.media.height`）；未知 `-1` | `task.media`（`video_queue.py:575-580`） |
| 39 | `mediaCodec` | `QString` | 成品编码标签；“” 未知 | 同上 |
| 40 | `mediaFps` | `int` | 成品帧率；`-1` 未知 | 同上 |
| 41 | `dynamicRange` | `QString` | 动态范围文本（如“HDR10”“杜比视界”“SDR”）；`""` 无 | 同上（`media.dynamic`） |
| 42 | `canPause` | `bool` | 当前可暂停 | 由现网 `update_controls` 条件派生（`download_queue.py:727-733`） |
| 43 | `canResume` | `bool` | 当前可继续/重试 | 同上（`734-740`） |
| 44 | `canCancel` | `bool` | 当前可取消（video only；pan 无取消） | 同上（`727-728`） |
| 45 | `canRetry` | `bool` | 失败/取消/暂停可重试或重新下载 | 派生 |
| 46 | `canPrioritize` | `bool` | video 且 queued/paused/failed 可设优先 | 同上（`718-720`） |
| 47 | `canRemoveCompleted` | `bool` | video 且 completed 可移出队列 | 同上（`712-714`） |
| 48 | `canRetryInDirectory` | `bool` | video 且 failed 可换目录重试 | 同上（`715-717`） |
| 49 | `canOpenLocation` | `bool` | 有 `filePath` 或 `saveDir` 可打开 | 同上（`723`） |
| 50 | `focused` | `bool` | 是否为 `selectedTaskKey` | 派生 |
| 51 | `updatedAtMs` | `qint64` | 最近变更时间（ms） | 新 |

**`stages` 结构（与 `PostProcessStagesModel` 同构）**

固定阶段序与 `stageKey`（`order` 0–5）：`download`（下载）→ `merge`（合并音视频）→ `extract`（提取音频）→ `mux`（封装字幕轨）→ `verify`（校验成品）→ `publish`（落盘）。每项 `{stageKey:QString, label:QString, state:"pending"|"active"|"done"|"skipped"|"failed", detail:QString}`。

真实映射规则（只认下表文本，未知文本不改灯）：

| 真实事件文本（出处） | 置亮阶段 |
|---|---|
| `正在下载视频…` / `正在下载音频…`（`worker.py:206`） | `download=active`；此前阶段 done/skipped |
| `正在处理文件…`（`worker.py:193`） | `download=done`；`merge`/`extract` 待定（运行中不预判，等下一事件） |
| `正在合并音视频…`（`worker.py:302`） | `download=done`, `merge=active` |
| `正在提取音频…`（`worker.py:304`） | `download=done`, `extract=active` |
| `正在封装并校验字幕轨…`（`worker.py:758`） | `mux=active`（字幕任务） |
| `正在校验成品…` / `正在核对成品画质与音轨…`（`worker.py:310, 965`） | `verify=active` |
| `task.status=="completed"` 结果事件（`video_queue.py:564-580`） | 全部已完成阶段 `done`，不适用阶段 `skipped`，`publish=done` |
| `task.status=="failed"`（`video_queue.py:592-593`） | 当前 active 阶段 → `failed` |
| 其他文本（如“已暂停…”“正在准备下载…”） | 不改灯，仅更新 `phase/statusText` |

各 `operation` 的静态适用表由 controller 给出（例如 `download_audio`：download→extract→verify→publish；`download_web_media`：download→verify→publish；普通 `download`：download→merge→verify→publish；其余不适用阶段 `skipped`）。P3 fixture 直接给定 `stages` 数组。

**模型属性**

| 属性 | 类型 | 语义 |
|---|---|---|
| `totalCount` / `visibleCount` | `int` | 总任务数 / 当前筛选可见数 |
| `activeCount` / `queuedCount` / `pausedCount` / `failedCount` / `completedCount` | `int` | 各状态计数（全量） |
| `totalSpeedBytesPerSec` | `qreal` | 同 controller 属性（模型内汇总） |
| `retryableFailedCount` | `int` | 当前筛选内 failed 数（用于“重试失败项 (N)”，对齐 `_failed` 集） |
| `query` | `QString`（可写） | 文件名搜索（`casefold` 子串） |
| `sourceFilter` | `QString`（可写） | `all` 或 provider 值 |
| `statusFilter` | `QString`（可写） | `all` 或 status 值 |
| `hasActive` | `bool` | 有 running/cancelling/queued |

**更新策略**：见 2.7；另外 `completed` 行必须清 `speedBytesPerSec=0/etaSeconds=-1/transferText=""`（对齐 `transfer_text` 的 completed 清空），`chunkMap=[]`、`waveform=[]`；同一 `taskId` 的行在 `engine` 变化时不重排（保持首次插入顺序，新任务置顶，对应现网 `insertTopLevelItem(0)`，`download_queue.py:646`）。

### 3.4 `HistoryArchiveModel`（去重记录、本地路径、缺失状态、来源）

**角色表**

| # | 角色名 | 类型 | 语义 | 真实映射 |
|---|---|---|---|---|
| 0 | `historyId` | `QString` | 历史记录 id（uuid hex） | `HistoryEntry.history_id` |
| 1 | `source` | `QString` | `video/baidu/quark/pan123/mega` | `HistoryEntry.source`（`history.SOURCES`） |
| 2 | `sourceLabel` | `QString` | 视频/百度网盘/夸克网盘/123云盘/Mega | `history_page.SOURCE_LABELS` |
| 3 | `title` | `QString` | 记录标题（可能空） | `HistoryEntry.title` |
| 4 | `displayTitle` | `QString` | 展示标题：`title` 或脱敏重开地址或“（无标题）” | `history_page.py:294` 规则 |
| 5 | `reopenDisplay` | `QString` | 脱敏重开地址（无提取码/密钥/签名参数） | `reopen_url_for`（`history_bridge.py:45-84`） |
| 6 | `canReopen` | `bool` | 有可用 `reopen_url` | `HistoryEntry.reopen_url is not None` |
| 7 | `lastParsedAtMs` | `qint64` | 最近解析时间（ms） | `last_parsed_at` |
| 8 | `lastParsedText` | `QString` | 本地时间文本 `YYYY-MM-DD HH:mm` | `history_page.time_text` |
| 9 | `fileCount` | `int` | 完成文件数 | `len(entry.files)` |
| 10 | `presentCount` / `missingCount` / `unavailableCount` | `int` | 三态计数 | `file_status` |
| 11 | `status` | `QString` | `parsed / downloaded / partial_missing / missing / unavailable` | 派生：无文件→`parsed`；全 present→`downloaded`；含 missing→`missing`/`partial_missing`；仅 unavailable→`unavailable` |
| 12 | `statusText` | `QString` | “已解析”“已下载 N 个文件”“N 个文件缺失”“无法访问” | 派生（中文） |
| 13 | `files` | `QVariantList` | 文件数组（见下） | `HistoryFile` + `file_status` |
| 14 | `hasFiles` | `bool` | `fileCount > 0` | 派生 |
| 15 | `hasMissing` | `bool` | 任一文件 missing 或 unavailable | 派生 |
| 16 | `coverKey` | `QString` | 封面图片键（可空） | video 历史缓存/缩略 |
| 17 | `coverState` | `QString` | `empty/loading/ready/failed` | 派生 |
| 18 | `active` | `bool` | 是否当前选中帧（`historyId == selectedHistoryId`） | 派生 |
| 19 | `activityAtMs` | `qint64` | 排序活动时间（`max(lastParsedAt, 最新完成 first_seen)`，ms） | `history.py:460-466` 同口径 |

**`files[]` 元素结构**

`{taskId:QString, name:QString(文件名 basename), path:QString(绝对本地路径), sizeBytes:qint64(-1 未知/不可访问), completedAtMs:qint64, completedText:QString, status:"present"|"missing"|"unavailable", statusText:QString, canOpen:bool, canCopyPath:bool, canRelocate:bool}`；`canOpen/canCopyPath == (status=="present")`，`canRelocate == (status=="missing")`（对齐 `history_page.py:361-368, 429-445`）。

**模型属性**

| 属性 | 类型 | 语义 |
|---|---|---|
| `query` | `QString`（可写） | 搜索词（标题/重开地址/本地路径子串，`casefold`，去抖 250 ms） |
| `sourceFilter` | `QString`（可写） | `all` 或 `video/baidu/quark/pan123/mega` |
| `fileFilter` | `QString`（可写） | `all / present / missing`（对齐 `history_page.filter_by_files`：`missing` 匹配任一非 present 文件） |
| `visibleCount` | `int` | 当前可见条数 |
| `totalCount` | `int` | 当前数据库记录总数（可由 `search("")` 一次统计；P3 由 fixture 给定） |
| `available` | `bool` | 历史库可用（`HistoryBridge.available`） |
| `errorText` | `QString` | 不可用/读取失败文案（`HistoryBridge.error`） |
| `lastRefreshedAtMs` | `qint64` | 最近刷新时间 |
| `hasMissingVisible` | `bool` | 当前筛选结果含缺失/不可用文件 |

### 3.5 `PostProcessStagesModel`（阶段灯珠的独立模型）

一个单例模型，绑定 `selectedTaskKey`（为空时绑定最近进入 running 的任务；无任务时为空表）。`DownloadQueueModel` 行内 `stages` 角色与它同构，QML 可对单行直接渲染，也可在岛展开/参数舱读取独立模型。

| # | 角色名 | 类型 | 语义 |
|---|---|---|---|
| 0 | `stageKey` | `QString` | `download/merge/extract/mux/verify/publish` |
| 1 | `label` | `QString` | 下载/合并音视频/提取音频/封装字幕轨/校验成品/落盘 |
| 2 | `state` | `QString` | `pending/active/done/skipped/failed` |
| 3 | `order` | `int` | 0–5 |
| 4 | `detail` | `QString` | 可选细节（如“校验通过”）；默认 `""` |

属性：`taskKey`（`QString`，绑定中的任务键）、`count`（`int`，固定 ≤6）。更新：状态切换立即，`detail` ≤ 2 Hz；`selectedTaskKey` 变化时 `beginResetModel`。

### 3.6 封面/海报图片通道（不入模型角色）

- 使用 `QQuickImageProvider`（`QQmlEngine::Image` 类型），在 QML 中注册为 `image://stage/cover/<coverKey>`（海报/缩略图）与 `image://stage/poster/<coverKey>`（大图）。`coverKey` 是不透明键（如 `sha1(kind + identity)` 或现有 `cover_key` 的哈希），**不得包含 URL、文件名、提取码**。
- QML `Image` 使用 `asynchronous: true; cache: true`；`coverState` 驱动骨架/占位/失败态；失败后 QML 不无限重试（每 key 至多一次自动重试）。
- 真实适配器的 provider 与现有 `PreviewService.images` / `GallerySession.cache`（GUI 线程持有 `QImage`）之间需做线程安全拷贝/投递（`QQuickImageProvider` 取图可能在渲染线程）——列为开放点 #7。P3 mock 由 `MockImageProvider` 按 `coverKey` 生成确定性渐变占位（不读真实文件/网络）。
- `ambientPalette.coverKey` 与条目 `coverKey` 同键；`image://stage/cover/` 加载失败时 controller 应把 `coverState` 置 `failed` 并保留 `accentRole` 主色。

---

## 4. P3 Mock 数据 JSON Schema 与最小样例

- P3 的 fixture 目录建议：`ui_next_poc/fixtures/*.json`（P3 负责创建；本任务不创建任何文件）。所有 ID、链接、标题、路径均为**合成样例**，禁止出现真实可用链接、真实账号昵称、真实提取码/密钥。
- 加载规则：`schemaVersion` 必须为 `1`；未知顶层键拒绝；枚举值越界拒绝；`entries[].subItems[].itemKey` 等在各自作用域唯一；`coverKey` 仅作 `MockImageProvider` 键；fixture 可省略 `pan`/`tasks`/`history`（缺省为空/`null`）。可选 `timeline` 用于 P3 演示脚本（按 `atMs` 把 `patch` 浅合并到 `target` 指定 `task`/`entry`，并触发相同节流路径）。

### 4.1 顶层 Schema（概念定义）

```text
{
  "schemaVersion": 1,
  "fixtureId": "string (必填, 唯一)",
  "label": "string (必填, 中文说明)",
  "themeTier": "night | day | contrast (必填)",
  "renderTier": "full | balanced | safe (必填)",
  "ambientPalette": {
    "dominant": "#rrggbb", "secondary": "#rrggbb", "accent": "#rrggbb",
    "onAccent": "#rrggbb", "surfaceTint": "#rrggbb", "scrim": "#rrggbb",
    "source": "cover | source | fallback", "contrastPassed": true,
    "coverKey": "string"
  },
  "entries": [ {
    "entryKey": "string", "line": 1, "source": "video|baidu|quark|pan123|mega|torrent|telegram|pikpak|invalid",
    "displayHost": "string", "title": "string", "subtitle": "string",
    "status": "issue|pending|parsing|waiting|ready|queued|failed|cancelled",
    "statusText": "string", "statusLevel": "info|busy|success|warning|error",
    "issueCode": "", "mode": "single|parts|collection|playlist|space|favorites|douyin_series|web|gallery|kuaishou|x|instagram|xiaohongshu|share|torrent|telegram|pikpak",
    "cardKind": "poster|episodeList|collectionList|galleryGrid|webMedia|panShare|torrent|telegram|pikpak|issue",
    "coverState": "empty|loading|ready|failed", "coverKey": "string",
    "accentRole": "src-video|src-bilibili|src-youtube|src-baidu|src-quark|src-pan123|src-mega|src-torrent|src-telegram|src-pikpak",
    "durationMs": -1, "isLive": false, "platform": "", "author": "", "published": "",
    "qualities": [{"value": -1, "label": "自动最佳", "sizeBytes": -1, "estimated": false}],
    "partCount": 0, "collectionCount": 0, "selectedCount": 0, "selectionSummary": "",
    "subItems": [{"itemKey": "string", "number": 1, "label": "P1", "title": "string",
                  "durationMs": -1, "sizeBytes": -1, "state": "todo|done|failed|unavailable",
                  "checked": false, "selectable": true, "reason": "", "mediaKind": "video|audio|image|live|"}],
    "passwordState": "none|required|provided|rejected|conflict", "passwordLabel": "",
    "canEnqueue": true, "canReopen": false, "historyId": "", "updatedAtMs": 0, "active": false
  } ],
  "pan": null | {
    "provider": "baidu|quark|pan123|mega|pikpak|torrent",
    "accountState": "unknown|loginless|logged_in|logged_out", "accountLabel": "string",
    "needsLogin": false, "guideText": "string", "shareTitle": "string",
    "breadcrumbs": [{"index": 0, "id": "", "name": "分享根"}],
    "rows": [{"rowKey": "string", "rowType": "breadcrumb|folder|file", "entryId": "string", "parentId": "",
              "name": "string", "path": "", "isDir": false, "sizeBytes": -1,
              "checked": false, "selectable": true, "locked": false,
              "lockState": "none|submitted|pending_confirm", "statusText": "",
              "depth": -1, "verifyState": "none|verifying|passed|failed", "verifyText": "",
              "transferState": "none|temporary|transferred|cleanup_pending|cleaned|failed", "transferText": ""}],
    "search": {"query": "", "scanState": "idle|scanning|stopped|done", "scannedDirs": 0, "unreadDirs": 0, "scanText": ""},
    "destination": "C:/mock/Downloads", "freeBytes": 0,
    "verify": {"active": false, "percent": -1, "state": "none", "text": ""}
  },
  "tasks": [ {
    "taskKey": "string", "taskId": "string", "engine": "video|pan",
    "provider": "video|baidu|quark|pan123|mega|pikpak|torrent|telegram",
    "name": "string", "status": "queued|running|paused|completed|failed|cancelled|cancelling|skipped",
    "phase": "", "statusText": "", "progress": -1.0, "progressText": "—",
    "downloadedBytes": -1, "totalBytes": -1, "totalEstimated": false,
    "speedBytesPerSec": 0.0, "etaSeconds": -1, "transferText": "",
    "quality": "", "operation": "download", "saveDir": "C:/mock/Downloads", "filePath": "",
    "resumable": false, "priority": 0, "verified": false, "skipped": false,
    "errorText": "", "errorCategory": "", "errorHint": "", "diagnosticText": "", "recoveryText": "",
    "retryAtMs": 0, "chunkMap": [], "waveform": [], "stages": [
      {"stageKey": "download", "label": "下载", "state": "pending", "detail": ""}
    ],
    "mediaHeight": -1, "mediaCodec": "", "mediaFps": -1, "dynamicRange": "",
    "canPause": false, "canResume": false, "canCancel": false, "canRetry": false,
    "canPrioritize": false, "canRemoveCompleted": false, "canRetryInDirectory": false,
    "canOpenLocation": false, "focused": false, "updatedAtMs": 0
  } ],
  "history": [ {
    "historyId": "string", "source": "video|baidu|quark|pan123|mega", "title": "",
    "reopenDisplay": "", "canReopen": true, "lastParsedAtMs": 0, "activityAtMs": 0,
    "files": [{"taskId": "string", "name": "string", "path": "C:/mock/Downloads/file",
               "sizeBytes": -1, "completedAtMs": 0, "status": "present|missing|unavailable"}]
  } ],
  "timeline": [ {"atMs": 0, "target": "task:video:t-yt-1", "patch": {"progress": 0.42}} ]
}
```

> 未在 fixture 中给出的派生字段（`key`、`sourceLabel`、`transferText` 等）由 `MockStageController` 按与真实 adapter 相同的规则推导；派生结果与现网同口径（见 1 节）。**`timeline.patch` 允许的键限定为 tasks 角色的进度/状态子集（`progress/progressText/downloadedBytes/speedBytesPerSec/etaSeconds/transferText/waveform/chunkMap/stages/status/statusText/phase`），不得直接改 ID。**

### 4.2 六类场景最小样例（合成数据；`schemaVersion` 均为 1）

**（1）B 站分 P（`bili-parts.json`）**——覆盖：分集带、`done`/失败复用、提取码不适用、来源色 `src-bilibili`、当前主角。

```json
{
  "schemaVersion": 1, "fixtureId": "bili-parts", "label": "B站分P · 3P", "themeTier": "night", "renderTier": "safe",
  "ambientPalette": {"dominant": "#3b2140", "secondary": "#161a2e", "accent": "#ff8fb3", "onAccent": "#1b0a12",
    "surfaceTint": "#191426", "scrim": "#08070f", "source": "cover", "contrastPassed": true, "coverKey": "cover:bili-parts"},
  "entries": [{
    "entryKey": "e:bili-parts", "line": 1, "source": "video", "displayHost": "bilibili.com",
    "title": "【合成样例】三分钟看懂分P舞台", "subtitle": "演示作者 · 2026-12-19",
    "status": "ready", "statusText": "解析成功，共 3 个分 P，可勾选后加入队列。", "statusLevel": "success",
    "issueCode": "", "mode": "parts", "cardKind": "episodeList", "coverState": "ready", "coverKey": "cover:bili-parts",
    "accentRole": "src-bilibili", "durationMs": 185000, "isLive": false, "platform": "bilibili",
    "author": "演示作者", "published": "2026-12-19",
    "qualities": [{"value": 1080, "label": "1080p", "sizeBytes": 183500800, "estimated": true}],
    "partCount": 3, "collectionCount": 0, "selectedCount": 2, "selectionSummary": "已选 2 / 3 集",
    "subItems": [
      {"itemKey": "it:bili-p1", "number": 1, "label": "P1", "title": "开场：舞台与光轴", "durationMs": 61000, "sizeBytes": -1, "state": "done", "checked": true, "selectable": false, "reason": "已加入队列", "mediaKind": "video"},
      {"itemKey": "it:bili-p2", "number": 2, "label": "P2", "title": "分集带与选集", "durationMs": 62000, "sizeBytes": -1, "state": "todo", "checked": true, "selectable": true, "reason": "", "mediaKind": "video"},
      {"itemKey": "it:bili-p3", "number": 3, "label": "P3", "title": "队列岛与灯珠", "durationMs": 62000, "sizeBytes": -1, "state": "failed", "checked": false, "selectable": true, "reason": "上次未加入", "mediaKind": "video"}
    ],
    "passwordState": "none", "passwordLabel": "", "canEnqueue": true, "canReopen": false,
    "historyId": "h:bili-parts", "updatedAtMs": 1797600000000, "active": true
  }],
  "pan": null, "tasks": [], "history": []
}
```

**（2）YouTube 播放列表（`youtube-playlist.json`）**——覆盖：合集带、播放列表条目、进行中任务与阶段灯珠。

```json
{
  "schemaVersion": 1, "fixtureId": "youtube-playlist", "label": "YouTube 播放列表", "themeTier": "night", "renderTier": "balanced",
  "ambientPalette": {"dominant": "#3a1414", "secondary": "#17131c", "accent": "#ff6b6b", "onAccent": "#1c0606",
    "surfaceTint": "#1b1418", "scrim": "#07060a", "source": "cover", "contrastPassed": true, "coverKey": "cover:yt-playlist"},
  "entries": [{
    "entryKey": "e:yt-playlist", "line": 2, "source": "video", "displayHost": "youtube.com",
    "title": "【合成样例】播放列表：传输可视化四讲", "subtitle": "Demo Channel · 4 个视频",
    "status": "ready", "statusText": "解析成功，共 4 条视频，可勾选后加入队列。", "statusLevel": "success",
    "issueCode": "", "mode": "playlist", "cardKind": "collectionList", "coverState": "ready", "coverKey": "cover:yt-playlist",
    "accentRole": "src-youtube", "durationMs": -1, "isLive": false, "platform": "youtube", "author": "Demo Channel", "published": "2026-12-18",
    "qualities": [], "partCount": 0, "collectionCount": 4, "selectedCount": 2, "selectionSummary": "已选 2 / 4 项",
    "subItems": [
      {"itemKey": "it:yt-1", "number": 1, "label": "1", "title": "第一讲：光轴与分栏", "durationMs": 420000, "sizeBytes": 52428800, "state": "todo", "checked": true, "selectable": true, "reason": "", "mediaKind": "video"},
      {"itemKey": "it:yt-2", "number": 2, "label": "2", "title": "第二讲：波形与阶段", "durationMs": 380000, "sizeBytes": 47185920, "state": "todo", "checked": true, "selectable": true, "reason": "", "mediaKind": "video"},
      {"itemKey": "it:yt-3", "number": 3, "label": "3", "title": "第三讲：历史胶片", "durationMs": 360000, "sizeBytes": 44040192, "state": "done", "checked": false, "selectable": false, "reason": "已加入队列", "mediaKind": "video"},
      {"itemKey": "it:yt-4", "number": 4, "label": "4", "title": "第四讲：参数舱", "durationMs": 300000, "sizeBytes": 36700160, "state": "todo", "checked": false, "selectable": true, "reason": "", "mediaKind": "video"}
    ],
    "passwordState": "none", "passwordLabel": "", "canEnqueue": true, "canReopen": false,
    "historyId": "h:yt-playlist", "updatedAtMs": 1797600001000, "active": true
  }],
  "pan": null,
  "tasks": [{
    "taskKey": "video:t-yt-3", "taskId": "t-yt-3", "engine": "video", "provider": "video",
    "name": "第三讲：历史胶片", "status": "running", "phase": "正在合并音视频…", "statusText": "正在合并音视频…",
    "progress": 0.71, "progressText": "71%", "downloadedBytes": 31247564, "totalBytes": 44040192, "totalEstimated": false,
    "speedBytesPerSec": 3145728.0, "etaSeconds": 5, "transferText": "29.8 MiB / 42.0 MiB · 3.0 MiB/s · 预计剩余 00:00:05",
    "quality": "1080p", "operation": "download", "saveDir": "C:/mock/Downloads", "filePath": "",
    "resumable": false, "priority": 0, "verified": false, "skipped": false,
    "errorText": "", "errorCategory": "", "errorHint": "", "diagnosticText": "", "recoveryText": "",
    "retryAtMs": 0, "chunkMap": [], "waveform": [0.12, 0.28, 0.35, 0.5, 0.48, 0.62, 0.7, 0.66],
    "stages": [
      {"stageKey": "download", "label": "下载", "state": "done", "detail": ""},
      {"stageKey": "merge", "label": "合并音视频", "state": "active", "detail": ""},
      {"stageKey": "extract", "label": "提取音频", "state": "skipped", "detail": ""},
      {"stageKey": "mux", "label": "封装字幕轨", "state": "skipped", "detail": ""},
      {"stageKey": "verify", "label": "校验成品", "state": "pending", "detail": ""},
      {"stageKey": "publish", "label": "落盘", "state": "pending", "detail": ""}
    ],
    "mediaHeight": -1, "mediaCodec": "", "mediaFps": -1, "dynamicRange": "",
    "canPause": false, "canResume": false, "canCancel": true, "canRetry": false, "canPrioritize": false,
    "canRemoveCompleted": false, "canRetryInDirectory": false, "canOpenLocation": true,
    "focused": true, "updatedAtMs": 1797600005000
  }],
  "history": []
}
```

**（3a）夸克网盘（`pan-quark.json`）**——覆盖：三栏浏览、面包屑光轴、文件夹/文件、已选汇总、转存提示。

```json
{
  "schemaVersion": 1, "fixtureId": "pan-quark", "label": "夸克网盘目录浏览", "themeTier": "night", "renderTier": "safe",
  "ambientPalette": {"dominant": "#2b1d4a", "secondary": "#151326", "accent": "#b79cff", "onAccent": "#120a22",
    "surfaceTint": "#191527", "scrim": "#07060d", "source": "source", "contrastPassed": true, "coverKey": ""},
  "entries": [], "tasks": [], "history": [],
  "pan": {
    "provider": "quark", "accountState": "logged_in", "accountLabel": "已登录", "needsLogin": true,
    "guideText": "选择文件或文件夹后下载。夸克下载会临时转存到你的网盘。",
    "shareTitle": "【合成样例】学习资料合集",
    "breadcrumbs": [{"index": 0, "id": "d-root", "name": "分享根"}, {"index": 1, "id": "d-101", "name": "第一学期"}],
    "rows": [
      {"rowKey": "crumb:0", "rowType": "breadcrumb", "entryId": "d-root", "parentId": "", "name": "分享根", "path": "", "isDir": true, "sizeBytes": -1, "checked": false, "selectable": false, "locked": false, "lockState": "none", "statusText": "", "depth": 0, "verifyState": "none", "verifyText": "", "transferState": "none", "transferText": ""},
      {"rowKey": "crumb:1", "rowType": "breadcrumb", "entryId": "d-101", "parentId": "d-root", "name": "第一学期", "path": "", "isDir": true, "sizeBytes": -1, "checked": false, "selectable": false, "locked": false, "lockState": "none", "statusText": "", "depth": 1, "verifyState": "none", "verifyText": "", "transferState": "none", "transferText": ""},
      {"rowKey": "entry:d-201", "rowType": "folder", "entryId": "d-201", "parentId": "d-101", "name": "讲座视频", "path": "", "isDir": true, "sizeBytes": -1, "checked": false, "selectable": false, "locked": false, "lockState": "none", "statusText": "", "depth": -1, "verifyState": "none", "verifyText": "", "transferState": "temporary", "transferText": "夸克下载会临时转存到你的网盘"},
      {"rowKey": "entry:f-301", "rowType": "file", "entryId": "f-301", "parentId": "d-101", "name": "讲义-01.pdf", "path": "", "isDir": false, "sizeBytes": 1048576, "checked": true, "selectable": true, "locked": false, "lockState": "none", "statusText": "", "depth": -1, "verifyState": "none", "verifyText": "", "transferState": "temporary", "transferText": "夸克下载会临时转存到你的网盘"},
      {"rowKey": "entry:f-302", "rowType": "file", "entryId": "f-302", "parentId": "d-101", "name": "示例-未提交.mkv", "path": "", "isDir": false, "sizeBytes": 734003200, "checked": false, "selectable": false, "locked": true, "lockState": "submitted", "statusText": "已提交", "depth": -1, "verifyState": "none", "verifyText": "", "transferState": "none", "transferText": ""}
    ],
    "search": {"query": "", "scanState": "idle", "scannedDirs": 0, "unreadDirs": 0, "scanText": ""},
    "destination": "C:/mock/Downloads", "freeBytes": 10737418240,
    "verify": {"active": false, "percent": -1, "state": "none", "text": ""}
  }
}
```

**（3b）百度网盘 / 123 云盘（`pan-baidu.json` / `pan-pan123.json` 与上同构的最小差异）**

```json
{
  "schemaVersion": 1, "fixtureId": "pan-baidu", "label": "百度网盘目录浏览", "themeTier": "night", "renderTier": "safe",
  "ambientPalette": {"dominant": "#14284a", "secondary": "#121826", "accent": "#7fb2ff", "onAccent": "#04101f",
    "surfaceTint": "#141d30", "scrim": "#06090f", "source": "source", "contrastPassed": true, "coverKey": ""},
  "entries": [], "tasks": [], "history": [],
  "pan": {
    "provider": "baidu", "accountState": "logged_out", "accountLabel": "未登录", "needsLogin": true,
    "guideText": "选择文件或文件夹后下载。", "shareTitle": "【合成样例】公开课视频",
    "breadcrumbs": [{"index": 0, "id": "b-root", "name": "分享根"}],
    "rows": [
      {"rowKey": "entry:b-f1", "rowType": "file", "entryId": "b-f1", "parentId": "b-root", "name": "公开课-第一讲.mp4", "path": "", "isDir": false, "sizeBytes": 268435456, "checked": false, "selectable": true, "locked": false, "lockState": "none", "statusText": "", "depth": -1, "verifyState": "none", "verifyText": "", "transferState": "none", "transferText": ""},
      {"rowKey": "entry:b-d1", "rowType": "folder", "entryId": "b-d1", "parentId": "b-root", "name": "课件", "path": "", "isDir": true, "sizeBytes": -1, "checked": false, "selectable": false, "locked": false, "lockState": "none", "statusText": "", "depth": -1, "verifyState": "none", "verifyText": "", "transferState": "none", "transferText": ""}
    ],
    "search": {"query": "", "scanState": "idle", "scannedDirs": 0, "unreadDirs": 0, "scanText": ""},
    "destination": "C:/mock/Downloads", "freeBytes": 10737418240,
    "verify": {"active": false, "percent": -1, "state": "none", "text": ""}
  }
}
```

```json
{
  "schemaVersion": 1, "fixtureId": "pan-pan123", "label": "123云盘目录浏览与清理态", "themeTier": "night", "renderTier": "safe",
  "ambientPalette": {"dominant": "#12324a", "secondary": "#111a26", "accent": "#6fd0e8", "onAccent": "#04141c",
    "surfaceTint": "#13202e", "scrim": "#060a0f", "source": "source", "contrastPassed": true, "coverKey": ""},
  "entries": [], "tasks": [], "history": [],
  "pan": {
    "provider": "pan123", "accountState": "logged_in", "accountLabel": "已登录", "needsLogin": true,
    "guideText": "选择文件或文件夹后下载。123 云盘下载前需要扫码登录；分享者流量不足时会先临时转存到你的网盘并自动清理。",
    "shareTitle": "【合成样例】素材包",
    "breadcrumbs": [{"index": 0, "id": "p-root", "name": "分享根"}],
    "rows": [
      {"rowKey": "entry:p-f1", "rowType": "file", "entryId": "p-f1", "parentId": "p-root", "name": "素材-01.zip", "path": "", "isDir": false, "sizeBytes": 524288000, "checked": true, "selectable": true, "locked": false, "lockState": "none", "statusText": "", "depth": -1, "verifyState": "none", "verifyText": "", "transferState": "cleanup_pending", "transferText": "分享者流量不足，已临时转存，完成后自动清理"}
    ],
    "search": {"query": "", "scanState": "idle", "scannedDirs": 0, "unreadDirs": 0, "scanText": ""},
    "destination": "C:/mock/Downloads", "freeBytes": 10737418240,
    "verify": {"active": false, "percent": -1, "state": "none", "text": ""}
  }
}
```

**（4）MEGA（`mega.json`）**——覆盖：免登录、解密密钥状态（不暴露密钥）、文件夹下载、校验通过文案。

```json
{
  "schemaVersion": 1, "fixtureId": "mega", "label": "MEGA 匿名分享", "themeTier": "night", "renderTier": "safe",
  "ambientPalette": {"dominant": "#3d1a24", "secondary": "#17141c", "accent": "#ff8a8a", "onAccent": "#1d070a",
    "surfaceTint": "#1c151a", "scrim": "#07060a", "source": "source", "contrastPassed": true, "coverKey": ""},
  "entries": [{
    "entryKey": "e:mega-1", "line": 1, "source": "mega", "displayHost": "mega.nz",
    "title": "【合成样例】MEGA 分享文件夹", "subtitle": "Mega · 匿名可下",
    "status": "ready", "statusText": "解析成功，共 2 项，可在网盘页选择文件。", "statusLevel": "success",
    "issueCode": "", "mode": "single", "cardKind": "panShare", "coverState": "empty", "coverKey": "",
    "accentRole": "src-mega", "durationMs": -1, "isLive": false, "platform": "", "author": "", "published": "",
    "qualities": [], "partCount": 0, "collectionCount": 0, "selectedCount": 0, "selectionSummary": "",
    "subItems": [], "passwordState": "none", "passwordLabel": "解密密钥", "canEnqueue": false, "canReopen": true,
    "historyId": "h:mega-1", "updatedAtMs": 1797600010000, "active": false
  }],
  "pan": {
    "provider": "mega", "accountState": "loginless", "accountLabel": "无需登录（匿名下载）", "needsLogin": false,
    "guideText": "选择文件或文件夹后下载。Mega 分享无需登录，可直接开始下载。", "shareTitle": "【合成样例】MEGA 分享文件夹",
    "breadcrumbs": [{"index": 0, "id": "m-root", "name": "分享根"}],
    "rows": [
      {"rowKey": "entry:m-f1", "rowType": "file", "entryId": "m-f1", "parentId": "m-root", "name": "样片-A.mkv", "path": "", "isDir": false, "sizeBytes": 157286400, "checked": true, "selectable": true, "locked": false, "lockState": "none", "statusText": "", "depth": -1, "verifyState": "none", "verifyText": "", "transferState": "none", "transferText": ""},
      {"rowKey": "entry:m-f2", "rowType": "file", "entryId": "m-f2", "parentId": "m-root", "name": "样片-B.mp4", "path": "", "isDir": false, "sizeBytes": 83886080, "checked": false, "selectable": true, "locked": false, "lockState": "none", "statusText": "", "depth": -1, "verifyState": "none", "verifyText": "", "transferState": "none", "transferText": ""}
    ],
    "search": {"query": "", "scanState": "idle", "scannedDirs": 0, "unreadDirs": 0, "scanText": ""},
    "destination": "C:/mock/Downloads", "freeBytes": 10737418240,
    "verify": {"active": false, "percent": -1, "state": "none", "text": ""}
  },
  "tasks": [], "history": []
}
```

**（5）失败重试（`queue-failed-retry.json`）**——覆盖：失败诊断、恢复文案、可重试/可换目录、暂停态、真实分片位图与波形、MEGA 配额自动重试 `retryAt`。

```json
{
  "schemaVersion": 1, "fixtureId": "queue-failed-retry", "label": "失败诊断与重试", "themeTier": "night", "renderTier": "balanced",
  "ambientPalette": {"dominant": "#1d2a3a", "secondary": "#121822", "accent": "#7fb2ff", "onAccent": "#04101f",
    "surfaceTint": "#141c28", "scrim": "#06090f", "source": "fallback", "contrastPassed": true, "coverKey": ""},
  "entries": [], "pan": null,
  "tasks": [
    {
      "taskKey": "pan:p-q-01", "taskId": "p-q-01", "engine": "pan", "provider": "quark",
      "name": "公开课-合集.zip", "status": "failed", "phase": "登录已失效", "statusText": "网盘登录已过期，请重新扫码登录。",
      "progress": 0.36, "progressText": "36%", "downloadedBytes": 40265318, "totalBytes": 111848106, "totalEstimated": false,
      "speedBytesPerSec": 0.0, "etaSeconds": -1, "transferText": "",
      "quality": "", "operation": "download", "saveDir": "C:/mock/Downloads", "filePath": "",
      "resumable": false, "priority": 0, "verified": false, "skipped": false,
      "errorText": "网盘登录已过期，请重新扫码登录。", "errorCategory": "登录或权限",
      "errorHint": "请检查登录状态和访问权限后重试。", "diagnosticText": "任务类型 网盘或其他来源    状态 失败    可能原因 登录或权限",
      "recoveryText": "", "retryAtMs": 0,
      "chunkMap": [1.0, 1.0, 1.0, 0.9, 0.4, 0.12, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
      "waveform": [0.4, 0.55, 0.62, 0.58, 0.5, 0.3, 0.1, 0.0],
      "stages": [
        {"stageKey": "download", "label": "下载", "state": "failed", "detail": ""},
        {"stageKey": "merge", "label": "合并音视频", "state": "skipped", "detail": ""},
        {"stageKey": "extract", "label": "提取音频", "state": "skipped", "detail": ""},
        {"stageKey": "mux", "label": "封装字幕轨", "state": "skipped", "detail": ""},
        {"stageKey": "verify", "label": "校验成品", "state": "skipped", "detail": ""},
        {"stageKey": "publish", "label": "落盘", "state": "skipped", "detail": ""}
      ],
      "mediaHeight": -1, "mediaCodec": "", "mediaFps": -1, "dynamicRange": "",
      "canPause": false, "canResume": true, "canCancel": false, "canRetry": true, "canPrioritize": false,
      "canRemoveCompleted": false, "canRetryInDirectory": false, "canOpenLocation": true,
      "focused": true, "updatedAtMs": 1797600020000
    },
    {
      "taskKey": "video:t-mega-02", "taskId": "t-mega-02", "engine": "video", "provider": "video",
      "name": "讲座录像（配额重试）", "status": "failed", "phase": "MEGA 匿名下载配额已用完，任务会自动重试；也可稍后手动重试。",
      "statusText": "MEGA 匿名下载配额已用完，任务会自动重试；也可稍后手动重试。",
      "progress": -1.0, "progressText": "—", "downloadedBytes": -1, "totalBytes": -1, "totalEstimated": false,
      "speedBytesPerSec": 0.0, "etaSeconds": -1, "transferText": "",
      "quality": "1080p", "operation": "download", "saveDir": "C:/mock/Downloads", "filePath": "",
      "resumable": true, "priority": 1, "verified": false, "skipped": false,
      "errorText": "MEGA 匿名下载配额已用完，任务会自动重试；也可稍后手动重试。", "errorCategory": "请求受限",
      "errorHint": "请稍后重试，避免连续提交。", "diagnosticText": "任务类型 本地 · 视频    状态 失败    可能原因 请求受限",
      "recoveryText": "检测到分片断点记录：继续时核对清单，变化则从头下载，不拼接不同资源。",
      "retryAtMs": 1797600300000, "chunkMap": [], "waveform": [],
      "stages": [
        {"stageKey": "download", "label": "下载", "state": "failed", "detail": ""},
        {"stageKey": "merge", "label": "合并音视频", "state": "pending", "detail": ""},
        {"stageKey": "extract", "label": "提取音频", "state": "skipped", "detail": ""},
        {"stageKey": "mux", "label": "封装字幕轨", "state": "skipped", "detail": ""},
        {"stageKey": "verify", "label": "校验成品", "state": "pending", "detail": ""},
        {"stageKey": "publish", "label": "落盘", "state": "pending", "detail": ""}
      ],
      "mediaHeight": -1, "mediaCodec": "", "mediaFps": -1, "dynamicRange": "",
      "canPause": false, "canResume": true, "canCancel": true, "canRetry": true, "canPrioritize": true,
      "canRemoveCompleted": false, "canRetryInDirectory": true, "canOpenLocation": true,
      "focused": false, "updatedAtMs": 1797600025000
    },
    {
      "taskKey": "video:t-paused-03", "taskId": "t-paused-03", "engine": "video", "provider": "video",
      "name": "暂停中的样片.mp4", "status": "paused", "phase": "已暂停，继续时校验断点，不支持续传则重新下载",
      "statusText": "已暂停，继续时校验断点，不支持续传则重新下载", "progress": 0.25, "progressText": "25%",
      "downloadedBytes": 26214400, "totalBytes": 104857600, "totalEstimated": false,
      "speedBytesPerSec": 0.0, "etaSeconds": -1, "transferText": "25.0 MiB / 100.0 MiB",
      "quality": "自动最佳", "operation": "download_web_media", "saveDir": "C:/mock/Downloads", "filePath": "",
      "resumable": true, "priority": 0, "verified": false, "skipped": false,
      "errorText": "", "errorCategory": "", "errorHint": "", "diagnosticText": "",
      "recoveryText": "检测到断点记录：继续时先校验，一致才续传，否则从头下载。",
      "retryAtMs": 0, "chunkMap": [1, 1, 1, 1, 0.5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], "waveform": [],
      "stages": [
        {"stageKey": "download", "label": "下载", "state": "active", "detail": ""},
        {"stageKey": "merge", "label": "合并音视频", "state": "skipped", "detail": ""},
        {"stageKey": "extract", "label": "提取音频", "state": "skipped", "detail": ""},
        {"stageKey": "mux", "label": "封装字幕轨", "state": "skipped", "detail": ""},
        {"stageKey": "verify", "label": "校验成品", "state": "pending", "detail": ""},
        {"stageKey": "publish", "label": "落盘", "state": "pending", "detail": ""}
      ],
      "mediaHeight": -1, "mediaCodec": "", "mediaFps": -1, "dynamicRange": "",
      "canPause": true, "canResume": true, "canCancel": true, "canRetry": true, "canPrioritize": true,
      "canRemoveCompleted": false, "canRetryInDirectory": false, "canOpenLocation": true,
      "focused": false, "updatedAtMs": 1797600030000
    }
  ],
  "history": []
}
```

**（6）校验通过（`queue-verified.json`）**——覆盖：`100% · 校验通过`、全阶段亮灯/完成、完成态清空传输值、历史帧含 present 文件。

```json
{
  "schemaVersion": 1, "fixtureId": "queue-verified", "label": "校验通过与历史文件", "themeTier": "night", "renderTier": "full",
  "ambientPalette": {"dominant": "#143a2e", "secondary": "#101c1a", "accent": "#63d6a0", "onAccent": "#04170f",
    "surfaceTint": "#12211d", "scrim": "#050b09", "source": "cover", "contrastPassed": true, "coverKey": "cover:verified"},
  "entries": [], "pan": null,
  "tasks": [{
    "taskKey": "video:t-ok-01", "taskId": "t-ok-01", "engine": "video", "provider": "video",
    "name": "成品样片-1080p.mp4", "status": "completed", "phase": "已完成 · 1080p · h264 · 30 fps",
    "statusText": "已完成 · 1080p · h264 · 30 fps", "progress": 1.0, "progressText": "100% · 校验通过",
    "downloadedBytes": 183500800, "totalBytes": 183500800, "totalEstimated": false,
    "speedBytesPerSec": 0.0, "etaSeconds": -1, "transferText": "",
    "quality": "1080p", "operation": "download", "saveDir": "C:/mock/Downloads",
    "filePath": "C:/mock/Downloads/成品样片-1080p.mp4", "resumable": false, "priority": 0,
    "verified": true, "skipped": false, "errorText": "", "errorCategory": "", "errorHint": "",
    "diagnosticText": "", "recoveryText": "", "retryAtMs": 0, "chunkMap": [], "waveform": [],
    "stages": [
      {"stageKey": "download", "label": "下载", "state": "done", "detail": ""},
      {"stageKey": "merge", "label": "合并音视频", "state": "done", "detail": ""},
      {"stageKey": "extract", "label": "提取音频", "state": "skipped", "detail": ""},
      {"stageKey": "mux", "label": "封装字幕轨", "state": "skipped", "detail": ""},
      {"stageKey": "verify", "label": "校验成品", "state": "done", "detail": "校验通过"},
      {"stageKey": "publish", "label": "落盘", "state": "done", "detail": ""}
    ],
    "mediaHeight": 1080, "mediaCodec": "h264", "mediaFps": 30, "dynamicRange": "SDR",
    "canPause": false, "canResume": false, "canCancel": false, "canRetry": true,
    "canPrioritize": false, "canRemoveCompleted": true, "canRetryInDirectory": false,
    "canOpenLocation": true, "focused": true, "updatedAtMs": 1797600040000
  }],
  "history": [{
    "historyId": "h:verified-01", "source": "video", "title": "【合成样例】成品样片",
    "reopenDisplay": "bilibili.com/video/BV0000000001", "canReopen": true,
    "lastParsedAtMs": 1797600000000, "activityAtMs": 1797600040000,
    "files": [
      {"taskId": "t-ok-01", "name": "成品样片-1080p.mp4", "path": "C:/mock/Downloads/成品样片-1080p.mp4", "sizeBytes": 183500800, "completedAtMs": 1797600040000, "status": "present"},
      {"taskId": "t-ok-02", "name": "成品样片-1080p.ass", "path": "D:/mock/moved/成品样片-1080p.ass", "sizeBytes": -1, "completedAtMs": 1797600041000, "status": "missing"}
    ]
  }]
}
```

> 样例中的 `C:/mock/...`、`BV0000000001`、`Demo Channel` 均为合成占位；P3 不得替换为真实链接或真实账号。

---

## 5. P3 / P4 验收用例编号表

说明：`P3` 指 `ui_next_poc/` 原型（Mock 数据、不导入 `link_downloader`）；`P4` 指阶段二真实适配器。括号内为适用阶段。UI 视觉细节的判定同时参考 `DESIGN_SYSTEM.md` 对应章节。

### 5.1 六大招牌交互

| 编号 | 名称 | 步骤（P3 可执行） | 通过判据 | 适用 |
|---|---|---|---|---|
| `S1` | 命令坞原位裂变 | 在命令坞粘贴含 B 站链接（带一行提取码文案）、夸克分享、无效文本的合成文本 → `Ctrl+Enter`（或 `triggerParseAll`） | `ParsedEntriesModel` 生成 3 行：2 有效 + 1 `issue`；有效卡标题优先、`displayHost` 脱敏无 query/密码；无效行在隔离带且 `issueCode` 可读；有效行继续就绪不被无效行阻塞；提取码以状态胶囊呈现且任何 role/日志不含明文 | P3 / P4 |
| `S2` | 海报舞台与封面氛围 | 加载 `bili-parts` 与 `youtube-playlist` fixture，分别 `activateEntry` | 选中条目的 `ambientPalette.contrastPassed==true`；正文/标题对氛围底对比度按 2.1.3 计算 ≥ 4.5:1；分集/合集 `subItems` 完整显示 `done/failed/受选`；封面失败时回退来源色不塌陷；`coverKey` 不泄漏 URL | P3 / P4 |
| `S3` | 网盘光轴分栏与跨目录检索 | 依次加载 `pan-quark` / `pan-baidu` / `pan-pan123` / `mega`；`panActivateRow` 进入子目录、返回、进入搜索并输入过滤词、勾选/取消、切 `keepAcrossFilters` | 面包屑节点/深度与 `breadcrumbs` 一致；目录/文件行字段正确；搜索流式追加且 `visibleCount/selectedCount/selectedBytes` 一致；`keepAcrossFilters` 关时隐藏项被取消勾选；`locked` 行不可勾且文案“已提交/待核对队列”；123 `accountLabel=="已登录"`（不出现昵称）；MEGA `accountState=="loginless"` 且 `needsLogin==false`；123 `transferState=="cleanup_pending"` 文案正确 | P3 / P4 |
| `S4` | 队列岛/波形/阶段灯珠 | 在 `bili-parts` 或 `yt-playlist` 上 `enqueueSelected` / `enqueueEntry`；切换 `islandExpanded`；加载 `queue-failed-retry` 与 `youtube-playlist` 观察阶段推进 | `entryEnqueued(entryKey, taskKey)` 发出且 `taskKey` 对应新行；岛收起态显示 `activeTaskCount` 与 `totalSpeedBytesPerSec`（`tnum`）；展开态按 `lane` 分轨波形且样本来自 `waveform`；`stages` 灯珠只随真实文本/阶段映射变化（`merge` active 时 `download` done）；失败行显示 `errorCategory/errorHint/recoveryText/diagnosticText`，诊断不含文件名/路径/URL；`completed` 行 `transferText==""`、`speedBytesPerSec==0`；无真实数据的 `chunkMap==[]` 时不渲染假分块；`safe` 档无飞行/弹簧 | P3 / P4 |
| `S5` | 时间胶片历史档案 | 加载 `queue-verified` 的 history + 搜索/筛选；对 missing 文件 `historyRelocate`；`historyReopen`；`historyCopyPath` | 帧按 `activityAtMs` 倒序且同键只一帧（去重）；`present/missing/unavailable` 计数与 `statusText` 一致；missing 文件 `canRelocate==true`、present 文件 `canRelocate==false`；重新定位后文件变 present 且历史刷新；复制路径只复制本地路径，不复制 link/提取码；`historyReopen` 路由切换正确（视频→entry、网盘→pan） | P3 / P4 |
| `S6` | 参数舱与去按钮墙 | 加载 `yt-playlist` 选中条目，打开 `inspectorOpen`；`updateParams` 改 `outputMode/qualityHeight/namingTemplate/conflict/webSpeedLimitKiB/webConnections`；观察底部区域 | 参数舱打开时内容区不产生纵向裁切（固定页脚可达）；合法 patch 返回 true 且 `params` 更新；`webSpeedLimitKiB>0` 时 `webConnections!=1` 被拒或强制为 1 且给出说明；越界/未知键被原子拒绝并写 `paramsError`/`paramRejected`；`proxyMode` 仅只读；原生 `QSpinBox` 与底部 7 按钮墙不存在（对象树/layout 断言） | P3 / P4 |

### 5.2 渲染降级档

| 编号 | 档位 | 执行 | 通过判据 | 适用 |
|---|---|---|---|---|
| `T1` | `renderTier="full"` | 在可见桌面（`QT_QPA_PLATFORM=windows`，默认 D3D11）启动，设置 `renderTier="full"`；加载 `youtube-playlist` 展开岛与参数舱；另以 `QT_QUICK_BACKEND=software` 强制软件后端复测一次 | 无 `qsb`/`QtShaderTools` 依赖即可运行（不调用/不要求 `qsb.exe`，不写内联 GLSL 字符串 `ShaderEffect`）；RHI 下 MultiEffect 模糊仅存在于悬浮层（对象检查：内容区无 blur/ShaderEffect）且实测出图；封面氛围与悬浮层阴影生效；0 个 QML 运行期错误；强制软件后端时 `graphicsApi()==GraphicsApi.Software`，实际档自动降为 `safe` 且界面不黑屏；若存在 `.qsb` 增强层则缺失时静默跳过 | P3 |
| `T2` | `renderTier="balanced"` | 同上切 `balanced`，重复展开岛、加载封面、切封面 | 热切换生效（无需重启）；模糊仅岛/命令坞，参数舱为半透明实底；动画时长/帧率降低但状态即时可读；属性/模型行为与 `full` 一致（同一 fixture 断言通过） | P3 |
| `T3` | `renderTier="safe"` | `QT_QPA_PLATFORM=offscreen QT_QUICK_CONTROLS_STYLE=Basic` 或 `LINK_RENDER_TIER=safe` 启动；加载 6 个 fixture，切 4 路由与参数舱/岛 | `renderTier=="safe"`；对象树中无激活的 `MultiEffect`/`ShaderEffect`/Canvas 模糊；使用静态多层渐变/实底；不依赖任何动画推进（`SpringAnimation` 在 offscreen 不推进，状态须直接可读）；所有 fixture 断言通过；仅断言几何/颜色/像素非空（`grab()` 非全黑/全白）；中文标签可读性以 `windows` 桌面截图为准，offscreen 截图不得单独作为字形证据 | P3 |

### 5.3 键盘流

| 编号 | 输入 | 通过判据 | 适用 |
|---|---|---|---|
| `K1` | `Ctrl+V` | 在入口路由（非编辑焦点）触发后命令坞展开并填入剪贴板文本（mock 剪贴板）；不误写到其他表单 | P3 / P4 |
| `K2` | `Up` / `Down` | 在 `results`（bili 多条目 fixture 或两条 fixture）、`panFiles`、`history`、`queue` 分别移动焦点；`selectedEntryKey`/`row`/`selectedTaskKey` 随之变化，海报/氛围/阶段模型绑定同步 | P3 / P4 |
| `K3` | `Space` | `results`/`stage`：切换焦点子项 `checked`（`done` 项拒绝）；`panFiles`：切换行 `checked`（`locked` 拒绝）；`island` 收起态：展开；任务行：仅 `canPause/canResume` 时切换 | P3 / P4 |
| `K4` | `Enter`（及 `Ctrl+Enter`） | 各区域触发对应主操作（解析/入队/打开目录/历史打开/展开岛）；`handleKey` 返回 true；`Ctrl+Enter` 在输入编辑中仍解析 | P3 / P4 |
| `K5` | `Escape` | 逐层退出顺序正确（密钥/菜单 → 参数舱 → 岛 → 搜索 → 清焦点）；全程应用不退出、不丢模型数据 | P3 / P4 |
| `K6` | `Ctrl+1..4` | `activeRoute` 依次为 `entry/pan/queue/history`；往返后各模型状态保留 | P3 / P4 |
| `K7` | `Tab` / `Shift+Tab` | 焦点环可见（对比度 ≥ 3:1），顺序符合设计 3.6；抽屉打开时焦点不逃出抽屉/岛；`focusRegion` 同步 | P3 / P4 |
| `K8` | `Ctrl+F` / `Ctrl+I` / `Ctrl+L` / `←→` | `Ctrl+F` 聚焦当前搜索；`Ctrl+I` 导入；`Ctrl+L` 聚焦命令坞；`←→` 在分集/胶片/步进器上移动且不越界 | P3 / P4 |

### 5.4 `offscreen` 冒烟

| 编号 | 执行 | 通过判据 | 适用 |
|---|---|---|---|
| `O1` | `QT_QPA_PLATFORM=offscreen QT_QUICK_CONTROLS_STYLE=Basic LINK_RENDER_TIER=safe` 启动原型；依次切 4 路由并直接设状态（不等待动画）；可选显式注册本机字体（`C:/Windows/Fonts/msyh.ttc` 等） | 进程退出码 0；无 QML 警告/绑定错误（Controls 若被使用，已配 `Basic` 样式，控件可见）；窗口非空；`grab()` 截图非全黑/非全白；字号/布局无裁切；**不断言 offscreen 字形**（字形可读性另在 `windows` 平台取证；未取证时如实标注） | P3 |
| `O2` | 同 `O1`，驱动 6 个 fixture 加载 + S1/S3/S4 的关键状态断言（直接设状态，不依赖动画完成） | 6 个 fixture 全部通过 schema 校验；所有角色名在 QML 可解析；S1/S3/S4 的静态断言通过；无缺失属性/方法警告 | P3 |
| `O3` | 同 `O1`，在 `1200×880` 与 `940×620` 两种尺寸抓取 `entry/pan/queue/history` + 打开参数舱/展开岛；做几何边界断言 | 关键控件（主操作、参数舱固定页脚、岛展开面板、搜索框）几何矩形均在窗口内容区内且不重叠遮挡；无整页双层滚动；930 宽下不出现横向溢出；截图非空且颜色层级可辨；中文观感另按 `T1`/`windows` 桌面核对 | P3 |

### 5.5 零污染断言

| 编号 | 范围 | 检查方法 / 通过判据 | 适用 |
|---|---|---|---|
| `Z1` | 文件边界 | 对照开工前清单（SHA-256 或 mtime+size）核对：`ui_next_poc/` 之外无新增/修改；`link_downloader/`、`tests/`、`scripts/`、`build/`、`.tmp/c39/`、`design/next_ui/research/` 完全不变；`design/next_ui/DESIGN_SYSTEM.md` 与 `bridge_contract.md` 仅由 P2 写 | P3 |
| `Z2` | 依赖边界 | 静态扫描 `ui_next_poc/`：无 `import link_downloader`/`from link_downloader`；运行 P3 不启动 `pan-engine`、不启动 `worker.py`、不建网盘引擎进程、不访问网络 | P3 |
| `Z3` | 写入边界 | 运行 P3 前后对比 `%LOCALAPPDATA%\LinkDownloadDesktop`（以及默认数据目录）无新增/修改文件（无 `history.sqlite3`、`video-tasks.json`、`settings.json` 变更）；临时目录无残留；mock 数据只读 fixture 且不写工程外路径 | P3 |
| `Z4` | 隐私脱敏 | 扫描 `ui_next_poc/` 与截图/日志：无真实可用 http(s) 域名链接、无 Cookie/token/密钥、无 6–8 位提取码明文、无真实账号昵称/手机号；所有 fixture 为合成值；截图不含真实路径/用户名 | P3 |
| `Z5` | 现网回归不扰动 | P3 完成后重跑既有离线冒烟（`scripts/check.py` 不被改动，运行前后 `link_downloader/` 哈希一致）；历史库 `SCHEMA_VERSION==1` 不变；视频任务/网盘任务/设置文件格式不变 | P3 / P4 |
| `Z6` | Mock 与真实契约一致（P4 边界） | 实例化 `MockStageController` 与真实 adapter，比较 `metaObject()` 中 `Q_PROPERTY` 名集合、Slot 名+参数类型、Signal 名+参数类型，以及 5 个模型的 `roleNames()` 键值集合：必须逐项相等；抽检 `S1–S6` 同一 fixture/输入在两来源下角色语义与文案规则一致 | P3 自检 / P4 |

---

## 6. 需负责人/审查者拍板的开放接口问题

1. **代理参数（`proxyMode`）**：现网无独立代理设置（`settings.py:22-33` 无代理键；yt-dlp 走系统/环境代理，工作区记忆已记录系统代理影响下载测试）。参数舱的“代理”是只读显示系统代理状态，还是在 settings/worker 新增可写代理项？在拍板前 `proxyMode` 只接受 `"system-readonly"`。
2. **GPU 档着色器与 `.qsb`**：当前 venv 无原生 `qsb.exe`（`pyside6-qsb` 包装器失败）、无 `PySide6.QtShaderTools`、无 `Qt6ShaderTools.dll`；P1 实测 `MultiEffect` 仅 RHI 生效、内联 GLSL 字符串 `ShaderEffect` 在所有后端静默不出图。请拍板：确认首版 `full` 档仅用 `MultiEffect + Canvas/Shapes + 动态层叠渐变`、禁止内联文本着色器；是否接受由外部工具离线生成 `.qsb` 作为可选增强（若接受，需指定生成与校验流程，且缺失时静默跳过，或评估安装 `PySide6-Addons` 的体积/许可证，见 `research/qt_qml_env.md` §6–§8）。
3. **`themeTier="contrast"` 与持久化**：现网 `settings.theme` 仅 `light/dark/system`（`ui/theme.py:139-142`）。高对比档是否正式保留并新增设置值？`renderTier` 是否持久化到设置（当前建议仅会话 + `LINK_RENDER_TIER`）？
4. **结构化转存清理状态（`transferState`）**：现网夸克/123 只有 `downloadNote` 文案与错误文本提示“临时转存/自动清理”（`pan_page.py:562-568, 608-622`；`pan_engine.py:61-64`），没有结构化清理结果字段。阶段二 `transferState` 是由引擎扩展字段，还是由客户端文本映射（只能近似）？P3 用合成 fixture 已标注。
5. **`chunkMap` 真实数据源**：现网 `media_ranges.ordered_blocks(..., on_window)`（`media_ranges.py:71`）有分段窗口回调，但没有传到 GUI；DASH/BT 也无逐块事件到 `DownloadQueue`。阶段二是否接入逐块事件？未接入前 `chunkMap` 始终为空、QML 不渲染分块位图（禁止合成）。
6. **密钥/提取码在 QML 内的安全通道**：`provideSecret` 是只写 Slot，但 QML 文本输入控件本身仍承载用户输入。是否接受 QML 掩码输入 + controller 内存持有，还是 MEGA 解密密钥/验证码继续走现有原生对话框（`pan_dialogs.py`）？涉及是否能禁止 QML 调试/日志回显。
7. **`QQuickImageProvider` 与现有图像缓存的线程桥**：`PreviewService.images` / `GallerySession.cache` 在 GUI 线程持有 `QImage`；`QQuickImageProvider` 的 `requestImage` 可能在渲染线程被调用。需要约定：在 GUI 线程转成不可变 `QImage` 副本交给 provider 的内部锁/队列，还是改为异步 `requestImage` 回调。阶段二实现前需拍板，否则有竞态/崩溃风险。
8. **历史文件状态检查的阻塞风险**：`history.py:179-191` 的 `file_status` 对每条文件 `stat()`，历史多或目录在网络盘时可能阻塞。是否允许阶段二在后台线程批量刷新状态（QML 显示“检查中”），还是保持 UI 线程同步语义？
9. **旧快捷键与设置入口**：现网 `Ctrl+1..5`（`__main__.py:160-163`）在新 4 路由 + 设置下如何映射（建议 `Ctrl+1..4` + `Ctrl+,`）？`video` 旧页是否保留直达别名（如 `Ctrl+2` 仍进 `entry` 的视频上下文）？
10. **`enqueueSelected` 的语义边界**：现网“加入队列”以当前选中条目为主（`add_video`），同时“全部加入队列”只处理单条就绪视频、跳过合集/直播/多 P（`add_all_ready`）。新入口交互中 `enqueueSelected` 是对“当前选中条目”还是“所有已勾选子项”？建议：选中条目有 `subItems` 时入队其勾选项；无子项时入队该条；`addAllReady` 保持现网跳过规则并在 toast 说明原因。需确认以免改变批量行为。

---

## 7. P2+P1 复审裁决与 P3 原型执行基线（2026-12-19 审查合拢）

经 P1 实测复核与 P2 契约审计，P3（`ui_next_poc/`）按以下确定基线执行：
1. **无 `qsb` 图形约定**：严禁在 QML 中写 `ShaderEffect` 内联 GLSL 文本；`full`/`balanced` 使用 `MultiEffect`（RHI）+ 4 光核低分辨率 `Canvas`/`Shapes`（含 Jiménez 抖动），`safe`/软件后端/`offscreen` 自动切换为无模糊高对比哑光层；若检测环境变量 `LINK_RENDER_TIER` 则遵循显式锁定。
2. **`enqueueSelected` 与 `addAllReady`**：按第 6 节 #10 推荐口径实现（选中条有 `subItems` 时入队其可选已勾选项，无子项时入队该单条；`addAllReady` 仅批量入队单条就绪视频并给出跳过汇总提示）。
3. **安全与只写约束**：`provideSecret`、`panLoadShare(password)` 与任何诊断复制严格脱敏，`ui_next_poc` 静态无 `link_downloader` 导入（满足 `Z1–Z6`）。
4. **开放项保留阶段二拍板**：`proxyMode` 固定 `"system-readonly"`；`chunkMap` 仅在 fixture 显式给出时绘制，`[]` 时绝不伪造；`transferState`、后台 `History.file_status` 巡检及 `QQuickImageProvider` 跨线程 `QImage` 复制规则已作为阶段二迁移前置清单保留在第 6 节。
