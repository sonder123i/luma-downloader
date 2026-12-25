# LINK-HANDOFF.md · Link 项目当前交接

> **历史包交接**：本文是旧版 0.0.0 / preview 测试包的交接记录，文中当时的“当前交接”、包哈希、待办与验收结论仅适用于记录时点；现行交接与发布状态见 [docs/NEXT.md](NEXT.md)。

## Luma v2 测试包重打（`build/luma-v2-verified/`，2026-12-20；合入 Item 122 B 站对标修复）

- **产物与哈希**：`build/luma-v2-verified/LumaDownloader-0.0.0-win64-portable.zip`（**235,705,597 字节**，**5,769 文件**含 SHA256SUMS.txt，SHA-256 `862ea52c1f387097ee36156b2077437238882aeb49d1528135a9c5e7f66dbef2`）；`build/luma-v2-verified/Luma-Setup.exe`（**235,757,568 字节**，SHA-256 `09d4150c0880c118822fea5df7d96e536469e6334e20c80f13e76350e4ce0c26`）；`Luma-Setup.exe.bundle.sha256.txt` 内容为 ZIP 哈希 `862ea52c…`（非 EXE 哈希）；EXE 首个 `PK\x03\x04` 位于 offset **10572**，其后 ZIP 字节与便携包逐字节相同且仅出现 1 次。**0.0.0 / preview / 未签名测试版**，未伪造签名。
- **相对上一轮 `6089a073…` 包的变化**：文件集完全相同（0 增 0 删），仅 12 个条目字节不同：`SHA256SUMS.txt` 与 Item 122 的 11 个源码/QML 文件（`bilibili.py`、`quality_details.py`、`preview_worker.py`、`video_output.py`、`worker.py`、`video_queue.py`、`download_job.py`、`next_ui/preview_bridge.py`、`next_ui/controller.py`、`next_ui/models.py`、`next_ui/qml/PosterStage.qml`）。**已合入 Item 122 B 站画质/编码/仅音频/MP3/会员锁修复（仍待真实 B 站账号在线实测）**：`http://` B 站页规范为 `https://`（`bilibili.https_page`）；`bili_public` 未登录提示可执行；`quality_details.build` 白名单 `tier` + 同高度优先 H.264（`video_output.h264_preferred`，不降分辨率）；`build_audio` 多码率 AAC/M4A + `mp3_stream()`「仅音频 · 转为 MP3」+ `sanitize_locked`；`download_original_audio` 支持数字 `audio_format_id`；`PosterStage.qml` 展示完整 `编码 · 码率 · 体积`、仅音频行、MP3 行与灰锁行。构建参数 `SOURCE_DATE_EPOCH=1767225600`、`PYTHONDONTWRITEBYTECODE=1`、`build_portable.py --out .\build/luma-v2-verified --include-next-ui`（`build-info.json` `created_utc=2026-01-01T00:00:00Z`，ZIP 条目时间 1980-01-01 固定）；`build_setup.ps1` 系统编译器编译 `scripts/WindowsSetup.cs`（未改，`cbf653a4…`）。**未改任何业务源码或测试源码**（相对 Item 122 离线修复完成时）。
- **验证（全部隔离，报告 `.tmp/luma-next/v2-package-bili/report.md`）**：`verify_portable.py --expect-pan123` **exit 0**，35.9s，`failures: []`，唯一 `BLOCKED` 真实 123 账号，`bundle modules (Stage 1-11)` 24 项 PASS，SHA256SUMS 5768 项匹配；中文空格目录解压实跑 `Luma.cmd`→`pythonw.exe -E -s -B -m link_downloader --next-ui` exit 0、`Luma-Classic.cmd`→`--classic` exit 0、`启动诊断.cmd`→`python.exe -E -s -B -m link_downloader` exit 0（stdout `Exit code: 0`），解压树 `__pycache__` 0、新增 `.pyc` 0、清单外文件 0；安装树自带 `runtime/python/python.exe -E -s -B`（3.12.16，`link_downloader` origin 在树内）探针确认 `bilibili.https_page`（`http://www.bilibili.com/video/BV…/?p=2`→`https://…`）、`quality_details.build_audio`（AAC 100k/56k 降序）、`sanitize_locked`（仅 `{label,reason}`，拒绝非法 label/reason）、`quality_details.build` tier、`video_output.h264_preferred` 选 `["30080","30280"]`、`receipt_ledger.py`、`extension/` 5 文件、`PosterStage.qml` 含 `audioOptions`/`audioFormatId`/`lockedQualities`/`qualityDetail` 均在；安装树自带 Python 跑 5 套测试 **`test_next_ui_receipt_ledger` 11、`test_quality_details` 21、`test_parser_workbench` 15、`test_audio_extract` 27、`test_bilibili_login` 56 全 OK（0 fail/0 err/0 skip）**，测试副本在 `.tmp/luma-next/v2-package-bili/installed-tests/`（`link_downloader`/`.tools` 为指向安装树的 junction，`-E -s -B` 不写字节码）；隔离 headless 安装矩阵：全新 `--verify-install` exit 0（树 `862ea52c1f387097` 与 ZIP **5769/5769**，`verify_tree` 全文件哈希一致，`Luma.lnk`→`--next-ui` 微光工作台、`Luma 经典界面.lnk`→`--classic` 经典界面，无旧入口）、重复升级 `--verify-upgrade` exit 0 且菜单幂等、篡改包 exit 1（`安装包校验失败`）且菜单哈希不变、`--verify-install` 已存在目录 exit 2、无备份回退 exit 1；真实受保护位置未创建。
- **保护目录与真实 AppData 前后快照**：`build/c38`、`build/luma-home-verified`、`build/portable`、`build/a10`、`build/a10-fix`、`build/a11`、`.tools`、`.venv`、`.tmp/a01`、`.tmp/a15` 逐项元数据（文件数/字节/最新 mtime/顶层名）前后一致（`logs/protect-before.json`/`protect-after-final.json`）；真实 `%LOCALAPPDATA%\LinkDownloadDesktop`、`%APPDATA%\LinkDownloadDesktop`（不存在）在 `verify_portable`/cmd 冒烟期间摘要不变，整窗 `%APPDATA%`/`%LOCALAPPDATA%` 全树计数受并行会话/系统进程影响有变化，如实记录在报告；未读写真实 AppData/Cookie/账号文件，未发真实公网请求，未改系统环境变量。
- **未验边界**：未签名（无 Authenticode/SmartScreen）；**真实 B 站账号（非大会员/大会员）与同一视频在线实测未做**（画质档位/编码/码率/预计体积、多码率仅音频与 MP3 实际下载、VIP 锁提示均仍为离线夹具结论）；未在干净 Windows 标准用户 VM 安装；未点击交互式安装 GUI/真实开始菜单；安装器无卸载功能；D3D11 实机观感未验（本轮未重做截图）；上一轮 6089a073 包已被本次重打覆盖（备份 `.tmp/luma-next/v2-package-bili/old/`）。

## 上一轮 Luma v2 新测试包（`build/luma-v2-verified/`，2026-12-20；Item 120 收口；已被 Item 122 重打包取代，历史）

- **产物与哈希**：`build/luma-v2-verified/LumaDownloader-0.0.0-win64-portable.zip`（235,698,986 字节，SHA-256 `6089a07393157ea65aed12576d37713c301667545279d9fea37a5a6a7f801beb`，5,769 文件含 SHA256SUMS.txt）；`build/luma-v2-verified/Luma-Setup.exe`（235,750,912 字节，SHA-256 `b356079baaa32e8caf2fae36608818fd234337fed644b92244eb6aef98687da1`）；`.bundle.sha256.txt` 内容为 ZIP 哈希 `6089a073…`（非 EXE 哈希），EXE offset 10572 起内嵌 ZIP 与便携包逐字节相同。**0.0.0 / preview / 未签名测试版**，未伪造签名。
- **相对上一基准（`luma-home-verified` d54b9039…）的变化**：`scripts/build_portable.py` 新增 `EXTRA_ASSETS`/`copy_assets()`，把仓库根 `extension/`（manifest.json、background.js、pages.js、popup.html、popup.js）打进包根 `extension/`，并在 `使用说明.txt` 说明；`scripts/verify_portable.py` 新增 `REQUIRED_BUNDLE_FILES`/`REQUIRED_BUNDLE_LAUNCHERS` 检查（24 项：`library.py`、`subscriptions.py`、`extension_bridge.py`、`toolbox.py`、`next_ui/toolbox.py`、`release_meta.py`、`diagnostics.py`、`update_check.py`、`clipboard_watch.py`、`next_ui/receipt_ledger.py`、`ToolboxPanel.qml`、`SubscriptionPanel.qml`、`InspectorPod.qml`、`PanOpticalAxis.qml`、`PanFileRow.qml`、`extension/*` 与 4 个启动器）；`tests/test_entry_defaults.py` 增 2 项断言（包清单/校验清单同步、`copy_assets` 实拷）。**上一版 d54b 包内没有 `extension/`、`receipt_ledger.py`、Stage 2–7 新模块与 `ToolboxPanel/SubscriptionPanel.qml`**（仅 `link_downloader/` 整树打包，不含仓根 `extension/`）。
- **Item 120 四处重叠核对**：① `InspectorPod.qml` 的宽度夹紧/Header/Footer 自适应/`Flickable clip` 贴 Footer/`paramsError` 折行在 Stage 1 内核 2.0 改写后仍完整保留（仅新增 TimeField、clip 输出模式、`Choices` 步进器组件，`podTrack.width`、`podFooter.btnHeight/hintHeight/height`、`podFlick.anchors.bottom: podFooter.top`、`footerErrorTxt wrap+2行` 均在）；② 根目录 `Luma.cmd`/`Luma-Classic.cmd` 含 `PYTHONDONTWRITEBYTECODE=1` 与 `-E -s -B`，打包启动器四件均含 `-B` 与 `PYTHONDONTWRITEBYTECODE=1`（`启动诊断.cmd` 为 `-E -s -B`）；③ 回执持久化：`receipt_ledger.py` 完好，`models.py` 的 `restoredUnknownRowCount`/`receiptWarning`/`attach_receipt_ledger`、`controller.py` 的 `panReceiptWarning` 与 `panAcknowledgeUnknown`、`PanOpticalAxis.qml` 的 `panUnknownWarning`/`panAcknowledge`/`panReceiptWarning` 均在；**补最小接线**：`PanFileRow.qml` 未知行点击提示改回按 `statusText` 区分（恢复行显示“上次提交回执不明，重启后仍锁定，请先核对；请先核对下载队列后再决定是否重新提交。”，同会话未知行用旧文案），核对按钮文字由“已核对，允许重新勾选”改回“已核对，可重新勾选”；④ `scripts/WindowsSetup.cs` 额外文件检测、`SwitchShortcuts` 双快捷方式事务、`Luma.lnk`→`--next-ui`、`Luma 经典界面.lnk`→`--classic` 完好（未改，`cbf653a4…`）。
- **旧断言同步**：`tests/test_cn_social.py` 的 `test_expired`/`test_real_http_and_retry` 按 Stage 1 改为普通 403 报“拒绝访问”（并断言不重新读取公开页、无残留文件），新增 `test_explicit_expiry_403_and_410`（带明确过期时间戳的 403 与 410 重读一次并换址成功）与 `test_second_expiry_stops_and_future_or_ambiguous_403_is_denied`；源码无产品 bug，未改产品代码。
- **阶段 A 回归（隔离 env，`.venv\Scripts\python.exe -B`）**：compileall 0；`test_cn_social` 16 项 0；`test_entry_defaults` 15 项 0；`test_next_ui_receipt_ledger` 11 项 0；`test_next_ui_contracts` 44 项 0；`test_next_ui_integration` 25 项 0；`test_next_ui_motion` 16 项 0；`test_ui_shell` 42 项 0；`scripts/check.py` 9 行 OK 0；Stage 10 八模块联合 115 项 0/0/0（30.5s）。日志 `.tmp/luma-next/v2-package-final/logs/`。
- **阶段 B 验证（隔离目录/隔离 AppData）**：`verify_portable.py --expect-pan123` exit 0（31.6s，`failures: []`，唯一 BLOCKED 真实 123 账号，新增 `bundle modules (Stage 1-11)` PASS）；中文空格目录实跑 `Luma.cmd`→`pythonw.exe -E -s -B -m link_downloader --next-ui` exit 0、`Luma-Classic.cmd`→`--classic` exit 0、`启动诊断.cmd`→`python.exe -E -s -B -m link_downloader` exit 0（`Exit code: 0`），三棵解压树 `__pycache__` 目录 0、`.pyc` 0、清单外文件 0；包内自带解释器跑 `test_next_ui_receipt_ledger` 11/11（重启恢复未知回执并阻断重复提交、核对后解锁、损坏/版本警告）；安装矩阵：全新安装（5769/5769 与 ZIP 一致、`Luma.lnk`→`--next-ui` 微光工作台、`Luma 经典界面.lnk`→`--classic`）、重复升级幂等、C38→新版→回退（菜单 `Link 链接下载.lnk` 恢复，数据 4 个业务文件哈希不变，回退后 C38 树经典冒烟 `history_available=false` 因旧客户端仅支持历史库 schema 1 而新版已升到 2，属预期兼容边界，读回脚本 `ok=true`）、d54b→新版→回退（菜单与数据 5 文件逐字节不变，读回均 `ok=true`）、篡改包拒绝且菜单不变、`--verify-install` 已存在目录 exit 2、无备份回退 exit 1；`SetupSecHarness` 32 PASS/0 FAIL（已编译 exe 对当前 `WindowsSetup.cs` `cbf653a4…`）。安装器**无卸载功能**（不提供自动卸载；数据目录 `%LOCALAPPDATA%\LinkDownloadDesktop` 独立于安装目录，卸载/回退不删除数据）。
- **截图复核**：安装树 `Programs/6089a07393157ea6` 自带 `runtime/python/python.exe -E -s -B` 驱动 `offscreen`（本机可见桌面未用于此探针），940×860 与 1200×880 × 100% 与 150% 模拟大字号，覆盖首页、网盘五态、队列、`InspectorPod`、资源库共 20 张 PNG（`ui/<label>/shots/`）。程序化：背景层文本重叠 0、`InspectorPod` 内重叠 0、`InspectorPod` 打开时 `完成配置`/`重置默认`/`关闭`/`下载选项` 全部完整可见（940 100%：`[810,808,48,15]`/`[643,808,48,15]`；940 font150：`[798,804,72,23]`/`[631,804,72,23]`；1200 font150：`[1045,824,72,23]`/`[852,824,72,23]`）；未打开抽屉时 89 个“越窗”文本全部位于隐藏态的 `InspectorPod`（x≥968，`visible=false` 于舞台外），非可见缺陷。如实记录：大字号 150% 下首页输入框占位“视频、网盘分享或磁力链接”与资源库搜索占位被省略（`truncated=true`，输入框高度未随字号增长，主按钮与正文不裁切）；`offscreen` 下资源库/筛选下拉的 `▾`(U+25BE) 在本机已加载字体中无字形显示为方框，`QT_QPA_PLATFORM=windows` 下由系统字体回退正常（属离屏探针字体回退边界，非产品缺陷）；`offscreen` 为 Software 后端，未验 D3D11 实机观感。
- **真实 AppData 前后快照**：`logs/appdata-before.json`（08:55）→`logs/appdata-after.json`（09:44）。本任务所有子进程均把 `USERPROFILE/HOME/LOCALAPPDATA/APPDATA/TEMP/TMP/XDG_*` 指向 `.tmp/luma-next/v2-package-final/env/...`，并实测 `verify_portable`/cmd 冒烟/安装矩阵/UI 探针运行期间真实 `%LOCALAPPDATA%\LinkDownloadDesktop` 元数据摘要不变。**如实说明**：整段会话窗口内真实 `%LOCALAPPDATA%\LinkDownloadDesktop` 元数据有变化（1057→1056 文件，bytes 61738231→61738174，newest mtime 2026-12-20 09:10:02；仅 `pan/tasks.json` 与 `cache/qtpipelinecache…/qqpc_d3d11` 两项，09:10 时本 worker 仅有 Python 只读快照与编辑在进行，非本任务子进程所写）；真实 `%APPDATA%`/`%LOCALAPPDATA%` 全树计数亦因并行会话/系统进程变化（+32/+19 文件），未据此声称全树零变化。
- **未验边界**：未签名（无 Authenticode/SmartScreen）；未做真实账号与公网下载（B 站/YouTube/微信视频号/抖音/小红书/快手/百度/夸克/123/MEGA）；未在干净 Windows 标准用户 VM 安装（本机无 Sandbox/Hyper-V 干净实例）；未点击交互式安装 GUI、未从真实开始菜单启动 `.lnk`；安装路径为 ASCII scratch，未验中文安装路径/ACL/磁盘不足/中断清理；`offscreen` Software 渲染下截图，未验 D3D11 实机观感；无卸载功能。文档同步：`README.md`、`docs/NEXT.md`、`docs/PROJECT-STATE.md`、`ROADMAP.md`（含负责人补充的后续差距条目）；本文件；`scripts/workspace_audit.ps1` 0 问题。

