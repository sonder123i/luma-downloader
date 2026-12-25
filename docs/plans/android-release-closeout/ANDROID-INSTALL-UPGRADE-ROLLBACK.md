# Luma Downloader · 微光下载器 Android 首版安装、升级与数据保护说明

适用包：`app.link.mobile`，`versionCode 11`，`versionName 0.11.0-a11`，`minSdk 29`（Android 10），`targetSdk 35`（Android 15）。

## 1. 安装前核对（防篡改）

正式签名 APK 文件名：`Link-0.11.0-a11-release.apk`。

1. 核对文件 SHA-256 与本目录 `SHA256SUMS.txt` 及发布页公示值完全一致。
   - Windows PowerShell：`Get-FileHash .\Link-0.11.0-a11-release.apk -Algorithm SHA256`
2. 核对签名证书 SHA-256（必须与下述登记值一字不差，不能从非官方包反填）：
   `8FCEF3C80D055929E2A69CBF7A022BEA09C28A55788DC00DE83A444703768E1A`
3. 包名必须是 `app.link.mobile`。本 APK **不是**内测开发包（开发测试包可能使用 `app.link.mobile.fixture` 等不同包名），也不是可调试包（`debuggable=false`、`testOnly=false`）。

## 2. 升级与迁移边界

- **从正式签名 v11 升级到后续同签名版本（如 v12）**：使用 `adb install -r` 或系统安装器直接覆盖安装，应用内任务记录、已完成历史、已保存到 `Download/Link` 的成品文件均保留。若升级时有未完成的下载断点，需在升级完成后在任务页手动确认恢复。
- **从开发/内测包切换到正式签名包**：若旧包包名相同但签名证书不同，系统会拒绝覆盖安装（`INSTALL_FAILED_UPDATE_INCOMPATIBLE`），原数据不会损坏。若包名不同（如 `*.fixture`），可与正式包并存，数据互不共享。
  - 严禁为了强装而直接卸载已有重要未完成任务的旧应用：卸载会删除私有目录中的未完成临时分片与断点，已加密的直链 Keystore 密钥也会随卸载失效（已下载到 `Download/Link` 的公共成品文件不会被卸载删除）。
- **降级安装**：Android 默认禁止低版本号覆盖高版本号。回退前请先确认重要任务已下载完成并落盘到 `Download/Link`；不要在任务下载中直接降级覆盖。

## 3. 数据位置与卸载行为

- **已完成的成品**：保存在公共目录 `内部存储/Download/Link/`（通过系统 MediaStore 写入）。卸载应用不会删除这些成品。
- **未完成的私有临时文件与断点**：位于应用私有目录 `Android/data`（内部 `files/transfers/`）。卸载应用或点任务卡「移除任务和临时文件」会清理这些临时文件（不会删除 `Download/Link` 中已发布的文件）。
- **任务记录与加密直链**：保存在应用私有 `SharedPreferences` 中；「移除记录」只删应用内历史记录，不删已落盘文件；卸载会清空全部应用内记录。
- **删除已落盘成品**：请通过系统「文件」管理器或文件管理 App 进入 `Download/Link` 手动删除，应用不会主动删除你的成品。

## 4. 回退与数据保护建议

1. 卸载或回退前，先用系统文件管理器检查 `Download/Link`，确认重要视频/音频已正常播放。
2. 对于未完成的大任务，优先在应用内完成下载或确认已不需要，再执行卸载重装。
3. 正式签名密钥库（`luma-android-release.jks`）决定后续所有版本的升级链。**一旦对外发布过正式签名包，永远不得丢失或更换该密钥库**，否则老用户无法直接覆盖升级。密钥库密码仅保存在负责人的密码管理器中，请勿存入仓库或聊天记录。
