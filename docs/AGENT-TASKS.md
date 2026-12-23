# 分工与代理任务 · AGENT-TASKS

> 2026-12-14 CN6.5 · #109 双基线合并完成。以 C32 为主线，逐模块并入 CN1–CN5、M4/M6、赞赏码入口与全部独有测试，保留 Orca 与 C09–C31。103 个测试模块、1761 项通过（2 项跳过）；证据 `.tmp/cn65-modules/`。C33 便携包与源码包已生成，记录见 `LINK-HANDOFF.md`、`docs/LINK-NEXT.md`、`docs/history/CN65-MERGE.md`。引擎升级已完成本地隔离验证：锁文件切换到 v2.8.1 pan-engine（`465eb327…`），C34 候选包隔离验证通过，158 项引擎相关与 46 项相邻测试通过；C33 旧引擎包保留回退。下一步：真实公开样本与授权网盘账号验收，再决定客户端是否开放 PikPak 提供方。

> 2026-12-14 CN6 · #108 国内平台短链接入完成离线验收。主控负责 `domestic_short_links.py`、`web_media.resolve_public_redirect`、worker 展开与回退、LinkPage 路由、GallerySession 内存上下文、测试和 C32 Windows 包。证据 `.tmp/cn6-regression.log`、`.tmp/cn6-short-tests.log`、`.tmp/cn6-verify.log`。模拟 272 项通过；真实小红书样本跳转到 `/login` 或 `/404`，真实短链解析与成品下载未验证；具体接手记录见根目录 `LINK-HANDOFF.md`。

> 2026-12-12 最新进展 · #87 C11 已验 40/40。#88 C12 主控负责 transfer_metrics、worker、web_media、download_job、video_queue、download_queue 和 test_transfer_flow。C12-T 低成本 High 独立负责 tests/test_transfer_metrics.py 与 .tmp/c12-tests。

## #86 实际执行（优先于下方起始分派）
C09-D 七份文档与 C09-T test_output_plan.py 已落地，主控真实模块验证 29/29。O13–16 仅限 ORCA-PHASE4 白名单。主控负责 output_plan、output_verify、output_confirmation、link_page、worker、download_job、video_queue、download_queue、test_output_pipeline 和便携包；主控验收 138 项通过，O16 演示初版视口与附件计数不一致，已要求修正。结果见 PROJECT-STATE。CodeBuddy 派发回执仅证明 routing group 与请求档位。

---

2026-12-12 · 主控为 Codex（#86），独立开发/文档/测试为 CodeBuddy DeepSeek V4.1（routing high）· **以下全部标记为开发中，任何一方都不得报完成或宣称达标**

## 1 角色总览

| 角色 | 负责 | 不负责 | 当前状态 |
|---|---|---|---|
| #86 Codex 主控 | 架构、安全、核心队列、FFmpeg 集成、审查、打包 | 不在独立组件白名单内新增文件；不代替独立测试下结论 | **开发中** |
| CodeBuddy DeepSeek V4.1（routing high） | O13–O16 独立开发；C09-D 文档；C09-T 独立测试 | 不改共享页、核心、主题、依赖；不打包；不接管真实页面 | **开发中** |

主控统一修改共享入口、约定字段与异常行为；独立侧在约定范围内完成全部细节与常规测试，停在交接点。跨文件改协议先提交接口差异和调用示例，由主控合入（[ORCA-PLAN.md](plans/ORCA-PLAN.md) 第 7 节、[ORCA-PARITY.md](ORCA-PARITY.md)「责任边界」）。

## 2 #86 主控任务（开发中）

1. **架构与接口冻结**：维护 [ARCHITECTURE.md](architecture/ARCHITECTURE.md) 的模块归属与契约；对 O13–O16 冻结 `OutputOptions` 系列接口，先确认差异再合入共享入口。
2. **安全**：数据目录落盘自检、DPAPI 凭据加密、日志脱敏、临时转存仅清理本次创建且归属明确的项；出现凭据泄露/误删/错误覆盖立即暂停发布。
3. **核心队列**：`video_queue.py`/`download_queue.py`/`scheduler.py` 的状态一致性、取消/重试/批量、重启恢复；完成通知去重（勿重复订阅 `task_finished`，见 [UI-REQUESTS.md](UI-REQUESTS.md)）。
4. **FFmpeg 集成**：锁定路径经 `worker.py:567` 传入；升级 yt-dlp 复查 `FFmpegPostProcessor._ffmpeg_location`（`worker.py:703`）；音频/裁剪/合并用有声与无声样片分离环境与业务问题。
5. **审查与打包**：单次联合审查合并侧改动；冻结构建输入后用 `build_portable.py` 独立打包、`verify_portable.py --expect-pan123` 独立验证，核对 BLOCKED 与跳过项（[README.md](../README.md)）。
6. **核心接线（C09）**：Windows 命名、路径约束、重名处理、空间判断、输出能力、成品验证；按 [ORCA-REQUESTS.md](ORCA-REQUESTS.md) 补展示字段并在主线程投递封面/缩略图。

