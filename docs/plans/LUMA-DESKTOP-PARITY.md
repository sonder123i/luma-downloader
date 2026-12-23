# Luma Windows 桌面全量对照矩阵 · 经典版 → 工作台（替代实施蓝图）

- 组名：经典版全量对照（task `task_86e78711f77f`，Dispatch `ctx_987f1826a4f4`）
- 日期：2026-12-21；工作目录 `.`、Windows 11 Pro for Workstations、`.venv` Python 3.12.16 / PySide6 6.12.0
- 模型档位：CodeBuddy Chat 显示 `Deepseek-V4.1 · routing group`（`models.json` 名称一致）；`settings.json` `reasoningEffort="high"`，`models.json` `defaultEffort="xhigh"` 但当前会话显式覆盖为 **High**（非 On default）
- 职责边界：本组只新增本文档（`docs/plans/LUMA-DESKTOP-PARITY.md`）与本组临时目录 `.\.tmp/parity127/经典版全量对照/` 下的报告/探针/证据；**未改**任何源码、测试、经典版、配置、已有文档或便携包
- 结论性质：这是对照矩阵与实施顺序，不是完成/放行声明。并行代码正在修改，本文所有“工作台现状”均以 2026-12-21 12:10–13:02（+08:00）快照为准；在改项一律不计为通过

## 0. 结论摘要

**替代判断**：新版工作台已覆盖四条主路由、统一混合输入、网盘文件浏览/搜索/提交回执、队列与历史资源库的主体，且比经典版多了订阅、工具箱、资源库指纹、回执持久化等。但按“Windows Luma 新版完整替代经典版”的目标，当前快照仍有明确的**功能性阻断点**；它们不是界面风格问题，而是经典版能做、工作台没有入口或后端不生效：

1. **关窗即退出并取消运行中任务**（L-01/L-02/L-03）：经典版默认收进托盘继续下载并在完成时通知；工作台无托盘、无关闭拦截，关闭窗口→`aboutToQuit`→`ctrl.shutdown()`→`video_queue.shutdown()` 取消活跃 worker、停止引擎。长任务用户会直接丢任务。
2. **设置中心缺一整套桌面与下载设置**（L-04/L-05/L-08）：经典版设置中心 10 个键中的目录、视频独立目录、单视频默认输出、跟随系统主题、最小化托盘、完成通知、全局快捷键在设置浮层中没有入口；其中 `video_default_output=audio` **实测**被工作台忽略（仍为 `video`）。
3. **附件随视频完全未接线**（L-13/F-02）：`withCover/withSubtitle/withDanmaku/embedSubtitle/danmakuArea` 只在 `_default_params` 声明，`enqueueEntry` 不读、QML 无控件，工作台无法一次产出“视频+封面+字幕+弹幕+内嵌 MKV”。
4. **键盘动作大面积缺失**（L-09/F-04，**实测**）：`handleKey` 对 Space/Up/Down/Left/Right/Return/Enter/Tab 全返回 `False`，`EpisodePicker.qml` 无 `Keys`/`activeFocus` 逻辑；键盘用户无法勾选、移动、回车入队。
5. **批量与高级输出能力缺口**（L-15/L-19–L-28）：选集筛选/范围/反选、批量画质上限 UI、B 站批量设置、图集批量补下、展开分 P、批量命名与“全部加入队列”语义、图集缩略图/实况/X 动图、视频/媒体详情、自定义输出确认（名称/空间/原子入队）均无工作台路径。
6. **普通网页媒体识别入口缺失**（L-12）：经典版有显式“识别网页媒体”按钮可扫描普通公开页声明的音视频；工作台只对视频号页自动走 `inspect_web_media`，或微信/微博等社交页在普通 inspect 失败后回退，其他普通页无法触发。
7. **两处已在改但不得计为通过的主流程**：网盘磁力/BT、`saveSettings` 结构、视频/网盘目录覆盖（L-37/L-38/L-39/H1/H2/M2，网盘组在改，仅新增了尚未接线的 `next_ui/pan_parity.py`）；主卡与勾选集同步、音频模式、未登录提示（L-16/L-29/L-30，媒体组已立基线但源码快照未变）。
8. **上游 v2.9.2 对标**（U-01–U-05）：更新检查/内核通道、帮助与日志、右键菜单、B 站动态与专栏图文、后处理进度/精确剪切/HDR 等仍是官方文档有而 Luma 未实现或不一致的部分；它们多数不是“经典版有”，需与经典替换分开排期。

**未被前两个实施组覆盖的缺口**（任务文本逐项对照后的结论）：

- 媒体组（独占 `controller.py`、`PosterStage.qml`、选集/媒体输出专属 QML，可新增 `media_parity*.py`）：覆盖 L-16 主卡同步、L-17 弹幕、L-18 禁用模式校验、L-29 音频/视频可见性与粘滞、L-30 未登录档位提示、L-31 保存封面语义；对 L-13 仅要求“为后续附带附件列接口”。
- 网盘组（只改 `pan_parity*.py` 与网盘独占 QML，不改 `controller.py`/共享 QML/经典版）：覆盖 L-37 磁力/BT 分派、L-38 `saveSettings` 封装、L-39 视频/网盘目录、L-34 调度参数读取与回写（模块与 patch 待接线）。
- **两组都未覆盖**：L-01–L-12（桌面/托盘/通知/热键/设置中心/引导/关于/系统主题/键盘/补充快捷键/拖放二维码/普通网页媒体）、L-13 的落地实现、L-14 参数持久化、L-15 选集筛选、L-19–L-28（批量、命名、图集呈现、详情大图、输出确认、空间预检、直播预设）、L-33/L-35/L-36（队列来源筛选、网盘恢复、诊断展开）、L-40–L-43（PikPak、网盘提交冲突/空间、历史两项）、U-01–U-05。

---

## 1. 对标对象核实（官方公开资料，2026-12-21 访问）

- **官方全名**：**链接解析下载器**（仓库 README 标题；Windows/Android；开发者为 **MoyerZhang-Claude**）。来源：`https://github.com/MoyerZhang-Claude/link-downloader/blob/v2.9.2/README.md`、`.../releases/tag/v2.9.2`。
- **版本**：**v2.9.2**（GitHub Release 标题「v2.9.2：B站 图文能下载，安卓转 MP4 快很多并修好长视频只剩前一部分，合并转换显示预计时间」，标签对应提交 **`3347acc56c25b237f0263e81448e91c920afc4c8`**，显示日期 19 Dec；页面标注 Latest）。仓库还提供 v2.9.1、v2.7.0（本项目早期基准）等标签。来源同上。
- **许可与分发**：README 声明代码采用 **GPL-3.0**（`LICENSE`，Copyright (C) 2026 MoyerZhang-Claude）；第三方组件列出 yt-dlp（Unlicense）、PySide6/Qt（LGPL-3.0）、anacrolix/torrent（MPL-2.0）、FFmpeg（GPL-3.0 仅电脑版随包）、Chaquopy（MIT）。Windows 产物 `LinkDownloader-2.9.2-windows-setup.exe`（推荐）与 `LinkDownloader-2.9.2-windows.zip`（免安装，解压整夹运行 `LinkDownloader.exe`）；官方镜像 `dl.moyerzhang.com`；Windows 版未使用代码签名证书，官方提示核对 SHA-256。来源：Release 页与 README。
- **官方文档入口**：README 指向 `使用文档/功能说明.md`、`使用文档/新手帮助.md`、`使用文档/开发说明.md`；v2.9.2 的 `功能说明.md` 是第 4 节 U 项的依据。
- **项目内已有引用**（沿用，不重复推断）：`ROADMAP.md`（v2.7.0 基准 `fb5fca2`；§6 末 Item 122 对标 v2.9.2 B 站画质/音频）；`docs/WINDOWS-REVIEW-2026-12-19.md:8`（v2.9.2 与 `3347acc`、GPL-3.0 提示）；`docs/NEXT.md:6`；`docs/WINDOWS-CORE-2026-12-19.md:3`。`docs/UPSTREAM.md` 不存在（KNOWN-ISSUES 已记录），本文不补建。
- **证据级别说明**：官方资料只证明“对方文档如此声明”，**没有**运行对方安装包，也没有同机同链接同账号对测；相关行标“文档/未取证”。Luma 自身版本为 `0.0.0 / preview / 未签名测试版`（`brand.py`），与上游版本无关。

---

## 2. 基线与快照（并行修改中）

### 2.1 快照

- 起始快照时间：**2026-12-21 12:10:37（+08:00）**；`snapshot_start.sha256` 保存了 40 个文件的 SHA-256：`link_downloader/{link_page.py,__main__.py,download_queue.py,history_page.py,settings_page.py,settings.py,pan_page.py}`、`next_ui/{controller.py,app.py,models.py,preview_bridge.py,accounts.py}`、`next_ui/qml/*.qml`（30 个）。
- 结束核对时间：**2026-12-21 13:02:01（+08:00）**，`sha256sum -c snapshot_start.sha256` **全部 OK**：`controller.py` 仍为 02:03 版本、`PosterStage.qml` 仍为 12-20 13:33 版本、`next_ui/app.py` 仍为 12-20 05:31 版本。
- 并行变化（不计入现状）：**12:56** 出现新文件 `link_downloader/next_ui/pan_parity.py`（47,849 字节，sha256 `3457256…`），**未被任何现有源码引用**（`controller.py` 未变）；**13:21** 出现 `link_downloader/next_ui/media_parity.py`（13,759 字节），同样未被引用（`controller.py` 仍为 02:03 版本）；**13:14** 出现 `tests/parity127_fixtures/`。`snapshot_start.sha256` 在 13:25 复核仍全部 OK；`.tmp/parity127/媒体模式与跨集一致性/baseline/` 仅有 `controller.py/PosterStage.qml/EpisodePicker.qml/InspectorPod.qml` 基线拷贝与 `SHA256SUMS.txt`；`.tmp/parity127/网盘协议与路径修复/logs/` 有引擎协议探测 JSON；`.tmp/parity127/独立成品验收套件/` 有环境探针目录。因此本文对这两组的判断均为“**进行中，未接线/未验收**”，不是通过。
- 快照文件 / 探针 / 日志均在本组目录 `.\.tmp/parity127/经典版全量对照/`。

### 2.2 本组已执行命令与结果

| # | 命令（工作目录 `.`） | 结果 | 证据 |
|---|---|---|---|
| 1 | `./.venv/Scripts/python.exe -B .tmp/parity127/经典版全量对照/scan_parity.py` | 完成；`next_ui` 源码/QML 44 个（扫描时点）；经典中文文案 1086 条、其中 951 条在 `next_ui` 全量字面量中未出现（**粗筛，仅作线索，不等于功能缺失**） | `evidence_static.json` |
| 2 | `QT_QPA_PLATFORM=offscreen PYTHONPATH=.\tests ./.venv/Scripts/python.exe -B -m unittest -q test_next_ui_contracts test_next_ui_integration` | **Ran 72 tests in 9.934s，OK，rc=0** | `baseline_next_ui.log` |
| 3 | `QT_QPA_PLATFORM=offscreen PYTHONPATH=.\tests ./.venv/Scripts/python.exe -B -m unittest -q test_next_ui_motion` | **Ran 17 tests in 8.287s，OK，rc=0** | `baseline_motion.log` |
| 4 | `QT_QPA_PLATFORM=offscreen ./.venv/Scripts/python.exe -B .tmp/parity127/经典版全量对照/probe_settings_keys.py`（`HOME/USERPROFILE/APPDATA/LOCALAPPDATA/TEMP/TMP/XDG_*` 指向本组 `work/`，`QStandardPaths.setTestModeEnabled(True)`，`start_engine=False`） | 完成；见 2.3 | `evidence_settings_keys.json`、`work/` |

- 命令 2 首次执行漏设 `PYTHONPATH=tests`，报 `ModuleNotFoundError: test_next_ui_motion` 3 errors（runner 环境问题，非产品失败）；补 `PYTHONPATH` 后通过。日志文件被第二次运行覆盖，此处如实记录。
- 基线用例全部为**既有测试**（`test_next_ui_contracts/integration/motion`），只证明当前工作台既有契约不回归，不能替代下表的人工/新增验收；本组未改测试、未新增测试。

### 2.3 实测证据（`probe_settings_keys.py` / `evidence_settings_keys.json`）

隔离目录、无网络、无引擎、无账号；用真实 `SettingsStore` + `VideoQueue` + `HistoryBridge` + `RealStageController`：

- `standard_paths_test_mode`：`AppDataLocation = .\.tmp/parity127/经典版全量对照/work/home/AppData/Roaming/qttest/python`，`DownloadLocation = .../work/home/Downloads`（隔离生效）。
- `settings_consumed`：`settings.json` 预置 `video_default_output="audio"`，新控制器 `params.outputMode` 仍 **`video`**；预置 `theme="system"`，`themeTier` 初始 `day`。
- `controller_has_desktop_api`：`setMinimizeToTray=False`、`setNotifyOnComplete=False`、`setHotkey=False`、`showAbout=False`、`openOnboarding=False`；`clearCoverCache/openPanRecovery/retryFailedTasks/toggleBatch/relinkTask` 存在（但 QML 绑定情况见矩阵）。
- `theme_tiers_accepted`：`setThemeTier("system")→"day"`、`("light")→"day"`、`("dark")→"day"`（均被忽略不改状态），`("night")→"night"`、`("day")→"day"`、`("contrast")→"contrast"` 生效；即工作台只接受三档，`settings.json` 的 `system/light/dark` 语义不能回写。
- `handle_key`：`Space/Up/Down/Left/Right/Return/Enter/Tab` 全部 **`False`**；`Escape=True`。
- 持久化：`updateParams({heightLimit:720, withCover:true, namingTemplate:"{title}", conflict:"skip", skipExisting:true})` 均返回 `True` 且内存生效；写盘后的 `settings.json` 仍只有原本 10 个键（无参数写入）；同一数据目录**新建控制器**后：`heightLimit=0, withCover=false, namingTemplate="", conflict="rename", skipExisting=false`（全部回默认）。`video_default_output` 也不影响 `outputMode`。
- 边界：该探针未加载 QML、未启动引擎、未联网；仅覆盖设置读取、主题档位、键盘分派、参数持久化。UI 可见性以源码与审计126证据为准。

### 2.4 本组执行副作用与环境隔离（已处理）

- 命令 2/3 使用既有测试自建的 `tempfile.TemporaryDirectory()`（位于进程默认 TEMP，`%TEMP%`，退出自动清理）；期间 Qt 为默认 `LinkDownloadDesktop` 应用名在真实 `%LOCALAPPDATA%\LinkDownloadDesktop\cache\qtpipelinecache-x86_64-little_endian-llp64` 生成了 D3D 管道缓存目录（12:36:20）。**已将本次新建的该缓存目录删除**（其父 `cache/` 目录 mtime 因删除更新到 12:44）；`history.sqlite3`、`video-tasks.json`、`settings.json`、`bilibili_session.bin`、`pan/`、`diagnostics/` 的时间戳均保持 09:07–09:31 未变；`Downloads` 最新仍为 09:08 与 11:53 既有文件。
- 命令 4 已把进程用户目录、AppData、TEMP、XDG 缓存全部指向本组 `work/` 并启用 Qt 测试路径；运行后核对真实 AppData 没有新增文件。
- 未启动可见桌面窗口，未读取真实账号/历史/任务/下载，未互网下载，未改便携包与经典版。
- 后续若继续跑 `test_next_ui_*`，应按本组要求加 `TEMP/TMP` 重定向或仅运行本组 `work/` 内探针，避免再次触碰真实缓存目录。

---

## 3. 入口总览（经典版 → 工作台）

