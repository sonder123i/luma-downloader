# 010A Worker 分派行为基线交接

- 编号：010A；基线：`main@7349831460df991b769a8d0bcbab0643299b51ed`（分支 `main`），直接读含未提交改动的工作树；未暂存/提交/切分支/还原/清理/联网/导入或执行 worker。
- 开始 `git status --short --untracked-files=all`：11 个已跟踪文件修改 + 87 个未跟踪文件（共 98 项，含 Android 与 batch-1/2/3 并行产物），白名单 4 文件开始时均不存在，无同名覆盖。
- 独占文件 NEW→SHA-256（前 3 项在最终复跑后值不变；handoff 自身免）：
  - `scripts/audit_worker_dispatch.py` → `F6BE2F118385E32EDFB6F00B545845E75FB7CF86B27B227A331D47156C4BACBE`
  - `tests/test_worker_dispatch_baseline.py` → `A47C9F4CC88757AEA8CDB5B47C560B8D589EFB9BACF4B1B1128049902503BD6F`
  - `tests/fixtures/worker-dispatch-v1.json` → `4A7DE1C5B2440BCD79AEE02CFAAE25F3865870574ED4EBE113A7E0FAFAF9E944`
  - `docs/plans/engineering-audit/batch-3/handoff-010A.md`（自身，NEW）
- 临时输出仅写 `.tmp/batch-3/010A/probe/`（一次性探针、起始哈希/status 快照），`.tmp` 已被 `.gitignore` 忽略；未清空任何共享目录。

## 关键只读输入 SHA-256（前→后，结束时复核一致；若并行改动另注）

- `link_downloader/worker.py`：`5BDA2224FBF8D47F6DD2741EE5F4EB88BC63EFE334EF9AC49D3D2D1EA4B9CD74`
- `link_downloader/download_job.py`、`link_downloader/video_queue.py`：前后未变（只读核实上游校验，未改）
- `docs/plans/engineering-audit/18-TASK-CARDS.md`：`4702FA17EFB12914DC74EDD8810A6FE182E72C5B9FDCF663CE520F7FAE9C10DF`
- `docs/plans/engineering-audit/batch-3/010A.md`：`8BA43B9EFA902DF6B670FF1BCB3BB326E96C956886A89AD5C9EE4F11ADA3A184`
- `docs/plans/engineering-audit/batch-3/README.md`：`E54E15972F38BB59EC7FDB892449A225BDDDC713FA144715C405E2BC67342BFA`
- `scripts/scan_leaks.py`：`30E05C06ECCAE40A1DA975A1C55161E65DBB5D9D627C6E94E8148E170AD19E59`；`scripts/workspace_audit.ps1`：`DFC57F896F2F8A00F237BFAF3E4D0C907CA7536DB904B89CA4076CCF775C9952`
- `AGENTS.md`、`docs/NEXT.md`、`docs/DEVELOPMENT-RULES.md`、`docs/README.md`、`README.md`：前后 SHA-256 均未变化（以 `.tmp` 快照逐项比对）。

## 静态核实结论、核心符号与行号（全部相对行号以当前工作树 worker.py 为准）

