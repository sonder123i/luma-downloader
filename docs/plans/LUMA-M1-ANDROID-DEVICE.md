# M1 / M2 · Android 独立候选包首台真机验收

本轮针对普通文件下载，使用 realme Android 12（API 31）和独立 Dev 包，继[传输层补验](LUMA-M1-STORAGE.md)后进入应用进程。四条路径各三轮通过。未达到双厂商或正式发布门槛。

## 输入和方法

- 源码为 2180876 加开发树本地修改。JDK 21、Gradle 9.6.0 离线单工作线程、堆 1024 MiB、Kotlin 进程内编译。沿用内部验证方式，使用[独立构建配置](../../android/tests/m1-device.init.gradle)隔离输出、关闭 Dev 代码和资源压缩，启用完整网页引擎，四 ABI。assembleDev 和 lintVitalDev 通过。未签正式包或写入 dist。
- app.link.mobile.m1verify 0.1.0-beta.2（13），目标 SDK 35。build/m1-device/candidate/outputs/apk/dev/link-mobile-dev.apk，SHA-256 为 34150475aae65955f52b240855344fc089818d027e1063e1ecc541a05b58c243。
- 独立同签名 app.link.mobile.m1probe，build/m1-device/probe.apk，SHA-256 为 2c5757af225001b6905168e32dab8333b16c6da40d92736343a78f43f1e83b50。两个 APK 均经 apksigner 验证，逐包比对设备端摘要。手机系统安装确认超过 ADB 客户端等待时间，后续查包与核对摘要成功才开始。
- [Instrumentation 探针](../../android/tests/m1_app/M1Probe.java)运行在候选进程与应用 UID 下，启动真实 MainActivity，通过管理器创建下载，使用实际前台服务、通知和 MediaStore。仅在测试进程内部为保留测试地址提供合成 HTTPS 响应和 Range，8 MiB 可重复字节。未访问公网，不能证明真实 TLS、无线网络锁或厂商长期调度行为。
- 本轮修改构建与验收工具。首次等待页面空闲超时，改用 MainActivity 恢复回调。复测中有一次设备在场景启动前已经休眠，导致尚未启动服务时检查锁屏，改为先唤醒并分开检查主动锁屏。异常轮不计入通过数。未发现能归因于 Android 生产代码的失败。

## 真机矩阵

| 路径 | 观测 | 结果 |
|---|---|---|
| 待发布时强停 | 以 GeneralStore 和 Publication 写入 32 KiB 后检查 IS_PENDING，强停独立包。新进程获取管理器时回收该行和发布日志，再执行一次恢复返回 FREE | 3/3 |
| 回到桌面 | 下载开始后从系统服务清单核对 GeneralTransferService 和前台状态，再按 Home。任务继续并保存，检查前台通知消失和结束后的服务清单 | 3/3 |
| 传输强停 | 在 3145728、3211264、3211264 字节处强停。重开原任务处于暂停，按原来源恢复，三次请求起点均为 2097152，最终逐字节一致 | 3/3 |
| 主动锁屏 | 开始下载后 Home、熄屏，三次均在进度 917504 字节时观察到非交互且 Keyguard 锁定，系统仍显示服务在前台，验证成品时设备未唤醒。结束后唤醒 | 3/3 |

9 次完整下载均校验归属包、Download/LumaFiles/、测试名称、IS_PENDING=0、长度及全部内容。只删除已验证的测试 URI。收尾按包名过滤 MediaStore 无可见残留，核对摘要后卸载本次新增两个包及清理安装暂存文件，原包和 rcverify 保留。未改设备锁屏策略。

## 复测与剩余风险

在 android 目录使用 JDK 21 与本机 SDK，按开发规则外层限时，执行以下构建。测试脚本从仓库根目录使用项目虚拟环境运行。每次只连接一台授权 USB 设备，安装需在手机确认，锁屏阶段会短时熄屏。仅用于新建独立包名。测试结束核对 SHA-256 再清理本次测试包。

```powershell
.\gradlew.bat assembleDev --offline --no-daemon --max-workers=1 "-Dorg.gradle.jvmargs=-Xmx1024m" "-Pkotlin.compiler.execution.strategy=in-process" "-Dkotlin.compiler.execution.strategy=in-process" "-PlinkAppId=app.link.mobile.m1verify" "-PinternalCandidate=true" -I tests/m1-device.init.gradle
```

[设备脚本](../../scripts/check_m1_app.py)入口为 `python -B -m scripts.check_m1_app E:/AndroidSdk build install`，然后分三轮执行 `python -B -m scripts.check_m1_app E:/AndroidSdk pending home cut lock`。每套限制 180 秒，单独操作限制 60 秒。check_publication.py、check_general_manager.py 串行通过，含发布日志损坏、异常改名、重试、所有权和恢复。

Android 35 专用模拟器仅后台下载和待发布恢复取证，强停续传两次均已发出 2 MiB 范围请求后宿主模拟器进程退出，未拿到完整证据，本轮原因未定位。后续[后台专项](LUMA-P0-ANDROID-BACKGROUND.md)在软件渲染配置下复现宿主访问冲突，改用宿主显卡后续传通过。未计入真机结论。下轮优先换第二厂商 Android 14/15 真机，复查通知授权与前台服务限制、长时锁屏和系统回收、真实网络断网重连、重启及发布完成至写库之间的异常。强停后手动重开不代表系统回收后自动恢复。尚未验正式压缩配置、长时间 Doze、带口令锁屏和真实站点。
