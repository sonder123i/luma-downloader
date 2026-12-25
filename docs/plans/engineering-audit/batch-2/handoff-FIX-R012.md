# FIX-R012 独立交接 · 更正 MediaChecks 运行环境描述

- 任务单：`docs/plans/engineering-audit/batch-2/FIX-R012.md`；基线 HEAD `7349831460df991b769a8d0bcbab0643299b51ed`（`7349831`）；2026-12-24
- 结论：**本单修正通过（仅文档/CSV/校验脚本与离线核对）**。未操作设备、未改业务源码或其他矩阵/交接，未联网、装依赖或调用设备。
- 更正旧交接 `batch-2/handoff-R012.md` 第 31 行：原文称 `MediaChecks.java:84` 是「离线 JVM 直接调用」有误。实际由 `android/README.md:101` 指定编译转 DEX 后在 Android 模拟器通过 `app_process` 加载运行，依赖 `JoinTracks.java:3,71,80` 的 `android.media`（MediaExtractor/MediaMuxer）；仅 `MediaChecks.java:83-86` 传入三个路径时直接调用 `JoinTracks.join` 并只检查输出文件非空（`length()>0`）。它属 Android 框架组件直接调用，不经过应用任务判定，且本轮未实测。旧交接原样保留，不改写历史。

## 1. 写入范围与哈希

| 相对路径 | 状态/用途 | 改前 SHA-256 | 改后 SHA-256 |
|---|---|---|---|
| `docs/plans/engineering-audit/batch-1/a11-environment.md` | 修正 §1.1、§2.1、§7、§8 并加回归检查 | `68ef1dcc2c8ede46a9d803a7e7dbf498e7cdfc22b96a34241f76714ac2318058` | `cb1f0faafbb5a087f35b57fa5569bd8600f0cab4f9eb251c23ead5de2501c29b` |
| `docs/plans/engineering-audit/batch-1/a11-cases.csv` | 仅 036 的 `preconditions` 与 `blocker` 两格 | `256f647a4cd5de43848d16feda45e325a98356a498a4e5ddcbd9b7a8bd65bba6` | `125a5024a7219a36b6c5ef599d86c9a44779b8cfb61972923fa1f7860bff7e08` |
| `docs/plans/engineering-audit/batch-2/handoff-FIX-R012.md` | 本独立交接（NEW） | — | 免自哈希 |
| `.tmp/batch-2/FIX-R012/` | 改前快照、脚本、临时输出（不交付） | — | — |

- 仅写白名单内两旧文件与新增本交接；原交接 `handoff-R012.md`、`docs/NEXT.md`、其他任务文件和业务代码未动；未执行 git add/commit/stash/reset/clean/push。

## 2. 具体修改与行号

- `a11-environment.md:37`（§1.1）：改为生产入口 `TransferService.java:396-403` 仅在双轨 DASH 请求时调用 `JoinTracks.join`；`MediaChecks` 经 DEX + Android 模拟器 `app_process` 加载（`android/README.md:101`、`JoinTracks.java:3,71,80`），三路径直接调用只查非空（`MediaChecks.java:83-86`），不经过应用任务判定；明确区分桌面 JVM、Android 框架直接调用、应用任务端到端、外部解码比对四种证据；现有直接调用入口可用于组件验证但不能证明应用拒绝截断且本轮未实测，不说完全没有合并入口。
- `a11-environment.md:65`（§2.1 `P-TRUSTED` 行）：把「离线 JVM 直接调用」改为 Android 模拟器 `app_process` 运行 DEX 的框架组件直接调用，补四种证据分开记录及不能替代应用任务端到端证据。
- `a11-environment.md:313` → 现 `:333`（§8 待补项）：同样改述，保留专用入口/授权样片缺口与 `A11-036/037` 受阻条件。
- `a11-environment.md:131,270-318`（§7 校验）：在 `check()` 中增加环境手册与 036 行的运行环境/边界断言（禁止「离线 JVM」旧说法，要求 `app_process`、不经过应用任务、三路径/非空/四种证据），`must_fail` 支持断言原因匹配；保留原 7 个变异并新增第 8 个 `media_checks_runtime_reverted`（内存把 036 改回旧说法，须因指定原因被拒）；自检计数改为 `SELF-TEST 8/8`。
- `a11-cases.csv:37`（A11-036）：仅 `preconditions`、`blocker` 两格更正为 `app_process`/三路径只查非空/应用任务判定边界；`status` 仍 `BLOCKED`、`actual` 仍空；`A11-037` 及其余 38 行未改，编码/CRLF/无引号风格保持。

