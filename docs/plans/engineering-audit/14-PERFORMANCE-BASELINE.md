# 14 · 性能与稳定性基准盘点

- 审计日期：2026-12-24（+08:00）
- 基线：`E:\link`，`main` / `7349831460df991b769a8d0bcbab0643299b51ed`（v0.1.0 已发布，tag `v0.1.0` → `22bd813`）
- 范围：Windows QML 工作台与经典入口、Android A11（0.11.0-a11）、双端共享下载链路；核对仓库内文档、测试源码、构建/验收记录与磁盘已有产物
- 方法：只读文档与源码取证 + 对 `dist/` 与 `build/` 已有产物做只读 `os.stat`/SHA-256 核对；静态梳理可复测入口与测量口径。**本轮未启动应用/模拟器/真机，未运行任何耗时性能测试，未生成任何新的耗时、内存、吞吐或电量数字。**
- 重要口径：历史基线（R19、optic22/23/24/25、A09/A10 模拟器记录、0.0.0 包大小等）**不能当作 v0.1.0 / A11 当前实测**。凡无当前证据的指标一律标“无实测”或“仅历史”。

## 1. 结论摘要

1. **v0.1.0 当前没有可追溯的完整性能基线**（`PERF-001`，P2）：唯一可直接核实且属于当前发布包的数据是 `dist/` 产物大小与哈希（安装器 146,724,864 B、便携包 211,501,499 B，SHA-256 与 `dist/SHA256SUMS.txt` 一致）；冷启动、首帧、页面切换仅有历史/离屏数据，空闲内存、长时间资源、Android 启动/内存/重组/电量/后台 CPU 全部无实测。
2. **有可复用的测量入口与隔离方法**：`docs/plans/LUMA-EXPERIENCE.md:80-143` 记录了隔离数据目录、离屏/独立桌面、100%/150%/200% 抓图与窗口创建计时；`scripts/check_http_queue.py`、`android/tests/fixture_https.py`、`tests/test_next_ui_motion.py` 可支撑后续基准脚本化，但尚无统一的基准命令与基线 JSON。
3. **部分组件层有历史基准**：选集虚拟化（1,000 集平铺 12.46 ms / P95 15.84 ms，历史 Round2）与队列模型（1,000 条 `update_task 0.737 ms / load_tasks 12.136 ms`）有离屏模型数据，`docs/WINDOWS-LIBRARY.md:55-67` 有一万条库基准；均非当前 v0.1.0 实测，也不覆盖真实界面渲染/滚动。
4. **Android 功能可靠性证据多于性能证据**：A05 熄屏下载、A08/A10 强停/重启续传与哈希一致、A09/A10 暂停断连 0.61s/0.66s 属于历史模拟器功能或单次观测；A11 仅有 `build/a11/Link-A11-android.apk`（2,796,316 B，只读 stat）且无 A11 构建验收 checks.json，冷启动、内存、重组、长列表、后台 CPU、电量、真机锁屏全无实测。
5. **性能风险候选**（`PERF-002`，P3 HYPOTHESIS）：Android 任务页 `ON_RESUME` 后每 1.2s 触发 `refreshTasks()`，每次在 IO 线程全量构建任务快照并整体替换 `uiState` 任务字段，无 in-flight 合并；未实测是否导致重叠或过度重组。`PERF-003`（P3）：包体无自动体积预算/门禁。
6. **共享指标几乎全为“无实测”**：链接识别、解析、取消响应、校验、合并、临时峰值空间、队列规模上限均无耗时/空间实测；下载吞吐只有本机受限回环历史数据（40,699,111 B 样片：单连接 10.766s、自动分片 4.015s，带每 64 KiB 暂停 12ms 的人工条件），断点恢复有偏移量与成品一致性证据但无耗时数据。

## 2. 当前可核实的磁盘产物（只读，不推断运行行为）

