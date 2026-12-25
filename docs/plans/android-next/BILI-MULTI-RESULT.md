# A11-013 / A11-014 增量结果 · B 站分集多选与筛选隐藏已选保留

2026-12-24 · 本轮仅开发 B 站多选/筛选能力。未提交、推送、签名发布或复制到 `dist/`，未触碰 MuMu、真机个人文件、正式签名或 `RecoveryPlan` 隐私模型（多选功能不序列化任何 URL/标题/流地址到 `SharedPreferences`）。

## 结论

**离线通过 + 模拟注入模拟器 UI 通过**（真实 B 站站点、真实下载成品、Android 15 / ARM64 真机多选仍未验证）。历史基线文件 `docs/plans/android-a12/A12-CHECKS.csv` 按 A18 约定保持原样不改，本轮证据作为增量记录；013/014 状态由「未实现（FUTURE）」推进为「功能已实现，离线 + 模拟注入 UI 验证通过，真实站点与真机候选验收待补」。

## 实装内容与交互规则

1. **纯 Java 选择模型**（[BiliMultiSelect.java](../../../android/src/app/link/mobile/BiliMultiSelect.java)，无 Android/`org.json` 依赖）：
   - 默认 0 勾选，预览当前分集与勾选集合完全独立（点击/切换预览分集不勾选任何分集）。
   - 勾选按 `cid` 去重；`planBatch` 按原分集顺序展开勾选集并去重，单次确认上限 `MAX_BATCH = 50` 集（超出部分不入队，防止误全选几百集打满接口），逐集失败/已存在（`blockStateBlocking`、旧页码 ID 命中）计入跳过数并汇总提示。
2. **ViewModel 接入**（`LinkViewModel.kt`）：
   - `BiliCardState` 新增 `checkedPartCids: Set<Long>`，重解析视频时重置为 `BiliCardState()`（不保留上一个视频的旧 CID）。
   - 新增 `BiliPickerModal.MultiParts`（含 `query`）及 `openBiliMultiPicker` / `toggleBiliMultiPart` / `setBiliMultiVisible` / `setBiliMultiQuery` / `confirmBiliMultiEnqueue`。
   - 批量入队复用既有 `RecoveryPlan.bili(bv, cid, stream.quality, audio != null)`、文件名规则 `DocumentCopy.biliPartFileName` 和 `TransferService.start`：每个勾选的集是**独立任务**，沿用任务卡自身的强停恢复/重解析分集能力，不引入新的队列协议。确认前绝不请求 `playurl` 或启动服务，取消弹窗 0 网络请求 0 入队。
3. **UI 入口与底部操作条**（`GeminiWorkspace.kt` / `DialogsAndSheets.kt` / `MainActivity.kt`）：
   - B 站卡片在原「选择分集」下新增「多选分集」按钮；有已勾选项时显示 `多选分集 · 已勾选 N 集` 与快捷「下载已选 N 集」按钮（不打开弹窗也可按上次勾选直接提交）。
   - 多选底部弹窗包含筛选框（纯数字或 `P数字` 按集号精确匹配，其他按标题包含匹配）、「勾选当前可见 N 集 / 取消可见 / 清空全部」、勾选列表、固定底部汇总与「取消 / 下载全部已选 N 集（含隐藏 M 集）」按钮。底部操作条用 `heightIn(max = 560.dp)` + `imePadding()` + 列表 `weight(1f, fill=false)` 保证弹窗键盘弹出时按钮不跑出屏幕外。
   - 单集 `选择分集` 与 `选择画质` 抽屉原有行为未改。

## 修复的实现期缺陷（本批新代码内解决）

- **勾选框与行容器双触发**：初版外层 `Surface(onClick=...)` 包 `Checkbox(onCheckedChange=...)`，真机点 `P2` 行文本出现勾选翻转两次导致净勾选为 0。改为 Compose 官方推荐 `Row.toggleable(value, onValueChange=...)` + `Checkbox(onCheckedChange=null)`，整行（含文字、空白、勾选框）单次点击只翻转一次；模拟器实点复验通过。
- **底部按钮被挤出可视区**：初版弹窗内容堆叠高度超出屏幕导致「取消」不可见，改固定底部操作布局后复验「取消」可见且点击即关闭。
- **筛选语义修正**：初版标题子串匹配使输入 `2` 会同时命中标题含 2 的其他集；按 LUMA「精准选集」预期改为纯数字/`P数字` 仅匹配集号，复测 `2`、`8`、`60` 各自精确筛出目标集。

## 验证命令与证据

| 验证 | 结果 |
| --- | --- |
| `android/tests/check_bili_selection.py`（`BiliSelectionChecks.java`，纯 JVM `-ea`） | **通过**。覆盖默认 0 勾选、乱序勾选 2/8/60 后按 2/8/60 原序展开、去重、筛选隐藏已选保留与计数文案、隐藏项不受「取消可见」影响、数字/P数字/标题筛选精确性、60 集全选截断为 50 集、注入 resolver 统计仅解析已选 CID 且跳过无效/重复项并正确生成汇总文案 |
| 正式工作树 `./gradlew.bat --offline -PlinkAppId=app.link.mobile.fixture lintDebug assembleDebug offline_check_bili_selection` | **exit 0**（73s，Lint `warningsAsErrors=true` 无新增告警，`check_bili_selection` 已加入 `build.gradle.kts` `offlineJvm` 任务列表） |
| 回归 `run_jvm.py --suite a09`、`test_run_jvm.py`（31 项）、`test_build_policy.py`（8 项） | **全部 exit 0**（a09 参考 237 项断言通过） |
| 模拟注入 UI 实测（专用 AVD `LumaIso30`，API 30，隔离副本仅把 `PublicMedia.API` 指向回环自签模拟接口 `10.0.2.2:18449`，包名 `app.link.mobile.bilisim`） | **all_passed=true**。实测证据 JSON：`.tmp/android-next/BILI-UI/run2/ui-results-final.json` |
| 收尾清理 | 模拟器上 `app.link.mobile.bilisim` 已卸载、AVD 已 `emu kill` 关闭；模拟 HTTPS 服务已停止；未触碰 0 号 MuMu 或任何真机 |

