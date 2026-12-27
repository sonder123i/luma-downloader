# Android 对齐计划 S05/S09 · B 站多形态分享链接统一识别与身份参数提取

- 日期：2026-12-27
- 源码基线：`E:\link` 当日工作树；本轮**只新建 4 个文件，未修改任何现有文件，未运行 JVM/网络请求/git 写操作，未构建 APK**。
- 本地状态：开发中（代码已写，待主对话串行 JVM 复跑）。
- 说明：`BiliCollectionRoute` 为纯 JDK 静态解析器，只使用 `java.net.URI`/`URLDecoder`/`java.util.regex` 等 JDK 类，不引用 `Sources`/`PublicMedia` 等其他项目类，不发起网络请求、不猜测短链 BV。

## 新增文件

| 文件 | 作用 |
|---|---|
| `android/src/app/link/mobile/BiliCollectionRoute.java` | BV/av/UP 合集/收藏合集/播放列表/番剧 ep·ss·md/短链统一识别、身份参数与页码解析、安全边界拒绝 |
| `android/tests/S05CollectionRouteChecks.java` | 离线断言：各路由正例、多形态组合、非法页码、短链、安全边界与 `BANGUMI_MEDIA` 区分 |
| `android/tests/check_s05_collection_route.py` | 串行 `javac -J-Xmx256m`/`java -Xmx256m`，各 60 秒超时，`.tmp/` 临时目录自动清理 |
| `docs/history/ANDROID-ALIGN-S05-ROUTE-20261227.md` | 本独立报告 |

## 公开 API 签名（`package app.link.mobile`）

```java
public final class BiliCollectionRoute {
    public enum Type {
        VIDEO_BV, VIDEO_AV,
        USER_SEASON, USER_COLLECTION, MEDIA_LIST,
        BANGUMI_EP, BANGUMI_SEASON, BANGUMI_MEDIA,
        SHORT_LINK, INVALID
    }

    public static final class Route {
        public final Type type;
        public final String bvid;             // 可空；BV 原样保留
        public final long aid;                // av 数字 aid；默认 -1
        public final int page;                // 1-based；无 p/非法 p 时为 1
        public final boolean pageParamInvalid;
        public final long mid;                // 默认 -1
        public final long seasonId;           // 默认 -1
        public final long collectionId;       // 默认 -1
        public final long mediaListId;        // 默认 -1
        public final long mediaId;            // md media_id；默认 -1
        public final long epId;               // 默认 -1
        public final String shortCode;        // 可空
        public final boolean requiresExpand;  // SHORT_LINK 为 true
        public final boolean insecureHttp;    // 输入为 http 时为 true
        public final String reason;           // 中文说明/拒绝原因
        // 所有字段均有同名访问器方法
    }

    public static Route parse(String rawUrl);
}
```

## 支持路由表

| Type | 匹配形态 | 提取字段 | 备注 |
|---|---|---|---|
| `VIDEO_BV` | `/video/BV[A-Za-z0-9]{10}`（前缀 `/video/` 忽略大小写，BV 原样保留，可带尾 `/`） | `bvid` | `aid=-1`；`?p=` 解析到 `page` |
| `VIDEO_AV` | `/video/av<digits>` / `/video/AV<digits>` | `aid` | `bvid=null`；不伪造 BV；数字溢出/非数字 `INVALID` |
| `USER_SEASON` | `space.bilibili.com/<mid>/lists/<seasonId>` 或任意允许 B 站 host 的 `/lists/<seasonId>`（可带 `type=season`、`mid=` query） | `mid`（可空 -1）、`seasonId`（必填） | 路径 mid 优先；query mid 非法或非正 `INVALID`；seasonId 非法 `INVALID` |
| `USER_COLLECTION` | `/channel/collectiondetail` + `sid=<id>`（可带 `mid=<id>`） | `collectionId=sid`、`mid`（可空 -1） | 缺/非法 sid、非法 mid 拒绝 |
| `MEDIA_LIST` | `/medialist/detail/ml<id>`（兼容 `/medialist/play/ml<id>`）或 query `mlid=<id>` | `mediaListId` | 路径 ml 格式错误拒绝；query mlid 非正/非法拒绝 |
| `BANGUMI_EP` | `/bangumi/play/ep<id>`（路径前缀/ep 大小写不敏感） | `epId`、可选 query `season_id`/`seasonId` → `seasonId` | 无 query 时 `seasonId=-1`；非法 query `INVALID` |
| `BANGUMI_SEASON` | `/bangumi/play/ss<id>` | `seasonId` | `epId=-1`、`mediaId=-1` |
| `BANGUMI_MEDIA` | `/bangumi/media/md<id>` | `mediaId` | **`md` 是 media_id，不是 season_id**；`seasonId=-1`，禁止当 season 用，需上层经 media API 转换 |
| `SHORT_LINK` | `b23.tv/<code>` 或 `bili2233.cn/<code>`（允许 `http`，可带可选前缀段/尾 `/`） | `shortCode` | `requiresExpand=true`；不猜测 BV；空路径/非法 code/过多段 `INVALID` |
| `INVALID` | 非白名单/不安全/畸形/未知路径 | 全字段默认（`bvid=null`、数值 `-1`、`page=1`） | `reason` 必填中文说明 |

