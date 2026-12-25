# Android A12 验收报告（TASK-012 首轮）

日期：2026-12-24 · 仓库 `E:\link` · HEAD `7349831460df991b769a8d0bcbab0643299b51ed` · 仅本地验收，未推送、未发布、未安装 APK

**结论：A12 环境筛选与离线验收通过，真机/模拟器验收受阻，不能判定正式可发布。** 本轮未获设备操作授权，未构建 APK、未安装、未操作任何设备；完成 M01 独立复核（[M01-JOINT-REVIEW.md](M01-JOINT-REVIEW.md)，离线通过、无需返工）、Android 本地离线复跑、三动作源码盘点与 40 条用例证据分级（[A12-CHECKS.csv](A12-CHECKS.csv)）。**真机未验证。**

## 1. 结论与范围

| 项 | 本轮结果 |
| --- | --- |
| M01 独立联合复核 | 离线通过，无实质缺陷，未写返工单 |
| 环境 doctor / dry-run | 只读探测通过；仅证明 JVM 检查可执行，不计验收通过 |
| Android 本地离线检查 | publication 17 场景、recovery 60 项、JVM all 3/3 套件全部退出 0 |
| 用例覆盖 | 40 个 ID 唯一无遗漏；BLOCKED 34、PARTIAL（仅历史注入模拟器）4、FUTURE 2 |
| 设备/真机 | 未探测、未操作；无明确授权设备与隔离测试包，跳过安装、构建与长测 |
| 缺陷 | 本轮未确认新的产品缺陷；源码盘点风险见第 3 节，未做设备复现 |
| 发布判断 | **不可判正式可发布**；缺真机、锁屏、FGS 时限、升级、SAF、布局等设备证据 |

写集仅 `docs/plans/android-a12/` 下 `M01-JOINT-REVIEW.md`、`A12-CHECKS.csv`、`A12-REPORT.md`，及收尾一次 `docs/NEXT.md` 短句更新；临时实验仅在 `.tmp/a12/20261224-m01r/`。未改业务源码、测试、夹具、清单、构建包、签名或他人 `.tmp`。

## 2. 本轮本地验收

解释器 `.venv\Scripts\python.exe -B`（Python 3.12.16）；子进程 JDK 21.0.12.1（PATH），`JAVA_HOME` 为 JDK 17。

| 命令 | 退出码 | 用时 | 实际结果 |
| --- | --- | --- | --- |
| `android/tests/run_jvm.py --doctor` | 0 | — | JVM 可执行；JDK 17/21 不一致提示；Android SDK 未配置；设备未探测 |
| `android/tests/run_jvm.py --suite all --dry-run` | 0 | — | 计划 parser → a09 → range 三套件；不计通过 |
| `android/tests/check_publication.py` | 0 | 1.57 s | `PASS 17 publication scenarios + invalid journal, card, receipt` |
| `android/tests/check_recovery.py` | 0 | 16.52 s | `PASS 60 recovery checks` |
| `android/tests/run_jvm.py --suite all` | 0 | 18.69 s | parser PASS 2.39 s、a09 PASS 7.85 s（6 组/参考 237 断言）、range PASS 6.91 s（14 场景）；3 PASS / 0 FAIL / 0 BLOCKED |

说明：publication 仅覆盖 `Publication` 状态机与模拟 Store；recovery 覆盖 `RecoveryPlan`/`TaskIndex`/`TaskSnapshot`/`TransferQueue`/`DirectBatch`/`ShareParser` 纯 JVM 规则；range 覆盖 `RangeFile` 的 206/416/ETag/Content-Range 拒绝拼接（含 127.0.0.1 回环夹具）。三者均不代表真实 MediaStore、真实网络、真实设备或真实磁盘故障。未发现需要额外补跑分享路由或门禁自测的源码/清单变化。

## 3. 源码盘点（三个动作）

