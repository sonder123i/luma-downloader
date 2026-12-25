# TASK-012 独立交接 · A11 验收环境盘点与设备演练准备

- 任务 ID：TASK-012（第一批范围）
- 基线 HEAD：`7349831`（开工与收尾均核对）；时间：2026-12-24
- 结论：**离线通过（仅准备工作）**。范围：A11 源码/现存 APK/SDK 只读盘点、40 条验收矩阵与校验；未操作设备，真机与模拟器结果全部 NOT_RUN/BLOCKED，不代表 A11 实机通过或可发布。

## 1. 本单文件与哈希

| 相对路径 | 用途 | 改前 SHA-256 | 改后 SHA-256 |
|---|---|---|---|
| `docs/plans/engineering-audit/batch-1/a11-environment.md` | A11 环境盘点、设备演练矩阵与复跑校验命令 | NEW | `4b9240b3bf4a04a16ad1a19d1f7f0fac6a4f36eccf4de4b850c43e765d6ca823` |
| `docs/plans/engineering-audit/batch-1/a11-cases.csv` | UTF-8 验收用例矩阵（40 条，A11-001..A11-040） | NEW | `f3302626292fac675f67af21f4f76294bae909077520273f76f373b600b52021` |
| `docs/plans/engineering-audit/batch-1/handoff-012.md` | 本独立交接 | NEW | 免自哈希 |
| `.tmp/batch-1/012/run-tv7Eco/` | 生成/校验临时脚本（gen_csv.py、validate_cases.py），不交付 | — | 免哈希 |

未修改任何既有文件。开工时 `docs/NEXT.md`、`docs/README.md` 已修改，审计文档/数据为既有未跟踪；收尾时其他并行会话另行改动了 `ROADMAP.md`、`docs/LINK-HANDOFF.md`、`docs/MASTER-PLAN.md`、`docs/NEXT.md`、`docs/PROJECT-STATE.md`、`docs/README.md`，并新增 `android/tests/run_jvm.py`、`android/tests/test_run_jvm.py`、`handoff-003/005/008.md` 等，均非本单改动。未执行 git add/commit/stash/restore/reset/clean/push。

## 2. 关键事实、复核位置与禁止推断

- APK 实测（仅静态）：`build/a11/Link-A11-android.apk`，2,796,316 B，SHA-256 `1c6c3f6f...`；ZIP ABI 4 种（arm64-v8a/armeabi-v7a/x86/x86_64）；aapt：`app.link.mobile`、versionCode 11、versionName `0.11.0-a11`、min 29/target 35/compile 37（exit 0）；apksigner 0.9：v2 有效、v1/v3/v3.1/v4 无效，证书 SHA-256 `a9c2bf81...`，开发签名标志=是（exit 0）；zipalign `-c -P 16 4` 通过（exit 0）。
- 工具/环境：`ANDROID_HOME`/`ANDROID_SDK_ROOT` 当前为空，SDK 位于 `E:\AndroidSdk`；build-tools 34/35/36 均有 aapt/apksigner/zipalign，但不在当前 PATH，使用 36.0.0 完整路径；未安装/未重签/未解包执行。SDK 已查位置有 API 30（default x86_64、google_apis arm64-v8a）与 API 35 default x86_64 的 `system.img`；未发现 API 29、API 36、Android 15 ARM64 镜像（仅“已查位置未发现”）。
- 源码依据：`android/build.gradle.kts:8-58`（应用 ID/版本/min29/target35/compile37，debug/release 均绑 dev 签名）；`android/AndroidManifest.xml:1-24`（权限、单顶分享入口、dataSync 服务）；`TransferService.java:471-479`（onTimeout 停服）；`LinkViewModel.kt:62,647-746,956-960`（单分集、批量、筛选）；`MainActivity.kt:151-168,178-180`（分享冷/热入口、840dp 双栏）；`android/tests/fixture_https.py`（固定样本/ETag 回环夹具，96 MiB 合成二进制不可播放）。
- 历史证据：`android/checks.json` 仍为 A10（0.10.0-a10/versionCode 10）；`docs/PROJECT-STATE.md:15`（收尾时行号）的 Link15 超时等属旧 A10 快照；`android/README.md` A08–A10 同为历史。**不得把 A10 历史写成 A11 通过。**
- 矩阵统计：40 条；evidence_type EMULATOR 36 / PHYSICAL 4；scope CURRENT 22 / REGRESSION 13 / FUTURE 5；status NOT_RUN 26 / BLOCKED 14；actual 全空；BLOCKED 均含具体原因与恢复条件。第一轮五个优先 ID：`A11-002`、`A11-009`、`A11-015`、`A11-016`、`A11-027`。
- 依赖与边界：发布中断/权限异常注入依赖 **TASK-001**（`A11-031`–`A11-033` 已标 BLOCKED）；正式签候选、同签第二版本、异签包依赖 **TASK-003/TASK-004**（`A11-006`–`A11-008` BLOCKED）；`A11-013`/`A11-014` 为后续能力，不记为当前缺陷；`A11-026` 依赖内容/ETag 可切换隔离夹具；长样片与自然 6h 超时依赖新夹具与授权窗口。
- **禁止推断**：zipalign/静态验签通过不等于 ELF 16 KB 段兼容或设备可运行；镜像/夹具文件存在不等于可启动；未获设备授权不等于没有设备；未证明现存 APK 与当前源码逐字对应；开发签名不等于可发布。

