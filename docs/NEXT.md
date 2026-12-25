# 当前 Luma Downloader · 微光下载器（2026-12-25）

- **产物与工作树安全**：`dist/` 未覆盖/未重签/未推送（zip `eee96a85…`、exe `9d143501…`、release APK `4165bb16…` 未变）；基线提交 `32ce7a5`（含 M01–M07/E01–E08/S01–S08/R01/v0.3/v0.4）；当前未提交变动为扩展 Host 闭环 + v0.5/v0.6 局域网协作。
- **R01 发行基线（保持 C 暂缓发行）**：详见 [R01 报告](plans/release-r01/REPORT.md)；安装器缺 Inno Setup 6；候选便携包与隔离测试包在 `build/release-r01/`。
- **扩展 Host 与健康度小收口（0 P0/P1）**：`extension_host_setup.py`（默认 `--dry-run`，仅 `HKCU` Chrome/Edge，见 [WINDOWS-EXTENSION.md](WINDOWS-EXTENSION.md)）；桌面 `refreshCatalog` 冷却+1s 倒计时；Android Compose `ComicScreen` 接入 `SourceHealth`。
- **v0.5/v0.6 零云端双端局域网协作（已完成+独立复核）**：详见 [局域网协作报告](plans/lan-sync/REPORT.md)。
  - 协议升至 v2：纯 Python `crypto.py` + 纯 JVM `LanSync.java` 实现零依赖 **RFC 7748 X25519 + HKDF-SHA256** 密钥确认配对（过官方测试向量；旧 `/v1/pair` 默认 `410`；无明文 `sessionKey`/`code`）。
  - 复核闭环：**P0-1**（`/v1/pair/init` 提前返 `serverProof` 离线爆破）已修——改为 `confirm` 验 `clientProof`（5 次锁定）后再返 `serverProof`；`TransferManager` 改每任务锁（锁外 I/O+安全 `prune_stale`）；`SettingsOverlay.qml`（「局域网协作」懒加载 `LanSyncPanel.qml`）与 Android `MainTab.LAN_SYNC`/`LanSyncScreen.kt` 已挂线。
  - **诚实限制（P1-1）**：`AndroidManifest.xml` 保持 `usesCleartextTraffic="false"`，真机局域网联调前需 v0.7 自签 TLS 指纹钉扎（不放开全局明文 HTTP）。
- **验证通过**：`test_lan_sync` 7/7；真实 Python⇄Java X25519 回环 `check_lan_sync.py` **65 checks + ServerSideAssertions**；`SettingsOverlay`/`LanSyncPanel` 离屏 0 新增警告；QML 白名单检查通过；`scan_leaks.py` 0 issues；`workspace_audit.ps1` 0 issues。
- **未验证（待授权/后续）**：v0.7 自签 TLS/SPAKE2、Android `compileDebugKotlin`/真机 Wi-Fi 联测；真实 `HKCU` 扩展注册、R01 设备与公网抽测、Inno Setup 6、正式签名、`dist/` 覆盖与 `git commit/push`。
- **下一步**：① 建议先 `git commit` 归档当前成果；② 下一轮可做 **v0.7 局域网 TLS 指纹钉扎**（打通 Android 真机），或直接推进 **R01 外部验收与大版本发版**。
