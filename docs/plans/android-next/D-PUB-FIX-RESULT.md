# D-PUB-01 修复与最小复验结果（2026-12-24）

结论：**D-PUB-01 已修复并完成离线 + 专用隔离模拟器最小复验**。只改 `Publication.java`、`MediaPublication.java`、`TaskSnapshot.java`、`TransferService.java` 及直接测试 `android/tests/PublicationChecks.java`，未改 `publication.v1` 格式版本、未改 UI 结构（复用原“移除任务和临时文件”按钮与确认弹窗）、未碰 `dist`/正式签名/提交与暂存，未操作任何 MuMu 或其它 AVD。漫画线保持暂停。

## 1. 根因与真实现场（模拟器 + 临时诊断日志实证）

- 原实现 `MediaPublication.publish()` 只把 `DISPLAY_NAME` 改成 `p.name` 并直接 `resolver.update`；`MediaPublication.inspect()` 对非 pending 行也要求 `display` 名匹配。`Publication.recover()` 在 `size>=0` 时 `finish()` 失败直接返回 `CHECK`，而 `TaskSnapshot.checking` 所有按钮全 `false`、`TransferService.discardLocked` 明确拒绝有 journal 的任务，形成永久死锁。
- 在 API 30 隔离 AVD 上抓取到的精确机制（`MediaProvider` 日志 + 临时只读诊断包）：
  1. MediaProvider 在 `update` 中**先做物理 `Os.rename`**（`.pending-link-...` → 目标名）**再执行 SQL UPDATE**；SQL 撞 `UNIQUE constraint failed: files._data (code 2067)` 后事务回滚，但物理文件已改名落在目标路径。
  2. 如果目标路径有孤儿 `_data` 记录指向别的包（或 `owner_package_name=NULL`），普通应用在 Scoped Storage 下**查不到该行**（诊断实测：`Downloads` 查询 `count=0`、`Files` URI 查询 `count=0`、直接 `FileInputStream` 打开报 `EACCES`），所以“认领孤儿行 URI”不可行（认领了也无法读取/打开）。
  3. 冲突后我们原来的 pending 行变成悬空壳（`.pending` 物理文件已被挪走），`openFileDescriptor().getStatSize()` 抛 `FileNotFoundException: ENOENT`，或被 MediaStore 扫描清理/重建行。完整下载字节仍 100% 保留在应用私有 `files/transfers/<id>/primary`（或双轨 `joined.mp4`）。

## 2. 最小修复点

1. **发布改名避让且单次原子尝试**（`MediaPublication.java`）：
   - 新增 `Publication.candidate(int)`：`name`、`name (1).ext`…`name (31).ext`。
   - `publish` 按候选顺序用公共目录 `File.exists()`（含孤儿文件占位）和可见 `DISPLAY_NAME` 查询避让占用名；**只执行一次 `resolver.update`**，遇到 `RuntimeException` 立即抛出专用的 `Publication.RenameConflict`，绝不对同一 pending 行二次 update（避免物理已移走、数据库再改名的撕裂）。
2. **本地已验证字节自动重建收尾**（`Publication.java`）：
   - `create` 遇到 `RenameConflict` 且本地源文件（`joined.mp4` / `primary`）存在且大小、SHA-256 与 journal 完全一致时，当场走 `recoverPublished`（最多 4 次候选尝试）用本地源字节写入新的自有行并发布、写索引、清理 journal。
   - `recover`（打开应用/进入任务页触发）在原行不可读（`input` 返回 null 或抛异常）且本地源文件哈希匹配时同样执行重建；成功前先把新 `uri/size/hash` `save()` 回 journal，崩溃可安全续跑；重建时只尽力取消带精确随机 UUID marker 的自有 pending 壳行，绝不触碰非 pending 文件或外部文件。
   - 原行可读或其它故障（如索引提交失败、权限、字节不匹配）仍走原 `finish`/`CHECK` 语义，**原有 17 个故障注入场景语义全部保留**。
