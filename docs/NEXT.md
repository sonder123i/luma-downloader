# 当前 Luma Downloader · 微光下载器（2026-12-26 夜间收工）

- **本地与远端安全**：`origin/main` 保持 `a573428`；本轮本地原子 commit 均未推送、未动 `dist/`、正式签名与密钥；最新 debug APK 已 `-r` 装到 realme X7 5G（数据保留）。Item #162 仍在等待新截图反馈未动。
- **本地提交要点**：`4133f69` 漫画锁与回执；`4ce74ea` Compose lint；`a1a0fb6` 分片下载与 `.seg.meta` 清理；`ee6d9db` L07 `/v1/resolve`；`d0140a2` `combine` 优先 DASH；`1a71501`+`0c05e66` 封面缓存字节上限/降采样、生命周期收集与漫画细节；`575662e` B 站候选源切换与严格断点写入；`5fc425d` L07 直链复制/本机规划器；`8124ab1` 控制器/会话释放；`02ff097` HLS 原型。
- **补充 9 项隐藏 Bug**：全部核实并修复/加固（见 `.tmp/night-report-20261226.md` 逐条记录），含已给 `RangeFile` 200 Content-Range 与 `combine` 改动。
- **离线验证**：Python LAN+跨端 19/19；JVM 离线 10 套全绿（分片 10 场景、Range 14、A09 237、通用下载、漫画 72、封面解码 11、HLS 15、LanSync 跨端 92、发布对账 17 场景、恢复 60）；`assembleDebug`+`lintDebug` 通过（0 error / 0 warning，基线 13 项）；审计与泄漏扫描 0 issues。
- **B 站真机实测**：旧中断任务 `BV12FCMz4EsD`（480P `P1-32`）点「继续下载」不报错，混流成片（约 22s）；成品 30,629,903 B，`ffprobe` `h264 852x480`+`aac` 时长 517.78s，`ffmpeg` 全片解码 rc=0/0 错误；`files/transfers/` 无 `.seg.meta` 残留。
- **L07 真机联调**：与 PC 临时 TLS 服务（证书 SHA-256 钉扎）真实配对；手机 `/v1/resolve` 成功预览；新「复制直链」（状态提示成功）与「加入本机下载」（安全填入首页规划器并识别出待确认卡片，不自动下载）均通过；停服务端后重试实测 15s 超时提示「输入草稿已保留，可直接重试」且 `busy` 复位、草稿保留。解析元数据为受控合成值，真实外站桌面解析待双端人工点测。
- **漫画与封面**：骨架屏三列轮廓、详情页（大封面/状态/章节/标签换行）、收藏切换与收藏弹窗免搜索命中缓存标题（`favoriteWorks`+缓存元数据）均真机通过；本地 SAF 目录导入 3 张合成 PNG 成功并正确解码本地封面。封面点击重试改为 `enableTapToRetry` 可选（默认不拦截父卡片点击）。MangaDex 封面 CDN `uploads.mangadex.org` 在当前手机网络未加载成功（显示柔和占位，未伪造）。
- **巡检修复**：`LumaCoverMemCache` 改 `sizeOf` 字节上限 ≤16 MiB；`GeneralDownloadController` 原先被 `remember` new 出却从不 `dispose()` 导致旋转/重组后 `pollJob`/`manager` 泄漏，已补 `DisposableEffect` 释放；补 `LanSyncViewModel.onCleared` 清理 `activeClient`；`LanSyncScreen` 底部留白避免悬浮栏遮挡。组播 `MulticastLock` 与漫画线程池/tmp 清理确认无泄漏。
- **HLS 原型结论**：`HlsMini` 纯 JVM 解析器支持主/媒体清单与相对地址，严格拒绝 AES/DRM、BYTERANGE、fMP4 初始化段与非 HTTPS 段（15 项测试含回环 HTTP 抓取通过）。**暂不接入 `TransferService`**：MPEG-TS 分段落盘前仍需 MediaExtractor→MediaMuxer 的 TS→MP4 重封装验证与失败重试策略，单独立项再做。
- **受阻与未验证项**：ColorOS 禁止 shell `WRITE_SETTINGS`，`font_scale=1.35` 系统字体切换测试受阻（字体保持 1.0 未改）；公网大文件分片/429、>4 GiB、正式签名正向构建与升级、远端 CI、Android 15/16 前台服务 6h 限制及国内厂商锁屏长下载仍未实测；`HlsMini` 未接入下载管线。
- **证据位置**：截图与样片在 `.tmp/night-batch1/`、`.tmp/night-batch3/`，完整报告在 `.tmp/night-report-20261226.md`（均不入 Git）。自查退出前无残留 Java/Gradle/测试服务端 Python 进程，`FreeVirtualMemory` 约 10.7 GB。
