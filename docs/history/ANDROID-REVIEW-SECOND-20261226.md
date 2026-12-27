# Android 全功能复审 · 2026-12-26

**建议暂缓当前工作树放行。** 审查包含上轮尚未提交的修复及新增文件。以下行号指本轮工作树。通过条件是每项阻断问题都有可重复的触发步骤、修复后的反向断言和对应端到端证据。本轮只审查，未改产品、构建、安装或发布。

本地基准为 `.tmp/moyer-android-review/android/app`，build.gradle.kts:24–25 标注 2.9.7。上轮记录标注 19d30db，快照没有独立核实提交号。上游文件均指其 `src/main/java/com/videodl/app`。本地 Java、Kotlin 分别从 android/src 和 android/compose 的 app/link/mobile 开始。审查按功能链路抽查实现，未逐行签核所有文件、依赖或上游站点。对标实测仍未取证。

## P0 · 放行前先解决

| 编号与证据 | 触发过程、根因与后果 | 修复方向与回归判据 |
|---|---|---|
| 01 通用文件内容错误，JVM 复现 | GeneralFileTransfer.java:69–82,181–203,254–264,347–352。断点只比较 URL、长度、强 ETag 和目标，未校验本地前缀。用户没填预期 SHA 时最终计算的摘要只能描述现有字节。相同长度的坏前缀也能成功。 | 复用 RangeFile.java:37–55,88–93,187–193 的前缀摘要与复核。旧断点缺摘要时不可盲接，明确提示重新下载。翻转一字节、旧元数据、合法断点分别验收，错误内容绝不能发布。 |
| 02 漫画错序，源码确认 | ComicPublishBridge.java:49–70,102–126。章节按 TreeMap 字典序排列，原图名在复制后丢失，naturalCompare 实际比较时间与随机数生成的缓存名。即使提供方按显示名排序，10 也可能先于 2。 | 保留原始显示名、文档 ID 与缓存文件映射。目录和页均按原名自然排序，同名用稳定 ID 打破平局。乱序返回第 1、2、10 章及各章同名页，解包后逐页比内容。 |
| 03 漫画假完成，源码确认 | ComicController.kt:818–833,844–885。成书完成早于导出，导出异常未加入 failures。只要任一 URI 成功就可能显示全部完成。全失败也可回退 completed 和 snap.products，而 out/state 已递归清理。另有私有副本的可能，不能断言所有副本丢失。 | 分开成书、发布、回执落盘。只清理已核验并持久登记的单项。覆盖全失败、部分失败、取消、杀进程、回执写失败。重试只补缺失项，打开按钮逐项核实。 |
| 04 局域网可能发给旧电脑，源码确认 | LanSyncScreen.kt:195–263，LanSyncViewModel.kt:78–100,175–183,215–264,295–320。连接 A 后编辑为 B 或 B 配对失败，旧 paired 和 activeClient 仍可用，发送和解析依旧取 A。成功切换也可能显示旧结果。 | 区分编辑地址和已连接设备，目标变化使旧发送权限与结果失效，按会话编号拒绝迟到回调。用两个模拟接收端验证改地址、失败、重配和旧请求迟到，A 不再收到新内容。 |
| 05 私密链接超出会话，源码确认 | LinkViewModel.kt:215,247,290,339,346 将原始输入放入 SavedStateHandle，可能跨进程恢复。GeneralDownloadManager.java:267,312,395 和 GeneralFileTransfer.java:350 将完整 URL 分别写入任务和断点，完成后任务记录仍在。SmartLibraryScreen.kt:136,452–484 与 SmartLibraryAndroidBridge.kt:105–125,715–724 将订阅地址作为键和元数据保留，备份也可能包含参数。与 INSTALL-AND-PRIVACY.md:37–39 的说明有出入。未观察到对外泄漏。 | 统一区分展示名、稳定 ID、可恢复秘密。默认会话内保存敏感输入，断点只存身份摘要，显式允许跨重启时复用 ResumeLink。核查旧任务、备份、系统状态和 LAN 转入队列，用合成标记测进程重建。保留可恢复进度，另定旧记录迁移方案。 |
| 06 过期直链确认，源码确认 | LinkViewModel.kt:498–579 在 IO 上计算 batch.plan，无 revision 核对。清空、替换输入或改勾选后旧结果能重新打开，confirmBatchQueue 直接接受旧列表。DirectBatch.Item 还是可变对象。 | 生成不可变计划并绑定输入、选择、Wi-Fi、加密选项版本。回写和提交都要核对。阻塞旧查询后替换链接或撤销选择，旧确认不得入队。 |
| 07 移动数据未经明确同意，源码确认 | LinkViewModel.kt:1478–1479,1601–1634，GeneralDownloadManager.java:498–515，NetGuard.java:190–194,224–227,255–268。普通继续、批量重试同样发放任务豁免，无需此前因流量暂停。全局仅免费 Wi-Fi 可以被绕过，单任务 wifiOnly 仍严格生效。AboutSheet.kt:119–134 在 WIFI 档展示允许本次，但 NetPolicy.java:40–44 忽略该会话许可。 | 对照 DownloadRepo.kt:374–385 与 NetGuard.kt:326–343，先判断暂停原因，再区分显式同意和普通重试。严格档禁止普通重试越权，切严、换代、移除应收回许可。用三档策略 × 单项/批量 × 手停/失败/受限验收。 |