| 产物 | 大小（字节） | 版本/时间 | 来源与核对 | 说明 |
|---|---:|---|---|---|
| `dist/Luma-Setup.exe` | 146,724,864 | v0.1.0；mtime 2026-12-24 | 只读 `os.stat` + SHA-256 `9d143501803226ea308c15176becf3d8817a5eeb7e71aabd3372a242f0ae0fd6`，与 `dist/SHA256SUMS.txt:2` 及 `docs/NEXT.md:4` 一致 | 当前发布安装器；Inno Setup 6 / WPF 外壳（`docs/NEXT.md`、`release-notes/v0.1.0.md`） |
| `dist/LumaDownloader-0.1.0-win64-portable.zip` | 211,501,499 | v0.1.0；mtime 2026-12-24 | SHA-256 `eee96a85cd9fa77fe6bf2d93d12360c025e9ff5026f343148cbb47f65e02312d`，与 `dist/SHA256SUMS.txt:1` 及 `docs/NEXT.md:4` 一致 | 当前便携包；`docs/NEXT.md:9` 记为 3,533 文件（工作区未提交文档） |
| `build/a11/Link-A11-android.apk` | 2,796,316 | `versionCode 11 / 0.11.0-a11`；mtime 2026-12-19 | 只读 `os.stat` + SHA-256 `1c6c3f6f06487b91a3df59532529559789f6fe1887e14aa9e2c8ddda634b6647` | A11 现存 APK；`build/a11/` 无 构建验收 checks.json，未在设备安装复验，开发签名（`android/build.gradle.kts` dev keystore 回退 debug） |
| `build/a10/Link-A10-android.apk` | 2,752,068 | 0.10.0-a10（历史） | `build/a10/checks.json` 记录 `apk_bytes` 与哈希；`android/README.md:72` | 仅历史对照，不代表 A11 |
| 历史 0.0.0 便携包 | 235,705,597 | 2026-12-20（历史） | `docs/PROJECT-STATE.md:3` | 仅历史文档记录，不替代当前核对 |

| 平台 | 安装包/APK 大小 | 与上一版比较 | 结论 |
|---|---:|---|---|
| Windows v0.1.0 | 安装器 146.7 MB；便携包 211.5 MB | 便携包较历史 0.0.0（235.7 MB）约小 24.2 MB（按文档数字直接相减） | 已有当前产物可核对；无自动预算门禁（`PERF-003`） |
| Android A11 | APK 2.80 MB（2,796,316 B） | A10 2,752,068 B → A11 增加 44,248 B（+1.61%，直接相减，仅反映磁盘产物） | 仅磁盘产物；未验证安装/启动/升级；无 A11 构建验收 JSON |

## 3. 指标总表（完整版见 `docs/plans/engineering-audit/data/performance-matrix.csv`）

图例：**有当前证据** = v0.1.0/A11 当前产物实测；**仅历史** = 旧版本/模拟器/一次性记录；**无实测** = 未找到证据。

### 3.1 Windows（8 项）

