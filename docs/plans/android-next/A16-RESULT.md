# A16 结果 · 签名、升级与分发准备预检

2026-12-24 · 仅本地只读预检；未创建/导入/读取正式密钥，未构建正式签名包，未发布。

## 已证实

- 身份/版本一致：`applicationId` 与 `namespace` 均为 `app.link.mobile`；`versionCode=11`、`versionName=0.11.0-a11`；`minSdk=29`、`targetSdk=35`、`compileSdk=37`；`build.py` 的 `APP_ID`/版本/输出校验与 `build.gradle.kts` 一致。
- 变体与身份隔离：Debug/Dev 使用 SDK 或 A01 开发身份，均非发行候选；Release 要求包外密钥库、非开发 alias/证书指纹、拒绝工作区内密钥库，且 `build.py` 与 Gradle `verifyReleaseIdentity` 双重拦截。当前进程无 `LUMA_ANDROID_*` 正式环境变量。A15 隔离 Debug 证书 `8c913413…4669357` 为本轮新建独立身份，与 A12B（`6a0560af…4ef13`）、正式身份分列；A12B/A15 均为 `app.link.mobile.a12audit` Debug 包。
- 现有策略证据：`android/tests/test_build_policy.py` exit 0（7 tests OK，含缺凭据/错误指纹反例）；`runtime_notices.py --check` exit 0（modules=106 missing=0）；A11 历史记录含缺凭据（build.py 与 assembleRelease）与错误证书指纹拒签反例。
- Manifest：仅 `INTERNET`、`FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_DATA_SYNC`、`POST_NOTIFICATIONS`、`ACCESS_NETWORK_STATE`；`allowBackup=false`、`usesCleartextTraffic=false`；TransferService 非导出，MainActivity 导出且 `singleTop` + SEND text/plain。

## 待负责人决定

- 正式签名库的保管人、加密离线备份可恢复性、独立登记证书 SHA-256、更新签名路径；本卡不接触私钥/口令。
- 官网或 GitHub APK 分发渠道、版本说明与回退公告口径；未授权远端 CI。

## 需设备 / 需正式候选（006–008 升级缺口）

- 无同应用 ID、同证书、版本递增的两份适用包：目前只有独立测试 ID 的 Debug 包，无正式候选与旧版发行包；缺可丢弃授权设备，升级保留任务/断点/成品与异签拒绝均未执行。开发签名演练不能替代正式签名升级。

## 需修复/补齐（分发前）

- 应用内无版本展示、关于/隐私说明、通知权限用途说明（通知权限在提交任务后直接弹系统对话框；仅 QuickSources 有局部隐私边界文案）；无更新检查入口。
- `RUNTIME-NOTICES.md` 为 POM 许可名称清单，不是最终 APK 的许可证正文/NOTICE；公开分发前仍需核对实际打包文件并补许可证正文与 Android 端分发文稿；根 README 未含 Android 安装说明。
- 远端 CI 未运行，不能作为发布证据。

## 回退与下一步

- 写集：仅本报告与 `docs/NEXT.md` 短句；无文件名/版本/签名/构建改动。
- 下一步 A17：复用 A15 同一冻结候选（输入清单与 APK 摘要），汇总本地可做内测范围；设备项保留待验。
