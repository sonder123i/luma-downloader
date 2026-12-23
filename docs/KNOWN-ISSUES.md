# 已知问题与未验证项 · KNOWN-ISSUES

> **2026-12-23 版本说明**：当前桌面源码与安装包版本为 **0.1.0**（Inno Setup 6 + WPF 现代安装/卸载界面），下文历史段落中的 R5/C10 标签保留作阶段记录。当前发布门禁与最新基线以 [NEXT.md](NEXT.md) 为准。
>
> **2026-12-22 更新（#127 R5 便携包 + 安装器）**：当前最新产物已推进至 **R5 隔离候选便携包与 `Luma-Setup.exe` 安装器**（合入阶段 4 体验升级，见 [NEXT.md](NEXT.md) 与 [深度验收报告](plans/LUMA-A-E-REPORT-2026-12-22.md)）。`#127` 已收口；`#45`（干净 Windows VM 实机安装验收）因本机无 Sandbox/Hyper-V/ISO 且负责人决定不再搭建，已诚实标为取消（未执行，仍作边界记录）。其余仍有效边界：代码签名与 SmartScreen、123 免费流量配额与百度免费限速未完传、YouTube 歌单与 B 站大会员专属视频待样本、L-40 PikPak 官方 CLI 只读预览（仅经典版）、物理断电/满盘/ACL。

## C10 验收范围
容器或图片格式未定时只预览主名，按实际后缀发布时才决定跳过，可能消耗流量。磁盘校验不预留并发任务或合并临时空间。音画流时间戳比较不能证明感知同步。单条自定义入口已接线，普通快捷入队及批量任务仍沿用原有策略。

---

2026-12-12 · 汇总既有交接中记录的失败、阻塞、限制与文档链接问题 · **本轮只做只读盘点，问题仍在开发中处理，未报完成**

## 1 环境与工具

| 问题 | 证据 | 影响 | 处理/恢复 |
|---|---|---|---|
| 本机无干净 Windows 测试环境 | Sandbox/Hyper-V 管理组件未装；VMware 两台 Win11 VM 为空盘壳；无 Win10/11 ISO（见长期记忆核对） | 干净机首启、SmartScreen、缺运行库无法在本机验收 | 归为范围外，不列阻塞、不反复提醒；需要用户提供环境 |
| `CryptProtectData` 随机样本返回 Windows 错误 2 | [NEXT.md](NEXT.md) | 30 项登录测试在旧环境报错 | 保留当前用户 DPAPI，不写明文；复测登录前先跑 `scripts/check.py` 内存自检，正常后在可读引擎环境 `PYTHONPATH=tests` 单跑 `test_bilibili_login`/`test_youtube_login` |
| 开发目录 `.tools/bin` 与 downloads 拒绝读取 | [NEXT.md](NEXT.md) | 包构建读不到引擎 | 保留原文件，用 12 月 9 日旧包 `--verified-base` 构建（命令见 [README.md](../README.md)） |
| 本机系统代理影响 HTTP 夹具 | 长期记忆：yt-dlp 经 curl_cffi 自动走系统代理 | 本机 127.0.0.1 HTTP 夹具连接超时 | 被测进程显式 `NO_PROXY=127.0.0.1,localhost`；真实网络下载保持系统代理，不清空 |
| 离屏 Qt 字体库为空，中文渲染为方框 | 长期记忆与 [ORCA-PARITY.md](ORCA-PARITY.md) | 离屏截图字形不可读 | 演示脚本对 `C:/Windows/Fonts` 的 msyh/simhei/simsun/Deng 逐个 `addApplicationFont`；不把离屏字形当真实观感证据，需真实观感用 windows 平台可见桌面 |

## 2 功能与测试

