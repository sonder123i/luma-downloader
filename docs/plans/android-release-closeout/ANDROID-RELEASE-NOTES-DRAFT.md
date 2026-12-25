# Luma Downloader · 微光下载器 Android 首版发布说明（0.11.0-a11 / versionCode 11）

> 交付物正式版见 `dist/android/RELEASE-NOTES-ANDROID.md`（若最终复核通过并复制到 `dist/android/`）；在验收未全部闭环前，本文仅为草稿，正式状态以 `CLOSEOUT.md` 为准。

## 包身份与校验

- applicationId：`app.link.mobile`
- versionCode / versionName：`11` / `0.11.0-a11`
- minSdk / targetSdk / compileSdk：`29`（Android 10）/ `35`（Android 15）/ `37`
- 签名：正式密钥库 `luma-release`（RSA-4096，APK Signature Scheme v2）
- 签名证书 SHA-256：`8FCEF3C80D055929E2A69CBF7A022BEA09C28A55788DC00DE83A444703768E1A`
- `debuggable=false`、`testOnly=false`、ZIP 4 字节对齐、内置 `assets/third_party_licenses.txt`（Apache-2.0 全文与 106 个运行时坐标归属）
- 声明权限：`INTERNET`、`ACCESS_NETWORK_STATE`、`FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_DATA_SYNC`、`POST_NOTIFICATIONS`（外加 AndroidX 自动生成的包私有签名权限 `app.link.mobile.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION`）。

## 本版主要能力

- 分享识别与解析：系统 `text/plain` 分享（冷启动/热启动替换草稿，确认后才入队）、剪贴板主动识别、HTTPS 直链、B 站视频（BV/av、指定分 P、画质选择、多选批量）、123 云盘直链与开放平台浏览器、Dropbox 公开文件链接。
- B 站分集多选：默认 0 勾选（预览与勾选分离），支持勾选框/整行点选、按集号或标题筛选（筛选不改变已勾选集合并明示隐藏数量）、范围勾选 `1-3,8`、批量独立画质（自动/1080P/720P/480P）、入队前本地确认单（可取消，取消零入队）、执行中可取消入队，单次最多 50 集，逐集防重复入队与节流请求。
- 下载可靠性：单队列串行传输、暂停/继续、Range + If-Range 精确断点续传、服务端内容变化（ETag 不一致）拒绝错误拼接或重下、仅 Wi-Fi 选项、可选本机 Keystore AES-256-GCM 加密保存直链用于重启后恢复。
- 成品安全发布：MediaStore 发布事务日志（journal）、崩溃/中断自动对账、同名不覆盖（自动 `(1)`/`(2)` 避让）、发布改名冲突自动用已验证本地字节重建、不可恢复检查卡提供用户确认的安全移除出口。
- 后台与通知：前台服务 `dataSync` 承载后台下载，超时触发 `onTimeout` 干净停止并保留断点；拒绝通知权限不影响下载本身。

## 本版封版修复清单

1. 修复发布改名撞 MediaStore `files._data` UNIQUE 约束导致任务永久卡死在「成品待核对」且无任何按钮的死锁（D-PUB-01）。
2. 修复取消解析/重选分集后旧协程把取消异常写成错误状态或覆盖新请求结果。
3. 修复 B 站多选确认单快照竞态（不再误清解析期间新勾选）、并发重复提交、无节流/无取消入口、节流异常被误计为分集失败及旧页码任务身份冲突。
4. 修复双轨合并对带 AAC encoder priming 负起始时间戳音轨误报 `Empty track` 导致合并失败。
5. 修复合并完成判定只看轨道存在导致截断输入/源轨长度不一致被误报成功（增加轨道时长与源轨一致性校验，失败删除半成品）。
6. 修复 B 站 `hdmp4` 720P 单文件格式名被误拒导致降级到 480P；修复 B 站 CDN 拒绝 Android Mobile UA（HTTP 403）；修复合作 CDN（如 `nexitech.cn`）302 防盗链 Referer 适配。
7. 修复多选弹窗与确认单在 200% 大字体下的按钮溢出/被挤出屏幕问题。

## 已知问题与支持范围

- **多选上限**：单次批量确认最多 50 集（超出部分自动截断不提交），批量解析集地址间隔约 350ms；公开大合集请分批操作。
- **真实 123 网盘账号未实测**：123 开放平台接口与异常分类仅通过离线合成响应验证，真实令牌登录/额度限制/大文件下载请以实际账号试用反馈为准。
- **物理真机覆盖有限**：正式签名包仅在 API 29 / 30 / 35 等模拟器上验证（以最终验收报告为准）；物理真机仅有 Android 12（realme RMX2176，ARM64）早期开发测试包的部分证据，尚无 Android 15/16 ARM64 物理真机正式包证据。
- **Android 15 后台 6 小时自然时限**：缩短时限已验证；自然 6 小时验证结果以最终验收报告为准。系统限制 `dataSync` 在前台服务退到后台后累计运行最多约 6 小时（24 小时窗口内），到达时限后会自动暂停并提示打开应用手动恢复，不会丢失已保存断点。
- **直链来源策略**：普通 HTTPS 直链默认不跨域重定向携带 Referer；B 站直链支持跳转至合作 CDN（仅发送根域名 Referer）。
