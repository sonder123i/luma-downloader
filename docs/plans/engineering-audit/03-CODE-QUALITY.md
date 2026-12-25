# 03 代码质量审计 · 重复 / 复杂度 / 异常 / 常量与工具链卫生

> 角色：AI-01（原任务第 6 节共性质量问题）· 日期：2026-12-24 · 基线：`main` @ `7349831460df991b769a8d0bcbab0643299b51ed`
> 数据来源：`.tmp/engineering-audit/AI-01/raw_inventory.json`、`quality_scan.json`、脚本 `inventory.py`/`quality_scan.py`（只读静态）；写入 `data/code-metrics.csv`、`data/refactor-candidates.csv`。**本轮未运行测试套件**；文中“有测试源码覆盖”不代表通过。问题编号对应 `.tmp/engineering-audit/parts/findings-AI-01.json` 的 QUAL-001..008，并交叉 ARCH-003/012/005 等。

## 0. 结论摘要

1. 最突出的质量问题是**按站点复制的图集下载/清理/选择实现**与**经典页面五站近似重复**（QUAL-001，P2）：6 个图集模块的 `report`/`_discard`/`_selection_request`/`_digest` 等逐字相同，`douyin_gallery._download` 与 `x_gallery._download` 79 行 AST 完全相同；`LinkPage` 的 `clean_*_gallery`/`add_*_gallery` 10 个函数约 534 行、相似度 0.85–0.99。
2. **隐私 URL 判定有 3 套实现**、备份损坏处理/URL 归一/合集合并等 helpers 重复（QUAL-002，P2）。`controller._private_url` 与 `preview_bridge._private_url` 完全相同，但与 `queue_privacy.classify` 对 trusted canonical 的例外不同，属于安全规则漂移风险。
3. 复杂度集中在少数大函数：`worker._run` 845 行/245 分支，`controller.enqueueEntry` 288/154，`_on_preview_list` 221/104，`_build_output_confirmation` 179/101；以及 `VideoQueue.enqueue/load`、`_normalize_real_task`、`attachment_parity.plan_attachments/summarize_bundle`、`output_confirmation_plan`、`web_media._download_media`、`updater_bridge._default_download`（QUAL-003，P2）。文件长本身不作为 P1 依据。
4. 宽泛异常较多（`link_downloader` 190 处 except Exception/BaseException；含合理清理重抛与 UI 兜底），但存在把未知编程错误统一降级成通用用户文案且无脱敏异常记录、协议坏行静默丢弃等具体路径（QUAL-004，P2）。
5. 低优先级卫生项：2 个小导入环（QUAL-005）、10 个 Python 文件带 UTF-8 BOM 导致 `encoding='utf-8'` 的 AST 读取失败（QUAL-006）、27 个静态可确认未使用导入（QUAL-007）、枚举/默认值重复硬编码（QUAL-008）。未发现可确认的死模块/死顶层函数候选（保守文本引用检查 0 条；动态调用未穷尽，不断言不存在）。

## 1. 方法与口径

- Python：`ast.parse`（`utf-8-sig`）覆盖 428 个 `.py`；函数归一化去 docstring 后 `ast.dump` SHA1 分组（≥6 行、跨文件）；相似度用 `difflib.SequenceMatcher`（原文与标识符归一化）。
- 异常：`ExceptHandler` 分类为 `type is None`（bare，0 处）、`Name in {Exception, BaseException}`（宽泛），并启发式统计 body 仅 `pass/continue/break/return 常量或 None/单表达式 Call` 的“疑似吞异常”（490 条含大量误报，仅作线索，不逐个定罪）。
- 行号全部由 AST/源码核对；表格中行号均为仓库相对路径。

## 2. 重复代码与重复业务规则

### 2.1 AST 确认的逐字重复函数（节选，完整见 `quality_scan.json.duplicate_functions`）

