# Q1 D03、D06 首轮验收 · 2026-12-28

输入为 [Q0](../history/LUMA-Q0-20261228.md) 工作树及本轮 Windows 源码修改。Android 复用既有实现并重新运行 JVM 检查。**仅限离线与回环，未打包，相关候选暂不放行。**

## D03　普通文件断点

修复前在隔离目录预置 3 字节旧前缀，移除强 ETag 后返回等长新版本后半段，Windows 原生引擎会把混合内容报为成功。另有空 200、403 和 416 导致截断或清理原文件。旧测试只改变标签、内容相同，无法单独证明成品正确。

现在仅在来源、强 ETag、长度、区间和本地偏移相符时接续。异常响应停止拼接，保留可用断点。服务器忽略范围请求时，单连接仅在同一版本、长度正确且收到首块后从头替换。版本变化需明确选择「重新下载（全新）」，此操作会放弃原暂存。无可靠校验标识的中断任务可能需要从头下载。

| 场景 | 观察结果 |
|---|---|
| 合成响应 A/B | 正常 206 核对 Range、If-Range 与成品摘要。缺校验标识、错误起点、错误总长、同长异内容、空响应、403、416 均不发布错误成品。显式全新下载可取得 B |
| Windows 回环 | 既有多连接暂停与管理器重建。另预置 1 MiB 样本的 131072 字节断点，重建管理器后核对服务端续传起点、强 ETag 和实际成品 SHA-256 |
| Android 回环 | check_general_download.py 的 GeneralDownloadChecks 101 项、GeneralRangeLiveChecks 取消与 12582912 字节续传、GeneralTransferLiveChecks 暂停恢复、断线、416、断点写入失败保护通过 |

## D06　原链接、任务身份和隐私

修复前 Windows 普通任务列表隐藏了查询参数，但 segments.json 仍包含原始地址。现在断点 v2 仅存绑定任务编号和完整来源的摘要。旧私密任务仅在确认暂存目录归属、来源占位一致后迁移。无可信来源记录的旧任务不能凭相同文件名接回。新建下载前应保留旧任务，确认成品后再决定如何处理。

使用文件工作台「补原链接」，输入创建该任务时的完整地址。新签名或不同查询参数会被拒绝。重启后普通继续、批量重试和定时调度均不能代替补链。已完成任务保留完成状态。

| 场景 | 观察结果 |
|---|---|
| Windows 任务管理器 | 假签名检查覆盖任务、暂存、公开列表。错链不发请求，写盘失败回滚，原任务编号不变。20 个独立任务各由两个线程同时补链，每轮仅接受一个。真实回环完成后再次重开仍为已完成 |
| Windows 离屏 | 文件工作台点击补链，错误输入保持暂停，正确输入排队并清空。另测媒体任务与附件占位、诊断脱敏、模拟资源库账号范围隔离 |
| Android JVM | check_general_manager.py 通过，覆盖缺原链导入、错链拒绝、同任务接回、旧明文记录清理和撤销保存。服务与网络为模拟 |

## 复测入口与剩余风险

按[开发规则](../DEVELOPMENT-RULES.md)使用项目虚拟环境、硬超时、Qt 离屏和串行 JVM。Windows 新增 [断点用例](../../tests/test_download_checkpoint_quality.py)与 [界面用例](../../tests/test_download_ui_offscreen.py) 的 test_private_rejoin_dialog_checks_original_task。相关回归为 test_general_download_core、test_general_download_manager、test_download_security_edges、test_release_r01_p1_fixes 的签名链接项，以及 test_queue_repaste、test_review_queue_d1 的 QueuePrivacyTest、test_smart_acceptance_matrix 账号范围与 test_reliability_v2 私密诊断。Android 入口为 [传输](../../android/tests/check_general_download.py) 和 [管理器](../../android/tests/check_general_manager.py)。

Windows 最终回归合计 74 项通过。普通下载与安全 37 项，离屏界面、队列、账号范围和诊断 18 项，test_media_resume 8 项，test_http_resume 与 test_dash_resume 11 项。后两组首次缺 public_network_fixture，加入 tests 模块路径后通过。覆盖本机 Qt 工作进程暂停重开、HTTP 校验、DASH/HLS 清单变化。Android 另跑 check_s03_checkpoint、check_s03_failover_identity、check_s03_retry_budget，身份、范围决策、换源、429 退避和 86 项重试预算检查通过。

下一步按 [S03](android-alignment/S03.md) 补真机冷启动与分段请求证据，再做双端实际通知、真实账号切换及授权链接过期复测。仅测合成数据，未检查真实历史目录，无法保证既有孤立、损坏或无法写入的旧断点已经清除原始地址。未验证公网下载、真实账号、Android 系统服务、真机锁屏、外部下载引擎、安装包或完整变体。独立包级复核留待候选冻结。
