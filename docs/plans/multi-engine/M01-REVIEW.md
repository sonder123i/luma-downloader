# M01 独立联合复核与交接记录

[返回多引擎总览](README.md) · [M01 提示词](M01-START.md) · [契约样本字段表](../../../tests/fixtures/contracts/comic-plan-v1.md) · [当前状态](../../NEXT.md)

**结论：A / B / C / D 四项均为「离线通过」。** 本记录只证明合成契约样本在 Windows Python 与纯 JVM 两端分别算出与人工预期严格一致的结果，属于「模型离线通过」；真实下载器接入、网络、图片解码、落盘、发布、真机与真实来源均未验证。本轮止于 M01，未进入 M02。

## 1 结论与范围

| 步骤 | 状态 | 实际产物 |
| --- | --- | --- |
| A 合成契约 | 离线通过 | `tests/fixtures/contracts/comic-plan-v1.json`（77 例，220,289 B）、`tests/fixtures/contracts/comic-plan-v1.md`（字段表与覆盖索引） |
| B Windows Python | 离线通过 | `tests/test_comic_plan_contract.py`：严格容器校验、纯函数决策模型、逐字段比较器、反例与脱敏断言 |
| C Android 纯 JVM | 离线通过 | `android/tests/ComicPlanContract.java`（独立 Java 模型）、`android/tests/check_comic_plan_contract.py`（容器/传输/JDK/编译/调用/严比与注入证伪） |
| D 独立联合复核 | 离线通过 | 本记录；`docs/NEXT.md` 更新；`docs/plans/engineering-audit/windows-test-inventory.json` 仅机械新增 1 个 `neither` 模块 |

- **开工 HEAD**：`7349831460df991b769a8d0bcbab0643299b51ed`（工作树含大量既有未提交及未跟踪文件，未重置、未清理、未暂存、未提交、未推送）。
- **本次写集**：
  - 新增：`tests/fixtures/contracts/comic-plan-v1.json`、`tests/fixtures/contracts/comic-plan-v1.md`、`tests/test_comic_plan_contract.py`、`android/tests/ComicPlanContract.java`、`android/tests/check_comic_plan_contract.py`、`docs/plans/multi-engine/M01-REVIEW.md`；
  - 更新：`docs/NEXT.md`（本方向状态）、`docs/plans/engineering-audit/windows-test-inventory.json`（按提示词只读预览确认后再写，仅 `modules`、`neither` 各 +1 及列表新增本模块）。
  - 临时材料只在 `.tmp/m01/20261224-m01/`（生成脚本、覆盖表草稿、篡改副本、命令输出快照、开工/收工状态清单）。
- **既有改动的保留**：未修改任何业务代码、旧测试、旧夹具、CI、脚本、锁文件、签名、版本、安装或用户数据。`tests/fixtures/contracts/share-routing-v1.json` 等旧文件未动。
- **并行冲突记录**：收工快照相较开工新增了与本任务无关的 `M AGENTS.md` 与 `?? docs/plans/ANDROID-A12-START.md`，归属为另一并行工作，本批未触碰、未纳入本批结论；`docs/NEXT.md` 会保留对方所需入口并注明 A12 提示词。
- **复用位置**：
  - 夹具方式复用分享路由的版本化单文件与逐字段比较、故意破坏期望、错误脱敏；未改旧协议。
  - JVM 驱动复用 `android/tests/check_share_routing_contract.py` 的 `resolve_jdk`、`_child_env`、`share._compile` 同型编译流程；因原驱动绑定 `ShareParser.java` 与特定输出格式，漫画侧写小型专用解码与比较，不整文件复制、不为抽公共层改旧文件。
  - 语义参考既有发布与恢复保护（`link_downloader/queue_publish.py`、`android/src/app/link/mobile/Publication.java`）：单写者、代次、正式文件与索引核对、重名不覆盖；测试模型不调用任何真实发布器，也不被生产代码依赖。
