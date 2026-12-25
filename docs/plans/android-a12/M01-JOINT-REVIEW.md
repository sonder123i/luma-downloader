# M01 独立联合复核（A12 阶段复核）

复核日期：2026-12-24 · 仓库 `E:\link` · HEAD `7349831460df991b769a8d0bcbab0643299b51ed`

**结论：M01 离线通过，无需返工。** 本复核独立重跑双端 77 例、覆盖审计与 8 组反证实验，结果与原 [M01 复核](../multi-engine/M01-REVIEW.md) 一致；仅证明合成契约模型在 Windows Python 3.12 与纯 JVM（JDK 21）逐字段一致，不代表真实下载器接入、真机、网络或落盘已验证。未写 `M01-REWORK.md`。

## 1. 写集与输入核对

- 开工现场未做任何重置/清理/暂存/提交/推送；工作树含大量历史未提交与未跟踪文件，均归属未证实，不计入 M01 写集。
- 原报告列出的 6 个新增文件 + 2 个更新文件均存在，抽查摘要与报告一致：
  - `tests/fixtures/contracts/comic-plan-v1.json` SHA-256 `f2a2ab4cc8374a366b9055ef1ffcb6b8d64cda7e664eda285d4d545160488baf`（与报告一致）
  - `tests/fixtures/contracts/comic-plan-v1.md` `e5d779e6…e4c6`
  - `tests/test_comic_plan_contract.py` `8ac11381…1856`
  - `android/tests/check_comic_plan_contract.py` `9b8d1223…34c8`
  - `android/tests/ComicPlanContract.java` `4fc69a7b…2b29`
  - `docs/plans/engineering-audit/windows-test-inventory.json` `45f9a128…aae6`
  - `docs/plans/multi-engine/M01-REVIEW.md` `20a6f406…7045`
  - `docs/NEXT.md` `9d6da5fe…d987`（复核结束时由本轮更新一次）
- 原测试未被削弱：Python `REQUIRED_COVERAGE` 与 JVM 驱动各自硬编码 17 个必测编号，独立于样本；比较器严格校验 18 字段白名单、类型与顺序，无按 `caseId` 派发或预排序/预过滤。
- 隐藏依赖：两端运行期只读仓库夹具与各自源码；`LUMA_COMIC_PLAN_FIXTURE` 仅允许仓库 `.tmp` 内副本，原件始终参与 SHA-256 校验。测试未导入 `.tmp/m01` 生成器，`.tmp/m01/20261224-m01/` 仅存原作者生成器与快照，本轮未改。
- 清单：`scripts/windows_test_inventory.py --check` 返回 `modules=207 ci=31 release=16 neither=175`，与 M01 记录一致；仅登记，未接入 CI。

## 2. 命令与实算统计（本轮独立复跑）

| 命令（仓库根，`.venv\Scripts\python.exe -B`） | 退出码 | 用时 | 实际计数 |
| --- | --- | --- | --- |
| `-m unittest tests.test_comic_plan_contract` | 0 | 0.39 s | Ran 12 tests OK；`cases=77 model_real=77 input_validation=22 mutation_checks=87 total_checks=77 skipped=0` |
| `android/tests/check_comic_plan_contract.py` | 0 | 2.75 s | `cases=77 java_cases=77 tamper_negatives=4 stale_injection=1 output_injections=9 validation_negatives=17 jdk_major=21` |
| `scripts/windows_test_inventory.py --check` | 0 | 0.14 s | `modules=207 ci=31 release=16 neither=175` |

- 样本：v1 `comic-plan-v1`，77 例（`accept` 39 / `reject` 38），SHA-256 同上；两端读取同一字节输入。
- 区分：unittest 12 个方法不等于样本数；Python 模型实算 77、输入校验负例 22、防错检查 87；JVM 真正算过的业务例 77，驱动负例为 4 项篡改 + 1 项过期 attempt + 9 项输出/进程注入 + 17 项容器校验，均非业务样本。
- 环境：Python 3.12.16；子进程 JDK 21.0.12.1（`jdk_major=21`），`java`/`javac` 同源。

## 3. 覆盖核对（程序提取 + 人工抽查）

程序从夹具提取覆盖分布：`C01×4, C01-Z×2, C02×5, C02-B×4, C03×3, C04×7, C04-C×5, C04-Z×3, C05×2, C06×7, C07×3, C07-B×1, C08×6, C09×7, C10×7, C11×5, C12×6`；C01–C12 与五组子例（C01-Z、C02-B、C04-C、C04-Z、C07-B）全部存在，无遗漏。抽查实际断言与事件：

