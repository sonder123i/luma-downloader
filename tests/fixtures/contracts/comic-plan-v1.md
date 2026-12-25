# comic-plan-v1 · 漫画下载计划双端契约

[返回多引擎总览](../../../docs/plans/multi-engine/README.md) · [契约草案第 1–3 节](../../../docs/plans/multi-engine/CONTRACT.md) · [路线图](../../../docs/plans/multi-engine/ROADMAP.md) · [M01 提示词](../../../docs/plans/multi-engine/M01-START.md)

本文件与同目录 `comic-plan-v1.json` 一起构成 M01 的合成契约样本。它是后续 M02–M07 与生产代码对照的唯一预期来源，不代表真实下载器、文件系统、网络或设备已经验证。

- 样本文件 SHA-256：`f2a2ab4cc8374a366b9055ef1ffcb6b8d64cda7e664eda285d4d545160488baf`（220,289 字节，UTF-8，LF）
- 顶层：`version = 1`、`contract = "comic-plan-v1"`、`cases = 77` 个唯一 `caseId`
- 三个执行入口：`tests/test_comic_plan_contract.py`（Windows Python）、`android/tests/check_comic_plan_contract.py` + `android/tests/ComicPlanContract.java`（纯 JVM）
- 预期数量：77 例；其中 `reject` 38 例、`accept` 39 例。全部由模型真实计算，不靠夹具校验提前吞掉。

## 1 样本约定

**输入是事实，事件是观测。** 每个用例分为：

- `input`：本次请求事实（来源、作品、权限、模式、限额、输出目标与前缀）。
- `events`：按因果顺序排列的观测，包括目录、选择、章节响应、页清单、传输结果、取消、崩溃与重开。
- `expected`：模型必须产出的完整结果行。运行时模型只收到 `input` 与 `events`，收到前已剥离 `caseId`、`coverage`、`intent`、`expected`。
- `caseId` 仅用于错误定位与索引，不参与任何决策；`coverage` 仅用于覆盖审计。

**识别约定。**

| 概念 | 字段/形态 | 说明 |
| --- | --- | --- |
| 来源 | `input.source.id` + `input.source.version` + `input.source.contract` | 不透明字符串；来源身份不能由路径或 URL 推断 |
| 作品 | `input.workId` | 不透明字符串 |
| 稳定分组 | `groupId`、`catalog.groupOrder` | 显示名不能当主键；组内与组间顺序均以它和 `order` 为准 |
| 章节逻辑键 | `chapterId`（也叫 `logicalKey`） | 不透明字符串，数字样式保留前导零；`A` 与 `"2"` 与 `"02"` 是不同身份 |
| 本次请求 | `request.planId`、`request.mode` | 重开后由当前目录重建，不从存储目录名反推 |
| 本地引用 | `targetRef`、`pageId`、`chapter`/`page` 组合键 | `组/章`、`组/章#序号:页标识`，只作模型内部与回执定位 |
| 页面身份 | `pageId` 在 `（组, 章）` 内唯一 | 不以 URL、文件名或摘要单独充当身份 |

**顺序分离。** 目录显示顺序（`catalog.chapters` 与 `groupOrder`）、用户确认的成书顺序（`select.order=explicit`）、原始页序（`page.ordinal`，从 1 起）、完成顺序（事件到达次序）互不替代。`default` 选择按 `groupOrder` 的组顺序，组内按 `chapter.order` 升序，再按 `chapterId` 字段序兜底；`explicit` 完全按用户勾选顺序。这里不能按标题排序。

**合成数据。** 所有 ID、标题、摘要均为虚构；`credential` 字段是假凭据哨兵 `SENTINEL-COMIC-CRED-9f3a`，两端断言它绝不出现在 stdout、stderr、结果行或错误信息中。160 页与 4000 章样本用可复现生成规则描述（`page_generation`、`chapterGeneration`），期望由生成器按同一条字面规则显式展开，长度不因生成规则而省略。

**输入规模与拒绝。** 夹具 ≤ 4 MiB；≤ 200 例；每例 ≤ 400 事件；深度 ≤ 12；单数组 ≤ 100000 项。严格拒绝重复 JSON 键、非有限数（`NaN`/`Infinity`）、非法版本、空用例集、重复 `caseId`、布尔冒充整数、未知关键字段、超限值与过深结构。未知**可选**字段（`optionalCapabilities` 中的未知能力、`credential`、`optionalNotes`）不得扩大权限，只能被保留或忽略，不得产生新权限或出现在回执里。