3. **CHECK 卡片安全出口**（`TaskSnapshot.java`、`TransferService.java`、`MediaPublication.java`）：
   - `TaskSnapshot.checking` 开放 `canDiscard=true`（文案明确“不删除已落盘成品”），`recovery()` 对“成品待核对”前缀早退，不伪装成续传。
   - `TransferService.discardLocked` 对带 journal 但无活跃写入者/写入队列的任务开放用户确认后的移除：尽力取消自有 pending 行（失败不阻塞退出），只清理私有临时目录与索引记录，**绝不删除公共目录任何文件**。复用原有“移除任务和临时文件”按钮与既有确认弹窗，未改 UI 结构。

## 3. 改前失败与改后通过实际值

### 离线 JVM（项目 `.venv` + `-B`）

- 改前新测试先行：`PublicationChecks` 新增候选命名与 stranded 恢复断言后，在旧源码上运行 `.venv\Scripts\python.exe -B android/tests/check_publication.py` **失败退出码 1**（`找不到符号 方法 candidate(int)`，编译失败 4 处）；后续迭代中又先复现出 `strandedShell`（`ENOENT`）恢复断言失败。
- 改后最终值：
  - `.venv\Scripts\python.exe -B android/tests/check_publication.py` → `PASS 17 publication scenarios + invalid journal, card, receipt, stranded rename`，**exit 0**（含当场重建、悬空壳 `ENOENT` 重建、损坏/缺失本地源保持 CHECK 反例）。
  - `.venv\Scripts\python.exe -B android/tests/check_recovery.py` → `PASS 60 recovery checks`，**exit 0**。
  - 未全套重跑其它离线单测，未重审 M01，未重跑 A13/A15 无关测试。

### 隔离构建（按 A12B 第 2 节）

- 全部构建在 `build/android-next/DPUB/<时间戳>` **全新隔离目录**（白名单复制，独立 `ANDROID_USER_HOME`，仅子进程环境变量，串行不并发），测试包名 `app.link.mobile.fixture`，Debug 变体，证书 SHA-256 `00fa2574…`（与旧测试包相同，用于覆盖升级保留卡死现场）。
- 构建中出现过的局部问题与处置：
  - 首次构建 D8 `OutOfMemoryError`（Kotlin daemon 并发占内存），后续在隔离副本 `gradle.properties` 调为 `org.gradle.parallel=false`、`workers.max=1`、Kotlin in-process（仓库原构建文件未改）。
  - 中间一次构建暴露 `Row` 未写全类名（`Publication.Row`）与 `cancelForDiscard` `catch IOException` 不可达编译错，修正后通过。
- **最终交付验证包**（不含任何诊断日志）：
  - 目录：`build/android-next/DPUB/20261224-203525/`
  - APK：`build/android-next/DPUB/20261224-203525/build/a11/Link-A11-android.apk`
  - 大小：63,957,023 B；SHA-256：`bbaa366e6c678c78d6852e47f2105896e23998912dd3e88abf33ae04fe7237c5`
  - `build.py` 退出码 0（74.6s），输入摘要 `f2b87b316c883e990ccfadb72a79cc330cc951ae5c1b68b4e7c7b6d0c632b178`（58 个白名单文件）。

### 专用隔离模拟器实测（仅 `LumaIso30`，API 30 x86_64，`emulator-5586`）

孤儿行注入方法：在该专用 AVD 的 `external.db` 中临时旁路仅有 MediaProvider 进程才实现的 `_INSERT/_UPDATE/_DELETE` 触发器插入孤儿 `_data` 行，**插入后立即原样恢复全部 3 个触发器**（已在断言中核对触发器完整）。回环 HTTPS 为 `127.0.0.1:18443` + 自签 `10.0.2.2` 证书。