| 问题 | 证据 | 影响 | 状态 |
|---|---|---|---|
| B 站 10 项、YouTube 20 项受阻 | [NEXT.md](NEXT.md) | 累计 937 项通过后仍有 30 项未执行 | 受阻，待登录自检通过后复测 |
| 全仓 967 项未一次性全绿 | [NEXT.md](NEXT.md) | 首轮 935 通过、1 裁剪失败、1 默认跳过、30 加密报错；修后累计 937 | 开发中；全量只在候选包冻结时跑一次 |
| `duration_from_request` 曾缺失 | [ORCA-PLAN.md](plans/ORCA-PLAN.md) 第 2 节 | `link_page.py` 三处调用曾无定义 | 已补 `clip_download.py:111`；仍按 P0-02 保留回归 |
| 升级 yt-dlp 后片段下载器找不到随包 FFmpeg | [NEXT.md](NEXT.md) | 裁剪/音频失败 | 已修；升级时复查 `worker.py:703` 的 `FFmpegPostProcessor._ffmpeg_location` |
| pan-engine 首次启动 WinError 5 | [C03-NEXT.md](history/C03-NEXT.md) | 测试找不到可执行引擎 | 将 `test_queue_regression.PAN_BINARY` 指向 release-test 同版引擎（SHA-256 `a0c33b8c…`），未改断言 |
| 五站与封面测试均为模拟响应 | [C08-NEXT.md](history/C08-NEXT.md)、[C07-NEXT.md](history/C07-NEXT.md) | 未验线上资源、登录状态、真实解码哈希与成品质量 | 未取证，见 [PARITY-MATRIX.md](PARITY-MATRIX.md) C03 |
| 真实 123 账号流程未测 | [C08-NEXT.md](history/C08-NEXT.md)、`build/c08verify/verify-report.json` blocked 字段 | 便携包 25 项通过但真实账号标 blocked | 未验，需用户提供授权账号 |
| 媒体卡/图集/选集组件未接入真实页面 | [ORCA-PARITY.md](ORCA-PARITY.md)、[ORCA-NEXT.md](ORCA-NEXT.md) | 组件离线通过，页面仍用原列表与下拉框 | 开发中，接线见 [ORCA-REQUESTS.md](ORCA-REQUESTS.md) |
| 150% 截图为离屏 1.5 倍渲染 | [ORCA-REQUESTS.md](ORCA-REQUESTS.md) 第 7 节第 6 条 | 不等于真实高分屏 DPR>1 | 未验，需可见桌面另测 G01 |
| 性能数字为离屏单次，非 5 次中位数 | [ORCA-PARITY.md](ORCA-PARITY.md)、[ORCA-NEXT.md](ORCA-NEXT.md) | 不足以下 P95 结论 | 未取证，需本地固定样例 5 次取中位数、累计 20 次报 P95 |

## 3 恢复与协议限制

- **视频恢复**：中断仅恢复任务列表为暂停；点「重新下载」从头开始，没有按字节续传（[README.md](../README.md)、[ROADMAP.md](../ROADMAP.md)）。仅有任务记录不代表已保存下载数据。
- **DASH/HLS 恢复边界**：仅静态 DASH 与简单未加密 HLS 点播；直播、动态清单、加密、字节范围、初始化映射、不连续分片、合并请求、裁剪、图文不适用（[README.md](../README.md)）。
- **直链**：256 MiB 上限；分段被忽略或标识不匹配回退单连接；HTTP 429 停止并保留已确认数据，稍后手动重试（[README.md](../README.md)）。
- **BT/Telegram**：BT 仅 v1 种子（≤32 MiB）与 BTIH magnet，不支持纯 v2 与远程种子网址；磁力解析可能暴露网络地址、下载期间可能上传；Telegram 真实引擎仅验未登录查询，账号登录与文件传输待验（[README.md](../README.md)）。
- **调度**：降低并发上限不强制中止正在传输的任务；批量暂停只处理当前列表可恢复项，新任务不受影响（[README.md](../README.md)）。

## 4 文档链接检查

本轮检查 `docs/` 与根目录 Markdown 的内部链接，发现以下**既有失效指向**（均非本批新增，未擅自改动他人文件）：

| 失效引用 | 位置 | 说明 |
|---|---|---|
| `docs/validation` | [NEXT.md](NEXT.md) 第 9 行「详见 docs/validation」 | 目录/文件不存在 |
| `docs/BASELINE.md` | [ORCA-PLAN.md](plans/ORCA-PLAN.md) P0-01 | 文件不存在，基线问题尚未落盘 |
| `docs/UPSTREAM.md` | [ORCA-PLAN.md](plans/ORCA-PLAN.md) 第 4.1 节 | 文件不存在，上游核对尚未落盘 |
| `docs/PARITY.md` | [ORCA-PLAN.md](plans/ORCA-PLAN.md) 第 4.3 节 | 文件不存在；当前对标成果实际在 [ORCA-PARITY.md](ORCA-PARITY.md) 与 [PARITY-MATRIX.md](PARITY-MATRIX.md) |

本批七份文档内部链接均以实际存在的文件为目标；外部 GitHub 链接（竞品 v2.7.0 / 固定提交 / Deno / yt-dlp）本轮不联网，未验证可达性。

## 5 未验证总清单（不得当作通过）

1. 真实 123 账号流程与四家网盘真实小文件/异常恢复。
2. 真实站点解析、线上资源、登录状态、完整成品质量与竞品同条件对测。
3. 可见桌面观感、真实高分屏 DPR>1、读屏名称、长路径与中文乱码。
4. 干净 Windows 首次启动、安装升级/数据迁移/失败回滚/卸载保留成品。
5. 真实公网下载速度、公开种子端到端、授权 Telegram 频道传输。
6. 竞品 v2.7.0 发布页与固定版 README 的标签对应与最新版本差异。

上述项在 [PARITY-MATRIX.md](PARITY-MATRIX.md) 对标列保持「未取证」；处理顺序见 [MASTER-PLAN.md](MASTER-PLAN.md) 第 6 节。