- **协议选择**：
  - 顶层 `version=1`、`contract="comic-plan-v1"`、`cases[]`；每例 `caseId`、`coverage`、`intent`、`input`、`events`、`expected`。
  - `input` 只表达事实（来源/作品/权限/模式/限额/输出），`events` 表达观测（目录、选择、章节响应、页清单、传输、取消、崩溃、重开、虚拟时钟调度）；`expected` 为 18 字段结果白名单。
  - 身份：来源 `source.id+version+contract`，章节逻辑键 `chapterId`（保留前导零的字符串，`"2"` ≠ `A`），页身份 `(group, chapter, pageId)`，组合键 `组/章`、`组/章#序号:页标识`。
  - 大样本用 `page_generation` / `chapterGeneration` 紧凑描述，期望在生成器中按同一字面规则展开后固化进 JSON。
  - 错误优先级：预检（禁下载→授权→版本→未知必需能力）→ 目录可用性与完整性 → 选择身份 → 章节响应身份 → 页清单冲突 → 完整性/确认 → 复用与重取 → 重试耗尽 → 中断/人工复核 → 调度并发与退避。
  - 可持久化白名单：结果行仅 18 字段；不含 URL、请求头、凭据、绝对路径或原始响应。
  - 未定义歧义处做了小而明确的选择并在 `comic-plan-v1.md` 字段表写明理由与实例（如整章保留在证据不足时清空、`retry_exhausted` 以总尝试数 > `maxRetries` 判定、权限预检失败不解析目录/选择）。
- **可回退范围**：仅删除本次新增的 6 个文件，并从 `windows-test-inventory.json` 撤销上述 1 行及两个计数、将 `docs/NEXT.md` 恢复为开工内容即可；未执行任何清理命令。

## 2 证据表

- 样本版本：`comic-plan-v1` v1，77 例（`reject` 38、`accept` 39）
- 样本 SHA-256：`f2a2ab4cc8374a366b9055ef1ffcb6b8d64cda7e664eda285d4d545160488baf`（`Get-FileHash -Algorithm SHA256` 与 `hashlib` 一致）
- 解释器：`.venv\Scripts\python.exe` = Python 3.12.16；JDK：Temurin OpenJDK `21.0.12.1`（`javac 21`，驱动 `jdk_major=21`）
- 收工复跑（自仓库根，逐条记录退出码/用时）：

| 命令 | 退出码 | 用时 | 实际计数 |
| --- | --- | --- | --- |
| `Get-FileHash` / `sha256sum` 样本 | 0 | 0.14 s | SHA-256 如上 |
| `python -B -m unittest -v tests.test_share_routing_contract` | 0 | 0.28 s | Ran 4 tests OK（旧基线复跑） |
| `python -B android/tests/check_share_routing_contract.py` | 0 | 3.79 s | `cases=15 java_cases=30 negative_runs=3 validation_negatives=7 jdk_major=21`（旧基线复跑） |
| `python -B -m unittest -v tests.test_comic_plan_contract` | 0 | 0.33 s | Ran 12 tests OK；`cases=77 model_real=77 input_validation=22 mutation_checks=87 total_checks=77 skipped=0` |
| `python -B android/tests/check_comic_plan_contract.py` | 0 | 2.51 s | `cases=77 java_cases=77 tamper_negatives=4 stale_injection=1 output_injections=9 validation_negatives=17 jdk_major=21` |
| `python -B -m unittest tests.test_windows_gates.WindowsGates.test_inventory_detects_drift_without_importing_tests` | 0 | 0.51 s | 通过（隔离目录临时报告） |
| `python -B scripts/windows_test_inventory.py --check` | 0 | 0.14 s | `{"modules": 207, "ci": 31, "release": 16, "neither": 175}` |
| `python -B scripts/scan_leaks.py` | 0 | 0.59 s | `scan_leaks: 0 issues` |
| `workspace_audit.ps1`（Git Bash 调用 powershell） | 0 | — | 146 documents checked, 0 issues（build/dist/.tmp 等统计为现状） |
| `git diff --check` | 0 | — | 仅既有文件 LF→CRLF 提示，无空白错误 |

