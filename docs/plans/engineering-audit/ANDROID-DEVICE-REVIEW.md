# Android 构建与设备复核

## 构建

JDK 21、Gradle 9.4.1、AGP 9.1.0、SDK 37、target 35。已有本地发行包 SHA-256 与仓库记录 2ab2958f2a1e51120c326cad6f385153bb11ee93b3c216c5fccebfdfbb7ec6cb 一致。由本机 Gradle 离线生成 Wrapper，启用 URL 验证及发行包摘要。Wrapper JAR 本机摘要 55243ef57851f12b070ad14f7f5bb8302daceeebc5bce5ece5fa6edb23e1145c。Windows 用 android/gradlew.bat，未测空缓存下载。未修改应用权限、发布配置、版本或签名策略。

原 lintDebug 有 11 条警告、0 个错误。新门禁把警告视为错误并使用 [显式基线](../../../android/lint-baseline.xml)。正常离线 lintDebug 与 assembleDebug 通过。临时副本仅移除 OldTargetApi 后 lintDebug 实报 1 个错误、过滤 10 个，退出 1。复跑正式基线无新增。基线中的目标 API、依赖升级、备份规则等仍需单独处理。未验 Release、干净检出、远端 Actions 和其他平台。

## 注入环境与结果

Windows WHPX，新建隔离 Android 15 API 35 default x86_64 模拟器，AVD 为 LumaAudit35。只操作本次启动的 5048 端口专用 ADB 与 emulator-5584。测试应用 app.link.mobile.audit35，11 / 0.11.0-a11，testOnly，无 INTERNET 权限。测试构建 SHA-256 为 176eda461ac57ba11ce8cc8f353454840c136de078347363b4b4da1a36c8bcaa，开发签名证书 SHA-256 为 a9c2bf81f7472858a066aeff1c727d7f2751fa24e4bbb28da14082c616950f6c。仅测试副本注入。正式源码未加入触发开关。

| 场景 | 实测结果 |
|---|---|
| A11-031 发布前 | 实际 IS_PENDING=1 时强停。冷启动发布并补索引，再次重开仍为同一 URI，行 ID 1000000019 |
| A11-032 发布后、索引前 | 实际 IS_PENDING=0 时强停。恢复后可打开，重开不重下，行 ID 1000000020 |
| A11-033 权限异常与空描述符 | 在打开入口分别注入 SecurityException 和 null，收到保留记录提示。注入解除后原 URI 仍可用。未操作系统权限 |
| 索引提交失败分支 | 测试副本模拟内存已有 URI 但索引方法返回 false，强停重开可补记，行 ID 1000000021。未制造真实磁盘写满，apply 可能已落盘 |
| TASK-002 B 站 | 合成 BV、P2、cid 93、画质 64，获取数据前强停。重启检查未自动排队。缺集、返回 32 均拒绝。重排为 P1、返回新地址后，手动恢复走新页码和原 cid，保留 P2 原文件名。再次重开 URI 不变，行 ID 1000000022 |

四个任务最终各有一个归属测试包的 Download/Link 成品，IS_PENDING 均为 0，各 262144 字节，应用逐字节比较及 adb shell sha256sum 均匹配 31a1f9dea0169551092d05e8bf4a446228c8c3eb4c9b713c66adcb7fd53c89be。检查了实际 SharedPreferences、任务卡可打开状态、URI 打开事件、暂存和日志清理及合成写入次数。首次主机统计误把 Downloads 中目录行计为文件，在第一项两次冷启动均通过后中止。只改主机计数，按归属和精确 ID 集合复核并接续后三项，最终另查全部行和摘要。未将分段执行记成一次全通过。

本次只覆盖隔离注入路径。媒体字节为合成数据，不验证视频播放、真实 B 站、真实下载协议、长媒体合并、系统授权撤销、SAF、密钥失效、升级、真机及其他系统版本。未覆盖用户点击布局或外部播放器。旧版 [A11 矩阵](batch-1/a11-cases.csv) 保留当时的准备状态，本次证据单列。验收后已关闭专用模拟器和 ADB，测试数据留在 .tmp。

## 复跑方式

以下从仓库根执行，需已准备 Android SDK、JDK、缓存与本地开发签名。仅用新建的专用空 AVD，避免复用个人环境。设置独立 ANDROID_AVD_HOME、ANDROID_USER_HOME、ANDROID_EMULATOR_HOME 到 .tmp 下的新目录，ANDROID_ADB_SERVER_PORT 设为 5048。先构建后启动模拟器，避免内存竞争。第一次并行构建因本机内存不足退出，串行后通过。

    .\.venv\Scripts\python.exe -B android\tests\device_audit\prepare.py
    .\android\gradlew.bat -p <上一条输出的相对路径> --offline --max-workers=1 --no-daemon "-Dorg.gradle.jvmargs=-Xmx1280m -XX:ActiveProcessorCount=2 -Dfile.encoding=UTF-8" "-Pkotlin.compiler.execution.strategy=in-process" assembleDebug

用 SDK avdmanager 在独立目录创建 LumaAudit35，镜像为 system-images;android-35;default;x86_64。使用专用 adb -P 5048 start-server，模拟器参数为 -avd LumaAudit35 -port 5584 -no-window -no-audio -no-snapshot -no-boot-anim -gpu swiftshader_indirect -memory 2048 -cores 2 -dns-server 127.0.0.1。待 sys.boot_completed 为 1 再执行。

    .\.venv\Scripts\python.exe -B android\tests\device_audit\run.py <prepare.py 输出的相对路径>

[准备脚本](../../../android/tests/device_audit/prepare.py) 只复制到新目录。[测试 Activity](../../../android/tests/device_audit/AuditActivity.kt) 使用真实 ViewModel、服务和 MediaStore，替换外部响应和字节来源。[主机脚本](../../../android/tests/device_audit/run.py) 核对 AVD、API、包名与无网络权限，拒绝覆盖已有测试包。完成后仅关闭本次创建的 AVD 与专用服务。请勿将注入构建用于分发。
