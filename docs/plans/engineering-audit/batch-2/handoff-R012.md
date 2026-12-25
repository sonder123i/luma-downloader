# R012 独立交接 · A11 用例环境前提与包型修订

- 任务编号：R012（TASK-012 第一批返工）；基线 HEAD `7349831`；时间 2026-12-24
- 结论：**离线准备通过（仅手册/CSV 与离线校验）**。未操作设备、未改业务源码、未执行 `fixture_https.py`、未生成密钥/夹具包/APK、未启动服务；全部设备结果仍 NOT_RUN/BLOCKED，不代表 A11 实机通过或可发布。

## 1. 改动文件与哈希

| 相对路径 | 用途 | 改前 SHA-256 | 改后 SHA-256 |
|---|---|---|---|
| `docs/plans/engineering-audit/batch-1/a11-environment.md` | 增补包型/网络/证书分组表、源码核对、恢复前提、待补项、校验命令 | `4b9240b3bf4a04a16ad1a19d1f7f0fac6a4f36eccf4de4b850c43e765d6ca823` | `68ef1dcc2c8ede46a9d803a7e7dbf498e7cdfc22b96a34241f76714ac2318058` |
| `docs/plans/engineering-audit/batch-1/a11-cases.csv` | 40 行原 ID/14 列不变；加 `【包型:P-*】`、修正前提/状态/分支/清理 | `f3302626292fac675f67af21f4f76294bae909077520273f76f373b600b52021` | `256f647a4cd5de43848d16feda45e325a98356a498a4e5ddcbd9b7a8bd65bba6` |
| `docs/plans/engineering-audit/batch-2/handoff-R012.md` | 本独立交接 | NEW | 免自哈希 |
| `.tmp/batch-2/R012/run-1798073475-12208/` | 改前快照/更新与校验脚本/抽取值/临时输出 | — | 不交付 |

- 仅改白名单内两旧文件并新增本交接；旧 `batch-1/handoff-012.md`、`docs/NEXT.md`、其他任务文件和业务源码未动。快照与改后哈希按原始字节（`Get-FileHash`/`sha256sum`）核对后写回。未执行 git add/commit/stash/reset/clean/push。

## 2. 关键修改、符号与复核位置

