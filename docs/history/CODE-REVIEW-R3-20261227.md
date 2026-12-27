# 未提交代码深度审查报告 R3（ViewModel/Compose/Glasmio 交互状态）

共 18 条，严重 1 条、高 7 条、中 10 条。置信度高 16 条、中 2 条。优先修复同一行多 URL 的列表键和状态身份，再核对网络限制及冷启恢复。

按当前工作树静态追踪，包含改动涉及的既有交互问题，未判定全部为本轮新增。未构建、未启动设备或执行测试，以下操作序列和回归建议均为静态推导。文件相对 android/compose/app/link/mobile/，V 指 LinkViewModel.kt，G 指 ui/glasmio/GlasmioPreviewApp.kt，W 指 ui/components/GeminiWorkspace.kt；其余 Kotlin 文件按同名定位，Java 接口行号相对 android/src/app/link/mobile/。

## R3-01 [严重][置信度高] 同一行的同类链接导致默认首页重复键崩溃

- 位置　G 728–750，V 407–435，接口 ShareParser.java 10、108–122，LinkPlanner.java 132–150、175–176
- 片段　`items(uiState.plannedItems, key = { "plan_${it.line}_${it.kind}" })`
- 根因　解析器在同一物理行循环匹配 URL，去重只按地址。两项可以同时具有相同的 line 和 kind，LazyColumn 在同时组合时要求键唯一。
- 触发　同一行粘贴 `https://example.org/a.mp4 https://example.org/b.mp4`，解析并让两卡同时进入布局。
- 后果　两个键都是 plan_1_DIRECT_MEDIA，列表测量可抛重复 key 的 IllegalArgumentException，首页退出。
- 最小修复　为每次计划的每一项分配稳定、不含链接的唯一标识，列表按标识取键。无 URL 的多个 ISSUE 也需要独立标识。
- 回归　Compose 同屏放两条同类直链、同一行两条无效 URL，断言均能布局和滚动。

## R3-02 [高][置信度高] 同一行两条不同类型直链共用勾选、加密和网络限制

- 位置　V 204–207、419–424、442–457、543–548，G 749–760，W 192–204、537–556，接口 Sources.java 111–116
- 片段　`opts[item.line] = DirectPickOptions(…)  // 读取也用 state.directOptions[row.line]`
- 根因　选项表和回调把物理行号当成项目身份。不同 kind 可以避开上一条重复键，却仍读写同一份选项。其他按行分配的解析状态也需同时迁移。
- 触发　将 `https://vip.123pan.cn/1/a.mp4 https://example.org/b.mp4` 放在一行，只勾第一张卡并打开加密，再核对。
- 后果　两项都被勾选并启用加密，确认后会把第二条也提交。取消第二条的仅 Wi-Fi 也会解除第一条限制。
- 最小修复　让选项、任务键、弹窗、回调都使用项目唯一标识，line 只用于显示来源行号。
- 回归　在两套前端单独修改每条的三项选项，断言预览和实际请求仅含所选项及各自策略。

## R3-03 [高][置信度高] 直链加密期间启用仅 Wi-Fi 仍按旧策略提交

- 位置　V 442–457、477–502、2134–2136，W 538–565，Prism.kt 65–70
- 片段　`val stillChecked = …?.rememberSealed == true   // 随后 enqueue(…, sealed, opts.wifiOnly, …)`
- 根因　加密前捕获 opts，等待密钥操作时开关仍接受输入。返回后仅复核是否保存直链，网络策略仍取旧值。
- 触发　初始关闭仅 Wi-Fi，打开加密并点下载，在较慢的密钥初始化期间打开仅 Wi-Fi。
- 后果　界面显示已限制网络，请求仍传 wifi=false。全局策略允许时可使用移动流量。
- 最小修复　成功返回后取同一项目最新选项，核对任务归属及加密开关，再传最新 wifiOnly。
- 回归　阻塞 seal，双向切换 Wi-Fi 后释放，核对 Intent；取消保存时不提交。

