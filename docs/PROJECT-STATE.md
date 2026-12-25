# 项目状态快照 · PROJECT-STATE

> **历史状态快照**：本文为记录时点的项目状态，文中旧版 0.0.0 / preview、当时的“当前”、待办与验收结论仅适用于记录时点；现行状态见 [docs/NEXT.md](NEXT.md)。

2026-12-20 · **Luma v2 测试包重打（`build/luma-v2-verified/`，合入 Item 122 B 站画质/编码/仅音频/MP3/会员锁修复）离线范围有条件通过，0.0.0 / preview / 未签名测试版**：`LumaDownloader-0.0.0-win64-portable.zip`（235,705,597 字节，5,769 文件，SHA-256 `862ea52c1f387097ee36156b2077437238882aeb49d1528135a9c5e7f66dbef2`）与 `Luma-Setup.exe`（235,757,568 字节，SHA-256 `09d4150c0880c118822fea5df7d96e536469e6334e20c80f13e76350e4ce0c26`，`.bundle.sha256.txt` 为 ZIP 哈希 `862ea52c…`，EXE offset 10572 起内嵌 ZIP 逐字节一致）。相对上一轮 `6089a073…` 包仅 12 个条目变化（`SHA256SUMS.txt` + 11 个 Item 122 源码/QML 文件），文件集与其余字节一致。验证：`verify_portable --expect-pan123` exit 0（35.9s，`failures: []`，唯一 BLOCKED 真实 123 账号）；中文空格目录解压实跑 `Luma.cmd`（`--next-ui`）/`Luma-Classic.cmd`（`--classic`）/`启动诊断.cmd` 均 exit 0，解压树 `__pycache__` 0、`.pyc` 0、清单外文件 0；安装树自带 Python 3.12.16 探针确认含 `bilibili.https_page`、`quality_details.build_audio`/`sanitize_locked`、`video_output.h264_preferred`、`receipt_ledger.py`、`extension/`，5 套测试 `receipt_ledger` 11、`quality_details` 21、`parser_workbench` 15、`audio_extract` 27、`bilibili_login` 56 全 OK；隔离 headless 安装矩阵全新安装（树 5769/5769 与 ZIP 一致、`Luma.lnk`→`--next-ui`、`Luma 经典界面.lnk`→`--classic`）、重复升级幂等、篡改包拒绝且菜单不变、非法 scratch exit 2 / 无备份回退 exit 1 按预期。**已合入 Item 122 B 站画质/编码/仅音频/MP3/会员锁修复（仍待真实 B 站账号在线实测）**；未签名、真实账号/公网、干净 Windows VM、交互式安装、D3D11 实机、卸载均未验。报告 `.tmp/luma-next/v2-package-bili/report.md`。历史记录见下。

2026-12-20 · **上一轮 Luma v2 新测试包（`6089a073…` 字节，已被 2026-12-20 Item 122 重打包取代；历史）离线范围有条件通过，0.0.0 / preview / 未签名测试版**：`LumaDownloader-0.0.0-win64-portable.zip`（235,698,986 字节，SHA-256 `6089a07393157ea65aed12576d37713c301667545279d9fea37a5a6a7f801beb`，5,769 文件）与 `Luma-Setup.exe`（235,750,912 字节，SHA-256 `b356079baaa32e8caf2fae36608818fd234337fed644b92244eb6aef98687da1`，`.bundle.sha256.txt` 为 ZIP 哈希，内嵌 ZIP 逐字节一致）。阶段 A 回归：`test_cn_social` 16（2 条旧断言按 Stage 1 改为普通 403 报拒绝访问并补明确过期 403/410 回归）、`test_entry_defaults` 15、`receipt_ledger` 11、`contracts` 44、`integration` 25、`motion` 16、`ui_shell` 42、`check.py` 9 行、Stage 10 八模块 115 项全部 exit 0。阶段 B：`verify_portable --expect-pan123` exit 0（唯一 BLOCKED 真实 123 账号，新增 Stage 1–11 模块校验 PASS）；解压到中文空格目录实跑 `Luma.cmd`（`--next-ui`）/`Luma-Classic.cmd`（`--classic`）/`启动诊断.cmd` 均 exit 0、树内 `.pyc` 0；包内自带解释器 `test_next_ui_receipt_ledger` 11/11；安装矩阵全新/重复升级/C38→新版→回退/d54b→新版→回退/篡改拒绝/非法 scratch 按预期（C38 回退后旧客户端不支持历史库 schema 2，`history_available=false` 属预期兼容边界）；`SetupSecHarness` 32/32；安装树自带解释器 4 组×5 页 20 张离屏截图，背景与抽屉内文本重叠 0、抽屉按钮完整（150% 大字号下输入框占位省略为已知细节差距）。`build_portable.py` 增打包仓根 `extension/`；`verify_portable.py` 增 24 项模块/资产/启动器清单校验；`PanFileRow.qml`/`PanOpticalAxis.qml` 回执提示与核对按钮文案最小补齐。未签名、真实账号/公网、干净 Windows VM、交互式安装、D3D11 实机、卸载均未验。真实 AppData：本任务子进程实测未写，整窗快照受并行/系统进程影响有变化，详见 `.tmp/luma-next/v2-package/final-report.md`。历史记录见下。

2026-12-20 · [Windows Stage 1–8 离线验收汇总](WINDOWS-OVERNIGHT-2026-12-20.md)涵盖发行预检与故障注入。源码限定离线通过，当前为 0.0.0 / preview / 未签名测试版。未更新发行包，历史包结论不变。

