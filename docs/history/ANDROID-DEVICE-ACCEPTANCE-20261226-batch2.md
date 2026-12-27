# Android 真机验收（第二批续跑记录）· 2026-12-26

> 状态：在第一批（`ANDROID-DEVICE-ACCEPTANCE-20261226-batch1.md`）基础上续跑完成本批具备条件的 C04/C05 核心实测与 C07/E22 UI 核对，并修复了 `lan_servers.py` 的锁重入与配对码消耗后快照异常。受限于环境（手机 SIM 无移动数据承载、无 API 34/35 与 ≥840dp 大屏设备、无可控公网超时 HTTPS 源/可控 SAF 故障提供方），相关分支如实标注受阻/未执行。证据根目录 `.tmp/luma-qa-20261226/`（下文简称 `$QA`）。

## 1. 候选与基线核对（真机 / 通过）

- 本地 APK：`android/build/outputs/apk/debug/link-mobile-debug.apk`，SHA-256 `A12AA9EB95E4CCE79BBAF03AF5910EDFD0B15B852A73B954DC806A5038223A5A`（与 batch1 一致）。
- 设备：唯一在线已授权 USB 设备，已安装 `base.apk` `sha256sum` 等于 `a12aa9eb95e4cce79bbaf03af5910edfd0b15b852a73b954dc806a5038223a5a`（未重装、未改代码、未改签名）。
- 开工 `FreeVirtualMemory`: `6406384 KB`（>6 GB）。PC Wi-Fi/以太网 IP: `192.168.101.6`。

## 2. 本批新增验收结果

| 编号和子场景 | 前置条件及证据类型 | 操作与关键时刻 | 预期 | 实际与证据路径 | 结果 | 清理 |
|---|---|---|---|---|---|---|
| C04.1 A 端配对对照 + 交接 | PC 双 TLS 接收端（`lan_servers.py`，已修锁重入与 `build_pairing_uri` 异常），真机配模拟服务 | 解析 A 端 URI → 「安全配对」→ 发送 `qa-c04-a-control` | A `peers=1`、`handoff_inbox.A=1`、B 为 0 | `peers: {"A": 1, "B": 0}`，`handoff_inbox: {"A": 1, "B": 0}`，UI 显示「已配对」「配对成功（X25519 + HTTPS/TLS 指纹钉扎）」 | **通过** | 服务端已停、手机已断开 |
| C04.2 切换 B 不配对 | 已配对 A | 解析 B 端 URI（不点「安全配对」）→ 尝试发送 `qa-c04-b-nopair` | UI 回「未配对」，A/B 均不新增 | UI 显示「未配对」，`handoff_inbox` 维持 `{"A": 1, "B": 0}` | **通过** | 同上 |
| C04.3 B 配对失败 | 无效/篡改指纹 URI | 解析并点「安全配对」 | 拒绝配对，B `peers=0`，不入箱 | UI 提示「配对 URI 无效：Invalid TLS certificate fingerprint」，`peers.B=0`，`handoff_inbox: {"A": 1, "B": 0}` | **通过** | 同上 |
| C04.4 B 配对成功 + 电脑辅助解析 | B 端有效 URI | 清空输入框 → 解析 B URI → 配对 → 发送 `qa-c04-b-ok` → 「让电脑解析并预览」 | B 收到且 A 不新增；解析调 B 不调 A | `peers: {"A": 1, "B": 1}`，`handoff_inbox: {"A": 1, "B": 1}`，`resolve_calls: {"A": 0, "B": 1}`，UI 显示 `serverB resolved title` / `MP4 720p HTTPS` / `26.0 MB` | **通过** | 已点「断开」并停止 `lan_servers.py` |
| C04.5 A 旧解析迟到竞争 | — | 未注入慢解析切换窗口 | 旧 A 结果不覆盖 B | 未触发竞争窗口 | 未执行 | — |
| C05.1 默认关闭不持久 | 默认关闭 `rememberLinks` | 主输入填入随机合成标记 `qa-c05-marker-9f8e7d6c` → Home → `force-stop` → 冷启 → `run-as grep` | 输入框不复现、磁盘命中 0 | `PERSISTED_IN_INPUT: False`，`DISK_HITS_COUNT: 0` | **通过** | 无残留 |
| C05.2 开启 Keystore 加密与撤销 | 原先无 `rememberLinks`/密文键 | 开启「加密保存新任务链接」→ 提交 `robots.txt`（3.8KB）→ 查 `linkGeneralPrefs.xml` 无明文 URL → 关闭还原 | 开关可写入、偏好无明文链接、可关闭还原 | `REMEMBER_ON: True`、`PLAINTEXT_URL_IN_PREFS: False`、`REMEMBER_OFF: True`（大文件冷启续传未测） | **通过**（开关/无明文/关闭还原；冷启续传未测） | 已还原为 `false` |
| C06 过期确认 / 双点竞态 | 下载页输入 2 条 `.txt`/无后缀链接 | 点「识别链接」→ 显示「已识别 2 条链接」→ 点「清空」 | 清空后旧识别列表立即消失 | 点击「清空」后立即回到初始空状态，无旧摘要残留（背靠背双点竞态窗口未触发） | **通过**（仅清空失效子项；双点竞态未测） | 无新增任务 |
| C07 流量授权 | SIM 无移动数据承载 | 打开「关于 → 流量保护」核对 UI | 计费网络按模式拦截/询问 | UI 正常显示当前「✓ 照常下载（含移动数据）」（`NetGuard=continue`）；真移动计费网络分支无承载 | **受阻**（计费分支缺承载；UI 正常） | 未改模式 |
| C08 共享发布事务 | 无可控 SAF 故障提供方 | — | 捕获发布生效但索引未提交窗口 / journal CHECK 卡 | 未触发窗口 | 未执行 | — |
| D09 有界重试 | 无可控公网 HTTPS 超时源 | — | 持续读超时 1+3 次退出 | 禁止放宽校验或用本机 HTTP 冒充 | **受阻** | — |
| D10–D12.3 在线计费/策略 16m | SIM 无移动数据承载 | — | 计费拦截/16 分钟策略等待 | 缺计费网络承载 | **受阻** | — |
| D12.4 API 34/35 specialUse | 设备为 API 31 | — | API 34/35 FGS 类型与 onTimeout | 缺对应设备 | **受阻** | — |
| D13–D14、D16–D19 | — | — | 分片/双轨/B 站/漫画/智能库/本地订阅 | 本批未逐项执行 | 未执行 | — |
| D15 任务操作一致性 | 原测试机任务队列只读核对 | 打开「任务」tab 核对计数与操作按钮 | 数量、筛选与操作按钮一致 | 显示「8 项 · 已完成 5」，未完成 3 项均为 `已中断`（与底部徽标 `3` 一致），均提示重新导入、无误触重试 | **通过**（只读 UI 一致性） | 未动既有任务 |
| E21 宽屏（≥840dp） | 仅 360dp 手机 | — | ≥840dp 平板/折叠布局 | 缺大屏设备（不改系统 density） | **受阻** | — |
| E22 资源库 UI 入口核对 | 无导入项 | 打开「资源库」核对筛选标签 | 入口与筛选可用 | 正常显示 书架/订阅与规则/搜索/全部/最近/收藏/视频/音乐/图片 | **通过**（仅空库 UI；隐藏勾选未测） | 已返回 |
| E20 | — | — | 画质编号映射 | 未执行 | 未执行 | — |
| E23 批量输入无效行保留 | 原测试机 RMX2176，真机 | 「文件 → 批量导入」输入 `http://invalid.example.com/bad.zip` 点「解析并批量下载」 | 拒绝明文 HTTP、提示 0 添加、保留原文 | 提示「已添加 0 项，跳过重复 0 项。未提交的内容已保留，请检查链接和存储空间。」，原文完整保留 | **通过**（仅无效行子项；混合重复与 `)`/`. ` 结尾未测） | 已清空输入框 |

