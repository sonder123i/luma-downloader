# Android 真机验收（第一批交接记录）· 2026-12-26

> 状态：用户因进度慢要求换模型接手，本批次主动中止并恢复安全现场，未继续执行 C06 后续及 C04/C05/C07/C08、P1、P2。本文件如实记录已完成实测项、受阻项、现场变更与精确清理清单，供下一执行者续跑。证据根目录 `.tmp/luma-qa-20261226/`（下文简称 `$QA`）。

## 1. 安装与候选核对（真机 / 通过）

- 设备：realme RMX2176，Android API **31**（非 API 34/35，相关 FGS specialUse 实测仍缺设备）。USB ADB 连接，全程未改 ADB over Wi-Fi。
- 候选 APK：`android/build/outputs/apk/debug/link-mobile-debug.apk`，SHA-256 `A12AA9EB95E4CCE79BBAF03AF5910EDFD0B15B852A73B954DC806A5038223A5A`（与交接一致）。
- 包信息：`app.link.mobile` versionCode `11` versionName `0.11.0-a11`，targetSdk 35，launchable `MainActivity`。
- 覆盖前安装包 SHA-256 `763EA3DA…`；签名 SHA-256 摘要与候选一致（同一 debug 签名 `a9c2bf81…950f6c`）。
- 执行 `adb install -r` 返回 `Success`，设备 `base.apk` `sha256sum` 等于候选哈希 `a12aa9eb…23a5a`。首次启动 `MainActivity` 正常、无 crash.log。
- 安装后任务栈曾残留覆盖前的系统 SAF `PickActivity`（DocumentsUI `OPEN_DOCUMENT` 位于 task #179）。已按一次 BACK 退出，**未选择、未保存、未修改任何用户文件**。后续冷启动以 `am start -n app.link.mobile/.MainActivity` 并检查 `mResumedActivity` 为准。

## 2. 基线与现场恢复对照

| 项目 | 测试前基线 | 交接时状态 | 说明 |
|---|---|---|---|
| `wifi_on` / `mobile_data` | 1 / 1 | **1 / 1** | 默认网络为 Wi-Fi（非计费）；SIM 无移动数据承载（关 Wi-Fi 后无默认网络，`mDataConnectionState=0`） |
| `accelerometer_rotation` / `user_rotation` | 1 / 0 | **1 / 0** | 未改 |
| `screen_off_timeout` | 1800000 | **1800000** | 未改 |
| `maxConcurrent` / `globalRateBps` | 3 / 0 | **3 / 0** | C01 曾设 131072（128 KiB/s），测完已在设置 UI 点「不限」还原为 0 |
| `wifiOnly` / `rememberLinks` | false / 默认 false（未写入） | **false / 未开启** | `rememberLinks` 本轮未打开（用户原有密文不存在） |
| NetGuard `mode` | 默认（continue） | **continue** | 已核对 `linkNetGuard.xml` 值为 `continue` |
| 前台服务 | 无活动用户传输 | **无** | 交接时 `dumpsys activity services app.link.mobile` 无 ServiceRecord |
| 应用进程与屏幕 | 亮屏未锁屏 | `force-stop` 后已重新拉起 `MainActivity` 首屏 | 输入法为搜狗 OEM，交接前键盘已收起 |

**移动网络条件缺口（影响 C07、D10、D11 在线计费切换、D12.2 策略等待）**：手机 SIM 无移动数据承载，关闭 Wi-Fi 后 `Active default network: none`，无法用「关 Wi-Fi」冒充移动计费网络。提示词要求受控计费热点，本轮未获额外授权搭建，故移动计费网络分支全部未执行。

## 3. 逐编号验收结果（只写已取得的证据）