> **2026-12-19 当前状态：Luma Downloader · 微光下载器（五文件已合入；Windows 新测试包与 Android A10-fix 在限定离线范围有条件通过，不作正式发布结论）**：`brand.py` 产品名为 Luma Downloader · 微光下载器；`applicationName`/`APP_FOLDER` 保留 `LinkDownloadDesktop` 兼容历史设置与数据路径。入口以现行代码为准：源码 `Luma.cmd` 直接 `--next-ui`（`Link-Workbench.cmd` 转调）；打包 `Luma.cmd` 是经典五页、`Luma-Workbench.cmd` 才是 `--next-ui` 工作台；安装器快捷方式 `Luma.lnk`/`Luma 工作台.lnk`（`-E -s -B -m link_downloader` / `... --next-ui`，图标 `luma.ico,0`），旧 `Link ...lnk` 迁移、`previous.bak` 回退。五文件已按 Sol 已审 `luma-home-qa` 字节落地（controller `cb5c3f6d…`、models `36927da7…`、`Main.qml ee40a942…`、`PanOpticalAxis.qml fdbd9fe3…`、契约 `e8b607d5…`）。**新测试包**：`build/luma-home-verified/LumaDownloader-0.0.0-win64-portable.zip`（235,298,068 字节，`d54b9039d791cdb2a6af88d598a6b8af612976cc432e972c29eec9edc4784b82`）、`build/luma-home-verified/Luma-Setup.exe`（235,347,456 字节，`f21c8b7e80407224b089d5f6fce09cfb4b8bb5db95c99f712d31834fd39ef553`）、`.bundle.sha256.txt`（`971ccbe4…`，内容为 ZIP 哈希非 EXE 哈希），EXE offset 9372 内嵌 ZIP 逐字节相同。**证据边界**：staging 与中文解压树（`logs/result-installed.json` 实为解压树）各 9 PASS；三棵隔离安装树（`matrix/cases/{fresh-new,c38-first,luma-old}/Programs/d54b9039d791cdb2`）各自树内解释器 9 PASS、实际加载树内 `Main.qml` `warnings=[]`；较早四组 UI（`result-ui-*`）由 `.venv` 解释器运行 staging 产品，非包内解释器交互；Sol 之后已补验安装树四组自带解释器 UI（`installed-ui/report.md`：3 树 × safe/full × 940/1200 共 12 次、每次含明暗主题，48 张截图仅抽看 2 张（其余 46 张未逐张验收）；被测脚本由树内 `runtime/python/python.exe -E -s -B` 启动，PySide6/QtTest、产品五模块与 QML 均来自该树，`warnings=[]`，12 次 exit 0，含 unknown/pending 分离、全选仅 S1/S4、点击阻断、核对仅解除 unknown、重选 S2 仅增一次请求）；回退后 `Luma.lnk` 指向可启动的 C38（目标存在，C38 树自带解释器跑 `classic_smoke.py` exit 0）；`SetupSecHarness` 32/32；回退后仅余 `Luma.lnk` 指向 C38、回退数据清单 5→6 项（原四业务文件未变，锁与 pan 文件变化），回退后 C38 origin 读回 `ok=true`；首次 `verify_portable` 缺 `Downloads` exit 1、补隔离目录后重跑 exit 0；`build_setup.ps1` 首次 csc `CS0016` 缺 `TEMP`、补后成功。`installed-check/report.md`（`da99a846…`）已纳入，实际目录 `luma-home-package/installed-check/`（旧误写 `luma-home-installed-check/` 已纠正）。**Home 采纳 Sol 建议：Windows 新测试包与 Android `a10-fix` 仅在各自限定离线范围有条件通过，设备/网络未验，交互式安装未验，不作正式发布结论**（保留 Home 离线有条件通过范围）；原 `build/luma`（`d6c6fcb8…`/`864e376b…`）为修复前字节不含本轮修复，v3/v4/v5 老包不通过，v6r1 仅对照。正式发布仍缺干净 Windows、真实账号/外网、Android 新 APK 设备与覆盖升级等。

> **v6-source 修复口径与证据（Worker A 第六轮）**：V5-01 状态按分享+条目身份存放并随行重建还原护栏，`unknownRowCount`/单选/全选/`selected_submit_rows`/提交最终边界均以该状态为准；V5-02 `openShare` 回调校验代次、关闭分享递增代次并清空该分享状态、同链接重复打开不回绑旧 session；V5-03 未知集合按分享维护、`panDownloadSelected` 不再清空旧 unknown、人工确认从模型状态取全部未知条目。副本 `.\.tmp\review-fix\v6-source` 由 v5-source 复制并按冻结清单 **182/182 逐项哈希一致**（missing 0、mismatch 0）；仅改 controller `5eb8f054…ee4b`、models `2e5a7f26…825`、契约 `661c769c…e50f`，工作区/旧快照/产物/Junction 目标/真实数据未动。外部回归 `v6_package_regressions.py` 用目标树自带解释器执行、只从目标树导入并断言来源：修前未修副本 **exit 1**（9 项断言失败），修后 **exit 0**。副本内实测：契约+集成 51/51（5.204s）、UI shell 42/42（18.950s）、check.py 9/9、双模式抓图 offscreen/safe 与 windows/full D3D11 `warnings=0`、1200/940 宽交互冒烟 `warnings=0` 且 `addShareTasks` 调用数保持 1（无重复发送、无串分享、已确认锁定与可重试项正确）。补丁 `v6-source.patch`（25,339 字节）+ 3 个分文件补丁 + `v6-source-freeze.json`（182 文件哈希）在 `.tmp/review-fix/worker-a-round6/`。**未验**：v6 无产物与安装矩阵；真实网盘与账号、“已核对”后与真实队列自动对账、网盘光轴以外页面交互冒烟、940 宽逐屏复核、安装器交互式 GUI/真实开始菜单/`.cmd` 直跑/非 ASCII 路径/ACL/磁盘不足/中断清理/并发安装、干净 Windows/SmartScreen/非管理员、Android 真机与覆盖升级、60Hz/HiDPI/RSS。证据 `.tmp/review-fix/worker-a-round6/report.md`。