## R3-04 [高][置信度高] 重启后加密直链提示可恢复却没有恢复入口

- 位置　V 1705–1710、1831–1833、1867–1882、1960–1966，G 330–345、668–674、984–996，接口 TaskSnapshot.java 66–69、129–130
- 片段　`if (card.canPause || card.canResume || card.canOpen)  // 缺 canRestoreSealed`
- 根因　冷启后无 pending 的加密任务仅有 canRestoreSealed。卡片、迷你栏都忽略该标记，全部继续也未进入解密路径。
- 触发　勾选加密保存直链并开始下载，未完成时结束进程，重新启动并打开队列。
- 后果　显示“点击恢复下载”，只有移除等操作，无法通过默认前端使用保存的密文续传。
- 最小修复　参照 TasksSurface.kt 233、442–444，将 canRestoreSealed 路由到 restoreSealedTask(id, name)，保持普通继续分支独立。
- 回归　构造 sealed 非空且无 pending 的冷启卡片，点击后验证只调用一次对应 ID 的解密恢复。

## R3-05 [高][置信度高] 授权文件冷启后点继续只跳首页，未弹出系统选择器

- 位置　V 1705–1710、1770–1779，G 144–148、154–181、338–340，MainActivity.kt 117–139、181–185
- 片段　`navigate(MainTab.CREATE) → _events.tryEmit(UiEvent.PickDocument)`
- 根因　默认包在 MainActivity 提前返回。Glasmio 注册了 openDocsLauncher，却未消费 PickDocument。
- 触发　导入系统文件，复制未完成时结束进程，重启后点该文件的继续。
- 后果　页面回到首页，未请求重新授权，任务保持中断。
- 最小修复　在默认事件收集器处理 PickDocument，调用已有 launcher 并复用启动失败处理。
- 回归　冷启无 pending 的文档任务，断言一次点击启动一次选择器，取消后无提交，重组不重启。

## R3-06 [高][置信度高] 显式多 P 视频恢复时误用合集列表查找 CID

- 位置　V 1293、1314、1835–1842，接口 Sources.java 56–65，PublicMedia.java 137–157，RecoveryPlan.java 90–94
- 片段　`PublicMedia.inspect("https://www.bilibili.com/video/${plan.bv}/") → plan.locate(video.bv, video.parts.map { it.cid })`
- 根因　初次从 ?p=2 进入时使用 BV 自身的 pages。恢复丢失页参数，首页若有至少两个合集项则用合集覆盖 pages，合集未必收录该 BV 的每一 P。
- 触发　选择已加入合集且合集只收录其 P1 的多 P 视频，通过 ?p=2 提交 P2，冷启点继续。
- 后果　原 P2 仍存在却报“原分集已缺失或重复”。视频和原音轨都不可恢复。
- 最小修复　恢复时提供按计划 BV 获取原始 pages 的查询，再按唯一 BV+CID 匹配。保留原校验，禁止回退到索引。服务刷新接口也要保持一致。
- 回归　构造 pages=[A,B]、合集=[A,C]，验证 B 可恢复，移除 B 后仍拒绝。

## R3-07 [高][置信度中] 原音轨恢复固定请求 64，混合流时误判音轨失效

- 位置　V 1305–1317、1842–1851，接口 PublicMedia.java 238–258、297–308、313–328
- 片段　`if (plan.kind == RecoveryPlan.Kind.BILI_AUDIO) 64 else plan.quality  // stream.audio == null 即退出`
- 根因　通用选流优先命中请求画质的流。单文件为 64、DASH 仅有 16 且含 AAC 时，请求 16 可提音轨，请求 64 却返回无独立音轨的单文件。
- 触发　在这种分集切到 DASH 360P 下载原音轨，未完成时冷启并继续。
- 后果　原音轨仍可用，却提示不可用，反复继续结果相同。
- 最小修复　恢复原音轨时使用只选兼容 DASH 音轨的接口，沿用原身份、备线与代次校验；刷新路径同步复用。
- 回归　固定单文件 64 与 DASH 16 的双响应，验证音轨恢复选 AAC，视频恢复仍核对画质和分轨。

