# Luma 桌面版 A–E 批次收工与第二轮深度验收报告（2026-12-22）

本报告记录主对话在零新增 DS 派单模式下完成的两轮工作（含 A–E 核心修复、千集选集真虚拟化、工作台内嵌图集懒加载与大图预览、批量勾选撤销、全仓 163 个测试模块扫描及第二轮最终隔离候选便携包）。`#45`（干净 Windows VM 与真实账号）保持暂停；所有旧包（2305、`build/luma-v2-verified/`、`build/luma-home-verified/`、`build/c38/`）与真实用户数据均未覆盖。

## 1. 最终候选便携包（Round 2，仅隔离测试产物）

| 项目 | 数值 |
| --- | --- |
| 路径 | `.tmp/candidate-20261222-r2/out/LumaDownloader-0.0.0-win64-portable.zip` |
| 大小 | `235,878,279` 字节 |
| 文件数 | `5,792`（含 `OutputConfirmOverlay.qml`、`gallery_preview.py` 与 `extension/`） |
| SHA-256 | `173a2b3f4484f07c4b4ef3f70792ba0f44b990b02d0ff91317035f7d5272655d` |
| 版本标记 | `0.0.0 / preview / 未签名测试版`（`SOURCE_DATE_EPOCH=1797868800`） |
| 解压路径验证 | 中文+空格目录，最长路径 `200` 字符（< 260），`5,791` 项 `SHA256SUMS.txt` 全匹配 |
| `verify_portable --expect-pan123` | **exit 0**（27 PASS / 0 FAIL / 1 BLOCKED 真实 123 账号；49.9s） |
| 包内专项复测 | 包内 CPython `3.12.16` `-B` 导入包内 `link_downloader` 实跑 `test_output_confirmation_parity` + `test_batch_b_details_gallery` + `test_batch_b_gallery_preview_and_undo`：**25/25 OK**（0.337s） |
| 真实 AppData 元数据 | `1,131` 项路径/大小/修改时间未变；解压包前后文件集合未污染 |

## 2. 本轮新增完成内容

### A · 输出确认与执行统一（第一轮已完成并保留）
- `link_downloader/output_plan.py`：补齐 `download_original_audio`（`.m4a/.opus/.mp3/.flac/.ogg/.mka`）与 `download_danmaku`（`.xml/.ass`）扩展名。
- `link_downloader/next_ui/batch_parity.py`：修复 A1–A4（原音轨操作/音轨 ID、字幕轨道透传、片段范围透传、逐项体积/未知不写 0/空间不足阻断、`displayNames` 标注「格式待定」）。
- `link_downloader/video_queue.py`：修复 `enqueue_outputs` 中途失败时 `_prepared_private` 泄漏、`save()` 异常回滚与 `"output"` 启动参数透传。
- `controller.py` + `OutputConfirmOverlay.qml` + `InspectorPod.qml` + `Main.qml` + `LinkButton.qml`：一次性令牌防双击、快照失效重验、多选保护、Esc 层级与拉伸按钮居中。

### B · 工作台内嵌图集预览 + 详情串条修复（第二轮真补齐）
- 新增 `link_downloader/next_ui/gallery_preview.py`（`GalleryPreviewBridge`）：复用 `gallery_worker.py`，仅接收解码像素（无原始 URL/提取码），按可见范围懒加载并跳过音频与已缓存项；坏图/超时支持重试；切帖/取消/退出立即递增 `revision`、终止进程并丢弃迟到响应。
- 更新 `GalleryParity.qml` 与 `Main.qml`：加入横向懒加载缩略图条 + 大图 lightbox 覆盖层（明确「仅预览，不改变勾选」），Esc 优先关闭预览层；移除旧的「请使用经典版」提示。
- 详情面板：修复切换条目 `details` 缓存串条（保留显式 `mediaDetails(other)` 契约），补 `saveMediaPreview` 失败提示，`saveDirectory` 变更自动重算 `galleryPlan`。
- `scripts/verify_portable.py` 同步纳入 `gallery_preview.py` 与 `OutputConfirmOverlay.qml`（26 项必需文件检查全过）。

