# 微光 Android · 抖音 / 小红书 / 快手验收矩阵（C6 三站 6/6 真机实网通过）

2026-12-26 · 设备 **RMX2176**（Android 12 / API 31，关闭 PC 协作，保留全部历史数据与暂停任务）。

> 状态口径：**离线通过** / **真机实网通过** / **尚未验证**。仅记录脱敏样本代号，不写入完整私密链接或令牌。

## 1. 逐平台 6 组真机验收总表

| 组号 | 平台 / 类型 | 离线与双端契约 | 真机实网结果 | 落地文件与校验证据（`/sdcard/Download/Link/`） |
| --- | --- | --- | --- | --- |
| C6.1-V | 抖音视频 (`DY-V`) | 离线通过 | **真机实网通过** | `37,852,615` bytes，`ftypisom` MP4，`01:50`，`已完成 · Download / Link` |
| C6.1-G | 抖音图集 (`DY-G`) | 离线通过 | **真机实网通过** | 解析 6 张 `1440x2560`；清空 `0/6` 不自动补回；修复 UTF-8 截断后 `图片1.jpg`（`359,253` B）无 `...` 截断、`已完成 · Download / Link` |
| C6.2-V | 小红书视频 (`XHS-1`) | 离线通过 | **真机实网通过** | `6,281,719` bytes，`ftypisom` MP4，`01:00` H264，`已完成 · Download / Link` |
| C6.2-G | 小红书图文+实况 (`XHS-2`) | 离线通过 | **真机实网通过** | 解析 7 项（含 `3213x5712` 与 `实况 1`）；部分勾选下载 `图片1.jpg`（`715,928` B）+ `实况1.mp4`（`682,481` B），均 `已完成 · Download / Link` |
| C6.3-V | 快手视频 (`KS-1`) | 离线通过 | **真机实网通过** | `11,183,989` bytes，`ftypisom` MP4，`00:47`，`已完成 · Download / Link` |
| C6.3-G | 快手图集 (`KS-2`) | 离线通过 | **真机实网通过** | 解析 17 项（16 张图 + 背景音乐）；部分勾选下载 `图片2.webp`（`28,202` B）+ `图片3.webp`（`55,026` B），均 `已完成 · Download / Link` |

## 2. 本轮真机捕获并当场修复的 4 个真实问题

1. **抖音超长中文文件名被 MediaProvider/ext4 255 字节截断插入 `...`** → `CnMediaGuard.safeFileName()` 改为同时限制 `≤48` 字符与 `≤180` UTF-8 字节（保护 emoji 代理对），复测 `DY-G 图片1.jpg` 正常完成。
2. **快手短链 302 跳转至动态子域 `*.m.chenzhongtech.com`** → 在 `CnMediaGuard`、`CnMediaParser`、`Sources` 放行该官方子域（仍限 HTTPS + `/fw/photo/<id>`）。
3. **快手视频 CDN 使用 `*.kwimgs.com` 且 `photo.photoId` 为内部数字 ID** → 放行 `kwimgs.com` 并支持严格解析 `photo.share_info` 中的 `photoId` 参数匹配分享短 ID。
4. **快手服务端在缺失标准浏览器 `Accept` / `Accept-Language` 头时返回空 `INIT_STATE={}`（96 KB）** → 在 `CnMediaParser.fetchHtml()` 补齐标准浏览器请求头并增加 400ms 单次空壳重试，修复后 `KS-1` 与 `KS-2` 一次通过。

## 3. 最终 Debug APK 与验证范围

- **Debug APK**：`link-mobile-debug.apk`（SHA-256 `4AC65F35FFCFE249B83DB71A3D814AC2617376CEC0B221033DBAC5B5E0539CE3`），已 `adb install -r` 覆盖安装至 `RMX2176`（保留全部历史数据）。未更新 `dist`，未提交/推送 git。
- **尚未验证**：C6.4 综合稳定性（锁屏后台长任务、断网恢复、冷启恢复实网、无 SIM 卡蜂窝阻断）；修前产生的 2 条 `DY-G` 历史 `CHECK` 卡片保留未删。
