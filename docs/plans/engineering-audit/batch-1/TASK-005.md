# TASK-005　Windows 本地测试套件入口

你是微光下载器第一批四个并行执行者之一。请在 E:\link 的现有工作树直接完成本单，交付可复核的实际文件和验证结果。无需等待其他三单，不派生子任务，不做全仓审计。用中文交接。最终合并与复核由主控负责。

## 这次只允许你写这些文件

- scripts/gate.py（新增）
- tests/test_gate.py（新增）
- docs/plans/engineering-audit/batch-1/handoff-005.md（你的独立交接，新增）
- .tmp/batch-1/005/ 下的独立运行子目录（仅临时输出，勿纳入交付）

以上路径相对仓库根。标为新增的文件如已存在，先确认是自己的续作，否则不覆盖，记录冲突并继续其他可做部分。不要顺手修白名单外的问题。原始 TASK-005 是长期任务卡，本单只执行下方明确列出的第一批范围。

## 同一工作树的操作规则

1. 先读 AGENTS.md、docs/NEXT.md、docs/DEVELOPMENT-RULES.md，按 docs/README.md 定向定位资料。只看 docs/plans/engineering-audit/18-TASK-CARDS.md 对应小节与 20-INDEPENDENT-REVIEW.md 相关段。开工先写一句通过条件。用 git rev-parse --short HEAD 和 git status --short --untracked-files=all 记录基线。预期为 7349831，若不同先核对相关差异，绝不切换或重置分支。
2. 记录自己目标文件是否存在和改前 SHA-256。对既有文件只做小补丁，写前核对未被别人改动。已有未提交内容属于用户。发现同文件并发修改就停止该文件，保留双方内容并报告。不运行 git add、commit、stash、restore、reset、clean 或推送。不格式化整个目录。
3. 公共 docs/NEXT.md 由主控合并后统一更新。你只写自己的交接。不要改 AGENTS.md、CI、发布工作流、依赖、签名、业务源码、既有测试、审计底稿和其他执行者文件。TASK-008 独占 docs/README.md 和四份历史文档，其他人只读。禁止把并行产生的其他文件当作自己的回退对象。
4. 不访问账号、个人资料、剪贴板、真实媒体和私密链接。禁止安装软件、联网下载、启动产品、构建发布包或操作设备。离线夹具仅允许本机回环。脚本先看再跑。只用项目虚拟环境和本机现有工具，不改持久环境。临时目录用本单专属路径加随机后缀，TEMP、TMP 等仅传给本次进程或子进程。使用 Python -B 并禁止子进程生成仓库缓存。失败两次后换证据定位，不反复盲试。
5. 其他会话可能尚未写完。不要依赖其他新文件，不主动编辑他人未完成的交接。独立交付，公共检查若因外部改动失败，列出路径及原因，勿越界修复。无法完成某项时继续独立部分，禁止用删除、跳过或放宽断言获得通过。

## 本单要交付什么

做一个不依赖新软件包的 Windows 本地 unittest 入口，能看清将执行什么、独立运行指定套件、可靠地把失败传回调用者。用脚本顶部说明与 --help 提供用法。只覆盖现有工作流中的 Python unittest 步骤。不要把它称作全量验收，不复制安装、发布、密钥、镜像、网络或工作流执行逻辑。003 独立维护 Android 入口，不在这里导入、探测或启动它。不要创建 dev.ps1、TEST-MAP 或修改 CONTRIBUTING.md。

## 先取证，再实现

