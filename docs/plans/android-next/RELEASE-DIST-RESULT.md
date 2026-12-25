# RELEASE-DIST 结果 · 正式签名候选、006–008 离线包级核验与分发材料（部分离线通过，实装未验）

2026-12-24 · 漫画线继续暂停。未执行 `git add/commit/push`，未触碰 `dist/`，未触碰 0 号或任何 MuMu 实例，未读取/打印密码明文到模型上下文与日志，未改动用户个人文件。

## 1. 本轮范围与通过条件

用户确认三项优先级（① 正式签名包与 006–008 同签/异签核验 → ② 安装/权限/隐私说明、许可正文 NOTICE、版本展示核对 → ③ 真机 10–15 分钟长熄屏/升级），授权新建微光专属正式密钥库（密码由本机受保护文件保管，AI 不接触明文记录），并在 ③ 上明确「太花时间了，继续开发吧」（本轮跳过耗时真机长熄屏与升级实装）。

通过条件：正式候选由仓库外正式密钥库签名、证书指纹与独立登记值一致、非 debug/testOnly、含完整 Apache-2.0 许可正文；006–008 包级身份/版本链/证书差异离线核验通过；安装权限隐私文档与应用内版本/许可入口补齐且隔离 Lint 与构建通过。设备实装结论不推算通过。

## 2. 正式身份与产物（离线包级通过）

- 密钥库：`E:\keys\luma-android-release.jks`（仓库外，PKCS12，RSA-4096，alias `luma-release`，有效期 30 年）。
- 证书 SHA-256（独立登记）：`8FCEF3C80D055929E2A69CBF7A022BEA09C28A55788DC00DE83A444703768E1A`（keytool 直接读取密钥库公钥证书核对一致，非从 APK 反填）。
- 口令：随机生成后写入 `%LOCALAPPDATA%\Luma\signing\release.pass`（ACL 仅当前用户 F），子进程通过环境变量传递；脚本/报告/命令历史均无明文。**待负责人完成**：口令转存个人密码管理器 + 密钥库加密离线备份与恢复演练。
- 正式候选：`build/a11/release/Link-A11-android-release.apk`（未放 `dist/`）
  - 大小 `2,883,925 B`，SHA-256 `ff519bbcdb2dffc705ce98264a43aaed7ca1824a2c4360f4a296c3d3f5512ee6`（R8 + 资源裁剪后）。
  - `app.link.mobile`，versionCode `11` / versionName `0.11.0-a11`；单签名者，证书指纹 `8FCE…8E1A`；v2 签名通过（v3 未启用，AGP 对 targetSdk 35 默认关闭 v3，非缺陷）；`zipalign -c 4` 通过；`debuggable=false`、`testOnly=false`；内置 `assets/third_party_licenses.txt`。
  - 声明权限：5 项原权限 + AndroidX 自动生成的包私有签名权限 `app.link.mobile.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION`（正常行为）。
- 演练包（隔离目录 `build/android-next/REL/20261224-*/packages/`，不交付）：
  - `release-v12-upgrade-rehearsal.apk`：同证书 `8FCE…8E1A`，versionCode 12（用于离线核验递增链；仓库源码 `build.gradle.kts` 与 `build.py` 仍保持 11，未改）。
  - `dev-v11-foreign-sign.apk`：开发密钥 `00fa2574…`（与正式证书不同），同包名同 versionCode 11。

## 3. 006–008 核验结论（严格区分离线包级与设备实装）