| 编号和子场景 | 前置条件及证据类型 | 操作与关键时刻 | 预期 | 实际与证据路径 | 结果 | 清理状态 |
|---|---|---|---|---|---|---|
| 安装/冷启 | RMX2176 API31，真机 | 同签 `install -r` → 核对 `sha256sum` → 冷启 `MainActivity` | 覆盖成功、哈希一致、首屏正常 | `$QA/baseline.json`；设备 base.apk 哈希等于候选 | 实机通过 | 候选仍在机 |
| C01.1 通用暂停与续传 | 限速 128 KiB/s，公开 `Python-3.12.4.tgz`，真机 | 下载至 >3MiB 点卡片「暂停」，间隔 5s 查两次 | 字节停止、进入暂停、断点保留 | 停在 **24,961,024 B**（`done=24,952,832`），+5s 零增长，`status=paused`，`primary.gen-meta` 存在，UI 文案「已暂停，断点已保留。」；证据 `$QA/c01_a_paused_ok.json`、`shots/paused_screen.png` | 实机通过 | 任务目录保留待统一清理 |
| C01.2 续传完成与单份发布 | 上一步暂停任务 | 点卡片「继续」至完成，核对 SHA-256 与公共成品 | 完成、摘要正确、只发布一份 | `status=completed`，`done=27211305`，`actualSha256=01b3c1c0…4443420d1ce2ad9`（官方一致），成品 `Python-3.12.4 (4).tgz`（MediaStore `_id=168`），私有目录 `primary` 已删；证据 `$QA/c01_a_complete.json` | 实机通过 | 成品与 MediaStore 行待清理 |
| C01.3 暂停篡改前缀字节 | 任务暂停在 **4,905,631 B**（>3MiB），`primary.gen-meta` 在 | 保持长度不变，将 `primary` offset 4096 字节由 `40` 改为 `0`（不碰元数据）后点「继续」 | 拒绝拼接错误前缀、成品哈希正确 | 长度保持 4,905,631 B；续传后完成，`actualSha256=01b3c1c0…4443420d1ce2ad9`，设备成品 `Python-3.12.4 (5).tgz`（`_id=173`）`sha256sum` 等于官方值；证据 `$QA/c01_bc_result.json`（`C01_b_paused` 与 `C01_b_final`） | 实机通过 | 成品行 173 待清理 |
| C01.4 错误预期 SHA-256 | 预期 SHA 故意填 `0000…0001` | 提交完整下载，核对状态与公共文件数 | 失败、不新增公共文件 | `status=failed`，`errorCode=checksum_mismatch`，`actualSha256=""`，`productUri=""`，提示 `SHA-256 校验失败，未发布成品。`；大小为 27211305 B 的 MediaStore 行前后均为 **6**（0 新增）；证据 `$QA/c01_c_result.json` | 实机通过 | failed 目录 `b649ed1c…` 待清理 |
| C02.1 本地 SAF 章节预览顺序 | `/sdcard/Pictures/LumaQAC02`（第1/2/10话，页 1/2/10 逆序写入）SAF 授权该独立目录，真机 | 「漫画 → 本地图片目录」导入，查看预览列表 | 章节按 1、2、10 自然排序 | 提示「已导入 3 个目录章节，忽略 0 个非图片文件」，预览顺序 `第1话 → 第2话 → 第10话`；`$QA/c02_chapters.json` | 实机通过 | SAF 授权目录与私有 cache 待清理 |
| C02.2 CBZ 整本像素顺序 | 同上，合卷 CBZ | 导出 `LumaQAC02.cbz`（行 188），PC 拉取解包 | 按阅读顺序 1、2、10 | 9 个 entry 的 SHA-256 序列与**解码后像素 RGB 均值序列**均精确等于 `[第1话(1,2,10), 第2话(1,2,10), 第10话(1,2,10)]`（非文件名判断）；`$QA/c02_cbz_order.json` | 实机通过 | 成品 `LumaQAC02.cbz` 待清理 |
| C02.3 EPUB spine 顺序 | 同上，合卷 EPUB | 导出 `LumaQAC02.epub`（行 189），解析 OPF spine→xhtml→image | spine 与图片顺序为 1、2、10 | spine 9 项依次解析到 `OEBPS/images/p00001..p00009.png`，SHA-256 顺序完全匹配预期；`$QA/c02_epub_order.json` | 实机通过 | 成品待清理 |
| C03.1 正常分章发布与回执 | 分章 CBZ（每话独立）3 话 | 导出并核对公共行、`linkComicPrefs` 回执、CBZ 内容 | 3 份独立成品、回执匹配、页序正确 | 新增行 190/191/192（`LumaQAC02_第1话/第2话/第10话.cbz`），各 3 页 SHA 精确对应各话 1,2,10；`linkComicPrefs` 写入 3 条对应 `content://` 回执；`$QA/c03_normal.json` | 实机通过 | 行 190–192 待清理 |
| C03.2 保存中取消 + 重试导出 | `LumaQAC03Big`（9 张高熵大图共 283MB）分章 CBZ，真机 | 进度 `成书中 · 页 6/9` 时点「取消」；查看状态与公共行后点「重试导出」 | 未确认项不报成功，重试不重复发布已确认项 | 取消时仅 `LumaQAC03Big_第1话.cbz` 发布（`_id=228`），UI 显示「已取消（已保留已完成成品）」+「重试导出」；点重试后仅新增 `_id=229`（第2话）、`_id=230`（第10话），**行 228 未变、未重复**；三份 CBZ 解包页序 SHA 全部正确，状态转「已完成 · 页 9/9」；`$QA/c03_cancel_real.json` | 实机通过 | 行 228–230 待清理 |
| C03.3 杀进程再冷启 + 重试导出 | 同上 283MB 任务 | 在 1 章回执已落盘、`unit-0.cbz` 完整、`unit-1.cbz` 仍在写入时 `am force-stop`（PID 确认为空），冷启后静置 10s，再点「重试导出」 | 已确认保留、未确认不报成功、重试不重复 | 杀进程时新增公共行 **0**，暂存 `out/unit-0.cbz`、`out/unit-1.cbz` 与回执保留；冷启后「任务 (1)」徽标，卡片显示「导出尚未核对 · 已保留暂存文件」+「重试导出」，静置 10s 公共行仍 **0 新增**；点重试后仅发布 `unit-0.cbz` 为行 231（已解包核对等于第1话 1,2,10 顺序），UI 如实显示 **`部分失败（成功章节已保留）`** 与「部分章节未能成书…」，不丢失清单，未重复发布；`$QA/c03_killed_cold_recovery.json`、`c03_kill_row231_verif.json` | 实机通过 | 行 231 与残留 staging `6408214d-e04`（内有未完成 `unit-1.cbz`）待清理 |
| C06 过期确认/快速双点 | 主输入页两条 `.mp4` 直链 | 只做了初步探索：打开过「加入下载队列？」弹窗（摘要曾显示「将新增 2 个文件」「将新增 1 个文件 重复 1 项」），未精确注入背靠背失效动作，未验证双点去重 | 旧摘要失效、不排队 | 背靠背脚本在发出前被用户中止，**无有效竞态证据**；不得算通过 | 未执行（仅普通流程探索） | 未入队新任务（此前探索见下方风险注记） |
| C03 全失败/部分失败（提供方故障） | 未搭可控 SAF 提供方 | 规则禁止通过填盘、破坏权限、删文件制造故障 | 仅可控提供方触发 | 未触发 | 未执行 | — |
| C04 LAN 换配、C05 Keystore 加密、C07 流量授权、C08 共享发布事务 | — | — | — | C04 已写好 PC 双 TLS 服务端脚本 `$QA/lan_servers.py`（A:192.168.101.6:28741，B:端口 28742，独立证书 pin 与配对码、resolver 延时与 tag 可控）但**尚未启动、未配对、未发送**；其余未测 | 未执行 | 无网络残留 |
| D09–D19、E20–E23 | — | — | — | 全部未开始；D09（可控公网 HTTPS 持续读超时源）受公网 HTTPS/强 ETag 限制，若无外部可控公网测试端需如实记受阻，不可放宽公网校验或用本机 HTTP 冒充 | 未执行 | — |
| C07/D10/D11/D12 移动计费相关分支 | SIM 无数据承载 | 仅记录环境缺口 | 需真实计费承载/受控计费热点 | 不得用断网替代计费网络，未测 | 受阻（环境缺计费承载） | — |