| 经典版（`Luma-Classic.cmd` → `--classic`） | 代码 | 工作台（`Luma.cmd` → `--next-ui`，默认） | 对照结论 |
|---|---|---|---|
| 五页：统一入口 / 视频下载 / 网盘下载 / 下载队列 / 历史记录（`pages` `__main__.py:52-58`，`Ctrl+1..5` `:164-168`） | 独立 `QTabWidget`，每页一个 QWidget | 四路由：工作台 / 网盘 / 队列 / 历史（`Main.qml:163-205`；`Ctrl+1..4`/`Ctrl+L`/`Ctrl+F`/`Ctrl+I`/`Ctrl+Enter`/`Ctrl+,` `controller.py:151-156,3241-3298`） | 5→4 是合并“视频下载”到“工作台”的设计；不是缺口。但该页的独立默认输出等设置语义需保留（L-05） |
| 侧栏：折叠/主题切换/设置/版本标签（`ui/components.py:180-270`，`__main__.py:92-95,161-163`） | QToolButton SideBar | 顶栏：品牌 / 四路由 / 下载选项 / 设置 / 账号（`Main.qml:126-205`） | 功能等价，缺版本号展示与“跟随系统”设置（L-07/L-08） |
| 设置中心对话框（`settings_page.py:49-307`） | 独立模态 QDialog，10 项设置 + 关于/赞赏 | 设置浮层（`SettingsOverlay.qml` 240 行）：订阅、三档外观、三档视觉、引擎状态+重连、剪贴板开关、快捷键说明 | 仅保留“主题三档(缺跟随系统)/剪贴板/引擎状态/订阅”；目录、视频目录、默认输出、托盘、通知、热键、关于均缺（L-04/L-07/L-08） |
| 首次启动引导（`__main__.py:817-819`，`onboarding.py:28-98`） | 仅经典入口执行 | 无 | L-06 |
| 子对话框：B站登录、YouTube 会话、网盘扫码/验证码、Telegram、调度、网盘恢复、自定义输出确认、筛选与选集、图集预览、图集批量补下、B站批量设置、媒体详情/结果预览、关于、赞赏 | `link_page.py:4123-4138`、`pan_page.py:291-313,837-860`、`pan_dialogs.py:31-140`、`telegram_dialog.py:42-666`、`scheduler.py:5-110`、`pan_recovery.py:41-140`、`output_confirmation.py:16-190`、`episode_bridge.py:50-…`、`gallery_bridge.py:230-…`、`gallery_batch.py:102-140`、`bili_batch.py:70-125`、`ui/video_details.py:59-134`、`result_dialog.py:20-72`、`about_dialog.py:34-96` | 工作台：账号中心（B站 QR/YouTube 导入清除/频道/网盘/Telegram，`accounts.py:16-380`、`AccountCenter.qml`）、PanAuthOverlay（扫码/验证码）、内嵌 Inspector 参数、EpisodePicker 内联。**无**调度、网盘恢复、自定义输出确认、批量命名、B站/图集批量、媒体详情/大图、关于/赞赏 | 见 L-20–L-28、L-34–L-36、L-07、L-25 |
| 右键菜单 | **不存在**：全仓经典版 grep 无 `QMenu`/`contextMenu`/`QAction`；唯一 `QMenu` 是托盘菜单（`tray.py:20-29`） | **不存在**（`next_ui` 无 contextMenu/右键处理） | 不是经典替换缺口；对上游客方文档的右键菜单列为 U-03 |
| 托盘（`tray.py:11-58`） | 菜单：打开主窗口 / 设置中心 / 退出；左键/双击弹回；`closeEvent` 最小化到托盘（`__main__.py:720-730`）；完成通知（`:409-412`）；全局快捷键（`hotkey.py:77-131`，`__main__.py:336-342`） | 无任何托盘/通知/热键接线（`next_ui/app.py`、`controller.py`、QML grep 均为空）；关闭窗口退出 | **阻断** L-01/L-02/L-03 |
| 快捷键 | `Ctrl+1..5`（`__main__.py:164-168`）；`Ctrl+Return` 识别/解析、`Ctrl+I` 导入、`Ctrl+L` 聚焦输入（`link_page.py:622-628`）；历史 `Ctrl+F`/`F5`/`Ctrl+Return`（`history_page.py:192-198`）；选集 `Space/↑↓/PageUp/PageDown/Home/End`（`ui/episode_picker.py:286-312`） | `Ctrl+1..4`、`Ctrl+,`、`Ctrl+L`、`Ctrl+F`、`Ctrl+I`、`Ctrl+Return`、`Esc`、条件 `Ctrl+V`（`Main.qml:66-104`；`controller.py:3241-3298`）；`handleKey` 无 Space/方向/Return/Tab | L-09/L-10 |
| 拖放/粘贴图片 | `LinkTextEdit` 接受拖入文本/文件/图片、`Ctrl+V` 图片二维码（`link_page.py:99-153,932-963`）；`import_files` 多选（`:934-941`） | 仅“导入文件”单文件（`controller.py:3301-3338`）；无 DropArea/拖放/图片解码/二维码粘贴（静态扫描为空） | L-11 |
| 自动更新检查/帮助/日志 | 经典版也无 UI（`update_check.py` 仅离线 schema，ROADMAP 6.2 记录）；诊断标签页/导出按钮两版均无 | 同左 | 不计入经典替换；列为 U-01/U-02 |
| 数据位置/迁移 | `settings.json`/`video-tasks.json`/`history.sqlite3`/`pan/` 位于 `%LOCALAPPDATA%\LinkDownloadDesktop`（`settings.py:44-55`；`pan_engine.py:121-123`；`video_queue.py:41`；`__main__.py:131`） | 同一 `LinkDownloadDesktop` 根（`controller.py:204-209,481-489`）；`SettingsStore` 保留未知键（`settings.py:102-103,139-160`） | 共用存储不需要数据搬迁；但工作台不读多个经典键，等价于“迁移后设置失效”（L-04–L-06） |

---

## 4. 全量差异矩阵

> 证据级别：**实测** = 本组探针或审计126带日志的真实离屏/真实控制器结果；**静态** = 逐行源码核对（给出 `文件:行`，未新增运行）；**审计** = 直接引用 `.tmp/audit126/*/report.md` 的已复现结论（本组未重跑）；**在改** = 兄弟组正在处理，当前快照无改动或未接线；**未验** = 需真实站点/账号/桌面/外部资料。
> 文件路径相对 `link_downloader/`；`next_ui` 前缀省略时以 `controller.py`/`*.qml` 明确标注。

### 4.1 A · 桌面集成与设置（L-01–L-08）

| 编号 | 缺口（经典 → 工作台） | 优先级 | 依赖 | 文件归属/现状 | 验收场景与对标指标 | 证据 |
|---|---|---|---|---|---|---|
| L-01 | 经典：托盘常驻（`tray.py:20-29` 3 项菜单），`closeEvent` 在 `minimize_to_tray=true` 时 `hide()` 不中断任务（`__main__.py:716-730`）；工作台：无托盘/关闭拦截，`app.py:109-150` 无 close 处理，关窗→`aboutToQuit`→`ctrl.shutdown()`（`app.py:124`）→`video_queue.shutdown()`（`video_queue.py:1374-1387` 取消活跃 worker）。默认 `minimize_to_tray=true` 是经典默认行为。 | **P0** | 设置键 `minimize_to_tray`；`controller.py` 独占（媒体组释放后接线）；`SettingsOverlay.qml` 共享 | `next_ui/app.py`、`next_ui/controller.py`（改 `shutdown`/新增关闭策略）、`SettingsOverlay.qml`；建议新增 `next_ui/desktop_parity.py`（复用 `tray.py`）；**无组负责** | 隔离数据目录 + 桩任务运行中：点窗口关闭 → 进程不退出、托盘出现、任务仍 running 且继续推进；托盘菜单“打开主窗口/设置中心/退出”3 项均触发正确动作；托盘“退出”后才 shutdown。指标：关窗导致任务取消数=0；托盘菜单 3/3；再次打开窗口状态保持。 | 静态（快照） |
| L-02 | 经典：下载完成通知 `deliver_completion`（`__main__.py:409-412`）、任务首次完成去重（`:344-348,363-407`），网盘仅本次会话入 completed 才提醒；工作台：无通知接线，设置 `notify_on_complete` 不被读。 | P1 | 依赖 L-01 的托盘/通知对象（`tray.py:47-51`）；`controller.py` | `app.py`、`controller.py`（在 `_on_video_task_changed`/引擎事件处复用逻辑）、`tray.py` | 隔离目录提交本地桩任务到 completed：系统通知恰好 1 次；重启读回已完成任务不重复弹；`notify_on_complete=false` 时 0 次；网盘快照初载不弹。指标：通知 1/1/0/0，重复通知=0。 | 静态 |
| L-03 | 经典：`GlobalHotkey`（`hotkey.py:77-131`），启动时按 `hotkey_enabled/hotkey` 注册并监听 `WM_HOTKEY`（`__main__.py:336-342`），设置可编辑组合；工作台：无 `GlobalHotkey`，`controller_has_desktop_api` 无 `setHotkey`。 | P1 | L-04 设置项；`app.py` + controller 槽 | `app.py`、`controller.py`、`SettingsOverlay.qml`、`hotkey.py`（复用） | 注册成功能在窗口隐藏时唤出并置前；组合被占用时启动不失败且给出明确错误；退出/关闭热键开关时反注册成功；设置改组合后重启生效。指标：3 种情况 3/3，进程仍正常退出。 | 实测（API 缺失）+静态 |
| L-04 | 经典设置中心 10 键：`theme(system/light/dark)`、`clipboard_watch`、`minimize_to_tray`、`notify_on_complete`、`default_download_dir`、`video_download_dir`、`video_default_output(audio/cover/video)`、`hotkey_enabled`、`hotkey`、`first_run_done`（`settings.py:22-33`；`settings_page.py:82-213,270-300`）。工作台设置浮层只有：订阅、外观三档、视觉三档、引擎在线+数据目录+重连、剪贴板开关、快捷键说明（`SettingsOverlay.qml:72-233`）；无目录、无视频目录、无默认输出、无托盘、无通知、无热键编辑、无关于入口。 | **P0** | controller 需暴露设置槽/属性（媒体组释放）；`SettingsOverlay.qml` 共享；`settings.py` 只读键表 | `SettingsOverlay.qml`（+可选 `next_ui/settings_parity.py`）、`controller.py`、`views`；**无组负责** | 打开设置可见并保存：主题（跟随系统/浅/深）、默认保存目录（选择/恢复默认）、视频独立目录（选择/留空跟随）、单视频默认输出（视频/仅音频 MP3/仅封面）、剪贴板、最小化到托盘、完成通知、全局快捷键（启用+组合）；保存后 `settings.json` 对应键变化，重启读回。指标：10 键可读写率 10/10（`first_run_done` 由引导写入）；非法目录拒绝且不写盘。 | 实测（API/键读取）+静态 |
| L-05 | 经典：`link_page.default_output` 只在单视频解析完成时把输出切到 `audio/cover`（`__main__.py:141,452-453`；`link_page.py:2842-2843`）；工作台从不读 `video_default_output`（`next_ui` grep 为空），**实测**预置 `audio` 后 `params.outputMode=="video"`。 | P1 | L-04 设置项；`controller.py` 参数初始化/条目激活逻辑 | `controller.py`（读取并在单视频条目渲染 ready 时应用；批量保持视频） | 设置 `video_default_output=audio` 后在统一入口解析单条视频 → 默认输出为「仅音频」且用户可手动切回 `video`；`cover` 同理；多行/批量入队不受该偏好影响（与经典 `bulk` 相同）；切换条目回到 video。指标：单视频默认值 3/3 与经典一致，批量 0 污染。 | **实测**（`evidence_settings_keys.json`）+静态 |
| L-06 | 经典首次启动显示 `OnboardingDialog`（可跳过、不再显示），写入 `first_run_done=true`（`__main__.py:817-819`，`onboarding.py:21-98`）；工作台无引导且不写该键；静态：`next_ui` 无 `first_run_done` 读写；探针写入 `first_run_done=false` 后初始化/更新/重启不写回该键（`settings.json` 键表无新增），故先用工作台的新用户以后运行经典入口仍会被弹欢迎页。后果：先用工作台的新用户以后运行经典入口会被弹欢迎页。 | P2 | 设置键 `first_run_done`；`app.py`/QML | `next_ui/app.py`、`controller.py`、qml（引导浮层）；`onboarding` 可复用文案 | 全新隔离数据目录首次启动工作台：显示一次 3 步引导（粘贴→选保存位置→托盘），有“跳过/开始使用”与“不再显示”；写入 `first_run_done=true`；第二次启动不显示；随后 `--classic` 不重复弹。指标：首次 1 次、再次 0 次、跨入口共享 1 个标志。 | 实测（标志未写）+静态 |
| L-07 | 经典：侧栏版本标签 `版本 {VERSION} · {RELEASE_LABEL}`（`ui/components.py:234-238` 显示、`__main__.py:92-95` 传入），设置中心“关于与第三方声明”弹 `AboutDialog`（`settings_page.py:207-213,306-307`；`about_dialog.py:18-96`：5 组件许可表 + NOTICE + 赞赏入口）；工作台无版本文字、无关于/声明/赞赏（`Main.qml:126-205` 无版本；`next_ui` 无 `AboutDialog` 引用）。 | P2 | 复用 `about_dialog.py`（QWidget 对话框可在 QML 以窗口打开，或用新 QML 面板）；版本取 `brand.VERSION/RELEASE_LABEL` | `next_ui/app.py` 或 `Main.qml`、`SettingsOverlay.qml`；新增 `next_ui/about_parity.*`；**无组负责** | 工作台界面可见版本与发布标签（0.0.0 · 未签名测试版）；设置内有“关于与第三方声明”，显示组件表（PySide6/yt-dlp/FFmpeg/Deno/pan-engine）与当前版本；赞赏入口（若保留）与经典一致为自愿；关闭不改变任务。指标：组件 5/5 与 `about_dialog.COMPONENTS` 一致；版本串一致。 | 静态 |
| L-08 | 经典主题三种：跟随系统/浅色/深色（`settings_page.py:31-35,88-99`；`ui/theme.py:166-168` `resolved_mode(system)`），并有侧栏一键深浅切换（`__main__.py:161,309-317`）；工作台仅 `night/day/contrast` 三档且 `setThemeTier` 拒绝 `system/light/dark`（**实测**仅 night/day/contrast 生效，`controller.py:2966-2976`），仅在启动时用 `resolved_mode(settings.theme)` 映射 day/night（`controller.py:606-607`），不监听系统外观变化。 | P2 | L-04 设置；`controller.py` 主题属性；QML `StageTokens` | `controller.py`、`SettingsOverlay.qml`、`tokens.py/StageTokens.qml` | 设置“跟随系统”后，切换 Windows 深浅色（或模拟 `styleHints.colorSchemeChanged`）工作台跟随；设置浅/深覆盖系统并写回 `theme`；重启保持；恢复跟随系统后 `settings.json` 为 `system`。指标：system/light/dark 三态 + 运行中变化 4/4。 | **实测**（档位）+静态 |

### 4.2 B · 键盘与可访问性（L-09–L-10）

| 编号 | 缺口 | 优先级 | 依赖 | 文件归属/现状 | 验收场景与指标 | 证据 |
|---|---|---|---|---|---|---|
| L-09 | 契约 2.4（`design/next_ui/bridge_contract.md:315-329`）与设计系统 `:256` 要求 `Up/Down` 移动结果卡/列表、`Space` 勾选/切岛、`Return` 按区域主操作、`Ctrl+V` 粘贴；**实测** `handleKey` 对 `Space/Up/Down/Left/Right/Return/Enter/Tab` 全 `False`（仅 Escape 为真）；`EpisodePicker.qml:120-155` 的 delegate 无 `Keys`/焦点管理（`AbstractButton` 仅点击 `setSubItemChecked`）；经典版有 Qt 树默认键导航与选集 `Space/↑↓/PageUp/PageDown/Home/End`（`ui/episode_picker.py:286-312`）。 | **P0** | 契约需补 `Route`-级动作；`controller.py`（媒体组释放后扩展）、`EpisodePicker.qml`、`Main.qml` | `controller.py`、`next_ui/qml/{EpisodePicker,Main,PosterStage,QueueWorkspace,TimeFilmArchive,PanLibrary}.qml`（均共享/媒体组）；**跨越媒体组文件，未被完整覆盖** | 在隔离离屏真实 QML 中逐键发送 `QTest.keyClick` 并验证：结果区 ↑↓ 切换 activeEntry、Space 勾选当前/焦点子项（含多选集）、Return 入队；队列 ↑↓ 改 selectedTask、Space 暂停/继续、Delete 仅确认后移除；历史 ↑↓/Return 打开/重新解析；网盘文件 ↑↓/Space 勾选、Return 激活；`Escape` 逐层关闭且永不退出应用；所有焦点有可见环。指标：契约 2.4 列举键位回 True 且状态变化正确率 100%；0 键穿透到背景或触发意外入队。 | **实测**（`handle_key`）+审计 F-04 |
| L-10 | 经典历史页快捷键 `Ctrl+F`/`F5`/`Ctrl+Return`（`history_page.py:192-198`）；选集 `PageUp/PageDown/Home/End`（`ui/episode_picker.py:298-312`）；工作台 `F5` 未映射（`controller.py:3241-3298` 仅 Ctrl 组合与 Esc；`Main.qml:66-104` 非 Ctrl 键只在无焦点时交给 `handleKey`）。 | P2 | L-09 键盘分派表；`TimeFilmArchive.qml` 的 `focusSearch()` 已存在（`:12`） | `controller.py`、`Main.qml`、`TimeFilmArchive.qml`、`EpisodePicker.qml`；**无组负责** | 历史路由按 F5 刷新且保留搜索/筛选/分页选择；Ctrl+Return 对选中记录重新解析且不吞输入框回车；选集 PageUp/PageDown/Home/End 移动焦点并能 Space 勾选。指标：3+4 键全部生效；在搜索框内按 F5 不破坏输入。 | 静态 |

### 4.3 C · 导入、粘贴与入口识别（L-11–L-12）

| 编号 | 缺口 | 优先级 | 依赖 | 文件归属/现状 | 验收场景与指标 | 证据 |
|---|---|---|---|---|---|---|
| L-11 | 经典 `LinkTextEdit`（`link_page.py:99-153`）与 `import_files`/`accept_image`/`accept_drop`（`:932-980`）：支持拖入文本、多个本地文件/二维码图片、`.torrent`，`Ctrl+V` 剪贴板图片自动识别二维码；工作台仅 `importFromFile` 单文件（`controller.py:3301-3344`）；`next_ui` 静态扫描无 DropArea/拖放事件/图片二维码解析；`Ctrl+V` 仅在欢迎态空输入聚焦时粘贴文本（`Main.qml:70-76`，`CommandDock.qml:23-26`）。 | P1 | 复用 `import_links.real_qr`/`collect_dropped` 等既有解析；`posterRoot.pasteRequested`/`CommandDock` 前端事件需 QML 支持 | `next_ui/qml/CommandDock.qml`、`Main.qml`、`PosterStage.qml`、`controller.py`；新增 `next_ui/import_parity.py`；**无组负责** | 隔离离屏（桩）：向命令坞拖入 (a) 含多链接的 .txt，(b) 真实二维码 PNG（合成样本），(c) .torrent，(d) 多文件；按经典语义导入并提示；剪贴板仅有二维码图片时 Ctrl+V 能识别出链接且不清空已有草稿（或按设计明确提示）；导入不丢失当前草稿与已解析条目（`appendMixedText`）。指标：4 类拖入 + 1 类图片粘贴 = 5/5；失败有原因；0 次覆盖已有草稿。 | 静态 |
| L-12 | 经典：独立按钮“识别网页媒体”对所有普通公开页调用 `inspect_web_media`，非普通页给逐条原因（`link_page.py:1044-1093`，`web_page` `:1094-1131`），普通页媒体列表依次勾选入队（`:3573-3635`）；工作台 `pick_inspect_operation` 仅对 `channels_page` 返回 `inspect_web_media`（`preview_bridge.py:61-95`），或普通 `inspect` 失败且 `web_media.social_site(url)`（仅微信/微博，`web_media.py:621-634`）才回退 `force_web=True`（`preview_bridge.py:415-419`）；`triggerParseAll`/`submitMixedText` 无手动强制路径（`controller.py:1674-1687,1611-1640`）。 | P1 | `preview_bridge.py` 共享（需负责人）；`web_media` 已支持；控制器/UI 接线 | `preview_bridge.py`、`controller.py`、`PosterStage.qml` 或 `ChannelRail`/菜单（UI 入口）；**无组负责** | 模拟一个普通公开页帧（声明 1 video+1 audio，带时长/大小）粘贴到工作台：可显式“识别网页媒体”→ 列出条目、默认勾选、取消其一后入队 1 个 `download_web_media`；专用集合/短视频分享链给出“请用识别并解析”类原因；视频号页自动路径保持；实时失败有可执行原因。指标：普通页可识别率 1/1（桩帧）；不误接管网盘/专用链接；克隆行与顺序一致。 | 静态 |
| — | （复用）`importFromFile` 目前一次只能选 1 个文件（`getOpenFileName`），经典 `getOpenFileNames` 可多选（`link_page.py:933-941`）。 | P3 | 并入 L-11 | 同 L-11 | 多选 txt 合并导入顺序一致。 | 静态 |