**三类结果分开。** ① 坏夹具（容器校验失败，非零退出，错误只给合成编号/字段/类别）；② 合法输入中的业务拒绝（`decision=reject` 且 `code` 为业务码，必须真正到达决策模型）；③ 执行器故障（缺 JDK、编译失败、子进程非零、超时、输出缺失/重复/截断/非法编码）。三者不混用。

## 2 字段表

### 2.1 `input`

| 字段 | 必填 | 类型/边界 | 说明 |
| --- | --- | --- | --- |
| `source.id` | 是 | 匹配 `[A-Za-z0-9_.:-]{1,64}` | 来源身份 |
| `source.version` | 是 | SemVer 三段（每段 0–9999，无前导零） | 来源包版本 |
| `source.contract` | 是 | 整数 `1` | 适配协议版本，当前唯一 |
| `workId` | 是 | ID 形式 | 作品身份 |
| `auth.downloadAllowed` | 是 | 布尔 | 来源是否允许下载；`false` 时不取图 |
| `auth.authorization` | 是 | `valid` / `expired` / `missing` | 授权状态；非 `valid` 要求重新授权 |
| `auth.pluginVersion`/`minPluginVersion` | 是 | SemVer | 插件版本低于最低版本则拒绝 |
| `auth.hostVersion`/`minHostVersion` | 是 | SemVer | 宿主版本低于最低版本则拒绝 |
| `auth.requiredCapabilities` | 是 | 字符串数组 ≤ 16，无重复，元素 `[a-z][a-z0-9_]{0,31}` | 已知能力仅 `catalog`、`chapter_list`、`page_fetch`；出现未知必需能力即拒绝 |
| `auth.optionalCapabilities` | 是 | 同上 | 无害可选字段，未知项忽略且不能提升权限 |
| `auth.credential` | 否 | 字符串 1–128 | 假凭据哨兵，仅用于泄漏断言，不参与决策 |
| `request.planId` | 是 | `[A-Za-z0-9_.-]{1,64}` | 本次请求标识，结果行原样回显 |
| `request.mode` | 是 | `preview` / `plan` / `execute` | 预览只看目录；`plan` 冻结选择与输出名；`execute` 才取图与发布 |
| `request.scope` | 是 | `selection` / `book` | `book` 在目录不完整时拒绝，空 items 代表整本 |
| `request.acceptManifestOnly` | 是 | 布尔 | 无独立总数、只覆盖来源清单时，用户是否明确接受 |
| `limits.maxPages` | 是 | 整数 1–10000 | 页上限；160 页样本证明不被旧图集上限截断 |
| `limits.maxRetries` | 是 | 整数 0–5 | 单页重试上限；超过即视为耗尽 |
| `limits.sourceInFlight` | 是 | 整数 1–8 | 同源并发上限 |
| `limits.baseBackoffMs`/`maxBackoffMs` | 是 | 整数 0–60000 / 0–600000，后者 ≥ 前者 | 退避基线与上限 |
| `output.format` | 是 | 字符串，当前仅 `cbz` | 每个被选章节一个 CBZ |
| `output.targetRef` | 是 | ID 形式 | 授权目标引用，结果行原样回显；不能写绝对路径 |
| `output.maxStemCodepoints` | 是 | 整数 8–128 | 文件名主干按 Unicode 码点计长 |
| `output.existingNames` | 是 | 字符串数组 ≤ 100，元素不含路径分隔与控制符 | 目标已有名字，用于冲突自动编号 |
| `optionalNotes` | 否 | 字符串 0–256 | 无害可选字段，可能含哨兵 |

### 2.2 `events[].kind`

所有事件都有 `kind`，字段集合严格闭合，未知 `kind` 或未知字段一律判坏夹具。

