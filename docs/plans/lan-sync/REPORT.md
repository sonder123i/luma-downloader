# 微光下载器 · v0.5 零云端双端局域网协作（L01～L06）开发与安全复核报告

日期：2026-12-25 · 工作目录：`E:\link` · 默认关闭，仅回环/RFC 1918 内网，未触碰 `dist/`、未执行 Git 提交/推送。

> **重要威胁模型声明（如实标注）**：当前 MVP 传输层为明文 HTTP（无 TLS/PAKE），**仅限受信家庭局域网与本机回环使用**；若要开放到公共/不可信 Wi-Fi，必须在 v0.6 引入自签 TLS（指纹钉扎到配对 URI）或 PAKE/ECDH 密钥协商。

## 1. 阶段完成状态

| 阶段 | 实现内容 | 验证结果 | 未验证 / 待接入范围 |
| --- | --- | --- | --- |
| **L01 安全配对与双端契约** | `link_downloader/lan_sync/{protocol,pairing}.py` + `android/src/app/link/mobile/LanSync.java` + 共享夹具 `tests/fixtures/contracts/lan-sync-v1.json` v2（RFC 1918+回环白名单、一次性 6 位配对码/TTL/5 次锁定/设备撤销、v2 HMAC-SHA256 覆盖 `deviceId` 与 `metaDigest`、验签后记录 nonce 防驱逐 DoS、拒绝 `NaN` 时间戳） | Python 6/6 + Java⇄Python 63 checks + HMAC 精确一致 | TLS/PAKE（公共 Wi-Fi 防被动嗅探）留待 v0.6 |
| **L02 任务接力** | `POST /v1/handoff`（1–20 条公网 URL，拦内网/IPv6/CGNAT/凭据/编码参数 `%74oken`），严格进入待确认收件箱，绝不自动下载 | 离线 + 真实 Java⇄Python 回环通过（未配对 401、重放 401、敏感 URL 400、合法 202 pending） | 真实手机 Wi-Fi 实机联动未测 |
| **L03 断点直传** | `link_downloader/lan_sync/transfer.py` + `PUT/GET/DELETE /v1/transfer/<id>`（`meta_digest` 绑定 `offset`/`total`/`filename`/`sha256`、分块 Range 续传、SHA-256 核对、Windows `os.rename` / POSIX `os.link` 原子无覆盖发布、写失败与取消清理 `.part`、`sanitize_filename` 循环剥空格/点及截断后复检） | Python + 真实 Java⇄Python 分块续传与 SHA-256 核对通过 | >4 GiB 实传、真实双设备 Wi-Fi 速率未测 |
| **L04 脱敏配置互导** | `POST /v1/config`（递归剥离 `cookie`/`token`/`password`/`headers`/`saveDir`/`session_key` 等敏感键），进待预览队列不覆盖本地配置 | Python + 真实 Java⇄Python 服务端核验通过 | 尚未对接 UI 差异预览弹层 |
| **L05 最小 UI 接入** | `link_downloader/next_ui/lan_bridge.py` + `LanSyncPanel.qml`（独立组件，默认关闭，显示受信家庭局域网 HTTP 提醒、配对码、设备撤销、接力收件箱、传输列表与空态，零改动 7,756 行 `controller.py`） | 离屏加载与启停测试 0 新增 QML 警告 | 尚未挂进 `Main.qml` 导航与 Android Compose 页面 |
| **L06 双端回环与独立复核** | 独立只读安全复核发现 **0 P0 / 7 P1 / 12 P2**；除 P1-2（TLS/PAKE）显式列为 v0.6 门槛与文档/UI 警示外，其余 **6 项 P1 及关键 P2 已全部修复并补回归** | `test_lan_sync` 6/6、`check_lan_sync.py` 63 checks、`scan_leaks.py` 0 issues、`workspace_audit.ps1` 0 issues | 真机局域网实测、Compose/Main 接线待后续授权推进 |

## 2. 独立安全复核修复清单