### 4.4 D · 媒体解析、选集与输出（L-13–L-32）

| 编号 | 缺口 | 优先级 | 依赖 | 文件归属/现状 | 验收场景与指标 | 证据 |
|---|---|---|---|---|---|---|
| L-13 | **F-02 附件未接线**：工作台 `_default_params` 接受 `withCover/withSubtitle/withDanmaku/embedSubtitle/danmakuArea`（`controller.py:386-391`）但 `updateParams` 只存储（`2841-2943`），`enqueueEntry`（`2563-2779`）与 `_output_args`（`2503-2538`）从不读取；QML 无控件（静态扫描 `withCover` 等仅无命中）；经典：4 个复选框/内嵌/弹幕区域（`link_page.py:513-534,772-787`），入队时组装 `attachments`、`embed`、`area`（`:3273-3290`）并传 `expected_size`；队列原生支持子任务与内嵌（`video_queue.py:655-812`，含 `parent_id`，`:790-812`）。 | **P0** | 依赖媒体组给出的“后续附件接口”；`video_queue.enqueue` 已支持；`controller.py`（媒体组）`InspectorPod.qml` | `controller.py`、`InspectorPod.qml`（或媒体专属面板）、`PosterStage`（入口）；**当前未实现**（媒体组任务只要求“列接口”） | 单视频、有封面/字幕轨/弹幕资源：勾选附封面+附字幕(人工 zh)+内嵌字幕+附弹幕(ASS 顶部 50%) → 入队 1 父任务 `download` + 子任务 `download_cover`/`download_subtitle`/`download_danmaku` + 内嵌子任务（`embed=True,parent_id=父id`，名称含“内嵌字幕 MKV”）；父文件保留；逐项落盘与经典 4 件套一致；无对应资源时开关禁用并给原因；仅 `outputMode=video` 单视频/current 集允许；失败子任务可单独重试，主视频完成不被拖累；批量入队不误带附件（与经典 `bulk` 一致）。指标：同条件附件产物 5/5 对齐经典，0 个“接受但零效果”开关。 | 审计 F-02 + 静态 |
| L-14 | **F-03 选项不持久化**（路线图 F02 扩展，非经典原样）：**实测** `updateParams` 接受 heightLimit/withCover/namingTemplate/conflict/skipExisting 后 `settings.json` 不新增键，同数据目录新控制器全部回默认；`controller.py:626-634` 仅读 `local_transfer`，`2934-2935` 仅写它；`settings.py:22-33` 无参数白名单。经典版同样不持久这些项（只 `video_download_dir/default_download_dir/video_default_output/theme/...`），所以本项主要是把路线图“按来源记住目录与格式”落到工作台。 | P1 | 需要 `settings.py` 新增白名单键（共享文件，需协调者）或 `controller` 自身写 `workbench_params`；先在 `media_parity` 定义 schema | `settings.py` + `controller.py`（媒体组）；**未被两组覆盖**（任务仅“为后续配置接入列接口”） | 设置 输出模式/命名模板/冲突/编码/策略/画质上限/附件/弹幕区域/引擎调度 后关闭，同目录重启恢复；非法/越界值回落默认并保留上次有效值；按 `site` 维度可选（验证 2 个来源各自记住目录/格式）；旧 `settings.json` 无该键时等价默认；`local_transfer` 既有持久化回归通过。指标：白名单字段重启读回 100%；损坏 JSON 不崩溃。 | **实测**（`evidence_settings_keys.json`）+审计 F-03 |
| L-15 | **F-05 选集筛选/范围/反选/隐藏已选/预览缺失**：经典 `EpisodePicker` 有标题搜索、序号范围（`1-3,5,8`，`ui/episode_picker_model.py:78-118,157-235`）、全选筛选结果/反选/清空/已选统计与跨筛选计数，并有“预览大图”等（`ui/episode_picker.py:378-420`，`episode_bridge.py:15-36`）；工作台 `EpisodePicker.qml`（178 行）仅分组 Tab（`:88-106`）+ 全选本组/全部清空（`:71-84`）+ 逐集勾选（`:133`），无搜索/范围/反选/统计明细（仅有“已选 N 集”`.66-69`）。 | P1 | 纯前端可先做；若复用经典模型需抽纯函数（不依赖 QWidget）；`EpisodePicker.qml` 媒体组独占 | `EpisodePicker.qml`、`controller.py`（可能需新 slot 或 QML 本地解析）；**媒体组任务文本未包含，按未覆盖/待接续处理** | 60 集多组：输入标题片段只显示匹配；输入 `1-3,5,8` 只勾选当前筛选交集内对应原始序号；格式错误/倒序/越界整批拒绝并显示原因、不改勾选；反选仅作用于筛选结果；“跨筛选保留已选”计数正确；清空后 selectedCount=0；入队仍是勾选集 uid 对应作品（与经典同输入同集合）。指标：筛选/范围/反选/空范围 4 类场景 100% 一致，0 误勾非筛选外项目（除非保留开关开启）。 | 审计 F-05 + 静态 |
| L-16 | **F-01 合集/分 P 主卡不随勾选/焦点集变化**：经典解析/详情按“当前视频 vs 查看合集”切换模式（`link_page.py:2715-2729`，主标题/详情 `show_detail:2730-2900`）；工作台主卡 `title/durationMs/cover` 取自解析帧（`controller.py:1803-1830`），`setSubItemChecked` 只改 `subItems`/selection（`:2456-2467`），`activateEntry` 不重置主卡为焦点集；审计 §2/§7.2 已用真实控制器+离屏 QML+本地样本复现：主卡 A(10:20) 与勾选 B(07:47) 并存，实际入队/落盘为 B。 | **P0** | 媒体组在改（`controller.py`/`PosterStage.qml`/`EpisodePicker.qml`）；本项目前 **未落盘** | `controller.py`、`PosterStage.qml`、`EpisodePicker.qml`（媒体组独占）；**在改，不得判通过** | 60 集合成合集：取消 A、勾选 B → 主卡标题/时长/封面/可用画质/音轨列表/作品ID/CID 与焦点/勾选一致；入队与落盘为 B（色/频率/ffprobe 可区分）；多选时显示焦点集+“已选 N 集”范围；快速切 A→B→A 后旧异步质量帧/封面/元数据不写回新焦点；单勾 B 尝试 A 档 720 被明确拒绝或降级说明，不静默降级；保存封面按勾选/焦点集落盘或明确禁止；`/p=1` 与规范 URL 一致。指标：审计 §7.2 16 场景全对；0 串集/错主卡/迟到覆盖。 | 审计 F-01/§7.2；**在改** |
| L-17 | **F-06 合集弹幕区域与可用性不一致**：工作台 `_output_args` 对 `download_danmaku` 硬编码 `area=100`（`controller.py:2504-2507`），不看 `danmakuArea`/是否当前单视频；而 `_sync_param_options_for_entry` 只以 `bilibili.video_ref` 判 `danmaku` 可用（`:2293-2297`），合集仅勾非当前集时字幕/片段被拒（`:2512-2515`）但弹幕放行；经典仅 ready 单视频允许弹幕（`link_page.py:2214-2221`）并把区域传给队列（`:3276-3279,3312-3314`）。 | P1 | 媒体组在改（“字幕片段弹幕目标”）；`controller.py`、`InspectorPod.qml`、`PosterStage.qml` | `controller.py`、`InspectorPod.qml`；**在改** | 单视频 `danmakuArea=50` → 任务 `area=50`，ASS 内容头部范围随 50% 变化；合集/多 P/非当前集：弹幕、字幕、片段三者以同一规则拒绝并给出同一原因，0 任务；`updateParams` 与 `enqueueEntry` 判定一致；区域枚举非法值拒绝。指标：3 模式×3 上下文（单视频/当前/非当前）9/9；区域参数传递 50/25/75/100 4/4。 | 审计 F-06 + 静态 |
| L-18 | **F-07 `updateParams` 接受 UI 已禁用模式**：非 B 站条目 `paramOptions.outputModes[danmaku].enabled=false`，`updateParams({outputMode:"danmaku"})` 在 `controller.py:2841-2943` 未比对 `paramOptions`，返回 True 且写入 `params`，入队才失败（审计复现）。 | P2 | 媒体组在改（“校验禁用模式”） | `controller.py`；**在改** | 对每条禁用模式（非 B 站弹幕/无字幕字幕/无时长片段/无音轨音频/非单视频等）调用 `updateParams`：返回 False、发出 `paramRejected(key,同 reason)`、`params` 与 `outputMode` 不变；UI 与 API 用同一 `paramOptions` 来源；切回可用条目/可用模式后可正常设置。指标：审计模式表 100% 一致；0 `updateParams=True` 后入队才拒。 | 审计 F-07 + 静态 |
| L-19 | 批量画质上限：经典结果区下拉 `batch_quality`（各自最佳/2160/1440/1080/720/480/360，`link_page.py:306-322`；`batch_options:3154-3168`；`add_all_ready:3343-3410` 对超限无匹配跳过并说明）；工作台有 `heightLimit` 参数与校验（`controller.py:383,2860`）并传给入队（`:2596-2600,2687-2690,2754`），`PosterStage.qml:328,337` 只**显示**“不超过 N p”，没有任何设置入口；且单条入队也应用 `heightLimit`（与经典仅批量不同）。 | P1 | 批量栏 UI 与语义；`controller.py`、`PosterStage.qml`/`InspectorPod.qml`（媒体组/共享） | `PosterStage.qml` 或新批量组件、`controller.py`；**未被两组覆盖** | 批量区可选“各自最佳/不高于 …p”；对多行混合条目批量入队：每个视频按 ≤ 上限选择最高可用；无匹配档位时跳过并逐条列原因（不静默超限）；单条加入不受批量上限影响（或产品明确统一并改文案与测试）；`heightLimit=0` 清空。指标：6 档×3 类条目（有档/缺档/未知档）18/18；绝不静默超限；批量结果与经典同帧一致。 | 静态 |
| L-20 | B 站批量设置：经典“B 站批量设置”对话框（`bili_batch.py:70-125` + `options:45-68`）：视频编码、逐集字幕语言（自动/人工候选）、封装带字幕 MKV、弹幕（XML/ASS 区域）、附封面、另存原音轨、跳过已校验主视频；只对批量/分 P/合集/主页/收藏夹生效；工作台无此按钮/设置（`next_ui` 无 `bili_batch` 引用）。 | P1 | 依赖 L-13 附件接线；`bili_batch.options` 可复用；QML 面板 + `controller.py` | `PosterStage.qml`/新 `BiliBatchPanel.qml`、`controller.py`；**未被两组覆盖** | 勾选合集/多 P + 打开 B 站批量设置：设 `codec=h264`、逐集字幕=中文(人工)+内嵌、弹幕=ASS 50%、附封面、另存原音轨、跳过已校验主视频 → 批量入队后每集独立解析字幕轨；每集 1 父任务+对应子任务，`video_codec/policy/area/embed/skip_existing` 与 UI 一致；缺字幕的集：主视频成功、字幕子任务失败可单独重试；非 B 站条目不受影响。指标：与经典同输入任务字段逐项一致（7/7 设置项）；0 把首集语言误套到不同语言分集（`bili_batch.resolve` 逐集）。 | 静态 |
| L-21 | 图集批量补下：经典对话框（`gallery_batch.py:39-140`）：范围 本次解析的抖音/快手/小红书图集、选项 仅已勾选/全部/仅图片/仅实况视频/仅背景音乐、基于已完成任务指纹（`product_check.fingerprint`）跳过已保存、统计 待下载/已保存/队列中/重复/无效/本批后剩余、确认后 `submit` 只补缺；工作台无入口与逻辑。 | P2 | 复用 `gallery_batch.plan`（依赖队列/历史）与新面板；`controller.py` | 新 `next_ui/gallery_parity.*` + QML；**未被两组覆盖** | 隔离夹具：预置 3 项图集，先完成 2 项并保留文件（同目录）→ 打开图集批量补下选“全部媒体”：显示 待下载 1/已保存 2/队列中 0/重复 0；确认仅入队缺的 1 项；“仅图片/仅实况/仅背景音乐”过滤正确；已保存文件改名/内容变后按策略重新入队或按经典要求处理；确认前不修改队列。指标：与 `gallery_batch.plan` 对同输入输出一致；重复入队 0。 | 静态 |
| L-22 | 展开选中投稿的分 P：经典 `nested_parts`（`link_page.py:435-438,1910-1950`，`nested_parts.py:6-40`）：在 B 站 space/collection 选中单投稿 → “展开选中投稿的分 P”重新读取该投稿分 P、在当前合集列表中展开并标记已展开，新增分 P 需单独勾选；工作台合集 subItems 仅平面列表，无 `nested_parts` 引用与入口。 | P2 | 需要 `inspect_parts` 分派（`preview_bridge`/`controller` 已有单条检查能力）；列表嵌套呈现 QML | `controller.py`、`PosterStage.qml`、可能新 `next_ui/nested_parts.py`；**未被两组覆盖** | 桩帧：space/collection 含一条多 P 投稿 + 两条单 P 投稿 → 选中多 P 投稿点“展开分 P”：显示其 P1..Pn 可单独勾选，未勾选的不入队；已展开提示“该投稿已展开”；非 B 站投稿/失败保留原列表与勾选并说明；展开后批量入队按分 P 正确处理 `/?p=N` 与名称/序号。指标：与经典同帧展开后行数/勾选/入队 URL 一致；原列表不丢失。 | 静态 |
| L-23 | 批量命名与“全部加入队列”语义：经典结果区有 `number_files`（分 P/合集按原序号、合集名和标题命名，`link_page.py:333-343`）和 `BatchNaming`（启用、模板 `{index} - {title}`/`{collection} - {index} - {title}`/`{author} - {title}`、冲突 rename/skip、示例预览，`ui/batch_naming.py:58-165`，示例 `link_page.py:3133-3152,3160-3168`）；`add_all_ready` **强制完整视频**（`mode="video" if bulk`，忽略单条音频/封面/字幕/片段偏好），跳过网盘/合集类/多 P/直播并逐类提示（`:3349-3410`），只对 `single` 与可批量图集入队；工作台 `numberFiles` 参数存在（`controller.py:397`）但 `next_ui` 无读取/UI；`addAllReady`（`:2788-2806`）调用 `enqueueEntry` 逐条，**沿用当前 `outputMode`/命名模板/附件/参数**，不跳过合集/多 P/直播，无逐类原因，仅汇总数量。 | P1 | 批量栏（模板+冲突+编号+画质上限联动）；`controller.py` 语义明确；`PosterStage.qml` | `controller.py`、`PosterStage.qml`、复用 `ui/batch_naming.py`/`output_plan.py`；**未被两组覆盖** | 多行混合（B站多P/合集、网盘分享、无效行、其他视频、直播）：在 `outputMode=audio` 且设命名模板时点“批量入队”→ 按产品确认的语义（对标经典应只入队完整视频、跳过合集/多P/直播/网盘并逐类列出未处理原因）；启用批量命名后示例名与入队 `output_stem` 一致，缺失 `{collection}`/`{author}` 回退符合 `planned_name`/`output_plan`；重复点击不重复入队。指标：经典对照：输出模式隔离 1/1（批量不继承单条音频）、跳过原因 4 类齐全、命名示例=落盘名 100%。 | 静态 |
| L-24 | 图集缩略图/实况配对/X 动图格式：经典 `ui/gallery_picker.py` 支持缩略图（`visible_requested`/`set_thumbnail`）、大图预览（`preview_requested`）、`GalleryRow.kind` 图片/实况/视频/音频分类计数、失败占位与“隐藏已选”（`gallery_bridge.py:29-45,160-230`）；X 动图另有格式下拉（GIF≤1MB / 原始 MP4，`link_page.py:439-445,1905-1908,3018-3020,3814`）；工作台图集只在 `PosterStage.qml:879-1045` 用通用文本格显示 `number/title/durationMs`，无缩略图/大图/类型区分（`mediaKind` 存在 `controller.py:1948-1957` 但 QML 不读），无 `download_x_media` 的 GIF 分支参数，无 `animation_format`（静态扫描）。 | P1 | `controller.py` 已带 gallery 路由与 `mediaKind`；QML 新图集组件；`image_provider`/缩略图抓取接缝（工作台仅海报封面缓存） | `PosterStage.qml`/新 `GalleryParity.qml`、`image_provider.py`、`controller.py`；**未被两组覆盖**（媒体组任务未含图集呈现） | 5 站模拟图集各 3 项（含 1 实况 1 背景音乐 1 失效）：显示每项缩略图（加载/失败占位/超时），类型角标与“图片 n·实况 n·音频 n”计数；点击缩略图打开大图预览（不改变勾选）；实况选择产出“图片+实况视频”两项（按经典/产品约定）；X 动图选 GIF≤1MB 或原 MP4 时入队参数与结果格式正确；取消/入队后不串图；换帖/重解析清旧图与旧勾选。指标：与经典 `GalleryPicker` 同帧可见信息/顺序/计数一致；缩略图请求按可见区+缓冲去重；0 串图。 | 静态 |
| L-25 | 视频/媒体详情与大图操作：经典封面点击/“详情”打开 `VideoDetailsDialog`（`ui/video_details.py:59-134`、`media_binding.py:194-215`，显示标题/作者/发布时间/简介/播放量等，无详情隐藏）与 `ResultDialog`（`result_dialog.py:20-72`：预览图 + 详情文本 + 复制详情/复制预览图/保存预览图为 PNG）；工作台 `PosterStage` 封面仅展示/“保存封面”（`:455-478`），无详情/大图/复制/保存图片；`preview_bridge` 安全白名单不含描述/统计（`:310` 仅 title/author/published/duration 等），`models.py` 无对应角色（静态扫描无 `VideoDetailsDialog`/`ResultDialog`）。 | P1 | `preview_bridge.py` 白名单扩展（共享，未归属）；新详情弹层；`controller.py`；复用 `video_details.sanitize` | `preview_bridge.py`、`controller.py`、`PosterStage.qml`/新 `DetailsPanel.qml`、复用 `ui/video_details.py`；**未被两组覆盖** | 桩元数据（含作者/发布日期/简介/播放量）：点击封面或详情按钮打开媒体详情，字段逐项与白名单输入一致，缺字段不显示/不编造 0；长简介可滚动/可选中；复制详情写入剪贴板文本、复制预览图写入图像、保存 PNG 到所选目录且文件可解码；无详情数据时不出现空壳入口；打开/关闭不暂停播放/不改变任务状态；详情/摘要脱敏（不含签名 URL/私钥）。指标：字段 6/6；三种复制/保存 3/3；0 空壳。 | 静态 |
| L-26 | 自定义输出确认（OutputOptions）：经典 `confirm_output` 按钮（`link_page.py:581-585`）→`Confirmation` 对话框（`output_confirmation.py:16-190`）：资源可用性（video/audio/cover/subtitle/danmaku/clip）与禁用原因、主输出+附件、命名模板编辑/预设、目录浏览、重名 rename/skip、字幕轨/时间段、示例文件名（最多 3）+总数、总大小（精确/未知/约）、可用空间与空间不足警告、迟到预览丢弃、确认后 `video_queue.enqueue_outputs` 原子提交（同一个目录、空间预检通过才落盘任务）；工作台只有 Inspector 内联参数（`InspectorPod.qml:181-500`），无资源可用性总览、文件名/空间预览、原子多输出，只逐条入队。 | P1 | 复用 `output_plan`/`ui/output_options.py`/`video_queue.enqueue_outputs:614-650`；`controller.py` 新 slot；QML 面板 | 新 `next_ui/output_parity.*` + QML、`controller.py`；**未被两组覆盖** | 单视频打开“自定义输出”：选择主输出+附件（不可用项禁用并带原因，如无字幕/非单视频片段）；改模板 `{author} - {title}` 或改冲突策略后 180 ms 内旧预览被丢弃；展示示例名最多 3 个、文件总数、总大小（未知标“未知”不用 0）、可用空间、空间不足/缺失字段警告；确认后同批任务要么全部创建要么 0 任务（磁盘不足模拟、目录不可写、单条非法资源）；返回只入队一条主+附件集合与经典字段一致。指标：与 classic 同输入 names/count/required/free/warning 一致；部分失败=0 半成品；迟到预览忽略 100%。 | 静态 |
| L-27 | 空间预检 `expected_size`：经典在非 bulk、无 codec/policy、大小已知且正数时把 `expected_size` 传给队列（`link_page.py:3295-3298`），队列落盘前 `output_plan.check_space` 拒绝（`video_queue.py:692-746,1045`）；工作台 `enqueueEntry` 从不传 `expected_size`（静态 grep 无命中），视频入队无磁盘空间拦截（只有参数层没有）。 | P2 | `controller.py`、`video_queue` 已有；依赖 L-25 资源大小字段 | `controller.py`；**未被两组覆盖** | 已知 720p 体积 > 目标盘可用空间（可用注入/临时小盘或 mock `output_plan.check_space`）时入队要么拒绝要么任务在开始前明确失败“空间不足”并有换目录重试（与经典一致）；体积未知不阻止；指定 codec/policy 时不带 `expected_size`；`skip_existing` 交互仍正确。指标：3/3 场景；0 因空间不足写出半成品。 | 静态 |
| L-28 | 直播定时录制预设：经典时长 `1/5/15/30/60/120/180/360` 分钟（`link_page.py:536-543`），仅支持的直播单条可用（`controller` 对工作台同规则 `live_capture.site` + `isLive`）；工作台 Inspector 仅 1/5/10/30/60 五个（`InspectorPod.qml:269-307`），校验允许 1–360 分钟整分钟（`controller.py:2875` `live_capture.valid`）。 | P3 | 纯 UI 预设；`InspectorPod.qml`（共享/媒体） | `InspectorPod.qml`；**未被两组覆盖** | 可选 15/120/180/360 分钟并正确写入 `liveSeconds` 秒数；非整分钟/0/361 分钟被 `updateParams` 拒绝并给原因；非直播/不支持站点模式禁用。指标：经典 8 档全部可选（若加 10 分钟为新增不冲突）；校验 4/4 拒绝。 | 静态 |
| L-29 | **B站 F1/F2 音频模式**：工作台视频画质芯片仅在 `outputMode ∈ {video,clip,live}` 显示（`PosterStage.qml:599-605`），点音频胶囊 `audio-30280` 即切 `original_audio`，全部视频芯片消失且无提示；`activateEntry` 切换条目仅对 `clip/subtitle` 复位，不清 `audio/original_audio`（`controller.py:2348-2362`），导致下一条链接仍“只见音频”（审计 B站 F1/F2 已复现）。 | P1 | 媒体组在改（“视频成品/原音轨/MP3 切换常显可逆…临时切音频不污染新链接”） | `controller.py`、`PosterStage.qml`；**在改，未落盘** | 默认 video 模式 5 个视频芯片可见；切 audio/original_audio：视频芯片仍可见（不可选/弱化）或显式提示“当前仅音频输出，切换输出模式可选视频画质”；点任一画质芯片可恢复 video；切到下一条链接 `outputMode` 自动回 video（除非产品决定按条目记忆且测试覆盖），音轨 id 清空；A→B→A 快速切换无粘滞。指标：审计三态截图/可见性 5/5 恢复；新链接 audio 粘滞=0。 | 审计 B站 F1/F2 |
| L-30 | **B站 F4 未登录档位提示**：工作台固定写“未登录 B 站：当前为公开画质（最高约 480P）”（`controller.py:1849-1851`），而真实无登录元数据 `heights=[1080,720,480,360]`（审计 B站 §2）；经典无此误导或同款提示；媒体组任务写“实际权限与档位提示”。 | P3 | `controller.py`（媒体组）或 `worker.py` 文案来源；以真实帧 `heights` 动态生成 | `controller.py`；**在改** | 构造 `bili_public=true, heights=[1080,720,480,360]` 帧：提示按实际最高可用档显示（如“公开画质最高约 1080P，登录后可解锁大会员档位（以账号权益为准）”）；`heights=[480]` 时提示 480P；无 `heights` 时不写具体档；VIP 锁项仍列 `lockedQualities`。指标：3 组 heights 提示与之对应 3/3；不再出现与可见 1080P 矛盾的“最高约 480P”。 | 审计 B站 F4 |
| L-31 | 信息项（审计 F-09，非 17）：工作台主卡“保存封面”用正在分析的入口（A）的 `_private_urls`（`controller.py:1689-1711`），即使勾选/焦点为 B 仍保存 A 封面；封面 `coverState!="ready"` 时按钮不出现/不产生任务；经典单视频页面直接保存当前视频封面。 | P2 | 媒体组任务含“封面显示与保存” | `controller.py`、`PosterStage.qml`；**在改** | 焦点/勾选为 B 时“保存封面”保存 B 或按钮明确标注“保存当前视频(A)封面”且正文说明；cover 非 ready 时入口禁用并给原因（加载中/失败），不静默无反馈；保存封面不消费选集勾选；历史绑定与命名正确。指标：A/B 双样本落盘封面哈希与预期一致 2/2；0 静默无响应。 | 审计 F-09/§7.2 |
| L-32 | 信息项（审计 F-10，非 17）：分 P 模式 `_bili_episodes` 在 `inspect_parts` 帧缺 `duration_ms` 时行与主卡暂显示 `-1`，随后 `force_single inspect` 元数据到达恢复为 620000（审计 §7.7 修正）；仅展示时序，不影响入队。 | P3（信息） | `controller.py`/PosterStage（媒体组） | 同上 | 若顺手处理：主卡时长为 `-1` 时显示占位“—/读取中”而非 `-1`；元数据到达后正确刷新；不影响选集与入队。不作为阻断。 | 审计 F-10 |