**清单处理**：开工 `--check` 返回 0（206/31/16/174）。按提示词只读预览得到 `Only the M01 test module is new and outside suites`（退出 0）后写入；写入后复核差异仅为 `counts.modules 206→207`、`counts.neither 174→175`、`neither` 列表按字母序新增 `tests/test_comic_plan_contract.py`，五个组列表未变。清单更新只是统计登记，**不表示该模块已接入 CI 或门禁**。

### 覆盖结果（编号｜关键输入｜期望｜Python 实际｜Java 实际｜结论）

每例均以完整 18 字段严格比较，以下为代表性摘要；77 例中 38 例为业务拒绝且均到达决策模型，无「模型未执行/跳过」项。

| 编号 | 关键输入 | 期望 | Python 实际 | Java 实际 | 结论 |
| --- | --- | --- | --- | --- | --- |
| C01 | 倒排目录，仅预览/显式/清空 | 预览不勾选；显式选序；清空拒 `empty_selection` | 4 子例全匹配 | 4 子例全匹配 | 通过 |
| C01-Z | 再漫画式正篇 3,2,1 番外 2,1 | 默认正篇 1,2,3 再番外 1,2；显式优先 | 2 子例匹配 | 2 子例匹配 | 通过 |
| C02 | 选 42 返回 1；来源/作品/分组错；缺失 | 拒 `chapter_identity_mismatch`/`chapter_missing`，0 请求 0 发布 | 5 子例匹配 | 5 子例匹配 | 通过 |
| C02-B | `A(order=2)` 与 `"2"(order=2)`；错返 A；目录失效；缺失 | 精确选 `"2"` 成功；错返/失效/缺失拒绝 | 4 子例匹配 | 4 子例匹配 | 通过 |
| C03 | 页清单 3,1,2、完成 2,3,1；两种证据冲突 | 最终 1,2,3；冲突 `page_order_conflict` | 3 子例匹配 | 3 子例匹配 | 通过 |
| C04 | 12 缺 1；索引断档；重复 ID；0 页；未知总数；完整 12 | 缺页/冲突/仅清单覆盖区分；完整可发布 | 7 子例匹配 | 7 子例匹配 | 通过 |
| C04-C | 4001 声明仅 4000；短页余量；缺 ID；伪匹配 | 目录不完整；单话可保留选择；伪匹配不取图 | 5 子例匹配 | 5 子例匹配 | 通过 |
| C04-Z | 高清 有效/空/有效；过滤重编号 2 页 | 前者 `missing_pages` 不混画质；后者仅 `manifest_only` | 3 子例匹配 | 3 子例匹配 | 通过 |
| C05 | 160 页含两张同摘要空白页；跨章同名 | 160 页全保留、两空白页都在；同名不覆盖 | 2 子例匹配 | 2 子例匹配 | 通过 |
| C06 | 第 8 页 404/空/HTML/截断/超限 + 补页；摘要不符；重复有效页 | 只重取第 8 页（11 请求）；不符耗尽；重复按过期 | 7 子例匹配 | 7 子例匹配 | 通过 |
| C07 | 地址过期后内容相同/换图/证据不足；包子式目录重排 | 有证据复用；只重取换图页；不足 `identity_unclear`；重排不续用 | 4 子例匹配 | 4 子例匹配 | 通过 |
| C08 | 两任务串行/超并发/退避/过早重试/取消迟到/旧 attempt | 峰值 1；违规 `concurrency_violation`；退避；过期无写入 | 6 子例匹配 | 6 子例匹配 | 通过 |
| C09 | 取消重试旧完成；写页/打包崩溃；重开重放；已发布未索引；已索引 | 有效页保留、半成品不可见、幂等不重复发布 | 7 子例匹配 | 7 子例匹配 | 通过 |
| C10 | 保留名/分隔符/父路径/组合字符/超长/同名目标/尾随 | 规范化与码点截断一致，自动编号不覆盖 | 7 子例匹配 | 7 子例匹配 | 通过 |
| C11 | Windows 已改名未索引；Android pending 清未索引；证据不足/归属不符/无可见 | 只补索引新增发布 0；二次重启不重复；不足转人工 | 5 子例匹配 | 5 子例匹配 | 通过 |
| C12 | 禁下载/授权失效/旧版本/未知关键字段/未知可选/假凭据哨兵 | 预检拒绝或正常流程；哨兵不入 stdout/stderr/结果/错误 | 6 子例匹配 | 6 子例匹配 | 通过 |

