# Third-Party Notices

本文件记录 **Luma Downloader · 微光下载器**（Windows 便携包 / 安装器与开发环境）所包含或依赖的第三方组件、实测版本与许可证信息。**盘点日期：2026-12-23**。

> [!IMPORTANT]
> 本项目主仓库采用 **[GPL-3.0-or-later](LICENSE)**。便携包与安装包由 `scripts/build_portable.py` 自动生成顶层 `licenses/` 目录，内置主项目 `LICENSE`、本文件、Python 依赖的 `dist-info` 许可证文本，以及 `third_party/license_texts/` 中收录的 Qt LGPL/GPL、Deno MIT、CPython PSF 与 FFmpeg GPL 全文。

## 一、分发包内第三方二进制与运行时

| 组件 | 实测版本 / 哈希 | 来源 | 许可证 | 关键核查依据与义务 |
|---|---|---|---|---|
| **FFmpeg / FFprobe** 及 7 个共享 DLL | `N-127709-g5993347a1b-20261019`；二进制取自上游归档 `LinkDownloader-2.8.1-windows.zip`（SHA-256 `57d6576e4388d4e5cfd3f82852d6d613da40181f83c0aeae57f80a7632cff5c4`） | 源码：FFmpeg commit [`5993347a1b84a88892ac66a8ef981f7f18e9997c`](https://github.com/FFmpeg/FFmpeg/tree/5993347a1b84a88892ac66a8ef981f7f18e9997c)（由版本串 `g5993347a1b` 解析并核对存在）；上游发行页：[v2.8.1](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.8.1) | **GPL-3.0-or-later** | 实测含 `--enable-gpl --enable-version3`（无 `--enable-nonfree`）。完整 configure 参数已随包收录于 `licenses/ffmpeg-build-info.txt`；上游发行包内 `ffmpeg/LICENSE.txt` 随包为 `licenses/ffmpeg-LICENSE.txt`。对应源码以 FFmpeg 上游该 commit 与所列 configure 参数为准（crosstool-NG 交叉编译参数见构建信息）。 |
| **pan-engine.exe** | 自报 `1.1.0`（26,377,216 B，SHA-256 `465eb3278659f201fa4214ca7422c6818fa3c74c7048ad0c535b4cfb2d5f6ae`）；取自同一 `LinkDownloader-2.8.1-windows.zip` | 源码：[MoyerZhang-Claude/link-downloader commit `55027f1f05deae12796dea7dd0111db15f23f673`（tag `v2.8.1`）`pan/`](https://github.com/MoyerZhang-Claude/link-downloader/tree/55027f1f05deae12796dea7dd0111db15f23f673/pan) | **GPL-3.0**（上游仓库许可证） | 入口包 `pan/cmd/pan-engine`，`pan/go.mod` 声明 `go 1.27.0`，依赖锁定于该 commit 的 `pan/go.sum`；上游 `build.spec` 将该二进制打包进发行归档。对应源码固定到上述不可变 commit（tag 与 commit SHA 均已通过 GitHub API 核对）。 |
| **Deno**（`deno.exe`） | `2.9.8`（V8 `15.0.245.2-rusty`，TS `6.0.3`） | [denoland/deno v2.9.8](https://github.com/denoland/deno/releases/tag/v2.9.8)（SHA-256 `cba84b26…7edd93bf`） | **MIT** | 许可全文随包为 `licenses/Deno-LICENSE.md`。 |
| **CPython**（`runtime/python`） | `3.12.16` | `.python-version` / `uv` 锁定 | **PSF-2.0** | 许可全文随包为 `licenses/CPython-LICENSE.txt`。 |
| **Qt / PySide6** | Qt `6.12.0` / PySide6-Essentials `6.12.0` | Qt / Riverbank | **LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only**（本分发在 LGPL-3.0/GPL 选项下提供） | `licenses/Qt-LGPL-3.0-only.txt` 与 `licenses/GPL-3.0-only.txt` 收录全文；Python 包原始元数据在 `licenses/python/` 与运行时 `*.dist-info` 中保留。 |

## 二、Python 依赖（实测自 `.venv` `importlib.metadata`）

| 包名 | 版本 | 许可证元数据 | 备注 |
|---|---|---|---|
| `PySide6-Essentials` | `6.12.0` | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | 随包分发须保留 Qt/LGPL/GPL 声明 |
| `shiboken6` | `6.12.0` | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | `PySide6-Essentials` 配套 |
| `mutagen` | `1.48.1` | `GPL-2.0-or-later` | `yt-dlp[default]` 传递依赖；可与 `GPL-3.0-or-later` 组合 |
| `yt-dlp` | `2026.11.23` | `Unlicense` | 公有领域奉献声明 |
| `yt-dlp-ejs` | `0.8.0` | `Unlicense AND MIT AND ISC` | 多许可组合 |
| `requests` | `2.34.2` | `Apache-2.0` | 需保留 Apache 2.0 声明与 NOTICE（若有） |
| `zxing-cpp` | `3.2.2` | `Apache-2.0` | 需保留 Apache 2.0 声明与 NOTICE（若有） |
| `certifi` | `2026.11.20` | `MPL-2.0` | 文件级弱 copyleft，随包保留原许可 |
| `brotli` | `1.2.1` | `MIT` | — |
| `cffi` | `2.1.1` | `MIT-0` | — |
| `charset-normalizer` | `3.5.3` | `MIT` | — |
| `colorama` | `0.4.6` | `BSD` | — |
| `curl_cffi` | `0.17.1` | `MIT` | — |
| `idna` | `3.21` | `BSD-3-Clause` | — |
| `pycparser` | `3.12` | `BSD-3-Clause` | — |
| `pycryptodomex` | `3.24.2` | `BSD, Public Domain` | — |
| `qrcode` | `8.2` | `BSD` | — |
| `urllib3` | `2.8.0` | `MIT` | — |
| `websockets` | `17.4` | `BSD-3-Clause` | — |

## 三、许可随包与剩余边界

1. **主项目 `LICENSE`（已完成）**：`GPL-3.0-or-later`，与上表全部组件兼容。
2. **随包许可证文件（已接入打包器）**：`scripts/build_portable.py` 创建顶层 `licenses/`，复制项目 `LICENSE`、`THIRD-PARTY-NOTICES.md`、所有 Python 包 `dist-info` 中的 LICENSE/COPYING/NOTICE 文件，以及 `third_party/license_texts/` 的 Qt LGPL/GPL、Deno MIT、CPython PSF、FFmpeg GPL 全文与 `ffmpeg-build-info.txt`。
3. **对应源码说明**：`pan-engine` 固定到上游 `v2.8.1` 解析出的 commit `55027f1f05deae12796dea7dd0111db15f23f673`；FFmpeg 固定到版本串对应的 commit `5993347a1b84a88892ac66a8ef981f7f18e9997c` 与随包 configure 参数。注意：二者二进制取自第三方发行归档，上游仓库未随附该次二进制构建的完整 CI 脚本，故此处按“上游对应 commit + 实测构建配置”披露，未声称本地重编译逐字节复现。
4. **Android 端依赖**：`android/` 为实验性独立端，其 Gradle / Kotlin / AndroidX / Compose 传递依赖未随桌面安装包分发；A11 解析依赖与 POM 许可见源码仓库 `android/RUNTIME-NOTICES.md`，公开分发 APK 前仍需核对实际打包内容、许可证正文和 NOTICE。
5. **浏览器扩展**：`extension/` 为自有 Manifest V3 代码（若后续引入第三方 JS/图标需补充至此）。
7. **漫画来源与独立验收工具（不随包分发）**：漫画在线来源通过官方公开接口访问 MangaDex（各作品版权归原权利人与对应发布者所有，用户须遵守 MangaDex 条款与作品许可）。验收阶段独立使用官方 EPUBCheck 5.4.0（Apache-2.0，仅用于测试校验）、QuickJS-NG v0.19.0（MIT，仅用于隔离宿主实验，未集成进生产运行时与安装包）与 Readest 0.12.26 免安装版（Apache-2.0，仅用于外部阅读器兼容性测试）。漫画模块未搬运任何 Breeze 第三方插件脚本代码。
8. **法律说明**：以上为工程层面的来源与许可证材料整理，不构成法律意见。