## 3. batch1 + batch2 合并放行判断

- **放行建议**：**有条件暂停 / 暂缓正式放行**。已实机通过的核心 P0 路径包括：安装冷启、C01 通用完整性全部（暂停稳定续传、前缀篡改拒绝拼接、错误 SHA 不发布）、C02 漫画自然序（预览/CBZ 像素/EPUB spine）、C03 正常分章回执/保存中取消重试/杀进程冷启重试、C04 LAN 换配核心四场景（A 对照、B 不配对、B 指纹无效失败、B 成功及电脑辅助解析）、C05.1 默认关闭不持久化与零磁盘残留。
- **未闭环项**：移动计费网络分支（C07/D10/D11/D12.2）、公网 HTTPS 超时源（D09）、API 34/35 `specialUse`（D12.4）、≥840dp 宽屏（E21）受环境限制为受阻；C04.5 迟到解析、C05.2 Keystore 开关、C06 竞态、C08 事务窗口、D13–D19、E20、E23 仍未执行。

## 4. 现场恢复与遗留事项

- 进程与服务：`lan_servers.py`、`c04_run.py` 均已停止，PowerShell 核实无残留。
- 设备基线：`wifi_on=1`、`mobile_data=1`、`accelerometer_rotation=1`、`user_rotation=0`、`screen_off_timeout=1800000`、`linkNetGuard.xml` `mode=continue`，无活动前台服务，`am force-stop` 后已冷启至 `app.link.mobile/.MainActivity`。
- 遗留（同 batch1，未擅自变动）：2 个零进度既有视频任务（ID 前缀 `5043bc163809`、`0d6b6a33f74b`）仍为 batch1 误触「全部暂停」后的 `.paused=true`；batch1 测试产物（`LumaQAC02*`/`LumaQAC03*`、`Pictures/LumaQAC02`/`LumaQAC03`/`LumaQAC03Big` 及本轮新增通用文件行）按 batch1 第 4 节清单留待用户确认后精确清理，**绝不删原有 11 个通用任务与历史公共文件**。
- 代码/基线：`android/` 产品代码、测试断言、签名、`dist` 均未修改，无 git commit/push。
