# 未提交代码深度审查与修复总交接（2026-12-27 上午，GPT 审查 + GPT 修复 + 主对话验收）

- 范围：`E:\link` 相对 `HEAD=45347e6` 的全部未提交修改与未跟踪新增源码（Android Java/Kotlin、Glasmio、Python LAN/预览桥、yt-dlp 引擎脚本及夜班新增纯模型）。全程**未做任何 git 写操作**（无 commit/add/checkout/reset/push），未更新 `dist/`、未动签名。
- 分工：按负责人指示「让 GPT review、修复也让 GPT 来、尽可能花重置前额度」：
  1. **4 个 GPT-6.3 Astra（medium）只读审查 worker** 并行审查互斥文件组，只写报告不改源码：`CODE-REVIEW-R1-20261227.md`（15 项：严重 1/高 5/中 9）、`R2`（15 项：高 6/中 9）、`R3`（18 项：严重 1/高 7/中 10）、`R4`（16 项：高 5/中 11），共 **64 项静态问题**，另有多项交叉印证。
  2. **主对话先行修复并验证第一批** + **6 个 GPT-6.3 Astra（medium）修复 worker** 在严格互斥文件白名单上直接改代码。所有 32 个目标文件在 GPT 改动前做了字节级备份与 SHA-256 清单（`.tmp/android-alignment/pre-gpt-fix-backup/`），供主对话逐文件 `diff` 审计真实改动。F-F 因 R2-06 根因位于 `preview_worker.py` 主动请示并经主对话授权追加独占该函数（已先备份）。
  3. **测试不并发卡机器**：GPT worker 只能经 `E:\link\.tmp\android-alignment\run_serial_wait.py` 包装器跑测试（底层 `run_serial.py` 全机文件锁 + 自动等锁重试 + 内存门控），整机同一时刻只跑一个 JVM/测试进程；**Gradle 构建、ADB 与真机只由主对话单线程执行**。

## 已修复并验证的确认问题（按报告编号汇总，部分修复或全修的口径见各修复报告）

- **R1（下载/队列/发布/恢复核心，修 13/15 项）**
  - `R1-01` 416 完整断点误信未验尾部：要求 checkpoint 计数等于总长且请求起点等于服务端总长（真 416 语义），补污染尾部反例证明安全重取。
  - `R1-02` 测速样本已证字节冲突的候选源不再被 `order.addAll(all)` 加回，未测候选保留回退。
  - `R1-03` 重复 `start` 在触碰 publication journal/reconcile 前用 `queue.canStart(id)` 拒绝活跃任务，避免回收正在发布的 pending 行。
  - `R1-04`/`R3-06` `ugc_season` 不再吞掉多页 BV 自身 P2..Pn（仅单页 BV 默认首页且当前 CID 在合集中才展开），恢复改用 `PublicMedia.inspectForRecovery` 读原始 `pages` 定位 CID。
  - `R1-05` 旧排队线程暂停新任务：新增 `TransferQueue.pauseToken` 原子代次校验及 `TransferService` token 化 `pauseForNet`、迟到回调状态写保护。
  - `R1-06` `waitForNetwork` 返回前复查 `network.equals(manager.getActiveNetwork())`，`openRedirect` 不再盲用共享 `boundNetwork[0]` 槽位。
  - `R1-07`/`R3-07` 原音轨恢复新增 `PublicMedia.audioStream` 只取 DASH 音轨，不再被 `durl` 单文件 `combine` 截断。
  - `R1-08` 下载 hook `cancelled()` 改用 `blocksOnline`，离线不再被误判取消而失败退出，走 `waitForNetwork` 联网后自动续传。
  - `R1-09` 分段 429 汇合后按最终 `cooldownDeadline` 重新 `mergedRateLimit`，较长 `Retry-After` 不再被首条短异常覆盖。
  - `R1-10` 截短 pending 行 `resetForRetry` 改用 `store.identity`（仍严格校验 UUID/归属/pending）；`R1-11` 空 URI 丢弃按 marker 精确清理、失败保留 journal 不谎报；`R1-12` `JoinTracks` 无 KEY_DURATION 时长按首帧偏移校正跨度；`R1-13` `onStartCommand` 的 `accept/pending/owned` 原子放进同一 `synchronized(queue)`。