| 动作 | 入口与关键条件 | 当前证据 | 风险 / 下一条验证 |
| --- | --- | --- | --- |
| 分享与重复确认 | `AndroidManifest.xml:17-21` 只接收 `ACTION_SEND text/plain`；`MainActivity.kt:162-173` 转 `handleIncomingShareText`（截断 16384）；`LinkViewModel.kt:305-310` 切到新建页并仅 `identify` 预览，不自动入队；批量需 `confirmBatchQueue`（`:505`）；入队前 `blockStateBlocking`（`:1464-1485`）按身份哈希查旧 DownloadManager、队列/暂停、`reconcile` 的 SAVED/CHECK，重复时提示并跳任务页 | 纯 JVM 覆盖 `ShareParser`、`RecoveryPlan`、`DirectBatch`；设备分享/重复提交未执行（009–011 BLOCKED） | 风险：分享冷/热启动、重复提交与确认弹窗仅静态推断。下一条：授权 API 30 模拟器 + 隔离夹具包复验 009–011 |
| 暂停、续传与来源恢复限制 | `TransferService.java:74-81` pause 使 token 失效并断 socket；`:234-276` `accept/begin` 单写者；`:101-111` reconcile 由 `queue.hasWriter/active` 保护；`RangeFile.java:149-163` 校验 checkpoint 前缀，`:173-214` Range+If-Range 仅在同强 ETag/Content-Range/长度时续接，否则重下；`LinkViewModel.kt:1133-1184` 仅 BILI 可按 BV/cid/画质重取，DOCUMENT 需重新选文件，PAN/SHARE/DIRECT 无 pending 时要求重新导入；`:1186-1260` 加密直链恢复校验哈希与 sealed 未变 | recovery 60 项 + range 14 场景离线通过；设备暂停/强停/断网/切网/FGS 未执行（016–028、038 BLOCKED） | 风险：真实锁屏/后台时限/系统回收与 SAF 撤销未验。下一条：授权真机 030，API 35 模拟器 027/028 需专门环境与长样本 |
| 中断对账与重复发布 | `TransferService.java:455-513` 先写 receipt，`Publication.create` 写 journal → insert(IS_PENDING=1) → 写入+摘要 → `finish`；`Publication.java:128-141` publish 后校验索引并清理，`:147-168` recover 对未完成且 URI/标记不确定返回 CHECK；`MediaPublication.java:77-95` inspect 校验 owner/路径/显示名/pending/大小，`:114-124` 索引拒绝不同 URI 覆盖；`LinkViewModel.kt:1035-1050` CHECK 任务只显示待核对；`:1464-1485` 重复入队阻断 | publication 17 场景 + 历史注入模拟器 031/032/033（IS_PENDING 强停、索引 commit 失败、权限异常） | 风险：历史证据来自注入测试包 app.link.mobile.audit35，非 P-ORIG/真机；真实磁盘写满与系统回收未验。下一条：交付包/新注入包在授权设备复验 031–033 |

## 4. 环境与设备

- **本机环境**：`JAVA_HOME`=JDK 17，PATH=JDK 21（子进程选 21）；Gradle Wrapper 齐全（gradle-9.4.1 缓存存在）；**Android SDK 未配置**（`ANDROID_HOME`/`ANDROID_SDK_ROOT` 为空），无法构建/安装 APK。未修改任何环境变量。
- **设备**：无明确授权的真机或模拟器，未执行 `adb`/模拟器操作；按任务书跳过安装、构建和长测。
- **APK 身份**：本轮未生成 APK，未核对/安装任何包。历史记录仅作参考：交付开发包 `app.link.mobile` 0.11.0-a11 / versionCode 11（`android/a11/checks.json`）；历史注入测试包 `app.link.mobile.audit35` SHA-256 `176eda461ac57ba11ce8cc8f353454840c136de078347363b4b4da1a36c8bcaa`（开发签名，testOnly，无 INTERNET），详见 [ANDROID-DEVICE-REVIEW.md](../engineering-audit/ANDROID-DEVICE-REVIEW.md)。未拿旧 APK 或开发签名冒充正式版。
- **历史证据边界**：031/032/033 与 TASK-002 B 站合成恢复来自历史隔离注入模拟器，仅记为 PARTIAL，不替代 P-ORIG/真机验收。

## 5. 阻塞与下一步

统一阻塞编号见 `A12-CHECKS.csv`：B01 无授权设备、B02 无隔离夹具包/证书、B03 SDK 未配置、B04 缺升级/正式签名包、B05 缺 P-INJECT 交付包、B06 缺长时/大样本、B07 未来能力、B08 权限/存储/布局设备测量未准备。主要阻塞为 B01+B03，导致 34 条 BLOCKED；4 条 PARTIAL 仅历史注入模拟器；2 条 FUTURE。

