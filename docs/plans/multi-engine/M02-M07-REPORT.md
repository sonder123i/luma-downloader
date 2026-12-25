# 漫画功能 M02–M07 开发与验收报告

> **R01 收尾更新（2026-12-25）**：书架→`ComicBridge.selectChaptersByKeys` 精确选章直推与订阅/自动化 `enqueueSmartItem` 已接线；`retryTask` 已保留显式分卷并取消暂停旧任务、缓存路径已哈希化、空选择动作已拒绝；独立只读复核 P1 已修复并补回归；`android/hs_err_pid*.log`、`replay_pid*.log` 残留已清理。历史「部分接入 / retryTask 用原参数」等表述以 [R01 统一报告](../release-r01/REPORT.md) 为准。

日期：2026-12-25 · 仓库 `E:\link`（直接使用现有含未提交/未跟踪改动的工作树，未执行 `git reset`、`git clean` 或任何提交/推送）。

## 0. 基线与保护确认

- M01 双端 77 例契约保持原样通过：Python `model_real=77`、JVM `java_cases=77`；样本 SHA-256 未变。
- 已交付正式产物未被覆盖（SHA-256 实测一致）：
  - `dist/LumaDownloader-0.1.0-win64-portable.zip`：`eee96a85…812d`
  - `dist/Luma-Setup.exe`：`9d143501…0fd6`
  - `dist/android/Link-0.11.0-a11-release.apk`：`4165bb16…8358`
- 未生成新正式签名包、未修改注册表/快捷方式/既有安装、未操作 MuMu、未对当前运行中的模拟器或任何真机执行安装或写入操作。
- 本次 Android 新构建仅产出隔离 Debug 测试包：包名 `app.link.mobile.mcomic`（经 `aapt dump badging` 核对），位于 `build/multi-engine/Link-mcomic-Debug-isolated.apk`（SHA-256 `6d9aa53b277d79dff1476235e2c5c6edcf372afd0adb9da25ad5df118076ae50`）。按规则保留在 `build`，未放入 `dist` 冒充正式交付。

## 1. 阶段状态表（严格区分离线 / 模拟 / 实测 / 受阻）