- **R2（通用下载/漫画/LAN/Python，15/15 项处理，其中 R2-05 部分缓解）**
  - `R2-01` Python Job 句柄加锁幂等 `_close_job_once` 关闭一次；`R2-07` 启动前与监听循环先查已置位取消事件（F-F 补测进程树/句柄仅关一次）。
  - `R2-02` MangaDex 语言组内对有卷号项稳定按卷号排序（无卷号项原位不动，避免非传递比较器）；`R2-03` JPEG 严格段长/SOF 像素积/熵扫描数据非空与 `FF00`/`FFD0` 边界校验。
  - `R2-04` PNG Inflater 零进展/`needsDictionary` 立即抛 `BadImage` 并响应中断（测试 3 秒内拒绝预置字典流）；`R2-14` PNG 位深按颜色类型合法表修正（放行 1/2/4 位灰度、拒绝 16 位索引色）。
  - `R2-05`（部分）PNG Inflate 直接喂已验 IDAT 分片不再聚合整页 `toByteArray()` 复制（跨任务整页网络缓冲预算仍列后续）。
  - `R2-06` `_lan_direct_files` 对 info 与 fmt 两层只豁免与 yt-dlp `std_headers` **值精确一致**的默认标准头（自定义 Referer/Cookie/Authorization/userinfo/http/内网仍严格拒绝，单测覆盖）。
  - `R2-08` `LanSync` 请求从登记连接起全程外层 try/finally 断连清理 `activeConnection`；`R2-15` MangaDex 限速改 `System.nanoTime()` 单调时钟防时钟回拨长眠。
  - `R2-09` 通用下载取消在暂停/等待等无活跃写入时统一清理未发布暂存（保护账本/成品），运行中由释放分支收尾，遵从负责人「未完成取消/移除清内容」规则；`R2-10` 最终 SHA-256 分块可中断校验并支持本地续验标记；`R2-11` `filenameFromUrl` 持久化且旧记录兼容；`R2-12` 文件名按码点限制 180 UTF-8 字节保留扩展名；`R2-13` 本地漫画导入失败只清理本次 UUID 缓存目录。
- **R3（ViewModel/Compose/Glasmio，修 17/18 项，R3-02 延后）**
  - `R3-01` 首页 `plannedItems` 改 `itemsIndexed` 唯一 key，修同行同类两链接重复 key 崩溃；`R3-03` 加密完成后取最新 `wifiOnly`；`R3-04` Glasmio 卡片/迷你栏支持 `canRestoreSealed` 走 `restoreSealedTask`；`R3-05`/`R3-10` Glasmio 补齐 `PickDocument` 与 `RequestNotifyPermission` 事件分发；`R3-09` 初始 Tab 由 `uiState.tab` 映射并同步，修通知冷启导航丢失。
  - `R3-11` `loadBiliStream` 成功/异常写回前校验协程 active 与当前选中 CID 未变；`R3-12` CN 解析取消探针实时读取协程 Job active；`R3-13` `resetParsedState` 清空 `docModal` 且确认时校验未变；`R3-14` `enqueue` 的 `fromHome` 迟到结果只在当前代次导航，不抢新分享页。
  - `R3-08` Glasmio 队列显示 `legacyCards` 旧记录并可打开/确认移除；`R3-15` 批量说明按计划顺序原位对齐并复用旧记录拦截判断；`R3-16` 批量/文档确认弹窗开启滚动正文；`R3-17` 超限 `summaryText` 与 `docError` 在首页可见；`R3-18` 加载更多区分命中数 `matchedCount` 与真实显示数 `shownCount`。
- **R4（子模块 Bridge/Controller，修 9 项；R4-02 按既定规则不改）**
  - 已修：`R4-01` 重定位仅 `state=="ok"` 写入、sidecar 保存失败回滚旧映射；`R4-04` `LanSync` 精确解析顶层 `"ok":true` 且 `LanSyncViewModel` 要求 `sessionKeyHex` 非空才判配对成功；`R4-05` 同画质重下优先最近发布项；`R4-06` 清除作品复位 `busy` 且旧刷新异常不覆盖；`R4-07` 漫画详情/列表代次与 `CancelToken` 隔离慢响应；`R4-08` 书架独立用未过滤漫画聚合、追更切换只改 `following`；`R4-10` 自动化保存失败恢复原偏好并提示；`R4-15` 在线单话合卷预览与导出名称统一（由 F-E 在 `ComicController` 内同步）；`R4-16` `DesktopExtractor` 1MiB 有界读取超限明确报错。
  - 不改/延后：`R4-02` 不改行为（**未完成点移除清除已下载断点是负责人 2026-12-23 既定规则**，报告提出的确认框交互仅属体验增强建议，不冒然改删除语义）；`R4-03` 漫画执行器随 `remember` 控制器取消需迁至 Activity 级作用域（大生命周期重构，延后）；`R4-09/11/12/13/14` 经 F-E 评估非小改可安全闭环，留后续（其中 `R4-12` 重复连点 LAN 直链建多任务的入口在 `GeneralDownloadController.submitDirectLink` 而非 LAN VM，未在本次互斥白名单内改）。
