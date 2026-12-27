# S10 海外格式规划 · 基线 45347e6 工作区 · 未构建 APK，无包摘要


> **主对话复跑定稿确认（2026-12-27 08:50）**：本批 GPT-6.3 Astra（medium）worker 严格只新增各自白名单 4 个新文件（非 git 文件审计确认零越界、HEAD 保持 45347e6 不变）。主对话通过 `run_serial.py` 串行锁执行 `python -B android/tests/check_ytdlp_format.py` 实测全部一次通过：`PASS 283 YtdlpFormatChecks（另有 PASS check_ytdlp_format）`。下方草稿表内凡「开发中/待主对话串行复跑」状态均已由本次复跑取代为**离线通过**；真机、原生引擎/运行时与生产 UI 接线未做的边界保持原报告如实声明，scan_leaks 复扫为 0 issues。


仅新增离线模型和夹具，未接入生产。下表的证据路径指向检查代码，未生成运行证据。待主对话串行复跑，不能据此判定 S10 通过。

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S10-1 三站单视频 | YouTube、Vimeo、Dailymotion 各取一条公开视频 | 应逐站验证解析、候选、下载、合并、播放。本任务未联网、未运行 yt-dlp | 开发中 | 无 | 未取证 | 主对话逐站真机实网取证 |
| S10-2 统一设置与两项覆盖 | 20 项统一 720P，含重复格式行，第 5 项失效，第 2 项改 M4A 和路径，第 8 项仅有 480P 却指定 1080P/WebM | 应保留失效位置，第 8 项说明画质与容器回退，其余 18 项结果不变。未运行 | 开发中 | android/tests/YtdlpFormatChecks.java 的 playlist | 未取证 | 主对话串行复跑，再核对真实列表身份与 UI |
| S10-2 音画选择 | 单文件、独立音画、无原始 MP3、单轨大小未知 | 应按意图互斥选择，缺 MP3 明示失败，未知显示待定。未运行 | 开发中 | android/tests/YtdlpFormatChecks.java 的 selection | 未取证 | 主对话串行复跑 |
| S10-2 输出与确认 | 保留名、重名、超长标题、修改覆盖与设备能力 | 应按批次去重，旧确认失效。未运行 | 开发中 | android/tests/YtdlpFormatChecks.java 的 names、playlist | 未取证 | 主对话串行复跑 |
| S10-3 手机格式策略 | 切换编码能力，注入 DRM、故事板、协议异常、同 ID 冲突 | 应逐行说明忽略原因，禁止静默错配。未运行 | 开发中 | android/tests/YtdlpFormatChecks.java 的 filtering、devices | 未取证 | 主对话串行复跑并对照同版本 Windows 解析器 |
| S10-3 运行时 | 真机首次解压、离线重试、取消、超时 | 应无残留进程。本任务未启动引擎或设备 | 开发中 | 无 | 未取证 | 主对话另行真机验证 |

## 已实现的离线策略与边界

- 新增 `android/src/app/link/mobile/YtdlpFormatPlan.java`。仅接受 HTTPS、HTTP 和 http_dash_segments，排除 mhtml、WebSocket、HLS 及其他未列协议。禁用 DRM、故事板、无轨、非法 ID、同 ID 冲突及未知编码。相同格式行保留首行。
- 默认只启用 H.264。VP9、HEVC、AV1 需调用方提供设备能力。MP4 配对仅允许 H.264 或 HEVC 搭配 AAC，VP9、AV1、Opus、Vorbis、MP3 不配入 MP4。已支持编码可改用 MKV。单文件另支持 WebM 的 VP9/AV1 与 Opus/Vorbis 组合，FLV、AVI 单文件不直存。以上为模型白名单，未证明手机可解码或合并。
- 先匹配目标高度，再取不超过目标的最高档，仍无则取最高可用档。相同画质先看容器偏好，AUTO 再优先完整单文件。M4A 缺源时说明实际直存容器，MP3 必须有独立 MP3 源。大小仅估算下载字节，不含封装开销。
- 覆盖按当前快照从 1 编号。条目身份、重排后的覆盖映射与增量仍由列表层管理。路径模板只保留偏好，提交前需复核最新快照令牌、条目身份，并由 SafeYtdlpArgs 校验参数和实际路径。文件名仅在本批内去重，未检查磁盘冲突。

## 复测与回退

首个动作是由主对话在项目虚拟环境和串行锁下执行新增入口 `python android/tests/check_ytdlp_format.py`。它只编译模型和新增的 `android/tests/YtdlpFormatChecks.java`，编译与执行分别限时 60 秒和 20 秒，堆上限均为 256 MiB。预期输出 `PASS <计数> YtdlpFormatChecks` 及 `PASS check_ytdlp_format`，实际未运行。回退时核对后移除上述三个新增文件及本报告，无共享入口改动。
