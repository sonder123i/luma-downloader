# S05 主对话真机与离线证据笔记（2026-12-27 凌晨，供汇总 S05 主报告引用）

> 说明：本文件专门归档主对话完成的 S05 离线复跑与真机实测证据，避免与 Codex S05 worker（04:17 限额恢复后自动续跑）负责的 `ANDROID-ALIGN-S05-20261227.md` 主报告文件写入冲突。汇总 S05 时以本笔记证据与 Codex 补充证据合并定稿。所有真机操作仅由主对话在 RMX2176（Android 12）单线程执行，全部预览/下载均为独立测试，测后手机已 100% 还原（持久 `.name` 任务索引数恢复为 **23**、`Download/Link` 与测试前 **19 个原文件集合完全一致**、用户明日方舟 1.22GB/161.7MB 暂停任务 `.paused=true` 全程未动）。

## 已验证证据清单

1. **分享短链与统一解析（实机通过）**
   - 系统分享 `https://b23.tv/bE4H9KE` 到 Glasmio → 点击「读取分集与画质」→ 成功展开对应视频卡片：标题「盯着也能被偷光？小偷到底是怎么得手的？」、`UP 主：亿点点不一样 · 共 1 集 · 本集 08:38`（对应 `BV12FCMz4EsD`，时长 518s=08:38 精确）。
   - 截图：`.tmp/android-alignment/S05/device-s05-shortlink-b23-parsed.png`。

2. **分享指定分 P `?p=48` 默认项与单集时长（实机通过）**
   - 分享 `https://www.bilibili.com/video/BV1h7pteyEww?p=48` → 卡片显示作品标题《线性代数》教学视频 2.0版（增加了同济版）【宋浩老师】、`UP 主：宋浩老师官方 · 共 94 集`、默认分集行定位到 `P48  后面增加是同济版【线性代数】教材对应视频`；元信息行显示 **`本集 00:19`**（与 B 站 API `pages[p48].duration=19s` 精确一致；本轮为 `Part` 补了 `durationSec` 前曾显示全作品总时长 57:53:26，修复后已真机验证）。
   - 截图：`.tmp/android-alignment/S05/device-s053-p48-loaded.png` 与 `device-s053-part-duration-shown.png`（修复后显示 `本集 00:19`）。

3. **非连续选 3 集全链路：选择集合、轨道规格、落盘时长与保存回执一一对应（实机通过，核心证据）**
   - 多选弹窗在「范围勾选」框输入 `1,48,58`（用 `1,48,58` 英文逗号）→ 点「加入勾选」→ 界面反馈 `已加入 3 集勾选（当前共 3 集）` 与 `已勾选 3 集`、`下载已选 3 集`；选批量画质 `480P`；确认弹窗明确写：
     - `加入 3 集到下载队列？`
     - `将下载：P1、P48、P58`
     - `目标画质：指定画质 480P（不可用集按实际可用画质）`
     - 截图：`.tmp/android-alignment/S05/device-s053-multi-3-selected.png` 与 `device-s053-bili-confirm-dialog.png`。
   - 点「确认下载」后约 **20 秒全部完成**：3 条独立任务全部 `已完成 · Download / Link`，生成 3 个独立文件与 3 个不同 MediaStore `.file` 回执 URI（264/265/266），任务 `.sealed` 均未残留：
     - `...-BV1h7pteyEww-P1-32.mp4`：PC `ffprobe` 实测 `h264 852x480` + `aac`，时长 **200.87s**（B 站 API P1 源时长 201s）
     - `...-BV1h7pteyEww-P48-32.mp4`：实测 `h264 852x480` + `aac`，时长 **18.65s**（API P48 源时长 19s）
     - `...-BV1h7pteyEww-P58-32.mp4`：实测 `h264 852x480` + `aac`，时长 **317.03s**（API P58 源时长 318s）
   - 三集文件名分集号（P1/P48/P58）与规格后缀（32=qn32=480P）与用户所选非连续集合**精确一一对应，不多不少无重复**；时长与源分集吻合证明没有拿错分集。
   - 证据 JSON：`.tmp/android-alignment/S05/s053-device-download-receipts.json`，拉取的 3 个 MP4 在 `.tmp/android-alignment/S05/pulled/`（作为 PC 复核证据保留）。
   - 测后清理：3 条测试记录用卡片级「移除记录」逐个移除（每次核验仅目标 ID 从 prefs 消失），3 个成品文件用 MediaStore `content delete` + `rm -f` 精确删除，最终 `.name` 回到 23、公共目录与测试前 19 文件集合完全一致。

