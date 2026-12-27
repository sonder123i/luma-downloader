# 未提交代码深度审查报告 R4（子模块 Controller/Bridge/UI）

共 16 项，严重 0、高 5、中 11。优先处理重定位失败覆盖旧位置、误移除断点及漫画任务随界面重建中止。未发现这些路径删除用户 SAF 原件的证据。

审查覆盖指定的 10 个 Kotlin 文件。下文 Kotlin 相对路径以 `android/compose/app/link/mobile/` 为根，Java 以 `android/src/app/link/mobile/` 为根。关联入口和底层实现仅用于核对调用语义。首个方括号表示严重级别，第二个表示置信度。结论来自当前工作树的静态追踪，含现存问题，未逐条归因于本次变更。未运行构建、测试或设备操作，下列回归项均为建议。

## R4-01 [高][高] 重定位失败仍覆盖可用文件位置

**位置**　SmartLibraryAndroidBridge.kt 525–529、672–688，SmartLibraryViewModel.kt 482–496，SmartLibraryScreen.kt 815

```text
relocatedPaths[resourceId] = uriStr
if (state == "ok") saveSidecarLocked() else saveSidecarLocked()
```

- **根因**　新 URI 未通过探测也写入优先级最高的覆盖表，持久授权异常被吞掉，保存结果也未参与返回值。
- **触发**　对能打开的 A 选择重新定位，选中随后被云端撤回的 B。另可令 B 只获临时授权或模拟 sidecar 写满。
- **后果**　失败后重新打开仍优先找 B，A 的旧绑定被遮蔽。仅临时可读或未落盘时还会误报成功，重启失效。原文件未删除。
- **最小修复**　先验证可读性和持续访问能力，临时授权单独提示。锁内保存候选值，失败恢复旧值，成功后再更新 UI。只释放本操作新取得且无其他引用的授权。
- **回归**　分别注入拒读、仅临时授权、写失败，重建桥后检查 A 仍可用，再验证成功替换为 B。

## R4-02 [高][高] 通用下载一键移除会丢失断点

**位置**　GeneralDownloadScreen.kt 284，GeneralDownloadController.kt 195，GeneralDownloadManager.java 636–664、772

```text
controller.remove(task.taskId, false)
deleteTree(folderFor(id));
```

- **根因**　false 只控制公共成品删除，任务私有目录中的 primary 和断点元数据仍会被递归清除。
- **触发**　大文件下载过半后暂停，等待收尾结束，点一次「移除」。
- **后果**　没有确认或撤销机会，任务和已下载分片消失。重新添加需要从头下载，公共成品不受影响。
- **最小修复**　对未完成任务显示文件名、进度和清除断点后果，固定待确认 ID，确认时复核任务状态，保持成品删除关闭。
- **回归**　暂停后取消确认并继续，验证从原偏移恢复。确认移除仅清该任务，已完成项的公共文件仍在。

## R4-03 [高][高] 漫画长任务随界面销毁而取消，未成书任务无法恢复

**位置**　ComicController.kt 162–170、198–205、779–786、898–905，MainActivity.kt 265–270，ui/glasmio/GlasmioPreviewApp.kt 563–569

```text
activeJobs.values.forEach { it.cancel() }
controllerScope.cancel()
if (!File(root, "expected").isFile || !File(root, "state/comic-receipts.json").isFile) return@mapNotNull null
```

- **根因**　任务归界面 remember 的控制器所有。销毁时主动取消下载，恢复只认识已形成回执的归档，不保存可续跑的选择与计划。
- **触发**　在线多话合卷下载中、第一份归档生成前旋转屏幕触发 Activity 重建，或在按子页创建控制器的入口退出漫画页。
- **后果**　下载被中断，新控制器任务页没有继续入口。已缓存页面可能复用，但用户须重新查找、选话、建任务。
- **最小修复**　将执行器迁到跨配置及子页的 Activity 级 ViewModel，持有应用上下文。页面只解绑观察者，显式取消才停止任务；需要进程恢复时另存计划。
- **回归**　下载、暂停、打包期间分别重建 Activity 和切换子页，断言同一任务 ID 继续、无重复发布。

## R4-04 [高][中] 局域网配对把未建立会话的 HTTP 200 当作成功

**位置**　LanSyncViewModel.kt 228–251，LanSync.java 663–664、747–750、781–794

```text
if (resp.status == 200) {
    activeClient = cli
```

- **根因**　pairSecure 在初始化或确认响应缺少成功标志时原样返回响应，只有最终校验通过才写入会话。调用方仅检查传输状态。
- **触发**　连接返回 HTTP 200 且业务字段 ok 为 false 的兼容端，或返回未被 Java 文本判断识别的成功标志格式。
- **后果**　界面显示配对成功、清掉配对码并启用发送，客户端却没有有效会话，后续请求失败。
- **最小修复**　用明确的已建立会话结果控制成功分支，至少同时要求新客户端会话非空。失败时不安装客户端，不打印会话数据。
- **回归**　替身端分别在两阶段返回 200 业务失败，断言保持未配对且不能发送。完整成功流程应仍可用。