> 2026-12-19 **评审前旧 APK 历史记录**（`build/a10/Link-A10-android.apk`，`0.10.0-a10`，SHA-256 `19f4761e...` 未变；不代表 `a10-fix`）：在 E 盘新建 Android 15（API 35）模拟器 `Link15`（`E:\AndroidSdk\system-images\android-35\default\x86_64`，`.\.tmp\a15\avd\Link15.avd`，C 盘零增长）完成 3 项补验（`CRASH_LINES=0`，6 张截图见 `.tmp/a15/shots/`）：动态深浅取色（`dynamicLightColorScheme`/`dynamicDarkColorScheme`）、`1280×800dp`（`>=840dp`）宽屏双栏、真实系统 `FGS (dataSync) timed out`（`10s` 超时触发后 `16 ms` 干净停服、通知与 `14.8 MB / 96.0 MB` 断点提示到位），以及多密文批量恢复（「全部恢复已加密链接（2 项）」点击后从 `offset 7340032` 带 `If-Range: "link-07-96"` 续传且第 2 项排队接续）。当时记录为「无害提示」的 `startForeground` 未传 3 参经独立评审判定为 **T-06 合规缺口（API 31+/34+）**，旧 APK 未修，修复仅在 `build/a10-fix`（未设备复验）。仍待验：真机、真实账号与真实外网成品。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-19 **评审前旧包历史快照（不代表当前状态）**：当时 `build/c39-next-ui-v2/LinkDownload-0.0.0-win64-portable.zip`（`235,224,452` 字节，SHA-256 `019593f30ab11e64aa0b422a0ac477914cc7c62ae927dcc5ca459582003bdc8b`，`5,713` 文件，裁掉 `1,658` 文件，最长条目 `113` 字符）与 `build/c39-setup-test/Link-C39-NextUI-Setup.exe`（SHA-256 `478b6b3f6c57a995d2fe23000b969196b07ec8044b563ed267c5e9b7c8236752`）记录过便携包验证与旧安装器矩阵；后经独立评审在 v2 发现 T-01~T-04 链路断裂，二者保留为评审前旧包，**不是 v3**。旧矩阵记录未对新加固的 `WindowsSetup.cs` 复现；修复后的 v3 安装器另建于 `build/c39-setup-test-v3/Link-C39-NextUI-v3-Setup.exe`（哈希见顶部），修复后的 v3 隔离 headless 安装/升级/回退矩阵已由 Worker C 第二轮实测通过（见顶部）；旧记录中的 `build/c38/`、`build/a10/`、`ui_next_poc/` 未变仍属实。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-19 阶段二第 3 批落地（评审前快照，以下为历史；修复后的验证见顶部与 NEXT.md）：`link_downloader/next_ui/preview_bridge.py` 与 `controller.py` 接入 5 站图集与国内短链路由（含视频回退、小红书 `context_url` 私有隔离与 `remember_context`）、直播定时录（`record_live` + `liveSeconds` 整分钟校验）与公开评论（`download_comments`）动态启停；`InspectorPod.qml` 新增 1/5/10/30/60 分钟预设胶囊、`denseFrost: true` 与防过冲阻尼 `damping: 0.78`；`scripts/WindowsSetup.cs` 就绪双入口开始菜单快捷方式同步与回退清理（当时版本 `csc.exe` 校验 `ok=True`；Worker B 再加固时在工具环境未能编译，随后主控在具备权限环境编译并代跑 SetupSecHarness 32/32，见顶部）。实测：`compileall` 退出码 `0`、`tests.test_next_ui_integration` `15/15 OK`（`3.256s`）、`scripts/check.py` `9/9 OK`、`Direct3D11` 三帧（`prod_07_inspector_live.png`、`prod_06_narrow_940.png`、`prod_08_hidpi_150.png`）`warnings=0` 目视通过。既有 `build/c38/`、`build/a10/`、`build/c39-next-ui/` 未动。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-19 隔离便携测试包 `build/c39-next-ui/LinkDownload-0.0.0-win64-portable.zip`（`235,222,599` 字节，`SHA-256: 245e1309f1bea1558ba031ed24ecd7c4f70b358a94f34c0e84536e726ae12f76`，`5,713` 文件，裁掉 `1,658` 文件，新增 `启动光学工作台.cmd`）打包与全量隔离验收通过：`scripts/verify_portable.py --expect-pan123` 解压到中文空格路径（最长 `189` 字符）`28.7s` 全部本地检查通过（`5,712` 文件哈希前后一致、`24` 项真实 `AppData` 元数据未变，仅真实 123 账号流程标 `BLOCKED`）；纯净环境（无 `PYTHONPATH`/`.venv`/宿主 Python）实跑包内 `--next-ui`，`offscreen`/`safe`（`235.0 ms`）与 `Direct3D11`/`full`（`732.1 ms`，含真实 `pan-engine.exe`）均 `exit 0`、`warnings=0` 且截图目视通过。`build/c38/`、`build/a10/`、`ui_next_poc/` SHA-256/状态未变。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-19 阶段二第 2 批「光学媒体工作台 QML 正式融合迁移」落地：新增 `link_downloader/next_ui/preview_bridge.py`（真实 `DownloadJob` 元信息/分集/合集/播放列表/RGBA 封面 + 封面动态取色）、`share_scanner.py`（异步 BFS 扫描/停止/续扫/重试未读）、`qml/PanAuthOverlay.qml`（真实 `PanEngine` 扫码登录与验证码模态，123 去昵称）、`ClipboardWatcher` 真实监听与底部单条脱敏提示条、分批 50 项提交与停止、`torrent_input` 离线校验、`Ctrl+I` 文本/二维码/种子导入、日间 `denseFrost` 弹窗收敛，并在 `scripts/build_portable.py` 新增 opt-in `--include-next-ui`（实测 `PySide6/qml` 裁至 `2.16 MiB` / `131` 文件 / 最长路径 `80` 字符）。收口实测：`compileall` 退出码 `0`、`tests.test_next_ui_integration` `12/12 OK`（`2.990s`）、`tests.test_ui_shell` `42/42 OK`（`18.873s`）、`scripts/check.py` `9/9 OK`、`D3D11` 三帧 `warnings=0` 目视通过；`ui_next_poc/`、`build/c38/`、`build/a10/` 未动。待构建隔离 `--include-next-ui` 便携包及真机/真实账号/高分屏实测。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-19 阶段二第 1 批「光学媒体工作台 QML 正式融合迁移」已旁路接入 `link_downloader/next_ui/`（`__main__.py` 仅加 3 行 `--next-ui` opt-in 钩子，默认 QWidget `VideoWindow`、`ui_next_poc/` 及 `build/c38`/`build/a10` 均不动），直连真实 `VideoQueue`、`PanEngine`、`HistoryBridge`、`SettingsStore`、`link_input.parse_with_bt`、`media_binding`、`download_queue`、`failure_help`、`transfer_metrics` 与 `share_index`。收口微调后 `compileall` 退出码 `0`、`tests.test_next_ui_integration` `6/6 OK`（`2.869s`）、`D3D11` 三帧（`.tmp/next_ui_shots/prod_01_empty.png` ~ `prod_03_settings.png`）`warnings=0` 目视通过；此前同轮已验 `tests.test_ui_shell` `42/42 OK`（`20.112s`）与 `scripts/check.py` `9/9 OK`。真实 `DownloadJob` 抓元信息/封面/选集、扫码/验证码弹窗、`ClipboardWatcher`、`ShareSearch`/`.torrent` 与 `build_portable.py` 精简 QML 白名单留待第 2 批。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-19 新增「光学媒体工作台」独立 `PySide6 + Qt 6 QML` 垂直切片原型（`Item 112` P1–P4 全部交付并闭环，零修改现网 `link_downloader/`、`.tmp/c39/` 与 `build/c38`/`build/a10`）。成果见 `design/next_ui/`（4 份开源/环境研究 + `DESIGN_SYSTEM.md` + `bridge_contract.md` + `poc_acceptance.md`）及 `ui_next_poc/`（32 文件、445.1 KiB、8 个合规合成 fixture、16 项场景/渲染/零污染单测全通过 4.942s、D3D11 + offscreen 0 警告 10 张核验图）。复跑现网 `scripts/check.py`（9 项全 `OK`）、Android 离线 4 套件（`check_parser`、`check_range`、`check_a08` 186、`check_a09` 237 全通过）及受保护包 SHA-256 全部无变化，结果已汇总至 `Item 111` 待负责人拍板进入阶段二正式融合迁移。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-19 阶段 3 桌面端已完成两批 `QWidget` 五页及弹窗的 Gemini / M3 Expressive 统一重塑（含 `__main__.py`、`link_page.py`、`pan_page.py`、`download_queue.py`、`history_page.py`、`settings_page.py`、`onboarding.py`、`about_dialog.py` 与 `ui/`；备份在 `.tmp/c39/before/` 与 `.tmp/c39/batch2-before/`）。最终改动后实测：`compileall`、`scripts/check.py` 退出码 `0`，22 个桌面关联套件 `236` 项全通过（`0` 跳过、`0` 失败、`312.462s`），10 张离屏截图见 `.tmp/c39/shots/`。随后按负责人在 Item 111 的最新决定（「先看参考项目/我发目标截图再定方案」），**已暂停 C39 便携包/安装器构建**，保留 `build/c38/` 与 `build/a10/` 成品不动，等待新视觉基准确认后再决定下一代技术路线（如 QML 或深化自绘）。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-18 Android A10（阶段 2，0.10.0-a10，versionCode 10）完成 Kotlin + Jetpack Compose + Material 3 Expressive（material3 1.5.0）与 Gemini 灵感移动端界面重做（Gradle 9.4.1 / AGP 9.1.0 / R8 压缩，APK 2,752,068 字节）。保留并直连 A09 纯 Java 下载内核，离线 237 项断言及 LinkX 模拟器 A09→A10 升级、深浅主题、123 安全抽屉、302/503/404/403、0.66s 波形暂停与强停 18.9 MB 断点恢复全通过。真机、宽屏实测、Android 15 超时及真实账号未取证。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-18 Android A09（0.9.0-a09，versionCode 9）完成稳态加固、错误直显、原地刷新与纯 Java 核心解耦（`LinkPlanner`、`TaskSnapshot`、`ErrorMapper`）。离线 237 项断言及 `check_parser`/`check_range`（14 场景）全通过；Android 11 LinkX 模拟器完成 A08→A09 升级、剪贴板与常驻批量条、302 跳转、503 自动重试、404/403 错误归因、0.61s 暂停即刻断连、队列连续完成与强停缓存断点恢复验收。Android 15 真实前台服务超时、真机、真实账号及外网站点成品未取证。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-16 Android A08 新增批量直链、队列管理与长队列恢复。Android 11 模拟器完成覆盖升级、批量汇总去重、排队项立即暂停、强停/重启/断网/停服务恢复与哈希校验；离线 168 项断言通过。Android 15 真实前台服务超时未取证。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-16 Android A07 新增直链仅 Wi-Fi、速度与大小显示。独立模拟器测试包完成 96 MiB 强停、切网续传和哈希校验。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-16 Android A06 新增可选的本机直链加密恢复、断点间隔上限和 123 重新授权入口。模拟器与本地回环分别验证，真实账号和真机仍待测。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-16 Android A05 新增 123 云盘开放平台个人令牌入口、目录浏览和下载，接口使用模拟响应验证。模拟器断网后后台恢复样片测试通过。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-16 Android A04 支持系统选择器授权多选、任务筛选、移除记录和清理未完成任务。模拟器本机文件验证通过，普通网盘分享仍走官方页。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-16 Android A03 新增后台下载、断点恢复、音视频合并、123 云盘文件直链与国内网盘官方页面入口。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-16 Android A02 已完成模拟器升级和 B 站分集解析验证，新增 Dropbox 公开单文件入口，两个来源的成品未实测。Windows C38 保留。见 [最新说明](NEXT.md)。下文为历史。

