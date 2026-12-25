# FIX-R005　修正工作流命令位置误判

在 E:\link 独立完成本单。先读 AGENTS.md、docs/NEXT.md、docs/DEVELOPMENT-RULES.md、docs/README.md 和本目录 JOINT-REVIEW.md。与另一人并行，不派生任务。先记录 git rev-parse HEAD、git status --short --untracked-files=all 和写集原始字节 SHA-256。交接若已存在或基线不同，先核对差异，冲突时保留现场并报告。不得覆盖其他人的修改、提交、暂存、清理工作树、改公共交接、改原交接或改业务。禁联网、装依赖、调用设备、发布和使用真实数据。

只改 tests/test_gate.py，新增本目录 handoff-FIX-R005.md。临时文件仅在 .tmp/batch-2/FIX-R005/。测试文件 SHA-256 为 0d1276cdfc7953683e9687db85975087ed61f17adcf51157b00a16beae49cc01。只读 R005.md、handoff-R005.md、scripts/gate.py 和两份真实工作流。禁止改 YAML、gate.py、模块名单、其他测试和依赖。

## 先证明现状

读 tests/test_gate.py 的 _UNITTEST_COMMAND、_parse_unittest_command、_parse_run_block、parse_workflow_unittest_commands、compare_workflow_groups。先加回归测试，用真实文件的内存副本，每次只替换唯一托盘行，断言替换次数为 1。每例单独调用解析和名单比对，修前以下三例都误通过，新增测试应先红。禁止执行变体。

1. ci.yml 第 88 行附近把托盘步骤的 run 整行换成以下三行。env 中名为 run 的变量没有执行命令。应忽略该变量，名单少 tray。另做正例，保留真实命令同时追加同一 env，仍须仅四组。

        run: echo noop
        env:
          run: python -m unittest tests.test_tray_coalesce

2. release.yml 第 119 行替换成如下 PowerShell 多行文本，三行都沿用原命令的十个前导空格。也测双引号形式、块注释 <# 到 #> 包裹命令、未闭合文本。字符串和注释内的行不能贡献测试组。

          $ignored = @'
          & $py -m unittest tests.test_tray_coalesce
          '@

3. release.yml 只去掉该行的 & 和紧随的空格，保留 $py -m unittest 及原模块。裸变量不能用作此处的可执行命令，须明确拒绝。

## 最小实现与边界

- 只用标准库，按现有 jobs 下的 steps 列表、步骤起点和直接属性缩进识别 run。离开步骤或块必须重置状态。跳过 env、with、其他块标量及其子级中的伪 run。不能靠固定行号、文件名或托盘模块名判断。保留已有小片段测试意图，必要时给片段增加真实的步骤外壳。
- 对 run 块内的多行文本和块注释，可明确拒绝不支持的结构并给出行号，或识别边界并跳过内容。不要误伤现有 @(...)、普通字符串及独立注释。限定命令入口，变量形式必须有调用运算符。保留现有合法 python 命令。禁止求值 YAML 或 shell，范围不包括 Actions 条件和任意 PowerShell 控制流。
- 用 LF、CRLF 验证正反例。按原因断言具体 AssertionError 或缺组差异，不能把任意异常当通过。保留原 37 项覆盖、顺序、进程隔离和说明文字，不放宽旧断言。真实输入仍须四组、15/16 模块、托盘单独一组。不得跑真实整套 ci/release 或安装。

    .\.venv\Scripts\python.exe -B -m unittest tests.test_gate -v
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite ci --dry-run
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite release --dry-run
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite invalid

前三条预期 0，末条 2。交接逐例列出修前后的实际解析结果和保守拒绝的语法。

## 验收与交接

先写本单新交接草稿，再依次运行以下命令，记录各自退出码、耗时及异常。用项目虚拟环境另查所有本单文件的 UTF-8、尾空白、冲突标记与脱敏，git diff 不包含未跟踪文件。核对前后快照，其他人改动只记录不代修。

    .\.venv\Scripts\python.exe -B scripts\scan_leaks.py
    .\scripts\workspace_audit.ps1
    git diff --check
    git status --short --untracked-files=all

交接限 80 行，列 HEAD、写集、前后 SHA-256（交接自身免）、具体行号、修前证据、修后结果、可复跑命令、未验证范围、阻塞原因和仅回退本人差异的方法（不要执行）。不得贴原始日志、用户名、密钥或个人路径。聊天返回结论、测试数字、风险与交接路径。
