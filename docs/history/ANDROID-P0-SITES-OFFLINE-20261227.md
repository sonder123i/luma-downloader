# 安卓 P0 离线稳定性与 B 站/国内三站能力补齐（2026-12-27）

基线为 `HEAD` `45347e6` 加当前工作树未提交改动。本轮按用户明确要求只做离线开发与验证，未运行 `adb`、未安装 APK、未锁屏、未断开手机 Wi-Fi、未读取账号或 Cookie，未 commit/push，未修改签名，未更新 `dist`。

## 后续复核更正

该版本的解析器测试未覆盖界面入口。复核发现 Glasmio 未透传三个卡片状态，短链的 BILI 入口未调用列表分流，批量任务也未登记到取消表。下文关于这些链路已接通的描述以[后续修复记录](ANDROID-CARD-BATCH-20261227.md)为准。逐图差量账本当时仅通过算法测试，快手图集支持图片与背景音乐。断网测试使用本机回环模拟。

## 候选包

- 路径：`android/build/outputs/apk/debug/link-mobile-debug.apk`
- SHA-256：`daeebb9a2692998aea9c205f99fc57b0f2c51e4814ddbf6029bc1a200e35f28c`
- 构建：项目虚拟环境经 `run_serial.py --build` 串行执行 `assembleDebug lintDebug`，`BUILD SUCCESSFUL`，Kotlin 0 warning，Lint 0 error / 0 warning / 1 hint（基线过滤 6 项旧错误）。

## 本轮修复的 P0 稳定性根因

1. **同一链接重复建任务**：`GeneralDownloadManager.create` 原先去重条件误用 `old.needsLink()`，导致活跃任务被重复创建。现改为排除 `ST_DONE` 与已发布任务，活跃任务幂等返回原 ID，paused/failed/needsLink 复用原 ID，`importBatch` 按 `dedupKey` / `sourceHash` 去重。
2. **B 站图片下载链路放行不一致**：
   - `Sources.trustedBiliImage(URI)` 精确放行 HTTPS 默认端口 `hdslb.com` / `*.hdslb.com` 的图片路径（剥离 `@` 处理后缀再验扩展名），`TransferService` 的 `openConnection` 与 `fetch` 已同步放行，解决封面/图集解析成功却在下载层被拒的问题。
   - 复核发现 `BiliImageListPlan` / `BiliOpusParser` 接受 `.bmp`、`.avif` 而 `trustedBiliImage` 漏放，已对齐为 `jpe?g|png|webp|gif|bmp|avif` 并补测试。
   - 核对国内三站后确认 `CnMediaGuard` 与 `Sources.trustedCnCdn` 的 CDN 域名集合一致，无同类误拒。
3. **B 站短链分流误判与回退失效**：`BiliListParser.expandShortLink` 只接受合集/列表终点且 HTML 兜底可能抓到页面内的 UP 主主页链接。新增 `expandShortUrl` 只跟随白名单 3xx 跳转并返回真实最终 URL，列表卡据此精确分流到列表卡、图文卡或单视频卡，非列表终点不再抛错或误抓作者链接。
4. **B 站 WBI 签名与镜像兜底**：
   - `BiliListParser.mixinKey` 64 位置换后补 `.substring(0, 32)` 截断（此前漏截断会导致 UP 主投稿接口 WBI 签名校验失败）。
   - `BiliOpusParser` 主图补齐 `i0/i1/i2.hdslb.com` 镜像候选，视频动态 BV 查找白名单补 `"modules"`，修复视频动态识别失败。
5. **番剧 PGC 误下试看与解析异常**：`PublicMedia.pgcVideoInfo` 统一三种响应包装并严格拒绝大会员（含 `raw.data.code=-10403`）、`AreaLimitPanel` 地区封锁、`PLAY_PREVIEW`/`play_video_type="preview"` 试看与无轨道响应。改用 `optJSONArray` 并捕获 `org.json.JSONException`，避免 Android 受检异常漏编译。新增 `RecoveryPlan.Kind.PGC`、URL 过期重解析、手动恢复与轨道身份隔离。
6. **取消与批量上限**：`cancelBiliList` 同时复位 `batchBusy` 并取消批量入队任务；B 站列表单批最多 100 项的限制同时覆盖手动逐项勾选与全选按钮，避免与批量解析上限不一致。

## 站点能力补齐与 UI 接线

- **路由与卡片**：`LinkPlanner.Kind` 新增 `BILI_LIST`、`BILI_OPUS`，抖音合集/短剧路径归入 `CN_MEDIA`（`source="douyin"`）。`GeminiWorkspace` 与新增 `SiteCollectionSections.kt` 提供 `CnSeriesSection`、`BiliListSection`、`BiliOpusSection` 三种交互卡片，`MainActivity` 与 `GlasmioPreviewApp` 回调已接通。
- **B 站列表与番剧**：
  - `BiliListParser` 支持合集、系列、收藏夹（拒私密/失效项过滤）、UP 主投稿（WBI 签名，默认上限 300 条，跳过嵌套合集卡片）、番剧 `ep/ss/md`（只收正片并跳过预告/PV/特典）和短链。
  - 分页严格核对总数、每页条数、页码与 BV/AV 身份一致性；列表默认勾选前 50 项、单批上限 100 项，可选目标画质与仅 Wi-Fi。
  - 普通 BV 批量入队复用 `PublicMedia.inspectForRecovery` + `RecoveryPlan.bili`（间隔 350ms），番剧走 `PublicMedia.pgcStream` + `RecoveryPlan.pgc`（间隔 250ms），入队前经过既有去重/回执拦截。
