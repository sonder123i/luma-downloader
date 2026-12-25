# 当前 Luma Downloader · 微光下载器（2026-12-26 夜间批）

- **远端与本地提交**：起点与 `origin/main` 为 `a573428`；本轮本地原子 commit 均未推送，未动 `dist/`、正式签名或密钥。
- **本地原子 commit**：`4133f69` 漫画锁统一与回执写失败可见；`4ce74ea` Compose lint 修复；`a1a0fb6` 多线程 Range 分片与 `.seg.meta` 清理；`ee6d9db` L07 `/v1/resolve` 桌面解析与手机预览；`d0140a2` `combine` 优先 DASH；`1a71501` 封面缓存 16 MiB 字节上限+600px 降采样与漫画细节；`575662e` B 站候选源切换与断点写入严格处理。
- **离线验证**：LAN/跨端 Python 19/19 通过；`check_segmented.py`（10 场景）、`check_range.py`（14）、`check_a09.py`（237）、`check_general_download.py`、`check_comic_online.py`（72×3）、`check_cover_decode.py`（11）全绿；`assembleDebug`/`lintDebug` 通过（0 error/0 warning，基线 13 项）。
- **真机（realme X7 5G，Android 12）**：APK `-r` 覆盖安装数据保留；`LanSyncScreen` 浅/深色与 L07 按钮无截断；与 PC 临时 TLS 服务（SHA-256 钉扎）真实配对成功并完成 `/v1/resolve` 端到端预览（合成解析元数据，非真实站点，临时服务已停净退出 0）。
- **B 站实测**：旧中断任务 `BV12FCMz4EsD`（480P `P1-32`）点「继续下载」不报画质摇摆错，下载音轨并混流成片（约 22s）；成品 30,629,903 B，`ffprobe` 为 `h264 852x480` + `aac` 时长 517.78s，`ffmpeg` 全片解码 rc=0 且 0 错误；`files/transfers/` 无 `.seg.meta` 残留。
- **UI 自动化经验**：须用 `adb exec-out uiautomator dump /dev/tty`（固定文件 XML 易读到旧坐标），按钮用精确文本/可点击父节点匹配，勿误点包含同字样的提示文案。
- **证据位置**：截图与样片在 `.tmp/night-batch1/`（本机临时目录，不入 Git）。
- **未验证/进行中**：公网大文件分片/429、>4 GiB、正式签名构建与升级、远端 CI 未验；夜间第 2～5 批（漫画真机深浅/大字体截图、协同解析直链入本机下载、轻量公开流原型评估与稳定性巡检、收工体检）继续推进。
