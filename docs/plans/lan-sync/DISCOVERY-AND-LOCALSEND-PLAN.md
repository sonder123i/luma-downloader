# 微光下载器 · 局域网自动发现与 LocalSend v2 兼容落地规划

日期：2026-12-25 · 基线：`lan_sync` v0.7（自签 TLS 指纹钉扎 + X25519/HKDF 配对 + v2 HMAC 签名） · 状态：**L07–L09 已实现（离线通过，待实机与 Android 编译验收；L10 按需后置）**

> **核心结论**：保留微光 `lan_sync` v2 作为双端主通道（任务接力、脱敏配置互导、断点续传均优于 LocalSend）；不引入 Flutter/Dart 或 Rust 运行时，而是以**零外部依赖、按公开协议规范独立实现**的方式，分阶段补齐 **设备自动发现** 与 **LocalSend v2 互通能力**。

---

## 1. 总体架构

```mermaid
flowchart LR
    subgraph LumaMain["主通道：Luma lan_sync v2（默认关闭，强安全）"]
        D["L07 UDP 组播发现<br/>+ L08 手动 /24 扫描回退"] --> P["X25519 + HKDF 配对<br/>+ TLS 指纹钉扎"]
        P --> T["任务接力 / 断点直传 / 脱敏配置"]
    end

    subgraph LSCompat["兼容通道：LocalSend v2（可选开关，独立模块）"]
        S["L09 兼容发送端<br/>info / prepare-upload / upload"] --> App["原版 LocalSend App<br/>(手机/iPad/Mac/Linux)"]
        App -. "L10 可选接收端<br/>（默认关闭，显式确认）" .-> R["安全落盘<br/>sanitize_filename + 原子重命名"]
    end
```

### 设计原则
1. **零新增第三方依赖**：桌面端继续只用 Python 标准库（`socket`/`struct`/`threading`/`ssl`/`http.client`）；Android 端继续用 JDK/Android SDK（`MulticastSocket`/`WifiManager.MulticastLock`/`HttpsURLConnection`/`org.json`）。
2. **只发现、不信任**：自动发现报文只携带公开元数据（别名、设备类型、端口、协议、证书指纹、能力标记），**绝不携带配对码、`sessionKey` 或已配对设备列表**；发现后仍必须经过人工确认 + 现有 X25519/TLS 指纹钉扎流程。
3. **协议隔离、最小侵入**：新能力全部放独立模块（`discovery.py`、`localsend_compat.py`），不改动现有 `/v1/*` 鉴权与签名契约，不破坏 `tests/test_lan_sync.py` 与 `android/tests/check_lan_sync.py`。
4. **严格遵守本机与安全红线**：仅 RFC 1918 + 回环；默认关闭；`android:usesCleartextTraffic="false"` 保持不变；全部后台线程/Socket 设硬超时与优雅退出。

---

## 2. 分阶段实施路线（L07～L10）

| 阶段 | 目标 | 交付范围 | 预估风险 | 建议优先级 |
| --- | --- | --- | --- | --- |
| **L07** | **Luma 自有 UDP 组播自动发现** | 桌面 `discovery.py` + `LanSyncBridge` + `LanSyncPanel.qml` 附近设备列表；Android `LanSyncDiscovery.java` + `LanSyncViewModel.kt` + `MulticastLock` | 低 | **P0（最先做）** |
| **L08** | **HTTP 子网探测回退** | 仅用户手动点击「扫描局域网」时触发；针对当前选中 RFC 1918 网卡的 `/24` 做有界并发探测（`GET /v1/discover`），不后台常驻扫网 | 低 | **P1** |
| **L09** | **LocalSend v2 兼容发送端** | 桌面 `localsend_compat.py` + 队列/完成项「发送到 LocalSend」入口；支持发现原版 LocalSend 并走 HTTPS `prepare-upload` → `upload` | 中 | **P1（高实用价值）** |
| **L10** | **LocalSend v2 兼容接收端（可选）** | 默认关闭；独立开关启用，监听独立端口（或用户指定端口），收文件前必弹确认，走现有 `sanitize_filename` 与无覆盖原子落盘 | 中 | **P2（按需后置）** |

---

## 3. 各阶段详细设计

### 3.1 L07：Luma 自有 UDP 组播自动发现

- **网络参数**：
  - 使用**独立于 LocalSend 的组播地址/端口**（建议默认端口 `53318`，组播地址 `224.0.0.168`，支持配置），避免与本机同时开着原版 LocalSend App 时抢占 `53317`。
  - 绑定指定 RFC 1918 网卡接口发送/加入组播组（`IP_MULTICAST_IF` + `IP_ADD_MEMBERSHIP`），禁止无条件向公网路由接口广播。
