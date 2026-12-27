# 未提交代码深度审查报告 R1（下载/队列/封装/发布/恢复核心）

静态审查指定的 12 个 Java 文件，确认 15 项问题，严重 1 项、高 5 项、中 9 项，置信度均为中或高。按工作区行号引用，Java 文件均位于 `android/src/app/link/mobile/`，调用方为 `android/compose/app/link/mobile/LinkViewModel.kt`。已对照各文件未提交差异、当前方法及调用路径。以下是静态推导的复现条件与建议断言，未运行构建、设备操作或测试。

## R1-01 [严重][高] 416 将未验证的尾部写成可信完整断点

- **位置与根因**　RangeFile.java:243–253、298–307、359–370。校验只覆盖 `snapshot(prefix(file,count,null),file,count)`，允许 `count == start < total`。随后对现有文件自行计算整份摘要并 `save(...,total,start,full)`，没有可信的整份摘要供比较。
- **触发与后果**　沿用 android/tests/RangeChecks.java:247–260 的夹具，只改动偏移 300000 之后一个字节。长度、前缀摘要、强 ETag 和 416 的总长仍一致。实际中断点写入后、最后一次同步前断电也可留下等长坏尾部。错误字节会被直接认定完成，此后重试在 307 行直接返回，可将损坏文件发布为成功。
- **最小修复**　243–253、363–370 行要求旧摘要已覆盖全长，部分覆盖时走 372–376 行清零重取。若要保留部分前缀，只能重新获取缺失区间并验证响应。
- **回归**　分别注入零填充尾部和单字节损坏，断言发生重新传输、结果逐字节相同，重取失败时绝不写完整断点。

## R1-02 [高][高] 测速已证明内容不同的备用源仍会参与续传

- **位置与根因**　MediaFailover.java:187、267–270、304–314、348–356，TransferService.java:875–880，SegmentedRangeDownloader.java:221–227、798–805。主源样本不匹配的节点只从 `valid` 删除，随后 `order.addAll(all)` 又加回。整源切换沿用同一 resumeId，仅用来源键、ETag、总长恢复分段。
- **触发与后果**　免费网络上两个 B 站候选均返回有效 512 KiB 样本，等长且 ETag 同为 `"v1"`，首段内容不同。主源写完首段后其他段返回 403，备用源可正常分段。旧首段本地摘要正确，换源后会继续使用，最后得到两个版本拼接的文件。不同节点的同名验证器不能推翻实测字节差异。
- **最小修复**　267–314 行单独记录与主源实测不符的 URL，在最终补齐候选时剔除，仅保留未测出结果或样本一致的候选。
- **回归**　构造上述同标签异内容双节点，断言冲突节点不进 ordered、spare，主源故障不得返回混合成品，超时无样本的正常候选仍可使用。

## R1-03 [高][高] 重复提交可在写入期间回收正在发布的行

- **位置与根因**　TransferService.java:360–379、393、1113–1135，Publication.java:114–132、328–343。普通 reconcile 在 264 行检查 writer，start 却先执行 `new MediaPublication(context,id).reconcile()`，直到 activate 才排重。reconciling 只覆盖启动调用，不覆盖后台 writer。
- **触发与后果**　两次同 ID 提交都通过 LinkViewModel.kt:768–774 或 2113–2141 的预检，第二次在预检后挂起。第一次进入复制，journal 已有 URI 且 size=-1。第二次此时进入 start，恢复逻辑把该行当成上次中断，执行 `store.cancelPending(p)` 和 clear。原 writer 丢失目标，第二次又因 busy 被拒绝，两次都无法正常完成。若落在 insert 与第二次 save 之间，也会清理活跃 marker。
- **最小修复**　366–371 行在触碰 journal 前拒绝 active 或有 writer 的 ID。与 201–215 行自动恢复共用同一 ID 操作互斥，避免检查后再激活，不在队列锁内做存储 I/O。
- **回归**　用闩锁停在复制中途并再次 start，断言返回 false、零次 cancel/discard、journal 保持不变、原任务恰好发布一次。

## R1-04 [高][高] 合集覆盖多页 BV，缺少当前集时还会默认选错视频