## 3 CodeBuddy DeepSeek V4.1 任务（开发中）

### 3.1 O13–O16 独立开发

按 [ORCA-PHASE4.md](history/orca/ORCA-PHASE4.md)：在 `.` 连续完成 O13 至 O16，先读 [Link-Parity-Plan.md](Link-Parity-Plan.md) 的 B05、D01、D02、G01、G02 及现有主题、下载选项。

- O13 固定接口：导出 `OutputOptions(QWidget)` 与 frozen dataclass `Resource`、`OutputChoice`、`OutputPreview`，字段按列出顺序、序列用 tuple。
- O14 输出与附加：主输出单选，仅完整视频可附带封面/字幕/弹幕并去重；切换清除不兼容选择，禁止提交禁用项。
- O15 成品预览：预设与自定义命名模板原样传递，展示目录/重名策略/文件数/最多三条文件名/预计大小/可用空间/警告与错误；不自生成文件名、不读磁盘、不覆盖。
- O16 验收交接：`unittest` 覆盖全可用/全禁用/单资源/附加清除/跳过重名/空模板/超长中英文/未知大小/空间不足/乱序返回/切批/键盘/信号次数；离屏 900×560 与 1200×800 浅深色 150% 示例含错误态。
- **写入白名单**：仅新增 `link_downloader/ui/output_options.py`、同目录 `output_options_*.py`、`tests/test_orca_output_*.py`、`scripts/orca_output_demo.py`、`.tmp/orca-output/`；仅追加 [ORCA-NEXT.md](ORCA-NEXT.md) 与 [ORCA-REQUESTS.md](ORCA-REQUESTS.md)。其余代码、依赖、主题只读。全程模拟数据，不访问网络、账号、剪贴板或真实下载目录。
- 缺数据时展示未知或不可用，在交接写明原因并继续其他项；完成后停在交接点，不改主页面、不打包。

### 3.2 C09-D 文档

维护本套七份文档底座：逐项同步 [PARITY-MATRIX.md](PARITY-MATRIX.md) 的差距与证据、[PROJECT-STATE.md](PROJECT-STATE.md) 的版本与节点、[MASTER-PLAN.md](MASTER-PLAN.md) 的 C09/C10/BT 路线；检查文档链接有效性；只写指定文档，保留他人修改。**开发中，不报完成。**

### 3.3 C09-T 独立测试

在不改实现的前提下，按 [PARITY-MATRIX.md](PARITY-MATRIX.md) 与 [DEVELOPMENT-RULES.md](DEVELOPMENT-RULES.md) 编写独立验收：离屏、只读、单例优先、不弱化断言、不删测试；全量只在候选包冻结时跑一次。真实站点与账号单列未验证。**开发中，不报完成。**

## 4 交接协议

- 每批结束更新交接记录，控制在 15 行内，不追加流水账（[ORCA-PLAN.md](plans/ORCA-PLAN.md) 第 0 节）。
- 最小模板：当前任务与通过条件 / 快照或变更文件 / 已验证命令与结果、日志位置 / 失败特征及已排除原因 / 下一条具体操作 / 阻塞与恢复条件。
- 交付时列改动文件、接口变化、执行过的验证及结果、仍需真实账号或设备完成的验收、建议合并顺序；日志和交接材料仅记脱敏摘要（[ROADMAP.md](../ROADMAP.md) 第 4 节）。
- 回退：独立侧删除本批新增文件与 `.tmp/orca-output/`、还原追加的交接段落即可，既有实现不受影响。
- 合并顺序：先接口与验收样例，再按可运行交付接线，最后跑关联回归与单次联合审查。

## 5 状态口径

- 所有任务使用「未开始 / 开发中 / 离线通过 / 实机通过 / 受阻」，每行附版本、环境、时间、证据和下一步。
- 缺账号或设备的测试单列，不推算成通过；离屏模拟图不计为真实站点或竞品对测证据（[ORCA-NEXT.md](ORCA-NEXT.md)、[ORCA-PARITY.md](ORCA-PARITY.md)）。
- 任一方不得报完成或宣称达标；是否放行由主控在候选版冻结后按 [MASTER-PLAN.md](MASTER-PLAN.md) 的退出条件判定。
## C11 · #87 · 进行中
- C11-U CodeBuddy 路由 DeepSeek V4.1 High 仅写 ui/batch_naming.py、tests/test_batch_naming_ui.py、.tmp/c11-ui/。
- 主控 output_plan.batch_output、video_queue 保留 height_limit、LinkPage 批量入口及 tests/test_batch_output.py。只影响显式启用的批量视频和选集。图集与单条原有操作不变。
- 接线脚本 .tmp/c11-wire.py 在组件落地后执行一次，针对性回归 test_batch_output、test_phase2_core、test_joined_picker。