## 3. 测试与检查结果

- 改前后 CSV 对比（真实运行，`.venv/Scripts/python.exe -B .tmp/batch-2/FIX-R012/verify.py ...`）：exit 0，40 行 14 列、ID 连续唯一、36 BLOCKED、NOT_RUN 仅 002/003/012/038、actual 全空；逐字段差异仅 `A11-036.preconditions` 与 `A11-036.blocker`（均为原含误述字段）；手册与 036 无「离线 JVM」旧说法且均含 `app_process` 与不经过应用任务边界。
- 手册内置完整校验（真实运行，提取 §7 PowerShell here-string 经 stdin）：exit 0，`PASS` 统计 rows=40 / BLOCKED 36 / NOT_RUN 4 / EMULATOR 36 / PHYSICAL 4 / tags 与既有矩阵一致；7 个原反例 + 第 8 个 `media_checks_runtime_reverted` 均 `REJECTED`（8/8，第 8 个原因含 `MediaChecks runtime must not be described`）。
- 静态核对（本单 3 文件 UTF-8/无 BOM/纯 CRLF/无尾空白/无冲突标记/无个人路径与凭据模式/内嵌 Python 可编译）：`.venv/Scripts/python.exe -B .tmp/batch-2/FIX-R012/static_check.py`，exit 0，`ISSUES 0`；改前/改后快照比对：仅手册行 37/65/131/270-318（现到 320 内）与 313→333 及 CSV 036 两格改变，其他行字节不变。

## 4. 收尾命令（依次执行）

- `.\.venv\Scripts\python.exe -B scripts\scan_leaks.py`：exit 0，554 ms，输出 `scan_leaks: 0 issues`（收尾最终状态复跑）。
- `.\scripts\workspace_audit.ps1`（PowerShell，仓库根执行）：exit 0，5240 ms，输出 `111 documents checked, 0 issues`（收尾最终状态复跑；前置一次工作目录不在仓库根的调用未命中脚本，改正路径后成功）。
- `git diff --check`：exit 0，105 ms，无 diff 错误；仅既有其他文件 LF→CRLF 提示（LINK-HANDOFF/NEXT/PROJECT-STATE，非本单）。
- `git status --short --untracked-files=all`：exit 0，119 ms，73 行；含既有其他会话修改/未跟踪底稿与并行新增，以及本单 `a11-environment.md`/`a11-cases.csv` 修改和 `handoff-FIX-R012.md` 新增；其他会话改动只记录未代修。`git diff --name-only` 仅 6 个既有已跟踪文件，不含本单未跟踪文件。

## 5. 未验证范围、阻塞与回退

- 未验证：全部 40 条设备用例仍 NOT_RUN（4）或 BLOCKED（36），无设备实测；未执行 `fixture_https.py`、未生成夹具包/证书/APK、未启动服务、未跑 Gradle/APK 构建或设备媒体检查，未验证真实 B 站 DASH/>60 分钟双轨合并或应用拒绝截断。
- `A11-036/037` 仍 BLOCKED，原因：缺授权/自制 >60 分钟双轨样片与截断反例、未登记使样本真正进入应用 `JoinTracks` 任务流程的专用测试入口；仍需授权样本、明确进入应用的路径、任务状态与轨道核验；现有 `MediaChecks` 组件调用本轮未实测，不能证明应用拒绝截断。不降低标准、不改包型、不填 actual、不要求下载媒体。
- 阻塞/未决：其他并行会话改动（工作树中既有已修改/未跟踪文件）只记录不代修；本单未改公共交接或旧交接。
- 仅回退本单差异（未执行）：用 `.tmp/batch-2/FIX-R012/env.before.md` 与 `cases.before.csv` 覆盖两份白名单文件（或用上方改前 SHA-256 核对），删除 `docs/plans/engineering-audit/batch-2/handoff-FIX-R012.md` 与本单临时目录 `.tmp/batch-2/FIX-R012/`；不动其他会话文件、历史交接或业务代码。