| kind | 字段 | 含义 |
| --- | --- | --- |
| `catalog` | `ok`、`groupOrder`、`chapters`、`declaredTotal`；可选 `chapterGeneration`、`truncated` | 来源返回的目录快照。`ok=false` 表目录不可用；`declaredTotal` 是来源声明的独立总数（`null` 表示无可信总数） |
| `catalog.chapters[]` | `groupId`、`chapterId`、`title`、`order` | `chapterId` 为空串的条目被丢弃；同组重复 `chapterId` 只保留首项；`order` 是目录展示顺序（0–1000000） |
| `catalog.chapterGeneration` | `groupId`、`count`、`idPrefix`、`idDigits` | 紧凑生成 `count` 条章节：`chapterId = prefix + 零填充序号`（按 `idDigits`），`title` 同 ID，`order` 为 1 起序号。用于 4000 章大样本，`chapters` 必须为空 |
| `preview_click` | `groupId`、`logicalKey` | 点击标题仅预览，不进入勾选集合 |
| `select` | `order`（`default`/`explicit`）、`items[{groupId,logicalKey}]` | 冻结勾选；`explicit` 保持 items 顺序；`default` 按组序与 `order` 排序；空 items 在 `selection` 范围表示清空/未选 |
| `clear_selection` | — | 清空已选；不自动补首话，随后非预览模式因无选择被拒绝 |
| `chapter_opened` | `groupId`、`logicalKey`、`response` | 来源对指定章节的响应；`response=null` 表示缺失；否则含 `ok`、`sourceId`、`workId`、`groupId`、`logicalKey`，四项身份须与请求逐项一致 |
| `page_list` | `groupId`、`logicalKey`、`listVersion`、`totalPages`、`pages`；可选 `page_generation` | 页清单。`listVersion` 严格递增，旧版本忽略；`totalPages` 是来源独立总页数（`null` 表示未知）；`pages` 可为空数组或由生成器给出 |
| `page_list.pages[]` | `pageId`、`ordinal`、`digest`、`state`、`orderHint` | `ordinal` 从 1 起连续；`digest` 可为 `null`（身份证据不足）；`state` 为 `valid`/`empty`；`orderHint` 若非空是来源给出的排序证据，必须与 `ordinal` 一致且唯一 |
| `page_list.page_generation` | `count`、`idPrefix`、`idDigits`、`digestPrefix`、`digestDigits`；可选 `digestOverrides`、`stateOverrides` | 紧凑生成 `count` 页：`pageId = idPrefix + 零填充序号`，`digest = digestPrefix + 零填充序号`（可被覆盖为指定字符串），`state` 默认 `valid`（可被覆盖）。`pages` 必须为空 |
| `page_verified` | `groupId`、`logicalKey`、`pageId`、`attempt`、`digest` | 单页校验通过。`attempt` 是页级尝试序号（从 1 起逐次 +1）；当前值不匹配视为过期；已保留页重复到达按过期忽略 |
| `page_failed` | `groupId`、`logicalKey`、`pageId`、`attempt`、`outcome` | 单页失败；`outcome` ∈ `not_found`/`empty`/`html`/`truncated`/`oversize`/`digest_mismatch` |
| `page_batch_verified` | `groupId`、`logicalKey`、`fromOrdinal`、`toOrdinal`、`attempt` | 区间 [lo, hi] 内当前有效页一次性校验通过；`attempt` 须等于当前任务尝试号；跳过空白页与已保留页 |
| `complete` | `attempt` | 引擎报完成；仅当 `attempt` 等于当前任务尝试号才生效，否则计为过期 |
| `cancel_retry` | `atAttempt` | 取消后由新尝试重试；当前尝试号 +1，后续旧尝试事件一律过期 |
| `crash` | `phase` ∈ `page_write`/`packaging`/`published_unindexed`/`indexed` | 合成崩溃点；任务进入中断终态，尝试号 +1。已发布未索引/已索引时，已选章节成品可见且发布数已计 |
| `reopen` | `evidenceComplete`、`visible`（`null` 或 `{owned,digestMatches,name}`）、`indexed`、`pending` | 重启核对。`visible` 是可见成品回执；证据不足或归属/摘要不符转人工；`indexed=false` 且有可靠证据只补索引；索引与可见均齐时幂等不重复 |
| `schedule_start` | `taskId`、`pageId`、`attempt`、`at` | 虚拟时钟调度开始；同源并发峰值据此计算；`at` 早于退避到期→`retry_too_early`；`attempt` 不大于已记录值→过期；超并发上限→`concurrency_violation` |
| `schedule_end` | `taskId`、`pageId`、`attempt`、`at`、`outcome`、`retryAfterMs` | 调度结束；`outcome` ∈ `ok`/`failed`/`rate_limited`；`ok` 计写入；`rate_limited` 设置 `at + retryAfterMs`（缺省用 `baseBackoffMs`）为下次允许时间；被取消或过期 attempt 无写入计 `staleIgnored` |
| `cancel_task` | `taskId`、`at` | 取消任务并释放其并发占用；之后其回调一律过期 |

### 2.3 `expected`（结果白名单，18 字段）

