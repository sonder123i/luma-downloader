# ANDROID-ALIGN-S08-20261227 · S08 音频、封面、字幕和弹幕（主对话定稿）

- 计划：[S08](../plans/android-alignment/S08.md)，[对齐计划总表](../plans/android-alignment/README.md)
- 源码基线：本地 `HEAD=45347e6` + 工作区前序未提交成果与本轮改动（未 commit / push / reset / checkout）。
- 实际包摘要：早期离线模型验证包 SHA-256 `c6e6d826...52fb`；04:45 新增**生产级原音轨 `.m4a` 模式**后的最终包 `android/build/outputs/apk/debug/link-mobile-debug.apk`（SHA-256 `ea68d79c54143094317c1eea96cf871f62ebb2bd5ee779c33ca9b5e98414c109`），串行 `assembleDebug lintDebug` **BUILD SUCCESSFUL（0 errors / 0 warnings，无新增 Kotlin warning）**，已 `install -r` 保数据安装真机验证；未更新 `dist`、未动签名。
- 生产接线说明：`BiliOutputPlan`/`BiliSubtitle`/`BiliDanmaku` 等纯规划模型仍未强改主链；但**原音轨 `.m4a` 输出已直接接入生产**：`RecoveryPlan` 新增独立 `BILI_AUDIO` 类型（`identity="bili_audio:<bv>:<cid>"`，编码 `1:BILI_AUDIO:<bv>:<cid>`，与视频任务不冲突）、`TransferService.runWithRefresh` 支持按原 `bvid+cid` 重取 `stream.audio` 地址并去掉 `audio` extra 后走单文件直存（不跑 `JoinTracks`、不重编码）、`LinkViewModel.enqueueBiliAudio` 与冷启动恢复分支支持 `BILI_AUDIO`、Glasmio 分集卡片在 DASH 音轨可用时显示普通 `OutlinedButton`「仅下载原音轨 (.m4a，不转码)」（单文件 `durl` 流 `audio==null` 时自动不显示该按钮，本次真机先遇 `durl` 再切 360P 进入 DASH 验证了两种分支表现）。
- Codex S08 worker 01:50 触发 `usageLimitReached`，04:18 未自动续跑，已回收；S08 全部测试与报告由主对话直接补齐并串行复跑通过（最后复跑 04:24）。
- 测试命令统一形式（均在 `E:\link` 下经 `run_serial.py` 串行执行）：`.venv/Scripts/python.exe -B android/tests/<script>`。