| 规模 | 函数 | 位置（起行） | 说明 |
| ---: | --- | --- | --- |
| 79 行 ×2 | `_download` | `link_downloader/douyin_gallery.py:588`、`link_downloader/x_gallery.py:671` | 归一化 AST 相同；open_public/响应检查/节流/丢弃/摘要整段复制 |
| 8 行 ×6 | `report` 闭包 | `link_downloader/bilibili_opus.py:539`、`link_downloader/douyin_gallery.py:606`、`link_downloader/instagram_gallery.py:833`、`link_downloader/kuaishou_gallery.py:769`、`link_downloader/x_gallery.py:689`、`link_downloader/xiaohongshu_gallery.py:641` | 进度节流闭包逐字相同 |
| 7 行 ×8 | `_discard` | `link_downloader/bilibili_opus.py:620`、`link_downloader/cover_download.py:140`、`link_downloader/danmaku_download.py:183`、`link_downloader/douyin_gallery.py:686`、`link_downloader/instagram_gallery.py:907`、`link_downloader/kuaishou_gallery.py:849`、`link_downloader/x_gallery.py:763`、`link_downloader/xiaohongshu_gallery.py:721` | 暂存失败清理相同 |
| 12 行 ×3 | `_selection_request` | `link_downloader/douyin_gallery.py:561`、`link_downloader/instagram_gallery.py:796`、`link_downloader/xiaohongshu_gallery.py:593` | 相同 |
| 8 行 ×4 | `selection_url` | `link_downloader/douyin_gallery.py:132`、`link_downloader/instagram_gallery.py:178`、`link_downloader/x_gallery.py:226`、`link_downloader/xiaohongshu_gallery.py:194` | 相同 |
| 6 行 ×4 | `_digest` | `link_downloader/douyin_gallery.py:549`、`link_downloader/kuaishou_gallery.py:716`、`link_downloader/x_gallery.py:639`、`link_downloader/xiaohongshu_gallery.py:585` | 相同 |
| 9 行 ×3 | `_entry` | `link_downloader/douyin_gallery.py:386`、`link_downloader/kuaishou_gallery.py:481`、`link_downloader/xiaohongshu_gallery.py:454` | 相同 |
| 25 行 ×3 | `_merge_groups` | `link_downloader/bilibili_collection.py:323`、`link_downloader/bilibili_favorites.py:339`、`link_downloader/bilibili_space.py:368` | 相同 |
| 21/9 行 | `_learn_aid`/`_entry_aid`/`_media_aid`/`_row_aid` | `link_downloader/bilibili_collection.py:300,462`、`link_downloader/bilibili_favorites.py:578`、`link_downloader/bilibili_space.py:345,536` | 同构 aid 学习 |
| 35 行 ×2 | `_backup_corrupt` | `link_downloader/next_ui/receipt_ledger.py:250`、`link_downloader/settings.py:181` | 损坏文件备份+提示逻辑相同 |
| 17 行 ×2 | `_https_url` | `link_downloader/cover_download.py:42`、`link_downloader/subtitle_download.py:164` | 相同 |
| 15 行 ×2 | `_filename` | `link_downloader/douyin_gallery.py:669`、`link_downloader/kuaishou_gallery.py:832` | 相同 |
| 9/7 行 | `_free_name`/`_decode` | `link_downloader/danmaku_download.py:172,130`、`link_downloader/subtitle_download.py:290,251` | 相同 |
| 13 行 ×2 | `_private_url` | `link_downloader/next_ui/controller.py:250`、`link_downloader/next_ui/preview_bridge.py:39` | 完全相同（见 2.2） |
| 9 行 ×2 | `_task_map`/`_task_table` | `link_downloader/next_ui/attachment_parity.py:1091`、`link_downloader/next_ui/attachments_queue.py:41` | 相同 |
| 16/7 行 | `set_rows`/`set_current`/`set_query` | `link_downloader/ui/episode_picker_model.py:129,157`、`link_downloader/ui/gallery_picker_model.py:110,145`；`link_downloader/ui/episode_picker.py:109`、`link_downloader/ui/gallery_picker.py:312` | 两个选择器控件平行实现 |

### 2.2 近似重复：`LinkPage` 五站函数（QUAL-001）

`link_downloader/link_page.py`：

| 函数组 | 行范围与行数 | 原文相似度（difflib） |
| --- | --- | --- |
| `clean_gallery` / `clean_kuaishou_gallery` / `clean_x_gallery` / `clean_instagram_gallery` / `clean_xiaohongshu_gallery` | 1571–1607 / 1645–1681 / 1709–1745 / 1773–1807 / 1809–1843（37/37/37/35/35 行） | 其余两两 0.85–0.97（标识符归一化 0.84–0.99） |
| `add_gallery` / `add_kuaishou_gallery` / `add_x_gallery` / `add_instagram_gallery` / `add_xiaohongshu_gallery` | 3636–3707 / 3709–3780 / 3782–3856 / 3858–3929 / 3931–4002（72/72/75/72/72 行） | 两两 0.88–0.99（归一化 0.94–0.99） |