## R4-05 [高][高] 相同漫画章节重下后资源库仍指向已删除的旧成品

**位置**　SmartLibraryAndroidBridge.kt 196–223、523–530、624–633，SmartLibraryViewModel.kt 383–401，SmartLibraryIndex.java 272–285

```text
val best = published.maxByOrNull { (it["qualityRank"] as? Number)?.toInt() ?: 0 }
```

- **根因**　同章节不同 URI 追加到同一资源，漫画回执未设置画质，排名相同时取第一项。实时检查只探测这个位置。
- **触发**　同步在线漫画章节 A，在系统中删除旧归档，再下载同一版本生成新 URI B 并同步。
- **后果**　新归档已入库，但详情和打开都仍选 A，报告文件缺失，用户无法从该卡片打开 B。
- **最小修复**　同等级优先最近发布项，打开时在 IO 上按顺序检查同资源其余已发布候选。用户显式重定位优先，切换版本时同步格式和大小。
- **回归**　先后导入同一章节两个 URI，删除第一份，再用不同格式重复，断言能打开第二份且 MIME 正确。

## R4-06 [中][高] 漫画刷新中返回后搜索一直显示忙碌

**位置**　ComicController.kt 308–338、555–559，ComicScreen.kt 168–169、294–308、497、515

```text
if (book !== b) return@launch
```

- **根因**　清除作品将 book 置空却未复位 busy，刷新成功检测到作品变化后直接返回。
- **触发**　点刷新目录，在响应前返回发现页，等待刷新成功再展开搜索。
- **后果**　输入和搜索按钮持续禁用，直到另一项操作恰好重置 busy 或控制器重建。
- **最小修复**　用请求 ID 管理刷新所有权，退出时撤销该请求并释放其 busy，旧请求的成功、错误和 finally 均不得修改新请求状态。
- **回归**　延迟刷新成功和失败，分别直接返回及返回后打开 B，核对空闲状态和 B 的提示。

## R4-07 [中][高] 慢响应覆盖新选中的作品或发现分类

**位置**　ComicScreen.kt 240–244、272–278、366–372，ComicController.kt 250–294、433–483、504–518

```text
controllerScope.launch {
    try {
        val list = withContext(Dispatchers.IO) {
            mdSource.browse(mode, ComicSource.CancelToken())
```

- **根因**　封面和分类在请求中仍可点。目录、搜索和发现列表写回没有校验请求代次，搜索与浏览还共用 discoverItems。
- **触发**　先点慢作品 A，未返回时点 B，B 先完成后勾选章节，再让 A 返回。也可快速切换两个分类并逆序返回。
- **后果**　A 替换 B 并清空勾选，或分类标题与列表内容不一致。旧失败还能覆盖新提示。
- **最小修复**　按作品与列表分别维护请求代次，搜索和浏览共享列表代次。开始新请求及返回时取消旧令牌，仅最新请求能提交状态。
- **回归**　对 A/B、分类切换、搜索与首次浏览注入逆序成功和错误，检查最终作品、选中项及列表。

## R4-08 [中][高] 书架的全部和已下载数受资源列表筛选影响

**位置**　SmartLibraryViewModel.kt 141–161、176–194、237–242、509–513，SmartLibraryScreen.kt 851–875

```text
val shelf = buildBookshelf(snap.items, requested.followingWorkIds)
bookshelf = buildBookshelf(prev.resources, next)
```

- **根因**　书架直接聚合经过关键词和分类过滤的资源列表，切换页签不重置它，书架还有一套独立筛选。
- **触发**　已有多话漫画，在资源页筛选视频，待刷新后进入书架并点全部。也可先搜只匹配某一话的关键词。
- **后果**　书架提示暂无漫画，或同一作品已下载话数被缩小，书架自身的全部按钮无法恢复。
- **最小修复**　在 IO 上单独查询未受资源搜索影响的漫画集，用其构建书架。追更切换仅更新对应条目的 following。
- **回归**　资源页切换视频、单话关键词和收藏后到书架，核对全部数量及追更切换前后的章节数。

## R4-09 [中][高] 已探测的缺失文件在异常筛选中消失

**位置**　SmartLibraryAndroidBridge.kt 215–223、304–315、502–513、624–633，SmartLibraryViewModel.kt 364–374、388–400，SmartLibraryScreen.kt 92，SmartLibraryIndex.java 305–317、334

```text
val state = checkFileState(card.locator)
return card.copy(stateCode = state, stateLabel = label, openable = card.locator.isNotBlank() && state != "missing")
```

