# 010B 交接 · Worker 首批分派行为契约

- **编号与基线**：010B；main `7349831460df991b769a8d0bcbab0643299b51ed` + 开工时既有工作树（`git diff --cached --stat` 初始为空，未暂存/提交/推送/建分支）。
- **实际写集**（均 NEW，开工时不存在）：`tests/test_worker_dispatch_behavior.py`、`docs/plans/engineering-audit/batch-4/handoff-010B.md`；临时目录仅用 `.tmp/batch-4/010B/` 下 `tempfile.TemporaryDirectory` 自建唯一子目录并自动清理，未清空任何共享目录。
- **原始字节 SHA-256（改前→改后）**：`tests/test_worker_dispatch_behavior.py`：NEW → `E94C3BB213E9EE6628CC1C4AE63D13D27FB46B05D336E35DBBDF84BF1F581229`（29,299 B，UTF-8 无 BOM，纯 LF）。本交接自身免列。
- **只读关键输入（开工/收尾 Get-FileHash 完全一致）**：
  - `link_downloader/worker.py` `5BDA2224FBF8D47F6DD2741EE5F4EB88BC63EFE334EF9AC49D3D2D1EA4B9CD74`（与任务单给定值一致）
  - `tests/fixtures/worker-dispatch-v1.json` `4A7DE1C5B2440BCD79AEE02CFAAE25F3865870574ED4EBE113A7E0FAFAF9E944`
  - `scripts/audit_worker_dispatch.py` `F6BE2F118385E32EDFB6F00B545845E75FB7CF86B27B227A331D47156C4BACBE`
  - `tests/test_worker_phases.py` `CF568E79157693F54C5370CC539A5EC75DB17D22E37A3452770BE33546BD0337`；原 6 个测试方法未改：`test_extract_audio_started_sends_clean_progress_frame`、`test_merger_started_sends_clean_progress_frame`、`test_unknown_or_finished_events_send_nothing`、`test_hint_is_sent_before_verify`、`test_verify_failure_still_raises_user_error`、`test_verify_is_opt_in`。
  - 接缝源模块前后完整 SHA-256 一致：`link_downloader/domestic_share.py` `42DD16D0E62AF2532C91639D3C5238D4FBBEDF4A125B8C2F72C472AD4F595EDE`、`link_downloader/web_media.py` `C3489A880109D792C60E8761460B073A91AEB50594F93455DA884FB470E449BC`、`link_downloader/douyin_series.py` `C05E692343D37CF7645163991C54BEEA36ACEDF235A32E6F8D113C484F55ADB2`、`link_downloader/danmaku_download.py` `0696B89EFD72E4A4B0AD5F853D1CCFEBBE61851994167FD322B25251640C7E0A`、`link_downloader/danmaku_ass.py` `DE83FE1D2A432BA9141F00909FB7F0ED0DA269CC9D6197AC2AC042A9A12A41AD`。

## 主要符号与行号

- 生产只读定位：`worker.send` L515-516、`worker.run` L819-827、`worker._run` L830-1674（`expand_share` L833-836、`inspect/download_web_media` L837-841、`inspect_douyin_series` L842-845、`download_danmaku` L1029-1045、默认兜底尾部 L1591-1674）、`worker.main` L1677-1728；`domestic_share.expand` L119；`web_media.run` L1328；`douyin_series.inspect` L129；`danmaku_download.resolve_page` L65 / `download_danmaku` L192；`danmaku_ass.convert` L27-68。
- 新增测试类与方法数（共 24 项，原 0 项）：`ExpandShareBehaviorTests` L137-183（4）、`WebMediaBehaviorTests` L186-262（4）、`DouyinSeriesBehaviorTests` L265-308（3）、`DanmakuBehaviorTests` L311-513（9）、`CounterexampleAndBoundaryTests` L516-639（4）。辅助：`_sandbox` L65-115、`_compile_run_mutant` L118-134。

## 修前证据与最小反例

