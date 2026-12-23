# Windows Stage 1–8 离线验收汇总 · 2026-12-20

**0.0.0 / preview / 未签名测试版**。Windows 源码限定离线通过，未重打包。下表按阶段记录最终结果，均为零失败，跨阶段有重叠，不累加。

| 阶段与证据 | 通过项与范围 |
|---|---|
| 1 [下载可靠性](WINDOWS-RELIABILITY-V2.md) | 401 项中 400 通过，隔离 PATH 缺 FFmpeg、FFprobe，中文混流 1 项跳过 |
| 2 [智能解析](WINDOWS-PARSER-V2.md) | 305 项，另有离屏交互 1 项 |
| 3 [下载资源库](WINDOWS-LIBRARY.md) | 359 项，含迁移、检索和文件核对 |
| 4 [订阅](WINDOWS-SUBSCRIPTIONS.md) | 309 项，最终复验 151 项，沿用首轮 158 项 |
| 5 [浏览器扩展](WINDOWS-EXTENSION.md) | 128 项，含扩展 13 项 |
| 6 [音视频工具箱](WINDOWS-TOOLBOX.md) | 261 项，含工具箱 13 项 |
| 7 [发行基础](WINDOWS-RELEASE-CHECKLIST.md) | 98 项，含发行预检等新增 17 项 |
| 8 [故障注入](WINDOWS-FAULT-INJECTION.md) | 41 项，故障注入 11 项、相关回归 30 项 |

Stage 8 唯一生产修复在 `VideoQueue.enqueue_outputs`。短写回滚后重试保存成功时清除 `_storage_blocked` 等存储错误状态。原单例从调度 0 次、exit 1 变为调度 1 次、exit 0。

## 退出警告复核

Stage 8 仅导入、20 轮和 40 轮退出均报告 156 个对象。运行中采样句柄 331，`gc.garbage` 为 0。Stage 9 在 Python 3.12.16、PySide6 6.12.0 下用独立进程对照，探针位于 `.tmp/stage9-cleanup-20261220/probe.py`。空白进程、只导入同组 Qt 模块、定义带普通 `property` 的 `QObject` 子类均为 0。仅改用 `@Property(int)` 即为 1，无需加载项目或创建实例。

仅导入 `tests.test_fault_injection` 时，按地址将 `gc.DEBUG_UNCOLLECTABLE` 输出的 156 个 `PySide6.QtCore.Property` 与类字典逐一匹配。RealStageController 53、PanBrowserModel 42、DownloadQueueModel 25、HistoryArchiveModel 16、ParsedEntriesModel 10、AccountCenter 5、Subscriptions 2、PostProcessStagesModel 2、Toolbox 1。

警告来自 PySide6 在解释器退出时处理这些类属性描述符的行为。未发现需修复的业务引用环或句柄泄漏，保留警告，未改生产代码。Stage 1、2、4 历史计数 107、145、153 未逐一复现归因。

## 未验边界

未验真实账号、公网及三站完整下载、系统剪贴板、浏览器注册、实机大文件、物理满盘、断电、真实 ACL 和长时 RSS。订阅及扩展默认关闭。干净机安装、升级回退、签名及分发仍待验收，历史包和 Android 结论不变。

## 最终联合回归核验

Stage 10 在 `.tmp/stage10-final-verify-20261220/` 隔离离屏联跑 Stage 1–8 新增的 8 个模块，115 项全部通过，0 失败、0 错误、0 跳过，exit 0。将 `.tools/bin` 加入子进程 PATH 后，`test_cn_bili.Mux.test_chinese` 补测通过，exit 0。
`link_downloader.release_meta` 只读预检和 `scripts/workspace_audit.ps1` 均 exit 0。审计检查 49 份文档，0 问题，目录统计跳过 build 57 项、.tmp 86 项。根目录无新增残留，未改源码，未验边界同上。

## 全仓其余测试回归核验
Stage 11 隔离离屏覆盖 117 个模块，按用例去重 1,913 项，1,909 通过、2 失败、0 错误、2 跳过。运行及排除清单见 `.tmp/stage11-full-sweep-20261220/modules.txt`。
A 批 468 通过、4 失败、0 错误、0 跳过，离屏主题切换耗时，运行 6 分钟后人工中止（exit -1），另 1 项未完成。B 批按模块分进程续跑并复核，1,441 通过、2 失败、0 错误、2 跳过（exit 1）。中止项及统一 FFmpeg 路径后的音频、剪辑两项均通过。
`test_cn_social` 的 `test_expired` 和 `test_real_http_and_retry` 仍期望普通 403 报过期。按 Stage 1，无明确过期时间的 403 报拒绝访问。未发现明确产品回归，未改源码或断言。
跳过 POSIX CLI 和未启用的 256 MiB 传输。排除 Stage 10 八模块、Item 120 安装器及网盘回执、启动器和打包检查、实机 D3D11 与当前用户 DPAPI。真实账号与公网未验。
