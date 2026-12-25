# TASK-008　当前状态入口与历史文档纠偏

你是微光下载器第一批四个并行执行者之一。请在 E:\link 的现有工作树直接完成本单，交付可复核的实际文件和验证结果。无需等待其他三单，不派生子任务，不做全仓审计。用中文交接。最终合并与复核由主控负责。

## 这次只允许你写这些文件

- docs/README.md（仅入口说明、历史标签和现有导航，保留未提交内容）
- docs/PROJECT-STATE.md（只插入一段历史提示）
- docs/MASTER-PLAN.md（只插入一段历史提示）
- docs/LINK-HANDOFF.md（只插入一段历史提示）
- ROADMAP.md（只插入一段历史提示）
- docs/plans/engineering-audit/batch-1/handoff-008.md（你的独立交接，新增）
- .tmp/batch-1/008/ 下的独立运行子目录（仅临时输出，勿纳入交付）

以上路径相对仓库根。标为新增的文件如已存在，先确认是自己的续作，否则不覆盖，记录冲突并继续其他可做部分。不要顺手修白名单外的问题。原始 TASK-008 是长期任务卡，本单只执行下方明确列出的第一批范围。

## 同一工作树的操作规则

1. 先读 AGENTS.md、docs/NEXT.md、docs/DEVELOPMENT-RULES.md，按 docs/README.md 定向定位资料。只看 docs/plans/engineering-audit/18-TASK-CARDS.md 对应小节与 20-INDEPENDENT-REVIEW.md 相关段。开工先写一句通过条件。用 git rev-parse --short HEAD 和 git status --short --untracked-files=all 记录基线。预期为 7349831，若不同先核对相关差异，绝不切换或重置分支。
2. 记录自己目标文件是否存在和改前 SHA-256。对既有文件只做小补丁，写前核对未被别人改动。已有未提交内容属于用户。发现同文件并发修改就停止该文件，保留双方内容并报告。不运行 git add、commit、stash、restore、reset、clean 或推送。不格式化整个目录。
3. 公共 docs/NEXT.md 由主控合并后统一更新。你只写自己的交接。不要改 AGENTS.md、CI、发布工作流、依赖、签名、业务源码、既有测试、审计底稿和其他执行者文件。TASK-008 独占 docs/README.md 和四份历史文档，其他人只读。禁止把并行产生的其他文件当作自己的回退对象。
4. 不访问账号、个人资料、剪贴板、真实媒体和私密链接。禁止安装软件、联网下载、启动产品、构建发布包或操作设备。离线夹具仅允许本机回环。脚本先看再跑。只用项目虚拟环境和本机现有工具，不改持久环境。临时目录用本单专属路径加随机后缀，TEMP、TMP 等仅传给本次进程或子进程。使用 Python -B 并禁止子进程生成仓库缓存。失败两次后换证据定位，不反复盲试。
5. 其他会话可能尚未写完。不要依赖其他新文件，不主动编辑他人未完成的交接。独立交付，公共检查若因外部改动失败，列出路径及原因，勿越界修复。无法完成某项时继续独立部分，禁止用删除、跳过或放宽断言获得通过。

## 本单要交付什么

使新会话只读入口就能区分 Windows 已发布、Android A11 仍属实验、过去的候选证据和后续计划。对现有五份文件做最小编辑，保留完整历史。此单不创建 TEST-MAP、局部 AGENTS、Skills 或任何新规范。不能改 docs/NEXT.md、根 README.md、android/README.md、现有审计报告。不要在文档中提前宣布其他三单通过或引用尚不存在的入口。

## 实施步骤

