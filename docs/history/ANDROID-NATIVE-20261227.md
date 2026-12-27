# Android 原生引擎来源复核

保留完整引擎。内部 Debug APK SHA-256 为 `97abc7ad943b107ea9812aef1bc8d9774d5860592c2fb2282b580dd4d9a58e9a`。10 项构建策略测试通过，复核了 A11 旧正式证书、Debug 签名、权限、对齐及许可文件一致性。仅更新许可材料和脚本，Lint 沿用[上轮结果](ANDROID-FREEZE-20261227.md)。

## 证据范围

- [19 项归档清单及摘要](../../android/licenses/native-sources.json) 对应 build/android-0.1.0-beta.1/native-review 内的 353402070 字节。在 prepareWebEngine 后用项目虚拟环境运行 [check_native_sources.py](../../android/tests/check_native_sources.py)。上游归档包含预编译文件，仅供内部审查。
- [youtubedl-android 0.18.1](https://github.com/yausername/youtubedl-android/tree/d725d5c9a18c3a99a13ee0308bf78275dc310760) 中四个 ABI 的 libpython.so、libpython.zip.so 和 libqjs.so 与生成目录逐字节相同。每种 ABI 中 57 个 Mutagen 1.47.0 和 109 个 PyCryptodome 3.23.0 的 Python 文件与源码一致。该比对不覆盖 Cryptodome 编译扩展。
- [Termux 候选快照](https://github.com/termux/termux-packages/tree/1632e9353cc6c994feaafa16598ad3be6903ab8a) 中核对了 GDBM 1.26、Readline 8.3 及 001 补丁、QuickJS、ncurses、libandroid-support、wcwidth 的 7 项摘要。快照日期接近运行库文件日期，无法据此确定实际修订。四份 libc++ 的 GNU Build ID 与 NDK 28.2.13676358 对应 ABI 一致，文件大小不同。
- [新增声明](../../android/licenses/native-notices.txt) 含 NDK、Termux、Python 扩展和其他运行库材料。libcrypt 采用 crypt3.c 中的 FreeBSD 声明，未用上游空白模板。QuickJS 改用 2025-04-26 源码所附许可。

## 未闭合项

[上游构建示例](https://github.com/yausername/youtubedl-android/blob/0.18.1/BUILD_PYTHON.md) 使用 Python 3.7.2，和实际 3.12.11 不符。缺少实际 Termux 修订、逐 ABI 包版本和本地补丁、编译扩展及重新打包脚本的对应证据。应取得上游构建记录或以固定源码重建运行库并完成完整功能回归，确认对应源码提供方式后再更新严格生成检查。禁止手改草稿标记。正式签名环境未注入，未访问私钥、未签新包、未操作手机、未发布。
