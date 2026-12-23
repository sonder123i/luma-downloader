# 对标「链接解析下载器」v2.9.2 跨平台解析与下载细节调查（2026-12-23）

> 对标对象：公开开源仓库 `MoyerZhang-Claude/link-downloader`（GPL-3.0，最新 Release `v2.9.2`，2026-12-19）。本报告只记录公开机制、状态结构、降级路径与用户体验差异，供 Luma 在保留现有安全/SSRF/隐私边界的前提下独立实现。

## 1. 触发案例的决定性根因（小红书 `xhslink.com/o/<已脱敏>`）

| 路径 | 请求头 | 小红书响应 |
| --- | --- | --- |
| `/explore/<id>?xsec_token=...` | 桌面 Chrome UA | `302 → /login`（39 KB 登录页，无笔记数据） |
| `/discovery/item/<id>?xsec_token=...` | 桌面 Chrome UA | `302 → /login` |
| `/explore/<id>?xsec_token=...` | 移动 Safari UA | `302 → /discovery/item/<id>` |
| `/discovery/item/<id>?xsec_token=...` | **移动 Safari UA** | **`HTTP 200`（135,797 B）**，完整 `window.__INITIAL_STATE__.noteData.data.noteData` |

**实测解析字段（与对标截图 100% 一致）**：
- `title`: `<作品标题已脱敏>`
- `user.nickName`: `<作者昵称已脱敏>`
- `imageList`: `13` 张图片，`livePhoto`: `13` 段实况视频（含 `stream.{h264,h265,h266,av1}`）

**Luma 的三处叠加差距**：
1. `domestic_short_links.resolve()` 把 `/discovery/item/<id>` 强行归一化成 `/explore/<id>` 后丢弃了原始路径；
2. `xiaohongshu_gallery._note_page()` 用桌面 UA 请求，触发小红书桌面未登录 `302 → /login`（缺乏 `/discovery/item/` + 移动 UA 回退）；
3. `xiaohongshu_gallery._post_note()` 只读取 `data["note"]["noteDetailMap"][id]`，不认识移动端状态结构 `data["noteData"]["data"]["noteData"]`。

> **备注**：上一轮已先修掉 `worker.py` `PlatformError` 缺 `diagnostic` 与 `controller.py` 覆盖真实提示的 Bug（97/97 相关用例过）。

## 2. 全平台差距矩阵（已对照 `.\link_downloader/` 源码逐项核实）

### P0 · 直接导致解析失败或严重降级

| 平台 | 对标 v2.9.2 关键机制（来源模块） | Luma 现状 | 建议改造 |
| --- | --- | --- | --- |
| **小红书** | 支持 `xhslink.com/cn` 与 `rednote.com`；桌面 `note.noteDetailMap` 失败时回退 **移动 `/discovery/item/` + 移动 UA（`noteData.data.noteData`）**；原图走 `sns-img-bd.xhscdn.com/<token>?imageView2/format/jpg`（`ci.xiaohongshu.com` 备选 + `shown` 兜底）；实况支持 `h264/h265`；视频笔记单次直出多档流（`app/extractors.py:906-1000`） | 无移动 UA / `noteData`、无 `sns-img-bd` + `imageView2/format/jpg`、无 `rednote.com`；视频笔记仅交回通用流程 | 补移动 `/discovery/item/` 回退与 `noteData` 解析 + 原图 JPEG 转换链路（保持公网域名白名单与仅内存 `xsec_token`） |
| **小红书/抖音图集** | 下载时按文件头魔数 `sniff_ext` 纠正真实格式（HEIC/PNG/WebP/AVIF/MP4/MOV），扩展名不符自动改名；支持 `alt_urls` 备用地址与实况 H.264 兼容优先（`app/core/gallery.py:67-159`） | 无 `sniff_ext` 魔数纠错；无多地址回退 | 抽共享图集校验 helper：魔数纠错 + `alt_urls` 回退 + `h264` 兼容优先 |
| **错误解释与引导** | `app/explain.py` + `app/core/errors.py`：两段式（出了什么事 + 怎么办）；海外站点连不上直接提示「需开代理/VPN」；X 敏感推文提示「打开显示可能含有敏感内容」；区分电驴/FTP 不支持原因 | 无海外代理提示、无 X 敏感内容提示、无 `ed2k/ftp` 友好说明 | 扩展 `worker.py` `download_diagnostic` 与 `_platform_diagnostic` 规则，保持固定文案不回显原响应 |