### 4.5 E · 队列（L-33–L-36）

| 编号 | 缺口 | 优先级 | 依赖 | 文件归属/现状 | 验收场景与指标 | 证据 |
|---|---|---|---|---|---|---|
| L-33 | 队列来源筛选无 UI：`DownloadQueueModel` 已有 `sourceFilter` 属性与 `_matches` 过滤（`models.py:1746-1757,1842-1855`），但 `QueueWorkspace.qml` 没有任何来源选择控件（仅空态“清除筛选”里把 `sourceFilter="all"`，`:443-451`）；经典有 `source_filter` 下拉（全部来源+视频+百科/夸克/123/MEGA/BT/Telegram 等 `PROVIDERS`，`download_queue.py:182-193,552-556`）；工作台只有 `scope=all/video/pan` 粗筛（`QueueWorkspace.qml:108-122`）。 | P2 | 仅前端+模型已有能力；`QueueWorkspace.qml` 共享 | `QueueWorkspace.qml`（下拉/芯片）、`models.py`（如 provider 列表值需规范化）；**未被两组覆盖** | 队列有视频+百度+夸克+123+MEGA 任务：按来源选择“百度网盘”只显示百度任务，计数/全选/批量只作用于可见匹配项；搜索+状态+来源+scope 叠加正确；无匹配显示空态“清除筛选”可恢复全部；重启筛选可不必持久（经典亦不持久）。指标：来源值遍历与经典 `PROVIDERS` 对齐（baidu/quark/pan123/mega/torrent/telegram/pikpak）；组合筛选 6/6 正确。 | 静态 |
| L-34 | **H2 + L1 调度设置/引擎参数**：经典“调度设置”对话框（`download_queue.py:323-326,414-417`；`scheduler.py:5-110`）读 `getSettings`、表单校验回填、写嵌套 `{"settings": {...}}`，并设 `video.max_active`（本次会话）与引擎配置；工作台 Inspector 只暴露本地并发/限速/连接数与直链限速（`InspectorPod.qml:421-479`），`engineMaxConcurrent/engineSpeedLimitKB/engineMaxAutoRetries` 有默认与校验（`controller.py:402-404,2872-2874`）却无 UI（grep QML 为空），下发布局为扁平 `{"maxConcurrent":…}` 导致真实引擎返回“缺少设置”（审计 H2；`controller.py:2920-2928`），`_on_engine_ready` 只 `listTasks/pendingCaptchas`（`:1047-1057`）从不 `getSettings`；无错误回滚提示。 | **P0** | 网盘组正在 `pan_parity.py` 提供正确封装/getSettings/回读与测试（**12:56 文件尚未接线**）；接线需 `controller.py`（媒体组）与 `InspectorPod.qml`/Settings | 网盘组 `next_ui/pan_parity.py`（在改）+ `controller.py`/`InspectorPod.qml` 待接；**跨组共享边界，未完成** | 引擎在线（模拟响应/真实引擎）：打开调度或 Inspector 显示引擎当前 `maxConcurrent/speedLimitKB/maxAutoRetries`（与 `getSettings` 一致，不是硬编码 5/0/3）；修改并保存 → 请求体为嵌套 `{"settings":{…}}` 且保留未知键；`getSettings` 回读一致；重启保持；引擎拒绝/离线时保留原值、UI 显示明确错误且不谎报成功；本地 `localConcurrency` 1..4 即时改变 `video_queue.max_active` 且只影响本地。指标：审计 H2 复现用例由“缺少设置/不生效”变为读回一致；无 UI 入口=0。 | 审计 H2/L1 + 静态 + **在改** |
| L-35 | 网盘恢复对话框缺失：经典 `RecoveryDialog`（`download_queue.py:333-336,485-500`；`pan_recovery.py:41-140`）：列出可恢复暂停/中断任务、全选暂停项、恢复勾选（逐批 `resume` 并下载进度/结果）、清理归属明确临时项；工作台有 `openPanRecovery` 槽但只调用 `panReconnect()`（`controller.py:3209-3211`）且 QML 未引用（静态扫描为空）。 | P1 | 模拟引擎任务列表/恢复/清理接口（与网盘组/引擎协议相关）；`QueueWorkspace.qml`；`pan_recovery` 可复用逻辑 | `controller.py`、`QueueWorkspace.qml`/新恢复面板、可能新 `next_ui/recovery_parity.py`；**未被两组覆盖** | 模拟引擎返回 3 个暂停/待恢复任务（含 1 个归属不明）：打开“网盘恢复”可见列表与状态；全选暂停项/仅勾选 2 项后提交 → 只对勾选项发 resume，逐项成功/失败提示；恢复过程中可关闭且不会重复提交；清理项标注“本次创建/归属明确”，非归属文件不被删；引擎离线时入口禁用给原因。指标：列 3/3、恢复 2/2、0 误删、0 重复 resume。 | 静态 |
| L-36 | 队列诊断展开：经典 `diagnostic_button` 切换显示 `diagnostic_text` + `copy_diagnostic_button`（`download_queue.py:253-268,796-813`），内容为 `failure_help` 的 `details + hint` 脱敏文本；工作台 `TransferRow` 显示 `errorCategory · errorText`（`:332` 行附近）与“复制脱敏诊断”（`:371`），无展开/收起查看完整诊断文本的控件；`controller.copyDiagnostic` 存在（`:3216-3225`）。 | P3 | 纯 UI；`TransferRow.qml` 共享；数据含 `diagnosticText/errorHint`（`controller.py:1339`） | `TransferRow.qml`；**未被两组覆盖** | 失败任务点击“查看诊断”展开完整脱敏诊断文本（与复制内容一致，含修复提示），再点收起；切换选中任务时不串诊断；内容不含文件名/路径/URL/账号；复制仍可用；移动端窄高度不溢出。指标：展开/收起 2/2；与经典 `copy_diagnostic` 输出字段一致；无隐私泄漏。 | 静态 |

### 4.6 F · 网盘（L-37–L-41）

