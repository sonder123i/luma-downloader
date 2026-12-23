# 网盘引擎升级 · C33 旧引擎 / C34 候选

> 2026-12-14 · pan-engine 1.1.0（报告版本未变，构建哈希不同）· Windows x64

## 锁定产物

| 项目 | C33 旧基线 | C34 升级候选 |
|---|---|---|
| 上游包 | LinkDownloader-2.7.0-windows.zip | LinkDownloader-2.8.1-windows.zip |
| 上游包 SHA-256 | `aabc7315c8109f5a98ab7532a8e06e94da394db9b98dfdb770878a8731da5e2c` | `57d6576e4388d4e5cfd3f82852d6d613da40181f83c0aeae57f80a7632cff5c4` |
| pan-engine SHA-256 | `a0c33b8c128aa8f5d3e04d6c567ff2c6b43e115176ee991f16dfca160bdc0bc6` | `465eb3278659f201fa4214ca7422c6818fa3c74c7048ad0c535b4cfb2d5f6ae` |
| 便携包 | `build/c33/LinkDownload-0.0.0-win64-portable.zip` | `build/c34/LinkDownload-0.0.0-win64-portable.zip` |
| 便携包 SHA-256 | `7294985339ff3bac7f9e595fdd5f2906fd0b29e8f62668f807793715759920ca` | `43b151d94ba47b6beebd7d82e04d19590a3a9f73cce9659652913e4b297b8653` |

FFmpeg、FFprobe 与全部配套 DLL 在两个上游包之间逐字节一致；Deno 未变。

## 兼容性核对

- 上游 v2.8.1 对现有 JSON 协议保持向后兼容，新增 `stageNote`、`refreshCaptcha`、`refreshAccount(force)` 以及 PikPak 提供方等扩展。
- 本地适配器验证了 handshake、`ping`、`detect`、`getSettings`、`listTasks`、`accounts`、`shutdown`。
- `PanPage.detected` 只接受 `PROVIDERS` 内提供方，所以引擎新增 PikPak 不会误入未实现流程；`show_accounts` 可忽略未知账号行。
- 旧测试 `test_mega` 原本要求 accounts 必须恰好为四个提供方；已改为要求原四个必须存在且只允许额外 PikPak，兼容两版引擎。
- 当前客户端尚未开放 PikPak 账号/转存/下载入口；PikPak 仍使用 CN5 的可选官方 CLI 只读预览。

## 验证

- 旧引擎 C33：103 个测试模块、1761 项通过（2 项按条件跳过），C33 隔离验证通过，见 `.tmp/cn65-modules/`、`.tmp/cn65-verify.log`。
- 候选引擎激活后：158 项引擎相关测试、46 项相邻测试通过，见 `.tmp/cn65-engine-upgrade-tests.log`、`.tmp/cn65-engine-adjacent.log`。
- C34 隔离验证：5548 条 SHA-256、Qt qwindows、5 页签、FFmpeg/FFprobe、Deno、pan-engine ping/detect、包内 30 项 123 套件、回环下载、重开重试、两个启动器通过；唯一 BLOCKED 为真实 123 账号流程，见 `.tmp/cn65-c34-verify.log`。
- 未验证：真实百度/夸克/123/MEGA 账号过期、分享搜索分页、转存归属清理、字节续传、限流与回退。

## 回退

1. 使用 `build/c33/LinkDownload-0.0.0-win64-portable.zip` 及其 SHA-256 核对，作为旧引擎可运行回退。
2. 构建源码回退可取 `Link-C33-Source.zip`；其中锁文件仍为 v2.7.0 包，pan-engine 哈希为 `a0c33b8c…`。
3. 不要混用 C33 任务库与未识别的 C34 引擎缓存；回退前保留 `%LOCALAPPDATA%\\LinkDownloadDesktop` 副本，使用新目录验证。

## 下一步

- 取得授权小文件样本，对百度/夸克/123/MEGA 分别执行：登录/恢复、打开分享、搜索分页、转存、下载、完整性、清理与重启。
- 未经真实账号验证前，不把 C34 标为正式发布版；C33 保持为稳定回退包。
