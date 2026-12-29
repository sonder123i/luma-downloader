# Android 发行说明

普通用户只需 [Android 安装指南](README.md) 中的完整通用 APK。构建步骤见[编译指南](../BUILDING.md#android)。

当前版本为 0.1.0-beta.6（17），升级校验基线为 beta.5（16）（同时核验 beta.4（15）签名连续性）。设置 ANDROID_HOME 和 JAVA_HOME 后，在仓库根目录用项目虚拟环境运行下列预检。只有增加 --candidate 参数才核验新 APK。生成正式更新清单前应保留旧版已签清单用于比对。

```powershell
.venv/Scripts/python.exe -B scripts/check_m2_android.py dist/android-0.1.0-beta.5/Luma-0.1.0-beta.5.apk --candidate build/android-0.1.0-beta.6/release/Link-0.1.0-beta.6-android-release.apk
```

核对公开基线时应检查包名 `app.link.mobile`、版本码 13、签名证书、APK 摘要及同版源码。保留完整的许可材料。切勿把本地签名配置写入仓库。发布前确认源码可随包取得，安卓预发布不要覆盖 Windows 的 Latest 更新入口。

公开预发布标签为 `android-v0.1.0-beta.2`，附件提供唯一通用包 `Luma-0.1.0-beta.2.apk`、同版源码与校验清单。生产更新清单位于 `android/update/stable.json`，R2 同步由 `android-update-r2.yml` 在发布后手动触发。


## 可选增量更新

制作 Android 签名清单时，给现有 `scripts/make_update_manifest.py` 命令追加 `--base-apk "上一版已正式签名的通用包.apk"`，目标仍是新版本的完整签名 APK。两份文件应来自同一包名、渠道和签名体系。签名完成后不再修改 APK。省略参数保持全量发布。

工具从 ZIP 中定位相同的压缩数据，选择最多四段各至少 64 KiB 的连续区段。合计至少占目标包 10% 时，将旧包 SHA-256 和区段偏移写入签名覆盖的可选字段 `androidReuse`。发布前核对清单、完整 APK 和镜像的 HTTP Range 支持。无需发布单独的差分包。旧客户端可忽略该字段，具备此能力的客户端会依次验证清单、基包、重建结果和安装身份。基包不一致走全量，重建摘要不符则重试一次全量。

离线验证使用 `.venv/Scripts/python.exe android/tests/check_android_update.py`。发布前还要在同签名、较低版本的测试设备检查 Wi-Fi 切换、暂停恢复、通知、任务保护、安装授权、升级后说明和更新包清理。