| 指标 | 当前已有证据 | 证据来源 | 可复测 | 状态 |
|---|---|---|---|---|
| 冷启动时间 | 历史：新进程首次创建窗口中位 662→664 ms、到 Ctrl+L 聚焦 702→705 ms（排除 Python 导入）；早期原型 D3D11 首帧冷启 673–795 ms；0.0.0 包离屏 safe 235.0 ms/full 732.1 ms | `docs/plans/LUMA-EXPERIENCE.md:127`；`docs/LINK-HANDOFF.md:181`；`docs/PROJECT-STATE.md:19` | 可复测，需脚本化 | 仅历史 |
| 首帧时间 | 历史：R19 D3D11 导航点击→首帧 4.2–6.1 ms（文档明确未复测）；早期抓图 startup_ms 346.8/353.2/1084.6 ms | `docs/NEXT.md:12`；`docs/plans/LUMA-DESKTOP-PARITY.md:420,487`；`docs/LINK-HANDOFF.md:144` | 可复测 | 仅历史 |
| 页面切换时间 | 历史：R19 切离工作台 maxSwap 4.8–5.6 ms；optic22 16 次反向开合含抓帧中位 1.81→2.18 / 3.61→4.99 / 4.17→4.11 ms（100/150/200%）；D3D11 开合 frameSwapped 排队间隔中位 11 ms、最长 12→23 ms（非显示器帧率） | `docs/NEXT.md:12`；`docs/plans/LUMA-EXPERIENCE.md:93-99` | 可复测 | 仅历史 |
| 空闲内存 | 无实测；文档明确未验长时间 RSS/内存增长，进程退出有 107 个不可回收 ResourceWarning 来源未定位 | `docs/WINDOWS-RELIABILITY-V2.md:72`；`docs/WINDOWS-FAULT-INJECTION.md:31`；`docs/WINDOWS-OVERNIGHT-2026-12-20.md:28` | 可复测 | 无实测 |
| 大任务队列渲染性能 | 模型层历史：`DownloadQueueModel` 100/500/1000 条 `update_task` 0.101/0.376/0.737 ms、`load_tasks` 1.177/6.119/12.136 ms（2 预热+30 正式）；无 QML 滚动/渲染实测 | `docs/plans/LUMA-A-E-REPORT-2026-12-22.md:57-60` | 部分可复测（基准脚本未入库记录） | 仅历史（模型） |
| 大量解析结果性能 | 历史：1,000 集平铺 12.46 ms / P95 15.84 ms，分组 12.41/15.60，unknown 12.33/16.14；200 集 8.38/8.35，60 集 9.63/6.81；极端交替焦点 57.58/P95 92.24 ms；100 行解析仅模拟功能无耗时 | `docs/plans/LUMA-A-E-REPORT-2026-12-22.md:48-54`；`docs/WINDOWS-PARSER-V2.md:48` | 部分可复测 | 仅历史（离屏） |
| 长时间运行资源 | 无实测；发布门禁清单要求离线长循环检查内存增长但无执行记录 | `docs/WINDOWS-FAULT-INJECTION.md:31`；`docs/WINDOWS-OVERNIGHT-2026-12-20.md:28`；`docs/WINDOWS-RELEASE-CHECKLIST.md:54` | 可复测（耗时） | 无实测 |
| 安装包大小 | 当前实测：安装器 146,724,864 B；便携包 211,501,499 B；哈希与清单一致 | `dist/SHA256SUMS.txt:1-2`；`docs/NEXT.md:4`；dist os.stat/SHA-256 | 可直接复测 | **有当前证据**（无预算门禁） |

### 3.2 Android（10 项）

| 指标 | 当前已有证据 | 证据来源 | 可复测 | 状态 |
|---|---|---|---|---|
| 冷启动时间 | 无实测；仅有模拟器功能/升级验收记录 | `android/README.md`；`build/a10/checks.json` | 需模拟器/真机 | 无实测 |
| APK 大小 | 当前磁盘产物 A11 2,796,316 B（2026-12-19，SHA-256 `1c6c3f6f…`）；A10 2,752,068 B 有 构建验收 checks.json；A11 无 checks.json/未设备复验 | `build/a11/Link-A11-android.apk`；`build/a10/checks.json`；`android/README.md:72` | 可直接复测（需构建环境） | 仅有磁盘产物大小 |
| 空闲内存 | 无实测（无 PSS/RSS/泄漏数据） | `android/README.md`；`build/a10/checks.json` | 需设备/模拟器 | 无实测 |
| Compose 重组 | 无实测（无重组计数、无 baseline profile、无 JankStats；仅有 LazyColumn 固定 key 结构保护） | `android/compose/app/link/mobile/ui/components/TasksSurface.kt:219-251`；`android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt:128-152` | 需专项工具 | 无实测 |
| 主线程阻塞 | 无实测指标；代码显示任务快照在 `Dispatchers.IO` 构建，但每 1.2s ticker 全量重建并替换 `uiState` | `android/compose/app/link/mobile/LinkViewModel.kt:232-246,971-1004`；`android/compose/app/link/mobile/MainActivity.kt:88-95` | 可复测 | 无实测（结构风险 `PERF-002`） |
| 长列表性能 | 无实测；结构：任务分页 20 条/页 + `LazyColumn` 稳定 id key；解析结果 `LazyColumn`；无大列表滚动/jank 记录 | `android/compose/app/link/mobile/ui/components/TasksSurface.kt:219-271`；`android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt:128-160`；`android/compose/app/link/mobile/ui/components/DialogsAndSheets.kt:153-205` | 可复测 | 无实测 |
| 后台 CPU 占用 | 无实测；结构保护：`ON_PAUSE` 停止 ticker，下载由前台服务执行 | `android/compose/app/link/mobile/MainActivity.kt:88-95`；`android/compose/app/link/mobile/LinkViewModel.kt:232-246` | 需设备 | 无实测 |
| 锁屏下载 | 历史模拟器功能证据：A05 熄屏下载完成并核对哈希；A10 前台服务超时回调后干净停服/断点提示；无真机/Android 15 实机/功耗/成功率数据 | `android/README.md:75,99`；`docs/PROJECT-STATE.md:13`；`build/a10/checks.json` | 需模拟器/真机 | 仅历史功能；无性能 |
| 电量消耗 | 无实测（未发现 Batterystats/能量记录） | `android/README.md` | 仅真机有效 | 无实测 |
| 进程回收恢复 | 功能/恢复历史证据：A08 96 MiB 强停/重启续传；A10 从 19,791,872 B 续传并核对 SHA-256；Java `TaskIndexChecks`/`ServiceExitChecks`；无恢复耗时/成功率/真机进程回收统计 | `android/README.md:45,75`；`build/a10/checks.json`；`android/tests/TaskIndexChecks.java`；`android/tests/ServiceExitChecks.java` | 需模拟器/真机 | 仅历史功能；无性能 |