### P1 · 高频体验与稳定性差异

| 平台/能力 | 对标 v2.9.2 关键机制 | Luma 现状 | 建议改造 |
| --- | --- | --- | --- |
| **B 站图文（动态/专栏）** | `BilibiliOpusIE`：认 `bilibili.com/opus|dynamic`、`t.bilibili.com/<id>`、`read/cv<id>`，读取 `detail.modules` 原图（去 `@` 缩放参数）与实况 `live_url`（`app/extractors.py:1002-1070`） | 0 匹配，完全缺失 | 新增 `bilibili_opus.py`（免登录原图+实况），接入统一分流与图集预览 |
| **B 站 CDN 去 PCDN** | `_patch_bilibili()` 过滤 PCDN/非常规端口节点，优先官方备用与 `upos-sz-mirrorali/hw/cos` 镜像（`app/extractors.py:1264-1320`） | 0 匹配，完全缺失 | 在 `bilibili` / 视频流选择前做节点重排（保留原节点垫底，不丢流） |
| **抖音反空页重试与真原画探测** | `DouyinShareIE`：访客 Cookie（`gfkadpd` + `ttwid` 缓存与第 4 次重置）最多 **8 次**重试避开空页；`_probe` 仅读头尾 Range 校验真实 MP4 分辨率/编码，防止 `ratio=default` 假「原画」；封面避开 `300x400` 裁切（`app/extractors.py:360-599`） | 无 `gfkadpd/ttwid` 8 次重试、无 MP4 头尾 `probe_mp4_header` 校验 | 补访客重试机制与真原画尺寸核验，保留现有 `douyin_series` 与 `douyin_gallery` 实况 |
| **链接提取细节** | `app/core/links.py`：支持单独复制 `BV1...` 号补全链接、全角冒号问号磁力、裸 `urn:btih:`、32 位 base32/40 位 hex 特征码（剪贴板监听禁用裸 40 位避免误报 git SHA）、`thunder://`（GB18030 解码）、`flashget://`、`qqdl://` | 无裸 BV 号提取、无 `flashget`/`qqdl`、无 `ed2k/ftp` 说明 | 增强 `link_input.py` 与 `torrent_input.py` 归一化（剪贴板自动模式保持保守防误触） |
| **合并/转换进度与预计时间** | `app/ffprog.py`：给 yt-dlp 的 `FFmpegPostProcessor` 注入 `-progress <temp>`，按 `out_time_us`/`total_size` 算百分比与 `Eta`（预留 MP4 faststart 20% 尾段），展示「43% · 还要约 12 秒」 | 无 `-progress`，后处理只显示阶段文字 | 在 `download_job`/后处理链路接入 `-progress` 文件尾部读取与 ETA 计算 |

### P2 · 中期能力扩展