| 编号 | 缺口 | 优先级 | 依赖 | 文件归属/现状 | 验收场景与指标 | 证据 |
|---|---|---|---|---|---|---|
| L-37 | **H1 磁力/BT 不接通**：工作台粘贴 `magnet:?xt=urn:btih:…` 后入口卡片“打开网盘”（`PosterStage.qml:790-794`“打开网盘/打开 Telegram”）→`openInPan`（`controller.py:2809-2818`）→`panLoadShare`→**直接** `openShare`（`:3411`）原始 provider=torrent 链接；真实引擎拒绝“不认识的种子链接”，失败文案退化为“打开分享失败。”（`pan_engine.py:31-106` 无 torrent 分支）；经典走 `detect→openShare`（`pan_page.py:382-447,448-510`）并支持打开 `.torrent`/`thunder://`/40 位 BTIH；工作台 `panOpenText` 还明确拒收 torrent（`controller.py:4055-4065`），只保留“离线校验 .torrent”（`:4283-4340`），`ChannelRail.qml:25` 写“种子下载请用经典版”与占位符承诺“磁力链接”（`CommandDock.qml:114`）矛盾。 | **P0** | 网盘组正在 `pan_parity.py` 做 detect→openShare/磁力分派、引擎能力缺口与文案；接线 `controller.py`（媒体组）及卡片按钮/占位符 QML；真实 BT 下载需引擎能力确认 | 网盘组 `next_ui/pan_parity.py`（在改）+ `controller.py`/`PosterStage.qml`/`CommandDock.qml`/`ChannelRail.qml` 待接；**未完成，不计通过** | 离线真实引擎/模拟引擎：粘贴原始 magnet、`thunder://`、40 位 BTIH、`.torrent` 路径四种输入 → 先 `detect` 再 `openShare`，进入文件列表（或明确“引擎不支持”原因与替代动作）；`openShare` 请求中的 link 为 detect 输出对象而非原始字符串；失败时错误文案指向具体原因（不显示“打开分享失败”笼统句）；按钮名随来源正确；占位符/通道说明一致；成功选择后提交任务并可入队；若引擎不支持下载须明确提示且不算完成（网盘组给出证据）。指标：4 类输入路由 4/4；真实引擎 mock 错误分支可读；0 承诺与实现矛盾。 | 审计 H1 + 静态 |
| L-38 | **H2 协议**：工作台 `updateParams` 以扁平 `{"maxConcurrent":…,"speedLimitKB":…,"maxAutoRetries":…}` 调 `saveSettings`（`controller.py:2920-2928`），真实引擎返回 `error:"缺少设置"` 且配置不变；经典发 `{"settings": {…}}` 成功并回读（`scheduler.py:61-110`；引擎 `getSettings`）。 | **P0** | 与 L-34 同一修复体（协议+回读）；网盘组在改 | `next_ui/pan_parity.py`（在改）+ controller 接线 | 同 L-34 的引擎往返验收；专项断言 `saveSettings` 请求体为 `{"settings":{...}}`、回执成功、`getSettings` 返回新值；失败不改本地 UI 值。指标：H2 复现由“缺少设置/默认并发 3”变为读回一致；请求结构 1/1。 | 审计 H2 + **在改** |
| L-39 | **M2 保存目录覆盖**：工作台 `default_download_dir(store)` 先读 `video_download_dir` 再读 `default_download_dir`（`controller.py:211-216`）；`panChooseDestination`→`chooseDirectory("pan")` 只写 `default_download_dir`（`:2957-2963,3743-3744`）；Inspector 唯一目录入口固定 `chooseDirectory("video")`（`InspectorPod.qml:494`），写 `video_download_dir`；重启后网盘任务目录被视频目录覆盖（审计 M2 实测）。经典设置中心两个目录独立（`settings_page.py:103-144`），视频页与网盘页各持自己的目录。 | **P0** | 网盘组在改（目录分离+旧配置兼容）；接线 Settings/Inspector/网盘页 QML；`controller.py` | 网盘组模块 + `controller.py`、`InspectorPod.qml`、`PanOpticalAxis.qml`、`SettingsOverlay.qml`；**未完成** | 隔离数据目录分别设 视频目录 V、网盘目录 P（两个均存在）：同一会话视频任务落 V、网盘任务落 P；关闭重启后新视频任务仍 V、新网盘任务仍 P；仅旧配置 `default_download_dir=P` → 重启后两者都用 P（兼容迁移）；清空视频目录改“跟随全局”后视频用 P；页面明确显示当前任务的目标目录；目录不存在/不可写时拒绝并提示。指标：审计 M2 复现由“重启变回 vid”变为各自保持；2 个目录×2 次重启=4/4；旧配置兼容 1/1。 | 审计 M2 + **在改** |
| L-40 | PikPak 面板入口/只读预览缺失：经典网盘页提供方含 pikpak（`pan_engine.py:14-23`），解析 PikPak 链接后详情有“用官方 CLI 只读预览”按钮（`link_page.py:598-610,4004-4012`；`pikpak_preview.py`），经典对 pikpak 不提供下载（仅预览）；工作台 `PanLibrary.qml:150-176` 仅百度/夸克/123/MEGA 四个提供方，无 PikPak 登录/入口，`ChannelRail.qml:24` 却展示“PikPak · 部分匿名分享 · 实验性”，`controller.py:280,1563,2555` 把 pikpak 当网盘来源但 `openInPan→panLoadShare` 未经该路径验证。 | P2 | `pan_parity.py`/PanLibrary 增加条目或明确声明；`pikpak_preview` 依赖外部官方 CLI（可选组件） | `PanLibrary.qml`、`ChannelRail.qml`、`controller.py`（pan 组/协调者）；**未被两组明确覆盖** | 粘贴 PikPak 分享链接：工作台提供一致的入口（只读预览或明确“工作台不支持，请用经典/官方”且通道文案不矛盾）；点击预览仅启动官方 CLI 只读列举，不登录/不转存/不下载；CLI 不存在时给出可安装/不可用提示；不尝试未授权下载。指标：入口与文案一致性 1/1；0 未授权转存；不误报可下载。 | 静态 |
| L-41 | 网盘提交前路径冲突/空间不足拦截：经典在跨目录搜索态提交前检查 `share_index.conflict(entries)`（保存路径大小写/父子冲突）并在已知大小 > 可用空间时拒绝（`pan_page.py:706-712`）；工作台 `panDownloadSelected`（`controller.py:3755-3800`）会计算 `freeBytes` 展示（`:3494-3500`）但提交路径不调用 `share_index.conflict`，也不因 `freeBytes` 已知不足而阻止（grep 仅 `size/spaceSufficient` 属性）；批量提交按 50 项分块，可能发出后才失败。 | P2 | 需要 `pan_parity` 提供 conflict/space 预检函数并在 `panDownloadSelected` 前接线；`controller.py`（媒体组） | `next_ui/pan_parity.py`（网盘组可加）+ `controller.py` 接线 + `PanOpticalAxis.qml` 提示；**当前未接线** | 跨目录搜索模拟返回两个同路径文件（或文件与同名文件夹）→ 勾选提交：提交前拒绝并显示“路径冲突”类原因，0 引擎请求；勾选已知总大小 > 可用空间（模拟/真实小盘）→ 提交前拒绝并显示所需/可用；空间未知（-1）不阻止；普通目录内选择保持原行为。指标：冲突/空间 2 类各 1/1 拦截；0 未知回执被写入；与经典 `share_index.conflict` 同输入结论一致。 | 静态 |

### 4.7 G · 历史与资源库（L-42–L-43）

| 编号 | 缺口 | 优先级 | 依赖 | 文件归属/现状 | 验收场景与指标 | 证据 |
|---|---|---|---|---|---|---|
| L-42 | 清除封面缓存无 UI：经典历史页有“清除封面缓存”按钮（`history_page.py:146-148`，接入 `__main__.py:144,528-551`），确认前显示内存/本地文件数与容量，清理仅会话预览+本地封面，保留历史/登录/文件；工作台有槽 `clearCoverCache`（`controller.py:4527-4534`：清 preview bridge/image provider 并 toast）但 QML 无引用（`TimeFilmArchive.qml`/`SettingsOverlay.qml`/`Main.qml` 静态扫描为空），用户无法触发。 | P2 | 需要 `image_provider`/`preview_bridge` 缓存容量查询（`stage_image_provider` 已 32 上限；`PublicCovers` 磁盘索引），确认弹层；`TimeFilmArchive.qml`/`SettingsOverlay.qml` | `TimeFilmArchive.qml` 或 Settings、`controller.py`；**未被两组覆盖** | 资源库/设置提供“清除封面缓存”入口；点击先显示当前缓存容量/文件数（无法统计时给说明），默认“否”；确认后会话封面与磁盘缩略图清除、列表出现占位、历史/账号/下载文件与任务保持；取消不改；清理期间页面不崩溃。指标：与经典确认语义 1/1；历史/文件保留 100%；重复清理幂等。 | 静态 |
| L-43 | 重新关联（缺失文件）确认差异：经典只对缺失文件且“同名现有文件”执行，先弹确认说明无法校验内容一致，再 `history.relocate(..., confirmed=True)`；不同名/不同内容直接拒绝（`history_page.py:447-495`，`history.py:514-540`）；工作台 `historyRelocate`（`controller.py:4497-4515`）无确认弹窗，直接 `self._history_bridge.relocate(entry, f, Path(picked))`（不带 `confirmed`），当记录有指纹且新文件指纹不同会被 `HistoryStore.relocate` 拒绝（`:521-522`），只给失败 toast；与 REVIEW-FIXES F-3 建议“补无法核实确认”同点。 | P2 | `HistoryStore.relocate` 契约（`confirmed` 语义、`verified=False`）；产品需定“不同指纹同名文件是否允许用户确认关联”；确认对话框 QML | `controller.py`、`TimeFilmArchive.qml`；**未被两组覆盖** | 记录的文件缺失，选同名但修改时间/大小不同的文件 → 弹出确认“无法核实是否原文件，仅修改历史路径、不移动文件”，默认否；确认后记录更新且标未验证/按既有规则，再次打开/打开目录使用新路径；取消不改；不同名且无指纹证明 → 拒绝并说明；重定位绝不移动/复制/删除文件；并发变化（选中记录变了）时拒绝。指标：确认/取消/拒绝/过期选择 4/4；文件不被修改 1/1。 | 静态 |

### 4.8 H · 上游 v2.9.2 对标（U-01–U-05，非经典替换阻断）

> 依据均为官方公开资料（2026-12-21 访问，见第 1 节），**未运行对方程序、未同条件对测**；仅用于避免“替代经典=对标完成”的误读。每项应单独立项，不与 P0 替代阻断抢同一批。

| 编号 | 缺口（官方 v2.9.2 文档 → Luma 现状） | 优先级 | 依赖/归属 | 验收场景与对标指标 | 证据 |
|---|---|---|---|---|---|
| U-01 | 软件更新：右键/设置内检查更新、SHA-256 核对、镜像下载、跳过版本；解析内核（yt-dlp）稳定/预览通道、手动检查、恢复内置版本、Deno 组件管理（官方 README/功能说明）。Luma：`update_check.py` 仅离线 v1 清单 schema/SemVer 校验，无远端/下载/安装/验签；两入口无入口（ROADMAP §6.2）。 | P2 | 需要服务端/签名/网络授权；外部服务另批；`update_check.py`/新 `updater` 模块 + SettingsOverlay | 离线：篡改清单、降级/同版、摘要不符、无签名被拒；远端（另授权）：检查→下载→校验→提示安装，失败保留旧版并告警；内核恢复内置版本后可回滚。指标：7 个负向用例全拒；未验前不得写“已更新/已验签”。 | 文档 + 项目 ROADMAP 6.2 |
| U-02 | 新手帮助（可搜索，电脑版左下头像菜单）、查看日志→复制全部（登录信息打码）、导入旧版数据（`使用文档/新手帮助.md`、README）；Luma：两入口均无帮助/日志入口，`diagnostics.export_diagnostics` 只有 API；无旧版数据导入。 | P2 | `diagnostics.py`、新帮助面板、SettingsOverlay；文档/帮助内容需单独安全审查 | 工作台设置或头像/帮助入口可打开离线帮助（搜索/分类/无外链自动打开）；“查看日志”读取脱敏日志并可复制；导出包仅含白名单字段（无路径/用户名/链接）；旧版数据导入在隔离目录演练并保留备份。指标：帮助 1/1、日志复制 1/1、导出包隐私扫描 0 敏感字段。 | 文档 + ROADMAP 6.2 |
| U-03 | 右键菜单 6 项：下载片段…、抓取评论、从网页里找视频…、移至分区、详细信息、上传到谷歌云盘、重命名（`功能说明.md`）。Luma：经典与工作台均无右键菜单（静态扫描无 `QMenu`/contextMenu，仅托盘菜单 3 项）；部分动作以按钮存在（片段/评论样本/网页媒体/详情缺失）。 | P2（产品取舍） | `PosterStage`/`TransferRow`/`TimeFilmArchive` 右键手势与共用动作；上传 Google Drive/重命名含云与文件操作，需单独授权与隐私评审 | 若决定提供：右键结果卡/队列/历史弹同类动作且复用现有 handler，危险操作（重命名/上传）确认与范围提示；若不提供：在对照记录明确“有依据地不适用/不做”，不得默认算持平。指标：文档列 6 项逐项有/无结论；隐私类 0 自动上传。 | 文档（仅特性声明）/静态 |
| U-04 | B 站动态与专栏图片解析下载（v2.9.2 新功能：贴分享链接→原图一次下完/可选几张）；Luma：静态搜索无 B 站动态/专栏（opus/article）图集模块，`gallery` 仅抖音/快手/X/Instagram/小红书；`ChannelRail` 提示“视频、分集与合集”。另 v2.9.2 修复 X `/video/N`：Luma 已由 `x_gallery.indexed_ref` 支持（`:157-171`，测试含 `/video/1`）——此项已追平（静态）。 | P2 | 新 `bilibili_opus_gallery.py` + worker/gallery 路由 + `controller.py`；真实账号/公开页未验 | 公开动态/专栏链接（离线夹具帧）→ 列出图片数量/顺序/失效项→ 勾选部分→按 `#media`/序号入队并保存到同名文件夹；多图失败只补缺项；纯文字动态给原因；X 指定媒体序号已支持回归保持。指标：与官方描述的能力 3 项（一次全下、挑图、顺序）均有测试；真实链接标未验。 | 文档 v2.9.2 Release/功能说明 + 静态 |
| U-05 | 其它公开能力/差距：合并与转换进度百分比+预计时间（v2.9.2 改进；Luma 后处理多为阶段文字，见 `WINDOWS-REVIEW-2026-12-19.md` 借鉴顺序 2）；精确剪切/重编码压缩预设、HDR 开关/实际 HDR 取证、弹幕 60/120 帧与更高范围、按平台/作者自动分目录、Google Drive 备份、视频号元宝登录（Luma 已做授权窗但未验）（功能说明/项目 ROADMAP §6.4）。 | P2/P3 | 分项单独立项：`worker.py`/后处理事件、`clip_download.py`、`video_output.py`、设置目录模板；每项需独立样本与未验边界 | 每项按 ROADMAP §6.4/评审建议的定义验收：真实处理时间戳进度（无匀速伪进度）、精确剪切样片首尾与重编码对照、HDR 播放器取证、弹幕帧率参数入队、目录模板样例；未取证前保持“未验”，不并入替代通过。 | 文档 + 项目评审/ROADMAP（未验） |

*说明：上游 v2.9.2 Release 页列出的“安卓版长视频修复/转 MP4 加速/安卓仅音频开关”属 Android 端，不在本次 Windows 替代矩阵内；不据此评估 Windows 达标。*

---

## 5. 此前审计 17 条映射、去重与漏项

### 5.1 “此前审计 17 条”口径

三份 `.tmp/audit126` 报告中去重后的**可处理缺陷**恰为 **17 条**：工作台报告 F-01–F-08（8 条，F-09/F-10 为信息项）；网盘报告 H1、H2、M1、M2、L1（5 条）；B 站报告 F1–F4（4 条，F5 信息、F6 未验、F7 未验/信息）。下表逐条映射到本矩阵并标出去重：

| 来源 | 原编号/摘要 | 本矩阵编号 | 去重/拆分说明 |
|---|---|---|---|
| 工作台 | F-01 主卡不随勾选集 | L-16 | F-08 的“查看合集/返回当前视频”同根，**并入 L-16**，不另计 |
| 工作台 | F-02 附件未接线 | L-13 | F-03 曾把附件算进“重启丢失”，已按审计 §7.1 只计真实接线项：附件仅归 L-13 |
| 工作台 | F-03 选项不持久化 | L-14 | 与 F-02 不重叠；本项是路线图/审计增强（经典也不持久），已标“非经典原样” |
| 工作台 | F-04 键盘动作缺失 | L-09 | 经典快捷键缺失部分另立 L-10 |
| 工作台 | F-05 选集筛选/范围/反选 | L-15 | 与媒体组“多选焦点”不同功能（过滤/范围 vs 主卡同步），不合并 |
| 工作台 | F-06 合集弹幕/区域 | L-17 | 审计 §7.1 修正后仍保留（区域硬编码 100 + 与字幕/片段可用性不一致） |
| 工作台 | F-07 updateParams 接受禁用模式 | L-18 | 与 F-06 不同触发面（禁用模式校验 vs 合集上下文），不合并 |
| 工作台 | F-08 经典批量能力无入口 | L-19、L-20、L-21、L-22、L-23 | 拆为 5 条（画质上限、B 站批量设置、图集批量补下、展开分 P、批量命名/批量语义）；“查看合集”并入 L-16 |
| 网盘 | H1 磁力/BT 不接通+文案 | L-37 | 纯文案部分随协议修复验收，不单列 |
| 网盘 | H2 saveSettings 结构错误 | L-38、L-34 | L-38=协议修复；L-34=UI/回读/接线，验收合并但保留两编号方便分工 |
| 网盘 | M1 托盘/通知/全局快捷键 | L-01、L-02、L-03 | 拆 3 条：关闭保活、完成通知、热键；设置项缺入口由 L-04 承接（M1 原含“设置无控件”） |
| 网盘 | M2 保存路径覆盖 | L-39 | 与 L-04 的去重：L-04 只计设置 UI 缺项，路径行为缺陷只归 L-39 |
| 网盘 | L1 引擎参数/UI 悬空+主题会话 | L-34、L-08 | L1 的引擎参数归 L-34；`contrast` 仅会话/系统主题归 L-08（后者是经典设置对照） |
| B站 | F1 音频模式隐藏视频芯片 | L-29 | 与 F2 同根（音频输出模式状态）合并为一个编号两场景 |
| B站 | F2 音频模式跨链接粘滞 | L-29 | 同上；期望值在 L-29 验收中分别列 |
| B站 | F3 `video_default_output` 经典读/工作台不读 | L-05 | 与工作台/网盘组旧报告同点；只保留本编号，不重复计 |
| B站 | F4 未登录提示固定 480P | L-30 | 观察为“提示与真实档位矛盾”，独立编号便于测试文案来源 |
| B站 | F5 胶囊点击为设计行为（信息） | — | 不列为缺陷；在 L-29 验收中要求显式提示/可逆而非仅改样式 |
| B站 | F6 真实账号未验、F7 合集结构/另一作品未验 | — | 归入第 7 节未验清单 |
| 工作台 | F-09 保存封面状态边界（信息） | L-31 | 审计 §7.2 增补“保存 A 封面”语义，升级为 P2 交互歧义项，但**不计入 17 条缺陷** |
| 工作台 | F-10 分P时长 -1（信息） | L-32 | 审计 §7.7 修正为临时展示；信息项，建议顺手处理，不计入 17 条 |

### 5.2 审计 17 条之外的新增漏项（本轮找出）

