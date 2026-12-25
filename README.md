# Luma Downloader · 微光下载器

简体中文 | [English](README.en.md)

轻触微光，收藏所爱。

面向 **Windows 10 / 11 x64** 的开源下载工作台：把视频页链接、分享短链、图集、网盘分享和磁力/种子放进同一个队列，断点续传、分批选集、保留已有成品。

[![CI](https://github.com/sonder123i/luma-downloader/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sonder123i/luma-downloader/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/sonder123i/luma-downloader)](https://github.com/sonder123i/luma-downloader/releases/latest)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue.svg)](LICENSE)
![Platform: Windows x64](https://img.shields.io/badge/platform-Windows%20x64-0078D4.svg)
![Status: 0.1.0 Beta](https://img.shields.io/badge/status-0.1.0%20beta-orange.svg)

> 当前版本：**v0.1.0（未签名测试版）**。请只下载你有权保存和访问的内容。

## 下载与安装

- **GitHub Releases**：[Releases 页面](https://github.com/sonder123i/luma-downloader/releases) 下载 `Luma-Setup.exe`（安装版）或 `LumaDownloader-0.1.0-win64-portable.zip`（便携版），校验清单见 `SHA256SUMS.txt`。
- **安装**：双击 `Luma-Setup.exe`，默认中文界面（可切换 English），按用户安装，无需管理员权限。默认目录为 `%LOCALAPPDATA%\Programs\LumaDownloader`（若检测到旧的 `LinkDesktop` 安装则沿用原目录）。
- **卸载**：在 Windows「设置 → 应用 → 安装的应用」找到「Luma Downloader · 微光下载器」卸载，或运行安装目录下的 `Luma-Uninstall.exe`（也兼容 `Luma-Setup.exe --uninstall`）。默认保留 `%LOCALAPPDATA%\LinkDownloadDesktop` 下的设置、历史和已下载文件。
- **SmartScreen 提示**：安装包未做代码签名，Windows 可能显示「未知发布者」，请核对来源与 `SHA256SUMS.txt` 后再运行。

| 浅色工作台 | 深色工作台 |
| :---: | :---: |
| ![Luma 浅色工作台](design/next_ui/preview/Luma-day.png) | ![Luma 深色工作台](design/next_ui/preview/Luma-night.png) |

## 你能用它做什么

- **多来源统一入口**：B 站视频/分集/图文动态、小红书/抖音/快手分享短链与图集、YouTube、网页直链，以及 123/百度/夸克等网盘分享与 BT/磁力（网盘由独立 `pan-engine` 引擎处理）。
- **保护已有文件、断点可恢复**：暂存目录带所有权标记、成品独占发布不覆盖同名文件；支持分段/分片断点续传。未完成任务移除时会清理其断点分片；已完成任务保留成品与历史。
- **断线不盲目重试、提交结果可核对**：网络中断后先核对回执状态再决定是否重发，避免重复入队；未知大小如实显示「待定」，失败给出原因与恢复建议。
- **隐私与访问边界**：账号凭据用 Windows DPAPI 本机加密存储；视频/网页解析通道在连接前校验公网地址并逐次检查跳转（SSRF 防护不覆盖 `pan-engine` 内部所有流量）。
- **通用文件下载（当前源码工作树新增，尚未打入 v0.1.0 已发布包）**：工作台顶部「文件下载」标签支持粘贴或批量导入普通 HTTP/HTTPS 文件链接（含 TXT 列表导入、自动去重预览与勾选确认），下载前自动探测文件名/大小/Range 支持；内置原生单连接与智能分段引擎（强 ETag/If-Range 校验、断点续传、SHA-256 完整性校验），支持任务优先级、全局/单任务动态限速、定时下载、同名自动避让与实时速度曲线。浏览器扩展弹窗新增「文件下载链接」模式（仍需在工作台确认后才入队）；Android 原生新增「文件」标签（HTTPS 直链、断点恢复、限速、仅 Wi-Fi 与 MediaStore 发布）。aria2 经 E01 独立基准对照后未准入默认引擎。详见 [下载引擎规格](docs/specs/DOWNLOAD-ENGINE-SPEC.md)。
- **漫画与成书（当前源码工作树新增，尚未打入 v0.1.0 已发布包）**：微光工作台顶部「漫画」标签支持导入用户明确选择的本地 JPEG/PNG 目录（单章或多章子目录），预览与勾选分离（全选、反选、范围、筛选保留隐藏已选计数、撤销、仅选未下载），导出每话 CBZ、每话 EPUB 或选定合卷 EPUB（EPUB 3.3 固定版式，LTR/RTL，不翻转页序）；也支持通过官方公开 API 获取 MangaDex 作品目录、分组选话、后台下载暂停/恢复/取消与失败重试。成品原子无覆盖保存（不覆盖同名文件），缺页或损坏章节拒绝冒充完整书。功能总开关与在线来源开关可独立关闭，关闭后旧成品库与任务记录保留。详见 [漫画功能规格](docs/specs/COMIC-SPEC.md) 与 [M02–M07 验收报告](docs/plans/multi-engine/M02-M07-REPORT.md)。

- **智能资源库与自动化（S01～S08，当前源码工作树新增，尚未打入 v0.1.0 已发布包）**：微光工作台顶部新增「资源库」标签，内含「资源库 / 智能补下 / 批量整理 / 漫画书架 / 订阅中心 / 下载方案 / 自动化」七个子页，统一收纳视频、音频、图集、网盘、漫画与通用文件成品（独立存储于 `smart_library.sqlite3`，不修改旧 `history.sqlite3` 表结构）。
  - **去重与补下**：按来源稳定 ID、分集/章节身份和回执识别已下载，绝不凭同名标题自动合并；核对结果支持「仅未下载 / 仅缺失和损坏 / 仅可升级 / 仅补附件」，筛选不丢勾选、隐藏已选计数明示、清空保持零选择、批量改选可撤销。手动、订阅和规则同时命中同一资源时通过持久队列预留去重。
  - **命名与整理**：有限安全模板（`{作者}/{序号:03} - {标题}.{扩展名}` 等），字段值不能越出保存目录；批量移动/改名先预览、确认后执行、跨磁盘校验副本、支持安全撤销；「移出记录」和「取消订阅」绝不删除磁盘文件。默认不改变原有下载目录结构，自动分类需手动开启。
  - **自动化与下载方案**：内置 8 个与真实能力一致的下载方案和可视化规则模板（中文「当/如果/那么」解释、合成样本试运行预览、持久事件去重、因果链防循环、每日预算与「紧急全部停用」）。自动化与自动下载**默认全部关闭**，开启自动下载须用户明确确认；规则禁止脚本执行、删除文件或覆盖成品。
  - **Android**：顶部新增「资源库」入口（资源库 / 书架 / 订阅与规则），只读汇聚本机漫画、通用文件和已发布 MediaStore 成品，支持搜索、收藏、标签、批量操作、SAF 重新定位和系统分享打开。详见 [智能资源库规格](docs/specs/SMART-LIBRARY-SPEC.md) 与 [S01–S08 验收报告](docs/plans/smart-library/REPORT.md)。

## 主要限制与未验证项（诚实清单）

- **未签名、未全量实机验证**：代码签名未配置；真实跨版本在线升级（`v0.1.0 → v0.1.1`）和国内直连 GitHub 大包下载速度尚未完整实测。
- **账号与会员内容有限**：123 / 百度 / 夸克长期登录态矩阵、B 站大会员专属画质、部分需登录或 DRM 的视频不保证可用；PikPak 等仅部分支持。
- **双界面与伴生端**：默认是微光 QML 工作台（`Luma.cmd` / `--next-ui`），经典五页界面（`Luma-Classic.cmd` / `--classic`）保留作兼容回退；`android/` 与 `extension/` 为独立演进的实验性伴生端。
- 当前进度见 [docs/NEXT.md](docs/NEXT.md)，已知问题见 [docs/KNOWN-ISSUES.md](docs/KNOWN-ISSUES.md)，发布说明见 [release-notes/v0.1.0.md](release-notes/v0.1.0.md)。

## 开发者：环境准备与启动

```powershell
# 1. 初始化（固定 CPython 3.12.16、uv.lock 依赖与锁定引擎，首次下载约 300 MB）
.\setup.ps1

# 2. 运行离线自检（Qt / Deno / FFmpeg / FFprobe / yt-dlp / pan-engine）
.\.venv\Scripts\python.exe scripts\check.py

# 3. 启动桌面应用
.\Luma.cmd          # 微光 QML 工作台（默认）
.\Luma-Classic.cmd  # 经典五页界面
```

## 开发者：构建便携包与正式安装器

正式安装器与 [release.yml](.github/workflows/release.yml) 一致，使用 **Inno Setup 6 + WPF 外壳**（不是旧版 `WindowsSetup.cs`）：

```powershell
$env:SOURCE_DATE_EPOCH = 1767225600
$ver = "0.1.0"
.\.venv\Scripts\python.exe scripts\build_portable.py --include-next-ui --out build\portable
$zip = "build\portable\LumaDownloader-$ver-win64-portable.zip"
.\.venv\Scripts\python.exe scripts\build_inno_setup.py --zip $zip --out-dir build\release --output-name Luma-Setup --version $ver
.\.venv\Scripts\python.exe scripts\verify_portable.py --zip $zip --expect-pan123
```

若 Inno Setup 6 未装在默认路径，给 `build_inno_setup.py` 追加 `--iscc "C:\path\to\ISCC.exe"`。脚本会在 `build\release\Luma-Setup.exe` 生成内嵌静默内核的单文件安装包。

### 安装、升级与静默参数

- **覆盖升级 / 回退**：再次运行新版 `Luma-Setup.exe` 安装到原目录即可，用户设置、历史库与下载文件不会被覆盖；旧版 `hash16` 安装根目录也支持直接升级，并会清理旧哈希子目录。
- **静默安装 / 升级**：`Luma-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="D:\Luma"`；加 `/LUMA_RELAUNCH=1` 可在静默安装后自动启动 Luma。应用内更新与旧版 `--silent-update` 参数均由新安装器兼容处理。
- **静默卸载**：`Luma-Uninstall.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART`（或带 `--uninstall /VERYSILENT` 的 `Luma-Setup.exe`）。

## 贡献、安全与文档

- [CONTRIBUTING.md](CONTRIBUTING.md) — 环境准备、门禁命令与提交规范
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) — 社区行为准则
- [.github/SECURITY.md](.github/SECURITY.md) — 漏洞私报渠道与脱敏要求
- [CHANGELOG.md](CHANGELOG.md) — 版本变更记录
- [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) — 第三方组件版本、源码对应与随包许可证说明
- [docs/README.md](docs/README.md) — 文档导航；[docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md) — 架构与模块分层

## 许可证

本项目自有源码采用 **[GNU General Public License v3.0 or later (GPL-3.0-or-later)](LICENSE)**。随分发包附带 `licenses/` 目录，包含各第三方组件许可证文本与来源清单（FFmpeg、`pan-engine`、Deno、Qt/PySide6、CPython 等），详见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。