| 平台/能力 | 对标 v2.9.2 关键机制 | Luma 现状 | 备注 |
| --- | --- | --- | --- |
| **TikTok 图集** | `_patch_tiktok` + `TikTokPhotoIE`（`/photo/<id>`，取 `imagePost.images`，jpeg 优先，保留背景音乐） | 0 匹配 | 需海外网络实测 |
| **快手图集 CDN 多备选** | `KuaishouShareIE._from_mobile`：已有移动回退，对标额外支持 `v.kuaishouapp.com` 与 `cdnList` 多备选 + `ext_params/extParams` 兼容 | 已有 `kuaishou_gallery.py` 移动回退 | 顺手补齐 `v.kuaishouapp.com` 与多 CDN 备选 |
| **X / IG 细节** | X `/video/N` 指向动图时标 `vd_gif` 并给「存成 GIF」、`/photo/N` 返回整条图集、图文混合双出卡片；IG `image_versions2` 挑最大原图 + 240px 缩略图 | 已有 `x_gallery.py` / `instagram_gallery.py` | 补齐混合贴双出、`/video/N` 动图识别与缩略图分级 |
| **图文卡片 UX（见用户截图）** | 卡片直接展示 `作者 · N 张图片 · M 段实况`、缩略图预览条 `+N`、下拉 `全部 N 张图片 + M 段实况视频 · JPG [下载]`；底部 `剪贴板里有新链接 [解析]` 与 `封面/弹幕/字幕/HDR` 快捷开关 | 已有类似基础能力 | 与后续体验微调合并 |
| **网页资源嗅探 / 微信视频号** | 源码扫描 + 无窗口静音浏览器嗅探（Edge/Chrome/Brave）；视频号经元宝网页换凭证 | 无对应完整流程 | 大功能，需单独立项与安全评估 |
| **实况合成「动态照片」** | `app/motion_photo.py`（主要面向 Android 相册，按品牌写 Google/Oplus/Xiaomi/Huawei 标记） | 无 | 仅 Android 端高价值 |

## 3. 第二轮深度模块对比（`quality` / `tasks` / `subtitles` / `fragfix` / `fastdl` / `page_sniff` / `errors` / `clip` / `danmaku`）

### 本轮已落地（Batch D）
1. **错误诊断补齐（`worker.py:download_diagnostic`）**：新增 10 条高频真实故障规则——YouTube `not a bot` 风控拦截、YouTube 限流/验证码、Windows 文件占用（`WinError 32`）、磁盘空间不足（`WinError 112/39`）、无写入权限（`WinError 5`）、直播未开播/预告/已结束、`IncompleteRead` 不完整传输、`nsig` 内核需更新。
2. **YouTube `drc` 压缩音轨避让（`video_output.py:merge_audio`）**：同时存在普通音轨与 `drc` 动态范围压缩音轨时优先普通原声；只有 `drc` 时仍保留兜底。
3. **纯静态网页嗅探模块（`page_sniff.py`）**：抽取 `<video>`/`<source>`、DPlayer `data-config` 与 JSON 转义 URL（`.m3u8`/`.mp4`/`.webm`/`.flv`），主视频优先、广告/预览靠后，严格复用 `web_media.open_public` 公网守卫（无无头浏览器）。

### 记录待排期（需更深改动或真机实测）
- **HLS/DASH 多线程分片修正（`fragfix.py`）**：多线程 `.ytdl` 进度错位与 98–99% 死循环卡死保护，需结合 yt-dlp 版本升级与真实 m3u8 夹具验证。
- **多连接 CDN 测速选路（`fastdl.py:rank_urls`）**：Luma 已有 B 站镜像重排，但尚未做 1–2 秒带宽测速择优。
- **字幕中文变体优先级 & `#EXT-X-DISCONTINUITY` 分段 VTT 时间轴对齐**：适合与字幕模块专项测试一起做。
- **HLS 独立音轨缺码率时按 128 kbps 估算 & 精确剪切 ` 精确` 后缀防撞**。
- **TikTok 图集、微信视频号（元宝凭证）、无头浏览器动态嗅探**：属独立大功能，后续按需排期。

### Luma 已经做得比对标项目更强的地方（保持优势）
- **SSRF 防护更严格**：`public_network.py` 对 yt-dlp 主通道执行 A/AAAA 全公网校验 + sockaddr pin 防 DNS rebinding + 禁代理/curl_cffi 旁路，`verify_portable.py` 已内置 `SSRF loopback guard` 门禁。
- **异常退出与数据保护更严谨**：`recover_stage()` + `pendingPublish` 前置落盘 + `stageHold` 待核查保护（避免误删现场或静默重下 `(2)` 文件），并清晰展示恢复原因与时间。
- **隐私脱敏与账本校验**：`receipt_ledger` 64 位摘要键校验、`__main__._redact_stderr_text` 启动异常脱敏、视频失败 `errorText` 脱敏。
- **桌面交互克制与质量门禁**：原版简洁品牌图标、单一克制蓝系胶囊导航、固定底栏入队零位移、单回执、实窗 **0 QML 警告**。

