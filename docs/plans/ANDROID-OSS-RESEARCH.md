# 微光 Android 开源项目调研与首版建议

2026-12-24 · 对照本地 `main@7349831` 的 [Android A11](../../android/README.md) · 供选型，未变更产品范围

**建议沿用 A11，首个公开测试版先做好「从其他 App 分享 → 选对分集 → 锁屏下载 → 中断后继续 → 找到完整成品」。** 第一批用 B 站公开多 P 和 HTTPS 直链打通，保留 Dropbox 单文件、123 直链及系统选择器。123 个人文件作为单独验证线。下一批再加国内图集。最大的不确定性在任务能否恢复、文件是否完整、下一版能否升级。

调研通过条件是每个优先项都能追溯到上游证据、本地代码和可执行的验收场景。仓库说明代表作者声明，发行记录代表对应版本，Issue 只作用户反馈。未安装竞品、未做同机同源测试，竞品对测均为**未取证**。版本号选作复测锚点，未列版本的链接指向持续变化的项目主页。

## 1. 十个项目各看什么

| 对标项目与仓库许可标识 | 可核对的做法 | 给微光的取舍 |
| --- | --- | --- |
| [Link Downloader](https://github.com/MoyerZhang-Claude/link-downloader) · GPL-3.0 | 最接近微光的全功能对标。Android 10 起，分享文本、混合输入、网盘选文件、视频与图文、BT 均有入口。[v2.9.1](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.9.1) 明确普通视频重开可继续，主页入门段仍有旧说法 | 将 [v2.9.2](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.9.2) 作为新增移动对测样本，保留 [原矩阵](../PARITY-MATRIX.md) 的历史版本。先比完整任务，逐项记录差距 |
| [BDL](https://github.com/Yuelioi/bdl) · MIT | B 站分 P、跨页范围选集、下载预设、轨道详情。Android ARM64 标为开发预览 | 优先学选集。输入 `1-3,8` 后可核对四项，点击标题预览不改勾选。仅在用户主动保存时修改预设 |
| [YTDLnis](https://github.com/deniscerri/ytdlnis) · GPL-3.0 | 分享后用底部卡片确认，另有快速下载入口。播放列表可统一设置或逐项改格式、路径和命名 | 默认一张确认卡。多项时允许修改个别分集，未知大小写「待定」，切画质后刷新确认摘要 |
| [Seal](https://github.com/JunkFood02/Seal) · GPL-3.0 | Compose、视频与音频、字幕、播放列表和命令模板。[稳定版样本](https://github.com/JunkFood02/Seal/releases/tag/v1.13.1) 与 [2.0 预览](https://github.com/JunkFood02/Seal/releases) 分开 | 学精简主流程。常用选项常显，复杂参数后置，首版不开放任意命令 |
| [DouyinKit](https://github.com/atqiyu/DouyinKit) · MIT | 抖音图集缩略图多选、单图预览、动态影像和配乐分开处理，按作品聚合 | 图集按作品管理，每项列出会生成的文件。允许只补失败的图片，保留已成功内容 |
| [Multi-platform Downloader Android](https://github.com/Lyx10000/multi-platform-downloader-android) · MIT | 国内多站点、分页选择、已有作品标注、下载前可用空间提示、失败后重新解析 | 先做批次去重和空间提示。区分「移除任务」与「删除成品」，作者库后置 |
| [Download Navi](https://github.com/TachibanaGeneralLaboratories/download-navi) · GPL-3.0 | 暂停恢复、分段、漫游与非计费网络控制、文件摘要 | 先覆盖所有恢复入口的流量策略。Wi-Fi 与非计费网络分别定义，暂不以并发数为卖点 |
| [Round Sync](https://github.com/newhinton/Round-Sync) · GPL-3.0 | rclone 后端、多架构分发、Android 系统文件访问框架（SAF） | 保留系统选文件这条轻量路径。说明可见目录取决于文件提供方，单独测试授权失效 |
| [OpenList](https://github.com/OpenListTeam/OpenList) · AGPL-3.0 | 多存储后端项目。[123 开放平台驱动](https://github.com/OpenListTeam/OpenList-Docs/blob/main/pages/guide/drivers/123_open.md) 区分开发者授权和网盘访问 | 只研究接口边界。个人文件、普通分享和直链分开标注，避免要求普通用户配置开发者密钥 |
| [LibreTorrent](https://github.com/proninyaroslav/libretorrent) · GPL-3.0 | 磁力、种内文件选择、网络和电量设置 | 后续做 BT 时独立核验文件选择、空间、流量与做种停止条件，暂不纳入首次公开测试 |

许可按仓库页面记录，仅用于筛选。微光自有代码为 [GPL-3.0-or-later](../../README.md)。本轮没有引入第三方代码。实际集成前按锁定版本核对许可证原文、子模块、二进制来源及分发材料。

## 2. 最值得复测的失败场景

| 社区证据 | 微光应如何验收 |
| --- | --- |
| [Link v2.9.0](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.9.0) 修过排队丢画质、取消后仍下载、恢复重复提交及媒体库写入误报 | A 正在下载，B 排队，取消 B 并连续点两次恢复 A。检查 B 无请求，A 只有一个写入者。模拟媒体库写入失败，不能显示已完成 |
| [Link v2.9.1](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.9.1) 涉及 B 站下载节点变化、重登后流量保护和后台服务受限 | 暂停后换移动网络、临时地址过期、服务器更换文件分别测试。允许重新解析，身份不明时解释为何需重下，绝不拼接不同内容 |
| [Link v2.9.2](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.9.2) 修过长视频换封装后缺尾仍显示成功 | 自制超过一小时、有末尾画面与声音标记的双轨样片。核对音视频末时间戳、可解码尾帧与末段声音。加入截断反例，不能只检查有两条轨道 |
| [Seal #1840](https://github.com/JunkFood02/Seal/issues/1840) 用户希望找回失败记录。[YTDLnis #755](https://github.com/deniscerri/ytdlnis/issues/755) 曾报告每下载一项队列就暂停，已关闭 | 锁屏跑十项，第 3 项固定失败。其余可执行项应继续。重开后可筛出失败项，看到保留内容、原因、下一步，只重试第 3 项 |
| [Link v2.7.1](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.7.1) 记载 vivo、OPPO 安装兼容问题 | 至少在一台国内厂商真机上做全新安装、同签升级、损坏包拒绝安装。记录系统版本和具体报错，签名方案按微光自己的实测决定 |

## 3. A11 已有什么，缺口在哪里

- **分享与选集**　[清单](../../android/AndroidManifest.xml) 接收文本分享。[LinkPlanner](../../android/src/app/link/mobile/LinkPlanner.java) 限 50 条识别结果，批量只标记媒体直链和 123 直链。[LinkViewModel](../../android/compose/app/link/mobile/LinkViewModel.kt) 的 B 站状态是单个 `selectedPartIndex`。[PublicMedia](../../android/src/app/link/mobile/PublicMedia.java) 已读出 `bvid` 和 `cid`。建议以这两个字段标识分集，另存输出模式与画质。预览、勾选、队列快照各自独立。沿用 [微光交互准则](LUMA-EXPERIENCE.md)，筛选后提示隐藏的已选数，取消最后一项后禁止提交。
- **恢复**　[TransferService](../../android/src/app/link/mobile/TransferService.java) 的待执行请求和队列在进程内，[任务索引](../../android/src/app/link/mobile/TaskIndex.java) 保留记录。直链可选加密保存，B 站入队未保存可重建的分集计划。[RangeFile](../../android/src/app/link/mobile/RangeFile.java) 续传会核对最终 URL 摘要、强 ETag、长度与区间。建议先持久化用户确认的任务和阶段，重开后按分集重新解析。地址变化时保留严格校验，无法证明为同一内容就提示从头下载。私密参数、提取码和临时地址不进入明文记录或通知。
- **成品**　[JoinTracks](../../android/src/app/link/mobile/JoinTracks.java) 已处理部分 B 帧时间线，并在合并后检查 AVC 与 AAC 轨道。现有服务通过 `MediaStore.Downloads` 的 `IS_PENDING` 发布到 `Download/Link`，发布后才记录成品 URI。建议补测「已发布、索引还未写入时进程退出」，重开先核对已有文件，避免重复发布。按实际空间预算计入双轨、合并临时文件和导出副本。[Android 共享存储说明](https://developer.android.com/training/data-storage/shared/media)
- **网盘**　[123 接口](../../android/src/app/link/mobile/Pan123.java) 面向已有开放平台令牌的个人文件。普通百度、夸克、123 分享当前交给官方页。系统选择器可访问已授权文件。三条路径分别标注，在真实授权样本通过前，个人文件入口保留实验标识。
- **发布**　[构建配置](../../android/build.gradle.kts) 的 Release 仍选开发签名。[本地构建入口](../../android/build.py) 默认包名 `app.link.mobile`。首次公开分发前固定正式应用 ID、签名与版本递增规则，正式构建缺少发布密钥时应停止。建议开发包和正式包分开安装，并交代旧测试记录迁移边界。换签后不能假定可直接覆盖，详见 [Android 更新条件](https://developer.android.com/google/play/app-updates)。

## 4. 引擎和后台怎么选

**优先保留 Kotlin / Compose + Java。** 先让解析器输出稳定的内容标识、可用格式、输出清单和恢复方式，交给同一队列。Windows 与 Android 先共用 [分享样本](../../tests/fixtures/share-import.json)、选集规则和错误语义。现有 [Windows 引擎锁](../../engines.lock.json) 指向 Windows 二进制，Android 需单独构建验证。

| 备选 | 适合启用的条件 | 接入前需要看到的证据 |
| --- | --- | --- |
| 继续原生实现 | B 站公开内容、直链、系统文件足够支撑首轮测试 | 先用现有 MediaMuxer 跑长样片和异常样片。若能复现兼容性缺口，再比较精简 FFmpeg 换封装与原生方案的耗时、峰值空间和成功率 |
| 共用部分 Python 解析器，单独编译 Go 网盘引擎 | 需要持续同步桌面国内站点规则，或准备接普通网盘分享 | [Link 开发说明](https://github.com/MoyerZhang-Claude/link-downloader/blob/main/使用文档/开发说明.md) 采用 Compose、Chaquopy、Go 和 NDK。先选一个不依赖 Qt 的解析器测试 ARM64 冷启动、离线可用性和包体增量。[Chaquopy 的 ABI 限制](https://chaquo.com/chaquopy/doc/current/android.html) 影响 32 位覆盖 |
| [youtubedl-android](https://github.com/yausername/youtubedl-android) 或 [NewPipeExtractor](https://github.com/TeamNewPipe/NewPipeExtractor) | 海外多站点变成首要需求时再试 | 前者集成 yt-dlp、Python，可选 FFmpeg 与 aria2。YouTube 另核对 [JS 运行时与 EJS](https://github.com/yt-dlp/yt-dlp/wiki/EJS)。后者可单独用作解析库，需先核目标站覆盖及低于 API 33 的兼容配置。两者都要测更新失败和回退 |

**包体参照** 本机已有 A11 APK 为 2,796,316 字节（2.67 MiB），含四种 ABI 的 AndroidX 图形库。[F-Droid Seal 1.13.1，11312](https://f-droid.org/en/packages/com.junkfood.seal/) 的 ARM64 包为 41 MiB，[YTDLnis 1.9.1.1，109010104](https://f-droid.org/en/packages/com.deniscerri.ytdl/) 为 66 MiB。功能与构建方式不同，不能据此推算单个引擎增量。引入原生库后复查 [16 KB 页兼容性](https://developer.android.com/guide/practices/page-sizes)，同时检查 ELF、APK 对齐及实际运行。

**后台策略** A11 的 minSdk 29、targetSdk 35，已有 `dataSync` 前台服务和超时处理。Android 15 对目标 35 及以上应用按同类服务合计后台时长，24 小时内 6 小时，用户回到前台会重置计时。[官方超时规则](https://developer.android.com/develop/background-work/services/fgs/timeout)

先验证现有服务。Android 14 起可另测 [用户发起的数据传输任务 UIDT](https://developer.android.com/develop/background-work/background-tasks/uidt)，用于用户在可见界面发起的长下载，须显示通知。用户从任务管理器停止时可能直接结束进程且无回调，所以下载中要持续保存进度，重开尊重手动停止。Android 16 起 [长时 WorkManager 任务可能耗尽配额](https://developer.android.com/develop/background-work/background-tasks/persistent/how-to/long-running)，不宜将长下载统一迁入。

## 5. 建议的启动顺序

1. **真机基线**　先用同一台 ARM64 真机和同一组有权保存的内容比较 A11 与 Link v2.9.2。另选 BDL 测选集、YTDLnis 测分享。记录版本、网络、确认次数、实际下载字节、成品数量与可播放时长。缺功能、失败、未取证分开填。
2. **第一轮开发**　做 B 站多 P 稳定选择和可恢复队列。60 集选第 2、8、60 集，筛选隐藏两项，预览第 9 集再返回，确认仍只下原三集。中途杀进程、换网、换节点。恢复后选集和画质不漂移，成品不重复，失败可单项处理。
3. **公开测试前**　跑第 2 节五组故障场景，覆盖 Android 10 兼容下限、Android 15 超时、Android 16 后台行为，至少一台国内厂商真机验证锁屏与安装升级。单独核对一个授权网盘文件的大小和摘要。完成同一正式签名的两版升级演练，保留任务、历史和已有文件。
4. **后续扩展**　优先小红书或抖音图集，按实际样本可用性选一个。多网盘账号、BT、Telegram、整套海外解析运行时各自验证，独立决定是否随包。

### 本轮证据

使用项目虚拟环境及 JDK 21 复跑 [分享解析](../../android/tests/check_parser.py)（10 行夹具和 6 个路由用例）、[本地回环续传](../../android/tests/check_range.py)（14 项）和 [Java 内核](../../android/tests/check_a09.py)（6 套 237 项），均通过。只读核对现存 A11 安装包的版本、大小、证书与 ZIP 对齐。签名校验通过，证书为 Android Debug，v2 启用。未重新构建，未证明现存 APK 与当前源码逐字对应。[checks.json](../../android/checks.json) 仍属 A10。本轮未做设备安装、真实账号、外网站点成品或竞品实测。
