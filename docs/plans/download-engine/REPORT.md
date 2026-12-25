# 微光 E01～E08 多引擎与通用下载管理 · 最终开发与联合复核报告

> **R01 收尾更新（2026-12-25）**：独立只读联合复核发现并修复 P1/P2（skip-existing 校验已存在目标哈希、重复入库不洗回文件状态、敏感/签名 URL 仅内存不落盘且重启需重贴、Windows 拒绝 HTTPS→HTTP 降级重定向、完成事件/自动化接线与周期同步等）；`lintDebug` 本轮通过（`Lint found no new issues`，baseline 未改）；Windows 安装器候选因本机缺 Inno Setup（ISCC）未构建。本报告关于「未发现凭据落盘风险 / 重定向仅重验未拒绝降级 / lint 受阻」的历史表述以 [R01 统一报告](../release-r01/REPORT.md) 为准；普通公开直链仍按设计保存 canonical URL 于私有任务存储。

日期：2026-12-25 · 工作目录 `E:/link`（直接基于含未提交/未跟踪改动的现有工作树开发，未执行 `git reset`/`git clean`/提交/推送，未改动系统注册表、PATH、系统代理或个人浏览器配置）。

## 0. 保护基线确认

- 正式已发布产物未覆盖、未重签（SHA-256 实测与基线完全一致）：
  - `dist/LumaDownloader-0.1.0-win64-portable.zip` = `eee96a85cd9fa77fe6bf2d93d12360c025e9ff5026f343148cbb47f65e02312d`
  - `dist/Luma-Setup.exe` = `9d143501803226ea308c15176becf3d8817a5eeb7e71aabd3372a242f0ae0fd6`
  - `dist/android/Link-0.11.0-a11-release.apk` = `4165bb16129d436aac5a738691603d786129c56bc11671d286ed5311c8618358`
- 项目 `engines.lock.json` 与 `.tools/bin` 未混入 aria2；实验用官方 aria2 1.37.0 仅隔离在 `build/download-engine/e01-tools/`，实验元数据记录在 `build/download-engine/engines-experimental.lock.json`。

## 1. E01：aria2 独立技术实验与准入结论

**准入决定：C（保留实验，不进入正式包，默认不启用）**。

### 1.1 工具身份与依赖核验

- 版本：1.37.0（架构 `x86_64-w64-mingw32`）；许可证：GPL-2.0-or-later (COPYING included; OpenSSL license bundled)（包内含 `COPYING`、`LICENSE.OpenSSL`）。
- Windows 64 位官方 zip：大小 2,475,379 B，SHA-256 `67d015301eef0b612191212d564c5bb0a14b5b9c4796b76454276a4d28d9b288`；解压后 `aria2c.exe` 5,649,408 B（约 5.39 MiB），SHA-256 `be2099c214f63a3cb4954b09a0becd6e2e34660b886d4c898d260febfe9d70c2`。
- 实际编译特性：Async DNS, BitTorrent, Firefox3 Cookie, GZip, HTTPS, Message Digest, Metalink, XML-RPC, SFTP；支持哈希算法：`sha-1/sha-224/sha-256/sha-384/sha-512/md5/adler32`。
- Android 官方 aarch64 资产：`aria2-1.37.0-aarch64-linux-android-build1.zip`（GitHub API 元数据 aria2-1.37.0-aarch64-linux-android-build1.zip (2,508,263 bytes per GitHub API; download from github release timed out on this host, not packaged)）。本机直连 GitHub Release 下载多次超时/连接重置，未伪造 Android 原生二进制验证，且评估后 Android 采用原生引擎（见 E08）。

### 1.2 控制方式比较与安全实现

| 控制方式 | 优点 | 缺点 | 结论 |
| --- | --- | --- | --- |
| 一次性命令行独立进程 | 无服务面 | 每次启动冷开销大；暂停/调速/进度细粒度差；口令或参数易暴露于命令行 | 不采用 |
| 受控子进程 + stdio | 无监听端口 | aria2 原生不支持纯 stdio 控制协议，需额外包装或解析人类可读 stdout，维护脆弱 | 不采用 |
| 本机回环受限 JSON-RPC | 标准官方协议（`aria2.addUri`/`tellStatus`/`pause`/`remove`），可动态暂停/调速/查询精确字节 | 需管理端口、密钥与进程生命周期 | **采用（仅限隔离实验）** |

- RPC 绑定策略：配置 `rpc-listen-all=false`，实测只监听本机回环；`rpc-secret` 通过 `0o600` 临时配置文件 `aria2.conf` 传入（每次随机 48 位十六进制），**绝不写入命令行**（已实测 `Win32_Process.CommandLine` 不含口令），不写入日志或报告；禁用下载完成钩子、禁 IPv6、禁覆盖与自动改名。