> 2026-12-16 Android A01 已启动。模拟器系统分享与 HTTPS 媒体直链下载已验，调度与重试由 ADB 触发，真机和站点解析未验。Windows 仍为 C38。见 [最新说明](NEXT.md)。

> 2026-12-16 C38 更新。D03 接入 PikPak 匿名下载，真实引擎识别和模拟入队通过，公网成品未验。G04 安装、升级和程序回退在临时目录通过，干净机与数据迁移未验。见 [最新交接](NEXT.md)。下文为历史记录。

> 2026-12-16 C37 Windows 内测增加二维码图片导入，离线 76 项、包内 34 项通过。见 [最新交接](NEXT.md)。以下为历史。

> 2026-12-16 C36 便携包隔离验收通过。分集编号校验、回环进程中断恢复、网盘模拟等专项 96 项连续两轮通过。详见 [当前交接](NEXT.md)。

> 2026-12-16 C35 Windows x64 内测。修复官方短链 HTTP 升级前去重导致的重复解析。十行分享样例供两端复用。专项 95 通过，1 项 POSIX 夹具跳过，包内复测 27 通过，未重跑全量。便携包隔离检查通过，真实 123 账号流程受阻。详见 [当前交接](NEXT.md) 和 [差距](PARITY-MATRIX.md)。Android 未开始。

