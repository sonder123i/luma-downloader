# Windows Stage 3 · 下载资源库

2026-12-20 · Windows 源码限定离线通过。沿用[智能解析 2.0](WINDOWS-PARSER-V2.md)和[下载可靠性 2.0](WINDOWS-RELIABILITY-V2.md)的任务与公开作品标识。未打包或发布。

## 使用

1. 微光工作台打开「历史」。封面视图展示本地图片、已下载封面或当前会话可用的预览，没有封面时显示站点。切到列表后按本地日期分组，显示活动时间。
2. Ctrl+F 搜索标题、作品 ID、站点或路径。可叠加站点、成品类型、文件状态和今天、近七天、本月筛选。每页 60 条，页数按作品记录计算。点击记录查看全部成品和附件。多版本中有一个符合文件筛选就显示该作品。
3. 点「打开文件」用系统默认程序预览或播放，「定位」打开所在文件夹。「重新解析」仅对保留了公开页的条目可用。修改文件后点「刷新」核对。
4. 发现移动、缺失或替换时选「重新关联」。原路径和目标都要重新检查。已有文件指纹时要求大小与纳秒修改时间一致，改名还需文件标识和扩展名相符。经典页保留原有同名文件二次确认，关联不同文件会撤销校验资格。
5. 「移出记录」须再点「确认移出」。整条历史及其版本、附件索引、任务绑定一起移出，不更改本地文件和下载队列。已经移出的绑定不会因完成事件回放而重建。

## 数据与决策

- 继续使用原 `history.sqlite3`。保留 `histories`、`task_bindings`、`completed_files`，原路径只存一份。`library_works` 每个 history_id 一行，记录站点、规范作品 ID、分 P、媒体类型和活动时间。活动取解析时间和完成时间的最大值，按时间倒序、ID 稳定分页。展示不再以域名去重。
- `library_versions` 由来源和任务 ID 唯一标识，外键指向成品，并保留历史 ID。使用 `domestic_share.identity` 解析父页和实际任务页，合集通过历史 ID 关联各子项，保留具体分 P 和有效媒体选择。附件以 parent_id 关联主任务，允许子任务先完成。历史可独立于已清理的队列存在。
- 版本白名单保存类型、扩展名、实测高宽、编码、音轨、时长等可用信息，以及策略、片段毫秒范围、字幕语言与轨道类型、是否内嵌、校验结果。没有实测参数就留空。旧库不反推清晰度或校验结果，只按现有文件建立初始基线。
- 重开地址校验来源、协议、主机、参数及文件类型。过滤带授权或签名的地址、媒体直链和疑似敏感标题。既有网盘规则保留去密后的重开定位。只对识别出的作品持久化规范身份，通用页仅保留通过规则的重开地址。数据库不保存原任务字典、预览帧、请求头、会话上下文或远程封面。页面校验全程离线，不保证网页仍可访问。
- 在一次 SQLite `BEGIN IMMEDIATE` 事务内建表、建索引、回填旧行、更新 user_version 到 2。注入中途写入失败后旧表、版本 1、行数与完整性检查正常，解除故障可重试。若迁移失败，当前历史桥报告不可用，下载队列仍可用。已成功升级的库未验证旧程序降级读取。
- 文件检查使用普通文件、大小、mtime_ns、设备及文件号。原路径丢失时只检查原目录前 2,048 项与其中至多 16 个直接子目录的同名候选。能确认同一文件才报已移动。其他位置移动和删除无法可靠区分，提示缺失或已删除，需手选路径。不扫描全盘，不自动改路径。无权访问、链接、UNC 文件按不可用处理。无内容哈希，无法识别原地改写后又恢复大小及时间戳的情形。
- 队列复用要匹配原请求、产物实测信息及当前文件指纹。一般自动最佳与上限请求不会命中旧成品。现有视频号单源授权流程可按同一来源、已验证且有实测高度的成品跳过重复授权。此例外不用于订阅查询。

## 文件范围

- `link_downloader/library.py`、`history.py`、`history_bridge.py` 管理迁移、白名单投影、关联、文件核验、查询和移出。`history_page.py` 传递经典页已有的确认结果。
- `product_check.py`、`video_queue.py` 增强复用判断和完成指纹。`next_ui/controller.py`、`next_ui/models.py`、`next_ui/qml/TimeFilmArchive.qml` 负责分页、选择、筛选、单份详情和操作。
- `tests/test_library_v1.py` 新增离线验收。原 YouTube 播放列表和 B 站合集、空间、收藏夹四个测试文件同步 v2 精确表集合，并比较操作前后完整 sqlite_master，断言这些业务操作不改结构。旧库回滚测试仍严格验证 v1。
- [路线图](../ROADMAP.md)、[文档索引](README.md)和[当前状态](NEXT.md)同步。无 Git 工作区的改前备份与 SHA-256 清单位于 `.tmp/stage3-library-20261220/before/`，不包含用户数据。

## 离线验证

