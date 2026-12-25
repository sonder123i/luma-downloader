# 微光通用下载引擎与任务管理规格（DOWNLOAD-ENGINE-SPEC）

日期：2026-12-25 · 适用阶段：E01～E08 · 双端共享契约版本：`general-download-v1`

## 1. 边界与原则

- **增量接入，不改旧业务**：既有视频、音频、图集、漫画、网盘与订阅走原有 `VideoQueue` / `TransferService` / `ComicBridge` 链路与任务格式；通用文件下载使用独立的 `link_downloader/downloads/` 包与独立的 Android `GeneralDownloadManager`。
- **单一执行所有权**：同一任务同一时刻只有一个引擎写入一个任务所有的 stage 目录；任务 ID 由宿主生成，与 aria2 GID 等外部 ID 解耦。
- **不覆盖用户文件**：完成文件通过无覆盖原子移动（Windows `Path.rename` 遇同名冲突由 `queue_publish.publish_staged` 自动追加 `(2)` 编号；Android 经 `MediaStore` `IS_PENDING` 与 `Publication` 事务状态机避让）。
- **引擎开关**：`manager_enabled` 控制通用下载总开关（默认开启）；`aria2_enabled` 独立控制 aria2（默认关闭，E01 准入 C，未进正式包）。

## 2. 统一引擎协议（E02）

`link_downloader/downloads/models.py` 定义：

| 类型 | 职责 |
| --- | --- |
| `DownloadRequest` | 任务 ID、URL、保存目录、文件名、会话头、预期大小/ETag/SHA-256、连接数、限速、引擎偏好、冲突策略 |
| `DownloadPlan` | 引擎 ID、策略（`single` / `segmented`）、连接数与精确分段区间 |
| `EngineCapabilities` | 协议、断点、分段、多连接、限速、代理、自定义头、临时授权上下文、持久恢复、完整性校验、平台与凭据可信度 |
| `DownloadEngine` | `capabilities` / `probe` / `run` / `pause` / `cancel` / `shutdown` 操作契约 |
| `DownloadProgress` | 任务 ID、代际 `attempt`、状态、已下载/总字节、速度、阶段（`download`/`verifying`/`publish`） |
| `DownloadResult` | 终态、成品路径、大小、SHA-256、校验结果、脱敏错误码与恢复动作 |

### 持久化白名单与隐私

- **可持久化**（应用私有数据目录 `tasks.json`）：`taskId`、URL（原始直链仅保存在私有任务存储用于恢复）、脱敏 `displayUrl`、文件名、大小、状态、优先级、引擎、预期 SHA-256、断点分段账本引用等 `PERSISTENT_TASK_FIELDS`。
- **仅驻留内存**（绝不写入 `tasks.json`、日志、截图或导出报告）：`headers`（含 `Authorization`）、Cookie、临时令牌；扩展投递 SQLite 仅保存决定哈希与结果，不存原始 URL 正文；UI 地址一律经 `redact_url` 去掉 query 与 fragment。

## 3. 网络与探测安全（E03）

- **SSRF 防护**：所有生产请求通过 `public_network.parse_target` 与 `web_media.resolve_public_host` 解析并固定公网 IP（防 DNS 重绑定），禁用代理与自动非受控跳转；每跳 301/302/303/307/308 重定向重新校验与固定 IP（最多 5 跳）。跨源跳转自动丢弃 `Authorization`。本地回环测试只能通过显式注入的测试 resolver（`loopback_test_resolver`），生产代码无 localhost 后门。
- **请求头白名单**：仅允许 `User-Agent`/`Accept`/`Accept-Language`/`Referer`/`Authorization`/`Cache-Control`/`Pragma` 白名单，拒绝 `Host`/`Cookie`/`Range`/`Transfer-Encoding` 等覆盖；`Range` 与 `If-Range` 只由引擎内部受校验参数传入。
- **探测**：先 `HEAD`；若 405/501/403 或长度缺失，退化为受控 `GET` + `Range: bytes=0-0`，仅读取前 256B～4KiB 即关闭连接，绝不把完整大文件探测下来。
- **非文件保护**：返回 `text/html`/`application/xhtml+xml` 且无文件扩展名时报 `not_a_file`，不把登录页或错误页当二进制下载保存。
- **文件名清洗**：兼容 RFC 5987 `filename*=UTF-8''...` 与 `filename=`；处理中文/UTF-8、路径穿越、Windows 保留设备名（`CON`/`NUL`/`COM1` 等）、非法字符、尾部空格与点、超长文件名（≤180 字符），保留原始可识别扩展名；下载的程序或脚本绝不自动执行。

## 4. 分段、续传与引擎选择（E04）