**2026-12-19 · 工作区 `.` · 当前产品为 Luma Downloader · 微光下载器（五文件已合入；Windows 新测试包与 Android A10-fix 均在各自限定离线范围有条件通过，不作正式发布结论）**：产品名以 `link_downloader/brand.py` 为准（`PRODUCT="Luma Downloader"`、`DISPLAY_NAME="Luma Downloader · 微光下载器"`），`applicationName`/`APP_FOLDER` 保留 `LinkDownloadDesktop` 是数据路径兼容，不是产品名。入口（以现行代码为准）：源码根 `Luma.cmd` 调 `.venv\Scripts\python.exe -m link_downloader --next-ui`，`Link-Workbench.cmd` 转调它；打包版 `Luma.cmd` 为包内 `runtime\python\pythonw.exe -m link_downloader`（经典五页），`Luma-Workbench.cmd` 追加 `--next-ui`（微光工作台）；安装器快捷方式实际名为 `Luma.lnk` 与 `Luma 工作台.lnk`，参数分别为 `-E -s -B -m link_downloader` 与追加 `--next-ui`，图标 `link_downloader/assets/luma.ico,0`；旧 `Link 链接下载.lnk`/`Link 光学工作台.lnk` 经校验后迁移，以 `previous.bak` 回退。五文件已按 Sol 已审 `luma-home-qa` 字节落地（controller `cb5c3f6d…`、models `36927da7…`、`Main.qml ee40a942…`、`PanOpticalAxis.qml fdbd9fe3…`、契约 `e8b607d5…`）。**新测试包（`luma-home-package`）**：`build/luma-home-verified/LumaDownloader-0.0.0-win64-portable.zip`（235,298,068 字节，SHA-256 `d54b9039…4b82`）与 `build/luma-home-verified/Luma-Setup.exe`（235,347,456 字节，SHA-256 `f21c8b7e…f553`），`.bundle.sha256.txt` 内容为 ZIP 哈希 `d54b9039…`（非 EXE 哈希），EXE offset 9372 起内嵌 ZIP 逐字节相同。**Home 已采纳 Sol 建议**：Windows 新测试包在限定离线范围有条件通过（`sol-review-luma-package/report.md`，无新增可复现产品阻塞）；Android `a10-fix` 沿用离线/构建有条件通过、设备验收未通过；**正式发布仍缺干净 Windows、真实账号/外网、Android 新 APK 设备与覆盖升级等，不作正式发布结论**。**原 `build/luma/`（ZIP `d6c6fcb8…`、Setup `864e376b…`）仍是修复前字节，不含本轮新修复**；v3/v4/v5 老包保持不通过；v6r1 为冻结对照。

## 新版 Luma 成品、验证证据与未验范围（`luma-home-package` + `installed-check`，2026-12-19；Home 裁定有条件通过）

- **成品与哈希（Sol 独立复算一致）**：`build/luma-home-verified/LumaDownloader-0.0.0-win64-portable.zip`（235,298,068 字节，`d54b9039d791cdb2a6af88d598a6b8af612976cc432e972c29eec9edc4784b82`，5,726 实文件，`--include-next-ui`）；`build/luma-home-verified/Luma-Setup.exe`（235,347,456 字节，`f21c8b7e80407224b089d5f6fce09cfb4b8bb5db95c99f712d31834fd39ef553`）；`build/luma-home-verified/Luma-Setup.exe.bundle.sha256.txt`（66 字节，`971ccbe40cd6f454d43aab83b0d2a161d2d39b8472bb416f0b441b4d9df1a7e5`，内容为 ZIP 哈希）。`.bundle.sha256.txt` 是 ZIP 的哈希、不是 EXE 的哈希。EXE offset 9372 唯一包含该 ZIP 完整字节。ZIP 清单 `ecb0f946…f003`（5,725 条，唯一未自列为清单自身），产品目录 142 文件与工作区 `link_downloader/` 142 文件全量逐字节一致（0 多/缺/改），ZIP 内 `test_next_ui*` 为 0（测试不随包分发）。
- **四种状态必须分开（Sol 指出的混称已纠正）**：
  - **暂存（staging）** `build/luma-home-verified/LumaDownloader-0.0.0-win64-portable/`：与 ZIP 全文件一致；包内 `runtime/python/python.exe` 跑 9 项 Home 回放 9 PASS（`logs/result-staging.json`）。
  - **解压（中文空格路径）** `build/luma-home-verify/解压 目录 空格/LumaDownloader-0.0.0-win64-portable/`：`verify_portable --expect-pan123` `failures: []`、39.0s、唯一 BLOCKED 真实 123 账号；`logs/result-installed.json` 的 `root` 实际就是这棵**解压树**（文件名里的 installed 不代表安装树），9 PASS。
  - **隔离安装树（headless `--verify-*` 的 `Programs/d54b9039d791cdb2`）**：三棵实际安装树 `matrix/cases/fresh-new`、`matrix/cases/c38-first`、`matrix/cases/luma-old` 各自 `Programs/d54b9039d791cdb2` 与 ZIP 全文件一致（Sol 每树 5,726 文件复算 0 缺/多/不匹配）；**各树自带 `runtime/python/python.exe`** 跑 9 项回放均 9 PASS（`installed-check/logs/installed-{fresh-new,c38-upgraded,luma-old-upgraded}-flow.json`），生产 QML 来源由 `installed-check/logs/qml-{fresh-new,c38-upgraded,luma-old-upgraded}.json` 补证：树内解释器、四模块 `origin_checks` 全 true、`create_production_engine` 实际加载树内 `Main.qml`、`warnings=[]`、Software（探针只记结果、不因 origin 失败自动非零，已逐值核读）。
  - **交互式安装**：**未验证**——无 GUI 安装器点击、无真实开始菜单点击、无 `.cmd` 直跑、无干净 Windows/SmartScreen/非管理员、无中文安装路径/ACL/磁盘不足/中断清理/并发安装。
