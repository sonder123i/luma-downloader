# 第三批独立联合复核

基线 main@7349831 加已有工作树。四组工具可保留。主控补齐 003B 和 005B 的漏测后，相关测试共 67 项通过。Windows 新候选暂不整体接入 CI。另见 [Android 构建及模拟器验收](../ANDROID-DEVICE-REVIEW.md)。

## 写集与证据

复核前按四份任务单提取 15 条新增路径，互不交叉且全部存在。四份交接以外的 11 个文件原始字节 SHA-256 与交接一致。四份交接列出的完整哈希均能匹配相应文件，额外对照 005B 的初始快照复核七份候选测试。git diff --cached 与 git ls-files -u 为空，工作树原有 11 个跟踪文件仍为上一轮写集。没有发现新改产品、冲突标记或越界文件。用户级 Git ignore 不可读，快照不能排除历史瞬时改动、被忽略文件或证明作者身份。

### [003B](handoff-003B.md)　补测后通过

工作流为独立 Windows job，contents 只读，五条 Python 命令各一 step。独立变体中的 job/step 条件跳过、容错、echo 伪步骤均被拒绝。另测 checkout.with.ref 固定 main，原检查误放行，可能使 PR 实际验证其他版本。主控在 tests/test_android_jvm_workflow.py 限定 checkout 输入，新增 ref 与 repository 变体，对 LF/CRLF 均运行，修复 Windows 真实 CRLF 检出在解析前被拒绝的问题。

运行器单测 30 项通过。真实 all 中 parser 和 A09 通过，range 因沙箱 connect 受限退出 3。获准单独复跑 range 通过 14 场景。分享 Java 正例 30 次、3 个结果反例、7 个校验反例通过，发布 17 场景及附加项、恢复 60 项通过。未触发远端。工作流和多份依赖仍未跟踪，不能仅提交 YAML。

### [005B](handoff-005B.md)　探针补测后通过，候选未全部准入

原探针对两个互相冲突的摘要只取最后一个，且放行 1 项测试却有 2 个预期失败的摘要。主控修订 scripts/probe_core_suites.py 和 tests/test_probe_core_suites.py，两个反例均判 INVALID_SUMMARY，退出类别 3。未简单限制所有失败数之和，unittest 子测试可能有多条失败。

真实预览零派生。运行时沙箱内 output_pipeline 4 个错误，在允许回环的环境复跑为 7 项中 1 个错误，符合 [候选报告](005B-results.md)。test_output_pipeline.py 第 132 行从顶层导入 test_clip_download，根目录标准入口不能解析，另依赖未跟踪的媒体工具。未修改原测试。业务审计、公共网络与镜像模块分别 11、3、27 项通过。故障注入、队列回归、更新偏好三组仍因真实引擎、进程或共享目录等风险受阻。探针整体退出 1 符合预期。

### [010A](handoff-010A.md)　静态范围通过

真实 Worker 提取 27 组、35 个唯一显式动作，未解析与重复均为 0。对真实源码内存副本改名、改动态成员判断、重复 inspect 入口均检出。调用集合相同不代表返回、参数、异常和副作用等价，不能单凭此测试批准拆分。

### [011A](handoff-011A.md)　通过

按 5 次预热、50 次采样复跑。每轮 15 个输入，LF 中位数约 0.995 ms、p95 1.093 ms，CRLF 中位数约 1.007 ms、p95 1.151 ms。夹具指纹与交接一致。只作本机实测，不作阈值。详见 [原测量记录](011A-results.md)。

## 主控补丁后指纹

- tests/test_android_jvm_workflow.py　8ee35fa385984be337b9bed982758ee66559b71d608891d9a8e2cc98efeeeafb
- scripts/probe_core_suites.py　93c5b76aad36e6978ba1675f852c178d53ee6de8995b37fef9230a8db7f9e7f3
- tests/test_probe_core_suites.py　a37dfdcb2fa5b3335416847abf6058a62353d01a4114f4607293d704b9a54afc

    .\.venv\Scripts\python.exe -B -m unittest tests.test_android_jvm_workflow tests.test_probe_core_suites tests.test_worker_dispatch_baseline tests.test_share_routing_contract tests.test_bench_share_routing
    .\.venv\Scripts\python.exe -B scripts\audit_worker_dispatch.py --check
    .\.venv\Scripts\python.exe -B scripts\bench_share_routing.py --warmup 5 --rounds 50 --json
    .\.venv\Scripts\python.exe -B scripts\probe_core_suites.py
    .\.venv\Scripts\python.exe -B scripts\probe_core_suites.py --run

主控随后独立改动 Android Wrapper、Lint、测试夹具及相关属性和说明，未计入四组原始写集。未提交或发布。
