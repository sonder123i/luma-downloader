# 第二批独立联合复核

基线 main@7349831 的当前工作树。R003、TASK-007A 通过，R005 需修测试，R012 需纠正文档。可并行发出 [FIX-R005](FIX-R005.md) 和 [FIX-R012](FIX-R012.md)。按本轮条件暂缓 TASK-001，收回两份新交接后先重放下列反例，再进入成品对账。当前没有证据表明线上工作流已经漏跑托盘组。

## 发现

1. **R005 仍能把未执行的命令算作有效组**。[解析器](../../../../tests/test_gate.py#L182) 按键名收集 run，未限定为步骤直接属性。[块读取](../../../../tests/test_gate.py#L148) 逐行解析，不识别 PowerShell 多行字符串。[命令表达式](../../../../tests/test_gate.py#L85) 允许裸变量。分别用真实工作流内存副本替换唯一托盘行，CI 把命令移为 env.run 并让步骤仅 echo，Release 把命令包进单引号 here-string，或删掉调用运算符 &。三次解析结果均通过 compare_workflow_groups 与 gate.build_plan 的比对。原有测试漏掉这三个位置或语法差异。修复限 tests/test_gate.py。
2. **R012 环境误述**。[手册](../batch-1/a11-environment.md#L37) 第 37、65、313 行、[矩阵](../batch-1/a11-cases.csv#L37) 036 两处及 [交接](handoff-R012.md#L31) 称 MediaChecks 是离线 JVM 直接调用。[运行说明](../../../../android/README.md#L101) 指定 DEX 和模拟器 app_process。[MediaChecks](../../../../android/tests/MediaChecks.java#L83) 仅三参数时直接合并并检查非空。不能让桌面 JDK 承担这项检查，也不能据此证明应用任务会拒绝截断。036/037 保持受阻正确。

## 独立复测

- [R005](handoff-R005.md) 上次四个反例均已修复。分别把 CI、Release 四组全部注释或改 echo，前者缺组、后者命令不合法，均被拒绝。项目虚拟环境执行 python -B -m unittest tests.test_gate tests.test_share_routing_contract 共 41 项通过。scripts/gate.py 的 ci、release dry-run 分别 4 组 15、16 模块，退出 0，非法套件退出 2，单独真实 tray 25 项通过。
- [R003](handoff-R003.md) 重复 14 行 mode 0、a09 同数错标签、断言与权限异常混合均返回 FAIL，repr 用户目录脱敏通过。android/tests/test_run_jvm.py 30 项通过。run_jvm.py --suite all 在沙箱中 parser、a09 通过，range 报 connect 权限受阻，输出隐藏仓库、JDK、临时路径。单独获准复跑 --suite range 通过 14 场景。没有把两次执行写成一次全绿。
- [R012](handoff-R012.md) 复跑手册自检，七种变异均拒绝。独立读表确认 40 行，36 BLOCKED，002、003、012、038 为 NOT_RUN，actual 全空。包型与证书、017→018 和 019→020 延迟清理、026 的 412 与 200、027 密文前提、036/037 应用证据要求均已补齐。
- [TASK-007A](handoff-TASK-007A.md) 共享 JSON 经 Windows 真实解析和 android/tests/check_share_routing_contract.py 的 JDK 21 实际编译运行，各 15 例 × LF/CRLF。Java 侧另有 3 次篡改预期与 7 个输入校验反例。仅证明这份分享路由契约，未覆盖 Android UI 或持久化。

## 并行边界

逐项匹配四张任务单与交接，六个既有文件的起始哈希记录吻合，三个 NEW，九个当前文件 SHA-256 均匹配且写集无交叉。第一批 008 五个文件与原交接终值相符。复核前 git ls-files -u 和暂存差异为空，含未跟踪文件的状态中未见额外业务、工作流或构建改动。Git 读取用户级 ignore 有权限警告。部分成果尚未跟踪，当前快照无法证明历史瞬时写入、忽略目录或每个人的操作归属。

本轮主控只新增本报告、两张返工单并更新 NEXT。未跑整个 Windows CI/Release、远端工作流、Gradle、安装升级、设备媒体检查、真实账号或 TASK-001 故障注入。