- **根因**　导入默认标成 ok，实时检查只改详情副本，异常分类仍由旧索引状态过滤。
- **触发**　同步一份通用成品，在系统文件管理器删除它，进入详情看到缺失后返回，选择异常。
- **后果**　刚确认缺失的资源不出现在异常页，列表再次刷新仍显示可用。
- **最小修复**　按资源 ID 和实际 locator 保存探测结果，查询异常前合并最新结果。旧探测不能覆盖重绑定，避免在主线程扫描全部 URI。
- **回归**　删除、撤权、重绑定各走一遍，核对详情、列表和异常分类一致，延迟旧探测不得污染新位置。

## R4-10 [中][高] 自动化开关保存失败后界面与索引长期不一致

**位置**　SmartLibraryAndroidBridge.kt 817–829，SmartLibraryViewModel.kt 577–587，SmartLibraryScreen.kt 1031–1045，SmartLibraryIndex.java 177–203、546–549

```text
index.setGlobalAutomation(enabled, paused)
Pair(prefs.getBoolean("automationEnabled", false), globalAutomationPaused)
```

- **根因**　先修改偏好，再写索引。Java 保存失败会重新加载旧值，调用方无条件显示成功，查询仍读偏好。
- **触发**　全局开关已开启，让索引替换失败但偏好仍可写，在界面关闭并重新打开页面。
- **后果**　UI 说已关闭，索引仍保留开启状态，反向操作也会误报。未据此推断当前生产界面会自动下载。
- **最小修复**　以索引已提交值为准，返回保存结果，成功后再同步偏好。失败回读并显示错误，防止并发刷新覆盖新状态。
- **回归**　注入只影响索引的写失败，双向切换后重建桥，核对界面与索引一致。

## R4-11 [中][高] 首次同步部分成功后再同步无法补回来源摘要

**位置**　SmartLibraryAndroidBridge.kt 165–176、278–320、716–731

```text
if (knownLocators.contains(uri)) continue
if (hash.isNotEmpty()) sourceHashes[rid] = hash
```

- **根因**　资源索引先提交，来源摘要另写 sidecar。后者失败并重启后，已知 URI 会在读取摘要前被跳过。
- **触发**　新通用成品第一次同步时仅让 sidecar 写入失败，重启并恢复写权限，再同步并用同一来源建立纳入已有内容的订阅。
- **后果**　资源仍在，但 workKey 是 general 加 URI，原来源摘要缺失，订阅无法匹配该成品。
- **最小修复**　建立已知 URI 到现有资源 ID 的映射，重复同步时补齐缺失摘要且不重复建卡。保留失败重试标记直到两处持久化均成功。
- **回归**　索引成功、旁路文件失败后重建实例并重试两次，断言仅一条资源且同来源匹配成功。

## R4-12 [中][高] 局域网直链按钮可为同一链接连建多个任务

**位置**　LanSyncScreen.kt 426–443，GeneralDownloadController.kt 128–138，MainActivity.kt 451–455、616–620，GeneralDownloadManager.java 432–472

```text
enabled = !st.busy,
onClick = { onAddLocalDownload(safeUrl) }
```

- **根因**　点击没有设置 LAN busy 或在途标记。串行命令会逐条调用 create，它只会复用缺失链接的旧任务。
- **触发**　让通用队列创建操作变慢，在导航离开前连续点两次同一格式的本机下载。
- **后果**　同一有效 URL 获得两个不同任务 ID，重复消耗流量和空间。
- **最小修复**　按规范化 URL 原子登记正在提交的请求，在完成或失败时释放并恢复按钮。仅合并在途重复点击，保留之后主动重下的能力。
- **回归**　阻塞首次 create 后连续点击，断言一次创建、一次导航，失败后可重试。

## R4-13 [中][高] 配对阶段退出 Activity 仍可能在桌面完成配对

**位置**　LanSyncViewModel.kt 118–123、228–239，LanSync.java 728–731、746–749、781–794

```text
val cli = LanSync.Client(hostSnap, port, deviceId, "Luma Android", "", pinSnap)
val r = cli.pairSecure(codeSnap)
```

- **根因**　握手中的客户端仅存于 IO 局部变量，onCleared 只能取消配对成功后的 activeClient。阻塞式两阶段调用不会因取消协程自动退出。
- **触发**　桌面延迟初始化响应，手机点配对后结束 Activity 并清除 ViewModel，随后放行响应。
- **后果**　旧客户端仍可发出确认，桌面记录配对或消耗一次性码，手机端已丢弃结果。普通切页保留会话不属于此问题。
- **最小修复**　在开始握手前登记可取消的待配对客户端，清理时一并取消。在两次请求之间检查取消状态，finally 按实例清除引用。
- **回归**　用屏障挂起初始化，在 ViewModel 清除后放行，断言未再发确认请求，正常旋转保留同一 ViewModel。