### 3.3 双端共享（10 项）

| 指标 | 当前已有证据 | 证据来源 | 可复测 | 状态 |
|---|---|---|---|---|
| 链接识别耗时 | 无实测；`parser_workbench` 可逐项输出耗时但无入库基准结果 | `docs/WINDOWS-PARSER.md:34`；`tests/test_parser_workbench.py`；`android/tests/check_parser.py` | 可复测（离线样本） | 无实测 |
| 解析耗时 | 无实测；五站 100 行仅模拟作业验证排序/并发/取消，未发公网且无耗时 | `docs/WINDOWS-PARSER-V2.md:48` | 模拟可复测；真实需联网授权 | 无实测 |
| 下载吞吐量 | 仅本机受限回环历史：40,699,111 B 样本在每连接每 64 KiB 暂停约 12ms 下，单连接 10.766s、自动分片 4.015s，成品逐字节一致；另有 123/百度免费限速观察；真实公网吞吐未测 | `docs/WINDOWS-KERNEL-V2.md:24`；`docs/plans/LUMA-A-E-REPORT-2026-12-22.md:94-96` | 可复测（回环）；公网另需授权 | 仅历史（回环） |
| 暂停响应时间 | 历史模拟器：A09 0.61s、A10 0.66s 内暂停断连；Windows 回环仅验证暂停后重建队列可续传，无毫秒记录 | `android/README.md:14,75,77`；`docs/WINDOWS-CORE-2026-12-19.md:24`；`docs/WINDOWS-QUEUE-V2.md:26` | 可复测 | Android 历史模拟器；Windows 无实测 |
| 取消响应时间 | 无实测（功能测试覆盖状态与清理，无耗时） | `docs/WINDOWS-KERNEL-V2.md:22`；`android/tests/QueueChecks.java` | 可复测 | 无实测 |
| 断点恢复开销 | 功能/偏移历史：Windows 8,140,038 B 样本从 2,096,128 B 续传且一致、断点清理；Android 96 MiB 强停后从 19,791,872 B 续传、A06 65 MiB 断点间隔上限 16 MiB；无耗时/校验开销数据 | `docs/WINDOWS-CORE-2026-12-19.md:24`；`docs/WINDOWS-QUEUE-V2.md:26`；`android/README.md:75,93` | 可复测 | 仅历史功能；耗时无实测 |
| 文件校验耗时 | 无实测（仅功能：成品校验、SHA-256 比对、RangeFile 断点摘要校验） | `docs/WINDOWS-KERNEL-V2.md:11,22`；`android/tests/check_mux.py` | 可复测 | 无实测 |
| 音视频合并耗时 | 无实测（仅功能/哈希一致性：`android/tests/check_mux.py`、JoinTracks、合并回归） | `android/tests/check_mux.py`；`android/README.md`；`tests/test_bili_merge_audio.py` | 可复测 | 无实测 |
| 临时文件峰值空间 | 无实测；文档明确“磁盘校验不预留并发任务或合并临时空间”，无峰值采样 | `docs/KNOWN-ISSUES.md:8`；`android/README.md`（合并需预留临时音视频与成品空间） | 可复测（需定义观测点） | 无实测 |
| 下载队列规模上限 | 无统一上限实测；模型基准最高 1,000 条；Android 分页 20 条/页、服务串行下载；256 MiB 网页直链/BT 32 MiB 种子属任务资源约束非队列条数 | `docs/plans/LUMA-A-E-REPORT-2026-12-22.md:57-60`；`android/README.md`；`docs/KNOWN-ISSUES.md:43-44` | 可复测 | 无实测 |