4. **纯预览切集/切画质与预览输出一致性（实机通过，零下载零残留）**
   - 分享 `?p=2` → 默认选中 P2，显示 `本集 27:21`（API P2=1641s=27:21）；点 P3 切集后显示 `本集 28:43`（API P3=1723s=28:43）；切 `流畅 360P` 预览文件名变为 `...-P3-16.mp4`（qn16=360P），切 `清晰 480P` 变为 `...-P3-32.mp4`（qn32=480P），未知大小标「大小待定」；清空草稿后 `.name` 保持 23（0 新任务）。
   - 截图：`.tmp/android-alignment/S06/device-s06-p2-initial.png`、`device-s06-preview-360p.png`、`device-s06-preview-480p.png`；数据 JSON：`.tmp/android-alignment/S06/s06-preview-consistency.json`。

5. **UP 主跨 BV 合集（`ugc_season`）现状（真机实测确认缺口，不标通过）**
   - 样本：投稿 `BV1qm756EEyH` 本身只有 **1 个分 P**（API `videos=1`），但它属于 UP 主合集「学习经验」（API `ugc_season` 合计 **35 个 episodes**）。
   - 真机分享该链接解析后卡片显示：`UP 主：算法小狗啃AI · 共 1 集 · 本集 00:57`（只展开了当前 BV 的 `pages` 单集，**没有展开所属跨 BV 合集的 35 集**）。
   - 原因：`PublicMedia.Video` 只读 `data.getJSONArray("pages")`，未解析 `ugc_season`；且跨 BV 合集每集有不同 BV，而现有 `RecoveryPlan.bili(bv, cid...)` 为单 BV 身份模型，贸然把不同 BV 塞进同一 `Video` 会造成恢复与 Referer 身份错乱，故本轮未冒进硬改核心恢复模型。
   - 截图：`.tmp/android-alignment/S05/device-s05-ugc-single-vs-collection.png`（草稿已清空，队列 `.name` 仍 23）。
   - 建议后续：`Part` 增加独立 `bvid` 字段（默认主 BV，`ugc_season` 分集用各自 episode BV）并让 `RecoveryPlan` 分集项携带各集 `bvid+cid` 后再接 `ugc_season`；链接入口可先接已通过的纯路由模块 `BiliCollectionRoute`（143 项测试通过）。

6. **S05 离线模块与测试（已串行通过）**
   - `BiliSelectionSession` / `S05SelectionChecks`：首轮 `check_s05_selection.py` PASS（待 Codex S05 04:17 续跑补全草稿报告；`BiliSelectionChecks` 原测试 PASS）。
   - 新增纯路由模块 `BiliCollectionRoute`（`android/tests/check_s05_collection_route.py`）：**`PASS 143 S05CollectionRouteChecks`**（覆盖 BV/av 带 p、UP season、collectiondetail、medialist、番剧 ep/ss/md、b23/bili2233 短链识别与安全 host/userinfo/非法端口过滤、`pageParamInvalid` 标记）。
   - 新增入队复核 `BiliEnqueueVerifier`（`check_s05_enqueue.py`）：**`PASS 54 S05EnqueueChecks`**（快照与入队项逐规格核对、权限变化失效、单次票据防双击、回执漏/多/重核对）。
   - 单链接输入批量确认票据 `S01IdentityChecks`（22 项）已在 S01 报告记录通过。