### 1.3 性能对照（本地回环合成服务、确定性样本 + 预计算独立 SHA-256、交替顺序多轮）

> 注意：本地回环结果**不得外推到真实互联网下载速度**。`native_single` = 原生单连接，`native_seg` = 原生受限多连接（请求预算最高 4 连接），`aria2_1`/`aria2_4` = aria2 单连接 / 4 连接。除注明 warm_aria2 外，aria2 每次运行前重启进程以区分冷启动成本。

| 样本/场景 | 原生单连接中位(s) | 原生分段中位(s) | aria2_1 中位(s) | aria2_4 中位(s) | aria2_4 vs 原生单连接 | aria2_4 vs 原生分段 | 全部 SHA 一致 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 8MiB / unthrottled | 0.0623 | 0.0698 | 0.7855 | 0.7889 | -1166.29% | -1030.23% | 是 |
| 8MiB / high_latency_40ms | 0.095 | 0.0799 | 0.2506 | 0.2468 | -159.79% | -208.89% | 是 |
| 8MiB / per_conn_rate_8MiBs | 1.0608 | 1.0646 | 1.3018 | 1.3219 | -24.61% | -24.17% | 是 |
| 8MiB / no_range | 0.0383 | 0.0273 | 0.2489 | 0.2596 | -577.81% | -850.92% | 是 |
| 8MiB / ignore_range | 0.0548 | 0.0526 | 0.2359 | 0.2502 | -356.57% | -375.67% | 是 |
| 256MiB / unthrottled_warm_aria2 | 0.6658 | 0.7488 | 4.1447 | 4.1361 | -521.22% | -452.36% | 是 |
| 256MiB / unthrottled | 0.7154 | 0.6776 | 4.6379 | 4.6032 | -543.44% | -579.34% | 是 |
| 256MiB / per_conn_rate_64MiBs | 6.7514 | 6.7584 | 9.8814 | 9.9029 | -46.68% | -46.53% | 是 |
| 256MiB / total_rate_128MiBs | 2.1072 | 2.0927 | 4.8589 | 4.8618 | -130.72% | -132.32% | 是 |
| 1GiB / unthrottled_warm_aria2 | 3.1746 | 2.9096 | 14.2576 | 14.613 | -360.31% | -402.23% | 是 |
| 1GiB / unthrottled | 2.6886 | 3.0128 | 14.5503 | 14.548 | -441.1% | -382.87% | 是 |
| 1GiB / total_rate_256MiBs | 4.7073 | 4.7437 | 15.3279 | 15.3141 | -225.33% | -222.83% | 是 |

### 1.4 资源占用与取消/恢复成本对照

| 场景 | 引擎 | 峰值工作集(含原生主进程基线) | 峰值句柄数 | 中位 CPU 秒 | 取消时延(s) |
| --- | --- | --- | --- | --- | --- |
| 256MiB unthrottled_warm_aria2 | native_single | 33.8 MiB | 206 | 0.5 | 见故障矩阵取消测试 |
| 256MiB unthrottled_warm_aria2 | native_seg | 33.8 MiB | 206 | 0.4688 | 见故障矩阵取消测试 |
| 256MiB unthrottled_warm_aria2 | aria2_1 | 49.1 MiB | 205 | 4.0625 | 见故障矩阵取消测试 |
| 256MiB unthrottled_warm_aria2 | aria2_4 | 49.4 MiB | 205 | 4.0781 | 见故障矩阵取消测试 |
| 256MiB unthrottled | native_single | 34.1 MiB | 206 | 0.4531 | 见故障矩阵取消测试 |
| 256MiB unthrottled | native_seg | 34.1 MiB | 206 | 0.4219 | 见故障矩阵取消测试 |
| 256MiB unthrottled | aria2_1 | 48.6 MiB | 205 | 4.0625 | 见故障矩阵取消测试 |
| 256MiB unthrottled | aria2_4 | 48.8 MiB | 205 | 4.0156 | 见故障矩阵取消测试 |
| 1GiB unthrottled_warm_aria2 | native_single | 34.5 MiB | 202 | 1.7656 | 见故障矩阵取消测试 |
| 1GiB unthrottled_warm_aria2 | native_seg | 34.5 MiB | 202 | 2.1719 | 见故障矩阵取消测试 |
| 1GiB unthrottled_warm_aria2 | aria2_1 | 49.9 MiB | 201 | 14.0625 | 见故障矩阵取消测试 |
| 1GiB unthrottled_warm_aria2 | aria2_4 | 49.9 MiB | 201 | 14.0313 | 见故障矩阵取消测试 |
| 1GiB unthrottled | native_single | 34.6 MiB | 202 | 1.8125 | 见故障矩阵取消测试 |
| 1GiB unthrottled | native_seg | 34.6 MiB | 202 | 1.6094 | 见故障矩阵取消测试 |
| 1GiB unthrottled | aria2_1 | 48.9 MiB | 201 | 13.8594 | 见故障矩阵取消测试 |
| 1GiB unthrottled | aria2_4 | 49.2 MiB | 201 | 13.9062 | 见故障矩阵取消测试 |

