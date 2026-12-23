# 当前 Luma Downloader · 微光下载器（2026-12-23）

- **当前发布基线 v0.1.0（就绪待打 tag，公开仓）**：[GitHub 仓库](https://github.com/sonder123i/luma-downloader) · [首发说明](../release-notes/v0.1.0.md) · [R21 离线报告](../.tmp/candidate-20261223-r21/verify-pass/verify-report.json)
- **安装与压缩**：R21 安全裁剪（ZIP `211,420,963` B / `3,526` 文件，较 R20 减 `24.6 MB / -10.4%`）；已接入 **Inno Setup 6**（`lzma2/max` 固实压缩、禁 `ultra64`、杀毒中文重试提示、`AppUserModelID`、保数据卸载），`windows-latest` CI 实编译与安装卸载哨兵全绿（`51276800029`）。
- **自动更新闭环**：ECDSA P-256 签名更新清单已启用（Secret `LUMA_UPDATE_SIGNING_KEY_PEM` + 固定公钥 `luma-update-2026-12`），支持多清单网络回退（验签失败 fail-closed）、下载进度条与失败重试、`release.yml` 含版本一致性门禁与 Gitee 100 MiB 上限护栏（支持 `LUMA_MIRROR_BASE_URL`）。
- **版本与门禁**：`pyproject.toml` / `uv.lock` / `brand.py` / `about_dialog.py` / `release_meta.py` / `WindowsSetup.cs` / `luma_installer.iss` 已统一为 **`0.1.0`**；R21 `verify_portable.py --expect-pan123` 本地全 PASS（QML 0 警告、pan123 30/30、SSRF PASS、AppData 1,939 项未变）。
- **R19 关键性能基线**：D3D11 导航点击→首帧 `4.2–6.1ms`（原 `364–369ms`），切离工作台 `maxSwap` `4.8–5.6ms`（`drift=False`）。
- **磁盘与 Git**：`main` 分支已推至公开仓库，E 盘可用约 `92+ GiB`；R13/R16/R18/R19 纯源码快照存 `archives/source/`。
- **未验/待补边界**：尚未推送 `v0.1.0` tag（待实测首个全量 Inno Setup 包体积与 `stable.json`）；可选国内镜像 `LUMA_MIRROR_BASE_URL`（推荐 Cloudflare R2）；未签名/SmartScreen；真实 123/公网账号矩阵；干净 Win11 人工复验。
- **历史与入口**：[R13–R18 归档](history/NEXT-R13-R18-2026-12-23.md) · [内测清单](BETA-TEST-CHECKLIST.md) · [Stage 1–8 验收](WINDOWS-OVERNIGHT-2026-12-20.md) · [交接](LINK-HANDOFF.md) · [已知问题](KNOWN-ISSUES.md) · [文档导航](README.md)
- **启动入口**：源码根 `Luma.cmd`→`--next-ui`（微光工作台），`Luma-Classic.cmd`→经典五页；安装器双快捷方式同源。
