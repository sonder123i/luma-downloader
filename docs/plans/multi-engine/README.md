# 微光下载器 · 多引擎、插件与漫画专项架构调研

**建议先把“选对章节、拿全图片、导出能读的书”做成独立闭环。** 微光负责获取、校验、整理与交付。继续用 Breeze 看漫画、用 Readest 读电子书。先让用户已有的图片目录也能生成书，再接一种经授权的来源。aria2 是普通文件下载的独立候选，不应卡住漫画首版。

[源码证据与许可](SOURCES.md) · [国内直连三源](DIRECT-SOURCES.md) · [双端契约与故障处理](CONTRACT.md) · [开发任务与验收门槛](ROADMAP.md)

本轮基线为 main@7349831 加现有未提交工作树，含 Android A11、Windows 测试门禁与第四批复核后的改动。只做静态调研和计划。文中新增组件、协议名称、阈值和任务均为建议。没有改应用、构建、测试或工作流。没有验证线上源、插件实际执行、跨端成品或下载速度。

## 1. 需要现在决定什么

| 选择 | 建议 | 何时改变决定 |
| --- | --- | --- |
| 首个用户场景 | 选图片目录或授权来源的章节，按话输出 CBZ；按选定顺序合并 EPUB；保留原图选项。先 Windows 验证，Android 用同一批样本跟进 | 若用户更看重跨设备追更，再排书架同步；不先建阅读器、推荐流或账号系统 |
| 同一漫画源双端用一次 | 首先共用来源描述、章节清单、产物计划、样本与错误分类。第二步用同一份无系统权限的来源逻辑在两个宿主运行 | 两端对同一输入的结果一致、资源与取消验证通过，才允许一份脚本跨端发布 |
| Breeze 兼容 | 先以插件 API 为输入格式做转换，另验 Rust 宿主能否裁剪。只需要下载相关接口 | 未获许可、无法阻断非预期联网或不能控制内存时，保持文件互通和自有来源，暂不加载第三方脚本 |
| 插件商店 | 先做随版本发布的内置来源清单与开关，可单独停用有问题的来源 | 只有独立更新、签名、撤销、权限、隔离、兼容测试全部落地，才考虑远端插件目录 |
| aria2 | Windows 上对可公开获取、无凭据、具备稳定身份的普通文件做有开关的试验。Android 先保留现有传输 | 网络策略无法等价、续传不可靠或同条件测试无明显收益就不默认启用。BT、磁力、多镜像独立立项 |
| 代码重构 | 只为新功能加边界，旧视频、直播、网盘和图集入口保持兼容 | 至少两个接入者已验证相同的行为与故障恢复，再抽共用实现。不先重写两端队列 |

**最重要的三个源码结论**（[逐项证据](SOURCES.md)）

1. 拷贝漫画和 Komiic 都可能在指定话失效时回到首话。两者都有返回页列表，但拷贝漫画会按来源数据排序，Komiic 会过滤缺关键字段的页。仅验证 HTTP 成功、文件非空，甚至“列表全部下载成功”，都不足以保证拿到了原来选的整话。
2. 拷贝漫画明确返回下载并发 1，两者都有自己的图片获取函数。Breeze 客户端和服务端传递页面上下文的行为也有差别。不要用多连接引擎绕开来源调度；单页请求交给受控网络接口，普通大文件再考虑 aria2。
3. Breeze 已有独立 Rust 内核及无 Flutter 的调用示例，这是首选实验对象。两插件同用 kit 0.18.0，但两个插件的对应发布包未发现明确再分发许可。运行时可复用、接口能兼容和有权内置是三道独立验收。

## 2. 现有代码能省下哪些工作

下表中的行号对应当前工作树。链接指向本地文件，便于后续复核。直接复用指已有职责能保留，调用前仍须满足原函数前置条件。

