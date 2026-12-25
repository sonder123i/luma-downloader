# Android A11 构建与签名交接

首发渠道由负责人确定为官网或 GitHub 直接分发 APK。当前保留 app.link.mobile、versionCode 11、0.11.0-a11、minSdk 29、targetSdk 35、compileSdk 37。若以后上架商店，重新核对当时政策并补系统行为回归。本轮只做本机验收，没有推送、上传或分发。

## 日常开发

按 [README](README.md) 准备 Windows SDK、JDK、虚拟环境和缓存。在根目录运行以下命令。

    .\.venv\Scripts\python.exe -B android/build.py --offline

默认 Dev 开启 R8 和资源裁剪。优先使用已有 A01 开发密钥，缺失时由 SDK 提供 Debug 身份。Dev 和显式 --variant Debug 共用旧导出路径 build/a11/Link-A11-android.apk，会替换上一次开发导出。两者都禁止公开分发。测试包可用 --app-id 指定独立包名。构建脚本仅在变体、包名、版本、签名及对齐验证通过后替换目标 APK。旧文件在失败后可能仍然存在，必须核对本次退出码和摘要。

## 正式身份与升级

建议由项目负责人在本机保管独立签名库，放在仓库和同步目录外，另做加密离线备份，口令单独交给密码管理器。首次公开分发前先验证备份可恢复，独立登记证书 SHA-256，并确定后续保管人。不要把密钥、口令、完整环境或私有路径交给 AI、Git、CI、构建扫描或工单。

**正式身份登记（2026-12-24 经负责人授权创建，仅用于后续 `app.link.mobile` 正式包）**：

- 密钥库：`E:\keys\luma-android-release.jks`（仓库外，PKCS12，RSA-4096 / SHA256withRSA，有效期 10950 天，alias `luma-release`）。
- 正式签名证书 SHA-256（独立登记值，不是从待验 APK 输出反填）：`8FCEF3C80D055929E2A69CBF7A022BEA09C28A55788DC00DE83A444703768E1A`。以后发布任何正式候选都必须比对这一指纹，绝不更换。
- 口令保管：创建时由随机数生成器产生，保存在 `%LOCALAPPDATA%\Luma\signing\release.pass`（NTFS ACL 已限制为仅当前 Windows 用户完全控制），未写入仓库、Git、日志或交接文档。负责人应尽快把口令转存到个人密码管理器，并对 `luma-android-release.jks` 做一次加密离线/U 盘备份并实测可恢复（本机 ACL 文件不是异地备份）。
- 非交互本机构建（负责人已授权本机环境时）可临时设置进程级 `LUMA_ANDROID_KEYSTORE`、`LUMA_ANDROID_ALIAS`、`LUMA_ANDROID_CERT_SHA256` 与口令环境变量后运行 `.\.venv\Scripts\python.exe -B android/build.py --offline --variant Release`；正式交互方式仍推荐下方的 `--prompt`。

**2026-12-24 首份正式签名 Release 候选与离线升级链核验**：`build/a11/release/Link-A11-android-release.apk`（2,883,925 B，SHA-256 `ff519bbcdb2dffc705ce98264a43aaed7ca1824a2c4360f4a296c3d3f5512ee6`，versionCode 11 / `0.11.0-a11`，`app.link.mobile`，单签名者证书指纹与上方独立登记值一致，非 debuggable/testOnly，`zipalign -c 4` 通过，含 `assets/third_party_licenses.txt`）。另在隔离目录构建了同签 versionCode 12 演练包与异签 Dev 包做离线证书/版本链核对，也未复制到 `dist/` 或发布。**补测（专用 API 30 隔离 AVD `LumaIso30`）**：正式候选全新安装（006）、异签包覆盖被拒且原任务保留（008，`INSTALL_FAILED_UPDATE_INCOMPATIBLE`）、同签 versionCode 12 覆盖升级后任务记录保留并冷重启正常（007）均已在该模拟器实测通过；尚未在 Android 15 或 ARM64 真机上用正式签名包复验，下载中断点跨升级续传未验。详情见 [本轮结果](../docs/plans/android-next/RELEASE-DIST-RESULT.md)。

