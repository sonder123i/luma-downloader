# Android 对齐计划 S14 · 网盘分享会话与提取码隔离守卫（纯模型）

> **主对话复跑确认（2026-12-27 03:35）**：`check_s14_pan_session.py` 已串行实测通过，输出 `PASS 110 S14PanSessionChecks`（下方草稿中的「待复跑/开发中」离线纯模型字样均以此实测结果取代；worker 写完后模型池 429 已由主对话停止并接管复跑确认，账号/网盘真机项仍按表内受阻说明处理）。

- 日期：2026-12-27
- 源码基线：`E:\link` 当日工作树；本轮**只新建 4 个文件，未修改 `Pan123.java`、`ShareParser.java` 或任何现有文件，未运行 JVM/真机/网络测试、未执行 git 写操作、未构建 APK、未读取任何真实 Cookie/提取码/账号**。
- 本地状态：开发中（代码已写，待主对话串行 JVM 复跑）。
- 对应任务卡：`docs/plans/android-alignment/S14.md`。本轮只完成会话隔离/脱敏/失败分类纯逻辑内核；真实网盘账号、官方接口与真机验收未测试（需授权测试账号与环境）。

## 新增文件

| 文件 | 作用 |
|---|---|
| `android/src/app/link/mobile/PanShareSessionGuard.java` | 纯 JDK 网盘分享链接识别、提取码作用域隔离、提交校验、代次请求票据、失败分类与日志脱敏 |
| `android/tests/S14PanSessionChecks.java` | 离线断言：URL/提取码剥离、切分享清码、同分享保留、非法码不泄露、票据旧代次拒绝、失败分类优先级、切账号失效与脱敏 |
| `android/tests/check_s14_pan_session.py` | 串行 `javac -J-Xmx256m`/`java -Xmx256m`，各 60 秒超时，`.tmp/` 临时目录自动清理 |
| `docs/history/ANDROID-ALIGN-S14-20261227.md` | 本独立报告 |

## 公开 API 签名（`package app.link.mobile`）

```java
public final class PanShareSessionGuard {
    public enum Provider { BAIDU, QUARK, PAN123, UNKNOWN }
    public enum CodeSource { NONE, URL_QUERY, MANUAL }
    public enum FailureKind {
        LINK_INVALID, CODE_WRONG, LOGIN_REQUIRED, RATE_LIMITED, NETWORK_RETRY, UNKNOWN
    }

    public static final class ShareTarget {
        public final Provider provider;
        public final String shareId;
        public final String urlPasswordOrNull;
        public final String cleanShareUrl;
        public final String parseErrorOrNull;
        public Provider provider();
        public String shareId();
        public String urlPasswordOrNull();
        public String cleanShareUrl();
        public String parseErrorOrNull();
        public boolean valid();
    }

    public static final class RequestTicket {
        public final boolean accepted;
        public final String error;
        public final long generation;
        public final String providerShareKey;
        public final String confirmToken;
        public final boolean hasCode;
        public boolean accepted();
        public String error();
        public long generation();
        public String providerShareKey();
        public String confirmToken();
        public boolean hasCode();
        // String requestCode(); // 包内可见，供同包请求层读取；toString 绝不包含
    }

    public PanShareSessionGuard();

    public static Provider providerForHost(String host);
    public static ShareTarget identifyShare(String url);

    public synchronized boolean openShare(String url);
    public synchronized boolean openShare(ShareTarget target);
    public synchronized boolean setTarget(ShareTarget target);

    public synchronized boolean submitCode(String code);
    public synchronized RequestTicket consumeRequest(int expectedGeneration,
                                                     String expectedProviderShareKey);
    public synchronized void switchAccount(String newAccountSessionId);

    public synchronized void markDirectoryCache();
    public synchronized boolean hasDirectoryCache();

    public synchronized long generation();
    public synchronized Provider provider();
    public synchronized String shareId();
    public synchronized ShareTarget currentTarget();
    public synchronized String codeScopeKey();        // provider.name() + ":" + shareId
    public synchronized String currentCode();
    public synchronized boolean hasCode();
    public synchronized CodeSource codeSource();
    public synchronized String codeConfirmToken();
    public synchronized boolean isConfirmTokenValid(String token);
    public synchronized String lastErrorMessage();
    public synchronized String redactForLog(String text);

    public static FailureKind classifyFailure(Provider provider, Integer httpStatus,
                                              boolean authFailed, boolean shareGone,
                                              String errnoTagOrNull);
    public static String recoveryAdvice(FailureKind kind);
}
```

## 链接识别与提取码隔离规则

### 支持域与分享 ID

