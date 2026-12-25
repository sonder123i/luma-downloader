# 第四批独立联合复核与 Windows 快速检查

基线 main@7349831 加共享工作树。复核前比对[四份任务](README.md)、交接、git 状态、文件摘要和测试 AST。9 个 Python 文件的交接后哈希全部匹配，4 个已有文件的开工摘要与 HEAD 内容一致（考虑换行）。加 4 份交接共 13 个路径，无交叉。核对关键只读输入，未见覆盖他人改动或新增产品改动的证据。多人共享未提交工作树且缺少开工全树逐文件快照，不能逐一归属历史写入。下列主控修正发生在核对之后，原交接保留作历史证据。

| 交接 | 独立发现与处理 |
| --- | --- |
| [005C](handoff-005C.md) | 7 个原方法均在。沙箱拒绝启动媒体工具时 3 项报错，放行本机工具后 7/7，含回环与合成媒体。原隔离测试只推导截图路径。补开关开启时实际渲染两张独立 PNG、核对签名与清理，关闭时验证不生成。同步覆盖 TMPDIR，去掉子进程优化开关，防止 assert 被移除。主题另缓存图标，按确认图文件名检查。 |
| [005D](handoff-005D.md) | 原 20 项按 19 项合成回归与 1 项真实恢复拆分，测试方法 AST 全部保留。真实入口用假加载器复现空套件返回 0，wasSuccessful 也允许跳过。改为必须精确传一个开关且实跑 1 项，无跳过或预期失败。未知和重复参数拒绝。边界测试从 9 增到 10。未启动真实引擎。 |
| [005E](handoff-005E.md) | 6 项偏好及 8 项隔离通过。交接明确未跑完整桌面套件。补跑 34 项发现 1 项失败，旧断言在有效系统目录下仍预期保留自定义目录。按 desktop_parity.resetDirectory 实现分别覆盖系统目录缺失时保留并报错、存在时恢复隔离 Downloads 并应用到控制器。复跑 34/34。导入副作用检查改为子进程审计本进程写入，避免并发兄弟目录变化干扰。 |
| [010B](handoff-010B.md) | 24 项行为测试与 6 项 phases 合跑 30/30，含五条分派和四种内存变异。静态检查 27 组 35 操作，无重复或未解析。外部接缝为模拟，未覆盖真实站点。 |

## 本地验收

仓库根使用项目虚拟环境。以下各组存在重叠，不累计为覆盖率。

    .\.venv\Scripts\python.exe -B scripts\gate.py --suite fast --dry-run
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite fast
    .\.venv\Scripts\python.exe -B scripts\probe_core_suites.py --run
    .\.venv\Scripts\python.exe -B scripts\audit_worker_dispatch.py --check

- [Windows CI](../../../../.github/workflows/ci.yml) 在锁定依赖安装后单独执行 fast，原有四组与 Release 不变。fast 逐模块独立进程，固定集合、私有临时目录、超时、结构化结果和数量下限。工作树 24.69 秒，去除 .tools 和旧临时数据的源码快照 28.08 秒，均 12 模块 197 项，退出 0，无跳过、预期失败或意外成功。复用本机虚拟环境，未在新机器重新安装依赖。
- 组成包括队列 19、引擎边界 10、业务 11、网络守卫 3、更新偏好 6、桌面隔离 8、输出隔离 2、镜像 27、Worker 行为 24、静态基线 22、探针 22、入口 43。数量下限只能识别数量减少，不能证明业务覆盖完整。
- 复现旧探针将 1 项预期失败计为 PASS，已修正。隔离合成树通过实际 fast CLI 注入跳过、预期失败、断言失败和 19 减到 18，分别返回 3、3、1、3。2 表示参数错误。预览不执行测试。
- 七组探针复跑 6 组 73 项通过，故障注入因固定目录、窗口强杀及夹具导入问题未执行，整体退出 3。完整媒体流水线依赖未入库的 FFmpeg 和 FFprobe，仅本机验收。完整桌面套件也未接入 fast。
- 没有暂存、提交、推送、执行远端 Actions 或发布。原 CI 全流程、真实引擎、安装升级及真实外网未验。以后提交须连同未跟踪的门禁、测试、辅助脚本和冻结夹具一起核对。下一步单独隔离故障注入并为媒体套件准备可复现的工具环境。

## 主控复核后文件 SHA-256

- scripts/gate.py 10041b27ebcd00e885bc090c67f396178a40f7795b6bb247110e31447bf67e6c
- scripts/probe_core_suites.py 2048427a5e5980a4523bb45140830fc17880a151a4179587f034f16a57595d40
- tests/test_gate.py 5df3da6b600f20dc2e4cb3322f8f5ad25887b5c3b2e23fff691651acc257373f
- tests/test_probe_core_suites.py 889f992b535ecd923a9d5c111604a6717a1dc7d02a3edfd80ef048d97633e258
- tests/test_parity127_desktop.py b947649986995b0be64404392506d478db59ab08124bb7f2e4e5e54670924001
- tests/test_desktop_harness_isolation.py bc8410a5f4e244519b77ab19417825da55c113e069fd2518988325523af8711d
- tests/test_output_pipeline_isolation.py 06fea94de0246144fb887870d7039d2941ae405920290129ebcc3a502621348a
- tests/test_queue_engine_boundary.py 14644ffd49ad1ab605ea7666edcbe1a2a8fce5d2b742bc6c1c074c474a1c9a0d
- tests/pan_engine_recovery_smoke.py 3bd7b206222ea3fe60712b9ffdf46c98df11feaed8f13eac8a77ac44d906d443
- .github/workflows/ci.yml 21d1baadf4a5dd2345efed3472dbe9012dad19740936a9bc5ea5e932a4b04619
