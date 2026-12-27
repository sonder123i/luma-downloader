# ANDROID-ALIGN-S04-MERGEGUARD-20261227 · 双轨合并前完整性守卫与临时文件清理顺序计划

- 计划：[S04](../plans/android-alignment/S04.md)（S04-1 写入/合并/发布/回执中断点、原件保护、只清归属明确暂存）、[S07](../plans/android-alignment/S07.md)（S07-1 整片无损收尾）。
- 源码基线：当前工作树（2026-12-27）。本轮只新建 4 个文件，未修改任何现有源码、测试或 `docs/history/ANDROID-ALIGN-S04-20261227.md`。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`；无新增 APK。
- 结论边界：受任务约束未执行 `java`/`javac`，状态为**开发中（代码已写，待主对话串行 JVM 复跑）**；仅做静态语法/定界/import 自查，不代表离线通过或真机通过。

## 验收与范围表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S04-1 正常双轨/单轨合并准入 | task-A 的 video 1000/1000、audio 500/500，账本完成、无 sidecar；single 角色 + audio=null；未重算 SHA；预期长度未知 | 预期双轨与单轨均 `allowed=true` 且 blockers 空；未重算 SHA 时仅告警并注明“仅按长度与完成账本核验”；预期长度未知仅告警。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/TrackMergeGuard.java`；`android/tests/S04MergeGuardChecks.java` 第 1 节；`android/tests/check_s04_merge_guard.py` | 纯元数据准入；未接 `TransferService`/真机 | 主对话串行运行 `check_s04_merge_guard.py` |
| S04-1 半成品/脏 sidecar/等长改摘要拦截 | 字节 800/1000、0/-1 长度；video/audio 账本未完成；`.seg.meta` 残留；`.checkpoint` 残留（默认与豁免参数）；等长不同 SHA；角色非法 | 预期任一情况 `allowed=false` 且 blockers 指明轨、原因；`.checkpoint` 默认含“存在未完成断点文件，需先核对或清理断点记录”；`allowCheckpointAfterVerifiedComplete=true` 仅在长度/账本/SHA 全验证后降为 warning 豁免，否则仍拦截；等长但 SHA 不同拒绝。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S04MergeGuardChecks` 第 2、4 节；`evaluate` | 对齐“未下完轨不得误封装报成功”；未做真机/FFprobe | 主对话串行复跑并接 `JoinTracks` 调用前 |
| S04-1 跨任务错拼防护 | A 视频轨 + B 音频轨；仅 ownerFolder 不同；当前 taskId 不匹配 | 预期 ownerTaskId/ownerFolderId 任一不等于 currentTaskId 均 blocker，明确显示 `task-B` 与归属不符，防止 A 残留视频与 B 音频错拼。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S04MergeGuardChecks` 第 3 节 | 对齐私有 `files/transfers/<id>` 目录归属保护 | 主对话串行复跑 |
| S04-1 五阶段成功真值表/同名冲突 | `BEFORE_JOIN`、`DURING_JOIN`、`JOINED_NOT_PUBLISHED`、`PUBLISHED_NOT_INDEXED`、`PUBLISHED_AND_INDEXED`；publishConfirmed/publicFileExists/publicBytes 各失败分支 | 预期仅 `PUBLISHED_AND_INDEXED && publishConfirmed && publicFileExists && publicBytes==expectedPublishedBytes` 时 `mayReportSuccess=true`；`PUBLISHED_NOT_INDEXED` 即使公共文件已存在等长也 false；外部同名长度不符/未确认/公共文件缺失均 false；`mustNotDeletePublicOriginal` 恒 true；冲突公共原件进 `protectedPublicPaths`。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S04MergeGuardChecks` 第 5 节；`cleanupPlan` | 对齐防假完成/重复发布与公共原件保护 | 主对话串行复跑 |
| S04-1 暂存清理/断点保留/越界拒绝 | 候选混入本任务私有轨、公共 `/sdcard/Download/Link/...`、存储公共路径、`../other-task/`、`task-A/../task-B/`、`task-B/`、`task-AB/`；`userCancelled=false/true` | 预期未成功且未撤销时私有暂存只进 `keepForResumePaths`、`tempFilesToDelete` 空；成功或明确 `userCancelled=true` 才删除本任务前缀内安全路径；公共原件、`..` 越界、前缀碰撞他人任务目录全部进 `refusedPaths` 且绝不进入删除/保留列表。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S04MergeGuardChecks` 第 5 节 | 对齐“只清理归属明确的本次暂存、不删除公共原件” | 主对话串行复跑并接发布后清理 |

## 准入与清理规则矩阵