- 核心符号：`send` 515–516；`GALLERY_DOWNLOAD_OPERATIONS` 812–816；`run(request)` 819–827；模块级唯一 `_run(request)` 830–1674；`operation = request["operation"]` 在 832；`main()` 1677–1728。
- 核实结果（人工按源码逐段读两遍 + AST 对照一致）：顶层分派组 27 个（8 个双动作组 + 19 个单动作组），唯一显式动作 35 个且跨组零重叠；组内引用 operation 的 `If` 8 处（850、878、913、942、976、1155 为 6 个图集/opus 配对分支；1540、1560 为音频组内对 `download_original_audio` 的两次独立判断）；未解析项 0，顶层重复入口 0。
- 三阶段位置：L1074 `check_url` 前 11 组（行 833–1065，17 个动作）；L1074–1237 共享前置段（`bilibili.request_url` 1079–1082、`video_ref` 守卫 1229–1235、`check_engines()` 1237）之间 8 组（行 1084–1211，9 个动作）；引擎 `options` 构建后 8 组（行 1259–1513，9 个动作）。关键组行：web_media 837、抖音图集对 846、音频对 1513、`inspect` 1316、`download_clip` 1428、`download_subtitle` 1374。
- 默认路径与未知值拒绝：L1591–1674 为末尾落点，裸 `"download"` 不在任何顶层 `if` 中，由该默认尾段执行；未知 operation 也无显式拒绝（`rejects_unknown=false`），同样顺序进入视频下载、`send("result", filename=saved.name, media=details)`（1674）后隐式 `return None`。
- 上游校验关系：`video_queue.py` `QUEUE_OPERATIONS`（32–38，14 个队列动作）在 876（入队）与 1171（执行前）拦截非队列类型；`download_job.py:135/153` `DownloadJob.start` 直接写入 `request["operation"]` 不校验白名单；`worker.main` 仅在 JSON 缺 `"operation"` 键时于 1692 抛 `KeyError` 并由 1727–1728 `except Exception` 发通用错误帧；`main` 1713–1723 与 1707 另有 `DownloadError`/`WebMediaError` 按 operation 分诊断的隐式判断；`run` 821 对 10 个下载动作在有 `rate_word` 时注入 `bandwidth.Pacer` 并 `finally close`。
- 与历史 48 的关系：不凑 48。`_run` 内（排除嵌套 def/class）引用 operation 的 `If` 实为 35 个（27 顶层 + 8 组内）；全模块此类 `If` 为 44 个（多出 `download_diagnostic` 634/636/661/681/683、`run` 821、`main` 1713/1717/1719），`main` 与诊断函数均被本基线排除。

## 人工确认的高风险调用与返回路径（≥3 项）

- `download_clip`（1428–1511）：校验区间→`SingleVideoDL` 读元数据→拒绝多视频/直播/超时长→1477–1482 在 `try/finally` 内设置并重置 `FFmpegPostProcessor._ffmpeg_location` ContextVar→`process_ie_result`→`require_applied`；任何异常或成品数/路径/校验失败先 `discard_stage` 再抛出或 `UserError`→`verify_selected_output`→1510 `send("result", filename=saved.name)`→`return`。`main` 中 `UserError`/`OutputError`（1694）与 `ClipError`（1696）映射 `error` 帧。
- `download_original_audio`（1513–1589 组内，1540 与 1560 两次 `if`）：1540 分支去掉 MP3 `postprocessors` 并 `_audio_format_selector`（`ValueError`→`UserError`）→共享 `SingleVideoDL` 下载与连接数/pacer 设置→1560 第二次判断内 `native_audio.extract`→`send("result", filename=..., original_audio=...)`→`return`（1566）；同组 `download_audio` 保留 MP3 后处理与单 `.mp3` 校验→成品校验→1588 `send("result")`→1589 `return`。`main` 1722 对 `download_audio` 用 `audio_download_error`，`download_original_audio` 落 `download_error`。
- `download_subtitle`（1374–1401）：`subtitle_options` 下 `download=False` 读元数据+双端 session→多视频 `UserError`→`bili_batch.resolve`→`subtitle_download.download_subtitle`→内部选项 `request.get("embed_source")` 真则 `product_check.mux` 后发带 `media` 的 `result`，否则 1400 发 `filename`→`return`；`OutputError` 走 `main` 1694，`DownloadError` 走 1719 `subtitle_extract_error`。
- 默认下载尾段（1591–1674，承接 `"download"` 与未知值）：`constraint_for`→`video_output.selector`/H.264 优先/`source_choice` 策略（`policy` 非法抛 `UserError`）→`ffprog.install`→`SingleVideoDL` 内 `_video_source(..., True)`→成品数量/目录校验→`verify_selected_output`→`product_check.inspect`→`send("result", media=details)`→隐式返回 `None`；`DownloadError` 在 `main` 1713 对 `download` 用 `download_diagnostic`，未知 operation 名落 1723 `download_error`。