1. 核对 .github/workflows/ci.yml、release.yml 中所有 python 或 $py 调用的 -m unittest 步骤。参照 CONTRIBUTING.md 的 Qt 隔离要求。当前预期各四组，CI 分别为 4、3、1、7 个模块，Release 为 5、3、1、7 个。差异应为 tests.test_installer_ui。逐项比模块名、顺序和子进程边界，不以总数相等代替。若基线变化，按实际来源报告差异。
2. 首版在 gate.py 中只保留一份有序、固定的分组清单，共享部分复用，明确 Release 增量。禁止运行时读取并执行 YAML shell 文本。将映射到工作流的比较放在测试里，读取文本仅提取指定 unittest 命令，不需要 YAML 依赖。匹配不到预期结构就失败并说明哪一组变化。不得用脚本自身常量生成预期再自比。
3. 固定 CLI，--list 列出全部套件和用途，--suite ci 或 --suite release 运行对应 unittest 组，追加 --dry-run 显示按进程拆分的完整模块清单且零子进程。支持 --suite tray 只跑托盘单组作为真实冒烟。无参数、未知参数、不完整组合给用法并非零退出。拒绝自由命令、路径和透传 shell 参数。--suite release 绝不触发构建或分发。
4. 用脚本位置定位根目录，子进程使用 sys.executable、-B、-m unittest、参数列表、固定 cwd 和独立环境副本。关闭 shell，强制 Qt offscreen，遵守已有字体设置，托盘 QApplication 单独进程。检查组内文件存在，区分输入错误、缺环境与断言失败。运行输出应能看到组名、耗时、结果、子进程原始退出码与未执行项。首个失败后可停止，但必须标注剩余组 NOT_RUN。
5. 约定外层返回 0 成功，1 测试或执行失败，2 参数错误，3 确认缺少运行前提。分清正常预览与测试通过。不要用捕获所有异常后返回 BLOCKED 掩盖代码错误。对跳过项保留 unittest 原始汇总，未统计单例时明确仅报告进程结果。单独记录中断，绝不能以成功结束。
6. 只用标准库 unittest 与 mock。至少测试两套分组和实际工作流一致、Release 特有模块、托盘隔离、非根目录调用、dry-run 不执行、未知套件拒绝、缺运行前提、第二组失败阻止后续、子进程启动异常、父环境不被更改。模拟失败要校验外层返回值，不能只断言日志。为名单检查加入少一项或错组的合成反例，不改真实工作流。

## 验收顺序

    .\.venv\Scripts\python.exe -B -m unittest tests.test_gate -v
    .\.venv\Scripts\python.exe -B scripts\gate.py --list
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite ci --dry-run
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite release --dry-run
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite invalid

最后一条预期退出 2。先确认 tests/test_tray_coalesce.py 可离线隔离执行，再优先用 tray 子套件真实跑一次，否则独立运行该模块并说明理由。不要执行整个 ci、release 或全仓 discover。交接附实际组数、模块差异、真实执行和模拟执行范围、后续 CI 接入点，说明若工作流改为调用 gate.py，届时如何替换当前名单比对而保留防遗漏测试。

## 统一收尾与交接

先写交接草稿，再运行以下只读检查，填回结果。PowerShell 中每条原生命令后立即检查 $LASTEXITCODE，脚本异常也按失败处理。会话在仓库根执行。

    .\.venv\Scripts\python.exe -B scripts\scan_leaks.py
    .\scripts\workspace_audit.ps1
    git diff --check
    git status --short --untracked-files=all

另用虚拟环境逐一检查自己新增文件的 UTF-8、行尾空白、本地链接或脚本语法。git diff --check 看不到未跟踪文件，默认泄漏扫描也不保证覆盖 tests。只报告脱敏位置。禁止为检查而暂存。核对每个改动与白名单，明确区分自己的变更、既有改动和其他会话变更。

把以下内容写入 docs/plans/engineering-audit/batch-1/handoff-005.md，建议不超过 100 行。缺项必须写原因，不要粘贴长日志或整份 diff。

- 任务 ID、基线 HEAD、时间、结论（离线通过 / 部分完成 / 受阻）及一句话范围。
- 自己新增或修改的每个相对路径、用途、改前与改后 SHA-256。新增写 NEW，交接自身及临时文件免自哈希。
- 关键行为、接口和取舍，列出复核所需的文件、符号或行号。列明对其他任务的依赖和禁止推断的结论。
- 验收表逐项列出可重跑命令、预期、实际、退出码、耗时及 PASS / FAIL / BLOCKED / NOT_RUN。静态检查标明静态，未执行项不填虚假退出码。模拟失败与真实失败分开。
- 未验证项、阻塞与恢复条件、建议下一步、只撤回本单改动的办法（不执行回退）。指出最希望主控复核的两个风险。
- 本单结束只在聊天中返回任务 ID、结论、文件清单、测试数字、阻塞和交接路径。不要声称完成全部长期任务或已经获准发布。