**下一次最短设备步骤**（获授权后按序）：
1. 在隔离环境配置 Android SDK（或授权现有 SDK 路径），保持 `JAVA_HOME` 指向 JDK 21 构建 `--offline --variant Debug --app-id app.link.mobile.a12audit` 的独立测试包，记录本次 APK SHA-256、证书指纹、版本与包名。
2. 准备已登记隔离夹具包 `app.link.mobile.fixture` 与本地证书（或先用无网络权限的合成端点），仅用专用可丢弃 AVD（API 30 与 API 35）执行 002/003、009–011、015–026、029、034、038。
3. 用一台获授权的国内 ARM64 真机执行 005、030 的冷启动、热分享、重复提交、摘要可核对下载、锁屏与暂停恢复；有双版本同签候选后再排 006–008 升级。
4. 027/028 需专门缩短 FGS 超时环境与 >6h 样本；036/037 需 >60 分钟双轨样片与截断反例；039/040 在授权设备做大字体与 840dp 布局实测。

## 6. 下一轮提示词（可复制）

> 你接手微光下载器（`E:\link`）的 **Android A12 续验**。先读根 `AGENTS.md`、`docs/NEXT.md`、`docs/DEVELOPMENT-RULES.md`、`docs/plans/ANDROID-A12-START.md`、`docs/plans/android-a12/A12-REPORT.md` 与 `A12-CHECKS.csv`（只读，勿改）。保留本机全部未提交/未跟踪文件，不重置、清理、暂存、提交、推送、发布，不触碰正式签名或个人数据。M01 已独立复核离线通过，漫画线暂停，用户重新要求时才继续 M02。本轮优先补齐设备证据：先确认是否已有明确授权的隔离真机/模拟器和已登记测试包；无授权则只做只读环境核对并说明阻塞，不探测设备。若获授权：① 在独立副本构建 Debug 测试包（`--offline --variant Debug --app-id app.link.mobile.a12audit`，`JAVA_HOME` 指向 JDK 21），核对退出码、APK SHA-256、证书公开指纹、版本、包名，目标包已存在则停止安装并核对归属；② 用专用可丢弃 AVD（API 30/API 35）复验 A11-002/003、009–011、015–026、029、034、038；③ 用获授权国内 ARM64 真机复验 A11-005、030（冷启动、热分享、重复提交、摘要可核对下载、锁屏熄屏进度、暂停恢复、重开查重）；④ 031–033 用新注入包复验发布中断/权限异常，记录真实差异。只写 `docs/plans/android-a12/` 下本轮报告与更新后的 CSV（按新运行标识另存或追加段），收尾只更新一次 `docs/NEXT.md`（≤15 行）。验收：每条记录设备/系统/APK 身份/命令与退出码/实际值与未验项；锁屏需熄屏期间进度或服务端传输量，续传需偏移证据，不能只看成品摘要；不得把模拟器/注入结果写成真机通过。先失败用例：A11-009 分享后不自动入队、A11-011 重复提交仅一份、A11-030 锁屏传输、A11-032 重开不重下。回退边界：仅新增审计记录与脚本输出，不改产品代码；发现缺陷另开 A13 任务卡。收尾运行 `python -B scripts/scan_leaks.py`、`powershell -ExecutionPolicy Bypass -File scripts\workspace_audit.ps1`、`git diff --check`。

## 7. 证据索引

- [M01 独立联合复核](M01-JOINT-REVIEW.md) · [A12 用例矩阵](A12-CHECKS.csv)
- 历史：[A11 本地记录](../../../android/a11/checks.json) · [设备复核](../engineering-audit/ANDROID-DEVICE-REVIEW.md) · [A11 环境盘点](../engineering-audit/batch-1/a11-environment.md) · [R012 修订](../engineering-audit/batch-2/handoff-FIX-R012.md) · [TASK-012](../engineering-audit/18-TASK-CARDS.md)
- 构建与签名规则：[android/RELEASE.md](../../../android/RELEASE.md)
