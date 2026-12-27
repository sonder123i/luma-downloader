# 微光 Android · 抖音、小红书、快手解析与下载开发提示词

难度 ★★★★☆（困难），推荐 GPT-6、High 推理。难点是把 Windows 的站点规则可靠地移到 Android，并处理带时效的媒体地址、图集部分失败和任务恢复。由用户决定模型，不自动切换。

## 复制给开发 AI

你负责 E:\link 的微光下载器 Android 端。本轮请直接读代码、实现、测试、复核和交接。按 C0 → C1 → C2 → C3 → C4 串行推进。未指定阶段时连续执行全部，遇到某站外部阻塞，先完成该站可离线验证的部分，再推进其余站点。只指定某阶段时，先核对已有依赖和上一阶段记录，复用已有实现，完成指定范围。不要停在调研、原型或任务拆解。

**通过条件**：手机不连接电脑，从系统分享或粘贴三站的公开授权作品链接，能识别来源、展开短链、核对作品、预览并选择视频或图集内容、确认入队、后台下载，在系统下载目录打开正确成品。断网、过期、部分失败可恢复，不能错下、重复下载或假成功。三站各自按视频与图集分别给出结果。

### 工作边界

- 先读 AGENTS.md、docs/NEXT.md、docs/DEVELOPMENT-RULES.md，按 docs/README.md 查相关条目。开工一句话说明通过条件。检查 git status 和目标文件差异，现有工作树可能有大量未提交改动，逐处增量合入。不得清仓、覆盖他人修改、自动提交推送、动签名或 dist。保留 Windows 行为、安卓包名、升级数据、历史任务、原启动路径。
- 首要交付是 Android 本机独立下载。Windows 仅作为代码、测试和行为基准。已有局域网协作保持可用，电脑代解析、跳转浏览器、复制直链均不计为本机通过。禁止默认上传用户链接到第三方解析服务。只处理用户有权保存的公开内容，不接管账号、不绕过登录、验证码、付费、DRM 或访问控制。仅用来源明确提供的媒体，不擅自改写水印或签名参数。
- 首版覆盖单作品公开直达链接、分享短链、混合分享文本、公开 MP4、静态多图。公开动态照片与独立配乐有明确合法来源时作为可选附件，分别显示和验证。未提供时如实说明，不把封面当视频或把配乐当原声。直播、作者主页整库、私密作品、通用 HLS 引擎不扩入本轮。仅有流清单时提示具体限制，不将清单保存为视频。

### C0　建立共享规则和测试基线

