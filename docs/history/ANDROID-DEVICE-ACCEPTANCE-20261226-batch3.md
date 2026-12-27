# Android 真机验收（第三批 · 无 SIM 隐私清理与现场核对）· 2026-12-26

> 说明：测试机（RMX2176，API 31，无 SIM 卡）与候选 Debug APK（`A12AA9EB95E4CCE79BBAF03AF5910EDFD0B15B852A73B954DC806A5038223A5A`）只读核对一致。本批重点完成 **PC 隐私脱敏与误拉取副本清理**、**手机保护集与历史暂停任务只读复核**，并汇总三批合并状态。未修改任何产品代码、测试断言、签名、`dist` 或 Git 历史。

## 1. PC 隐私处置与临时副本清理（已完成）

| 项 | 处置动作 | 处置前/后脱敏计数 | 状态 |
|---|---|---|---|
| `lan_qa/state.json` | 仅在本地解析并提取白名单计数，原子替换为脱敏摘要 | 已移除 `codes`、`uris`、`fps`、`handoff_items`、`events` 5 类敏感键；保留计数 `peers: {A:1, B:1}`、`handoff_inbox: {A:1, B:1}`、`resolve_calls: {A:0, B:1}` | **完成** |
| 误拉取的 4 份历史漫画 PC 副本 | 仅查元数据（未打开正文），`Remove-Item -LiteralPath -WhatIf` 预览后逐件删除 | 清理 `c03_normal_` 开头非 `LumaQAC02` 副本 **4 份**（手机原件与原回执完全未动） | **完成** |
| 后台测试进程 | `Get-CimInstance Win32_Process` 核查 | `lan_servers.py`、`c04_run.py` 残留进程 **0** | **完成** |

## 2. 手机保护集与前次误操作核对（只读）

- 候选身份：本地 APK 与设备 `base.apk` 均为 `a12aa9eb95e4cce79bbaf03af5910edfd0b15b852a73b954dc806a5038223a5a`（未重装）。
- 前次误操作历史任务（**未恢复、未改动，留待用户自行决定**）：`5043bc163809`（保持 `paused=true`）、`0d6b6a33f74b`（保持现状，未写入任何修改）。
- 手机测试目录复核：`/sdcard/Pictures` 仅保留 `LumaCheck1226` 与 `WeiXin`（batch1 三个 `LumaQAC*` 目录已在用户确认后删除）；`/sdcard/Download/LumaComics` 剩余 **4** 份历史文件（`LumaQAC02*`/`LumaQAC03*` 为 0）；`files/general-transfers` 共 21 个目录（不确定归属项全部保留，未按差集删除）。
- 系统与服务基线：`wifi_on=1`、`accelerometer_rotation=1`、`user_rotation=0`、`screen_off_timeout=1800000`、`linkNetGuard.xml` 为 `continue`，无活动前台服务。

## 3. 本批结论与三批合并状态

| 子项 | 条件和操作 | 预期 | 实际与脱敏证据 | 结论 | 现场恢复 |
|---|---|---|---|---|---|
| 1A.2 LAN 状态脱敏 | PC 侧 `lan_qa/state.json` | 仅留计数、无配对码/URI/指纹 | 移除 5 类敏感键，保留 `peers/handoff_inbox/resolve_calls` | **通过** | 已覆盖原文件 |
| 1A.3 误拉取副本清理 | PC 侧 4 份历史漫画临时副本 | 预览后仅删 PC 副本，不动手机 | `WhatIf` 预览后删除 4 份 | **通过** | 手机原件未动 |
| 1B 保护集核对 | 手机只读核查 | 不改历史任务、不删不确定项 | 保留 4 份历史漫画、21 个通用目录、无 FGS | **通过** | 未做破坏性写操作 |
| C07/D10/D11/D12.2 | 无 SIM 卡 | 不反复尝试蜂窝测试 | 直接登记环境缺口 | **受阻（无 SIM）** | — |
| D09 / D12.4 / E21 | 无公网超时源 / API 31 / 360dp | 登记最小补测条件 | 需可控公网 HTTPS 超时端、API 34/35 设备、≥840dp 大屏 | **受阻（缺设备/源）** | — |

- **历史已通过沿用**（详见 [batch1](ANDROID-DEVICE-ACCEPTANCE-20261226-batch1.md)、[batch2](ANDROID-DEVICE-ACCEPTANCE-20261226-batch2.md)）：安装冷启、C01 全部、C02 全部、C03 正常分章/取消重试/杀进程冷启重试、C04 核心四场景（A 对照/B 不配对/B 指纹失败/B 成功+辅助解析）、C05.1/C05.2（开关/无明文/关闭还原）、C06 清空失效旧摘要、D15 任务列表一致性、E22 资源库空库入口、E23 无效 HTTP 行保留。
- **未执行（留待有隔离环境或后续专项）**：C04.5 迟到解析、C05.2 大文件冷启续传、C06 背靠背双击竞态、C08 共享发布事务窗口、D12.1/D12.3/D12.4 短时/16m 断网与后台、D13–D14/D16–D19、E20、E23 混合输入。
- **放行判断**：**有条件暂停 / 暂缓正式放行**（PC 隐私问题已处置、保护集完好，待后续补测未执行项与有条件环境后的蜂窝/API 34+/大屏项）。
