# 发布自救入口与真机断点续传验收 · 2026-12-26

承接 [审查根因修复批次](ANDROID-REVIEW-FIX-20261226.md)。按用户确认的规划推进第一步收口：**增加保留断点的发布 CHECK 自救入口**，并做新 APK 装机与真机断网/恢复实测。**未 git commit、未推送、未改 `dist`、正式签名、`lint-baseline.xml` 或 `gradle.properties`；`rememberSealed`/`AppUpdate`/HLS 均未动。**

## 约束与实现

- **自救绝不用删任务目录粗暴替代**（已核实原 `discard` 在 `hasJournal` 时会走 `discardJournalLocked → deleteFolderAndForget` 把本地断点一起删光）：
  - `Publication.resetForRetry(folder, store)`（纯 Java 可离线测）只处理 `IS_PENDING=1` 的本任务行或 marker：`row` 非 pending 时直接返回 false 绝不动；`cancelPending` 后必须再次 `inspect` 确认行已消失或不再是 pending（防 provider 拒绝删除却清掉 journal 的 bug，测试专门用拒绝删除的 `StubbornStore` 抓到并修复了初版盲信 `recover()` 的问题），最后只删 `publication.v1` / `publication.tmp` 两个文件。**`primary`/`audio`/`joined.mp4`、`.checkpoint`、`.seg.meta`、任务 prefs 中的 `.generation`/`.plan`/`.sealed` 全部原样保留**，因此 `RecoveryPlan.current` 与重入队仍能衔接旧断点。
  - `TransferService.resetPublicationForRetry` 持有 `reconciling` 锁并检查队列非活跃/无 writer、无 `.file` 成品记录，清理内存 `pending` 与 `NetHold` 标记后把状态写为可继续提示。
  - UI：`TaskSnapshot` 新增显式 `canResetCheck` 字段（`checking` 卡片 `true`，`TaskSnapshot.recovery` 跳过该卡不再依赖字符串前缀，修文案更新后原 `recovery` 误装饰问题）；卡片新增「重置发布核对（保留断点）」按钮 + 独立确认弹窗（明确说明不动已保存文件），与「移除任务和临时文件」并列供用户选择。
- 新增 `PublicationChecks.resetCheckPreservesStaged` 测试：覆盖 provider 拒绝取消 pending 时拒绝删 journal（不破坏现场）、pending 取消后清理 journal 但 `primary` 与 `.checkpoint` 字节完整保留、非 pending 行永不删除、`canResetCheck` 卡片不被 `recovery()` 装饰。

## 离线回归与构建（串行 + 超时 + `-Xmx1024m` + `in-process` + `--no-daemon`）

- 11 个受影响离线检查脚本（`check_batch_and_mux`、`check_range`、`check_segmented`、`check_general_download`、`check_general_manager`、`check_publication`、`check_recovery`、`check_media_selection`、`check_net_and_budget`、`check_net_guard`、`check_lan_sync`）+ `run_jvm --suite a09`（257 断言）+ `test_run_jvm`（31 项）+ `unittest tests.test_lan_sync`（13 项）全部通过。
- `assembleDebug lintDebug --rerun-tasks`：BUILD SUCCESSFUL，Lint 1 hint / 13 基线 / 0 错误 / 0 警告。APK SHA-256 `763ea3da1c085b774bc442f07612a813b80a42be9b751d0b4fa1ff422c7171e5`。

## 真机验收（realme X7 5G，本次为 **USB ADB** 连接）

- 覆盖安装（保留数据）成功，手机 `base.apk` 与本地 APK SHA-256 完全一致（`763ea3da…`）。
- 经 UI「关于」弹窗切换流量保护模式并核对 SharedPreferences 同步（测完已还原 `continue`）。
- **真实断网断点续传**：通用文件限速 128 KiB/s 下提交两份公开 `Python-3.12.4.tgz`（27,211,305 B）；下载中途通过 USB 执行 `svc wifi disable` 断网，两份任务均在数秒内停止写字节（文件停在 966,656 B 与 1,227,423 B，5 秒后复查零增长），进入 `waiting`（离线保存断点而非判失败）；执行 `svc wifi enable` 恢复 Wi-Fi 后**无需任何手动点击自动恢复**，约 180s 后两份均 `completed`。
  - 两份成品 SHA-256 均精确等于 Python 官方公布的 `01b3c1c082196f3b33168d344a9c85fb07bfe0e7ecfe77fee4443420d1ce2ad9`，证明中断保存的 `.gen-meta` 断点字节数与文件精确一致、无拼接错位。
  - **边界说明**：本机 SIM 当前未建立移动数据承载（关 Wi-Fi 后 `mDataConnectionState=0`、`Active default network: none`），所以本次验证的是「运行中断网 → 精确存断点 → 免费网络恢复自动续传」，**未验证移动数据承载下的 NetGuard 计费拦截判定**（未强开/改 SIM 设置）。
- 收工核对：只删除了本次新建的两个测试任务目录与 MediaStore 行（id 154、155）及对应成品，原有 9 份 `.xz` 与 `robots` 文件完好；流量保护已还原 `continue`、并发 3、限速 0、仅 Wi-Fi 关闭；Wi-Fi 与移动数据总开关均恢复开启（1）；`force-stop` 冷重启后 UI 无残留测试任务、无运行中服务、无 `crash.log`；`/data/local/tmp` 下本轮临时文件已清理（`luma-*` 为用户/历史已有文件未动）。

## 后续独立批次的进入门禁（建议）

1. **`rememberSealed` 默认开启**：前置条件 = 本批代码 commit 冻结基线。验收需覆盖 Android Keystore 密钥加密存储（不落明文 URL 到日志/prefs）、进程重启后 B 站与直链一键恢复、Keystore 密钥失效（卸载重装/恢复备份）时优雅提示重新导入而不崩溃。不要与 UI 大改混批。
2. **API 34/35 `specialUse` 验证**：前置条件 = 可用 API 34/35 模拟器或真机。验收需在真实 `onTimeout`（`dataSync` 6h 已规避，确认不再收到 6h 超时）与前台服务启动被拒场景下验证 `specialUse` 声明与 `PROPERTY_SPECIAL_USE_FGS_SUBTYPE` 兼容，并检查分发渠道对 `specialUse` 的政策要求。
3. **`AppUpdate` 应用内更新**：前置条件 = 固定正式 keystore 与发布证书 SHA-256（当前 release 签名走环境变量，未完成正式签名闭环）。验收用「正式签名旧版 → 新版」覆盖升级 + 哈希篡改拒绝安装，不要在 debug 签名阶段先接更新器。
4. **HLS（`HlsMini` 接入队列）**：单独立项。范围至少含未加密 HLS 先行（EXT-X-KEY 加密另立阶段）、分片断点索引、任务级多 socket 取消/NetGuard 断流联动（复用 `untrack` 集合）与发布前完整性检查。
