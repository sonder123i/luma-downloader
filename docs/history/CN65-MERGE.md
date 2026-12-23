# CN6.5 双基线合并记录

> 2026-12-14 · 以本机 C32 为主线，吸收 CN5 独有成果 · Windows x64

## 1. 输入与保护

| 输入 | 位置/摘要 | 处理 |
|---|---|---|
| C32 便携包 | `build/c32/LinkDownload-0.0.0-win64-portable.zip`，SHA-256 `1D4B2A302E09D6440EC61C79734FEAA03B01E1E17E09A15E08F6759DAB3952C9` | 原样保留，不覆盖 |
| C32 源码基线 | 合并前工作区源码；部分源代码随 C32 包含在保留包内 | 合并前未整体覆盖本地目录，按模块三方合并 |
| CN5 交接包 | `Link-CN5-Handoff.zip`，SHA-256 `7C8E715A2F1DFA0C6532DEA91F968709ED81895E4B1EB59F9BE4022C17BD865F` | 解压至 `.tmp/cn5-handoff` 后只读比较 |
| CN5 干净基线 | `source-cn5/`，基于 C08 累计补丁，203 个文件 | 作为 CN5 侧输入 |
| C08 共同祖先 | `Link-C08-Source.zip`，SHA-256 `5BBE52110F4F3320363331E1F2A5ED9E7EDC3CF451B81B8F3962BC7D2C0E716E` | 仅用于三方差异，不覆盖工作区 |

判定顺序为 `共同祖先(C08) → CN5 → 本机 C32`，不以版本编号判断先进程度，也没有整目录替换。

## 2. 差异清单

- **CN5 独有新增 48 个文件**：22 个应用模块 + 26 个测试模块，全部并入。
  - 国内分享/图集/B 站/社媒：`domestic_share.py`、`gallery_batch.py`、`douyin_series.py`、`bili_batch.py`、`nested_parts.py`、`social_media.py`、`x_animation.py`、`live_capture.py`、`native_audio.py`、`danmaku_ass.py`、`source_choice.py`、`video_output.py`、`product_check.py`、`comment_export.py`。
  - 网盘/扩展/结果交互：`share_search.py`、`share_index.py`、`pan_recovery.py`、`pikpak_preview.py`、`torrent_verify.py`、`result_dialog.py`、`result_tools.py`、`reward_dialog.py`。
- **CN5 单独修改 15 个文件**（C32 与 C08 一致）：11 个应用文件、4 个测试文件；核对后采用 CN5 版本。覆盖 `link_input.py` 分享码、`pan_engine.py`/`pan_page.py` 搜索与恢复、`telegram_dialog.py`、`torrent_input.py`、三站图集和 X 动图。
- **双方都改动的应用文件 12 个**：`__main__.py`、`download_job.py`、`download_queue.py`、`history_page.py`、`link_page.py`、`media_binding.py`、`media_presentation.py`、`preview_service.py`、`preview_worker.py`、`video_queue.py`、`web_media.py`、`worker.py`，逐模块合并；另有三份双方都改动的图集测试自动合并且扩充共同断言。
- **双方新建的 `output_plan.py`**：保留 C32 的 Windows 安全模板/发布/批量命名实现，追加 CN5 的 `stem`、`valid`、`check_space` 兼容函数。
- **C32 独有模块、测试、脚本和文档**保留，包括 C07–C31 演进、Orca `ui/output_options*.py`、媒体卡/图集/选集组件、C12 传输指标、C14 优先级、C15 换目录重试、C16 失败诊断、C17 完成移除、C23 历史定位、C24 封面缓存保护、C30/C31 详情，以及 CN6 的 `domestic_short_links.py`。

## 3. 关键冲突处理

| 模块 | 合并结果 |
|---|---|
| `download_job.py` | 同时支持 C32 `output` 发布方案和 CN5 `output_stem`/`skip_existing`；已有输出方案时走 C32 校验发布，否则走 CN5 命名路径 |
| `video_queue.py` | 同时保留 C32 输出轨道、C12 指标、C14 优先级、C15 重试；并入 CN5 附件任务、内嵌字幕、弹幕范围、直播/评论/原音轨、跳过已存在与空间检查 |
| `worker.py` | 下载后先执行 C32 `verify_selected_output`，再以 CN5 `product_check.inspect` 产出媒体校验信息；保留视频 `policy`/`video_codec`、附件、直播、评论、系列和短链路由 |
| `web_media.py` | 同时保留 C32 多连接/限速/传输指标、CN6 安全短链跳转、CN5 社媒公开媒体与签名刷新 |
| `link_page.py` | 结果区同时容纳 C32 批量命名和 CN5 重试失败/批量策略/图集补下/B 站批量设置；统一 `batch_options` 防止后定义覆盖先定义；短链先走 CN5 分享展开，无 `start_share` 时回退 CN6 短链；输出模式接纳原音轨/评论/直播 |
| `media_binding.py` | C32 视频详情弹窗与 CN5 媒体详情/封面快照并存：`preview` 打开 `ResultDialog`，`details` 打开 `VideoDetailsDialog`；封面点击复用详情快照 |
| `download_queue.py` | CN5 网盘恢复按钮与引擎事件并存，保留 C32 窄窗传输列折叠 |
| `media_presentation.py` / `preview_worker.py` | 保留 C32 `quality_details`/`video_details`，加入 CN5 简介、标签、编码、码率 |
| `__main__.py` / `history_page.py` / `preview_service.py` | 三方自动合并无冲突，保留 Telegram 直达、历史大封面、质量与视频详情 |

