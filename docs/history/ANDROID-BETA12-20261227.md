# Android 首版内部候选 2026-12-27

账号中心源码先通过 Kotlin 编译、Debug 打包和 Lint。旧版合并执行时出现堆过载，本次把并发上限固定到一个 worker，Kotlin 保持进程内编译。默认堆仍为 1024 MiB。分段构建临时使用 1536 MiB，每阶段单独启动并退出 Gradle，执行前核对物理内存和提交空间，详见 [构建步骤](../../android/RELEASE.md)。本次覆盖实际依赖合并，未做 clean 全量构建，也未验证默认堆可独立完成冷构建。

## 候选复核

- app.link.mobile，0.1.0-beta.1，versionCode 12，minSdk 31，targetSdk 35。旧 A11 为 11。新版本名按首版 Beta 编号。导出路径按版本和变体隔离，旧包保留。
- Debug SHA-256 `5eb68514fd2246ea6c756906ff1b335c4d0c20a77aa46aed5d75d96cbd42bba9`。仅供内部验收。
- Debug 合并清单包含网络、唤醒锁、前台服务及其类型、通知、网络状态、Wi-Fi 组播与应用内接收器权限。未申请相机或共享存储读写权限。
- [许可草稿](../../android/RUNTIME-NOTICES.md) 更新至 166 项。严格检查未通过，27 项缺许可名称，2 项 MIT 待补正文与归属，原生引擎另需核对。Release 校验拒绝内部草稿。

未使用正式签名、未改 dist、未连接手机。账号实登、锁屏、切网、成品及覆盖升级待验。

版本调整后再次逐项通过 compileDebugKotlin、assembleDebug、lintDebug。沿用既有 Lint 基线，过滤 6 项历史错误。9 项构建策略测试通过。APK 大小 222410596 字节，调试签名有效，zipalign、aapt 身份和 SDK 检查通过，包内许可与本地草稿逐字节一致。