- 010A 静态审计仅证明 27 组/35 显式动作存在，不验证参数、返回、提前 return 或副作用；本单测试文件修前不存在。
- 只读内存预检（未写文件）：将 `_run` 源码中 `cid, page` 实参互换后 exec 内存副本，朴素断言（发出了 `result` 帧）仍返回 True，而 `download_danmaku` 第 1 个位置实参实际收到 page `3` 而非 cid（实测输出 `mutant_swap: naive_send_called= True cid_received_by_dl= 3`），证明需要严格参数与顺序契约。
- 测试草稿自验（非生产缺陷）：第 1 稿 22 项 16 过 6 败（`WindowsPath` 精确 `type(...) is Path` 判断、元组索引错位、反例断言入口不统一）；第 2 稿 24 项 21 过 3 败（桩内 progress 条数与期望不符、`TemporaryDirectory` 退出前误查文件已删）。修正测试自身后连续通过；未改弱对生产行为的断言。

## 逐项修后预期与实测（直接调用真实 `worker._run`）

1. **expand_share**（4 项，模拟接缝，离线通过）：真实执行 L833-836 局部 `from .domestic_share import expand` → `expand(request["url"])` → `send("result", expanded_url=...)` → `return`。patch 原模块属性 `domestic_share.expand`（`worker` 无 `expand` 属性已断言），确认收到原字符串对象本身，唯一结果帧无损转发（含空字符串 `""`）；`WebMediaError` 原实例传播且零帧。被替代 I/O：短链真实 HTTP 301/302 请求、HTML 落地页判断与响应关闭。
2. **inspect_web_media / download_web_media**（4 项，模拟接缝，离线通过）：真实执行 L837-841 `send(**web_media.run(request, send=send, engine_dir=ENGINE_DIR))` → `return`。patch `web_media.run` 为桩：记录入参并调用传入 `send` 回调发模拟 progress 帧，返回手工构造含额外字段/`None` 的结果 dict。断言收到同一 `request` 对象、`send` 回调身份与 `ENGINE_DIR`（`Path`），结果以关键字无损解包转发；异常（含已发 progress 后失败）原样抛出且无 `result` 帧。被替代 I/O：`inspect_page` 页面请求与 `download_media` 媒体流下载/续传/写盘及 `transfer_metrics`。
3. **inspect_douyin_series**（3 项，模拟接缝，离线通过）：真实执行 L842-845 `title, rows = douyin_series.inspect(request["url"])` → `send("result", title=..., entries=rows)`。patch `douyin_series.inspect`，验证只传 `request["url"]`（忽略诱饵 `referer_url`）、`title` 与未排序含重复 id 的条目顺序原样保留、空列表仍发 1 帧、`GalleryError` 原实例传播零帧。被替代 I/O：抖音合集页请求、HTML 下载解码与分集解析。
4. **download_danmaku**（9 项：7 项模拟接缝 + 2 项真实本地 `danmaku_ass.convert` 转换，离线通过）：真实执行 L1029-1045。patch `danmaku_download.resolve_page` 返回 `(7, 987654321, title)`，验证 `cid, page` 位置顺序、`Path(stage)`、`title=` 关键字与 `progress` 回调；发帧顺序严格为 `progress(0)` → `progress(None)` → `result(filename=...)`（另测 3 段进度顺序）。`area` 缺省或显式 `None` 不调 `convert`；`area=50/25` 把 `Path(stage)/filename`（`Path` 类型）与原 area 传给 `convert` 并发转换后文件名；`resolve_page` 失败零下载零帧、下载中断不转换且无 `result`、转换失败无 `result`。2 项真实转换在 `.tmp/batch-4/010B` 唯一临时目录把合成 XML 写成真实 `.ass`（校验文件头/正文/结果帧并在退出后确认目录清理），以及 `area=0` 真实抛 `OutputError` 且无 `result`。被替代 I/O：`bilibili.fetch_view` 接口请求、`danmaku_download` 的 XML 网络下载与 `_free_name` 落盘（仅真实 convert 写 ASS 在隔离临时目录内完成）。
5. **隔离、职责分工与反例**（4 项，离线通过）：`_sandbox` 全程拦截 `socket.connect/connect_ex/create_connection`、`subprocess.Popen._execute_child`（保留 Popen 类避免 asyncio 继承失败）、`SingleVideoDL`/`YoutubeDL`/`check_engines`/`check_url`/`constraint_for`/`ffprog.install`/`bilibili.video_ref`/`open_public`/`_request`/`product_check.run` 及 11 个相邻 handler 接缝为抛 `AssertionError` 的 tripwire，用单一父 mock 记录 `mock_calls` 证明提前 return 不落入后续 handler；全部 patch 经 `ExitStack`/`with` 恢复并有专门测试核对 13 个全局对象身份复原。另起干净子进程（拦截 socket/Popen 并捕获 stdout/stderr）验证导入 `worker` 零协议输出、零网络/子进程副作用且不执行 `main`。`main()` 在隔离 mock `stdin` 与 `worker.run` 下验证其负责把 `UserError` 转成 `ready` + `error` 帧，而 `_run` 本身原样抛异常不吞。4 个内存 `_run` 变异（cid/page 互换、错读 `alt_url`、area 条件反转、删除 `expand_share` 的 `return`）均先通过朴素“有 result 帧”检查，再被严格契约断言检出（不落生产文件）。