> 2026-12-14 CN6.5 统一基线。以本机 C32 为主线、以 C08 为共同祖先吸收 CN5 全部独有成果，逐模块三方合并，未整目录覆盖；差异与冲突见 [CN65-MERGE.md](history/CN65-MERGE.md)。CN1–CN5、M4/M6、赞赏码入口、Orca 输出组件及 C09–C31 演进全部保留。Windows 全量模块回归 103 个模块、1761 项通过（2 项跳过、0 失败、0 超时），证据 `.tmp/cn65-modules/summary.json`。C33 统一基线包 `build/c33/LinkDownload-0.0.0-win64-portable.zip`，SHA-256 `7294985339ff3bac7f9e595fdd5f2906fd0b29e8f62668f807793715759920ca`；隔离验证 5548 条 SHA-256、Qt qwindows、五页签、旧引擎与回环下载/重启通过，唯一 BLOCKED 为真实 123 账号流程，见 `.tmp/cn65-verify.log`。随后 C34 引擎候选包 `build/c34/LinkDownload-0.0.0-win64-portable.zip`，SHA-256 `43b151d94ba47b6beebd7d82e04d19590a3a9f73cce9659652913e4b297b8653`，锁文件切换到 v2.8.1 pan-engine（`465eb327…`），158 项引擎相关测试、46 项相邻测试与 C34 隔离验证通过，见 `.tmp/cn65-engine-upgrade-tests.log`、`.tmp/cn65-c34-verify.log`。真实账号、真实站点、干净机与正式发布仍未验证。C32/C33 旧包保留；当前交接见根目录 `LINK-HANDOFF.md` 与 [LINK-NEXT.md](LINK-NEXT.md)。

