# Android 0.1.0-beta.2 公开发布
- 应用内更新已按真正对标项目 `MoyerZhang-Claude/link-downloader` 主线 `a5bdd54` 实现；媒体下载内核保持不变。
- 版本码 13，唯一完整通用 APK；正式签名包已通过 R8、Lint Vital、16 KB 对齐、v2 签名、权限、包身份和许可核验。
- 生产更新清单 `android/update/stable.json` 固定 ECDSA 公钥验签通过；线路顺序为 R2、GitHub，浏览器仅在应用内更新失败时兜底。
- 本次按公开源码提交、`android-v0.1.0-beta.2` 预发布标签、公开 GitHub 预发布、R2 同步顺序完成；预发布不占用 Windows 稳定版 Latest。
- 同版附件包含唯一 APK、应用源码 ZIP、Git 归档、解析引擎源码、原生源码审查包、预构建原生运行库、对应源码清单和 SHA256SUMS。
- 已复用离线更新清单/篡改拒绝、Kotlin/Java 编译和此前下载内核证据，未重复跑站点或媒体回归。
- 未验范围：真机上的 R2/GitHub 更新下载、锁屏续传、权限返回与系统安装覆盖尚未执行整链路验收。