## 4. 需要主控/下一模型知晓的现场事项（重要）

1. **被我点击「全部暂停」的视频任务状态（15:14:40）**：在 C06 初步探索返回任务页时，为停掉自建入队项点击了「全部暂停」，同时把 `linkTransfers.xml` 中另外 2 个既有任务键（ID 前缀 `5043bc163809`、`0d6b6a33f74b`）的 `.paused` 置为 `true`。三者均无 `primary` 文件、`size=-1`（零进度记录，非运行中下载，其中 `3ad7c42a7c1d` 本身也是我测试 `ForBiggerFun.mp4` 产生的记录）。为不再擅自改动既有任务开关，保持现状未还原。请主控判断是否恢复其原状态。
2. **早期误建/测试产生的通用下载任务与公共文件（全部为本轮测试产物，非用户原文件）**：
   - 原基线已有的 **11 个通用任务目录与 11 个公共文件严禁删除**：任务 ID 集合见 `$QA/baseline.json`；原有公共文件为 `Download/LumaFiles/Python-3.12.4.tar.xz`、`Python-3.12.4.tar (1)..(8).xz`、`robots.txt`、`robots (1).txt`。
   - 原基线已有的 `Download/Link/*.mp4`、`Download/LumaComics/` 下的 `Sousou no Frieren…`、`LumaCheck1226…`、`Hikizan Tautology…` 严禁删除。
   - **本轮新增的公共文件与 MediaStore 行（可安全清理）**：
     - `Download/LumaFiles/`：`python-3.12.4-embed-amd64.zip` 及其 `(1)` 版本（MediaStore 行 159、160，均为本轮 `15fea3c9…` 样本产物）、`Python-3.12.4.tgz`（行 158）、`Python-3.12.4 (1).tgz`、`Python-3.12.4 (2).tgz`、`Python-3.12.4 (3).tgz`（对应目录 `1e24d45b…` 若完成则另有对应行）、`Python-3.12.4 (4).tgz`（行 168）、`Python-3.12.4 (5).tgz`（行 173）。
     - **注意精确核对 MediaStore ID 后删除，不要仅凭文件名猜**：推荐查询 `content query --uri content://media/external/downloads --projection _id:_display_name:date_added` 筛选 `date_added >= 1798264100`（本轮覆盖安装时间 13:48 后）再逐条核对归属。
     - `Download/LumaComics/`：本轮全部 `LumaQAC02*`（行 188、189、190、191、192）与 `LumaQAC03*`（行 206–214、228–231）。
   - **本轮新增的私有任务目录（可安全清理）**：对比 `$QA/baseline.json` 中原有 11 个 ID 之外的 `files/general-transfers/<20位hex>/` 全部为本轮产物（含 `30347da65e8f46eaa903`、`442117c4055a4d94a894`、`161407fd7e1a4b68916a`、`c71cd430c8864f7e805f`、`c70d08c97d39488db1f9`、`62f0169bc3ef48f9a4a9`、`ade3673381dd418d9992`（注意文件名与 mtime 核对）、`86f6526530b441849aa0`、`b649ed1c5b0c4ce1a121`、`1e24d45b4bf749b3b07d` 等；请用集合差集而不是手抄这份非穷尽名单）。
   - 本轮漫画私有暂存：`files/comic-staging/` 下 mtime 在 2026-12-26 15:00 之后的新增目录（含 `6408214d-e04`）；以及基线之外本轮创建的 `linkComicPrefs` 中 `LumaQAC02`/`LumaQAC03` 的回执与 `files/comic-local` 缓存、`files/cache`（`cache/comic-local`）。清理建议通过应用内 UI「移除」（仅对本批已知测试卡）或精确核对 ID 后删除对应文件并 `content delete` 对应精确 MediaStore ID。
   - 本轮测试源目录（可安全删除）：`/sdcard/Pictures/LumaQAC02`、`/sdcard/Pictures/LumaQAC03`、`/sdcard/Pictures/LumaQAC03Big`（不要动旁边的 `LumaCheck1226` 与 `WeiXin`）。删除后建议在系统文件管理撤销对应的 SAF 持久权限或保留无害目录权限记录（只限测试目录）。

