# 架构说明 · ARCHITECTURE

> 2026-12-29 当前版本与治理基线说明（Windows `v0.2.1` / Android `0.1.0-beta.3`）：本文档主体记录 2026-12-12～12-23 的经典与早期工作台架构基线，**最新状态请以 [当前交接](../NEXT.md) 与 [代码质量审计路线图](../plans/code-quality-audit/ROADMAP.md) 为准**。当前桌面默认入口为 `link_downloader/next_ui/app.py`（`Luma.cmd`），主控制器为 `next_ui/controller.py` 的 `RealStageController`（已抽取独立下载桥 `downloads/bridge.py`、漫画桥 `next_ui/comic_bridge.py`、资源库桥 `next_ui/smart_bridge.py` 与更新桥 `next_ui/updater_bridge.py`），桌面生命周期与托盘由 `next_ui/desktop_parity.py` 负责；底层队列包含 `video_queue.py`、`pan_engine.py`、`downloads/manager.py` 与 `comics/`；五平台公开图集共用 `gallery_download.py` 的原子暂存下载实现。经典五页界面（`--classic`）继续保留 `link_page.py`、`pan_page.py` 等 QWidget 入口。下文第 1 节中的 `0.0.0` / `0.1.0` 与 `启动链接下载.cmd` 均为历史基线记录，仅供追溯。
>
> 2026-12-14 CN6.5 合并基线：CN5 的国内分享/图集/B 站批量/社媒公开媒体、网盘搜索与恢复、结果详情和赞赏码模块并入现有 C32 分层；共享入口由 `link_page.py`、`worker.py`、`video_queue.py`、`web_media.py` 统一接线。Orca 的 `ui/output_options*.py`、媒体卡、选集、图集组件与 C09–C31 流程保持。新增模块职责与接口边界见 [CN65-MERGE.md](../history/CN65-MERGE.md)。

> 2026-12-12 最新进展 · C11 以批量画质参数和可选 output 一起传递，禁用时不改变旧任务。C12 progress 的可选 metrics 仅含数值，DownloadJob 校验后随单次队列 changed 副本发给视图，不持久化。网页直链从本次连接起计算均速，排除续传前缀。音视频分流时单独展示，不推测整项合并耗时。

## C09 输出边界
Confirmation 从当前条目生成安全文件名与任务列表，模板不进入执行层。VideoQueue.enqueue_outputs 全部校验后一次 QSaveFile 写入，独立任务分别绑定同一历史，失败可单项重试。可选 output 字典仅有 stem、conflict、required_bytes，旧任务不带该字段。DownloadJob 仅发 verify_output 给 worker，媒体经锁定 ffprobe 检查，父进程负责独占发布。skipped 无 filePath，不回填历史。

---

2026-12-12 · 基于当前源码只读盘点与既有交接 · **描述现状与边界；开发中部分按 [MASTER-PLAN.md](../MASTER-PLAN.md) 推进，不代表最终形态**

## 1 技术栈与入口

- Python 3.12.16、PySide6-Essentials 6.12.0、yt-dlp 2026.11.23（curl-cffi）、yt-dlp-ejs 0.8.0、Deno 2.9.8、pan-engine（锁定 1.1.0），项目版本 0.0.0。来源 [PROJECT-STATE.md](../PROJECT-STATE.md) 第 1 节、`pyproject.toml`、`engines.lock.json`。
- 入口 `link_downloader/__main__.py:696 main()` → `QApplication` → `VideoWindow`。主窗口 `link_downloader/__main__.py:54` 持有统一入口、视频页、网盘页、下载队列、历史五页签（PAGES 定义见 `:45`），最小 940×620、默认 1200×880。
- 首发 Windows x64；便携包唯一入口 `启动链接下载.cmd`，解释器/Qt 插件/FFmpeg/Deno/pan-engine 均在包内（[README.md](../../README.md)）。

## 2 分层与模块归属

按 [ORCA-PLAN.md](../plans/ORCA-PLAN.md) 第 7 节文件归属，当前源码对应关系：

