# Stage 5 · 浏览器扩展与工作台接收

2026-12-20 · Windows 源码限定离线通过。默认关闭，尚无可注册的独立 Host 可执行文件。真实浏览器和安装链路仍待验收。

## 使用流程与改动

- `extension/manifest.json`、`popup.html`、`popup.js`、`pages.js`、`background.js` 提供 Manifest V3 弹窗和本地服务工作线程。仅申请 activeTab 和 nativeMessaging。用户点开扩展后，可发送当前作品页，或按行粘贴、逐条勾选后发送。发送前可取消，送达后在工作台忽略。没有页面注入、远程代码、后台浏览记录扫描或凭据读取。
- `link_downloader/extension_bridge.py` 实现单帧 Host、隔离清单生成和删除、当前用户管道与投递去重。`next_ui/app.py` 通过显式参数启用。`next_ui/controller.py` 和 `next_ui/qml/Main.qml` 显示黑白来件列表。按站点、作品和分 P 查询 HistoryBridge 的资源库记录，提示仅说明存在历史版本，不能证明文件仍在或规格一致。
- 先核对 `library.public_identity`、`reopen_url_for` 和 `import_links.link_lines`。忽略不写解析历史。用户点「导入预览」才经 `appendMixedText` 和 `link_input.parse_with_bt` 追加到当前工作台，保留已有条目，此时可开始常规网络解析。用户另行确认下载才进入现有队列，复用相同待处理任务。扩展无确认、入队、订阅、恢复等命令。
- 新增 `tests/test_extension_bridge.py`，同步 [路线图](../ROADMAP.md)、[文档导航](README.md)和[交接](NEXT.md)。

## 协议和保守假设

1. 在仅当前用户可写的独立数据目录中运行一个工作台。源码入口为 `python -m link_downloader --next-ui --data-dir DIR --extension-id ID`。Host 入口为 `python -m link_downloader.extension_bridge ORIGIN --parent-window=0 --data-dir DIR --extension-id ID`。将来打包的 Host 需从受信安装配置固定同一 DIR 和 ID，并转交浏览器传入的 ORIGIN 和窗口参数。ID 必须为 32 位 a–p，ORIGIN 精确等于 `chrome-extension://ID/`。消息体不能指定来源。信任浏览器的启动参数及同一 Windows 用户，不防御已控制该账户的程序。
2. `write_host_manifest(directory, executable, extension_id)` 只新建指定目录中的 `com.luma.downloader.json`，stdio、绝对路径、单一 allowed_origins。`remove_host_manifest` 参数相同，拒绝符号链接或不匹配的清单。未实现系统注册，不能把 Python 解释器路径直接当成打包 Host。
3. 一次 sendNativeMessage 对应一个子进程，读写 4 字节小端无符号长度和 UTF-8 JSON，正文最多 32 KiB。顶层仅允许 deliveryId（32 位小写十六进制）和 links（1–20 条，每条至多 2048 字符）。拒绝重复键、额外字段、嵌套对象、混入的非法条目和截断帧，日志只记固定原因。浏览器、Host 和工作台分别校验，工作台仅在显式启用后创建随机名称的 QLocalServer，使用 UserAccessOption，目录中的 .pipe 文件只保存管道名，关闭时移除。不监听 TCP。
4. 首版仅允许 HTTPS 的 B 站 BV/av 作品页及可选数字 p、抖音 video、快手 short-video、小红书 explore、YouTube watch 或 youtu.be 视频 ID。拒绝任意主机、其他短链、端口、用户信息、片段、编码参数、跟踪参数、签名或会话字段。公开指可识别的作品页格式，实际可见性和下载权限仍由站点决定。
5. 一次仅保留一个待处理批次，同 ID 同规范页复用 pending，内容冲突 rejected，另一批 busy。重试沿用弹窗中未变更选择的 ID。工作台未启动或未启用返回 offline，Host 缺失、超时或无法确认送达提示 unavailable。只有 pending 表示等待桌面处理。待处理页只在内存，关闭后可重投。决定先写入 extension.sqlite3，仅保存 ID、规范页批次摘要和 consumed 或 cancelled，重启后仍拒绝重复导入。落盘失败时不导入。若在决定落盘后、预览完成前异常退出，需新投递，consumed 不代表下载成功。

## 验证

仅在测试进程中，将 APPDATA、LOCALAPPDATA、USERPROFILE、HOME、TEMP、TMP、XDG_CACHE_HOME、XDG_CONFIG_HOME、PYTHONPYCACHEPREFIX、LINK_DOWNLOADER_BILIBILI_SESSION_DIR 指向 `.tmp/stage5-ext-20261220/` 各自子目录并创建 USERPROFILE/Downloads。PYTHONPATH 为 tests 和项目根，QT_QPA_PLATFORM=offscreen、QSG_RHI_BACKEND=software、QML_DISABLE_DISK_CACHE=1、PYTHONNOUSERSITE=1、PYTHONDONTWRITEBYTECODE=1、PYTHONUTF8=1。既有测试沿用项目 .tmp 下隔离目录，工作台 CLI 冒烟另有隐藏窗口 D3D11 子进程。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m compileall -q link_downloader tests/test_extension_bridge.py
& $py -B -X faulthandler -m unittest test_extension_bridge test_parser_v2 test_library_v1 test_subscriptions test_link_input test_next_ui_integration test_next_ui_contracts
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/workspace_audit.ps1
```

最终 compileall 退出 0，联合回归 128/128，失败、错误、跳过均为 0，退出 0。含扩展 13 项，覆盖单条和多选、来源与字段、超限、无泄漏、默认关闭、同 ID 重试、取消、存储失败、重开、资源库分 P、清单创建与删除。用真实 Python Host 子进程走标准流和本机管道，在生产 QML 940 × 620 safe 离屏点击忽略及导入，未确认零入队，重复确认只创建一次，QML 警告为空。Node 对三个 JS 文件执行语法检查，模拟扩展消息发送者，验证不合法输入未发往 Host。

工作区审计退出 0，检查 45 份文档，0 问题。build 跳过 57 项、.tmp 跳过 86 项，未核验这些跳过项。

## 未验范围与 Stage 6

未加载真实 Chrome/Edge、未使用真实浏览器配置、未签名或上架，未写 HKCU/HKLM。清单文件测试不覆盖浏览器发现 Host、系统注册或卸载。未验弹窗实机交互、公网、账号、真实下载、并发工作台或安装包。未变更启动器、打包和安装流程。

[Stage 6](../ROADMAP.md) 建议从资源库选择本地成品，先复核路径、文件标识与规格。复用 output_plan 分配独立输出，按裁剪、提取音轨、换封装、合并软字幕分别用 FFmpeg 和 product_check 核对轨道、时长、语言与原文件摘要。取消、重名、空间不足均不覆盖源文件或写成功记录。