## 4. 推荐落地批次（先解决最痛的，低风险、可独立验收）

1. **Batch A（立刻修，直接解决本次实测痛点）**：小红书 `/discovery/item/` + 移动 UA（`noteData.data.noteData`）回退 + `sns-img-bd` / `imageView2/format/jpg` 原图链路 + `rednote.com` + `sniff_ext` 魔数纠错；用用户这条真实链接 `xhslink.com/o/<已脱敏>` 验证拿到 **13 张图片 + 13 段实况**（作者 `<作者昵称已脱敏>`）并补离线单测。
2. **Batch B（高性价比平台增强）**：B 站 `opus/dynamic/cv` 图文模块 + B 站 PCDN 节点过滤重排 + `link_input` 裸 BV 号 / 代理提示 / X 敏感内容提示 / `ed2k/ftp` 说明。
3. **Batch C（体验与稳定性升级）**：抖音访客重试（`gfkadpd`/`ttwid`）+ 真原画 MP4 头尾探测 + `ffmpeg -progress` 合并/转换百分比与预计时间。
4. **Batch D（按需排期）**：TikTok 图集、快手/X/IG 边角补齐、网页资源嗅探、重打 **R7** 便携包与安装器。

## 5. 第三轮深度模块对比（`pan` / `tg` / `bilibili` / `bili_lists` / `collection` / `comments` / `login_check` / `qr_import` / `core_update` / `task_store` / `history` / `result_card`）

| 领域 | 对标 v2.9.2 关键机制 | Luma 现状（源码核实） | 建议优先级 |
| --- | --- | --- | --- |
| **B 站长效登录与续期** | `app/bilibili.py`：支持 **TV 端扫码（~180 天）** + 网页 `refresh_token` / `correspondPath` 自动续期（免 7 天掉线） | 仅网页扫码，无 TV 端长效扫码、无 `refresh_token` 自动续期 | **P1（高频痛点）** |
| **登录健康主动探测** | `app/login_check.py`：带 Cookie 只读询问站点「我是谁」（10 分钟缓存），准确区分 `未登录 / 已失效 / 无权限` | 0 主动探测（易出现「显示已登录但实际失效」） | **P1（高频痛点）** |
| **网盘错误码与提示** | `app/pan.py`：`EngineMessage(str)` 携 `.code`；夸克代理 TLS 握手中断提示；临时转存副本（「PanDL临时转存（可删除）」）清理数量提示 | 无 TLS EOF 分流提示、无临时转存副本清理提醒 | **P1（低成本高收益）** |
| **解析内核热更新** | `app/core_update.py`：PyPI 校验 SHA-256 下载配套 `yt-dlp` + `yt-dlp-ejs` wheel 至 `core_update/` 优先加载，免重打 235 MB 安装包 | `update_check.py` 无配套 wheel 热更新链路 | **P1（发版后极大省心）** |
| **B 站稍后再看 / 私密收藏** | `app/bili_lists.py`：登录后列出私密收藏夹 + `toview` 稍后再看 | `bilibili_favorites.py` 无 `toview` | **P2** |
| **Telegram 体验细节** | `app/tg.py`：`FLOOD_WAIT` 限速等待提示、`?start=` 机器人取件链接前置说明 | 0 对应提示 | **P2** |
| **评论区导出增强** | `app/comments.py`：楼中楼 + 图片 + HTML/Excel/CSV + YouTube Data API v3 可选加速 | 仅 `comment_export.py` 基础 100 条公开导出 | **P2** |
| **结果卡片图文交互** | `app/result_card.py`：缩略图条 `+N`、下拉直接选 `全部 N 张图片 + M 段实况视频 · JPG [下载]` | 基础选图可用，但首屏直觉弱于对标 | **P2** |
| **二维码导入 / 剪贴板防误报** | `app/qr_import.py`（`zxing-cpp`）、`bare=False` 防 40 位 Git SHA | **Luma 已有** `import_links.py`（含 QR）与 `clipboard_watch.py`（含 40 位保护） | **已覆盖（无需重做）** |
| **任务持久化精简** | `app/task_store.py:slim_info`（剥离 Cookie，只留选中流元数据） | **Luma 已有**精简 `video-tasks.json` + 内存隔离私有上下文（更严谨） | **已覆盖（保持优势）** |

