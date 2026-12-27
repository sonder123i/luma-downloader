# Android 0.1.0-beta.1 内部 Release 候选构建记录

2026-12-27 · 方案 A（复用上游 `youtubedl-android 0.18.1` 预编译原生运行库，无 WSL）· 正式签名沿用 A11 身份 · 未操作手机、未公开发布、未修改 `dist` 或 `build/win020`。

## 产物与摘要

- APK：`build/android-0.1.0-beta.1/release/Link-0.1.0-beta.1-android-release-internal-candidate.apk`
- 版本：`app.link.mobile`，`versionCode 12`，`versionName 0.1.0-beta.1`，`minSdk 31`，`targetSdk 35`
- SHA-256：`8370776e4aef7c1833394d58b530fec8cf0da5fc8cb7342163e39165d9390cdb`
- 签名者证书 SHA-256：`8FCEF3C80D055929E2A69CBF7A022BEA09C28A55788DC00DE83A444703768E1A`（单签名者，与 `android/RELEASE.md` 独立登记值一致）
- 随包许可资产：`assets/third_party_licenses.txt`（头部标注 `INTERNAL RELEASE CANDIDATE`，166 个 Gradle 坐标 0 未确认，SHA-256 前缀 `0458e3a2bf6934e9`）

## 已通过检查

- `prepareWebEngine`：Windows 下独立运行（无 WSL），`manifest.json` 强校验 4 ABI 共 12 个 `.so` 与 AAR 摘要，生成确定性 `extractor.pyz` 与 LF `*.links` 及 `webEngine-manifest.json`。
- `verifyReleaseIdentity`：`-PinternalCandidate=true` 校验通过（默认公开发行仍强拦 `INTERNAL RELEASE CANDIDATE` 与 `INTERNAL DRAFT`）。
- R8 混淆与资源裁剪（`minifyReleaseWithR8`、`shrinkResources`）通过。
- `lintVitalRelease`：`Lint found no errors or warnings`。
- `android/build.py` 导出校验：许可资产、`apksigner`、单一签名者与证书指纹、`zipalign -c 4`、包名/版本码、非 debuggable/testOnly、权限清单全部通过。
- APK 包内深度核验：4 ABI 共 12 个 `.so` 与 `manifest.json` 逐字节/SHA-256 一致；4 份 LF `*.links` 与 `extractor.pyz` 与 `webEngine-manifest.json` 一致；`assets/third_party_licenses.txt` 与源资产一致；`native-code` 覆盖 `arm64-v8a`、`armeabi-v7a`、`x86`、`x86_64`。
- A11 → 12 离线升级链核验：`build/a11/release/Link-A11-android-release.apk`（`versionCode 11`, `minSdk 29`）与新候选（`versionCode 12`, `minSdk 31`）同包名 `app.link.mobile`、同单签名者证书 `8FCEF3C80D055929E2A69CBF7A022BEA09C28A55788DC00DE83A444703768E1A`（Android 10/11 不可升级）。
- 已生成随发行对应的源码清单：`build/android-0.1.0-beta.1/release/luma-android-0.1.0-beta.1-corresponding-sources-manifest.json`（5,729 字节，关联 19 份归档共 `353,402,070` 字节及 3 项未闭合缺口）。
- 离线回归：`test_license_gate` 3/3、`test_prepare_repro` 4/4、`check_native_sources`（19 归档/7 配方/12 二进制/664 Py 文件）、`test_build_policy` 11/11。

## 真机升级与冷启动验收（RMX2176 / Android 12 API 31 / arm64-v8a）

- 设备 `RC7TCQL7RG69BU6L`（原装旧版为 Debug 签名 `versionCode=11`，经用户确认后卸载）。
- 先安装旧 A11 正式包（`versionCode=11`, `minSdk=29`, `targetSdk=35`, 非 `DEBUGGABLE`）：安装成功并启动零崩溃（PID `23646`）。
- 同签覆盖升级至 RC12（`pm install -r`）：`Success`（`firstInstallTime=2026-12-27 14:36:33` → `lastUpdateTime=2026-12-27 14:37:04`，`versionCode=12`, `minSdk=31`, `targetSdk=35`, `versionName=0.1.0-beta.1`，无 `DEBUGGABLE`）。
- RC12 首次冷启动 `706 ms`（PID `24063`，0 崩溃）；强杀后二次冷启动 `431 ms`（PID `24208`，0 崩溃）；实机截图 `.tmp/device-rc12.png` 渲染正常。
- **首页登录入口优化（已重打并覆盖安装）**：在 `HomeCommandDock.kt` 与 `GlasmioPreviewApp.kt` 顶栏右上角新增一键「登录」胶囊按钮直达 `AccountsActivity`。新包 SHA-256 `9b1bff1cb192e8bc10777d7fa177889d1a640ac0cc55a944d22a1eb893dba628`（`141,429,238` 字节，同 A11 正式签名），RMX2176 冷启动 `738 ms`（PID `24787`，0 崩溃），截图 `.tmp/device-rc12-login-btn.png` 渲染清晰。

## 未验范围与公开发行阻塞

- **真机功能待验**：四站账号登录、锁屏、切网、真实下载成品及跨升级断点续传。
- **公开发行仍受阻**（详见 [CORRESPONDING-SOURCE.md](../../android/licenses/CORRESPONDING-SOURCE.md)）：
  1. GitHub Release 对应源码归档尚未上传（`github_release_uploaded: false`）。
  2. 上游 `youtubedl-android 0.18.1` 未记录确切 Termux 构建修订与逐 ABI 补丁。
  3. `pycryptodomex` 编译扩展（`.abi3.so`）来源尚未证明。
- **未复制到 `dist/`**，未对外发布。