> 2026-12-14 CN6 国内平台短链与 Windows 候选包。新增抖音 `v.douyin.com`、快手 `v.kuaishou.com`、小红书 `xhslink.com/.cn` 官方短链展开，再复用既有图文/视频解析；跳转逐跳限定平台域名，小红书分享上下文仅驻留内存。离线 272 项通过，证据 `.tmp/cn6-regression.log`（模拟响应）。真实小红书公开短链网络探测：跳转链可达，但样本落到 `/login` 或 `/404`，真实笔记成品仍未验收。打包 `build/c32/LinkDownload-0.0.0-win64-portable.zip`，SHA256 `1D4B2A302E09D6440EC61C79734FEAA03B01E1E17E09A15E08F6759DAB3952C9`；5526 条 SHA256、隔离启动与本地检查通过，见 `.tmp/cn6-verify.log`。源交接包及 `LINK-HANDOFF.md` 开工时未出现在工作区/常用下载目录，按现有 C31 基线接管；未覆盖或删除既有代码、Orca 产物和构建。

> 2026-12-13 C29 内测包 build/c29/LinkDownload-0.0.0-win64-portable.zip，SHA256 EAB5C8EF306C41C27A074CAC5245805307725F03022616720394C9D11C1EEB2B。包内 79 个应用 Python 文件与 .tmp/c29-source-105.zip 和工作区一致。5523 条文件校验、15 项静默检查、25 项包内测试通过，10 张离屏截图，证据 .tmp/c29/report.md。未验干净机、真实账号、线上站点和全量发布回归，未发布。

> C25 最新内测包 build/c25/LinkDownload-0.0.0-win64-portable.zip，SHA256 C4299806690EC9A76F2761D606BB59CF8D0F544EDFA024B6D2719A2ED9E97A68。C24 共 27 项通过，真实 Qt 离屏截图 .tmp/c24/actual.png；按钮为英文。C25 独立解压校验 5521 条、静默 15 项和包内 60 项通过，见 .tmp/c25-verify.log、c25-packtest.log。快照 .tmp/c25-source-101.zip。未测真实站点、可见启动器和全量发布回归。

> C20 最新内测包 build/c20/LinkDownload-0.0.0-win64-portable.zip，SHA256 7B651ED88AEE52496C10419BFC7039BB74A4E3C970E666150532C682A9701503。C19 83 项通过。C20 独立解压校验 5521 条，静默检查 15 项、包内专项 39 项通过。证据 .tmp/c20-verify.log、c20-packtest.log。源码 .tmp/c20-source-96.zip。未做真实站点、可见启动器及全量发布验收。下一阶段 E03 中断恢复。

> 2026-12-12 最新进展 · C11 开发版通过 40 项联合测试。批量命名默认关闭，分 P 和合集使用原始序号，画质上限重启保留。证据 .tmp/c11-joint.log、.tmp/c11-ui/，快照 .tmp/c11-source-87.zip。C12 已接入速度与剩余时间，主控 37 项和独立 25 项均通过。C13 队列筛选和按范围重试通过 32 项回归及 13 项专项。C14 本地优先调度已接线，35 项回归及 14 项专项通过。C15 本地失败任务换目录重试已接入，44 项关联回归通过，离屏图 .tmp/c15-preview.png。C15 内测候选 build/c15/LinkDownload-0.0.0-win64-portable.zip，SHA256 67BA45E7DF9442A95ECDC984A33B87D823D874AE77C4EE7174FD40D7C2B8FC68。5520 条校验、15 项静默检查、包内 C12–14 共 52 项通过，见 .tmp/c15-verify.log、c15-packtest.log。未验真实站点、可见启动器及全量发布回归。

## #86 C09/C10 当前快照 · 2026-12-12
本节优先于下方 C08 基线。0.0.0 内测，尚未发布。入口为统一入口解析单视频后「自定义输出…」，原快捷入队保留。
- 命名路径 29/29，队列和片段 UI 25/25，新增真实 FFmpeg、回环下载、四输出、重启等 6/6。日志 .tmp/c09-plan2.log、c09.log、c10-pipeline.log。另有组合落盘与历史重开 1/1（.tmp/c10-sidecars.log，真实 FFmpeg + 合成封面、字幕、弹幕），组件专项 77/77（.tmp/c10-o16.log）。合计 138 项不同测试通过，无失败。
- 快照 .tmp/c09-20261212-181750.zip。候选 build/c10/LinkDownload-0.0.0-win64-portable.zip，SHA256 D8D2585CF8D77812A312A156EC086EE88CD4EC9912DB6EFB0EB3D72E1F985113。5518 条校验、15 项静默校验及包内 6 项通过（.tmp/c10-verify.log、c10-packtest.log）。未执行可见 GUI、启动器、账号与完整发布回归。
- C10 冻结版源码与压缩包一致。O16 已核实修正后的三文件预览和尺寸。11 张截图见 .tmp/orca-output/shots/。

---

2026-12-12 · 项目根目录 `.`（无 Git 元数据）· Windows x64 优先 · **全部条目均为开发中，不代表已交付或已发布**

> 本文是从现有交接、路线图与源码复用的只读快照。任何「通过」只表示所列命令在该环境下跑通；未实测项一律保留为未验证。状态词按 [MASTER-PLAN.md](MASTER-PLAN.md) 的统一定义使用。

## 1 版本与锁定产物

