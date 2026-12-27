# Android 可复现打包层与环境核查

2026-12-27 · 单人离线 · 未操作手机、未签名、未发布、未修改 `dist` 或 `build/win020`。

## 本轮完成

1. **环境只读核查**：`HEAD` 仍为 `45347e6`（工作树 403 项变动）。`E:\AndroidSdk\ndk\28.2.13676358`（仅 `windows-x86_64` 预编译工具链）和 `D:\jdk21` 存在。`wsl.exe --list --quiet` 未见已安装 Linux 发行版；`PATH` 未发现 `docker`/`podman`。物理空闲约 4.75 GiB，虚拟可提交约 11.34 GiB，磁盘 E/D/C 分别剩 56.81 / 48.24 / 37.54 GiB。5 项正式签名环境变量均为 `MISSING`。`native-review` 19 份归档共 353,402,070 字节完整。内部 Debug APK SHA-256 仍为 `97abc7ad943b107ea9812aef1bc8d9774d5860592c2fb2282b580dd4d9a58e9a`（227,139,508 字节）。
2. **修复 `prepare.py` 确定性与安全性**：更新 [prepare.py](../../android/engine/prepare.py)：固定 ZIP 时间戳 `(1980, 1, 1, 0, 0, 0)`、`create_system=3`、权限 `0o100644`、`compresslevel=9`、成员严格排序、UTF-8 标志位、路径穿越/重复成员拒绝、`*.links` 强制 LF 与尾换行，并支持 `--report` 输出构建元信息（Python 与 zlib 版本、成员数及摘要）。
3. **补齐 Gradle 缓存输入**：更新 [build.gradle.kts](../../android/build.gradle.kts) `prepareWebEngine` 任务输入，纳入 `.venv/Lib/site-packages` 下的 `yt_dlp`、`yt_dlp_ejs` 与对应 `dist-info/licenses` 目录、Python 可执行文件属性及 `reports/webEngine-manifest.json` 输出。
4. **新增并运行可复现测试**：新增 [test_prepare_repro.py](../../android/tests/test_prepare_repro.py)，验证路径校验、mtime 无关夹具、两个干净输出目录逐文件字节与 SHA-256 完全一致、`*.links` LF 排序唯一、`extractor.pyz` ZIP 元数据固定以及隔离进程离线导入成功（3/3 OK，2.385s）。
5. **上游溯源核对（只读）**：确认 `android.zip`（`d725d5c9a18c3a99a13ee0308bf78275dc310760`）不含 `.github/workflows`；其 `BUILD_PYTHON.md` 仍记录 `termux-packages` + Docker 构建 Python 3.7.2 与 `mutagen 1.45.1` 的旧示例，与实际预编译 3.12.11 不符。

## 离线复核结果

- `android/tests/test_prepare_repro.py`：3 passed。
- `android/tests/check_native_sources.py`：`PASS 19 source archives/patches, 7 recipe hashes, 12 binaries, 664 Python files`。
- `android/tests/test_build_policy.py`：10 passed。
- `android/tests/generate_license_bundle.py --draft --check`：`coords=166 unresolved=0 bytes=178033 sha256=bb2fbb2695bfb727`。

## 阻塞与恢复条件

1. **原生库源码重建（4 ABI）**：本机无 WSL 发行版、Docker 或 Podman，未擅自安装系统组件。需用户确认是否安装 WSL Linux 发行版（建议 Ubuntu，预计需额外磁盘 10–15 GiB）或提供 Linux 构建环境，才能从固定源码重建 CPython 3.12.11、OpenSSL 3.5.2、QuickJS 2025-04-26 及 PyCryptodome 3.23.0 等原生库与扩展。
2. **合规严格门禁**：按交接要求保留 `generate_license_bundle.py` 非 `--draft` 阻断，待原生库源码重建及对应源码提供方式闭合后替换。
3. **正式签名与 Release 构建**：5 项 `LUMA_ANDROID_*` 签名环境未注入；需负责人在本机安全终端注入或通过 `android/build.py --offline --variant Release --prompt` 执行，严禁在聊天中提供口令或密钥。
4. **真机与未验范围**：四站账号登录、锁屏、切网、下载成品、真机升级与正式包 Release 验收均未执行。
