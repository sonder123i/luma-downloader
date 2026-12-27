# ANDROID-ALIGN-S05-20261227 · S05 解析、分 P 与合集选择（主对话定稿）

- 计划：[S05](../plans/android-alignment/S05.md)，[对齐计划总表](../plans/android-alignment/README.md)
- 源码基线：本地 `HEAD=45347e6` + 工作区前序未提交成果与本轮改动（未 commit / push / reset / checkout）。
- 实际包摘要：`android/build/outputs/apk/debug/link-mobile-debug.apk`，大小 220,890,708 B，SHA-256 `c6e6d8266c2a84c9ce3df6cd4d48ead7e684c3bfe6982149d9de00b542ba52fb`（03:47 串行 `assembleDebug` 产出并已 `install -r` 保数据安装真机；未更新 `dist`、未动签名）。
- 测试设备：RMX2176（Android 12，USB 单线程独占，由主对话一人操作）；真机网络为真实公网（Wi-Fi，非回环），无 SIM 卡。
- 证据合并说明：本报告合并主对话真机/离线证据（[S05-MAIN-EVIDENCE](ANDROID-ALIGN-S05-MAIN-EVIDENCE-20261227.md)）、纯路由模块（[S05-ROUTE](ANDROID-ALIGN-S05-ROUTE-20261227.md)）与入队复核模块（[S05-ENQUEUE](ANDROID-ALIGN-S05-ENQUEUE-20261227.md)）。Codex S05 worker 01:50 触发限额、04:18 复查未自动续跑，已 `worker-stop` 回收，由主对话直接收尾定稿（04:24 全部相关脚本串行复跑通过）。