## 4. 其他可复用辅助数据（不属于上述 28 项当前基线）

- **历史记录库一万条基准**（`docs/WINDOWS-LIBRARY.md:55-67`）：10,000 作品/绑定/成品路径，`perf_counter` 单次计时，首次打开并原子迁移 2.0156s、关闭后重开 0.0009s、三页共 150 条查询 0.0227s、组合检索命中 1 条 0.0881s、实时缺失状态筛选命中 10,000 条并取末段 0.2995s；未计造数，未创建一万份媒体。文档同时提示实时状态筛选会同步检查匹配文件，慢盘可能阻塞界面。
- **历史 UI 交互时延**：`tests/test_next_ui_motion.py` 有 32 个测试方法（含几何/中性画布断言），但不测耗时；optic24 动作帧记录了 63/127/315/452/661 ms 的反馈强度变化（含抓帧开销，不能推断显示器帧率，见 `docs/plans/LUMA-EXPERIENCE.md:136`）。
- **Android 装机包与验证记录**：`build/a10/checks.json` 记录版本 0.10.0-a10、APK 2,752,068 B、开发签名、离线检查项与 Android 11 模拟器验证摘要；A11 目前仅有 APK 本体，无同等 checks 记录。
- **未验证边界**：`docs/WINDOWS-FAULT-INJECTION.md:31`、`docs/WINDOWS-OVERNIGHT-2026-12-20.md:28`、`docs/WINDOWS-RELIABILITY-V2.md:72` 均明确未验长时间 RSS/内存、真实 ACL、断电、实网；`android/README.md` 多处注明真机、真实账号、Android 15 前台服务超时未取证。

## 5. 如何建立基线、比较版本与判定回归（通用口径）

### 5.1 工具与环境记录

- **Windows**：Python `time.perf_counter()` 与外部进程计时；Qt `frameSwapped`/`grabWindow`；Windows 性能监视器/`Get-Process WorkingSet64,PrivateMemorySize64` 或 psutil；可选 PresentMon/ETW。固定并记录：Windows 版本、CPU/内存/磁盘、GPU 与驱动、DSR/系统缩放、隔离数据目录、v0.1.0 便携包与安装包版本、渲染 tier（D3D11/software/safe）、是否启用 pan-engine/WebView2/封面预览。
- **Android**：`adb shell am start -W`、Macrobenchmark（StartupTimingMetric/FrameTimingMetric）、Perfetto/Systrace、JankStats、`dumpsys meminfo`、`dumpsys batterystats`/Battery Historian、Compose Layout Inspector；固定并记录：设备/模拟器型号与镜像、Android 版本、APK 哈希与构建类型、代理/网络、电量与亮度、是否锁屏、系统字体缩放、开发者选项状态。
- **共享/下载链路**：`scripts/check_http_queue.py` 本机回环 HTTP 与 FFmpeg 合成样本；`android/tests/fixture_https.py` 模拟器合成 HTTPS 样本与 各阶段构建验收 checks.json；`tests/test_parser_workbench.py` 固定分享样本；合并/校验用 `android/tests/check_mux.py` 与固定合成音视频轨。所有样本注明字节数、SHA-256、是否使用真实账号（审计/基准默认不使用）。

### 5.2 基线建立与版本比较规则

