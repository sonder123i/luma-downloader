# ANDROID-ALIGN-S06-AUTHGUARD-20261227 · B 站登录会话/权限边界与画质缓存失效守卫

- 计划：[S06](../plans/android-alignment/S06.md)（S06-3 未登录、已授权、过期及有权限高画质，检查注销后缓存失效）。
- 源码基线：当前工作树（2026-12-27）。本轮只新建 4 个文件，未修改任何现有源码、测试或既有报告。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`；无新增 APK。
- 结论边界：受任务约束未执行 `java`/`javac`，状态为**开发中（代码已写，待主对话串行 JVM 复跑）**；仅做静态语法/定界/import 自查，不代表离线通过或真机/真实账号通过。

## 验收与范围表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S06-3 匿名/登录/会员/过期档位判定 | 匿名、登录非会员、登录会员、`onAuthRejected` 过期；公开 480P / 登录 1080P / 会员 112 档位 | 预期匿名仅公开档可下，登录档提示“该画质需要登录后使用”，会员档提示大会员/登录；登录非会员公开+登录档可下、会员档提示“会员高画质未解锁（会员权限不足）”；会员档解锁；过期后公开档仍可下，登录/会员档拒绝且原因含过期/重新登录。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/BiliAuthSessionGuard.java`；`android/tests/S06AuthGuardChecks.java` 第 1～3、6 节；`android/tests/check_s06_auth_guard.py` | 对齐 S06-3 分层边界；未接真实账号/接口 | 主对话串行运行 `check_s06_auth_guard.py` |
| S06-3 缓存代次/账号隔离与注销失效 | 登录写公开+登录专属缓存；注销/过期；账号 A 退出换账号 B；`invalidateAllCache` | 预期登录态同 sessionTag 可读；注销/过期后 `getTrackCache` 全为 null、凭证清空、generation 递增、sessionTag 变化；账号 B 同 key 读不到 A 缓存；匿名态读 `loginRequired=true` 缓存为 null；`invalidateAllCache` 清空缓存并递增代次但认证态保持。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S06AuthGuardChecks` 第 4～8 节；`putTrackCache/getTrackCache/invalidateAllCache` | 对齐切账号/注销旧缓存失效；未做真机 | 主对话串行复跑 |
| S06-3 异步迟到回调保护 | 登录态取 `generation/sessionTag`，注销/过期/清缓存后调用 `applyTracksIfValid` 写入高画质缓存 | 预期旧 token 或旧 sessionTag 返回 false 且缓存不写入；当前代次可写入；过期态一律拒绝；注销后当前缓存读取为 null。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S06AuthGuardChecks` 第 9 节；`isCurrent/applyTracksIfValid` | 对齐旧异步结果不覆盖新登录态 | 主对话串行复跑 |
| S06-3 凭据与日志彻底脱敏 | `伪造拼接样例（测试运行时生成，源码不留连续 Cookie 字面量）` 伪造样例；`toString()`、`redactForLog`、`logSafeException/logSafeMessage`、`lastSafeLogMessage`、静态 pattern 脱敏 | 预期 `toString()` 仅含 state/sessionTag/generation/premiumAllowed/hasCredential/不可逆指纹；SESSDATA/bili_jct/DedeUserID 值替换为 `<redacted>`；当前内存凭证/值整体替换为 `<credential-redacted>`；所有输出不含 `FAKE_TEST_SECRET`/原 Cookie；空/空白登录抛 `IllegalArgumentException` 且不改状态。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S06AuthGuardChecks` 第 10～11 节；`redactForLog/logSafeException/toString` | 对齐隐私原则：Cookie 不入日志/toString/异常/文件名 | 主对话串行复跑；真实账号登录链路另测 |

## 认证状态与档位矩阵

| 状态 | 条件 | 公开免费档 (`requiresLogin=false, requiresVip=false`) | 登录专属档 (`requiresLogin=true`) | 会员高画质档 (`requiresVip=true`) | `hasCredential` | 缓存可读性 |
|---|---|---|---|---|---|---|
| `ANONYMOUS` | 初始 / `logout()` | 允许 | 拒绝：`该画质需要登录后使用` | 拒绝：`该画质需要大会员或授权后使用（请先登录并开通会员）` | false | 仅同 `sessionTag` 且 `loginRequired=false` 的公开缓存；`loginRequired=true` 返回 null |
| `AUTHENTICATED` + `premiumAllowed=false` | `login(cookie,false)` | 允许 | 允许 | 拒绝：`会员高画质未解锁（会员权限不足）` | true | 同 `sessionTag` 的公开/登录缓存可读 |
| `AUTHENTICATED` + `premiumAllowed=true` | `login(cookie,true)` | 允许 | 允许 | 允许 | true | 同 `sessionTag` 的公开/会员缓存可读 |
| `EXPIRED` | `onAuthRejected()` | 允许 | 拒绝：`该画质需要登录后使用（当前登录已过期，请重新登录）` | 拒绝：`该画质需要大会员或授权后使用（当前登录已过期）` | false | 一律返回 null（含公开缓存也已被清空） |

会话转换与代次：初始 `ANONYMOUS`、`generation=0`、`sessionTag="anon-g0"`；`login` 校验非空 Cookie 后 `generation++`、`tag="auth-g"+generation`、清空旧缓存；`onAuthRejected` 置 `EXPIRED`/清空 Cookie/`generation++`/`tag="expired-g"+generation`/清空全部缓存（公开也清，避免旧账号上下文混淆）；`logout` 置 `ANONYMOUS`/清空 Cookie/`generation++`/`tag="anon-g"+generation`/清空全部缓存；`invalidateAllCache` 清空缓存并 `generation++`。`isCurrent(token, expectedSessionTag)` 仅当两者同时匹配当前值才 true。

## 缓存隔离规则

- `CachedTrackSet(List<String> qualities, String sessionTag, boolean loginRequired)` 不可变副本，含缓存时 `sessionTag` 与 `loginRequired` 标记。
- `putTrackCache(key, qualities, loginOnlyCache)` 记录当前 `sessionTag`/`loginRequired`；同 key 最新写入覆盖。
- `getTrackCache(key)` 必须同时满足：当前 `state != EXPIRED`、条目的 `sessionTag == 当前 sessionTag`、若 `loginRequired=true` 则当前必须 `AUTHENTICATED`；否则返回 null。返回新不可变副本。
- `applyTracksIfValid(token, expectedSessionTag, key, qualities, loginOnlyCache)`：仅当 `isCurrent`、状态非 `EXPIRED`、登录专属缓存仅认证态可写时写入并返回 true；迟到/旧账号/旧代次结果返回 false 且不写缓存。

## 脱敏保证清单

- `cookieSecretOrNull` 为 private 且无 getter；仅 `hasCredential()` 返回 boolean、`credentialFingerprint()` 返回 `"sha256:" + sha256(cookie).substring(0,12)`（不可逆），无凭证时返回空串。
- `toString()` 仅输出 `state`、`sessionTag`、`generation`、`premiumAllowed`、`hasCredential`、`credentialFingerprint`，绝不拼接 Cookie 原串或片段。
- `redactForLog(text)`：先用大小写不敏感正则把 `SESSDATA=`、`bili_jct=`、`DedeUserID=` 的值（至分号/空白/引号/换行截止）替换为 `字段=<redacted>`；再把当前 `cookieSecretOrNull` 完整串及其提取出的敏感值按长度降序替换为 `<credential-redacted>`（防御性双保险）。
- `logSafeException(context, error)` / `logSafeMessage(raw)` 只把脱敏后的文本写入 `lastSafeLogMessage()` 并返回；异常文案/登录校验异常不包含 Cookie。
- 静态 `redactTextPatterns(text)` 供无实例调用方使用；无任何 KeyStore、剪贴板、文件 IO 或网络调用。

## 变更文件清单（全部新建，未修改现有文件）

- `android/src/app/link/mobile/BiliAuthSessionGuard.java`：纯 JDK 认证状态机、档位权限判定、代次/标签缓存隔离、同步迟到回调守卫、脱敏与安全日志；无线程休眠/IO/Android 依赖。
- `android/tests/S06AuthGuardChecks.java`：离线 JVM 断言，覆盖档位矩阵、缓存读写/隔离/注销/过期/清缓存、迟到回调、非法登录与脱敏输出。
- `android/tests/check_s06_auth_guard.py`：独立检查脚本（`JAVA_HOME`/`shutil.which`/`D:/jdk21/bin` 回退；`javac -J-Xmx256m`、`java -Xmx256m -ea`；各 `timeout=60`；临时目录位于 `.tmp` 自动清理）。
- `docs/history/ANDROID-ALIGN-S06-AUTHGUARD-20261227.md`：本报告。

未触碰 `PublicMedia.java`、`LinkViewModel.kt`、`BiliTrackPlan.java`、`BiliEnqueueVerifier.java`、`docs/NEXT.md` 等现有文件。

## 公开 API 签名与规则

入口类 `app.link.mobile.BiliAuthSessionGuard`：

- `enum AuthState { ANONYMOUS, AUTHENTICATED, EXPIRED }`
- `record QualityAccess(boolean allowed, String reason)`
- `record CachedTrackSet(List<String> qualities, String sessionTag, boolean loginRequired)`（另有 2 参构造默认 `loginRequired=false`；列表不可变副本）
- 实例状态与转换（均为 `synchronized`）：
  - `state()`、`sessionTag()`、`currentGeneration()`、`premiumAllowed()`（仅 `AUTHENTICATED && premium` 为 true）、`hasCredential()`、`credentialFingerprint()`（无凭证返回 `""`）
  - `login(String cookieOrNull, boolean premium)`（null/空白抛 `IllegalArgumentException` 且不改变状态/代次）
  - `onAuthRejected()`、`logout()`、`invalidateAllCache()`
  - `isCurrent(long token, String expectedSessionTag)`
- 档位判定：
  - `checkQualityAllowed(String qualityId, boolean requiresLogin, boolean requiresVip)` 实例方法
  - 静态 `checkQualityAllowed(String qualityId, boolean requiresLogin, boolean requiresVip, AuthState state, boolean premiumAllowed)`
- 缓存：
  - `putTrackCache(String key, List<String> qualities, boolean loginOnlyCache)`
  - `getTrackCache(String key)` → `CachedTrackSet` 或 null
  - `applyTracksIfValid(long token, String expectedSessionTag, String key, List<String> qualities, boolean loginOnlyCache)` → boolean
- 脱敏与日志：
  - `redactForLog(String text)`（实例方法，结合当前内存凭证替换）
  - `static redactTextPatterns(String text)`
  - `logSafeException(String context, Throwable error)`、`logSafeMessage(String rawMessage)`、`lastSafeLogMessage()`
  - `toString()` 脱敏摘要

## 测试命令与结果

- 命令（仓库根目录，主对话串行执行）：
  - `.venv/Scripts/python.exe android/tests/check_s06_auth_guard.py`（或 `python android/tests/check_s06_auth_guard.py`）
- 脚本只编译 `BiliAuthSessionGuard.java` + `S06AuthGuardChecks.java`；成功输出 `PASS <n> S06AuthGuardChecks` 与 `PASS S06 offline auth guard, cache isolation and redaction checks`。
- 实际结果：**未运行**（任务禁止执行 `java`/`javac`）。已静态自查：仅 `java.*` import；括号/字符串定界平衡；检查脚本 Python AST 语法通过；断言逐条计数。

## 主对话接入建议（只读核对现状，未修改）

- 只读 Grep 结果：`PublicMedia.java` 当前 `connect/configure/request`（约 18～69 行）没有 Cookie header 或登录态字段，`request(...)` 仅按响应 `code!=0` 抛通用 `PublicMedia.Problem`（未区分 `-101`/HTTP 401）；`LinkViewModel.kt` 没有 B 站 Cookie/SESSDATA 登录字段，只有通用 `AsyncPanelState.Error(authRequired)`（约 48 行）和 Pan123 的 `authExpired` 状态；Android 端尚无真实 B 站 Cookie 登录链路。`BiliAuthSessionGuard` 为后续接入准备好的纯内存边界模型。
- 建议接线位置：
  1. **`PublicMedia.request`/`connect`（约 18～69 行）**：仅在内存中从 `BiliAuthSessionGuard` 取会话凭证构造 `Cookie` 请求头（需要新增一个不暴露原文的请求头构造方法，或由上层传入已拼好的 header），绝不写入日志/异常。收到业务 `code == -101` 或 HTTP 401/403 鉴权失败时调用 `guard.onAuthRejected()` 并向上抛出明确的“登录已过期，请重新登录”类错误（不包含 Cookie）；`AsyncPanelState.Error(authRequired=true)` 可用于 UI 引导重新登录。
  2. **解析/画质异步回调**：在发起 `PublicMedia.inspect/stream` 或未来登录态轨道请求前记录 `long token = guard.currentGeneration(); String tag = guard.sessionTag();`；结果回来时通过 `guard.applyTracksIfValid(token, tag, key, qualities, loginOnly)` 写入缓存，false 则丢弃迟到结果；读取缓存必须经 `getTrackCache`（不要绕过会话标签/登录标志）。`guard.logout()` 后缓存与凭据立即失效，`invalidateAllCache()` 可让旧并发解析全部作废。
  3. **与 `BiliTrackPlan` / `BiliEnqueueVerifier` 确认链衔接**：把 `guard.sessionTag()` 作为确认快照的 `createdAuthTag`/`currentAuthTag`，`guard.premiumAllowed()` 与档位 `requiresLogin/requiresVip` 通过 `checkQualityAllowed` 生成候选可见/可下分级；登录/注销/过期调用 `Session.onAuthChanged(guard.sessionTag())` / `onLogout()` 或重新创建确认快照，使旧确认与旧缓存同时失效；未登录只能提交公开档，会员档仅 `AUTHENTICATED && premiumAllowed` 才可提交。
  4. **登录/过期事件与日志**：登录成功只在内存 `login(cookie, premium)`；API `-101`/401 调 `onAuthRejected()`；用户注销调 `logout()`。异常/诊断统一经 `guard.logSafeException`/`logSafeMessage` 并读取 `lastSafeLogMessage()`，或对已有文本调 `redactForLog`；任何任务名/持久化文件名只用 `sessionTag`/`credentialFingerprint`（不可逆），绝不使用 Cookie 内容。接入真实登录 UI/KeyStore 另由主对话后续设计并单独验收。

## 已知风险与回退

- 风险：未实际运行 `javac`，可能存在编译细节或断言差异；主对话运行 `check_s06_auth_guard.py` 后确认。
- 风险：`redactForLog` 依赖当前内存中的 `cookieSecretOrNull` 做防御性原值替换；注销/过期后原值已清空，此时仅靠 `SESSDATA/bili_jct/DedeUserID` 模式脱敏，若需要在无会话状态下清除任意裸密钥片段，调用方应避免把裸值拼进日志。
- 风险：初始 `generation=0`/`sessionTag="anon-g0"` 为本模型约定；与 `BiliTrackPlan`/`BiliEnqueueVerifier` 对接时直接使用 guard 提供的 `sessionTag()` 字符串即可，不依赖具体 generation 起始值。
- 回退：本轮只新增 4 个文件，删除这 4 个新增文件即可完全回退，不影响现有 `PublicMedia`/`LinkViewModel` 行为、真实账号或历史报告。
