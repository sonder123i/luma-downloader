# 微光下载器 · M01 独立联合复核与 Android A12 开工提示词

你接手本机 `E:\link`。请直接执行，中文短报，默认一个会话串行完成。先独立复核已交接的 M01，再做 Android A12 现状盘点与可用环境验收。**M01 后暂停漫画线，优先安卓版首发**。忽略旧计划中立即开 M02 的安排。A12 是对现有 A11 的验收阶段，沿用 TASK-012，不改包版本，不开发漫画、aria2 或 A13 业务补丁。

## 0. 防冲突与成本控制

- 只有用户明确 M01 已停笔交接，或已有明确完工交接记录且文件稳定，才开始复测和写入。若 M01 还在写或归属不明，最多只读确认一次状态，说明何时重开就停。不要轮询、等待刷屏、启动第二个 AI 或动对方进程。明确移交后缺文件按缺项处理。
- 先读根 AGENTS.md、[NEXT](../NEXT.md)、[规则](../DEVELOPMENT-RULES.md)。通过[索引](../README.md)按需定位。先查文件名、函数和命中点附近约 30 行。只读本提示词相关阶段。合并同一文件的读取，先看目录和摘要，交接只写差异。不要把整套调研、旧审计、提交历史、长日志、夹具全文塞进上下文。无需联网重查上游。默认不派子代理、不换高价模型。
- 每项只跑一次有价值的验证。**必须独立跑本次 M01 双端和负例**。旧门禁若源码、依赖、环境、命令与可追溯结果一致，引用原记录并注明“沿用，未复跑”。只在缺证据、输入改变或结论矛盾时补测。相同条件不重复试错，失败先缩成单例。先看退出码、计数和首个失败，完整日志只保留必要脱敏片段。无设备只探测一次，不空等、不安装 SDK、不做长时压测。
- 禁止重置、清理、覆盖原文件、暂存、提交、推送、远端 CI、发布、操作正式签名、真实账号或用户数据。不要根据 HEAD 单独判断写集，本机有大量历史未提交改动。无改前记录时写“归属未证实”，不把整个工作树算在 M01 头上。

**本轮只写** `docs/plans/android-a12/` 内的 `M01-JOINT-REVIEW.md`、`A12-CHECKS.csv`、`A12-REPORT.md`，有实质缺陷才新增 `M01-REWORK.md`。临时实验用全新 `.tmp/a12/<运行标识>/`。已有同名报告保留历史，按本轮标识另存或更新对应段。交接确认、独占且改前内容未变时，收尾只更新一次 docs/NEXT.md 对应短句并链接报告，全文 ≤15 行。若并发变更，改为在报告留下待合入短句。其余文件只读，包括 M01 成果、原报告、清单、业务源码、脚本、配置、旧矩阵、构建包和别人的 .tmp。允许现有测试自行使用独立临时目录。不上来就改被审代码。

## 1. M01 独立复核

从仓库根执行。先核实路径和原作者 `docs/plans/multi-engine/M01-REVIEW.md` 的写集、命令与摘要。核对 [M01 任务书](multi-engine/M01-START.md) 白名单和覆盖表，只当验收标准，不重复开发。检查未跟踪文件、原测试是否被削弱、有无隐藏依赖或清单漂移。

```powershell
Set-Location -LiteralPath 'E:\link'
$py = '.\.venv\Scripts\python.exe'
git rev-parse HEAD
git status --short --untracked-files=all
git diff --cached --stat
$inputs = @(
 'tests/fixtures/contracts/comic-plan-v1.json',
 'tests/fixtures/contracts/comic-plan-v1.md',
 'tests/test_comic_plan_contract.py',
 'android/tests/check_comic_plan_contract.py',
 'android/tests/ComicPlanContract.java',
 'docs/plans/engineering-audit/windows-test-inventory.json',
 'docs/plans/multi-engine/M01-REVIEW.md',
 'docs/NEXT.md'
)
foreach ($p in $inputs) {
  if (Test-Path -LiteralPath $p -PathType Leaf) {
    Write-Output "$p $((Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash)"
  } else { Write-Output "MISSING $p" }
}
```

比对现场与原报告，复测后、更新 NEXT 前再次核对输入摘要。变动时只暂停受影响项，记录需重验版本。记录每条命令退出码、用时、实际执行数和跳过数，不拿最后一条的成功代表整组。

**先读关键调用链再跑。** 从一条成功和一条错章输入跟到断言。检查 Python 与 Java 仅获得事实、事件和无业务含义的关联号。排除按 caseId 返回答案、生成器用模型反写 expected、Python 先替 Java 排序过滤、漏例或用旧 class 冒充执行。确认本轮编译、真实 Java 子进程和输出关联。正式测试必须脱离 `.tmp/m01` 下的生成器运行，不删除或改名原生成器来证明。核对哨兵脱敏、类型与前导零、必测编号来源独立于当前样本。