- **较早的四组 UI 证据（工作区解释器，非包内）**：`logs/result-ui-{safe,full}-{940,1200}.json` 产品四模块与 `loaded_qml_url` 指向 **staging** 包，但 `helpers/run_package_ui.py` 的 `cmd` 是 **`.\.venv\Scripts\python.exe`**——即**用工作区解释器运行 staging 产品**，不能称四组 UI 交互由包内解释器执行。四组合 × day/night 均 exit 0、`warnings=[]`、`qml_diff_vs_luma=[]`、Software/D3D11，覆盖 S0–S4、unknown/pending 分离、全选仅 S1/S4、点击阻断、ack 后重选 S2 仅增一次请求；截图 16 张。Sol 仅人工看 `ui-full-940-day-before-ack.png`，其余仅查存在/JSON。
- **安装树四组自带解释器 UI 交互已补验（`luma-home-package/installed-ui/report.md`）**：三棵安装树 `matrix/cases/{fresh-new,luma-old,c38-first}/Programs/d54b9039d791cdb2` × safe/full × 940/1200 共 **12 次**，每次含 day/night 两主题（每次 2 张 before-ack/after-ack 截图，共 **48 张**，仅抽看 2 张（`freshnew/shots/ui-full-940` 一组），其余 46 张未人工逐张验收）；**被测脚本本身由各安装树 `runtime/python/python.exe -E -s -B` 启动**，不设 `PYTHONPATH`，`sys.path` 无工作区，PySide6/QtCore/QtTest 均为该树 `runtime/python/Lib/site-packages`（6.12.0），产品五模块 `origin_checks` 全 true、`loaded_qml_url` 为该树 `Main.qml`、`warnings=[]`，用自带 `QtTest.QTest.mouseClick` 驱动；12 次全部 exit 0，覆盖 unknown/pending 分离、全选仅选 S1/S4、点击未知/等待行不勾选并 warning、清空后提交次数不增、点击核对按钮 `unknown_after_ack=0` 且 S3 仍 pending、核对后重选 S2 仅增一次请求。**与较早的工作区解释器测试区分**：`logs/result-ui-{safe,full}-{940,1200}.json` 是 `helpers/run_package_ui.py` 用 `.\.venv\Scripts\python.exe` 运行 staging 产品（不是包内解释器、也不是安装树）；上述 12 次才是 Sol 之后的自带运行时补验。
- **安装矩阵、安全与数据回退（按 Sol E-02 收窄）**：`SetupSecHarness` 对当前 `WindowsSetup.cs` 编译并运行 `logs/34-setupsec-run.log` **32 PASS / 0 FAIL**（已有 stdout）；headless 矩阵覆盖 C38→新版、旧快捷方式迁移、全新、重复升级、旧 Luma→新版、非法 scratch 返回 2、篡改包拒绝（菜单哈希不变）等。**回退数据**：`installed-check/logs/03-data-before-upgrade.sha256` 与 `05-data-after-upgrade.sha256` 同 5 项逐字节一致；`10-data-after-rollback.sha256` 为 6 项——原四业务文件（settings/history/video-tasks/marker）哈希不变，`video-tasks.lock` 消失、`pan/tasks.json` 与 `pan/engine.lock` 新增（中间运行应用所致），**不能写成整个目录文件集合逐字节不变**。`11-rollback-links.json` 仅余 `Luma.lnk`（指向 C38 `2d630aa5…`，描述 `Link 链接下载`，args `-E -s -B -m link_downloader`），工作台入口与 `previous.bak` 删除；`06-read-after-upgrade.json`（origin `…/c38-to-new/Programs/d54b9039d791cdb2/…`）与 `12-read-after-rollback.json`（origin `…/c38-to-new/Programs/2d630aa5ba8570ca/…`）均 `ok=true`，补齐升级后与回退后数据读回；全新安装 `16-fresh-read.json` `ok=true`。**回退后 `Luma.lnk` 可启动 C38**：`installed-check/logs/11-rollback-links.json` 仅余 `Luma.lnk`（目标 `…\cases\c38-to-new\Programs\2d630aa5ba8570ca\runtime\python\pythonw.exe`，文件存在 90,112 字节；参数 `-E -s -B -m link_downloader`；描述 `Link 链接下载`），无 `Luma 工作台.lnk`、无 `previous.bak`；用 C38 树自带 `runtime/python/python.exe` 实跑 `classic_smoke.py` exit 0（`13-post-rollback-classic.json`：5 页签、`queue_writable/history_available=true`、`pan_online/pan_stopped=true`、`task_count=1`、origin 指向 `2d630aa5ba8570ca`）。
- **首次缺 `Downloads` 后重验通过**：`verify_portable` 首次 exit 1（隔离 `USERPROFILE` 无 `Downloads` 致 pan123 3 项失败），建好隔离 `env/home/Downloads` 后原命令重跑 exit 0，30 项 pan123 通过（`logs/05-verify-portable-retry.log`）；`build_setup.ps1` 首次 csc `CS0016` 因未预建 `TEMP`，补目录后同参数编译成功。均为隔离环境缺目录，非产品缺陷，未改源码/脚本。
- **来源负例**：`logs/negative-source.json` 两单变量负例（只改声明解释器 / 只改期望模块根）均 exit 2 且其余两项 true；正例三项 true。9 项回放脚本只在来源错时 exit 2，**行为 FAIL 仍可能 exit 0**，须逐 flow 读 summary/43 命名 check（staging、解压树、三安装树均 9 PASS、0 FAIL、0 INTERFACE_MISSING）。
- **Home 裁定**：采纳 Sol 建议——Windows 新测试包在限定离线范围**有条件通过**；Android `a10-fix`（`92662926…`）维持离线/构建有条件通过、设备验收未通过；**不作正式发布结论**。
- **`installed-check/report.md`**：已落盘（`.tmp/review-fix/luma-home-package/installed-check/report.md`，SHA-256 `da99a846…adc`）并纳入；实际补验目录是 `.tmp/review-fix/luma-home-package/installed-check/`（此前文档误写为 `luma-home-installed-check/`，已在本次纠正）。Sol 报告截止时读取它为未落盘，属于同步时间差；其 §8 复核的原始证据（三树 9 flow/QML、`cases/c38-to-new` 数据补验）与本报告一致。
- **保护**：旧 `build/luma`（`d6c6fcb8…`/`864e376b…`）、C38 `bb681c09…`、`a10-fix 92662926…`、工作区五文件、候选/QA/快照均未变；真实 `%LOCALAPPDATA%\LinkDownloadDesktop` 由提交者元数据记录前后一致（本次未读取真实 AppData 重审）。
- **未验范围**：**设备与网络未验**——真实网盘账号（123/百度/夸克/Mega）与外网成品、真实 DPAPI 跨版本、真实任务下载；**交互式安装未验**——干净 Windows/SmartScreen/非管理员、真实开始菜单点击与 GUI 交互安装、`.cmd` 直跑、非 ASCII 安装路径/ACL/磁盘不足/中断清理/并发安装；Android 新 APK 设备安装/覆盖升级/锁屏切网/扫码分享；60Hz/HiDPI/RSS、更大缩放/多显示器/高对比字体；安装树 UI 仍为离线桩交互，48 张截图仅人工抽看 2 张、其余 46 张未逐张验收。**保留 Home 离线有条件通过范围，不作正式发布结论。**



## 当前 Luma 合入、验证与范围（历史：五文件合入当天；新版成品见上）

- **已审候选与落地**：`sol-review-luma-home/report.md` 对 `luma-home-qa` 裁定 R1-01/R1-02 闭环、S-01/02/03 保护保留、无新增产品源码阻塞；`luma-home-applied/report.md` 记录写前/写后完整哈希与五文件落地。四产品文件按已审字节复制，未做逻辑改写；测试以 `5e26451d…` 为底保留 44 项，按 Sol T-01 补强三态**准确数值与归属**：`已确认 50 项，剩余 5 项未提交可重试。`（并以 `submitted=50/none=5/unknown=0` 断言归属）、部分回执 `1 个任务、2 条错误` + `已确认 0 项，3 项待核对` + `unknown_entries`、无回执 `已确认 0 项，2 项待核对` + `unknown_entries`；不再用 `"50" in text`（"50" 含 "5"）或 `assertIn("3", text)` 这类弱匹配，也不删弱既有检查。
- **计数与来源负例**：外部回放脚本只做 `default=str` 序列化勘误，行为断言未改，9 项 Home flow 全 PASS；来源负例改为**单变量**两例——只改解释器（`interpreter_ok=false`、其余两项 true）与只改模块根（`module_root_ok=false`、其余两项 true），均 exit 2。正例三项来源断言全 true，PY/CTRL/MODEL 均为 `.\...`。
- **真实工作区复跑（严格 E 盘隔离）**：契约 `44/44 OK`、集成+motion `23/23 OK`、UI shell `42/42 OK`、`check.py` `9/9 OK`、9 项外部回放 `9 PASS`、两负例 exit 2；子进程 `USERPROFILE/HOME/LOCALAPPDATA/APPDATA/TEMP/TMP` 与 Qt 缓存全部落在 `.tmp/review-fix/luma-home-applied/env/...`，真实 AppData 零新增。
- **两条 libpng 警告**：`test_ui_shell` 的两个故意截断 PNG 夹具（6 字节与 4 字节签名）经 `QImageReader` 的 libpng 后端打印 `libpng error: Read Error` 到 stderr；两用例均断言"图片无法读取"并通过，不是产品缺陷。只读核查见 `.tmp/review-fix/luma-home-docs/libpng-warning-audit.md`；未改图片或产品。
- **UI 离线范围**：`luma-home-ui-qa` 的 940/1200 × full/safe 原始证据覆盖日夜主题、unknown/pending 显示分离、护栏与核对入口；这只是离线桩与指定宽度下的证据，未覆盖真实网盘账号、外网站点、更大缩放/多显示器/高对比字体、安装矩阵与 Android 实机。
- **未验/待结论（当时，历史段落；新版成品见上）**：当时**成品（新便携 ZIP/安装器/安装树）尚未构建与复审，不预写通过**；原 `build/luma` 不含本轮修复；v3/v4/v5 老包保持不通过；v6r1 仅为冻结对照；真实 123/百度/夸克/Mega 账号、真实 DPAPI 跨版本、干净 Windows/交互安装/开始菜单/`.cmd` 直跑/中文路径/ACL/磁盘不足/中断清理/并发安装、Android 真机与覆盖升级、60Hz/HiDPI/RSS 均未验；"已核对"仍是用户手工判断，未与真实下载队列自动对账。



## 历史：v5 独立复审结论与第六轮修复（v6-source 独立副本；当前 Luma 见上）

- **v5 复审结论（`.tmp/review-fix/sol-review-v5/report.md`）**：v5 的冻结清单（182 项）、应用内容（129 项）、包清单（5712 项）与实际安装树独立核对一致；B-01「无回执」与 B-02「旧提交回调跨会话」的原失败路径已修复；`SetupSecHarness` 本轮**重跑** `passed=32 failed=0`（`logs/32-setupsec-harness.log`）；但 **Windows v5 网盘业务整体不通过**，三项阻塞：
  - **V5-01（High）未知行护栏只存于当前行**：扫描更新（`_apply_scanned_rows`）、检索（`panSearch`）、目录重建（`_load_pan_entries`）都会用新行替换旧行，未知标记被清成 `lockState=none / selectable=True`，全选与提交即可绕过“先核对队列”；`controller._pan_submit_unknown` 未被这些重建路径用来重新施加护栏。
  - **V5-02（High）`openShare` 回调无代次校验**：A/B 逆序打开时（B 先回、A 后回）会把 session 与目录回绑到旧的 A，而分享元数据仍是 B；关闭分享后未完成的打开回包也会把分享重新打开。
  - **V5-03（Medium）重试其他项会清空旧 unknown 集合**：`panDownloadSelected` 每次重置 `_pan_submit_unknown`，旧批次仍显示“结果未知”但人工确认按钮已无法解除它们。
  - 复审同时确认：**ZIP 不含 `tests/`**（`test_next_ui` 命中 0），47 项 unittest 跑的是冻结快照源码，成品回归靠**外部脚本 + 包内解释器**加载成品树——两者不可混称“包内契约测试”。
- **第六轮修复（独立副本 `.\.tmp\review-fix\v6-source`）**：该副本由 v5-source 复制而来，复制后按 worker-a-round5 冻结清单 **182/182 逐项哈希一致**（missing 0、mismatch 0）；工作区、旧快照、`build/**`、Junction 目标（`.venv`/`.tools`）与真实数据均未改。
  - **V5-01 修复**：状态改为**按“分享身份 + 条目身份”存放**——`PanBrowserModel._entry_state[(share_key, entry_id)]` 记录 `lockState/statusText`，`share_key = provider|分享地址`（`_pan_share_key`），**不依赖行实例、行号或批次顺序**；`_normalize_row` 在每次重建时按该状态还原护栏（`submitted` → 锁定；`unknown` → 不可选、不可勾选、显示状态文字）。`unknownRowCount`、单选、全选、`selected_submit_rows` 与 `panDownloadSelected` 的最终边界全部以该状态为准。
  - **V5-02 修复**：`panLoadShare` 捕获打开代次与分享键，`_opened` 在改 `busy/session/meta/rows` 之前校验代次；**关闭分享**递增代次并清空该分享的状态，旧的打开回包被丢弃；同链接重复打开会得到新的代次，不会回绑旧 session。
  - **V5-03 修复**：未知集合改为按分享维护（模型 `_entry_state`），`panDownloadSelected` **不再清空**旧 unknown，`panAcknowledgeUnknown` 从模型状态取当前分享的全部未知条目，因此重试其他批次后旧未知仍可独立确认。
  - **新增回归**：契约新增 4 条（未知→扫描/检索重建后仍不可提交且可人工确认；A/B 逆序打开、关闭后迟到打开、同链接重复打开；混合批次重试后旧 unknown 仍可独立确认；状态按分享隔离，同名条目不跨分享继承）。
