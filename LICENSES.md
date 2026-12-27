# 许可证和源码索引

本项目自有代码采用 **GPL-3.0-or-later**，完整条款见 [LICENSE](LICENSE)。本索引不改变第三方组件的许可。请在修改和再分发时保留相应版权、许可及来源信息。

| 范围 | 版本与来源 | 许可材料 |
| --- | --- | --- |
| Windows 应用及浏览器扩展 | [Python 依赖锁](uv.lock)、[引擎清单](engines.lock.json) | [第三方声明](THIRD-PARTY-NOTICES.md)、发行包内 licenses 目录 |
| FFmpeg、pan-engine | 匹配的上游提交与编译配置见第三方声明，源代码归档随 Windows 版本提供 | [本地许可材料](third_party/license_texts/) |
| Android 界面与存储组件 | [Gradle 版本目录](android/gradle/libs.versions.toml)、[依赖证据](android/licenses/pom-evidence.json) | [包内完整声明](android/src/main/assets/third_party_licenses.txt) |
| Android 增强解析运行库 | [固定源码](android/licenses/native-sources.json)、[二进制清单](android/native-runtime/manifest.json)、[重建方法](android/native-runtime/linux/README.md) | [原生组件声明](android/licenses/native-notices.txt)、引擎归档内的许可证 |

## 如何取得同版源码

在 [Releases](https://github.com/sonder123i/luma-downloader/releases) 中选择与安装包一致的版本，并核对附件摘要。Windows 发行包对应 windows-source.zip 结尾的源码附件和该版 Git 归档。Android 使用 `Luma-android-0.1.0-beta.2-source.zip`，另附引擎源码、原生输入及 `luma-android-0.1.0-beta.2-corresponding-sources-manifest.json`。GitHub 自动生成的源码只反映标签所指提交。

Android 的签名证书指纹和 Windows 的更新验证公钥用于校验。开发者自行保管私钥，源码不包含发行签名凭据。第三方预编译引擎的来源与限制见 [第三方声明](THIRD-PARTY-NOTICES.md)。


[Android 补充许可原文](android/licenses/ADDITIONAL-NOTICES.txt)包含 Compottie、Keight 及 DataStore 外部 Protobuf 的许可。
