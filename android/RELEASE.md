# Android 发行说明

普通用户只需 [Android 安装指南](README.md) 中的完整通用 APK。构建步骤见[编译指南](../BUILDING.md#android)。

当前开发候选为 0.1.0-beta.3（14），未签发。公开基线仍为 beta.2（13）。设置 ANDROID_HOME 和 JAVA_HOME 后，在仓库根目录用项目虚拟环境运行下列预检。只有增加 --candidate 参数才核验新 APK。生成正式更新清单前应保留旧版已签清单用于比对。

```powershell
.venv/Scripts/python.exe -B scripts/check_m2_android.py build/android-0.1.0-beta.2/release/Luma-0.1.0-beta.2.apk --candidate build/android-0.1.0-beta.3/release/Link-0.1.0-beta.3-android-release.apk
```

核对公开基线时应检查包名 `app.link.mobile`、版本码 13、签名证书、APK 摘要及同版源码。保留完整的许可材料。切勿把本地签名配置写入仓库。发布前确认源码可随包取得，安卓预发布不要覆盖 Windows 的 Latest 更新入口。

公开预发布标签为 `android-v0.1.0-beta.2`，附件提供唯一通用包 `Luma-0.1.0-beta.2.apk`、同版源码与校验清单。生产更新清单位于 `android/update/stable.json`，R2 同步由 `android-update-r2.yml` 在发布后手动触发。
