# LINK-NEXT · CN6.5 交接

> 2026-12-16 已推进至 C35。请从 [NEXT.md](NEXT.md) 开始，以下为 C33/C34 历史记录。C34 已切换锁文件，C35 沿用该配置。

> 2026-12-14 · Windows x64 · 版本 0.0.0 内测

## 当前结果

- 统一基线：本机 C32 + CN5 累计补丁，以 C08 为共同祖先逐模块三方合并；未整目录覆盖。差异与冲突处理见 [CN65-MERGE.md](history/CN65-MERGE.md)。
- CN1–CN5、M4/M6 与赞赏码入口已接入；Orca 输出组件、媒体卡、选集、图集及 C09–C31 本地演进全部保留。
- 最新便携包 `build/c33/LinkDownload-0.0.0-win64-portable.zip`，SHA-256 `7294985339ff3bac7f9e595fdd5f2906fd0b29e8f62668f807793715759920ca`。
- 源码包 `Link-C33-Source.zip`；最终哈希见根目录 `LINK-HANDOFF.md` 与交付记录。

## 验证

- Windows 全量模块回归：103 个模块、1761 项通过、2 项按条件跳过、0 失败、0 超时；`QT_QPA_PLATFORM=offscreen`。证据 `.tmp/cn65-modules/summary.json` 和各模块日志。
- C33 隔离验证通过（5548 条文件校验、Qt qwindows、5 页签、FFmpeg/FFprobe、Deno、pan-engine 1.1.0、123 合成测试、回环下载、重启重试、两个启动器）；唯一 BLOCKED 为真实 123 账号流程。
- Orca 四个演示脚本重跑通过并重建截图。
- 测试夹具修订：HTTPS 测试证书改为 10 年有效期；假 worker 下载使用真实 720p MP4 夹具；CN 批量测试自建 QApplication。未弱化生产校验。

## 未验证

- 真实百度/夸克/123/MEGA 账号、分享搜索分页、转存/清理、字节续传；需要授权样本。
- 真实抖音/快手/小红书/B 站/微博/公众号/视频号下载成功率、成品质量与竞品同条件对照。
- 干净 Windows 首次启动、可见桌面缩放/高分屏、安装升级回滚、正式发布。

## 引擎候选

引擎升级细节与回退见 [ENGINE-UPGRADE.md](ENGINE-UPGRADE.md)。上游 v2.8.1 Windows 包已校验（SHA-256 `57d6576e4388d4e5cfd3f82852d6d613da40181f83c0aeae57f80a7632cff5c4`），C34 已切换 `engines.lock.json` 并打入 pan-engine `465eb327…`。候选本地握手、基础协议、158 项引擎相关测试、46 项相邻测试及 C34 包内 30 项 123 套件通过；`test_mega` 对 accounts 新增的 `pikpak` 提供方改为兼容断言。真实账号链路仍未验证，C33 作为旧引擎回退包保留。

## 下一步

1. 真实公开样例验收 CN1–CN4、CN6 短链与 Windows 可见桌面。
2. 继续候选引擎兼容适配；真实授权账号验证通过后再升级锁文件、构建新候选包，保留 C33 回退。
3. 继续断流、重启、磁盘不足、旧任务恢复等真实下载稳定性测试。
