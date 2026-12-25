# 当前 Luma Downloader · 微光下载器（2026-12-26）

- **产物与工作树安全**：远端已同步 `13a2967`；`dist/` 未覆盖/未重签；本轮新增未提交改动待用户确认。
- **B 站解析、混流与 16:9 封面卡（真机实测通过）**：
  - `Sources.trustedBiliCdn` + `PublicMedia`（`avc1` 优先/`hvc1`/`hev1` 回退、`backupUrl`、`mp4*`、`fnval=1`）+ `JoinTracks`（`video/avc` 与 `video/hevc`）+ `TransferService`。
  - `PublicMedia.Video` 提取 `coverUrl`、`author`、`durationSec`；`GeminiWorkspace` 渲染 16:9 高清圆角封面 + 时长角标 + UP 主名字（截图 `.tmp/android-v3/bili_cover_card.png`）。
- **五大纯原生小组件 + 漫画参考图级升级（真机截图通过）**：
  - `LumaPrimitives.kt` 新增 `LumaSegmentedControl`（滑块平移 + 轻触觉）、`LumaToastHost`（顶部浮层合并通知）、`LumaTextField`（细线 + 48dp 清空）、`LumaCoverImage`（LRU 缓存）、`Modifier.lumaPressScale`（可选 `interactionSource`，尊重减动态）。
  - 漫画：`ComicDownloadJob` 4 线程并发；`ComicScreen.kt` 三列封面网格 + `更新/分类/排行` + 右下角 `MangaDex ↕` 来源胶囊 + 详情页（封面/状态/时间/话数/收藏/标签/简介/单话快捷下载）。
- **验证**：`assembleDebug` **`BUILD SUCCESSFUL in 55s`**（0 error / 0 Kotlin warning）；`workspace_audit.ps1` 0 issues；`scan_leaks.py` 0 issues；无残留 Java/Gradle 进程。
- **未验证/后续对标差距**：相对 `MoyerZhang-Claude/link-downloader` 安卓版，最大剩余缺口为多站点解析广度（抖音/快手/小红书/YouTube，需评估 Chaquopy/yt-dlp 或 Go 引擎）与直链/视频多线程分片下载；另待验 TalkBack、>4 GiB、release APK 与 `dist/`。