合计约 534 行近似代码；经典页面的多站入队/清洗与工作台的 `attachment_parity`/`batch_parity`/站点模块形成双轨（ARCH-004）。现有各站点测试源码覆盖（`test_douyin_gallery.py` 42 测、`test_x_gallery.py`、`test_kuaishou_gallery.py`、`test_cn_social.py` 等），但缺少共享 helper 契约测试和抽取前后等价测试。建议按 `RC-08` 抽公共图集下载/清理 helper，各站只保留元数据解析差异（不改变外部行为）。

### 2.3 重复业务规则：隐私 URL 判定（QUAL-002）

| 实现 | 位置 | 规则范围 |
| --- | --- | --- |
| `queue_privacy.classify`（170 行模块） | `link_downloader/queue_privacy.py:36-170`，`classify` 133-161 | `_parsed/_query_keys/_has_userinfo/_trusted_selection/_private_parts/_trusted_canonical/_placeholder/stored_url/display_url`，含 trusted canonical 例外 |
| 历史重开规则 | `link_downloader/history.py:43-114`（`SIGNATURE_PARAMS`、`reopen_url_for`）、`:240-280`（`_reopen_key`） | 判断 URL 是否可重开/保存为 history reopen key 时的签名参数/敏感形态 |
| `_private_url`（×2 完全相同） | `link_downloader/next_ui/controller.py:250-262`、`link_downloader/next_ui/preview_bridge.py:39-51` | 仅 userinfo / 密码类查询 / fragment / 查询键∩`SIGNATURE_PARAMS`；不含 trusted canonical 例外 |

`VideoQueue.load` 使用 `queue_privacy.classify` 迁移旧任务；controller/preview_bridge 用简化版判定预览缓存与入队来源；history 用另一套 `_reopen_key`。三者目的相关但不一致，**调整隐私口径时容易只改一处**。现有测试源码覆盖：`test_review_queue_d1.py`（7）、`test_review_queue_d1_boundary.py`（3）、`test_review_controller_d1.py`（4）、`test_history.py`（11）等；缺口是统一判定的正反例矩阵与 trusted 例外测试。建议按 `RC-09` 统一到 `queue_privacy` 并补矩阵测试。

## 3. 超大函数与高分支复杂度（QUAL-003）

Python AST 精确统计（`branch` = 函数内 If/For/While/Try/With/BoolOp/IfExp/comprehension/ExceptHandler 节点数，含嵌套；全量 Top30 见 `01-PROJECT-MAP.md` §9）：

| 函数 | 行数 | branch | 行范围 | 主要风险 |
| --- | ---: | ---: | --- | --- |
| `link_downloader/worker.py::_run` | 845 | 245 | 830–1674 | 一个函数内按 operation 字符串分派 expand/inspect/download 各站点、直链/字幕/音频/裁剪/直播及校验发布尾段；新增操作/修某分支易漏 |
| `link_downloader/next_ui/controller.py::enqueueEntry` | 288 | 154 | 4219–4506 | 多来源校验 + 子项勾选 + 音频/弹幕/裁剪 + 输出参数 + 队列提交交织 |
| `link_downloader/next_ui/controller.py::_on_preview_list` | 221 | 104 | 2653–2873 | 列表归一化 + 选集/图集/关注焦点 + 多站点分支 |
| `link_downloader/next_ui/controller.py::_build_output_confirmation` | 179 | 101 | 4726–4904 | 输出计划/冲突/空间/预览文本/条件失效 |
| `link_downloader/next_ui/controller.py::_normalize_real_task` | 177 | 97 | 1525–1701 | 视频/网盘双来源字段、状态/动作/恢复/错误分类混合 |
| `link_downloader/video_queue.py::enqueue` | 186 | 93 | 823–1008 | 校验/去重/命名/输出/事件/调度 |
| `link_downloader/video_queue.py::load` | 151 | 90 | 224–374 | 持久化格式校验/迁移/恢复/清理调度（校验细是资产，但可分阶段） |
| `link_downloader/next_ui/controller.py::_submit_next_pan_chunk` | 188 | 41 | 6767–6954 | 分块提交/回执/重试状态 |
| `link_downloader/next_ui/batch_parity.py::output_confirmation_plan` | 184 | 74 | 388–571 | 预览规则分支 |
| `link_downloader/next_ui/attachment_parity.py::plan_attachments` | 203 | 59 | 608–810 | 附件能力/计划/汇总 |
| `link_downloader/next_ui/attachment_parity.py::summarize_bundle` | 146 | 85 | 1133–1278 | 附件状态汇总 |
| `link_downloader/web_media.py::_download_media` | 202 | 87 | 1117–1318 | 公网传输/校验/重定向/分块 |
| `link_downloader/next_ui/updater_bridge.py::_default_download` | 265 | 96 | 276–540 | 更新包下载/校验/安装桥 |
| `link_downloader/link_page.py::video_parsed` | 253 | 84 | 1952–2204 | 经典页面解析结果清洗/选项/UI 更新 |
| `link_downloader/link_page.py::LinkPage.__init__` | 497 | 9 | 171–667 | 主要是 UI 控件构建（分支少），不以长度判为复杂度缺陷 |
| `link_downloader/download_queue.py::DownloadQueue.__init__` | 228 | 8 | 145–372 | 经典队列控件构建/信号接线（分支少） |

