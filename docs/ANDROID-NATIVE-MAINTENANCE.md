# Android 原生运行库长期维护指南

> 核心原则：**原生运行库一次构建、独立版本化、长期复用、按需升级；日常 Android 小版本更新完全在 Windows 下完成，不启动 WSL，不触发重编。**

## 1. 原生库版本与存放位置

| 项目 | 位置 / 值 | 说明 |
| --- | --- | --- |
| 版本清单与摘要 | [android/native-runtime/manifest.json](../android/native-runtime/manifest.json) | 固定 `runtime_version`、`source_aar` SHA-256、四 ABI 各 `.so` 字节数与 SHA-256 |
| 当前运行库归档 | `build/android-0.1.0-beta.1/native-linux/luma-ndk-r2.aar` | 0.18.1-ndk-r2 独立源码构建 |
| 上游源码审查包 | `build/android-0.1.0-beta.1/native-review/` | 21 份归档与补丁，由 [native-sources.json](../android/licenses/native-sources.json) 锁定 |
| 打包与校验脚本 | [android/engine/prepare.py](../android/engine/prepare.py) | 确定性生成 `extractor.pyz` 与 `*.links`，强校验清单与四 ABI SHA-256 |
| 生成目录（构建产物） | `android/build/generated/webEngine/` | 含 `jni/<abi>/{libpython.so,libpython.zip.so,libqjs.so}` 与 `assets/{extractor.pyz,<abi>.links}` |
| 运行端清单报告 | `android/build/reports/webEngine-manifest.json` | 记录构建时 Python / zlib 版本、`extractor.pyz` 与原生库摘要 |

- **严禁静默下载或自动重建**：`android/build.gradle.kts` 已移除 Maven 远程回退。若本地归档或 `manifest.json` 缺失、损坏或摘要不匹配，构建必须立即报错退出。

## 2. 日常小版本更新流程（Windows 下无需 WSL）

适用场景：UI、下载功能、账号中心、平台解析规则、普通 Bug 修复，以及与当前 CPython/OpenSSL ABI 兼容的 `yt-dlp` / `yt-dlp-ejs` 纯 Python 更新。

1. 直接在 Windows 下修改代码或更新 `.venv` 中的纯 Python 解析包。
2. 如更新了 `yt-dlp` / `yt-dlp-ejs` 版本，同步更新 `android/engine/prepare.py` 中的 `PINNED_PACKAGES`、`android/build.gradle.kts` 中的 `dist-info/licenses` 目录路径，以及 `android/tests/test_prepare_repro.py` 断言。
3. 运行离线校验（无需启动 WSL）：
   - `.venv\Scripts\python.exe -B android/tests/test_prepare_repro.py`
   - `.venv\Scripts\python.exe -B android/tests/test_build_policy.py`
   - `.venv\Scripts\python.exe -B android/tests/generate_license_bundle.py --draft --check`（正式闭合后移除 `--draft`）
4. 按需运行 Windows 下 Gradle 构建（见第 3 节）。

## 3. Windows 独立打包流程

所有重型 Gradle 任务必须遵守 [开发规则 3.1](DEVELOPMENT-RULES.md)：单任务串行、默认 `-Xmx1024m`、`kotlin.compiler.execution.strategy=in-process`、设硬超时。

- **Debug / Dev 构建**：直接调用 `gradlew.bat --offline --no-daemon --max-workers=1 assembleDebug`（或 `android/build.py --offline`）。
- **Release 正式构建**：必须由负责人在本机安全终端注入 5 项 `LUMA_ANDROID_*` 签名环境（或使用 `--prompt`），执行 `android/build.py --offline --variant Release`。严禁绕过 `verifyReleaseIdentity` 或在聊天中传递口令。
- **证明不依赖 WSL**：验收新运行库或重大构建脚本改动后，先执行 `wsl --shutdown` 关闭 Linux 环境，再在 Windows 下跑通 `prepareWebEngine` 与 APK 构建。

## 4. 哪些情况需要重新编译原生库

只有以下情况才允许启动 WSL2 并重新编译四 ABI 原生库：
1. 首次从源码替代当前上游预编译 `0.18.1-upstream-rev1`。
2. CPython、OpenSSL、QuickJS、PyCryptodome、libffi、SQLite 等底层 C/C++ 依赖版本升级或安全补丁修复。
3. Android `minSdk` / ABI 集合 / NDK 主版本 / 页面对齐要求（如 16KB 页大小）变化。
4. 现有预编译 `.so` 存在无法通过纯 Python 层修复的兼容性或崩溃缺陷。