## 5. 交接后环境踩坑总结（给下一执行模型，直接省去 1 小时试错）

1. **MSYS 路径转换红线**：在 Git Bash 调起 Python 调 `adb` 时，必须给 subprocess 传 `env=dict(os.environ, MSYS_NO_PATHCONV='1', MSYS2_ARG_CONV_EXCL='*')`，否则 `/sdcard/...` 会被转成 `D:/Git/sdcard/...` 导致 `uiautomator` 找不到文件。`$QA/qa.py` 已内置 `ENV`。
2. **搜狗输入法陷阱**：
   - 软键盘开着时会遮挡列表（y=900 以下都在键盘上）导致 swipe 无效。
   - **绝对不要发 `input keyevent 111`（ESC）**，它会在搜狗 IME 里塞入 `%` 或触发候选。
   - 正确关键盘：`close_keyboard()`（循环检查 `mInputShown=true`，每次只按一次 BACK 并 sleep 0.5s 再查，直到 `mInputShown=false`），然后检查 `mResumedActivity` 仍是 `app.link.mobile/.MainActivity`（避免第 2 次 BACK 退出 App）。
   - `input text` 必须一次性发送整串（空格用 `%s`），不要分段发（分段触发搜狗联想产生 `6666` 乱码）。清文本用 `input keyevent 123` 后跟一长串 `67`。清空也可用输入框自带「清空 X」按钮（`content-desc="清空"`）。