### 推荐 Batch E（下一步高性价比组合）
1. **Batch E1（最小高收益）**：网盘 TLS EOF/临时转存清理提示 + Telegram `FLOOD_WAIT`/`?start=` 提示 + 把已写好的 `bilibili_opus.py` 与 `page_sniff.py` 接入工作台入口。
2. **Batch E2（账号体验飞跃）**：B 站 `refresh_token` 自动续期 / TV 长效扫码 + `login_check` 登录有效性只读探测。
3. **Batch E3（运维飞跃）**：`core_update`（`yt-dlp` + `yt-dlp-ejs` SHA-256 校验热更新）。

## 6. 第 4–5 轮深度对比（UI / 安全脱敏 / 单实例 / 热键 / 发布门禁 / `pan/protocol.json`）

| 领域 | 对标 v2.9.2 关键机制 | Luma 现状（源码核实） | 结论 |
| --- | --- | --- | --- |
| **安全脱敏与日志** | `app/core/redaction.py` + `app/logsafe.py`：统一脱敏入口，启动/崩溃日志写入前打码 | 脱敏逻辑分散在 `controller.py` / `video_queue.py` / `__main__.py` | **Batch E 统一为 `logsafe.py`** |
| **发布前敏感信息泄露扫描** | `tools/no_leak.py`：扫描密钥/Token/本机用户名/私人链接 | 0 对应脚本 | **Batch E 新增 `scripts/scan_leaks.py`** |
| **`pan/protocol.json` 错误码** | 明确 `login_expired`/`session_expired`/`api_required` 与 `cleanup.{pending,retained}` 字段 | `pan_engine.py` 缺 TLS 握手中断、Telegram `FLOOD_WAIT` 与 `?start=` 提示 | **Batch E 新增 `pan_friendly_error()` 辅助并接入** |
| **DPAPI 凭据 / 热键 / 单实例** | `secure_store.py`、`hotkey.py`、`single_instance.py` | **Luma 已有** DPAPI（`bilibili_login.py`/`youtube_login.py`）、`hotkey.py`、单实例 IPC | **已覆盖（保持优势）** |
| **批处理「全部设为」画质** | `results_page.py`：顶部下拉一次把所有结果设为最高/1080p/720p/仅音频 | 工作台缺对应一键批设 | **后续 UI 排期** |
| **应用自更新 / `pkg_check` / 网站隔离登录浏览器** | `app_update.py`、`pkg_check.py`、`site_login.py` | 仅 `verify_portable.py` 离线校验，缺在线更新与独立登录浏览器 | **后续发布排期** |
| **图文缩略图条 `+N` / `episode_dialog`** | `gallery_ui.py` 按需懒加载缩略图网格 + `episode_dialog.py` 跨列表切源保留勾选 | 选集/选图基础可用，视觉直觉与懒加载待继续打磨 | **后续 UI 排期** |

> 5 轮累计已完成 **40 个上游核心模块** 深度对标（全覆盖：解析、图集、视频画质、续传、嗅探、剪辑、弹幕、字幕、网盘、Telegram、B 站登录与列表、评论、热更新、脱敏、发布门禁与 `pan/protocol.json`）。