**复用既有语义的核对**：`C09`/`C11` 的「发布后索引前中断→只补索引、不重复发布」与 `android/src/app/link/mobile/Publication.java` 的 `finish/recover`、`link_downloader/queue_publish.py` 的 pending/identity/不覆盖语义方向一致；但 M01 只建模，未调用这些生产代码。

**负例与独立证伪（实跑记录）**：

| 实验 | Python 结果 | JVM 结果 | 性质 |
| --- | --- | --- | --- |
| 临时副本仅改 `C02-B-exact-id.expected.publishCount` 1→0（结构合法，经 `LUMA_COMIC_PLAN_FIXTURE` 指向 `.tmp` 副本） | 退出 1，`case=C02-B-exact-id ... field=publishCount error=mismatch` | 退出 1，`case=C02-B-exact-id index=-1 field=publishCount error=mismatch` | 结果不匹配，非加载/摘要失败 |
| 改 `C02-B-exact-id` 返回章 ID 为 `A` | 退出 1，`field=decision error=mismatch` | 退出 1，`field=decision error=mismatch` | 决策真实变化 |
| 漏一页（`C04-complete-12` 批量结束 12→11） | 退出 1，`field=decision error=mismatch` | 退出 1，`field=decision error=mismatch` | 决策真实变化 |
| 注入过期 attempt（`C08-stale-attempt-ignored` 正常结束 attempt 2→1） | 退出 1，`field=staleIgnored error=mismatch` | 退出 1，`field=staleIgnored error=mismatch` | 过期 attempt 不被接受 |
| 删除必测覆盖 `C02-B` | 退出 1，`Lists differ: ['C02-B'] != []` | 退出 1，`field=coverage error=missing_case` | 覆盖索引独立检出 |
| 复制 `caseId` | 退出 1，`field=caseId error=duplicate_id`（容器校验，12 个测试显式失败） | 退出 1，`field=caseId error=duplicate_id` | 坏夹具分类 |
| JVM 输出注入（缺输出、重复 tag、多出 tag、截断帧、尾随垃圾、非法 UTF-8、缺主类、进程非零） | — | 驱动内 9 项 `output_injections` 全部非零拒绝 | 执行器故障分类 |
| 回到原始样本 | 退出 0，77/77 | 退出 0，77/77 | 恢复后一致 |

注：`LUMA_COMIC_PLAN_FIXTURE` 只允许指向仓库 `.tmp` 下的副本（越界即 `override_outside_tmp`），仓库原件始终以 SHA-256 验证，实验未覆盖原件。

**人工独立推导（D）**：复核前先手工推导 7 例（C04 12 缺 1 → `missing_pages` 0 发布；C03 乱序完成 → 1,2,3；C05 160 页含两张同摘要空白页 → 全保留发布 1；C08 取消后迟到回调 → 峰值 1、过期 1、仅 B 写入；C09 已发布未索引重开 → 发布 1/索引 1/可见 1/过期 1；C11 改名未索引 → 发布 0/索引 1/可见 1；C02 选 42 返 1 → 0 请求 0 发布），再对照两端实际值全部相符。另验证改写 `caseId`/`coverage`/`intent` 不改变任何结果（元数据不参与决策）。

## 3 未验证与阻塞