同包名不同签名无法按普通更新覆盖旧开发版。先保留开发包及其身份，开发测试继续用原身份或独立包名，禁止直接卸载清数据。旧内测用户如需迁移，先确认数据导出、恢复和回退方案，未支持的任务记录不得承诺可迁移。正式版以后固定签名，升级前递增 versionCode，同步 build.py 的版本检查和测试。参考 [Android 应用签名](https://developer.android.com/studio/publish/app-signing)。

## 负责人本地发布前检查

1. 在受信任的新终端中设置进程级 LUMA_ANDROID_KEYSTORE（仓库外绝对路径）、LUMA_ANDROID_ALIAS、LUMA_ANDROID_CERT_SHA256（独立登记的 64 位十六进制，无冒号）。不要用待验 APK 的输出反填预期值。禁用外部签名注入，勿用全局持久变量。
2. 材料及渠道确认后才执行下方命令。交互输入库密码和密钥密码，后者留空表示相同。脚本仅向子进程传递 LUMA_ANDROID_STORE_PASSWORD 和 LUMA_ANDROID_KEY_PASSWORD 等配置，结束后关闭终端。不要把密码放入命令行。使用已缓存依赖，禁用配置缓存。

       .\.venv\Scripts\python.exe -B android/build.py --offline --variant Release --prompt

3. Gradle 验证包名、路径、证书与开发身份。导出入口再用 [apksigner](https://developer.android.com/tools/apksigner) 校验单签名者及 SHA-256，用 zipalign 和 aapt 核对对齐、包名、版本和测试标志。仅以成功导出的 build/a11/release/Link-A11-android-release.apk 为候选。比对独立登记的证书指纹，另记本次文件 SHA-256。若缺材料、指纹不一致或身份不明，停止发布，禁止拿开发包顶替。
4. 在隔离设备用合成数据演练同签名旧版到高版本覆盖升级，核对记录、断点、成品和重启恢复。另验不同签名拒绝且旧数据完整。补 Android 15/16、真机、许可证正文及 NOTICE 审查。任何一步未完成均不标为可发布。

## TASK-003 与 TASK-004 验收边界

[A11 本地记录](a11/checks.json)来自工作树源码快照，隔离构建目录与 Android 用户目录，复用本机 SDK、Wrapper 及依赖缓存。未用远端 checkout 或全空缓存。旧 [A10 记录](checks.json) 与原开发包保留。上轮 [Android 15 合成恢复](../docs/plans/engineering-audit/ANDROID-DEVICE-REVIEW.md) 仅对应当时独立测试包。本轮未安装 APK。远端 Actions、正式签名正向构建和真实升级仍待验。

复验负例时在无正式环境变量的独立快照运行 build.py --offline --variant Release 与 gradlew.bat -p android --offline assembleRelease，分别应返回非零并提示签名未配置，检查没有新增 Release APK。运行 android/tests/test_build_policy.py 覆盖错误指纹等反例。不要在含旧成品的目录根据文件存在与否判断成功。

版本集中在 [版本目录](gradle/libs.versions.toml)。Lint 只迁移了四条原依赖位置，保留 11 条历史问题。新工作流仅构建 Debug、校验基线和解析依赖，无发布步骤。更新依赖后运行 runtimeInventory，再运行以下命令对照 [运行时许可清单](RUNTIME-NOTICES.md)。

    .\.venv\Scripts\python.exe -B android/tests/runtime_notices.py --check
    .\.venv\Scripts\python.exe -B android/tests/generate_license_bundle.py --check

缺 POM 时可显式加 --fetch-missing 读取公开 Maven 元数据。更新清单时去掉 --check，确认 missing=0 后复查差异。清单含传递依赖和平台模块，不能替代最终分发材料审查。

完整 Apache-2.0 许可正文与 106 个运行时坐标归属已生成到 `android/src/main/assets/third_party_licenses.txt`（随 APK 打包，应用内「右上角 ⓘ」可查看），`android/build.py` 导出前会强制检查该文件存在且包含 Apache-2.0 正文。官网/GitHub 分发时随 APK 附上 [INSTALL-AND-PRIVACY.md](INSTALL-AND-PRIVACY.md)（安装、哈希与证书核对、同签升级/异签拒绝与卸载数据边界、权限与隐私说明）及 `RUNTIME-NOTICES.md`。