- **可复用补丁与冻结清单**（`.tmp/review-fix/worker-a-round6/`）：`v6-source.patch`（25,339 字节，3 文件）+ 3 个分文件补丁 + `v6-source-freeze.json`（182 文件哈希；controller `5eb8f054…ee4b`、models `2e5a7f26…825`、契约 `661c769c…e50f`）+ 复现脚本（`patch_models.py`、`patch_controller.py`、`patch_tests.py`、`make_patch.py`、`v6_smoke.py`）。
- **可用于成品的外部回归脚本**：`.tmp/review-fix/worker-a-round6/v6_package_regressions.py` —— 用**目标树自带解释器**执行、只从目标树导入 `link_downloader` 并断言来源，校验 V5-01/02/03 三项阻塞（含“未知后重扫、目录切换返回、筛选重排、全选提交、混合批次重试后旧未知独立确认、A/B 逆序成功与失败、关闭后迟到、同链接重复打开不回绑旧会话”）。修前对 v6-source 未修副本运行 **exit 1**（`before-v6.json`，9 项断言失败），修后 **exit 0**（`after-v6.json`，`ok=true`）。
- **v6-source 内实测**：契约+集成 `51/51 OK`（`5.204s`）、`tests.test_ui_shell` `42/42 OK`（`18.950s`）、`scripts/check.py` `9/9 OK`；双模式抓图 offscreen/safe（Software）与 windows/full D3D11 均 `warnings=0`；1200 与 940 宽交互冒烟（加载副本内 `Main.qml`）均 `warnings=0`，未知行 `?` 徽标 + 警示边框 + “结果未知，请先核对下载队列”、右侧「N 项结果未知」块与「已核对，可重新勾选」按钮、toast 两行完整换行均可见，`addShareTasks` 调用数保持 1（无重复发送）。
- **未验/待结论**：**v6 尚未打包，无 v6 产物、无 v6 隔离安装矩阵**；v5/v3/v4 产物保持不通过；真实 123/百度/夸克账号与验证码、真实外网/yt-dlp 成品、真实 DPAPI 跨版本解密未验；“已核对”仍是用户手工判断，模型未与真实下载队列自动对账；交互冒烟仅覆盖网盘光轴链路（`Ctrl+F` 检索、跨目录扫描、离线 `.torrent` 校验、队列工作区、经典五页未做交互冒烟），940 宽只验证网盘光轴页与 toast；安装器仍仅 headless（交互 GUI/真实开始菜单/`.cmd` 直跑/非 ASCII 路径/ACL/磁盘不足/中断清理/并发安装未验）；干净 Windows/SmartScreen/非管理员、Android 真机与覆盖升级、60Hz/HiDPI/RSS 未验。**v6 须重打包后再独立复审，本轮不预写通过。**



## v5 构建、隔离验证与冻结快照（Worker A 第五轮 + Worker C 第四轮；复审结论与第六轮修复见上）

- **快照来源与“快照 ≠ 工作区”**：`.\.tmp\review-fix\v5-source\`（冻结清单 `.tmp/review-fix/worker-a-round5/v5-source-freeze.json`，SHA-256 `42d17a66…7e6a`，182 个文件：`link_downloader` 129 / `scripts` 18 / `tests` 3 / `ui_next_poc` 32）。基线是 **v4 ZIP 的应用文件与 15 个 QML**；叠加第四轮核实的 `controller.py` `f10ab176…d621`、`models.py` `1de13e7a…2199`、契约 `fbc092f4…d83c7`，再叠加第五轮的 `models.py` `642fc31f…4953`、`controller.py` `a877f8bc…f49fd0c`、`PanOpticalAxis.qml` `e07c333f…81f19b`、`Main.qml` `fc4a3a51…72a59`、契约 `29abf201…b4be2`。构建根 `.tmp/review-fix/worker-c-v5/build-root/` 与快照 **182/182 逐项哈希一致**；v5 与 v4 的应用目录差异**恰好 4 个文件**（controller/models/Main.qml/PanOpticalAxis.qml）；快照与工作区当前有 16 个应用文件 + 1 个测试文件不同（`EnergyRim`/`LinkButton`/`LinkGlyph`/`LinkSearch` 等工作区新增件**不在** v5 内），构建全程快照 182 文件零变化、工作区源码零变化。
- **可复用补丁**（`.tmp/review-fix/worker-a-round5/`）：`v5-source.patch`（48,594 字节，6 文件合并 diff）+ 6 个分文件补丁 + `v5-source-freeze.json`（182 文件哈希）+ 复现脚本（`patch_*.py`、`make_patch.py`、`grab_v5.py`、`pan_smoke_v5.py`、`smoke_v5.py`）。
- **v5 成品**：`build/c39-next-ui-v5/LinkDownload-0.0.0-win64-portable.zip`（`235,231,376` 字节，SHA-256 `93bf9a33…7c40`；`5,713` 文件、`--include-next-ui`、裁掉 `1,658`、最长条目 `113` 字符）；`build/c39-setup-test-v5/Link-C39-NextUI-v5-Setup.exe`（`235,251,200` 字节，SHA-256 `f6e42dab…5d84`），`.bundle.sha256.txt`（66 字节，SHA-256 `7b25a4cb…a70`）内容 `93bf9a33…7c40`；EXE 内 `PK\x03\x04` 偏移 `8036` 起 `235,231,376` 字节与 ZIP **逐字节相同**。安装树清单 `listed=5712`/`actual=5713`、`total_bytes=613,538,860`、`bad/extra/missing=0`、`SHA256SUMS.txt` `31424454…c7986`。
- **隔离验证**：`verify_portable.py --expect-pan123` exit 0、`29.1s`，`build/c39-next-ui-v5-verify/verify-report.json` `failures: []`、唯一 `BLOCKED` 为真实 123 账号流程；`pan123-suite-report.json` 30 项 `failures: []`；包内 `--next-ui --grab` offscreen/safe（Software，`warnings=0`）与 windows/full D3D11（`warnings=0`）；隔离 headless 矩阵（C38 首装 → 升级 v5 双入口 → v5 经典/`--next-ui` 启动与预置数据读回 → 回退 C38 清理工作台入口与 `previous.bak` → 全新 v5 安装 → 双入口启动 → 重复升级幂等 → 篡改包拒绝且现态不变 → 非法 scratch/二次回退返回 2/1）全绿；`SetupSecHarness` 本轮**重跑** `passed=32 failed=0`（编译输入为工作区 `scripts/WindowsSetup.cs` `6e99e313…56167`，未改动）。
- **测试归属必须区分（关键）**：
  - **快照内 unittest（47/47）**：`tests.test_next_ui_contracts` 31 + `tests.test_next_ui_integration` 16，在 `.tmp/review-fix/v5-source` 内以 `PYTHONPATH` 指向快照运行（`Ran 47 tests in 5.361s — OK`，日志 `worker-c-v5/logs/33-snapshot-contracts-integration.log`），覆盖第四轮 B-01/B-02 与第五轮未知结果 3 条新契约；**测的是快照源码，不是成品包**。
  - **成品包回归（外部脚本加载成品树）**：因 `build_portable.py` 只打包 `link_downloader/`，**v5 ZIP 内没有 `tests/`**（`unzip -l` 中 `test_next_ui` 命中 0）；因此包内契约由 `worker-c-v5/helpers/v5_package_regressions.py` 以**包内自带解释器** `-E -s -B` 执行、断言 `link_downloader.__file__` 位于目标树内，对 **staging 树与安装树各跑一次**，R-01~R-04 / M-06 / L-04 / B-01（含未知行防绕过与人工恢复）/ 混合回执 / 跨会话与乱序回执均 `ok=true`。**这不等价于“包内自带契约测试”**；若要包内自带测试，需改打包流程纳入 `tests/`，本轮未做。
  - **交互冒烟**：包内 `Main.qml` + 桩引擎制造“引擎断开→无回执”，1200 与 940 双宽度（staging 与安装树）均 `warnings=0`；未知行 `?` 徽标 + 警示边框 + “结果未知，请先核对下载队列”、右侧「N 项结果未知 / 请先核对下载队列，确认未入队后再单独重试」+「已核对，可重新勾选」按钮、toast 换行完整可见（全选护栏、核对恢复、手动重试 `addShareTasks` 1→2 均有记录）。
- **人工核对**：1200 宽截图目视确认两行未知状态与右侧警示块、底部两行 toast 完整；940 宽同样完整换行无裁切（即 qml-audit §8.3 指出的 toast 裁切与 unknown 不可见问题在 v5 已修）。
- **未验范围（历史，v5 复审与 v6-source 修复见上）**：真实网盘（未知结果/协议拒绝/断连重连/队列核对全为离线桩模拟；真实 123/百度/夸克账号、真实任务落盘与重复下载判定未验）；“已核对”仍是用户手工判断，模型未与真实下载队列自动对账；交互冒烟只驱动网盘光轴链路，`Ctrl+F` 检索/跨目录扫描/离线 `.torrent` 校验/队列工作区/经典五页未做交互冒烟；940 宽只验证了网盘光轴页与 toast；安装器仅 headless（未点交互 GUI、未真实开始菜单点击、未直跑 `.cmd`、未测非 ASCII 安装路径/ACL/磁盘不足/中断清理/并发安装）；无干净 Windows/SmartScreen/非管理员验收；Android A10-fix 本轮未构建未复测；60Hz/HiDPI/RSS 压测未验。**v5 独立复审未做，不预写通过。**



## v4 独立复审结论与第四轮源码修复（历史；v5 已在隔离快照中包含这些修复，见上）

- **复审结论（`.tmp/review-fix/sol-review-v4/report.md`）**：v4 打包、清单完整性、隔离安装/升级/回退/双入口与合成数据保留在**离线 headless 范围通过**（清单 `5713` 实际文件 / `5712` 条目、`bad/missing/extra` 均为空；EXE 内嵌 ZIP 与 v4 便携包逐字节相同）；R-01、R-03、R-04、M-06、L-04 的原失败场景通过，R-02 的 ID 映射与显式部分回执修复通过；但 **Windows 网盘业务整体仍不通过**，两项阻塞：
  - **B-01（High）无回执被当成“未提交”**：`pan_engine.py` 进程退出时把所有未完成 callback 统一置为失败，而上游 `AddBatch` 先落盘再应答，因此“发送后回执丢失”可能已经建好任务；旧版仍提示“剩余 N 项未提交可重试”并保留勾选，存在重复下载风险。
  - **B-02（High）提交不绑定分享代次**：批次从可变 session 取值、旧回调不校验身份，关闭或换分享后旧回包仍会锁行并以新 session 续发下一批；目录读取回调同样缺代次校验。
  - 复审另记录**冻结漂移**：v4 包内 129 个模块与 C 构建时保护清单逐项一致（`129/129`），但交付前工作区已有 11 个 QML 文件与 v4 包不同（`AmbientCanvas/CommandDock/InspectorPod/Main/PanOpticalAxis/PosterStage/QueueIsland/QueueWorkspace/SettingsOverlay/StageTokens/TimeFilmArchive`）；`controller/models/scanner` 当时一致。本轮未改动任何 QML。
- **第四轮源码修复（Worker A）**：
  - **B-01**：提交结果分三类——**确认成功**（完整回执，按原 chunk 的 entry ID 锁行并累加已确认数）、**明确未提交**（引擎在线时的协议拒绝；或本批失败后**从未发送**的后续批次 → 保持勾选可重试）、**结果未知**（引擎已断开时的无回执，或部分/模糊回执 → 释放勾选但标记 `结果未知，请先核对下载队列`，提示先核对下载队列，禁止自动重试重复提交）。
  - **B-02**：提交开始时冻结 `sessionId` 与分享代次/批次号；`panLoadShare`/`panCloseShare` 递增分享代次并作废在途批次；迟到回调先校验身份再决定是否生效，失效回调不改行、不续发；同一回调重复到达只生效一次；目录读取回调同样按分享代次校验。
  - 回归新增：控制器 `release_unknown_rows`（释放勾选、标记未知）与契约用例“无回执但可能已入队”“部分回执”“核对失败”“切换分享”“同会话新批次”“关闭分享后迟到回包”“乱序/重复回包”。
- **本轮重跑（工作区源码，未打包）**：`tests.test_next_ui_contracts` 28/28 OK（0.912s）、`tests.test_next_ui_integration` 16/16 OK（3.821s）、`tests.test_ui_shell` 42/42 OK（19.455s）、`scripts/check.py` 9/9 OK（2.4s）；修前/修后复现与哈希见 `.tmp/review-fix/worker-a-round4/report.md`。
- **未验/待结论（历史）**：v4 产物未重打包、业务仍不通过；后续 v5 已打包并通过隔离验证（见上），v4 仍保持不通过；真实 123/百度/夸克/MEGA 账号、真实外网/yt-dlp 成品、真实 DPAPI 跨版本解密未验；交互式安装 GUI、真实开始菜单点击、直接运行 `.cmd`、含空格/中文安装路径/ACL/磁盘不足/中断清理、干净 Windows VM/SmartScreen/非管理员未验；`SetupSecHarness` 未复跑；Android 真机/覆盖升级/锁屏切网未验；60Hz/HiDPI/RSS 压测未验。



## v4 构建与隔离验证（Worker C 第四轮，2026-12-19；复审已出结论，见上）

- **v4 便携包**：`build/c39-next-ui-v4/LinkDownload-0.0.0-win64-portable.zip`（`235,228,471` 字节，SHA-256 `64b99765ab08c34d9cb49812d73a450e0bf42447a097de56cccf90bd5114cb72`）；包树/ZIP 实际文件 `5713` 个，其中 `SHA256SUMS.txt` 列出 `5712` 条（不含清单自身），`actual=5713`（含 `SHA256SUMS.txt` 自身），`listed=5712`、`bad=0/extra=0/missing=0`、`total_bytes=613,525,224`（为 5712 条清单文件字节合计，不含清单自身）；`PySide6/qml` `131` 文件 / `2,269,113` 字节，`next_ui/qml` `15` 文件；`build-info.json`：Python `3.12.16`、PySide6/Qt `6.12.0`、`qml_included true`；裁掉 `1,658` 文件，最长条目 `113` 字符。
- **v4 校验与源码一致性**：`verify_portable.py --expect-pan123` exit 0、`30.4s`，`build/c39-next-ui-v4-verify/verify-report.json` `failures: []`、唯一 `BLOCKED` 为真实 123 账号流程；`pan123-suite-report.json` 30 项 `failures: []`；包内 CPython/PySide6/Qt/yt-dlp、GUI 5 页签、pan-engine 1.1.0、队列/重启/双启动器通过。源码↔包内 `link_downloader` `129/129` 文件逐字节一致；关键源码哈希 `controller.py a8d1afcb…b55c9`、`models.py 5dd1e08a…59cc3`、`share_scanner.py 768dabe1…47fc0`。
- **v4 安装器**：`build/c39-setup-test-v4/Link-C39-NextUI-v4-Setup.exe`（`235,248,640` 字节，SHA-256 `104625735f1d047c115fea556e601f825b835399ce02f9da9d25646c815dc509`）；`.bundle.sha256.txt`（66 字节，SHA-256 `3c8e0ac13025283eab34be83a7cb02d0b08b457d857106b630499187f3fd0400`）内容 `64b99765…cb72`；EXE 内 `PK\x03\x04` 偏移 `8036` 起 `235,228,471` 字节与 v4 ZIP 逐字节相同。
- **隔离 headless 矩阵（Worker C 第四轮）**：C38 首装（仅经典入口）→ v4 `--verify-upgrade`（双快捷方式 + `previous.bak`；保留设置/历史/paused 任务/marker 读回）→ v4 经典入口与 `--next-ui` full/D3D11（`warnings=0`）→ `--verify-rollback` 回退 C38（自动清理 `Link 光学工作台.lnk`/`previous.bak`，数据保留）→ 二次回退 exit 1/非法 scratch exit 2 且不破坏现态 → v4 全新安装（`5713` 文件、树校验 `5712/5713`、`manifest 6d22b4e7…`）→ 双入口 safe/full 启动（`warnings=0`）→ 同版本重复升级幂等 → 篡改包升级被拒（`安装包校验失败，请重新获取安装包。`，快捷方式与安装树未变）。受保护清单 `41,799` 文件前后哈希一致；真实 AppData `52` 文件/`57` 行（含目录）零变化；真实安装目录/开始菜单/注册表未创建。证据 `.tmp/review-fix/worker-c-v4/report.md`、`logs/matrix/`。
- **源码修复（round1~round3）**：T-01 5 站图集 `#media=`、T-02 `addShareTasks` entries 对象/openShare link、T-03 `preview=True` 与 `coverFailed`、T-04 回执与重试；R-01 `listDir` 真实数组（含空目录/畸形）；R-02 TaskView 任务 ID≠文件 ID 与部分回执核对队列；R-03 stop/resume in-flight 目录；R-04 MEGA 22–43 位手工密钥最终边界；M-06 需支持站点且真实 `isLive` 才启用直播；L-04 移除 `C:/mock/Downloads` 残留（无目标返回 False）；以及 M-01~M-05/M-07、L-03、N-01~N-04 与 Android T-06。round3 回归：契约 `22/22`、集成 `16/16`、UI shell `42/42`、`check.py` `9/9`；Worker C v4 复跑 `38 tests (22+16) — OK`，staging 与安装后包内 `verify_package_rounds` 均 `ok=true`（R-01~R-04/M-06/L-04）。
- **未验/待结论**：v4 独立复审已出结论（业务仍不通过，见顶部）；真实 123/百度/夸克/MEGA 账号、真实外网/yt-dlp/成品、真实 DPAPI 跨版本解密未验；交互式安装 GUI、真实开始菜单点击 `.lnk`、直接运行两个 `.cmd`、含空格/中文安装路径/ACL/磁盘不足/中断清理、干净 Windows VM/SmartScreen/非管理员未验；`SetupSecHarness` 未复跑（沿用主控代跑 32/32）；Android A10-fix 仅离线/构建有条件通过、设备验收未通过；60Hz/HiDPI/RSS 压测未验。


