# Android 独立运行库 r2

仅在升级运行库时使用。日常 Windows 构建只读取 manifest.json 指定的本地 AAR。下载与合并内核不参与原生构建。

在 Ubuntu 24.04 x86_64 的空工作目录 /opt/luma 中复制本目录脚本，使用 LF 行尾。依赖版本见 host.txt。项目路径为 /mnt/e/link，固定源码放入 build/android-0.1.0-beta.1/native-review，使用 android/licenses/native-sources.json 校验。工具链放在 /opt/luma/tools/android-ndk-r28c，Linux 压缩包 SHA-256 为 dfb20d396df28ca02a8c708314b814a4d961dc9074f9a161932746f815aa552f。需要 source.properties 和 toolchains/llvm/prebuilt/linux-x86_64。仅使用可信本地脚本和已核验的源文件。

依次执行 bash stage.sh、bash host.sh、bash batch.sh、bash finalize.sh。不要并行运行 Gradle。stage.sh 只接受新目录。batch.sh 串行编译四个 ABI，两轮共享已打补丁的源码、宿主工具及 SQLite 合并源文件。第一轮移到 first 后在新的 one 目录构建第二轮，避免 OpenSSL 记录不同的绝对路径。阶段标记仅供同一配方的中断恢复。要独立复建须从空目录开始。

CPython 使用 Termux 快照 1632e9353cc6c994feaafa16598ad3be6903ab8a 的 0004、0006 至 0010 补丁。libffi 的旧版 libtool 宏替换为 Android ELF 无前导下划线设置。OpenSSL 为本地共享的 libluma_crypto.so，Android 系统提供 zlib。QuickJS 的 repl.c 由同版宿主 qjsc 生成。crypt.py 使用 modules.json 的 args 重新编译；该文件中的旧 Windows 摘要仅供追溯，实际 Linux 输出摘要以 linux-evidence.json 为准。未读取上游二进制 AAR。certifi 仅取 cacert.pem。

每轮均核对 ELF 机器类型、依赖、16 KiB 对齐和 SHA-256，并逐字节比较打包文件。输出在 build/android-0.1.0-beta.1/native-linux。核对 AAR 和证据摘要后才能更新正式清单。保留旧版备份。Windows 侧使用 prepare.py 的 --manifest 参数和 tests/check_native_sources.py 验证。未授权上传。