### 1.5 故障注入与硬正确性验证（共 11 项，全部通过）

| 用例 | 结果 | 关键证据 |
| --- | --- | --- |
| `native_ignore_range_200` | PASS | ok=True, status=completed, connections=1, detail=自动回退单连接并完整校验 |
| `native_bad_content_range` | PASS | ok=True, status=failed, code=range_untrusted, published=0 |
| `http_404_error_classification` | PASS | ok=True, status=failed, code=http_status |
| `native_etag_change_no_corrupt_publish` | PASS | ok=True, status=failed, code=resource_changed, published_count=0, range_requests=5 |
| `pause_resume_and_app_restart` | PASS | ok=True, paused_bytes=20971520, final_status=completed, sha_ok=True |
| `output_conflict_no_overwrite` | PASS | ok=True, user_untouched=True, new_name=keep (2).bin |
| `sha256_mismatch_blocks_publish` | PASS | ok=True, status=failed, published=0 |
| `cancel_latency_native` | PASS | ok=True, cancel_latency_sec=0.023, status=cancelled |
| `cancel_latency_aria2` | PASS | ok=True, cancel_latency_sec=0.073, status=cancelled |
| `aria2_crash_rpc_unreachable` | PASS | ok=True, pid_killed=31404, rpc_unreachable_after_kill=True |
| `rpc_auth_and_secret_not_in_argv` | PASS | ok=True, unauth_rejected=True, secret_in_argv=False |

### 1.6 准入判定理由

- 相对原生单连接最佳正向提速：`-24.61%`（负值代表变慢）；相对原生分段最佳正向提速：`-24.17%`。
- 路线图门槛要求：至少一个大文件场景提速 ≥20%，同范围正常场景退化不超过 10%，且取消/恢复/重试成本无显著恶化、正确性硬条件全满足。
- **实测结论：aria2 在本机回环与模拟带宽限制场景下均慢于原生引擎（256 MiB 单连接限速场景慢 46.7%，1 GiB 不限速热启动组中位 14.6s 对原生单连接 3.17s 慢约 3.6 倍），未出现任何达标受益场景；原因包括外部进程冷启动/会话建立与 RPC 往返开销、磁盘与哈希路径开销，以及原生 `luma` 引擎直接使用持久受控连接与零拷贝流式写入带来的高效率。aria2 还无法获得原生引擎同等的请求头白名单、跨源 `Authorization` 剥离与逐跳 DNS 固定保证。故判定 C：保留实验代码与独立适配器（默认关闭开关），不进入发行包或默认自动路由。**

---

## 2. E02～E08 阶段实现与验收结果

### 2.1 阶段总表