| 层 | 主要模块 | 职责 |
|---|---|---|
| 入口与页面 | `__main__.py`、`link_page.py`、`pan_page.py`、`history_page.py`、`settings_page.py`、`onboarding.py` | 粘贴解析、网盘操作、历史、设置、首次引导 |
| 输入与解析 | `link_input.py`、`import_links.py`、`clipboard_watch.py`、`worker.py`、`web_media.py`、`domestic_short_links.py` | 混合链接路由、剪贴板、后台解析/下载子进程、国内平台官方短链展开 |
| 视频/站点 | `bilibili.py`、`bilibili_collection.py`、`bilibili_space.py`、`bilibili_favorites.py`、`youtube_playlist.py`、`douyin_gallery.py`、`kuaishou_gallery.py`、`x_gallery.py`、`instagram_gallery.py`、`xiaohongshu_gallery.py` | 各站点解析与图集适配 |
| 媒体输出 | `clip_download.py`、`cover_download.py`、`subtitle_download.py`、`danmaku_download.py` | 音频片段、封面、字幕、弹幕 |
| 恢复与调度 | `dash_resume.py`、`media_resume.py`、`media_ranges.py`、`scheduler.py`、`video_queue.py`、`download_queue.py` | 断点、Range 合并、并发限速、统一队列 |
| 网盘与协议 | `pan_engine.py`、`pan_dialogs.py`、`torrent_input.py`、`telegram_dialog.py` | 网盘 JSON 协议、BT/磁力校验、Telegram |
| 数据与设置 | `history.py`、`history_bridge.py`、`storage.py`、`settings.py`、`media_binding.py`、`media_presentation.py`、`preview_service.py` | 历史 SQLite、会话索引、展示契约、缓存 |
| 界面组件 | `ui/theme.py`、`ui/components.py`、`ui/icons.py`、`ui/media_card*.py`、`ui/episode_picker*.py`、`ui/gallery_picker*.py` | 主题、卡片、选集、图集；O13–O16 `ui/output_options*.py` 开发中 |

## 3 进程与数据流

1. **解析/下载子进程**：`worker.py` 以 `-m link_downloader.worker` 启动（`build/c08verify/gui-report.json` 的 `worker_arguments` 印证）。FFmpeg 路径通过 `worker.py:567 ffmpeg_location` 传入；`worker.py:703` 从 `yt_dlp.postprocessor.ffmpeg.FFmpegPostProcessor._ffmpeg_location` 读取，升级 yt-dlp 时须复查（[NEXT.md](../NEXT.md) 已记录该修复）。
2. **统一队列**：视频任务由客户端保存于 `video_queue.py`；网盘任务以 `pan-engine` 为状态来源，界面经请求与事件更新。两者在 `download_queue.py:33 DownloadQueue` 汇合，表头见 `:55`，未知进度写「—」（`:26`、`:314`）。
3. **完成通知**：视频任务经 `notify_video_task`（`__main__.py:342`），网盘任务经 `notify_pan_event`（`__main__.py:354`）复用 `pan.engine.event` 的 `tasks.updated`/`progress.items` 去重；**不要再次订阅 `task_finished`**（[UI-REQUESTS.md](../UI-REQUESTS.md) 第 1 节）。
4. **历史**：`HistoryBridge`（`history_bridge.py:86`）写 `history.sqlite3`；重新打开时 MEGA 不带解密密钥，回到网盘页重新索要（`__main__.py:646`）。
5. **封面/缩略图**：`PreviewService`（`preview_service.py:28`）独立取图，`presentation()`（`:104`）产出展示字段，`decode_pixels`（`:13`）长边上限 384；图片仅在会话内存，签名地址与凭据不写历史（[ORCA-REQUESTS.md](../ORCA-REQUESTS.md) 第 1–2 节）。

## 4 关键契约（接线必读）

- **展示契约**：`MediaPresentation` 字段见 [ORCA-REQUESTS.md](../ORCA-REQUESTS.md) 第 1 节；缺质量隐藏、未知大小写「大小未知」、`estimated` 加「约」，不用 0 代替未知；不传原始请求、凭据、签名链接、本地私密路径。
- **动作信号**：`MediaCard.action_requested(row_id, revision, action)`，动作限 preview/enqueue/retry/login/pause/resume/open/locate/relink；卡片只发信号，不打开文件/删除/重试/改队列（[ORCA-REQUESTS.md](../ORCA-REQUESTS.md) 第 3 节）。
- **选集/图集**：以稳定 `uid` 与 `revision` 为身份，重复 uid 报错，`reason` 非空禁选；`checked_ids()` 是执行下载的唯一依据，`clear()` 程序化全清不发信号；缩略图 `set_thumbnail(uid, revision, image)` 主线程投递，旧批次/未知 uid 返回 False（[ORCA-REQUESTS.md](../ORCA-REQUESTS.md) 第 7–8 节）。
- **输出选择（O13–O16，开发中）**：冻结 `Resource`、`OutputChoice`、`OutputPreview` 与 `OutputOptions`；主输出单选，仅完整视频可附带封面/字幕/弹幕；`set_preview(revision, choice, preview)` 拒绝迟到结果，组件不自生成文件名、不读磁盘、不覆盖（[ORCA-PHASE4.md](../history/orca/ORCA-PHASE4.md)）。
- **设置目录**：默认目录须为已存在绝对路径；引擎已运行时切换只提示重启后生效，保留各页手动目录（[UI-REQUESTS.md](../UI-REQUESTS.md) 第 2 节）。

