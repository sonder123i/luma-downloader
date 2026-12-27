# 双端发行前审计与 Windows 0.2.0 候选 · 2026-12-27

仅在本地工作树构建。HEAD 为 45347e6，包含未提交修改，当前候选不能仅凭该提交重建。没有打标签、上传、签名、安装或替换 dist。已逐文件核对 dist 的 Windows 0.1.0 和 Android A11 包与各自校验清单相符。

## Windows 候选

| build/win020 下的文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| LumaDownloader-0.2.0-win64-portable.zip | 211877790 | 8bd69443ca4dc3e74cc5b8fee3cdb9f4a64bd85782703a95bed9acbc7d1ee299 |
| Luma-Setup.exe | 146959360 | b8ea646c2dd6824f015180aa27ca51e74fb3f109629a4bea675a52ea32f7b6b2 |

- [更新说明](../../release-notes/v0.2.0.md)。统一品牌、项目、锁文件、安装器中英文与文件版本，保持 preview 渠道和原安装标识。验收脚本从项目读取预期版本。原锁摘要已核对，仅修改项目版本并同步两处固定摘要。测试分别检查 HEAD 和工作树中各自锁文件的字节及固定摘要。
- 发布回归中重现连续加载 QML 引擎后历史页筛选控件无法定位。改为直接继承 LinkButton 并保持按钮参数。通用文件下载中复现 HTTP 长连接在关闭响应后描述符仍有效，修复每跳连接所有权释放，覆盖提前关闭和完整读取。
- release_meta 通过。固定 SOURCE_DATE_EPOCH 为 1767225600，便携包包含 next-ui。使用本机已留存的 Inno Setup 编译器从同一 ZIP 生成未签名 WPF 安装器，文件版本 0.2.0.0。两份产物均已独立复算摘要并写入 SHA256SUMS.txt。
- 发布套件 252 项，补充测试 110 项、局域网及三站契约 17 项、界面和扩展桥接 30 项，共 409 项通过。按发布套件与变更范围验证，未遍历全部历史测试。
- verify_portable 带 --expect-pan123 独立检查通过 28 项。双入口、引擎、中文空格路径、模拟下载及中断恢复均通过。真实 123 账号受阻。报告在 build/win020-check/verify-report.json。
- 隔离临时目录使用校验过的旧便携包创建主题设置、历史和模拟成品，新便携包读取并两次导入智能资源库，仅生成一项记录。旧便携包回读原数据成功。探针在 .tmp/win020-upgrade.py，串行日志位于 .tmp/android-alignment/logs 下的 win020 相关文件。
- 公开前仍需核对实际发布提交与候选的一致性，优先在隔离 Windows 环境验证覆盖安装、启动及卸载保留用户数据。未接触真实用户配置和账号，未实测公网、浏览器加载和手机互联。安装器仅完成编译及静态检查。暂保留 0.1.0 作为回退版本。

## Android 首版

- [此前离线报告](ANDROID-PAGING-RETRY-20261227.md)。aapt2 检查两份 APK，旧 dist 发布包和当前 Debug 均为 app.link.mobile、versionCode 11、0.11.0-a11、targetSdk 35。旧包 minSdk 29，当前 Debug 是 31。当前 Debug 的 SHA-256 为 d281f3431de6b90d071c4d014b7bfbfc6cef280248ef28ce39ab55e65c5c2e61。
- 新增 WAKE_LOCK、FOREGROUND_SERVICE_SPECIAL_USE、CHANGE_WIFI_MULTICAST_STATE，已更新源码安装和权限说明。未更改旧包说明、签名、版本或系统要求。
- 发布前要确定是否保留 Android 10/11 支持，递增版本码，按生产签名生成候选并复核实际权限。仍需验证真机安装升级、锁屏、断网恢复、手停隔离、分集及成品一致性。旧 A11 放行记录仅适用于旧包。保持不操作手机。