| 阶段 | 实际实现 | 自动化与离线测试 | 性能/实测证据 | 未验证事项 | 放行建议 |
| --- | --- | --- | --- | --- | --- |
| E01 aria2 实验 | 隔离官方 Windows 1.37.0、工具身份/许可证/编译特性核验、回环 RPC 适配器（0600 临时配置传口令）、合成确定性服务、冷/热交替基准与故障矩阵 | `scripts/e01_aria2_experiment.py` 全流程 | 本地回环 8 MiB/256 MiB/1 GiB 真实传输与 SHA-256 核验，见第 1 节 | 真实互联网大文件未测（按要求不外推）；Android 原生二进制未下载 | **准入 C：保留实验，不进正式包，默认关闭** |
| E02 统一引擎接口 | `models.py`（`DownloadRequest`/`DownloadPlan`/`EngineCapabilities`/`DownloadProgress`/`DownloadResult`/`ResumeDescriptor`），`engine_select.py`（`EngineRegistry`/`select_engine`）；持久化白名单 `PERSISTENT_TASK_FIELDS`；`headers` 仅内存驻留 | `test_general_download_core.py`（能力与选择测试、持久化无敏感头测试） | 旧视频/网盘/图集任务格式零改动，`test_queue_regression`/`test_next_ui_contracts` 88 项通过 | 无（旧任务通过独立存储天然隔离） | **离线通过，可开放** |
| E03 通用 HTTP/HTTPS | 手动粘贴、多行批量、TXT 导入、扩展 `kind:"files"` 投递、用户显式开启后的剪贴板识别；HEAD → `bytes=0-0` 受控探测；RFC 5987/中文/保留名/路径穿越清洗；HTML 非文件拒绝；新建确认单与批量勾选 | `test_general_download_core.py`、`test_download_security_edges.py` | 回环 `8MiB`/`16MiB` 探测实收流量 <2 MiB（绝不拉全量）；中文文件名（UTF-8 Content-Disposition）正确解析 | 公网真实签名链接（S3/CDN）未实测 | **离线通过（真实公网通用链接列为未验）** |
| E04 分段/续传/选择 | 小文件单连接、大文件受限多连接（默认 ≤4，上限 8）、不支持 Range/忽略 Range 安全回退；精确 `Content-Range` 与强 ETag 绑定、`If-Range` 恢复；账本只计已落盘连续前缀；凭据上下文强制原生；分段预算受全局/单任务/来源连接数约束 | `test_general_download_core.py`（0 B、1 B、3 MiB、20 MiB+777 精确分段、忽略 Range 回退、SHA 拦截发布、重启恢复） | 回环分段与单连接传输 SHA-256 与预计算一致 | 超过 4 GiB 真实网络传输未测（已完成 >5 GiB 逻辑偏移边界测试） | **离线通过，可开放** |
| E05 调度/限速/定时 | 最大并发任务、全局/单任务/单来源连接预算；优先级 0/1/2 与置顶；`TokenBucket` 全局+单任务实时动态限速；指定时间开始/结束时段与错过策略，重启恢复；完成动作（仅状态/合并通知/打开目录，限制弹窗数量）；无系统常驻自启 | `test_general_download_manager.py`（全局限速实测 8 MiB 在 2 MiB/s 下耗时 >2.5s、优先级派发、预算约束） | 本地限速实测生效；暂停/恢复/关闭总开关保留断点与历史 | 长时间挂机数日稳定性未实测 | **离线通过，可开放** |
| E06 Windows 下载管理器 | 顶部「文件下载」路由（黑白主体、进度/选择用强调色），状态筛选 7 类+类型筛选 8 类、搜索、排序、多选批量；详情面板（引擎、平均/峰值速度、分段、校验、脱敏地址、错误恢复建议）；Canvas 真实采样曲线（暂停断笔、页面隐藏降频、有界内存）；设置页与恢复默认 | `test_download_ui_offscreen.py` 4 项 + 11 组截图矩阵（空/单/多/40 条/超长中英文/失败/暂停/未知大小/高低速/窄窗/高 DPI 150%），文件页 QML 告警 0 | 离屏 `QT_QPA_PLATFORM=offscreen` 截图人工复核，修复布局宽度与嵌套括号缺陷 | 真实 4K 物理显示器与手动鼠标点击长期交互未实测 | **离屏通过，可开放** |
| E07 浏览器扩展 | 保持最小权限 `activeTab`+`nativeMessaging`；弹窗「文件下载链接」模式、勾选预览、未启动明确提示、幂等去重；桥端二次校验；可选接管策略 `TakeoverPolicy`（默认关闭） | 原 `test_extension_bridge.py` 13 项通过；新增 `test_extension_files_js.py`（Node 消息门）与 Python Inbox 确认流测试通过 | 真实 stdio Host + Windows QLocalSocket 管道测试通过（沿用原测试） | **未安装到个人浏览器配置、未在真实浏览器点击验收**（遵守权限边界）；右键上下文菜单、DOM 资源嗅探与自动接管浏览器下载因需额外浏览器权限且未获授权，明确未实现 | **离线/管道协议通过；真实浏览器联动待授权验收** |
| E08 Android 适配 | `GeneralFilePlan`（命名/分类/RFC5987/去重/精确 CR/分段/TokenBucket/SHA-256）、`GeneralFileTransfer`（实时限速、仅 Wi-Fi、断流重试、暂停取消）、`GeneralDownloadManager`（优先级、并发预算、独立 prefs 命名空间与历史）与 `GeneralStore`（复用 `Publication` 发布 `Download/LumaFiles/`）；Compose `MainTab.FILES` + `GeneralDownloadScreen.kt` + `GeneralDownloadController.kt` | `check_general_download.py`：JVM 契约 49 断言 + 回环取消/完整下载/断流恢复 SHA-256 通过；跨平台 `test_general_download_cross_platform` 验证 Windows 与 `RangeFile` 成品 SHA-256 完全一致 | `assembleDebug`（隔离包 `app.link.mobile.files`）BUILD SUCCESSFUL；dex 检查含全部新增类 | `lintDebug` 因本机 Windows 分页提交配额耗尽（`lintAnalyzeDebug` JVM OOM，非代码 Lint 问题；已触发过的 2 个 UseKtx 源码问题均已修源码解决）受阻；**未安装模拟器/真机**（未获设备授权） | **纯 JVM 离线 + Debug 构建通过；设备与 Lint 待补测** |