## 7. Batch F 落地状态（2026-12-23，R9 候选包）

| 模块 / 改动 | 说明与边界 | 验证状态 |
| --- | --- | --- |
| `link_downloader/login_check.py` | 14 站点登录健康只读探测（`OK/BAD/SAVED/NONE`），10 分钟 SHA-256 指纹缓存，账号名与 Cookie 脱敏，默认不发起隐式外网请求 | 离线单测通过 |
| `link_downloader/bilibili_tv_login.py` | 独立于既有 `bilibili_login.py` 的 B 站 TV 长效扫码与续期辅助；**不硬编码 appkey/appsec**，通过参数或环境变量注入，DPAPI `BTV1` 原子落盘 | 离线单测通过 |
| `link_downloader/core_update.py` | 配套 `yt-dlp` + `yt-dlp-ejs` wheel 热更新：强制 SHA-256 校验、禁 zip-slip/符号链接/可执行文件/越权目录、`versions.json` 篡改检测、`.prev` 自动回滚、重置与旧版本作废 | 离线单测通过 |
| `link_downloader/fragfix.py` | `FragState` 跨轮次分片统计（上限 `max(3, 1%)`，绝不跳首尾片，断网记 `offline`）与 `strip_id3()` 安全原子剥离 ID3v2 | 离线单测通过 |
| `link_downloader/fastdl_rank.py` | 有界并发 Range 测速排序，复用 `known` 缓存与 `web_media.open_public`，异常/取消回退原序 | 离线单测通过 |
| `link_downloader/subtitle_helpers.py` | 简中优先于 AI 中文与繁中、`orig_lang()` 音轨回退、`pick_subtitles()` 与 `#EXT-X-DISCONTINUITY` VTT→SRT 断点时间对齐 | 离线单测通过 |
| `clip_download.py` / `preview_worker.py` | `file_label/name_label` 新增可选 `precise=False` 防撞后缀；未知码率 HLS 独立音轨按 128 kbps 估算（排除无损/环绕声） | 离线单测通过 |
| `ffprog.py` | 修复最小 `yt_dlp` 替身缺少 `postprocessor` 时的 `ModuleNotFoundError` 回归（改为安全返回 `False`） | `test_bilibili_login` 全过 |

### 仍需真机 / 真实账号 / UI 或后续架构排期的事项（不离线伪造）
- 真实账号与公网下载复测（123/B 站/百度/夸克/Telegram/X、B 站 `toview` 与私密收藏夹、TV 扫码真机凭据）。
- UI 入口接线：工作台批处理「全部设为」、图文缩略图条 `+N` 懒加载、`episode_dialog` 跨列表切源保留勾选、`login_check`/`core_update`/`bilibili_opus`/`page_sniff` 可视入口与设置开关。
- 发行与环境：代码签名/SmartScreen、干净 Windows 标准用户 VM 安装、物理多屏与 GPU 合成、应用自更新在线链路、真实 `pan-engine.exe` 下磁力参数剥离。
- 既有架构债务：超大文件拆分（`controller.py`）、4 个图集模块统一抽象、进程内取消检查点。

## 8. 第 6–7 轮深挖与 Batch G 落地状态（2026-12-23，R10 候选包）

第 6–7 轮累计补读上游 40+ 个未检模块（含 `tools/test_audit_281.py` 106 KB 历史踩坑清单、`app/core/manager.py`、`app/task_files.py`、`app/render_files.py`、`app/fastfd.py`、`app/ffdl.py`、`app/proc_job.py`、`app/sniffer.py`、`pan/internal/engine/errors.go`、`pan/internal/provider/{telegram/errors,quark/transfer,torrent/layout,torrent/verified}.go`、`pan/internal/queue/{single_file,removal}.go`）。