- **位置与根因**　PublicMedia.java:137–155、167–177、193–195，TransferService.java:942–950，RecoveryPlan.java:90–93。只要 `page==1` 且有两条合集就 `parts.clear()`，查不到原 CID 仍用 `sIdx=0`。Sources.page 将无参数与显式 p=1 合并。恢复按根 BV 的首页展开后查 CID。
- **触发与后果**　A 的 pages 为 A1、A2，合集仅有 A1、B1。首页及显式 p=1 都丢失 A2。由 p=2 创建的 A2 视频或音轨任务在刷新或冷启时查不到原 CID（LinkViewModel.kt:1838–1842）。若当前 A1 因无效条目或 500 条上限被漏掉，首页直接选中其他 BV，调用方 908–912 行加载错误媒体。
- **最小修复**　149–155 行仅在默认入口、单页且合集唯一匹配当前 BV+CID 时替换。193–195 行保留显式页参数信息。恢复入口应只解析原 BV 的普通 pages，或保留独立普通页列表供定位。
- **回归**　覆盖多页 A、显式 p=1/p=2、合集缺 A1、A1 在上限后及正常跨 BV。断言 A2 视频与音频均能恢复，缺省选中项始终属于原 BV。

## R1-05 [高][高] 旧排队线程可按旧网络设置暂停同 ID 新任务

- **位置与根因**　TransferService.java:542–559、575–585、599–610、180–189，TransferQueue.java:70–79。等待许可期间按 ID 调用 `pauseForNet(...)`，直到 begin 才检查 token。queue 锁只保护单次状态变更，不校验发起变更的代次。
- **触发与后果**　两个许可占满，旧任务 T1 仅 Wi-Fi，阻塞在 tryAcquire。用户丢弃 T1 后以相同 URL 和允许计费网络的设置重建 T2，网络切到计费且全局允许。T1 超时醒来按旧设置把 T2 置为 PAUSED。若 T2 的服务回调尚未到达，T1 的 `pending.putIfAbsent(id,request)` 还能把旧请求放回，checkHeld 可按旧请求重启。
- **最小修复**　542–551 行和 pauseForNet 内在同一 queue 临界区核对 startToken 及 QUEUED，旧线程直接退出。581、599–610 行同样只允许本代写状态，取消无代次约束的 pending 回填。
- **回归**　用许可和闩锁精确复现丢弃重建，断言新代保持 QUEUED/RUNNING、无旧 hold、pending 和持久化 Wi-Fi 选项都属于 T2。

## R1-06 [高][中] 通过网络策略检查的网络与实际绑定的网络可能不同

- **位置与根因**　TransferService.java:668–674、718–720、751–752、793–804。先读取 `network=manager.getActiveNetwork()`，再用 `guard.blocksTask(wifiOnly,id)` 判断。NetGuard.java:189–191、201–211 为仅 Wi-Fi 重新读取默认网络。分段重定向还共享无同步的 `boundNetwork[0]`。
- **触发与后果**　仅 Wi-Fi 任务在离线等待中，先出现可用蜂窝网络，668 行拿到蜂窝句柄，随后 Wi-Fi 成为默认网络，旧蜂窝仍在线。策略检查读取 Wi-Fi 放行，674 行返回先前的蜂窝句柄。后续检查也看到 Wi-Fi，实际连接绑定蜂窝并消耗计费流量。
- **最小修复**　668–674 行按同一 Network 及其 caps 评估策略，返回前发现默认网络已变就重新取样。793–804 行让重定向单独取得并验证网络，避免跨线程共用一个槽位。
- **回归**　让连续两次默认网络查询分别返回计费与免费句柄，断言仅 Wi-Fi 请求从未在计费句柄上 openConnection，分段重定向同样受限。

## R1-07 [中][高] 原音轨恢复被单文件视频的画质优先级截断

- **位置与根因**　TransferService.java:951–960，PublicMedia.java:238–258、297–303、312–329，LinkViewModel.kt:1842–1851。音轨恢复固定调用 `stream(...,64,...)`，combine 在 DASH 不含 64 而单文件恰为 64 时返回无独立音轨的 single。
- **触发与后果**　最初选 DASH 16 并提交 AAC 直存。过期或冷启时接口返回单文件 64、DASH 视频 16 和可用 AAC。视频画质选择把 AAC 丢掉，956 行抛回原错误，手动恢复也提示音轨不可用。
- **最小修复**　在 PublicMedia.java:311 附近增加只取 DASH 音轨的入口，沿用现有兼容 AAC 选择及备选校验。两处 BILI_AUDIO 恢复都调用它，保持普通视频 combine 不变。
- **回归**　以 single=64、DASH=16+AAC 响应测试两条恢复路径，断言使用 AAC 地址和音频备选，普通视频仍选 64。

## R1-08 [中][高] 离线启动仅 Wi-Fi 下载会直接失败，无法自动继续

