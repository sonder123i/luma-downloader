# TASK-007A　双端分享解析的第一组共享测试向量

请在 E:\link 直接实施这一单。四个会话并行，自己完成，不再派生代理。先读 AGENTS.md、docs/NEXT.md、docs/DEVELOPMENT-RULES.md，按 docs/README.md 定向取证。再读 [联合复核](../batch-1/JOINT-REVIEW.md) 相关段。本单不依赖其他会话的新文件。 开工先写一句可验证的通过条件，不重扫全仓。

## 独占写入范围

| 仓库相对路径 | 开始前预期 SHA-256 或 NEW |
| --- | --- |
| tests/fixtures/contracts/share-routing-v1.json | NEW |
| tests/test_share_routing_contract.py | NEW |
| android/tests/check_share_routing_contract.py | NEW |
| docs/plans/engineering-audit/batch-2/handoff-TASK-007A.md | NEW，独立交接 |
| .tmp/batch-2/TASK-007A/ | 仅本轮随机子目录，保存临时脚本、快照、隔离输出 |

- 先执行 git rev-parse --short HEAD、git status --short --untracked-files=all。复核基线 7349831，有未提交的前批成果。对表中旧文件用 Get-FileHash 核对原始字节，在本单临时目录保留改前快照。NEW 若已存在先判定是否本单续作。哈希不一致先看差异，未经核对不覆盖。写回前复查，不能动冲突文件时记录路径并继续独立部分。禁止顺手改其他文件。
- 不碰公共 NEXT、索引、既有交接、工作流、依赖、签名或业务代码。不操作 Git 暂存区、提交、推送、回退或清理。不要全局安装或改配置、联网、读取账号/设备/用户数据、启动应用、构建发布包。只准离线测试，回环仅限本机夹具。新建临时文件限专属目录，当前进程 TEMP/TMP 指向它。允许明确点名的现有测试使用自身既定夹具目录，不清理他单或旧测试目录。项目虚拟环境 Python -B，子进程禁写 pyc，Qt 仅 offscreen。
- 先读脚本再执行。先复现再修，保留旧断言与覆盖，新增正反例。禁止把预期失败当实测通过，禁止用改成跳过、吞异常、扩大例外或放宽断言解决。连续两次失败换证据定位。只提交最小必要范围的变更，避免整文件重排。

## 目标与边界

这是新增任务，给已完成 008 的执行者。仅落实长期 TASK-007 的第一小步，让两端真实解析器读取同一份合成输入和共同预期。无需等 R003，禁止调用或改动正在返工的 run_jvm.py、gate.py、自测与 CSV。不要改 tests/fixtures/share-import.json、android/tests/check_parser.py、任何原测试和业务代码。不得把本单写成五类跨端契约全部通过。

## 方法

1. 先读 tests/test_cn_share.py 中的共享夹具测试、tests/fixtures/share-import.json 的结构、link_downloader/link_input.py 中 parse_with_bt、LinkCandidate、InputIssue，另读 android/tests/check_parser.py 与 android/src/app/link/mobile/ShareParser.java 中 Row 和 parse。只做文本解析。两端的来源标识不保证处处相同，避免未经验证就统一 Telegram、BT、Dropbox 等特有功能。
2. 写精简的版本 1 JSON，顶层 version 和 cases。每项固定唯一 id、意图、输入行列表 lines、有序 expected。结果只在共同语义上比较：成功行的原始行号 line、source、url 与是否有提取信息 has_password，失败行的 line、code。不得复用真实个人链接、账号或凭据，通用 URL 用保留示例域，必须识别特定主机时只用合成占位路径。任何提取信息只允许合成标记，不输出其值。输入、结果、出错文本均不得写入运行日志。
3. 至少 12 个有意义的独立样例，覆盖混合文本及尾部标点、空行保留行号、重复 URL 保留首次、同一行多 URL 顺序、无 URL、非法 URL、公开直链、网盘来源和模拟提取信息与链接分离。至少一个合法多项、一个错误和成功共存、一个重复去重和一个中文标点场景。每例同时用 LF 与 CRLF 跑。人工先写预期及理由，严禁测试时从一端输出生成另一端预期。
4. Windows 用 unittest 直接调用真实 parse_with_bt。Android 用项目 Python 读同一份 JSON，在本单临时目录编译真实 ShareParser.java 及极小 Java 驱动，真实执行 java -ea，不复制解析逻辑、不依赖 Android SDK。优先用固定 Java 源配安全的输入传输方式，如 UTF-8 字节 Base64 通过 stdin，禁止把样本内容当代码拼接或作为 shell 命令。外层校验条数、行序、字段与案例总数，Java 子进程失败或输出缺失必须非零。JDK 用同一已验证安装目录的 java 和 javac，建议 21，环境仅进程内设置。每轮编译一次即可。
5. 双端校验输入版本、空用例、重复 ID、非法结果结构和缺字段，失败只报 case id、索引、字段和错误类别。增加反例，用内存副本篡改行号、来源或删除预期末项，确认两端校验都能识别。测试主入口实际读取新文件。禁止自动跳过、降低断言、用“接受任意一端的结果”掩盖差异。若真实语义不一致，保留证据，交接列出对应样例及两端差别，请主控决策，不擅自变更业务。
6. 临时文件隔离，避免与 R003 的 JAVA_HOME、TEMP、编译目录共享。不运行全仓测试或其他执行者的新入口。交接说明这是首个 v1 共同子集，避免对未覆盖站点作结论。

## 验收

    .\.venv\Scripts\python.exe -B -m unittest tests.test_share_routing_contract -v
    .\.venv\Scripts\python.exe -B android/tests/check_share_routing_contract.py
    .\.venv\Scripts\python.exe -B android/tests/check_parser.py

记录向量文件哈希、实际覆盖 ID 数、两种换行的执行次数、真实 Java 编译与运行结果、负例结果及未决差异。旧 check_parser 通过只证明旧夹具兼容，不能作为新向量的 Java 证据。不得把本单新脚本自动接入 CI，先交主控复核。

## 收尾与交接

在本单 handoff 文件写草稿后检查，执行以下命令，逐条记录退出码和耗时。PowerShell 调用后立即取 $LASTEXITCODE，同时捕获脚本抛出的异常。

    .\.venv\Scripts\python.exe -B scripts\scan_leaks.py
    .\scripts\workspace_audit.ps1
    git diff --check
    git status --short --untracked-files=all

未跟踪文件不在 git diff --check 中。用虚拟环境独立核对本单全部文件的 UTF-8、尾空白、本地路径、脚本语法或数据格式，并复查脱敏。新旧文件基于快照比较。其他任务造成的检查失败只记录，不代修。

交接不超过 100 行，写明任务编号、基线、改动文件与前后哈希（交接自身免哈希）、关键符号和行号、修前反例实际结果、修后预期与实际、可复跑命令、退出码、耗时、未验证与阻塞条件、回退办法（不执行）。分清真实测试、合成反例、静态检查、受阻与未运行。仅写脱敏摘要，不贴原始日志。聊天只返回结论、测试数字、剩余风险、交接路径。公共交接由主控统一更新。
