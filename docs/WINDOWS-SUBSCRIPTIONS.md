# Windows Stage 4 · 订阅与自动下载

2026-12-20 · Windows 源码，锁屏期间离线回放。范围见[路线图](../ROADMAP.md)第 5 节。未更新安装包。

## 使用

1. 在微光工作台打开「设置 → 管理订阅」，粘贴 HTTPS 列表页。支持 B 站 UP 主投稿、公开合集、公开收藏夹、视频分 P 和抖音公开合集或剧集。请仅添加公开或已获授权的内容。既有解析器的访问边界不变。
2. 默认「只收新集」把首次成功读到的列表记为基线。选择「含现有列表」会按列表顺序分轮收取已有条目。点击「订阅并开启自动下载」后，该源才会定时检查。新安装没有订阅，也不启动检查计时器。
3. 本地整点时段为左闭右开，起止取 0–23，相同表示全天，可跨午夜。每源默认每轮最多核对 3 项、每日最多新增 10 项，允许 1 ≤ 每轮 ≤ 每日 ≤ 100。按本地日期换日。首次在约 30 秒内检查，之后正常间隔 1 小时。「立即检查」可提前检查，仍遵守时间窗、每日额度、磁盘门槛和退避。
4. 展开管理可看上次检查、新集数（本轮未处理候选，含上轮余项）、配额和状态。暂停或取消会停止该源的检查，保留已入队任务、成品和资源库。移出资源库也不改变订阅。已提交条目不会因移出或删除成品自动重下，需要时可手动下载。
5. 登录失效或磁盘不足时先处理提示再点「恢复」。列表或规格读取失败从 5 分钟开始退避，限流从 30 分钟开始，每次翻倍至初值的 32 倍。队列任务失败会暂停订阅，在队列中处理原任务再恢复订阅。重启后未完成下载遵循视频队列的暂停规则。

## 接入和保守选择

- 新增 `link_downloader/subscriptions.py`。订阅只随工作台运行，不注册系统计划。沿用视频队列的单写入锁，队列只读时停用。用 QSaveFile 原子写入同目录的 `subscriptions.json`。只存规范公开页、目录、策略、计数、状态码、版本摘要及任务标识，原始错误、标题、签名、媒体地址及会话不写入订阅记录。异常记录保留并禁用调度。
- 沿用 B 站列表和分 P、抖音剧集的独立 DownloadJob。列表解析器先核对分页总量和页号，返回后冻结本轮列表。按规范作品及分 P 去重，每轮从头核对，避免按位置推进。上游因排序变化漏回的条目只能在后续可见时补齐。合集内投稿按既有默认 P1，单独订阅视频页会跟踪该作品全部分 P。暂停、移除或退出后忽略迟到结果。
- 修改 `link_downloader/worker.py`，新增 `inspect_subscription`，沿用下载器的画质优先选择器，返回确定的高度、编码和容器。输出为独立主视频，目录固定为添加时的默认视频目录。键包含站点、作品、分 P、操作、高度、编码、策略、容器和目录。视频队列按同一源和具体请求比对 queued/running/paused，未指定容器的普通任务按相同策略推定。资源库先用 `HistoryStore.page` 缩小范围，再用 `verified_video` 核对实测规格和文件，允许复用其他目录的同规格成品。片段、字幕、附件或集合不以主视频替代。一个订阅对已收分集不自动追更画质。
- 每次入队前重新核对时间、配额和可用空间（至少 1 GiB，非精确容量预估），先落盘预留额度，再调用 `VideoQueue.enqueue`、关联历史并写回任务标识。重启时按预留记录核对持久队列，恢复关联或退还额度。订阅管理在 `next_ui/controller.py`、`next_ui/qml/SettingsOverlay.qml` 与新增 `SubscriptionPanel.qml`。复用 SettingsStore 读取目录。原 `scheduler.py` 的原生任务调度、站点模块、队列和资源库协议均未改。
- 新增 `tests/test_subscriptions.py`，同步 `ROADMAP.md`、`docs/README.md`、`docs/NEXT.md` 和本文。无 Git 工作区，改前涉及的已有文件及哈希保存在 `.tmp/stage4-subs-20261220/before/` 与同级 `before.csv`。