| 层次 | Windows 实际入口 | Android 实际入口 | 决定 |
| --- | --- | --- | --- |
| 入口与确认 | [工作台](../../../link_downloader/next_ui/controller.py) 1953、3805、3842；[图集计划](../../../link_downloader/next_ui/batch_parity.py) 248 | [LinkPlanner](../../../android/src/app/link/mobile/LinkPlanner.java) 45、[LinkViewModel](../../../android/compose/app/link/mobile/LinkViewModel.kt) 305、1385 | 复用分享入口、显式勾选和提交前重算。新建独立漫画计划器，视图只拿公开摘要。避免在大控制器中再写站点解析 |
| 批量与去重 | [经典图集](../../../link_downloader/gallery_batch.py) 18–80、QML 图集都按操作与链接去重，批次默认上限 100。工作台约 3860 行会逐项入队并更新选择状态 | [DirectBatch](../../../android/src/app/link/mobile/DirectBatch.java) 面向直链批次 | 复用预览“新增、已有、冲突”语义。禁止把 160 页当 160 个链接截到 100，或将已入队显示成已成书。以章节或卷作为用户可见任务 |
| 生命周期 | [VideoQueue](../../../link_downloader/video_queue.py) 1130 先提交 stage 和 running，再按 attempt 比较回调；[DownloadJob](../../../link_downloader/download_job.py) 135、288、394 管进程 | [TransferQueue](../../../android/src/app/link/mobile/TransferQueue.java) 17–48 有 generation 与 writer；[TransferService](../../../android/src/app/link/mobile/TransferService.java) 23 的 pending 是进程内表 | 复用尝试代际、单写者、暂停与停止通知。新增漫画账本不能只靠 pending，也不把整书塞进旧视频任务字段 |
| 网络与引擎 | [web_media](../../../link_downloader/web_media.py) 219、248、822 处理公网目标、连接及受控请求；[public_network](../../../link_downloader/public_network.py) 94、256 面向 yt-dlp；[PanEngine](../../../link_downloader/pan_engine.py) 244–333 管独立协议进程 | [RangeFile](../../../android/src/app/link/mobile/RangeFile.java) 97、192 有续传和重定向钩子，[TransferService](../../../android/src/app/link/mobile/TransferService.java) 417–430 有特定来源限制 | 保留现有引擎和网络边界。不能把某一路径上的 URL 校验当成所有脚本和独立进程的安全保证。短页失败重抓该页，长文件另验 Range |
| 校验与发布 | [product_check](../../../link_downloader/product_check.py) 94 的指纹只有大小和修改时间；[output_plan](../../../link_downloader/output_plan.py) 44、78 约束扩展和冲突；[queue_publish](../../../link_downloader/queue_publish.py) 87、246、254 有合法名称与同卷无覆盖发布 | [Publication](../../../android/src/app/link/mobile/Publication.java) 87–147 有日志、摘要、重开核对和索引；[MediaPublication](../../../android/src/app/link/mobile/MediaPublication.java) 52、106、115 负责 MIME、可见性、索引 | 直接复用名称与冲突原语。单个归档文件先做新格式校验再接发布。原图多文件目录另设计清单。不能把文件指纹当内容摘要或把 ffprobe 当漫画校验器 |
| 可恢复数据 | [queue_publish](../../../link_downloader/queue_publish.py) 128、157 验证任务归属，历史由工作台绑定 | [RecoveryPlan](../../../android/src/app/link/mobile/RecoveryPlan.java) 6–38 白名单没有漫画类型 | 先用隔离、可丢弃的新版本记录。旧格式不解释漫画任务，未知版本保留待处理，既有恢复行为不变 |
| 工程基础 | [工具获取](../../../scripts/fetch_engines.py)、[更新清单](../../../link_downloader/update_manifest.py) 71、116、218、[Windows 门禁](../../../scripts/gate.py) | [JVM 合约检查](../../../android/tests/check_share_routing_contract.py)、[Gradle](../../../android/build.gradle.kts) 57–58，minSdk 29、targetSdk 35 | 优先复用固定版本校验、同一夹具双端运行、离线门禁。插件独立密钥域和清单，不改应用更新信任根，不因漫画改变 Android 发布身份 |

## 3. 架构怎么接

```text
Windows 粘贴 / Android 分享 / 本地文件选择
                       ↓
识别来源 → 作品目录 → 用户选话与格式 → 冻结导出计划
                       ↓
              两端各自的任务宿主
             ↙         ↓          ↘
    章节清单与补页    传输选择       任务日志和恢复
                   ↙     ↘
        受控 HTTP / 现有引擎    可选 aria2（仅普通文件）
                       ↓
  验证图片 → 按页序组装 → 验证整书 → 独占发布 → 外部打开
```

来源只描述“是什么、哪些页、怎样取得允许的内容”。任务宿主负责权限、重试、并发、状态和磁盘。传输层只写由宿主分配的临时位置。打包只读已验证文件，不联网。发布成功后才出现“打开”和“定位文件”。用户取消时，已经交付的书不删除。

首版的独立价值是本地图片也能成书。即使没有一个远端插件可用，用户仍能把自有或获授权的目录整理成 CBZ、EPUB。在线源支持可按站点逐个启用，不要求用户移交 Breeze 数据。