- **发现报文 JSON（≤ 1 KiB）**：
  ```json
  {
    "proto": "luma-lan-v2",
    "deviceId": "ephemeral-or-instance-id",
    "alias": "微光-DESKTOP",
    "deviceType": "desktop",
    "port": 54321,
    "tls": true,
    "fp": "<64-char sha256 DER hex>",
    "announce": true
  }
  ```
  - 收到 `announce: true` 且非自身 `deviceId`/`fp` 的合法报文后，以单播回包（`announce: false`）告知对方，实现秒级双向发现。
- **生命周期与资源控制**：
  - 仅在用户开启「局域网协作」服务期间运行；停止服务立即 `leave group` + 关闭 socket + `join(timeout=2.0)`。
  - 发现表内存上限 **64 台设备**，TTL **30 秒**，超时自动剔除；单秒收到同 IP 超过 5 包直接节流丢弃。
- **Android 专属要求**：
  - `android/AndroidManifest.xml` 新增 `<uses-permission android:name="android.permission.CHANGE_WIFI_MULTICAST_STATE"/>`。
  - 仅在「附近设备」页面前台可见且用户开启发现时获取 `WifiManager.MulticastLock`，切后台/退出页面/销毁 `ViewModel` 时在 `finally` / `onCleared()` 中释放，避免耗电。

### 3.2 L08：HTTP 子网探测回退（解决路由器 AP/组播隔离）

- **触发条件**：仅在用户手动点击「重新扫描 / 扫描网段」时运行一次，绝不自动周期扫网。
- **安全护栏**：
  - 仅允许对**当前选中的 RFC 1918 网卡**对应的 `/24` 网段（最多 253 个候选地址）发起探测；禁止扫 `100.64/10`、公网、链路本地或用户任意输入的大网段。
  - 并发上限 **16 线程**，单连接超时 **350 ms**，总预算 **≤ 8 s**，支持随时取消。
- **探测接口**：
  - 复用 `LanSyncServer` 新增轻量公开只读端点 `GET /v1/discover`（仅返回与组播相同的公开元数据，不暴露任何任务、路径、配对码或已配对列表）。
  - 返回 `tls`、`fp` 与 `port` 后，UI 在列表中标注「通过网段扫描发现」，用户点击后再走正常配对 URI + 6 位配对码确认。

### 3.3 L09：LocalSend v2 兼容发送端（桌面 → 手机原版 LocalSend）

> **为什么先做发送端？** 实际使用中高频痛点是「电脑用微光下好了视频/音频，想立刻甩给手机」，而手机上可能已经装了 LocalSend（或 iOS 设备根本没有微光 Android 端）。发送端**不需要在电脑常驻新端口监听**，风险低、收益最高。

- **发现原版 LocalSend**：
  - 临时加入 `224.0.0.167:53317` 发送 `announce: true`（`version: "2.0"`, `protocol: "https"`），或允许用户直接填手机 LocalSend 界面显示的 IP/端口。
  - 若 `53317` 被本机桌面版 LocalSend 占用，优雅降级为 `SO_REUSEADDR` 只读/随机源端口发组播或提示用户手动输入目标 IP，不崩溃。
- **发送流程（严格对齐 LocalSend v2 REST 规范）**：
  1. **设备核验（可选）**：`POST https://<ip>:<port>/api/localsend/v2/register` 获取对方 `alias`/`fingerprint`。
  2. **发起预传**：`POST https://<ip>:<port>/api/localsend/v2/prepare-upload`（携带 `info` + `files` 元数据，必要时透传用户输入的 `?pin=...`）。
     - `401` → 提示输入对方 PIN；`403` → 对方拒绝；`409` → 对方正在接收其他任务；`429` → 稍后重试。
  3. **流式上传**：对对方接受的每个文件 ID 调用 `POST https://<ip>:<port>/api/localsend/v2/upload?sessionId=...&fileId=...&token=...`，边读边发并汇报字节进度，支持取消（`POST .../cancel?sessionId=...`）。
- **TLS 与安全规则**：
  - 默认强制 **HTTPS**；因原版 LocalSend 使用动态自签证书，首次发现/连接时**必须校验并展示对方 `fingerprint` 前 8 位**（若与发现报文携带的 `fingerprint` 不一致直接中止，防 MITM）。
  - **禁止静默降级明文 HTTP**；若用户明确在受信家庭局域网内连接未开加密的旧设备，需勾选「仅本次允许未加密 HTTP」二次确认。

### 3.4 L10：LocalSend v2 兼容接收端（可选，默认关闭）