## P1 · 恢复与状态一致性

| 编号 | 证据与影响 | 修复和验证 |
|---|---|---|
| 08 重复发布，JVM 复现 | Publication.java:202–204,223–239,315–350。旧行已经公开但读取与 inspect 暂时失败，rebuild 把未知当缺失，清理失败仍插新行。MediaPublication.java:123–127、GeneralStore.java:107–111、ComicStore.java:104–108 也允许空 Cursor 表示清理成功。GeneralDownloadManager.java:857–875 甚至允许空 Cursor 证明完成。 | 区分不存在、可核实自有 pending、已公开、不可判断。未知保留 journal 和 CHECK。只在已确认缺失或清理完成后重建。对三种 Store 测发布后断电、空查询、拒绝读取、删除返回零、原有重命名冲突自愈。 |
| 09 视频在线重试无上限，JVM 复现 | TransferService.java:751–756 正常在线也返回 true，RangeFile.java:133–145 每次先清零再递增。持续超时或普通 I/O 可占住槽位。TransferService.java:812–814 还把 SocketTimeoutException 当作中断，妨碍切换备选源。 | 只在确实经历断网恢复后按策略重置，区分超时、主动取消与策略中断。验证在线持续超时有限退出、换源成功、手停与流量限制不换源。 |
| 10 视频自动恢复失去监听 | TransferService.java:82–116,581–600,972–993，TransferQueue.java:141–145。最后一个受限任务释放 writer 后 activeCount 为零，服务可退出并注销监听。恢复入口 :211–228 在确认重启成功前删掉 pending 和队列项。 | 对照 DownloadService.kt:57,92–97,164,245 的 holding。持有等待任务时保留明确的恢复责任方，重启失败回滚。测单项、最后一项、重新派发失败、手动暂停。 |
| 11 本地工作被断网中止 | TransferService.java:82–95,530,884–934。监听遍历所有 writer，已经归还网络槽的合并与写出也可能被暂停。SAF 入口也先查网络，需区分本地与云端提供方。 | 参考 DownloadRepo.kt:532–541，只拦截网络阶段，重新拿网络槽时再检查。合并中切移动网络，本地成果应继续保存。 |
| 12 通用队列等满 15 分钟后不恢复 | GeneralDownloadManager.java:118–136,765–775。受策略限制期间不超时，但解除当次先按原 waitingSince 判超时，再查可用网络。GeneralDownloadController.kt:97–99 还把 waiting 排除在可继续范围外。 | 分开离线计时与策略等待。注入时钟测限制 16 分钟再回免费网络、纯离线超时、等待中手停。原 GeneralManagerChecks.java:187–209 仅覆盖部分路径。 |
| 13 分段续传与整轨复用 | SegmentedRangeDownloader.java:78–98,164–169,295–303,383 接受未加引号的 ETag，缺本地分片内容摘要，成功就移除元数据。TransferService.java:869–884 第二轨失败后重入会再抓主轨。 | 统一强校验规则，完成前原子写入整轨可复用凭据。测伪强标签、同长损坏、主轨完成后音轨失败、重启再合并。 |
| 14 B 站批量取消与重选竞争 | LinkViewModel.kt:891–896,928,980–1040。取消先解锁，同 BV 旧任务可回填新勾选或清新 busy。IO 已启动、返回主线程前取消时会漏记成功。false/异常未准确归入失败。 | 每轮独立编号，成功入队与登记同一边界，旧轮次禁止写新状态。测取消后立即重开、部分拒绝、切主线程前取消，按 CID 核对。 |
| 15 任务数量与操作对象不一致 | LinkViewModel.kt:1323–1324,1359–1367,1436,1601–1613 对调 failedResumable 与 restorableSealed，计数与重试过滤不同。TasksSurface.kt:125–181 仅剩失败项时外层条件还会隐藏重试。 | 改名参，从同一候选 ID 集合派生展示与执行，提交前重核。分别测仅失败、仅加密、等待网络和混合。 |
| 16 在线漫画缓存与补下 | ComicMangaDex.java:402,535–537，ComicDownloadJob.java:330–338,363–388，ComicController.kt:648–655。目录尚未加载页，按 ComicPlan.java:65–66 的 complete 筛选会清空勾选。页缓存键缺内容版本，同章替换图后可能复用旧页。 | 复用 ComicPlan.java:277–282 在线资格，区分目录可选和已加载。缓存绑定章节版本、文件名与页序。测页数不变但内容更新。 |
| 17 漫画流量入口不一致 | ComicMangaDex.java:607,624 与 ComicDownloadJob.java:442 直接读网络，未接全局 NetGuard。 | 明确元数据与正文策略，正文使用同一授权和暂停机制。切计费网络测下载停止及断点恢复。 |
| 18 智能库写入中断，JVM 复现 | SmartLibraryIndex.java:49–71,92–121,207–208 与 SmartLibraryAndroidBridge.kt:83–125,195–206。先移走主文件再替换，只读主文件，异常静默。即使保存失败也可能记为已导入。逐条全库重写并同步导致批量写放大。 | 复用原子文件机制并验证备份，落盘成功才记已导入。按批提交。断电点逐个注入，恢复后保留旧资源和订阅基线。 |
| 19 订阅检查与实际入队脱节，底层 JVM 复现 | SmartLibraryViewModel.kt:545–568 只查本地且固定 fetchOk/pageComplete 为真。SmartLibraryAndroidBridge.kt:483 快照上限 10000。SmartLibraryIndex.java:438–453 首次未检查暂停，增量未检查全局开启，仅按数量报 done_auto，未拿到队列回执。默认 notify_only 不代表已发生自动下载。 | 明示本地检查范围，不完整页不得推进基线。共用授权判断，只有真实队列接收后才能计数，未接收保留 pending。测关停、拒绝、部分接收和分页。 |

