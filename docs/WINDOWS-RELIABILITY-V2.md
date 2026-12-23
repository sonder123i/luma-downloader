# Luma Windows 下载可靠性与站点兼容性 2.0

2026-12-20 · Stage 1 · Windows 工作台源码离线通过。承接[下载内核 2.0](WINDOWS-KERNEL-V2.md)、[队列 2.0](WINDOWS-QUEUE-V2.md)、[解析](WINDOWS-PARSER.md)和[账号中心](WINDOWS-ACCOUNTS.md)。既有测试包仍对应原源码。

## 使用和决策

- 在「下载队列 → 失败」选择原因，再点「批量操作 → 重试失败项」。操作只覆盖当前筛选及勾选范围。结果变空时保留原因，避免下一次点击扩大范围。选「全部原因」恢复列表。单项登录问题会引导检查账号，视频号元宝与网页辅助逐条确认。未自动提交任何授权。
- 公开地址和授权地址分开处理。视频号公开页仍用页面与媒体标识重新匹配。收到 410 或带唯一、明确过期时间的 403 时额外读取一次，重试走原断点校验。连续过期、标识变化、普通拒绝访问均停止。普通 HTTP 换址增加分集、帧率、动态范围及音轨核对，支持秒或毫秒时间戳。保留强 ETag、大小和范围校验。HLS 与 DASH 分片沿用原流程。
- 自动选择沿用可用片源、策略及上限，B 站公开结果提示账号权益。原预览档位不可用时提示改为自动最佳，下载时严格保留已明确指定的画质和编码。没有站点证据时不判定会员或 Cookie 过期。登录、会话失效、会员、地区、已移除、保护内容、限流与安全验证分别处理。网络自动重试仍需主动开启，最多三次，等待 10、30、90 秒。明确限流停止备用地址探测，安全验证交给用户。
- 保持默认重名自动重命名。「跳过已验证成品」仅在原队列有对应验证记录、文件大小及修改时间匹配时复用，核对完整 URL、分 P、目录、画质、编码、策略、片段和输出设置。未知同名文件保留并另存，新文件不会给旧文件背书。历史中仅有跳过标记的记录不能充当验证依据。文件指纹不是逐字节比对，移出原记录后可能重新下载。独立输出确认及图集沿用原冲突规则。
- 重启后排队、运行、取消中的任务转为暂停，刷新可用断点，保留失败、完成状态及原参数。单项命名错误保留勾选，启动异常释放槽位，校验错误不再阻断已排队任务。持久化失败仍阻断调度，批量保存失败回滚。没有新增数据库或持久化授权字段。

## 改动定位

下表源码路径相对 `link_downloader/`。未修改安装器、启动器、网盘回执逻辑和已有交付包。

| 范围 | 文件及核实的问题 |
| --- | --- |
| 分享和分 P | `link_input.py` 修正紧贴短链的复制文案与英文分隔符，保留查询串。 `domestic_share.py`、`bilibili.py` 传递显式分 P，冲突和不明确跳转停止，站点明确限制时不再回退读页面。 |
| 站点 | `douyin_gallery.py`、`site_media.py`、`channels.py`、`web_media.py` 处理移除、频限与视频号公开换址，沿用小红书和快手的原作品校验。 |
| 内核与诊断 | `native_ranges.py` 加固换址匹配，隔离分片传输依赖。 `worker.py`、`failure_help.py` 将解析与下载错误转为静态提示，修复 HTTP 503 及内核限流文本落入未分类。 |
| 批量与成品 | `video_queue.py`、`product_check.py` 区分入队校验和落盘失败，核对成品后再决定是否启动下载。 |
| 工作台 | `next_ui/controller.py`、`next_ui/models.py`、`next_ui/network_retry.py`、`next_ui/qml/QueueWorkspace.qml`、`PosterStage.qml`、`InspectorPod.qml` 接入原因筛选、恢复动作、公开画质提示和重名设置。 |
| 测试与文档 | 新增 `tests/test_reliability_v2.py` 与本说明。更新根目录 `README.md`、`ROADMAP.md`，以及 `docs/README.md`、`docs/NEXT.md`。修改前文件与摘要留在 `.tmp/stage1-reliability-20261220/before/`。 |

## 离线验证

按测试方法去重共 **401 项，400 通过，0 失败，1 跳过**，包括 24 项新增测试。以下命令在工作区根目录运行。隔离设置限测试子进程，用户目录、临时文件、字节码缓存均指向 `.tmp/stage1-reliability-20261220/` 下独立子目录。单元测试解释器为 `.venv\Scripts\python.exe`，从项目根及 `tests` 导入。