## 第二轮（sol-review）修复记录（已包含在 v4；历史）

- **复审结论**：现有 `build/c39-next-ui-v3/LinkDownload-0.0.0-win64-portable.zip` 与 `build/c39-setup-test-v3/Link-C39-NextUI-v3-Setup.exe` 的 Windows 业务链路**不通过**——R-01 `listDir` 真实数组响应未适配；R-02 `addShareTasks` 任务 ID 被当文件 ID；R-03 停止/恢复丢失 in-flight 目录；R-04 MEGA 手工密钥未按既有格式且 43 位合法 key 被误拒。安装器隔离 headless 矩阵通过仅证明安装/快捷方式/内嵌包一致，不消除业务阻塞。Android `build/a10-fix/Link-A10-fix-android.apk` 仅源码/构建/离线回归**有条件通过**，设备验收未通过；按 ROADMAP 完整交付尚不满足（干净 Windows、真实网盘/站点样例、Android 真机等未验）。
- **R-01 修复**：`share_scanner.directory_entries()` 统一适配真实 `[]share.Entry` 数组（空数组为合法空目录）并拒绝畸形响应；`controller.panActivateRow`、`panJumpBreadcrumb` 与 `ShareScanner` 共用；畸形时提示“文件夹返回异常，已保留原目录”/计为未读。
- **R-02 修复**：完整成功批次按原 chunk 的 entry ID 锁定行并累加已确认数；部分/不明确回执不再用任务 ID 映射文件，不锁定行、不声称“剩余均未提交”，提示“无法可靠对应到所选文件，请先核对下载队列后再决定是否重试”；无任务回执的传输错误仍保留“剩余 N 项未提交可重试”。
- **R-03 修复**：`stop()` 将 in-flight 目录放回 pending 头部，`resume()` 重发；迟到回调按 token 忽略；不漏目录、不重复、不误记未读。
- **R-04 修复**：`provideSecret` 与 `panLoadShare` 最终边界按 provider 校验；MEGA 复用 `link_input.mega_typed_key`/`MEGA_KEY`（22–43 位 URL-safe，可选一个前导 `#`），其他 provider 保留 32 字符与控制字符限制；密钥不进入分享元数据、状态文案或 toast。
- **本轮重跑（工作区源码，未打包）**：`tests.test_next_ui_contracts` 20/20 OK（0.663s）、`tests.test_next_ui_integration` 16/16 OK（3.676s）、`tests.test_ui_shell` 42/42 OK（19.457s）、`scripts/check.py` 9/9 OK（6.6s）；修前复现与修后证据见 `.tmp/review-fix/worker-a-round2/report.md`。**当时 v3 未重打包；后续 v4 已构建并通过隔离验证（见顶部），旧 v3 仍不通过；复审须在 v4 独立复审后进行。**

## 第一轮独立评审修复 · 桌面端 next_ui（Worker A，已打入 v3；R-02 映射已在第二轮更正）

- **修复范围**：T-01 5 站图集入队 URL（改用各站 `selection_url(canonical, selection)` 生成 `#media=<selection>`；缺失/非法 selection 标不可选且不入队，禁止回退无 `#media=` 的 canonical）、T-02 网盘 `addShareTasks` 参数（`{"sessionId", "entries": [完整 entry 对象], "saveDir"}`，并同步对齐 `openShare` 为 `{"link": {"provider","url"}, "pwd"}`）、T-03 封面管道（inspect 请求真实带 `preview=True`；`DownloadJob.start` 新增显式关键字 `preview=False`，无像素/取消/错误/超时经 `coverFailed` 退出 `loading`）、T-04 分批回执核对（`share_index.receipt()`；第一轮按任务 ID 锁定行，R-02 已在第二轮改为完整成功按原 chunk entry ID 确认、部分回执提示核对队列，见顶部）；M-01~M-06 与 L-03/L-04/N-01~N-03 同步修复。
- **接口/版本**：应用版本仍 `0.0.0`（未升版）；Python `3.12.16`、`PySide6-Essentials 6.12.0` / Qt `6.12.0`、yt-dlp `2026.11.23` + yt-dlp-ejs `0.8.0`；`engines.lock.json` 仍锁 `LinkDownloader-2.8.1-windows.zip`（pan-engine `465eb327…`）。`StageImageProvider` 缓存上限 32（LRU）；路由快捷键 1/2/3/4 对应 `entry/pan/queue/history`。
- **验证（Worker A，见 `.tmp/review-fix/worker-a/report.md`）**：`tests.test_next_ui_integration` 16/16 + 新增 `tests.test_next_ui_contracts` 16/16 合并 `32/32 OK`（`4.351s`）；`tests.test_ui_shell` `42/42 OK`（`18.663s`）；`scripts/check.py` `9/9 OK`；`ui_next_poc/tests` `16/16 OK`（`5.258s`）；真实 `pan-engine.exe` 离线探测 `addShareTasks` 不再报 `unmarshal ... share.Entry`（bogus session 返回“解析结果已过期，请重新解析链接”），`openShare` 的 `link` 对象能解析出 provider；隔离 `--data-dir` 的 `--next-ui --no-engine --grab` 在 offscreen/safe（Software）与 windows/full（Direct3D11）均 `warnings=0`。**未验**：真实外网/账号、真实图集下载、真实封面抓取；当时未复审，独立复审结论见顶部。

## 独立评审修复 · Android A10-fix（Worker B，隔离构建，未设备运行）