## P2 · 可用性与性能

- **20** LinkViewModel.kt:876,1003 与 DialogsAndSheets.kt:309 使用不同画质表达。80 是 1080P 的编号，确认页拼成 80P，回退数量也未展示。共享映射并让确认与最终选轨一致。
- **21** MainActivity.kt:250–262,298–325,367–378,415–423。宽度达到 840dp 后无底栏和普通返回处理，文件及资源库缺直接回工作台入口。漫画关闭后入口随开关隐藏。测 839/840dp、旋转、通知直达及重新启用。
- **22** LinkViewModel.kt:980–983,1291–1309 与 ComicController.kt:632–645,689。主线程做成品核查，定时刷新允许旧结果覆盖新筛选。将慢查询移至 IO，限制同时在途刷新并核对版本。SmartLibraryViewModel.kt:139–154 搜索过滤应保留隐藏选择。
- **23** GeneralFilePlan.java:172–202，GeneralDownloadController.kt:154–176。整行链接尾部合法句点、括号也被截断，分母只算 valid，混入无效行仍可清空草稿。按行返回结果，保留失败原文，精确 URL 不裁剪。对带签名参数与混合输入做离线测试。

## 对标功能与复用路线

| 功能 | 2.9.7 的实现依据 | 本地差距与应保留的细节 |
|---|---|---|
| 输入与分享 | MainActivity.kt:83–103、QrUi.kt、TorrentImport.kt、EngineInputPipe.kt | 对照 LinkPlanner、ShareParser 和 Manifest。补磁力、迅雷、种子文件、二维码等入口的能力判定与无效输入反馈。单独核对每个解析引擎和站点。 |
| 分集与选择 | EpisodeUi.kt:35–80,135–148、VideoCardUi.kt、Format.kt | 保留跨来源有序选择、已存在和无效项禁选、分组操作、画质与编码回退说明。复用现有 BiliMultiSelect。 |
| 媒体加工 | DownloadRepo.kt:532–585,745–758、Muxer.kt、Ffmpeg.kt、Clip.kt、GifMaker.kt、DanmakuBurner.kt | JoinTracks.java:117–123 支持有限轨道组合，HlsMini 无生产调用。缺完整 HLS、WebM、仅音频、裁剪、GIF、弹幕字幕链路。尤其要保留转封装失败的 TS、GIF 失败的 MP4。 |
| 图集和成品 | SavedOutput.kt:8–64、Storage.kt:48–86,132–198 | 借鉴序号、角色、格式、摘要核验，逐项跳过未变化的输出，动态照片与静图成对处理。现有 Publication 可共用，补自选目录、相册和附件单独重试。 |
| 队列、历史、设置 | TasksUi.kt:209–216、HistoryModel.kt:66–84、HistoryUi.kt:267,347–463、SettingsUi.kt:41–175,230–246 | 重下前确认丢断点、解析与下载双历史、跨分区搜索和改名移动。核对默认画质、HDR、并发、字幕封面、字体和后台引导。上游 NetGuard 默认 ask，本地默认 continue，属于需明确的默认值差异。 |
| 网盘与账号 | PanModel.kt:61–90、PanTransfers.kt:53–75、PanUi.kt、LoginModel.kt、SecureStore.kt、Cloud.kt、TgModel.kt | Pan123.java:73–95、LinkViewModel.kt:1235–1256 主要做单文件取链。补目录展开、批次完整性、列表重试身份复核、账号切换失效、上传与多服务支持。未用真实账号取证。 |
| 更新、帮助和诊断 | AppUpdate.kt:66–144,215–317、CoreUpdateModel.kt、HelpUi.kt、FeedbackNotice.kt、CrashLog.kt | 本地已有脱敏崩溃记录。应用与内核更新需分开评估，下载中断恢复、摘要不符禁止交付安装、权限返回及取消状态均纳入验收。 |