**判定**：长度本身不构成 P1；风险来自“单函数混合多阶段+高分支+多调用方”，影响可读性、漏分支概率与 AI 上下文成本。已有部分规则拆到 `batch_quality`/`media_parity`/`attachment_parity`/`failure_help`，但入口函数未瘦身。建议按 `RC-10` 以 characterization 测试锁定行为后，把 `worker._run` 改为操作分派表 + 共享下载/校验管线，`enqueueEntry` 拆为校验/选项解析/参数组装，`VideoQueue.load` 拆校验器集合，`_normalize_real_task` 拆状态文本/动作/媒体辅助。现有测试源码：`tests/test_worker_phases.py`(6)、`tests/test_output_confirmation_parity.py`(17)、`tests/test_next_ui_integration.py`(30)、`test_queue_regression.py`(20)、`test_queue_v2.py`(9) 等（未运行）。

## 4. 异常处理与可观测性（QUAL-004）

| 类别 | 统计（静态） | 说明 |
| --- | --- | --- |
| bare `except:` | 0 | 未见裸捕获 |
| `except Exception/BaseException`（宽泛） | 210 处：core 80、next_ui 110、scripts 20（另有 ui_next_poc 1、ui 5 计入 swallow 统计） | 其中合理模式：清理后重抛（如 `link_downloader/history.py:323-326,403-405` 的 `except BaseException` rollback+raise）；UI 边界保护（有注释/noqa） |
| 疑似“简单体吞异常” | 490 条启发式候选（core 314、next_ui 122、scripts 47、ui 5、poc 1、android 1；含大量 `pass`/`return None`/日志调用，误报多） | 仅作线索，不逐条定罪 |
| 重复宽泛捕获集中点 | `next_ui/desktop_parity.py` 70+ 处、`link_downloader/next_ui/controller.py` 8 处、`link_downloader/next_ui/updater_bridge.py` 多处 | 桌面/更新桥保护较多，但缺少统一诊断码 |

**具体风险路径**：

1. `link_downloader/worker.py:1725-1728`：`except OSError` 固定文案；紧接 `except Exception: send("error", text="下载引擎发生错误，请重新解析链接后重试。")` —— 未知编程错误（KeyError/TypeError/AttributeError）与普通环境错误不可区分，且未输出异常类型/脱敏堆栈（worker 的 stderr 在 `DownloadJob` 仅 `readAllStandardError` 未解析/展示，`link_downloader/download_job.py:118-119`）。
2. `link_downloader/download_job.py:317-321` 与 `link_downloader/pan_engine.py:301-305`：JSON 行解析失败直接 `continue`/跳过，无坏行计数或诊断，协议损坏变成“没有响应/无结果”。
3. `link_downloader/worker.py:1680-1685`：`LUMA_CORE_UPDATE_DIR` 热更新 override 初始化 `except Exception: pass`，更新异常完全不可见（注释说明不得阻塞启动——可接受但无诊断）；`link_downloader/worker.py:183-188` 镜像排序异常同样静默保留原顺序。
4. `link_downloader/next_ui/controller.py:627-628,3194-3195,5116-5117,5122-5123,5138-5139`：无注释 `except Exception`（部分返回 None/False），状态更新失败无反馈。
5. `link_downloader/next_ui/desktop_parity.py:944-1087` `_shutdown` 等 70+ broad except：退出清理需要容错，但单点失败无汇总，可能遗漏子系统未保存/未释放。