- **源码与产物**：`android/src/app/link/mobile/TransferService.java` 已改为 3 参 `startForeground(..., ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)`；`scripts/WindowsSetup.cs` 已加固重解析点/路径校验与 `--verify-upgrade`/`--verify-rollback` 入口；`scripts/build_portable.py` 仅更新过时顶部注释（N-04，零逻辑改动）。离线 Gradle 隔离构建产出 `build/a10-fix/Link-A10-fix-android.apk`（`2,752,068` 字节，SHA-256 `92662926e5eea00ff54713ed14c39de3009fe015994a3d6e834778b7b9793afb`，仍 `0.10.0-a10` / versionCode 10；`apksigner` v2 与 `zipalign -c 4` 通过；`javac`/`javap` 确认 3 参重载与 `iconst_1`）。
- **验证与阻塞（Worker B，见 `.tmp/review-fix/worker-b/report.md`）**：Android 离线 4 套件 `check_parser`/`check_range`/`check_a08`/`check_a09` 均 exit 0（passed 5 / failed 0 与 passed 6 / failed 0 等）。**先前工具限制 ≠ 实际结果**：Worker B 当时在工具沙箱内 `csc.exe`/`SetupSecHarness` 被安全策略拦截，未能编译/运行；随后主控在具备权限环境编译 `scripts/WindowsSetup.cs` 并代跑 `SetupSecHarness` **32/32 通过**（item 115 e903/e906；覆盖合法安装、畸形 SHA256SUMS/路径穿越、ZIP 条目穿越、既有目录 Junction 与清理）；`--verify-upgrade`/`--verify-rollback` CLI 与隔离安装/升级/回退矩阵已由 Worker C 第二轮 headless 实测通过（见下）。`build/a10-fix` APK 未在模拟器/真机运行（3 参 `startForeground` 运行时行为未设备取证）；`build/a10/Link-A10-android.apk`（`19f4761e…`）未改，仍为旧基线。

## Android A10 旧基线 · Android 15 补验记录（评审前旧 APK）

- 以下为对**旧 `build/a10/Link-A10-android.apk`**（`19f4761e…` 未变）的历史实测：在 E 盘 Android 15（API 35）模拟器 `Link15` 完成动态深浅取色、`1280×800dp`（`>=840dp`）宽屏双栏、真实 `FGS (dataSync) timed out`（`16 ms` 内干净停服、断点 `14.8 MB / 96.0 MB` 提示）与多密文批量恢复（`CRASH_LINES=0`，C 盘零增长，6 张截图见 `.tmp/a15/shots/`）。
- 旧记录将 `startForeground` 未传 3 参称为“无害警告”，经独立评审判定**低估**（T-06）：`targetSdk=35` 下 API 31+/34+ 的后台启动路径不合规；旧 APK 未修，修复仅存在于 `build/a10-fix` 源码与 APK（尚未设备复验）。旧记录不作为 `a10-fix` 验收。

## 独立评审修复 · 隔离便携包 v3（Worker C，已构建并验证）

- **新包**：`build/c39-next-ui-v3/LinkDownload-0.0.0-win64-portable.zip`（`235,227,036` 字节，SHA-256 `c7e73a3e8d8cc0b3b9c2458889a035adf1835da995c042afc78de370de5d0e8a`，`5,713` 文件，`--include-next-ui`，裁掉 `1,658` 文件，最长包内路径 `113` 字符；包内 `build-info.json`：`version 0.0.0`、Python `3.12.16`、PySide6/Qt `6.12.0`、`qml_included true`；`PySide6/qml` `131` 文件 / 未压缩 `2,269,113` 字节）。
- **验证（Worker C，见 `.tmp/review-fix/worker-c/report.md`）**：`verify_portable.py --expect-pan123 --work build/c39-next-ui-v3-verify` exit 0、`29.6s`，`verify-report.json` `failures: []`，唯一 `BLOCKED` 为“real 123 account flows”；包内纯净环境 `--next-ui --grab` offscreen/safe（Software）与 windows/full（D3D11）`warnings=0`；包内冒烟确认代码来源在包内、5 站图集 URL 过各站 `_selection_request()`、`DownloadJob preview` 参数生效；包树 `SHA256SUMS.txt` 复核未变。
- **未验/边界**：真实 123/百度/夸克账号与验证码、真实外网站点成品（图集/封面/分集/直播/评论）、真机切网/锁屏/厂商后台策略、干净 Windows 首次启动、60Hz/HiDPI 实机手感均未验。旧 `build/c39-setup-test/Link-C39-NextUI-Setup.exe`（`478b6b3f…`）是评审前旧包，不得视为 v3 安装器；新 v3 安装器 `build/c39-setup-test-v3/Link-C39-NextUI-v3-Setup.exe` 已构建（`235,247,104` 字节，SHA-256 `EE53280BCF1ACAE40FCE328168784A1045C15AAC58845ABFDA4F414890818F22`；`.bundle.sha256.txt` 载 v3 ZIP 哈希 `c7e73a3e…`）。**隔离安装/升级/回退矩阵（Worker C setup 第二轮，已实测）**：以安装器内置 headless 接口在 `.tmp/review-fix/worker-c-setup/` 的隔离 scratch 上完成并通过：C38 首装（仅经典入口）→ `--verify-upgrade` 升级 v3（双快捷方式、`previous.bak`；C38 与 v3 并存）→ v3 经典入口与 `--next-ui` full/D3D11（`warnings=0`、`startup_ms=1084.6`）启动并读回保留设置/任务/历史/marker → `--verify-rollback` 回退 C38（自动清理 `Link 光学工作台.lnk` 与 `previous.bak`，数据保留、经典入口启动与读回通过）→ 二次回退/非法 scratch 按预期失败且不破坏现态 → v3 全新安装（5713 文件/`SHA256SUMS` 5712 匹配）→ 双入口 safe/full 启动（`warnings=0`）→ 重复升级幂等 → 篡改包升级被拒（`安装包校验失败，请重新获取安装包。`，快捷方式与安装树未变）。受保护目录/产物 11,331 文件前后哈希一致；真实 AppData 52 文件零变化，未创建真实安装目录/开始菜单/注册表项。证据 `.tmp/review-fix/worker-c-setup/report.md`。**隔离验证边界**：仅走安装器 headless 内置接口，未点击交互式安装 GUI、未从真实开始菜单点击 `.lnk`（仅核对 `.lnk` 属性并用安装树等价参数启动）、未直接执行两个 `.cmd`；scratch 路径为 ASCII，未覆盖含空格/中文安装路径、权限受限目录、磁盘不足、安装中断清理；未复跑 C# reparse/junction harness（此前 32/32），未在干净 Windows VM/非管理员/SmartScreen 环境实测；未用真实账号/网络/DPAPI 账号文件，未验托盘/热键实机与首次启动欢迎页。**独立复审结论见顶部（现有 v3 不通过；A10-fix 离线有条件通过、设备未验）；须重打包后复审。**

---

## 以下为评审前历史记录（旧包与修复前代码/测试快照，不代表当前状态）

## 隔离便携测试包 `build/c39-next-ui/`（2026-12-19 第 2 批快照）

- **成品信息**：`build/c39-next-ui/LinkDownload-0.0.0-win64-portable.zip`（`235,222,599` 字节，`SHA-256: 245e1309f1bea1558ba031ed24ecd7c4f70b358a94f34c0e84536e726ae12f76`，`5,713` 文件，裁掉 `1,658` 个多余文件，最长包内路径 `113` 字符）。同时保留 `启动链接下载.cmd`（经典五页）与新增 `启动光学工作台.cmd`（Qt 6 QML `--next-ui`）。
- **验证证据**：
  - `scripts/verify_portable.py --expect-pan123 --work .\build\c39-next-ui-verify`：`28.7s` 全部本地检查通过（解压至含中文空格路径，最长 `189` 字符 `< 260`；`5,712` 文件哈希前后一致；30 项 `pan123` 套件、回环下载与重启恢复、双启动器及 `24` 项真实 `AppData` 元数据未变；唯一 `BLOCKED` 为未使用真实 123 账号）。报告见 `build/c39-next-ui-verify/verify-report.json`。
  - 包内纯净环境 `--next-ui` 冒烟（无 `PYTHONPATH`/`.venv`/宿主 Python）：`启动光学工作台.cmd` 无宿主路径泄漏；`offscreen`/`safe`（`235.0 ms`）与 `Direct3D11`/`full`（`732.1 ms`，含真实 `pan-engine.exe` 启动）均退出码 `0`、`warnings=0`，截屏 `.tmp/next_ui_shots/bundle_next_ui_d3d11.png` 目视通过。
- **未验边界**：真机在线 `yt-dlp` 抓元信息/封面/分集、真实网盘账号扫码与验证码、60Hz/HiDPI 实机体验、干净机与安装器升级验证、手机端 A10 真机/Android 15 收口。

## 光学媒体工作台 QML 正式融合迁移 · 第 2 批（2026-12-19 落地）

- **新增模块与能力**：
  - [preview_bridge.py](../link_downloader/next_ui/preview_bridge.py)：复用 `DownloadJob` 与 `preview_service.decode_pixels`，支持 `inspect` / `inspect_parts` / `inspect_collection` / `inspect_space` / `inspect_favorites` / `inspect_youtube_playlist`、RGBA 封面入 `StageImageProvider`、`extract_cover_palette` 封面取色、分集勾选独立入队与清缓存。
  - [share_scanner.py](../link_downloader/next_ui/share_scanner.py)：复用 `share_index.Index` 实现异步 BFS `listDir` 跨目录扫描、停止/续扫/重试未读目录与实时过滤。
  - [PanAuthOverlay.qml](../link_downloader/next_ui/qml/PanAuthOverlay.qml)：接入 `PanEngine` `startQR`/`pollQR` 扫码登录（123 去昵称）与 `captcha`/`pendingCaptchas` 验证码模态，`Escape` 按层关闭；[PanOpticalAxis.qml](../link_downloader/next_ui/qml/PanOpticalAxis.qml) 接入扫描控制、分批 50 项提交与停止、`closeShare` 及 `torrent_input` 离线校验 `QProcess`。
  - `ClipboardWatcher` 真实监听与底部单条脱敏提示条（已移除 `CommandDock` 内重复重叠条）；`Ctrl+I` 复用 `import_links` 支持文本清单、二维码图片与 `.torrent` 导入；`GlassSurface` 新增 `denseFrost` 收敛日间设置弹窗对底层标题的透出。
  - [build_portable.py](../scripts/build_portable.py) 新增 **opt-in** `--include-next-ui`（默认关闭不变），将 `PySide6/qml` 从 `13.24 MiB` 裁至 `2.16 MiB`（`131` 文件，最长路径 `80` 字符）。
- **验证证据**：`compileall` 退出码 `0`、`tests.test_next_ui_integration` `12/12 OK`（`2.990s`）、`tests.test_ui_shell` `42/42 OK`（`18.873s`）、`scripts/check.py` `9/9 OK`；`D3D11` 三帧（`.tmp/next_ui_shots/prod_03_settings.png`、`prod_04_clipboard.png`、`prod_05_pan_qr.png`）`warnings=0` 目视通过。
- **待下一步拍板**：在隔离目录（不覆盖 `build/c38/`）构建含 `--include-next-ui` 的便携测试包并跑解压/启动/D3D11 验证，以及真机 60Hz/HiDPI、真实 `yt-dlp` 抓元信息/封面与真实网盘扫码验收。

## 光学媒体工作台 QML 正式融合迁移 · 第 1 批（2026-12-19 落地）

