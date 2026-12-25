# FIX-R012　修正媒体检查运行环境

在 E:\link 独立完成本单。先读 AGENTS.md、docs/NEXT.md、docs/DEVELOPMENT-RULES.md、docs/README.md 和本目录 JOINT-REVIEW.md。与另一人并行，不派生任务。先记录 git rev-parse HEAD、git status --short --untracked-files=all 和写集原始字节 SHA-256。交接若已存在或基线不同，先核对差异，冲突时保留现场并报告。不得覆盖其他人的修改、提交、暂存、清理工作树、改公共交接、改原交接或改业务。禁联网、装依赖、调用设备、发布和使用真实数据。

只改 docs/plans/engineering-audit/batch-1/ 下的两份文件，新增本目录 handoff-FIX-R012.md。临时文件仅在 .tmp/batch-2/FIX-R012/。禁止改 Java、APK、Android README、脚本或其他矩阵。原始 SHA-256 如下。

- a11-environment.md　68ef1dcc2c8ede46a9d803a7e7dbf498e7cdfc22b96a34241f76714ac2318058
- a11-cases.csv　256f647a4cd5de43848d16feda45e325a98356a498a4e5ddcbd9b7a8bd65bba6

## 证据与改动

1. 读 R012.md、handoff-R012.md，交叉查 android/README.md 第 101 行、android/tests/MediaChecks.java 文件头与 83–86 行、JoinTracks.java 的框架依赖、TransferService.java 第 396–403 行及 run_jvm.py 的套件。先定位手册 37、65、313 行与 CSV A11-036 两处错误。用新交接更正旧交接第 31 行，保留原交接历史。
2. 明确 MediaChecks 使用编译转 DEX 后在 Android 模拟器通过 app_process 运行的路径。传三个路径才直接调用 JoinTracks.join，随后只检查输出非空。它不经过应用任务判定。区分桌面 JVM、Android 框架直接调用、应用任务端到端、外部解码比对四种证据。现有直接调用入口可用于组件验证，不能证明应用拒绝截断。不要说完全没有合并入口，也不能把组件检查写成已实测。
3. 仅修正文案涉及的段落和 036 单元格，保留原编码、换行、引号风格及所有其他数据。036/037 仍为 BLOCKED，仍需授权样本、明确进入应用的路径、任务状态和轨道核验。不可降低标准、改包型、填 actual、编造设备证据或要求下载媒体。

## 必做测试

- 用 .\.venv\Scripts\python.exe -B 对比改前副本和改后 CSV，按 id 逐字段列差异，断言只改 036 中原含误述的字段。40 行 14 列，编号连续唯一，36 BLOCKED，NOT_RUN 仅 002、003、012、038，actual 全空。检查手册和 036 的相关说明均无桌面 JVM 误述，均提示 Android app_process 和应用判定边界。
- 在手册已有 Python 校验段补一条针对上述误述的回归检查，保持原七个变异用例，新增第八个在内存把 036 运行环境改回旧说法，断言因指定原因被拒绝，更新自检计数及说明。按手册完整运行，记录正常统计和八次拒绝。不要执行任何设备命令。

## 验收与交接

先写本单新交接草稿，再依次运行以下命令，记录各自退出码、耗时及异常。用项目虚拟环境另查所有本单文件的 UTF-8、尾空白、冲突标记与脱敏，git diff 不包含未跟踪文件。核对前后快照，其他人改动只记录不代修。

    .\.venv\Scripts\python.exe -B scripts\scan_leaks.py
    .\scripts\workspace_audit.ps1
    git diff --check
    git status --short --untracked-files=all

交接限 80 行，列 HEAD、写集、前后 SHA-256（交接自身免）、具体行号、修前证据、修后结果、可复跑命令、未验证范围、阻塞原因和仅回退本人差异的方法（不要执行）。不得贴原始日志、用户名、密钥或个人路径。聊天返回结论、测试数字、风险与交接路径。