### C · 经典版对照与全仓回归
- **L-40（PikPak）**：`pan_engine` 在双端均支持匿名分享打开（`test_pikpak_download` 5/5 OK），官方 CLI 只读预览（`pikpak_preview.py`）仍为经典版独有入口。
- **L-42（清封面缓存）与 L-43（重关联确认）**：已实核在 `TimeFilmArchive.qml` + `controller.py` 接线。
- **全仓 163 个 `test_*.py` 扫描**（`.tmp/full-regression-20261222.txt`）：
  - 初跑 **157 OK**，发现 5 个失败模块（外加 1 个无用例辅助模块 `test_parity127_batch_support.py`）；
  - 修复两处真实回归：① `controller.py:2600` 变量名笔误 `items` → `raw_items`（同时修复 `test_next_ui_contracts`、`test_next_ui_integration`、`test_parser_workbench`、`test_site_media`）；② `_set_selection` 在 `focusItemKey/title/durationMs/coverKey` 变化时走完整 `update_entry`（修复 `test_parity127_e2e_fixed` 主卡时长徽章随焦点集切换）；
  - 复跑 5 模块全部转绿（`contracts` 44/44、`integration` 30/30、`parser_workbench` 15/15、`site_media` 9/9、`e2e_fixed` 7/7）→ **162/162 可执行测试模块全部通过**（仅 `test_m6_media.py` 与 `test_web_media.py` 各含 1 项 POSIX 专用跳过）。

### D · 千集虚拟化、撤销、150% DPI 与队列基准
- 新增 `EpisodeListModel(QAbstractListModel)`（`models.py`）并接入 `EpisodePicker.qml` 与 `controller.py`；修复 `qualityHeight == -1`（自动最佳）时每次点击误触发 `qualityReset` 的潜藏 bug。
- 落地**批量选集撤销**（`undoEpisodeSelection`，仅撤销本地选择，跳过已入队/失效项并提示）与**一键「查看隐藏已选」**。
- **选集基准**（2 预热 + 30 正式，离屏渲染，0 QML 警告）：

| 规模 | 场景 | 首轮优化前 | 第二轮优化后（固定焦点） |
| --- | --- | --- | --- |
| 60 集 | 平铺 / 分组 | 24.65 ms / 21.07 ms | **9.63 ms / 6.81 ms**（P95 12.05 / 11.81 ms） |
| 200 集 | 平铺 / 分组 | 46.25 ms / 44.78 ms | **8.38 ms / 8.35 ms**（P95 11.82 / 12.59 ms） |
| 1,000 集 | 平铺（全 ready） | 195.31 ms / P95 225.24 ms | **12.46 ms / P95 15.84 ms** |
| 1,000 集 | 分组（全 ready） | 170.62 ms / P95 196.98 ms | **12.41 ms / P95 15.60 ms** |
| 1,000 集 | 分组（常态 unknown） | 115.31 ms / P95 130.19 ms | **12.33 ms / P95 16.14 ms** |

> 补充：引入 `focus_changed` 主卡跟随保护后，每两次点击交替切换焦点的极端压力场景中位数为 **57.58 ms / P95 92.24 ms**（0 警告），主卡标题/时长/封面保持严格一致。

- **队列模型基准**（`DownloadQueueModel`，2 预热 + 30 正式）：
  - 100 条：`update_task` **0.101 ms**（P95 0.265 ms），`load_tasks` **1.177 ms**
  - 500 条：`update_task` **0.376 ms**（P95 0.479 ms），`load_tasks` **6.119 ms**
  - 1,000 条：`update_task` **0.737 ms**（P95 0.912 ms），`load_tasks` **12.136 ms**
- **150% DPI 离屏截图**（`.tmp/round2-qml-150/`）：`episode_picker_undo_150.png`、`gallery_thumbs_150.png` 均 **0 QML 警告**，撤销按钮与选集网格排版清晰。

## 3. 阶段 1 实机冒烟修复 & 阶段 2 打磨（Round 3 候选包）

### R3 隔离候选便携包（仅测试产物，未覆盖 R2 及 `build/`）
| 项目 | 数值 |
| --- | --- |
| 路径 | `.tmp/candidate-20261222-r3/out/LumaDownloader-0.0.0-win64-portable.zip` |
| 大小 / 文件数 | `235,880,880` 字节 / `5,793` 文件（新增 `RoundedImage.qml`） |
| SHA-256 | `ef8761b5b8dd492df316cfe7cadce063501d440367232e642835ab9d1b14f6c8` |
| `verify_portable --expect-pan123` | **exit 0**（27 PASS / 0 FAIL / 1 BLOCKED 真实 123 账号；38.8s；最长路径 200 字符；5,792 项 SHA-256 全匹配；QML 警告 0；真实 AppData 1,175 项未变） |
| 回归验证 | `test_xiaohongshu_real_bugs` + `test_batch_b_*` + `test_site_media`（21/21 OK）；`test_next_ui_contracts` + `test_next_ui_integration` + `test_parity127_batch` + `test_parity127_e2e_fixed`（89/89 OK）；`compileall` exit 0 |

