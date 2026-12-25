# A18 结果 · 首版发布前独立复核（暂缓，证据不足）

2026-12-24 · 仅本地复核与建议，未提交、推送、签名、上传、发消息、复制到 dist 或发布。

## 结论

**暂缓，证据不足**（同时标记“正式候选缺失”）。当前只有独立测试 ID 的 Debug 包，不能作为首版发行候选；设备主流程、同签升级、正式签名与分发材料未备。无证据表明需要立即返工的产品级数据损坏/泄漏（A15 取消误写状态已修但未设备复验）；不建议在补齐 P0 证据前放行任何公开或内测分发。

## 候选身份核对

- 输入：当前工作树 58 个白名单文件与 A15 快照逐文件 SHA-256 一致（0 不一致）；输入清单 SHA-256 `cda97bb2b863a3dec8c345aa0fc794fc79d9d1f5c2119b503718272289067fa5`。
- APK：`build/android-next/A15/20261224-a15/build/a11/Link-A11-android.apk`，63,938,941 B，SHA-256 `a75515bfbe204fad7bc0738bf0b7d62284b201d21644ab4eedd41fab4fca0228`。
- 包名/版本/变体：`app.link.mobile.a12audit`，versionCode 11 / `0.11.0-a11`，Debug（`application-debuggable`），compileSdk 37 / minSdk 29 / targetSdk 35；单签名者 Debug 证书 `8c9134135dc676c9bab18f87c019b22e3a91040203ef19749b2fb413c4669357`；`zipalign -c 4` exit 0。
- 差异：当前无 `app.link.mobile` 的 Release/Dev 正式候选包；A15 相比 A12B 唯一产品写集为 `LinkViewModel.kt` 的取消异常处理。

## 合并复核（A12 原编号 + 本阶段增量）

- 程序核对 `A12-CHECKS.csv`：40 行、40 唯一 ID、与矩阵 40 条无漏项/无多项/无重复；状态 34 BLOCKED / 4 PARTIAL / 2 FUTURE；证据级别 15 NONE / 19 OFFLINE_JVM / 4 HISTORICAL_INJECTED_EMULATOR / 2 FUTURE。
- 4 条 PARTIAL 为 A11-012/031/032/033（历史注入模拟器，均非当前候选/非真机）；2 条 FUTURE 为 A11-013/014（多选/筛选保留未实现）；其余设备条目仍被 B01/B02 等阻塞。A12B 解决 B03 构建，但不改变上述设备行状态。
- 本轮独立抽查：`check_publication.py` exit 0（17 场景 + A13 索引持续失败补测）；`check_recovery.py` exit 0（60 项）；`check_share_routing_contract.py` exit 0（15 cases/30 java cases）；`run_jvm.py --suite all` exit 0（parser/a09/range 3 PASS，10.94s）；A15 隔离构建+Lint exit 0、A16 `test_build_policy.py` 7 tests OK、`runtime_notices.py --check` modules=106 missing=0、A14 Media/Pan 模拟 39+20 项通过。
- 历史/离线边界：MediaChecks 39 项不含设备 JoinTracks；历史合成样片 `checked.mp4` 桌面 FFmpeg 对比通过、旧截断输出失败；不能替代当前 APK 设备合并、真实站点/账号/播放或锁屏证据。A12 CSV 环境列“SDK 未配置”为历史，构建已由 A12B 解决。

## 风险与阻塞（按优先级）

1. **正式候选缺失**：无 Release 变体/正式签名包，现有 Debug + 独立测试 ID 不能发布；正式身份保管、备份与更新路径未确认。
2. **设备主流程未验**：分享→确认→零入队取消→重复确认→入队→锁屏→暂停/恢复→打开→冷启动历史；以及断点偏移/摘要、强停重开、同名/不可读、仅 Wi-Fi 与授权失效均缺当前候选设备证据（B01/B02）。A15 取消修复与 B 站选 P 交互未设备复验。
3. **升级未验（006–008）**：无同应用 ID、同证书、版本递增的两份可安装包；异签拒绝与旧数据保留未测。
4. **分发材料缺口**：缺 Android 用户安装说明、应用内版本展示/隐私与权限用途说明；`RUNTIME-NOTICES.md` 仅为 POM 许可名称，缺最终 APK 许可证正文/NOTICE；远端 CI 未验。
5. **覆盖缺口**：036/037 缺 >60 分钟双轨样片/截断反例的当前端证据；真实来源与真实播放未验；FUTURE 能力不在本次发布承诺。

## 最短补证步骤

1. 负责人确认正式签名身份、可恢复备份与发布渠道；在受控环境产出 `app.link.mobile` Release 候选（本卡未授权、未执行），核对版本/证书/哈希。
2. 授权可丢弃 API 30/35 模拟器与 B02 合成 HTTPS 夹具，安装当前测试包或正式候选，执行 A17 第 1–3 项并保存偏移/摘要/任务数/确认次数；优先入口零入队与重复提交、暂停恢复与锁屏、强停重开。
3. 补 A15 取消后的 UI 行为复验及 B 站选 P 过期/重排/缺集人工恢复；按需要补 036/037 长样片或由负责人明确缩小承诺。
4. 补 Android 用户安装/隐私/权限/版本/许可正文与 NOTICE，确认官网/GitHub 分发材料与回退说明；再考虑授权远端 CI。
5. 上述完成后再按同候选更新 A18；“官网/GitHub 分发”与“正式签名升级”在证据齐前不得宣称可用。

## 回退与文件

- 写集：仅本报告及 `docs/NEXT.md` 短句；候选/历史证据与所有未提交成果保留，未触碰 dist/正式签名/远端。
