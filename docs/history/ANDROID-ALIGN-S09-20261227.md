# ANDROID-ALIGN-S09-20261227 · S09 图文、列表与专项验收（含 M2 汇总，主对话定稿）

- 计划：[S09](../plans/android-alignment/S09.md)，[对齐计划总表](../plans/android-alignment/README.md)
- 源码基线：本地 `HEAD=45347e6` + 工作区前序未提交成果与本轮改动（未 commit / push / reset / checkout）。
- 实际包摘要：`android/build/outputs/apk/debug/link-mobile-debug.apk`（220,890,708 B，SHA-256 `c6e6d8266c2a84c9ce3df6cd4d48ead7e684c3bfe6982149d9de00b542ba52fb`）。S09 新增纯模型未接入 Glasmio 图文/列表生产界面，未更新 `dist`、未动签名。
- Codex S09 worker 01:50 限额停机且 04:18 未续跑，已回收；主对话直接补写 `BiliFeedPlan` 测试并复跑全部 S09 脚本（04:24 全部通过）。

## 验收表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S09-1a 动态分享链接分类与图集/视频动态路由（离线模型） | `BiliFeedPlan.classifyBiliShareUrl` / `routeOf`：`/opus/`、`t.bilibili.com`、`/dynamic/` 链接、BV/av 视频链接、`b23.tv` 短链、非法域名/查询伪造/null；纯图动态、带有效 BV 的视频动态（封面+BV）、无 BV 视频动态、已删除/无权限动态、纯文字动态 | 正确区分 DYNAMIC/VIDEO/SHORT_LINK（短链不伪造 BV）并拒绝非白名单链接；纯图动态路由 `GALLERY_PREVIEW`；视频动态路由 `VIDEO_CONFIRM` 且 `imageUrls` 为空（不把封面当图集）；无 BV 视频/已删无权/纯文字均 `UNSUPPORTED` 并附明确原因；图片文件名稳定 `_001/_002` 无非法字符。实际：`PASS 49 BiliFeedChecks` | 离线通过 | `android/src/app/link/mobile/BiliFeedPlan.java`、`android/tests/BiliFeedChecks.java`、`check_bili_feed.py` | 对照 Windows 动态解析与 Link 图文入口 | 模型层通过；未接 Glasmio 动态解析 UI |
| S09-1b 图集预览、反选、空槽剔除、仅补失败项与原序输出（离线模型） | `GallerySelection`：含重复 URL 槽与空白不可用槽的 5 槽列表，反选、按索引选择、`selectFailedOnly`、部分图片后来失效、清空 | 初始顺序保持原槽序；空白不可用槽不计可选且反选永不选中；`selectedUrlsInOrder()` 无视输入 Set 顺序按原升序返回；`selectFailedOnly` 只选失败项且保序；后来失效图片从已选中剔除并计入 `unavailableCount`；空白索引 `selectOnly` 返回空。另有 `BiliImageListPlan` 做 URL 归一（i0/i1/i2 镜像同路径同身份、`@` 后缀处理）与原图候选排序。实际：`BiliFeedChecks` 与 `PASS 74 S09ImageListChecks` 全过 | 离线通过 | `BiliFeedChecks.testGallery`、`BiliImageListPlan.java`、`check_s09_image_list.py`、`ANDROID-ALIGN-S09-IMAGES-20261227.md` | 对照 Link 图集与 BDL 图片下载预设 | 模型层通过；未真机下载动态多图核对成品张数（见 S09-1c） |
| S09-1c 真机公开动态多图下载核对顺序与数量 | 真机打开一条公开 B 站多图动态解析并下载 | 预览张数与落盘一致、顺序正确、视频动态不进图集 | 未开始 | 无 | 未取证 | **受阻原因**：`BiliFeedPlan`/`BiliImageListPlan` 尚未接入 `LinkPlanner`/`PublicMedia` 生产动态解析路径，当前真机分享动态链接不会走该图集模型，故不虚报真机通过 |
| S09-2a ≥10 项分页插入重复、删除、不可用条目与跨页选择（离线模型） | `BiliFeedPlan.PagedSelection`：跨页 upsert 构造超 10 项列表，插入同 ID 重复项、不可用/删除项，跨页勾选并核对选择集合 | 按稳定 ID 去重不重复计数、跨页选择不漏不重、不可用项有明确标记与计数；页码 `<1` 抛 `IllegalArgumentException`。实际：`BiliFeedChecks.testPagedList` 全部断言通过（含新建未过期实例 `upsertPage(...,0)` 抛参异） | 离线通过 | `BiliFeedChecks.java`、`check_bili_feed.py`（49 项） | 对齐收藏夹/投稿列表分页选择规则 | 模型层通过，未接收藏夹/投稿接口 UI |
| S09-2b 授权失效不泄露私有标题且不继续旧请求（离线模型） | `PagedSelection` 放入带 `DO_NOT_LEAK` 私有标题的项，调 `onAuthExpired()` 后用旧 token `applyIfCurrent` 与直接 `upsertPage` 尝试写入新私有项 | 过期后当前项与**已发布的旧快照 Item** 的 `displayTitle()`/`toString()` 均不再暴露私有标题（显示「需重新授权查看」占位、`metaLine` 为空）；旧 token 迟到回调返回 false；直接 `upsertPage` 也不再写入新项。实际：49 项内断言全过 | 离线通过 | `BiliFeedPlan.java`、`BiliFeedChecks.java` | 对齐授权边界与缓存清理规则 | 模型层通过 |
| S09-2c 番剧（PGC）选集、身份稳定与 JSON 解析（离线模型） | `BiliSeasonEpPlan` + `BiliSeasonJson`：`seasonId:epId` 稳定身份（不按标题/cid）、下载绑定当前 cid、跨季隔离、乱序规范排序、8MiB JSON 上限与畸形拒绝 | 选集与稳定身份断言通过；番剧 `ep/ss/md` 路由由 `BiliCollectionRoute`（143 项）覆盖。实际：`PASS 98 S09SeasonEpChecks`、`PASS 48 S09SeasonJsonChecks` 全过 | 离线通过 | `BiliSeasonEpPlan.java`、`BiliSeasonJson.java`、`check_s09_season_ep.py`、`check_s09_season_json.py` | 对照 BDL 番剧选集 | 模型层通过；未登录会员/区域受限番剧真机未测（无授权测试账号） |
| S09-3a Android 端多 P、长视频、短链身份/轨道/恢复核对 | 本机 RMX2176 实测公开多 P `BV1h7pteyEww`（非连续 P1/P48/P58、纯预览切集切画质）、64.6 分钟长视频 `BV1knSMzvEic`、短链 `b23.tv/bE4H9KE` | 多 P 与短链：Android 身份、所选轨道（480P h264+aac）、时长与回执已实机核对一致（见 S05/S06 报告）；64.6 分钟长视频完整下载+合并+PC 全片解码 0 错误（见 S07 报告） | 实机通过 | `ANDROID-ALIGN-S05-20261227.md`、`ANDROID-ALIGN-S06-20261227.md`、`ANDROID-ALIGN-S07-20261227.md` | Android 侧已取证 | 附件（字幕/弹幕）尚未接生产，多 P 附件核对见 S09-3b |
| S09-3b 同条件 Windows 端与 Link / BDL 竞品对测 | 在 Windows Luma 与 Link、BDL 可用版本对同一多 P/合集/图文/长视频核对身份、轨道、附件、恢复 | 逐项记录四端差异 | 未开始 | 无 | 未取证 | **受阻原因**：本轮为 Android 夜间推进，未在 Windows GUI/CLI 与 Link、BDL 客户端执行同条件对测（且竞品安装/登录权限不对等）。不标通过；需后续单独排期同条件对测 |

