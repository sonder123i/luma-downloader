# TASK-002　进程重启后的任务恢复

基线 main@7349831 加工作树中的 [TASK-001](TASK-001.md)。状态为离线通过，设备与真实站点未验。重开只展示任务，由用户明确选择继续。没有开机自启动、自动恢复全队列或静默替换画质。

## 行为与边界

| 情形 | 重启后动作 |
|---|---|
| B 站新任务 | 点击继续，先核对发布日志，再用 BV 取当前分集列表。只接受唯一匹配的 cid，重新解析原实际画质与音视频形式，使用当前页码和新临时地址。缺集、重复、降档、音轨形式变化均停止，提示重选 |
| 旧 B 站任务 | 不猜测旧 P 序号对应的 cid。同页码同画质旧索引存在时先提示核对处理。重排前没有 cid 证据的记录无法自动关联 |
| 本机已加密直链 | 保留单项与批量解密，验证 URL 摘要、HTTPS 和当前密文。未选择保存的直链只提示重新导入，按任务 ID 回填仅 Wi-Fi 选项，不替用户勾选加密 |
| SAF 文件 | 冷启动点重新读取打开系统选择器，仍需确认。不同 URI 走新任务，不把新文件接到旧断点 |
| 123 云盘、Dropbox | 分别提示重新连接并重选，或重新导入分享。不记录登录态、分享参数或临时下载地址 |
| 暂停、完成、待对账 | 暂停不自动发请求。完成卡和待核对卡不开放恢复。批量继续仅覆盖仍保留进程内请求的暂停任务，加密批量恢复沿用原入口 |

## 合同与代码

- [RecoveryPlan](../../../android/src/app/link/mobile/RecoveryPlan.java) 仅允许 1:DIRECT、1:SHARE、1:DOCUMENT、1:PAN 或 1:BILI:BV编号:cid:实际画质:D/S，D 为分轨，S 为单文件。B 站任务 ID 为 bili、BV、cid、画质按冒号拼接后的 SHA-256。P 序号不参与身份。重排时保留原确认文件名，其 P 编号可能反映原顺序。输出目录和视频 MP4 格式仍按现有固定策略。
- [TransferService](../../../android/src/app/link/mobile/TransferService.java) 在 IO 调用方持有任务保留位时，先同步提交索引，再启动服务。提交失败不启动，回退队列保留位。SharedPreferences 提交失败仍可能有内存记录，不能当作落盘成功。新增 .plan、.generation、.paused，沿用 .name、.time、.wifi、.doc、.pan 和可选 .sealed。核对写入点未新增源 URL、ref、音轨地址、文档 URI 或账号凭据字段。已有成品 .file 仍指向 MediaStore。随机 generation 用于拒绝恢复时已被移除或替换的 B 站请求。[TaskIndex](../../../android/src/app/link/mobile/TaskIndex.java) 统一清理。
- [LinkViewModel](../../../android/compose/app/link/mobile/LinkViewModel.kt) 负责恢复与重新解析，[TaskSnapshot](../../../android/src/app/link/mobile/TaskSnapshot.java) 复用卡片按钮。[MainActivity](../../../android/compose/app/link/mobile/MainActivity.kt) 仅转发重选事件给原系统选择器，这是为一步重选补充的接线，无布局或权限变化。
- 请求可重建不保证已下载字节可复用。短期地址变化时仍由 RangeFile 校验来源、目标与强验证器，可能从头下载。超时、网络变化或刷新失败时保留记录，等待用户重试。

## 复跑

在仓库根使用项目虚拟环境，JDK 21、SDK 37 和缓存 Gradle 9.4.1。Gradle 原生库需沙箱外运行，已获准仅离线编译。以下均通过。

    .\.venv\Scripts\python.exe -B android/tests/check_recovery.py
    .\.venv\Scripts\python.exe -B android/tests/check_publication.py
    .\.venv\Scripts\python.exe -B android/tests/check_parser.py
    .\.venv\Scripts\python.exe -B android/tests/check_a09.py
    gradle -p android --offline --no-daemon compileDebugJavaWithJavac

[恢复检查](../../../android/tests/RecoveryChecks.java) 共 60 项，覆盖编码、异常输入、重排、缺集、画质、音轨、身份、过期请求、暂停、重复激活、卡片动作与删除。另有发布 17 场景及附加检查、分享 10 行与 6 路由、A09 六组 237 项。编译有 SDK XML 版本与弃用 API 警告。

待独立复核与设备演练。重点检查入队后强杀、暂停后重开、恢复解析时移除、实际签名地址过期、蜂窝与 Wi-Fi 切换、SAF 撤权、加密密钥失效、旧记录升级及发布对账优先级。未验证真实 SharedPreferences 落盘、系统服务生命周期或网络；未制作或安装 APK。回退时需区分工作树中 001 与 002 的重叠文件，禁止整文件还原。旧版无法解释新分集身份，先处理未完成记录再考虑降级。

[第三批独立任务与交接入口](batch-3/README.md)