| 场景 | 改前实际值 | 改后实际值（最终包 `bbaa366e…`） |
| --- | --- | --- |
| D-PUB-01 存量卡死恢复（C1） | 旧包 `06f67892…`：任务报“下载或合并未完成，请检查网络、存储空间后重试。”，`publication.v1` 保留悬空 URI，logcat 有 `UNIQUE constraint failed: files._data`，重开后 UI 显示“成品待核对”，`enabled_card_buttons=[]`（见 `EMU/dpub01-before.json`、`EMU/dpub01-before-clean.json`） | 覆盖安装修复包后自动恢复：`status=已完成 · Download / Link`，`.file=content://media/external/downloads/125`（落盘 `A08-queue-three (2).webm`，SHA-256 `bdae754b…` 与样本完全一致），`journal_cleared=true`，UI 无“成品待核对”、显示“已完成 / 打开文件”。见 `DPUB/case1-bbaa-verified.json`（`ok=true`） |
| 纯孤儿 `_data` 行（无磁盘文件）同名冲突新下载 | 旧包触发 `UNIQUE files._data` 并进入死锁（同上） | 干净 MediaStore 单孤儿行下新下载直接落成 `A08-queue-three (1).webm`，`status=已完成 · Download / Link`，SHA-256 匹配，`journal_cleared=true`（`DPUB/case2-clean-verified.json`，`ok=true`） |
| 孤儿 `_data` 行 + 外部文件同时占位同名 | 同名文件被覆盖风险或死锁 | 外部原文件字节完全未变（SHA `490a18c8…` 等保持不变），新文件落非冲突名（如 `(1)`/`(4)`，历史残留 `_data` 行多时自动顺延）且 SHA 匹配样本，journal 清除、卡片显示已完成。多轮压力残留行下内部 `rebuild` 重试有若干 UNIQUE 日志（最终无任务失败、不进入 CHECK） |
| CHECK 卡片手动安全退出 | 旧 CHECK 卡片全部按钮禁用，无法消除 | 构造不可重建 CHECK（破坏本地 `primary`）：卡片出现“移除任务和临时文件”按钮 → 点击弹原确认框（“原文件不受影响”）→ 确认后任务记录、journal、私有临时目录全清（`task_removed=true`），外部同名文件完好（`external_file_preserved=true`）。见 `DPUB/verify-part2.json` |
| A11-034 同名不覆盖（抽查回归） | 既有通过证据保留 | 通过：原文件 `A08-batch-one.mp4` SHA 不变（`490a18c8…`），任务完成且新成品 URI 指向另一个文件（SHA `229e3904…` 与样本一致），`ok=true` |
| A11-019/020 强停重开与手动恢复（抽查回归） | 既有通过证据保留 | 通过：暂停断点 `11,575,296` B，`am force-stop` 后 PID 消失，重开自动请求 `0` 次；点“恢复下载”后服务端首请求 `Range` 偏移精确为 `11575296`、`If-Range: "link-07-96"`，成品 SHA-256 与 96 MiB 样本一致（服务端持久日志 `ts 24944.125`） |

## 4. 收尾命令与退出码

- `.venv\Scripts\python.exe -B scripts/scan_leaks.py` → `scan_leaks: 0 issues`，**exit 0**。
- `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/workspace_audit.ps1` → `166 documents checked, 0 issues`，**exit 0**。
- `git diff --check` → **exit 0**（仅既有 CRLF 提示 warning）。
- 模拟器已用 `emu kill` 关闭，回环 HTTPS 服务已停止；未启动 MuMu 或任何用户 AVD。

## 5. 复用的既有证据（未重跑）

- EMU-ACCEPTANCE.md 中已通过的其余 13 个模拟器场景（冷/热分享 009/010、重复提交 011、未加密直链 015、暂停续传 016、未加密强停 021、进程死亡 017/018、断网恢复 022、仅 Wi-Fi 024、熄屏 45s、ETag 026 两分支）源码路径（解析、加密、Range 续传、Wi-Fi 网络策略、通知与队列）本次未改，全部保留原结论。
- M01 独立复核、A12B 构建环境基线、A13 publication 补测、A15 `LinkViewModel` 取消隔离结论均保留，未重审。

## 5.1 追加实测：MuMu Android 15 与 realme ARM64 真机（2026-12-24 晚间）

用户授权后追加两轮外部设备验证（测试包均为 `app.link.mobile.fixture`、开发测试签名 `00fa2574…`，不含任何正式签名与 `dist` 改动）：