| 阶段 | 已实现内容 | 自动化测试 | 实际环境验收 | 剩余问题 | 放行建议 |
| --- | --- | --- | --- | --- | --- |
| M01 契约回归 | 沿用既有 M01 契约、77 例、18 字段结果白名单 | Python 77/77 + 22 校验负例 + 87 篡改检查；JVM 77/77 + 全部反证注入 | 无（纯契约） | 无 | 已离线通过 |
| M02 Windows 本地成书与 CBZ | 本地目录/多章子目录导入、JPEG/PNG 纯流式 CRC/zlib 像素长度与 JPEG 标记校验、自然排序、链接/目录联接拒绝、像素与页数上限、CBZ 每话独立 `ZIP_STORED` 补零、重开逐项摘要核对、冲突避让、取消/恢复/账本、部分失败保留成功章节 | `test_comic_local` 11 项 + `test_comic_edge_scale` 4 项 + `test_comic_review_fixes` 4 项（含 160 页合成任务、100 话计划、长条/混合尺寸、满盘注入） | **阅读器通过（Honeyview 5.53）**：真实打开 CBZ 并翻页至 `0012.jpg [12/12]`；**Breeze 导入受阻**（本机未安装 Breeze 阅读器） | 显式分卷草稿在 UI 为等分草稿；Breeze 导入需安装该软件后补测 | 离线通过 + 部分阅读器实测；可开放本地 CBZ 功能 |
| M03 EPUB 3 导出 | 单话/合卷/显式分卷、封面、标题/作者/语言/唯一 UUID/dcterms:modified、nav 目录、独立页 XHTML 与 viewport、`pre-paginated`、LTR/RTL（不倒转图片顺序） | 两端自研 `verify_epub` + 损坏/错路径反例 | **EPUBCheck 5.4.0 实测 0 error**（合成书与 MangaDex 真实书均通过，含 Java 生成 EPUB）；**Readest 0.12.26 实测通过**：导入书库、封面与 12 页高清原图渲染、键盘翻页（1/3 → 2/3）、目录点击跳章（→ `6 / 12`）均验证（截图与 JSON 在 `build/multi-engine/`） | 无 | EPUB 导出已离线及阅读器实测通过 |
| M04 Android 本地成书与双端一致性 | 纯 JVM `ComicPlan`/`ComicSelection`/`ComicImage`/`ComicArchive`；SAF 目录导入（不申请存储权限）；`ComicStore` 复用 `Publication` 状态机（`IS_PENDING`、SHA-256 回读核对、`Download/LumaComics/` 独占避让、D-PUB-01 重建保护）+ 独立 `linkComicPrefs` 命名空间（不污染旧视频任务索引） | `ComicLocalChecks` 14 断言、`ComicOnlineChecks` 68 断言；`check_publication`（17 场景）与 `check_recovery`（60 项）通过 | **双端解包一致性通过**：同一合成样本在 Windows Python 与纯 JVM Java 分别生成 CBZ/EPUB（LTR/RTL），解包后页序、页数、每页 SHA-256、阅读方向与 EPUB UUID 完全一致 | Android 模拟器/真机安装与 SAF 点击未实测（未获设备授权）；正确 MIME `application/vnd.comicbook+zip` 与 `application/epub+zip` 已加入 `MediaPublication` 与 `ComicStore` | 离线及构建层通过；模拟器/真机通过待授权补测 |
| M05 来源接口与插件宿主 | `ComicSource` / `SourceRegistry` 统一接口（能力、识别、搜索、详情/目录、页面清单、取图、错误码、取消、独立启用/禁用）；合成来源 `SyntheticSource`（两书、同名番外、前导零 ID、错章回退、缺页、限流 429、403、超时、源停用）；宿主路线实验与文档 | `test_comic_sources` 中合成隔离、跨源拒绝、前导零区分、禁源不影响旧账本全部通过 | QuickJS-NG v0.19.0 实测：默认无 `std`/`fetch` 全局、冷启动解析中位 14.75ms、死循环 1.5s 进程强杀中止、arm64 交叉编译通过（`M05-HOST-EXPERIMENT.md`）。**P2 真机 JS 宿主未执行**（生产未采用 JS VM） | 未运行第三方插件包（缺再分发许可） | 自有原生适配器路线离线通过；JS 插件宿主实验结论保留，不进安装包 |
| M06 首个真实来源 MangaDex | 官方公开 API 适配（搜索、详情、封面/作者/简介、按语言分组目录、正/倒序、页清单 `at-home` 白名单 `*.mangadex.network`、图片字节校验、缺页拒绝、不回退第 1 话）；Windows 与 Android 各自实现 | `test_comic_sources`（FakeTransport 负例、缺页、HTML 图、错章）+ Android `ComicOnlineChecks` 68 项 | **真实来源通过（Windows 公网直连）**：搜索→目录（9 个语言分组、399 条）→指定第 15 话（12 页）→首图（4.48 MB JPEG）→整话 CBZ（12 页核验）→缓存复用生成 RTL EPUB（6.94s，EPUBCheck exit 0）→不存在章节返回 `chapter_missing`（零图片请求）→来源停用返回 `source_disabled` 且历史保留。报告存于 `build/multi-engine/m06-real/m06-real-report.json` | Android 端 MangaDex 适配器仅过 FakeTransport 离线测试，未在设备上跑真网；国内候选（包子/Copy4000/再漫画）未接入（许可未明或站点不稳定，Copy4000 首页 10s 超时） | Windows MangaDex 真实来源通过；Android 在线真机验证受阻（待设备授权） |
| M07 双端产品集成 | 详情卡片（封面 URL/作者/来源/状态/简介，未知标待定）、分组/筛选/正倒序/范围/全选/反选/清空/撤销/仅选未下载（仅按回执与文件存活判定）/隐藏已选计数/刷新保留 ID、输出确认单（与实际运行同一 `build_output_plan`/`ComicPlan.buildPlan`）、任务页（当前章节、页数、状态、暂停/恢复/取消/重试/打开/所在位置）、成品与历史页、漫画功能总开关与在线源开关 | Windows `test_comic_bridge` + 离屏完整流程（4 章导入 → 预览不勾选 → 筛选隐藏 4 → 清空归零 → 撤销恢复 → 确认单 EPUB RTL → 导出成功 → 关闭总开关后任务与历史保留）；Android `lintDebug` 0 新告警 + `assembleDebug` 成功 | Windows 离屏截图 0 QML 告警（`build/multi-engine/windows-ui-acceptance/`），人工复核截图修复了黑底按钮、空态误显、CheckBox 选中样式与下拉样式 | Windows 无内置阅读器（按任务要求用系统外部打开）；Windows 漫画任务与既有视频队列独立并行（互不影响旧队列）；原 Ctrl+1～4 快捷键契约保持不变 | Windows UI 离屏通过；Android UI 编译/Lint 通过，设备操作待授权 |

