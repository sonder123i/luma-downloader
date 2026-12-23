# Luma Windows 发行预检与验收矩阵

2026-12-20 · [路线图](../ROADMAP.md)第 5 节 Stage 7 · **0.0.0 / preview / 未签名测试版**。Windows 源码限定离线通过，正式发行仍受阻。本轮未重打包，既有包沿用原证据范围。

## 源码与保守约定

- `brand.py` 增加版本、渠道和测试版标签，Qt 应用版本与经典侧栏共用。保留原显示名和 `LinkDownloadDesktop` 数据身份。仅更新版本号不会自动切换正式渠道。
- `release_meta.py` 对照源码中固定的 `pyproject.toml`、`uv.lock`、`engines.lock.json` 原始字节 SHA-256，再核对两处项目版本和 CPython 3.12 的已安装依赖版本。锁中 20 个第三方包有 19 个适用，排除仅限其他解释器的 brotlicffi。锁文件变动时停止使用对应输入，人工复核后才能换基线。缺件、版本或摘要漂移退出 1。未校验已安装 Python 文件逐字节完整性。
- 上游 LinkDownloader 2.8.1 与 Deno 2.9.8 的归档先验摘要，再按锁内路径唯一匹配成员，逐个比对本地 11 个 EXE/DLL。报告含实际摘要。首轮直接按根路径查找失败，核对归档后允许外层中文目录。预检不执行工具、不联网、不修改锁和构建脚本。
- `diagnostics.export_diagnostics(directory, modules, error=None)` 由调用方显式提供已有目录和聚合值，原子替换本地 `diagnostics.json`。仅接收 queue、library、subscriptions、extension 的 status、count、errors 代码计数。未知字段舍弃，无数据用 unknown 或 null。只保留系统类型、Python 和应用版本、固定异常类与最近 16 帧模块及行号。无原文、源码行、文件路径、用户名、任务内容或链接。未接 UI 导出按钮、全局异常钩子或上传服务。
- `__main__.py` 与 `next_ui/app.py` 分别在经典窗口和工作台引擎初始化前登记。数据根下 `diagnostics/{classic,workbench}.running.json` 在正常返回 0 时移除。异常、非零返回或强退留下标记，下次同入口获得锁后只重建一份脱敏的 `<入口>.previous.json` 供本机查看。保留最近一次异常摘要，不恢复或改写任务。同入口已有实例或记录不可写时继续启动但放弃本次记录。删除失败可能误报，标记不能证明闪退原因。启动登记前的失败和未传播到外层的 Qt 回调异常未覆盖。
- `update_check.py` 仅接受已解码的 v1 字典，必填且禁止额外字段。schema 固定 1，version 按 SemVer 排序，channel 取 preview 或 stable，notes 为非空文本，url 限默认端口 HTTPS 域名与静态文件路径，size 为正整数字节，sha256 为 64 位十六进制，min_data_version 为非负整数，signature 取 unsigned 或 signed。stable 要求最终版本及 signed 声明。声明不构成验签。调用方显式传入本地数据版本，同版、降级、仅构建号不同或数据版本不足均返回 False，非法清单抛 ValueError。无远端、下载、安装或自动放行路径。

## 干净 Windows 标准用户矩阵 · 全部待验

先在隔离的干净 Windows x64 虚机建立标准用户和快照，无开发环境、无真实个人资料。冻结候选后逐项执行，任一数据丢失、错下、覆盖、泄密或无法回退均阻断发行。

