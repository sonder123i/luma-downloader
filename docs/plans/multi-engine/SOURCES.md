# 源码取证与复用清单

[决策总览](README.md) · [双端契约](CONTRACT.md) · [开发次序与验收](ROADMAP.md)

首轮核对方法：对 14 个公开仓库按文件定位调用链，链接固定到读取的提交和行号。Readest 只抽取格式相关文件，其余以公开源码归档为主。另查三个精确版本的 npm 包，校验注册表声明的 SHA-512 后只读文件表和文本。未安装、编译、执行第三方代码，未访问漫画站、登录或下载作品。分支快照、商店版本、用户已安装版本和线上可用性是四件事。下文“源码可见”不代表运行通过。

## 1. 先辨认插件，再判断入口

| 截图中来源 | 身份与目录证据 | 此次检查版本 |
| --- | --- | --- |
| 拷贝漫画 | [目录记录](https://github.com/breeze-project-org/Breeze-plugin-list/blob/6b359a93eb4a38f2f7d420a4e6735aa1e2fc715a/plugins_data.json#L174) · [源清单](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/manifest.json#L3) | b28da416-f2d4-4208-a85e-8b4c7c648e48，0.1.1，与另一个 Copy4000 条目区分 |
| Komiic | [目录记录](https://github.com/breeze-project-org/Breeze-plugin-list/blob/6b359a93eb4a38f2f7d420a4e6735aa1e2fc715a/plugins_data.json#L250) · [源清单](https://github.com/deretame/Breeze-plugin-komiic/blob/d56b7273d08605f142a1e157e86aab7d978a062a/manifest.json#L3) | cafbf766-0231-4f99-ace4-0a26631fff12，0.1.0 |

截图能核对 UUID，无法核对本机版本。目录脚本[读取各仓库 manifest](https://github.com/breeze-project-org/Breeze-plugin-list/blob/6b359a93eb4a38f2f7d420a4e6735aa1e2fc715a/get-list.js#L52)、[重建仓库来源](https://github.com/breeze-project-org/Breeze-plugin-list/blob/6b359a93eb4a38f2f7d420a4e6735aa1e2fc715a/get-list.js#L83)、[检查 npm 或发行附件可获得性](https://github.com/breeze-project-org/Breeze-plugin-list/blob/6b359a93eb4a38f2f7d420a4e6735aa1e2fc715a/get-list.js#L208)。这能回答“在哪里找到”，不能证明包内行为、权属或与本机相同。目录、包签名和权限应分别管理。

| 发布物 | tar.gz SHA-256，本次观察值，不能当作可信签名 | 可见内容 |
| --- | --- | --- |
| [breeze-plugin-copy-comic 0.1.1](https://registry.npmjs.org/breeze-plugin-copy-comic/0.1.1) | `1fcaf002f92d5cbd47e8c08b5def6d6dfb9535a63ba1ede379087a9f94657067` | package.json、CJS 与 Brotli 包 |
| [breeze-plugin-komiic 0.1.0](https://registry.npmjs.org/breeze-plugin-komiic/0.1.0) | `439daac8eb9576d5ab327f192278b7d34cb4a2f881fc52bd5201515ecec265ac` | 同上，另有 README |
| [breeze-plugin-kit 0.18.0](https://registry.npmjs.org/breeze-plugin-kit/0.18.0) | `5eba2b8e6ef230286e9085848dd92ee21abc7c5ca30c25623f28e02928e6e221` | 包内 LICENSE 为 MPL-2.0，有运行时 API、类型及单独的第三方许可文件 |

两源的 [Copy 锁文件](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/pnpm-lock.yaml#L971) 和 [Komiic 锁文件](https://github.com/deretame/Breeze-plugin-komiic/blob/d56b7273d08605f142a1e157e86aab7d978a062a/pnpm-lock.yaml#L987) 都解析到 kit 0.18.0。发布包有相应函数名，不能证明与仓库源码逐字节对应。包里的全局引用也可能来自打包依赖或未执行分支，不能直接当成必需能力表。首次实验用自有脚本模拟协议，保留来源、版本、包摘要和宿主版本的四元记录。

### 国内直连补充 · 用户在 Breeze 的搜索观察

同一次用户反馈中，原拷贝漫画请求超时，Komiic 连接失败，包子漫画 Plus 返回 HTTP 403。以下三个来源显示搜索结果。按显示名对照此前保存的 Breeze 目录快照，表中 UUID 供下一轮定位候选仓库。搜索截图未显示本机插件版本和 UUID。

| 候选插件 | 搜索结果 | 目录 UUID |
| --- | --- | --- |
| [包子漫画](https://github.com/breeze-project-org/Breeze-plugin-list/blob/6b359a93eb4a38f2f7d420a4e6735aa1e2fc715a/plugins_data.json#L143)普通版 | 30 条 | 1b3c1e94-d9a0-4649-b75f-acd1f18d75e8 |
| [拷贝漫画 Copy4000](https://github.com/breeze-project-org/Breeze-plugin-list/blob/6b359a93eb4a38f2f7d420a4e6735aa1e2fc715a/plugins_data.json#L329) | 9 条 | 371d33c6-a901-434a-a0ae-d4ea80c7612f |
| [再漫画](https://github.com/breeze-project-org/Breeze-plugin-list/blob/6b359a93eb4a38f2f7d420a4e6735aa1e2fc715a/plugins_data.json#L313) | 5 条 | 65c18db5-eb13-40d0-9ab4-31f473536aa1 |

[三款插件源码、发布物及复用判断](DIRECT-SOURCES.md)已补齐，追加三个仓库、两个 npm 包和一份 GitHub 普通脚本。未找到明确的插件再分发许可。条数只反映当次搜索，尚未在微光实测目录、图片传输或完整下载。普通版与 Plus、原拷贝漫画与 Copy4000 分别记录可用性和权限。不能根据一次搜索判定所有地区的网络状态或作品完整度。

## 2. Breeze 的三层代码

### 客户端如何拿到图片

1. [安装入口](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/lib/plugin/plugin_install_service.dart#L26)校验期望 UUID，处理脚本及压缩形态。[加载器](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/lib/plugin/plugin_runtime_loader.dart#L8)支持字节码和源码回退。微光只考虑有审查记录的源码包，字节码缓存由同一运行时本地生成，不能当跨端协议。
2. [详情与章节调用](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/lib/page/comic_info/method/get_plugin_detail.dart#L80)分离。下载器取得 [effectiveRequestId](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/lib/service/download/comic_download_task.dart#L260)，调用 getChapter 后，把返回章节 ID、本地存储 ID 和每页 extern 同时传入图片任务。阅读另有 [getReadSnapshot](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/lib/page/comic_read/method/get_plugin_read_snapshot.dart#L156)。下载首版不用实现阅读导航。
3. [并发解析](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/lib/service/download/image_download.dart#L100)先看来源建议，失败默认 5，后续还受阅读状态约束。[异常分支](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/lib/service/download/image_download.dart#L220)对 404 和空数据增加 skipped 和 progress。微光要分别记录已尝试、验证通过、缺失三项。100% 已尝试仍可能缺页。本结论针对该循环，未推断 Breeze 最终 UI 如何显示。
4. [批量取消](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/lib/service/download/download_queue_manager.dart#L119)、[任务组追踪](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/lib/network/http/plugin/qjs_download_runtime.dart#L66)、[Rust 按组取消](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/rust/breeze-core/src/qjs/mod.rs#L1655)适合借鉴。取消还要传播到微光的网络请求、写盘、打包和发布前检查。
5. [本地目录扫描](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/lib/page/bookshelf/method/local_comic_scanner.dart#L128)使用自然排序，[压缩包处理](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/rust/breeze-core/src/comic_archive.rs#L12)识别 CBZ 等，[测试](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/rust/breeze-core/src/comic_archive.rs#L246)把 EPUB 作为此解压入口的不支持类型。[客户端导出](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/lib/page/comic_info/method/export_comic.dart#L242)可追到 ZIP 打包。微光优先用 CBZ 和文件夹与 Breeze 对测，EPUB 用 Readest 单独验，不能把 ZIP 改后缀当作 EPUB。

### 最有复用价值的发现

Breeze 已把部分逻辑移入 Flutter 之外的 Rust 层。[breeze-core](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/rust/breeze-core/Cargo.toml#L1) 标记 publish=false，依赖同仓库的 rquickjs_playground、SQLite、图像处理和 WebDAV 等。[运行时依赖](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/rust/rquickjs_playground/Cargo.toml#L6)包含 rquickjs 0.12，默认特性包括 host-fs。[宿主注册](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/rust/rquickjs_playground/src/host_runtime.rs#L677)和[二进制返回处理](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/rust/breeze-core/src/qjs/mod.rs#L1460)说明只装一个 JS 引擎还不够。

更值得先读的是无 Flutter 界面的 [Breeze Server 加载流程](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/rust/breeze-server/src/services/plugin_runtime.rs#L78)。它以版本判断重装，构造时关闭文件系统，装入包再尝试 init。可用 [Server 合成插件测试](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/rust/breeze-server/tests/common/mod.rs#L158)作实验设计参考。这里有两个不能照搬的差异：

- [Server 图片入口](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/rust/breeze-server/src/services/plugin_runtime.rs#L288)传入空 extern，客户端则传递每页上下文。Komiic 会读它，不能假定两条路径完全等价。
- [Server 页循环](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/rust/breeze-server/src/services/download_worker.rs#L448)遇空 URL 会继续。微光必须保留该页失败记录。对只给句柄、由来源自行取字节的接口，先按能力声明判定，不把占位符交给通用 HTTP 引擎。

候选实验只提取最小宿主能力。先验证能否关闭默认文件系统、替换所有外发入口、单独取消、隔离缓存并限制内存。若必须带入整套库、宿主自带 HTTP 无法受控，或构建成本超过手写一层小接口，则停止直接嵌入。当前未证明能作为 Android AAR 或 Windows DLL 即插即用。

## 3. 两个常用插件逐段比较

| 行为 | 拷贝漫画 | Komiic | 微光决定 |
| --- | --- | --- | --- |
| 初始化 | [解析配置后进入登录检查](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/src/index.ts#L2479)，另有[缓存与来源配置](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/src/index.ts#L298) | [初始化也检查登录](https://github.com/deretame/Breeze-plugin-komiic/blob/d56b7273d08605f142a1e157e86aab7d978a062a/src/index.ts#L2455)，[请求与响应拦截器](https://github.com/deretame/Breeze-plugin-komiic/blob/d56b7273d08605f142a1e157e86aab7d978a062a/src/index.ts#L479) | 发现、展示、安装时只读静态元数据，不自动 init，不迁移 Breeze 密码、令牌或账号 |
| 搜索和详情 | [searchComic](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/src/index.ts#L1729)、[详情](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/src/index.ts#L1810)，分组和顺序分开 | [查询层](https://github.com/deretame/Breeze-plugin-komiic/blob/d56b7273d08605f142a1e157e86aab7d978a062a/src/index.ts#L721)、[详情与卷、话映射](https://github.com/deretame/Breeze-plugin-komiic/blob/d56b7273d08605f142a1e157e86aab7d978a062a/src/index.ts#L1791)，序号由列表位置生成 | 搜索可选。两份[导出表 A](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/src/index.ts#L2939)、[导出表 B](https://github.com/deretame/Breeze-plugin-komiic/blob/d56b7273d08605f142a1e157e86aab7d978a062a/src/index.ts#L2492)未见统一的任意分享链接解析入口。首版要独立验证链接到作品 ID 的转换，不能假设插件自动认识剪贴板链接 |
| 章节匹配 | [精确 ID、附带顺序、数字顺序、首项](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/src/index.ts#L835) | [ID 或 requestId、顺序、首项](https://github.com/deretame/Breeze-plugin-komiic/blob/d56b7273d08605f142a1e157e86aab7d978a062a/src/index.ts#L873) | 请求指定章节就要核对返回身份。找不到时刷新目录，禁止静默下载首话。章节名和序号都不能充当主键 |
| 页面顺序 | [排序函数](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/src/index.ts#L797)按来源顺序数据排序，异常时存在回退或过滤。[生成页 ID](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/src/index.ts#L2245)使用章节与顺序，重排后同一 ID 可能已换图 | [生成页列表](https://github.com/deretame/Breeze-plugin-komiic/blob/d56b7273d08605f142a1e157e86aab7d978a062a/src/index.ts#L1920)缺 kid 会过滤，保留原始 index 和上下文。ID 缺失时有序号回退 | 两端按明确页序写入，不按响应先后或 URL 排序。缺项、重复、前后清单变化都需检测。上游已过滤末页且没有独立页数时，只能说明“已取清单内全部页面” |
| 图片字节 | [ky + ArrayBuffer](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/src/index.ts#L2317)，检查任务组取消，存在宿主二进制传递提示 | [Axios + ArrayBuffer](https://github.com/deretame/Breeze-plugin-komiic/blob/d56b7273d08605f142a1e157e86aab7d978a062a/src/index.ts#L2238)，读取每页 extern 中的上下文并有回退 | 先验证纯内存字节接口和取消。需要上下文的下载由来源适配器和受控传输层协作，不能只抽图片链接 |
| 下载许可与并发 | [详情声明](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/src/index.ts#L1989)和[明确并发 1](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/src/index.ts#L2353) | [详情声明](https://github.com/deretame/Breeze-plugin-komiic/blob/d56b7273d08605f142a1e157e86aab7d978a062a/src/index.ts#L1876)，导出表未见相同并发函数 | 默认每源 1，取来源、用户、设备和平台预算的最小值。运行时禁止下载、超额或权限不明都应停止。字段为 true 不能代替作品授权 |

**最容易错下的一例**：用户选择第 42 话后，目录重排且原 ID 失效。若插件返回第 1 话，HTTP 及解码可能都成功。微光必须在任何页面请求前返回 `CHAPTER_CHANGED`，保留用户原始选择，提示重新确认。这个用例比“下载了几张图”更能验证设计。

## 4. 其他项目对照

| 项目及可见许可 | 源码证据 | 取舍 |
| --- | --- | --- |
| Motrix · [MIT](https://github.com/agalwood/Motrix/blob/c96ed0e0d2d16d445268cef91838f86d7e0206ef/LICENSE#L1) | [EngineAdapter](https://github.com/agalwood/Motrix/blob/c96ed0e0d2d16d445268cef91838f86d7e0206ef/src/core/engine/engine-adapter.ts#L202)分离引擎标识、暂停及恢复，[恢复接口](https://github.com/agalwood/Motrix/blob/c96ed0e0d2d16d445268cef91838f86d7e0206ef/src/core/engine/engine-session-recovery.ts#L17)隔离异常绑定，[监督器](https://github.com/agalwood/Motrix/blob/c96ed0e0d2d16d445268cef91838f86d7e0206ef/src/core/engine/engine-supervisor.ts#L65)限制重启 | 借用边界与异常情形。其[适配器](https://github.com/agalwood/Motrix/blob/c96ed0e0d2d16d445268cef91838f86d7e0206ef/src/core/engine/aria2/aria2-adapter.ts#L445)含扩展方法探测，不能照单全收为上游 aria2 标准能力 |
| aria2 · [GPL-2.0-or-later 文件头](https://github.com/aria2/aria2/blob/9e7273583f83e881e3ec067b523ba88724088d2f/src/main.cc#L8) | [添加](https://github.com/aria2/aria2/blob/9e7273583f83e881e3ec067b523ba88724088d2f/src/RpcMethodImpl.cc#L228)、[暂停](https://github.com/aria2/aria2/blob/9e7273583f83e881e3ec067b523ba88724088d2f/src/RpcMethodImpl.cc#L456)、[查询](https://github.com/aria2/aria2/blob/9e7273583f83e881e3ec067b523ba88724088d2f/src/RpcMethodImpl.cc#L998)及[会话序列化](https://github.com/aria2/aria2/blob/9e7273583f83e881e3ec067b523ba88724088d2f/src/SessionSerializer.cc#L100)会涉及选项和 URI | Windows 候选独立程序，先用开发者外置二进制。禁止默认保存含私密 URI 的会话。正式捆绑前单独核对选定二进制、源码和依赖 |
| AriaNg · [MIT](https://github.com/mayswind/AriaNg/blob/56d44dc9e822a6f59aae13a542a0cab6cf292d30/LICENSE#L1) | [状态查询与批调用](https://github.com/mayswind/AriaNg/blob/56d44dc9e822a6f59aae13a542a0cab6cf292d30/src/scripts/services/aria2TaskService.js#L471) | 多任务时聚合查询，断连后显式对账。无需引入浏览器控制面板 |
| Mihon · [Apache-2.0](https://github.com/mihonapp/mihon/blob/f0c8ccac1594433af68add8fd8ee0d02d2b1291e/LICENSE#L1) | [并发槽](https://github.com/mihonapp/mihon/blob/f0c8ccac1594433af68add8fd8ee0d02d2b1291e/app/src/main/java/eu/kanade/tachiyomi/data/download/Downloader.kt#L287)、[临时章目录](https://github.com/mihonapp/mihon/blob/f0c8ccac1594433af68add8fd8ee0d02d2b1291e/app/src/main/java/eu/kanade/tachiyomi/data/download/Downloader.kt#L447)、[页数与落盘一致性](https://github.com/mihonapp/mihon/blob/f0c8ccac1594433af68add8fd8ee0d02d2b1291e/app/src/main/java/eu/kanade/tachiyomi/data/download/Downloader.kt#L663)、[CBZ](https://github.com/mihonapp/mihon/blob/f0c8ccac1594433af68add8fd8ee0d02d2b1291e/app/src/main/java/eu/kanade/tachiyomi/data/download/Downloader.kt#L694) | Android 先学临时章和完成条件，再增加内容校验。不要引入整个阅读器依赖图 |
| Suwayomi · [MPL-2.0](https://github.com/Suwayomi/Suwayomi-Server/blob/c10e0a66367bf4053de972d4f55dfeaa27f5ac41/LICENSE#L1) | [队列持久化](https://github.com/Suwayomi/Suwayomi-Server/blob/c10e0a66367bf4053de972d4f55dfeaa27f5ac41/server/src/main/kotlin/suwayomi/tachidesk/manga/impl/download/DownloadManager.kt#L66)围绕章节 ID 保存 | 借鉴重开后按 ID 重建。微光还须保存用户确认的顺序和版本，不引入自托管服务 |
| Venera · [GPLv3 正文](https://github.com/venera-app/venera/blob/a0eba914f4c2a84ac1bc925adec2baabe920b9be/LICENSE#L1) | [漫画源解析与页面读取](https://github.com/venera-app/venera/blob/a0eba914f4c2a84ac1bc925adec2baabe920b9be/lib/foundation/comic_source/parser.dart#L144)、[图片任务](https://github.com/venera-app/venera/blob/a0eba914f4c2a84ac1bc925adec2baabe920b9be/lib/network/download.dart#L242)、[EPUB 组装](https://github.com/venera-app/venera/blob/a0eba914f4c2a84ac1bc925adec2baabe920b9be/lib/utils/epub.dart#L112) | 学习源与任务解耦。EPUB 的书脊、目录与版式按 W3C 独立验收，不照搬旧示例 |
| HakuNeko · [包声明 Unlicense](https://github.com/manga-download/hakuneko/blob/128f3c771c7d50bf4eec19638d480f133469eca8/package.json#L6) | [章节与页接口](https://github.com/manga-download/hakuneko/blob/128f3c771c7d50bf4eec19638d480f133469eca8/src/web/mjs/engine/Connector.mjs#L640)、[按 connector 排队去重](https://github.com/manga-download/hakuneko/blob/128f3c771c7d50bf4eec19638d480f133469eca8/src/web/mjs/engine/DownloadManager.mjs#L22)、[电子书生成](https://github.com/manga-download/hakuneko/blob/128f3c771c7d50bf4eec19638d480f133469eca8/src/web/mjs/engine/EbookGenerator.mjs#L63) | 按来源限速、章节去重。现成组件绑定其 Web 环境，单个连接器许可还要单查 |
| gallery-dl · [GPLv2 声明](https://github.com/mikf/gallery-dl/blob/856b72931b3a51fda276e557fd6ad1d266db9940/gallery_dl/__init__.py#L6) | [提取器产出队列、目录和 URL](https://github.com/mikf/gallery-dl/blob/856b72931b3a51fda276e557fd6ad1d266db9940/gallery_dl/extractor/mangadex.py#L146)、[ZIP 后处理](https://github.com/mikf/gallery-dl/blob/856b72931b3a51fda276e557fd6ad1d266db9940/gallery_dl/postprocessor/zip.py#L26) | 参考消息分层与已压缩图片直接存储。微光为 GPL-3.0-or-later，暂不将 GPLv2 代码复制、链接或打入微光 |
| Readest · [AGPLv3 正文](https://github.com/readest/readest/blob/11026ee9ebc80157b2883e28b8c482b6781f8722/LICENSE#L1) | [漫画名解析](https://github.com/readest/readest/blob/11026ee9ebc80157b2883e28b8c482b6781f8722/apps/readest-app/src/utils/comicFilename.ts#L20)区分章与卷，[界面分组](https://github.com/readest/readest/blob/11026ee9ebc80157b2883e28b8c482b6781f8722/apps/readest-app/src/app/library/components/ComicFolder.tsx#L44)按 CBZ 判断 | 作为独立成品验收软件。对照测试 v02 c012、中文“第12话”、全角符号和同名番外，不能假定自动归组 |
| QuickJS-NG · [MIT](https://github.com/quickjs-ng/quickjs/blob/1be9d97be830a174ac53ff64fa3d819d264c62df/LICENSE#L1) | [堆与栈限制](https://github.com/quickjs-ng/quickjs/blob/1be9d97be830a174ac53ff64fa3d819d264c62df/quickjs.h#L542)、[中断回调](https://github.com/quickjs-ng/quickjs/blob/1be9d97be830a174ac53ff64fa3d819d264c62df/quickjs.h#L1258) | 可作小型纯计算环境候选，单独使用没有 Breeze 的网络和存储宿主。额度、进程隔离与系统权限分别验证 |

## 5. 许可与证据边界

- [微光声明](../../../pyproject.toml)为 GPL-3.0-or-later。[Breeze 主仓库](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/LICENSE#L1)及 kit 包内有 MPL-2.0。直接引入前逐文件核对原始声明、依赖、修改记录、源码提供方式与适用条件，参考 [Mozilla FAQ](https://www.mozilla.org/en-US/MPL/2.0/FAQ/)。本表是选型筛查，未作法律放行。
- 两个漫画源的公开快照未见根许可文件，[Copy 包描述](https://github.com/deretame/Breeze-plugin-copyComic/blob/297df89826cb50f0c5805bc239123d29056412e0/package.json#L1)、[Komiic 包描述](https://github.com/deretame/Breeze-plugin-komiic/blob/d56b7273d08605f142a1e157e86aab7d978a062a/package.json#L1)及对应发布包未见明确许可。依 [GitHub 仓库许可说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)，不能由仓库公开推断可自由再分发。先做自有协议和合成样本。需要复用插件实现时先取得适用授权，确认修改、分发、品牌、来源规则和依赖范围。不要以用户侧加载替代许可审查。
- [Breeze 官方插件文档](https://breeze-project-org.github.io/plugin-dev-docs/guide/plugin-api-contract/)用于核对字段语义。上游 [README](https://github.com/breeze-project-org/Breeze#readme) 和示例可能先于或晚于包版本。升级时固定新提交、重新核对导出、负例、许可和运行时权限；对同 UUID 不同发布者、版本回退或包摘要突变停止自动更新。