- **包型分组表（手册 §2.1，第 53 行起）**：`P-ORIG`（原开发签 `app.link.mobile`，A11-001–005/012/038，7 条）、`P-FIXTURE`（隔离夹具 `app.link.mobile.fixture`，23 条）、`P-INJECT`（031–033）、`P-RELEASE`（006）、`P-UPGRADE`（007–008）、`P-FUTURE`（013–014）、`P-TRUSTED`（036–037，需另备可信样本）。每行 CSV `preconditions` 前缀唯一标识与表可互查。
- **原包与本地测试证书不混用**：手册 §2.1 与 §1.1 记明 `android/AndroidManifest.xml:1-24`/`build.gradle.kts:8-58` 原包无 `networkSecurityConfig`/测试证书；`android/tests/fixture_https.py:55-98` 另建夹具包（独立 application ID、仅信任 `@xml/fixture`、证书 CN/SAN=`10.0.2.2`、`-days 1`），`fixture_https.py:193-204` 仅监听宿主 `127.0.0.1:18443`，`:167-171` 的 412 与 `:21-31` 的 1536×0.06≈92 秒/1800 秒循环均已写入前提。后续夹具包须另记包/证书摘要、有效期、DEX/业务差异与局限；夹具传输成功不计为原包完整验收。
- **状态重算（旧 26 NOT_RUN/14 BLOCKED 作废）**：新 **4 NOT_RUN**（`A11-002`、`003`、`012`、`038`：环境/原包前提齐，仅需设备授权执行）/ **36 BLOCKED**（均含具体原因+恢复条件）。由旧 NOT_RUN 改 BLOCKED 的 22 个：`A11-009`–`011`、`013`–`025`（除 012，含 013/014）、`027`、`029`、`034`、`035`、`039`、`040`；原 14 个 BLOCKED 保持（001/004/005/006/007/008/026/028/030/031/032/033/036/037）。`scope` 仍 CURRENT 22/REGRESSION 13/FUTURE 5；evidence 仍 EMULATOR 36/PHYSICAL 4；`actual` 全空。
- **逐条复核结果**（CSV 行见对应 ID；手册 §1.1 第 32 行、§7 第 114 行）：
  - `A11-009`：冷启动前须 PID/进程不存在并记录，分享后新 PID 才计冷启动；划掉最近任务不算进程消失；缺 `P-FIXTURE` 及其证书有效期→BLOCKED。
  - `A11-015`：仅 `P-FIXTURE` 无外部播放器前提；只验证成品 URI 可读与 SHA-256，合成非媒体不要求播放器播放成功；BLOCKED。
  - `A11-017→018`：系统回收需 PID 为空与系统 kill 原因（区别于用户强停）；017 清理明确「A11-018 完成前不得移除任务/清理断点」；018 续接同一状态、按最近持久化断点逐字节核对 Range/If-Range，拒绝 UI 四舍五入 MB 或已接收字节替代；BLOCKED。
  - `A11-019→020`：用户强停需可核对操作/时间记录、PID 结束；019/020 同样不得提前清理；020 以持久化断点核对 Range；BLOCKED。
  - `A11-021`/`A11-016`：未加密重开只能重新导入检查断点，不自动续传；016 暂停/继续偏移按持久化断点；重新导入按 Range 实测记录，不要求错误地从 0 重下；BLOCKED。
  - `A11-026`：缺 `P-FIXTURE` 与内容/ETag 切换变体；按 `RangeFile.java:204-214` 分 412 安全失败（提示来源异常，不要求自动重下）、200 无 Content-Range 从头下完整新内容、416/206 校验不符重置偏移重试；均不得拼接旧前缀；BLOCKED。
  - `A11-027`：要求勾选「加密保存此直链，重启后可继续」、应用数据/密钥未清、`id.sealed` 可经 `ResumeLink.open` 解密并校验 id/https；已加密分支点击「恢复下载」（`TaskSnapshot.java:94`、`LinkViewModel.kt:1128-1148`）核对持久化断点；另列未加密分支只能重新导入按断点续传/检查；区分真实系统 `onTimeout`（`TransferService.java:471-479`）与主动停服/强停；BLOCKED 于夹具包、证书与缩短超时实例。
  - `A11-028`/`030`：028 写明现有 96 MiB≈92 秒、serve 循环≈30 分钟，需 >6 小时限速夹具与授权窗口，区分传输耗时/服务存活/系统时限；030 实体机不可用 `10.0.2.2` 本地证书（证书一天、仅宿主 127.0.0.1:18443），须授权可达端点与匹配测试包及 10–15 分钟限速夹具，禁止公网开放/关校验/导入系统根证书；均 BLOCKED。
  - `A11-036`/`037`：`TransferService.java:396-403` 仅双轨 B 站 DASH 请求调用 `JoinTracks`，`MediaChecks.java:84` 仅离线 JVM，不是应用入口；已要求明确并登记样本进入应用 `JoinTracks` 的专用测试入口/授权路径，外部工具检出截断不记为应用已拒绝截断；均 BLOCKED。
  - `A11-031`–`033` 保持 BLOCKED，明确 TASK-001 注入测试包（`P-INJECT`）与隔离路径，禁止手工卡时间；未新增行。
- **清理边界**：各下载/媒体库/锁屏行清理均写「按授权在隔离环境移除本次任务并单独删除本次成品/临时文件」，不假定移除任务同时删成品；成对用例仅后项完成后清理。

## 3. 验收与检查结果

