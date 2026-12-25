# batch-2 / R003 交接：TASK-003 局部返工（JVM 结果误判与错误输出脱敏）

- 任务 ID：R003（TASK-003 第一批局部返工，仅白名单范围）
- 基线 HEAD：`7349831`（开工核对；工作树含前批未提交成果，未暂存/提交/回退）
- 时间：2026-12-24
- 结论：**离线通过**（局部返工完成；30 项自测通过，真实 `--suite all` 一次通过）
- 通过条件：先复现四类反例并修复；范围场景唯一有序、a09 标签精确、失败优先且权限文案准确、最终输出全路径脱敏。

## 改动文件与 SHA-256

| 相对路径 | 用途 | 改前 SHA-256 | 改后 SHA-256 |
| --- | --- | --- | --- |
| `android/tests/run_jvm.py` | 入口与分析/脱敏修复 | `41937c9a3b3c62d2f5171d914237e147e75e57decddbf6b499b76eeb560e9d89` | `006078ccebb5eea12ccdf39b1285914a4eab0745eb6a5bebef76e6159b7af19b` |
| `android/tests/test_run_jvm.py` | 保留原 22 项并新增 8 项反例/修复验证 | `aa5804434512be5b6b2f43aae7a6def8b0e21a549d00ec0abaea2d286611bda8` | `0791cbac03149d9539321526fe0c564d5938cc49551b96ffb9adbbc0518acad0` |
| `docs/plans/engineering-audit/batch-2/handoff-R003.md` | 本交接 | NEW | 免自哈希 |

改前快照和临时输出仅存于本单专属临时目录，未纳入交付；未写入临时路径或真实用户名。

## 关键符号与行号

- `run_jvm.py:70` `A09_EXPECTED_LINES`（由参考计数与各组标签生成，保留 237 参考值）；`:75` `RANGE_MODE_PATTERN`、`:78` `RANGE_SCENARIO_PATTERNS`、`:89` `RANGE_EXPECTED_ORDER`。
- `run_jvm.py:567` `_path_pattern`、`:579` `_redact_paths`（原始/正斜杠/转义反斜杠/大小写/带空格/尾分隔与选中 JDK 路径）。
- `run_jvm.py:659` `_range_scenario_id`、`:669` `analyze_range_output`（mode 0..7 与后六项各一次、按执行顺序、允许动态偏移/摘要）。
- `run_jvm.py:710` `LOOPBACK_PERMISSION_PATTERNS`、`:749` `loopback_permission_kind`、`:762` `has_business_failure`、`:778` `classify_loopback_blocked`。
- `run_jvm.py:783` `analyze_a09_output`（精确标签/状态/非空 error/重复缺错组/畸形数据；通过摘要注明为脚本摘要）。
- `run_jvm.py:921` `run_suites`：`:976` 起区分缺工具与一般 OSError；`:986` 起先脱敏原始 stdout/stderr，再分析/截断，并传入实际 `selection`。
- `test_run_jvm.py:511` 范围唯一顺序反例（含旧伪输出失败样本）、`:537` a09 标签/组一致性、`:575` a09 畸形 JSON、`:594` 失败优先级与 bind/connect 文案、`:646` 混合失败退出码、`:662` 启动 OSError 分类、`:683` 全路径形式脱敏、`:717` 最终 stdout/stderr 脱敏与长路径截断。

## 修前反例实际结果（合成/内存复现）

1. `analyze_range_output(0, "PASS mode 0 []\n"*14, "")` 返回 PASS（`14 个场景`）。
2. a09 core 改为 `PASS 51 different checks`（名称与总数不变）仍返回 PASS（`6 组套件 / 237 项断言`）。
3. range 同时含 `AssertionError` 与 `SocketException: Permission denied: connect` 判 BLOCKED 且写“绑定被拒绝”；仅 connect 拒绝也写“绑定被拒绝”；模拟一般 `OSError` 启动失败判 BLOCKED。
4. Python repr 双反斜杠哨兵路径未被 `_redact_paths` 替换；回退选中的 PATH JDK 哨兵路径仍出现在最终 stdout。

## 修后预期与实际

