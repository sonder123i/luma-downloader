# ANDROID-ALIGN-S10-ARGS-20261227 · yt-dlp / 外部下载器安全参数白名单构造与防注入校验

- 计划：[S10](../plans/android-alignment/S10.md)（海外视频与播放列表）、[S11](../plans/android-alignment/S11.md)（通用媒体输出与 HLS 扩展，复用安全外部下载器参数基础）。
- 源码基线：当前工作树（2026-12-27）。本轮只新建 4 个文件，未修改任何现有代码或既有报告；不执行命令、不联网、不做文件副作用。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`；无新增 APK。
- 结论边界：受任务约束未执行 `java`/`javac`/`python` 或任何子进程，纯 JDK 工具与断言状态为**开发中（代码已写，待主对话串行 JVM 复跑）**。

## 验收与范围表（README 七列格式）

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S10/S11 合法参数白名单构造 | 2 个合法 https URL、合法格式 `bv*+ba/best`、模板 `%(title)s [%(id)s].%(ext)s`、安全 flags（no-playlist/continue/quiet）、socket-timeout 30 | 预期返回不可变 `List<String>`：`--format=<value>` 单 token、`--output=<allowedDir 内规范化路径>` 单 token、`--socket-timeout=30`、flags 按枚举固定顺序、URL 依次在末尾；尝试追加/替换抛 `UnsupportedOperationException`；省略 format/template 时对应选项省略。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/SafeYtdlpArgs.java`；`android/tests/S10SafeYtdlpArgsChecks.java` 第 1 节；`android/tests/check_s10_safe_ytdlp_args.py` | 对齐安全 List 传参、无 shell；未接 Android 现有提取器 | 主对话串行运行 `check_s10_safe_ytdlp_args.py` |
| S10/S11 参数注入反例 | `-o`/`--exec` 伪造 URL/模板、换行/NUL/控制符 URL、`http://`、`user:pass@` URL、`ftp://`、超长 URL、格式含 `;`/`$()`/`|`/反引号/反斜杠、模板 `../` 多级与 `..\` 穿越、socket 超时 0/-1/4/121/9999 | 预期全部抛 `IllegalArgumentException` 且错误文案不复述原始危险串/密码；`http://` 默认拒、`allowHttp=true` 显式放行；凭证 URL 提示改用 Cookie/凭据文件并拒绝；socket 仅允许 [5,120]；`flags` 含 null 拒绝。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S10SafeYtdlpArgsChecks` 第 2～5 节；`SafeYtdlpArgs` 校验方法 | 对齐 `-` 前缀/元字符/路径穿越防线；未执行任何命令或文件副作用 | 主对话串行复跑 |
| S10/S11 纯字符串拒绝无副作用 | `$(touch /tmp/luma_safe_probe_should_not_exist)`、`x; rm -rf luma_safe_x` 作为参数输入 | 预期仅在字符串校验层被拒绝，不创建任何文件、不启动 shell/子进程；`validateOutputDir` 用 `File.getCanonicalPath` 验证根目录内子路径放行、`..` 越界拒绝。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S10SafeYtdlpArgsChecks` 第 4、6 节 | 纯内存/路径规范化；未涉及真实下载器 | 主对话串行复跑 |
| S10/S11 真机 YTDLnis/Seal 等外部下载器命令行接入 | 真实 Android 外部 yt-dlp CLI 进程启动与媒体下载 | 预期所有参数只用白名单构造器 + ProcessBuilder List 传参，不拼 shell。实际：未开始接线；当前 Android 路径见下文（尚未走外部 yt-dlp CLI 参数） | 未开始（待主对话接线与真机验证） | 待主对话接入后记录 | 未取证竞品 | 主对话后续接线并真机复测 |

## 防注入威胁模型

| 威胁 | 输入载体 | 防线/结果 |
|---|---|---|
| 选项注入（如 `--exec`、`--config-location`） | URL、输出模板、目录、格式值以 `-` 开头 | URL/模板/目录 trim 后显式拒绝 `-` 开头；格式首字符必须字母/数字/`[`；所有选项由硬编码代码生成，不接受任意额外参数字符串 |
| 参数解析/日志混乱 | URL/目录/模板含 `\r`、`\n`、NUL、其他 C0 控制符或 DEL | 在任何 trim 前逐字符拒绝 `<=0x1f`/`0x7f`，不把控制符带入 ProcessBuilder 或日志 |
| 明文凭据泄露到进程列表 | `https://user:pass@host/...` | 检测 `URI.getRawUserInfo()!=null` 即拒绝，提示改用 Cookie/凭据文件；错误文案默认不回显 URL/密码 |
| 协议降级/非安全协议 | `http://`、`ftp://` 等 | 默认仅允许 `https`；`http` 仅在显式 `allowHttp=true` 重载放行，无静默降级；其他协议拒绝 |
| shell 元字符注入 | 格式串/输出模板含空格、引号、`$`、反引号、`;`、`|`、`&`、`>`、`<`、`\` 等 | 格式字符严格白名单（字母数字与 yt-dlp 表达式符号 `+ / , - * [ ] : ( ) = > < ! . ?`），并限制长度 ≤200；模板显式拒绝 shell 元字符/换行/控制符/反斜杠；全部返回 List 供 ProcessBuilder 无 shell 传参，值统一 `--format=<v>`/`--output=<v>` 单 token |
| 输出目录/模板路径穿越 | 模板 `../../evil/...`、`..\evil`、绝对路径；目录 `allowed/../outside` | 模板按 `/` 分段拒绝任何 `..` 段、拒绝反斜杠/绝对路径；`validateOutputDir(path, base)` 与 `build` 用 `File.getCanonicalPath()` 规范化并校验等于根目录或严格位于 `root + File.separator` 下，越界抛异常 |
| 超时失控/立刻失败 | `socketTimeoutSeconds` 传入 0、负数或极大值 | 仅允许闭区间 `[5,120]` 秒，输出 `--socket-timeout=<n>` 单 token |
| 危险开关被任意透传 | 调用方试图追加 `--exec` 等额外参数 | 只开放 `Flag` 枚举七个安全开关（NO_PLAYLIST/YES_PLAYLIST/NO_OVERWRITES/CONTINUE/NO_WARNINGS/QUIET/NO_MTIME），按枚举固定顺序输出；不接受外部字符串参数列表；不开放 `--no-part`（保留断点） |
| URL 位置被后续选项劫持 | URL 拼接在选项前后混排 | 固定为“所有选项在前、全部已校验 URL 依次在末尾”；每个 URL 已拒绝 `-` 开头且作为独立 List 元素，无 shell 解析下不会变成选项（故无需依赖 `--` 结束符，注释已写明原因） |
| 错误信息二次泄露 | 异常文案带原始恶意/凭据输入 | 校验错误使用固定中文原因，不包含原始 URL/密码/模板路径片段；测试用 `expectSafeRejection` 断言异常文案不含 `leakpass`/`touch`/`evil` 等 |

## 变更文件清单（全部新建，未修改现有文件）

- `android/src/app/link/mobile/SafeYtdlpArgs.java`：纯 JDK 静态工具类，提供 URL/格式/模板/目录校验与 `Flag` 白名单参数组装；不调用 ProcessBuilder、无文件 IO/网络/时钟。
- `android/tests/S10SafeYtdlpArgsChecks.java`：离线 JVM 断言，覆盖合法构造顺序/不可变性、URL/格式/模板/目录/超时/flags 反例、错误不泄露与纯字符串无副作用。
- `android/tests/check_s10_safe_ytdlp_args.py`：独立检查脚本（`JAVA_HOME`/`shutil.which`/`D:/jdk21/bin` 回退；`javac -J-Xmx256m`、`java -Xmx256m -ea`；各 `timeout=60`；临时目录位于 `.tmp` 自动清理）。
- `docs/history/ANDROID-ALIGN-S10-ARGS-20261227.md`：本报告。

未触碰 `WebStreams.java`、`DesktopExtractor.kt`、`android/engine/extract.py`、`TransferService.java`、`docs/NEXT.md` 等现有文件。

## 公开 API 签名与规则

入口类 `app.link.mobile.SafeYtdlpArgs`（全部方法静态，纯 JDK）：

- 常量：`MAX_URL_LENGTH=2048`、`MAX_FORMAT_LENGTH=200`、`MIN_SOCKET_TIMEOUT_SECONDS=5`、`MAX_SOCKET_TIMEOUT_SECONDS=120`
- `enum Flag`：`NO_PLAYLIST("--no-playlist")`、`YES_PLAYLIST("--yes-playlist")`、`NO_OVERWRITES("--no-overwrites")`、`CONTINUE("--continue")`、`NO_WARNINGS("--no-warnings")`、`QUIET("--quiet")`、`NO_MTIME("--no-mtime")`；`value()`；按声明顺序输出
- `String validateTargetUrl(String rawUrl)` → 默认仅 HTTPS（默认 `allowHttp=false`）
- `String validateTargetUrl(String rawUrl, boolean allowHttp)` → `allowHttp=true` 显式放行 `http`；其余规则（非空、≤2048、控制符、`-` 开头、合法 scheme/host、无 `rawUserInfo`）一致；返回 `URI.toString()`
- `String validateFormatSelector(String fmt)` → 首字符 ASCII 字母/数字或 `[`；仅允许 `[a-zA-Z0-9]` 及 `+ / , - * [ ] : ( ) = > < ! . ?`；长度 ≤200；拒绝空格/引号/`$`/反引号/`;`/`|`/`&`/`\`/`{}` ; 返回原串
- `String validateOutputTemplate(String template)` → 非空、拒控制符、trim 后非 `-` 开头、非 `/` 开头、禁 `"`/反引号/`$`/`;`/`|`/`&`/`>`/`<`/`\`，按 `/` 分段拒绝 `..`；返回 trim 后模板
- `String validateOutputDir(String dirPath)` → 非空、无控制符、非 `-` 开头、`File.getCanonicalPath()` 返回
- `String validateOutputDir(String dirPath, String allowedBaseDir)` → 规范化后必须等于 allowedBaseDir 或严格位于 `base + File.separator` 下，越界抛 `IllegalArgumentException`
- `List<String> build(List<String> targetUrls, String formatSelectorOrNull, String outputTemplateOrNull, String allowedOutputDir, Set<Flag> flags, int socketTimeoutSeconds)` → 返回不可变 `List<String>`：
  - 顺序固定：可选 `--format=<safeFmt>` → 可选 `--output=<new File(allowedDir, safeTemplate).getCanonicalPath()>` → `--socket-timeout=<n>` → 按 `Flag` 枚举顺序的开关 → 所有 `validateTargetUrl(url,false)` 后的 URL（保持输入顺序，全部在末尾）
  - 输出模板为 null 时不生成 `--output`；仍校验 `allowedOutputDir`；`flags` 为 null 视为空集合，含 null 元素抛异常；不提供任意额外参数字符串入口
  - 调用方必须把结果直接传给 `ProcessBuilder` List 参数（`shell=false`），绝不再拼接成 shell 命令

## 只读调研与接线建议（未修改现有文件）

只读 Grep 结果：

- `android/src/app/link/mobile/WebStreams.java`：**没有 yt-dlp/ProcessBuilder/外部命令参数构造**（只做 HTTP/网页/M3U8 下载与 HLS；无 `--format`/`--output`/`processBuilder` 相关代码）。
- Android 现有 yt-dlp 解析实际位于 `android/compose/app/link/mobile/DesktopExtractor.kt`：约 67～68 行 `ProcessBuilder(File(native,"libpython.so").path, "-B", "-s", script.path, File(native,"libqjs.so").path)`，URL 在约 78 行通过标准输入写入（`it.write(url + "\n")`），不走命令行参数；`android/engine/extract.py` 约 44～48 行使用固定 Python `opts` 字典（`format` 固定字符串、`noplaylist`/`quiet`/`socket_timeout` 等），约 50 行从 stdin 读取 URL，无 shell。当前路径本身没有外部 yt-dlp CLI 参数注入面，但也不能把未校验 URL/模板拼进未来 CLI。
- 接线建议：
  1. 若主对话未来在 Android 增加外部 `yt-dlp` CLI 或桌面 worker 调用，统一用 `SafeYtdlpArgs.build(...)` 生成参数，直接把返回 `List<String>` 传给 `ProcessBuilder(command)`（不要经过 `/bin/sh -c`、`Runtime.exec(String)` 或自行拼串）；把 `SafeYtdlpArgs` 输出作为唯一参数来源，禁止另传 `--exec`/`--config-location`/`--update-to` 等参数。
  2. 对现有 `DesktopExtractor.supports/resolve` 及 `WebStreams` 网页入口，至少复用 `SafeYtdlpArgs.validateTargetUrl(url, false)` 先校验 URL（HTTPS、无 `-` 前缀、无控制符/内嵌账密），再走现有 stdin 协议；保持现有固定 Python opts，不把用户 `format`/`outputTemplate` 透传给 `extract.py`（当前提取器也不接受这些输入）。
  3. 未来若需要可配置格式/输出目录，由主对话在受信层决定格式值，经 `validateFormatSelector`、`validateOutputTemplate`、`validateOutputDir(dir, allowedBase)` 校验后使用；输出路径用 `--output=<canonical path under allowed dir>`，不开放任意 CLI 参数列表。
  4. 仍保留 `DesktopExtractor` 的进程超时/取消/输出上限与 `WebStreams` 的域名/协议校验；本类不替代网络策略和文件发布安全，亦不记录任何原始 URL/错误输入片段到日志。

## 测试命令与结果

- 命令（仓库根目录，主对话串行执行）：
  - `.venv/Scripts/python.exe android/tests/check_s10_safe_ytdlp_args.py`（或 `python android/tests/check_s10_safe_ytdlp_args.py`）
- 脚本只编译 `SafeYtdlpArgs.java` + `S10SafeYtdlpArgsChecks.java`；成功输出 `PASS <n> S10SafeYtdlpArgsChecks` 与 `PASS S10 offline safe yt-dlp argument checks`。
- 实际结果：**未运行**（任务禁止执行 `java`/`javac`/`python` 及子进程）。已通过只读检查与人工逐行自查：仅 `java.*` import；字符白名单用 `for` 循环与 `switch` 判断而非复杂正则；括号/字符串引号定界与测试断言计数逐项核对。断言数量以主对话复跑输出为准。

## 已知风险与回退

- 风险：未实际执行 `javac`，编译细节或路径规范化在 Windows 下的差异需主对话复跑确认（测试使用 `System.getProperty("java.io.tmpdir")` 与 `File.separator` 构造 allowedBase/子目录，跨平台尽力保持确定）。
- 风险：格式白名单只覆盖任务列出的安全子集与 `*`；若未来 yt-dlp 新语法需要其他字符（如 `^` 等），必须评审后显式加入白名单，不得改为任意字符放行。
- 风险：`validateOutputTemplate` 允许内部普通空格/`%` 占位符，不允许双引号等元字符；若真实标题含特殊字符由 yt-dlp 自身转义，模板本身仍须保持本白名单约束。
- 回退：本轮只新增 4 个文件，删除这 4 个新增文件即可完全回退，不影响现有 `WebStreams`/`DesktopExtractor` 解析与下载。