严格按类型与顺序比较，不允许多字段、缺字段或类型漂移。

| 字段 | 类型规则 | 说明 |
| --- | --- | --- |
| `planId` | 同 `input.request.planId` | 请求关联 |
| `decision` | `accept` / `reject` | 是否接受计划 |
| `code` | `accept` 时必为 `ok`；`reject` 时为下节业务码 | 原因 |
| `completeness` | `none`/`complete`/`manifest_only`/`missing_pages`/`empty`/`conflict` | 页完整性等级：独立总数吻合=`complete`；仅覆盖来源清单=`manifest_only`；已知缺页=`missing_pages`；零页=`empty`；页序/重复/身份矛盾=`conflict`；无页清单=`none` |
| `catalogStatus` | `none`/`complete`/`incomplete`/`unavailable` | 目录完整性：条目数 < 独立总数或 `truncated`=`incomplete` |
| `chapters` | `组/章` 字符串数组，有序 | 成书章节顺序 |
| `previewed` | 字符串，空串或 `组/章` | 最近一次预览点击目标 |
| `pages` | `组/章#序号:页标识` 数组，按成书章序再按 `ordinal` 升序 | 已冻结的页清单有序身份 |
| `retainedPages` | 同上 | 当前需保留的有效页 |
| `refetchPages` | 同上 | 当前需重取的页（已失败且未保留） |
| `pageRequests` | 非负整数 | 实际取图次数（含失败与重试；过期回调不计） |
| `publishCount` | 非负整数 | 发布成品次数；每章至多一次，重开不重复 |
| `indexActions` | 字符串数组，元素仅 `index` | 索引写入动作序列 |
| `outputs` | `[{chapter, name}]`，有序 | 输出计划：章节与规范化后文件名 |
| `peakConcurrency` | 非负整数 | 调度事件中的同源活动请求峰值 |
| `staleIgnored` | 非负整数 | 被忽略的过期回调/重复消费次数 |
| `writtenPages` | `taskId#pageId` 数组，按写入顺序 | 调度层实际写入的页 |
| `visibleProducts` | 非负整数 | 当前可见成品数 |
| `targetRef` | 同 `input.output.targetRef` | 授权目标引用 |

**业务码表**（`code`）：`ok`、`empty_selection`、`catalog_incomplete`、`catalog_unavailable`、`chapter_identity_mismatch`、`chapter_missing`、`chapter_not_in_catalog`、`page_order_conflict`、`duplicate_page`、`page_index_gap`、`empty_pages`、`missing_pages`、`retry_exhausted`、`confirmation_required`、`identity_unclear`、`interrupted`、`manual_review`、`download_forbidden`、`authorization_required`、`version_unsupported`、`unsupported_requirement`、`concurrency_violation`、`retry_too_early`。

### 2.4 错误优先级与决策规则摘要

