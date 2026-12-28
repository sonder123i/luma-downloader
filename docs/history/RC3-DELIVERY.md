# 微光下载器 · Luma RC3 个人自用稳定候选版交付说明

日期：2026-12-28 · 状态：**功能冻结，双端候选包已构建并完成本地验收（非公开发布正式签名包）**

## 交付产物与摘要

清单文件：[SHA256SUMS.txt](file:///e:/link/build/m3-rc3/SHA256SUMS.txt)

| 端 | 产物路径 | 大小 | SHA-256 | 说明 |
|---|---|---|---|---|
| Android | `build/m3-rc3/android/link-mobile-dev.apk` | Dev 签名四 ABI 完整包 | `ea9f90a840077af4b4c874138fae77f3e88b61d93239756f5b513c481b52cd10` | `app.link.mobile.m3verify`，`0.1.0-beta.3 (14)`，微光下载器 / Luma，已覆盖安装至 realme `RMX2176`（保留数据） |
| Windows | `build/m3-rc3/windows/LumaDownloader-0.2.0-win64-portable.zip` | 199,161,181 字节（3,588 文件） | `3b5a189e26af4b442c5e1a561c2a31ebbc06069a1f2a6ae2b435dd738ac51380` | 含 `--include-next-ui` 工作台与经典回退入口（`Luma.cmd` / `Luma-Classic.cmd`），`verify_portable.py --expect-pan123` 全项通过 |

## 本轮已合入关键修复

1. **Android 深浅色切换底栏发灰与选中图标裁切**：`GlasmioPreviewApp.kt` 对 `rememberLayerBackdrop()` 与 `GlasmioNavigationBarWithTrailingItem` 加 `key(isDark, liquidGlassEnabled)`（保留当前页与滚动状态），realme 真机复测通过。
2. **Android 320 dp / 1.3 倍字体窄屏加固**：`GlasmioPreviewApp.kt` 与 `HomeCommandDock.kt` 增加单行防折行与快捷栏横滚，已编入 RC3 APK。
3. **Android 资源库边界**：`SmartLibraryChecks` 覆盖干净索引同名同大小异内容与移出不删磁盘文件（134 项离线通过）。
4. **Windows F07 预设作用域与导入保护**：`PresetStore.set_default()` 拦截错配 `content_type` 抛 `ValueError`，`resolve()` 精确类型优先于通配 `'*'`，`apply_import()` 拒绝损坏/错版包（`test_smart_s04_s07` 11/11，`EXIT=0`）。
5. **Windows M7-1 服务端闭环补齐**：`lan_sync/server.py` 新增 `POST /v1/handoff` 按 `(peerId, requestId)` 幂等去重与 `GET /v1/handoff/<id>` 鉴权状态查询（`test_lan_sync` 定向通过）。
6. **测试可靠性**：修复 `tests/test_subscriptions.py` 离屏视口外点击问题（15/15，`EXIT=0`）；补齐 `tests/test_m4_f07_f10.py`（3/3，`EXIT=0`）。

## 复用验证证据汇总

- Windows 便携包独立校验：`verify_portable.py --expect-pan123` **全部本地项通过**（55.1s，`WIN_VERIFY_EXIT=0`，`warnings=0`，2,233 份 real AppData 元数据无变更）。
- M4（F07～F10）：`test_smart_s04_s07` + `test_m4_f07_f10` **14/14**（`EXIT=0`）。
- M5 六类来源离线矩阵：Windows **548/548**、Android 纯 JVM **1,333 断言**（含 YouTube S10 183 断言，`EXIT=0`）。
- M6 资源库与漫画：`SmartLibraryChecks` 134 断言、Windows 5 套 **64/64**、漫画 **28/28**、Android S16 **45**（均 `EXIT=0`）。
- M7-1 互传：`check_lan_sync` 104 项真实 X25519+TLS 回环、`test_lan_discovery/sync` 20/20、新增幂等/查询测试 1/1（均 `EXIT=0`）。

## 已知问题与公开发布前待补项（不阻塞个人自用候选版）

1. **Android 320 dp / 1.3 倍字体真机目视复核**：realme ColorOS 禁止 adb 修改 `density`/`font_scale`，可在系统设置手动切换后目视核对。
2. **Android RC3 亮屏冒烟截图**：安装完成时手机已熄屏，解锁打开即可目视复核。
3. **M7-1 客户端扩展**：Android 端尚未接入 `X-Luma-Request-Id` 与 `GET /v1/handoff/<id>` 进度轮询 UI，当前保留既有可用配对/接力/文件传输能力。
4. **公开发布条件（延期）**：
   - 真人 Q5 走查（[Q5.csv](file:///e:/link/build/m3-rc2/Q5.csv)，30 行 `未执行`）。
   - 六类来源 L3 真实账号/公网成品与 L5 真实翻页风控、真实 123 账号流程。
   - F25 真实媒体库 NFO 导入、双真机跨路由器局域网发现与大文件传回。
   - Android 正式发布签名与安装覆盖验收。
   - BT、磁力与插件扩展按计划暂缓。

## 回退方案

- **Android**：保留 RC2 修复包 `build/m3-rc2/android/outputs/apk/dev/link-mobile-dev.apk`（`2117af2d4e22`）及正式版 `app.link.mobile` 不受影响；如需回退直接覆盖安装旧 `m3verify` APK。
- **Windows**：保留 RC1 便携包 `build/m3-rc1/windows/LumaDownloader-0.2.0-win64-portable.zip`（`0947ba898ec6`）；解压到独立目录即可并行使用或回退，不污染 `%LOCALAPPDATA%\LinkDownloadDesktop`。