#88 C12 62 项通过。#89 C13 主控修改 download_queue.py、video_queue.py，C13-T 低成本 High 仅负责 tests/test_queue_filters.py 和 .tmp/c13-tests/。证据 .tmp/c13.log 与 .tmp/c13-preview.png。

#89 C13 完成 45 项本地验收。#90 C14 主控 video_queue、download_queue，CodeBuddy DeepSeek V4.1 路由 High 独立负责 tests/test_queue_priority.py、.tmp/c14-tests/。回归 .tmp/c14.log，截图 .tmp/c14-preview.png。

#90 C14 共 49 项通过。#91 C15 主控负责 video_queue.py、download_queue.py 和离屏渲染。CodeBuddy DeepSeek V4.1 路由 High 独立负责 tests/test_retry_directory.py、.tmp/c15-tests/。

#91 C15 独立专项通过 15 项。#92 C16 主控负责 failure_help.py、download_queue.py、tests/test_failure_panel.py。CodeBuddy DeepSeek V4.1 路由 High 负责 tests/test_failure_help.py，工作区 .tmp/c16-tests/。

#92 C16 已通过。#93 C17 主控负责 video_queue.py、download_queue.py、tests/test_completed_history.py。CodeBuddy DeepSeek V4.1 路由 High 负责 tests/test_remove_completed.py。
#93 C17 完成。C18 低成本模型负责队列阶段与未知进度展示、测试、截图。

#94 C18 CodeBuddy High 队列和卡片，主控窄窗修复。#95 C19 主控 worker.py，CodeBuddy High 独立测试 test_worker_phases.py。

#95 C19 完成 83 项。#96 C20 主控独立包验证通过 15+39 项。
#97 C21 CodeBuddy High 恢复提示，主控限定读取及缓存。#98 C22 CodeBuddy High 限 history_page.py、test_history_copy_path.py。
#98 C22 完成。#99 C23 主控 history.py、history_bridge.py、test_history_relocate_store.py，CodeBuddy High 负责 history_page.py 和 test_history_relocate_ui.py。
#99 C23 完成。#100 C24 主控 media_binding、public_covers、test_cover_usage，CodeBuddy High 负责确认框及相关 UI 测试。

#100 C24 完成 27 项。#101 C25 主控包内验收 15+60 项通过。
#102 C26 中文化通过。#103 C27 主控 settings.py、__main__.py、test_video_directory_core.py，CodeBuddy High 设置页及 UI 测试。
#103 C27 完成。#104 C28 主控 settings/__main__/link_page 和 test_default_output_core，CodeBuddy High 设置页和 UI 测试。
#104 C28 工作线程在写入界面和测试后 WorkBuddy 401，主控停止该派发并独立完成复核和批量测试，31 项通过。

#105 C29 CodeBuddy DeepSeek V4.1 路由 High（派发 ctx_0739ab5de17f）负责 build/c29、.tmp/c29、可新增 scripts/check_c29_portable.py。主控留存源码并复核包和证据，尚未验收。

#105 C29 已复审。包内来源校验通过，15 项静默检查及 25 项测试无失败或跳过，主控核对哈希、源码及截图。
#106 C30 B04，CodeBuddy DeepSeek V4.1 路由 High（ctx_49eda195cdbc），预览元数据、画质卡片、双入口、test_quality_details.py 和 .tmp/c30/。验收待主控复核。
#106 C30 完成，主控修复缺音轨误报、来源大小、常见编码及异常数值，补两项测试。
#107 C31 B03，CodeBuddy DeepSeek V4.1 路由组 High（ctx_9b3d37824aa8）负责预览、媒体卡片、视频详情和 tests/test_video_details.py，主控待验双入口、隐私和截图。
#107 C31 完成。主控已复核双入口截图、关闭逻辑和清洗，新增敏感字段回归。

#109 CN6.5 完成双基线合并与全量离线回归。C33 便携包保留旧已验证 pan-engine 1.1.0；候选 v2.8.1 仅做隔离探针，未切换锁文件。真实账号、真实平台与候选引擎生产可用性待后续验收；详见 `docs/history/CN65-MERGE.md`。

#108 CN6 完成离线开发与打包。平台短链的展开、页面路由、XHS 分享上下文内存绑定和视频回退已接通；真实站点因自动化可访问性未验，标记为待真实验收。下一优先：给真实可用的小红书/抖音/快手公开分享链接做同条件验收，再继续国内平台下载完整性与 Windows 可见桌面验收。
