# 未提交代码深度审查报告 R2（通用下载/漫画/智能库/LAN/Python 桥）

共 15 项，严重 0 项，高 6 项，中 9 项。置信度高 14 项、中 1 项。建议先处理错误成品、图片校验卡死与内存峰值、Windows 句柄生命周期，再核对 LAN 直链的实际可用性。

本轮只读静态审查工作树。行号对应审查时文件，Java 简名位于 `android/src/app/link/mobile/`，Kotlin 简名位于 `android/compose/app/link/mobile/`。调用方及本机依赖仅用于查证。未运行构建、设备操作、测试或压测，以下回归用例均为建议，省略号表示摘录间省略的代码。

## R2-01 [高][高] Windows 解析超时或取消时重复关闭 Job 句柄

- **位置**　link_downloader/next_ui/lan_bridge.py:68–84、88–120，link_downloader/windows_job.py:87–88
- **片段**　`close_job(job_handle) … finally: … close_job(job_handle)`
- **根因**　定时器、取消线程和主线程共享同一个裸句柄，关闭后没有移交所有权或置空。close_job 直接调用 CloseHandle。
- **触发**　Windows 成功绑定 Job 后解析超过 60 秒，或解析中关闭协作。杀树先关闭 Job，随后启动 taskkill，communicate 返回后 finally 再关闭一次。
- **后果**　重复关闭已经失效的句柄。期间若系统复用数值，可能误关同进程其他任务的句柄。
- **最小修复**　锁内一次性取走并清空句柄，所有收尾路径共用幂等函数。成功关闭 Job 后跳过 taskkill，仅无 Job 时回退。
- **回归**　模拟超时与停止同时发生，记录句柄关闭次数，模拟句柄复用后确认新句柄未被关闭。

## R2-02 [高][高] 合卷时按话号跨卷交错排列

- **位置**　ComicMangaDex.java:422–435、450–460，ComicPlan.java:182–196，ComicDownloadJob.java:188–193、231–232、259–263
- **片段**　`int c = compareChapterNum(na, nb); … order++`
- **根因**　卷号只进入版本键和文案，语言组内排序只看话号和标题，打包沿用这个顺序。
- **触发**　同语言两卷各有第 1、2 话，选择四话合成一册。
- **后果**　两卷的第 1 话都排在第 2 话之前，成品顺序错误，校验仍通过。
- **最小修复**　保留结构化卷号，对明确分卷且从头编号的目录先按卷再按话排序，缺卷号沿用稳定的来源顺序，版本仍按原键归组。
- **回归**　两卷重号、连续编号、无卷号番外及多译本分别核对 CBZ 页序和 EPUB 目录。

## R2-03 [高][高] JPEG 缺少扫描数据也能作为有效页面入册

- **位置**　ComicImage.java:53–59、137–172，ComicDownloadJob.java:387–405，ComicArchive.java:49–56、74–76
- **片段**　`if (sos) { last = b; continue; } … if (marker == 0xDA) { sos = true; }`
- **根因**　把扫描状态和普通数据末字节当成图像完整性的证据，未确认存在有效扫描数据。JPEG 分支还未使用 maxPixels，SOF 读取尺寸前未验证段最小长度。
- **触发**　导入保留帧头、扫描头和结束标记但扫描内容丢失的损坏 JPEG，或导入超过 5000 万像素的 JPEG。
- **后果**　损坏或超预算的页通过检查并进入缓存和成品，归档哈希只能证明复制一致。过短 SOF 还会使整次导入抛数组越界。
- **最小修复**　区分真实结束标记和数据，验证段长、扫描内容和 long 像素积，使用有内存上限的解码校验，异常统一归为 BadImage。
- **回归**　覆盖缺扫描内容、短 SOF、截断、超像素、正常基线及渐进 JPEG，检查坏页不会成为完成回执。

## R2-04 [高][中] PNG 解压无进展时可能永久占用下载线程