## 离线验证

在项目根运行。仅在测试进程把 APPDATA、LOCALAPPDATA、USERPROFILE、HOME、TEMP、TMP、XDG_CACHE_HOME、XDG_CONFIG_HOME、PYTHONPYCACHEPREFIX、LINK_DOWNLOADER_BILIBILI_SESSION_DIR 指向 `.tmp/stage4-subs-20261220/` 下各自目录并创建 USERPROFILE/Downloads。PYTHONPATH 为 tests 和项目根，QT_QPA_PLATFORM=offscreen、QSG_RHI_BACKEND=software、QML_DISABLE_DISK_CACHE=1、PYTHONNOUSERSITE=1、PYTHONDONTWRITEBYTECODE=1、PYTHONUTF8=1。既有测试也使用项目 .tmp 下各自的隔离目录。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m compileall -q link_downloader tests/test_subscriptions.py tests/test_douyin_gallery.py
& $py -B -X faulthandler -m unittest test_subscriptions test_library_v1 test_parser_v2 test_reliability_v2 test_queue_v2 test_bilibili_collection test_bilibili_space test_bilibili_favorites test_bilibili_parts test_douyin_gallery test_next_ui_integration test_next_ui_contracts test_worker_phases
& $py -B -X faulthandler -m unittest test_subscriptions
& $py -B -X faulthandler -m unittest test_subscriptions test_douyin_gallery.DouyinRoutingTest test_library_v1 test_parser_v2 test_reliability_v2 test_queue_v2 test_next_ui_integration test_next_ui_contracts test_worker_phases
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/workspace_audit.ps1
```

| 实测 | 通过 | 失败 | 跳过 | exit |
|---|---:|---:|---:|---:|
| compileall | 成功 | 0 | 0 | 0 |
| 初次联跑 307 项 | 306 | 1 | 0 | 1 |
| 补充恢复和边界用例后单跑订阅 | 15 | 0 | 0 | 0 |
| 最终定向复验（含全部订阅测试） | 151 | 0 | 0 | 0 |
| 工作区审计 | 44 份文档 | 0 | build 57 项、.tmp 86 项 | 0 |

初次联跑时订阅用例为 13 项。唯一失败来自 `tests/test_douyin_gallery.py`，旧断言要求同一作品跨域名一次返回 3 条，与 [Stage 2 规范页归组](WINDOWS-PARSER-V2.md) 冲突。保留三种地址分别识别、原文及规范页断言，再验证合并输入仅保留首条，未改生产解析器。最后复验覆盖该类、全部订阅及工作台等受影响模块。其余 158 项沿用首轮通过结果，合计 309 个不同用例，未在最终版本单次重跑全部 309 项。

调试中，初次 QML 加载因属性名与 Qt 冲突退出 1，已改名。早期回放在延迟销毁 Qt 对象时异常退出（3、-1073740791），将任务回调改用对象槽并核对信号发送者后，单跑和联合复验均正常退出。订阅单跑退出时仍有 gc 提示 153 个不可回收对象，来源未确认。

新增用例使用模拟时钟和列表任务、真实本地队列与 SQLite，覆盖首轮两种策略、两次增量、重复页及乱序、分页总数变化、断网及双写中断重启、暂停取消与迟到回调、授权及限流、跨日时段和配额、磁盘与写入失败、重叠来源、成品替换、隐私边界。生产 QML 以 940 × 620、safe 离屏点击管理、添加、暂停及移除，切换浅色，断言 warnings 为空。

## 未验证范围与 Stage 5

未访问真实站点、账号、桌面剪贴板或真实媒体目录。未验公网分页变化、长期调度、真实下载及磁盘写满、实机显示或安装升级。上游只提供无法确定编码或高度的分享流时（包括部分抖音分享 MP4），会暂停并提示手动解析。列表来源遵循现有站点条数限制。验证不代表发布放行。

浏览器扩展建议只交给 `import_links.py` 和 `link_input.py` 受限的公开页面列表及一次性投递标识。先验证来源、协议、长度、数量和敏感字段，再交工作台预览确认。确认后按具体选择核对资源库及队列，重复确认复用同一投递结果。浏览器消息不得直接调用订阅开启、恢复或队列提交。
