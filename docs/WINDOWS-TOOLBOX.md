# Stage 6 · Windows 音视频工具箱

2026-12-20 · [路线图第 5 节](../ROADMAP.md) · Windows 源码限定离线通过，未重新打包。

## 使用与约定

在工作台「下载资源库」点右上角「工具箱 → 选择文件」，也可在某个本地成品旁点「工具箱」。核对源路径，选择操作后点「开始处理」。单次处理一个文件，进度条按读取、摘要、流拷贝、轨道校验和复核分段显示。可以取消，也可以返回资源库后再进入。成功后可选中复制结果路径。

| 操作 | 参数和边界 |
| --- | --- |
| 无损裁剪 | 输入秒数或 HH:MM:SS.mmm，结束时间须大于开始时间且不超过源时长。MP4 或 MKV，起点受关键帧限制，可能保留解码所需的前置帧。时长偏差超过 0.25 秒拒绝保存。需精确逐帧切割或彻底移除敏感片段时不适用。 |
| 提取音轨 | 从 1 起按原音轨顺序输入编号。AAC、ALAC 另存 M4A，其他尝试 MKA。无声或越界直接失败。 |
| 换封装 | MP4 或 MKV，复制全部轨道。容器无法承载原编码或校验不符时拒绝输出，不自动转码或删轨。 |
| 合并软字幕 | 选择一至两份 UTF-8 SRT 或 VTT，每份最多 4 MiB。输出 MKV，原轨保留，在末尾按中文 zho、英文 eng 追加可关闭的 SRT 字幕。VTT 样式可能丢失。 |

仅选择本地常规文件，视频支持 MP4、MOV、MKV、WebM，提音轨也可选 M4A、MKA、MP3、FLAC。拒绝网络路径、符号链接、目录联接和空文件。资源库传入原文件标识、大小和修改时间，旧记录缺少快照时仅从选择时开始核对。也可直接调用 `Job().process(absolute_path, "audio", track=2)`。不接入下载队列，不写历史成功记录。

## 实现与安全校验

- 新增 `link_downloader/toolbox.py`，复用 `library.local_info`、`clip_download.parse_range`、`subtitle_download` 格式检查、`output_plan.stem/plan_path`。按源文件加字幕大小及 1 MiB 预留空间，短片也沿用保守估算。重名即停。使用与 worker 一致的 `.tools/bin`，仅允许 file 协议和指定解封装器。
- `product_check.py`、`native_audio.py` 拆出原 FFprobe JSON 校验供可取消任务复用。额外检查每条媒体轨有包、轨道数量和顺序、编码、音频参数、分辨率、像素格式、色彩、显示矩阵、语言与时长。源媒体处理前后分别计算 SHA-256 并核对文件标识。仅全部通过后在同目录独占改名，防止并发重名。取消时终止并回收子进程，清理专用临时目录中的 `out.part`。发布完成后不回删成品。
- 新增 `link_downloader/next_ui/toolbox.py`、`link_downloader/next_ui/qml/ToolboxPanel.qml`，由同目录体系下的 `controller.py` 和 `qml/TimeFilmArchive.qml` 接入，退出时取消并回收线程。新增 `tests/test_toolbox.py`。同步根 README、ROADMAP 和 docs 下的 README、NEXT、MASTER-PLAN、PROJECT-STATE。无 Git，改前文件及 SHA-256 清单位于项目外 `项目外临时目录`。

## 离线验证

Python 3.12.16，项目 FFmpeg / FFprobe N-127709-g5993347a1b-20261019。仅测试进程将 APPDATA、LOCALAPPDATA、USERPROFILE、HOME、TEMP、TMP、XDG_CACHE_HOME、XDG_CONFIG_HOME、PYTHONPYCACHEPREFIX、LINK_DOWNLOADER_BILIBILI_SESSION_DIR 分别重定向至 `.tmp/stage6-toolbox-20261220/` 子目录，创建隔离 USERPROFILE/Downloads。PYTHONPATH 为 tests 与项目根，QT_QPA_PLATFORM=offscreen、QSG_RHI_BACKEND=software、QML_DISABLE_DISK_CACHE=1、PYTHONNOUSERSITE=1、PYTHONDONTWRITEBYTECODE=1、PYTHONUTF8=1。既有测试另用项目隔离目录。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m compileall -q link_downloader tests/test_toolbox.py
& $py -B -X faulthandler -m unittest test_toolbox test_library_v1 test_next_ui_integration test_next_ui_contracts test_extension_bridge test_clip_download test_output_plan test_subtitle_download test_m5_finish test_m5_sources test_reliability_v2
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/workspace_audit.ps1
```

compileall 退出 0。联合回归 261 项通过，失败、错误、跳过均为 0，退出 0，含工具箱 13 项。首轮 11 项中 4 项因源片缺少 PQ 和原色标签报错。FFprobe 定位后改用 x264 参数生成样片，补查输入标签，保留输出断言。

- 实造 3 秒 96×160 H.264 竖屏、90° 显示矩阵、BT.2020 原色和矩阵、SMPTE 2084、双 AAC（中文 44.1 kHz、英文 48 kHz）及无声副本。0.5–1.5 秒裁剪得到约 1 秒，MP4 → MKV → MP4 保留双音轨及视频规格。第 2 轨提取得到约 3 秒英文 AAC。SRT 和 VTT 导入后字幕语言顺序为 zho、eng。分别核对源媒体 SHA-256 不变。
- 真实 FFmpeg 创建临时输出后取消，进程退出且无残留。覆盖同大小同时间替换、时间越界、无声、字幕无效、容器不兼容、重名与发布并发冲突、工具缺失、模拟低空间与模拟摘要变化。生产 QML 940×620 safe 模式离屏点击资源库成品入口、切换模式并实际导出，警告为空。

工作区审计退出 0，46 份文档、0 个问题。目录统计跳过 build 下 57 项和 .tmp 下 86 项，未核验这些条目。

## 未验与 Stage 7

HDR 仅验证流级标签及色域，未验证真实 HDR 画面、动态元数据或播放器表现。未验大文件、长 GOP 的逐帧边界、实盘写满、异常断电、真实文件选择对话框、干净系统和发行包。源文件双次摘要和输出计包会增加大文件读取时间。

Stage 7 先固定源码版本、依赖与工具摘要，列出双入口数据兼容、回退、脱敏诊断和干净 Windows 标准用户验收矩阵。避开 Item 120 的安装器、构建验证脚本、启动器及网盘回执。保留测试版标记，签名、分发及真实账号验收另行授权。
