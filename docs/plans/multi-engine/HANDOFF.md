# 换 AI 开发交接 · 微光下载器

> **当前阶段（2026-12-25 更新）**：M01 已完成并通过独立复核；本轮已完成 M02–M07 的实现与离线/阅读器/Windows 公网验收。最新结论、剩余未验范围与授权申请清单以 [M02–M07 验收报告](M02-M07-REPORT.md) 和 [docs/NEXT.md](../../NEXT.md) 为准。本文件下方关于“先做 M01、不修改业务代码”的内容为早期阶段历史约束，仅供追溯，不再作为当前实施限制。

**要开始 M01 开发，直接复制 [M01 完整开工提示词](M01-START.md) 全文。** 本页保留项目背景和分工摘要。具体写入范围、Windows 清单预览、反例和复核交接以完整提示词为准。

## 复制给新会话

> 你接手微光下载器，工作目录 E:\link，使用 PowerShell 和项目 .venv。先读 AGENTS.md、docs/NEXT.md、docs/DEVELOPMENT-RULES.md 和 docs/plans/multi-engine/HANDOFF.md。保留本机所有未提交及未跟踪文件。若我只要求交接或计划，读完只回报状态。若我让你开工，执行 docs/plans/multi-engine/M01-START.md 全文，先核对进度，默认单人依次执行 M01-A、B、C 和联合复核。只做离线契约和测试，遇到已完成的步骤先复验再续做。不要重新调研全部上游，不改业务、发布和 CI，不推送，不运行外部插件。每次用中文简短报告真实结果、未验项和下次入口。用户的新指令优先。

## 接手先排除丢工作风险

在本机直接打开原目录。交接基线为 main@7349831460df991b769a8d0bcbab0643299b51ed 加工作树。写交接前有 25 个已修改文件、138 个未跟踪文件，包含构建、Android 可靠性、工作流、测试和调研。这个数量仅供辨认。只克隆 main、只看 git diff 或直接新建基于 HEAD 的工作树都会遗漏内容。不要清理、覆盖、暂存全部文件或自动同步云端。若换了机器，先确认拿到了这些本地改动，缺失就明确报告。

```powershell
Set-Location -LiteralPath 'E:\link'
git rev-parse HEAD
git status --short --branch --untracked-files=all
git diff --cached --stat
Test-Path .\.venv\Scripts\python.exe
Test-Path .\android\tests\check_share_routing_contract.py
Test-Path .\docs\plans\multi-engine\ROADMAP.md
Test-Path .\tests\fixtures\contracts\comic-plan-v1.json
```

前三个路径检查预期为真。最后一个在交接时为假，若已存在，先检查版本、测试和交接结果，避免覆盖。记录开工前的文件清单，若需改既有文件，另存该文件改前副本到本批独立 .tmp 目录，仅用于本地对照。不要复制用户配置或秘密。收工对照开工时内容，未跟踪文件也须逐项查。

## 哪些留着，哪些还没做

- 最新状态只维护在 [NEXT](../../NEXT.md)。Windows v0.1.0 已发布，交接时 Android 已到 A11。首发选官网或 GitHub APK，暂保留 target 35 与应用身份。仅本地验收，不推送、不打标签、不发布、不操作签名或真实账号，不动现有安装与用户数据。
- 回到原工程主线时按需看 [Android 模拟器记录](../engineering-audit/ANDROID-DEVICE-REVIEW.md)、[构建与签名](../../../android/RELEASE.md)、[第四批联合复核](../engineering-audit/batch-4/JOINT-REVIEW.md)、[Windows 门禁](../engineering-audit/WINDOWS-GATES.md)。真机、正式签名、升级、远端 CI 仍缺证据。早期审计计数不能代替当前复核。
- 漫画是新增方向，尚在设计阶段。用户常用 Breeze 的拷贝漫画和 Komiic。优先保留原图、按话 CBZ、选话合卷 EPUB，继续交给 Breeze 和 Readest 阅读。先验证本地合成输入，再做授权来源。两款插件再分发授权未确认，脚本兼容和 aria2 性能均未实测。需要证据时查 [固定版本源码分析](SOURCES.md)，无需读取临时缓存。
- **国内直连优先**。用户在 Breeze 直连搜索时，常用的拷贝漫画超时，Komiic 连接失败。M06 优先核验包子漫画普通版、拷贝漫画 Copy4000、再漫画。三者本次有搜索结果，目录、整话下载和跨网络稳定性待验。按 [候选插件对照](SOURCES.md) 区分插件，保留原两源兼容研究，不自动切源或混用页面。
- 已核对[国内直连三源源码及 8 组反例](DIRECT-SOURCES.md)。M01-A 读第 5 节，前五例加入现有 C01、C02、C04、C07 子例，双方独立计算结果。M05 用后三例测试宿主，先模拟包子普通版的章节 ID 与顺序冲突，再验 Copy4000 分页截断与再漫画图片头隔离。三款均未确认可再分发，不直接搬入脚本。再漫画以已核验 npm 0.1.0 为调研基准，GitHub latest 当时仍是 v0.0.4。
- 新方向先读 [契约第 1–3 节](CONTRACT.md) 和 [路线图第 1–2 节](ROADMAP.md)。M01 的通过条件为同一份合成样本在 Python 与独立 JVM 模型得到一致且符合预期的决定，错章、缺页和过期回调能被拦住。只说明规则可执行，不能据此宣称下载器、文件系统或设备已通过。

## M01 开工提示词