- 桌面/设置：L-04 的目录/视频目录/单视频默认输出/关于/跟随系统、L-06 首次引导与 `first_run_done` 跨入口迁移、L-07 关于/版本/第三方声明/赞赏。
- 输入/入口：L-11 拖放/二维码图片粘贴/多文件、L-12 普通网页媒体显式入口。
- 媒体呈现：L-24 图集缩略图/大图/实况/背景音乐/X 动图格式、L-25 视频详情与媒体详情复制保存、L-26 自定义输出确认、L-27 `expected_size` 空间预检、L-28 直播预设 15/120/180/360。
- 批量语义：L-23 中“`addAllReady` 沿用当前输出模式且扫描合集/多P/直播”与经典 `add_all_ready` 强制完整视频并跳过的差异（**不是** F-08 的简单重复，应作为行为缺陷/产品决策点，务必在 L-23 验收前定案）。
- 队列/网盘：L-33 来源筛选 UI、L-35 网盘恢复、L-36 诊断展开、L-40 PikPak、L-41 提交冲突/空间拦截。
- 历史：L-42 清除封面缓存未绑定、L-43 重新关联确认缺失。
- 上游：U-01–U-05。

### 5.3 经典版自身缺口（不要求工作台“复刻”的项）

- 经典“视频下载”独立页是统一入口的简化单链接流程，工作台四路由合并为工作台页：保留能力即可，不要求保留重复页面。
- 经典无右键菜单（仅托盘菜单）、无诊断导出 UI、无更新检查、无帮助/日志、无 B 站动态/专栏、无订阅/资源库/工具箱（这些是 Luma 已领先工作台或规划项）：不要为了“对照经典”把缺失补回经典。
- 经典 `history.relocate` 允许同名但不同内容确认后关联，工作台指纹更严：L-43 是取舍点，不能简单判工作台“错”；若保留更严策略，应给明确确认说明而非只给失败 toast。
- 经典 UI 的单视频默认输出 `video/audio/cover`、视频独立目录、托盘等是 workbench 必须继承的语义；经典不支持的 `heightLimit` 单条语义、workbench `local_transfer` 持久化等以 workbench 文档为准，不反推经典。

---

## 6. 分批执行顺序（先阻断，后收尾；每批退出条件可测）

> 协调约束：`controller.py`、`PosterStage.qml`、`EpisodePicker.qml`、`InspectorPod.qml` 由媒体组独占/共享，`next_ui/pan_parity.py` 由网盘组在改；**新组不要并行改这些文件**。建议等媒体组提交（或明确释放）后，由协调者把“桌面/设置/输入/批量/历史”拆分给下一个实现组，并在每批前重读快照、重跑基线（72+17）与本组 `probe_settings_keys.py`。

### B0 · 基线冻结与接线准备（协调者，0.5 组）

- 接受/复核媒体组、网盘组交付与 patch；把 `pan_parity.py`（及 media 组新接口）接入 `controller.py`/QML；更新本组快照 hash（旧 `snapshot_start.sha256` 仅代表 12:10 状态）。
- 用独立成品验收套件组的黑盒夹具建立“失败基线”；确认 `test_next_ui_contracts/integration/motion` 仍为 72+17 通过，且新实现不改弱既有断言。
- 退出条件：两组在改项项完成接线并有离线证据；否则保持“未完成”，不得把 L-16/L-29/L-30/L-34/L-37/L-38/L-39 标通过。

### B1 · P0 替代阻断一：窗口生命周期、托盘、通知、热键与设置中心（L-01–L-08，未覆盖）

- 顺序：L-01（关闭保活/托盘）→L-02 通知→L-03 热键→L-04 设置中心（目录/默认输出/通知/托盘/热键/关于）→L-05 默认输出生效→L-08 跟随系统→L-06 引导与 `first_run_done`→L-07 关于/版本/声明。
- 退出条件：不修改系统设置/不注册真实开机项（热键注册仅在本进程测试，用隔离/可释放）；关闭窗口 1 个运行任务不取消；设置 10 键可读写；单视频默认输出三态；新用户引导一次且跨入口标志一致；界面显示版本与第三方 5 组件。
- 主要指标：见 L-01/02/03/04/05/06/07/08 各行 ≥ 90% 项有离线实测记录；0 真实用户 AppData/注册表副作用。

### B2 · P0 替代阻断二：附件与媒体主流程收口（L-13、L-16、L-17、L-29、L-30、L-31、L-32）

- 在媒体组交付之上：接 L-13（Inspector 附件开关 + `enqueueEntry` 组装 `attachments/embed/area` + 逐项子任务/内嵌）；复测 L-16（A/B 色/频率/CID/封面/命名/落盘）；L-17 弹幕区域/可用性；L-29 音频模式常显可逆/切链不粘；L-30 档位提示；L-31 封面保存语义。
- 退出条件：审计 §7.2 的 16 个双样本场景及 4 件套+内嵌输出全部对齐；0 错集/静默降级/零效果开关；L-17 9/9 一致。
- 主要指标：见各行；以离线本地 A/B 样本 + 真实 worker/ffprobe 为准，真实账号不冒充。

### B3 · P0–P1 键盘与输入（L-09、L-10、L-11、L-12，未覆盖）

- 先 L-09（契约 2.4 键位 + EpisodePicker 焦点/Keys）→L-10（F5 等）→L-11（拖放/二维码/多文件）→L-12（普通网页媒体显式入口，预览桥共享，需负责人）。
- 退出条件：契约键位 100% + 真实 QTest 按键 0 误触发；拖放 4 类 + 粘贴图片 1 类；普通网页帧可识别入队且不误接管专用链接。
- 指标：L-09 契约键回 True；L-11 5/5；L-12 1/1 桩帧。

### B4 · P1 批量、命名、图集、详情与输出确认（L-15、L-19–L-28，未覆盖）

- 顺序：L-15 选集筛选/范围（EpisodePicker 媒体组文件，需先协调）→L-19 批量画质上限→L-23 批量命名/`addAllReady` 语义定案→L-20 B站批量设置→L-21 图集批量补下→L-22 分P展开→L-26 输出确认→L-27 expected_size→L-25 详情/大图→L-24 图集缩略图/实况/X 动图→L-28 直播预设。
- 退出条件：每项独立离线用例；批量混合 4 类输入不静默丢失/重复；输出确认预览与落盘一致；图集 5 站呈现分类计数一致；详情复制保存 3/3；无半成品。
- 指标：见各行。

### B5 · P1/P2 队列与网盘收尾（L-33–L-36、L-40–L-41 + 复核 L-34/L-37/L-38/L-39）

- 集成网盘组：L-37/L-38/L-39/L-34 接线与真实引擎/模拟引擎往返；补 L-33 来源筛选、L-35 网盘恢复、L-36 诊断展开、L-41 冲突/空间拦截、L-40 PikPak 入口/文案。
- 退出条件：真实随包 `pan-engine.exe` 协议探针（隔离 `-data`，不联网/不登录）与模拟服务双证；磁力/种子四类输入 4/4 或明确引擎能力阻塞；`saveSettings/getSettings` 往返一致；双目录重启保持；冲突/空间拦截 2/2；恢复面板 3/3。
- 指标：审计 H1/H2/M2 复现全部转通过；否则保留未完成并写原因。

### B6 · P2 持久化与历史收尾（L-14、L-42、L-43）

- L-14 参数持久化（`settings.py` 白名单需协调；先设计 schema/兼容/损坏回退）→L-42 清除封面缓存 UI→L-43 重定位确认取舍。
- 退出条件：重启读回白名单 100%；缓存清理保留历史/文件；重定位确认/取消/拒绝 4/4 且不移动文件。
- 指标：见各行。

### B7 · 上游 v2.9.2/路线图对标（U-01–U-05，P2/P3，不与替代阻断并行抢资源）

- 先做无外部依赖的：U-02 帮助/日志脱敏/诊断导出 UI、U-03 右键产品决策、U-04 B 站动态/专栏离线夹具与模块、U-05 分项（进度 ETA/HDR/精确剪切/自动分目录）；U-01 更新服务端/签名需单独立项与授权。
- 退出条件：每项先有“不做/做/阻塞”的负责人结论与证据，未验项保留“未验”，不写全面达标。
- 指标：按各行 + ROADMAP §6.4 门槛。

---

## 7. 对标总指标与未验清单

### 7.1 替代验收总门槛（建议由协调者在 B1–B6 完成后统一核对）

| 维度 | 指标（可复算） |
|---|---|
| 入口覆盖 | 经典 5 页、设置中心 10 键、3 子对话框外的全部功能入口（登录类、关于、引导、调度、恢复、输出确认、选集筛选、图集预览/补下、B站批量、详情/大图、清除缓存）在工作台都有可发现入口；L-01–L-43 全部有状态（通过/明确不做/阻塞），**0 个“只声明不生效”参数**（L-13 五个附件开关优先） |
| 数据安全 | 关窗/取消/失败/重启不丢任务、不误删、不写用户未指定目录；`expected_size`/空间不足/路径冲突在提交前拦截；历史重新关联不移动文件；隐私字段不进入 QML/日志/导出 |
| 任务正确性 | 审计 §7.2 双样本（A 红 720 1.2s 440Hz/30280；B 蓝 480 2.2s 880Hz/30232）：主卡、选集、音轨、字幕、弹幕、封面、命名、模板、落盘全部对应所选 B；0 串集/静默降级；附件 4 件套+内嵌 5/5；60 集 A→B→A 异步旧回包 0 覆盖 |
| 操作与可访问性 | 契约 2.4 键位全部生效；关键路径（粘贴→解析→勾选→入队→完成→定位）鼠标点击数不多于经典；聚焦所在层级 Esc 永不退出应用 |
| 持久化与迁移 | 经典 `settings.json` 10 键可被工作台读写；未知键保留；工作台不覆盖视频/网盘目录；重启后参数/任务/历史/目录符合约定；跨入口 `first_run_done` 一致 |
| 验证边界 | 全部“通过”均附离线命令/日志/断言；真实账号、公网、可见桌面/D3D11、安装版/升级、干净 Windows 仍单列未验；本矩阵不以既有 72+17 测试通过代替新条目验收 |

### 7.2 未验 / 环境限制（不得当作通过）

- 真实 B 站（非大会员/大会员）、YouTube（登录/播放列表）、抖音/快手/X/Instagram/小红书、微信视频号（元宝授权）、百度/夸克/123/MEGA/PikPak 的真实账号、真实公开页与真实下载；全部本组结论基于静态或隔离离线桩/本地帧，未联网下载（除官方资料读取）。
- 真实随包 `pan-engine.exe` 的磁力/BT 下载能力、`saveSettings` 兼容版本、取消/恢复接口：由网盘组以隔离引擎探针为准；本组只引用审计 H1/H2 已有结论，未复跑。
- 可见桌面、D3D11 实机观感、真实高 DPI/150% 系统设置、屏幕阅读器、中文长路径、非 ASCII 安装路径、干净 Windows 标准用户安装/升级/回退、SmartScreen/签名：本机无干净环境（长期记忆/`docs/KNOWN-ISSUES.md`），未验。
- 系统托盘可用性（某些桌面环境 `QSystemTrayIcon.isSystemTrayAvailable()` 为 false）、Windows 全局热键注册冲突与其他程序占用：需可见桌面另行验收；本组只做了 API 缺失与代码路径核对。
- QML 离屏渲染的 `graphicsApi` 恒为 Software、`MultiEffect` 模糊被跳过、offscreen 动画不推进（长期记忆）：本组未做视觉/动效验收；L-24 缩略图/大图、L-26 预览弹层等后续需按项目规则用离屏 + 真实桌面分别记录。
- 上游 v2.9.2 对标项（U-01–U-05）：仅公开文档/Release 说明与静态源码对照，**未运行对方软件**，无同机同链同账号证据；所有 U 项保持未取证/未验。

---

## 8. 下一组所需接线说明与共享文件边界

### 8.1 给下一实现组（B1/B3/B4/B6）可直接引用的接口

1. **桌面生命周期/托盘/通知/热键**（建议新 `link_downloader/next_ui/desktop_parity.py`，不改经典 `tray.py/hotkey.py`）：
   - 复用 `tray.TrayIcon`（`QSystemTrayIcon`、`app_icon()`、`showMessage`）和 `hotkey.GlobalHotkey`（`supported/register/unregister/activated/error`）；
   - 需要 `app.py` 在 `create_production_engine` 后、`app.exec()` 前创建，并在窗口 `closing`/`QQuickWindow.closing` 拦截：`minimize_to_tray=true` 且非真正退出时 `event.ignore()` + 隐藏 + 首次提示；真正退出时才 `ctrl.shutdown()`（当前 `app.py:124` 是 `app.aboutToQuit.connect(ctrl.shutdown)`，Qt 默认关闭最后窗口触发 quit，必须显式拦截 QQuickWindow 关闭事件或 `setQuitOnLastWindowClosed(False)` 并在托盘退出时 `app.quit()`）。
   - 设置槽建议：`minimizeToTray/notifyOnComplete/hotkeyEnabled/hotkey` 属性 + `setMinimizeToTray(bool)/setNotifyOnComplete(bool)/setHotkeyEnabled(bool)/setHotkey(str)`，通过 `SettingsStore.set` 持久化；`SettingsOverlay.qml` 增加对应 4 个控件与校验提示（热键占用时保留旧值与错误提示）。
   - 通知触发复用经典规则：`video_queue.changed` 仅 `status=="completed"` 且任务不在初始已完成集合；网盘仅本次会话从 queued/running/paused/cancelling 进入 completed；初始加载/重启不弹；`notify_on_complete=false` 关闭。
2. **设置中心**（建议 `next_ui/settings_parity.py` 纯逻辑 + QML 展示；不直接改 `settings.py` 键表则需协调者批准）：
   - 读取：`SettingsStore(DATA/settings.json)`；键与 `settings.py:22-33` 对齐；`video_directory` 为空=跟随默认；`video_default_output` 校验 `{video,audio,cover}`；`theme` 接受 `{system,light,dark}` 映射到工作台 `day/night` 与跟随系统（监听 `QGuiApplication.styleHints().colorSchemeChanged`）。
   - 目录选择继续用 `QFileDialog.getExistingDirectory`；保存前 `Path.is_absolute() and is_dir()`（复制 `settings_page.py:284-300` 校验）。
   - `video_default_output` 生效点：单个 `mode=="single"` 视频 `metadataReady` 后且非批量 `outputMode` 默认；不要影响 `addAllReady`（批量保持 video/按 L-23 定案）。
3. **附件（L-13）**：等媒体组提供的 `withCover/withSubtitle/withDanmaku/embedSubtitle/danmakuArea` 参数接口；在 `enqueueEntry` 的 `op=="download"` 且单条非批量分支构造：
   - `attachments = {}`；封面 `download_cover=True`；字幕 `download_subtitle=subtitle_download.normalize_track(subtitleTrack)` 仅当前单视频且 track 合法；弹幕 `download_danmaku=True` + `area=danmakuArea`（0=原始 XML 或按枚举）；`embed=True` 只在 `withSubtitle` 且有合法 track。调用 `video_queue.enqueue(url=..., name=..., directory=..., height=..., operation="download", attachments=..., embed=..., area=..., skip_existing=..., output_stem=..., expected_size=...)`；`video_queue.enqueue` 已内建子任务与内嵌命名（`video_queue.py:655-812`；子任务 `parent_id`；内嵌子任务 `embed=True,name="{name}（内嵌字幕 MKV）"`）。
   - 子项成功/失败/HISTORY 绑定由队列完成；UI 需给出“随视频附件独立重试”的入口（可先接已有 retry）；批量不得带附件。
4. **键盘（L-09）**：扩展 `controller.handleKey` 先按当前 `focusRegion`/路由分派（契约 2.4 表）；`Main.qml` 已把非 Ctrl 键在无焦点时交给 `handleKey`（`:93-101`），`EpisodePicker.qml` 给 delegate 加 `focus: true`/`activeFocus`/`Keys.onSpacePressed/onUpPressed/...` 或把焦点交给 GridView 统一处理；不要吞掉 TextInput/TextArea 的字符/方向键（保留 `Main.qml:92` 的保护条件）。测试可用 `QTest.keyClick(win, Qt.Key_Space)` 与 `QQuickItem.forceActiveFocus()`。
5. **普通网页媒体（L-12）**：复用 `preview_bridge.start_inspect(..., force_web=True)`（`:254-263`，已有）但需要入口与请求触发：建议在 `controller` 增加带 `force_web` 的解析方法（媒体组增补 `triggerParseAll(force_web=True)` 或独立 slot），`pick_inspect_operation` 保持自动默认路由不变；UI 在命令坞多行/工具或结果行加“识别网页媒体（普通页）”，非 `web_page` 链接按经典原因隔离。依赖 `preview_bridge.py` 共享，须先获负责人同意。
6. **拖放/二维码（L-11）**：QML 侧 `DropArea`（`CommandDock`/`Main.qml` 根部）接 `onDropped` 读 `drop.urls` 与 `drop.text`；图片/二维码交给 Python 新模块（复用 `import_links.real_qr`/二维码解码，限制大小/像素/超时，不写日志）；建议 `import_parity.handle_drop(paths, text)` 与 `handle_clipboard_image(QImage)` 返回 `(lines, notes, errors)`，控制器再 `appendMixedText`；参考 `link_page.py:916-980` 与 `import_links`。
7. **批量命名/输出确认/详情（L-23/L-26/L-25）**：复用 `output_plan.render_stem/plan_path/batch_output/preflight`、`ui.batch_naming` 的预设常量、`ui.output_options` 模型、`video_queue.enqueue_outputs`（原子）；不要重写命名清洗与空间逻辑。不要从 QML 读取真实文件路径/URL；展示字段过白名单。
8. **网盘/队列（L-33/L-35/L-36/L-41）**：等待网盘组模块接口；`sourceFilter` 模型已支持（`models.py:1746-1757`），在 `QueueWorkspace.qml` 增加来源芯片/下拉即可（保留空态 reset）；`openPanRecovery` 当前只是别名，需接 `pan_parity` 的任务列表/恢复/清理；`panDownloadSelected` 增加 `conflict(entries)`/空间检查前置于首个 `addShareTasks` 请求（当前分块循环在 `controller.py:3790-3935`）。
9. **历史（L-42/L-43）**：`clearCoverCache` 已有槽，只需入口与确认（容量查询可加 `controller.cacheUsage()` 读 `preview_bridge`/`StageImageProvider`/`PublicCovers`）；`historyRelocate` 在调用 `HistoryBridge.relocate` 前加确认参数与已选记录二次校验（参考 `history_page.py:447-495` 的 `stale` 检查）。

