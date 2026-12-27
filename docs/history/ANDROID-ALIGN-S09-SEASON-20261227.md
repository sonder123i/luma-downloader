# Android 对齐计划 S09 · 番剧/PGC 剧集元数据与稳定选集模型

- 日期：2026-12-27
- 源码基线：`E:\link` 当日工作树；本轮**只新建 4 个文件，未修改任何现有文件，未触碰任何 `BiliFeed*` 文件，未运行 JVM/真机测试、未执行网络请求或 git 写操作、未构建 APK**。
- 本地状态：开发中（代码已写，待主对话串行 JVM 复跑）。
- 说明：`BiliSeasonEpPlan` 是完全自包含的纯 JDK 值对象与会话模型，不引用其他 `Bili*` 模块、`android.*` 或 `org.json.*`。本模块只做番剧 PGC 的稳定选集/计划，不涉及普通动态/图集/作者投稿分页列表（该部分由并行 worker 的 `BiliFeedPlan` 负责，本报告未读写其源码）。

## 新增文件

| 文件 | 作用 |
|---|---|
| `android/src/app/link/mobile/BiliSeasonEpPlan.java` | `Kind`、`Ep`、`DownloadItem`、`sortCanonical` 与线程安全 `SeasonSelection` |
| `android/tests/S09SeasonEpChecks.java` | 离线断言：排序/去重、跨季忽略、范围选话、受限剔除、撤销、令牌防迟到与非法输入 |
| `android/tests/check_s09_season_ep.py` | 串行 `javac -J-Xmx256m`/`java -Xmx256m`，各 60 秒超时，`.tmp/` 临时目录自动清理 |
| `docs/history/ANDROID-ALIGN-S09-SEASON-20261227.md` | 本独立报告（未修改既有 `ANDROID-ALIGN-S09-20261227.md`） |

## 公开 API 签名（`package app.link.mobile`）

```java
public final class BiliSeasonEpPlan {
    public enum Kind { MAIN, SP, OTHER, PREVIEW }

    public static final class Ep {
        public final long seasonId;       // > 0
        public final long epId;           // > 0，番剧单集稳定 ep_id
        public final long cid;            // > 0，当前实际下载分流的 cid
        public final String title;        // 必填，如 "1"/"12"/"SP"/"先导片"
        public final String longTitle;    // 可空展示副标题
        public final String badge;        // 可空，"会员"/"限免"/"独家" 等
        public final int episodeNo;       // MAIN 为 1..N；非正片建议 0 或负数
        public final Kind kind;
        public final boolean restricted;  // 会员/地区/需登录等当前不可下
        public final String restrictionCode; // 可空，"needVip"/"needLogin" 等

        public Ep(long seasonId, long epId, long cid, String title, String longTitle,
                  String badge, int episodeNo, Kind kind, boolean restricted,
                  String restrictionCode);
        public Ep(long seasonId, long epId, long cid, String title, String longTitle,
                  String badge, int episodeNo, Kind kind, boolean restricted);
        // 访问器：seasonId()/epId()/cid()/title()/longTitle()/badge()/episodeNo()/
        // kind()/restricted()/restrictionCode()/needsVip()/needsLogin()
        public String stableKey();         // seasonId + ":" + epId
        public String downloadIdentity();  // seasonId + ":" + epId + ":" + cid
    }

    public static final class DownloadItem {
        public final long epId;
        public final long cid;
        public final long seasonId;
        public final String stableKey;
        public final String downloadIdentity;
        // 访问器：epId()/cid()/seasonId()/stableKey()/downloadIdentity()
    }

    public static List<Ep> sortCanonical(List<Ep> eps);

    public static final class SeasonSelection {
        public SeasonSelection(long seasonId); // seasonId > 0

        public long seasonId();
        public synchronized long beginRequest();
        public synchronized boolean applyPage(long token, List<Ep> page, long pageSeasonId);
        public synchronized List<Ep> episodes();
        public synchronized int size();
        public synchronized boolean isSelectable(long epId);
        public synchronized boolean isSelected(long epId);
        public synchronized boolean setSelected(long epId, boolean checked);
        public synchronized boolean selectRangeByCanonicalPosition(String rangeSpec,
                                                                   StringBuilder errorOut);
        public synchronized void clear();
        public synchronized boolean undo();
        public synchronized boolean canSubmit();
        public synchronized Set<Long> selectedEpIds();
        public synchronized List<DownloadItem> toDownloadPlan();
        public synchronized int ignoredForeignCount();
        public synchronized int removedRestrictedCount();
        public synchronized int undoDepth();
    }
}
```

