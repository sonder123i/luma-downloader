# Windows 测试接入复核

基线 main@7349831 和[第四批联合复核](batch-4/JOINT-REVIEW.md)后的共享工作树。只做本地验收，未改业务源码、Release 工作流或既有安装。尚未提交、推送或运行远端 CI。

## 独立复验

[操作入口](../../../CONTRIBUTING.md)使用项目虚拟环境。[CI 工作流](../../../.github/workflows/ci.yml)把 fast、fault、media 分开执行，保留四组常规 unittest。下表记录本地源码快照的结果，复用项目虚拟环境。媒体和故障测试使用含两个已缓存 ZIP、没有预装 .tools/bin 的快照，实际使用本机回环。统计来自各模块外层 unittest，不重复加算嵌套子进程和额外复跑。

| 入口 | 结果 | 门禁报告时间 |
| --- | --- | --- |
| gate.py --suite fast | 14 模块，210 项 | 26.14 秒 |
| gate.py --suite fault | 12 项，含 20 轮 HTTP 回放 | 13.09 秒 |
| gate.py --suite media | 7 项 | 3.91 秒，不含缓存准备、校验和解压 |

三组均返回 0。工作树另跑 probe_core_suites.py --run，七组共 85 项通过，22.38 秒，与上表有重叠。静态 Worker 基线仍为 27 组、35 操作，未解析和重复均为 0。未运行整个旧 CI、安装器、真实网盘引擎或站点。缓存首次在线下载可用性、全新机器和 GitHub Actions 时长未验。

## 复用与边界

- [CPython 子进程测试工具](https://github.com/python/cpython/blob/3.12/Lib/test/support/script_helper.py)展示了显式管理子进程及退出清理的做法。[故障测试](../../../tests/test_fault_injection.py)改用仓库根可解析的夹具、独占目录、临时令牌和进程句柄。实测 Windows 虚拟环境启动器与 Qt 所有者 PID 不同。直接启动对应基础解释器，仅补项目路径及虚拟环境依赖，读到原子就绪记录后核对 PID。拒绝越界路径、错误令牌和已用目录。只终止自建进程。继续检查任务锁、未正常退出诊断、恢复状态和句柄增长。
- [yt-dlp 后处理测试](https://github.com/yt-dlp/yt-dlp/blob/master/test/test_postprocessors.py)用合成输入走真实媒体工具。复用本项目 [engines.lock.json](../../../engines.lock.json) 和 [fetch_engines.py](../../../scripts/fetch_engines.py)。缓存准备只下载锁定 ZIP，其中一个上游归档含网盘引擎。运行时只解压媒体工具、依赖 DLL 及真实 Worker 要求的 Deno，无网盘引擎解压或启动。缺缓存返回 3，摘要错误返回 1。临时目录在失败时也清理。原默认工具安装入口保留。
- [yt-dlp 调度测试](https://github.com/yt-dlp/yt-dlp/blob/master/test/test_YoutubeDL.py)将外部行为替换为假对象。[第二批 Worker 合约](../../../tests/test_worker_gallery_dispatch.py)复用第一批的调用记录和网络、子进程拦截，真实执行 _run。新增 9 项覆盖抖音、快手、Instagram 共六个图集检查及下载操作，核对短链解析、视频或合集分流、部分不可用、进度次序、路径与限速参数、异常后不得发送成功帧。与第一批和阶段测试合跑 39 项通过。分派验证不代表真实下载。
- 参考 [CPython 文件枚举](https://github.com/python/cpython/blob/3.12/Lib/test/libregrtest/findtests.py)，[清单生成器](../../../scripts/windows_test_inventory.py)按 tests 下 test_*.py 枚举，不导入测试。[当前清单](windows-test-inventory.json)共 206 个模块，Windows CI 直接调用 31 个，Release 16 个，重叠 15 个，两者均未直接调用 174 个。仅统计直接入组，排除 Android 独立作业、间接导入及手动 smoke。不能推算代码行覆盖率。--check 会阻断文件清单漂移、缺失模块和关键步骤缺失，常规组由 test_gate.py 对照工作流。未入组的模块仍需逐个审查环境和副作用。

## 后续

发布前核对所有未跟踪的门禁、夹具和测试文件是否随工作流一起纳入版本控制。首次在线运行需确认两个锁定归档能下载、Windows 托管机允许回环及真实媒体工具执行。避免将本机结果标为远端或真实站点通过。