**已有保护**：worker.main 对已知业务异常（`UserError/ClipError/*LookupError/WebMediaError/PlatformError/DownloadError`）先具体处理并带 `diagnostic`（1694-1724）；`DownloadJob.process_finished` 对非零退出/缺结果转固定错误（356-366）；部分 except 带 `# noqa: BLE001 - 原因` 注释；`tests/test_platform_error_propagation.py`、`test_fault_injection.py` 等覆盖部分传播。建议按 `RC-11`：保留 UI/清理兜底但记录脱敏异常类别+阶段，协议坏行计数进诊断，逐步收窄；BaseException 仅清理重抛。

## 5. 硬编码业务常量与隐式协议（QUAL-008 / ARCH-003 / ARCH-012）

| 项 | 重复位置 | 风险 |
| --- | --- | --- |
| 画质上限枚举 | `link_downloader/batch_quality.py:2` `LIMITS=(2160..360)`；`link_downloader/next_ui/batch_parity.py:22` `HEIGHT_LIMITS=(0,2160..360)`；`link_downloader/next_ui/controller.py:156` `_VALID_HEIGHT_LIMITS={0,...}`（用于 5174,5317 校验，不调用 `batch_quality.valid_limit`） | 改档位需改 3 处，模型/校验/UI 易漂移 |
| 窗口默认尺寸 1200×880 / 最小 940×620 | `link_downloader/next_ui/app.py:83-84`、`:172-173`、`link_downloader/__main__.py:66`、`link_downloader/next_ui/qml/Main.qml:11-14` | 四处同步 |
| 操作名/输出模式集合 | `link_downloader/video_queue.py:26-38`（`GALLERY_MEDIA_OPERATIONS`, `QUEUE_OPERATIONS`）、`link_downloader/next_ui/controller.py:155` `_VALID_OUTPUT_MODES`、`:4234-4245` `op_map`、`link_downloader/worker.py:830-1210` 多个 `if operation in {...}`、`link_downloader/download_job.py:135-145` | 新操作需同步队列/控制器/worker |
| 站点映射 | `link_downloader/next_ui/controller.py:180-187` `_GALLERY_MODULES`、`link_downloader/next_ui/preview_bridge.py:54-97`、`link_downloader/gallery_worker.py:11-13`、`link_downloader/gallery_bridge.py:20-21`、`link_downloader/gallery_batch.py:6-9`、`link_downloader/next_ui/attachment_parity.py:341+`、`link_downloader/link_page.py` 每站 2 函数 | 新增一个站点需改 7+ 模块（ARCH-012） |
| 扩展名集合 | `link_downloader/output_plan.py:63-75` `EXTENSIONS`（`EXTENSIONS['download_clip'] = EXTENSIONS['download']` 别名写操作，静态扫描唯一命中的可变模块状态，属初始化良性） | `tests/test_output_confirmation_parity.py` 比对部分 worker 扩展名 |

隐式协议：pan-engine 35 个方法名跨 12+ 模块、无 schema/单请求超时（ARCH-003，`link_downloader/pan_engine.py:277-321,362-372`；`tests/test_next_ui_contracts.py:271-284` 仅 AST 比对 controller 与 pan_page 的 4 个方法参数键）；worker↔DownloadJob 行协议字段约定（`link_downloader/worker.py:515-516`、`link_downloader/download_job.py:313-350`）；QML 上下文属性/槽名（`link_downloader/next_ui/app.py:107-116`、`link_downloader/next_ui/qml/Main.qml:7-9,88-130,157-180`，静态检查未发现缺失 stage/desktop 调用，但键盘/模态状态仍在 QML 与 Python 双层，ARCH-006）。建议按 `RC-03`/`RC-07` 集中协议常量与注册表，补全量契约测试。

## 6. 循环依赖、编码、未使用导入与死代码

### 6.1 循环依赖（QUAL-005，P3）