单个 AI 顺序执行即可。多人时先由主控完成 A 并冻结样本，再将 B、C 分给两人。每人读本节公共要求和本人段落。只有主控更新 NEXT 和共享文件。各自使用 .tmp/m01/角色名/ 下独立运行目录，不互相清理。发现字段有歧义先给主控一个最小失败样本，禁止两端自行采用不同解释。

### A · 主控固定输入与预期

仅新增 tests/fixtures/contracts/comic-plan-v1.json 和同目录 comic-plan-v1.md。参考 [分享样本](../../../tests/fixtures/contracts/share-routing-v1.json)，不改旧协议。先写一例完整成功和一例错章失败，再扩到路线图 C01–C12，逐个拆开“或”列出的错误分支。一个编号可以有多个唯一子例。记录字段单位、排序、缺失与冲突优先级、整数边界、错误码及可持久化字段白名单。字段和状态沿用契约，确需新增就给出理由和调用示例。

每例分开输入、事件与预期。明确所选来源、作品、分组、章节，独立页数是否可信，页序、页标识、内容摘要、任务代次及权限按场景提供。输出至少能断言接受或拒绝决定、原因、保留页、重取页、顺序和允许发布次数。不要将预期回填给被测逻辑。输入只用虚构标识和假哨兵。160 页可以用精确定义的生成规则，至少抽查第 1、100、101、160 页。

将真实网络、时钟、解码和磁盘事件表示为合成输入。例如 C11 提供发布证据与索引状态，预期只补索引或转人工，不发生第二次发布。列明后续还需注入真实故障的场景。冻结后用 Get-FileHash 记录样本 SHA-256，B、C 报告必须一致。

### B · Python 侧离线验证

仅新增 tests/test_comic_plan_contract.py。参考 [既有 Python 测试](../../../tests/test_share_routing_contract.py)。使用标准库 unittest，严格解析输入，验证版本、重复键、空集、重复编号、未知关键字段、布尔冒充整数和超限值。实现仅供测试的纯函数，输入中剥离 caseId 和预期后再计算。验证所有样本逐字段结果，明示实际执行编号和子例数。禁止按编号硬编码答案。使用内存变体验证错章、重复页、旧代次写入及修改预期必然被发现。不要用生产文件或写真实下载目录。

### C · JVM 侧独立验证

仅新增 android/tests/check_comic_plan_contract.py 和 android/tests/ComicPlanContract.java。参考 [JVM 驱动](../../../android/tests/check_share_routing_contract.py)。用本机 JDK 编译测试专用 Java 类，产物只放独立临时目录。Python 只做严格读入、无损传输、启动和比较，所有选择、页序、状态转移与发布决定由 Java 独立计算。禁止复用 B 的算法、将期望传入 Java 或把夹具拼成可执行代码。分清输入校验数量与 JVM 实算数量。缺 JDK、编译失败、缺输出、重复输出、漏例或进程失败都须非零退出。错误只打印合成编号、字段和类别。无需 Gradle、模拟器和网络。

### 联合复核 · 主控

检查 B、C 对 A 的摘要、编号集合、子例数和字段一致。独立复验至少四个反例，指定 42 返回 1 时零页请求，12 缺 1 时零发布，乱序且两张同摘要页仍完整保留，旧代次完成回调不能发布。用临时副本故意破坏一项预期，两套检查须各自失败，再跑原样本确认恢复。无法证伪时记录受阻。禁止通过改弱断言或删例过关。

以下从仓库根执行，每条单独记录退出码。前两条是已有分享路由基线，本次交接复跑 Python 4 项和 JVM 15 例通过，JDK 21。中间三条待 A、B、C 新增对应文件后才能执行。最后三条为收尾检查。

```powershell
& .\.venv\Scripts\python.exe -B -m unittest tests.test_share_routing_contract
& .\.venv\Scripts\python.exe -B android/tests/check_share_routing_contract.py
Get-FileHash -Algorithm SHA256 -LiteralPath tests/fixtures/contracts/comic-plan-v1.json
& .\.venv\Scripts\python.exe -B -m unittest -v tests.test_comic_plan_contract
& .\.venv\Scripts\python.exe -B android/tests/check_comic_plan_contract.py
& .\.venv\Scripts\python.exe -B scripts/scan_leaks.py
& .\scripts\workspace_audit.ps1
git diff --check
```

git diff --check 不涵盖未跟踪文件。另查新增文件编码、尾空白、意外日志及真实链接。新增测试可能影响 [Windows 测试清单](../engineering-audit/windows-test-inventory.json)，主控检查是否出现清单差异，单列待接入项。未接入的测试不能报 CI 已覆盖。

## 下一轮与交接格式

M01 双端验证通过后，默认先做 M02 的本地图片目录到逐话 CBZ。按 [任务卡](ROADMAP.md) 将 M03 EPUB、M04 Android、M05 受限宿主实验拆开，E01 单独排期。主控先定输出清单与文件归属。M06 真实源需先明确授权和网络边界，M07 再串行接入 UI 与旧队列。保留原有 Windows 和 Android 的发布保护，不将每一页变成普通图集任务。

收工用以下格式回报，主控将当前结论压回 NEXT，全文不超过 15 行。下次从第一个未通过的步骤续做。

> 任务与状态｜开工基线和实际写集｜样本摘要与覆盖编号｜运行命令、退出码和用时｜反例如何失败｜跳过或受阻项｜是否影响既有入口｜回退范围｜下一步及文件