1. **预检（权限/版本/能力）**：`downloadAllowed=false` → `download_forbidden`；`authorization≠valid` → `authorization_required`；插件或宿主版本低于最低 → `version_unsupported`；`requiredCapabilities` 含未知能力 → `unsupported_requirement`。预检失败立即返回，目录/选择/页均为空态。可选字段与哨兵不改变结果。
2. **目录**：`catalog.ok=false` → `catalog_unavailable`。`chapterId=""` 丢弃，重复 `(groupId, chapterId)` 保留首项。条目数 < `declaredTotal` 或 `truncated` → `catalogStatus=incomplete`。
3. **选择**：`scope=book` 且目录不完整 → `catalog_incomplete`。所选身份不在当前目录（含目录重排后旧章节消失）→ `chapter_not_in_catalog`，即使响应回显该 ID 也严禁取图。非 `preview` 模式最终无选择 → `empty_selection`。
4. **章节响应**：`response=null` 或 `ok=false` → `chapter_missing`；`sourceId`/`workId`/`groupId`/`logicalKey` 任一与请求不符 → `chapter_identity_mismatch`。两者均零页请求、零发布。
5. **页清单**：空清单 → `empty_pages`（`completeness=empty`）；重复 `pageId` → `duplicate_page`；`ordinal` 非 1..N 连续 → `page_index_gap`；`orderHint` 部分缺失、重复或与 `ordinal` 不符 → `page_order_conflict`。后三者 `completeness=conflict`。
6. **完整性**：`totalPages=null` → `manifest_only`；`totalPages` 大于清单长度 → `missing_pages`；清单含 `state=empty` 项 → `missing_pages`（`totalPages=null` 时降为 `manifest_only` 并保留该空占位）。`execute` 模式下 `manifest_only` 且未 `acceptManifestOnly=true` → `confirmation_required`。
7. **复用与重取**：新清单（`listVersion` 更大）到达时，旧保留页只有在**旧页 `pageId` 仍在清单、旧页摘要与新清单摘要均非空且三者相等**时才复用；任一被复用页缺少新摘要或身份证据 → 整章保留清空并 `identity_unclear`（`completeness=conflict`）；否则仅重取身份/摘要变化的页，其余复用。
8. **单页传输**：页级 `attempt` 必须等于 `max(该页上次尝试+1, 任务当前尝试)`，否则计 `staleIgnored` 不计请求；已保留页再次到达同样计过期。摘要与清单不符计失败不保留；空白页不因摘要相同被删或合并。`maxRetries` 为允许的总尝试次数，尝试次数 > `maxRetries` 才为 `retry_exhausted`。
9. **完成**：`complete.attempt ≠ 当前任务尝试` → 过期不生效。有效完成时逐章检查：清单缺失/空、已知缺页、含空白占位、存在未保留页（未耗尽→`missing_pages`，耗尽→`retry_exhausted`）则该章不发布；全部章节均已保留 → 每章发布一次并写索引。
10. **取消/重试/崩溃**：`cancel_retry` 使当前尝试 +1，后续旧尝试 `complete`/`page_*` 均过期。`crash` 进入 `interrupted`（`decision=reject, code=interrupted`）；已发布未索引或已索引时已计发布与可见。`reopen`：证据不足、可见成品 `owned=false` 或 `digestMatches=false`、或无可见却已索引 → `manual_review`；`indexed=false` 且有可见且归属/摘要可靠 → 只补索引（每章一次），不新增发布；二次重开与旧完成重放不重复。
11. **调度**：同源活动峰值 > `sourceInFlight` → `concurrency_violation`（峰值如实报告）；开始时间早于退避到期 → `retry_too_early`；被取消任务与过期 attempt 的结束回调无写入并计 `staleIgnored`。
12. **命名**（`outputs[].name`，唯一输出名规范）：标题先按 NFC 归一；`< > : " / \ | ? *`、控制字符（<0x20 与 0x7F）替换为 `_`；去除首尾空白及末尾 ` .`；空主干记 `_`；按 Unicode 码点截断至 `maxStemCodepoints` 并再次去末尾空白/点；Windows 保留名（CON、PRN、AUX、NUL、COM1–9、LPT1–9，大小写不敏感）前加 `_`；加 `.cbz`。与 `existingNames` 或已生成本批名字冲突时，按 `name (2).cbz`、`name (3).cbz`… 顺延，不覆盖旧内容。长度单位为码点，与 Python/Java 两端 `codePointCount` 一致。

## 3 最小示例

### 3.1 一例成功（C02-B-exact-id）

输入：来源 `src-a`、作品 `w-1`、`mode=execute`；目录含前项 `chapterId="A", order=2` 与后项 `chapterId="2", order=2`；显式勾选 `main/2`。

事件：`chapter_opened` 返回同一 `("main","2")` 身份 → 1 页清单（`pb1`、摘要 `dg-b1`、`totalPages=1`）→ `page_verified(pb1, attempt=1, digest=dg-b1)` → `complete(1)`。

人工推导：精确 ID `"2"` 命中后项而不是按 `order=2` 命中 `A`；返回身份一致；1 页完整；发布 1 次、索引 1 次、可见 1。预期 `decision=accept, code=ok, catalogStatus=complete, completeness=complete, chapters=["main/2"], pages=["main/2#1:pb1"], pageRequests=1, publishCount=1, indexActions=["index"], outputs=[{"chapter":"main/2","name":"ch-2.cbz"}], visibleProducts=1`。

### 3.2 一例失败（C02-42-returns-1）

输入：目录含 `p1(order=1)` 与 `p42(order=42)`；勾选 `main/p42`；`chapter_opened` 返回身份为 `main/p1`。

人工推导：返回章节与所选不同 → `chapter_identity_mismatch`，零页请求、零发布；仍保留 `chapters=["main/p42"]` 与输出计划供用户重新确认。预期 `decision=reject, code=chapter_identity_mismatch, pageRequests=0, publishCount=0, outputs=[{"chapter":"main/p42","name":"ch-42.cbz"}]`。

## 4 覆盖索引

