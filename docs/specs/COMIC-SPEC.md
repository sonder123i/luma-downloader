# 漫画与多引擎功能规格（M02–M07）

[返回文档导航](../README.md) · [多引擎契约草案](../plans/multi-engine/CONTRACT.md) · [路线图](../plans/multi-engine/ROADMAP.md)

## 1. 架构与模块映射

| 层 | Windows 实现 | Android 实现 |
| --- | --- | --- |
| 输入与导入 | `link_downloader/comics/importer.py` | `ComicPublishBridge.importTree`（SAF `OpenDocumentTree`） |
| 数据模型 | `link_downloader/comics/model.py`（沿用 M01 `comic-plan-v1` 分组/章/页身份） | `android/src/app/link/mobile/ComicPlan.java` |
| 章节选择 | `link_downloader/comics/selection.py` | `ComicSelection.java` + `ComicController` |
| 输出计划 | `link_downloader/comics/plan.py`（预览与实际运行共用） | `ComicPlan.buildPlan` |
| CBZ 输出/校验 | `cbz.py`（`ZIP_STORED`、包根补零命名、重开 CRC/摘要核对） | `ComicArchive.writeCbz` / `verifyCbz` |
| EPUB 3.3 输出/校验 | `epub.py`（mimetype 首条不压缩、OPF/nav/spine、固定版式、LTR/RTL） | `ComicArchive.writeEpub` / `verifyEpub` |
| 可恢复本地导出 | `runner.py`（同卷原子无覆盖发布、token 归属暂存、持久账本） | `ComicArchive` + `ComicPublishBridge.publishArchive` |
| 来源接口 | `sources/base.py`（`ComicSource` / `SourceRegistry` 独立开关） | `ComicSource.java` |
| 真实来源 | `sources/mangadex.py`（官方公开 API） | `ComicMangaDex.java`（官方公开 API） |
| 下载与断点 | `download.py`（逐页缓存指纹、单页重试、代次隔离、历史回执） | `ComicDownloadJob.java` + `ComicController` |
| 成品发布 | 同卷 `os.rename` 独占重命名（冲突自动 ` (n)` 编号） | 复用 `Publication` 状态机（`ComicStore`：MediaStore `IS_PENDING` → SHA-256 回读核对 → 独占改名 `Download/LumaComics/`） |
| 界面入口 | 微光工作台顶部“漫画”路由（`ComicBridge` + `ComicWorkspace.qml`） | 底部/宽屏导航“漫画”标签（`ComicController` + `ComicScreen.kt`） |

## 2. 开关与回退语义

- `enabled`（漫画功能总开关）：关闭后禁止开始新的导入、成书或在线下载；**已有任务记录、已下载成品库与“打开/所在位置”操作保持可用**，可随时重新开启。
- `onlineEnabled`（在线来源开关）：关闭后禁止在线搜索、刷新目录与新增在线下载，不影响本地图片成书与既有成品。
- 不修改视频、图集、网盘任务格式、队列白名单或 `TaskIndex`；Android 漫画使用独立 SharedPreferences `linkComicPrefs` 与独立 `Download/LumaComics/` 目录。

## 3. 输出契约

- 默认本地导入支持 `.jpg/.jpeg/.png`；损坏、HTML 伪装、超限像素（默认单图 ≤ 5000 万像素）或非 JPEG/PNG 文件记录为问题项，**含问题项的章节禁止直接成书**。
- CBZ：每话独立 `.cbz`，页码 4 位补零（`0001.jpg` / `0002.png`），`ZIP_STORED` 保留原始压缩图片字节，输出后重开逐项核对 SHA-256。
- EPUB 3.3：包内路径 `OEBPS/content.opf`、`OEBPS/nav.xhtml`、`OEBPS/pages/pXXXXX.xhtml`、`OEBPS/images/pXXXXX.*`；`page-progression-direction="ltr|rtl"` 表达阅读方向，**图片页序不变**；`urn:uuid` 按标题/语言/方向/页摘要确定性生成；不嵌入外部链接、脚本、凭据或图片请求 URL。
- 冲突：默认自动编号避让（`name (1).cbz`），绝不覆盖已存在文件；不使用硬链接/移动源图方式，源目录文件保持不变。

## 4. 真实来源：MangaDex

- 仅使用 MangaDex 官方公开 API（`api.mangadex.org`）及官方图片节点（`uploads.mangadex.org`、`*.mangadex.network`）。所有请求通过现有 `web_media` 公网地址/重定向/大小校验通道，统一可识别 UA 与每源限速（≥350ms 间隔，首轮单并发）。
- 分组：`lang:<语言>`（如 `lang:zh`、`lang:en`）；章节身份：MangaDex 章节 UUID（保留字符串前导零语义）。不存在或已下架章节返回 `chapter_missing`，**不回退第 1 话**。
- 外部托管（externalUrl 非空）或零页章节标记不可直接下载。
- 下载页清单与来源声明页数不一致时拒绝成书（`missing_pages`）；返回图片必须经真实格式校验（拒绝 HTML、截断图、超限像素）。
- 用户在使用来源内容时需遵守 MangaDex 使用条款与相应作品的发布许可，仅下载自己有权获取的内容。
