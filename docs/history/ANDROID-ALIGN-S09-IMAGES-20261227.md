# Android 对齐计划 S09 · B 站图片 URL 候选与图集顺序/去重规划模型

- 日期：2026-12-27
- 源码基线：`E:\link` 当日工作树；本轮**只新建 4 个文件，未修改任何现有文件，未创建/读取/修改任何 `BiliFeed*` 文件，未运行 JVM/网络请求/git 写操作，未构建 APK**。
- 本地状态：开发中（代码已写，待主对话串行 JVM 复跑）。
- 说明：`BiliImageListPlan` 为完全自包含纯 JDK 模型（只使用 `java.net.URI` 与 `java.util.*`），不访问网络、不解析图片内容、不写日志/报告中的签名参数。

## 新增文件

| 文件 | 作用 |
|---|---|
| `android/src/app/link/mobile/BiliImageListPlan.java` | URL 规范化、B 站 `@` 后处理剥离、身份、原图优先候选链、图集去重/拒绝计数、仅补失败项与连续文件命名 |
| `android/tests/S09ImageListChecks.java` | 离线断言：后缀剥离、http 升级、身份、严格/宽松域名、候选链上限与顺序、12 张混合去重、重试与 105 项文件名 |
| `android/tests/check_s09_image_list.py` | 串行 `javac -J-Xmx256m`/`java -Xmx256m`，各 60 秒超时，`.tmp/` 临时目录自动清理 |
| `docs/history/ANDROID-ALIGN-S09-IMAGES-20261227.md` | 本独立报告 |

## 公开 API 签名（`package app.link.mobile`）

```java
public final class BiliImageListPlan {
    public static final class GalleryItem {
        public final int sourceIndex;             // 1-based 首次出现输入序号
        public final String primaryUrl;           // 规范化原图 URL
        public final List<String> candidates;     // 原图优先候选链（不可变，≤3）
        public final String identity;             // 规范化 path（大小写敏感）
        public final int mergedDuplicateCount;    // 合并到该项的重复输入数
        // 访问器同名方法
    }

    public static final class GalleryPlan {
        public final List<GalleryItem> orderedItems;
        public final int totalInputCount;         // 原始输入总数
        public final int validCount;              // 合法输入数（含重复）
        public final int rejectedCount;
        public final List<String> rejectedReasons; // "第 N 张：原因"
        public final int originalReportedCount;   // 提示「共 N 张」的 N
        public final int effectiveUniqueCount;    // 去重后 M
        public final int mergedDuplicateCount;    // validCount - effectiveUniqueCount
        // 访问器同名方法
    }

    public static String normalizeImageUrl(String raw);
    public static String imageIdentity(String normalizedUrl);
    public static boolean isAllowedImageHost(String host);
    public static List<String> candidateChain(String normalizedOrRawUrl, boolean strictHost);
    public static GalleryPlan buildGallery(List<String> rawUrls, boolean strictHost);
    public static List<GalleryItem> planRetryFailed(GalleryPlan plan, Set<String> succeededIdentities);
    public static List<String> fileNames(GalleryPlan plan, String baseName);
    public static List<String> fileNames(List<GalleryItem> items, String baseName);
}
```

`normalizeImageUrl`、`imageIdentity`、`candidateChain` 对非法/不安全输入抛 `IllegalArgumentException`（简短中文原因）；`buildGallery` 捕获逐条拒绝并计入 `rejectedReasons`，不因单条坏地址中断整个图集。

## B 站图床 URL 后缀与规范化规则

1. 仅接受 `http`/`https`、`host` 非空且无 `userinfo` 的 URL；`http` 统一升级 `https`；`host` 转小写，**path 保持原始大小写**；query 保留，fragment `#...` 去除。
2. 仅对白名单 B 站图床 host（`hdslb.com` / `*.hdslb.com` / `bilibili.com` / `*.bilibili.com`）尝试剥离 `@` 后处理段：取 path **最后一个 `@`**，仅当 `@` 前前缀本身以合法图片扩展名结尾（`.jpg/.jpeg/.png/.webp/.gif/.bmp/.avif`，大小写不敏感）且 `@` 后非空时，剥离为前缀原图。
   - `.../a.jpg@336w_336h_1c_!web-avatar.webp` → `.../a.jpg`
   - `.../b.png@.webp` → `.../b.png`
   - `.../c.jpg@960w` → `.../c.jpg`
   - `.../user@name.jpg`（`@` 前 `/user` 无图片扩展名）→ 保留原 path，不误切
   - `.../photo@2026/cover.png`（`@` 不在末尾且前缀无扩展名）→ 保留原 path
3. 规范化后 path 必须以合法图片扩展名结尾，否则拒绝（"图片路径缺少合法扩展名"）；非法 scheme、缺 host、带 userinfo、畸形 URI 等拒绝（"非 HTTPS 图片或非法地址"/"图片地址含 userinfo，拒绝"）。
4. **原图身份** `imageIdentity(normalizedUrl)` = 规范化后的 path（大小写敏感原样，例如 `/img/8.JPG` 与 `/img/8.jpg` 不同）。因此同 host 同 path 同图，不同 `i0/i1/i2.hdslb.com` 同 path 也视为同一逻辑图；`@` 压缩图剥离后与无后缀原图同身份，图集按此合并。

