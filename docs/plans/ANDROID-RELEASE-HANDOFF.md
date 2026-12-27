# Android 首版完整功能交接

## 可复制给下一轮的提示词

```text
任务难度 ★★★★★，建议 GPT-6 Extra High。原因是要处理多架构原生库源码溯源、可复现构建和正式签名。不要自行切换模型或档位。

在 Windows E:\link 继续微光下载器 Android 0.1.0-beta.1 首版封版。先读 AGENTS.md、docs/NEXT.md、docs/DEVELOPMENT-RULES.md 和 docs/plans/ANDROID-RELEASE-HANDOFF.md，再按需看文末证据。目标依次是完整原生运行环境可复现、合规材料闭合、使用登记证书正式签名、构建并离线验证 Release 候选。

单人执行，禁止子代理。暂时不要操作手机，不执行 adb、不安装、不切网、不锁屏、不访问账户、Cookie 或剪贴板。用户已授权获取公开上游源码、构建脚本、补丁和许可材料，保留完整功能，不做删掉引擎的精简版。不上传任何项目或私密材料。不要动 Windows 候选、旧 A11 包或 dist，不提交、不推送、不发布，不清空工作树、build 或 .tmp。严禁把密钥、口令、完整环境、私有路径写进日志、文档或聊天。

先用 git status 和 git rev-parse --short HEAD 确认现场，只读核对 WSL 已安装发行版、Linux 构建工具、NDK、磁盘、内存、残留进程和签名环境是否齐备。不要安装系统组件、启动手机或修改签名。上一轮在检查 WSL 前被用户中断，没有可复现构建的新结果。不要重复下载已核验的 19 份材料。

按本文的验收步骤实际推进。先做两个干净输出目录的离线对照，解决 Python ZIP 的时间戳、顺序、权限和换行差异，再沿上游构建记录追查或固定源码重建原生库。明确区分重新打包预编译文件和从源码编译。若官方历史修订无法确认，可以用已核对的固定配方重建自有运行环境，但要保留旧路径可回退，完成兼容性验证再替换，禁止伪造历史来源。不可通过改名、删除草稿标记、屏蔽校验或使用调试证书来制造成功。

每个重型阶段按工作区资源规则全局串行，设置硬超时。若正式签名需要负责人在本机输入，在不接触密钥的情况下先完成可做的独立验证，再说明唯一需要的本机操作，不要索要聊天中的口令。结束时跑相关离线检查、scan_leaks 和 workspace_audit，检查残留进程，写阶段记录并更新 NEXT 到 15 行以内。用中文简明报告产物、摘要、证据和未验证范围。节省额度，优先复用已有证据。
```

## 现场与证据

- 工作根目录 E:\link。此前 HEAD 为 45347e6，存在大量未提交改动。交接时没有重置或归档。以当前磁盘为准。
- 包名 app.link.mobile，版本码 12，版本名 0.1.0-beta.1，minSdk 31，targetSdk 35。旧 A11 正式候选版本码 11。正式证书以 [RELEASE.md](../../android/RELEASE.md) 的独立登记值为准，Gradle 和 build.py 已双重固定指纹。上一轮进程未注入签名配置。旧包验签通过不能证明新包已经签名。
- 最新内部包位于 android/build/outputs/apk/debug/link-mobile-debug.apk，227139508 字节，SHA-256 为 97abc7ad943b107ea9812aef1bc8d9774d5860592c2fb2282b580dd4d9a58e9a。包内声明一致、调试签名、对齐、权限及 10 项策略测试通过。先核对哈希再引用。没有新正式 Release。
- 上轮仅改许可材料与脚本后重打 Debug。最近一次 Lint 为 0 错误、0 警告、1 提示，基线过滤 3 项 OldTargetApi、UsableSpace、CustomX509TrustManager。局域网 104 项回环通过。四站账号、锁屏、切网、下载成品、真机升级均未验。Windows 0.2.0 候选在 build/win020，本任务不动。
- [原生复核](../history/ANDROID-NATIVE-20261227.md)、[签名权限与 Lint](../history/ANDROID-FREEZE-20261227.md)、[账号中心](../history/ANDROID-ACCOUNTS-20261227.md)、[运行时声明](../../android/RUNTIME-NOTICES.md)。以原生复核的包摘要为准。