## M2（B 站专项 S05～S09）里程碑汇总（不冒充全过）

- **S05**：短链、`?p=48` 默认项与本集时长、非连续 3 集 480P 全链路回执对应均**实机通过**；范围选集/去重/迟到回调/143 项路由/54 项入队复核**离线通过**；跨 BV `ugc_season` 合集展开已于 04:32 完成生产接线并**实机通过**（35 集展开、跨 BV `2,3` 两集 480P 下载回执与源时长对应，见 S05 报告 S05-3d；最新已验证包 SHA-256 `2a1bfd4066...10ee9dc`）。
- **S06**：见 [S06 报告](ANDROID-ALIGN-S06-20261227.md)，未登录公开 480P 双轨实机通过、切集/切画质预览一致实机通过、173 项轨道与 56 项登录守卫离线通过；已授权/过期/会员高画质缺测试账号受阻；单文件 `durl` 真机未触发。
- **S07**：见 [S07 报告](ANDROID-ALIGN-S07-20261227.md)，64.6 分钟（3877s）超 60 分钟长视频真机下载、手机合并与全片解码验证通过；分段 429 冷却、双轨恢复账本等离线通过。
- **S08**：三种输出模式规划、SRT/ASS/XXE、字幕 JSON 桥（41 项）与附件账本（64 项）、主成功附件失败续补（72 项综合）**离线通过**；**原音轨 `.m4a` 直存已接入生产并真机通过**（纯 aac 无视频流、未转码、全片解码 0 错误，见 S08-1b-1；最终包 SHA-256 `ea68d79c...4c109`）；MP3 编码、内嵌轨道播放器开关与 3 集×三模式全矩阵**未接线/受阻**。
- **S09**：动态图集/路由/仅补失败（49+74 项）、分页去重与鉴权过期防泄露（49 项内）、番剧选集与 JSON（98+48 项）**离线通过**；图集生产 UI/真机多图下载、Windows/Link/BDL 同条件对测**未接线/未取证**。
- 结论：M2 **部分达成**（未登录公开多 P、跨 BV 合集与长视频核心下载链路均已真机实证），但 S08 音频/字幕/弹幕生产输出、S06 授权三态与 S09 动态图文/竞品对测尚未闭环，按规则不标 M2 全过。

## 变更文件、已知风险与回退方法

- 本轮 S09 纯模型：`BiliFeedPlan.java`、`BiliImageListPlan.java`、`BiliSeasonEpPlan.java`、`BiliSeasonJson.java`（均未被现有生产类引用，仅测试引用，对现有 APK 运行逻辑零风险）。测试新增 `BiliFeedChecks.java`、`check_bili_feed.py` 及各自 `S09*Checks.java`/`check_s09_*.py`。
- 回退：删除上述纯模型与对应测试文件即可；保留工作区其余未提交成果，严禁 `git checkout` 全树回滚。

## 下次首个动作

- 若继续 M2 收尾，优先把 `BiliOutputPlan` 原音轨 `.m4a` 模式（无需新编码器、复用现有 M4A 直存能力）接入确认卡与队列，先拿到 S08-1b 原音轨真机通过项。