```powershell
& $py -B -m unittest tests.test_comic_plan_contract
& $py -B android/tests/check_comic_plan_contract.py
& $py -B scripts/windows_test_inventory.py --check
```

对齐两端实算编号、输入 SHA-256、手工期望与结果。区分 unittest 方法数、夹具校验数、JVM 真正算过的业务例和驱动负例。缺 JDK、编译失败、零样本或全跳过不能通过。清单只读，禁止 --write。若只新增一个未入组测试，modules 和 neither 应各加 1，旧分组不变。清单通过不代表已接入 CI。

**一次核完 C01–C12 和三源五组子例。** 以[原矩阵](multi-engine/ROADMAP.md)第 2 节和[三源](multi-engine/DIRECT-SOURCES.md)第 5 节为准，程序提取覆盖集合，人工抽查实际断言。只记录漏测与差异，勿复述整张表。

- C01–C04。分组、显式选序、错章零取图、乱序、断档与零页。C01-Z 组内反转，C02-B 字符串 ID 2 优先于整数顺序 2，C04-C 4001 条只取 4000 或回显不存在的 ID，C04-Z 高清空项和过滤后无独立总数必须区分。
- C05–C09。160 页保留重复内容、仅补坏页、C07-B 换章不复用旧页，同源并发上限、退避、旧 attempt 和重复完成事件不产生额外写入。
- C10–C12。重名不覆盖，Windows 已改名或 Android 已清 pending 后索引失败只补索引，证据不足转人工，权限失败不取图，错误不泄露哨兵。M05 的三项宿主实验不计 M01 漏测。

**最低独立反证**。优先复用真实存在的夹具覆盖入口。若无入口，只在新临时目录复制最少测试源码与夹具，核对导入路径，原件不写。每个变体单独改变一个变量，可用一个临时驱动批量完成，避免每例重编译。
1. 合法成功例期望发布数从 1 改 0。两边都应真正算完并因结果不符失败。仅哈希错误、路径错误、语法错误不算命中。
2. 保持期望，分别换返回章 ID 和删中间页，核对实际决定变化。旧代次回调与有效代次对照，旧事件不得新增发布。至少一条用新合成 ID，排除只认固定样本。
3. 删除一组必测编号应被发现。JVM 缺输出、重复输出和子进程异常必须非零退出。已有明确负例可直接调用，不另写同类框架。驱动替身只证明驱动拒绝。对原件做摘要检查，若改过运行路径或环境，恢复后重跑受影响项。

报告给出“离线通过 / 需返工 / 证据受阻”、实际写集核对、双端实算统计、反证结果与未验项。缺陷按 A 夹具、B Python、C JVM、D 清单与交接分别写返工提示词，含文件行号、最小复现、允许写集、禁止项、验收命令与退出条件。先冻结 A，再独立 B/C，D 收口。无缺陷不写返工单。**M01 有问题也继续独立的 A12 项目**，仅隔离涉及污染或不安全脚本的部分。M01 通过只说明模型一致。

## 2. Android A12 按环境逐级开工

先看 [TASK-012](engineering-audit/18-TASK-CARDS.md) 对应节、[40 条原用例](engineering-audit/batch-1/a11-cases.csv)、[设备历史](engineering-audit/ANDROID-DEVICE-REVIEW.md)、[A11 构建记录](../../android/a11/checks.json)、[构建规则](../../android/RELEASE.md)。按需查[环境](engineering-audit/batch-1/a11-environment.md)与[更正](engineering-audit/batch-2/handoff-FIX-R012.md)。旧卡中“A11 无记录”已过时。官网或 GitHub APK 首发，应用身份、target、签名均不改。

**先筛环境。** 跑以下两条。核对是否有明确授权的可用设备及可安装的隔离测试包。无人授权时不读手机内容、不操作设备。若无设备，仍完成源码差异、离线证据、用例缺口和交接，直接跳过安装、构建和长测。无需为填表编译 APK。

```powershell
& $py -B android/tests/run_jvm.py --doctor
& $py -B android/tests/run_jvm.py --suite all --dry-run
```

**本地验收。** 对现有证据无法覆盖的项目按下列入口补跑。至少核对发布、恢复两条关键路径。缺证据时实际运行，不要只给计划。doctor 和 dry-run 不计通过。all 只包含 parser、a09、range。没有理由不要同时跑聚合套件和它的子脚本。分享路由两侧与门禁自测只在相关文件、环境或清单发生变化时按原 M01 任务书补跑。构建策略或 JVM 驱动有疑点才运行相应 test_build_policy.py 或 test_run_jvm.py。

```powershell
& $py -B android/tests/check_publication.py
& $py -B android/tests/check_recovery.py
& $py -B android/tests/run_jvm.py --suite all
```