先处理 01–07 和共享发布事务，再修任务生命周期与索引，最后按功能补齐。优先共用现有模块和上游行为测试，跨项目移植前单独核对许可、语言边界及依赖。上表是模块层差距，未覆盖上游全部站点、按钮或隐藏分支。

## 离线证据与限制

[另批真机验收记录](ANDROID-RESET-VERIFY-20261226.md) 已验证普通断网后两份通用文件恢复成功。该场景没有移动数据承载，未覆盖条目 01、07、10、12。新增的 resetForRetry 是手动自救入口，08 发生在自动 recover 路径。

本机临时探针位于 `.tmp/review-android-1226b`，未收入产品或正式测试。用项目虚拟环境分别运行 probe.py 和 recovery.py，串行 javac 512 MiB、java 256 MiB，超时分别 30 秒和 15 秒，无实际联网。

1. 用相同长度的 XX 代替 AB，模拟强 ETag 一致的 206 尾段 CD。返回 `expected ABCD actual XXCD status completed`。只到传输结果，未写真实公共目录。
2. 对 RangeFile 持续抛 SocketTimeoutException，hook 模拟生产环境在线返回 true，第 7 次由探针截止。未直接启动 Android 服务。
3. 假 Store 第一次发布生效后报错，旧 URI 暂不可读、身份检查和清理均失败，新行可写。得到 `recover=SAVED inserts=2 published=2`。这证明重复发布分支可达，实际设备发生率未知。
4. 主文件被移至备份后重新实例化，原有 a 再加入 b，结果为 baseline、seenCount=2，遗漏新增项。另在自动化默认关闭时直接调用 auto 增量分支，返回 done_auto、queuedCount=1，未实际启动下载。

未重新构建、Lint、安装或做真机网络切换、低空间、系统杀进程、真实 LAN、站点账号、长时后台与同条件竞品实测。上批通过的测试不能证明本批故障场景已覆盖。