## 可复跑命令、退出码与实测统计

均设 `QT_QPA_PLATFORM=offscreen`、`PYTHONUTF8=1`、`PYTHONDONTWRITEBYTECODE=1`，使用 `.\.venv\Scripts\python.exe -B`，未跑全套 ci/release/tray/probe。

- `.\.venv\Scripts\python.exe -B -m unittest tests.test_worker_dispatch_behavior -v`：exit 0，0.85s（unittest 自报 0.464s），run=24 fail=0 err=0 skip=0 unexpectedSuccess=0。
- `.\.venv\Scripts\python.exe -B -m unittest tests.test_worker_dispatch_behavior tests.test_worker_phases -v`：exit 0，0.84s（自报 0.465s），run=30 fail=0 err=0 skip=0（含原 phases 6 项）；同模块反序类加载第二遍亦 exit 0，run=24 全过，无顺序依赖。
- `.\.venv\Scripts\python.exe -B scripts\audit_worker_dispatch.py --check`：exit 0，0.09s；`groups=27 unique_operations=35 baseline_groups=27 unresolved=0 duplicates=0`，`RESULT: OK`。
- 只读收尾门禁实测：`.\.venv\Scripts\python.exe -B scripts\scan_leaks.py` exit 0（0.64s，`scan_leaks: 0 issues`）；`.\scripts\workspace_audit.ps1` exit 0（5.95s，`135 documents checked, 0 issues`）；`git diff --check` exit 0（仅既有跟踪文件 LF→CRLF warning，无 whitespace error）；`git status --short --untracked-files=all` exit 0，`git diff --cached --stat` 为空。并行会话期间 `tests/test_output_pipeline.py`、`tests/test_queue_regression.py` 及其他 005C/005D 文件出现改动/新增，均非本单写集，未触碰；本单两份交付文件均 UTF-8 无 BOM、纯 LF、无行尾空白/冲突标记，Python AST 语法检查通过。

## 未验、剩余风险、主控接线与回退

- **未验范围**：全部为离线模拟接缝或合成 XML 本地转换，未访问 `example.invalid` 或任何真实站点，未验证真实短链跳转、真实网页媒体解析/下载、抖音合集远端响应、B 站 view/弹幕接口、 yt-dlp 引擎下载与 GUI 集成；不申请接入 CI。
- **剩余风险**：对 `web_media.run` 的桩模拟了“内部回调 send 进度再返回结果 dict”的约定，若未来真实 `web_media.run` 改变回调或返回结构，需同步复核；`_compile_run_mutant` 依赖当前缩进字符串，源码改缩进时会显式报 `mutation pattern did not match` 而非误通过。
- **主控接线**：无产品代码改动需求。主控收回后可复跑上述 unittest 与 `audit_worker_dispatch.py --check`；如后续把本模块纳入离线套件，需确认环境允许在 `.tmp/batch-4/010B`（或改写模块内 `TMP_BASE` 常量）创建唯一临时目录。
- **回退方式（仅描述，未执行）**：删除本人新增的 `tests/test_worker_dispatch_behavior.py` 与 `docs/plans/engineering-audit/batch-4/handoff-010B.md` 即可完全回退，无需还原任何既有文件；未执行回退。