```powershell
$python = '.\.venv\Scripts\python.exe'
$base = '.\.tmp\stage1-reliability-20261220'
foreach ($name in 'APPDATA','LOCALAPPDATA','USERPROFILE','TEMP','TMP','HOME','XDG_CACHE_HOME','XDG_CONFIG_HOME','PYTHONPYCACHEPREFIX') {
    $dir = Join-Path $base $name
    [void][IO.Directory]::CreateDirectory($dir)
    [Environment]::SetEnvironmentVariable($name,$dir,'Process')
}
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QML_DISABLE_DISK_CACHE = '1'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = '.\tests;.'
$env:NO_PROXY = '127.0.0.1,localhost,::1'
$env:PATH = 'C:\Windows\system32;C:\Windows;C:\Windows\System32\WindowsPowerShell\v1.0'
$core = 'test_kernel_v2 test_queue_v2 test_site_media test_account_center test_parser_workbench test_http_resume test_mobile_shares test_next_ui_integration test_next_ui_contracts'.Split(' ')
$extra = 'test_failure_help test_queue_filters test_queue_recovery_hint test_queue_priority test_m5_finish_ui test_m5_sources.Choices test_quality_details test_link_input test_domestic_short_links test_cn_share test_bilibili_parts test_cn_bili'.Split(' ')
& $python -B -m unittest test_reliability_v2 @core @extra
& $python -B -m unittest test_web_media test_douyin_gallery
$env:WEB_MEDIA_HEAVY_TESTS = '1'
& $python -B -m unittest test_web_media.WebMediaWorkerTest.test_heavy_streaming_media_limit
& $python -B -m compileall -q -f link_downloader tests/test_reliability_v2.py
& .\scripts\workspace_audit.ps1
```

| 验证命令或范围 | exit | 通过 / 失败 / 跳过 |
| --- | --- | --- |
| 新增 + core + extra 联合复测 | 0 | 315 / 0 / 1。隔离 PATH 无 FFmpeg 及 FFprobe，`test_cn_bili.Mux.test_chinese` 跳过。 |
| web_media + douyin_gallery | 0 | 84 / 0 / 1。站点模块分批验证，默认不传 256 MiB。 |
| 单独启用 256 MiB 回环边界 | 0 | 1 / 0 / 0。覆盖上行跳过项。 |
| compileall | 0 | 语法检查，无用例数。 |
| workspace_audit.ps1 | 0 | 检查 41 份文档，0 问题。目录统计跳过 build 57 项、.tmp 86 项，未验证跳过内容。 |
| 离屏手动脚本，两轮 | 0、0 | 各 1 / 0 / 0，单独计。940 × 660，safe，生产 QML、模拟队列，QtTest 点击失败、网络连接、批量操作、重试失败项、全部原因。三项仅目标转为排队，零 QML 警告。 |

### 分批与排错记录

均使用上方 `-B -m unittest` 前缀，早期 core 使用继承的工具搜索路径，后续限制到系统目录。以下与联合复测重叠，不重复计入总数。

- `@core` 两轮 exit 0，分别 129 / 0 / 0。断流夹具输出预期的短读错误。集成测试自带的独立子进程显式验证 offscreen 和 Windows D3D11 两个渲染后端，未人工验收真窗口。
- `@extra` 首轮 exit 1，163 项中 152 通过、10 个 B 站协议方法失败、1 跳过。unittest 按子测试共记录 20 次失败。旧模拟提取器缺分片网络依赖，子进程未进入协议。改为仅在分片实际读取时导入。原断言未改，`test_bilibili_parts.WorkerProtocolTest` exit 0，10 / 0 / 0。再跑 `@extra` exit 0，162 / 0 / 1。
- `test_reliability_v2` 首轮 exit 1，18 / 1 / 0。连续过期夹具错误复用已耗尽的响应迭代器，改用两次独立响应。之后三轮 exit 0，分别 19 / 0 / 0、22 / 0 / 0 和 24 / 0 / 0。
- 联合复测有既有 Qt 高分屏属性弃用提示及进程退出时 107 个不可回收对象的 ResourceWarning，来源未定位。未据此推断长时间内存表现。

## 未验与下一步

未使用真实账号、会员、验证码、元宝授权、真实站点在线下载或公网压测，未验证各平台实际成功率和在线签名轮换。未构建或签名安装包，未验安装升级、长稳、真实断电、跨版本凭据与 Android 设备。历史未签名测试包结论保持原范围。

[路线图第 5 节](../ROADMAP.md)中 Stage 2 最值得先做的是让两条短链解析路径和工作台预览共用明确的作品、分集和权限字段。当前工作台根据消息文本分类，合集画质来自当前视频，无法预知每集可用编码。先将本阶段失败与冲突夹具做成解析协议回放，再按需读取所选分集，验证预览与入队一致。
