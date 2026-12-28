# Windows 智能解析 2.0

2026-12-20 · [路线图第 5 节](../ROADMAP.md) Stage 2 · 工作台源码在限定离线范围通过。沿用 [Stage 1](WINDOWS-RELIABILITY-V2.md) 的公开跳转检查与下载时复核。本次没有更新历史安装包。

## 使用

1. 在微光工作台粘贴多行分享文案。先按输入顺序展示结果，首条有效项激活。公开短链展开后，等价长链复用同一张卡和已有选择，保留首次出现的位置。B 站同一作品的 P1 与 P2 各自保留。跳转冲突时请复制详情页重试。
2. 设置中的「监听剪贴板自动提示导入链接」默认关闭。开启后仅响应后续复制，等待 400 毫秒后检查，最多 8000 字符。工作台仅显示条数，确认后才导入。忽略、关闭都不会入队。关闭后清除待确认内容。
3. 选中合集或多 P 中需要的项目。开发版在同一条目刷新分集时保留搜索词和「隐藏已选」，原分组仍存在时继续使用。刷新后按最新列表计算筛选结果，切换作品时重置筛选。输入序号范围时，仅勾选当前筛选中实际存在、可选且尚未选中的分集。比如列表只有第 1、5、9 集，输入 5-9 会选中第 5 和第 9 集。撤销批量操作会保留之后手动更改的选择和刷新新增的项目。所选项目缺少下载链接时，需重新解析或取消勾选后再提交。待查项目可以直接用逐集自动最佳。要指定画质或编码，点「读取所选画质」，读取完成后选共同档位。读取中或失败时先等候、重查或取消勾选。核对失败时整组选项不会部分提交。实际文件写入仍可能遇到单项错误。
4. 登录、导入或清除会话后重新解析。由当前卡发起的登录会重读该卡。若原档位在新结果中不可用，自动恢复最佳并说明原因。

## 约定和改动

- `link_downloader/domestic_share.py` 的 `identity(url)` 返回公开字段 `site`、`canonicalId`、`canonicalUrl`、`mediaType` 和适用的 `part`。待展开短链没有作品 ID。未覆盖的网页保持原有分派，不猜身份。B 站未指定 P 的作品身份按 P1 比较，单独粘贴多 P 页面仍沿用原勾选规则。未尝试跨 AV/BV 编号推断同一投稿。
- `domestic_short_links.py` 的 `Resolved.identity()` 与经典分享入口共用抖音、快手、小红书解析器，保留原有传输边界。小红书访问上下文独立保存在内存。经典页继续按原协议处理分 P 错误。工作台在接收 B 站跳转时再次核对请求分 P。
- `link_input.py` 在词法解析后按规范页归组。`clipboard_watch.py` 只提示识别出的 HTTPS 分享页，包括上述四站、YouTube 和无提取码的已知公开网盘分享格式。用指纹去重，工作台只导入筛出的地址。经典页保留单条公开分享的短中文前缀。普通网页、带密码分享及无法判定公开性的直链不自动提示。
- `worker.py` 在上游异常转换为用户提示前生成诊断代码，保留旧文本接口。上游仅给出字符串的提取器仍需在该边界匹配原始异常。工作台按 `diagnostic` 选择 `recovery`，例如登录、重贴、等待、重读或恢复自动档。没有结构化原因的旧帧回退为未知。成功的 `permission` 表示公开、会话或临时授权来源，不证明会员资格。
- `next_ui/preview_bridge.py` 同批按授权代次、操作和规范地址合并请求，最多同时启动 4 个任务。取消最后一名订阅者才取消底层作业。仅缓存成功的已知作品点播元数据，内存上限 128 条，临时授权、带访问上下文的笔记、直播和失败结果不复用。替换批次、取消或显式刷新时失效。`next_ui/accounts.py`、`next_ui/site_window.py` 通知会话变化，工作台撤销对应站点的旧结果和请求。未监控其他进程直接改写凭据文件。
- `quality_details.py`、`next_ui/controller.py`、`next_ui/qml/PosterStage.qml` 和 `EpisodePicker.qml` 保存逐项 `qualityState`、`qualities`、`permission` 和选择状态。当前视频元信息只证明当前集。多选画质取交集，不沿用单集码率、体积和编码说明。取消或换选后丢弃迟到结果。列表中的原始地址保留在控制器内。
- `history_bridge.py` 补充签名、会话等敏感参数过滤。工作台使用规范作品页写历史、入队和保存封面，拒绝无法安全保存的签名地址。预览返回的临时直链、授权头不会作为任务参数或历史字段。未修改历史或任务存储结构。

