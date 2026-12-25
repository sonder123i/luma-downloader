# 第四批并行任务

四份单可直接交给四个独立会话。每个会话只读自己的提示词并按其写集执行。优先 005C、005D。主控独占 Android、Gradle、签名、CI、全部 scripts、许可清单与公共交接。本批不操作 .github，不改生产代码、冻结数据或公共门禁。

| 单号 | 目标 | 独占文件，另各有本目录 handoff-编号.md |
| --- | --- | --- |
| [005C](005C.md) | 输出流水线的根目录导入与临时文件隔离 | `tests/test_output_pipeline.py`、`tests/test_output_pipeline_isolation.py` |
| [005D](005D.md) | 队列回归与真实网盘引擎验收拆分 | `tests/test_queue_regression.py`、`tests/pan_engine_recovery_smoke.py`、`tests/test_queue_engine_boundary.py` |
| [005E](005E.md) | 桌面测试夹具消除共享目录和导入副作用 | `tests/test_parity127_desktop.py`、`tests/test_core_update_prefs.py`、`tests/test_desktop_harness_isolation.py` |
| [010B](010B.md) | Worker 首批分派行为契约 | `tests/test_worker_dispatch_behavior.py` |

每人只在 .tmp/batch-4/编号 下建独立临时目录。禁止同时操作旧 parity127、tray、截图路径或真实网盘引擎。005C 可用现有本机回环与合成样本。005D 只用假引擎。005E 先隔离后实测。010B 所有外部调用都要拦截。任何人都不得把候选加入 CI。

## 主控收回后

核对四份交接、路径、快照与方法名，复跑第三批探针单测、Worker 静态清单及新增行为测试。按每项证据复查 scripts/probe_core_suites.py 对旧路径和阻塞原因的说明。只在真实引擎完全隔离、偏好夹具并发无冲突、离屏与媒体依赖已确认后才允许调整对应候选。test_fault_injection 的固定目录、窗口强杀与夹具导入仍另排。探针仍受阻时不能把分项通过写成整体通过。