## R4-14 [中][高] 在线漫画原图写入永久私有目录且无回收路径

**位置**　ComicController.kt 857–861、948–964，ComicDownloadJob.java 354–355、385–409

```text
val cacheDir = File(context.filesDir, "comic-cache").apply { mkdirs() }
```

- **根因**　每章按指纹保留原图，发布成功仅清理 staging。缓存位于 filesDir，未见按容量、年龄或引用清理漫画原图的逻辑。
- **触发**　连续下载多个不同章节并成功导出，再删除公共成品，重新启动应用。
- **后果**　原图仍占应用数据空间，随下载量持续增长，系统清理普通缓存不能回收该目录。
- **最小修复**　为私有缓存设容量上限并按最近使用回收。跳过活动任务、暂停任务及恢复依赖项，只清理校验过归属的私有子目录。
- **回归**　小配额下下载多章，同时保持一章暂停和一章并发读取，检查回收上限及活动文件完好。

## R4-15 [中][高] 在线合卷只选一话时预览与导出名称不同

**位置**　ComicScreen.kt 643–651，ComicController.kt 733–740、860–861、939，ComicPlan.java 288、296，ComicDownloadJob.java 480–482、525

```text
addUnit(units, reserved, !"local".equals(book.sourceId), "selection", null, book.title, ordered, outDir, ext, conflict);
String stem = ComicPlan.cleanStem(chapters.size() == 1
```

- **根因**　预览按合卷模式使用书名，在线执行按章节个数选择名称，一话时额外拼接章节名。
- **触发**　选择一话在线章节并切到合卷，展开输出选项查看示例，在无同名文件时导出。
- **后果**　示例是书名.cbz，实际为书名_章节名.cbz。EPUB 同样受影响，无需发生文件冲突。
- **最小修复**　抽取共用的命名规则，按同一模式及章节集合生成预览与执行文件名，保留最终同名避让。
- **回归**　检查单话合卷、多话合卷、每话独立的 CBZ 和 EPUB，在无冲突目录比较示例和首个成品名。

## R4-16 [中][中] 桌面解析器输出上限小于合法候选集合

**位置**　DesktopExtractor.kt 81–83、99–107，android/engine/extract.py 14–19、25–39、46–51，WebStreams.java 34–39

```text
require(raw.length <= 131072)
if len(results)>=8:
```

- **根因**　Python 允许每条音视频 URL 各 8192 字符，最多八种高度，分轨音频 URL 在每行重复。Kotlin 的限制恰好等于十六个最大长度 URL，没有为 JSON 结构留空间。
- **触发**　解析器收到八种不同高度且符合格式要求的分轨视频，每个视频地址和共同音频地址均为 8192 个 ASCII 字符。
- **后果**　仅地址就有 131072 字符，加入字段后整批合法候选被拒绝。readText 完成后才检查也无法限制读取内存。
- **最小修复**　让两端共享序列化字节预算，生产端按编码后的大小保留优先候选，消费端按上限加一有界读取，超限关闭流并终止进程。
- **回归**　用本地合成格式数据覆盖八组边界长度、超限、正常混合结果，检查至少保留首选且无阻塞。

## 已核实排除的误报点

- DesktopExtractor.kt 67–92 将 stderr 重定向至 /dev/null，异步读取 stdout，等待期间检查策略。没有两条未消费管道相互等待的路径。URL 经 stdin 输入，未看到将 Cookie 或 URL 写入日志。
- SmartLibraryAndroidBridge.kt 505、600、803、824 与 SmartLibraryIndex.java 320、363、483–487、546 的查询、增删标签、订阅布尔参数和全局开关顺序一致。LanSyncViewModel.kt 231 与 LanSync.java 636–637 的主机、端口、会话、指纹位置一致。
- SmartLibraryAndroidBridge.kt 433、645–658 用 use 关闭游标及输入流。770–776 的单个订阅暂停保存失败会恢复旧值，与 R4-10 的全局开关不同。
- ComicScreen.kt 886–906 和 ComicController.kt 427–429、593–605、637–654 均检查章节或版本可用性，未找到从单话、切换版本或批选绕过外部托管禁选的入口。漫画导入由 ComicPublishBridge.java 46–85 复制到私有缓存，不依赖重启后继续读取原树。
- GeneralDownloadScreen.kt 280–284 的单项操作传递当前 taskId，控制器 189–195 按 ID 分发。通用下载与局域网页没有目录选择或文件导入导出回调，不能将该处缺少持久 SAF 授权列为缺陷。
- SmartLibraryScreen.kt 515–542 明示隐藏选中数和批量范围，SmartLibraryViewModel.kt 281–285 的全选当前只增减可见 ID。跨筛选保留已选项有明确提示。