### 8.2 共享文件边界（必须由协调者决定，不要自行改）

| 文件 | 现在/在改归属 | 本文涉及需要改它的编号 |
|---|---|---|
| `link_downloader/next_ui/controller.py` | **媒体组独占**（在改） | L-01–L-12、L-19–L-28、L-33–L-36、L-42–L-43（除纯 QML 外均需接槽） |
| `link_downloader/next_ui/qml/{PosterStage,EpisodePicker,InspectorPod}.qml` | 媒体组独占/媒体专属（在改） | L-13、L-15、L-19–L-31、L-12（入口）等 |
| `link_downloader/next_ui/pan_parity.py`（新） | **网盘组在改，12:56 未接线** | L-34、L-37–L-39、L-40/L-41（建议） |
| `link_downloader/next_ui/qml/{PanLibrary,PanOpticalAxis,PanAuthOverlay}.qml` 等网盘独占 QML | 网盘组保留 | L-40/L-41/L-39 部分 UI |
| `link_downloader/next_ui/app.py` | 无组负责（本组未改） | L-01、L-02、L-03、L-06、L-07 |
| `link_downloader/next_ui/qml/{Main,CommandDock,SettingsOverlay,QueueWorkspace,TimeFilmArchive,ChannelRail,TransferRow}.qml` | **共享 QML**（两组均不改） | L-01–L-12、L-33–L-36、L-42–L-43 等 |
| `link_downloader/next_ui/{models.py,preview_bridge.py,accounts.py,image_provider.py,tokens.py}` | 无组明确独占（仅读取） | L-24–L-25、L-33、L-12（`preview_bridge`） |
| `link_downloader/settings.py`、`link_downloader/tray.py`、`hotkey.py`、`about_dialog.py`、`onboarding.py`、`ui/*` | 经典/共享模块；**本组与实施组不得改经典版**；新工作台可 import 复用 | L-04、L-06–L-08、L-14（若加键）、L-20/L-21/L-23/L-26 复用 |
| `docs/plans/LUMA-DESKTOP-PARITY.md` | **本组独占新建**（已写） | 全部 |
| `docs/NEXT.md`、`ROADMAP.md`、`REVIEW-FIXES.md` 等其他文档 | 不属本组，未改 | 需要交接更新由协调者执行 |

---

## 9. 本组交付物与复现

全部位于 `.\.tmp/parity127/经典版全量对照/`（源码改动仅本组新增 `docs/plans/LUMA-DESKTOP-PARITY.md`）：

- `report.md`：本组交接报告（摘要、文件/接口、证据、命令/结果、未验项、接线）。
- `snapshot_start.sha256`：12:10 起始 40 文件摘要；`scan_parity.py` → `evidence_static.json`（静态扫描）。
- `probe_settings_keys.py` → `evidence_settings_keys.json`、`work/`（隔离 HOME/AppData/TEMP；真实控制器实测设置/主题/键盘/持久化）。
- `baseline_next_ui.log`（72 tests OK，rc=0）、`baseline_motion.log`（17 tests OK，rc=0）。
- 引用证据：`.tmp/audit126/工作台功能与选集核查/report.md`（含 §7）；`.tmp/audit126/网盘队列及其他功能核查/report.md`；`.tmp/audit126/B站仅音频溯源/report.md`；`docs/plans/REVIEW-FIXES.md`；官方 URL 见第 1 节（访问日期 2026-12-21）。
- 复跑本组：
  - `./.venv/Scripts/python.exe -B .tmp/parity127/经典版全量对照/scan_parity.py`
  - `QT_QPA_PLATFORM=offscreen ./.venv/Scripts/python.exe -B .tmp/parity127/经典版全量对照/probe_settings_keys.py`
  - 基线测试（注意先重定向 TEMP 到本组 `work/` 或使用 `--basetemp` 风格隔离）：`QT_QPA_PLATFORM=offscreen PYTHONPATH=.\tests ./.venv/Scripts/python.exe -B -m unittest -q test_next_ui_contracts test_next_ui_integration` / `... -q test_next_ui_motion`

---

## 10. B1 实施证据（2026-12-21，离线/离屏，托盘与全局热键为可注入替身）

> 实施边界：仅改 `link_downloader/next_ui/app.py`、`link_downloader/next_ui/desktop_parity.py`（新）、`link_downloader/next_ui/qml/DesktopPrompt.qml`（新）、`qml/Main.qml`（仅桌面生命周期段：`desktopBridge` 安全绑定、桌面提示挂载、prompt 打开时 Esc 关闭提示）、`qml/SettingsOverlay.qml`（仅桌面项：跟随系统、桌面与通知、目录、默认输出、热键、退出、关于；无 `desktop` 上下文时整段隐藏）、`tests/test_parity127_desktop.py`（新，33 项）与本矩阵；未改经典版、`controller.py`、`models.py`、`media_parity.py`、`pan_parity.py`、`video_queue.py`、`settings.py`、`tray.py`、`hotkey.py` 或其他组测试。证据目录 `.tmp/parity127/B1/`，隔离根 `.tmp/parity127/B1/work/`。

**实施前后对照组（真实离屏 `QQuickWindow` + 本地慢速可控任务，未连真实桌面）**

| 场景 | 修复前（`baseline_close.json`，直建引擎未接 `desktop`） | 修复后（`probe_after_close.py` → `after_close.json`，走生产 `create_production_engine`） |
|---|---|---|
| 托盘可用（注入 `FakeTray`）关窗 | `win.close()` → 窗口 `visible=false` 且事件循环退出 `rc=0`，任务仍 `running`、无成品、磁盘 `running`；生产入口 `aboutToQuit→ctrl.shutdown` 还会 `worker.cancel()` | 关窗后窗口隐藏、事件循环不退出、`cancel_called=0`、任务继续到 `completed` 且 `slow.mp4`（2276 字节）落盘；托盘首次提示 1 次、完成通知 1 次；`showRequested` → `window_visible=true`；再次关窗不重复提示 |
| 托盘不可用（offscreen 真实 `isSystemTrayAvailable()==False`）运行中关窗 | 同上（窗口消失、进程退出路径） | 窗口保持 `visible=true`、`prompt_kind=close_no_tray`、`cancel_called=0`、任务仍 `running`；`cancelPrompt()` 后任务继续到 `completed`；`confirmPrompt()` 后任务 `paused`、`cancel_called=1`、`active={}`、`queue.lock` 已释放、磁盘 `video-tasks.json` 状态 `paused`、无成品、退出回调 1 次 |
| 退出后重启恢复 | 磁盘遗留 `running`，重启 `VideoQueue.load()` 改 `paused` 需手工重试 | 安全退出落盘 `paused`；新 `VideoQueue`/新控制器同目录读回 `paused`、`writable=true`、历史完成不弹通知（0）；`retryTask("video:<id>")` → `completed` 且成品存在、通知 1 次、`warnings=[]` |

**逐项 L-01–L-08 状态（B1 范围）**

| 编号 | 状态 | 离线实测证据（`tests/test_parity127_desktop.py` 33/33 OK；`probe_after_close.py`） | 未验/限制 |
|---|---|---|---|
| L-01 关窗保活/托盘/恢复 | **已实现，离线实测** | `test_close_with_tray_hides_keeps_downloading_and_tray_restores`、`test_close_without_tray_keeps_window_and_prompts_then_cancel_completes`、`test_close_without_tray_confirm_pauses_persists_and_quits`、`test_prompt_confirm_cancel_buttons_in_real_qml`、`TestCloseBranches`（`minimize_to_tray=false` 运行中提示/空闲直接退出、空闲关窗隐藏不提示、`settingsRequested` 唤回并开设置）、`TestSingleInstance*`（重复启动唤回原窗口、不改首实例数据） | 真实系统托盘图标显示、菜单文字/点击、Windows 任务栏行为未验（替身注入）；D3D11 实机未验 |
| L-02 完成通知 | **已实现，离线实测** | `TestNotifications` 7 项：完成恰好 1 次、重复 `changed` 不重复、`notify_on_complete=false` 为 0、运行中切换生效、重启前已完成（video/pan）不补弹、pan 仅从 queued/running/paused/cancelling→completed 且去重、无托盘时回退可见 toast 且不创建隐藏托盘 | 真实 Windows toast/通知中心未验（替身 `notify` 记录）；系统通知被用户禁用时无 UI 证据，仅按 `notify_on_complete` 与 toast 回退 |
| L-03 全局热键 | **已实现，离线实测（替身）** | `TestHotkey` 5 项：启动 `hotkey_enabled/hotkey` 注册 1 次并 `activated→showWindow`；占用/无效失败可见 `hotkeyError` 不阻塞任务；无效组合拒绝且保旧值；改组合重新注册、占用失败回滚并恢复旧组合；禁用释放、退出只释放一次；不支持平台保持关闭 | 真实 Win32 `RegisterHotKey`、Windows 占用冲突、锁屏/隐藏窗口收到 `WM_HOTKEY` 未验（不调用真实注册）；`hotkey.py` 默认占位值来自经典默认，不在此记录 |
| L-04 经典设置 10 键 | **已实现，离线实测** | `TestClassicSettings`：预置 10 键+未知键启动读回（`theme=dark→themeTier=night`、托盘/通知/目录/视频目录/默认输出/热键），逐项写盘只改对应键、未知键与他键保留、重启读回；非法/相对目录拒绝不写盘；`chooseDirectory` 经注入 chooser；保存失败回滚并给 `settingsError`；`SettingsOverlay.qml` 真实点击切换托盘/通知/输出/跟随系统/热键启用/热键输入+应用/版本与 5 组件、写盘并重启读回 | `first_run_done` 只读保留（引导 L-06 不在本次范围）；真实 `QFileDialog` 未调用（注入 chooser）；QML 截图为离屏 Basic 风格、未做视觉改版 |
| L-05 单视频默认输出生效 | **已实现，离线实测（受共享控制器边界约束）** | `test_video_default_output_audio_applies_to_single_entry_and_user_override_kept`：启动 `audio` 生效→用户显式 `updateParams(video)` 后保持 `video`→改设置 `cover` 在活动条目上生效；批量 `addAllReady` 仍全部 `operation=download`（`test_video_default_output_does_not_affect_bulk_enqueue`）；有非默认 `workbench_params.outputMode` 时启动不覆盖 | 经典 `link_page.py:2842` 只在单视频解析完成时切 `audio/cover`；工作台由 `desktop_parity._apply_default_output_on_start`（仅 `workbench_params` 无显式非默认时）+ 控制器 `_on_settings_changed`/`activateEntry` 协同实现。批量/多选解析路径的完整单视频解析实测仍属 B2/L-13 范围（未验真实解析器） |
| L-06 首次引导 `first_run_done` | **已实现，离线实测（B1-followup）** | `tests/test_parity127_desktop_followup.py::TestOnboarding` 8 项：全新隔离配置首次启动显示 3 步（与 `onboarding.STEPS` 逐字一致）、“开始使用/跳过”真实 QML 点击关闭并写入共享 `first_run_done=true`、第二次启动/已有标志不显示、已有配置（无 `settings.json` 新建判新）不打断也不改写其设置、关窗/退出时写标志、写盘失败回滚并下次仍弹、`--quit-after-ms/--grab` 工具模式不显示也不写标志；`app.py::_desktop_options_for` 判定 `onboarding_fresh=not (root/"settings.json").exists()` | 经典 `--classic` 入口实际弹窗未实跑（仅用同一 `settings.json`/同一键读回验证）；引导视觉与 1200×910/高 DPI 观感未做视觉评审 |
| L-07 版本/关于/第三方声明/赞赏 | **已实现，离线实测（B1-followup）** | `TestAboutAndReward` 7 项：顶栏“关于”按钮与设置内“关于与第三方声明”按钮打开 `DesktopAbout` 面板（`desktopAboutTitle/Version/Tagline/Component×5/Notice`），版本串=`版本 0.0.0 · 未签名测试版`（`brand.VERSION/RELEASE_LABEL`）、组件 5/5 与 `about_dialog.COMPONENTS` 逐字一致、`NOTICE` 一致；关闭按钮与 Esc 均只关面板、不改任务/队列；赞赏入口仅在本地存在有效 `reward-code.*` 图像时显示，点击才显示本地图片（`RewardImageProvider` 本地服务，QML 无路径/无外链），不自动打开、无浏览器/外链/赞赏自动触发；无图时入口隐藏；无 `desktop` 上下文时全部隐藏且 0 warning | 经典独立 `AboutDialog` 窗口与 `RewardDialog` 放大查看未接（改为设置/顶栏入口 + 内联面板）；侧栏版本标签未加（顶栏“关于”内与设置内显示版本）；真实奖励图片文件未随仓库提供（`load_code()` 返回 None），仅用注入图像验证；未做视觉改版 |
| L-08 跟随系统主题 | **已实现，离线实测（注入系统模式）** | `TestTheme.test_follow_system_theme_and_live_change`：`theme=system` 时 `system_mode=dark→night`、切 `light→day`、`store.theme` 保持 `system`；显式 `light/dark` 覆盖系统且写盘；回 `system` 恢复跟随；`contrast` 会话级不被系统变化覆盖；`desktopTheme_*` 真实 QML 点击写盘 | 真实 Windows 深浅色切换/`styleHints().colorSchemeChanged` 实机未验（offscreen `ColorScheme.Unknown`，以注入 `system_mode_fn` + `refreshSystemTheme` 验证；真实信号连接已接代码路径） |

**B1 附加行为**：`SingleInstanceGuard`（数据目录 `QLockFile` 判主 + `QLocalServer/QLocalSocket` 投递激活；`run_next_ui` 在 `run_with_recovery` 前处理，`--grab/--quit-after-ms` 工具模式跳过守卫且禁用真实托盘/热键），第二实例打印“已在运行，已唤回现有窗口”并 `rc=0`，不启动引擎、不触碰首实例数据。`desktop` 上下文缺失时 `Main.qml` 的 `desktopBridge` 为 `null`、桌面设置段隐藏、`DesktopPrompt` 不显示，加载 0 warning（`test_main_qml_loads_without_desktop_context_and_prompt_hidden`）。

**B1 回归（2026-12-21 隔离环境运行，真实 AppData/Downloads 无新增）**

| 命令 | 结果 |
|---|---|
| `./.venv/Scripts/python.exe -B tests/test_parity127_desktop.py` | 33 tests OK（25.9s） |
| `... -m unittest tests.test_next_ui_contracts tests.test_next_ui_integration` | 72 tests OK（10.2s） |
| `... -m unittest tests.test_next_ui_motion` | 17 tests OK（10.4s） |
| `... -m unittest tests.test_subscriptions tests.test_toolbox tests.test_library_v1 tests.test_extension_bridge` | 50 tests OK（18.3s） |
| `... -m unittest tests.test_entry_defaults` / `tests.test_parity127_pan_bridge` | 15 OK / 35 OK |
| `... -m link_downloader --next-ui --no-engine --data-dir <隔离> --render-tier safe --grab <隔离>/shot.png` | `NEXT_UI_GRAB ok=True api=Software tier=safe startup_ms=346.8 warnings=0`，`rc=0` |
| `... -m link_downloader --next-ui --no-engine --data-dir <隔离> --quit-after-ms 400` | `rc=0`（守卫释放，data 下仅 `history.sqlite3`） |
| 真实 `%LOCALAPPDATA%/LinkDownloadDesktop` 核对 | 本轮 15:30Z 后无新增/无改动（settings 12-12、history 09:08、video-tasks 09:08、pan 09:10、cache 12:44 均为旧时间）；真实 Downloads 无新增 |
| `scripts/workspace_audit.ps1` | 见 `.tmp/parity127/B1/report.md` 实测行 |

**待后续/接线（不属 B1 修改范围）**：真实托盘/热键/D3D11/系统主题实机验收；侧栏版本与独立 `AboutDialog`/`RewardDialog`；`controller.py` 内启动默认输出的等价规则（当前由 `desktop_parity._apply_default_output_on_start` 在 `workbench_params` 为默认时补足）；`shutdown()` 多次调用与系统退出的幂等/暂停持久化由 `desktop_parity` 包装（`ensure_shutdown`/`sessionEnd`/`_shutdown`）保证，未改共享控制器与队列。

---

## 11. B1-followup 证据（2026-12-21）：系统退出误取消修复 + L-06 首次引导 + L-07 关于/版本/声明/赞赏入口

> 边界：只改 `next_ui/desktop_parity.py`、`next_ui/app.py`、`qml/Main.qml`（桌面段：顶栏“关于”、引导/关于面板挂载、Esc 路由）、`qml/SettingsOverlay.qml`（桌面段：关于入口按钮+标语）、新增 `qml/DesktopAbout.qml`、`qml/DesktopOnboarding.qml`、`tests/test_parity127_desktop_followup.py`（29 项）与本矩阵；`tests/test_parity127_desktop.py`（33 项）未改，原样通过。未改 `controller.py`（当前并行盘面 `c6aa7405…`，18:21 网盘接线中）、`models.py`、`media_parity.py`、`pan_parity.py`、`video_queue.py`、`settings.py`、经典文件、其他组测试/包；证据在 `.tmp/parity127/B1-followup/`（保留 B1 原证据，B1-followup 目录其外）。

### 11.1 修复前行为（隔离离屏、真实 `VideoQueue`、本地慢任务、模拟 Qt 会话退出/只触发 `aboutToQuit`）