## R3-08 [高][置信度高] 旧版下载计入总数却不可见，重复拦截后无处处理

- 位置　V 1714–1750、2183–2192，G 824–830、901–945，TasksSurface.kt 243–249
- 片段　`if (uiState.taskCards.isEmpty()) … else … items(uiState.taskCards, key = { it.id })`
- 根因　旧版 DownloadManager 行经 include 进入计数和分页，实际存入 legacyCards；默认队列从未渲染该列表。
- 触发　保留旧版已完成记录，升级后切到已完成筛选，重新添加同一条直链。
- 后果　仅有旧记录时显示空队列，重新添加被旧记录拦截，无法打开或移除该记录。
- 最小修复　复用旧版行与打开、忘记回调，按两类集合共同判空，键加类型前缀，保留 prefKey。
- 回归　覆盖仅旧记录、混合分页和旧记录去重，验证可打开及移除正确记录。

## R3-09 [中][置信度高] 冷启动通知导航丢失，重建后也会回到首页

- 位置　MainActivity.kt 112–118、136–139、237–245，V 230–241、292–303，G 134–140、154–177、425–434，接口 TransferService.java 442、GeneralTransferService.java 54
- 片段　`MutableSharedFlow<UiEvent>(extraBufferCapacity = 32)  // activeTab 初始 PreviewTab.Home`
- 根因　在 setContent 前发 NavigateTo，此时无订阅且 replay 为零。默认前端未用 uiState.tab 初始化，本地切页也不回写，remember 随 Activity 重建丢失。
- 触发　从通知打开没有现存 Activity 的任务页或通用文件页；另在手动进入队列后重建 Activity。
- 后果　前者落到首页，后者失去当前位置。热启已有收集器时映射完整。
- 最小修复　从持久导航状态初始化，手动切页与返回同步更新，Glasmio 特有页面保存本地状态。避免全量回放一次性事件。
- 回归　冷启 TASKS、FILES，热启分享、旋转队列与设置子页，核对目的地及返回栈。

## R3-10 [中][置信度高] 默认包丢弃通知权限请求

- 位置　MainActivity.kt 117–139、151–153、186–192，V 581、1191、2127，G 154–181
- 片段　`_events.tryEmit(UiEvent.RequestNotifyPermission)  // 默认收集器未分派`
- 根因　请求权限的 launcher 和处理逻辑位于默认包 return 后。Glasmio 的 if 链不会提示漏掉事件。
- 触发　新安装默认包，Android 13+ 通知尚未授权，通过首页首次提交下载。
- 后果　此入口不会弹出系统授权请求，用户无法通过该流程启用通知栏进度提醒。
- 最小修复　将现有按版本和权限判断的 launcher 逻辑复用于默认包，用穷尽 when 分派，合并在途请求。
- 回归　未授权、已授权和低版本分别验证请求次数为 1、0、0，拒绝不循环申请。

## R3-11 [中][置信度中] 切换分集后旧请求的异常会覆盖新画质

- 位置　V 938–956、968–1003，W 873–879、919–926
- 片段　`catch (e: Exception) { if (revision != rev) return@launch … cur.copy(streamState = BiliStreamState(error = msg, requestedQuality = requestedQuality)) }`
- 根因　切 P 只取消旧 Job，不递增 revision。阻塞 IO 取消后仍可能抛普通异常，异常返回不保证转成 CancellationException。旧 catch 在已取消协程里仍可同步更新最新卡片。
- 触发　让 P1 请求阻塞，点 P2 并成功加载，随后让 P1 以 IOException 超时。
- 后果　P2 当前流被清空，显示 P1 的失败信息及旧请求画质。不会直接提交 P1。
- 最小修复　普通异常写回前 ensureActive，并核对当前 Job、视频和 CID；同模式的 inspect、Dropbox 和文档读取也应保护。
- 回归　用可控阻塞请求让旧请求在新请求成功后抛异常，检查新流仍可下载，并覆盖取消后无重试。