## 与普通投稿/UGC 选集的身份差异

| 维度 | 番剧/PGC（本模型） | 普通投稿/UGC（对照） |
|---|---|---|
| 稳定作品/分集身份 | `seasonId`（季/番剧）+ `epId`（单集 `ep_id`）；`stableKey = seasonId:epId` | 通常以 `bvid` + `cid`/分 P 页号定位，由 `PublicMedia.Video/Part` 与 `BiliFeedPlan` 处理 |
| 标题/集号 | `title`/`longTitle`/`badge` 仅展示；重命名或重排不影响 `epId` 身份 | 标题同样不可作 key |
| cid 角色 | `cid` 是当前实际视频分流，番剧重剪辑/换源可能变化；不单独作为集身份 | `cid` 是分 P 下载目标 |
| 下载三元组 | `downloadIdentity = seasonId:epId:cid`，绑定稳定集身份与本次分流；`toDownloadPlan` 用当前 `epId` 绑定的 `cid` | 通常 `bvid:cid`/分 P 与当前 playurl |
| 季/集混入 | 会话绑定单一 `seasonId`，异季条目忽略并计数；跨季同 `epId` 不合并 | 无 seasonId 维度 |
| 权限/受限 | `restricted` / `needVip` / `needLogin` 独立于 UGC 公开可见性 | 公开投稿通常无会员独占集概念 |

`MAIN` 正片的 `episodeNo` 约定为 `1..N`（构造时校验 `>0`）；`SP`/`OTHER`/`PREVIEW` 建议使用 `0` 或负数，排序与范围选择均不把非正片算入话数。

## 规范排序与去重规则

- 分组顺序固定：`MAIN` → `SP` → `OTHER` → `PREVIEW`。
- `MAIN` 组内按 `episodeNo` 升序，再按 `epId` 升序；非正片组内按 `epId` 升序；跨季同 `epId` 用 `seasonId` 升序打破平局。排序完全由字段决定，不依赖输入到达顺序。
- 去重键为 `stableKey = seasonId:epId`，因此不同 `seasonId` 的同 `epId` 不会被误合并。
- 同 `seasonId:epId` 出现多条（例如跨页重复、不同源 cid）时固定保留规则：
  1. `restricted=false` 优先于 `restricted=true`；
  2. 两者限制状态相同时，`cid` 较大的优先（视为较新源）；
  3. 仍相同则按 `kind` 分组、`episodeNo`、标题/副标题/badge/原因码的确定性字典序决定，保证正序页与倒序页合并结果一致。
- `SeasonSelection.applyPage` 对**相同 cid** 的同一 `epId` 视为权限/元数据刷新（后到页更新该条状态）；对**不同 cid** 的重复行沿用上面的「非受限优先、cid 较大」规则，因此乱序分页结果收敛到同一列表。`sortCanonical` 始终应用完整去重规则。

## 选集、范围与受限边界