1. **P1-1（已修）**：`PUT /v1/transfer/<id>` 的 `X-Offset`/`X-Total-Size`/`X-Filename`/`X-Sha256` 与 `X-Luma-Device` 全部纳入 v2 HMAC 签名（`transfer_meta_digest`），双端同步；新增篡改 `X-Filename` 返回 `401` 回归。
2. **P1-2（如实标注 + 警示）**：明文 HTTP `/v1/pair` 回传 `sessionKey` 仅限受信家庭 LAN/回环，已在报告开头及 `LanSyncPanel.qml` 明示；公共 Wi-Fi 需 v0.6 增加自签 TLS 指纹钉扎或 PAKE。
3. **P1-3（已修）**：`ReplayGuard` 拆分 `validate_freshness`（含 `math.isfinite` 拦截 `ts="nan"`），`server.py` 改为**验签通过后**才记录 nonce，新增伪造签名不消耗 nonce 回归。
4. **P1-4（已修）**：处理器增加 `timeout=10.0`、`BoundedSemaphore(16)` 并发上限、读 body 前执行 `_preauth_check()`，拒绝 `Transfer-Encoding: chunked`（411）、非法/短读（400）。
5. **P1-5（已修）**：Java `LanSync.sanitizeHandoffUrl` 先剥离 IPv6 方括号，拦截 `[::1]`、`[::ffff:*]`、`fc00::/7`、`fe80::/10`、`100.64/10`、`0/8`、`198.18/15`、`240/4` 与 multicast；Java `isLanIp` 改用严格十进制四段 IPv4 校验，禁 DNS 解析（拦 `dead.beef`/`127.1`/`012.0.0.1`）。
6. **P1-6（已修）**：双端 `sanitize_filename` 循环剥离空格/点并在截断后重跑保留名与可执行后缀检查（`evil.exe .` → `evil.exe.bin`、`CON .` → `_CON`）。
7. **P1-7（已修）**：`transfer.py` 用 `os.rename`（Windows）/ `os.link`+`unlink`（POSIX）+ `FileExistsError` 重试取代 `os.replace`，消除同名覆盖 TOCTOU；`put_chunk` 加 `OSError` 清理。
8. **关键 P2（已修）**：Java `Client.pair()` 完整 JSON 转义、`fromHex` 拒奇数长度；`LanSyncBridge` 清理 `_on_event` 与 `_error_text` 并防 `stopServer` 后迟到事件覆盖状态；`LanSyncPanel.qml` 补空态与受信 LAN 警示。

## 3. v0.6 升级：X25519 + HKDF 密钥确认配对、并发传输优化与双端 UI 挂线

- **加密配对升级（消除 v0.5 P1-2 明文 `sessionKey`）**：新增零外部依赖纯 Python RFC 7748 `link_downloader/lan_sync/crypto.py`（X25519 + HKDF-SHA256）与纯 JVM `LanSync.java`（兼容 Android API 29+），通过官方 **RFC 7748 §6.1 测试向量**双端校验；旧 `/v1/pair` 默认返回 `410 Gone`；`sessionKey` 与 6 位配对码永不经网络明文发送。
- **独立密码学与并发复核闭环（发现 1 P0 / 3 P1 / 14 P2）**：
  - **P0-1（已修并加回归）**：原 `/v1/pair/init` 提前返回 `serverProof` 可被单次请求离线枚举全部 6 位配对码。现已改为 **`/v1/pair/init` 绝不返回 `serverProof`**，客户端先提交 `clientProof` 至 `/v1/pair/confirm`（错 5 次即锁定销毁配对码），服务端验过后才返回 `serverProof`；新增回归断言 `init` 响应无 `serverProof`/`sessionKey`。*(仍诚实注明：若要防活跃 MITM 抓包离线爆破 `clientProof`，后续需升级为 SPAKE2/CPace 或自签 TLS。)*
  - **P1-2（已修并加回归）**：`TransferManager` 改用每任务锁（`item_lock -> _lock` 统一锁序）将磁盘 I/O 与 SHA-256 移出全局锁；`cancel()` 在持 `item_lock` 内先删除 `.part` 再改状态；`prune_stale()` 删除前以 `acquire(blocking=False)` 探测锁未被占用，并清理未知 ID 残留孤儿锁。
  - **P1-3（已修）**：`init_ecdh_pair` 满额时返回 `429 too_many_pending_pairs`，不再驱逐合法 pending 握手；二次加锁重读时钟；`generate_code()` 清空旧 pending。
  - **P1-1（如实保留为真机前置门槛）**：`android/AndroidManifest.xml` 保持 `android:usesCleartextTraffic="false"`（未放开全局明文 HTTP），因此 Android 真机跨设备 LAN 联调前需在 **v0.7 增加自签 TLS 指纹钉扎**（纯 JVM `LanSync.java` 回环测试不受影响）。
  - **关键 P2（已修）**：`PROTOCOL_VERSION` 统一升为 `2`；`server.py` `_emit` 局部快照防 TOCTOU；`app.py` 兼容 `_data_dir=None/str`；`client.py`/`LanSync.java` 限制响应体上限 256 KiB 并校验 `sPub`/`sNonce`/`sProof` hex；`SettingsOverlay.qml` 懒加载高度绑定可视区域；`LanSyncScreen.kt` 在 `Dispatchers.IO` 前快照 Compose 状态。
