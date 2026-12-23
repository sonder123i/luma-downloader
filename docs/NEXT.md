# 当前 Luma Downloader · 微光下载器（2026-12-23）

- **当前实机基线 R20（未发 Release，隔离目录）**：[离线验收报告](../.tmp/candidate-20261223-r20/verify/verify-report.json) · [GitHub 仓库](https://github.com/sonder123i/luma-downloader)
- **产物**：ZIP `236,030,779` B（5,838 文件，含 `licenses/` **65** 份、0 `.pyc`，SHA-256 `3edd6c88aa8711f5d15e043fd8f0fb800527f287b83db13853afa74ead6c25aa`）；`Luma-Setup.exe` `236,092,928` B（SHA-256 `db84c13fc0e4abad532ee3f5d987085f90cd47fd67a3fc1b97b2ebeea4b3c2d3`）。
- **R20 核心升级**：`WindowsSetup.cs` 真实解压进度条 + 可选桌面快捷方式 + 「立即打开 Luma」按钮 + 新装默认 `%LOCALAPPDATA%\Programs\LumaDownloader`（兼容沿用旧 `LinkDesktop`）+ `--silent-update` + 8.3 短路径与非 ASCII `.lnk` 修复；新增对标 `capybara-course-helper` 的 ECDSA P-256 签名更新清单（`update_manifest.py` / `make_update_manifest.py` / `release.yml`）；`build_portable.py` 自动汇入 `licenses/`；`README.md` 换装最新浅/深色实图。
- **验证**：`test_setup_uninstall` + `test_update_manifest` **7/7 OK**；`verify_portable.py --expect-pan123` 全部本地检查 **PASS**（48.4s，QML 0 警告，AppData 1,939 项未变，唯一 BLOCKED 真实 123 账号）；GitHub Actions CI `windows-latest` 已跑绿（`51271246213`）。
- **R19 关键性能基线**：D3D11 导航点击→首帧 `4.2–6.1ms`（原 `364–369ms`），切离工作台 `maxSwap` `4.8–5.6ms`（`drift=False`）。
- **磁盘与 Git**：`main` 分支已推至公开仓库，E 盘可用约 `92+ GiB`；R13/R16/R18/R19 纯源码快照存 `archives/source/`。
- **未验/待补边界**：应用内 QML 更新弹窗接线与真实仓库外 ECDSA 签名私钥配置；未发首个 Release（待 `v*` tag 触发）；未签名/SmartScreen；真实 123/公网账号矩阵；干净 Win11 安装→打开→控制面板卸载全人工复验。
- **历史与入口**：[R13–R18 归档](history/NEXT-R13-R18-2026-12-23.md) · [内测清单](BETA-TEST-CHECKLIST.md) · [Stage 1–8 验收](WINDOWS-OVERNIGHT-2026-12-20.md) · [交接](LINK-HANDOFF.md) · [已知问题](KNOWN-ISSUES.md) · [文档导航](README.md)
- **启动入口**：源码根 `Luma.cmd`→`--next-ui`（微光工作台），`Luma-Classic.cmd`→经典五页；安装器双快捷方式同源。