## 2. 架构决策与与提示词默认假设的差异说明

1. **首个真实来源选择了 MangaDex 而非国内三候选**：任务第 10.4 节要求真实端到端验证，而第 10.1 节要求许可与下载权限明确。包子漫画普通版跳转 `cn.bzmgcn.com`、Copy4000 本机 10s 连接超时、再漫画涉及账号/高清数组权限，三者 Breeze 插件均无明确再分发许可；MangaDex 提供官方公开 REST API、明确无需登录即可公开获取的章节、可识别 UA 与接口配额（可合规限速），因此首选用其打通真实全链路。国内三源保留在来源协议下作为后续候选（不伪造验证结果）。
2. **插件宿主采用自有原生适配器**：QuickJS-NG 纯函数脚本解析器经测试可行（14.75ms 冷启动、默认无文件与网络 API、arm64 可编译），但需进程隔离与 Base64 二进制搬运。生产源码只用自有原生适配器，避免第三方脚本任意代码执行面，保留统一 `ComicSource` 协议供未来接入受限脚本宿主。
3. **CI 测试分组**：项目 `test_gate.py` 把 `ci.yml` 模块列表与 `GROUP_SPECS` 硬编码绑定。为不破坏现有门禁契约，本轮未改 `ci.yml`/`gate.py` 的 CI 分组，而是更新了 `windows-test-inventory.json`（`modules=212`，新增 5 个 `tests/test_comic_*.py` 如实登记在 `neither` 未接 CI 列），并在 `android/build.gradle.kts` 的 `offlineJvm` 门禁任务中接入了 `check_comic_plan_contract`、`check_comic_local`、`check_comic_online`。
4. **Windows 漫画队列**：漫画任务由独立 `ComicBridge` 线程池执行、在“漫画 → 漫画任务”页显示进度，未改写 7700 行 `controller.py` 与 `video_queue` 的旧任务字段，确保旧视频/网盘/图集任务格式与回归零影响（已跑通相关旧回归测试）。

## 3. 测试证据与命令

以下命令均从 `E:\link` 运行，退出码 0：