| 场景 | 操作与证据 | 通过条件 |
| --- | --- | --- |
| 来源和签名 | 对照独立可信清单核对安装程序、便携包、内嵌负载大小与 SHA-256。核验 Authenticode 发布者、信任链、时间戳和吊销状态，记录 SmartScreen 表现 | 摘要、身份和签名策略均满足要求，拒绝篡改件，不绕过告警 |
| 首次安装 | 从含空格及中文的普通用户目录交互安装，分别启动两个入口，记录权限、实际程序来源和版本 | 无需管理员权限，入口正确，未验订阅及扩展保持关闭 |
| 工作台 → 经典 → 工作台 | 源码默认或 `--next-ui` 为工作台，`--classic` 为经典。包内入口按候选实际参数核对。用离线样本创建暂停、失败、已完成和多分集记录，关闭后交替打开 | 两端读回 `video-tasks.json`、`history.sqlite3` 的 ID、状态、分集和成品关联，无重复提交，成品摘要不变 |
| 经典 → 工作台 → 经典 | 反向写入队列与历史，备份关闭后的数据，另查工作台资源库、订阅及设置 | 共有字段一致，经典未展示的字段和 `subscriptions.json` 保留。历史库当前 schema 2，订阅格式 1，分别核验 |
| 升级与失败回退 | 用独立数据副本升级，模拟空间不足、拒写、进程中断。关闭程序后恢复上一版，必要时恢复配套升级前数据副本，双入口再读 | 旧版遇高版本库不得覆盖，能回原版读回。比对业务记录及成品摘要，单列锁和诊断文件变化 |
| 卸载和重装 | 验证保留数据选项，检查成品、历史、队列和快捷方式，再安装读回 | 数据及作品保留，无失效入口和多余自启 |

## 授权实测门槛 · 待授权

按[账号中心](WINDOWS-ACCOUNTS.md)前三个视频平台暂列哔哩哔哩、YouTube、微信视频号，冻结时以授权名单为准。每站分别测正常完整下载、会话失效及重新授权、临时地址过期换址与断点恢复，核对作品和分集、预期画质、时长、音视频轨、可播放性及成品摘要。视频号第三方解析单独确认。按站点和场景记样本数、成功数、失败分类、恢复数与未验项，禁止记录账号和原始链接。三站本轮各 0 个在线样本，无成功率结论。签名、干净系统、数据安全和授权实测均须另行通过。

## 离线证据

仅测试进程重定向用户目录、AppData、临时目录、缓存和会话目录到 `.tmp/stage7-release-20261220/`。Qt 离屏、禁用 QML 磁盘缓存。PYTHONPATH 含 tests 与仓库根。临时 isolated.py 仅重定向 Qt 路径和既有测试的临时根，用 unittest 加载下列原用例。smoke.py 写入模拟遗留标记，用隔离数据目录、safe、无引擎、200 ms 定时退出运行工作台并断言摘要及清除结果。

```powershell
$py = '.\.venv\Scripts\python.exe'
$d = '.\.tmp\stage7-release-20261220'
& $py -B -m compileall -q link_downloader tests/test_release_readiness.py
& $py -B -m link_downloader.release_meta
& $py -B -m unittest test_release_readiness
& $py -B -X faulthandler "$d\isolated.py" test_release_readiness test_entry_defaults.EntryDispatchTest test_reliability_v2 test_library_v1 test_subscriptions test_extension_bridge test_toolbox
& $py -B "$d\smoke.py"
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/workspace_audit.ps1
```

编译、预检、工作台离屏启动均退出 0。新增 `tests/test_release_readiness.py` 17 项通过，包含真实子进程异常退出、替换失败与敏感数据注入。联合回归含上述用例共 98 项通过。两组均失败 0、错误 0、跳过 0、退出 0。经典入口仅分发桩和恢复组件验证。未执行 Item 120、旧包升级矩阵、真实安装签名、账号、公网或实机测试。

工作区审计退出 0，47 份文档、0 个问题。审计进程单独使用 `$d\audit` 下的 sitecustomize.py 限制目录统计，排除任务保护的构建树和 .tmp 下 a01、a15，未改审计脚本或文档校验逻辑。另有 build 57 项、.tmp 86 项统计跳过。

## Stage 8 建议

1. 注入磁盘满、拒写与断电，逐点重开核对队列、历史及恢复标记。
2. 双入口并发、强退重启和取消竞态下核查重复入队、残锁及迟到回调。
3. 用离线过期换址、断流和限流回放做长时间循环，检查成品摘要、临时文件、句柄和内存增长。
