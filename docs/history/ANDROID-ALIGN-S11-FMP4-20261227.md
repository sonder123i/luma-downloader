# S11-1 · HLS 点播合并输入计划 · 2026-12-27 工作区源码，未构建 APK


> **主对话复跑定稿确认（2026-12-27 08:55）**：该 GPT-6.3 Astra（medium）worker 只新增白名单 4 个文件、未改 `HlsResumePlan`。主对话经 `run_serial.py` 串行锁运行 `python -B android/tests/check_hls_fmp4.py` 一次通过：`PASS 244 HlsFmp4Checks`、`PASS check_hls_fmp4`，`scan_leaks` 复扫为 0 issues。下方草稿表内凡「开发中/待复跑」离线状态均已由本次复跑取代为**离线通过**；真实中断恢复、解码同步与 S11-2/3 真机编码转换未验证的边界保持原声明。


本次仅新增纯 Java 模型、离线检查、启动脚本和本报告。未接生产，未访问真实公网或真机。仅静态阅读核对，未编译、未运行，全部待主对话串行复跑。下表中的证据路径指样例源码，尚无运行日志。

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S11-1 TS 完整 | BOM、媒体序号、两段 4.1 与 0.2 秒 | 应保留首尾、合计 4.3 秒，待跑 | 开发中 | android/tests/HlsFmp4Checks.java · playlists | 未取证 | 主对话串行复跑，实片另核 |
| S11-1 TS 截断 | 缺 URI 或 ENDLIST | 应拒绝，待跑 | 开发中 | android/tests/HlsFmp4Checks.java · playlists | 未取证 | 真实传输中断待测 |
| S11-1 fMP4 完整 | MAP、连续范围、两次不连续 | 应保留初始化段与分组，合计 8.5 秒，待跑 | 开发中 | android/tests/HlsFmp4Checks.java · fragments | 未取证 | 串行复跑后另核首尾解码 |
| S11-1 fMP4 截断 | 尾段缺 URI、悬空 MAP、首段省略偏移 | 应拒绝，待跑 | 开发中 | android/tests/HlsFmp4Checks.java · fragments | 未取证 | 真实断点复用待测 |
| S11-1 分离音轨完整 | 声明与外部候选、语言优先与回退、两档时长容差 | 应过滤非法 URI，超差警告，待跑 | 开发中 | android/tests/HlsFmp4Checks.java · audio | 未取证 | 真机首尾音画同步待测 |
| S11-1 分离音轨截断 | 缺 ENDLIST 或音轨过短 | 应分别拒绝或警告，待跑 | 开发中 | android/tests/HlsFmp4Checks.java · audio | 未取证 | 双轨中断恢复待测 |
| S11-1 直播、主清单、未知标签 | 无结束标记、STREAM-INF、未知扩展 | 应给出中文拒绝原因，待跑 | 开发中 | android/tests/HlsFmp4Checks.java · playlists | 未取证 | 主对话串行复跑 |
| S11-1 加密与地址 | AES-128、NONE、DRM、危险 URI、带逗号查询 | 应记录合法参数、拒绝不支持方式、隐藏地址，待跑 | 开发中 | android/tests/HlsFmp4Checks.java · encryption、addresses | 未取证 | 未解密，生产仍需按能力拒绝 |
| S11-2 两来源输出 | 原音轨、MP3、字幕、章节 | 真实编码、语言和时间轴未验证 | 开发中 | 无 | 未取证 | 另取两来源实片复测 |
| S11-3 真机转换 | 长转换取消、低空间、重启 | 原件、临时文件归属、耗时与包增量未验证 | 开发中 | 无 | 未取证 | 另行真机验收 |

## 接口与限制

- `android/src/app/link/mobile/HlsFmp4Plan.java` 的 `parse(text, tracks, language)` 只解析外部文本。既有 `HlsResumePlan` 负责快照变化、本地段验证与复用，两者未接线。文本截断样例只验证输入，无法证明传输恢复。
- 无 MAP 按 TS 处理。fMP4 从首段关联 MAP，跨不连续点沿用，变更仅允许在不连续点后。仅凭清单无法确认实际容器。媒体范围省略偏移时只继承上一媒体段同 URI 的范围末端，MAP 范围必须显式给偏移。EXTINF 与 URI 之间仅允许注释、空行和 BYTERANGE 修饰。
- AES-128 仅保留密钥参数，初始化段另存当时的密钥并要求显式 IV。禁止记录原始 URI。离线地址检查不查询 DNS，接入时仍需校验基址、解析结果和重定向。音轨按语言精确匹配，未命中取首条有效候选。总时长容差取 1.5 秒与主轨时长 1% 的较大者，段数与首尾时长可从两份计划读取。

## 复测与回退

下一步由主对话检查资源并持串行锁，用项目虚拟环境执行 `.venv\Scripts\python.exe android\tests\check_hls_fmp4.py`。编译与运行上限分别为 60 秒、20 秒，预期输出 `PASS <计数> HlsFmp4Checks` 及 `PASS check_hls_fmp4`。尚未执行工作区审计。回退时核对无后续依赖后仅撤回以上模型、检查、脚本和本报告。
