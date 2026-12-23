# 当前 Luma Downloader · 微光下载器（2026-12-23）

- **当前实机基线 R19（未发布，隔离目录）**：[离线验收报告](../.tmp/candidate-20261223-r19/verify/verify-report.json) · [试用启动](../.tmp/candidate-20261223-r19/run-r19-trial.cmd)
- **产物**：ZIP `235,978,927` B（5,813 文件，0 `.pyc`，SHA-256 `f7bed1b685ac8bc2d7d69744e266424198114b0ae0d64c56d83868561579bb41`）；`Luma-Setup.exe` `236,030,976` B（SHA-256 `1b39a8e6c4b84cfcde5c77edf1338415a14091b0604e0e1980127debeb1dc7e9`，offset 10572）。
- **R19 关键修复**：拆分 `Main.qml` `navFloat` 的 `Behavior` 到独立 `baseX`/`baseW`（消除 `stretchAnim` 每帧重置 `Behavior` 导致的 ~370ms 启动卡顿），移除 `onActiveRouteChanged` 的 `Qt.callLater`，`animMsSlide` 调为 `300ms`；`CommandDock.qml` `auroraMistDrift` 改为 `!tokens.isSafe && dock.visible`。
- **实测对比（D3D11 `full` 档）**：导航点击→首帧位移 `364.3–369.5ms` → **`4.2–6.1ms`**，500ms 内 100% 落位；切离工作台 `maxSwap` ~60ms → **`4.8–5.6ms`**（`drift=False`）。
- **验证**：`scan_leaks: 0`、`test_next_ui_motion` 32/32、`contracts` 44/44、`integration` 30/30（106/106）、QML 0 警告、`verify_portable.py --expect-pan123` 全部本地检查 PASS（41.6s，AppData 1,763 项未变，唯一 BLOCKED 真实 123 账号）。
- **源码与磁盘**：本仓库已初始化 Git（R19 基线）；R13/R16/R18/R19 纯源码快照另存于 `archives/source/`；三档旧冗余已安全清理，E 盘可用升至 `93.25 GiB`。
- **未验边界**：CI 未在 GitHub 实跑；未签名/SmartScreen；真实 123/公网账号矩阵；干净 Windows VM 首启与标准用户安装；控制面板 GUI 卸载未实机点击；多屏/HiDPI 观感。
- **历史与入口**：[R13–R18 归档](history/NEXT-R13-R18-2026-12-23.md) · [内测清单](BETA-TEST-CHECKLIST.md) · [Stage 1–8 验收](WINDOWS-OVERNIGHT-2026-12-20.md) · [交接](LINK-HANDOFF.md) · [已知问题](KNOWN-ISSUES.md) · [文档导航](README.md)
- **启动入口**：源码根 `Luma.cmd`→`--next-ui`（微光工作台），`Luma-Classic.cmd`→经典五页；安装器双快捷方式同源。
