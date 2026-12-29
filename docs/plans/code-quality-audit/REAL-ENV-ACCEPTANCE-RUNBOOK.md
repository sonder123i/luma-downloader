# 真实环境与候选版验收执行手册 · REAL-ENV-ACCEPTANCE-RUNBOOK

- 更新日期：2026-12-29
- 适用基线：阶段 1–6 代码质量治理本地原子提交 + 离线短板补齐（Android JVM 共享源码清单、Windows 换号代次隔离）
- 目标：补齐 [ACCEPTANCE-MATRIX.md](ACCEPTANCE-MATRIX.md) 与 [FINAL-REPORT.md](FINAL-REPORT.md) 中全部「未验证真实环境项」，作为判定是否具备 **85+ 候选版冻结与公开发行条件** 的唯一客观依据。

---

## 一、开工前资源与环境预检（必跑）

按 [DEVELOPMENT-RULES.md](../../DEVELOPMENT-RULES.md) 第 3.1 与 4.1 节执行，严禁并发重型构建：

```powershell
# 1. 磁盘与文档体检（打包前至少预留 4 GiB 增量）
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\workspace_audit.ps1 -DiskOnly -PlannedGiB 4

# 2. 检查空闲内存（FreeVirtualGiB 需 >= 6 GiB）与残留进程
$os = Get-CimInstance Win32_OperatingSystem
"FreePhysicalGiB={0:N2} FreeVirtualGiB={1:N2}" -f ($os.FreePhysicalMemory/1MB), ($os.FreeVirtualMemory/1MB)
Get-Process java,javaw,gradle* -ErrorAction SilentlyContinue | Select-Object Name,Id

# 3. 确认 Android 解析器原生输入完好（不联网、不改文件）
.\.venv\Scripts\python.exe -B android/engine/prepare.py build/android-0.1.0-beta.1/native-linux/luma-ndk-r2.aar --manifest android/native-runtime/manifest.json --check-only
```

---

## 二、Windows 候选安装包真实验收

### 2.1 构建非正式本地测试包（不使用正式更新签名）

```powershell
$env:SOURCE_DATE_EPOCH = '1767225600'
$py = '.\.venv\Scripts\python.exe'
& $py -B scripts/build_portable.py --include-next-ui --out build/portable
# 按实际生成版本号定位 zip 后生成本地安装器：
# & $py -B scripts/build_inno_setup.py --zip <portable.zip> --out-dir build/release --compression lzma2/max
```

### 2.2 必测清单（逐项勾选并留存脱敏日志/截图）

- [ ] **W01 / W02（断点与队列安全）**：在独立测试目录开启普通文件大文件下载 → 中途拔网/限速重连 → 确认续传后成品 SHA-256 一致；人为破坏测试 `tasks.json` 后重启 → 确认原文件未被覆盖为空、文件页禁用写入并提示原因。
- [ ] **W05 / W07 / W08（文件名、批量与隐私）**：手动改名后触发重试/重启确认不覆写手动名；批量粘贴 20+ 含查询参数链接确认预览脱敏、修改文本后旧预览立即失效、提交过程界面无明显卡顿。
- [ ] **W09（更新前跨队列保护）**：分别在存在活跃视频、网盘、普通文件、漫画任务时触发更新安装确认 → 确认全部被拦截提示；全部停止/完成后再启动本地安装器 → 确认正常退出且无进程残留。
- [ ] **W10 / D02（智能资源库与书架）**：新建书架记录并核对章节详情页仅有一个「补全缺失章节」入口；单章与混合勾选动作结果准确。
- [ ] **换号隔离（跨端 #11）**：使用测试账号在批量提交或打开确认弹窗后切换/登出账号 → 确认旧确认弹窗被标为失效、剩余未入队项停止提交且已入队任务不被删除。

---

## 三、Android 真机候选 APK 验收

### 3.1 构建独立包名调试 APK（不覆盖正式安装应用）

```powershell
$env:JAVA_HOME = 'C:\Program Files\Eclipse Adoptium\jdk-21.0.12.101-hotspot'
$env:ANDROID_HOME = 'E:\AndroidSdk'
$env:LUMA_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
.\android\gradlew.bat -p android "-PlinkAppId=app.link.mobile.local" assembleDebug --no-daemon
```

> 如需生成维护者签名 Release 包，按 [BUILDING.md](../../../BUILDING.md) 在项目外提供密钥库与环境变量后执行 `python android/build.py --variant Release --offline --stage-release`，严禁将密钥写入仓库。

### 3.2 真机必测清单（建议 Android 11–15 至少两台设备）

- [ ] **A01 / A02 / A03（媒体续传、原规格恢复与完整性）**：下载 B 站单文件 MP4 与 DASH 视频 → 中途断网/切飞行模式恢复 → 验证单文件不误切 DASH、不混拼跨规格流、成品可在系统播放器正常播放且时长完整。
- [ ] **A04（Scoped Storage / MediaStore 回执一致性）**：下载成品后强制杀进程重开 → 不重复发布；用系统文件管理器移走或删除成品后重开 → 正确识别为成品缺失，不擅自重新生成，不误删其他文件。
- [ ] **A05 / A10（真实账号切换与画质提示）**：使用测试账号切换/登出 → 确认旧确认弹窗与在途批量入队立即失效，不串用旧 WBI 缓存；检查低画质/AV1/未登录/过期态视频画质提示，确认不凭空伪造 4K/1080P 锁定项。
- [ ] **A06 / A07 / A09（低空间、通知令牌与取消态）**：模拟低剩余空间下载未知长度文件 → 停止并保留断点；快速切换前后两个下载任务并点击旧通知暂停 → 不误暂停新任务；取消无原链接任务后重启 → 不出现无法执行的「继续」按钮。
- [ ] **A08（漫画资源预算与主线程流畅度）**：多章节同时下载大图 → Android Studio Profiler 观察堆内存无异常暴涨、并发页请求受控、点击取消/退出服务无 ANR 与界面卡死。

---

## 四、公网站点与远端 CI 抽检

- [ ] **远端 CI 验证（待用户授权推送分支后）**：推送至预发布/联调分支，确认 GitHub Actions 上 `android-jvm.yml` 与 Windows 快速门禁全部绿灯。
- [ ] **公网核心站点抽检**：用测试账号或公开测试链接抽检 B 站、网盘、MangaDex 与 5 个图集平台（抖音 / X / Instagram / 快手 / 小红书），确认无近期外站接口漂移。

---

## 五、回填与放行判定

1. 以上全部勾选通过且无新增 P0/P1 阻断缺陷后，将实测设备型号、系统版本、安装包 SHA-256 与日志摘要回填至 [ACCEPTANCE-MATRIX.md](ACCEPTANCE-MATRIX.md) 与 [FINAL-REPORT.md](FINAL-REPORT.md)。
2. 补齐真实环境证据后，项目即可客观满足 **85+ 候选版冻结条件**，进入正式签名发布流程。
