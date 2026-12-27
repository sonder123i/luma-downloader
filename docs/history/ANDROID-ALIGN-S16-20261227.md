# ANDROID-ALIGN-S16-20261227 · S16 漫画章节完整性、缺页检测与整书只补缺页计划

- 计划：[S16](../plans/android-alignment/S16.md)（S16-1 目录/版本与禁用外部托管、S16-2 整书导出、S16-3 整书中断恢复缺页不报完整/补下不改已完成章）。
- 源码基线：当前工作树（2026-12-27）。本轮只新建 4 个文件，未修改任何现有代码、真实 CBZ/用户目录或既有报告。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`；无新增 APK。
- 结论边界：受任务约束未执行 `java`/`javac`，纯内存模型与断言状态为**开发中（代码已写，待主对话串行 JVM 复跑）**；不涉及网络、真实漫画文件或真机。

## 验收表（README 七列格式）

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S16-2 离线章节页完整性/序号缺口 | 10 页期望（非连续/排序按 index）、本地 8 页缺第 4、7 页；`PageExpect`/`PageLocal` 输入校验 | 预期缺页进入 `neverDownloadedIndices=[4,7]`、`missingIndices=toRefetchIndices=[4,7]`、`complete=false`、`receiptEligible=false`；补齐 10 页后 `complete=true` 可出整章回执；输入页 `-1` 未知大小降级 warning；空期望页 `complete=false` 且原因“章节期望页为空，不能视为完整成书”。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/ComicIntegrityPlan.java`；`android/tests/S16ComicIntegrityChecks.java` 第 1、4、5 节；`android/tests/check_s16_comic_integrity.py` | 对齐 S16-2 页序/完整性离线逻辑；不涉及 CBZ/EPUB 写出；未做竞品对测 | 主对话串行运行 `check_s16_comic_integrity.py` |
| S16-2/S16-3 损坏页只重取与额外残留只计数 | 第 2 页长度不符 + 第 5 页 SHA 不符；本地额外 2 个未知序号残留文件 | 预期损坏页准确归入 `corruptOrMismatchedIndices=[2,5]` 且仅这两页进入重取，健康第 1/3 页不重下；额外残留 `extraUnknownFilesCount=2` 但 `complete=true`，仅 warning 提醒“不会自动删除”，不产生删除/补下动作。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S16ComicIntegrityChecks` 第 2～3 节；`ComicIntegrityPlan.audit` | 对齐“禁止按目录差集删除”，只计数额外残留 | 主对话串行复跑 |
| S16-3 整书恢复：回执失真不盲信、已完成章不改 | A 章有效回执且本地完整、B 章有回执但本地丢第 2/5 页、C 章无本地文件 | 预期 A 进 `skipWholeChapters`；B 进 `receiptMismatchChapters` 不跳过，只进 `partialRefetchPages[B]=[2,5]`；C 进 `wholeChaptersToDownload`；`totalRefetchPages = 2 + 4 = 6`；摘要“共 3 章：整章可跳过 1 章，整章补下 1 章，局部补页 2 页”。模拟补齐 + 有效回执后全部跳过、摘要/总补页 0；输入顺序固定、重复 chapterKey 拒绝。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S16ComicIntegrityChecks` 第 6～7 节；`ComicIntegrityPlan.planBook` | 对齐 S16-3“缺页不报完整，补下不改已完成章” | 主对话串行复跑；真机/真实书另测 |
| S16-1 离线页身份模型与输入边界 | `PageExpect.pageId` 非空稳定标识、页 index 1-based、重复 index 拒绝、负长度/非法 expectedBytes 拒绝 | 预期纯模型只接受合法页身份/序号；重复期望页序号与非法页参数抛 `IllegalArgumentException`，不进入审计结果；`ChapterInput` 持有不可变副本。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S16ComicIntegrityChecks` 第 7 节 | 仅页身份/序号离线模型；未验证 167 话目录所选 ID/外部托管禁选 | 主对话串行复跑；S16-1 真实目录待接 `ComicMangaDex` 数据 |
| S16-1/2/3 真实导成书与真机恢复 | 真实 10 章书导出 CBZ/EPUB/合卷 EPUB、阅读器核对页序/目录/尾页；真机授权整书中断恢复与旧重试任务 | 预期阅读器可核对页序/目录/左右翻页/尾页；真机缺页不报完整、补下不改已完成章。实际：未开始（本模块不触碰真实 CBZ/用户文件，仅离线逻辑） | 未开始（待主对话真机验证） | 待主对话接入 `ComicArchive`/`ComicStore` 后记录真机证据 | 未取证竞品 | 主对话接线后在授权设备复测 |

## 模型与状态规则

- `PageExpect`：`index` 1-based >0、`pageId` 非空、`expectedBytes` >0 或 `-1` 未知；为支持摘要损坏核对，额外提供可选第 4 字段 `expectedSha256HexOrNull`（3 参构造默认 null；本类不强制 64 位校验，仅去空白小写比较）。
- `PageLocal`：`index` >0、`byteLength` >=0（缺失可 0）、`present`、可选 `sha256HexOrNull`。
- `ChapterAudit` 判定（`ComicIntegrityPlan.audit`）：
  - 期望页按 `index` 升序（拒绝重复 index，不要求连续）；本地记录按 index 匹配。
  - 有效页 `presentValidCount`：`present=true`、序号在期望集合、`byteLength>0`、`expectedBytes>0` 时长度相等、且 expectedSha 与 localSha **双方均非空**时相等。
  - `neverDownloadedIndices`：本地无记录或 `present=false`；`corruptOrMismatchedIndices`：`present=true` 但 `byteLength<=0`、与已知 `expectedBytes` 不等或双方 SHA 不等。
  - `missingIndices` 与 `toRefetchIndices` 均为两者按升序合并的需重取页列表；已存在且有效页绝不进入重取。
  - `extraUnknownFilesCount`：`local` 中 index 不在期望集合的记录数，只计数 + warning（“仅计数提醒，不会自动删除”），不影响 `complete`，无删除动作。
  - `complete = expectedCount > 0 && neverDownloadedIndices.isEmpty() && corruptOrMismatchedIndices.isEmpty()`；`receiptEligible == complete`；空期望页永远 `complete=false` 且 `reason="章节期望页为空，不能视为完整成书"`。
  - `expectedBytes=-1` 时对有效页给出“预期大小未知…核验降级”warning；expectedSha 有而本地 sha 无时提示仅长度核验，不误判损坏。
- `BookFillPlan` 判定（`ComicIntegrityPlan.planBook(workId, chapters, trustedChapterKeysWithValidReceipts)`）：
  - 输出/审计列表严格保持输入章节顺序；重复 `chapterKey` 抛 `IllegalArgumentException`。
  - `chapterKey` 在可信回执集合且 `audit.complete()` → `skipWholeChapters`（整章不重下）。
  - 可信回执但 `audit.complete()==false` → `receiptMismatchChapters`，**绝不跳过**，按实际缺失/损坏页补下。
  - 需要补页（非跳过）且 `presentValidCount==0` → `wholeChaptersToDownload`；`presentValidCount>0` 且需补页 → `partialRefetchPages[chapterKey]=toRefetchIndices`。
  - `totalRefetchPages()` = 所有未跳过章节需重取页数（含整章补下的全部页 + 局部补页）；`summaryText()` = `共 X 章：整章可跳过 A 章，整章补下 B 章，局部补页 C 页`（C 为局部补页页数，不含整章页数）。

## 变更文件清单（全部新建，未修改现有文件）

- `android/src/app/link/mobile/ComicIntegrityPlan.java`：纯 JDK `PageExpect`、`PageLocal`、`ChapterAudit`、`ChapterInput`、`BookFillPlan`、`audit(...)`、`planBook(...)`；无 IO/删除/Android/JSON 依赖。
- `android/tests/S16ComicIntegrityChecks.java`：离线 JVM 断言，覆盖缺页、补齐、长度/SHA 损坏只重取、额外残留只计数、空章节、未知大小降级、整书跳过/回执失真/整章补下/模拟补齐/逆序输入稳定与参数边界。
- `android/tests/check_s16_comic_integrity.py`：独立检查脚本（`JAVA_HOME`/`shutil.which`/`D:/jdk21/bin` 回退；`javac -J-Xmx256m`、`java -Xmx256m -ea`；各 `timeout=60`；临时目录位于 `.tmp` 自动清理）。
- `docs/history/ANDROID-ALIGN-S16-20261227.md`：本报告。

未触碰 `ComicPlan.java`、`ComicArchive.java`、`ComicStore.java`、`ComicMangaDex.java` 等现有文件或真实 CBZ/CBZ 目录。

## 公开 API 签名与规则

入口类 `app.link.mobile.ComicIntegrityPlan`：

- `PageExpect(int index, String pageId, long expectedBytes, String expectedSha256HexOrNull)`（另有 3 参构造默认 null）
- `PageLocal(int index, boolean present, long byteLength, String sha256HexOrNull)`（另有 3 参构造默认 null）
- `ChapterAudit(String chapterKey, int expectedCount, int presentValidCount, List<Integer> missingIndices, List<Integer> toRefetchIndices, List<Integer> neverDownloadedIndices, List<Integer> corruptOrMismatchedIndices, int extraUnknownFilesCount, boolean complete, boolean receiptEligible, List<String> warnings, String reason)`
- `ChapterInput(String chapterKey, List<PageExpect> expected, List<PageLocal> local)`；`audit()`
- `static ChapterAudit audit(String chapterKey, List<PageExpect> expectedPages, List<PageLocal> localPages)`
- `BookFillPlan(String workId, List<String> skipWholeChapters, List<String> wholeChaptersToDownload, Map<String, List<Integer>> partialRefetchPages, List<String> receiptMismatchChapters, List<ChapterAudit> audits, int totalRefetchPages)`；`summaryText()`、`auditFor(chapterKey)`
- `static BookFillPlan planBook(String workId, List<ChapterInput> chapters, Set<String> trustedChapterKeysWithValidReceipts)`

所有返回列表/映射为不可变副本；不执行任何文件删除或网络请求。

## 测试命令与结果

- 命令（仓库根目录，主对话串行执行）：
  - `.venv/Scripts/python.exe android/tests/check_s16_comic_integrity.py`（或 `python android/tests/check_s16_comic_integrity.py`）
- 脚本只编译 `ComicIntegrityPlan.java` + `S16ComicIntegrityChecks.java`；成功输出 `PASS <n> S16ComicIntegrityChecks` 与 `PASS S16 offline comic integrity and book fill-plan checks`。
- 实际结果：**未运行**（任务禁止执行 `java`/`javac`）。已静态自查：仅 `java.*` import；括号/字符串定界平衡；检查脚本 Python AST 语法通过；断言逐条计数。

## 主对话接线建议（只读了解 `ComicPlan`，未修改）

- 现状：`ComicPlan.Chapter.key()` 使用 `groupId + "/" + chapterId`（显示标题不用于身份），`ComicPlan.Page` 有 `pageId`/`ordinal`/`filePath`/`size`/`sha256`；`ComicArchive`/`ComicStore` 负责实际打包与存储。本模块不引用这些类，接线时只需上层转换：
  1. 章节期望页用 `ChapterInput.chapterKey = chapter.key()`；`PageExpect.index = page.ordinal`、`pageId = page.pageId`、`expectedBytes = page.size > 0 ? page.size : -1`，如已有期望摘要则放入第 4 参。
  2. 扫描实际暂存/输出页构造 `PageLocal`（按 ordinal；不存在 `present=false, byteLength=0`；存在填实际字节与可选 sha）；额外未知序号文件只进入 `extraUnknownFilesCount` warning，不交给 `ComicArchive` 删除。
  3. 已有章节回执集合作为 `trustedChapterKeysWithValidReceipts` 传入 `planBook`；回执声称完成但 `audit.complete()==false` 的章节会进 `receiptMismatchChapters`，不要用它跳过下载；`skipWholeChapters` 不重下/不重新打包，`partialRefetchPages` 只补列出的页，`wholeChaptersToDownload` 重新下载整章，`totalRefetchPages()` 可用于进度总数。
  4. 只有 `audit.receiptEligible()==true` 才允许在 `ComicStore`/成书回执中记录该章 complete；待所有章节完成后才可合卷输出。真实 CBZ/EPUB、真机中断恢复和目录多版本/外部托管禁选由主对话后续在 `ComicArchive`/`ComicStore`/`ComicMangaDex` 接线并单独验收。

## 已知风险与回退

- 风险：未实际运行 `javac`，可能存在编译细节或断言差异；主对话运行 `check_s16_comic_integrity.py` 后确认。
- 风险：为支持“第 5 页 sha 不符”测试，`PageExpect` 在任务列出的三字段之外增加了可选 `expectedSha256HexOrNull`（3 参构造保持兼容）；若上层仅有 pageId/expectedBytes 可不传该字段，此时只按存在/长度核验。
- 风险：`partialRefetchPages` 仅含“有部分有效页可复用”的章节，整章无有效页的页数计入 `wholeChaptersToDownload`，`totalRefetchPages()` 包含整章页数但 `summaryText()` 的“局部补页”仅统计部分页；主对话进度展示需按两列表分别处理。
- 回退：本轮只新增 4 个文件，删除这 4 个新增文件即可完全回退，不影响现有漫画解析、打包或用户数据。