| 项 | 值 | 证据 |
|---|---|---|
| 项目版本 | `0.0.0`（内测） | `pyproject.toml`、`build/c08/…/build-info.json`；界面侧栏 “版本 0.0.0 · 内测” 见 `link_downloader/__main__.py:85` |
| Python | 3.12.16（`.python-version`，`requires-python >=3.12,<3.13`） | `.python-version`、`pyproject.toml`、C08 `pan123-suite-report.json` |
| PySide6 | Essentials 6.12.0（Qt 6.12.0） | `pyproject.toml`、`build/c08verify/gui-report.json`、`build-info.json` |
| yt-dlp | `[default,curl-cffi]==2026.11.23`，另 `yt-dlp-ejs==0.8.0` | `pyproject.toml`、`uv.lock` |
| Deno | v2.9.8 | `engines.lock.json`；ZIP SHA-256 `cba84b26…` |
| pan-engine | 上游报告版本 1.1.0；C34 当前锁定 v2.8.1 包，引擎 SHA-256 `465eb327…`；C33 回退包仍含旧引擎 `a0c33b8c…` | `engines.lock.json`（当前上游 ZIP SHA-256 `57d6576e…`）、[ENGINE-UPGRADE.md](ENGINE-UPGRADE.md) |
| 对标基准 | 竞品 v2.7.0 / 固定提交 `fb5fca2980622fa8afbbbd8cd6a38bf08c76b6fa` | [ROADMAP.md](../ROADMAP.md)、[Link-Parity-Plan.md](Link-Parity-Plan.md) |

**对标基准未核实。** 本轮不联网，上游发布页与固定版 README 均未读取，标签对应关系、完整菜单和最新版本差异待核。用户仅观察到「竞品识别视频后展示封面」一条反馈，无截图、无版本、无操作数。不得据此断言竞品具备其他能力。每次候选版冻结时另查竞品新稳定版，新增差异单列，保留原基准。

## 2 状态词

本地状态与主状态分记，互不替代（口径见 [Link-Parity-Plan.md](Link-Parity-Plan.md) 第 1 节与 [ORCA-PLAN.md](plans/ORCA-PLAN.md) 第 1 节）：

- 本地：待核 → 缺失 → 部分 → 已实现 → 实机通过。
- 对标：未取证 → 落后 → 持平 → 领先 → 有依据的不适用。
- 阶段：未开始 / **开发中** / 离线通过 / 实机通过 / 受阻。缺样例、无法访问、测试跳过都记为未取证；只有同条件对照通过才写持平。

## 3 当前批次与在途工作

| 轨道 | 内容 | 当前状态 | 负责侧 |
|---|---|---|---|
| C08 | 抖音、快手、X、Instagram、小红书图集选择与预览；平台/类型总数、原序号、独立勾选入队 | **开发中→已交接待合入**，见下节证据 | 核心方（见 [AGENT-TASKS.md](AGENT-TASKS.md)） |
| O13–O16 | 下载前确认与输出选择独立组件（`ui/output_options.py`） | **开发中**，按 [ORCA-PHASE4.md](history/orca/ORCA-PHASE4.md) 独立开发 | CodeBuddy DeepSeek V4.1（routing high） |
| C09-D | C09 文档整合 | **未开始/待接**，本任务为文档底座 | 文档侧 |
| C09-T | C09 独立测试 | **未开始/待接** | 独立测试侧 |
| #86 主控 | 架构、安全、核心队列、FFmpeg 集成、审查、打包 | **开发中**，见 [AGENT-TASKS.md](AGENT-TASKS.md) | Codex 主控 |
| BT 等协议 | 直链续传、BT/磁力、Telegram、调度 | **开发中/实验性**，路线见 [MASTER-PLAN.md](MASTER-PLAN.md) 第 5 节 | 核心方 |

## 4 C08 证据（复用既有交接，非本轮实测）

- 本地回归 **406 项通过**；便携包运行时图集桥接复跑 **10 项通过**；便携版验证 **25 项通过**；70 个应用 Python 文件与包内一致。来源 [C08-NEXT.md](history/C08-NEXT.md)。
- 包 ZIP SHA-256 `7DE8D3D1715C807A8B2A922F63CA3D8E955D750A3C98DE9EBBF7101FCC29E193`，与 `build/c08verify/verify-report.json` 一致；该文件记录 `failures: []`、`blocked: ["real 123 account flows in this release ZIP"]`。
- `build/c08verify/pan123-suite-report.json`：30 项、无失败/错误/跳过；`gui-report.json`：platform `windows`、Qt 6.12.0、五个页签、引擎在线。
- 预览只读图片或海报，音频无图；仅当前会话内存缓存，不做跨重启恢复；未知大小与时长保持「未知」，不写 0。缩略图长边 256、大图长边 1024，原始响应进程内缓存上限 24 MiB（见 [C07-NEXT.md](history/C07-NEXT.md)）。

**C08 未验证。** 真实 123 账号流程未测；五站使用模拟响应，未验收线上资源、登录状态、真实高分屏和完整成品质量；包使用已验基包的引擎。上述数字不得计为真实站点实测或对标证据。

## 5 累计证据索引（复用，不重复推断）

