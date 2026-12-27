# 微光下载器 · Luma Downloader

[English](README.en.md) · [编译指南](BUILDING.md) · [许可与第三方来源](LICENSES.md)

微光把链接解析、下载队列和本地文件整理放在一起。Windows 版适合管理大量任务，Android 版支持从分享菜单接收链接和后台下载。

## 选择安装包

| 平台 | 在 [GitHub Releases](https://github.com/sonder123i/luma-downloader/releases) 中选择 | 适用场景 |
| --- | --- | --- |
| Android 12 及以上 | `Luma-0.1.0-beta.2.apk` | 完整功能，约 55.84 MiB。无需判断处理器型号 |
| Windows x64 | `Luma-Setup.exe` | 按用户安装，保留原安装目录升级 |
| Windows x64 便携版 | `LumaDownloader-0.2.0-win64-portable.zip` | 解压到新目录，运行 `Luma.cmd` |

表中版本对应此源码快照。实际可下载版本以发布页为准。请下载附件中的应用文件，GitHub 自动生成的源码压缩包不能直接安装。

安装前请对照同一版本的 `SHA256SUMS.txt` 核对文件。Windows 示例：

```powershell
Get-FileHash .\Luma-Setup.exe -Algorithm SHA256
```

Windows 安装器未做 Authenticode 签名，系统可能显示未知发布者。应用内更新使用独立的签名清单。升级前请等待写入结束，退出程序和托盘进程，备份设置、历史和重要文件。

## 日常使用

- **媒体和文件**　粘贴链接，选择分集、画质或文件，确认保存位置后加入队列。断点恢复要求服务器支持范围请求，且远端文件身份未变。
- **Windows 工作台**　支持批量链接、限速和定时下载。可将本地漫画按章节导出为 CBZ 或 EPUB，在智能资源库预览整理方案。经典界面可用 `Luma-Classic.cmd` 启动。
- **Android**　支持哔哩哔哩、抖音、小红书和快手等分享链接，提供图集筛选、仅 Wi-Fi 下载及后台任务通知。详见 [安装与使用](android/README.md)。
- **浏览器和局域网**　浏览器扩展把链接发送到桌面端等待确认。跨端配对及传输仍属实验功能，仅在可信网络使用，任务不会自动同步。

站点规则、登录状态和地区会影响可用性。只保存你有权访问和下载的内容。反馈问题时请隐去账号、Cookie、分享口令和带签名的链接。

## 参与开发

从 [编译指南](BUILDING.md) 选择平台。桌面核心位于 `link_downloader/`，扩展位于 `extension/`，移动端位于 `android/`，构建工具位于 `scripts/`。请勿提交凭据、个人配置、下载记录或签名文件。

项目自有代码采用 [GPL-3.0-or-later](LICENSE)。第三方组件保留各自许可，详见 [来源索引](LICENSES.md)。