- **位置与根因**　TransferService.java:549–553、576–585、657–691、779–782，SegmentedRangeDownloader.java:213–214。启动时按 blocksOnline 判断，下载钩子却直接调用 `blocksTask`。离线时 NetGuard.java:184–190、206–208 分别返回 false 和 true。
- **触发与后果**　无默认网络时启动无断点、单候选的仅 Wi-Fi 直链。分段探测前 hook.cancelled 为真，在 open.get 进入 waitForNetwork 前抛 InterruptedIOException。外层未标记 NetHold，任务结束并移出队列，恢复 Wi-Fi 后不会自动下载。
- **最小修复**　781–782、867–868 行网络取消判定统一使用 blocksOnline，保留显式停止判定，离线交由 waitForNetwork 等待。
- **回归**　离线提交，断言无失败通知、无计费请求，恢复免费网络后自动完成。对照手动暂停后不自动恢复。

## R1-09 [中][高] 并发 429 的较长退避被首个失败快照覆盖

- **位置与根因**　SegmentedRangeDownloader.java:290–299、683–685、740–744、794–796、934–940，RangeFile.java:179–189。deadline 原子取最大值，但 `failure.compareAndSet(null,error)` 只保存第一份异常，汇合后未重新计算。
- **触发与后果**　两段都已取到 429。A 先记录 1 秒并 fail，B 在已读状态后才把 60 秒写入 deadline，935 行因 stop 退出。父线程抛出 A 的 1 秒异常，新 Job 的 deadline 为零，1 秒后再次请求，违反较长的 Retry-After。
- **最小修复**　293–296 行在所有 worker 终止后，对 429 再调用 job.mergedRateLimit，以最终 deadline 决定外层行为。
- **回归**　闩锁安排短值先失败、长值后写入及逆序，断言两种顺序都不会 1 秒重试，超过 15 秒时按现有规则向上返回限流。

## R1-10 [中][高] 待发布行被截断后，核对与重置会同时卡住

- **位置与根因**　Publication.java:283–291、313–325，MediaPublication.java:94–100、103–117。重置用 `store.inspect(p)` 判断是否可删，inspect 还要求 `fd.getStatSize()==p.size`，把内容完整性作为取消已确认归属的 pending 行的前提。
- **触发与后果**　写完并保存摘要后中断，MediaStore 仍可读，但 pending 行内容被截短，私有原件完整。recover 打开成功跳过 rebuild，finish 检查长度失败。用户重置也在检查长度时退出，无法保留断点继续。
- **最小修复**　284、290 行改用 store.identity(p)，仍强制 UUID、目录、归属、pending 和删除后不存在，非 pending 一律拒绝。
- **回归**　模拟可读短行，断言 recover 返回 CHECK 后 reset 成功、原件与断点未动。错误归属或已发布时断言不删除。

## R1-11 [中][高] 丢弃无 URI 的发布事务会遗留孤儿 pending 行

- **位置与根因**　Publication.java:115–119、328–332，MediaPublication.java:34–40、179–189，TransferService.java:330–336。cancelForDiscard 在 `p.uri.isEmpty()` 时仍调用 cancelPending，解析目标失败被吞掉，随后返回 true。调用方无条件清理私有目录。
- **触发与后果**　insert 成功、第二次 save 前进程中止。首次核对遇到临时查询失败进入 CHECK，权限恢复后用户在重查间隔内选择丢弃。此时只有 marker，空 URI 无法定位，唯一含 token 的 journal 被删除，未发布行留在系统中。
- **最小修复**　188 行按 URI 是否为空分流，空 URI 复用 328–332 行 marker 清理与复查，失败如实返回。334 行若允许强制退出，需保留最小清理凭据或明确报告清理失败。
- **回归**　模拟插入后崩溃再丢弃，断言对应 marker 已消失，旁边其他 token 与已发布行不受影响，删除失败不误报成功。

## R1-12 [中][高] 无时长元数据时把首帧时间偏移计入时长

- **位置与根因**　JoinTracks.java:98–108、135–141、174、209–213。回退算法 `return last+step` 使用绝对 PTS，实际写出使用 `r.getSampleTime()-base`。此外只在创新高时更新 prev，漏掉解码顺序较晚的次高 B 帧。
- **触发与后果**　无 KEY_DURATION 的两轨均从 2 秒开始，持续 10 秒，末帧间隔固定。源被估为约 12 秒，封装后从零起约 10 秒，超过 250 ms 容差，完整文件被判合并失败并删除。
- **最小修复**　99–108 行记录有效起点、最高与次高不同 PTS，按跨度加末帧间隔估算时长，单样本单独处理，保持负时间戳和既有容差策略。
- **回归**　同一组样本整体平移 2 秒，断言估计时长不变且合并成功。补充末尾 PTS 乱序与真实截尾拒绝用例。

## R1-13 [中][高] 已丢弃任务的延迟服务回调可重新挂入旧请求