- **分段策略**：`<4 MiB` 或 `Range` 不可用或无强 ETag 时使用单连接顺序下载；`>=8 MiB` 且具备强 ETag 时使用 2～8 受限多连接（默认预算 `task_connection_budget=4`）。全局连接预算、单任务连接预算与单来源连接预算在调度层统一约束。
- **分段完整性**：每个分段请求都校验 HTTP 206、精确 `Content-Range: bytes {start}-{end}/{size}`、`Content-Length`、identity 编码与强 ETag；服务端忽略 `Range` 返回 200 时自动安全回退单连接顺序下载，绝不拼接异源片段。
- **断点账本**：每个分段只记录「已写入磁盘并 fsync 的连续字节数 `done`」；内存缓冲未落盘前不计入 `done`；恢复时用 `If-Range` + 强 ETag 核对同一资源版本，若 ETag 变化则拒绝拼接并提示重新下载。
- **Windows 二进制写入**：所有随机定位写使用 `os.open(..., O_WRONLY | O_BINARY)`，避免 Windows 文本模式把 `0x0A` 展开为 `0x0D 0x0A` 造成静默字节膨胀（本轮测试已拦截并修复此缺陷）。
- **引擎选择**：`select_engine` 对带 `Authorization`/`Referer` 敏感上下文的任务强制保留在受信原生引擎；aria2 仅在用户开启 `aria2_enabled` 且无敏感上下文时才可选，不可用或失联时自动回退原生引擎。E01 准入结论为 C 时默认关闭且不进包。

## 5. 调度、限速、定时与动作（E05）

- **并发与优先级**：优先级 `0=低 / 1=普通 / 2=高`，高优先级先派发；修改优先级不重启运行中任务；单任务与全局连接数预算约束下载规模；支持手动置顶（`move_up`）。
- **限速**：`TokenBucket` 支持 `global_speed_bps` 全局共享桶与单任务桶叠加；运行中修改立即生效，无需断开连接；取消响应及时。
- **定时下载**：支持 `scheduleStart`（指定开始时间）与 `scheduleEnd`（结束时段上限）及错过策略 `run_now`/`skip`；重启后恢复 `scheduled` 计划；不会创建系统常驻服务或自启项。
- **完成动作**：支持仅更新状态、系统通知、打开保存目录（配置 `completion_action`），本轮不实现自动关机、重启或执行外部命令等高风险动作。

## 6. Windows 工作台（E06）

- 顶部新增「文件下载」路由（`route: files`，无新增全局快捷键，`Ctrl+1`～`Ctrl+4` 契约保持不变）。
- 界面遵循黑白主体与克制风格：左侧任务列表（状态/类型筛选、搜索、排序、多选、批量暂停/继续/取消）、右侧实时速度曲线（真实采样 `SpeedSampler` 有界环形缓冲，暂停处断笔区分真实零速度，页面隐藏时降低采样频率）与任务详情（脱敏地址、引擎、连接数、校验状态、错误恢复建议）。
- 新建下载确认单展示文件名、大小、类型、来源域名、断点支持、下载策略、保存目录、引擎、重名策略；高级设置可展开自定义文件名、连接数、定时延迟与预期 SHA-256。
- 批量导入页支持多行粘贴与 TXT 导入、全选/反选/取消全选、重复与无效分类提示，保留 query 参数差异以避免错误合并不同签名资源。

## 7. 浏览器扩展联动（E07）

- 维持 Manifest V3 最小权限：`activeTab` + `nativeMessaging`，不申请 `host_permissions`/`cookies`/`webRequest` 等权限，不读取 Cookie/密码、不采集无关请求头。
- 弹窗新增「文件下载链接」模式：用户显式粘贴多行公开 http/https 链接 → 勾选预览 → 以 `{deliveryId, kind:"files", links}` 发送；严格拒绝内网/回环 IP、userinfo、凭据参数（含 `%74oken` 编码绕过）、`file://` 与夹带字段。桥端做同样二次校验。
- 重复投递按 `deliveryId` 幂等返回 `pending`；用户在工作台确认前不创建任务、不触碰视频队列；确认后进入「文件下载」批量确认列表。
- **未做的越界扩展**：右键上下文菜单（需 `contextMenus` 权限）、网页 DOM 资源嗅探（需 host 权限/内容脚本）、以及自动接管浏览器正在进行的下载（存在两边都丢任务的风险），默认保持关闭与未实现；`TakeoverPolicy` 纯逻辑规则模块已离线验证，作为未来在用户单独授权后启用接管的前置门控。

## 8. Android 原生适配（E08）

- 核心复用：`RangeFile`（强 ETag + 前缀哈希断点）、`GeneralFilePlan`（命名/分类/精确 Content-Range/去重/分段/TokenBucket/SHA-256）、`GeneralFileTransfer`（实时限速、仅 Wi-Fi、断流重试与恢复、暂停/取消回调）与 `GeneralStore`/`Publication`（`Download/LumaFiles/` 无覆盖发布与崩溃恢复）。
- 独立 `SharedPreferences` 命名空间 `linkGeneralPrefs` 与独立任务存储，不污染 `TransferService` 视频任务与 `TaskIndex`；独立功能开关、仅 Wi-Fi、并发数（1–6）与全局限速设置。
- Compose 端新增底部「文件」标签（`MainTab.FILES`）与顶部「文件」入口：任务列表/进度/暂停/继续/取消/批量操作、批量链接导入、设置与限速。支持大字体/横屏自适应（滚动与流式布局）。
- **平台差异与安全底线**：Android Manifest 默认 `usesCleartextTraffic="false"`，故 Android 原生通用下载仅允许 `https://`（明文 `http://` 给出明确提示，不放宽全局明文策略）；aria2 不引入 Android（E08.2 评估：官方 aarch64 静态包约 2.5MB 下载体积，需多 ABI 原生库增加包体 5–8MB，存在 W^X/SELinux exec 限制、后台进程与功耗维护成本；原生 RangeFile + 限速已满足业务目标）。
