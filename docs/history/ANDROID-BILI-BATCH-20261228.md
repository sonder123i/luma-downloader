# Android B 站大批量选集 · 2026-12-28

## 复现与修复

在同一张视频卡上勾选 60 集，前 50 集全部因已有任务或失败未被接收。旧逻辑按原顺序保留勾选，每次确认都取前 50 集，导致后 10 集没有机会。当前单批上限仍为 50 集。

- 勾选超过上限时，完整处理过一批后优先核对本轮未尝试的分集。前例第二次确认显示 P51 至 P60，余下 50 集保留。勾选降至上限以内时可一次核对所有剩余项。处理完一轮可重试。每次均需用户确认。
- 取消不会自动推进整批。服务返回成功后立即记下回执，拒绝、异常和未尝试项保留。提交前复查既有任务与卡片归属，同一次派发跳过重复或未确认的分集编号。手动取消勾选也会移除相应的尝试标记。
- LinkViewModel 使用 BiliBatchAttempt 跟踪协程完成事件，尚未执行协程体就取消时也能恢复忙碌状态和勾选。旧任务不得更新已被替换的卡片。尝试记录仅在当前卡片内存中有效。

## 证据

- check_bili_selection.py 通过 85 项。模拟前 50 集全被拦截，下一批为后 10 集。另一场景混合超时、已存在、服务拒绝、服务异常、重复分集与成功回执期间取消。仅 2 集被接收，保留 58 集，后续两次确认共计 60 个不同分集各成功一次。
- 复用[早间配置](ANDROID-SELECTION-ACCEPTANCE-20261228.md)，JDK 21.0.12.1、Kotlin 和 Compose 2.5.0，dev BuildConfig 配合 Debug 缓存，512 MiB 堆串行定向编译。输出 LinkViewModel、DesktopExtractor、DialogsAndSheetsKt 和 GeminiWorkspaceKt。将 android/tests/BiliBatchStateChecks.kt 同模块编译后执行 app.link.mobile.BiliBatchStateChecksKt，11 项通过。真实 Kotlin 协程和生产卡片状态，合成分集和服务回执。
- BatchAndMuxChecks、S05SelectionChecks、S05EnqueueChecks 54 项、check_collection_wiring.py 7 项通过。两个宿主只检查源码接线。
- 无 Gradle 全量构建、APK、真机触控、真实服务启动或公网流媒体验证。后续重点核验系统拒绝前台服务启动、锁屏和返回卡片时的实际回执。保留未提交改动及新增 Kotlin 测试。