1. 重复/缺失/重排/mode 10/未知行均 FAIL 并提示场景标识或顺序异常；合法动态偏移与最大间距仍 PASS。实际一致（测试覆盖）。
2. 错标签（同计数）、passed 带非空 error、重复/缺失/错组、未知输出/状态、畸形 JSON/类型均 FAIL；合法六组精确输出 PASS，报告标明脚本摘要/参考 237。实际一致。
3. 业务失败（断言/编译/其他异常）优先于权限异常 → FAIL；仅在 range 本机夹具上下文凭权限拒绝判 BLOCKED；connect/bind 文案准确，无法区分写“回环权限受限”；`CalledProcessError` 包装行不单独算业务失败；`FileNotFoundError`/ENOENT 缺工具 BLOCKED，一般 `OSError` 启动失败 FAIL。实际一致。
4. 原始、斜杠、repr 双反斜杠、大小写、带空格、长路径（超过原截断宽度）及回退选中 JDK/仓库/临时/主目录均在最终输出替换为脱敏标签，无哨兵残留；实际一致。

## 验收与验证结果

| 验证 | 预期 | 实际 | 退出码 | 耗时 |
| --- | --- | --- | --- | --- |
| `.\.venv\Scripts\python.exe -B -m unittest discover -s android/tests -p test_run_jvm.py -v` | 30 项通过 | 30/30 OK（原 22 项保留 + 8 项返工覆盖） | 0 | 外层 340ms；内部 0.125s |
| `.\.venv\Scripts\python.exe -B android/tests/run_jvm.py --suite all --dry-run` | 计划 parser→a09→range，不探测/不拉起进程 | 3 项顺序正确 | 0 | 外层 206ms |
| `.\.venv\Scripts\python.exe -B android/tests/run_jvm.py --doctor` | 只读分栏诊断 | JAVA_HOME JDK17 与 PATH JDK21 差异；SDK/Wrapper 缺口未变；只读结论 | 0 | 外层 634ms |
| `.\.venv\Scripts\python.exe -B android/tests/run_jvm.py --suite all` | 真实离线一次运行 | 3 PASS / 0 FAIL / 0 BLOCKED（parser 0.97s、a09 6.39s、range 4.45s，总 11.82s），本机未被拒绝回环，未改写或复跑 | 0 | 外层 12457ms |
| `.\.venv\Scripts\python.exe -B scripts\scan_leaks.py` | 无泄露 | `scan_leaks: 0 issues` | 0 | 外层 570ms |
| `.\scripts\workspace_audit.ps1` | 无新增问题 | `106 documents checked, 0 issues` | 0 | 外层 5220ms |
| `git diff --check` | 无空白错误 | 无输出（仅既有其他/已跟踪文档 LF→CRLF 提示，非本单文件） | 0 | 120ms |
| `git status --short --untracked-files=all` | 仅本单白名单新增/修改 | 本单为 `run_jvm.py`、`test_run_jvm.py`、`handoff-R003.md` 未跟踪新增/改动；其余 65 行为既有/他单未提交变动，未暂存未触碰 | 0 | 104ms |
| 虚拟环境独立静态核对（UTF-8/BOM/尾空白/语法/本地路径/脱敏/快照差异） | 全部通过 | 3 文件 UTF-8 无 BOM、无尾空白、Python AST 语法通过；交接 ≤100 行；快照/哈希吻合；无真实本地路径/用户名；脱敏哨兵已清除 | 0 | 236ms |

## 未验证、阻塞与边界

- 未更改 Java、`check_*.py`、Gradle、CI、业务源码、依赖或设备数据；未运行 Gradle/编译 APK/签名/ADB/模拟器/联网。
- 本机真实沙箱未拒绝回环，故真实 BLOCKED 分支未在本机复验；相关分支由合成反例测试覆盖，不冒充实机证据。
- 237 为脚本参考计数，本次校验的是六组脚本摘要与状态，不等同于逐个复算全部 Java 断言实现。
- 未依赖或改动 007A 新样本与计数；原 22 项测试覆盖保留。

## 回退办法（不执行）

用改前快照字节还原 `android/tests/run_jvm.py` 与 `android/tests/test_run_jvm.py`，删除新增 `docs/plans/engineering-audit/batch-2/handoff-R003.md` 及本单专属临时目录；不触碰其他任务文件，不运行 git 回退/清理命令。