- **位置**　ComicImage.java:99–116，ComicDownloadJob.java:387、402、421–433
- **片段**　`while (!inf.finished()) … if (n == 0 && inf.needsInput() && !inf.finished())`
- **根因**　Inflater 需要预置字典时可返回零，仍有剩余输入且尚未结束。循环未处理 needsDictionary 或其他无进展状态，也不检查取消。
- **触发**　导入压缩数据错误地依赖预置字典且仍有剩余输入的 PNG，块校验正常。
- **后果**　校验线程可能持续空转，在线任务等待 Future 完成，取消也无法退出该循环。
- **最小修复**　对未结束且本轮零输出、需要字典或输入耗尽的流立即报 BadImage，循环内检查中断并保留 finally 的 end。
- **回归**　以硬超时验证字典依赖、截断及正常多 IDAT 文件，确认取消后无残留线程。

## R2-05 [高][高] 多页并行下载的内存峰值可超过应用堆

- **位置**　ComicMangaDex.java:26–28、648–652、695–719，ComicDownloadJob.java:364–376、397–404，ComicImage.java:27–37、67–102
- **片段**　`workers = Math.min(4, …); … return out.toByteArray(); … inf.setInput(idatBuf.toByteArray())`
- **根因**　限额按单文件计算，网络缓冲扩容和复制、PNG 的 IDAT 汇集及再次读取临时文件都需要额外的整页内存。
- **触发**　在 256 MiB 堆设备上同时下载四张约 35 MiB 的扫描页，每张均低于 40 MiB 上限，多个读取同时进入复制阶段。
- **后果**　四组原缓冲和返回数组即需至少 280 MiB，可能直接 OOM 退出，无法可靠写回进度。
- **最小修复**　网络按上限流入独立临时文件，流式校验并复用结果。增加跨任务字节预算，未知大小按保守上限预留。
- **回归**　低堆环境用四张接近上限的页面检查峰值、取消清理及超限拒绝。

## R2-06 [高][高] 桌面解析默认请求头使常规 yt-dlp 格式无法下发直链

- **位置**　link_downloader/preview_worker.py:113–138，link_downloader/worker.py:802–809、1316–1322、1341–1344、1369，link_downloader/next_ui/lan_bridge.py:149–175
- **片段**　`or fmt.get("cookies") or fmt.get("http_headers")`
- **根因**　本机 .venv/Lib/site-packages/yt_dlp/YoutubeDL.py:747、2684–2685、2979–2980 给格式合并标准请求头。这里将任何非空头都视为站点依赖。
- **触发**　通过正式 inspect 解析无登录、无查询串、可直接读取的公开渐进 MP4，格式只带 yt-dlp 默认头。
- **后果**　正常处理过的格式被全部过滤，手机只能收到清晰度，无法使用该直链下载。手写空头格式的测试无法发现。
- **最小修复**　保持默认拒绝。仅对能证明只有引擎默认头的候选做无凭据、有限读取的可用性验证，保留地址及每跳校验，任何自定义头或会话依赖继续拒绝。
- **回归**　从锁定版本的真实格式处理流程生成测试数据，覆盖默认头、站点专用头、Cookie 和需要登录的资源。

## R2-07 [中][高] 关闭 LAN 时已置位的停止事件可被监听线程漏掉

- **位置**　link_downloader/lan_sync/server.py:354–365、516–529，link_downloader/next_ui/lan_bridge.py:50–66、93–104
- **片段**　`while proc.poll() is None and not cancel_event.is_set():`
- **根因**　取消只在循环内 wait 返回真时执行，首次进入条件时事件已置位会直接退出。服务停止只等待监听线程。
- **触发**　解析刚通过服务端检查，Popen 或绑定 Job 期间用户关闭 LAN，随后取消监听线程才启动。
- **后果**　协作界面已经关闭，解析进程仍可运行到正常结束或 60 秒超时。
- **最小修复**　启动前检查事件，创建后只用进程存活控制循环，首次 wait 也处理已置位事件，统一走一次性杀树。
- **回归**　用屏障卡在创建进程与启动监听之间，触发停止后断言进程树及时退出且解析返回取消。

## R2-08 [中][高] LAN 请求写出失败绕过断连及活动引用清理

- **位置**　LanSync.java:675–721
- **片段**　`activeConnection.set(conn); … conn.getOutputStream() … try { int code = conn.getResponseCode();`
- **根因**　清理用的 try/finally 从读响应开始，未覆盖连接配置、握手和请求体写入。
- **触发**　发送 POST 或 PUT 时电脑离线、TLS 握手中断或对端在上传时断开。
- **后果**　异常路径不调用 disconnect，activeConnection 继续指向失败连接，资源释放依赖底层实现。
- **最小修复**　从登记连接后立即进入外层 try/finally，保留流的独立关闭，并确保异常时也执行 compareAndSet。
- **回归**　模拟打开输出流、写入、关闭流三处异常，逐一断言断连和引用清空。

