# Android 对齐计划 S08 · B 站字幕 JSON 原文 → SRT 转换桥

- 日期：2026-12-27
- 源码基线：`E:\link` 当日工作树；本轮**只新增 4 个文件、未修改任何现有文件，未运行 JVM/真机测试、未执行 git 写操作，未构建 APK**。
- 本地状态：开发中（代码已写，待主对话串行 JVM 复跑）。
- 说明：本模块只处理内存中的字幕 JSON 文本与语言 Map，不联网、不拼接/记录任何带签名 URL 或令牌。

## 新增文件

| 文件 | 作用 |
|---|---|
| `android/src/app/link/mobile/BiliSubtitleJson.java` | 纯 JDK 字幕 JSON 解析桥、SRT 转换和语言偏好选择 |
| `android/tests/S08SubtitleJsonChecks.java` | 纯 JVM 断言：SRT 格式、排序、精度、清理规则、上限拒绝、畸形输入与语言选择 |
| `android/tests/check_s08_subtitle_json.py` | 串行 `javac -J-Xmx256m` / `java -Xmx256m`，各 60 秒超时，`.tmp/` 临时目录自动清理 |
| `docs/history/ANDROID-ALIGN-S08-JSON-20261227.md` | 本独立报告（未修改既有 `ANDROID-ALIGN-S08-20261227.md`） |

## 公开 API

```java
package app.link.mobile;

public final class BiliSubtitleJson {
    public static final int MAX_JSON_CHARS = 4 * 1024 * 1024; // 字符数上限
    public static final int MAX_BODY_ENTRIES = 20_000;
    public static final int MAX_TEXT_CHARS = 2_000;

    public static List<BiliSubtitle.SubtitleLine> parseBodyLines(String json) throws IOException;
    public static String toSrt(String json) throws IOException;
    public static String selectSubtitleTrack(Map<String, String> lanToUrlOrJson,
                                             List<String> preferredLangOrder);
}
```

- `parseBodyLines` 复用既有纯 JDK `MiniJson.parse`（无 `android.*` / `org.json.*` 依赖），返回不可变 `List<BiliSubtitle.SubtitleLine>`；每行直接使用 `BiliSubtitle` 的 `fromSeconds` / `toSeconds` / `content` 记录字段。
- `toSrt` 直接调用 `BiliSubtitle.toSrt(parseBodyLines(json))`，完全复用项目既有 SRT 格式化规则，不另写时间轴模板。
- 所有解析失败以带简短中文说明的 `java.io.IOException` 抛出，不泄漏原始字幕内容。

## 与 `BiliSubtitle` 的衔接方式

- `BiliSubtitle` 的 `SubtitleLine` 是 `public record SubtitleLine(double fromSeconds, double toSeconds, String content)`；本桥解析后把原始 `from/to` 秒值交给它。
- `BiliSubtitle.toSrt` 实际行为（已读源码并写入断言）：
  - `ticks(seconds, 3)` 使用 `BigDecimal` 四舍五入（`HALF_UP`）到毫秒；`0.12 → 00:00:00,120`、`2.5 → 00:00:02,500`、`1.2345 → 00:00:01,235`。
  - 结束时间 `end = max(start + 1ms, ticks(to))`，因此 `to <= from` 时结束为 `start + 1ms`（如 `1.2345→1.2345` 输出 `00:00:01,235 --> 00:00:01,236`；`3→2` 输出 `00:00:03,000 --> 00:00:03,001`）。
  - `content` 中 `<br>`/`<br/>` 转为换行，简单 HTML 标签被移除，`{`/`}` 替换为全角 `｛`/`｝`，`\r\n`/`\r` 统一为 `\n`，首尾空白去除，连续空行折叠，清理后为空的行不输出也不占序号。
- 解析桥自身先跳过空白/缺失 `content` 行，并将单条文本截断到 2000 字符；随后仍由 `BiliSubtitle` 做最终清理与编号。

## 解析与安全规则

- 输入必须是对象且 `body` 为数组；`font_size`、`font_color`、`background_color` 等无关字段自动忽略。
- 行输入顺序任意：按 `fromSeconds` 稳定升序排序（使用 `Comparator.comparingDouble` + 稳定排序，`from` 相同保持原顺序）。
- `from`/`to` 接受 JSON 整数或小数（`Long`/`Double` 均转为 `double`）；非数字、非有限值（如 `1e999`）拒绝。
- 单条文本上限 `MAX_TEXT_CHARS = 2000`，超出截断前 2000 个字符（不追加省略号）；`content` 缺失或 `null` 跳过，非字符串拒绝。
- 资源上限：JSON 长度超过 4 MiB 字符在解析前直接拒绝（测试验证 <1s）；`body` 条数超过 20,000 拒绝；JSON 嵌套深度超过 64 拒绝，避免递归解析栈溢出；`MiniJson` 仅解析字符串/JSON，不解析外部实体、不执行代码。
- 畸形 JSON、缺 `body`、`body` 非数组、非法行或上限越界统一抛 `IOException`。
- `selectSubtitleTrack`：对语言代码做 `trim`、`_`→`-`、小写规范化后按偏好顺序匹配；跳过空白/`null` 资源值；返回 Map 中的原始 key；无匹配、空 Map、空偏好或 `null` 输入返回 `null`，不崩溃。

## 测试与命令

`S08SubtitleJsonChecks` 覆盖正常 2–3 条转 SRT、中文与多行文本、小数毫秒精度、`to<=from` 既有规则、标签/花括号/BR/空行清理、空 content 跳过、相等 `from` 稳定顺序、不可变列表、文本截断、超过 4 MiB JSON 快速拒绝、超过 20,000 条拒绝、畸形/缺 body/非数组/非法行/过深 JSON 拒绝、语言偏好顺序与无可选返回 `null`；末尾打印 `PASS <n> S08SubtitleJsonChecks`。

```bash
# 在仓库根目录，使用项目虚拟环境，串行执行
python android/tests/check_s08_subtitle_json.py
```

脚本编译源文件列表为 `MiniJson.java`、`BiliSubtitle.java`、`BiliSubtitleJson.java`、`S08SubtitleJsonChecks.java`（`BiliSubtitle` 与 `MiniJson` 仅依赖 JDK）；`javac -J-Xmx256m` 与 `java -Xmx256m` 各 60s 超时，临时目录位于 `<repo>/.tmp/` 并自动清理；成功输出 `PASS S08 subtitle JSON bridge checks`。

本轮未执行该脚本，测试状态：开发中（代码已写，待主对话串行 JVM 复跑）。