## R3-12 [中][置信度高] 国内作品取消信号在解析结束后才生效

- 位置　V 661–666、685–709、712–717，W 1005–1012，接口 CnMediaParser.java 220–230、237–255
- 片段　`CnMediaParser.resolve(ref, CnMediaGuard.HTTP) { cancelledFlag.get() }  // job.invokeOnCompletion { cancelledFlag.set(true) }`
- 根因　标志仅在离开 withContext 后的 catch 或 Job 完成时设置。仍在执行的同步解析无法从这个标志感知用户取消。
- 触发　短链首次响应前点取消，随后允许重定向返回，并立即重试。
- 后果　旧任务可能继续请求后续跳转或作品页面，与新解析并行消耗流量。
- 最小修复　在 IO 块捕获当前 Job，让取消探针直接读取 !job.isActive，普通异常写回前复核状态。
- 回归　假传输在首跳暂停，取消后放行，断言下一次检查已取消且不发起第二跳。

## R3-13 [中][置信度高] 热分享后旧文件确认仍可提交

- 位置　V 374–404、1348、1364–1385，G 466–477，DialogsAndSheets.kt 140–158
- 片段　`docLoading = false, docError = null  // resetParsedState 未清 docModal；onConfirmDocModal(docModal)`
- 根因　分享重置了文件查询却留下已生成的提案。弹窗跨页面挂载，保存回调不核对当前提案身份。
- 触发　导入文件 A，停在保存确认，切到其他应用分享链接 B 回到同一 Activity。
- 后果　B 已进入首页，A 的确认仍遮挡页面，点保存会提交旧文件并跳队列。
- 最小修复　重置时一起清空 docModal，确认前按当前提案引用一次性消费，失效回调直接返回。
- 回归　对打开中的确认发送新分享，再调用旧确认回调，断言无文件入队且 B 保留。

## R3-14 [中][置信度高] 单项入队迟到完成会抢走新分享页面

- 位置　V 374–379、2089–2093、2110–2124、2141–2146，G 169–172
- 片段　`if (fromHome) markHomeSubmitted(rev)  // 随后无条件 navigate(MainTab.TASKS)`
- 根因　enqueue 在独立 viewModelScope 中运行。代次只保护 homeSubmitted，重复拦截与正常完成都能触发过期导航。
- 触发　提交 A，让成品核对或服务启动变慢，在返回前分享 B 或编辑并解析新内容。
- 后果　旧 A 返回后强制切换到队列，打断 B 的查看与编辑。
- 最小修复　保留已确认提交，只有来自当前首页代次时才自动导航，过期结果仅刷新任务。
- 回归　分别延迟已存在、成功和失败返回，切换输入后断言停在新页面。

## R3-15 [中][置信度高] 批量逐项说明错位，旧版重复项还会被预报为新增

- 位置　V 543–559、565、605、2164–2166、2183–2192、2206–2207，DialogsAndSheets.kt 116–132，接口 DirectBatch.java 112–124
- 片段　`if (!row.batchable) continue … repeat(state.unsupportedSeen) { snapshot.add(…) }`
- 根因　先收集直链再补占位项使编号偏离原顺序。预览用 scheduled 和 alreadySavedBlocking，提交额外检查旧版记录。
- 触发　按顺序输入不支持的网页、旧版已保存直链、全新直链，全选并核对。
- 后果　第一项被描述为可新增，跳过说明挪到末尾；旧记录未变化仍在提交时被跳过。
- 最小修复　按计划顺序构造安全说明，非批量项原位标注，预览和提交复用同一只读重复判断并在提交前复查。
- 回归　混合输入与旧版记录固定不变，逐项核对序号、原因和最终接受集合。

