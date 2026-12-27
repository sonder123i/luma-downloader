# LAN 解析修复记录 · 2026-12-27

## R2-06 已修复，离线通过

协调者追加授权修改 `link_downloader/preview_worker.py:113–150`。过滤发生在子进程生成 `lan_files` 之前。新增私有函数，在 info 和 fmt 两层仅允许 User-Agent、Accept、Accept-Language、Sec-Fetch-Mode，名称忽略大小写，值须与同进程 yt-dlp 的 `std_headers` 完全一致。其他头、非空 cookies 或 cookiejar 均拒绝。保留原有权限、渐进 MP4 和公开地址检查，不输出头值。

`tests/test_lan_sync.py:214` 用真实 yt-dlp 离线处理模拟格式，禁止网络访问。覆盖两层默认头、不同值、凭据、自定义头、会话、内网、用户信息、查询串与 HTTP。初次新增用例受已有 Popen 模拟影响，调整为模拟前导入 yt-dlp，指定 best 避免 FFmpeg 探测后通过。未探测真实站点、重定向或手机端下载可用性。

## R2-07 已修复，离线通过

`link_downloader/next_ui/lan_bridge.py:50–51` 在 Popen 前检查停止事件，保留协调者已修的监听循环与幂等 Job 关闭。`server.py:354–365、516–529` 已检查和传递事件，stop 置位后关闭服务，无同类进程监听循环，未修改。`tests/test_lan_sync.py:288` 模拟启动前停止与 Job 绑定期间停止，验证前者不启动，后者终止进程树、拒绝迟到结果且仅关闭一次句柄。未运行真实进程树。

## 串行复跑

LAN 基线 13 项通过，R2-07 后 14 项通过，最终 15 项通过。预览服务修改前后均 10 项通过。按任务限定仅执行下列测试，工作区审计留给主控。

```powershell
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label ff-lan-pytest --timeout 120 -- E:\link\.venv\Scripts\python.exe -B -m unittest tests.test_lan_sync
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label ff-preview-pytest --timeout 120 -- E:\link\.venv\Scripts\python.exe -B -m unittest tests.test_preview_service
```