| Provider | 精确允许 host | 分享 ID 提取规则 |
|---|---|---|
| `BAIDU` | `pan.baidu.com` | 优先路径 `/s/<shareId>` 后第一段；若无 `/s/` 则兼容 `/share/init?surl=<key>` 的 `surl` query |
| `QUARK` | `pan.quark.cn` | 路径 `/s/<shareId>` 后第一段 |
| `PAN123` | `www.123pan.com`、`123pan.com`、`123pan.cn`、`www.123pan.cn`、`vip.123pan.cn` | 路径 `/s/<shareId>` 后第一段；末尾 `.html`（不区分大小写）剥离为纯 key |
| `UNKNOWN` | 其他/非法 | `parseErrorOrNull` 非空中文原因，其余字段 null |

- 仅接受 `http`/`https`；严格精确 host 白名单（`pan.baidu.com.evil.org`、`evilpan.baidu.com` 等拒绝）；拒绝 userinfo；只允许默认端口（`-1`、`443`，http 显式 `80`），其他端口/非法 URL/空/纯文本拒绝。
- 只从 query 的 `pwd` 参数（key 不区分大小写）提取 4–8 位 ASCII 字母数字作为 `urlPasswordOrNull`（trim 后校验、大小写保留）；非法 `pwd` 不采纳，但仍从干净 URL 剥离。
- `cleanShareUrl`：保留 scheme/host/path/其他 query，**剥离所有 `pwd` 参数与 fragment**；`toString()` 也不包含提取码或干净 URL 中的秘密。
- `openShare` 每次递增 `generation`；切换 `(provider, shareId)` 作用域时自动清空 `currentCode`、`codeSource` 与旧 token；同一分享重复打开保留已输入码（手动码优先于 URL query 码），URL `?pwd=` 只作为新目标的 `URL_QUERY` 初始码。无效目标会清空目标/码/token 并使旧票据失效。
- `submitCode(code)`：必须已有有效目标；trim 后须匹配 4–8 位字母数字；非法返回 `false` 并把**不包含输入原文**的固定中文原因写入 `lastErrorMessage`；合法则设为 `MANUAL` 并生成绑定 `shareId + generation` 的新 `codeConfirmToken`。大小写保留，仅 trim 首尾空白。
- `consumeRequest(expectedGeneration, expectedProviderShareKey)`：仅当 `generation` 相等且 key 等于当前 `provider:shareId` 时返回 `accepted=true` 的 `RequestTicket`；否则返回错误票据且不泄露码。票据 `toString()` 只显示 accepted/error/generation/key/hasCode，不显示提取码；同包可通过包内 `requestCode()` 读取凭据用于实际请求。
- `switchAccount(newAccountSessionId)`：递增 `generation`，清空 `currentCode`/`codeSource`/确认 token/目录缓存标记；原始账号/会话标识不存储、不写日志、不出现在 `toString`。
- 目录缓存标记：`markDirectoryCache()` 仅在当前目标存在时记录 generation；`switchAccount`/`openShare` 后旧标记失效。

### 失败分类优先级（`classifyFailure`）

| 优先级 | 条件 | FailureKind | 恢复建议要点 |
|---|---|---|---|
| 1 | `authFailed == true` 或 `httpStatus == 401` | `LOGIN_REQUIRED` | 需重新登录；不落盘/日志提取码 |
| 2 | `shareGone == true` 或 `httpStatus == 404` | `LINK_INVALID` | 重新获取分享链接，重输提取码无法恢复 |
| 3 | `errnoTag`（trim 后忽略大小写）为 `PWD_ERROR` | `CODE_WRONG` | 提取码错误，链接保留可重试 |
| 4 | `httpStatus == 429` 或 `503` | `RATE_LIMITED` | 请求频繁，稍后再试 |
| 5 | `provider` 为 `null/UNKNOWN` 且无状态/flags/tag | `UNKNOWN` | 原因不明，检查链接或稍后重试 |
| 6 | 其余 | `NETWORK_RETRY` | 网络异常稍后重试 |

- 顺序避免网盘 errno 跨提供方歧义：`authFailed`/`shareGone` 优先于 `PWD_ERROR`，`PWD_ERROR` 优先于 429/503；不保存原始 `errorText`/provider 返回正文。
- `recoveryAdvice` 全部固定中文模板，不含当前提取码或账号信息。

### 日志脱敏

- `redactForLog(text)`：
  1. 若当前 `currentCode` 非空，把所有字面出现替换为 `<code-redacted>`；
  2. 用正则 `(?i)(pwd=)[^&#\s]*` 将任意 `pwd=`/`PWD=` 后参数值替换为 `pwd=<redacted>`（保留原 key 大小写）。
- `toString()`（会话/`ShareTarget`/`RequestTicket`）均不包含提取码；`lastErrorMessage()` 不拼接非法或合法提取码原文。

## S14 验收对照（本轮纯模型与真机边界）