- `SeasonSelection` 绑定单个 `seasonId`；`applyPage(token, page, pageSeasonId)` 仅在 `token` 等于当前请求代次、`pageSeasonId == seasonId` 时生效，且页内 `seasonId` 不等于会话季的条目会被忽略并累计 `ignoredForeignCount`。旧 token 或错误季页返回 `false` 且不改变任何状态（包括计数）。
- `beginRequest()` 分配进程内唯一递增令牌，避免换季后新建 `SeasonSelection` 的令牌与旧季令牌数值碰撞，旧请求无法写入新季。
- 勾选只接受稳定 `epId`：`setSelected` 对不存在/受限集返回 `false`；`selectedEpIds()` 只返回当前存在且非受限的选中集；空选择 `canSubmit() == false`。
- **受限边界**：
  - `restricted=true`，或 `restrictionCode` 为 `needVip`/`needLogin`（大小写不敏感）均视为受限（`Ep.restricted` 字段及 `needsVip()/needsLogin()` 可查）；`isSelectable` 返回 `false`，不可通过点击或范围进入选中集。
  - 同 `epId`/同 `cid` 的刷新把非受限变为受限时，自动从选中集移除并累计 `removedRestrictedCount`；`toDownloadPlan()` 始终过滤受限项；`undo()` 恢复快照时也过滤当前受限项，避免权限失效后又被撤销恢复。
  - `badge`（如「会员」「限免」「独家」）只作展示标签，权限判定以 `restricted`/`restrictionCode` 为准。
- **范围表达式**：`selectRangeByCanonicalPosition("1-3,8", errorOut)` 中数字仅匹配 `kind==MAIN` 的 `episodeNo`（非正片不占话数）；支持逗号分隔单项/区间、首尾空格和 `a-b` 形式；整个表达式原子校验，语法错误、倒置、缺失/超出正片集数都会把中文原因写入 `errorOut` 并保持原选择不变，不静默忽略非法部分。合法范围会以范围内的可用 MAIN 集替换当前选中集（受限 MAIN 集跳过）；空范围或 null 报错。
- **撤销**：`setSelected` 状态变化、`clear()`（非空时）、合法的范围替换在变更前压入选中快照，快照栈最多 20 步；`undo()` 返回是否成功恢复上一选中集；`clear()` 清空后 `canSubmit=false`，不自动补首项。
- **下载计划**：`toDownloadPlan()` 按 `sortCanonical` 顺序输出不可变 `DownloadItem` 列表，只包含当前选中且非受限的集；每项携带当前 `epId` 绑定的最新 `cid`（同 `epId` 源刷新后使用新 cid）以及 `stableKey`/`downloadIdentity`，不会错下旧 cid。

## 测试与命令

`S09SeasonEpChecks` 覆盖：混合 MAIN/SP/OTHER/PREVIEW 排序（正片按话数、分组顺序固定）、`1-3` 只选 MAIN 第 1–3 集不包含 SP/先导、非连续 `1,3,5` 的 `epId/cid` 对照、空选择不可提交、清空/删除后撤销、范围非法/倒序/超界/部分非法全拒绝且不改选集、跨季同 `epId` 不合并与页内异季忽略计数、乱序重复页（较大 cid 与非受限优先）结果一致、乱序合并后下载 cid 一致、同 cid 刷新变受限自动剔除计数与恢复后不自动重选、`needVip`/`needLogin` 不可选、旧季/旧 token 拒绝写入不改变状态、撤销栈上限、字段/身份/非法构造校验。

```bash
# 在仓库根目录，使用项目虚拟环境，串行执行
python android/tests/check_s09_season_ep.py
```

脚本仅编译 `BiliSeasonEpPlan.java` 与 `S09SeasonEpChecks.java`；优先 `JAVA_HOME`，其次 `shutil.which`，回退 `D:/jdk21/bin`；`javac -J-Xmx256m`/`java -Xmx256m` 各 60 秒超时；临时目录位于 `<repo>/.tmp/` 并自动清理；成功输出 `PASS S09 PGC season episode selection checks`，测试末尾打印 `PASS <n> S09SeasonEpChecks`。

本轮未执行该脚本，状态：开发中（代码已写，待主对话串行 JVM 复跑）。

## 接入 `PublicMedia` 番剧 season 接口的建议（只读核对，未修改）

