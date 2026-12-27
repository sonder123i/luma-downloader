# 微光下载器 Android

**Android 12 及以上只需一个安装包**　从 [发布页](https://github.com/sonder123i/luma-downloader/releases) 选择对应版本的 `Luma-0.1.0-beta.2.apk`。包名为 `app.link.mobile`，版本码 13。APK 包含 arm64-v8a、armeabi-v7a、x86 和 x86_64 四种架构。

## 安装与升级

1. 按同一版本的 SHA256SUMS.txt 核对下载文件。可用 Android Build Tools 的 `apksigner verify --print-certs` 检查签名，证书 SHA-256 应为 `8FCEF3C80D055929E2A69CBF7A022BEA09C28A55788DC00DE83A444703768E1A`。
2. 暂停任务并备份重要文件。原版签名一致时可以直接覆盖升级。若系统提示签名冲突，先确认来源，卸载会清除私有数据和未完成任务。
3. 在其他应用选择分享给微光，或在首页粘贴链接。检查画质、分集、图集项目和网络限制后再开始下载。

## 功能与限制

- 支持哔哩哔哩、抖音、小红书、快手公开分享内容，以及 HTTPS 文件和部分点播播放列表。批量选集请按每次最多 50 集分组。
- 完整版包含用于 YouTube、Vimeo 和 Dailymotion 的增强解析组件。实际可用性取决于站点、网络和权限。
- 适用的音视频分轨任务可边下载边合并，其他格式会回退。省电限制可能中断后台运行，重新进入应用后请查看队列。
- 应用内更新会自动测速选择 Cloudflare R2 或 GitHub 线路，支持后台下载、断点续传、SHA-256 与安装包签名校验，再交给 Android 系统安装器确认安装。
- [权限、隐私和数据保留](INSTALL-AND-PRIVACY.md) · [源码编译](../BUILDING.md#android) · [第三方许可](../LICENSES.md) · [原生运行库配方](native-runtime/linux/README.md)