### 阶段 1 实机修复（负责人真链验收通过）
- **小红书短链解析 3 项叠加缺陷 + 1 项兜底标题**：
  - `web_media.py` / `domestic_short_links.py`：小红书短链命中笔记页即停（避免误跳 `/login`）；若直接跳 `/login` 返回明确 `LOGIN_REQUIRED`。
  - `xiaohongshu_gallery.py`：放宽分享参数上限至 `32` 对 / `1024` 字符（仍仅保留白名单字段）；仅对已验证 `xhscdn` 域名允许 `http://` 并强制升级 `https://`。
  - `controller.py`：未解析失败标题由「视频」改为「作品」。
  - 真实链接 `https://xhslink.com/o/<已脱敏>` 实机解析出 5 张图片并完整落盘（192–382 KB）。
- **图集封面与圆角视觉打磨**：
  - `gallery_preview.py` / `controller.py`：新增 `request_cover` / `coverUpdated`，图集就绪自动拉取 1024px 高清首帧封面，角标改为「图文 · 平台名」。
  - `PosterStage.qml`：缩略图栏移至 `BatchBar` 上方，点击主封面同样打开预览大图（不改变勾选）。
  - `GalleryParity.qml`：缩略图 `MouseArea` 增设 `z: 2`、`preventStealing: true`。
  - 新增 `RoundedImage.qml`（RHI `MultiEffect` 抗锯齿圆角遮罩 + 软件模式优雅回退），应用于主封面（18px）、缩略图（10px）、灯箱大图（14px 贴合实际画幅）；同步纳入 `scripts/verify_portable.py`。
  - `BatchBar.qml`：单条图集默认切至「图集补下」并隐藏「直播定时录制时长」。
- **差距项复核**：确认 L-33（队列来源筛选）、L-35（网盘恢复面板）、L-36（诊断展开与复制脱敏诊断）、L-41（网盘提交前冲突/空间校验）均已在工作台接线。

## 4. 阶段 3 真实账号最小验收 & 阶段 5 发行门禁与 R4 安装器

### 阶段 3 实机/真实账号验证（开源安全小样本，未执行任何可执行文件，零敏感信息打印）
| 平台 | 样本 | 结果 | 关键证据 |
| --- | --- | --- | --- |
| B 站（Item 122） | `BV1GJ411x7h7` | 通过 | 登录态消除匿名提示；360P–1080P H.264/AAC 分档、3 档多码率 AAC 与 1080P 高码率锁；原音轨 `30216` `1,160,645` B（AAC 42.9 kbps / 212.39s）、MP3 `6,907,685` B（MP3 260 kbps / 212.31s） |
| 小红书 | `xhslink.com/o/<已脱敏>` | 通过 | 负责人实机确认圆角高清主封面、5 张首屏缩略图与大图灯箱，5 图落盘（192–382 KB） |
| 夸克网盘 | `Umi-OCR` 多语言包（50.5 MB） | 通过（含断点续传） | `detect` → `openShare` → `listDir` → 47.1 MB 中断 → 重启引擎 `resume` 至 `52,938,554` B；`7z` 魔数 `377abcaf271c`，SHA-256 `709c867a610346217fc19a2251ead2a27d9dd0cf25e26ce05af007dbfc492974` |
| 百度网盘 | 同款 `Umi-OCR` 多语言包 | 链路/传输/暂停通过 | 稳定写入 `4,194,304` B（~175 KiB/s 免费限速）后干净暂停；**顺带发现并修复间歇休眠闪 `0 B/s`**：`DownloadQueueModel` 保留前锚点 + 12s 滚动窗口（真停流 >8s 归零），真实 20s 采样 4 次 `raw=0.0` → `ZEROS_AFTER_START=0` |
| 123 云盘 | `7-Zip-26.05`（1.47 MB）+ 旧链接 | 链路/错误码通过 | 过期报 `5104`；有效分享打通 `detect`/`openShare`/`addShareTasks`，流量耗尽报 `5113`；**修复终态 `5113` 文案被中间态覆盖及 `QueueIsland.qml` 失败态误显「继续」按钮**（改为红色 `errorText` + 「重试」`retryTask`） |