**源码盘点围绕三个动作。** 从 AndroidManifest.xml、MainActivity、LinkViewModel 跟分享与重复确认。从 TransferService、TransferQueue、RangeFile、RecoveryPlan 跟暂停、续传和不同来源的恢复限制。从 Publication、MediaPublication、TaskIndex 跟中断对账和重复发布。对每条仅列入口、关键条件、当前证据、风险及下一条验证。无需全面重审代码。按权限与可用性优先跑用户主路径，其他缺口排队，不等所有设备到齐。

### 有授权设备时才读本节

1. 目标先确认。仅用明确获准的隔离设备、测试包和自有或授权样本。多设备命令逐次限定目标。无设备授权则仅一次性说明需设备、动作和影响。不可覆盖个人安装、卸载、清数据、重启手机、改全局网络或电池策略、占满磁盘、消耗未授权流量或采集整机日志。不要保存序列号、私密 URL、账号或通知内容。
2. 优先复用来源、版本、签名指纹、哈希和隔离身份都可核对的开发包。若确需新包，仅在本次独立副本根使用原 venv 绝对路径运行副本 `android/build.py --offline --variant Debug --app-id app.link.mobile.a12audit`。先检查当前参数、SDK、Wrapper 和缓存，副本只带必要源码、资源、构建输入，隔离 Android 用户目录，不复制签名材料、个人配置和旧产物。**原目录 Dev 和 Debug 会覆盖同一 APK，指定 --app-id 也不能改变导出位置。** 核对退出码、本轮 APK SHA-256、证书公开指纹、版本、变体及包名，目标包已存在就停止安装核对归属。禁止拿旧 APK 或开发签名冒充正式版。
3. [历史设备脚本](../../android/tests/device_audit/run.py) 写死专用模拟器和端口，[准备脚本](../../android/tests/device_audit/prepare.py) 生成无 INTERNET 的注入包，不能直接用于手机或真实下载。[HTTPS 夹具](../../android/tests/fixture_https.py) 的 build 会清理指定工作目录下的 android 子目录，证书绑定模拟器地址，list 也会写文件。不要在共享目录执行，不安装系统证书、不关闭 TLS。无可用合成端点时，先做启动、分享预览和取消，传输留作未验。
4. 第一轮优先国内 ARM64 真机的冷启动、热分享、重复提交、摘要可核对的下载、锁屏、暂停恢复和重开查重。依设备再做断网与仅 Wi-Fi、权限和大字体等。实际环境与原矩阵不同时保留原平台未验，增加对应观察。分别记录真机、模拟器、注入、普通开发包、历史与本轮。
5. 必要证据。锁屏要有熄屏期间进度或服务端传输量。续传要有偏移或等效证据，不能只看成品摘要。系统回收与明确强停、加速超时与自然时限分开。发布中断后重开两次，同一成品仅一份且可打开。MediaChecks 的非空结果不证明长视频尾帧、音轨或真实下载成功。升级仅在获准的隔离设备和两份适用测试包就绪后排期，不触碰个人安装。

## 3. 最小交付与下一轮

- A12-CHECKS.csv 从原 CSV 程序化继承编号和场景，核对 40 个 ID 唯一且无遗漏，若上游变化按实际说明。只新增本轮环境、证据级别、状态、实际值、证据引用和阻塞条件。相同阻塞共用编号。原表设计、旧结果、未执行、失败、受阻、未来能力分开。不要让 AI 逐字抄 40 行。首轮重点是 001–005、009–012、015–026、029–034。006–008 升级签名，013–014 未来能力，027–028 服务时限，035–040 存储、媒体、授权与布局均标真实覆盖程度。
- A12-REPORT.md 用一张短表汇总本轮与历史证据、设备与 APK 身份、命令和退出码、阻塞与下一步。只对实际缺陷附最小复现、期望、实际、源码位置、严重度。错集、覆盖、泄漏、误计费、重复成品或主流程受阻优先暂停对应路径。缺真机时明确写“真机未验证”，给出下一次最短设备步骤，不能判正式可发布。
- 末尾附一段可复制的下一轮提示词。仍缺关键设备证据先续 A12，已有明确稳定性缺陷再给 A13 修复任务。列具体写范围、先失败的测试、验收条件、回退边界。漫画保留 M01 复核入口，用户重新要求时才继续 M02。
- 最后一次性运行下列检查。单独核对未跟踪文件的 UTF-8、尾空白、链接与脱敏。若扫描受历史问题影响，分列本轮与旧问题，不改无关内容。交接必须可复查，无需贴长输出。

```powershell
& $py -B scripts/scan_leaks.py
& .\scripts\workspace_audit.ps1
git diff --check
git status --short --untracked-files=all
```

最后简短回复 M01 是否通过、需不需要返工、A12 实际做到哪、最大阻塞和报告路径。无新信息不反复汇报，不追加无关开发。