1. 先运行 git diff -- docs/README.md，注意它已有其他会话未提交的 Android 导航。用项目虚拟环境保留五个文件动手前的原始字节快照到专属临时目录，并记录哈希、编码、BOM、换行与末尾换行。保留已有用户改动，以工作区原始字节作差异基准，不能用 HEAD 替换。除标题和必要命中行外不展开数万字历史记录。
2. 交叉核对 README.md、pyproject.toml、link_downloader/brand.py、release-notes/v0.1.0.md、git rev-parse --short 'v0.1.0^{commit}'、android/build.gradle.kts、android/README.md、android/checks.json 及 docs/NEXT.md。预期 Windows v0.1.0 标签为 22bd813，早期候选 63a0cff 的哈希不代表发布资产。A11 源码为 0.11.0-a11，checks.json 是 A10。发现偏差先报告真实证据，不自行修改发布事实，不做远程查询。
3. 在四份旧文档主标题之后、第一段旧状态之前插入一段短引用提示，控制在 1–3 行。语义分别针对状态快照、阶段总计划、旧包交接、历史对标路线。明确旧版号、当时的“当前”、待办与验收结论只适用于记录时点。保留可参考的规划内容，不能笼统宣布全部规格作废。根 ROADMAP.md 链接目标是 docs/NEXT.md，其余三份在 docs 内用 NEXT.md。尽量不复制会变动的现版本号，不确定阶段日期就不写。保留原标题、锚点、表格、历史命令和所有证据原文。
4. 在 docs/README.md 的第一屏表明 docs/NEXT.md 是唯一当前交接，发布说明和标签用于追溯版本，历史资料只按需查看。把 LINK-HANDOFF、MASTER-PLAN、旧路线图及旧 Windows 验收入口明确标成历史或阶段资料。保留 Android 开源调研和 A11 入口，必要时加已有的 20-INDEPENDENT-REVIEW.md 入口。保持 KNOWN-ISSUES 和开发规则可达。可指向 CONTRIBUTING.md 及 android/README.md 的已有测试说明。不得声称尚未验收的脚本已成为正式门禁。不要新增大段概览、重复版本表或大量链接。
5. 禁止挪动、删除、整页重排旧文档，不统一全文件换行或自动格式化，不全局替换 0.0.0、Link、当前、未开始等词。没有直接冲突的链接标签不动。检查同一提示不会被重复插入。

## 验收必须提供机器核对结果

- 用仓库虚拟环境运行一次临时的只读验证。四份旧文档各自去掉本次新增的唯一提示及插入的空行后，与改前原始字节逐字相等。输出文件名、插入位置、是否相等。禁止把这项核对变成实际删除操作。
- 对 docs/README.md 提取改前与改后的 Markdown 目标列表，按出现次数比较，原有目标不得丢失。单独确认之前未提交的 Android 行仍原样存在。检查所有新增相对链接可达，四个历史提示在旧正文之前并都指向正确 NEXT。交接中说明比对算法和可复验命令，临时快照不作为正式链接。
- git diff --stat -- docs/README.md docs/PROJECT-STATE.md docs/MASTER-PLAN.md docs/LINK-HANDOFF.md ROADMAP.md 用于辅助检查，不得认领并行前已有的变化。检查 HEAD 与工作区差异中没有大面积重写。若换行导致噪声，只修正本单写入部分。
- 用一句话分别回答新会话从哪里读当前交接、从哪里找已发布版本、从哪里确认 Android 真实验收范围。文档改动无需跑产品测试、Gradle 或 JVM。

## 统一收尾与交接

先写交接草稿，再运行以下只读检查，填回结果。PowerShell 中每条原生命令后立即检查 $LASTEXITCODE，脚本异常也按失败处理。会话在仓库根执行。

    .\.venv\Scripts\python.exe -B scripts\scan_leaks.py
    .\scripts\workspace_audit.ps1
    git diff --check
    git status --short --untracked-files=all

另用虚拟环境逐一检查自己新增文件的 UTF-8、行尾空白、本地链接或脚本语法。git diff --check 看不到未跟踪文件，默认泄漏扫描也不保证覆盖 tests。只报告脱敏位置。禁止为检查而暂存。核对每个改动与白名单，明确区分自己的变更、既有改动和其他会话变更。

把以下内容写入 docs/plans/engineering-audit/batch-1/handoff-008.md，建议不超过 100 行。缺项必须写原因，不要粘贴长日志或整份 diff。

- 任务 ID、基线 HEAD、时间、结论（离线通过 / 部分完成 / 受阻）及一句话范围。
- 自己新增或修改的每个相对路径、用途、改前与改后 SHA-256。新增写 NEW，交接自身及临时文件免自哈希。
- 关键行为、接口和取舍，列出复核所需的文件、符号或行号。列明对其他任务的依赖和禁止推断的结论。
- 验收表逐项列出可重跑命令、预期、实际、退出码、耗时及 PASS / FAIL / BLOCKED / NOT_RUN。静态检查标明静态，未执行项不填虚假退出码。模拟失败与真实失败分开。
- 未验证项、阻塞与恢复条件、建议下一步、只撤回本单改动的办法（不执行回退）。指出最希望主控复核的两个风险。
- 本单结束只在聊天中返回任务 ID、结论、文件清单、测试数字、阻塞和交接路径。不要声称完成全部长期任务或已经获准发布。
