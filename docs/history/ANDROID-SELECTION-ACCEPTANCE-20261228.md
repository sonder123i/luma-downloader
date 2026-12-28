# 12 月 28 日早间选集与跨端验收

基于本机 HEAD 2180876 和 62 条未提交工作树状态。选集相关源文件最后写入为 05:06–05:08。昨晚最后一条定向编译返回成功，早间补做联合编译与入口验证。未改变构建配置、运行时源码或发行产物。

## Android

- 使用 javac 21.0.12.1、release 11、Kotlin 与 Compose 编译插件 2.5.0。JVM 串行，堆上限 512 MiB，2 个处理器，临时产物在项目 .tmp。复用 Debug 依赖及 Kotlin friend paths，显式编译已有 generated/source/buildConfig/dev 下的 BuildConfig.java（dev，WEB_ENGINE=true）。旧 Debug 的 DesktopExtractor 缺少播放列表接口，因此同时编译工作树 DesktopExtractor.kt。此次为混合缓存依赖的定向编译，未验证完整 dev 或 release 变体。
- javac 联编 BiliMultiSelect、GeneralDownloadManager、GeneralFileTransfer、GeneralFilePlan、TaskSnapshot、GeneralStore、BiliSelectionChecks 及上述配置。K2 联编 LinkViewModel、DesktopExtractor、DialogsAndSheets、GeminiWorkspace、GeneralDownloadScreen、GeneralDownloadController、GeneralSubmissionChecks 和临时入口断言。实查输出 LinkViewModel.class 178489 B、DialogsAndSheetsKt.class 116755 B、GeminiWorkspaceKt.class 485683 B、DesktopExtractor.class 22926 B、GeneralDownloadScreenKt.class 161421 B。GeneralStore 有已弃用 API 提示。
- BiliSelectionChecks 67 项通过，覆盖 60 集分 50 和 10 两批、隐藏选择、范围超长、重复集号及确认后顺序或剩余选择变化。GeneralSubmissionChecksKt 103 次断言通过。直接调用 DesktopExtractor.playlistId，桌面及移动公开列表地址通过，混合观看地址、相似域名、重复参数、超长输入及 HTTP 被拒绝。7 条均使用合成地址，未发起网络请求。
- android/tests 下 check_s05_selection、check_s05_enqueue（54）、check_s10_playlist（84）、check_android_update、check_general_manager、check_collection_wiring 通过。RecoveryChecks 111 项通过，沿用 check_recovery 的源文件列表，单独设置编译和执行超时。真实 JVM 调度、临时文件和队列恢复，Android 服务及网络由测试替身提供。两个 Compose 宿主仅核对源码接线。

## Windows

项目虚拟环境以 unittest 串行运行，QT_QPA_PLATFORM=offscreen。test_episode_actions 与 test_episode_refresh 14 项、test_queue_mixed_failure 与 test_queue_repaste 14 项、test_updater_bridge 与 test_update_manifest 39 项、test_http_resume 与 test_dash_resume 11 项，共 78 项通过。最后一组初次导入缺 public_network_fixture，仅在子进程将 tests 加入 PYTHONPATH 后通过。Main.qml 离屏加载并点击队列主按钮、更新徽标及检查更新按钮。HTTP 和 DASH 仅用回环环境，未访问实际站点或安装更新。

## 仍需验证

未打包、未运行真机 Compose、未测试公网解析、真实下载、跨版本安装或更新发布。下一步优先在授权设备或已有 UI 测试环境验证筛选后提交 60 集，模拟前 50 集部分失败与中途取消，检查剩余 10 集及未接收项目仍勾选，确保二次提交没有重复任务。继续工作须保留当前工作树及未跟踪测试文件。
