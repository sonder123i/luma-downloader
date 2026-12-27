# 安卓首版发行复核 2026-12-27

内部候选 0.1.0-beta.1，版本码 12，最低 Android 12。Debug APK SHA-256 为 `15de9b26c43c85d07304c001c97546ac86708188bba2d9f2b4e69f95e85f8000`。

## 许可

[运行时声明](../../android/RUNTIME-NOTICES.md) 与 [草稿](../../android/src/main/assets/third_party_licenses.txt) 覆盖 166 项 Gradle 坐标，164 项 Apache、2 项 MIT。13 个公开 POM 核对了坐标和许可并记录 SHA-256，14 项使用归档内 Apache 全文比对。MaterialKolor 4.1.1 的 MIT 正文及署名已核对。独立引擎列出四种 ABI 文件，带入 yt-dlp、yt-dlp-ejs、GPL、CPython 和 QuickJS 许可及 OpenSSL 声明。

公开分发仍受阻。需向原生运行包上游核对 libandroid-support、libandroid-posix-semaphore、libcrypt、libc++、libffi、readline、gdbm、ncurses、压缩库等构建来源、版权声明、补丁和对应源码。文件清单不能证明源码齐备。严格生成与 Release 草稿拦截保留。

## 签名、权限和 Lint

- 正式指纹按 [独立登记](../../android/RELEASE.md) 固定到 Gradle 和 Python。未读取密钥，未签新正式包。正式 APK 的签名、合并权限、导出组件与覆盖升级需复核。
- Debug 实际清单为 8 项系统权限及应用内接收器权限，导出脚本逐项检查。外部入口包括 MainActivity、仅调试依赖的 PreviewActivity、要求 DUMP 的 ProfileInstallReceiver。AccountsActivity 和两个传输服务未导出，明文流量及备份已禁用。
- 清理 7 项失效基线记录，3 处使用 KTX。保留 OldTargetApi（目标 API 35，升级需做行为回归）、UsableSpace（按当前可用空间保守预检）、CustomX509TrustManager（局域网配对校验证书有效期及 SHA-256 固定指纹）。未放宽 Lint。另有 1 项 Compose 装箱提示。
- 未接入手机，登录、锁屏、真实切网和下载未验。未更新 dist。

最终分段编译、打包和 Lint 通过。10 项构建策略测试、A11 旧正式包签名比对、新 Debug 签名和对齐、包内声明一致性、104 项局域网回环及服务端断言通过。