3. **列表滚动与按钮定位**：
   - 通用任务列表 `LazyColumn` 按 `priority` 降序、`createdAt` **升序**排列，新建任务在最底部（先向上滑到底部，再做几屏大滑动才能看到），且 `done`/`size` 在 `task.properties` 中不是实时更新（运行中显示 `done=0`，`primary` 文件长度才是真实字节数；暂停/完成时才回写）。
   - 下载进行中因进度条持续动画，`uiautomator dump` 会报 **`ERROR: could not get idle state.`**！下载中不要用 `uiautomator`，改用预先核定的屏幕坐标 + `run-as cat task.properties` 做闭环验证；静态页（暂停后/设置页/漫画详情页）`uiautomator` 正常工作。
   - 屏幕坐标（1080×2400）：底部 dock 下载(185,2200)、文件(422,2200)、漫画(659,2200)、任务(895,2200)；通用「文件任务」子 tab (220,520)、「设置」子 tab (862,520)、URL 输入框中心 (350,709)、「下载」按钮 (915,709)、「校验」按钮 (888,843)。
4. **图片查看工具约定**：`Read` 图片时**不要与写该图片的 Bash 放在同一并行工具批次**（Bash 还没落盘 Read 就先跑了）；且 Read 使用反斜杠绝对路径 `E:\link\build\qa_tmp\shot.png`（非隐藏目录）成功率最高，截图取回用 `screencap -p /sdcard/x.png` + `adb pull`（不要用 `exec-out screencap -p`，Windows 下可能损坏 PNG 头）。
5. **TaskStop 杀不干净子进程**：本环境 Bash 后台任务 `TaskStop` 只杀 bash 包装器，**不会杀掉 `.venv/Scripts/python.exe` 拉起的 python 子进程**，残留的 python 会继续在手机上点击/滑动干扰后续测试！中止后台脚本后必须用 `Get-CimInstance Win32_Process` 按 `CommandLine` 匹配精确 PID `Stop-Process` 清理。
6. **后台服务生命周期**：`GeneralDownloadManager` 在进程被杀（如 force-stop）重启后，`rememberLinks=false` 时私有任务 `url=""`，内存转为 `paused` 并提示「请重新提交原链接以核对并继续下载」（磁盘 `task.properties` 可能仍残留旧 `status=running` 字符串，属正常延迟回写）。

## 6. 本批次耗时与数据量

- 时间：约 13:40–15:20（主要耗时在初期解决搜狗输入法、`uiautomator` idle、MSYS 路径转换及后台孤儿脚本干扰）。
- 下行公网测试流量：约 12–15 个 27.2MB / 11MB 测试文件（合计约 300 MB），全部经 Wi-Fi 下载，移动数据承载未启用。
- 本批未修改任何产品代码、测试断言、签名、基线、`dist` 或 Git 提交。