## 一、先完成可复现构建

1. 在 build/android-0.1.0-beta.1/native-review 保留 19 份归档和补丁，共 353402070 字节。来源与 SHA-256 见 [native-sources.json](../../android/licenses/native-sources.json)。.tmp/native12 有部分下载残件和重复文件，不参与验证。先检查归档齐全及摘要，勿执行未经审阅的远程脚本。
2. 现有 android/build.gradle.kts 的 prepareWebEngine 调用 android/engine/prepare.py，从 .tools/downloads/youtubedl-android-0.18.1.aar 提取四个 ABI 的 libpython.so、libpython.zip.so、libqjs.so，再从 .venv 打包 yt-dlp 2026.11.23 与 yt-dlp-ejs 0.8.0，入口 android/engine/extract.py。运行端见 android/compose/app/link/mobile/DesktopExtractor.kt。生成目录 android/build/generated/webEngine，输出 jni、assets/extractor.pyz 和每 ABI 的 .links。保持文件布局和符号链接语义。
3. 当前 prepare.py 直接使用 ZipFile.write，继承宿主文件元数据，遍历 dist.files，.links 也有跨平台换行风险。用固定时间、稳定排序、明确 ZIP 属性和编码统一生成，记录 Python 与压缩库版本，检查重复成员和路径安全。Gradle 输入需覆盖实际 Python 包内容与构建工具版本，避免缓存掩盖差异。重复构建用两个新路径，不覆盖已有产物，改变源文件时间的测试只操作独立夹具。逐文件比较相对路径、字节数、SHA-256 和 ZIP 元数据。对 .pyz 做非联网导入或结构检查。
4. 现有 [check_native_sources.py](../../android/tests/check_native_sources.py) 已验 19 个摘要、7 项配方摘要、12 个预编译文件和 664 个 Python 文件。每 ABI 有 57 个 Mutagen 与 109 个 Cryptodome 纯 Python 文件。未证明 Cryptodome 的编译扩展从所列源码生成。新产物若由源码重建，保留旧对照测试并增加独立的源码构建验证，不要把新哈希直接填回旧基准冒充复现。
5. 历史上游 youtubedl-android 提交 d725d5c9a18c3a99a13ee0308bf78275dc310760 的 BUILD_PYTHON.md 示例仍用 3.7.2，内置为 CPython 3.12.11。Termux 快照 1632e9353cc6c994feaafa16598ad3be6903ab8a 只是候选。优先检查上游提交、CI、打包脚本与依赖修订，核实 Android 前缀、架构、补丁、编译参数、裁剪、链接和重打包流程。NDK 28.2.13676358 对应四个 libc++ Build ID，文件大小不同。QuickJS 2025-04-26、OpenSSL 3.5.2、Mutagen 1.47.0、PyCryptodome 3.23.0。注意 readline、GDBM、ncurses、Termux 支持库及证书包。
6. 本机已见 E:\AndroidSdk\ndk\28.2.13676358、D:\jdk21、wsl.exe，未确认可用 Linux 发行版，PATH 未发现 Docker 或 Podman。先只读检查 wsl.exe --list --quiet。若必须新增系统环境，明确说明所需磁盘和变更范围再征得同意。无需新环境的脚本、锁文件、离线验证继续做。
7. 四架构 arm64-v8a、armeabi-v7a、x86、x86_64 逐个构建。锁定源码、补丁顺序、编译器、sysroot、构建路径映射及时间。检查 ELF 架构、解释器、DT_NEEDED 闭包、页面对齐、链接目标、Python 扩展和运行路径。两次独立源码构建做摘要对照，无法运行的设备检查列为待验。记录实际源码、构建指令和修改材料，避免只给下载网址。

## 二、合规及签名门槛

