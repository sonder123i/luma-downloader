# Android 对标补齐（第三批：流量保护与工程韧性）· 2026-12-26

对照上游 Link Downloader 2.9.7（提交 `19d30db`）`NetGuard.kt`、`CrashLog.kt`、`publishPending` 等模块落地剩余差距。**未提交、未推送，未动 `dist`、正式签名与 `lint-baseline.xml`。**

## 落地内容

| 模块 | 实现 |
| --- | --- |
| 纯策略 `NetPolicy` | 纯 Java，不依赖 Android：三档模式 `continue`（默认，保持旧行为不打扰）、`ask`（移动数据/计费网络询问）、`wifi`（仅免费 Wi-Fi）。网络分类：优先看 `NOT_METERED`/`TEMPORARILY_NOT_METERED`；VPN 按底层传输判断（走 Wi-Fi/以太网即免费，即使 VPN 自身 `isActiveNetworkMetered=true`）；普通 Wi-Fi 未声明 `NOT_METERED` 时看 `isActiveNetworkMetered()` 区分计费热点，绝不把家用 Wi-Fi 误判为计费网。会话内「本次允许流量」在回到免费网络满 60 秒后自动失效。 |
| `NetGuard` 监听器 | 注册默认网络回调监听能力变化；`WeakReference<Context>` 避免静态单例持有 Activity（Lint `StaticFieldLeak` 检查通过）。`blocks(taskWifiOnly)`：仅 Wi-Fi 仍严格要求免费 Wi-Fi/以太网（计费热点不算 Wi-Fi）；非仅 Wi-Fi 任务按全局三档策略判定。支持按任务豁免 `exemptTask`（用户手动点继续该任务即视为本次允许该任务走流量），持久化在 `linkNetGuard` 私有偏好。 |
| 视频队列接入 | `TransferService` 的 `waitForNetwork` 接入 `NetGuard`：流量保护拦截时不删队列、不丢弃 `pending`、暂停 CPU 唤醒锁（沿用 120s 重连宽限释放规则），显示「流量保护暂停中…」，最长保留 15 分钟；连回免费 Wi-Fi、切到 `continue` 或用户点继续（自动 `exemptTask`）后 750ms 轮询自动接续。`NetGuard` 触发拦截时通过 listener 主动断开正在受限网络下载的 socket，使其立刻进入 `waitForNetwork`，而不是继续偷跑流量。 |
| 通用文件队列接入 | `GeneralDownloadManager` 的 `wifiAllowed` / `open` 接入 `NetGuard`：仅 Wi-Fi 与全局非 `continue` 模式都把连接绑定到默认网络；`GeneralFileTransfer` 在流循环中每 300ms 检查一次 `wifiAllowed()`，一旦策略切到限制模式立即 `sync` 保存断点并返回 `waiting`（让出网络名额，15 分钟恢复窗口自动重排）。 |
| 操作入口 | 顶部「关于」底部弹窗新增「流量保护」卡片：三档按钮（照常下载 / 移动数据时询问 / 仅免费 Wi-Fi）+ 当前网络状态文案 + 计费网络下显示「本次允许使用移动数据下载」按钮。 |
| 脱敏崩溃日志 `CrashLog` + `LumaApplication` | 新增 `Application`（Manifest `android:name=".LumaApplication"`），进程由 Activity 或服务冷启动都会安装 `CrashLog` 并挂载 `NetGuard`。崩溃写入 `files/crash.log`（原子覆盖，仅保留最近一次）：只写时间、异常类名（严格字符白名单）、分类标签（OOM/SSL/IO/DB/JSON 等）和合法类名+方法名+行号；**不写**异常 message、URL、查询参数、Cookie、令牌或线程名。 |
| 跨任务空间预留 `SpaceBudget` | 按 `FileStore` 标识存储卷，记录各 key 尚未落盘的剩余字节预留；跨任务（视频网络任务、合并峰值 `primary+audio`、导出到 Download 卷、通用文件下载与导出）在 `checkSpace`/`acquire` 时统一核算「其他任务未写预留 + 本次剩余量 + 5%/16MB 余量」，不足抛 `LowSpaceException`；任务结束/退出释放预留。SAF 文档导出空间检查改为对 Download 目标卷而非内部暂存卷检查。 |
| 发布失败即清理 pending | `Publication.create` 写入 MediaStore 过程抛 `IOException`/`RuntimeException` 时，先 `inspect` 确认该行仍是本次 pending marker 行，立即 `discardOwnPending` 删除，再抛出原异常（只删 pending，绝不动非 pending 行；异常时不确定则交给既有 `recover`）。 |
| 会话内失败直链重试 | 视频任务失败非服务 abort 时保留内存 `pending` Intent（`queue` entry 已释放），任务卡 `phase=INTERRUPTED && hasPending` → `canResume=true`，一键点「继续下载」即可重试；进程退出后内存凭据自然消失，不落明文 URL。 |