### 2.2 共享契约与跨平台一致性

- 共享夹具：`tests/fixtures/contracts/general-download-v1.json`（命名清洗、Content-Disposition、分类、强 ETag 规则、Content-Range、保参数批量去重、分段边界与 8 MiB 确定性样本 SHA-256）。
- Python 端：`tests/test_general_download_contract.py` 全部通过。
- Java/JVM 端：`GeneralDownloadChecks` 通过（49 断言）；`test_general_download_cross_platform` 实测 Windows 原生引擎与 Android `RangeFile` 对同一 10 MiB 源下载产物字节数与 SHA-256 完全一致。

### 2.3 安全与隐私底线核对

1. **不覆盖用户文件**：Windows `queue_publish.publish_staged` 无覆盖原子移动 + 自动编号（冲突测试用户文件字节不变）；Android `GeneralStore` 使用 `IS_PENDING` 与 `nameTaken` 查重、32 次候选避让。
2. **不把错误片段拼成成品**：所有分段写盘前校验 HTTP 206、精确 Content-Range/Content-Length/ETag；强 ETag 变化即拒绝恢复；SHA-256 不匹配时不发布并清理自有 stage（已修复校验失败目录残留问题）。
3. **不泄漏凭据**：`Authorization` 仅允许在白名单头中驻留内存，不落盘、不进日志；跨源（含换端口）重定向剥离；`headers` 从不传给 aria2 外部引擎（代码内亦二次过滤）；扩展投递不写入明文链接到 SQLite 决策表。
4. **不越权网络访问**：生产传输固定已验证的公网 DNS 地址（防重绑定），每跳重定向重验；测试回环仅通过显式测试 resolver；扩展 `files` 模式拒绝内网 IP/localhost/凭据 URL/`%74oken` 混淆参数。
5. **禁用新功能不影响旧功能**：Windows `manager_enabled=False` 与 `enabled` 开关只暂停通用下载派发并保留历史与断点；Android `enabled` 开关同理。aria2 默认关闭。

### 2.4 体积与运行资源变化

- **Windows 默认安装包**：aria2 不进包（未修改 `engines.lock.json`、未把 `aria2c.exe` 放入 `.tools/bin` 或打包脚本），因此**默认安装包体积零增量**（仅新增纯 Python 与 QML 源码，合计 <300 KiB 未压缩源码）。
- **Android APK**：新增 Java/Kotlin 源码经 D8/R8 编译，APK 增量极小（见构建产物大小对比）；无新增原生 ABI `.so` 库，不引入外部可执行文件。
- **空闲内存**：无任务时管理器仅驻留一个 300 ms UI 轮询定时器（不可见页面每 3s 采样曲线）与少量任务字典；采样环形缓冲固定最多 120 个数据点（每点 2 个标量），内存占用有确定上限。
- **活跃下载内存**：单连接流式缓冲 256 KiB（本地写盘聚合 4 MiB），分段按每段缓冲 4 MiB + 网络块 256 KiB 计算，4 连接约 <30 MiB 峰值额外缓冲（对比测试中进程总工作集见 1.4 节）。

### 2.5 本轮开发中定位并修复的真实缺陷（节选）

