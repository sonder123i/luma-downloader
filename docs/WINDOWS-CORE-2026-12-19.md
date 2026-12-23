# Luma Windows 下载与恢复测试版

本轮对应[上一轮评审](WINDOWS-REVIEW-2026-12-19.md)中的普通视频续传、重复任务和视频号入口。对照了[上游 v2.9.2](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.9.2) 和[上游视频号说明](https://github.com/MoyerZhang-Claude/link-downloader/blob/v2.9.2/使用文档/新手帮助.md#微信视频号)。

## 使用方法

- 在本机打开 `build/luma-core/Luma-Home.lnk`。测试包和旧版分别存放，常规启动仍会使用本机现有的 Luma 数据目录。请先退出旧版，避免两个进程争用队列。
- 从工作台添加已经排队、正在下载或暂停的同一任务，界面会选中原任务。相同条件包括完整链接、目录、画质、输出类型、命名、字幕轨和片段范围等。分 P 链接、参数不同的任务及直播录制仍能单独创建。已完成的任务由原有重名策略处理。
- 普通 HTTP 视频或音频首次保存断点后可暂停。需要本地目录支持硬链接，服务端提供稳定的强 ETag、文件总长和字节范围响应。只处理大于 1 MiB、由原生 HTTP 下载器直接写入的普通文件。采用分片的 HLS 与 DASH 沿用各自的逻辑。
- 恢复时先校验本地内容，再核对服务器返回的文件标识、长度和起始位置。文件变化、检查失败或服务端拒绝续传时会重新下载。临时签名地址变化也可能从头开始。强制断电后若遗留临时硬链接，会放弃可疑断点。

## 视频号

工作台先检查分享页。若没有公开视频地址，可点击「用元宝解析」，在独立的 WebView2 隐私窗口中登录腾讯元宝，核对链接后点击「同意并解析这条链接」。只有确认才会把本条分享地址发送给腾讯元宝。关闭窗口退出本次登录。登录本身会正常访问腾讯的服务。

Luma 不导出登录 Cookie。临时媒体地址通过进程管道传递，保存在应用内存中。排队记录保留分享链接。重启或授权过期后可在原任务上单独重试。只接受支持的微信媒体域名与可读取的 MP4。未提供可用文件的作品仍可能失败。网页版服务发生变化也可能导致解析失效。

[查看工作台入口](../design/next_ui/preview/Luma-channels-access.png)

## 复测记录

- 用户样例的抖音分享可读取标题、封面和时长。视频号公开页未提供可用视频，显示授权入口。未登录真实账号，未向元宝提交样例，未验证这两条作品完整下载。
- 便携版在离屏模式启动工作台，无 QML 警告。登录组件在本机通过 WebView2 隐私模式、脚本执行和按钮位置自检。组件构建见 [build_channels.ps1](../scripts/build_channels.ps1)，固定使用 [Microsoft.Web.WebView2 1.0.3537.50](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3537.50)，许可随包提供。运行时需要 Windows 中的 Edge WebView2 Runtime。
- [本地回环测试](../scripts/check_http_queue.py)使用 FFmpeg 生成 8,140,038 字节样片。先让真实下载进程写入断点，暂停并关闭队列，再从磁盘重新读入任务，启动新进程。开发环境和便携版均从 2,096,128 字节处发起带 If-Range 的请求，成品逐字节一致，断点文件已清理。样片 SHA-256 为 `a8108d88ac9da6be7f7b52e91be130080556d26bdb7461ac497be9d0a6b35965`。
- 在项目根目录用 PowerShell 复测本地样片，运行 `$env:PYTHONPATH = (Get-Location).Path` 后运行 `.venv/Scripts/python.exe scripts/check_http_queue.py`。脚本只连接本机回环服务并使用独立临时目录。

## 构建产物

本地测试包沿用开发版本号 0.0.0，尚未签名。安装向导未执行。校验值使用 SHA-256。

| 文件 | 校验值 |
|---|---|
| LumaDownloader-0.0.0-win64-portable.zip | `0fa904dd4a7fb4151c9667a0a3cd04205c2b0efbb19014effe84f087807bc132` |
| Luma-Setup.exe | `b6852abcaec4dfdf49ac4ad0715656f85a9eba54da9a1dfdcb6852858721fde1` |
