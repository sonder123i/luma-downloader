# Android 前端修复记录 · 2026-12-27

对应 [R4 审查](CODE-REVIEW-R4-20261227.md)。仅改动下列六个源码文件，未改视觉、构建配置、测试或持久化格式。

## 已修复

| 编号 | 改动 | 验证范围 |
|---|---|---|
| R4-04 | LanSync.java 在两个配对阶段检查顶层布尔 ok，业务失败的 200 转为失败结果。LanSyncViewModel.kt 仅在 200 且新客户端已有会话密钥时进入已配对状态并清码。 | LAN 回环 98 项及服务端断言通过。异常 200 分支静态复核，未模拟异常服务端。 |
| R4-07 | ComicController.kt 为详情和发现列表分别记录代次及取消令牌。搜索同时占用两者，切分类替换搜索时释放其忙碌标志。详情、刷新、导入和列表均检查过期成功及异常，返回时取消详情。 | 在线漫画底层 109 项通过。慢响应乱序、返回及切换分类待界面验证。 |
| R4-08 | SmartLibraryViewModel.kt 在 IO 中复用无筛选快照或另查全部漫画。追更切换和查询期间的追更变化只更新完整书架的标记。 | 索引 117 项通过。待验证视频筛选、关键词和追更切换。 |
| R4-10 | SmartLibraryAndroidBridge.kt 用现有 importBatch 获取索引实际保存结果，成功才更新偏好，读写共用锁。SmartLibraryViewModel.kt 失败提示并重新读取状态。 | 同上。未在 Android 注入索引替换失败，未治理历史偏好偏差或偏好自身落盘失败。 |
| R4-15 | ComicController.kt 在线合卷仅选一话时按单话规则预览名称，与 ComicDownloadJob 拼接书名和章节名一致，导出模式不变。 | 同漫画检查，未实机导出。 |
| R4-16 | DesktopExtractor.kt 分块读取标准输出，累计超过 1048576 字符即报错，拒绝截断 JSON。 | 解析器契约通过。另用 extract.py 的 select 生成 8 个高度、每条音视频 URL 均 8192 字符，紧凑 JSON 含换行 131338 字符，超过旧上限并低于新上限。 |

## 保留或待协调

- R4-02 遵守既定移除规则，未完成任务移除清内容和断点，暂停保留断点，已完成移除保留成品。
- R4-03 漫画执行器迁移涉及 Activity 生命周期和任务所有权，按要求暂缓，页面销毁中断风险仍在。
- R4-09 探测结果仅在详情副本。需处理多成品状态聚合及重新定位，避免误标整条资源。
- R4-11 已知 URI 集合没有资源 ID。补写来源摘要需可靠关联任务与资源并处理重复 URI，避免错绑。
- R4-12 白名单受限。LanSyncScreen.kt 的按钮直接调用 onAddLocalDownload，MainActivity.kt 两处均转给 GeneralDownloadController.submitDirectLink，未经过 LanSyncViewModel。GlasmioPreviewApp.kt 另走识别页。建议在通用控制器提交前按 URL 去重，创建完成或失败时释放。当前连点风险仍在。
- R4-13 握手需跨两阶段跟踪取消状态并在确认前检查，单独断开当前连接仍有窗口，暂缓。
- R4-14 原图回收需识别活跃、暂停及恢复依赖，避免误删，暂缓。

## 复跑

在项目根目录依次执行，每次等待上一个命令退出。五个 Kotlin 文件已逐段复读，核对签名、可空性和括号。下列脚本均 PASS，仅覆盖底层契约，Kotlin 编译、Lint 和真机验证留给主控。

```powershell
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fe-lan-r404-620f --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_lan_sync.py
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fe-extract-r416-620f --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_desktop_extractor.py
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fe-library-r40810-620f --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_smart_library.py
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fe-comic-r40715-620f --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_comic_online.py
```