核对 `android/src/app/link/mobile/PublicMedia.java` 当前仅实现普通投稿页解析：

- `PublicMedia.inspect(...)`（约 130–139 行）从视频详情页/BV 号请求 `web-interface/view`，`PublicMedia.Video`（约 103–129 行）只有 `bv/title/author/coverUrl/durationSec` 和 `List<Part> parts`（`Part` 只有 `number/cid/title`，约 93–102 行）。
- `PublicMedia.Stream`（约 140–214 行）按普通投稿 `accept_quality`/`dash.video`/`dash.audio` 解析画质与音轨；代码中**没有** `season`/`pgc`/`ep_id`/`season_id` 相关字段或方法，也没有番剧 `pgc/view/web/season` 类型入口。
- 因此本模型暂时只能由主对话新增 PGC 解析层（或在 `PublicMedia` 旁新增独立 resolver，不修改本纯模型）接入。

建议接法：

1. **PGC 元数据映射**：新增只读番剧季解析后，将每个 PGC 单集映射为 `BiliSeasonEpPlan.Ep`：`seasonId` 取番剧 `season_id`，`epId` 取单集稳定 `ep_id`，`cid` 取该集当前视频 `cid`；`title` 取原始集数标签/短标题，`longTitle` 取 `long_title`/展示副标题，`badge` 取 `badge`/显示标签；正片按话数填写 `episodeNo`（1..N，`kind=MAIN`），SP/特典/先导/片花按原始标签或接口类型归为 `SP/OTHER/PREVIEW` 且 `episodeNo=0`；`restricted` 由 `need_vip`/`need_login`/地区或权限字段决定并写入 `restrictionCode="needVip"/"needLogin"` 等。标题仅展示，绝不作为 ep 键。
2. **分页加载与防串季**：为当前番剧创建 `SeasonSelection(seasonId)`；切换番剧/重新加载时新建会话或调用 `beginRequest()` 取唯一 token，再异步拉取 season 分页；回调统一走 `selection.applyPage(token, pageEps, pageSeasonId)`；旧季/旧请求返回 `false` 自动丢弃，页内混入的异季条目会被计数忽略。UI 列表使用 `selection.episodes()` 的规范顺序；每项 `stableKey()` 用于稳定列表 key，不按标题/序号当 key。
3. **范围选话与受限 UI**：话数输入框调用 `selectRangeByCanonicalPosition(spec, errorBuilder)`，仅按 MAIN `episodeNo` 解释，SP/预告不占话数；失败时展示 `errorBuilder` 中文提示且保留原选择。受限集通过 `isSelectable(epId)` 置灰（显示 `badge`/`needVip`/`needLogin` 提示），禁止 `setSelected`；刷新页检测到同 cid 变受限时 `removedRestrictedCount` 增加，UI 可提示自动取消选择。
4. **下载提交**：提交按钮依据 `canSubmit()`；用 `toDownloadPlan()` 得到按规范顺序的 `DownloadItem`（`epId/cid/seasonId/stableKey/downloadIdentity`），逐项按 `epId` 重新解析或使用当前绑定的 `cid` 获取 PGC playurl 流；任务 id/恢复计划可使用 `downloadIdentity` 或 `stableKey` 摘要（避免用标题），与 `TrackResumeLedger`/`BiliDashPairPlan` 连接时以 `seasonId:epId:cid` 作为轨道身份并随 cid 刷新更新，不把旧 cid 当新集。番剧 PGC playurl 与普通 `PublicMedia.Part` 参数不同（通常需要 `ep_id`/`cid`/`season_id`），建议在独立 PGC resolver 中实现，不复用/污染普通投稿解析分支。
5. 下载完成后仍按现有 `TransferService`/成品发布流程保存；本轮不修改 `PublicMedia.java`、`TransferService.java`、`BiliFeedPlan.java` 或其他现有文件。

本报告未写入任何真实账号、令牌、私密链接或用户数据；S09 真机/网络验收仍未开始。