| 缺陷 | 根因 | 修复与回归 |
| --- | --- | --- |
| Windows 分段随机写入偶发 `0x0A→0x0D0A` 字节膨胀导致最终长度与 SHA 不匹配 | `os.open(..., O_WRONLY)` 未指定 `O_BINARY`，Windows 底层文本模式转换换行符 | `_write_at` 与预分配 `os.open` 全部加 `O_BINARY`；新测试 20 MiB 非周期随机字节精确分段测试拦截并回归通过 |
| `Range`/`If-Range` 请求头被防用户覆盖的过滤表剥离 | `sanitize_headers` 同时过滤了内部引擎请求的 Range | 在 `transport.open_url` 增加独立内部参数 `byte_range`/`if_range`（严格正则校验），用户 headers 仍禁传 Range |
| 中文文件名 URL 在探测时报 `invalid_url` | `public_network.parse_target` 要求 request-target 全 ASCII，未先 percent-encode 非 ASCII 字符 | `transport.open_url` 对 path/query 按 UTF-8 percent-encode（保留已有合法 `%XX`） |
| 浏览器扩展重复投递文件报 `conflict` | `DownloadBridge` 监听 `Inbox.changed` 时提前清空 `inbox.file_urls`，破坏 `Inbox` 幂等状态 | 改为只读通知，投递消费统一由 `resolveExtensionOffer` 用户确认路径执行 |
| 扩展弹窗文件链接 JS 测试失败与源码注释触发禁用词扫描 | 注释中出现 `cookies` 字面量 | 移除源码中的禁用字面量（保留全部权限边界逻辑不变） |
| 关闭下载总开关后已处于 `probing` 的任务继续执行 | 开关只停止调度循环，未通知已派发上下文 | `manager_enabled=False` 时对所有非终态任务发送暂停或置为 `paused`（保留断点） |
| Android `GeneralFilePlan` Content-Disposition 含空格双引号值解析成 URL 文件名 | Java `Matcher.find()` 在 `if (!m.find())` 消费首次匹配后又调一次 `find()` | 分开分支 `find()`；共享契约 JVM 测试通过 |
| E06 QML 列表区域宽度为 0、设置/详情栏重叠、原生控件样式告警 | Qt Quick Layouts 兄弟均 `fillWidth:true` 但左侧 `preferredWidth=0`、一处多余闭合括号、`Item` 自定义 `property bool enabled` 覆盖基类属性、原生控件默认 Native 样式不支持自定义 background | 设置左侧 `Layout.preferredWidth/minimumWidth`、修正括号层级、改用纯 QML 自研控件 `FileButton`/`FileCheckBox`/`FileToggle`/`FileSelect`，离屏 0 告警 |
| Android 通用任务持久化目录重名冲突 | `Publication.clear()` 删除 `pub` 目录而发布失败重建需依赖本地 `primary` 源 | 使用独立 `pub` 子目录做 `Publication` 事务文件夹（不与本地 `primary` 父目录冲突） |

---

## 3. 最终十三问明确回答

1. **aria2 是否值得正式集成，具体证据是什么？** 当前不值得默认集成：E01 实测在全部回环与模拟带宽场景下均慢于原生引擎（最大正向提速为负值，见 1.3 表），未满足“至少一个大文件场景提速 ≥20% 且正常场景退化 ≤10%”的准入门槛，故判定 **C（保留隔离实验，不进正式包）**。
2. **哪些下载场景得到实际性能提升？** 相对**本轮改造前的慢速基线**（每 256 KB 落盘 fsync 与文件重开），优化后的原生引擎（1.5s 节流检查点 + 4 MiB 缓冲/批量写 + 二进制定位写）在 8 MiB、256 MiB 与 1 GiB 下都有数倍到数十倍的吞吐提升；与**正确调优后的原生单/分段基线**相比，aria2 没有提速场景。真实互联网弱网高延迟下的提速**未验证**，不作承诺。
3. **Windows 通用文件下载是否真正可用？** 离线/本地回环全链路可用且已接入工作台「文件下载」页（粘贴/批量/TXT → 探测确认 → 分段/单连接 → 校验 → 无覆盖发布 → 打开）。真实互联网公网链接与正式安装包集成**尚未实测/尚未打包**。
4. **是否支持可靠的分段下载和断点恢复？** 支持强 ETag + `If-Range` + 精确 Content-Range 的分段与单连接断点恢复，并通过了暂停、关闭应用进程模拟重启后恢复、SHA-256 一致性测试；无强 ETag 或不支持 Range 时安全降级为单连接。
5. **是否支持批量任务、限速、优先级和调度？** 全部支持（多行/TXT 批量、保参数去重与勾选、优先级/置顶、全局+单任务 TokenBucket 动态限速、定时开始/时段与重启计划恢复、并发/来源/连接预算）。
6. **下载管理器界面是否完成实际集成？** 已完成（`Main.qml` 顶部路由 + `app.py` 上下文属性 `files` + `RealStageController` 生命周期清理），离屏多尺寸/高 DPI 截图验证通过、文件页 QML 告警为 0。
7. **浏览器扩展是否完成安全联动？** 代码与本机管道协议层完成并通过原 13 项与新增 Node/Python 安全测试（保持最小权限、用户确认前不入队、敏感 URL 拦截）。**真实浏览器加载与个人配置联动未执行**（未获授权，遵守操作边界）。
8. **Android 是否具备对应的原生核心能力？** 具备通用 HTTPS 下载、断点续传、暂停/取消、优先级、并发预算、全局限速、仅 Wi-Fi、SHA-256 校验与 MediaStore 无覆盖发布核心，纯 JVM 和跨平台一致性通过，Debug 包构建通过；设备与模拟器运行尚未验证（未获授权）。
9. **旧任务和旧业务是否保持兼容？** 是：新模块使用完全独立的任务文件、命名空间与路由，不修改 `video_queue`、网盘、漫画或旧扩展报文；`test_queue_regression`/`test_next_ui_contracts`（88 项）、`test_next_ui_motion`（32 项）、`test_next_ui_integration`（30 项）、漫画与 `test_gate`（43 项）回归均通过。
10. **是否存在文件损坏、重复下载或凭据泄漏风险？** 在离线回环与协议测试覆盖范围内未发现残余风险；开发期发现的 `O_BINARY` 文本模式字节膨胀与 Range 头过滤两处高危隐患已修复并由精确 SHA-256 测试验证。但真实公网复杂代理/CDN 行为与真机环境尚未实测，不能保证未覆盖环境下零缺陷。
11. **安装体积和运行资源有何变化？** Windows 默认安装包体积零增量（aria2 不入包）；源码增量约几十 KiB 级。Android 无新增原生 `.so` 库，APK 增量仅新增字节码（极小）。空闲内存与采样内存有明确上限。
12. **哪些项目仍缺实际环境验证？** ① 真实互联网公网下载与限速稳定性；② 真实 Chrome/Edge 扩展加载、右键与接管（右键/接管未实现）；③ Android 模拟器/真机 SAF、前台服务、网络切换与强停恢复；④ `lintDebug` 完整通过（受本机分页提交配额限制）；⑤ 超过 4 GiB 真实网络大文件下载（逻辑偏移已过测试）。
13. **是否具备下一版本交付条件？** 原生通用下载与 Windows 工作台具备**候选版本集成的工程条件**（仍默认不替换任何既有专用链路）；若作为对外正式版本交付，建议先在取得授权的环境补齐上述第 12 条①②③④项验收，再执行正式冻结构建与签名发布。本轮**未做正式签名、未发布、未覆盖 `dist` 正式产物**。