- 通用页码规则：query 中 `p` 安全 URL 解码；多值按顺序取**第一个合法正整数**；无 `p` 或全部非法时 `page=1`，只要出现过 `p` 且没有合法值即 `pageParamInvalid=true`（如 `p=abc`/`p=0`/`p=-1`/溢出），不崩溃、不抛异常。
- `VIDEO_BV`/`VIDEO_AV` 等正例 `reason` 也给简短中文说明；`INVALID` 的全部数值字段默认 `-1`、`page=1`、`pageParamInvalid=false`、`requiresExpand=false`。

## 安全边界矩阵

| 检查项 | 允许 | 拒绝（`INVALID` + 中文 reason） |
|---|---|---|
| Scheme | `http`、`https`（大小写不敏感）；`http` 解析结果 `insecureHttp=true`，上传前由上层升级/提示 | `javascript:`、`file:`、`ftp:`、相对/无 scheme 文本 → 「仅支持 http/https B 站链接」 |
| Host | 精确等于 `www.bilibili.com`、`m.bilibili.com`、`bilibili.com`、`space.bilibili.com`、`b23.tv`、`bili2233.cn`（host 转小写后比较） | `bilibili.com.evil.org`、`evilbilibili.com`、`b23.tv.evil.org`、`space.bilibili.com.evil.org` 等后缀/前缀欺骗 → 「不是受支持的 B 站域名」 |
| Userinfo | 无 | `https://user@...`、`user:pass@...` → 「链接不能包含用户信息」 |
| Port | `-1` 默认、`443`；`http` 显式 `80` 也放行 | `0`、`>65535`、`:444` 等非默认端口 → 「端口不合法」 |
| 路径 | `/video/` 与 `/bangumi/` 前缀大小写不敏感；BV 原样保留；`/lists/...` 中 `lists` 大小写不敏感 | 空 ID、畸形段、越界数字、未知路径 → 对应中文 reason |
| BV 形态 | `BV` 大写 + 10 位 `[A-Za-z0-9]`（总长 12） | 小写 `bv...`、长度不符、非字母数字 → 「BV 号格式无效」 |
| av 形态 | `av`/`AV` + 1..18 位数字，安全 `parseLongPositive` 防溢出 | 非数字、0、溢出 → 「av 号格式无效」 |
| 短链 code | 1..128 位 `[A-Za-z0-9_-]`，最多可选 1 个前缀段 | `/` 空路径、空段、非法字符、过多段 → 「短链缺少有效 code」 |
| 查询参数 | URLDecoder 容错解码；多值 p 取首个合法；ID 全部 `parseLongPositive` | 非法/溢出 ID、p 非法标记 `pageParamInvalid` 或整条 `INVALID` |

## 测试与命令

`S05CollectionRouteChecks` 覆盖：BV `?p=48`/URL 编码 p/大小写路径/大小写敏感 BV 保留/bare 域/http 标记/443 与 http:80 端口；非法 `p=abc/0/-1/溢出` 标记与多值 p 取首个合法；`av170001?p=2`/AV 大写/非法 av、BV、空 ID；UP season 路径/query mid/无 mid/非法 mid 和 seasonId；collectiondetail sid+mid/无 mid/缺或非法参数；medialist detail/play/query mlid 与非法值；bangumi ep/带 season_id/大小写路径、ss、md（断言 `mediaId` 与 `seasonId` 明确分离）、非法编号；b23/bili2233 短链、http 标记、尾斜杠、空 code/多段；恶意后缀域、userinfo、非法端口、javascript/file/ftp、null/空/中文文本全部 INVALID 且 reason 非空。

```bash
# 在仓库根目录，使用项目虚拟环境，串行执行
python android/tests/check_s05_collection_route.py
```

脚本仅编译 `BiliCollectionRoute.java` 与 `S05CollectionRouteChecks.java`；优先 `JAVA_HOME`，其次 `shutil.which`，回退 `D:/jdk21/bin`；`javac -J-Xmx256m`/`java -Xmx256m` 各 60 秒超时；临时目录位于 `<repo>/.tmp/` 并自动清理；成功输出 `PASS S05/S09 Bilibili multi-form collection route checks`，测试末尾打印 `PASS <n> S05CollectionRouteChecks`。

