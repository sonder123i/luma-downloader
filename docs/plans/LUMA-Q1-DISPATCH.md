# M1 · D01 选集与 D02 调度首轮记录

对应[里程碑验收表](LUMA-MILESTONES.md)和[双端基线](../history/LUMA-Q0-20261228.md)。使用 2180876 加本地改动的开发树，Windows 项目虚拟环境与 Qt 离屏，Android JDK 21 串行 JVM。未构建安装包。以下为合成样本、模拟服务或本机回环，不代表公开版和真实站点表现。

## D01　选择与提交

| 切面 | 修复或验收结果 | 范围 |
|---|---|---|
| D01-01 | Windows 修复前，交换两条合法地址仍可入队，重复键未拒绝，错误作品、错误页码或重复 p 参数仍能打开确认。现在快捷提交和输出确认共用校验，分 P、合集和展开分集核对作品与页码，选中键有歧义则整批拒绝 | 本地控制器，未执行公网解析 |
| D01-02 | 60 行跨 50/51 边界，筛选后逆序刷新仍保留正确选择，隐藏 3 项，撤销仅撤 3 项并保留第 60 项手选。最后一项可解除 | Windows 列表模型，Android 已有[60 项分批记录](../history/ANDROID-BILI-BATCH-20261228.md) |
| D01-03/04 | Windows 第 3 项拒绝，二次仅重交第 3 项，最终 3 个任务，再次点击无新增。撤销使旧确认失效。Android 选集 85 项、身份和确认 29 项通过 | 模拟接收，未验真实账号切换 |
| D01-05 | 双端本地服务 10 份普通文件，首次拒绝第 3 项，重建管理器或队列后只重试该项。Windows 对照全部文件名与字节，Android 核对成品、请求和文件数 | 普通文件回环通过，真实媒体请求、画质、轨道和成品对应仍待 Q2 |

## D02　并发、取消与退出

1. **探测期。** 修复前暂停后仍会调用下载引擎，取消再重试会被旧探测失败覆盖。现在保留探测状态至写入上下文就绪，返回时再次核对状态，已暂停或重新排队的任务不接收旧探测结果。
2. **写入期。** 原先快速继续会被暂停回执覆盖。现在先等写入者保存断点再重新排队。20 轮事件控制测试中，重复继续不产生第二写入者，旧进度不能改下一轮，排队 B 被取消且无探测。另注入取消后的完成、失败回执，重试状态不变。
3. **清理和异常。** 原先取消后可在工作线程退出前移除暂存。现在活动任务拒绝移除。异常退出的引擎返回可重试失败，不向界面透传异常原文；连接额度释放，后续任务能调度。
4. **正常退出。** 4 MiB 回环文件修复前被标为取消。改为请求暂停后，重建管理器从原偏移续传，独立读取成品 SHA-256 一致。校验中暂停保留完整暂存，恢复可直接校验。显式取消仍走取消路径。外部引擎按自身能力报告暂停结果。
5. **Android。** S01GeneralChecks 50 项，10 轮排队 B 取消、A 连续恢复。S01QueueLiveChecks 两组回环检查，含 10 轮单写入者和仅重试第 3 项。未修改 Android 源码，不将 10 轮记录折算为 20 轮。

## 复测与下一步

Windows 134 个不同测试通过，重复执行只计一次。使用项目虚拟环境的 unittest，设置 QT_QPA_PLATFORM=offscreen，按下列三组分别运行并设外层硬超时。首次选集联测中的 6 个调度测试已归入第二组。

- 选集 50 项。[test_episode_actions](../../tests/test_episode_actions.py)、test_episode_refresh、test_output_confirmation_parity、test_parity127_media_consistency，另加 TestNextUiIntegration 的单分 P 合集、预览分集入队、图集切分集三例。
- 下载 45 项。[test_download_dispatch_quality](../../tests/test_download_dispatch_quality.py)、[test_download_checkpoint_quality](../../tests/test_download_checkpoint_quality.py)、test_general_download_core、test_general_download_manager、test_download_security_edges。使用回环网络和隔离目录。
- 队列 39 项。test_queue_regression、test_queue_v2、test_queue_repaste 与 FilesWorkspaceUITests.test_private_rejoin_dialog_checks_original_task。

Android 入口为 android/tests 下的 check_bili_selection.py、check_s01_identity.py、check_s01_general.py、check_s01_live.py。按[开发规则](../DEVELOPMENT-RULES.md)串行运行，最后一组需要本机回环。

下一步 D04 先用隔离样本验证用户替换同名同大小成品后，移除操作是否可能误删，再做满盘、权限撤销与目录占用。D01/D02 仍缺真实媒体、双端候选包、Android 系统服务拒绝与强停、跨账号、长时间多队列、外部引擎和独立复核。暂不放行。