## 4. 重点能力核对

- **CN1**：统一入口短链展开、B 站/抖音/小红书/快手分流、分享参数不落盘。
- **CN2**：三站图集批量补下、原图候选、实况/音乐分类、重复核对。
- **CN3**：B 站多 P/合集嵌套展开、逐集字幕偏好、弹幕 ASS、原音轨、封面与内嵌字幕。
- **CN4**：微博/公众号/视频号公开媒体扫描与签名刷新。
- **CN5**：分享搜索增量遍历、跨筛选保留勾选、批次回执/路径冲突、失败目录重试。
- **M1–M6**：续传/输出校验、直播录制、评论导出、视频编码/策略、结果详情、网盘恢复、PikPak 只读 CLI 预览、Telegram 过滤/分批。
- **赞赏码**：`about_dialog.py` 与 `reward_dialog.py` 已合入；未发现本机已配置的 `reward-code.*`，因此入口默认隐藏，未放入任何第三方收款码。配置方式见 `README.md` 或 CN5 `Reward.md`。
- **Orca**：`ui/output_options*.py`、`media_card*`、`episode_picker*`、`gallery_picker*` 与相关测试、演示全部保留；四个演示脚本重跑均返回“全部检查通过”。

## 5. 测试与交付

- Windows 全量模块回归：**103 个测试模块全部通过；1761 个测试通过，2 个按条件跳过，0 失败、0 超时**。证据 `.tmp/cn65-modules/summary.json` 与各模块日志。
- 修复的测试基础设施：
  - 8 个 HTTPS 夹具测试原先生成 2 天期证书，已改为 10 年，避免过期误报。
  - 三个假 yt-dlp worker 测试改为写出真实 720p MP4 夹具，满足新增成品校验而不弱化生产校验。
  - `test_cn_batch.py` 在单独运行时自建 `QApplication`。
- C33 便携包：`build/c33/LinkDownload-0.0.0-win64-portable.zip`，233,377,642 bytes，SHA-256 `7294985339ff3bac7f9e595fdd5f2906fd0b29e8f62668f807793715759920ca`。
- C33 隔离验证通过：5548 条 SHA-256 一致、中文空格路径、Qt `qwindows`、5 页签、FFmpeg/FFprobe、Deno、pan-engine、123 合成套件、回环下载、重启重试、两个启动器均通过；唯一 BLOCKED 为真实 123 账号流程。证据 `.tmp/cn65-verify.log`。
- 本轮清理 `.tmp` 测试缓存后已用脚本重建 Orca 视觉证据；历史便携包与源码不变。C32 包继续保留在 `build/c32`。

## 6. 未验证与下一步

- 真实账号：百度/夸克/123/MEGA 登录、分享搜索分页、转存归属清理与断点恢复未做。
- 真实站点：抖音/快手/小红书/微博/微信/B 站真实下载成功率、成品质量、竞品同条件对照未做；模拟与本地夹具不能计作实机通过。
- 引擎升级：上游 `v2.8.1` 包的 pan-engine SHA-256 `465eb327...` 已替换旧锁定 `a0c33b8c...`；FFmpeg/FFprobe 与旧包逐字节一致。现有适配器握手、ping、detect、getSettings、listTasks、accounts、shutdown 通过；`test_mega` 对 accounts 新增 `pikpak` 提供方改为兼容断言。158 项引擎相关测试、46 项相邻测试与 C34 包内 30 项 123 套件通过。C33 保留旧引擎回退包（SHA-256 `72949853...`），C34 为升级候选包（SHA-256 `43b151d9...`）。真实账号登录、分享搜索分页、转存/清理与字节续传仍待验证。
- 下一优先：先以真实可用公开分享样本核验 CN1–CN4 与 CN6 短链，再做真实授权的百度/夸克/123/MEGA 小文件与断点恢复回归；确认后再考虑开放客户端 PikPak 提供方与正式发布。
