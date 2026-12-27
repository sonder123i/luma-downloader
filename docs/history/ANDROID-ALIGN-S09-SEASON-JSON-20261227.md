# Android 对齐计划 S09 · 番剧 PGC season JSON → 选集模型解析桥

- 日期：2026-12-27
- 源码基线：`E:\link` 当日工作树；本轮**只新建 4 个文件，未修改 `BiliSeasonEpPlan.java`、`MiniJson.java`、任何 `BiliFeed*` 或其他现有文件，未运行 JVM/网络请求/git 写操作，未构建 APK**。
- 本地状态：开发中（代码已写，待主对话串行 JVM 复跑）。
- 说明：`BiliSeasonJson` 是纯 JDK 解析桥，只调用包内 `MiniJson.parse` 与 `BiliSeasonEpPlan.Ep` 既有构造器，不依赖 `android.*` / `org.json.*`。

## 新增文件

| 文件 | 作用 |
|---|---|
| `android/src/app/link/mobile/BiliSeasonJson.java` | PGC `/pgc/view/web/season` JSON → `ParsedSeason` / `BiliSeasonEpPlan.Ep` 纯 JDK 解析桥 |
| `android/tests/S09SeasonJsonChecks.java` | 离线断言：标准 4 集、result/根对象兼容、badge_info、权限与 kind 推断、外来/非法行计数、脱敏错误、空/畸形/超大输入拒绝 |
| `android/tests/check_s09_season_json.py` | 串行 `javac -J-Xmx256m`/`java -Xmx256m`，各 60 秒超时，`.tmp/` 临时目录自动清理 |
| `docs/history/ANDROID-ALIGN-S09-SEASON-JSON-20261227.md` | 本独立报告 |

## 公开 API 签名（`package app.link.mobile`）

```java
public final class BiliSeasonJson {
    public static final int MAX_JSON_CHARS = 8 * 1024 * 1024;

    public static ParsedSeason parse(String json) throws IOException;

    public static final class ParsedSeason {
        public final long seasonId;
        public final String title;              // 可空，仅元信息
        public final List<BiliSeasonEpPlan.Ep> episodes; // 不可变，保持输入顺序
        public final int skippedForeignCount;
        public final int skippedInvalidCount;

        public long seasonId();
        public String title();
        public List<BiliSeasonEpPlan.Ep> episodes();
        public int skippedForeignCount();
        public int skippedInvalidCount();
    }
}
```

## 解析与映射规则

- **根/包装兼容**：输入必须是 JSON 对象；检查根 `code`（若存在且非 0 立即失败）；优先选择含 `episodes` 数组的 `result` 对象，否则使用根对象。`season_id` 先取 season 对象，缺失时回退根对象；season `title` 同样回退根 `title`。`episodes` 缺失或非数组抛 `IOException`。
- **单集核心字段**：`id`（缺省时兼容 `ep_id`）→ `epId`，必须 `>0`；`cid` 必须 `>0`（缺失/0/非法整行跳过并计入 `skippedInvalidCount`，绝不生成 `cid=0` 下载项）；`title` 必须为非空标签（数字可转字符串），否则按无效行跳过。
- **季归属**：元素自带 `season_id` 时必须是正整数；缺失/无效计入 `skippedInvalidCount`；与根 `seasonId` 不同则计入 `skippedForeignCount` 并跳过，避免跨季条目混入单季会话。
- **展示字段**：`long_title` trim 后空转 null；`badge` 优先取直接 `badge` 字符串，缺失/空白时兼容 `badge_info.text`；`title` 为原始集数标签（如 `"1"`/`"12.5"`/`"SP"`/`"先导片"`）。
- **不可变返回**：`ParsedSeason.episodes` 为不可变副本，保持输入顺序；上层可直接传入 `BiliSeasonEpPlan.sortCanonical(...)` / `SeasonSelection.applyPage(...)`。

### 权限/受限判定表

| 输入条件 | restricted | restrictionCode | 说明 |
|---|---|---|---|
| `badge` 含「会员」且不含「限免」 | `true` | `needVip` | 直接 `badge` 与 `badge_info.text` 合并后判断 |
| `badge` 为「限免」「免费」或「会员限免」 | 不因 badge 受限 | 可空 | `限免`/`免费` 不算受限；需看其它显式字段 |
| `need_vip` 为 true（布尔/数值/字符串 `"true"`/`"1"`） | `true` | `needVip` | 与 badge 任一成立即受限 |
| `vip == 1`（或非零数值/truthy 字符串） | `true` | `needVip` | 兼容数值/布尔 `true` |
| `vip` 为对象：`free=false`/`free=0`、`status`/`vip_status` 非零、`is_vip`/`vip` 为 true | `true` | `needVip` | `free=true` 视为免费 |
| `need_login` 为 true | `true` | `needLogin` | 若同时 needVip 则 `needVip` 优先 |
| 其它（含仅 `status`/`show_status` 无上述信号） | `false` | `null` | 采用题目固定的简单规则，不臆测 status 数值含义 |