## 严格/宽松域名边界与候选链顺序

- `strictHost=true`：只允许 `hdslb.com`、`*.hdslb.com`、`bilibili.com`、`*.bilibili.com`（例如 `i0/i1/i2.hdslb.com`、`static.bilibili.com` 通过；`evil.example`、`evil-hdslb.com`、`hdslb.com.evil` 拒绝，原因「非白名单图床域名（严格模式）」），防 SSRF 到任意外部主机。
- `strictHost=false`：允许其他合法 HTTPS 图片 URL（仍要求无 userinfo 且 path 有合法图片扩展名），不限制域名；`http` 仍升级为 `https`。
- `candidateChain(url, strictHost)` 返回不可变去重列表，最多 3 个：
  1. **第 1 项**：规范化后的原图 URL（剥离 `@` 后缀、https、host 小写、去 fragment、保留 query）；
  2. **第 2 项**：仅当输入 URL 确实带被剥离的 `@` 后缀时，加入保留原 `@` 后缀的 https URL 作为尺寸/防盗链回退；
  3. **第 3 项**：仅当规范化 host 为 `i1.hdslb.com` 或 `i2.hdslb.com` 时，加入同 path/query/port 的 `i0.hdslb.com` 镜像。
  - 无 `@` 的 `i0` 或普通 B 站 host：只含本身；
  - 无 `@` 的 `i1`/`i2`：本身 + `i0` 镜像（2 项）；
  - 带 `@` 的 `i0`：原图 + 原后缀回退（2 项）；
  - 带 `@` 的 `i1`/`i2`：原图 + 原后缀 + `i0` 镜像（3 项，超 3 截断并去重保序）。

## 图集规划与增量补下

- `buildGallery(rawUrls, strictHost)`：
  - 按输入 1-based 序号逐条调用 `candidateChain`；统计 `totalInputCount = validCount + rejectedCount`；拒绝原因固定带 `第 N 张：` 前缀。
  - 按 `identity` 合并重复图：保留**首次出现**的项与相对顺序，后续同身份输入只增加该项 `mergedDuplicateCount`；`effectiveUniqueCount = orderedItems.size()`，`mergedDuplicateCount = validCount - effectiveUniqueCount`，`sourceIndex` 为首次出现输入序号，`primaryUrl`/`candidates` 取首次出现的原图优先链。
  - `orderedItems`、`rejectedReasons` 均不可变；`originalReportedCount`/`effectiveUniqueCount` 可直接用于「共 N 张（去重后 M 张）」提示。
- `planRetryFailed(plan, succeededIdentities)`：按原顺序返回 `identity` 不在成功集中的 `GalleryItem`（不可变）；全部成功返回空列表，调用方据此直接进入完成；`succeededIdentities == null` 视为空，`plan == null` 返回空列表。
- `fileNames(plan, baseName)` / `fileNames(items, baseName)`：
  - `baseName` 仅做简单清洗（非法字符/控制字符/空白折叠为 `_`，去首尾点/下划线/空格，空则 `"image"`，最长 80 字符）；
  - 按传入项顺序连续编号 `String.format(Locale.ROOT, "%02d", index)`：1 → `01`，99 → `99`，100 → `100`（自然变 3 位），105 → `105`；
  - 扩展名取 `primaryUrl` path 后缀并统一小写（`.jpg/.jpeg/.png/.webp/.gif/.bmp/.avif`），非标准/异常回退 `.jpg`；同批次序号唯一故无重名；
  - 可传 `plan.orderedItems` 或勾选子集列表，子集也连续从 `_01` 重新编号。

## 测试与命令

`S09ImageListChecks` 覆盖：http 升 https/host 小写/path 大小写保留、`@336w_336h_1c_!web-avatar.webp`/`@.webp`/`@960w` 剥离、query 保留与 fragment 去除、文件名含 `@` 不误切、合法图片扩展名校验与非法 URL 拒绝；`imageIdentity` 大小写敏感与 `i0/i1/i2` 同 path 同身份；严格 host 白名单/近似域名拒绝与宽松模式外域接受；候选链 1/2/3 项顺序与上限；12 张混合输入的 valid/rejected/unique/mergedDuplicate 计数、首次出现顺序与拒绝原因序号；仅补失败项顺序/全部成功空列表/空输入；`trip_01.jpg` 等扩展名小写、子集重编号、105 项 3 位序号与无重名。

```bash
# 在仓库根目录，使用项目虚拟环境，串行执行
python android/tests/check_s09_image_list.py
```

脚本仅编译 `BiliImageListPlan.java` 与 `S09ImageListChecks.java`；优先 `JAVA_HOME`，其次 `shutil.which`，回退 `D:/jdk21/bin`；`javac -J-Xmx256m`/`java -Xmx256m` 各 60 秒超时；临时目录位于 `<repo>/.tmp/` 并自动清理；成功输出 `PASS S09 Bilibili image URL and gallery planning checks`，测试末尾打印 `PASS <n> S09ImageListChecks`。

本轮未执行该脚本，状态：开发中（代码已写，待主对话串行 JVM 复跑）。