必测覆盖编号（缺少任一即失败，独立于样本本身维护）：C01、C01-Z、C02、C02-B、C03、C04、C04-C、C04-Z、C05、C06、C07、C07-B、C08、C09、C10、C11、C12。

| 编号 | 子例 caseId | 关键输入/事件 | 人工推导期望（摘要） |
| --- | --- | --- | --- |
| C01 | C01-preview-no-select | 倒排目录，仅预览点击 `main/c2` | accept，`previewed=main/c2`，零请求零发布 |
| C01 | C01-explicit-order | 显式勾选 `extra/e2`、`main/c2` | 成书顺序按显式，两章独立身份与输出名 |
| C01 | C01-clear-no-autoselect | 先选后 `clear_selection`（plan） | reject/`empty_selection`，不自动补首话 |
| C01 | C01-preview-not-selected-execute | execute 模式只预览不勾选 | reject/`empty_selection`，预览值保留 |
| C01-Z | C01-Z-default-export-order | 再漫画式倒序正篇 3,2,1 番外 2,1，乱序全选 | 默认导出正篇 1,2,3 再番外 1,2 |
| C01-Z | C01-Z-explicit-order | 显式交错选择番外/正篇 | 显式顺序组内组间均优先 |
| C02 | C02-42-returns-1 | 选 42 返回 1 | reject/`chapter_identity_mismatch`，0 请求 0 发布 |
| C02 | C02-source-mismatch / C02-work-mismatch / C02-group-mismatch | 返回来源/作品/分组错误 | 均 reject/`chapter_identity_mismatch` |
| C02 | C02-chapter-missing | `response=null` | reject/`chapter_missing`，0 请求 0 发布 |
| C02-B | C02-B-exact-id | `A(order=2)` 与 `"2"(order=2)`，精确选 `"2"` | accept，命中 `"2"`，1 页发布 1 |
| C02-B | C02-B-wrong-return-a | 精确选 `"2"` 返回 `A` | reject/`chapter_identity_mismatch`，0 请求 |
| C02-B | C02-B-catalog-expired | 目录 `ok=false` | reject/`catalog_unavailable`，0 请求 |
| C02-B | C02-B-missing-return | 精确选 `"2"` 无响应 | reject/`chapter_missing` |
| C03 | C03-reorder-success | 页清单 3,1,2；完成 2,3,1 | 最终按 1,2,3，发布 1 |
| C03 | C03-order-evidence-conflict | `orderHint` 与 `ordinal` 矛盾 | reject/`page_order_conflict`，`completeness=conflict` |
| C03 | C03-order-hint-duplicate | `orderHint` 重复 | reject/`page_order_conflict` |
| C04 | C04-total-12-got-11 | 总数 12 仅 11 页 | reject/`missing_pages`，`completeness=missing_pages`，发布 0 |
| C04 | C04-index-gap | 原索引 1..11,13 | reject/`page_index_gap`，`conflict` |
| C04 | C04-duplicate-page-id | 重复 `pageId`（不同序号） | reject/`duplicate_page`，`conflict` |
| C04 | C04-zero-pages | 空页清单 | reject/`empty_pages`，`completeness=empty` |
| C04 | C04-unknown-total-accepted | 无总数，用户接受，3 页全保留 | accept，`completeness=manifest_only`，发布 1 |
| C04 | C04-unknown-total-unaccepted | 无总数，用户未接受 | reject/`confirmation_required`，0 请求 0 发布 |
| C04 | C04-complete-12 | 总数 12 且 12 页全保留 | accept，`completeness=complete`，发布 1 |
| C04-C | C04-C-truncated-single-chapter | 声明 4001、生成 4000，单话已核实 | `catalogStatus=incomplete`，单话可发布 1，不可称全书成功 |
| C04-C | C04-C-full-book-rejected | 同上但 `scope=book` | reject/`catalog_incomplete` |
| C04-C | C04-C-short-page-remainder | 声明 1200 仅 700（提前短页仍有余量） | reject/`catalog_incomplete` |
| C04-C | C04-C-missing-id-dropped | 3 条含缺 ID 条目，plan 选现存 `c2` | `catalogStatus=incomplete`，选 `c2` 输出 `t2.cbz` |
| C04-C | C04-C-pseudo-match-rejected | 目录无 `c9`，响应回显 `c9` | reject/`chapter_not_in_catalog`，0 请求 |
| C04-Z | C04-Z-hd-hole | 高清清单 有效/空/有效 | reject/`missing_pages`，不混普通清单补页，保留 1、3 页 |
| C04-Z | C04-Z-filtered-manifest-only | 过滤重编号 2 页、无总数、用户接受 | accept，`manifest_only`，发布 1 |
| C04-Z | C04-Z-filtered-unaccepted | 同上未接受 | reject/`confirmation_required` |
| C05 | C05-160-blank-pages | 生成 160 页，第 100/101 页摘要相同（空白），分批校验 | accept，160 页全保留，两张同摘要页都在，发布 1 |
| C05 | C05-cross-chapter-same-name | 正篇/番外同名 `c1` 各 1 页、同名标题 | 页身份含章不冲突；输出 `同名.cbz` 与 `同名 (2).cbz`，发布 2 |
| C06 | C06-404/empty/html/truncated/oversize-retry-ok | 第 8 页分别遭遇对应失败后补页成功 | 仅重取第 8 页（共 11 次请求），修复后发布 1，`refetchPages=[]` |
| C06 | C06-digest-mismatch | 第 8 页补回摘要 `WRONG` | reject/`retry_exhausted`，8 页未保留并列入 `refetchPages`，发布 0 |
| C06 | C06-stale-duplicate-fetch-ignored | 已有效第 1 页在第 8 页重试后又到达 | 按过期忽略 `staleIgnored=1`，发布 1 |
| C07 | C07-reuse-proven-same | 新版本清单页 ID 与摘要均相同 | 复用 0 次新请求，发布 1 |
| C07 | C07-ordinal-new-image | 第 2 页换新 ID 与新摘要，其余相同 | 只重取第 2 页（请求 3+1=4），保留其余，发布 1 |
| C07 | C07-insufficient-evidence | 新清单第 1 页摘要为 `null` | reject/`identity_unclear`，`conflict`，保留清空，发布 0 |
| C07-B | C07-B-catalog-reorder | 包子式目录重排：旧 `order=2` 对应新 `ch-9`，旧 `ch-2` 消失 | reject/`identity_unclear`，不凭序号与页数续用，0 新增请求 |
| C08 | C08-serial-peak-1 | 两任务串行调度 | 峰值 1，写入 2 页 |
| C08 | C08-concurrency-violation | 同源第二任务在首任务未结束时开始 | reject/`concurrency_violation`，峰值 2 |
| C08 | C08-backoff-respected | 限流 `retry_after=300` 后 350 重试 | 峰值 1，写入 1 |
| C08 | C08-retry-too-early | 限流后 200 即重试 | reject/`retry_too_early` |
| C08 | C08-cancel-late-callback | 取消任务 A 后其迟到 `ok` 回调，再跑 B | 迟到写入无，A 计过期 1，写入仅 B |
| C08 | C08-stale-attempt-ignored | attempt=1 结束后重试 attempt=2，迟到 attempt=1 的 `ok` | 过期 1，写入仅 attempt=2 |
| C09 | C09-cancel-retry-stale-complete | 取消重试 attempt1→2，旧 `complete(1)` 后 `complete(2)` | 过期 1，有效页保留，发布 1 |
| C09 | C09-crash-page-write | 写页途中崩溃（2/3 页已保留） | reject/`interrupted`，保留 2 页，发布 0 |
| C09 | C09-crash-page-write-reopen-recover | 写页崩溃后重开补第 3 页并 `complete(2)` | 发布 1，可见 1 |
| C09 | C09-crash-packaging-half-hidden | 打包崩溃 | reject/`interrupted`，保留 3 页，可见 0（半成品不可见） |
| C09 | C09-crash-packaging-reopen-replay | 打包崩溃重开后重放 `complete(1)` | reject/`interrupted`，`staleIgnored=1`，发布 0 |
| C09 | C09-crash-published-reopen-index | 已发布未索引崩溃→重开补索引→重放旧完成→再开 | accept，发布 1，索引 1，可见 1，过期 1 |
| C09 | C09-crash-after-index-reopen-idempotent | 已索引崩溃→重开→重放旧完成 | 幂等：发布 1，索引不重复，可见 1 |
| C10 | C10-reserved-name | 标题 `CON` | `_CON.cbz` |
| C10 | C10-separators | 标题含 `/ \ : * ? " < > \|` | 非法字符全部替换 `_` |
| C10 | C10-parent-path | 标题 `../..\evil` | `.._.._evil.cbz`，不产生路径跳转 |
| C10 | C10-combining | 标题 `e`+组合重音（NFD） | NFC 归一为 `é.cbz` |
| C10 | C10-long-title | 标题 100 个 `a` | 按码点截断 64 → `a×64.cbz` |
| C10 | C10-existing-target | 标题 `main-1`，目标已有 `main-1.cbz` | 自动编号 `main-1 (2).cbz`，不覆盖 |
| C10 | C10-trailing | 标题 `name... ` | 去尾随空白/点 → `name.cbz` |
| C11 | C11-windows-renamed-unindexed | 重开：证据齐全、可见 `ch-1.cbz`、未索引；再次重开已索引 | 索引补 1 次，发布 0，可见 1；二次不重复补写 |
| C11 | C11-android-pending-cleared-unindexed | 同上但 `pending=false` | 只补索引，发布 0，可见 1 |
| C11 | C11-insufficient-evidence-manual | `evidenceComplete=false`，摘要不符 | reject/`manual_review`，不自动补写 |
| C11 | C11-ownership-unproven | `owned=false` | reject/`manual_review` |
| C11 | C11-index-without-visible | 无可见却 `indexed=true` | reject/`manual_review` |
| C12 | C12-download-forbidden | `downloadAllowed=false` | reject/`download_forbidden`，0 请求 |
| C12 | C12-auth-expired | `authorization=expired` | reject/`authorization_required` |
| C12 | C12-old-plugin-version | 插件 `0.9.0` < 最低 `1.0.0` | reject/`version_unsupported` |
| C12 | C12-unknown-required-capability | 必需能力含未知 `future_drm` | reject/`unsupported_requirement` |
| C12 | C12-optional-field-no-escalation | 禁下载 + 未知可选能力 + 哨兵凭据/备注 | 仍 `download_forbidden`，哨兵无输出 |
| C12 | C12-valid-with-optional-unknown | 正常流程 + 未知可选能力 + 哨兵凭据 | accept，发布 1，结果与错误均无哨兵 |