| 模块 / 改动 | 说明与边界 | 验证状态 |
| --- | --- | --- |
| `link_downloader/logsafe.py` | 修复带前缀密钥（`auth_token`、`csrf_token`、`tv_refresh_token`、`client_secret`、`session_id`、`x_api_key`）漏脱敏；新增 `redact_url_preview()` 剥离查询与 `#fragment` | 离线单测通过 |
| `link_downloader/windows_job.py` | 新增 `background_flags()`（`ffmpeg`/`ffprobe`/`pan-engine` 降为 `BELOW_NORMAL`）、`stay_awake()`（下载防休眠）、`free_children()`（外部程序不继承冻结 DLL/Qt 路径） | 离线单测通过 |
| `link_downloader/filename_safe.py` | 新增扩展 Windows 保留名保护（`CONIN$`、`CONOUT$`、`COM¹/²/³`、`LPT¹/²/³`）、长度前缀路径编码与 32 位卷序列号比对 | 离线单测通过 |
| `link_downloader/pan_engine.py` | 新增 `is_offline_error()`（Winsock `10050/10051/10065` 与单节点超时区分）、`quark_ok()`（HTTP `200` 且 `code==0`）、HTTP `412` 刷新提示、14 条 Telegram RPC 中文映射 | 离线单测通过 |
| `link_downloader/worker.py` | Windows `file_access_retries`（`WinError 32` 退避 `0.3–5s`）与网络/分片指数退避（封顶 `10s`）；`QuietLogger` 过滤 `.part-FragN` 与 `.f<id>.<ext>` 防误判「已存在」与重试回调；接入 `check_login`/`bili_tv_status`/`core_update_status`（零密钥返回）、`luma_frag`、`luma_rank_mirrors`（opt-in）、`LUMA_CORE_UPDATE_DIR`（opt-in） | `85/85` 回归通过 |
| `link_downloader/subtitle_download.py` | 复用 `subtitle_helpers` 暴露 `pick_preferred_tracks()` 与 `fix_hls_vtt()` | 离线单测通过 |

### 明确保留在后续 UI/引擎排期中的剩余项
- `controller.py` / QML 可视入口接线（批处理「全部设为」、图文缩略图条 `+N`、`login_check`/`core_update`/`bilibili_opus`/`page_sniff` UI 入口与开关）。
- `worker.py` 双流合并让位与 `_reparse` 同作品/同画质校验、FFmpeg 片段/直播 `-progress` 秒停与 `q` 收尾。
- 真实账号、公网下载、代码签名/SmartScreen、干净 Windows VM、物理多屏与 GPU 合成。

## 9. Batch H 桌面 UI 入口接线（2026-12-23，R11 候选包）

| 模块 / 改动 | 说明与边界 | 验证状态 |
| --- | --- | --- |
| `next_ui/preview_bridge.py` | 路由 B 站图文动态/专栏（`opus`、`dynamic`、`t.bilibili.com`、`read/cv`）到 `inspect_bilibili_opus` | 离线单测通过 |
| `next_ui/controller.py` | 新增只读无网络无泄漏属性 `coreUpdateStatusText`、`biliTvStatusText`、`loginHealthStatusText` 与 `refreshRuntimeDiagnostics()` | 离线单测通过（含篡改校验异常提示） |
| `next_ui/qml/SettingsOverlay.qml` | 「引擎与本地数据状态」内新增紧凑中性状态卡 `runtimeDiagnosticsCard`（636×62）与可键盘操作「检查状态」按钮，打开设置自动刷新 | `72/72` UI 契约/动效通过，QML 0 警告 |
| `next_ui/qml/BatchBar.qml` | 复核已具备批量画质上限 `batchHeight_0/2160/1440/1080/720/480/360`，未做冗余改动 | 既有契约保持 |

### 仍保留在后续排期 / 实机边界的事项
- 真实账号与公网下载复测（123/B 站/百度/夸克/Telegram/X、TV 扫码真机凭据、真实 `pan-engine.exe` 磁力参数剥离）。
- `worker.py` 双流合并让位、`_reparse` 同作品/同画质校验、FFmpeg 片段/直播 `-progress` 秒停与 `q` 收尾、动态浏览器嗅探与图文缩略图条 `+N` 懒加载。
- 代码签名/SmartScreen、干净 Windows 标准用户 VM 安装、物理多屏与 GPU 合成。