| 维度 | 条件 | 判定 |
|---|---|---|
| 归属 | video/audio 任一 `ownerTaskId != currentTaskId` 或 `ownerFolderId != currentTaskId` | blocker：归属任务/暂存目录不符，禁止跨任务拼接 |
| 角色 | video.role 仅允许 `video`/`single`；audio 非空必须 `audio`；single 不得带 audio；video 必须有 audio | 不合法/缺轨/多余轨 blocker；`singleTrackMode = video.role=="single" && audio==null` |
| 文件大小 | `byteLength <= 0` | blocker：文件不存在或字节数无效 |
| 预期长度 | `expectedLength > 0 && byteLength != expectedLength` | blocker：字节未齐（实际/预期字节数）；`expectedLength<=0` 仅 warning |
| 完成账本 | `ledgerCompleted == false` | blocker：完成账本未记录该轨核验完成 |
| 分段元数据 | `hasSegmentMetaSidecar == true` | blocker：`.seg.meta` 残留说明分段未正常收尾 |
| 断点元数据 | `hasCheckpointSidecar == true` | 默认 blocker：“存在未完成断点文件，需先核对或清理断点记录”；仅当 `allowCheckpointAfterVerifiedComplete=true` 且账本完成、长度相符、SHA 核验无冲突时降级为 warning |
| SHA-256 | expected 与 actual 均非空且不相等 | blocker：SHA-256 不一致（等长也拦截）；actual 为空（或无 expected）仅 warning“仅按长度与完成账本核验” |
| 成功报告 | `Stage.PUBLISHED_AND_INDEXED && publishConfirmed && publicFileExists && publicBytes == expectedPublishedBytes` | `mayReportSuccess=true`，否则 false（含 `PUBLISHED_NOT_INDEXED`） |
| 公共原件 | 恒 `mustNotDeletePublicOriginal=true`；`publicFileExists` 的公共原件加入 `protectedPublicPaths` | 永不进入 `tempFilesToDelete`，冲突时保留原件并拒绝成功 |
| 私有暂存 | 规范化后严格位于 `ownedTaskDirPrefix + "/"` 下、非公共路径、无 `..`/NUL | 无阻断时进入 `keepForResumePaths`；仅 `mayReportSuccess` 或 `userCancelled=true` 时进入 `tempFilesToDelete` |
| 越界/他任务 | `..` 路径段、前缀外、前缀碰撞（`task-AB`）、公共目录路径、空路径 | 全部进入 `refusedPaths`，绝不进入删除/保留列表 |

## 变更文件清单（全部新建，未修改现有文件）

- `android/src/app/link/mobile/TrackMergeGuard.java`：纯 JDK `TrackSnapshot`、`Admission`、`Stage`、`CleanupDecision`、`evaluate(...)` 与 `cleanupPlan(...)`；无 Android/JSON/文件 IO/sleep 依赖。
- `android/tests/S04MergeGuardChecks.java`：离线 JVM 断言，覆盖正常/单轨准入、半成品/账本/sidecar/SHA/角色拦截、跨任务归属、五阶段真值表、同名冲突保护、userCancelled 与越界清理拒绝。
- `android/tests/check_s04_merge_guard.py`：独立检查脚本（`JAVA_HOME`/`shutil.which`/`D:/jdk21/bin` 回退；`javac -J-Xmx256m`、`java -Xmx256m -ea`；各 `timeout=60`；临时目录位于 `.tmp` 自动清理）。
- `docs/history/ANDROID-ALIGN-S04-MERGEGUARD-20261227.md`：本报告。

未触碰 `docs/history/ANDROID-ALIGN-S04-20261227.md`、`TransferService.java`、`JoinTracks.java`、`RangeFile.java`、`SegmentedRangeDownloader.java`、`MediaPublication.java`、`docs/NEXT.md` 等现有文件。

## 公开 API 签名与规则

入口类 `app.link.mobile.TrackMergeGuard`：

- `TrackSnapshot(String role, String localPathToken, long byteLength, long expectedLength, String expectedSha256Hex, String actualSha256HexOrNull, boolean hasCheckpointSidecar, boolean hasSegmentMetaSidecar, boolean ledgerCompleted, String ownerTaskId, String ownerFolderId)`
  - `role` 归一为小写；SHA 归一为去空白小写、空串转 null；文件不存在/未知长度用 `byteLength<=0` / `expectedLength=-1`