在项目根用 `.\.venv\Scripts\python.exe`。进程内将 APPDATA、LOCALAPPDATA、USERPROFILE、HOME、TEMP、TMP、XDG_CACHE_HOME、XDG_CONFIG_HOME、PYTHONPYCACHEPREFIX 指向 `.tmp/stage3-library-20261220/` 下各自目录，另建 USERPROFILE/Downloads。LINK_DOWNLOADER_BILIBILI_SESSION_DIR 指向隔离 sessions，PYTHONPATH 为 tests 和项目根。设置 QT_QPA_PLATFORM=offscreen、QSG_RHI_BACKEND=software、QML_DISABLE_DISK_CACHE=1、PYTHONNOUSERSITE=1、PYTHONDONTWRITEBYTECODE=1、PYTHONUTF8=1。既有测试也会在项目 .tmp 下自建独立临时目录。经典重定位测试的截图变量重定向到隔离 TEMP。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m compileall -q link_downloader tests/test_library_v1.py tests/test_bilibili_space.py tests/test_bilibili_favorites.py tests/test_bilibili_collection.py tests/test_youtube_playlist.py
& $py -B -X faulthandler -m unittest test_library_v1 test_history test_history_relocate_store test_completed_history test_m5_finish test_m5_finish_ui test_parser_v2 test_reliability_v2 test_next_ui_integration test_next_ui_contracts test_next_ui_motion test_queue_v2 test_queue_regression test_integrated_workflow test_web_media.WebHistoryTest test_pan123.Pan123HistoryTests test_mega.MegaM07HistoryTests
& $py -B -X faulthandler -m unittest test_youtube_playlist test_bilibili_collection test_bilibili_parts test_bilibili_space test_bilibili_favorites
& $py -B -X faulthandler -c "import unittest, pathlib, os, test_history_relocate_ui as ui; ui.SHOTS = pathlib.Path(os.environ['TEMP']); unittest.main(module=None,argv=['test','test_history_relocate_ui','test_history_copy_path'])"
& .\scripts\workspace_audit.ps1
```

| 最终运行 | 通过 | 失败 | 跳过 | exit |
| --- | ---: | ---: | ---: | ---: |
| compileall | — | — | — | 0 |
| 核心、资源库和工作台 | 195 | 0 | 0 | 0 |
| 合集、分 P、空间和收藏夹 | 145 | 0 | 0 | 0 |
| 经典重定位和复制路径 | 19 | 0 | 0 | 0 |
| 工作区审计 | 43 份文档 | 0 | — | 0 |

最终三组 unittest 合计 359 项通过，0 失败，0 跳过。审计脚本统计目录时 build 跳过 57 项，.tmp 跳过 86 项，文档链接检查 0 问题。扩展回归初次 277 项中 2 项因 v1 固定断言失败，exit 1。按上文同步四项结构契约后重跑。最终计数不累加调试复跑。经典 Qt Widgets 测试输出既有 AA_UseHighDpiPixmaps 弃用提示。

锁屏期间使用 940 × 620、safe、生产 QML 离屏引擎和本地色块图片。QtTest 驱动日期列表切换、状态菜单、Ctrl+F 搜索、移出取消与确认、翻页，断言文件仍在且引擎 warnings 为空。真实小文件另验同目录改名、移到下级目录、删除、不同大小及同大小修改时间变化、手动关联与回放。

### 一万条基准

核心回归同轮实测，使用 perf_counter 单次计时，未计造数。v1 测试库有 10,000 个作品、10,000 条绑定和 10,000 条成品路径，模拟同一 BV 的不同分 P。成品路径故意缺失，未创建一万份媒体。核验首、中、末页总数、抽样作品 ID、分 P、任务 ID、文件名和日期筛选。

| 操作 | 秒 |
| --- | ---: |
| 首次打开并原子迁移 | 2.0156 |
| 关闭后重开 | 0.0009 |
| 各取 50 条，偏移 0、5000、9950，合计 | 0.0227 |
| 标题、站点与类型组合检索，命中 1 条 | 0.0881 |
| 实时缺失状态筛选，命中 10,000 条并取末段 | 0.2995 |

未验真实账号、公网下载、真实用户库、磁盘中断、跨卷移动识别、网络盘、海量现存媒体或单个超大合集、长时间内存、桌面实机、安装升级、签名和 Android。实时状态筛选会同步检查匹配文件，慢盘可能阻塞界面。基准不代表所有设备的耗时。

## Stage 4 接口建议

先在订阅层用站点、规范作品 ID、分 P、具体媒体选择和订阅输出设置生成幂等键，同时查询持久队列中的待处理任务。跨页枚举需固定本轮边界，并应对增量期间排序变化。可按下例核对已完成版本。

```python
count, records = store.page(site=site, canonical_id=work_id, part=part,
                            kind="video", status="present", limit=60, offset=0)
product = store.verified_video(public_page, height=resolved_height,
                               codec=resolved_codec, policy=policy, extension=".mp4")
```

`page` 返回符合条件的作品总数和本页记录，检查每个 `HistoryFile.spec` 时仍须对应到目标子项。`verified_video` 只返回匹配具体规格、校验过且文件仍正常的独立视频，或返回 `None`。自动最佳先解析出实际目标。片段、字幕、附件和集合不能用主视频命中代替。未命中后仍需由订阅层检查授权、配额、时间窗、磁盘和失败退避。取消订阅与移出资源库应保持独立。