- **双端 UI 接线**：`SettingsOverlay.qml` 新增「局域网协作」页签（`lan` bridge 注入时懒加载 `LanSyncPanel.qml`，含内网网卡选择、域名预览、脱敏配置预览、过期清理）；Android `MainActivity.kt` / `LinkViewModel.kt` 新增 `MainTab.LAN_SYNC` 与 `LanSyncScreen.kt`（调用 `pairSecure`）。
- **验证证据**：`tests/test_lan_sync.py` **7/7 通过**；真实 Java ⇄ Python X25519 回环 `android/tests/check_lan_sync.py` **65 checks + ServerSideAssertions**；`SettingsOverlay.qml` / `LanSyncPanel.qml` 离屏加载 **0 新增警告**；`test_qml_imports_are_in_build_portable_whitelist` 通过；`scan_leaks.py` **0 issues**。

## 4. v0.7 升级：零依赖自签 TLS 证书指纹钉扎与状态收口（2026-12-25）

- **纯标准库自签 TLS（`link_downloader/lan_sync/tls.py`）**：零第三方依赖（不要求 `cryptography` 或本机 `openssl`），使用 NIST P-256 + RFC 6979 确定性签名生成 RFC 5280 X.509 v3 服务端证书（`basicConstraints: cA=FALSE`、`keyUsage: digitalSignature`、`extKeyUsage: serverAuth`、`SAN: IPAddress` 仅限回环/RFC 1918）。
- **防阻塞与发包前强校验**：`LanSyncServer(..., use_tls=True)` 设置 `do_handshake_on_connect=False`，将 TLS 握手下放至有界工作线程（防慢握手/错指纹阻塞 accept 线程），并在 `stop()` 时销毁临时私钥目录；`LanSyncClient(..., tls_pin_sha256=...)` 在 TLS 握手后立即以 `hmac.compare_digest` 校验叶子证书 DER SHA-256，不匹配即断开并抛 `SSLError`（零 HTTP 字节泄露）。
- **双端配对 URI 与 Android 钉扎**：`build_pairing_uri(..., tls_fp=...)` 写入 `fp=<64-hex>`；`LanSyncBridge` 默认启用 `use_tls=True` 并在 `LanSyncPanel.qml` 提供可复制配对 URI；`LanSync.java` 新增 `parsePairingUri` 与 `HttpsURLConnection` 双层钉扎（`X509TrustManager` + `HostnameVerifier`），保持 `usesCleartextTraffic="false"` 不变。
- **Android 状态提升**：新增 `LanSyncViewModel.kt`（持有 `deviceId`/`activeClient`，使用 `org.json.JSONObject`/`JSONArray`），旋转或切页不丢配对状态；`app.py` 接力通知透传建议模式。
- **验证证据**：`tests.test_lan_sync` **8/8**（含 TLS 错指纹拒绝与临时目录清理）；真实 Java ⇄ Python X25519 + TLS 指纹钉扎回环 `android/tests/check_lan_sync.py` **80 checks + ServerSideAssertions**。
- **待后续验证**：`compileDebugKotlin` / `lintDebug`（空闲物理内存充裕时单任务运行）及真实 Windows + Android 家庭 Wi-Fi 联调。