## R2-09 [中][高] 暂停后取消与下载中取消留下不同的断点

- **位置**　GeneralDownloadManager.java:590–607、616–633、765–768、850–855，GeneralDownloadController.kt:100、194
- **片段**　`t.status = ST_CANCELLED; … if (ST_CANCELLED.equals(t.status)) { part.delete(); … }`
- **根因**　清理仅在传输返回后的 worker 分支，已暂停、等待、失败或尚未进入 runTask 的任务没有机会走到它。
- **触发**　下载数 GB 后暂停并等收尾，再点取消。与直接取消运行中任务对照。
- **后果**　取消后仍占用原暂存空间并保留进度，随后继续还可能复用已取消的断点。
- **最小修复**　统一取消语义，在无保留工作线程或最后释放时清理未发布断点并复位进度，保护有发布账本及已校验待导出文件，失败向用户提示。
- **回归**　覆盖排队、已保留未开跑、运行、暂停、等待、失败及取消后立即继续，检查目录和恢复状态。

## R2-10 [中][高] 大文件最终校验不响应暂停和取消

- **位置**　GeneralFileTransfer.java:259–274，GeneralFilePlan.java:222–228，GeneralDownloadManager.java:572–583、621–629、847–855、902–919
- **片段**　`String sha = GeneralFilePlan.sha256Hex(part); … for (int n; (n = in.read(buf)) != -1; ) md.update(buf, 0, n);`
- **根因**　下载结束后重新顺序读取整个文件，普通文件流循环不检查中断及任务状态。
- **触发**　低速存储上下载大文件，进度到总长时点击暂停或取消，并立即继续或排入下一任务。
- **后果**　状态先改变，保留槽位和磁盘读取仍持续到全文件校验结束，立即继续也要等待。
- **最小修复**　增加可取消的哈希重载，在每块检查任务状态，暂停时保留完整待验文件和验证信息，恢复重新校验，取消由统一路径收尾。
- **回归**　哈希中途注入暂停或取消，验证数块内释放槽位、无误发布，继续后校验通过。

## R2-11 [中][高] 冷启动丢失自动命名标记

- **位置**　GeneralDownloadManager.java:288–301、346–365、434–447、460、798–805，GeneralDownloadController.kt:131、165
- **片段**　`t.filenameFromUrl = filename == null || filename.trim().isEmpty(); … if (suggestedName != null && t.filenameFromUrl …)`
- **根因**　是否由 URL 推导文件名只存内存，重启恢复为 false，重新提交原链接复用旧任务也不修复。
- **触发**　新建末段为 download 的链接，在首次获得响应头前离线并重启，再恢复，服务器提供带扩展名的 Content-Disposition。
- **后果**　恢复任务忽略服务端文件名，可能保存为无扩展名的 download，分类和打开方式错误。
- **最小修复**　持久化并恢复 filenameFromUrl，旧记录无法可靠推断时保留原名，显式名称始终优先。
- **回归**　对自动和显式文件名分别在首次响应前重启，核对最终名称与类型。

## R2-12 [中][高] 中日韩长标题按字符截断仍超文件系统字节上限

- **位置**　ComicPlan.java:199–213，ComicDownloadJob.java:480–510，GeneralFilePlan.java:46–61，GeneralStore.java:127–143，Publication.java:57–61、101–106
- **片段**　`text.substring(0, 100) … s.substring(0, Math.min(s.length(), budget))`
- **根因**　按 UTF-16 单元截断，没有为 UTF-8 字节数、扩展名和碰撞后缀预留空间，还可能截断代理对。
- **触发**　在线漫画标题和话名合计 90 个汉字，直接创建 270 字节以上的暂存文件名。通用下载同样允许这种标题。
- **后果**　在单分量上限 255 字节的目录中漫画无法打包。通用下载若由提供方自动改短，可能无法匹配账本候选名。
- **最小修复**　按完整码点限制 UTF-8 字节，先预留后缀及扩展名，统一新任务规划和发布候选，旧账本保留兼容匹配。
- **回归**　覆盖 90 汉字、边界 emoji、同名编号及旧账本恢复，检查实际名称和回执。

