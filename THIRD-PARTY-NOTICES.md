# Third-Party Notices

本文件记录 **Luma Downloader · 微光下载器**（Windows 便携包 / 安装器与开发环境）所包含或依赖的第三方组件、实测版本与许可证信息。**盘点日期：2026-12-23**。

> [!IMPORTANT]
> 本项目主仓库采用 **[GPL-3.0-or-later](LICENSE)**（2026-12-23 确认）。在公开发布二进制安装包或便携 ZIP 前，仍须随分发包附带所涉及 GPL/LGPL/MPL/Apache 组件的完整许可证文本，并提供 `ffmpeg` 与 `pan-engine` 对应版本的源码获取方式或源码包（履行 GPLv3 义务）。

## 一、分发包内第三方二进制与运行时

| 组件 | 实测版本 / 哈希 | 来源 | 许可证 | 关键核查依据与义务 |
|---|---|---|---|---|
| **FFmpeg / FFprobe** 及 7 个共享 DLL（`avcodec-63` / `avdevice-63` / `avfilter-12` / `avformat-63` / `avutil-61` / `swresample-7` / `swscale-10`） | `N-127709-g5993347a1b-20261019`（取自 `LinkDownloader-2.8.1-windows.zip`，SHA-256 `57d6576e…cff5c4`） | [MoyerZhang-Claude/link-downloader](https://github.com/MoyerZhang-Claude/link-downloader) v2.8.1 | **GPL-3.0-or-later** | 实测 `ffmpeg.exe -hide_banner -version` 含 `--enable-gpl --enable-version3`（及 `libx264`、`libx265`、`libxvid`、`libopencore-amr*` 等；无 `--enable-nonfree`）；`ffmpeg.exe -L` 明示 GPLv3+。公开发布须附 GPLv3 全文并提供对应源码及构建脚本。 |
| **pan-engine.exe** | 报告版本 `1.1.0`（26,377,216 B，SHA-256 `465eb327…f6ae`） | [MoyerZhang-Claude/link-downloader](https://github.com/MoyerZhang-Claude/link-downloader) v2.8.1 | **GPL-3.0**（以上游仓库声明为准） | 独立进程通过 stdio JSON 通信。公开发布随包分发时，须保留版权声明并提供对应版本源码链接或镜像；若需确认该具体二进制与上游某 commit 的一一对应，待公开发布前复核。 |
| **Deno**（`deno.exe`） | `2.9.8`（V8 `15.0.245.2-rusty`，TS `6.0.3`） | [denoland/deno](https://github.com/denoland/deno) release（SHA-256 `cba84b26…7edd93bf`） | **MIT** | 按上游仓库许可证；公开发布前建议随包附带 Deno `LICENSE.md`。 |
| **CPython**（`runtime/python`） | `3.12.16` | `.python-version` / `uv` 锁定 | **PSF-2.0** | 公开发布前随包附带 CPython `LICENSE.txt`。 |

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

## 三、待公开发布前补齐的核查项

1. **主项目 `LICENSE`（已完成）**：已选定并写入 `GPL-3.0-or-later`，与上表全部组件兼容（`GPL-2.0-only` 会与 `Apache-2.0`/`GPL-3.0` 冲突，已避开）。
2. **随包许可证文件**：当前便携包尚未把上述各组件的全文 `LICENSE` / `NOTICE` / `COPYING` 放入独立 `licenses/` 目录。
3. **FFmpeg 与 `pan-engine` 源码对应**：公开发布前需明确提供对应版本源码地址或镜像（或改为首次运行按需下载官方构建）。
4. **Android 端依赖**：`android/` 下的 Gradle / Kotlin / AndroidX / Compose 等传递依赖尚未纳入本轮盘点，公开发布 APK 前须单独生成。
5. **浏览器扩展**：`extension/` 为自有 Manifest V3 代码（若后续引入第三方 JS/图标需补充至此）。