## 离线验证

使用项目虚拟环境和进程级隔离目录 `.tmp/stage2-parser-20261220/`。APPDATA、LOCALAPPDATA、USERPROFILE、HOME、TEMP、TMP、XDG_CACHE_HOME、XDG_CONFIG_HOME、PYTHONPYCACHEPREFIX 分别指向其下同名目录，另建 USERPROFILE/Downloads。LINK_DOWNLOADER_BILIBILI_SESSION_DIR 指向 sessions。仅使用系统 PATH，PYTHONPATH 为 tests 与项目根。设置 QT_QPA_PLATFORM=offscreen、QSG_RHI_BACKEND=software、QML_DISABLE_DISK_CACHE=1、PYTHONNOUSERSITE=1、PYTHONDONTWRITEBYTECODE=1、PYTHONUTF8=1。命令在项目根运行。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m compileall -q link_downloader tests/test_parser_v2.py
& $py -B -X faulthandler -m unittest -v test_parser_v2 test_reliability_v2 test_parser_workbench test_link_input test_domestic_short_links test_cn_share test_bilibili_parts test_next_ui_integration test_next_ui_contracts test_next_ui_motion test_account_center test_ui_shell.ClipboardWatcherTest
& $py -B -X faulthandler -m unittest -v test_quality_details test_site_media test_history test_bilibili_collection test_youtube_playlist
.\scripts\workspace_audit.ps1
```

| 最终检查 | exit | 通过 / 失败 / 跳过 |
| --- | --- | --- |
| compileall | 0 | 语法检查 |
| 新增及核心联合回归 | 0 | 224 / 0 / 0 |
| 画质、网页授权、历史、B 站合集及 YouTube 播放列表 | 0 | 81 / 0 / 0 |
| 离屏交互补验，单列 | 0 | 1 / 0 / 0 |
| 工作区审计 | 0 | 42 份文档，0 问题。目录统计跳过 build 57 项、.tmp 86 项，未验跳过内容。 |

共 305 个 unittest 用例。新增 `tests/test_parser_v2.py` 的 13 项包含五站各 20 行、逐行站点和激活状态、追加与重定向去重、冲突和取消、模拟会话切换及真实队列参数、逐集交集和失败重查、伪剪贴板定时事件、标准输出与错误流及临时目录内历史和任务文件检查。离屏交互补验复用 test_next_ui_motion 的 940 × 620 safe 生产 QML 测试架，模拟两个分 P，QtTest 点击读取按钮，检查两项已核对、按钮消失、无 QML 警告。集成测试自带的渲染子进程单独检查 offscreen 和 D3D11。

排错记录不重复计数。首轮分 P 旧测试在三个错误参数子例失败，恢复经典页错误处理时序后通过。联合运行曾在首个动效测试的 Qt 事件循环中异常退出（exit -1073740791、-1073741819）。单独复现到无父对象的测试预览桥与后续 QML 事件处理，改由控制器持有该夹具，最小组合及两轮联合运行分别通过。额外 81 项退出时仍报告 145 个不可回收对象。没有证明它与 Stage 1 的 107 个对象同源，未扩展清理范围。

## 未验范围与 Stage 3

没有连接真实账号或公网、读取真实系统剪贴板、实测付费权益或真实下载。未验外部登录变更、超大合集性能、长期内存、桌面视觉与无障碍、安装升级、签名和 Android。五站 100 行使用模拟作业验证排序、选择、并发上限和取消，未发出 100 次公网请求。

资源库可从 `domestic_share.identity` 取得作品与分 P，以站点、作品 ID、分 P 和具体媒体选择定位源条目，合集保留父子关系。版本另外记录实际输出类型、清晰度、编码、策略、片段和附件，关联现有任务 ID、历史 ID 与成品校验信息。复用前核对文件，避免把自动最佳请求当成最终成品规格。只持久化经校验的公开页和必要标识，排除临时地址、授权上下文和整帧预览数据。