## 10. Batch I 续拼身份、直播/片段收尾与双流合并槽位（2026-12-23，R12 候选包）

| 模块 / 改动 | 说明与边界 | 验证状态 |
| --- | --- | --- |
| `link_downloader/reparse_guard.py` | 新增纯逻辑身份守卫：`verify_reparse_identity` 比较 `vd_source_id`/`id`，拒绝短链重定向换作品后向旧 `.part` 续拼；`DouyinShare`/`strict_douyin` 核对所选流仍在 `formats` 且旧记录中的 `(width, height, vcodec, acodec, filesize)` 逐项一致。`merge_reparse_info` 保留标题/作者/ID 等文件名身份并把新 `id` 写入 `vd_source_id`；`RetireToken` 线程安全作废暂停后迟到的异步重解析结果。错误为固定中文文案，不含 URL/签名。 | 离线单测通过 |
| `link_downloader/ffdl_guard.py` | `parse_progress_fields` 解析 FFmpeg `-progress pipe:1` 的 `total_size`/`out_time_us`，忽略 `N/A`/负数；`extract_http_error` 保留 `HTTP Error 403/404/5xx` 原始状态码；`LiveStopController` 直播停流 60s 或 `request_finish()` 先发 `q`、10s 后 `kill`，有录制字节保留成品、零字节 `cancel`；非直播片段遇 `should_stop()` 立即 `cancel`。 | 离线单测通过 |
| `link_downloader/merge_slots.py` | `MergeSlotCoordinator(max_concurrent=2)`：`begin_local_merge` 先释放网络下载槽再占合并槽；`return_to_network` 先释放合并槽再 FIFO 排队申请下载槽，避免 hold-and-wait 互锁与饿死；`finish` 幂等清理；多线程压力测试不超限、不死锁。 | 离线单测通过 |
| `link_downloader/worker.py` | 最小接线：过期媒体重解析拿到新信息后先经 `reparse_guard.verify_reparse_identity` 校验，换作品/换流抛出固定 `UserError`；同作品续拼路径不变，不触碰 `inspect`/下载主流程与假 `yt_dlp` 测试替身。 | 回归通过 |
| `tests/test_upstream_parity_i.py` | 覆盖同作品通过、换作品拒绝、抖音流变化拒绝、旧记录缺字段兼容、`RetireToken` 迟到作废、`-progress` 忽略无效值、HTTP 403/404/5xx 提取、直播 60s→`send_q`→10s→`kill`、零字节取消、合并槽释放/回网/多线程压力与 `worker.py` 接线回归。 | `28/28` 通过 |

### R12 验证摘要
- 隔离产物 `.tmp/candidate-20261223-r12/out/`：ZIP `235,959,368` B / 5,811 文件 / SHA-256 `b2610506ea2436d914f61b9b9cb7e5d968472237a3effde03345b25f063bc0b6`（无 `.pyc`），`Luma-Setup.exe` `236,011,520` B / SHA-256 `a9ff997b36d7d38cae3c869d4a0ebf4ced56b506da16de87d933f2401d530e6e`（offset 10572 唯一内嵌 ZIP 逐字节匹配）。
- `scan_leaks: 0 issues`；`test_upstream_parity_i` 28 项与回归 `h/g/f`、`test_bilibili_login`、`test_entry_defaults` 全过；`verify_portable.py --expect-pan123` 全部本地检查 PASS（40.1s，exit 0，QML 0 警告，`SSRF loopback guard` PASS，AppData 1,632 项未变，唯一 BLOCKED 真实 123 账号）。
- 未验证边界：真实队列/直播进程接线、真实 FFmpeg 403/停流收尾、真实账号与公网下载、代码签名/SmartScreen、干净 Windows VM。
