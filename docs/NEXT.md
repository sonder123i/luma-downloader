# 当前 Luma Downloader · 微光下载器（2026-12-25）

- **产物与工作树安全**：`dist/` 未覆盖/未重签（zip `eee96a85…`、exe `9d143501…`、release APK `4165bb16…` 未变）；远端基线 `20600ed`（含 M01–M07/E01–E08/S01–S08/R01/v0.3–v0.6 + 扩展 Host 注册）；当前未提交变动为 **v0.7 局域网自签 TLS 指纹钉扎与状态收口**。
- **R01 发行基线（保持 C 暂缓发行）**：详见 [R01 报告](plans/release-r01/REPORT.md)；安装器缺 Inno Setup 6；候选便携包与隔离测试包在 `build/release-r01/`。
- **v0.7 局域网自签 TLS 指纹钉扎（核心功能已全部完成）**：详见 [局域网协作报告](plans/lan-sync/REPORT.md)。
  - 新增零依赖纯标准库 [tls.py](../link_downloader/lan_sync/tls.py)（ECDSA P-256 + RFC 6979 + X.509 v3 + `SAN:IP`）；`LanSyncServer` 支持 `use_tls=True` 且握手下放至有界工作线程（`do_handshake_on_connect=False`）；`LanSyncBridge` 默认启用 TLS，配对 URI 带 `fp=<sha256>`，停止时自动销毁临时私钥目录。
  - 双端客户端强制**发包前**常量时间校验叶子证书 SHA-256 DER 指纹；[LanSync.java](../android/src/app/link/mobile/LanSync.java) 新增 `parsePairingUri` 与 `HttpsURLConnection` 双层钉扎（`X509TrustManager` + `HostnameVerifier`）；`AndroidManifest.xml` 保持 `usesCleartextTraffic="false"`。
  - Android 局域网状态与 `activeClient` 已提升至 `LanSyncViewModel.kt`（改用 `JSONObject`/`JSONArray`，旋转/切页不丢配对）；`app.py` 接力通知透传建议模式；`LanSyncPanel.qml` 展示可复制配对 URI。
- **验证通过**：`tests.test_lan_sync` **8/8**（含 TLS 握手、错指纹拒绝与临时私钥清理）；真实 Python⇄Java X25519 + **TLS 钉扎**回环 `check_lan_sync.py` **80 checks + ServerSideAssertions**；`openssl x509` 证书自检、`scan_leaks.py` 与 `workspace_audit.ps1` 0 issues。
- **未验证（待外部验收/后续前端大升级）**：Android `compileDebugKotlin`/`lintDebug`（待空闲内存充裕时单任务跑）与真机 Wi-Fi/SAF/123 联测；真实 `HKCU` 扩展注册、R01 公网抽测、Inno Setup 6、正式签名与 `dist/` 覆盖。
- **下一步**：功能/协议层已齐备，可放心推进前端大升级；如需提交，先 `git commit/push` 当前 v0.7 变动。
