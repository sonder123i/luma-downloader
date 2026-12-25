# A12B 结果 · 复用本机 SDK 完成隔离 Debug 构建

2026-12-24 · 仅本地执行；未接触设备/模拟器、未安装、未推送、未发布、未改产品源码。

## 结论与基线

- 起点 `HEAD` `7349831`，原有未提交/未跟踪成果未改动；本轮仅新增本报告并更新 `docs/NEXT.md` 对应短句。
- 环境已核实可用：`doctor` exit 0；隔离副本离线构建一次通过，产出可追踪 Debug APK。
- 设备侧仍受阻：未获授权操作真机/模拟器（B01），未开始安装或设备用例；无已登记夹具包（B02）。

## 环境核实（只读）

- JDK：PATH 的 Adoptium Temurin JDK 21（`java`/`javac` 均为 21.0.12.1）。
- SDK `E:\AndroidSdk`：`platforms\android-37\android.jar`、`build-tools\36.0.0`（`apksigner.bat`/`zipalign.exe`/`aapt.exe`）、`platform-tools\adb.exe`、`emulator\emulator.exe` 均存在。
- 仅在子进程设置 `ANDROID_HOME`/`ANDROID_SDK_ROOT`/`JAVA_HOME` 与 PATH，未改全局设置或仓库配置。
- `android/build.py` 要求核对：`ANDROID_HOME`、Build Tools 36.0.0 `apksigner.bat`、`JAVA_HOME` 下 `bin/java.exe` 均满足。
- `android/tests/run_jvm.py --doctor` exit 0：JVM 可执行；Gradle Wrapper 与 `~/.gradle/wrapper` 的 gradle-9.4.1 缓存存在；SDK 平台/Build Tools 可用；未探测设备。

## 隔离构建

- 输入：从工作树白名单复制 58 个文件到 `build/android-next/A12B/20261224-a12b/android`（`src` `compose` `res` `gradle` + `AndroidManifest.xml` `build.py` `build.gradle.kts` `settings.gradle.kts` `gradle.properties` `gradlew` `gradlew.bat` `lint-baseline.xml` `proguard-rules.pro`），无符号链接、无旧 `build`/签名库。
- 输入清单：`.tmp/android-next/A12B/20261224-a12b/input-sha256.txt`（58 行），文件 SHA-256 `98944e5b7d82b58c59560bb9ff8122ee557da76b3ebc6e43a276d1e0f171b9ce`。
- 隔离环境：独立 `ANDROID_USER_HOME=<副本根>/user-android`（生成独立 Debug 身份）；只复用用户级 Gradle 9.4.1 发行与依赖缓存；`--offline`。
- 尝试记录：
  1. 首次调用被本机 PowerShell 对原生 stderr 的停止策略中断（非构建结论），改由 `cmd.exe` 聚合日志。
  2. `build.py --offline --variant Debug --app-id app.link.mobile.a12audit` exit 1，57s：`compileDebugKotlin` 中 JVM 原生内存分配失败（`hs_err_pid34536.log`，Kotlin 编译进程 OOM，系统当时可用物理内存约 732 MiB）。
  3. 等本次 Gradle/Kotlin 进程退出后同输入复试一次：exit 0，45.8s（Gradle `BUILD SUCCESSFUL in 44s`，36 tasks / 8 executed），产物导出与校验由 `build.py` 完成。日志 `.tmp/android-next/A12B/20261224-a12b/build3.log`。

## 产物身份（Debug，非正式包）

- 路径：`build/android-next/A12B/20261224-a12b/build/a11/Link-A11-android.apk`（相对本轮副本根）
- 大小：63,938,941 B；生成时间 2026-12-24 16:57:58
- SHA-256：`dd13e816af7425d63c56bc3b46768916dfc558722496ae05af33533782ce709f`
- 包名/版本：`app.link.mobile.a12audit`，versionCode 11，versionName `0.11.0-a11`，minSdk 29，targetSdk 35，compileSdk 37
- 签名：APK Signature Scheme v2=true，单签名者；证书 DN `C=US, O=Android, CN=Android Debug`，SHA-256 `6a0560af743dba131cf302d33361124cbbb65ff7bc2c93cbcc44838931f4ef13`（本轮隔离 `user-android/debug.keystore`，区别于 A01 开发身份与正式签名）
- 标志：Debug 变体 `application-debuggable`；`zipalign -c 4` exit 0；`apksigner verify` 通过

## 证据变化与未验范围

| 项 | 本轮结果 | 说明 |
| --- | --- | --- |
| B03 环境/构建 | 解决（构建层面） | SDK/JDK/doctor 通过；隔离 Debug APK 已构建并校验 |
| B01 设备授权 | 未变 BLOCKED | 未启动 adb/模拟器、未安装、未读取设备 |
| B02 夹具包/证书 | 未变 BLOCKED | 无已登记隔离夹具包 |
| A11-002/003/009/010/011 | 仍 BLOCKED，阻塞仅剩 B01/B02 | B03 已移除；设备与安装结果未执行 |
| A11-005 | 仍 BLOCKED（B01） | 无获授权国内 ARM64 真机 |

- 证据类型：代码/环境审查 + 离线隔离构建；不含安装、模拟器、真机或正式候选证据。Debug 身份与正式签名严格分列。

## 下一张卡与最短复跑

- A13 接续建议：先读 `docs/plans/android-next/A13.md`。优先选 031–035 发布中断/重复成品或 016–021 断点拼错中尚未覆盖的一组，按既有 `PublicationChecks`/`RangeChecks` 写最小失败测试；无设备先做纯 JVM。设备侧首测仍等 B01 授权 API 30/35 可丢弃模拟器，安装本轮同输入 APK 复验 A11-002/003、009–011（首看分享不自动入队、重复确认仅一份、取消零入队）。
- 最短复跑：`run_jvm.py --doctor` 只读核对；构建按 `docs/plans/android-next/A12B.md` 第 2 节在全新运行标识副本执行，核对输入清单哈希后比对 APK SHA-256。
- 回退范围：仅删除本轮新建的 `build/android-next/A12B/20261224-a12b`、`.tmp/android-next/A12B/20261224-a12b`、本报告及 `docs/NEXT.md` 的对应短句；未改产品与旧验收数据。
