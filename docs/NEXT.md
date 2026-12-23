# 当前 Luma Downloader · 微光下载器（2026-12-23）

- **当前实机基线 R21（未发 Release，隔离目录）**：[离线验收报告](../.tmp/candidate-20261223-r21/verify-pass/verify-report.json) · [GitHub 仓库](https://github.com/sonder123i/luma-downloader)
- **产物**：ZIP `211,420,963` B（`3,526` 文件，较 R20 减 **`24.6 MB / -10.4%`**、裁除 `2,455` 冗余文件，含 `licenses/` **65** 份、0 `.pyc`，SHA-256 `ca61234e07ef0435e84941ca65e174733fd2a3fc2608bb8c9521eb66fbbd5477`）；`Luma-Setup.exe` `211,483,648` B（SHA-256 `10a81cc55377e5687f46aea51491195a3cda341fa1181d1891c7481f9c8be9d7`）。
- **R21 瘦身与验收**：`build_portable.py` 安全裁剪 CPython 开发/测试目录与 PySide6 非中英翻译/未加载模块/`.pyi` 并升至 Deflate 9；`verify_portable.py --expect-pan123` 全部本地检查 **PASS**（37.8s，QML 0 警告，pan123 30/30，SSRF PASS，AppData 1,939 项未变，唯一 BLOCKED 真实 123 账号）；`scan_leaks` 与 `workspace_audit`（60 文档）均 0 问题。
- **R20 安装升级基线**：`WindowsSetup.cs` 真实进度条 + 可选桌面快捷方式 + 「立即打开 Luma」+ 新装默认 `%LOCALAPPDATA%\Programs\LumaDownloader`（兼容旧 `LinkDesktop`）+ `--silent-update` + 8.3 短路径与非 ASCII `.lnk` 修复；ECDSA P-256 签名更新清单（`update_manifest.py` / `make_update_manifest.py` / `release.yml`）；`README.md` 换装浅/深色实图。
- **R19 关键性能基线**：D3D11 导航点击→首帧 `4.2–6.1ms`（原 `364–369ms`），切离工作台 `maxSwap` `4.8–5.6ms`（`drift=False`）。
- **磁盘与 Git**：`main` 分支已推至公开仓库，E 盘可用约 `92+ GiB`；R13/R16/R18/R19 纯源码快照存 `archives/source/`。
- **未验/待补边界**：仓库外 ECDSA 签名私钥与国内镜像地址配置；未发首个 Release（待 `v*` tag 触发）；未签名/SmartScreen；真实 123/公网账号矩阵；干净 Win11 安装→打开→控制面板卸载全人工复验。
- **历史与入口**：[R13–R18 归档](history/NEXT-R13-R18-2026-12-23.md) · [内测清单](BETA-TEST-CHECKLIST.md) · [Stage 1–8 验收](WINDOWS-OVERNIGHT-2026-12-20.md) · [交接](LINK-HANDOFF.md) · [已知问题](KNOWN-ISSUES.md) · [文档导航](README.md)
- **启动入口**：源码根 `Luma.cmd`→`--next-ui`（微光工作台），`Luma-Classic.cmd`→经典五页；安装器双快捷方式同源。
