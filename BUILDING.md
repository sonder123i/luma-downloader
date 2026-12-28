# 从源码构建微光

命令使用 Windows PowerShell，工作目录为解压后的项目根目录。路径含空格时请加引号。下载附件后用 `Get-FileHash -Algorithm SHA256 文件名` 比对同版校验清单。构建不需要开发者的发行私钥。

## Windows

使用 Windows x64、带 pip 的 Python 和 .NET Framework 4.x 编译环境。首次准备需要联网。使用项目的固定版本，避免把全局 Python 包混入便携版。

```powershell
.\setup.ps1
.\Luma.cmd
```

setup.ps1 准备 uv 0.13.13、项目固定的 CPython 3.12.16、uv.lock 依赖、下载引擎和 WebView2 辅助程序，并执行离线自检。经典界面入口为 `Luma-Classic.cmd`。出现引擎校验错误时，先按 engines.lock.json 核对来源和摘要。

安装版还需 Inno Setup 6。以下命令将 QML 界面和经典界面一起打入便携版，再以同一 ZIP 生成安装器。

```powershell
$env:SOURCE_DATE_EPOCH = '1767225600'
$py = '.\.venv\Scripts\python.exe'
& $py -B scripts/build_portable.py --include-next-ui --out build/portable
$zip = 'build/portable/LumaDownloader-0.2.0-win64-portable.zip'
& $py -B scripts/build_inno_setup.py --zip $zip --out-dir build/release --compression lzma2/max
```

找不到 ISCC.exe 时，给最后一条命令追加 `--iscc "实际路径\ISCC.exe"`。输出为 `build/release/Luma-Setup.exe`。自建包不会继承项目更新签名，请勿使用正式更新渠道分发个人构建。

## Android

需要 JDK 21、Android SDK Platform 37.2、Build Tools 36.0.0 和 Python 3.12。设置 JAVA_HOME 和 ANDROID_HOME。项目通过 Wrapper 固定 Gradle 9.6.0，AGP 9.4.1，最低 API 31，目标 API 35。首次构建需要联网下载 Gradle 和 Maven 依赖。

### 准备解析器

已有 Windows 开发环境可复用 .venv。只编译 Android 时，使用安装了 uv 0.13.13 的终端在根目录执行 `uv sync --locked --managed-python`。解析脚本依赖 yt-dlp 2026.11.23 和 yt-dlp-ejs 0.8.0，版本由 uv.lock 固定。

从 Android 发行页取得 `luma-ndk-r2.aar`，放入 `build/android-0.1.0-beta.1/native-linux/`。该目录是固定运行库版本的构建输入路径，不随应用 beta 版本改变。Gradle 配置阶段会检查文件是否存在。构建脚本按 android/native-runtime/manifest.json 核对摘要，不会自动下载或重编。需要从源代码重建时，将 native-source-review 压缩包内的 native-review 解压到 `build/android-0.1.0-beta.1/native-review/`，按 [Linux 配方](android/native-runtime/linux/README.md) 准备 NDK r28c。

### 离线预检解析器输入

在根目录运行以下命令可以先核对 AAR、四个架构的 12 个原生库、链接清单路径，以及 Python 包的固定版本、入口和许可文件。预检只读取本地输入，不启动 Gradle、不联网、不生成构建文件。

```powershell
.\.venv\Scripts\python.exe -B android/engine/prepare.py build/android-0.1.0-beta.1/native-linux/luma-ndk-r2.aar --manifest android/native-runtime/manifest.json --check-only
```

看到 `Engine inputs OK` 后再继续。若提示 AAR 摘要不符，请核对发行附件和固定清单。若 Python 依赖缺失或版本不符，请按上节恢复锁定依赖。预检不检查 SDK、签名、设备兼容性或磁盘写入。正常构建会先把资源和报告写入输出目录旁的临时目录，备份已有目标文件后逐个替换，最后替换报告。请为一份新资源和一份旧资源预留空间，不要让多个构建同时写入同一目录。

替换出错时脚本会尝试还原。若出现 `Recovery files kept`，请暂停构建，保留提示中的 `.engine-restore-*` 目录。其 `generated/` 对应原输出目录，`report.json` 对应原报告。按错误中列出的路径核对仍需恢复的文件，解除占用后再恢复或重新构建。此流程不保证断电或强制结束进程时自动还原。

### 构建独立调试包

```powershell
$env:LUMA_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
.\android\gradlew.bat -p android "-PlinkAppId=app.link.mobile.local" assembleDebug
```

产物在 `android/build/outputs/apk/debug/`。调试包使用独立包名，避免覆盖正式应用。引擎资源由 prepareWebEngine 生成。仅在缓存齐全时才加 --offline。

### 生成单个通用发行包

维护者需先准备上述原生源码输入、外部密钥库和环境变量 LUMA_ANDROID_KEYSTORE、LUMA_ANDROID_ALIAS、LUMA_ANDROID_STORE_PASSWORD、LUMA_ANDROID_KEY_PASSWORD、LUMA_ANDROID_CERT_SHA256。密钥库放在项目外，证书指纹使用不带分隔符的 SHA-256。不要把密钥或密码写进脚本、Gradle 配置或提交记录。

```powershell
.\android\gradlew.bat -p android prepareWebEngine runtimeInventory
& $env:LUMA_PYTHON -B android/tests/generate_license_bundle.py --stage-release
.\android\gradlew.bat -p android -PstageRelease=true assembleRelease
```

也可以由维护者脚本完成同样的签名、权限、包身份和许可核验：`python android/build.py --variant Release --offline --stage-release`。默认构建包含四种架构，不要开启按架构拆包或精简版参数。输出目录为 `android/build/outputs/apk/release/`，脚本核验后的文件位于 `build/android-0.1.0-beta.3/release/`。公开发行仍须核对同版源码供应与发布门禁。不同环境生成的包不保证逐字节相同。
