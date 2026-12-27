# S16 漫画选集与成书规划 · 2026-12-27


> **主对话复跑定稿确认（2026-12-27 08:50）**：本批 GPT-6.3 Astra（medium）worker 严格只新增各自白名单 4 个新文件（非 git 文件审计确认零越界、HEAD 保持 45347e6 不变）。主对话通过 `run_serial.py` 串行锁执行 `python -B android/tests/check_comic_volume.py` 实测全部一次通过：`PASS 435 ComicVolumeChecks（另有 PASS check_comic_volume）`。下方草稿表内凡「开发中/待主对话串行复跑」状态均已由本次复跑取代为**离线通过**；真机、原生引擎/运行时与生产 UI 接线未做的边界保持原报告如实声明，scan_leaks 复扫为 0 issues。


本次只新增纯 Java 离线模型和夹具，未接生产界面、下载器或归档写入器。仅静态核对，未编译、未执行测试，待主对话持串行锁用项目虚拟环境运行 `android/tests/check_comic_volume.py`。脚本要求 JDK 21，编译和运行分别限时 60 秒、20 秒，堆上限均为 256 MiB。下表证据指向待跑断言，不代表运行结果。

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S16-1 多版本与语言 | 模拟 167 话逆序目录，另用 12、12.0、12.5、多组、多语言和外部托管夹具，切筛选再勾选 | 预期逐位匹配 ID，同话默认只选一个，外部及跨书 ID 返回原因。已写断言，未跑 | 开发中 | `android/tests/ComicVolumeChecks.java` catalogue | 未取证 | 主对话串行复跑，另核对真实 167 话目录与提交回执 |
| S16-2 本地导入与导出规划 | 混合扩展名、隐藏文件、子目录及重复路径，另用 10 章各 2 页规划三种格式 | 预期自然页序、逐话独立归档、合卷 20 页且目录逐项对应，首尾页不随方向变化。已写断言，未跑 | 开发中 | `android/tests/ComicVolumeChecks.java` imports、archives、main | 未取证 | 主对话串行复跑，尚未写出成品 |
| S16-2 真机阅读器 | 用 10 章样本实际导出并打开逐话 CBZ、EPUB 和合卷 EPUB | 预期目录跳转正确、左右翻页可逆、尾页可达。真机未做 | 开发中 | `docs/plans/android-alignment/S16.md` S16-2，暂无实测证据 | 未取证 | 待实际写档并用阅读器逐项核对 |
| S16-3 缺章与页数提示 | 1、2、4、6 加 12.5 番外，另测外部端点、零页和空目录 | 预期缺 3、5，不可用项独列，页数不足有提示。已写断言，未跑 | 开发中 | `android/tests/ComicVolumeChecks.java` gaps、imports | 未取证 | 主对话串行复跑，页面完整性另测 |
| S16-3 真机整书下载 | 授权小书中断、恢复、补下并检查旧重试任务 | 预期缺页不报完整，已完成章不改动，旧任务保留。真机未做 | 开发中 | `docs/plans/android-alignment/S16.md` S16-3，暂无实测证据 | 未取证 | 待授权样本和真机恢复验证 |

## 接口约定

- `android/src/app/link/mobile/ComicVolumePlan.java` 的 `select` 把空卷归为 0，用 BigDecimal 去尾零。zh、zh-CN、zh-Hans 归为 zh-Hans，繁体另列。按卷话、偏好语言、组偏好、组名字典序和 ID 选默认版本。相同 ID 重复行计入 duplicateRows，不同 ID 的同语言同话备选计入 alternateVersions。显式 ID 列表为空即清空，null 才自动选择，筛选只影响可见候选。
- `detectMissing` 按书、卷、语言分开，只检查已观察到的整数端点之间，不推断首尾之外的缺章。单组整数跨度超过 100 万时拒绝展开。目录零页视为不可用，本地导入有图片但预期为 0 时提示预期未知。
- `plan` 接收已选本地章节，原始标题和来源目录仅保留为元数据。TOC 的 href 从归档根目录起算，供 nav 和 NCX 共用。阅读位置始终对应原图索引，RTL 仅反转翻页手势。
- 页数相等不能证明内容完整。逐页身份、长度、哈希及缺页补下仍由 `ComicIntegrityPlan` 负责，参见[完整性模型交接](ANDROID-ALIGN-S16-20261227.md)。
