# Changelog

本文件记录 Luma Downloader · 微光下载器的显著变更。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [0.1.0] - 2026-12-24

首个公开测试版（未签名）。完整发布说明与已知边界见 [release-notes/v0.1.0.md](release-notes/v0.1.0.md)。

### Added

- **双界面入口**：默认微光 QML 工作台（`Luma.cmd` / `--next-ui`）与经典五页兼容入口（`Luma-Classic.cmd` / `--classic`）。
- **多来源解析与下载**：B 站视频/分集/图文动态、小红书/抖音/快手分享短链与图集、YouTube、网页直链、123/百度/夸克网盘分享（`pan-engine`）及 BT/磁力。
- **队列与续传**：统一队列、断点续传、分批选集；移除未完成任务时清理其私有断点分片，已完成任务保留成品与历史。
- **签名自动更新**：ECDSA P-256 清单验签（`luma-update-2026-12`）、多镜像回退（GitHub Release / Cloudflare R2）、下载进度与重试；验签失败立即中止。
- **安装与分发**：Inno Setup 6 + WPF 外壳的 `Luma-Setup.exe`（按用户安装、保留用户数据、兼容旧 `hash16` 布局升级），便携 ZIP 随包附带 `licenses/` 第三方许可文本与 `SHA256SUMS.txt`。

### Fixed

- 修复移除未完成任务后残留 `.link-dash` 分片、0 字节断点元数据与失败任务清理标志死锁的问题。
- 修复旧哈希布局升级协议不兼容、卸载注册表项写入错误键名以及卸载后 `Luma-Uninstall.exe` 残留。
- 修复批量恢复时暂存目录被提前释放、网盘提交前未持久化待确认回执的问题。
- 修复桌面端后台检查核心更新时因缺少 `QTimer` 导入而静默失败的问题。

### Security

- 账号凭据使用 Windows DPAPI 本机加密存储，不写入仓库或日志。
- 视频/网页解析通道在连接前校验公网地址并逐次检查跳转（SSRF 公网守卫不覆盖 `pan-engine` 内部全部流量）。
- 发布工作流绑定同一提交 SHA（tag / 构建 / 清单 `sourceSha` / Release 目标），依赖由 `uv.lock` 锁定。

[Unreleased]: https://github.com/sonder123i/luma-downloader/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/sonder123i/luma-downloader/releases/tag/v0.1.0