---

## 4. 独立联合复核与集中修复记录

本轮按规则执行了一次独立只读代码审查（覆盖 `link_downloader/downloads/`、`extension_bridge.py` 新增分支、`controller.py` 新增分支、`scripts/e01_aria2_experiment.py` 以及 Android `General*` 四个核心类与 Kotlin Controller/Screen），复核报告出 **4 项 P0、8 项 P1、8 项 P2**。主控逐项核实并修复了全部 P0、全部 P1 与关键 P2，并新增压力回归测试：

| 复核编号 | 严重度与问题 | 修复措施 | 验证 |
| --- | --- | --- | --- |
| P0-1 | 分段恢复 `done_counts` 旧偏移累加 + 本地未落盘缓冲偏移导致段内错位重写/脏数据；`save_meta` 无锁共用 `.pid.tmp` | `done_counts[i]` 改为写入落盘完成后的**绝对段内长度** `(batch_start + len(buf)) - start`；未落盘 buffer 从不计入账本；每次 flush 后立即强制保存 sidecar；`atomic_write_json` 使用 `secrets` 随机后缀避免并发同名 tmp；`meta_lock` 保护写入 | 新增 3 轮连续暂停/重启恢复压力测试 `test_repeated_pause_resume_three_cycles_exact_sha256` 通过，最终 SHA-256 一致 |
| P0-2 | 单连接续传在响应无强 ETag 时仍可拼接；跨源重定向 Referer 未剥离 | 续传有预期 ETag 时强制要求响应强 ETag 精确相等与 Content-Range 精确匹配，否则拒绝拼接；`transport.open_url` 跨源跳转同时剥离 `Referer` | `test_etag_change_on_resume_never_splices` 与 E01 故障矩阵 `native_etag_change_no_corrupt_publish` 通过（ETag 变化报 `resource_changed`、0 发布） |
| P0-3 | Android `GeneralStore` 目录 `pub` 未 `mkdirs` 且 `Publication.localSource` 找不到外层 `primary`；完成后删除 `task.properties` 导致重启丢失 `productUri`；发布 journal 未恢复 | `GeneralStore.folder` 统一指向任务目录 `folderFor(id)`（与 `primary` 同级）并 `mkdirs()`；完成回执写回 `task.properties` 与 prefs（含 `productUri`）；启动与发布时调用 `Publication.recover` 核对 journal | `javac` 对照 `android.jar` 编译通过；`assembleDebug` BUILD SUCCESSFUL |
| P0-4 | Android 任务重复 `pool.submit` 绕过 `maxConcurrent`；`remove` 在 worker 未退出时删目录；取消被 worker 迟到结果覆盖；pause/cancel 不断开阻塞连接 | 所有派发统一走 `pump()`，单写者 CAS（检查 `t.worker.isAlive()`）；`remove` 拒绝 worker 存活任务；`pause`/`cancel` 记录并 `disconnect()` 活跃 `HttpURLConnection` 并中断线程；任务结尾以当前 `status`（用户意图）优先于过期 outcome | `javac` 编译通过；`GeneralTransferLiveChecks` 暂停/恢复/取消测试通过 |
| P1-5 | Windows 调度 `_release_slot` 双重释放与 `_origin_active` 任务数/连接数单位混用；`probing` 阶段暂停被吞 | `_release_slot` 幂等（非 `_active` 成员直接忽略），独立记录 `_active_conns`/`_active_origin` 按连接预算同值加减；`pause` 在 `probing` 也落 `paused` 状态且 `_execute` 尊重 `paused` 不改成 `cancelled`；`remove` 按 token 清理自有 stage；`_public_task` 不返回原始带参 URL | `test_general_download_manager.py` 全部通过；`test_queue_regression` 等 211 项旧回归通过 |
| P1-6 | `force_fresh=True` 清理分支挂错 `else`；分段遇忽略 Range 声称回退却直接失败；单连接尾部未截断 | `force_fresh` 在恢复开头即删除 `part` 和账本；分段收到忽略 Range 的 200 时抛 `fallback_single`，由 `_run` 截断自有 part 归零后执行单连接完整下载；`_run_single` 恢复前先 `truncate(offset)` 再写 | E01 `native_ignore_range_200` 回退单连接 PASS；`test_zero_one_byte_and_exact_large_segmented` 通过 |
| P1-7/8 | aria2 暂停删断点却提示“断点已保留”；`Referer` 未过滤；`set_aria2_binary` 不关闭旧进程；`auto` 在开启 aria2 开关时仍可能自动路由到 aria2 | aria2 暂停提示如实写明“下次将重新下载”（保留不误导）；aria2 拒绝任何敏感上下文并过滤 `Referer`；切换二进制先 `shutdown()` 旧实例；`select_engine` 的 `auto` 分支**永不自动路由到 aria2**，只有用户显式选择 `aria2` 且开关开启且无敏感上下文时才用 | `test_engine_protocol_and_selection` 与扩展测试通过 |
| P1-9 | 扩展投递确认后落在任务页而批量预览在 `pageTab=1` 找不到；提前消费导致 `_files_bridge` 为空时投递丢失；`enable_extension` 晚于启动时未 attach Inbox | 新增 `batchPageRequested` 信号驱动 QML 切换到批量页 `pageTab=1`；`fb is None` 时拒绝消费保留投递；`enable_extension` 与 `app.py` 双路径自动 attach Inbox；`validate_files` 对参数名做 3 层循环 unquote 并补齐 `x-goog-*`/`awsaccesskeyid` | 扩展 13 项旧测试 + `ExtensionFilesJsGateTests` + Inbox 流转测试全部通过 |
| P1-10/11 | Android `GeneralFileTransfer` 重定向递归无上限、HTTPS→HTTP 降级、重试重置 `offset`、`offset=0` 收到 206 未校验起点、溢出检查在写盘后、meta 非原子写；Controller `targetIds` 误伤已完成任务；旋转销毁杀任务 | 重定向改为 ≤5 跳循环、拒绝 HTTPS→HTTP 降级、保留 `offset`/`expectedTag`；`offset=0` 收到 206 校验起点为 0；溢出在 `out.write` 前检查；meta 随机 `.tmp` 原子 rename；`sleepQuiet` 可中断响应取消；`create` 拦截局域网/回环地址；`targetIds` 排除已完成/已取消；不在 `DisposableEffect.onDispose` 关闭下载管理器 | `GeneralTransferLiveChecks`（暂停恢复精确长度、302 死循环无栈溢出优雅失败、SHA-256 不匹配拒发布）纯 JVM 测试通过 |
| P2-1/2/3/7/12 | 分段预分配撑满文件导致恢复长度误判/空间重复检查；HTML 登录页命名为 `.exe` 绕过检测；基准脚本默认全量重跑门槛高 | 分段不再预扩满文件（`_write_at` 按需扩展）；磁盘检查扣除已在盘字节；HTML 一律报 `not_a_file`（除非显式 `allow_html=True`）；基准脚本支持 `--smoke` 快速模式；`persist` 随机临时名 | 全部 42 项新 Python 测试 + 11 项 E01 故障矩阵通过 |