## 3. 验收检查（先草稿，再执行并填回）

| 检查 | 命令（仓库根） | 预期 | 实际 | 退出码 | 耗时 | 结果 |
|---|---|---|---|---|---|---|
| CSV 结构/内容校验 | 环境手册 §7 PowerShell here-string 命令；临时等价脚本 `.tmp/batch-1/012/run-tv7Eco/validate_cases.py` | 40 条全断言通过，统计一致 | `PASS rows=40 header_cols=14 ids=A11-001..A11-040`；evidence EMULATOR 36 / PHYSICAL 4；scope CURRENT 22 / REGRESSION 13 / FUTURE 5；status BLOCKED 14 / NOT_RUN 26；trailing_ws_rows 0；文档 PowerShell 命令同样 PASS | 0 | 105 ms | PASS |
| 自身文件编码/行尾/语法 | venv python -B 检查新增文件 UTF-8、无 BOM、无行尾空白、无本地坏链接/临时脚本语法 | 全部通过 | `PASS own_files=3 utf8=3 bom=0 trailing_ws=0 local_links=ok temp_script_syntax=ok` | 0 | 111 ms | PASS |
| 泄漏扫描（静态） | `.\.venv\Scripts\python.exe -B scripts\scan_leaks.py` | exit 0，无新增敏感信息 | `scan_leaks: 0 issues` | 0 | 537 ms | PASS |
| 工作区审计（静态） | `.\scripts\workspace_audit.ps1` | exit 0 | `97 documents checked, 0 issues` | 0 | 5038 ms | PASS |
| diff 空白检查（静态） | `git diff --check` | 无输出 exit 0（不含未跟踪文件） | 无 diff 错误；仅 LF/CRLF 提示来自既有/其他会话文件（docs/LINK-HANDOFF.md、docs/NEXT.md、docs/PROJECT-STATE.md），不在本单文件 | 0 | 110 ms | PASS |
| 工作树状态（静态） | `git status --short --untracked-files=all` | 基线 + 本单 3 个新增文件 | 56 行；含既有底稿/其他会话改动（ROADMAP、MASTER-PLAN、LINK-HANDOFF、NEXT、PROJECT-STATE、README、run_jvm 测试、handoff-003/005/008 等）及本单 3 个新文件 | 0 | 99 ms | PASS（本单变更核对） |

- 中间失败（真实，非模拟）：首版矩阵校验 exit 1，原因为 `A11-031`/`A11-032`/`A11-033` 的 blocker 缺“恢复条件”字样；补齐后重跑通过。未删除断言或弱化校验。
- 模拟失败与真实失败分开：本单未运行设备，不存在设备侧模拟失败记录；全部设备结果为 NOT_RUN/BLOCKED，未填虚假退出码。

## 4. 未验证项、阻塞与建议

- 未验证：所有真机/模拟器安装、升级、分享、B 站、下载恢复、Android 15 超时、媒体库发布、长时媒体、SAF/大字体/宽屏及 ELF 16 KB 段检查；`A11-001`–`A11-040` 全部未在设备执行。
- 阻塞与恢复：Android 10 缺环境/授权；Android 16 缺镜像/授权；Android 15/国内厂商 ARM64 缺获授权真机；TASK-001 缺故障注入点；TASK-003/004 缺正式签与双版本/异签包；长样片、内容切换夹具与 >6h 夹具未准备。条件见环境手册 §8。
- 建议下一步：获得设备授权后先跑 `A11-002`、`A11-009`、`A11-015`、`A11-016`、`A11-027`；同时由主控安排 TASK-001/003/004 的夹具与签名输入。
- 只撤回本单改动：仅删除上述 3 个新增文件（`handoff-012.md` 最后），以及 `.tmp/batch-1/012/` 下本单临时子目录；不触碰其他会话改动、既有审计底稿或任何设备/产品数据。本单未执行回退。

## 5. 最希望主控复核的两个风险

1. 用例预期是否与产品现状/后续边界一致，重点核对 `A11-012`（B 站单分集与画质）、`A11-030`/`A11-027`（锁屏与 FGS 超时语义）、`A11-026`（ETag/内容变化）、`A11-034`（同名 MediaStore 命名）及 `A11-035`（空间不足落点）。
2. 现存 A11 仅为开发签名 APK，静态验签/zipalign 与旧 A10 记录都不能证明真机运行、升级保留、16 KB ELF 兼容或发布资格；后续设备证据必须按矩阵独立填写，不能沿用离线结论。