- C01-Z 组内反转与默认顺序、C02-B 字符串 ID `"2"` 优先于整数 order 2、C04-C 4001 条只取 4000 与伪匹配不取图、C04-Z 高清空项与过滤后 `manifest_only` 区分，均在夹具中为独立子例。
- C05 160 页保留两张同摘要空白页；C06 只重取第 8 页；C07-B 换章不复用旧页；C08 同源峰值 1、退避、旧 attempt 不写入；C09 取消重试旧完成与重开幂等；C10 重名/保留名/组合字符；C11 Windows 已改名与 Android 清 pending 只补索引；C12 预检与哨兵。
- 哨兵：夹具含 `SENTINEL-COMIC-CRED-9f3a` 假凭据；Python 测试断言其不进入结果、stdout/stderr 与错误；JVM 驱动校验错误文本不含哨兵或 `https://`。
- 类型与前导零：字符串 `"2"` 与整数 order 2 已区分；额外临时变体把 C02-B 章节 ID 改为 `"02"`（期望同步为 `main/02`），两端均 77/77 通过，说明前导零未被归一化。**非阻塞观察**：正式夹具无独立前导零子例，建议 M02 接生产代码时补一条锁定。

## 4. 独立反证实验（全新 `.tmp/a12/20261224-m01r/`，原件未改）

每个变体单独改一个变量，经 `LUMA_COMIC_PLAN_FIXTURE` 指向临时副本，分别运行两端正式入口：

| 变体 | Python 退出/拒绝位置 | JVM 退出/拒绝位置 | 结论 |
| --- | --- | --- | --- |
| v1 `C02-B-exact-id` 期望 `publishCount` 1→0（结构合法） | 1 / `case=C02-B-exact-id ... field=publishCount error=mismatch` | 1 / `field=publishCount error=mismatch` | 真算后结果不符，非加载/摘要失败 |
| v2 返回章 ID `"2"`→`"A"`，期望不变 | 1 / `field=decision error=mismatch` | 1 / `field=decision error=mismatch` | 决策真实变化 |
| v3 `C04-complete-12` 删中间页 `p06` | 1 / `field=decision error=mismatch` | 1 / `field=decision error=mismatch` | 决策真实变化 |
| v4 `C08-stale-attempt-ignored` 正常结束 attempt 2→1 | 1 / `field=staleIgnored error=mismatch` | 1 / `field=staleIgnored error=mismatch` | 旧代次回调不再被接受 |
| v4c 成功例追加重复 `complete` | 0 / 77 通过 | 0 / 77 通过 | 重复完成不新增发布 |
| v5 新合成章 ID `K-91a`（输入+期望同步） | 0 / 77 通过 | 0 / 77 通过 | 非只认固定样本 |
| v5b 新合成错返 ID `K-91b` | 1 / `field=decision error=mismatch` | 1 / `field=decision error=mismatch` | 新 ID 同样触发身份拒绝 |
| v6 删除覆盖组 `C02-B` 全部 4 例 | 1 / `Lists differ: ['C02-B'] != []` | 1 / `field=coverage error=missing_case` | 覆盖索引独立检出 |
| v7 复制 `caseId` | 1 / `field=caseId error=duplicate_id` | 1 / `field=caseId error=duplicate_id` | 坏夹具被拒 |

- JVM 驱动内建 9 项输出注入（缺输出、重复 tag、多出 tag、截断帧、尾随垃圾、非法 UTF-8、缺主类、进程非零、缺入口类）在本轮正式运行中全部非零拒绝，已计入 `output_injections=9`。
- 恢复原件后再次复跑两端均 77/77 通过，原件 SHA-256 未变。

## 5. 观察项与未验范围

- **非阻塞观察**：`android/tests/check_comic_plan_contract.py:33` 把临时基目录写死为 `.tmp/m01/20261224-m01/jvm`（原作者运行目录）；每次运行创建 `run-*` 并在 `finally` 删除，运行后目录为空，无残留。建议后续改为按运行标识/系统临时目录，不构成本轮返工。
- **未验**：真实下载器接入、网络/漫画源/账号授权、图片解码与字节、落盘/符号链接/空间不足、真实崩溃窗口、Android 真机与 MediaStore、性能、安装包与 CI 注册。M01 仅“模型离线通过”。
- **范围外**：并行出现的 `docs/plans/ANDROID-A12-START.md`、`AGENTS.md` 改动与 M01 无关，本轮未触碰。

## 6. 返工判定

A 夹具、B Python、C JVM、D 清单与交接均未发现实质缺陷，无需返工提示词。M01 收口；按任务书转入 Android A12，见 [A12 报告](A12-REPORT.md)。