### R4 最终隔离候选便携包与安装器（阶段 5，未覆盖 `build/` 旧包）
| 项目 | 数值 |
| --- | --- |
| 便携包 | `.tmp/candidate-20261222-r4/out/LumaDownloader-0.0.0-win64-portable.zip`（`235,881,811` B，5,793 文件，SHA-256 `e160ed736617f1b2aa60deeed6682e65976685a0905a563308518b6ac770c837`） |
| 安装器 | `.tmp/candidate-20261222-r4/out/Luma-Setup.exe`（`235,933,696` B，SHA-256 `cc4364817657013799d095705a8ab590d8bd211092f4990c025de478ebb9c137`，`.bundle.sha256.txt` 一致，offset `10572` 内嵌 ZIP 逐字节唯一匹配） |
| 发行门禁 | `compileall` exit 0；`release_meta preflight` 0 错误（19 锁定依赖/2 归档/11 工具）；`scripts/check.py` 10/10 OK；`verify_portable --expect-pan123` exit 0（27 PASS / 0 FAIL / 1 BLOCKED 真实 123 账号，38.0s，最长路径 200 字符，5,792 项 SHA-256 全匹配，QML 0 警告，真实 AppData 1,175 项未变） |
| 源码与回归 | `test_queue_speed_and_5113` 2/2、`test_next_ui_contracts` 44/44、`test_pan123` 30/30、`QueueIsland` QML 0 警告 |

## 5. 阶段 4 体验升级与 R5 最终隔离候选包（2026-12-22）

### 落地内容
- **常用下载方案**（`controller.py` + `InspectorPod.qml`）：提供 `日常观看`、`通勤 MP3`、`课程收藏`、`原画收藏` 4 项一键预设，复用 `updateParams` 校验与持久化链路。
- **队列「需处理」筛选 + 平台限速提示**（`models.py` + `QueueWorkspace.qml` + `TransferRow.qml` + `ui_next_poc/models.py`）：新增 `attention` 筛选（汇总失败、暂停与需人工恢复任务）与 `throttledHint` 角色（网盘连续 ≥6s 处于 `0 < 速度 ≤ 260 KiB/s` 时标注「平台限速 · 可后台运行」）。
- **智能补下提示**（`controller.py` + `PosterStage.qml`）：只读核对 `history` 本地现存成品，主卡展示已有文件类别与数量并支持一键跳转历史（无原始 URL 暴露）。
- **安静批量通知**（`Main.qml`）：相同 `warning`/`error` 提示在 4 秒内自动合并显示 `（×N）`。

### R5 最终隔离便携包与安装器
| 项目 | 数值 |
| --- | --- |
| 便携包 | `.tmp/candidate-20261222-r5/out/LumaDownloader-0.0.0-win64-portable.zip`（`235,883,729` B，5,793 文件，SHA-256 `375d2d0ad980afc88fbd16dd959d84ca2f101b737c0a39c94eceb4da8b83ae65`） |
| 安装器 | `.tmp/candidate-20261222-r5/out/Luma-Setup.exe`（`235,935,744` B，SHA-256 `0a86da2cd91cecd8c3c195d635a454db15470dc1f4198c0a1e6c3741d3da9190`，offset `10572` 内嵌 ZIP 逐字节唯一匹配） |
| 验收 | `verify_portable --expect-pan123` exit 0（27 PASS / 0 FAIL / 1 BLOCKED，38.9s，QML 0 警告，真实 AppData 1,175 项未变）；源码回归 78/78 OK；`compileall` exit 0 |
| `#45` 干净 VM | 本机无 Sandbox / Hyper-V / Windows ISO，VMware 目录仅有 ~10 MB 空盘壳；负责人决定不再搭建干净 VM，`#45` 已诚实标为 Canceled（未执行，仍作边界记录） |

## 6. 仍未验 / 后续边界

- **按 `#45` 保持暂停**：真实站点与账号公网下载、真实 123 账号、干净 Windows 标准用户 VM 安装升级回退、代码签名与 SmartScreen、物理满盘/断电/ACL。
- **未在本轮做的项**：未重打 `Luma-Setup.exe` 安装器；未做 5 人真人观察与上游 v2.9.2 同机实跑；P2/P3 创意项（常用下载方案、跨次智能补下、安静批量通知、命令搜索）与 PikPak 官方 CLI 只读预览工作台入口仍待后续评估排期。
