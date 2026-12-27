# Android 队列与批量核对修复 · 2026-12-27

对应 [R3 审查](CODE-REVIEW-R3-20261227.md)。以下四项已改代码并静态复核，Kotlin 编译、Lint 和设备交互待主对话验证。

| 编号 | 处理方式 | 复核场景 |
| --- | --- | --- |
| R3-08 | GlasmioPreviewApp.kt 以系统下载 ID 独立标识旧记录，沿用完成后打开、完成或失败且有偏好键时确认移除记录的规则。查询异常单独提示。 | 仅旧记录时没有空提示，成功项可打开，移除记录保留成品。 |
| R3-17 | GlasmioPreviewApp.kt 在无计划卡片时显示非空摘要，文件读取错误独立显示。 | 超过 50 条结果、文件权限失败、正常批量摘要不重复。 |
| R3-18 | LinkViewModel.kt 按两类卡片合计实际显示数，筛选命中数独立计算，保留全局总数。GlasmioPreviewApp.kt 和 TasksSurface.kt 分别按命中数显示分母和剩余数。 | 筛选命中 21 条时首屏显示 20/21，余 1 条，加载后隐藏按钮。 |
| R3-15 | LinkViewModel.kt 按计划卡片顺序逐项生成决策，独立下载项说明跳过原因且不增加不支持计数。预览和入队复用旧记录拦截判断。DialogsAndSheets.kt 允许无新增项时滚动查看说明。 | 不支持网页、旧版重复直链、新直链依次显示跳过、重复、新增。编号按解析去重后的卡片顺序，原始重复输入仍沿用 ShareParser 合并规则。 |
| R3-02 | 按分工有意不改。 | 同行多链接仍可能共用选项状态，需跨文件统一替换行号键。 |

## 串行离线结果

第一条覆盖 R3-15 关联的 Java 身份与确认基线，22 项 PASS。第二条为桌面 QML 契约，44 项 OK。两者均未执行上述 Kotlin 代码。按本轮命令白名单未执行工作区审计、Gradle 或 adb。

```powershell
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fd_identity_32c128 --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_s01_identity.py
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fd_ui_32c128 --timeout 120 -- E:\link\.venv\Scripts\python.exe -B -m unittest tests.test_next_ui_contracts
```