`restricted` 与 `restrictionCode` 直接传给 `BiliSeasonEpPlan.Ep` 构造器（构造器也会对 `needVip`/`needLogin` 再次强制受限期）；受限集在 `SeasonSelection` 中不可选。

### kind 与 episodeNo 推断表

| `title` 形态 | `Kind` | `episodeNo` | 例子 |
|---|---|---|---|
| 纯数字或 `整数.小数`（首位整数 >0 且 ≤ Integer.MAX_VALUE） | `MAIN` | 前导整数（小数截断） | `"1"`→1、`"2"`→2、`"12.5"`→12 |
| 含 `SP`（不区分大小写）或「特别篇」或「特典」 | `SP` | `0` | `"SP"`、`"sp2"`、`"特别篇"` |
| 含「先导」「预告」或 `PV`（不区分大小写）或「片花」 | `PREVIEW` | `0` | `"先导片"`、`"预告"`、`"PV01"` |
| 其它非数字标签（含 `OAD` 等） | `OTHER` | `0` | `"OAD"`、`"其他"` |
| 纯数字但为 0 或溢出 | `OTHER` | `0` | 避免 MAIN 构造器 `episodeNo > 0` 失败 |

判定顺序为数字 → SP → PREVIEW → OTHER；`episodeNo` 对非正片统一写 0，确保 `SeasonSelection` 的话数范围只对应 MAIN 集数。

## 脱敏异常与资源上限策略

- **异常类型固定为 `java.io.IOException`**：`null`/空白输入、超过 8 MiB 字符、JSON 嵌套超过 64 层、MiniJson 畸形 JSON、根非对象、`season_id` 缺失/非法（≤0/非数字）、`episodes` 缺失/非数组、根 `code` 非 0 均抛出带简短中文描述的 `IOException`。内部 `RuntimeException` 统一包装为 `IOException("番剧 JSON 格式无效"/"番剧 JSON 解析失败")`，不泄露 NPE/CCE/IndexOutOfBounds 等实现细节。
- **隐私脱敏**：`code != 0` 时只输出 `番剧 season 接口返回错误（code=<数字>）`，绝不回显上游 `message`/风控或账号文本；测试用 `message` 含伪敏感词 `PRIVATE_COOKIE_ABC` 断言异常消息不包含该词。
- **资源保护**：先检查 `json.length() > 8*1024*1024` 再解析（超限拒绝不进入 MiniJson，超大字符串用例快速失败）；嵌套深度上限 64 防递归栈溢出；不对输入执行代码/外部实体。
- **行级容错**：单条非对象/缺 id/缺 cid/非法 season_id/空标题/内部构造异常跳过并计入 `skippedInvalidCount`；不同 `season_id` 跳过计入 `skippedForeignCount`；均不影响其它有效集解析。

## 测试与命令

`S09SeasonJsonChecks` 覆盖：带 `result` 包装的标准 4 集（正片 1 限免通过 `badge_info.text`、正片 2 会员受限、SP、先导片）与外来季/缺 cid 计数；根对象直出、`result` 无 episodes 回退根、result episodes 缺失 season_id 回退根；`need_vip`/`vip=1`/`vip` 对象/`会员`/`会员限免`/`need_login`/`限免`/`免费` 权限矩阵；`12.5`、`SP`、`特别篇`、`特典`、`先导片`、`预告`、`PV01`、`片花`、`OAD`、`其他` 的 kind/episodeNo 推断；code -404 伪敏感 message 脱敏；null/空/非 JSON/数组根/缺或非法 season_id/缺或非数组 episodes；畸形行类型容错计数；8 MiB+1 超大输入快速拒绝与不可变结果。

```bash
# 在仓库根目录，使用项目虚拟环境，串行执行
python android/tests/check_s09_season_json.py
```

脚本仅编译 `MiniJson.java`、`BiliSeasonEpPlan.java`、`BiliSeasonJson.java` 与 `S09SeasonJsonChecks.java`（已确认 `BiliSeasonEpPlan` 与 `MiniJson` 只依赖 JDK，无额外本包依赖）；优先 `JAVA_HOME`，其次 `shutil.which`，回退 `D:/jdk21/bin`；`javac -J-Xmx256m`/`java -Xmx256m` 各 60 秒超时；临时目录位于 `<repo>/.tmp/` 并自动清理；成功输出 `PASS S09 PGC season JSON parsing checks`，测试末尾打印 `PASS <n> S09SeasonJsonChecks`。

本轮未执行该脚本，状态：开发中（代码已写，待主对话串行 JVM 复跑）。
