# Luma Windows 工作台解析测试版

[自动最佳](../design/next_ui/preview/parser/sample-1.png) · [切换到 720p](../design/next_ui/preview/parser/quality-1.png) · [抖音分享](../design/next_ui/preview/parser/sample-2.png) · [视频号入口](../design/next_ui/preview/parser/sample-3.png)

## 工作台变化

- B 站短链展开后会重新识别视频、分 P、合集或支持的列表地址。无法安全确认跳转目标时会提示更换链接。
- 抖音的公开合集和短剧页仅会列出页面提供的有效作品编号。重复项会合并，无法列出时可粘贴单集链接。平台未公开的集数不能补齐。
- X 带有 `/photo/N` 或 `/video/N` 的分享将按原帖媒体位置选择。位置包含不可用项，视频和动图都使用视频入口。入队时保留媒体标识，下载时重新核对。若媒体类型或顺序发生变化，会停止该项。
- 结果卡按当前画质展示可获得的分辨率、帧率、动态范围、编码、码率、音轨及体积。码率和带「约」的体积为估算值。切换编码、策略、画质上限或其他集数后，不再沿用默认片源的体积。组合明确不匹配时可直接恢复默认编码。
- 封面按钮将原视频的封面单独加入队列，保持原勾选。多条视频引用相同封面时共享已读出的像素。下载失败信息区分请求受限、已移除、权限、地区限制和受保护内容。

## 实测与范围

| 样例 | 打包版实测 |
|---|---|
| B 站 Billboard 第 50 周 | 331 集，默认选中当前 1 集。自动最佳加 4 档画质。点击 720p 后变为 1280 × 720、23.98 fps、SDR、H.264、约 1226 kb/s、AAC、约 421.1 MiB。 |
| 抖音游艇分享文案 | 识别出 1 条视频，有封面，时长 912.575 秒，可加入队列。当前为带水印的公开分享版。 |
| 微信视频号 | 公开页未给出可下载媒体，显示单条授权入口，禁止空任务入队。未登录元宝，未发送本条分享给元宝。 |

三项实测仅验证公开预览与交互，未下载正片。抖音短剧、X 指定媒体和 B 站短链使用本地模拟响应验证。目标站点可能调整公开内容、画质及限制。

本轮 313 项离线测试通过，另有 7 项片源测试在提供随包 FFmpeg 与 FFprobe 的环境中通过。便携版三条样例的 QML 警告为零。离线测试进程退出时出现 Qt 高 DPI 旧接口警告和 Python 垃圾回收警告，尚未定位回收警告来源。

## 复测

[真实链接检查脚本](../scripts/check_parser_samples.py)仅在手动运行时访问指定链接。实测输入文件保存在本机 `.tmp/parser-check/links.json`，不随便携包分发。在项目根目录的 PowerShell 中运行

```powershell
$env:PYTHONPATH = (Get-Location).Path
.venv/Scripts/python.exe scripts/check_parser_samples.py .tmp/parser-check/links.json --shots .tmp/parser-check/recheck
```

输入为 JSON 数组。每项的 `input` 是分享文案，`expected` 是需精确匹配的字段，`minimum` 指定最小数量，还可用 `titleContains` 检查作品标题、用 `checkHeight` 点击指定画质并核对体积变化。脚本输出序号、耗时、指标和失败字段。开启截图时本机文件会包含作品标题与封面，不要公开含私人内容的截图。新增的离线用例在 [test_parser_workbench.py](../tests/test_parser_workbench.py)。

## 产物

测试版沿用开发版本号 0.0.0，位于 `build/luma-parser`。之前版本保留，日常启动共享应用数据。安装包未签名，未执行安装向导。

| 文件 | SHA-256 |
|---|---|
| LumaDownloader-0.0.0-win64-portable.zip | `bb91102aab7a96d6fe01b5a7248f04757e2393a2293b87134dea0c9c29392940` |
| Luma-Setup.exe | `28dd4afd512c45e0f50e06e53798d00fa3319cf1a8874a380f5103c22c545af2` |