## 验收表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S08-1a 三种输出模式互斥、文件名/格式/目录/附件预览与原画质恢复（离线模型） | `BiliOutputPlan`（3 集含同名标题与未知大小）：默认视频 `mp4` → `AUDIO_ORIGINAL`（`m4a`）→ `AUDIO_MP3`（`mp3`）→ 切回视频；`restoreQualityOrFallback` | 视频模式 `.mp4` 且可内嵌；原音轨模式 `.m4a`、清空 `qualityId`、用原音轨大小、关闭内嵌（不无谓转码）；MP3 模式 `.mp3`、标记 `requiresEncoding()=true`、用 mp3 估算大小；每次模式/计划变更生成新 `planToken`，旧 token 提交抛 `IllegalStateException`；切回原画质可用则恢复无提示、不可用则回退并说明「原画质不可用」、全不可用返回 null+说明。实际：`PASS 72 BiliAttachmentChecks` | 离线通过 | `android/src/app/link/mobile/BiliOutputPlan.java`、`android/tests/BiliAttachmentChecks.java`、`check_bili_attachment.py` | 对齐 Link M4A 与媒体工具箱模式互斥；BDL 原声/MP3 预设 | 模型层通过；Glasmio 确认卡尚未加三模式切换按钮，生产队列未接 MP3 编码，故不标整项通过 |
| S08-1b-1 原音轨 `.m4a` 直存真机输出（生产链路） | 04:45 最终包真机分享多 P 链接默认 P48 → 读取画质 → 自动档命中单文件 `durl`（验证按钮隐藏分支）→ 切 `360P` 命中 DASH → 点击「仅下载原音轨 (.m4a，不转码)」 | 成功入队并落盘 `线性代数_...-BV1h7pteyEww-P48-16.m4a`（MediaStore 回执 `content://media/external/downloads/270`，无 `.sealed` 残留）；PC `ffprobe` 显示**仅 1 条 `audio` 流（`aac` 48000Hz 2ch，无任何视频流）**，时长 18.645s（源 19s），容器 `mov,mp4,m4a`；`ffmpeg -v error -xerror` 全片解码 rc=0 无 stderr，确为未转码原音轨。测后卡片「移除记录」删除记录（`.name` 24→23），MediaStore 行删除且公共目录恢复原 19 文件 | 实机通过 | `.tmp/android-alignment/S08/device-s08-m4a-button.png`、`device-s08-m4a-done.png`、`m4a-device-receipt.json`、拉取成品 `.tmp/android-alignment/S08/test-output.m4a` | 与 Link M4A 原音轨直存一致（不转码） | 测后手机已 100% 还原（23 条记录、19 个公共文件）；离线 `UgcSeasonChecks` 26 项（含 9 项新增 `BILI_AUDIO` 断言）与 `RecoveryChecks` 60 项全过 |
| S08-1b-2 MP3 编码产物 | 真机输出编码 `.mp3` 并解码验证 | MP3 是真实可解码 MP3 | 未开始 | 无 | 未取证 | **受阻原因**：生产链尚无 MP3 编码器接线与容器/许可核查，本轮未冒进引入编码库；后续先核查 FFmpeg/系统 MediaCodec MP3 编码可用性与包体许可，再接线复测 |
| S08-2a 封面/多语言字幕/弹幕清单与同名不同集区分（离线模型） | `BiliOutputPlan`：2 种字幕语言 + 封面 + XML + ASS + 可选内嵌开关；同名不同集、Windows 保留名 `CON`、非法字符 `a/b:c*?` | 单集附件数=封面 1+字幕 2+XML 1+ASS 1=5；附件标签本地化；同名不同集生成不同文件名；保留名前缀 `_`、非法字符替换 `_`；未知大小显示「待定」不显示 0；路径含空段/`../` 或语言重复/embed 无语言均抛异常 | 离线通过 | `BiliAttachmentChecks.java`、`check_bili_attachment.py`（72 项） | 对照 Windows 媒体工具箱与 `danmaku_ass.py` 命名与清洗规则 | 模型层通过 |
| S08-2b SRT 时间轴清洗与 B 站字幕 JSON 桥接（离线模型） | `BiliSubtitle.toSrt`、`BiliSubtitleJson`：`<br>`/HTML 标签/`{}`、倒退时间 `to<=from`、负起始、59.9995s 进位、空行跳过；JSON 4MiB/2 万行/单行 2000 字上限、畸形 JSON/非数组 body | SRT 序号、时间格式 `HH:mm:ss,SSS` 精确；HTML 去除与换行、花括号转全角、倒退强制 +1ms、负起始钳 0、四舍五入进位正确；语言名映射（zh-CN/zh-TW/zh-Hant/zh/ai-en/ja）准确；JSON 超限与畸形抛简短 `IOException` 不执行外部实体。实际：`BiliAttachmentChecks` 与 `check_s08_subtitle_json.py`（`PASS 41 S08SubtitleJsonChecks`）全过 | 离线通过 | `BiliSubtitle.java`、`BiliSubtitleJson.java`、`S08SubtitleJsonChecks.java`、`ANDROID-ALIGN-S08-JSON-20261227.md` | 对照 Windows 字幕导出规则 | 模型层通过；未接生产字幕下载（需 playurl/字幕接口返回字幕 URL 后下载落盘） |
| S08-2c 弹幕 XML 解析、防 XXE 与 ASS 10/25/50/75/100% 区域及颜色/模式（离线模型） | `BiliDanmaku`：含畸形行/mode=0 的 XML、XXE DOCTYPE 读本地临时文件反例、非 `<i>` 根、注入 `{`；20 条弹幕在 5 档区域转 ASS；颜色 `0x123456`、模式 1/4/5 | 畸形行与 mode=0 单独跳过保留 3 条有效；XXE `DOCTYPE` 直接抛 `IllegalArgumentException`（临时秘密文件内容未被读取）；非 `<i>` 根拒绝；花括号全角防 ASS 注入；区域比例 10/25/50/75/100% 弹幕数单调且等于 `ceil(N*area/100)`；BGR 颜色字节序 `&H563412&`、底部 `\an2`/顶部 `\an8`/滚动 `\move(` 正确。实际全部通过 | 离线通过 | `BiliDanmaku.java`、`BiliAttachmentChecks.java`（`testDanmaku`） | 对照 `danmaku_ass.py` 区域百分比与 ASS 对齐方式 | 模型层通过；真机播放器内嵌轨道与开关未测（见 S08-2d） |
| S08-2d 内嵌字幕/弹幕轨道与播放器开关、缺失明确提示 | 在合并 MP4 中内嵌字幕/弹幕轨并用播放器开关核对；缺失附件提示 | 输出容器包含对应轨道且可开关；缺失时 UI 明示 | 未开始 | 无 | 未取证 | **受阻原因**：`JoinTracks` 目前合并视频+音频双轨，内嵌字幕/弹幕轨与 Glasmio 确认卡提示尚未接入生产；模型已预留 `embed` 与语言参数 |
| S08-3a 主成功附件失败→部分成功、只补失败附件且主摘要不变、取消无假完成（离线模型） | `BiliOutputPlan.Preview.evaluate` 与 `AttachmentReceiptLedger`（64 项，含持久化账本）：构造主文件 SHA 成功 + 封面成功/字幕失败/ASS 漏回执；重试后补齐；主 SHA 改变；取消标志 | 状态为 `PARTIAL_SUCCESS` 且失败集合恰为 `{字幕, ASS}`；`retryOnlyFailedAttachments()` 只含 2 个失败附件、`downloadMain()=false`、`expectedMainSha256` 等于原摘要；`verifyMain(不同SHA)` 抛异常；补齐后 `COMPLETED` 且不可再部分重试；主失败→`FAILED`；取消→`CANCELLED` 且不可走部分重试。账本持久化与 `published` 标志序列化正确。实际：`BiliAttachmentChecks` 与 `check_s08_attach_ledger.py`（`PASS 64 S08AttachLedgerChecks`）全过 | 离线通过 | `BiliOutputPlan.java`、`AttachmentReceiptLedger.java`、`S08AttachLedgerChecks.java`、`ANDROID-ALIGN-S08-LEDGER-20261227.md` | 对齐「部分成功可续补附件、不重下主文件」目标 | 模型与账本层通过，尚未接 `TransferService` 附件队列与 Glasmio 部分成功卡片展示 |
| S08-3b 真机 3 集预览与三种模式落盘逐一一致 | 真机对 3 集分别跑视频/原音轨/MP3 三种模式并核对落盘与预览 | 3 集 × 3 模式预览文件名/附件与实际落盘一致，MP3 可解码 | 未开始 | 无 | 未取证 | **部分已测、整项未完成**：视频模式 480P 非连续 3 集（S05-3c）与原音轨模式 P48 单集（S08-1b-1）已实机分别验证；但 3 集×三模式完整矩阵与 MP3 编码未接线，不标整项通过 |

## 变更文件与测试汇总

- 纯模型与账本：`BiliOutputPlan.java`、`BiliSubtitle.java`、`BiliDanmaku.java`、`BiliSubtitleJson.java`、`AttachmentReceiptLedger.java`。
- 测试与报告：`BiliAttachmentChecks.java` + `check_bili_attachment.py`（本轮新建，修 record 访问器后 `PASS 72 BiliAttachmentChecks`）、`S08SubtitleJsonChecks.java`（41 项）、`S08AttachLedgerChecks.java`（64 项）。04:24 串行复跑全部 rc=0。

## 已知风险与回退方法

- 风险：新增类为独立纯 Java，未被现有生产类引用（`grep` 确认仅测试引用），对现有 APK 行为零影响，包体仅有极少量未调用类字节码。
- 回退：删除上述纯模型与其测试文件即可完全移除，不影响既有生产链路（若后续接入生产再按对应提交/备份回退）。

## 下次首个动作

- 先核查 Android 端 MP3 编码（MediaCodec/FFmpeg）可行性、许可与包体，再把 `BiliOutputPlan` 三模式开关接入 Glasmio 确认卡并打通 `TransferService` 附件下载与 `AttachmentReceiptLedger` 部分成功续补。