1. 优先读 Windows 的 link_downloader/domestic_share.py、domestic_short_links.py、site_media.py、worker.py 里三站相关分支，以及 douyin_gallery.py、xiaohongshu_gallery.py、kuaishou_gallery.py。按需追 gallery_batch.py、gallery_bridge.py、url_guard.py。列出每站接受域名与路径、短链跳转、作品 ID、必要上下文、公开状态字段、视频候选、图集顺序、失败分类。区分原生规则和依赖 yt-dlp 的分支，不把桌面第三方提取能力当成手机已有。
2. 复用 tests/test_cn_share.py、test_domestic_short_links.py、test_site_media.py、test_douyin_gallery.py、test_xiaohongshu_gallery.py、test_xiaohongshu_real_bugs.py、test_kuaishou_gallery.py 中适用的合成用例。参照 tests/fixtures/contracts/share-routing-v1.json 和 android/tests/check_share_routing_contract.py 的双端方式，新建独立的三站样本及预期结果，保持旧契约兼容。让 Windows 真实函数和 Android 真实解析器消费相同样本；分别断言预期，不用本轮实现的输出自动生成正确答案。只存合成 HTML/JSON 和虚构地址，不提交真实签名或用户样本。
3. 阅读 docs/plans/ANDROID-OSS-RESEARCH.md。先用已有调研，再按实际缺口查上游源码、测试、维护状态和许可。优先评估 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 的站点提取器与回归用例、[DouyinKit](https://github.com/atqiyu/DouyinKit) 的图集交互、[Link Downloader](https://github.com/MoyerZhang-Claude/link-downloader) 的 Android 路由与队列。确有站点缺口再评估 [youtubedl-android](https://github.com/yausername/youtubedl-android) 的实际覆盖。不要凭项目名推定支持三站。记录采用或放弃的理由、固定提交或版本、文件路径、许可证、依赖及归属声明。许可不明只参考行为。优先复用现有 JSON、网络和媒体组件，跨语言移植小型规则。引入新运行时前用同组样本证明收益，核对最低 API、ABI、体积、冷启动、离线构建与更新回退。不得下载执行远程脚本或默认打包整套 Python/FFmpeg。
4. Android 核心在 android/src/app/link/mobile/。沿 ShareParser → LinkPlanner → android/compose/app/link/mobile/LinkViewModel.kt → ui/components/GeminiWorkspace.kt 的 ParsedResultCard 跟到实际入队入口，同时核对 MainActivity 的系统分享。先给出简短接口差异和调用示例，再实现。LinkPlanner 保持纯本地、无网络，识别到作品页后不得落入普通直链、自动入队或计入 DirectBatch 可下载项。检查所有 Kind 分支、统计、50 条限制和错误行保留。
5. 共享接口建议为 recognize(text) → PostRef，resolve(ref, cancel) → Post，plan(post, selection) → DownloadPlan。遵循现有命名与类型，避免重复建模。PostRef 区分短链暂定身份与最终站点和作品 ID；Post 包含可选标题、作者、封面、时长、类型和有序媒体列表；媒体项有稳定身份、原序号、类型、可选尺寸/清晰度及临时候选。任务身份按站点、作品 ID、媒体身份和输出选择确定，不用临时 URL 或标题。解析地址、请求上下文仅留会话内存，持久化与恢复用最少安全字段。无法无损还原时请用户重新导入。
6. 统一受控网络请求。复用现有地址检查并核查其适用范围，页面和媒体分开按站点校验 HTTPS 主机及路径，逐跳检查重定向和实际目标，拒绝伪域名、本地或私网目标、降级、跨站串用上下文。限制跳数、超时、响应解压后大小、JSON 深度、候选数量和图片解码内存。只读结构化数据，禁止执行网页脚本。请求在后台运行，可取消并释放连接。用户更改输入、重试或页面退出后旧回调不得覆盖新结果。日志、异常、通知、历史、回执和测试输出只含脱敏摘要。

### C1　先用抖音打通端到端流程

- 依据 domestic_short_links.douyin_video_url、douyin_gallery.gallery_ref / public_video / inspect_gallery 与对应测试，覆盖带文案的 v.douyin.com 短链、视频和图文作品页。保留中文标点和多链接边界。解析 window._ROUTER_DATA 对应作品数据，严格匹配请求作品 ID，排除相关推荐、广告、封面与无关视频。对多个矛盾候选明确失败。字段变化时保留可诊断错误。
- 视频选实际存在且设备能播放的公开候选。图集按来源顺序生成可单选、多选、全选的缩略图，支持大图预览。点击预览不改变勾选，清空后不自动选第一项。图集第 2、5 张只下载这两张，文件序号保留 2、5。动态资源若有，区分静态图和视频，命名不冲突。
- 本阶段即接入下述共用下载与恢复逻辑，完成一个视频和一个多图的离线端到端测试，再推广到另两站。不要先写三个只返回 URL 的解析器。

### C2　小红书视频和图文笔记

- 依据 xiaohongshu_gallery.py、site_media.note_source 及 real_bugs 测试，覆盖 xhslink.com、/explore/、/discovery/item/ 等 Windows 已支持入口。正确处理带必要查询参数的分享文本，区分请求地址与去重身份，不提前剥掉必要参数，不向媒体或其他域转发页面参数。
- 读取 window.__INITIAL_STATE__，按 noteDetailMap 中目标笔记 ID 定位。安全处理现有样本中的非标准值，不能全局替换字符串内的文字。图片按 imageList 原序取可靠候选，封面或缩略图不能冒充原图。视频按真实容器和编解码能力选 masterUrl、backupUrls 等，拒绝 DRM、错笔记和空候选。验证缺标题、转义字符、签名过期、单图失效、主备切换。

### C3　快手视频和图集

- 依据 kuaishou_gallery.py、site_media.kuaishou_video 与测试，覆盖 v.kuaishou.com 分享短链和已有作品路径。解析 window.INIT_STATE，精确匹配 photoId，多个条目不能拿第一条代替。区分视频、图集和不支持的作品。
- 按桌面规则核对主视频、photoUrl 和清单内真实可下载的候选。图集按原始顺序处理，排除头像、海报、推荐作品。覆盖短链落到主页、错误 ID、主候选失效、空图集和仅有流清单。禁止把其他作品或封面作为兜底。

### 三站共用的下载与恢复要求

- 在现有工作台展示来源、标题、类型、数量、可用画质与保存位置，未知项显示待定。多条混合输入逐行保留成功与失败，可单独重试。计划预览和提交用同一份快照，选择、输入或作品变化立即使旧确认失效。防双击、重复分享和取消后迟到入队。批量展示作品数与文件数，明确被隐藏的勾选。
- 先查 TransferQueue、TransferService、PublicMedia、MediaFailover、MediaPublication、TaskSnapshot、RecoveryPlan、DirectBatch 与通用文件传输实现。核对 MIME、后缀、请求头、重定向和恢复限制，选现有适合的路径扩展。图片不强塞视频合并流程，不新建平行下载服务。旧快照可读，原有 B站、网盘、直链、漫画及局域网功能保持兼容。
- 保留仅 Wi-Fi、暂停、取消、重试、后台通知及 MediaStore 无覆盖发布。名称清理非法字符、截断后仍可区分原序号。先写临时文件，验证实际媒体类型、长度及可读性，排除 HTML 错误页、空文件、截断视频与损坏图片。失败回滚本次未发布项，保留已成功成品和历史数据。按作品汇总成功、失败、跳过数量，只补失败或缺失项。
- 403/过期时在权限允许下对原作品有限刷新，确认仍是同一作品和所选媒体。若列表重排且无法确认身份则重新预览。续传须核对资源一致性、强校验条件和 Range 起点，禁止把不同候选的字节直接拼接。遇 429 尊重等待提示，验证码、登录、不可用和结构变化分开告知。若无可恢复上下文，保留任务并引导重新分享，禁止静默改选或无限重试。

### C4　验收、回归与交接

| 验收层 | 最少证据 |
| --- | --- |
| 三站独立解析 | 每站短链、完整链接、中文分享、视频、多图、推荐干扰、错 ID、缺字段、受限页、伪域名；双端预期一致或说明差异 |
| 共用链路 | 混合三站和 B站、直链、无效行；同作品长短链去重；过期确认、快速双击、取消重试、旋转、旧回调、输入上限 |
| 文件与恢复 | 受控响应验证正常下载、200 错误页、截断、主备切换、断网恢复、范围不匹配、进程重启、同名避让、部分失败仅补缺项；核对实际字节或摘要 |
| 实际设备 | 每站至少一个公开授权视频和一组多图，合计六组。覆盖系统分享和粘贴、至少一次后台和恢复。关闭 PC 协作，记录设备/API、包摘要、输入样本代号、预期与实际文件数、打开播放或解码结果。真机验证需符合当前授权，历史 B4 已收尾，不复跑旧固定坐标脚本 |

执行前查现有测试入口与 JDK/SDK 配置。用 .venv\Scripts\python.exe 运行新增契约、相关 Windows 测试和 Android 离线检查，按影响选择 android/tests/check_share_routing_contract.py、check_a09.py、check_batch_and_mux.py、check_media_selection.py、check_recovery.py。新增 JVM 测试必须编译实际生产类，检查手工源码列表。测试夹具使用注入传输或隔离测试环境，不能放宽生产地址校验。改动收敛后串行执行 assembleDebug、lintDebug 与 scripts/workspace_audit.ps1。仅文档变动核对链接和语法。

严格执行开发规则 3.1。重活前查 FreeVirtualMemory、残留 Java/Python，低于 6 GB 不跑重活。JVM 默认 -Xmx1024m、kotlin.compiler.execution.strategy=in-process，Gradle、Lint、JVM 套件和压测全程串行，普通单测外层硬超时 120 秒、套件 300 秒，构建也设硬超时。只清理本轮明确启动的进程。不得批量清空 .tmp 或 build。无新授权不得操作用户手机、账号、真实媒体或网络设置。缺环境时完成离线部分，列出最小补测条件。

最终在 docs/plans 下维护一份简短验收矩阵，按站点分别列视频、图集、短链、成品、恢复、离线结果、实机结果和剩余缺口。记录开源复用清单、改动文件、复现命令、验证范围及回退方式。更新 docs/NEXT.md 至 15 行内，保留仍有效的现场保护要求。用户操作变化同步 android/README.md。只按未开始、开发中、离线通过、实机通过、受阻报告，单站或单类通过不外推，缺少同条件竞品证据时写未取证。最后用简短中文说明手机现在能下载什么、哪些仍需实测、下一步最值得做什么。