- **代码入口**：`link_downloader/next_ui/`（`app.py`、`controller.py`、`models.py`、`tokens.py`、`image_provider.py` 与 `qml/*.qml` 共 14 个视图文件），`link_downloader/__main__.py` 仅加 3 行 `--next-ui` 分发钩子；新增集成测试 `tests/test_next_ui_integration.py`。
- **真实接线**：已接入 `SettingsStore`、`VideoQueue`、`PanEngine`、`HistoryBridge`、`link_input.parse_with_bt`、`media_binding`、`download_queue`、`failure_help`、`transfer_metrics` 与 `share_index`；提取码与原始 URL 仅留私有内存字典不透出 QML，网盘引擎 123 去昵称、MEGA/BT 免登录、高对比度仅当前会话生效。
- **验证证据**：末尾 2 处视觉微调（`SettingsOverlay.qml` 标题与 `controller.py` `cover_key` 来源色）后已复跑 `compileall` 退出码 `0`、`tests.test_next_ui_integration` `6/6 OK`（`2.869s`），重采 `D3D11` 三帧（`.tmp/next_ui_shots/prod_01_empty.png`、`prod_02_parsed.png`、`prod_03_settings.png`，`warnings=0`）目视核验通过；此前同轮已跑通 `tests.test_ui_shell` `42/42 OK`（`20.112s`）与 `scripts/check.py` `9/9 OK`。
- **试跑命令**：`$env:PYTHONPATH='.'; .\.venv\Scripts\python.exe -m link_downloader --next-ui`
- **待第 2 批补齐**：真实 `DownloadJob` 元信息/选集/图集/封面抓取、网盘扫码登录与验证码弹窗、`ClipboardWatcher` 自动接线、`ShareSearch` 异步目录扫描与 `.torrent` 离线校验弹窗、`scripts/build_portable.py` 精简 QML 打包白名单与实机 60Hz/HiDPI 验收；日间设置浮层磨砂对底层粗标题的轻微透出也可在第 2 批收敛。

## 光学媒体工作台 PySide6 + QML 独立原型（2026-12-19 冻结，零污染现网）

- **交付资产**：[设计规范](../design/next_ui/DESIGN_SYSTEM.md)、[Python↔QML 契约](../design/next_ui/bridge_contract.md)、[P4 实机与体积验收](../design/next_ui/poc_acceptance.md)、开源与环境研究 `design/next_ui/research/`（`qt_qml_env.md`、`gene_mapping.md`、`motion_shader_params.md`、`license_compliance.md`）以及独立原型包 `ui_next_poc/`（32 源文件、8 个合规合成 fixture、11 个 QML 组件与 5 个 `QAbstractListModel`）。
- **核心架构**：采用无 runtime `qsb.exe` 依赖的 `MultiEffect`（RHI）+ 低分辨率 `Canvas` 4 光核氛围场（`L_bg <= 0.09`）+ `safe`/软件后端高对比哑光降级（0 个激活 `MultiEffect`/`ShaderEffect`/`SpinBox`）；实现悬浮命令坞混合裂变、62:38 海报舞台、夸克/百度/123/MEGA 光轴分栏、能量波形与 6 阶段灯珠悬浮队列岛、时间胶片历史与磁吸参数舱。
- **实测证据**：`ui_next_poc/tests` 16 项全通过（`4.942s`，覆盖 `S1–S6`/`K1–K8`/`T1`/`T3`/`O1–O3`/`Z1–Z6`）；D3D11 首帧冷启 `673–795 ms`、`warnings=0`，增量 QML 资源裁减后约 `6–7 MiB`；重跑 `scripts/check.py` 9 项全 `OK`、`android/tests` 4 套件复跑全通过（237 断言）；受保护产物 `A10 APK` 与 `C38` 安装/便携包 SHA-256 零变动。
- **启动试看**：`$env:PYTHONPATH='.'; .venv\Scripts\python.exe -m ui_next_poc.app --fixture bili-parts`（可从右上角 `设置 (Ctrl+,)` 一键切换 8 个验收场景、夜/昼/高对比主题及 `full`/`balanced`/`safe` 渲染档）。

工作区桌面端原 `QWidget` 五页及弹窗现已完成 **Gemini + Material 3 Expressive（QWidget）** 风格统一与深浅色重塑，既有解析、队列、持久化与快捷键契约零破坏保留。因负责人反馈希望探索更具冲击力、更丝滑华丽的融合桌面视觉方案，**现网 `link_downloader/` 已按指示暂停 C39 打包并保持稳定基线**，供与 QML 原型同台对照决策。

## 阶段 3 桌面重构与暂停节点（2026-12-19）

- **已完成改动（可随时通过 `.tmp/c39/before/` 与 `.tmp/c39/batch2-before/` 回退）**：
  - [theme.py](../link_downloader/ui/theme.py)、[icons.py](../link_downloader/ui/icons.py)、[components.py](../link_downloader/ui/components.py)、[gemini_workspace.py](../link_downloader/ui/gemini_workspace.py)（新增）：统一蓝紫深浅双色体系、M3 Expressive 大圆角与禁用/焦点状态规则、`sparkle`/`sparkles`/`sidebar-toggle` 图标、可手动折叠侧栏（`220px`/`68px`）、Hero 欢迎区及焦点联动胶囊输入台。
  - [__main__.py](../link_downloader/__main__.py)、[link_page.py](../link_downloader/link_page.py)、[pan_page.py](../link_downloader/pan_page.py)、[download_queue.py](../link_downloader/download_queue.py)、[history_page.py](../link_downloader/history_page.py)、[settings_page.py](../link_downloader/settings_page.py)、[onboarding.py](../link_downloader/onboarding.py)、[about_dialog.py](../link_downloader/about_dialog.py)：五页与弹窗全面接入新卡片层次、页签快捷胶囊与全页主题图标刷新（`apply_palette`）。
- **验证证据（最终改动收口后实测）**：
  - `compileall` 退出码 `0`、`scripts/check.py` 9 项核心检查全 `OK`（退出码 `0`）。
  - `tests.test_ui_shell` 等 22 个 UI/队列/网盘/历史/设置/质量关联套件（`PYTHONPATH=.;.\tests`）共 **`236` 项全通过**（`0` 跳过、`0` 失败、`312.462s`）。
  - 10 张真实中文离屏截图（`QT_QPA_PLATFORM=offscreen`，`QT_QPA_FONTDIR=C:\Windows\Fonts`）保存于 `.tmp/c39/shots/01_*.png` ~ `10_*.png`。
- **暂未执行（已按指示停步）**：未运行 `scripts/build_portable.py` 与 `scripts/build_setup.ps1`，`build/c39/` 未生成；`test_integrated_workflow` 与 `test_cn_*` 等第一批改动后跑过的非第二批直接改文件套件未在最终微调后二次重复全跑。
- **保留未动产物**：[A10 APK](../build/a10/Link-A10-android.apk)、[Android A10 源码](../archives/source/Link-A10-Source.zip)、[Windows C38 安装包](../build/c38/Link-C38-Setup.exe)、[Windows C38 便携包](../build/c38/LinkDownload-0.0.0-win64-portable.zip)。

## Android A10（阶段 2）既有基线

**2026-12-18 · 工作区 `.` · Android A10（阶段 2 Compose + M3 Expressive，`0.10.0-a10`）已交付内测，Windows 保留 C38。**

阶段 2 完成 Android 端向 **Kotlin + Jetpack Compose + Material 3 Expressive（material3 1.5.0）** 的全面迁移与视觉重构，设计融入 **Google Gemini** 底部胶囊输入台、渐进披露底部抽屉、波形进度条、深浅自适应主题与宽屏分栏画布，同时直接复用 A09 已验证的纯 Java 核心与持久化索引，支持从 A09 原地覆盖升级不丢记录。

## 接手先看

1. [短交接](NEXT.md)、[协作规则](DEVELOPMENT-RULES.md)、[手机端使用和复测说明](../android/README.md)。需要回查电脑版时再读 [对标矩阵](PARITY-MATRIX.md)。
2. [A10 APK](../build/a10/Link-A10-android.apk) · [Android 源码快照](../archives/source/Link-A10-Source.zip) · [验证记录](../build/a10/checks.json) · [引导页](../build/a10/Link-A10-hero-light.png) · [Gemini 工作台与批量条](../build/a10/Link-A10-workspace-batch.png) · [波形进度与实时队列](../build/a10/Link-A10-live-wavy.png) · [断点展示恢复](../build/a10/Link-A10-checkpoint-restore.png) · [深色模式](../build/a10/Link-A10-dark-mode.png)。
3. 历史手机端交付保留：[A09 APK](../build/a09/Link-A09-android.apk) · [A09 源码](../archives/source/Link-A09-Source.zip) · [A08 APK](../build/a08/Link-A08-android.apk) · [A08 源码](../archives/source/Link-A08-Source.zip) · [A07 APK](../build/a07/Link-A07-android.apk) · [A07 源码](../archives/source/Link-A07-Source.zip)。
4. [Windows C38 安装包](../build/c38/Link-C38-Setup.exe) · [便携包](../build/c38/LinkDownload-0.0.0-win64-portable.zip)。历史记录保留未动，下一轮（阶段 3）建议将桌面端体验向统一设计与状态语义靠拢。

## 已有能力与证据边界

| 范围 | 交接时状态 |
|---|---|
| Android 10+ Kotlin/Compose | A10 版本 `0.10.0-a10`，`versionCode 10`，Gradle 9.4.1 + AGP 9.1.0 + R8 压缩（APK 2.62 MB），沿用 A01 签名；Android 11 模拟器从 A09 覆盖升级保留已加密记录与「恢复下载」。 |
| M3 Expressive + Gemini UI | `MaterialExpressiveTheme(MotionScheme.expressive())`、动态取色 + Gemini 蓝紫深浅双色系、Edge-to-Edge、底部胶囊 Composer、常驻批量栏、M3 `SingleChoiceSegmentedButtonRow`、`LinearWavyProgressIndicator` 波形进度与 `ContainedLoadingIndicator`、`ModalBottomSheet`（123 云盘保留 `SecureFlagPolicy.SecureOn`）、`>=840dp` 宽屏双栏。 |
| 复用 A09 纯 Java 内核 | `LinkPlanner`、`TaskSnapshot`、`ErrorMapper`、`ShareParser`、`DirectBatch`、`TransferQueue`、`RangeFile`、`DocumentCopy`、`TaskIndex`、`ServiceExit`、`TransferService`、`ResumeLink` 全部零改写直接驱动。 |
| 离线与模拟器证据 | `check_parser.py`、`check_range.py`（14 场景）、`check_a08.py`（186 断言）、`check_a09.py`（237 断言）全通过 0 失败；`LinkX` Android 11 模拟器通过 A09→A10 升级、深浅主题、123 云盘安全抽屉、剪贴板、302/503/404/403、0.66s 暂停与队列接续、强停 18.9 MB 断点续传至 96 MiB 完整哈希一致。 |
| 尚未取证 | `>=840dp` 平板/折叠屏实机双栏渲染、Android 15 真实 `onTimeout` 与 Android 12+ 壁纸动态取色、真机切网锁屏、真实网盘账号、B 站/Dropbox 真实外网成品、多密文项「全部恢复已加密链接」点验。 |

## 代码入口与容易踩的坑

- Kotlin + Compose 界面层：[android/compose/app/link/mobile](../android/compose/app/link/mobile)：
  - [MainActivity.kt](../android/compose/app/link/mobile/MainActivity.kt)：`ComponentActivity` + Edge-to-Edge + 自适应壳（`<840dp` 底部导航，`\>=840dp` 双栏）+ `OpenMultipleDocuments` / `ACTION_SEND`。
  - [LinkViewModel.kt](../android/compose/app/link/mobile/LinkViewModel.kt)：`StateFlow<LinkUiState>`、`SavedStateHandle` 跨重建状态恢复、123 云盘内存会话管理、协程 IO 异步校验与任务刷新。
  - [GeminiWorkspace.kt](../android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt)、[TasksSurface.kt](../android/compose/app/link/mobile/ui/components/TasksSurface.kt)、[PanBrowserSheet.kt](../android/compose/app/link/mobile/ui/components/PanBrowserSheet.kt)、[DialogsAndSheets.kt](../android/compose/app/link/mobile/ui/components/DialogsAndSheets.kt)、[LinkTheme.kt](../android/compose/app/link/mobile/ui/theme/LinkTheme.kt)。
- 纯 Java 引擎与前台服务：[android/src/app/link/mobile](../android/src/app/link/mobile)（保持独立目录以便 `check_a09.py` 等 JVM 单测直连 `javac` 编译）。
- **构建提醒**：`androidx.compose.material3:1.5.0` 依赖 `compileSdk = 37`、AGP 9.1+、Gradle 9.4+ 与 JVM 11 字节码目标（`targetSdk` 维持 35 不变）。ProGuard 已保留 `MainActivity`、`LinkViewModel`、`TransferService`、`ResumeLink`。