- **额外由 lint 抓出的隐藏崩溃风险（已修）**：GPT 新纯模型 `BtTaskPlan.java`、`PanCatalogPlan.java` 使用 `HexFormat`、`Stream.toList()`、`URLDecoder.decode(String, Charset)`、`Collectors.toUnmodifiableSet()` 等 13 处高版本 API，纯 JDK 测试能过但 minSdk 31 设备运行会 `NoSuchMethodError`/`NewApi` 阻断构建。已全部改为行为等价的 Java 8 兼容实现（168 与 254 项模型单测复跑仍全过），未更新 `lint-baseline.xml`。

## 未修延后项汇总（高风险架构改动不冒进，不引入新问题）

1. `R1-14` 离线批量仅 Wi-Fi/无网任务每任务一等待线程：建议改为有界调度池+挂起队列（跨线程模型重构，本轮未动）。
2. `R1-15` 发布完成写 `.file` 与清 journal 之间强停/外部移走文件后的恢复死局：内存回执无法自证落盘，需专门事务恢复设计，本轮未动。
3. `R3-02` 同行两条不同类型直链共用按 `line` 索引的 `directOptions` 等 Map：需统一改为按项目唯一 key（牵连 `biliStates/cnStates` 与双套前端弹窗），本轮仅修好了 `R3-01` 重复 key 崩溃，同行两条不同直链卡仍共享该行选项，请暂避免把两条不同直链贴在同一行。
4. `R4-03` 漫画长任务归 `remember` 控制器持有：旋转/切子页会中止（重新下载可复用页缓存，不误删 SAF 原件）。
5. 其余经评估非小改项：`R4-09/11/12/13/14` 与 `R2-05` 跨任务网络缓冲总预算（各报告与 `CODE-FIX-*.md` 已写明具体位置与建议修法）。

## 联合验证证据（全部由主对话单线程/串行锁执行）

- **构建与静态检查**：`assembleDebug lintDebug` **BUILD SUCCESSFUL（0 errors / 0 warnings，仅 1 条既有 hint）**。已 `install -r` 保数据安装真机包 `android/build/outputs/apk/debug/link-mobile-debug.apk`，SHA-256 `ab80db45967eb11fbe83a8b2a6a9c044d3be5b0447960a4529ec4cd917bc7e03`。
- **离线 JVM 全量回归**：`android/tests/` 下排除仅作位置参数封装工具的 `check_mux.py` 外，**67/67 个可独立运行检查脚本全部 PASS**（含 60s 真实断网零写入、Range/分段/冲突源/416 新反例、发布 17+场景、通用下载 70+51 项、漫画 40+9/109 项、LAN 98 项及全部新纯模型 886+1615 项模型断言等）。
- **Python 跨端与契约**：8 个 `unittest` 模块（workflow、CN 契约、分享路由、身份分 P、漫画契约、LAN 同步、预览服务、新 UI 契约）共 **93 项全部 OK**。
- **静态安全/文档审计**：`scan_leaks.py` **0 issues**；`workspace_audit.ps1` **297 份文档 0 issues**。
- **真机冒烟与手机 100% 还原（RMX2176，Android 12，仅主对话操作）**：新包 `install -r` 安装成功；实测 B 站 DASH 原音轨 `.m4a` 下载完成（新回执 MediaStore 273）与通用直链下载完成（新回执 274，精确追踪新增任务 ID `b0b163d0...`）。测后通过 UI 卡片精确移除这两条自建记录并删除 MediaStore 273/274 与对应两个公共成品文件，最终核验：**持久任务 ID 集合与用户开工前 23 条基线 ID 集合逐一相等（True）**，**公共目录文件集合与原 19 文件集合逐一相等（True）**，用户历史记录、明日方舟暂停任务及 161.7MB/1.22GB 断点零接触，手机已按 HOME 回桌面。

## 回退方法

- 单文件回退到本次 GPT 修复前状态：`.tmp/android-alignment/pre-gpt-fix-backup/` 与 `manifest.json` 存有 32+1 个 GPT 修复目标文件修复前字节及 SHA-256（注意该备份已包含主对话夜班及 R1/R3 第一轮修复，回退只会撤掉对应 GPT 那批改动，不要用它去撤主对话第一轮修复）。
- 更早基线备份：`.tmp/android-alignment/backup-baseline/`（夜班开工前快照）。严禁 `git checkout` 全树回滚（会销毁用户与夜班全部未提交成果）。