本轮未执行该脚本，状态：开发中（代码已写，待主对话串行 JVM 复跑）。

## 主对话接线建议（只读核对，未修改现有文件）

现有入口（只读）：

- `Sources.java`：`VIDEO` 正则（约 8 行）只匹配 `/video/(BV...|av...)`；`bili(URI)`（约 52–55 行）只接受 `www/m/bilibili.com` 与 `b23.tv`/`bili2233.cn`、端口 `-1`、无 userinfo；`page(URI)`（约 56–66 行）对非法 `p` 直接 `throw IllegalArgumentException()`，没有 `pageParamInvalid` 降级；没有 `space.bilibili.com`、lists、channel collectiondetail、medialist、bangumi 分支。
- `ShareParser.java`（约 57–91 行）：从粘贴文本提取 URL、对短链仅做 `http`→`https` 规范化，不展开短链；`Row.url` 仍交给 `LinkPlanner`。
- `LinkPlanner.plan(String input)`（约 132–183 行）：`Sources.bili(uri)`（150 行）命中后统一归为 `Kind.BILI`，不区分视频/合集/收藏夹/番剧/短链。`LinkViewModel.inspectBiliVideo`（约 893 行起）直接 `PublicMedia.inspect(item.url)`（903 行），`PublicMedia.inspect`（约 130–139 行）只对 `Sources.VIDEO` 路径请求 `web-interface/view`，非 video 路径直接报「请输入视频详情页链接」。
- `LinkViewModel` 的 `enqueueWeb`/Bili 恢复流程（约 759、1823 行）也以 `PublicMedia.inspect("https://www.bilibili.com/video/"+plan.bv+"/")` 作为视频入口。

建议接法：

1. **统一分流**：在 `LinkPlanner.plan`（150 行 `Sources.bili(uri)` 分支）或调用 `PublicMedia.inspect` 前，先 `BiliCollectionRoute.Route route = BiliCollectionRoute.parse(row.url)`；保留 `Kind.BILI` 作为总类或按 `route.type` 细分来源/后续 panel。`route.type == INVALID` 显示 `route.reason`，不再让它们进入现有「请输入视频详情页链接」报错。
2. **视频路由保持不变**：`VIDEO_BV` / `VIDEO_AV` 用 `route.bvid` 或 `route.aid` 构造现有 `PublicMedia.inspect` 接受的规范地址（如 `https://www.bilibili.com/video/<bvid>/` 或 `/video/av<aid>`，保留 `?p=<page>`；`page` 默认 1），复用现有 BV/av 解析和分 P 逻辑。若 `route.pageParamInvalid == true`，UI 提示页码参数无效已回退第 1 P；`route.insecureHttp == true` 时网络层统一升级 https，不把 http 当作错误丢弃（短链 http 同样先升级/展开）。
3. **短链展开**：`SHORT_LINK` 使用 `route.shortCode` 构造受限的 B 站展开请求（仅 `b23.tv`/`bili2233.cn`，不猜测 BV、不接受其他域/端口/userinfo），展开得到 Location 后再次 `BiliCollectionRoute.parse(expandedUrl)` 并走对应分支；`requiresExpand=true` 只表示需网络展开，不在本纯解析器里访问网络。
4. **列表与番剧分流**：`USER_SEASON` 用 `route.seasonId`（`mid` 可空）调用 UP 主合集/season 接口；`USER_COLLECTION` 用 `route.collectionId`（即 `sid`）+ `mid` 调用收藏合集接口；`MEDIA_LIST` 用 `route.mediaListId` 调用收藏夹/播放列表接口；`BANGUMI_EP` 用 `route.epId`（可选 `seasonId` 来自 query）走番剧单集解析；`BANGUMI_SEASON` 用 `route.seasonId` 走番剧季解析；`BANGUMI_MEDIA` 只能使用 `route.mediaId` 调用番剧 media 详情接口换取 season_id/eps，**绝不能把 mediaId 当 seasonId**（两者数值空间不同，测试已断言 `seasonId=-1`）。
5. **兼容旧链路**：`Sources.page` 的严格抛错可继续用于旧入口；新入口使用 `BiliCollectionRoute` 的 `pageParamInvalid` 降级；`PublicMedia.inspect` 仍只负责真实视频详情页请求，不把 `BiliCollectionRoute` 的网络展开或列表解析塞进视频解析函数，避免普通投稿路径回归。
