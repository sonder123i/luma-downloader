# 当前 Luma Downloader · 微光下载器（2026-12-25）

- **产物与工作树安全**：`dist/` 未覆盖/未重签（zip `eee96a85…`、exe `9d143501…`、release APK `4165bb16…` 未变）；远端基线 `a609d01`（含 M01–M07/E01–E08/S01–S08/R01/v0.3–v0.7 扩展 Host 与局域网 X25519+TLS 指纹钉扎）。
- **V4 前端大升级 · 原型已锁定**：`Luma-V4.html`（黄金档柔和字符波纹 + 四套冷暖基底 + 光学切面 + 28 天热力图 + 4 个新模块视图；V1/V2/V3 保留，源码在 `.tmp/luma-glass-v4/`）。
- **V4 正式 Windows QML 落地（批次 1–3，当前未提交）**：
  - **P0/P1 交互修复**：`TransferRow.qml` 清理未完成任务改为二次确认（4s 复位）；`SettingsOverlay.qml` 云盘备份页常显未启用限制 + Tab/Shift+Tab 焦点约束；`desktop_parity.py` `reopenOnboarding` 改发 `stateChanged`。
  - **光学底座与首页接线**：`StageTokens.qml` 新增四套基底（`obsidian`/`warm`/`crystal`/`alabaster`）+ 5 阶 tonal 层级 + `specularLip`/`keycap`/`glow` 令牌；新增 `cover_palette.py`（`QImage` 72×48 3 色提取+缓存）、`GlyphRippleBackdrop.qml`（黄金档、`0fps` 休眠、仅 `Main.qml` 首页空态开启）、`PixelHeatmap.qml`；`SettingsOverlay.qml` 常规页接入基底/波纹/光晕强度控制。
- **验证通过**：6/6 QML 离屏编译 `QML_READY`（`StageTokens`/`SettingsOverlay`/`TransferRow`/`GlyphRippleBackdrop`/`PixelHeatmap`/`Main`）；`cover_palette` 通过；`workspace_audit.ps1` 0 issues（185 文档）。
- **未验证（待后续）**：真实 GPU/桌面观感、将 `PixelHeatmap.qml` 接入 `ComicWorkspace`/`SmartWorkspace`、V4 离屏截图回归；Android `compileDebugKotlin`/`lintDebug`、真机 Wi-Fi/SAF/123 联测、R01 公网抽测、Inno Setup 6、正式签名与 `dist/` 覆盖。
- **下一步**：① 可先 `git commit/push` 当前 V4 QML 批次；② 继续把 `PixelHeatmap.qml` 与 `cover_palette` 接进工作区页面并做离屏截图核验。