| 编号 | 范围 | 本轮状态/说明 |
|---|---|---|
| S14-1 离线：分享 URL 识别与提取码剥离 | 百度/夸克/123 分享域、`.html`/`surl`、`pwd` 提取与 clean URL、非法域/userinfo/端口拒绝 | 开发中（代码已写，待主对话串行 JVM 复跑） |
| S14-1 真机：提供方直链、公开/提取码分享、个人文件、官方页跳转并实际取得成品 | 需真实授权账号与各网盘官方接口，本轮未联网、未操作账号 | 未测/受阻（需授权测试账号与真机环境） |
| S14-2 离线：切分享清码、同分享保留、旧代次票据拒绝、切账号清码与缓存标记 | `PanShareSessionGuard` 纯模型断言 | 开发中（代码已写，待主对话串行 JVM 复跑） |
| S14-2 真机：两层目录同名文件选 3 项、失效重授权接回原身份、换账号后旧确认/缓存/请求失效 | 依赖真实目录、重授权流程与设备状态，本轮未执行 | 未测/受阻（需授权测试账号与真机环境） |
| S14-3 离线：失败分类、恢复文案、日志脱敏、错误消息不含码 | 固定规则与脱敏函数断言 | 开发中（代码已写，待主对话串行 JVM 复跑） |
| S14-3 真机：取消授权、冷启与隐私，日志/通知/历史无密钥或提取码 | 真机与系统通知/持久化审计未执行 | 未测/受阻（需授权测试账号与真机环境） |

- 测试只使用明显的虚构短码（如 `fakePwd1`/`fakePwd2`），不包含真实 Cookie/令牌样式字面量；主对话可按流程运行仓库泄漏扫描脚本做最终确认。

## 测试与命令

`S14PanSessionChecks` 覆盖：含 `pwd` 的百度/夸克/123/`surl` URL 解析与 `cleanShareUrl` 无 `pwd=`/无码/无 fragment、非法 `pwd` 忽略、恶意后缀域/userinfo/非 http(s)/空/非法端口/缺分享 ID 全部 `UNKNOWN` 且错误不回显码；打开分享 A 设码后切分享 B 清码、同分享重开保码、URL 码带入新目标、手动码优先保留；非法码（短码/特殊字符/`bad;code`/空白/9 位）返回 `false` 且错误不拼接原文；合法码 trim、代次与 `RequestTicket` 匹配/拒绝、旧 token 失效；失败分类全分支优先级与恢复文案；切账号后 generation 变更、码/token/目录缓存清除、旧请求拒绝；`toString`/`RequestTicket.toString`/`lastErrorMessage` 无码；`redactForLog` 屏蔽当前码与 `pwd=` 值。

```bash
# 在仓库根目录，使用项目虚拟环境，串行执行
python android/tests/check_s14_pan_session.py
```

脚本仅编译 `PanShareSessionGuard.java` 与 `S14PanSessionChecks.java`；优先 `JAVA_HOME`，其次 `shutil.which`，回退 `D:/jdk21/bin`；`javac -J-Xmx256m`/`java -Xmx256m` 各 60 秒超时；临时目录位于 `<repo>/.tmp/` 并自动清理；成功输出 `PASS S14 net-disk share session guard checks`，测试末尾打印 `PASS <n> S14PanSessionChecks`。

本轮未执行该脚本，状态：开发中（代码已写，待主对话串行 JVM 复跑）。

## 主对话接线建议（只读核对，未修改）

- 现有 `ShareParser.java` 已识别 `pan.baidu.com`、`pan.quark.cn`、`www.123pan.com`/`123pan.com`/`vip.123pan.cn` 来源并从文本提取 `pwd` 码，但 `Row.password/code` 保存在行对象中，且没有会话级 provider+shareId 绑定/换代/脱敏边界；`Pan123.java` 只维护内存 token。建议在网盘分享入口先用 `PanShareSessionGuard.identifyShare` 规范化目标与剥离 `pwd`（展示/日志只用 `cleanShareUrl`），再用 `openShare` 建立会话；不要把 `urlPasswordOrNull` 或 `submitCode` 原文写入 `ShareParser.Row`/持久化/日志。
- 列表浏览/下载请求前携带打开目标时记录的 `generation` 与 `provider:shareId` 调用 `consumeRequest`，旧页面/旧回调（切分享、`switchAccount`、无效目标）会因代次或 key 不匹配被拒；请求层从包内 `requestCode()` 取凭据，不打印 `RequestTicket.toString()` 之外的内部码。
- 失败处理用 `classifyFailure(provider, httpStatus, authFailed, shareGone, errnoTag)` 统一分流：`LOGIN_REQUIRED` 走重新登录、`LINK_INVALID` 走重新获取分享、`CODE_WRONG` 保留链接提示重新输入 `submitCode`、`RATE_LIMITED`/`NETWORK_RETRY` 退避；错误展示只用 `recoveryAdvice` 固定中文文案，不直接展示网盘原始错误正文。
- 账号切换处调用 `switchAccount(...)` 后递增 generation、清空已缓存目录标记并让旧票据失效；UI 继续展示分享链接时使用 `cleanShareUrl`，日志入口统一经过 `redactForLog`。