**留给后续的依赖（M01 不执行）。** M05-C 动态目标/旧缓存/取消回空/类型、M05-Z 图片头隔离与慢响应体、M05-X 多来源分阶段失败；三款真实插件再分发许可与整话可用性未确认，M01 仅以合成事件建模。

## 5 两端执行与验证命令

```powershell
$py = '.\.venv\Scripts\python.exe'
# Windows Python 模型与比较器
& $py -B -m unittest -v tests.test_comic_plan_contract
# 纯 JVM 模型与驱动（缺 JDK 返回非零并标受阻）
& $py -B android/tests/check_comic_plan_contract.py
```

**夹具覆盖入口（仅本地实验）**：两端都支持 `LUMA_COMIC_PLAN_FIXTURE=<仓库 .tmp 下副本路径>`，可在不改仓库原件的前提下复跑被破坏的预期。路径若不在 `.tmp` 内会被拒绝（`override_outside_tmp`）。仓库原件始终以第 1 节 SHA-256 校验。

**反例与失败实证（本轮已执行，详见 M01-REVIEW）**：

1. 复制样本到 `.tmp/m01/.../tamper/`，仅改 `C02-B-exact-id.expected.publishCount` 由 1 为 0，结构合法：Python 报 `case=C02-B-exact-id ... field=publishCount error=mismatch`（退出 1），JVM 报 `case=C02-B-exact-id index=-1 field=publishCount error=mismatch`（退出 1），均属结果不匹配而非加载失败。
2. 改 `C02-B-exact-id` 返回章 ID 为 `A`：两端均 `decision error=mismatch`（决策变化被检出）。
3. 漏一页（`C04-complete-12` 批量结束序号 12→11）：两端均 `decision error=mismatch`。
4. 注入过期 attempt（`C08-stale-attempt-ignored` 正常结束 attempt 2→1）：两端均 `staleIgnored error=mismatch`。
5. 删除必测覆盖 `C02-B`：Python 覆盖断言失败，JVM 报 `field=coverage error=missing_case`。
6. 重复 `caseId`：两端在容器校验阶段以 `duplicate_id` 非零失败。
7. 伪造 JVM 输出（缺输出、重复输出、多出输出、截断、尾随垃圾、非法 UTF-8、缺主类、进程非零）：驱动规则逐项以非零退出并报告类别。
8. 回到原始样本：SHA-256 与本节一致，两端复跑全部通过。

**未由本契约验证**：真实网络/站点、真实图片解码与像素检查落盘、系统强停、真机、真实来源授权与下载许可、性能、发布流程。M01 仅为「模型离线通过」。