## 5. 从零恢复 Linux 构建环境（WSL2 + Ubuntu 24.04 on E:）

本机已完成安装。发行版 Luma-Ubuntu-24.04，工作区 /opt/luma，虚拟磁盘与交换文件位于 E 盘。详见 [Linux 构建配方](../android/native-runtime/linux/README.md)。下列安装步骤仅供重建环境。

> 本机需要管理员权限执行一次 WSL2 安装；安装后如提示重启，必须由用户确认，**禁止自动重启**。

1. 确认资源：E 盘预留至少 30 GiB 可用空间；`%USERPROFILE%\.wslconfig` 已配置 `memory=4GB`、`processors=2`、`swap=2GB`。
2. 在**管理员 PowerShell** 中执行安装（如已安装可跳过）：
   ```powershell
   wsl.exe --install --no-distribution
   ```
   若提示需要重启，请重启后再继续。
3. 将 Ubuntu 24.04 安装/导入到 E 盘（例如 `E:\wsl\ubuntu-24.04`），WSL 系统组件仍会占用系统盘：
   ```powershell
   mkdir E:\wsl\ubuntu-24.04 -Force
   wsl.exe --install -d Ubuntu-24.04 --location E:\wsl\ubuntu-24.04
   ```
   （若当前 `wsl.exe` 不支持 `--location`，改为下载官方 Ubuntu 24.04 rootfs 后使用 `wsl.exe --import Ubuntu-24.04 E:\wsl\ubuntu-24.04 <rootfs.tar>`。）
4. 在 WSL 内逐个串行编译四架构（`arm64-v8a` → `armeabi-v7a` → `x86` → `x86_64`），禁止与 Windows Gradle 并发。
5. 复用已核验的 `build/android-0.1.0-beta.1/native-review/` 21 份源码材料，禁止重复下载。

## 6. 原生库升级、验证与回退

1. **保留旧版**：升级前保留上一版已验收归档及其 `manifest.json` 到 `build/android-native-backups/<version>/`，未通过新版本全部验收前不得覆盖。
2. **独立重复构建**：在两个干净目录中执行构建，记录每个 `.so` 的 ELF 架构、`DT_NEEDED`、页对齐、字节数和 SHA-256，对比两次构建差异。
3. **更新清单**：仅在验收通过后更新 `android/native-runtime/manifest.json`（含 `runtime_version`、`rebuilt_from_source: true` 与全部摘要）和 `android/licenses/native-sources.json`。
4. **回退方式**：将旧版归档与对应 `manifest.json` 恢复到原路径，在 Windows 下重新执行 `test_prepare_repro.py` 与 `prepareWebEngine` 即可回退。

## 7. 开源合规与发行检查流程

1. 核对 Gradle 运行时依赖坐标：`runtimeInventory`（当前 166 坐标，全部在 `third_party_licenses.txt`）。
2. 核对原生源码与补丁清单：[check_native_sources.py](../android/tests/check_native_sources.py) 校验全部归档、配方摘要、运行库和纯 Python 扩展。
3. **发行门禁**：`generate_license_bundle.py` 在原生源码重建与对应源码提供方式未闭合前，严格模式下（不带 `--draft`）保持阻断；闭合后替换为自动化校验，并加入缺文件/篡改/错版本拒绝测试。
4. 发行前必须跑通：`scan_leaks.py`、`workspace_audit.ps1`、`test_build_policy.py`、Lint、正式签名校验、权限清单校验、`zipalign` 与升级兼容性验证。

## 8. 安全清理与磁盘空间回收

1. **必须保留**：已验收预编译原生库归档、`manifest.json`、`native-sources.json`、`native-notices.txt`、对应源码/补丁/许可材料、自动化构建脚本。
2. **可安全清理**：仅限确认无人使用的中间编译目录、重复下载残件（如确认重复后的 `.tmp/native12`）和临时解压缓存。清理前**必须先预览清单与大小**，严禁批量清空 `build/` 或 `.tmp/`。
3. **释放运行内存**：每次原生构建完成后执行 `wsl.exe --shutdown`。
4. **高风险操作需先确认**：压缩 VHDX 虚拟磁盘或卸载 Ubuntu 发行版前，必须单独征得用户同意。
5. **清理后复核**：关闭 WSL 后运行一次 Windows `test_prepare_repro.py`，确认日常更新链路完好。