| 检查 | 命令/方式 | 预期 | 实际 | 退出码 | 耗时 | 结果 |
|---|---|---|---|---|---|---|
| 改前反例（真实运行） | `R012/.../validate_cases.py <改前快照> <改前手册>` | 新校验拒绝旧版 | `AssertionError: package type P-RELEASE not documented in environment manual table`；旧计数 26/14 | 1 | 72 ms | PASS（反例被拒） |
| 修后 CSV+手册校验（真实） | `R012/.../validate_cases.py <新CSV> <新手册>`（虚拟环境 `python -B`） | PASS+7/7反例拒绝 | `PASS rows=40 ... NOT_RUN 4/BLOCKED 36`；7/7 `REJECTED`（漏包型、缺恢复前提、冲突状态、缺恢复条件、提前清理、原包混本地证书、无 Join 入口） | 0 | 77 ms | PASS |
| 手册内可复跑命令（真实） | 抽取手册 §7 PowerShell here-string，`python -B - <csv> <manual>` | 同上 | `PASS`+`SELF-TEST 7/7 rejected as expected` | 0 | 79 ms | PASS |
| 自身文件静态核对（静态） | 虚拟环境检查 UTF-8/无 BOM/尾空白/无敏感/脚本语法/内联编译 | 无问题 | issues=0（仅手册内校验代码含 `https://` 字面量用于拒绝真实 URL；CSV 无 URL）；manual 321 行、CSV 40 数据行 | 0 | — | PASS |
| 泄漏扫描（静态） | `.\.venv\Scripts\python.exe -B scripts\scan_leaks.py` | exit 0 | `scan_leaks: 0 issues` | 0 | 529 ms | PASS |
| 工作区审计（静态） | `.\scripts\workspace_audit.ps1` | exit 0 | `107 documents checked, 0 issues` | 0 | 5030 ms | PASS |
| `git diff --check`（静态） | 仓库根执行 | 无输出 exit 0（不含未跟踪文件） | 无 diff 错误；仅既有/其他会话文件 LF→CRLF 提示（LINK-HANDOFF/NEXT/PROJECT-STATE），不属本单 | 0 | 91 ms | PASS |
| `git status --short --untracked-files=all`（静态） | 仓库根执行 | 基线+本单白名单 | 69 行；含既有底稿/其他会话改动及本单 `a11-environment.md`/`a11-cases.csv` 修改与 `handoff-R012.md` 新增 | 0 | 79 ms | PASS（本单变更核对） |

- 三类区分：真实运行 = 上述虚拟环境校验/反例；合成反例 = 7 个内存单行变异；静态检查 = 文件编码/schema/泄漏/工作区审计；设备行为 = **全部 NOT_RUN 或 BLOCKED**，无任何设备实测或退出码。
- 未运行：`fixture_https.py`、`apksigner`、设备/ADB、网络/服务、业务源码构建与测试；未改 `any` 既有历史检查。

## 4. 未验证项、阻塞、回退与风险

- 未验证：40 条全部未在设备执行；夹具包未构建/未登记摘要与证书有效期，未验证业务/DEX 差异；正式签候选/升级/异签包未提供；TASK-001 注入点未提供；>6h/10–15 分钟限速夹具、内容切换变体、>60 分钟双轨样片/截断反例与 JoinTracks 专用入口均未提供；无 Android 10、Android 16、国内厂商 ARM64/Android 15 真机与设备授权。
- 回退办法（未执行）：仅将 `a11-environment.md`、`a11-cases.csv` 恢复为快照原件（`R012/.../env.before.md`、`cases.before.csv`，哈希见上）并删除本交接与 `.tmp/batch-2/R012/`；不触碰其他会话文件与历史交接。
- 最希望主控复核的两个风险：① `P-FIXTURE`/`P-INJECT`/`P-UPGRADE` 包名、摘要、证书有效期与 DEX 差异尚未真实生成，后续不得把夹具/注入包结果误并入原包完整验收；② A11-026/027/036/037 的响应分支、密文恢复与 JoinTracks 入口依赖后续专用夹具/入口，若只按旧步骤跑会高估结论，必须按新行前提与受阻条件复核。
