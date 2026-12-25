# TASK-007A 交接　双端分享解析的第一组共享测试向量

- 任务：TASK-007A（v1 共同子集，新增任务；不等于五类跨端契约全部通过）。
- 基线：`7349831`（开工与收尾均核对）；工作区原有前批脏项保持不动。
- 写入范围：只新增白名单内 4 个文件；`.tmp/batch-2/TASK-007A/` 仅本轮随机子目录。

## 改动文件与 SHA-256

| 路径 | 状态 | 改前 | 改后 |
| --- | --- | --- | --- |
| `tests/fixtures/contracts/share-routing-v1.json` | NEW | 不存在 | `da8c46374a6261fa81d06681eb219806f58ee07f9f9483d8e11511fc267c548b` |
| `tests/test_share_routing_contract.py` | NEW | 不存在 | `029eb433c871a8f2df5bda5b594683bb26a94503345968a525512ab57b4bb970` |
| `android/tests/check_share_routing_contract.py` | NEW | 不存在 | `9d849c769c146f8bd253f9b61d354bb122f6290ab0a13ebaf1b87ef99e45e714` |
| `docs/plans/engineering-audit/batch-2/handoff-TASK-007A.md` | NEW | 不存在 | 交接自身免哈希 |

输入快照哈希已保留于本单临时目录（`input-snapshot.sha256`），复核源码与旧夹具未改动。

## 向量内容

- `version`: 1；共 15 个唯一 ID：`mixed-punctuation`、`blank-lines-line-numbers`、`duplicate-url-first-wins`、`duplicate-netdisk-same-code`、`multiple-urls-same-line`、`no-url-text`、`invalid-url-userinfo`、`invalid-url-port-range`、`public-direct-links`、`netdisk-sources`、`query-and-inline-marker`、`marker-next-line`、`marker-separated-from-video`、`mixed-issue-and-success`、`duplicate-conflicting-codes`。
- 比较字段仅共同语义：成功 `line/source/url/has_password`，失败 `line/code`；不存真实链接、账号、凭据，提取信息只用合成标记且预期只留存在布尔。
- 覆盖：中文标点/尾标点/括号、空行行号、重复保留首次、同行多 URL 顺序、无 URL、非法 URL（用户信息/越界端口）、公开直链、五类网盘来源、查询保留与同行/下一行提取码、视频不附着提取码、错误与成功共存、重复不同提取码冲突。
- LF 与 CRLF 各跑全部 15 例：Windows 30 次真实 `parse_with_bt`；Android 30 次真实 Java 进程（另 3 次合成反例进程）；每轮只编译 1 次。

## 关键符号与行号

- Windows：`validate_vector` `tests/test_share_routing_contract.py:120`，`normalize_windows`:166，`compare_rows`:183，`run_windows_case`:196，`ShareRoutingContractTests`:211。
- Android：`validate_vector` `android/tests/check_share_routing_contract.py:153`，`resolve_jdk`:273，`run_java_case`:333，`_compile`:358，`_check_negative_vectors`:386，`main`:434。
- 向量顶层 `version`/`cases`：`tests/fixtures/contracts/share-routing-v1.json:2-3`。

## 修前/修后与反例（合成/真实测试区分）

- 修前实际：三份目标文件均不存在（NEW）；旧 `android/tests/check_parser.py` 只验证旧 10 行夹具与 6 路由，不读取新向量，不能作为本单 Java 证据。
- 修后预期与实际（真实测试）：Windows unittest 4 项通过（15 例 LF+CRLF 共 30 次，校验与负例通过）；Android 真实 JDK 21 编译 1 次、30 次正例+3 次负例 Java 进程全部通过（`PASS ... cases=15 newline_runs=30 java_cases=30 negative_runs=3 validation_negatives=7 jdk_major=21`）。
- 合成反例（两端实际均识别）：内存副本改期望行号→`field=line error=mismatch`；改期望来源→`field=source error=mismatch`；删期望末项→`field=rows error=count_mismatch`。
- 结构反例（两端校验均拒绝，7 类）：版本非 1、空 cases、重复 ID、空 lines、缺字段（case 缺 intent / 结果缺 url）、非法结果结构（结果夹带额外字段）；错误消息只含 case/id/索引/字段/类别，不含链接或提取码值。
- 未决差异：本 v1 共同子集内两端输出一致，未发现需主控裁决的差异。未覆盖且不据此下结论：BT/magnet、Telegram、Dropbox、MEGA 片段密钥、协议拒绝码（如 ftp）、ASCII 尾标点、粘连中文提取码、下载能力判定等非本子集行为。

## 可复跑命令（项目虚拟环境，离线）

| 命令 | 退出码 | 耗时 | 结果 |
| --- | --- | --- | --- |
| `.\.venv\Scripts\python.exe -B -m unittest tests.test_share_routing_contract -v` | 0 | 0.28s | 4 tests OK |
| `.\.venv\Scripts\python.exe -B android\tests\check_share_routing_contract.py` | 0 | 3.58s | PASS 15 例×2 换行，JDK 21 |
| `.\.venv\Scripts\python.exe -B android\tests\check_parser.py` | 0 | 0.92s | PASS 旧 10 行夹具+6 路由（旧兼容） |

- 运行环境：仅在命令进程内设置 `TEMP/TMP/TMPDIR=.tmp/batch-2/TASK-007A/run-28Ui40`、`PYTHONDONTWRITEBYTECODE=1`；Android 选用 PATH 中成对同目录 JDK 21（java/javac 版本核验一致），编译/运行临时目录为该任务目录下随机 `run-*`。

## 收尾检查（草稿后执行）

| 命令 | 退出码 | 耗时 | 摘要 |
| --- | --- | --- | --- |
| `.\.venv\Scripts\python.exe -B scripts\scan_leaks.py` | 0 | 0.56s | `0 issues` |
| `.\scripts\workspace_audit.ps1` | 0 | 5.71s | 104 docs checked, `0 issues` |
| `git diff --check` | 0 | 0.13s | 无输出错误；仅既有文档 LF/CRLF 提示 |
| `git status --short --untracked-files=all` | 0 | 0.13s | 仅前批已有改动/未跟踪项加本单 4 个新路径 |

## 静态/独立核对

- 独立读取脚本（`.tmp/batch-2/TASK-007A/run-28Ui40/selfcheck.py`）退出 0：4 文件 UTF-8/无 BOM/无尾空白/无本地绝对路径；Python AST+compile 语法通过；JSON 格式与 15 唯一 ID 通过；预期无原始提取码或值；改前输入快照哈希全部一致；交接 67 行（≤100）。
- 未跟踪文件不在 `git diff --check` 范围，已由上述独立检查覆盖；`scan_leaks` 覆盖 docs/android/scripts，不含 `tests/` 新文件。

## 未验证、阻塞与回退

- 静态检查/离线 JVM 证据，不含 Android SDK 构建、真机、真实分享、联网或性能验证；未接入 CI、未改业务代码、原测试、工作流或 Git 暂存区。
- 阻塞：无。上表 Android 用户态 JDK 21 离线编译不依赖设备；未验项需后续专门验收，不影响本单离线结论。
- 回退办法（不执行）：仅删除本单 4 个新增文件；不触碰既有脏项、旧夹具与原测试。