- **位置与根因**　TransferService.java:316–326、351–355、509–524、557–560、596–615。服务主线程 `queue.accept(id,token)` 与 `pending.put(id,request)` 分离，各自线程安全不能保证组合原子性。
- **触发与后果**　主线程拿到 QUEUED 后被切走，IO 线程执行 LinkViewModel.kt:1982 的 discard，移除队列、pending 和索引。主线程恢复，重新写入旧 Intent。begin 失败且非 aborted，不会移除该 pending。已删除任务的签名链接或文档 URI 继续驻留静态表，直到进程结束或再次覆盖。
- **最小修复**　509–518 行把 token 检查、重复判断和 pending/owned 登记纳入同一个 synchronized(queue)，与 remove 互斥。提交线程和文件操作仍放在锁外。
- **回归**　交错 accept 与 discard，断言丢弃完成后 pending、owned 和索引均无残留，旧回调不能覆盖同 ID 的新请求。

## R1-14 [中][高] 每个排队任务占一个线程，离线批量提交可耗尽线程资源

- **位置与根因**　TransferService.java:69–71、524–529、540–554、657–691。使用 `newCachedThreadPool`，每个任务在线程内循环 tryAcquire。Semaphore 限制传输数，未限制等待线程数。
- **触发与后果**　默认允许网络时断网，两条普通直链在 waitForNetwork 中无限等待。继续分批加入不同 ID 的任务，每多一条就增加一个每 300 ms 醒来的线程，已提交批次没有全局上限。线程栈及系统调用持续增加，达到设备线程上限时创建线程的 OutOfMemoryError 不在 RejectedExecutionException 捕获范围内。
- **最小修复**　69–71、524、553 行改用有界执行并将待发任务留在队列，按网络和本地许可派发，保留本地封装不占网络名额的行为。自动恢复入口 213 行共用派发逻辑。
- **回归**　用假网络阻塞两个下载，多批加入任务，断言工作线程数受固定上限约束、排队项可撤销、解锁后最多两条网络传输且无重复写入。

## R1-15 [中][高] 发布完成后清理失败会留下既不能重置也不能丢弃的核对卡

- **位置与根因**　Publication.java:190–194、309–326，MediaPublication.java:166–175、192–203，TransferService.java:253–258、281、301、319，TaskSnapshot.java:46–51。先 `store.index(uri,rowName)` 写 .file，再 clean 和 clear。后两步失败会保留 journal，而 checking 卡固定提供重置与丢弃，两项操作遇 .file 都拒绝。
- **触发与后果**　完成索引后、清理前强停，用户在重启前移走公共文件，私有原件仍在。recover 发现旧行消失并重建，index 因 previous 与新 URI 不同拒绝，回到 CHECK。若原件已清理，缺行也直接 CHECK。LinkViewModel.kt:1647–1649、1680–1682 隐藏已有 .file，移除记录又被 journal 拦截，形成无出口状态。
- **最小修复**　253–268 行针对已提交且 journal URI 与回执一致的事务，优先处理本地清理，避免为已完成后被用户移走的文件重新发布。若回执冲突，提供只清理记录的明确出口，禁止删除成品。TaskSnapshot.checking 按实际允许操作生成卡片。
- **回归**　在 index 后注入崩溃并移走公共文件，分别保留和删除私有原件，断言不会重复发布、记录可处理，卡片至少有一个可成功执行的动作。

## 已核实但排除的常见误报点

- RecoveryPlan.java:75–88 的 IllegalArgumentException 已覆盖 NumberFormatException。数字越界回落 UNKNOWN，旧格式按枚举名解析，新增枚举不会挪动旧值。
- RecoveryPlan.java:98–103 的 BILI_AUDIO 要求没有第二轨，调用方将 AAC 放在主 URL，身份前缀独立。
- PublicMedia.java:232–241、297–309 的视频 quality 来自实际选中的轨道，combine 仅合并可选项，未发现直接错标 quality 的路径。
- TransferQueue.java:76–80、101–107、141–144 在同一监视器下授予和释放 writer。旧 token 不能通过 begin，暂停但尚未退出的 writer 仍计入 activeCount。
- RangeFile.java:357–358、398–402 在合法完整 200 时重置摘要并截断旧文件。输入流及随机访问文件由 try-with-resources 管理，443 行断开连接。
- SegmentedRangeDownloader.java:444–452、918–921 用同一段锁读取和更新摘要及偏移，持久化前执行 force。窗口下降时现有读者排空，claim 限制新领取任务。
- JoinTracks.java:40–41 已拒绝缺失或顶层长度截断的 moov，独立时长探针在 109 行释放，不会耗尽实际封装读游标。