- **CI/门禁状态**：`tests/test_comic_plan_contract.py` 仅登记在 Windows 测试清单的 `neither`，未接入 `gate.py` 或 CI 分组；`android/tests/check_comic_plan_contract.py` 未接入 Android JVM 工作流。两者需由主控另批安排，不能宣称 CI 已覆盖。
- **缺少环境时的行为**：无 JDK（或 `javac`/`java` 主版本不一致）时 JVM 驱动打印 `BLOCKED comic-plan-contract v1: jdk=unavailable` 并返回 2，不会用 Python 代跑或记为通过；本机 JDK 21 可用，因此该分支未在缺 JDK 的真实环境复现。
- **未由 M01 验证**：真实网络/漫画站点/账号/授权与下载许可；真实图片字节、解码、像素与尺寸检查；磁盘落盘、临时目录、符号链接/联接点、跨卷与空间不足；系统强停与真实崩溃窗口；Android 真机/模拟器与 MediaStore/内容 URI；性能、内存与耗时；真实插件或 Breeze 兼容；安装包、签名、发布和远端工作流。
- **待处理风险**：`comic-plan-v1.json` 为 220 KB、77 例，后续新增子例需同步覆盖索引与 SHA-256；当前只有「模型离线通过」，M02 接入生产组件时必须复用本批样本并新增生产入口测试，不能把测试模型当业务依赖。
- **范围外依赖**：无阻塞性范围外依赖。并行出现的 `docs/plans/ANDROID-A12-START.md` 与 `AGENTS.md` 改动不属于本批，未纳入验证。

## 4 下一轮入口

**M01 已通过，但仓库现场新增了优先安排。** `docs/plans/ANDROID-A12-START.md`（由并行工作新增，本批未改）要求「M01 后暂停漫画线，优先安卓版首发，先做 Android A12 现状盘点与可用环境验收，不改包版本、不开发漫画/aria2/A13 业务补丁」。主控如执行该文档，应先按该提示词独立复核本 M01 记录，再转入 A12；不要把本记录当作 A12 已验收。若主控确认恢复漫画线，则用下方 M02 入口。

### 可直接发给下一个 AI 的 M02 提示词（本地图片目录 → 逐话 CBZ）

> 你接手微光下载器（`E:\link`）的 **M02 Windows 本地成书**。先读根 `AGENTS.md`、`docs/NEXT.md`、`docs/DEVELOPMENT-RULES.md`、`docs/plans/multi-engine/ROADMAP.md` 第 1–3 节、`docs/plans/multi-engine/M01-REVIEW.md` 和 `tests/fixtures/contracts/comic-plan-v1.md`（只读，勿改）。保留本机全部未提交/未跟踪文件，不重置、不清理、不暂存、不提交、不推送。M01 已离线通过；本批只新增 `link_downloader/comics/`（本地输入、选章预览、自然页序、逐话 CBZ 与发布冲突处理）及对应单测，不改旧队列、旧测试、CI、旧夹具或 `tests/fixtures/contracts/comic-plan-v1.json`。首条失败测试必须覆盖：① 1、2、10 页自然页序（不是字典序）；② 两张同摘要空白页（或同内容页）都保留、按摘要不删页；③ 目标重名不覆盖旧文件（按 `name (2).cbz` 顺延）；④ 取消/中断后不留可见半成品，保留已完成有效页；⑤ 复用 M01 样本中的 C05/C09/C10 期望，并新增生产入口测试，不把测试模型当业务依赖。不联网、不碰真实漫画站、不引入新依赖。最短运行命令：`.\\.venv\\Scripts\\python.exe -B -m unittest tests.test_comic_book_m02`（按实际文件名替换）与既有 `python -B -m unittest tests.test_comic_plan_contract`、`python -B -m unittest tests.test_share_routing_contract`。验收：离线测试通过、审计/泄漏扫描无新增问题、不改变既有入口。Breeze 实际导入另验，未验前只标实验。完成后更新 `docs/plans/multi-engine/M02-REVIEW.md` 与 `docs/NEXT.md`（≤15 行）。

M03（EPUB）、M04（Android 本地成书）、M05（受限宿主实验）可按路线图独立排期，E01 单列；M06 真实源需先确认授权和网络边界，M07 再串行接 UI 与旧队列。

## 5 唯一当前入口

由 `docs/NEXT.md` 维护本方向状态并链接本记录；不重复维护第二份矛盾现状。本记录不改写历史来源调研与原任务说明。
