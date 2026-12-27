# Windows 队列混合错误恢复 · 2026-12-27

范围为工作树源码，未重打包。下载内核、Android 和已有候选均未修改。

修复前，本地模拟 HTTP 503 同时出现 no space left on device、unauthorized，或 connection reset 同时出现 HTTP 401，以及 timeout 同时出现 permission denied，均被归为网络连接且可自动重试。现在 link_downloader/failure_help.py 先匹配需手动处理的原因，再判断网络故障。保留原有静态诊断文案。

在仓库根目录用 PowerShell 运行，临时目录指向项目 .tmp，测试数据独立，禁用真实下载引擎。

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:TEMP = $env:TMP = (Resolve-Path .tmp).Path
.\.venv\Scripts\python.exe -B -X utf8 -m unittest tests.test_queue_mixed_failure tests.test_failure_help tests.test_queue_v2
```

本机 24 项通过，0.682 秒。模拟失败任务通过 RealStageController 的 toggleNetworkRetry 和 queueBatch 入口。磁盘满时停止定时器并提示换目录，401 不加入自动重试，批量只重排纯 503 项。未模拟真实磁盘耗尽，未连接外站、使用真实账号或验证安装版。git diff --check 检查分类文件通过。