## R3-16 [中][置信度高] 长批次确认无法查看被截断的项目

- 位置　DialogsAndSheets.kt 116–135、140–158、487–515，V 565、1324–1327
- 片段　`scrollableText: Boolean = false  // 默认分支 Text(text)`
- 根因　直链说明可有 12 行附加文本，文档确认可列 20 个文件，两处都未启用现成的滚动正文。
- 触发　小屏横向或大字体下核对 12 条长文件名直链，或导入 20 个文件。
- 后果　超出对话框可用高度的末尾项目无法滚动查看，确认仍覆盖整份列表。
- 最小修复　两处传 scrollableText = true，复用分集确认已有实现。
- 回归　紧凑横屏与大字体下滚动到最后一项，确认取消和提交按钮仍可使用。

## R3-17 [中][置信度高] 超限解析和文件读取失败均无可见反馈

- 位置　V 407–414、1332–1355，G 709–737、788–795，HomeCommandDock.kt 52–60、119–139，接口 LinkPlanner.java 44、132–136
- 片段　`val planned = uiState.plannedItems.isNotEmpty() && !uiState.homeSubmitted  // summaryText 仅在 if (planned) 内显示`
- 根因　超限时只有 summaryText，plannedItems 为空。文档异常只设置 docError，默认首页未读取该字段。
- 触发　粘贴 51 条不同短直链并解析；或通过导入选择无法查询元数据的文件。
- 后果　页面没有结果，也不提示分批操作或检查文件权限，重复操作仍无反馈。
- 最小修复　复用现有提示渠道显示这两个失败结果，区分初始空白与明确失败。
- 回归　分别覆盖 50、51 条及文档查询返回空游标，确认错误可见且下次成功后清除。

## R3-18 [中][置信度高] 加载更多把筛选命中数当成已显示数

- 位置　V 1567–1569、1625–1629、1745–1749，G 935–941
- 片段　`return ++shown <= limit  // “已显示 ${uiState.shownCount} / ${uiState.totalCount}”`
- 根因　shown 在达到上限后仍对每个命中项递增，用于判断是否有更多；total 还包含筛选外记录。
- 触发　准备 45 条未完成、5 条完成，选择未完成，保持首屏上限 20。
- 后果　只加载 20 条却显示 45 / 50，加载第二页后数字仍不变。
- 最小修复　已显示取当前实际渲染行数，分母取筛选命中数，保留现有 hasMore 判定。
- 回归　同一数据集逐页检查 20/45、40/45，末页移除加载入口。

## 已核实排除的误报点

1. V 1185–1188、1263–1277 先登记 LAZY Job 再启动，finally 按键和 owner 条件删除，并核对 revision 和视频引用。旧批次不会误删新批次；已接受项在 1244–1247 同步登记，未接受项才补回勾选。
2. V 1120–1153、1170–1182 与 DialogsAndSheets.kt 218–235 固化选集、目标画质和 Wi-Fi，确认时先清弹窗再比对当前值。连续点击无法重复消费同一弹窗。
3. W 904–909、948–965 与 V 1280–1317 仅在 current 有效时开放原音轨，回调传当前分集和流，视频与音轨分开建计划。音轨备线进入主 URL 备线，视频旧页码 ID 不应直接阻断独立音轨。
4. V 1835–1859 核对计划身份及唯一 CID，传递 restoreGeneration，视频还校验画质和分轨。TransferService.java 385–392 再校验代次。R3-06、07 是查找或选流失败，未证实恢复到其他任务。
5. G 922–932、338–344，TasksSurface.kt 232–249 与 V 1973–2023 使用任务 ID，旧记录忘记操作使用 prefKey。列表重排本身不会改变确认目标。
6. V 531–536、561–580 与 DirectBatch.java 75–91 按票据和同一列表引用一次性消费直链确认。W 949、1165–1176 的诊断按当前流隔离，关闭时退出组合并向检查传递取消状态，未发现独立常驻作用域。