**模拟注入 UI 实测关键记录**（60 集合成元数据，标注为**模拟/离线证据**，不计为真实 B 站站点验收）：
- 卡片刚加载完成时：显示「多选分集」，**不显示**「下载已选」（默认 0 勾选）。
- 依次筛选 `2`、`8`、`60` 并点击对应行：底部摘要依次记录为 `已勾选 2 集 · 其中 1 集被筛选隐藏`（筛选到 8 时）、`已勾选 3 集 · 其中 2 集被筛选隐藏`（筛选到 60 时）。
- 最终只筛选 `8`：列表只出现 `P8  特别篇 终局`（`filter_only_shows_p8=true`），同时底部显示 **`已勾选 3 集 · 其中 2 集被筛选隐藏`**，确认按钮显示 **`下载全部已选 3 集（含隐藏 2 集）`**。
- 点击「取消」：弹窗关闭，`shared_prefs/linkTransfers.xml` 中任务条目数仍为 0（**取消零入队**）。

## 未验证范围与回退边界

- **未验证**：真实 B 站公开多 P 视频的批量入队与下载成品、B 站公开画质/分集解析在 3–5 集连续请求下是否触发站点风控（因此建议日常单次控制在 50 集以内）、Android 15 / ARM64 真机上的多选交互与大批量合并、正式 Release 签名候选中的多选表现。A11-013/014 对应的设备矩阵行在真机/正式包实测前不应标记为真机通过。
- **回退边界**：回退仅需还原本批改动文件（`BiliMultiSelect.java` 与 `check_bili_selection.py`/`BiliSelectionChecks.java` 为新增；`LinkViewModel.kt`、`MainActivity.kt`、`GeminiWorkspace.kt`、`DialogsAndSheets.kt` 与 `build.gradle.kts` 仅恢复多选相关片段），不执行 `git checkout/reset`。若删除新增 APK 多选界面，已创建的每个单集任务仍是普通 B 站任务，不受影响。


---

## 追加增量（第 2 轮）：多选画质独立、范围勾选 `1-3,8` 与入队前确认单

### 实装内容

1. **多选目标画质独立（堵「预览画质漂移」）**：`BiliCardState` 新增独立字段 `multiTargetQuality: Int = 0`（默认 0=自动，各集取自身默认兼容画质），**不再**读取预览流 `streamState.stream.quality`。用户在弹窗内通过「自动 / 1080P / 720P / 480P」`FilterChip` 显式设置批量目标画质；预览切换其它分集（即便该集仅有 32 画质）不会改变已选批量的目标画质。不可用的目标画质按各集实际可用画质回落并在结果提示中显示「其中 N 集按实际可用画质下载」。
2. **范围勾选 `1-3,8`**：`BiliMultiSelect.parseRangeSpec` 支持中英文逗号、空格、`P` 前缀与 `P1-P3` 区间，按真实 `page` 集号（而非列表下标）映射 `cid`；格式非法（空、倒序、非数字、超长区间等）返回 `ok=false` **绝不修改**原已选集合，超出范围集号忽略并在提示中明示个数。
3. **入队前本地确认单**：点击「下载已选 N 集」或弹窗底部下载按钮统一调用 `confirmBiliMultiEnqueue` 打开 `BiliMultiConfirmDialog`（列出 `将下载：P1、P2、P3、P8`、目标画质说明与「点取消不会发起解析或下载」），此阶段**不发 `playurl` 网络请求、不启动下载服务**；点「确认下载」才进入 `executeBiliMultiEnqueue`（内部调用纯 JVM 已测的 `planBatch`）并清空当次勾选，点「取消」直接丢弃确认单。
4. **底部弹窗布局修复（保留代码修复，UI 自动化点击验收未完成）**：发现 `ModalBottomSheet` 默认半展开态导致底部按钮被遮挡，加上 `skipPartiallyExpanded = true`、父容器 `heightIn` 调整为 `fillMaxHeight(0.88f)` + `imePadding()`、列表 `weight(1f)` 紧贴底部操作条。该布局改动已通过 Lint 与 assembleDebug 编译，但在模拟器上的端到端自动点击截图复验未完成。

### 验证与未完成项（如实标注）

- **离线通过**：`check_bili_selection.py`（`BiliSelectionChecks`）全部通过（新增范围解析正反例、非法输入不改原集合、越界提示、画质回落计数、确认标签顺序断言）；正式工作树 `gradlew.bat --offline -PlinkAppId=app.link.mobile.fixture lintDebug assembleDebug offline_check_bili_selection` **exit 0**；`run_jvm.py --suite a09`（237 项）与 `test_build_policy.py`（8 项）**exit 0**。
- **未完成设备/模拟 UI 验收**：本轮新增的确认单弹窗显示、画质独立与范围输入在模拟器上的自动点击脚本多次未命中目标控件（列表滚动未滑至 P9、底部按钮坐标偏移），按用户决定收起模拟器停止追点。**因此这三项新 UI 交互仅有离线单测 + 编译通过证据，尚未取得设备 UI 实测证据**，后续应在真机或模拟器手动点一次确认：① 输 `1-3,8` 点加入勾选→底部立即显示 4 集确认按钮；② 切 720P 画质后去预览一个 480P 分集再回来看确认单仍为指定 720P；③ 确认单点取消后任务页无新增。测试用模拟器与测试包已关闭卸载。