## 静态分析不能证明的动态行为与提取器口径

- 静态 AST 不证明：运行时 JSON 实际 `operation`/字段值、调用方实际传入值全集、yt-dlp/FFmpeg/网络跳转/登录态/限速/并发与 ContextVar 跨线程隔离的真实行为、第三方库实际抛出异常类型，以及动态调用（`pending()` 回调、`getattr`、lambda 闭包）的分支命中与副作用。
- 口径边界（JSON 仅存稳定语义，无行号/时间戳/绝对路径/源码全文/真实请求）：`operations`/`calls`/`options` 集合内稳定排序，组间按源码顺序；`calls` 为分支内静态可解析点分名称的排序去重集（排除嵌套函数/类体与动态 `func`，不记录调用先后，也不记录 `ImportFrom` 惰性导入）；`sub_branches` 记录组内 operation 子分支，`options` 记录直接引用 `request` 的非 operation 条件；`rejects_unknown` 仅判定默认块顶层无条件 `raise`（不等于默认路径不会抛条件性 `UserError`）；位置与行号仅放运行报告，测试无硬编码行号断言。

## 验证命令、真实退出码、耗时与反例核对

- 针对性失败先行验证（非跳过断言）：夹具未生成前运行 `--check` → 退出 1（基线 FileNotFoundError）；首轮 unittest 22 项 → 退出 1（6 FAIL + 1 ERROR，均为测试辅助期望漏 `summary` 与 GBK 控制台子进程解码问题）；第二轮 21/22 → 退出 1（测试把从基线删项误判为“缺失”，实为当前“多余”），修正测试与压缩顺序差异输出后全过，期间未删改任何既有断言。
- `.\.venv\Scripts\python.exe -B -m unittest tests.test_worker_dispatch_baseline -v`：最终实测退出 0、0.832 s，22/22 OK（0.720 s 测试内计时；另一轮全绿为 0.891 s）。
- `.\.venv\Scripts\python.exe -B scripts/audit_worker_dispatch.py --check`：最终实测退出 0、0.090 s，输出 `groups=27 unique_operations=35 baseline_groups=27 unresolved=0 duplicates=0`、`RESULT: OK`。
- 反例核对（预期 → 实际，全部在 22 项内断言通过）：新增 → 报“多余动作”且非 0 → 符合；缺失 → 报“缺失动作”且非 0 → 符合；顶层重复入口 → `duplicates` 记录两行行号且非 0 → 符合；组内重复判断（音频两次 `if`）→ 1 个组、0 重复告警 → 符合；反向比较 `"inspect" == operation` → 与普通相等完全同文档 → 符合；集合/元组/列表乱序 → 不误报 → 符合；注释与字符串伪分支 → 忽略 → 符合；模块外/`main`/诊断/嵌套函数伪分支 → 全排除 → 符合；未知动态成员（`in DYNAMIC_OPS`、`("download", dynamic_name)`、组内 `== flag_name`）→ `unresolved` 带相对路径与动态核算行号且非 0 → 符合；默认分支加无条件 `raise`/删尾段 → 报“默认分支差异” → 符合；纯行号/空行/注释移动 → `locations` 变而 `document` 与比较结果不变 → 符合；额外覆盖：纯组顺序调换只报“入口顺序差异”（无缺失/多余）、`if/elif/else` 展平保序、子进程漂移/语法错误/缺基线/动态条件退出 1、`--write`/未知参数退出 2、UTF-8 BOM 源码通过、夹具哈希与 mtime 前后不变。
- 实测与模拟区别：上述命令退出码、耗时、计数与真实源码/真实 CLI 子进程均为本机离线实测；合成小样本为内存/临时目录模拟输入。全程未导入或运行 `worker`、未创建真实下载请求、未访问网络与设备。
- 最终门禁实测（本草稿写完后依次在 `E:\link` 执行，立即读 `$LASTEXITCODE` 与秒表）：
  - `.\.venv\Scripts\python.exe -B scripts\scan_leaks.py` → 退出 0，0.526 s，`0 issues`（本单 4 文件未触发任何规则）。
  - `.\scripts\workspace_audit.ps1` → 退出 0，5.189 s，首跑 `124 documents checked, 0 issues`、终跑 `125 documents checked, 0 issues`（并行会话新增 md 使文档总数变化；`build`/`.tmp` 有既有 skipped 统计，非错误）。
  - `git diff --check` → 退出 0，0.088 s（仅他处已跟踪 Android/docs 文件 LF→CRLF 提示，无 whitespace error；未代修）。
  - `git status --short --untracked-files=all` → 退出 0；与开始快照对比：跟踪修改数仍 11 且无新增/消失，本单新增恰好 4 个白名单 `??` 项；并行会话同期陆续新增 `scripts/probe_core_suites.py`、`tests/test_probe_core_suites.py` 及 batch-3 下 003B/005B/011A 相关 `results`/`handoff` md 等其他未跟踪文件，均非本单写入、未触碰。HEAD 始终为 `7349831460df991b769a8d0bcbab0643299b51ed`。
  - 自写 Python 文件体检（`.tmp` 内脚本）：退出 0，0.191 s；4 文件均可 UTF-8 严格解码、无 BOM/CR、无行尾空白、无冲突标记、相对链接存在、`.py` 过 `ast.parse`、`.json` 过 `json.loads` 且 `version=1`、本交接行数 ≤90。

