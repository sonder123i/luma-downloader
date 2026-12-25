# 微光下载器 Android 端 · 安装、升级、权限与隐私说明

适用版本：`versionCode 11` / `versionName 0.11.0-a11`（以应用内「右上角 ⓘ → 版本」显示为准；当前为实验性伴生端，Android 10 / API 29 及以上）。本说明对应官网或 GitHub Releases 直接分发 APK 的场景，不承诺应用商店政策合规。

## 1. 下载与安装前核对

1. 只从项目官网或官方 GitHub 仓库 Releases 页面下载 APK，不要安装群聊、网盘转存或第三方站点转发的同名包。
2. 下载后在电脑上核对 SHA-256 与页面公示值一致（Windows PowerShell：`Get-FileHash .\Luma-android.apk -Algorithm SHA256`）。当前尚未发布正式签名包；正式发行页应同时公示 **APK SHA-256** 与 **签名证书 SHA-256**。
3. 系统开启「安装未知应用」权限后安装。应用要求 minSdk 29（Android 10）及以上，不支持 Android 9 及以下。
4. 本应用与桌面端（Windows）是独立产品，手机端不会自动同步桌面队列。

## 2. 升级、覆盖安装与回退的数据边界

- **同签名、versionCode 递增**：可以直接覆盖安装，应用内任务记录、已完成历史、已加密直链（Keystore 密文）和已保存到 `Download/Link` 的成品都会保留。
- **签名不同（如开发内测包换成正式签名包）**：Android 系统会拒绝覆盖安装，不会损坏旧包数据。若必须迁移，先手动备份或确认重要文件已在 `Download/Link`，卸载旧包会清除应用内任务记录与私有未完成断点，且加密直链的 Keystore 密钥随之失效，未完成任务需重新导入链接。内测开发包（如 `app.link.mobile.fixture` / `.audit` 等独立测试 ID）与正式包 `app.link.mobile` 包名不同，可并存但互不共享数据。
- **降级安装（versionCode 回退）**：Android 默认拒绝降级覆盖（除非用户卸载后重装或调试模式强制允许）；卸载重装同样丢失未完成任务与私有断点。因此回退前请先确保任务已完成落盘。
- **卸载应用**：不会删除已经发布到系统 `Download/Link` 目录的成品文件；会删除应用私有目录中的临时文件、断点（`.link-resume-*` / 私有 checkpoint）以及应用内任务数据库/偏好设置。若要一并清理成品，请在系统「文件」应用或文件管理器中删除 `Download/Link` 内不需要的文件。
- **应用内移除任务**：任务卡「仅移除记录」不会删除已落盘成品；不可重建的「成品待核对」卡片可确认「移除任务和临时文件」清理私有临时数据，不删公共目录文件。

## 3. 权限与用途

应用 Manifest 仅声明以下 5 项权限（**不申请**「所有文件访问 / MANAGE_EXTERNAL_STORAGE」，不读取通讯录、位置、电话或相机）：

| 权限 | 用途 | 拒绝后的影响 |
| --- | --- | --- |
| `INTERNET` | 解析公开分享/直链、发起 HTTPS 下载与断点续传、访问用户输入令牌的 123 云盘开放平台接口 | 核心联网下载不可用（本地授权文件复制亦受限） |
| `ACCESS_NETWORK_STATE` | 判断网络可用性与「仅使用 Wi-Fi 下载此文件」开关的网络类型 | 网络状态判断失效，离线/等待 Wi-Fi 提示可能不准确 |
| `FOREGROUND_SERVICE` 与 `FOREGROUND_SERVICE_DATA_SYNC` | 应用退到后台或锁屏熄屏时继续执行下载队列（Android 前台服务规范要求） | 切后台后下载更容易被系统中断 |
| `POST_NOTIFICATIONS`（Android 13+ 运行时申请） | 显示正在进行的下载进度和完成提醒 | 下载仍可继续，但通知栏不显示进度提醒 |

存储与媒体访问说明：成品通过系统 MediaStore 写入公共 `Download/Link` 目录（Android 10+ 无需存储权限）；「网盘与设备文件 → 选择文件」通过系统文件选择器（Storage Access Framework）仅读取用户明确勾选且已授权 URI 的文件。

## 4. 隐私边界（与源码行为一致）

- **剪贴板**：只在用户主动点「粘贴并识别」时读取一次剪贴板文本；点「复制提取码」时写入剪贴板。应用不在后台监听剪贴板。
- **123 云盘令牌**：用户手动粘贴的 Access Token 仅驻留内存会话（`Pan123` / `panSession`），关闭弹窗、切换会话或进程结束即丢弃，不写入 SharedPreferences、日志或通知。请只粘贴个人 Access Token，不要粘贴登录密码或 Cookie。
- **加密保存直链**：勾选「加密保存此直链，重启后可继续」后，链接用 Android Keystore 中的 AES-256-GCM 密钥加密后存入任务索引（AAD 绑定任务 ID），任务名称和状态文本仍以明文保存在本地任务记录中。未勾选时链接只驻留当前进程内存，进程被杀后需重新导入。
- **网络与第三方服务**：不集成广告 SDK、统计埋点或崩溃上报 SDK；不主动上传用户文件。网络请求只发往用户输入的链接、公开解析接口、123 云盘接口或系统选择器文件提供方。`usesCleartextTraffic=false`，普通 HTTP 明文流量被禁止；`allowBackup=false`，应用私有数据不参与系统云备份。
- **隐私分享上下文**：分享链接中的提取码等上下文只驻留当前会话内存，不写入通知文案。

## 5. 开源许可证与第三方声明

- 应用主体代码遵循 **GPL-3.0-or-later**（见仓库根 [LICENSE](../LICENSE)）。
- Android 运行时依赖（AndroidX、Jetpack Compose、Kotlin / Kotlinx Coroutines、JetBrains 注解、JSpecify、Guava listenablefuture 等共 106 个 releaseRuntimeClasspath 坐标）全部为 **Apache License 2.0**。
- 完整 Apache-2.0 许可证正文、版权归属和各组件坐标清单已内置于 APK `assets/third_party_licenses.txt`，可在应用内右上角「ⓘ → 第三方许可正文」直接查看（无需联网），也可由离线脚本 `android/tests/generate_license_bundle.py --check` 对照运行时清单核验。坐标与 POM 许可名称盘点见 [RUNTIME-NOTICES.md](RUNTIME-NOTICES.md)。

## 6. 已知未验证边界（如实告知）

- 正式签名候选（versionCode 11）的全新安装、关于页权限/隐私/Apache 许可正文展示、同签 versionCode 12 覆盖升级保留任务记录、异签覆盖拒绝均已在隔离模拟器实测通过。
- Android 15 缩短前台服务时限（`onTimeout` 干净停止与断点保留）已在专用 Android 15（API 35）隔离模拟器实测通过；超过 60 分钟双轨音画合并与截断拒绝也已在 Android 11（API 30）模拟器通过真实媒体框架验证。
- **仍需注意的支持边界**：
  - 123 云盘开放平台令牌流程仅通过离线合成响应测试，未完成真实 123 网盘账号登录与下载验收。
  - 国内 ARM64 物理真机（含 Android 15 真机 10–15 分钟长熄屏与正式签名升级）受测试设备条件限制，仅有早期 Android 12（realme RMX2176）开发测试包的部分证据。
  - 单次多选批量入队上限为 50 集，超出部分不自动入队；请分批确认下载。
  - 未完成的边界不视为已全面覆盖，使用前请核对发布说明中的「已知问题与支持范围」。
