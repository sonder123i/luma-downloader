# 第三批并行分工

从同一工作树分别发送下面四份独立提示词。可同时启动，若只开两个会话，优先 003B、005B。各自只新增指定文件，无人修改现有测试、业务和公共文档。主控独占 [TASK-002](../TASK-002.md)、Android 源码、现有脚本、现有工作流和 docs/NEXT.md。

- [003B Android 离线 JVM 持续集成](003B.md)　`.github/workflows/android-jvm.yml`、`tests/test_android_jvm_workflow.py`
- [005B Windows 核心测试候选实测](005B.md)　`scripts/probe_core_suites.py`、`tests/test_probe_core_suites.py`、`docs/plans/engineering-audit/batch-3/005B-results.md`
- [010A Worker 分派行为基线](010A.md)　`scripts/audit_worker_dispatch.py`、`tests/test_worker_dispatch_baseline.py`、`tests/fixtures/worker-dispatch-v1.json`
- [011A 分享解析性能测量工具](011A.md)　`scripts/bench_share_routing.py`、`tests/test_bench_share_routing.py`、`docs/plans/engineering-audit/batch-3/011A-results.md`

各单另有本目录 handoff-编号.md 和独立 .tmp 子目录。003B 只跑 JVM，005B 不跑 tray 或 Android，010A 不导入 worker，011A 只测固定 Python 输入。全局审计只读。工作树中许多依赖尚未跟踪，不能把本机通过当成干净检出通过。

主控收回四份交接后先核对写集和输入哈希，重放失败变体，再复跑真实入口。003B 需核实所有脚本及夹具被纳入版本控制后才可接线。005B 不自行扩 CI。010A 未证明行为等价前不动分派。011A 数据不作为放行阈值。发布、签名、Wrapper、设备、真实账号与远程工作流另排。