- Gradle 166 个坐标已核对，另有 android/licenses/native-notices.txt。android/tests/generate_license_bundle.py 当前在非 --draft 模式无条件停止，Gradle verifyReleaseIdentity 拒绝 INTERNAL DRAFT。待材料闭合后，将人工硬阻断替换为对实际源码清单、补丁、归档摘要和随包声明的自动验证。加入缺文件、篡改、错版本、过期声明的拒绝测试。保留内部草稿模式，正式流程必须通过不带 --draft 的生成与 --check。复核实际分发的对应源码及许可提供方式。
- 签名只走 android/build.py --offline --variant Release 及 android/RELEASE.md 规定的身份校验。环境项为 LUMA_ANDROID_KEYSTORE、LUMA_ANDROID_ALIAS、LUMA_ANDROID_CERT_SHA256、LUMA_ANDROID_STORE_PASSWORD、LUMA_ANDROID_KEY_PASSWORD。仅核对齐备与否，不输出值。交互 --prompt 仅由负责人在本机安全终端使用，不能把输入放到命令行或日志。未获实际配置不得创建替代密钥。当前 build.py 默认变体 Dev，不能省略 Release 参数。
- 正式导出应在 build/android-0.1.0-beta.1/release/Link-0.1.0-beta.1-android-release.apk。查验本次退出码、时间、版本、签名者数量与正式指纹、非 debuggable/testOnly、zipalign、权限、导出组件、许可文件、R8 和可用的 Release Lint。Debug 的 PreviewActivity 不应出现在正式包。记录新 SHA-256，未验收不复制到 dist。

## 三、串行执行参考

工作根目录 PowerShell，先读开发规则 3.1。以下片段用于单步执行，确认上一步退出码为零再继续。不可在另一个构建运行时启动。普通离线脚本用项目虚拟环境，JVM 回环及 Gradle 缓存访问需要允许的本机执行环境。

```powershell
$runner = "$env:USERPROFILE\.orca\bots\bot-4\skills\overnight-align\run_serial.py"
$env:JAVA_HOME = 'D:\jdk21'
$env:ANDROID_HOME = 'E:\AndroidSdk'
Get-Process java,javac,python -ErrorAction SilentlyContinue | Select-Object Id,ProcessName
$os = Get-CimInstance Win32_OperatingSystem
$os | Select-Object FreePhysicalMemory,FreeVirtualMemory
if ($os.FreeVirtualMemory -lt 6291456) { throw 'Stop for memory review' }
& .venv\Scripts\python.exe -B $runner --build --label native-review --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_native_sources.py
if ($LASTEXITCODE) { throw "native-review exit $LASTEXITCODE" }
```

默认 JVM 堆 1024 MiB、单 worker、Kotlin 进程内。先前合并执行曾过载。确需 1536 MiB 要提前说明原因，每阶段重新检查物理空闲至少 4 GiB、可提交至少 8 GiB。示例只执行一个 Gradle 任务，按需分别替换为 prepareWebEngine、runtimeInventory、compileDebugKotlin、assembleDebug、lintDebug。正式导出请走签名入口，避免直接执行 assembleRelease 跳过外层校验。

```powershell
$os = Get-CimInstance Win32_OperatingSystem
if ($os.FreePhysicalMemory -lt 4194304 -or $os.FreeVirtualMemory -lt 8388608) { throw 'Stop for memory review' }
& .venv\Scripts\python.exe -B $runner --build --label native-engine --timeout 500 -- cmd /c "cd /d E:\link\android && gradlew.bat --offline --no-daemon --max-workers=1 --console=plain -Dorg.gradle.jvmargs=-Xmx1536m prepareWebEngine"
if ($LASTEXITCODE) { throw "Gradle exit $LASTEXITCODE" }
```

退出 75 先查锁和资源。GC 抖动、守护进程消失、分页不足时停止重型重试。只清理本人启动且已核实归属的进程。相关检查包括 android/tests/test_build_policy.py、generate_license_bundle.py --draft --check、check_native_sources.py。内部 .tmp/android-alignment/check_beta12.py 只验证 Debug，不能代替正式验证。所有脚本设外层超时，结束运行 scripts/scan_leaks.py 和 scripts/workspace_audit.ps1。