对 165 个 `link_downloader` Python 模块的 import 图（含函数内导入）做 Tarjan SCC，共 2 个环：

| 环 | 证据 |
| --- | --- |
| `quality_details` ↔ `preview_worker` | `link_downloader/quality_details.py:14` 顶层 `from .preview_worker import size_estimates`（16 行注释称避免循环），`link_downloader/preview_worker.py:114` 函数内 `from .quality_details import build` |
| `download_queue` ↔ `telegram_dialog` | `link_downloader/download_queue.py:393` 函数内 `from .telegram_dialog import TelegramDialog`；`link_downloader/telegram_dialog.py:470,535` 函数内 `from .download_queue import size_text` |

当前通过懒导入不报错，但 helper 归属不清（`size_estimates` 在 preview_worker、`size_text` 在 QWidget 模块）。建议把 `size_estimates` 归入 `quality_details`（或独立纯模块）、`size_text` 移到无 Qt 格式化模块（`RC-12`）。

### 6.2 UTF-8 BOM（QUAL-006，P3）

实测 10 个已跟踪 `.py` 文件以 `EF BB BF` 开头（3 业务：`link_downloader/output_confirmation.py`、`link_downloader/output_verify.py`、`link_downloader/transfer_metrics.py`；7 测试：`tests/test_completed_history.py`、`test_cover_usage.py`、`test_failure_panel.py`、`test_history_relocate_store.py`、`test_parity127_b7_order_download.py`、`test_transfer_flow.py`、`test_video_directory_core.py`）。本次扫描首次用 `encoding='utf-8'` 调 `ast.parse` 对这 10 个文件全部报 `invalid non-printable character U+FEFF`，改 `utf-8-sig` 后正常。Python 运行时不受影响；`.editorconfig` 仅 `charset = utf-8` 未约束无 BOM。建议去 BOM 并在 `.editorconfig`/CI 加检查（`RC-12`）。

### 6.3 未使用导入（QUAL-007，P3）

AST 绑定引用检查（排除 `__future__ annotations`）得 27 个未引用名，其中 3 个在 `ui_next_poc` 原型。已逐项核对例：`link_downloader/next_ui/controller.py:8 os`、`:22 batch_quality`、`:42 output_plan`、`:60 settings_path` 全文件各仅出现 1 次（导入行本身）；`link_downloader/media_binding.py:8 QVBoxLayout/QLabel`、`link_downloader/next_ui/batch_parity.py:20 gallery_batch`、`:401 video_queue`、`link_downloader/xiaohongshu_gallery.py:28 posixpath`、`:34 unquote`、`link_downloader/kuaishou_gallery.py:28 unicodedata`、`link_downloader/core_update.py:32 Iterable`、`link_downloader/pan_page.py:6 QFrame`、`link_downloader/public_network.py:112 ProxyError`、`link_downloader/queue_publish.py:23 product_check`、`link_downloader/toast_popup.py:21 QEvent`、`link_downloader/ui/gallery_picker.py:30 normalize_rows`、`link_downloader/ui/video_details.py:20 MAX_DESCRIPTION`、`link_downloader/output_confirmation.py:2 Path`、`link_downloader/next_ui/share_scanner.py:5 Callable` 等。未做动态引用穷尽（上述为普通模块/常量，无插件/字符串导入迹象）；建议随卫生批清理并考虑增量 lint（`RC-12`）。

### 6.4 死代码/未使用依赖/全局状态

