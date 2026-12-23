# 当前 Luma Downloader · 微光下载器（2026-12-23）

- **开源审查**：[审查报告](history/OSS-AUDIT-2026-12-23.md)；手动发版 SHA、旧布局更新 CLI、卸载注册项与验收对象、README 构建命令已修（组合验收 5/5、102 单测通过）。所选离线回归 138/138，未改业务源码；Deno WinError 5 / DPAPI 受阻，真实升级卸载与干净机未复验。
- 工作台主按钮改为「下载」。封面下方整行展示媒体参数、可换行的音轨选项和会员画质说明，为分集列表腾出空间。
- 移除未完成任务要清理其分片，完成件和历史保留。暂停不清理。补齐已完成/已跳过记录的残留断点、0 字节断点元数据清理，修复失败/暂停任务断点清理被状态门槛卡住的问题。持续慢片触发备用线路实片对比，恢复并发不越过设置上限。真实 CDN 带宽和网盘远端行为仍需实测。
- 暂停后确认暂存目录已移除才释放绑定，保留断点和待发布成品。更新了分片调度、重试、速率与取消清理。以受控目录重启后清掉被占用断点、保留成品、按序写入为验收条件。各站账号、直播、网盘内部调度和持续带宽未做全量实测。
- **当前发布基线 v0.1.0（就绪待打 tag，公开仓）**：[GitHub 仓库](https://github.com/sonder123i/luma-downloader) · [首发说明](../release-notes/v0.1.0.md) · [R21 离线报告](../.tmp/candidate-20261223-r21/verify-pass/verify-report.json)
- **安装与压缩**：R21 安全裁剪（ZIP `211,420,963` B / `3,526` 文件，较 R20 减 `24.6 MB / -10.4%`）；已接入 **Inno Setup 6**（`lzma2/max` 固实压缩、禁 `ultra64`、杀毒中文重试提示、`AppUserModelID`、保数据卸载），`windows-latest` CI 实编译与安装卸载哨兵全绿（`51276800029`）。
- **自动更新与 R2 镜像**：ECDSA P-256 签名清单、验签 fail-closed、Range 安全续传（`.part`/`.part.json`、206/200 忽略 Range/416/资源变化/损坏拒绝安装、最多 4 次退避）与网络错误回退 GitHub 已实现；`release.yml` 增加可选 R2 镜像步骤（`continue-on-error`，仅上传已验签清单与核验安装包，基线清单不含未核验链接，缺凭据/用量异常/上传失败跳过并告警，标准存储、单对象 300 MiB/总量 1 GiB、预警与超限停传、有限重试、已有 3 个成功版本时新增版本写入前跳过并告警人工清理、已存在版本重试不误计、排除 smoke、禁止自动删除），详见 [R2 镜像发布与防护](R2-MIRROR.md)；凭据步骤隔离、R2 端点/桶/r2.dev 根地址硬校验、禁用重定向/代理、脱敏、只读 `--preflight` 与手动 smoke 工作流已补；离线回归 `test_r2_mirror` + `test_r2_smoke` + `test_updater_bridge` + `test_update_manifest` + `test_inno_setup` 65/65 PASS。
- **版本与门禁**：`pyproject.toml` / `uv.lock` / `brand.py` / `about_dialog.py` / `release_meta.py` / `WindowsSetup.cs` / `luma_installer.iss` 已统一为 **`0.1.0`**；R21 `verify_portable.py --expect-pan123` 本地全 PASS（QML 0 警告、pan123 30/30、SSRF PASS、AppData 1,939 项未变）。
- **R19 关键性能基线**：D3D11 导航点击→首帧 `4.2–6.1ms`（原 `364–369ms`），切离工作台 `maxSwap` `4.8–5.6ms`（`drift=False`）。
- **磁盘与 Git**：`main` 分支已推至公开仓库，E 盘可用约 `92+ GiB`；R13/R16/R18/R19 纯源码快照存 `archives/source/`。
- **未验/待补边界**：尚未推送 `v0.1.0` tag（待实测首个全量 Inno Setup 包体积与 `stable.json`）；R2 仅离线模拟（真实端点/凭据/公开 r2.dev/SigV4/用量列表未验，停传不能截断公网读取，超 3 个版本需人工清理，未读真实密钥、未推送、未发版、未启用付费服务）；真实 GitHub/R2 断点续传、限速与 416 未实测；未签名/SmartScreen；真实 123/公网账号矩阵；干净 Win11 人工复验。
- **历史与入口**：[R13–R18 归档](history/NEXT-R13-R18-2026-12-23.md) · [内测清单](BETA-TEST-CHECKLIST.md) · [Stage 1–8 验收](WINDOWS-OVERNIGHT-2026-12-20.md) · [交接](LINK-HANDOFF.md) · [已知问题](KNOWN-ISSUES.md) · [文档导航](README.md)
- **启动入口**：源码根 `Luma.cmd`→`--next-ui`（微光工作台），`Luma-Classic.cmd`→经典五页；安装器双快捷方式同源。