## 5 恢复与协议边界

- **直链**：仅当文件大小已知、强 ETag、返回匹配字节范围时续传；首个完整数据块后存断点，约每 2 MiB 保存一次；`.link-resume-*` 完成/取消清理；256 MiB 上限（[README.md](../../README.md)）。
- **普通视频分片**：硬链接磁盘上静态 DASH 或简单未加密 HLS 点播分别存音视频断点；`.link-dash-*` 完成/取消清理。直播、动态清单、加密、字节范围、初始化映射、不连续分片、合并请求、裁剪、图文不适用。
- **BT/磁力**：BT v1 种子（≤32 MiB）与含 BTIH 的 magnet；`torrent_input.py` 提供 `inspect_file`、`verify_local` 本地 SHA-1 分块校验；`scheduler.py:5 ScheduleDialog` 管理并发/限速；引擎配置为完成后不持续做种，磁力解析可能暴露网络地址，下载期间可能上传已取得分块。
- **Telegram**：`telegram_dialog.py` 管理登录、频道分页（≤100 条/次）、类型筛选与限流；真实引擎仅验未登录查询，账号登录与文件传输待验。

## 6 数据、隐私与存储

- 应用数据目录 `%LOCALAPPDATA%\LinkDownloadDesktop`：视频任务 `video-tasks.json`、网盘 `pan`（DPAPI 加密）、历史 `history.sqlite3`（[README.md](../../README.md)）。
- 调试日志只保留响应类型与错误摘要，不写 Cookie、下载签名、提取码、分享密钥、完整私密链接（[ROADMAP.md](../../ROADMAP.md) 第 4 节）。
- 本机 `CryptProtectData` 随机样本返回 Windows 错误 2；保留当前用户 DPAPI，不写明文，复测登录前先跑 `scripts/check.py` 内存自检（[NEXT.md](../NEXT.md)）。
- 公开匿名小图缓存 ≤192px、最多 128 文件；登录或公开状态未知不落盘；历史页可清理（[C05-NEXT.md](../history/C05-NEXT.md)）。

## 7 构建与验证边界

- 打包脚本 `scripts/build_portable.py`，固定 `SOURCE_DATE_EPOCH` 得字节一致 ZIP；`scripts/verify_portable.py --expect-pan123` 本机验 SHA256SUMS、布局、Qt 插件、引擎、worker 子进程、本机 HTTP 合成下载与任务重开（[README.md](../../README.md)）。C08 包 ZIP SHA-256 见 [PROJECT-STATE.md](../PROJECT-STATE.md) 第 4 节。
- 本轮只做文档，**未打包、未跑全量**；离屏验收须 `QT_QPA_PLATFORM=offscreen`，可见桌面观感与真实高分屏不在本轮范围；本机系统代理会影响本机 HTTP 夹具，测试进程需显式 `NO_PROXY=127.0.0.1,localhost`。

C13 本地失败任务共用一次持久化事务，失败恢复原记录；网盘 resumeMany 独立执行。C14 priority 可选，缺失或异常回落普通。按优先、普通两档及入队顺序分配可用执行槽，保留当前运行任务，已暂停与失败任务不会因设置优先而启动。

C15 目录重试仅限非运行中的本地失败任务。VideoQueue.retry_in_directory 先校验绝对路径、输出计划及临时写入，再用原 ID 持久化新目录并调度。旧断点不搬迁，跨目录按新目录内的资源重新判断。

C16 failure_help 只读取失败任务的有限错误前缀做分类，诊断内容由静态标签生成。复制时重新检查选中任务和展开状态，无需更改持久化结构。

C17 VideoQueue.remove_completed 只更新队列快照，持久化成功发 removed(str)，失败保留原字典和顺序。不发任务完成通知，不清理历史、文件或封面。

CN6 短链先由 LinkPage 按官方主机识别并送对应 worker；worker 仅在白名单 HTTPS 跳转后返回规范身份。`web_media.resolve_public_redirect` 不读取响应体，短链查询参数不进入结果。小红书分享上下文作为 `context_url`/`VideoQueue.contexts` 内存绑定；历史、队列与文件名只收无令牌规范地址。