- **死模块/死顶层函数候选**：对 `link_downloader/**/*.py` 顶层函数与模块 basename 做全仓文本引用（含 tests/docs/QML/JSON/scripts），未发现零引用顶层函数或模块（0 条）；保守结论为“未发现可确认候选”，不排除动态分派/字符串导入造成的隐藏使用，未做运行时穷尽。
- **未使用依赖**：`pyproject.toml` 声明 5 个直接依赖均在源码/脚本有引用（`qrcode` 可选导入于 `link_downloader/bilibili_login_page.py:41`，`zxingcpp` 于 `import_links.py`，`yt_dlp_ejs` 由 `link_downloader/core_update.py`/校验脚本引用），未发现完全未用依赖。Android 依赖未做正式工具静态未用检查（未装 Android Lint 运行）。
- **隐式全局/可变状态**：Python 模块级 dict/list/set 168 处，运行时可变仅 `output_plan.EXTENSIONS['download_clip']` 初始化别名（良性）；真正的共享可变状态是实例/类静态字段：controller 268 私有属性、`VideoQueue` 多字典/集合、`PanEngine.callbacks`（`link_downloader/pan_engine.py:222-223,277-288`）、Android `TransferService` 静态 `pending/queue/socketCloser/activeHandles`（`android/src/app/link/mobile/TransferService.java:25-49`）与 `LinkViewModel` 可变字段（`android/compose/app/link/mobile/LinkViewModel.kt:200-218`），已分别列入 ARCH-001/002/003/007/008。
- **BaseException 捕获**：`link_downloader/history.py:323-326,403-405` 等为 rollback/close 后重抛，属合理模式；`link_downloader/bilibili_opus.py:604`、`link_downloader/cover_download.py:172`、`link_downloader/danmaku_download.py:250`、`link_downloader/douyin_gallery.py:663`、`link_downloader/instagram_gallery.py:890` 等 `BaseException` 也多为清理后重抛（静态 AST 简单体列表未显示此前吞掉）；未逐个运行验证。

## 7. 测试保护与缺口（按质量问题）

| 问题 | 现有测试源码（本轮未运行） | 缺失测试 |
| --- | --- | --- |
| QUAL-001 图集/经典站点重复 | `tests/test_douyin_gallery.py`(42)、`test_x_gallery.py`、`test_kuaishou_gallery.py`、`test_instagram_gallery.py`、`test_xiaohongshu_gallery.py`、`test_bilibili_opus.py`(6)、`test_cn_social.py`、`test_batch_b_details_gallery.py` | 共享下载/清理 helper 契约测试；抽取前后等价测试 |
| QUAL-002 重复规则 | `tests/test_review_queue_d1.py`(7)、`test_review_queue_d1_boundary.py`(3)、`test_review_controller_d1.py`(4)、`test_next_ui_receipt_ledger.py`(11)、`test_history.py`(11)、`test_cover_download.py`、`test_subtitle_download.py` | 统一私有 URL 判定正反例/trusted 例外矩阵；共享备份/文件名/合并 helper 单测 |
| QUAL-003 超大函数 | `test_worker_phases.py`(6)、`tests/test_output_confirmation_parity.py`(17)、`tests/test_next_ui_integration.py`(30)、`test_queue_regression.py`(20)、`test_queue_v2.py`(9)、`test_parity127_*.py` | 按 operation 的 worker 分派表测试；enqueueEntry 校验矩阵；输出确认分阶段测试 |
| QUAL-004 异常/可观测 | `test_platform_error_propagation.py`、`test_worker_phases.py`、`test_fault_injection.py`、`test_business_audit_regressions.py`(11) | 未知异常脱敏诊断码/记录测试；畸形协议行诊断测试 |
| QUAL-005 循环导入 / QUAL-006 BOM / QUAL-007 未使用导入 | 相关模块单测（`test_quality_details.py`、`test_telegram_dialog.py`、`test_preview_service.py`、`test_completed_history.py` 等） | 独立导入 smoke、BOM 检查、AST/增量 lint |
| QUAL-008 常量重复 | `tests/test_output_confirmation_parity.py`、`tests/test_next_ui_contracts.py`、`test_queue_v2.py` | 单一枚举来源一致性测试 |
| ARCH-003/004/012 关联 | `tests/test_next_ui_contracts.py`(44)、`test_parity127_pan_bridge.py`(40)、`test_parity127_pan_task3.py`(12)、`test_task_delete_parity.py`(4) | 全客户端 IPC 契约清单、双 UI 规则对比、站点注册表遍历 |

## 8. 覆盖与未验证

- 已覆盖原任务第 6.3 节全部类别：重复代码/重复规则、超大函数、高复杂度分支、循环依赖、过度共享可变状态、隐式全局/初始化顺序、过宽/静默异常、硬编码常量、隐式跨模块协议、死代码候选、未使用依赖、难测全局/静态状态。
- 未验证：未运行任何测试/覆盖率统计（不编造百分比）；Kotlin/Java/Compose 的复杂度和异常扫描未做同等 AST 级分析（本报告结论以 Python 实测为准；Android 侧见 02 报告及 ARCH-007..011）；死代码仅做保守文本引用；未联网查外部许可/工具最佳实践。
