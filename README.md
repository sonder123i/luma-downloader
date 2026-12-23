# Luma Downloader · 微光下载器

**轻触微光，收藏所爱。** 一款面向 Windows x64 的开源多协议下载工作台（Python 3.12 + PySide6 / Qt Quick QML + yt-dlp + `pan-engine` + FFmpeg + Deno）。

[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue.svg)](LICENSE)
![Platform: Windows x64](https://img.shields.io/badge/platform-Windows%20x64-0078D4.svg)
![Status: 0.0.0 Preview](https://img.shields.io/badge/status-0.0.0%20preview-orange.svg)

> 当前为 **`0.0.0 preview` 未签名测试版**。离线门禁与部分真实站点/实机链路已验证，但真实多用户环境、干净 Windows 11 安装与代码签名尚未完成。请先阅读下方「状态与边界」。

| 浅色工作台 | 深色工作台 |
| :---: | :---: |
| ![Luma 浅色工作台](design/next_ui/preview/Luma-day.png) | ![Luma 深色工作台](design/next_ui/preview/Luma-night.png) |

## 核心特性

- **统一入口**：支持视频、B 站图文动态、小红书/抖音/快手官方分享短链（白名单跳转展开）、网盘分享、BT v1 种子/磁力、二维码截图导入与批量多行粘贴。
- **透明可控**：预览与勾选分离、未知大小显示「待定」不伪造 `0`、失败交代原因与可恢复建议、`receipt_ledger`「结果未知」防重复入队护栏。
- **稳定传输**：直链强 ETag 分段并行续传与自适应降级、静态 DASH/HLS 分片级断点恢复、本地校验（BT SHA-1 / 文件元数据指纹）、多图下载通知合并与定制应用内弹窗。
- **隐私边界**：凭据通过 Windows DPAPI 隔离存储，调试日志脱敏（`logsafe.py` + `scripts/scan_leaks.py`），严格 SSRF 公网回环守卫。
- **双界面与音视频工具箱**：默认微光 QML 工作台（`Luma.cmd` / `--next-ui`），保留经典五页兼容界面（`Luma-Classic.cmd` / `--classic`）；内置本地裁剪、提取音轨、换封装与合并软字幕工具箱。
- **伴生端（独立演进）**：仓库同时包含实验性 Android 客户端（[android/README.md](android/README.md)）与手动加载的 MV3 浏览器扩展（`extension/`）。

## 状态与边界（诚实清单）

- **已验证（本机 / 离线 / 局部实机）**：
  - `verify_portable.py --expect-pan123`（含 5,800+ 文件哈希校验、SSRF 回环拦截、隔离 AppData 快照不变、离屏 QML 0 警告）。
  - 真实 Windows Direct3D11 导航切换延迟实测（首帧 `364–369ms` → `4.2–6.1ms`）、B 站图文动态解析与图集下载、小红书短链展开、多图汇总弹窗、下载中断恢复。
  - 安装器升级回滚与安全卸载（隔离测试通过，保留用户数据与下载目录）。
- **未验证 / 已知限制**：
  - 未进行代码签名（运行可能触发 SmartScreen 提示）。
  - 真实 123 / 百度 / 夸克 / 大会员账号长期登录态矩阵、干净 Windows 11 虚拟机首启与控制面板交互式卸载尚未完成。
  - CI 工作流已配置但尚未在 GitHub Actions 实际跑通。
  - 仅用于下载你有权保存和访问的内容；BT 磁力解析可能连接其他节点并在下载期间上传已获分块。

当前基线与最新哈希见 [docs/NEXT.md](docs/NEXT.md)，完整风险清单见 [docs/KNOWN-ISSUES.md](docs/KNOWN-ISSUES.md)。

## 快速开始（Windows 开发环境）

```powershell
# 1. 初始化（固定 CPython 3.12.16、uv 依赖与锁定引擎，首次下载约 300 MB）
.\setup.ps1

# 2. 运行离线自检（Qt / Deno / FFmpeg / FFprobe / yt-dlp / pan-engine）
.\.venv\Scripts\python.exe scripts\check.py

# 3. 启动桌面应用
.\Luma.cmd          # 微光 QML 工作台（推荐）
.\Luma-Classic.cmd  # 经典五页界面
```

### 构建便携包与安装器

```powershell
$env:SOURCE_DATE_EPOCH = 1767225600
.\.venv\Scripts\python.exe scripts\build_portable.py --include-next-ui
.\scripts\build_setup.ps1 -Zip build\portable\LumaDownloader-0.0.0-win64-portable.zip -Output build\portable\Luma-Setup.exe
.\.venv\Scripts\python.exe scripts\verify_portable.py --zip build\portable\LumaDownloader-0.0.0-win64-portable.zip --expect-pan123
```

### 安装、升级、回退与卸载

运行 `Luma-Setup.exe` 可按用户安装到 `%LOCALAPPDATA%\Programs\LinkDesktop`，并在开始菜单创建「Luma」与「Luma 经典界面」双入口：
- **升级 / 回退**：再次运行安装器可无损升级或回退上一版，不回滚用户数据。
- **卸载**：运行 `Luma-Setup.exe --uninstall` 或从 Windows「应用与功能」卸载，或在安装器窗口点「卸载」；**默认保留** `%LOCALAPPDATA%\LinkDownloadDesktop` 设置、历史库与已下载文件。

## 文档与贡献

- [CONTRIBUTING.md](CONTRIBUTING.md) — 环境准备、门禁命令与提交规范
- [docs/BETA-TEST-CHECKLIST.md](docs/BETA-TEST-CHECKLIST.md) — 真实环境内测验收清单
- [docs/NEXT.md](docs/NEXT.md) — 当前基线版本与未验边界
- [docs/DEVELOPMENT-RULES.md](docs/DEVELOPMENT-RULES.md) — 架构、交互与验证准则
- [docs/README.md](docs/README.md) — 全部文档导航
- [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) — FFmpeg / `pan-engine` / Deno / Python 依赖许可证盘点

## 许可证

本项目自有源码采用 **[GNU General Public License v3.0 or later (GPL-3.0-or-later)](LICENSE)**。随分发包包含的第三方组件（FFmpeg、`pan-engine`、Deno、PySide6、CPython 等）详见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。