### A. MuMu Android 15（实例 index=1，仅连接 `127.0.0.1:16416`，API 35 x86_64）
- 安全约束遵守：全程未执行 `mumu-cli create/delete/install/setting` 等任何实例增删改命令；未启动或连接 index=0 个人实例（`MuMuPlayer-15.0-0`，端口 `16384`）；共享 `Download` 目录非测试文件未触碰；测试结束用 `control --vmindex 1 shutdown` 安全关闭。
- 实测结果（`E:\link\.tmp\android-next\MUMU1\mumu1-results.json`）：
  - `M-DPUB-BEFORE`（旧包 + 孤儿 `_data` 行）：触发 `UNIQUE files._data`（logcat 1 次），任务报“下载或合并未完成”，重开显示“成品待核对”且无任何可用恢复/移除按钮（`PASS` 复现成功）。
  - `M-DPUB-RECOVER`（覆盖修复包 `8cfc10a8`）：自动恢复为“已完成 · Download / Link”，`.file` 有效，`journal_cleared=true`（`PASS`）。注：该轮修复包哈希字段对应当时 `201439` 构建产物。
  - `M-DPUB-FRESH-AVOID`（纯孤儿 `_data` 行新下载）：落盘 `A08-queue-three (1).webm`（SHA-256 `bdae754b…` 匹配样本），journal 清除，`sqlite_unique_hits=0`（`PASS`）。

### B. realme X7 5G（RMX2176）真机，Android 12（API 31），`arm64-v8a`（无线 ADB 配对连接）
- 样本与包：全新隔离目录构建局域网测试包 `build/android-next/PHONE/20261224-211040/build/a11/Link-A11-android.apk`（SHA-256 `0aa906d75f287526091fa0d9b378e8ab836898bbda49acdb5617d63d20b448d3`，信任本机局域网自签证书 `192.168.101.6`），以及相同局域网证书下的旧代码改前对照包 `PHONE-OLD/20261224-211457`（SHA-256 `308a910b…`）；样本通过局域网 HTTPS `192.168.101.6:18447` 传输，不访问公网。
- 孤儿 `_data` 行通过 MediaStore 官方 `content insert`（指定 `_data` 与 `_display_name`）写入，无需 root；真机未装任何正式应用，测试前后未触碰任何个人文件。
- 实测结果（`E:\link\.tmp\android-next\PHONE\phone-results.json`）：

| 用例 | 实测结果 | 关键实测值 |
| --- | --- | --- |
| `PHONE-DPUB-01-BEFORE`（改前复现） | 复现成功（注 JSON 中 `ok=false` 为断言全局文本误把同屏另一条已完成旧任务的“打开文件”按钮算入本卡，本卡实际无按钮） | logcat `UNIQUE constraint failed: files._data` 1 次，任务状态“下载或合并未完成，请检查网络、存储空间后重试。”，UI 显示“成品待核对，已保留记录…”且无本卡可用按钮，`publication.v1` 残留 |
| `PHONE-DPUB-01-RECOVER`（覆盖修复包自动恢复） | 通过 | 自动恢复落盘 `/storage/emulated/0/Download/Link/A08-queue-three (1).webm`（SHA-256 `bdae754b6bd571106689622597e9c8629063ac414d5876f3623130e91d56b501`），`.file=content://media/external/downloads/97`，状态“已完成 · Download / Link”，journal 清除，显示“打开文件” |
| `PHONE-DPUB-FRESH-AVOID`（孤儿 `_data` + 外部文件同名避让） | 通过 | 落盘 `A08-queue-three (2).webm`，新文件 SHA-256 匹配夹具，外部预置文件 SHA 完全不变，`journal_cleared=true` |
| `PHONE-A11-034`（同名不覆盖） | 通过 | 原预置文件 SHA `c5f56b448cfa921096a215503abc11478d48f21f464f8c036ec8e7ce02550937` 不变，新成品以 `A08-batch-one (1).mp4` 落盘且 SHA-256 `229e3904…` 与样本一致 |
| `PHONE-A11-019-020`（加密直链暂停+强停+手动恢复） | 通过 | 暂停持久化断点 `36,110,336` B；`am force-stop` 后 PID 消失；重开自动请求 `0` 次；手动恢复后首请求精确为 `offset 36110336` 且 `If-Range="link-07-96"`，成品 SHA-256 一致 |
| `PHONE-SCREENOFF-45S`（真机熄屏 45s 下载） | 通过（短时长替代） | `dumpsys power` 确认 `mWakefulness=Asleep` 持续 45s，唤醒后成品完整落盘（`A07-synthetic (1).mp4`），状态“已完成 · Download / Link”。不替代 10–15 分钟长熄屏证据 |
| `PHONE-CHECK-DISCARD-EXIT`（不可重建 CHECK 卡片手动退出） | 通过 | 构造原行不存在且本地字节哈希不匹配的真实 CHECK（确认显示“成品待核对”且出现“移除任务和临时文件”按钮），点击并在弹窗确认“移除”后任务记录与私有文件夹全清（`task_removed=true`、`private_folder_removed=true`） |