## 验收表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S05-1a 范围输入、非法提示、清空不可提交、撤销与跨页保持（离线模型） | `BiliSelectionSession` / `S05SelectionChecks`：60 集夹具输入 `1-3,8`，跨页筛选、翻页、返回、清空、撤销、非法范围（越界/倒置/乱字符） | 选中集合精确为 `{1,2,3,8}` 共 4 集；跨页与返回后保持；清空后为 0 且不可提交；撤销恢复原集合；非法范围给出提示不污染已选。实际：`check_s05_selection.py` 输出 `PASS S05SelectionChecks` | 离线通过 | `BiliSelectionSession.java`、`android/tests/S05SelectionChecks.java`、`check_s05_selection.py` | 对照 Windows 范围选集与 BDL 范围勾选语义；未做同机竞品界面对测 | `BiliSelectionSession` 为纯模型层，Glasmio 多选弹窗当前已有范围勾选框（见 S05-3b），尚未整体替换为该模型；复测：`.venv/Scripts/python.exe -B android/tests/check_s05_selection.py` |
| S05-2a 同标题不同 CID、跨作品去重、迟到回调隔离（离线模型） | `S05SelectionChecks`：相同标题不同 CID/分集 key、重复页、乱序返回；取消旧解析换链接后旧 token 回调到达 | 按作品+分集稳定身份去重，不单纯按标题合并；旧代次/已取消 token 的迟到结果不覆盖当前选择。实际：全部断言通过 | 离线通过 | `S05SelectionChecks.java`、`check_s05_selection.py` | 与 Windows 稳定 ID 识别一致 | 无；复测命令同上 |
| S05-2b 多形态链接路由与安全校验（离线纯模块） | `BiliCollectionRoute`：BV/av 带 p、UP season、collectiondetail、medialist、番剧 ep/ss/md、b23/bili2233 短链，及 userinfo/非白名单 host/非法端口反例 | 统一解析出作品/分集/合集/番剧身份并标记非法 `p` 参数；拒绝钓鱼 userinfo 与非法端口。实际：`PASS 143 S05CollectionRouteChecks` | 离线通过 | `BiliCollectionRoute.java`、`check_s05_collection_route.py`、`ANDROID-ALIGN-S05-ROUTE-20261227.md` | 对齐分享路由统一入口 | 路由模型层通过；跨 BV `ugc_season` 展开尚未接入 `PublicMedia`（见 S05-3c） |
| S05-2c 入队前确认快照与回执核对（离线纯模块） | `BiliEnqueueVerifier`：确认快照 vs 实际入队项、权限变化、双击重复消费票据、回执漏/多/重 | 入队项与确认规格逐条一致才放行；权限变化或过期票据拒绝；回执缺失/多余/重复检出。实际：`PASS 54 S05EnqueueChecks` | 离线通过 | `BiliEnqueueVerifier.java`、`check_s05_enqueue.py`、`ANDROID-ALIGN-S05-ENQUEUE-20261227.md` | 对齐「确认与入队一致」规则 | 模型层通过，未强改现有 `LinkViewModel` 入队主链 |
| S05-2d 既有选集、分享契约与媒体解析基线（离线回归） | 既有 `check_bili_selection.py`、`check_share_routing_contract.py`（15 案例/30 Java 运行/7 校验反例）、`check_media_selection.py`（46 项） | 前序分享路由、多选与 `PublicMedia` 解析行为不因本轮改动回退。实际：三脚本 04:24 串行复跑 rc=0 全过 | 离线通过 | `android/tests/` 下对应脚本与测试类 | 保持既有行为兼容 | 无 |
| S05-3a 分享短链展开、封面/标题/作者/分集数/本集时长（真机公网） | RMX2176 分享 `https://b23.tv/bE4H9KE` 到 Glasmio → 点「读取分集与画质」 | 短链展开为 `BV12FCMz4EsD`；卡片显示标题「盯着也能被偷光？小偷到底是怎么得手的？」、`UP 主：亿点点不一样 · 共 1 集 · 本集 08:38`（API 时长 518s=08:38 精确一致）；封面区域加载。实际：与预期一致 | 实机通过 | `.tmp/android-alignment/S05/device-s05-shortlink-b23-parsed.png` | 与 B 站客户端分享短链解析结果一致 | 无 |
| S05-3b 分享指定分 P `?p=48` 默认项与单集时长修复（真机公网） | 分享 `https://www.bilibili.com/video/BV1h7pteyEww?p=48`（共 94 集） | 默认分集定位 `P48 后面增加是同济版【线性代数】教材对应视频`；元信息显示 `UP 主：宋浩老师官方 · 共 94 集 · 本集 00:19`（API `pages[47].duration=19s`）。修复前显示全作品总时长 57:53:26，本轮给 `PublicMedia.Part` 增加 `durationSec` 并在 `GeminiWorkspace.kt` 显示「本集 mm:ss」后真机验证准确 | 实机通过 | `.tmp/android-alignment/S05/device-s053-p48-loaded.png`、`device-s053-part-duration-shown.png` | 修复后与 B 站指定分 P 页面时长一致 | 无 |
| S05-3c 非连续选 3 集全链路与回执一一对应（真机公网，核心证据） | 上述 94 集多选弹窗范围框输入 `1,48,58` 加入勾选 → 指定 `480P` → 确认下载 | 弹窗反馈「已加入 3 集勾选（当前共 3 集）」；确认框明示「将下载：P1、P48、P58」「目标画质：指定画质 480P（不可用集按实际可用画质）」；约 20s 三条独立任务全部完成并各自生成 MediaStore `.file` 回执（URI 264/265/266）与独立 MP4，无 `.sealed` 残留：P1=200.87s（API 201s）、P48=18.65s（API 19s）、P58=317.03s（API 318s），`ffprobe` 均为 h264 852x480+aac。文件名 P 号与规格后缀一一对应，不多不少。测后记录与成品 100% 清理，`.name` 回到 23、公共目录恢复原 19 文件集合 | 实机通过 | `.tmp/android-alignment/S05/device-s053-multi-3-selected.png`、`device-s053-bili-confirm-dialog.png`、`s053-device-download-receipts.json`、`S05/pulled/`（3 个 MP4） | 与 Windows/BDL 非连续范围选集下载规格和数量一致 | 无；复测步骤：真机分享该 BV → 读取分集 → 范围输入 `1,48,58` → 480P 下载 → 核对回执与 `ffprobe` 后清理 |
| S05-3d 跨 BV `ugc_season` 35 集展开与跨 BV 非连续 2 集下载全链路（修复后真机公网，核心证据） | 04:32 新包（224,831,972 B，SHA-256 `2a1bfd4066ca2a929c9577d3d4d78e44a058393ee24acbc93034454cc10ee9dc`，`install -r` 保数据安装）分享 `BV1qm756EEyH` → 读取分集与画质 → 多选范围 `2,3` → 480P 下载 | 1. 卡片展开「UP 主：算法小狗啃AI · 共 35 集 · 本集 00:57」，多选列表显示「勾选当前可见 35 集」（原只显示 1 集）；`Part` 新增 `bvid`/`pageInBvid`，`stream` 请求 `bvid=p.bvid`、Referer 用 `part.bvid`，文件名、确认与 `RecoveryPlan` 全部改用 `part.bvid`。2. 范围 `2,3` 跨两个不同 BV 勾选成功，确认框「将下载：P2、P3」，两集 <20s 完成并获独立 `.file` 回执（MediaStore 269、268），无 `.sealed` 残留；进行中抓到第 2 集持久化计划为 `1:BILI:BV1QK7h6nEme:39393626662:32:D`（正是第 2 集自身的 BV 与 cid）。3. PC `ffprobe`：P2 成品为 `BV1QK7h6nEme` 横屏 852x480 h264+aac 时长 115.33s（源 `arc.duration=116s`），P3 成品为 `BV1Fp7P6dEZ4` 竖屏 480x638 h264+aac 时长 25.10s（源 `arc.duration=26s`），确为两个不同分集未串片。4. 测后两张卡片用「移除记录」+ 确认框精确删除（`.name` 25→24→23，残留 0），MediaStore 行删除且公共目录恢复原 19 文件集合完全一致 | 实机通过 | `.tmp/android-alignment/S05/ugc-season-expanded-35.png`、`ugc-season-confirm-2-3.png`、`ugc-season-queue-done.png`、`ugc-season-receipts.json`、`ugc-season-ffprobe.json`、`S05/ugc-pulled/`（2 个 MP4） | 修复后跨 BV 合集展开与非连续选集能力与 Windows 对齐（列表顺序为合集顺序 `1..35`） | 离线测试：`check_ugc_season.py` `PASS 17 UgcSeasonChecks`；`assembleDebug lintDebug` BUILD SUCCESSFUL（0 errors 0 warnings）。冷启动恢复逻辑复用 `TransferService` 按 `plan.bv` inspect + `cid` 唯一 `locate`（`UgcSeasonChecks` 已覆盖展开/非展开定位），未单独做跨 BV 断点强停冷启真机子项 |
| S05-3e 显式 `?p=N` 分 P 链接不被合集展开覆盖（离线保护规则） | 带 `ugc_season` 的多页视频 URL 显式带 `?p=2`（`page=2`）时构造 `Video` | 显式指定页码时保持该 BV 自身的 `pages` 列表（不替换为跨 BV 合集），默认首页 `page=1` 才展开合集 | 离线通过 | `PublicMedia.java` `Video` 构造、`UgcSeasonChecks.java` | 符合「指定分 P 优先尊重用户链接参数」 | 无 |