## 环境、构建与恢复

工作区无 Git。A10 改动前基线备份于 `.tmp/a10/before/` 与 `.tmp/a10/before-sha256.txt`。恢复 A09 可用 `Link-A09-Source.zip`。

PowerShell 在项目根目录运行：

~~~powershell
$env:ANDROID_HOME = 'E:\AndroidSdk'
.venv\Scripts\python.exe android/tests/check_parser.py
.venv\Scripts\python.exe android/tests/check_range.py
.venv\Scripts\python.exe android/tests/check_a08.py
.venv\Scripts\python.exe android/tests/check_a09.py
.venv\Scripts\python.exe android/build.py
~~~

专用模拟器 `LinkX`（AVD `.\.tmp\a01\avd`、ADB `-P 5089`、`emulator-5586`）与回环服务结束时已关闭，测试应用与测试文件已清理。A10 构建产物：

- `build/a10/Link-A10-android.apk`（2,752,068 字节，SHA-256 `19f4761e107dc1f437542ff090270b3bd7f834c30ead66a0b1710ed1b9d10431`）
- `Link-A10-Source.zip`（50 个条目，112,726 字节，SHA-256 `140846911e5fe17aae1d1a161e3bb2df82585cd207e682648f2c4c7aa9ebb0e0`）

---

## 历史交接记录

> 2026-12-18 Android A09 已交付内测（`0.9.0-a09`，APK SHA-256 `ea83fb80…`，源码包 `267606ca…`）。完成高危网络/并发/空间预检稳态加固、原地 diff 防吞点击、明确错误文案直显与纯 Java 核心解耦（237 项离线断言与 LinkX 模拟器验收全通过）。

> 2026-12-16 Android A08 已交付内测（`0.8.0-a08`，APK SHA-256 `4a6b9e65…`，源码包 `b751a53e…`）。完成批量直链多选去重确认、队列状态分离与排队即时暂停、长队列断网/强停/重启/停服务恢复，模拟器实测与 168 项离线断言通过，保留 C38。以下为更早历史。

> 2026-12-16 Android A07 新增直链仅 Wi-Fi、速度与大小显示。独立模拟器测试包完成 96 MiB 强停、切网续传和哈希校验。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-16 Android A06 新增可选的本机直链加密恢复、断点间隔上限和 123 重新授权入口。模拟器与本地回环分别验证，真实账号和真机仍待测。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-16 Android A05 新增 123 云盘开放平台个人令牌入口、目录浏览和下载，接口使用模拟响应验证。模拟器断网后后台恢复样片测试通过。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-16 Android A04 支持系统选择器授权多选、任务筛选、移除记录和清理未完成任务。模拟器本机文件验证通过，普通网盘分享仍走官方页。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-16 Android A03 新增后台下载、断点恢复、音视频合并、123 云盘文件直链与国内网盘官方页面入口。Windows C38 保留。见 [最新说明](NEXT.md)。以下为历史。

> 2026-12-16 Android A02 已完成模拟器升级和 B 站分集解析验证，新增 Dropbox 公开单文件入口，两个来源的成品未实测。Windows C38 保留。见 [最新说明](NEXT.md)。下文为历史。

> 2026-12-16 Android A01 已启动。模拟器系统分享与 HTTPS 媒体直链下载已验，调度与重试由 ADB 触发，真机和站点解析未验。Windows 仍为 C38。见 [最新说明](NEXT.md)。

> 2026-12-16 C38 更新。D03 接入 PikPak 匿名下载，真实引擎识别和模拟入队通过，公网成品未验。G04 安装、升级和程序回退在临时目录通过，干净机与数据迁移未验。见 [最新交接](NEXT.md)。下文为历史记录。

> 2026-12-16 C37 Windows 内测增加二维码图片导入，离线 76 项、包内 34 项通过。见 [最新交接](NEXT.md)。以下为历史。

> 2026-12-16 当前为 C36 Windows 内测，下载包与证据见 [最新交接](NEXT.md)。下文为历史。

## 2026-12-16 · C35 Windows x64 内测

- 最新包 `build/c35/LinkDownload-0.0.0-win64-portable.zip`，233,617,101 字节，SHA-256 `20401fadb7142005b2ff68e48f7a0a36348653f964543f193f6bcf88b1538991`。沿用 C34 引擎，未发布。C34 和 C33 原包保留。
- 短链重复解析已修复。入口测试、隔离验证、未验项见 [NEXT](NEXT.md)，电脑版及 Android 顺序见 [主计划](MASTER-PLAN.md)。以下为上次交接。

> 2026-12-14 · CN6.5 双基线合并完成 · Windows x64 优先 · 版本 `0.0.0` 内测

## 1. 当前基线

- 项目目录：`.`（无 Git 元数据，本轮未创建提交或推送）。
- 统一基线：本机 C32 演进线 + CN5 累计补丁线，以 C08 为共同祖先逐模块三方合并，未整目录覆盖。
- C33 统一基线包（旧引擎回退）：`build/c33/LinkDownload-0.0.0-win64-portable.zip`
  - 233,377,642 bytes
  - SHA-256 `7294985339ff3bac7f9e595fdd5f2906fd0b29e8f62668f807793715759920ca`
  - 使用已在 C32 验证的 pan-engine v2.7.0 旧引擎，保留为回退包。
- C34 引擎候选包：`build/c34/LinkDownload-0.0.0-win64-portable.zip`
  - 233,617,020 bytes
  - SHA-256 `43b151d94ba47b6beebd7d82e04d19590a3a9f73cce9659652913e4b297b8653`
  - `engines.lock.json` 已切换为 Link Downloader v2.8.1 包，pan-engine SHA-256 `465eb3278659f201fa4214ca7422c6818fa3c74c7048ad0c535b4cfb2d5f6ae`；FFmpeg/FFprobe 与旧锁定包逐字节一致。
- C33 源码包（旧引擎基线）：`Link-C33-Source.zip`（包含 `link_downloader/`、`tests/`、`scripts/`、`docs/`、根文档与锁文件），1,181,368 bytes，260 个文件，SHA-256 `1AF3EE31841991563ADF0B458081DE3A74B562D2E19D67F714713E4BEF6B1A33`。
- C34 源码包（v2.8.1 引擎候选）：`Link-C34-Source.zip`，1,184,256 bytes，261 个文件，SHA-256 `5AEAC57CBD0E5B40037498EBB6801FEA6C7DDCDC4550D4E60F94B016FDB75CF6`。
- C32 包继续保留在 `build/c32/`，未被覆盖；历史临时测试日志在清理后已重建，源码与便携包未受影响。

## 2. 已吸收的 CN5 成果

- **CN1**：`domestic_share.py` 官方短链展开，B 站/抖音/小红书/快手分流；另保留 CN6 的有界短链解析与 `.cn` 域名支持。
- **CN2**：`gallery_batch.py` 图集批量补下、原图候选、实况/音乐分类、重复/已保存核对。
- **CN3**：`bili_batch.py`、`nested_parts.py`、`native_audio.py`、`comment_export.py`、`danmaku_ass.py`、`source_choice.py`、`video_output.py`、`product_check.py`：多 P/合集、字幕偏好、弹幕 ASS、原音轨、内嵌字幕、编码/策略与成品校验。
- **CN4**：`social_media.py` 与 `web_media.py` 的微博/公众号/视频号公开媒体扫描、签名地址刷新。
- **CN5**：`share_search.py`、`share_index.py`、`pan_page.py`、`pan_recovery.py`：分享搜索暂停继续、跨筛选保留勾选、每批 100 项、回执/路径冲突核对、失败目录重试与网盘恢复对话框。
- **M4/M6**：`douyin_series.py`、`live_capture.py`、`x_animation.py`、`pikpak_preview.py`（可选官方 CLI 只读预览）、Telegram 过滤/分批、评论导出。
- **赞赏码**：`about_dialog.py` + `reward_dialog.py` 已合入，支持本地 `reward-code.*` 单图、尺寸校验、显示/放大、关闭；本机未发现用户已配置图片，因此入口默认隐藏，未擅放任何第三方收款码。
- **测试与交互**：CN5 的 22 个应用模块、26 个测试模块与 15 个单独修改文件已并入，详见 `docs/history/CN65-MERGE.md`。

## 3. C32/Orca 保留内容

- C07–C31 演进、Orca `ui/output_options*.py`、`media_card*`、`episode_picker*`、`gallery_picker*` 全部保留。
- C09 输出确认/校验、C11 批量命名、C12 传输指标、C13 筛选重试、C14 优先级、C15 换目录重试、C16 失败诊断、C17 完成移除、C18 阶段显示、C19 后处理校验、C21–C28 恢复/历史/缓存/目录/默认输出、C30/C31 详情组件均保留。
- 冲突整合：`media_binding.py` 同时支持 C32 `details` 视频详情弹窗和 CN5 `preview` 封面/详情快照；`link_page.py` 统一 `batch_options`，同时保留 C32 批量命名与 CN5 批量策略、图集补下、B 站批量设置、重试失败、原音轨/评论/直播输出。
- 四个 Orca 演示脚本本轮重跑：输出组件、选集、媒体卡、图集均返回“全部检查通过”，截图已重新生成到 `.tmp/orca-*`。

## 4. 验证结果

- **Windows 全量模块回归**：103 个测试模块逐模块运行，**1761 项通过、2 项按条件跳过、0 失败、0 超时**。证据：`.tmp/cn65-modules/summary.json` 与各模块日志。
- 修复的测试基础设施：
  - 8 个 HTTPS 夹具测试的临时证书有效期由 2 天改为 10 年，避免过期误报；
  - 3 个假 yt-dlp worker 测试改用 `tests/fixtures/worker-720p.mp4` 真实 720p 成品，配合新增成品校验；
  - `test_cn_batch.py` 单独运行时自建 `QApplication`；
  - 未弱化断言，未删测试。
- **C33 便携包隔离验证通过**：5548 条 SHA-256 一致、中文/空格解压路径、Qt 6.12.0 `qwindows`、5 页签、FFmpeg/FFprobe、Deno 2.9.8、pan-engine 1.1.0、123 合成测试、回环下载、中断重开、诊断/正常启动器均通过；唯一 BLOCKED 为真实 123 网盘账号流程。证据 `.tmp/cn65-verify.log`。
- **引擎升级**：下载并校验上游 `v2.8.1` Windows 包（SHA-256 `57d6576e4388d4e5cfd3f82852d6d613da40181f83c0aeae57f80a7632cff5c4`）。候选 `pan-engine.exe`（SHA-256 `465eb3278659f201fa4214ca7422c6818fa3c74c7048ad0c535b4cfb2d5f6ae`）与现有适配器握手、ping/detect/getSettings/listTasks/accounts/shutdown 通过；放宽旧测试对新增 `pikpak` 提供方的过窄断言后，158 项引擎相关测试、46 项相邻测试及 C34 包内 30 项 123 套件通过。`engines.lock.json` 已切到 v2.8.1，C34 为引擎候选包，C33 作为旧引擎回退包保留。真实账号登录/上传下载/网盘清理仍未验收。

## 5. 真实未验项

- 真实百度/夸克/123/MEGA 账号登录、分享搜索分页、转存归属清理、断点续传与撤销授权未做。
- 抖音、快手、小红书、微博、微信视频号、B 站真实分享的解析/下载成功率、成品质量、竞品同条件对照未做；模拟响应不能当作实机通过。
- 干净 Windows 首次启动、可见桌面缩放/高分屏、安装升级回滚、正式发布未做。

## 6. 下一步

1. 用当前有效的公开分享链接完成 CN1–CN4 与 CN6 短链的真实解析、下载与成品校验，记录真实失败页和样例。
2. C34 已采用 v2.8.1 pan-engine；下一步用真实授权账号做百度/夸克/123/MEGA 小文件、分享搜索分页、断点/重启与回退验证，并为引擎新增 `pikpak` 提供方决定是否开放客户端入口。C33 保留为旧引擎回退包。
3. 在可见 Windows 桌面核对新合并的 CN5 UI 与 Orca 组件，推进真实下载稳定性（断流、重启、磁盘空间、旧任务恢复）验收。