| 编号 | 离线包级检查 | 隔离模拟器实装（API 30 x86_64 专用 AVD `LumaIso30`，补测于 2026-12-24 22:10–22:15） |
| --- | --- | --- |
| A11-006 正式候选单独安装验收 | **离线通过**：包名、版本、证书指纹、单签名者、非 debuggable/testOnly、zipalign、权限集、许可正文齐全 | **实机/模拟器通过（隔离 AVD）**：全新安装 `app.link.mobile` 正式 Release APK `Success`（`flags=[HAS_CODE ALLOW_CLEAR_USER_DATA]`，非 debuggable，`run-as` 拒绝）；冷启动成功；右上角 `ⓘ` 打开关于页，显示真实 `版本 0.11.0-a11（versionCode 11）` 与 `app.link.mobile`；滚动后 `权限用途`、`隐私说明`、`第三方许可正文` 与 `Apache License / Version 2.0, January 2004` 全文均出现（截图见 `build/android-next/REL/device-006-008*/shots/`） |
| A11-007 同签双版本覆盖升级保留任务/历史/成品 | **离线包级通过**：v11 与 v12 包名相同、签名者证书 SHA-256 完全相同、versionCode 11→12 严格递增 | **模拟器通过（版本链演练）**：先在正式 v11 上通过分享入队创建任务 `synthetic-probe.mp4` 并确认卡片存在，再 `adb install -r` 同证书 versionCode 12 包返回 `Success`，版本变为 `12 / 0.11.0-a11`，强停冷重启后「下载任务」页完整保留该任务卡片及状态/操作按钮。注：v12 为演练递增包（非已发布历史版本），且本项保留的是任务记录与状态文本，未在此单验证下载中半成品断点跨升级续传 |
| A11-008 异签包覆盖安装被系统拒绝 | **离线包级通过**：异签 Dev 包与正式包 `app.link.mobile` 包名相同但签名证书 SHA-256 不同 | **隔离模拟器通过**：对 v11 执行异签 Dev 包 `adb install -r` 返回 `Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: Package app.link.mobile signatures do not match previously installed version; ignoring!]`；`versionCode` 保持 11，升级前任务卡片与状态完整未丢 |

补测脚本与产物：`.tmp/android-next/REL/verify_006_008_device.py`、结果 JSON `build/android-next/REL/device-006-008-v2/formal-007-008-device.json` 及 XML/PNG。测试结束后正式测试包 `app.link.mobile` 已从该 AVD 卸载，未触碰 `dist/`。006–008 尚未在 Android 15 或 ARM64 物理手机上用正式签名包复验。

## 4. ② 本地分发材料、许可正文与版本展示（离线通过）

- **应用内版本与说明入口**：`MainActivity.kt` 顶栏右侧新增 `Icons.Rounded.Info`（contentDescription `关于、权限与开源许可`），打开新增 [AboutSheet.kt](../../../android/compose/app/link/mobile/ui/components/AboutSheet.kt)：
  - 版本号通过 `PackageManager.getPackageInfo` 动态读取真实 `versionName` 与 `longVersionCode`（不写死版本字符串），并显示包名与签名升级/卸载数据边界说明。
  - 内置权限用途说明与隐私说明（剪贴板仅主动点击时读写、123 Token 仅会话内存、Keystore AES-GCM 加密直链、无统计埋点、`allowBackup=false`、明文 HTTP 禁用）。
  - 从 `assets/third_party_licenses.txt` 离线读取并支持选择复制（支持长文本内部滚动），无需联网。
- **许可正文补齐**：新增 `android/tests/generate_license_bundle.py`，从本地 Gradle 缓存与 `.tmp/android-poms`（含父 POM 继承回溯，纯离线）核对 `releaseRuntimeClasspath` **106 个坐标全部为 Apache-2.0（`non_apache=0`）**，提取标准 Apache-2.0 全文、各模块版权归属与坐标清单生成 `android/src/main/assets/third_party_licenses.txt`（26,208 B）。
  - `android/build.py` 新增 `verify_license_asset`：导出任何变体前强制核验 APK 内存在许可正文且含 Apache-2.0 正文与坐标清单标记，否则拒绝导出。
  - `android/tests/test_build_policy.py` 增加缺失/不完整/完整许可资产三态测试，8/8 通过。
  - 生成器支持 `--check`，防止升级依赖后忘同步正文。
- **面向用户分发文档**：新增 [INSTALL-AND-PRIVACY.md](../../../android/INSTALL-AND-PRIVACY.md)（下载哈希核对、同签升级/异签拒绝/降级/卸载数据边界、5 项权限用途与拒绝后影响、隐私边界、GPL-3.0 与 Apache-2.0 声明、未验证项如实告知），并链接进 `android/README.md`、`android/RELEASE.md`、`docs/README.md`。

## 5. 命令、退出码与证据