## R2-13 [中][高] 本地漫画导入失败遗留完整缓存副本

- **位置**　ComicPublishBridge.java:46–58、73–91、112–128，ComicController.kt:240
- **片段**　`new File(context.getCacheDir(), "comic-local/" + UUID.randomUUID() …); … fos.write(buf, 0, n);`
- **根因**　整棵树先复制再检查，失败路径没有清除本次独占缓存目录，复制也未按图片校验的 64 MiB 上限提前中止。
- **触发**　导入多章后某页读取失败或空间耗尽，再次选择同一目录重试。
- **后果**　此前复制的页和半文件失去引用，重试生成新目录并持续占用存储。
- **最小修复**　失败时只回收本次 UUID 目录，成功时交给书籍生命周期管理。复制时限制字节并复用坏页计数，保留源文件。
- **回归**　模拟中途 I/O 失败、超限及取消，检查没有孤立目录且上次成功导入仍可读取。

## R2-14 [中][高] 合法低位深灰度 PNG 被当作坏页

- **位置**　ComicImage.java:80–87，ComicPublishBridge.java:75–86，ComicMangaDex.java:648–656
- **片段**　`depth == 8 || depth == 16 || (color == 3 && (depth == 1 || depth == 2 || depth == 4))`
- **根因**　只给索引色允许 1、2、4 位深，漏掉同样合法的灰度类型 0，并错误允许索引色 16 位。
- **触发**　导入采用 1 位黑白灰度 PNG 的漫画扫描页。
- **后果**　正常页被计为损坏，章节不能打包。
- **最小修复**　按颜色类型建立合法位深表，保留现有像素、行字节和 CRC 限制。
- **回归**　覆盖灰度 1、2、4、8、16 位及索引色 16 位拒绝样例，包含奇数宽度和隔行图。

## R2-15 [中][高] MangaDex 请求间隔使用墙钟，系统回拨时阻塞全部请求

- **位置**　ComicMangaDex.java:109–127，ComicSource.java:38–65
- **片段**　`long wait = minIntervalMs - (now - lastRequestAt); … Thread.sleep(wait);`
- **根因**　在同步锁内按系统时间差休眠，等待期间尚未注册网络连接，取消令牌无法唤醒。
- **触发**　一次请求后设备系统时间向前回拨一小时，随后请求目录或下一页。
- **后果**　休眠接近一小时，同一来源其他线程阻塞在锁上，取消也不能及时结束。
- **最小修复**　用单调时间计算间隔，短时锁内预订时隙，锁外可取消等待，中断后退出。
- **回归**　注入回拨时钟并发发起两次请求，验证正常间隔及等待中取消。

## 已核实排除的误报点

1. GeneralFileTransfer.java:65、74–75、181–191、208–240 的偏移、长度和 seek 参数均为 long，int 仅用于单块读取，未发现 2 GiB 处截断。
2. GeneralDownloadManager.java:123–144、713–721、912–919 在队列锁内处理保留、重新调度及策略解除后的时钟重置，未发现同一保留任务因连续点击继续而重复派发。
3. GeneralDownloadScreen.kt:357 明示每个任务限速，与 GeneralDownloadManager.java:680–682 的取小值行为一致。
4. ComicMangaDex.java:413–420、544–550 在目录标记并在取页时拒绝外部托管和无页章节。ComicArchive.java:49–51、191–195、218–223、488–491 使用数字页名及受控扩展名，并转义标题、作者、语言等 XML 文本。
5. HlsMini.java:78–92、125–130 对加密、分段范围、初始化段、独立音轨和未结束的媒体列表有明确拒绝分支。
6. SmartLibraryIndex.java:117–146、375–378 对不可读取的主索引尝试备份，全部损坏时阻止写入。移出资源库只删除索引记录。
7. link_downloader/lan_sync/protocol.py:137–147 用 compare_digest 比较签名，client.py:113–126 限制响应读取并在 finally 关闭连接。LanSync.java:855–866 同样限制响应为 256 KiB。
8. android/engine/extract.py:44–50 直接把标准输入交给 YoutubeDL.extract_info，未作为命令行选项解析。prepare.py:10–24 校验运行包摘要并只向预定位置写固定库文件。