- **B 站动态与专栏图文**：
  - `BiliOpusParser` 支持 `/opus/`、`/dynamic/`、`/read/cv`、`t.bilibili.com/<id>`，先解析 `__INITIAL_STATE__`，失败后回退 `opus/detail` 与 `detail` API，拒绝私密/身份不符/超 50 张，区分视频动态 BV 与纯文字。
  - 支持原图预览勾选、镜像候选下载、图片魔数校验，以及勾选「同时下载实况视频（MP4）」（走 `webMp4` 公网地址校验与 `video/` 文件头校验）。文件名复用 `BiliImageListPlan.fileNames`。
- **抖音合集与短剧选集 + 三站增量**：
  - `CnSeriesParser` 支持抖音 `mix/collection/playlet/detail/series` 本地链接与 `v.douyin.com` 短链（短链落到单作品自动回退单作品卡），解析 `RENDER_DATA`（保留 `+`）/`__NEXT_DATA__`/`_ROUTER_DATA`，过滤付费、锁定、私密、删除和跨合集项。
  - 交互为两阶段：先勾选分集（每批最多解析 20 集）逐集 `CnMediaParser.resolve`，再在每集内勾选具体图片/视频/实况/音频后入队，文件名带 `C001-` 序号前缀，恢复计划复用 `RecoveryPlan.cn`（支持地址过期自动重解析）。
  - `CnIncrementalPlan` 支持逐图路径指纹差量：前缀换图只补差异索引，远端减图保守整作品重下，向后兼容旧账本。
- **小红书与快手**：本轮核对确认两站的单作品视频/图集/实况/音频解析、按类型选择、签名过期重解析和逐图增量主链已在 `CnMediaParser` / `CnMediaModels` / `RecoveryPlan` 中就位并通过契约测试，本轮未新增两站的作者主页批量列表能力。

## 离线验证证据（均经 `run_serial.py` 串行执行）

- 构建：`assembleDebug lintDebug` 通过，最终日志 `.tmp/android-alignment/logs/20261227-122014-android-p0-sites-final.log`。
- 全量 JVM / 契约套件：`android/tests/` 下 72 个可独立运行的 `check_*.py` **72/72 PASS**（仅排除需位置参数的 `check_mux.py`），汇总在 `.tmp/android-alignment/candidate-checks/summary.json`。
  - 包含 `check_general_manager`、`check_s01_general`（47 项）、`check_s02_general_policy`（20 项）、`check_s02_offline60`（真实 60 秒断网、8 次采样零写入、手停零请求、非零 Range 接回，64.0s PASS）、`check_recovery`、`check_publication`、`check_media_selection`（图片白名单与 `trustedBiliImage`）、`check_site_routes`（260 项）、`check_s01_identity`、`check_a09`（6 套全过）、`check_bili_list_parser`（新增短链落点 URL 测试）、`check_bili_opus_parser`（40 项）、`check_bili_pgc_plan`（新增内层错误码断言）、`check_cn_series`（44 项）、`check_s12_increment`（148 项）、`check_cn_media_prod`（本机回环 119 项）等。
- Python `unittest`：`test_build_policy`（8 项）、`test_run_jvm`（31 项）、`test_android_jvm_workflow`（4 项）、`test_cn_media_contract`（2 项）共 **45 项 OK**。
- 检查脚本：`scripts/scan_leaks.py` **0 issues**；`scripts/workspace_audit.ps1` **299 文档 0 issues**。

## 与 Windows / 对标项目的当前差距口径

- 对标状态仍为「未取证」。没有同机、同链接、同账号与竞品（v2.7.0 / 固定提交 `fb5fca2`）或 Windows 实机同条件对测证据，离线夹具通过不代表线上成功率或持平。

## 未验证范围与已知边界

1. **真机全部未验**：用户选择「本轮仅做离线验证，暂不动手机」，因此 30 分钟锁屏、真实 Wi-Fi 断开与恢复、蜂窝网络切换、新卡片真机界面布局/点击/预览和真实成品落盘均未实测。上一轮的 `ab80db...` 装机包与旧 SHA-256 记录均属于历史构建，与本候选包不同。
2. **B 站列表批量粒度**：普通 BV 批量入队当前逐项解析并取该视频的 P1/默认页（`?p=N` 的短链若直接落单视频仍走单视频卡），多 P 视频需要在单视频卡内选集下载，批量列表暂不展开多 P。单批最多 100 项，UP 投稿列表默认最多拉取 300 条（UI 有截断提示）。
3. **抖音合集页数**：网页首屏通常只嵌入部分分集，卡片如实提示「已读取 X 集公开分集」，未显示的分集需用户粘贴单集链接或后续做分页接口支持。每批最多解析 20 集，未做整剧后台全自动翻页拉全。
4. **番剧权限**：PGC 未登录态下大会员专享、地区限制与仅试看都会被拒绝并报原因，未在真机验证登录 Cookie 或大会员账号下的正片下载。
5. **线上与账号风控**：B 站列表/图文、抖音合集和付费/登录墙的真实线上页面未在本轮请求验证，HTTP 测试均基于纯 JDK 模拟响应、本地回环或脱敏夹具。小红书/快手作者主页批量、高清画质档位增强和三站实况合成仍未实现。