- `.\.venv\Scripts\python.exe -B -m unittest tests.test_comic_plan_contract tests.test_comic_local tests.test_comic_sources tests.test_comic_edge_scale tests.test_comic_bridge`（36 项测试方法，另 M01 样本 77 例）；加 `tests.test_comic_cross_platform` 共 37 项通过。
- `.\.venv\Scripts\python.exe -B -m unittest tests.test_comic_cross_platform`：Windows 与 Java 解包语义完全一致，两端 EPUB 均过官方 EPUBCheck 5.4.0。
- `.\.venv\Scripts\python.exe -B android/tests/check_comic_plan_contract.py`：`cases=77 java_cases=77`
- `.\.venv\Scripts\python.exe -B android/tests/check_comic_local.py`：`PASS ComicLocalChecks 14 checks`
- `.\.venv\Scripts\python.exe -B android/tests/check_comic_online.py`：`PASS ComicOnlineChecks 68 checks`
- `.\.venv\Scripts\python.exe -B android/tests/run_jvm.py --suite all`：`3 PASS / 0 FAIL`
- `.\.venv\Scripts\python.exe -B android/tests/check_publication.py`、`check_recovery.py`：17 场景 + 60 项通过。
- 旧功能回归：`QT_QPA_PLATFORM=offscreen` 下 `tests.test_queue_regression tests.test_core_update_prefs tests.test_share_routing_contract tests.test_next_ui_contracts` 73 项通过；`tests.test_next_ui_motion tests.test_next_ui_integration` 66 项通过。（首轮曾因新增 Ctrl+5 快捷键触发旧快捷键契约断言失败，已撤回该快捷键映射，不改弱旧断言。）
- Android 构建：`lintDebug assembleDebug`（`-PlinkAppId=app.link.mobile.mcomic --offline`）BUILD SUCCESSFUL，`Lint found no new issues`。
- `.\.venv\Scripts\python.exe -B scripts/windows_test_inventory.py --write` 与 `--check` 通过；`scripts/scan_leaks.py` 0 issues；`scripts/workspace_audit.ps1` 0 issues。

## 4. 集中授权申请清单（未授权项保持未验证，不推算通过）

1. **Android 设备授权**：将隔离测试包 `build/multi-engine/Link-mcomic-Debug-isolated.apk`（包名 `app.link.mobile.mcomic`，独立于已交付正式包 `app.link.mobile`）安装到指定专用模拟器（当前在线 `emulator-5586` 非本轮启动，需确认归属）或授权测试真机，执行：SAF 选目录导入、CBZ/EPUB 生成发布、断点与强停恢复、同名避让、在线 MangaDex 真网搜索/下载、外部阅读器打开（含无阅读器提示）。**最小确认动作：指定可安装该测试包的目标序列号。**
2. **Breeze 阅读器验证**（可选）：若需核对“CBZ 导入 Breeze 页序”，需提供 Breeze 桌面版安装位置或授权安装便携副本。
3. **国内漫画源接入**：若要接入包子漫画普通版 / Copy4000 / 再漫画，需先确认对应内容获取权限与站点许可，并授权真实网络访问（Copy4000 当前本机连接超时）。本轮已完成来源协议与 MangaDex 端到端打通，不阻塞后续扩展。

## 5. 独立联合复核与修复记录

本轮按规则执行了一次独立联合复核（独立只读代理审查双端漫画核心模块）。复核发现 **1 项 P0 + 9 项 P1**，主控已逐项核实并全部修复：