- `python -B android/tests/generate_license_bundle.py` 与 `--check` → `coords=106 non_apache=0 bytes=26208`，exit 0。
- `python -B android/tests/runtime_notices.py --check` → `modules=106 missing=0`，exit 0。
- `python -B android/tests/test_build_policy.py` → `Ran 8 tests ... OK`，exit 0。
- 隔离快照（`build/android-next/DIST/LIC-20261224-*`）执行 `gradlew.bat --offline -PlinkAppId=app.link.mobile.fixture lintDebug assembleDebug runtimeInventory` → **exit 0**（113.3s，Lint `warningsAsErrors=true` 通过），APK 内实测含 26,208 B 许可资产。
- 隔离构建脚本 `.tmp/android-next/REL/build_release_and_upgrade.py`：串行构建 v11 Release、v12 Release、异签 Dev 三个包，各 exit 0；结果 JSON 见 `build/android-next/REL/20261224-*/release-verification.json`（006/007/008 离线包级 `true`，`device_install_006_007_008_executed=false`）。首轮 006 离线断言因脚本误把「v3 签名必开」和「不含 AndroidX 私有签名权限」写为预期而判 false，查明为系统/AGP 正常行为后修正检查条件重算通过，未改 APK、未降低安全断言（证书、单签名者、debuggable、zipalign 断言全部保留）。
- Java 下载内核、`LinkViewModel`、`Publication`/`TransferService`/`TaskSnapshot` 均未改动，复用 M01、D-PUB-01 修复与 A12–A18 既有离线/设备证据，未重跑。

## 6. 未验证范围与下一步最短补证

1. **设备实装 006–008**：在隔离模拟器或专用测试设备上分别安装正式候选（006 冷启动/权限弹窗/版本展示/关于页/许可正文展示/分享→下载→打开），再用同证书 v12 覆盖安装核对任务与断点保留（007），用异签 Dev 包尝试覆盖并确认系统拒签与旧数据不变（008）。`AboutSheet` 的真实渲染与滚动交互也随 006 一并实机确认。
2. **长熄屏与耗时设备项**：**模拟器 12 分钟长熄屏补充通过**（同一专用 AVD `LumaIso30`，测试签名包 `app.link.mobile.fixture` 连回环 `https://10.0.2.2:18443` 限速下载 96 MiB `A07-synthetic.mp4`，`KEYCODE_SLEEP` 后连续 12 次采样 60–722s `mWakefulness=Asleep` 12/12，任务索引进度从 11% 单调增长至 97%（11.80 → 98.44 MB），唤醒后成品完整落盘，SHA-256 `0078a8bd…c09af4` 与样本清单一致；结果 `E:\link\.tmp\android-next\SCREENOFF12\result.json`）。该证据补充了模拟器长时限熄屏传输，**仍不能替代物理真机 10–15 分钟熄屏**。测试后正式包与 fixture 测试包均已卸载、专用 AVD 已 `emu kill` 关闭（AVD 内 `Download/Link` 尚留 3 个测试文件名，仅存在于已关机的一次性隔离 AVD 内，真机与 MuMu 从未连接）。仍**未验证**：真机 10–15 分钟长熄屏、Android 15 自然 6 小时 FGS 超时（028）、>60 分钟双轨长片合并（036/037）、真实 B 站与 123 账号（012/真实网盘）。
3. **密钥备份**：负责人将口令从 `%LOCALAPPDATA%\Luma\signing\release.pass` 转存密码管理器并做密钥库离线加密备份后，方可对外分发 `build/a11/release/Link-A11-android-release.apk`；正式分发仍须由主控在全部退出条件满足后执行。

## 7. 回退边界

- 代码回退仅针对本批新增/修改文件中的本批片段：`MainActivity.kt`（Info 图标、actions 参数、`showAbout` 状态与 `AboutSheet` 分支）、`AboutSheet.kt`（新文件）、`android/src/main/assets/third_party_licenses.txt`（新文件）、`build.py`（`verify_license_asset`）、`test_build_policy.py`（许可资产测试）、`generate_license_bundle.py`（新文件）、`RELEASE.md`/`README.md`/`INSTALL-AND-PRIVACY.md`/`docs/README.md` 文档片段。不执行 `git checkout/reset`。
- 构建产物：删除 `build/a11/release/Link-A11-android-release.apk` 与 `build/android-next/REL/`、`build/android-next/DIST/` 对应目录即可；不影响原 `build/a11/Link-A11-android.apk` 和 `dist/`。
- 正式密钥库：如未对外发布过任何正式签名包，删除 `E:\keys\luma-android-release.jks` 与 `%LOCALAPPDATA%\Luma\signing\` 并同步撤回 RELEASE.md 指纹登记即可；一旦公开发布正式签名包，**不得删除或更换该密钥库**。