- `probes/probe_old_exit.py`（日志 `logs/old_*.json`）：
  - 只触发 `aboutToQuit`（现路径 `desktop.ensure_shutdown → ctrl.shutdown → video_queue.shutdown`）时：`worker.cancel()` 被调 1 次，但 Qt 事件循环已退出，晚到的 `cancelled` 结果无事件循环派发；内存仍 `running`、`active` 仍含任务、`queue.lock` 仍被持有、磁盘 `video-tasks.json` 仍 `running`、无成品。新进程读回靠 `VideoQueue.load()` 把 `running` 改 `paused`，可以重试，但原进程退出时未落盘 `paused`/未释放锁，退出-回写顺序不受控。
  - 强制同步 `cancel()` 的 worker（`sync_cancel`）在旧路径下恰好能成 `paused`（事件在 `shutdown()` 同步派发），说明问题在于**是否等到事件派发/是否落盘**而非取消本身。
  - 直接 `ctrl.shutdown()` 同理：`cancel_called=1`、内存/磁盘均仍 `running`、锁仍持有、无成品。
  - 用户已点取消（`cancelling`）后旧路径：内存/磁盘仍 `cancelling`/`running`，锁持有，未落成 `cancelled`。
  - 晚到回包实验（`probe_shutdown_mechanics.py`：`cancel()` 后 800ms 才回 `cancelled`，`app.exec()` 返回后 `QTimer` 仍可触发、`processEvents()` 仍可用）：旧 `ensure_shutdown()` 一旦调用即返回（0ms），800ms 后晚到结果落在旧 `active` 之外/已退出流程，退出过程既不等也不采用。
- 修复前已存在但**未处理**的风险：`desktop.ensure_shutdown` 单次同步调用 `ctrl.shutdown()` 后不等待、不强制落盘、`shutdown()` 不处理晚到结果；`aboutToQuit` 多次触发时无统一出口；会话结束（`commitDataRequest`）未接；超时/写入失败/用户取消/完成竞态均无区分。

### 11.2 修复后行为（`desktop_parity._shutdown` 统一、有界、幂等）

实现（均在 `desktop_parity.py`，不改队列/控制器）：`_init_exit_hooks` 连接 `app.aboutToQuit → ensure_shutdown` 与 `app.commitDataRequest → _on_commit_data_request/sessionEnd`；`_shutdown(wait_ms, reason, allow_quit)` 先调用一次 `ctrl.shutdown()`（走既有 `queue.shutdown()` 的 `closing=True` 路径，正常取消回包→`paused`，已有 `cancelling`→`cancelled`，真实结果→`completed`），随后在**有界窗口**（`exit_wait_ms=2000` 默认，显式退出 `quit_wait_ms=5000`）内泵事件等 `queue.active` 清空；窗口到点仍未回：对每个活跃任务按当前状态强制落盘（`running/queued→paused`、`cancelling→cancelled` 且清 checkpoint，绝不复活用户已取消），`commit_task` 写盘，从 `queue.active` 摘除（之后晚到回包被 `VideoQueue.finished` 忽略）、解锁、释放热键/托盘/单实例，`allow_quit` 仅显式退出路径调用退出回调；重复 `aboutToQuit/commitDataRequest/ensure_shutdown/requestQuit/confirmPrompt` 只执行一次（`ctrl.shutdown` 与 `worker.cancel` 各 1 次）；晚到结果只记入 `lateOutcomes` 诊断，不改状态、不重复发布；写盘失败计入 `exitStats.save_failed` 仍继续解锁/退出、不无限阻塞。

### 11.3 逐场景对照（`tests/test_parity127_desktop_followup.py::TestExitSafety` 14 项，含子进程读回/硬中断）

| 场景 | 修复前（探针） | 修复后（测试/证据） |
|---|---|---|
| 只触发 `aboutToQuit`，运行中 1 个 + 排队 1 个 | 内存/磁盘 `running`，锁持有，取消 1 次无效 | `test_hooks_connected_and_abouttoquit_pauses_running_task`：内存/磁盘 `paused`、`active={}`、锁释放、`cancel_called=1`、退出回调 0、无成品 |
| 模拟会话结束（调用 `sessionEnd()`，即 `commitDataRequest` 槽） | 无此入口，走 `ensure_shutdown` 同旧结果 | `test_session_end_handler_pauses_running_and_keeps_queued`：运行→`paused`、排队保持 `queued`、`exitStats.reason=session`、`timed_out=false`、不调用 quit 回调、锁释放 |
| 重复信号（`sessionEnd`×2、`ensure_shutdown`、`aboutToQuit`、`requestQuit`、`confirmPrompt`） | — | `test_duplicate_signals_are_idempotent`：`ctrlShutdownCalls=1`、`shutdownAttempts=1`、`cancel_called=1`、仅 1 条 paused changed、`exitLog` 1 条 |
| 晚到取消回包（cancel 后 700ms 才回，窗口 120ms） | 不等、不落盘、可能晚到改写 | `test_late_cancel_reply_after_window_is_ignored_and_not_republished`：退出 <700ms、`timed_out=true`、强制 `paused`、锁释放、磁盘 `paused`；晚到回包后仍 `paused` 且只记 `lateOutcomes{outcome:"cancelled",hadFile:false}` |
| 晚到真实结果（cancel 后 500ms 仍回 `result`，窗口 100ms） | 窗口外完成会与出口竞态 | `test_late_real_result_does_not_replace_forced_paused_or_duplicate_publish`：已强制 `paused` 且无 `filePath`，晚到 `result` 被忽略（只记 `lateOutcomes{outcome:"result",hadFile:true}`），磁盘仍 `paused`、无任何 `completed`、不重复发布 |
| 用户明确取消（`cancelling` 后会话结束） | `cancelling`/`running` 残留 | `test_user_cancel_is_never_resurrected_as_paused`：强制 `cancelled`、清 checkpoint、磁盘 `cancelled`、永不改回 `paused`；`test_user_cancel_replied_before_exit_stays_cancelled`：取消回包先到→保持 `cancelled` |
| 完成竞态（退出前已完成） | — | `test_completion_race_before_exit_is_completed_not_paused`：保持 `completed`、成品在、无强制、通知恰好 1 次 |
| 写入失败（强制落盘时 `commit_task` 失败，窗口 80ms） | — | `test_save_failure_during_forced_persist_is_reported_and_bounded`：`save_failed=true`、仍摘除 `active` 并解锁、有界返回、不计入 `forced` |
| 同步 `cancel()` 回包 worker | 旧路径可成 `paused` | `test_exit_waits_for_synchronous_cancel_and_completes_quickly`：`timed_out=false`、`paused`、快速返回、无强制 |
| 显式退出（托盘“退出”→确认，窗口 500ms） | 原 `_finalize_quit` 先 `ctrl.shutdown` 后自等（不落盘/不超时） | `test_explicit_quit_path_still_bounded_and_persists`：`paused`、磁盘 `paused`、锁释放、退出回调 1 次、无 warning |
| 新进程读回并重试成品 | — | `test_new_process_reads_back_paused_and_retry_finishes`（子进程 `readback_child.py`）：`writable=true`、读回 `paused`、`retry`→`completed` 且真实成品存在、磁盘 `completed` |
| 硬中断（子进程被 `kill`，无任何优雅钩子） | — | `test_hard_interrupt_leaves_on_disk_running_and_new_process_recovers`（`kill_child.py`）：磁盘仍 `running`（未伪装）；新进程按 `VideoQueue.load()` 既有规则恢复 `paused`、`retry`→`completed` 成品存在 |

**边界说明**：硬中断（断电/杀进程）不是本次修好的路径——磁盘保持 `running`，靠既有 `load()` 改 `paused` 恢复；主动退出与会话结束才保证落盘 `paused`/`cancelled` 并释放锁。测试中会话结束均为直接调用 `sessionEnd()`/`aboutToQuit.emit` 的模拟，不触发真实关机/注销/锁屏，也不操作真实托盘；`commitDataRequest` 槽连接已通过 `sessionHooked`（`QObject.isSignalConnected` 可另行验证）确认，但由于测试 Python 内构造/发射 `QSessionManager` 会崩溃（PySide6 不可实例化），未在测试中发射该 Qt 信号本身。`QSessionManager.setRestartHint(RestartNever)` 仅在真实 Qt 传参时调用，测试未覆盖真实管理器。

### 11.4 L-06 首次引导（`TestOnboarding` 8 项）

- 全新隔离配置（无 `settings.json`）：`onboarding_enabled=True, onboarding_fresh=True` 时显示一次 3 步（与经典 `onboarding.STEPS` 逐字一致）；`first_run_done` 仅在关闭时写（非启动即写）；真实 QML 点击“开始使用”与“跳过”均关闭浮层并写盘 `first_run_done=true`；第二启动/已有标志不再显示。
- 已有配置（`settings.json` 存在或 `onboarding_fresh=False`，包括旧版本未写标志的老配置）：不弹、不改写其配置（`theme/minimize_to_tray` 与 `first_run_done=false` 原样保留）。
- 关窗/退出时引导仍开：先写标志再按关闭/退出策略（经典模态行为）；写盘失败：回滚为 `false` 并给 `settingsError`，下次启动仍显示引导；引导打开时任务运行中退出：同样 `paused` 且写标志。
- 工具模式：`app.py::_desktop_options_for(tool_mode=True)` 禁用引导；`--grab`/`--quit-after-ms` 实跑不写 `first_run_done`、不残留实例锁；`onboarding_harness` 默认 `onboarding_enabled=False`，原 33 项 B1 测试的隔离配置不受影响。

### 11.5 L-07 关于、版本、声明与赞赏入口（`TestAboutAndReward` 7 项）

- 入口：顶栏“关于”按钮（`desktopAboutButton`，仅 `desktop` 上下文存在时显示）与设置内“关于与第三方声明”按钮（`desktopOpenAbout`）打开同一 `DesktopAbout` 面板；面板显示标题、`版本 0.0.0 · 未签名测试版`、`TAGLINE`、5 组件（`PySide6 (Qt 6)/yt-dlp/FFmpeg / FFprobe/Deno/pan-engine` 与 `about_dialog.COMPONENTS` 逐字一致）、`NOTICE`；关闭按钮与 Esc 只关面板，不改任务/队列；运行中打开关于不影响任务完成（`test_about_does_not_touch_running_task_or_queue`）。
- 赞赏：无有效本地 `reward-code.*` 图（`load_code()` 当前返回 None）时入口隐藏、`showReward()` 无动作、不加载/不下载；有图（测试注入）时仅显示“赞赏作者”入口，不自动打开，点击后才显示本地图片（经 `RewardImageProvider` 本地服务，QML 无文件路径/无 URL），无浏览器/外链/支付/自动赞赏；关闭后关于仍开；Esc 先关奖励面板再关关于。
- 无 `desktop` 上下文（兄弟组隔离 harness 只注入 `stage`）：`DesktopAbout`/`DesktopOnboarding`/`DesktopPrompt` 均隐藏、顶栏“关于”隐藏、加载 0 warning。

### 11.6 回归（B1-followup，隔离环境，并行盘面 `controller.py c6aa7405…`）

| 命令 | 结果 |
|---|---|
| `python -B tests/test_parity127_desktop.py`（原 33 项，未改） | 33 OK（26.3s，`logs/b1_33_tests_latest.log`） |
| `python -B -m unittest tests.test_parity127_desktop_followup`（新 29 项） | 29 OK（39.8s，`logs/followup_tests.log`） |
| `python -B -m unittest tests.test_next_ui_contracts tests.test_next_ui_integration tests.test_next_ui_motion` | 89 OK（20.7s，`logs/regression_next_ui_latest.log`） |
| `python -B -m unittest tests.test_subscriptions tests.test_toolbox tests.test_library_v1 tests.test_extension_bridge tests.test_entry_defaults` | 65 OK（20.1s，`logs/regression_gateway.log`） |
| `python -B -m link_downloader --next-ui --no-engine --data-dir <隔离> --render-tier safe --grab <隔离>/shot.png` | `NEXT_UI_GRAB ok=True api=Software tier=safe startup_ms=353.2 warnings=0`，rc=0 |
| `python -B -m link_downloader --next-ui --no-engine --data-dir <隔离> --quit-after-ms 400` | rc=0，仅生成 `history.sqlite3`，无实例锁残留 |
| 真实双实例（先起交互式 `--next-ui` 窗口，再起第二 CLI） | 第一进程存活时第二进程 `rc=0` 且打印“已在运行，已唤回现有窗口”，首进程未受影响（`work/cli_second2`） |
| `scripts/workspace_audit.ps1` | `52 documents checked, 0 issues` |
| 真实用户目录核对 | `%LOCALAPPDATA%/LinkDownloadDesktop`、真实 `Downloads` 自 16:35Z 无新增；测试/探针全部在 `.tmp/parity127/B1-followup/` |

**本轮发现（并发）**：`18:21` 网盘组更新 `controller.py/PanOpticalAxis.qml` 期间，短暂出现 `PanOpticalAxis.qml` 对 `stage.panConfirm` 等未定义字段的 QML warning；已按最新盘面重跑全部回归通过、`warnings=0`。本组未改这些文件。另修复 `SingleInstanceGuard.try_start` 对不存在数据目录先 `mkdir`，使真实双实例验证成立。

**未验**：真实 Windows 关机/注销/锁屏/会话管理器信号与 `QSessionManager` 实参、真实托盘/通知/Win32 热键/系统主题/D3D11 实机、经典 `--classic` 引导弹窗与独立 `AboutDialog`/`RewardDialog` 窗口、真实奖励码图片、视觉与高 DPI 观感均未验。

## Candidate 2305

后续实施顺序与逐项验收条件见[下一阶段交付计划](LUMA-NEXT-STAGE.md)。下文保留 2305 的历史证据。

2026-12-21，Item 127 的隔离试用版本。第 4 节记录最初差距，以下列出本次复测范围。同一天的旧 ZIP、旧截图和隔离补丁不能作为本版本的通过证据。

| 用户路径 | 结果与边界 |
|---|---|
| L-09–12 输入和键盘 | 离屏实点多行输入、粘贴二维码、识别网页。图片识别只填草稿，点击后仅发一次网页识别。网盘方向键跳过面包屑，空格只勾当前文件。 |
| L-13–23 选集、批量与附件 | 已合并筛选、批量画质和命名、B 站批量、图集补下、展开分 P。指定分 P 按原顺序入队，批量入口共用临时地址检查。千集分组单选到首帧，离屏预热 2 次再测 7 次，中位数从 90.48 ms 降到 66.67 ms。未达到经典版的性能水平。 |
| L-24 图集 | X 动图默认 GIF ≤ 1 MB，可选原始 MP4。单条和批量入队的选择标记均由 X 解析器验收，普通视频不加 GIF 后缀。非 X 主机、私密参数、图片和畸形标记仍走隐私检查。尚缺原图预览和线上动图实测。 |
| L-29–32 媒体 | 工作台支持切回视频。默认 B 站视频合并时，同语言同用途的 AAC 优先于杜比，保留无损和仅杜比资源，明确选择的音轨不改。FFmpeg 可解码不代表全部 Windows 播放器兼容。 |
| L-33、35、36 队列 | 来源和搜索、状态、范围可以组合，批量命令限定可见选择。失败行支持查看、复制相同脱敏诊断。网盘恢复按现有任务 ID 串行提交，只对勾选项发 resume，未确认即停，关闭不再提交后续项。清理记录只读。离屏界面配模拟引擎。 |
| L-37–43 网盘和历史 | 检测分享、调度回读、分离目录和提取码脱敏已接入。首批发送前核对跨批路径冲突和已知最小容量。空间未知不拦截。恢复目录确认时核对目标变化，清缓存保留在用登录图。真实网络和 ACL 未验。 |

本轮构建和验证目录为 `.tmp/parity127/home-pan/candidate-2305/`。独立目录中的 `out/LumaDownloader-0.0.0-win64-portable.zip` 为 235859966 字节，SHA-256 为 `ebf2650fd535f5860aa773f0160a4806c666a2852abb81ef234513b478100205`。构建预检通过，`verify_portable --expect-pan123` 通过 27 项、失败 0 项、真实 123 账号受阻 1 项。默认和经典入口、任务重开、5789 项清单通过。ZIP 和解压目录的 193 个应用文件与工作区逐字节一致。日志见 `preflight.log`、`build.log`、`verify.log`、`source-match.json`。项目开发环境自检 9 项通过。

本批定向回归的两个独立测试集分别为 283 项和 83 项，均通过（`.tmp/parity127/home-pan/final-core/test.log` 和同级 `final-aux/test.log`）。未重跑全项目所有模块。早期中断的并行日志中 MP3 曾失败，单例、顺序复跑与下述包内场景均通过，首轮失败未确定原因。

独立成品套件使用开发环境 Python、离屏 Qt 和本地合成素材，加载候选包的应用代码与 QML。初次运行发现测试脚本会清除指定的产品目录，重启脚本也会回到工作区。两处均已修正。只采纳 `.tmp/parity127/独立成品验收套件/runs/` 下 `verified-2305` 的原 16 项和 `b3-2305` 的 4 项，合计 20 个唯一场景通过。候选目录的 `check_origin.py` 独立检查代码路径、哈希和成品，`origin-evidence.json` 记录 21 次子进程导入全部来自包内。内嵌 MKV 含 H.264 854×480、AAC 和英文 SubRip 三条流。启动器和内置 Python 由整包验证单独覆盖。

下一批优先验收 L-24 原图预览、L-26 自定义输出确认、真实网盘恢复及异常中断，再按同一组操作检查窄窗口、高 DPI、千集性能和对标项目差距。真实账号、登录态、公网、系统托盘和热键、关机注销、干净 Windows 升级回退及对标程序同机比较未验。保留经典版，尚不能认定完整替代或发布。