| 编号 | 严重度与问题 | 修复措施与验证 |
| --- | --- | --- |
| P0-1 | 在线目录阶段 `pages` 为空，复用了本地成书 `complete()` 判定，导致双端在线“确认并开始”按钮永久禁用 | `plan.py` 与 `ComicPlan.buildPlan` 区分“目录阶段可下载性（非 local 来源、无 issue、非 0 声明页即可提交）”与“打包阶段逐页校验”。新增 `test_p0_online_catalog_is_submittable_without_pages` 与 Android `ComicReviewChecks` 断言通过 |
| P1-1 | Windows 在线任务账本写在子目录 `tasks/<id>/history.json`，Bridge 却读 `comic-history.json`，且合卷不写回执、使用 `hash()` 不稳定 key | 新增 `shared_history` 注入共享账本；所有模式（含合卷/分卷）按实际完成章节写独立回执行（`chapterKeys` 对应路径存活校验），record key 改用 SHA-256 摘要；重启后已下载与历史可正确读取（`test_p1_1` 通过） |
| P1-2 | 旧代次未退出时 `retry_failed` 并发启动新代次，`stale_ignored` 被当作普通失败写入新账本；UI `retryTask` 篡改当前浏览作品 | `retry_failed` 检测运行中 worker 直接拒绝（`task_busy`）；旧代次遇到 `stale_ignored` 或 attempt 不匹配立即静默返回，不写失败/状态/账本；Bridge `retryTask` 用原参数创建全新任务对象，不改动当前浏览状态（`test_p1_2` 通过） |
| P1-3 | Android `dispose()` 未设置本地任务的 `cancelFlags`，协程取消后 IO 打包/发布仍继续写入公共目录 | `dispose()` 先给所有 `jobHandles` 加入 `cancelFlags` 再取消 jobs/scope；本地与在线发布前均执行 `coroutineContext.ensureActive()` 并检查 `cancelFlags`，捕获 `CancellationException` 时清理暂存并直接抛出 |
| P1-4 | Android 合卷下载顺序按用户勾选先后而非正序；合卷回执用逗号拼接导致单章已下载匹配不上 | `ComicDownloadJob` 按 `defaultChapterOrder` 正序排序；回执按章节逐条记录（同一成品路径/SHA-256），`ComicController` 严格按文件名匹配并逐章拆分记录 |
| P1-5 | SAF 导入文件名净化碰撞覆盖缓存图（`01:02.jpg` 与 `01*02.jpg`），`.`/`..` 风险 | 缓存图改用 UUID 随机唯一文件名（保留原扩展名），目录重名自动追加序号，显式跳过 `.`/`..` 并加固 `sanitize` |
| P1-6 | `ComicSelection.clear()` 撤销快照存成空集；`ComicImage` 使用 `static lastH` / `expectedRaw` 导致并发校验串数据 | `clear()` 先存快照再清空；`ComicImage` 改为纯局部变量返回 `int[]{w,h}`。新增 4 线程并发 PNG 校验测试（`ComicReviewChecks` 13 项断言通过） |
| P1-7 | 打包/写页阶段不响应暂停；兜底异常文本可能带地址参数 | `ExportRunner` 与 `ComicDownloadTask` 的 writer `cancel_check` 均支持暂停阻塞等待，暂停期间不发布未写完单元；Bridge 兜底异常只显示异常类名不拼 `str(exc)` |
| P1-8 | Windows 小数章排序按点拆整数（把 12.10 当 12 章 10 节），Android 用 BigDecimal 数值比较，两端顺序不一致；无标题番外重名 | Windows 改用 `Decimal` 与 `BigDecimal` 相同的数值规则（`chapter_number` 原值排序，12.10 = 12.1 < 12.2，已验证 Java BigDecimal 与 Python Decimal 顺序一致）；无编号番外标题附短 UUID 后缀区分；`get_pages` feed 查询补 `order[chapter]=asc` |
| P1-9 | OPF `<meta name="cover" content="..."/>` 属 EPUB 2 遗留写法 | 实测 EPUBCheck 5.4.0 原写法也是 0 error 0 warning（封面已由 manifest `properties="cover-image"` 正确声明），仍采纳清理移除该冗余行并在 `verify_epub` 增加 EPUB 3 meta 属性断言 |

### 复核修复后复跑结果

- Python 漫画全套：`test_comic_cross_platform`（跨端解包一致性）+ `test_comic_review_fixes`（4 项复核回归）+ M01 契约 + 本地/CBZ/EPUB/来源/边界/Bridge 共 **41 项测试全部通过**。
- Android 纯 JVM：`ComicLocalChecks` 14 项 + `ComicReviewChecks` 13 项 + `ComicOnlineChecks` 68 项全部通过。
- Android Gradle：`assembleDebug`、`lintDebug`（0 新告警）、`offlineJvm`（含 3 个漫画套件与全部旧 JVM 门禁）退出码均为 0。
- 构建过程中曾出现一次 Gradle JVM native OOM（本机可用物理内存 3.24 GB 时 C2 编译线程分配失败，非测试逻辑失败），通过给测试 JVM 设 `-Xmx256m` 并分步运行后全部通过，残留 `hs_err_pid*.log` / `replay_pid*.log` 已清理。