- 测试收尾：真机上我写入的 9 条测试 MediaStore 记录与 `Download/Link` 内全部合成文件已删除（目录恢复为空），`app.link.mobile.fixture` 已卸载（`Success`），无线 ADB 已 `disconnect`，局域网 HTTPS 服务已停止。MuMu 测试实例 1 已关闭。

## 6. 未验证范围与已知边界

1. **正式签名与长时限仍未验**：已补测 Android 12 `arm64-v8a` 真机（开发测试签名包）与 MuMu API 35 开发测试包核心项；未做正式签名 Release 包、正式签名 006–008 升级一致性验证或远端 CI；真机 10–15 分钟长熄屏（已做 45s 替代）、Android 15 自然 6 小时 FGS 超时（028）、>60 分钟双轨长片合并（036/037）、真实站点/账号（012、123 云盘）仍未验。
2. **已知边界（不阻断、不误删）**：当目标路径存在大量不可见（`owner` 非本应用的）`_data` 冲突记录时，避让需顺延到 `(1)/(2)/(3)…` 空闲候选名；若某次 `update` 物理文件已改名而 SQL 撞 UNIQUE 回滚，公共目录可能留下同名序列的中间副本（内容均为本次已验证字节或原用户文件，绝不覆盖用户已有文件），任务最终自动完成且索引指向哈希一致的自有行。正常环境干净库单孤儿行实测一次避让到 `(1)` 即完成。
3. 非 `RenameConflict` 类的存储/索引权限故障仍保留 `CHECK` 保护（设计如此），但用户可通过新开放的“移除任务和临时文件”按钮确认退出，不会永久无按钮卡死。

## 7. 下一阶段真机最短清单

1. 国内 ARM64 Android 13–15 真机覆盖安装签名一致的候选包（或 Debug 开发签名内测包），授予通知权限。
2. 同名真机文件（正常存在 + 电脑端 MTP 改名后残留库记录）各测 1 次：验证自动避让、原文件不动、完成可打开。
3. 抽查加密直链强停后恢复（019/020 等价）与 10 分钟熄屏续传（补足模拟器 45s 证据限制）。
4. 若带历史卡死任务升级，确认首次打开任务页自动恢复完成；不能恢复时确认“移除任务和临时文件”可清卡且不删公共文件。

## 8. 回退方式

- 源码回退：只还原本批改动的 4 个源文件中的本批片段（`Publication.java` 的 `candidate/RenameConflict/rebuild` 及 `recover` 分支、`MediaPublication.java` 的 `publish/nameTaken/cancelPending` 与最终名判断、`TaskSnapshot.java` 的 `checking` 与 `recovery` 早退、`TransferService.java` 的 `discardLocked/discardJournalLocked`）及 `PublicationChecks.java` 本批新增断言；不执行 `git checkout`/`reset`（保留现场大量其它未提交成果）。
- 隔离构建产物回退/清理：删除 `build/android-next/DPUB/` 下对应时间戳目录即可，不影响 `dist/` 和原 `build/a11`；测试 AVD 数据通过卸载测试包 `app.link.mobile.fixture` 或 `pm clear` 清理，回环脚本在 `.tmp/android-next/DPUB/` 与 `.tmp/android-next/EMU/dpub01_repro.py`（均为本批新增临时文件，不影响正式源码）。