- `evaluate(TrackSnapshot video, TrackSnapshot audioOrNull, String currentTaskId)`（默认 `allowCheckpointAfterVerifiedComplete=false`）及四参重载 → `Admission(boolean allowed, List<String> blockers, List<String> warnings, boolean singleTrackMode)`
- `enum Stage { BEFORE_JOIN, DURING_JOIN, JOINED_NOT_PUBLISHED, PUBLISHED_NOT_INDEXED, PUBLISHED_AND_INDEXED }`
- `cleanupPlan(Stage stage, boolean publishConfirmed, boolean publicFileExists, long publicBytes, long expectedPublishedBytes, String publicPath, List<String> candidateTempPaths, String ownedTaskDirPrefix, boolean userCancelled)` → `CleanupDecision(boolean mayReportSuccess, boolean mustNotDeletePublicOriginal, List<String> protectedPublicPaths, List<String> tempFilesToDelete, List<String> keepForResumePaths, List<String> refusedPaths)`
  - 路径先规范化 `\`→`/`，含 `..` 段或 NUL 直接 refused；前缀按完整目录边界匹配（`/files/transfers/task-A/` 不匹配 `task-AB`）；`/sdcard/Download/`、`/storage/emulated/0/Download/`、`/Download/` 及传入 `publicPath` 视作公共原件，只拒绝/保护、绝不删除

## 测试命令与结果

- 命令（仓库根目录，主对话串行执行）：
  - `.venv/Scripts/python.exe android/tests/check_s04_merge_guard.py`（或 `python android/tests/check_s04_merge_guard.py`）
- 脚本只编译 `TrackMergeGuard.java` + `S04MergeGuardChecks.java`；成功输出 `PASS <n> S04MergeGuardChecks` 与 `PASS S04 offline pre-merge guard and cleanup checks`。
- 实际结果：**未运行**（任务禁止执行 `java`/`javac`）。已静态自查：仅 `java.*` import；括号/字符串定界平衡；检查脚本 Python AST 语法通过；断言逐条计数。

## 主对话接线建议（只读核对 `TransferService`，未修改）

现有相关位置（只读）：

- `TransferService.save(...)` 约 1051 行进入保存阶段；HLS 分支约 1058～1060 行把 `output` 设为 `folder/joined.mp4` 并调用 `JoinTracks.join(primary, primary, output, stopCheck)`，随后 1062～1069 行用 `MediaMetadataRetriever` 校验时长；双轨分支约 1072～1074 行在磁盘空间检查后调用 `JoinTracks.join(primary, audio, output, stopCheck)`。
- 预期长度检查约 1010～1014 行：`expected>=0 && primary.length()!=expected` 时删除 `primary+".checkpoint"` 并 `SegmentedRangeDownloader.clearSegmentMeta(primary)` 后抛 `RangeFile.Invalid`。
- 暂存输出校验约 1077～1087 行：失败时删除 `output`、`output+".checkpoint"` 并 `clearSegmentMeta(output)`。
- 发布约 1098～1123 行：`Publication` 创建/写入公共成品并 commit 回执；随后 1124～1126 行只调用 `SegmentedRangeDownloader.clearSegmentMeta(primary)` / `clearSegmentMeta(audio)` 并移除 `pending`。
- `MediaPublication.clean()` 约 192～202 行在发布成功后删除 `primary`/`audio`/`joined.mp4`、对应 `.checkpoint`/`.checkpoint.tmp`/`.gen-meta` 与 `.seg.meta`（含 `primary.hls.log/.part`）；`TransferService.deleteFolderAndForget`（约 339 行起）用于用户丢弃任务时删除本任务 `files/transfers/<id>` 目录。
- 只读发现：`RangeFile.save(...)` 在完成时仍会写入 `.checkpoint`（约 435 行），发布前并不主动删 `primary/audio` 的 `.checkpoint`；而 `SegmentedRangeDownloader` 正常完成会删除 `.seg.meta`（约 323 行），中断则保留 `.seg.meta`/`.checkpoint`。因此严格准入时需在合并前按账本完成确认后清理 `.checkpoint`，或显式传 `allowCheckpointAfterVerifiedComplete=true` 并保留 warning。

建议接线：

1. **`JoinTracks.join` 调用前插入准入（约 1058/1073 行前）**：先核对实际轨文件长度与请求/解析预期值、实际 SHA（如已计算）、`new File(file+".checkpoint").isFile()`、`new File(file+".seg.meta").isFile()`、完成账本/回执状态；构造 `video`（双轨为 `role="video"`, `localPathToken=folder 内相对名`；HLS 同文件路径为 `role="single"`, audio=null）与 `audio`（双轨 `role="audio"`），`ownerTaskId=id`、`ownerFolderId=folder.getName()`（`files/transfers/<id>` 的 `<id>`，必须与 currentTaskId 一致）。调用 `TrackMergeGuard.evaluate(video, audioOrNull, id)`；`allowed=false` 时直接抛出含 blockers 的失败（不创建/不保留 `joined.mp4`，不调用 `JoinTracks`）。双轨分支 `primary/audio` 需分别核对，严防 A 任务 primary 与 B 任务 audio 混用。若 `.checkpoint` 是 `RangeFile.save` 正常完成留下的，可先确认长度/账本/SHA 完整后清理断点再 evaluate，或显式传 `allowCheckpointAfterVerifiedComplete=true` 并记录 warning；`.seg.meta` 残留始终拦截。
2. **五阶段映射与发布后判定**：调用 `JoinTracks` 前用 `Stage.BEFORE_JOIN`；`JoinTracks` 执行中异常/取消用 `DURING_JOIN`；`output=folder/joined.mp4` 已生成但未调用 `Publication.create` 用 `JOINED_NOT_PUBLISHED`；`Publication.create` 已复制/生成公共文件但账本回执未确认落盘用 `PUBLISHED_NOT_INDEXED`；回执落盘且索引确认后使用 `PUBLISHED_AND_INDEXED`，并传入实际 `publicFileExists`、公共文件 `publicBytes` 与发布前暂存成品 `expectedPublishedBytes=folder/joined.mp4.length()`、`publicPath` 公共文件路径（若为 MediaStore 无直接路径则按发布器实际目标路径/URI 映射）。只有 `mayReportSuccess()==true` 才显示保存成功/清理暂存；`PUBLISHED_NOT_INDEXED` 必须保持 `mayReportSuccess=false` 并保留暂存供恢复/重试，避免已拷贝未入账假完成或重复发布。
3. **清理顺序**：把本任务私有候选路径（`primary`、`audio`、`joined.mp4`、`.checkpoint`、`.checkpoint.tmp`、`.seg.meta`、`primary.hls.part/.log` 等）和 `ownedTaskDirPrefix="files/transfers/" + id`（实际绝对目录前缀与候选路径同一形态）交给 `cleanupPlan(...)`；`userCancelled=true` 仅在用户明确丢弃/撤销任务（如 `deleteFolderAndForget`/取消确认）时传，普通失败/重启恢复保持 false，只按 `keepForResumePaths()` 保留断点。只删除 `tempFilesToDelete()` 中路径，绝不按目录差集清理；`refusedPaths()` 中公共原件/其他任务/`..` 路径一律忽略且记录告警；`protectedPublicPaths()`（尤其同名冲突长度不符）绝不覆盖/删除。现有 `MediaPublication.clean()` 在成功发布后删 `folder` 内文件，可改为先经过本计划的归属过滤/成功判定再清理，或保留其“只删本任务 folder”的边界并避免触碰公共目录。
4. **异常与重启**：发布失败/应用重启后从 `Publication.reconcile`/`recover` 恢复时，根据账本实际状态选择 `JOINED_NOT_PUBLISHED`/`PUBLISHED_NOT_INDEXED`/`PUBLISHED_AND_INDEXED` 重新生成 `CleanupDecision`，不凭 `publicFileExists` 单独判断成功；同名公共文件已存在且长度不等于本次 `expectedPublishedBytes` 时归入 `protectedPublicPaths` 并禁止覆盖，保留本任务暂存供用户处理。
5. **安全边界**：本模型不执行 IO、不删除任何文件；主对话实际删除前仍应使用规范路径/真实文件句柄二次确认归属；日志只记录任务 id、轨角色、字节数与中文阻止原因，不输出签名 URL/凭据。

## 已知风险与回退

- 风险：未实际运行 `javac`，可能存在编译细节或断言差异；主对话运行 `check_s04_merge_guard.py` 后确认。
- 风险：当前 `RangeFile.save` 完成后默认仍保留 `.checkpoint`，若主对话直接调用默认 `evaluate(..., false)` 可能拦截正常完成轨；需按建议在确认账本/长度/SHA 完整后清理断点或显式传 `allowCheckpointAfterVerifiedComplete=true`（会产生 warning，需在验收记录中注明）。
- 风险：公共成品路径在 MediaStore/SAF 场景可能不是简单 `/sdcard/Download/...` 路径；接 MediaStore 时需把发布器实际目标 URI 映射为规范化展示路径或保持 `publicFileExists/publicBytes/expectedPublishedBytes` 由发布器提供，并将目标路径加入 refused/protected，避免误删/误覆盖。
- 回退：本轮只新增 4 个文件，删除这 4 个新增文件即可完全回退，不影响现有合并、发布、队列数据与历史报告。