## 未验项、阻塞与恢复条件、主控接线与回退

- 未验项：未跑全量业务回归、未做动态执行对照、未验证拆注册表后的行为等价、未证明干净检出通过（工作树含大量未跟踪并行依赖）；本单不接线 `worker` 或 CI。
- 阻塞与恢复条件：本单无阻塞。若 `worker.py` SHA-256 变化或拆分迁移分派结构，`--check` 预期非 0；由主控核对差异人工确认后再更新冻结夹具（本工具永不自动重写），输入哈希快照在 `.tmp/batch-3/010A/probe/hashes-start.json` 可复算比对。
- 对主控接线建议：TASK-010 建 `OPERATIONS` 时应显式登记 35 个分支动作并单独显式处理 `"download"`（现由默认尾段承接）；对“未知 operation 是否改为显式报错”须先由负责人决策，因当前行为是落入默认视频下载而非报错；同步核对 `run()` 821 的 pacer 10 动作集与 `main()` 1694–1724 的错误诊断分派不要漏掉 35+1 之外的别名（如 `inspect_subscription` 在 1714 复用 `inspect` 诊断）。拆分时建议先拆 `{"inspect_web_media", "download_web_media"}`（837–841，仅转调 `web_media.run` 并 `send(**ret)`，不依赖共享 `url`/`options`；必要行为测试：mock `web_media.run` 返回 `{"kind":"result",...}` 验证原样展开与早退、断言不触达 `check_url`/`check_engines`，并验证 `run` 对 `download_web_media` 注入 `pacer` 及关闭而 `inspect_web_media` 不注入）与 `{"inspect_douyin_gallery", "download_douyin_media"}`（846–873，组内 if/else 清晰且 `download` 支路不调短链解析；必要行为测试：`short_ref` 空不调用 `resolve`、`resolve` 为 `video`/`series` 提前返回 `media_type`+`inspect_url` 且不调用 `inspect_gallery`、`gallery` 带 `canonical_url`、下载支路传 `stage`/`pacer`/progress lambda 并断言 `short_ref` 未调用）。
- 仅回退本人变更的方法（此处只说明，未执行）：仅删除上述 4 个白名单新增文件，并按需删除本人临时子目录 `.tmp/batch-3/010A/`；禁止 `git checkout`/`reset`/`clean` 或触碰任何他人已修改/未跟踪文件。回退后重跑 `git status --short --untracked-files=all` 确认仅剩他人改动。