## 验证

### 离线（全部串行 + 外层超时）

- 新增 `android/tests/check_net_and_budget.py`：`NetAndBudgetChecks` **32 项**全部通过（覆盖 VPN-over-Wi-Fi、计费热点、会话同意与 60s 遗忘、只自动恢复 net-held 不动用户暂停、SpaceBudget 跨任务超额拒绝与释放归还、CrashLog 不含 URL/Token/Cookie 且原子覆盖无 `.tmp` 残留）。
  - 测试过程中抓到并修复一处真实策略 bug：初版 `NetPolicy.metered` 把未声明 `NOT_METERED` 的普通 Wi-Fi 一律返回计费；现已改为看 `systemMetered`。
  - `SpaceBudget` 初版用目录路径当根导致同卷不同子目录分开记账；已改为按 `FileStore` 记账。
- `check_publication.py`（17 场景 + 扩展断言）、`check_general_download.py`（49+回环）、`check_general_manager.py`（含新补 `NetGuard`/`SpaceBudget` 替身桩）、`check_recovery.py`（60 项）、`run_jvm.py --suite a09`（254 断言）全部通过。
- `assembleDebug lintDebug`：BUILD SUCCESSFUL，Lint **1 提示、13 基线、0 错误/警告**（`NetGuard` 单例 Context 引用按 `WeakReference` 修复）。

### 真机 realme X7 5G（Android 12）

- 最终 Debug APK SHA-256：`ffe070a1fa981d57450924b023606c595fe4a05026630d62a56460edcf31651a`，覆盖安装后手机 `base.apk` 哈希一致。
- `LumaApplication` 启动正常，`NetGuard` 识别当前网络为「当前：免费网络」；「关于」弹窗三档按钮单行显示无折行。
- 切到 `ask` 模式后提交公开 `robots.txt` 通用下载任务，任务完成（免费 Wi-Fi 未被误拦截）。随后把流量保护模式还原为默认 `continue`，关闭弹窗回到应用首页。
- 收工核对：Wi-Fi、移动数据开启；通用下载并发 3、限速不限、仅 Wi-Fi 关闭；无前台服务运行；`files/crash.log` 不存在（无崩溃发生）。

## 尚未实测 / 剩余差距

1. 真机移动数据网络下触发流量保护暂停→恢复：本轮未切换手机移动网络（避免断无线 ADB），仅离线覆盖三档判定与传输层等待/让名额逻辑。
2. 上游 `AppUpdate`（应用内下载 APK、SHA-256 校验、FileProvider 唤起安装）未实现（受正式签名与升级流程未验证约束，按规则不作为本轮冒进项）。
3. `rememberSealed` 默认仍为关闭（隐私取舍）；进程重启后未加密的失败直链仍走「重新导入同一链接」，未改成默认自动加密记忆。
4. HLS 原型仍未接入 `TransferService`；桌面 #162 继续等用户截图。
