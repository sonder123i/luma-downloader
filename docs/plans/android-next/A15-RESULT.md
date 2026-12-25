# A15 结果 · 取消/覆盖请求不再写入过期错误状态

2026-12-24 · 改动 Android 工作台 ViewModel；隔离离线构建与 Lint 通过，设备体验未验。

## 范围与根因

- 起点 `HEAD` `7349831`，保留原有未提交改动；本轮仅编辑 `android/compose/app/link/mobile/LinkViewModel.kt`。
- 根因：用户点“取消”或新请求取消旧请求时只调用 `Job.cancel()`，不移除/不改变 `revision`；旧协程的 `catch (e: Exception)` 会吞掉 `CancellationException` 并按 `revision` 未变继续写 UI 状态，导致取消后显示失败错误，或旧请求覆盖新请求的加载/成功状态。
- 改前路径（代码级）：`cancelDropbox` / `cancelBiliInspect` / `cancelBiliStream` / `cancelDirectSeal` / `cancelDocuments` / `dismissPanSheet` / 重选分集或分页触发的取消。改后同一路径重新抛出 `CancellationException`，不再更新旧状态。
- 写集：上述 7 处异步处理（`downloadDirectSingle` 加密分支、`downloadDropbox`、`inspectBiliVideo`、`loadBiliStream`、`inspectDocuments`、`loadPanLocation`、`panResolveAndEnqueue`）各补 `CancellationException` 直接重抛及 import；未改授权、传输、存储与发布逻辑。

## 验证

- 隔离快照：`build/android-next/A15/20261224-a15/android`，58 文件，输入清单 SHA-256 `cda97bb2b863a3dec8c345aa0fc794fc79d9d1f5c2119b503718272289067fa5`。
- Debug 构建：首次 exit 1（55.8s，系统内存紧张时 D8/Kotlin OOM，非代码错误）；进程退出后同输入复试一次 exit 0（31.9s，`BUILD SUCCESSFUL`），产物 `build/android-next/A15/20261224-a15/build/a11/Link-A11-android.apk`。
- APK 身份：63,938,941 B，SHA-256 `a75515bfbe204fad7bc0738bf0b7d62284b201d21644ab4eedd41fab4fca0228`；`app.link.mobile.a12audit` versionCode 11 / `0.11.0-a11`；Debug 可调试；单签名者本轮隔离 Android Debug 证书 `8c9134135dc676c9bab18f87c019b22e3a91040203ef19749b2fb413c4669357`（非正式签名）。
- Lint：副本根 `android/gradlew.bat -p android --offline --no-daemon --console=plain lintDebug` exit 0，47.7s，无新增问题（历史 11 条基线保留）。
- 无设备：未执行 Compose 点击复现、深色/约 200% 字体/≥840dp/键盘/读屏检查；取消后的实际 UI 需授权设备复验（B01）。构建通过不等于体验通过。

## 回退与下一步

- 回退：移除该 import 与 7 处 `catch (e: CancellationException) { throw e }` 即可；不影响其他未提交改动。
- 下一步 A16：只读核对签名/升级/分发条件，不创建或读取私钥。
