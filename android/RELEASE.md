# Android 发行说明

普通用户只需 [Android 安装指南](README.md) 中的完整通用 APK。构建步骤见[编译指南](../BUILDING.md#android)。

维护者应核对包名 `app.link.mobile`、版本码 13、签名证书、APK 摘要及同版源码。保留完整的许可材料。切勿把本地签名配置写入仓库。发布前确认源码可随包取得，安卓预发布不要覆盖 Windows 的 Latest 更新入口。

公开预发布标签为 `android-v0.1.0-beta.2`，附件提供唯一通用包 `Luma-0.1.0-beta.2.apk`、同版源码与校验清单。生产更新清单位于 `android/update/stable.json`，R2 同步由 `android-update-r2.yml` 在发布后手动触发。