| 批次 | 交接记录 | 关联测试结果 |
|---|---|---|
| C02 预览字段 | [C02-NEXT.md](history/C02-NEXT.md) | 121 + 重叠 75 + 新增预览 9 项通过 |
| C03 卡片接入队列/历史 | [C03-NEXT.md](history/C03-NEXT.md) | 217 项通过；便携 25 项；真实 123 未测 |
| C05 批量选集与画质上限 | [C05-NEXT.md](history/C05-NEXT.md) | 245 + 重叠 88 + 13 项通过；未跑全仓 |
| C07 五站图集桥接 | [C07-NEXT.md](history/C07-NEXT.md) | 五站+封面 316，桥接复测 69，去重 343 项通过 |
| C08 图集选择与预览 | [C08-NEXT.md](history/C08-NEXT.md) | 本地 406 + 桥接 10 + 便携 25 项通过 |
| 联合验收基线 | [NEXT.md](NEXT.md) | 累计 937 项通过；B 站 10 项与 YouTube 20 项受阻；30 项加密报错（DPAPI 自检已加入） |
| 界面组件 O00–O12 | [ORCA-PARITY.md](ORCA-PARITY.md)、[ORCA-NEXT.md](ORCA-NEXT.md) | 媒体卡 55、图集 63 项通过；全部离屏模拟 |
| 界面接口需求 | [ORCA-REQUESTS.md](ORCA-REQUESTS.md)、[UI-REQUESTS.md](UI-REQUESTS.md) | 需核心方补字段/接线，勿重复订阅 `task_finished` |

## 6 已知阻塞与取证缺口

- 本机 `CryptProtectData` 随机样本返回 Windows 错误 2；保留当前用户 DPAPI，不写明文；复测登录前先跑 `scripts/check.py` 内存自检（[NEXT.md](NEXT.md)）。
- 本机无干净 Windows 首次启动环境（Sandbox/Hyper-V 未装、VMware 仅空盘 VM、无 Win10/11 ISO）；相关项标范围外，不列为阻塞也不宣称覆盖。
- 对标状态绝大多数为「未取证」；逐项差距见 [PARITY-MATRIX.md](PARITY-MATRIX.md)，问题清单见 [KNOWN-ISSUES.md](KNOWN-ISSUES.md)。

## 7 本快照边界

本任务只新增 `docs/` 下七份文档，其余文件只读；未联网、未访问账号/剪贴板/可见窗口，强制 `QT_QPA_PLATFORM=offscreen`，未跑全量回归、未打包。表中所有测试数字来自上述既有交接，不是本轮执行结果。下一条动作见 [MASTER-PLAN.md](MASTER-PLAN.md) 第 6 节与 [AGENT-TASKS.md](AGENT-TASKS.md)。
C15 补验 .tmp/c15-move.log 通过。独立解压包加载模拟失败记录并换目录重试，ID 不变，新文件与回环样片 1106 字节逐字节一致，旧文件内容未变。生产源码快照 .tmp/c15-source-91.zip。

C15 独立专项 15/15，见 .tmp/c15-tests/c15-run.log。真实 ACL 拒绝和原生目录弹窗未测。C16 开发版已接入队列失败提示和脱敏复制，45 项关联测试通过，证据 .tmp/c16-ui.log、.tmp/c16-preview.png。最后打包版本 C15 不包含 C16。

C16 共 57 项通过（含独立 12 项）。C17 已完成本地单条移除，33 项队列回归和 1 项历史库重开通过，待独立专项。证据 .tmp/c17.log、c17-history.log、c17-preview.png。源码 .tmp/c17-source-93.zip，未重新打包。
C17 最终 45 项通过，含独立 11 项 .tmp/c17-tests/run.log。C18 推进 E01 进度展示。

C18 6 项专项、47 项相关通过。窄窗收起传输列，保留选中摘要，见 .tmp/c18/compact-dark.png。C19 接入真实后处理及校验提示。
C21 共 103 项通过，证据 .tmp/c21/verify.log、final.log、cache.log。断点提示仅依据本地记录，实际续传需重新校验。C22 历史路径操作开发中。
C22 9+54 项通过，路径断言按保存位置表头精确匹配。C23 历史重新定位存储层 14 项通过 .tmp/c23-store.log，待界面联合验收。
C23 去重 33 项通过，见 .tmp/c23/final.log 和 c23-store.log。C24 缓存统计与保护 3 项、媒体绑定 3 项通过（补 tests 导入路径），待 UI 验收。
C26 中文按钮 12 项通过 .tmp/c26/verified.log。C27 视频独立目录存储及路由 24 项通过 .tmp/c27-core.log，待 UI。当前包 C25。
C27 目录专项 10、UI 回归 38 通过。C28 单视频偏好接入，12 项通过 .tmp/c28-core.log，待设置界面。
C28 已接入单视频默认视频、MP3、封面。12 核心、18 设置和 1 批量隔离测试通过，见 .tmp/c28-core.log 和 .tmp/c28/。C25 仍为最新便携包。
C30 双入口画质详情已接入。交付回归 85 项，主控修正后专项与绑定 15 项通过（不累加），见 .tmp/c30/review.log。最新包仍 C29。
C31 双入口单视频详情完成。交付回归 90 项，修复简介多段 Cookie、Bearer 和邮箱残留后 32 项通过，不累加。证据 .tmp/c31/review.log，最新便携包 C29。

C32/CN6 已完成短链接入与新版 Windows 便携包。抖音/快手/小红书官方短链先展开再复用现有图文解析；视频作品回退到无令牌的规范地址。`domestic_short_links.py` 仅允许官方短链主机与对应平台跳转主机，`web_media.resolve_public_redirect` 不读响应体、不跟随到非白名单或 HTTP 目标。离线 272 项通过，包内隔离验证通过；未进行真实抖音/快手短链解析、真实小红书可用笔记成品下载、干净机、账号或发布验收。最新包 C32。
