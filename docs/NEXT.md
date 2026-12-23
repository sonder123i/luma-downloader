# 当前 Luma Downloader · 微光下载器（2026-12-24）

- **最终候选 v0.1.0**：候选源码 SHA `63a0cff`（基于 `d25fbfb` 的发布/安装修复，另含两批业务修复：暂存成品统一恢复边界、网盘提交前 durable pending 前置）；包内 4 个业务源码文件 SHA-256 与冻结源码一致，入口 `Luma.cmd`/`Luma-Workbench.cmd`→`--next-ui`、`Luma-Classic.cmd`→`--classic`；未推送、未打 tag、未发布。
- **已验收产物**：`dist/LumaDownloader-0.1.0-win64-portable.zip`（211,501,499 B，SHA-256 `eee96a85cd9fa77fe6bf2d93d12360c025e9ff5026f343148cbb47f65e02312d`）；`dist/Luma-Setup.exe`（146,724,864 B，SHA-256 `9d143501803226ea308c15176becf3d8817a5eeb7e71aabd3372a242f0ae0fd6`）；`dist/SHA256SUMS.txt`；构建副本在 `build/business-closeout-63a0cff/`。
- **本轮离线验收**：冻结源码 `verify_portable.py --expect-pan123` exit 0（39.3s，0 FAIL，仅 BLOCKED 真实 123 账号；3532 项 SHA256SUMS、QML 离屏 warnings=0、pan123 30 项、SSRF、队列下载与重开、启动器检查通过；真实 AppData 元数据未变）；独立复验 72/72（排除真实 pan-engine 启动测试），冻结源码业务回归 11/11。
- **安装器边界**：同一便携 ZIP 经 WPF/Inno 正式入口、`SOURCE_DATE_EPOCH=1767225600` 构建，新 `Luma-Setup.exe` 版本元数据 0.1.0.0；安装器脚本/协议输入相对 `d25fbfb` 未变，复用既有离线 102 单测与隔离安装组合验收 5/5；本轮未再次实装新 EXE（避免同 AppId 触碰现有安装与注册表），新增安装器实装结果未执行。
- **实际边界**：以上仅为本机隔离离线验收与便携包验收；未验证真实账号/网盘远端、外网/CDN、真实磁盘权限或占用故障、交互式安装升级卸载、干净 Windows 11、签名/SmartScreen；`D:\luma` 保持原安装状态，未修改、未升级、未卸载、未启动，快捷方式和注册项未触碰。
- **历史基线**：`d25fbfb` 已修发布 tag SHA 绑定、旧布局更新 CLI、卸载注册项/验收对象与 README 构建入口；完整记录见 [开源审查](history/OSS-AUDIT-2026-12-23.md)。
- **安装与压缩**：0.1.0 便携包 3533 文件；Inno Setup 6 `lzma2/max` 固实压缩、WPF 外壳、保数据卸载；CI 与镜像发布配置沿用既有记录，本轮未触发远端工作流。
- **自动更新与 R2 镜像**：ECDSA P-256 签名清单、验签 fail-closed、Range 安全续传、GitHub 回退与可选 R2 镜像步骤已实现；R2 仅离线模拟，真实端点/凭据/公开访问/用量停传未验，不自动删除，超 3 个版本需人工清理。
- **版本与门禁**：`pyproject.toml` / `uv.lock` / `brand.py` / `release_meta.py` / 安装器统一 `0.1.0`；历史 R21/OSS 数字见历史文档，本轮以 `63a0cff` 冻结输入与本次产物验收为准。
- **R19 性能基线**：D3D11 导航点击→首帧 `4.2–6.1ms`，切离工作台 `maxSwap` `4.8–5.6ms`；历史记录，未在本次包验收重复实测。
- **磁盘与 Git**：E 盘可用约 78 GiB；旧候选包保留；候选产物位于 `build/business-closeout-63a0cff/` 与 `dist/`；本地 `main` 提交未推送。
- **历史与入口**：[历史归档](history/NEXT-R13-R18-2026-12-23.md) · [内测清单](BETA-TEST-CHECKLIST.md) · [Stage 1–8 验收](WINDOWS-OVERNIGHT-2026-12-20.md) · [交接](LINK-HANDOFF.md) · [已知问题](KNOWN-ISSUES.md) · [文档导航](README.md) · [开源审查](history/OSS-AUDIT-2026-12-23.md)
- **启动入口**：源码根 `Luma.cmd`→`--next-ui`（微光工作台），`Luma-Classic.cmd`→经典五页，`启动诊断.cmd`→带控制台同入口；安装器双快捷方式同源。