- **定位**：当用户想从 iPhone/其他电脑用原版 LocalSend 把链接文本或文件发给微光下载器时启用。
- **约束与复用**：
  - 默认关闭；仅在用户显式打开「兼容接收（LocalSend v2）」且确认占用端口（默认 `53317`，冲突时提示换端口）时启动。
  - 复用 `transfer.py` 的 `sanitize_filename`（防保留名、路径穿越、双后缀可执行文件）和无覆盖原子重命名落盘。
  - 所有 `prepare-upload` 请求先进入待确认队列，**绝不自动静默接收写入磁盘**。
  - 单文件大小、并发连接数与请求体超时沿用 `LanSyncServer` 的 `BoundedSemaphore` 与超时上限。

---

## 4. 文件改动范围预估

### 桌面端（Python + QML）
- **新增**：
  - `link_downloader/lan_sync/discovery.py`（L07 UDP 组播 + L08 有界 `/24` 扫描）
  - `link_downloader/lan_sync/localsend_compat.py`（L09 发送客户端，后续 L10 接收处理器）
  - `tests/test_lan_discovery.py`、`tests/test_localsend_compat.py`（全离线 mock/回环测试）
- **修改（最小改动）**：
  - `link_downloader/lan_sync/server.py`：新增只读公开端点 `GET /v1/discover`
  - `link_downloader/next_ui/lan_bridge.py`：暴露发现列表、扫描按钮、停止清理
  - `link_downloader/next_ui/qml/LanSyncPanel.qml`：增加「附近设备」列表与「扫描网段」按钮（遵循现有黑白克制风格与行高/命中区准则）

### Android 端（Kotlin/Java）
- **新增**：
  - `android/src/app/link/mobile/LanSyncDiscovery.java`（组播发现 + 回包解析 + 严格 `isLanIp` 校验）
- **修改**：
  - `android/AndroidManifest.xml`：新增 `CHANGE_WIFI_MULTICAST_STATE`
  - `android/src/app/link/mobile/LanSyncViewModel.kt` / `LanSyncScreen.kt`：管理 `MulticastLock` 与发现列表 UI，点击设备自动填入 IP/端口/指纹

---

## 5. 验证矩阵与退出条件

| 阶段 | 离线验证（必做） | 实机验证（上线前必做） |
| --- | --- | --- |
| **L07** | 回环双实例互发现、非 RFC 1918/超长/缺指纹报文丢弃、自发自收过滤、限速与 TTL 淘汰、停止后线程与 socket 归零 | Windows + Android 同 Wi-Fi 秒级互现；切后台后 `MulticastLock` 释放 |
| **L08** | 模拟 `/24` 子网局部存活、非 RFC 1918 拒扫、并发上限与取消立即退出 | 路由器开启 AP/组播受限场景下可扫出设备（非客户端隔离模式） |
| **L09** | 本地模拟 LocalSend v2 HTTPS 服务端覆盖 `register` / `prepare-upload`（含 401/403/409）/ `upload` / `cancel` / 指纹不匹配拒发 | 与手机原版 LocalSend App 实传视频/音频/文本各 1 次并核对 SHA-256 |
| **L10** | 畸形文件名（`../`、`CON`、`.exe .`）拦截、未确认不落盘、超限/断流清理 `.part` | 手机原版 LocalSend 向桌面微光发送文件实测 |

- **通用门禁**：改动后跑对应离线测试、`scripts/workspace_audit.ps1`、`scan_leaks.py`；涉及 Android 编译/Lint 时单任务串行执行，遵守 `-Xmx1024m` 与 `in-process` 红线。

---

## 6. 开源合规（Apache License 2.0）

- LocalSend 主仓库采用 **Apache License 2.0**。
- 本规划推荐**按公开 REST/JSON 协议规范独立实现**，不复制 LocalSend 源代码；若后续确需参考或摘录其源码片段，需在项目中保留原始版权声明、Apache 2.0 许可全文及修改说明（`NOTICE`），并在应用「关于 / 开源许可」中标注致谢。

---

## 7. 待确认决策（开工前拍板）

1. **L07 组播端口**：使用独立端口（`224.0.0.168:53318`，推荐，避免与桌面版 LocalSend 冲突）还是尝试复用 `53317`？
2. **首期范围**：建议先落地 **L07（自动发现）+ L08（手动扫描兜底）**，验收后再推进 **L09（发送到原版 LocalSend）**；L10（接收端）保持按需后置。
3. **L09 UI 入口**：放在「下载完成/队列项操作菜单」+「局域网协作面板」两处，是否符合你的日常使用习惯？