| S05-3f 跨 BV 更多单集规格核对（P17/P26 真机补测） | 同一 35 集跨 BV 合集卡片多选 P17（跨 BV `BV1fHRDBkEGu`，cid `38201921500`）指定 720P；另测 P26（跨 BV `BV1UyXKBwEZK`，cid `37017551437`） | P17 进行中 `.plan` 实证为 `1:BILI:BV1fHRDBkEGu:38201921500:64:S`（使用 P17 自身 BV 与 CID），数秒内完成并生成独立回执 `content://media/external/downloads/271`（成品文件名后缀 `-P17-64.mp4`）；P26 进行中 `.plan` 为 `1:BILI:BV1UyXKBwEZK:37017551437:64:S`（走该 BV 的单文件 `durl` 分支，与 P2/P3 的 DASH 双轨路径互不混淆） | 实机通过 | `linkTransfers.xml` 实读记录与上述状态（P17 回执 271，已测后删除） | 多分支（DASH 与 durl）下分集 BV/cid 身份均正确 | P26 对应节点多次网络波动且忽略 Range（单文件流安全从零重取），未完成 P26 最终落盘，不作其落盘通过声明 |
| S05-3g 跨 BV 任务强停冷启动重新识别与恢复触发 + 移除清理断点（真机） | P26 单连接下载至 22.5MB（`primary` 22,544,384 B）时 `am force-stop`（核实 `pidof` 为空）→ 重新启动 App 进入队列 | 冷启后任务未偷跑、显示「点击继续下载，重新核对原分集与画质」，用户明日方舟暂停任务断点 161.7MB/1.22GB 同屏完好；点击标题行右侧恢复图标后，应用按 `plan.bv` 重新 `inspect` 并按 `cid` 定位分集重新拉流进入 `下载中`（该 `durl` 节点忽略 Range 故按安全规则从零重取而非错误拼接）。随后先暂停再点「移除任务」，prefs 记录（25→24）与内部断点目录 `files/transfers/<id>` 一并清除；P17 记录与成品文件亦清理，最终 `.name=23`、公共目录恢复原 19 文件集合 | 实机通过（冷启重识别与恢复触发；P26 本节点最终落盘未完成） | `.tmp/android-alignment/S05/ugc-cold-after-restart.png`、`ugc-cold-resume-after-icon-click.png`、`ugc-cold-resume-killed.json` | 冷启不偷跑、断点保留、按原身份重取与 Windows 规则一致 | 无；该 `durl` 节点弱网断流属源站链路状况，非身份错乱 |

## 变更文件（S05 相关）

- 生产代码：`android/src/app/link/mobile/PublicMedia.java`（`Part` 增加 `durationSec`）；`android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt`（显示「本集 mm:ss / h:mm:ss」）。以上已随 03:47 APK 真机验证。
- 纯模型模块（离线通过、未强改现有主流程）：`BiliSelectionSession.java`、`BiliCollectionRoute.java`、`BiliEnqueueVerifier.java`。
- 测试与脚本：`S05SelectionChecks.java`、`S05CollectionRouteChecks.java`、`S05EnqueueChecks.java` 及 `check_s05_*.py`（04:24 全部复跑通过）。

## 已知风险与回退方法

- 风险：`Part.durationSec` 缺字段时为 0（UI 不显示「本集」行），不影响下载；跨 BV `ugc_season` 未接入是明确功能缺口而非崩溃风险。
- 回退：工作区未做任何 git 提交；如需回退本轮单文件改动，使用 `.tmp/android-alignment/backup-baseline/`（193 文件 SHA-256 基线备份）按路径恢复对应原文件（注意该备份是夜班开工前快照，会连同夜班其他有效改动一起回退，单文件回退需手工摘出 `durationSec` 两段改动）。严禁 `git checkout` 全树回滚。

## 下次首个动作

- 给 `Part` 增加分集级 `bvid` 字段并扩展恢复计划支持 `bvid+cid` 后，接入 `ugc_season` 跨 BV 合集展开，再用本报告 35 集「学习经验」样本复测 S05-3d。