1. **先定义观测点再计时**：例如冷启动拆为“进程创建 / Python 导入（Windows）/ 窗口创建 / 首帧可见 / 可交互”；暂停响应拆为“指令发出→连接断开/写入停止→状态落盘”。禁止把不同口径的数字直接相减当作回归。
2. **样本量与统计**：每个场景至少 5 次（最优 10 次以上）取中位数与 P95，保留原始样本与环境信息；界面列表基准沿用“预热 2 次 + 正式 30 次”的既有口径；模型层与界面层分表报告。
3. **版本比较**：同机、同脚本、同数据规模、同渲染 tier/设备配置下，旧新版本交替顺序运行；记录两版本源码提交/产物哈希与日期；历史单次数据只作方向参考，不进入回归判定。
4. **回归判定**：对每个稳定指标预设阈值（建议同等条件下中位/P95 变化 ≤10% 视为噪声范围，具体阈值按首次基线分布校准）；超出阈值且超出本机运行噪声、或出现启动失败/ANR/崩溃/错误下载/成品哈希不一致，则判回归。包体大小按相邻版本差值及预算阈值（如 >5%）提示审查，不直接阻断开发构建。
5. **历史标注**：R19（点击→首帧 4.2–6.1 ms / maxSwap 4.8–5.6 ms）在 `docs/NEXT.md:12` 已注明“历史记录，未在本次包验收重复实测”；optic22/23/24/25、A09/A10 模拟器记录与 0.0.0 包体数据一律标注为历史，不得写成 v0.1.0/A11 当前性能。

## 6. 对应发现

| ID | 严重度 | 类别 | 摘要 | 证据 |
|---|---|---|---|---|
| `PERF-001` | P2 | FACT | v0.1.0 发布包没有当前版本性能基线，现有数字均为历史或离屏模型数据 | `docs/NEXT.md:12`；`docs/KNOWN-ISSUES.md:37`；`docs/plans/LUMA-EXPERIENCE.md:93-127`；`docs/LINK-HANDOFF.md:181` |
| `PERF-002` | P3 | HYPOTHESIS | Android 任务页 1.2s ticker 全量重建任务快照并整体替换 uiState，慢存储/大队列下可能重叠与过度重组（未实测） | `android/compose/app/link/mobile/LinkViewModel.kt:232-246,971-1060`；`android/compose/app/link/mobile/MainActivity.kt:88-95` |
| `PERF-003` | P3 | FACT | 安装包体积有当前产物可核对但无体积预算或回归门禁；A11 APK 仅能只读 stat 且无 checks.json | `dist/SHA256SUMS.txt:1-2`；`docs/NEXT.md:4`；`scripts/verify_portable.py:1319-1328` |

## 7. 建议的下一步（按成本排序）

1. **XS**：在发布/验收报告固定记录安装器、便携包与 APK 的字节数、SHA-256、文件数及与上版差值（`PERF-003`）。
2. **S–M**：建立 `scripts/bench` 或等价入口，先做 Windows 四项：窗口创建/可交互耗时（冷/热、safe/D3D11）、空闲内存定时采样（0/5/30 分钟）、1,000 条队列/选集界面操作耗时、现有 `scripts/check_http_queue.py` 回环吞吐；输出带环境信息的 JSON 基线并明确历史数据不作为门槛（`PERF-001`）。
3. **Android 正式开发前置**：补 APK 大小与 `adb am start -W` 冷启动记录、A11 构建验收 checks.json 对应记录，并验证 `PERF-002` 的 1.2s 刷新在 200+ 任务下的耗时/重叠；真机/锁屏/电量只在具备设备时纳入，不在本轮虚构。
4. **共享指标**：为下载/分享链路定义统一观测点后，再逐步补暂停/取消响应、断点恢复、校验与合并耗时；临时空间峰值需先补空间观测与预留策略评估（与可靠性审计衔接，不在本报告宣称已有实现）。

## 8. 局限

- 未运行任何性能测试或基准脚本；所有数字要么来自仓库已有产物大小/哈希，要么逐项注明来源文档与“历史”性质。
- Android A11 产物仅存在于磁盘（`build/a11/Link-A11-android.apk`），无法从文件确认其与当前 HEAD 源码的构建对应关系；`docs/NEXT.md:13` 说明现存 APK 仍为开发签名且未在真机/升级/真实账号验收。
- 部分历史证据位于 `.tmp/optic*` 等临时目录，未纳入版本控制，本报告只引用 `docs/` 中已归档的描述，未读取或依赖未归档临时数据。
- 未修改任何业务源码、QML、Compose、测试或既有文档。
