# M3 RC2 新对话交接

从 [当前状态](../NEXT.md) 进入。项目位于 E:\link。当前处于内部体验验收，M3 尚未签收。暂停扩展功能，优先处理用户反馈。遵守 [开发规则](../DEVELOPMENT-RULES.md)，复用已有证据，只对修复项回归。

## 从这里继续

1. **先核对 Android 底栏残影。** 用户反馈偶尔有背景画面残留感。GlasmioPreviewApp.kt 已在玻璃采样层内加入渐变。初包设置页滚动后静态截图见 build/m3-rc2/nav.png，未见透字。修复包还需观察浅色和深色、首页与队列快速切换、滚动收起再展开。分别记录切换中与动画结束后的现象，区分透字和上一页残留。确认底栏图标清晰、末行可滚到无遮挡处。若能复现，保留仅含测试应用的脱敏证据，定向修复。
2. **补资源库边界。** 在独立干净索引验证首次同步和再次同步。两个同名同大小、内容不同的样本应各保留一条，移出其中一条不影响另一条或磁盘文件。不要清空当前手机数据或自动合并历史重复项。再按[集中操作验收表](../plans/LUMA-MILESTONES.md)补 320 dp、1.3 倍字体、真实媒体和附件等缺口。
3. **双端 Q5。** 复用 build/m3-rc1/Q5.csv 的空白模板，另存到 RC2 目录，按实际包标注版本。每端至少 5 名未参与开发者，经同意独立完成首次下载并找到文件、指定分集下载、中断恢复。每项至少 4/5 无提示完成，错下和不可逆误操作均为零。自动化和开发走查不得代填。诊断与支持退出条件见[质量计划](../plans/LUMA-QUALITY.md)。M1、M2 遗留风险继续留在发布前补验。

## 复用的候选包

- 最终清单 build/m3-rc2/SHA256SUMS.txt。Android 使用 build/m3-rc2/android/outputs/apk/dev/link-mobile-dev.apk，摘要前缀 a71663ef07be，独立包 app.link.mobile.m3verify，0.1.0-beta.3（14），中文「微光下载器」，英文「Luma」。realme Android 12 已升级并核对摘要。不要安装 first-pass 初包或覆盖正式版。保留两份 8 MiB 合成样本和独立探针。旧临时脚本含旧包摘要，使用前检查目标。
- Windows 复用 build/m3-rc1/windows/LumaDownloader-0.2.0-win64-portable.zip，摘要前缀 0947ba898ec6。未重新打包。两个候选均未作为正式发布交付。

## 已有证据与限制

- Android RC1 真机断流续传、进程主动退出恢复、仅移出列表后逐字节核对、隐藏选择和「只留当前」通过。未模拟真实系统低内存回收。
- TransferQueue.java、TransferService.java、LinkViewModel.kt 在清理时核对持久化代次和队列代次，防止自动恢复后旧确认生效。QueueChecks 123 项及 WorkbenchNavigationChecks 离线通过，未在真机强制造出竞态。Windows 已补测换行撤销确认和混合清理。
- SmartLibraryAndroidBridge.kt 已处理 external 与 external_primary 两种地址及反向导入。初包从两条新增两条，修复后同一组旧记录连续同步两次均新增 0、总数 2。M3LibraryChecks 已通过。
- 工作区审计有既存根目录 tmpwebapp-node-modulesprepare.log 告警，未删除。保留未提交改动、验收数据与配置。重型任务串行，有硬超时，按需构建。

## 可直接发送给新对话

建议难度 ★★★★☆，GPT-6 High，涉及真机渲染和数据保护。请先读 AGENTS.md、docs/NEXT.md、docs/DEVELOPMENT-RULES.md 和 docs/history/M3-RC2-HANDOFF.md，继续 M3 RC2。先核对手机导航栏切页和深色模式下的残留感，再补资源库干净索引及同名同大小边界，推进双端 Q5。发现问题直接修复并定向回归，复用现有候选包，避免重复测试和打包，明确区分实测、模拟与未验项。
