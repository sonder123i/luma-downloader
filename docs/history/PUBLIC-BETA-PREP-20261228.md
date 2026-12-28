# 公开测试版发布准备审计与 Pre-release 草稿

日期：2026-12-28 · 目标版本：**Windows `v0.2.0` / Android `v0.1.0-beta.3 (14)`** · 状态：**审计完成，待确认签名与发布动作（未推送远端、未修改线上 Release）**

## 一、发布前审计结果

| 审计项 | 状态 | 核验依据 |
|---|---|---|
| 版本号一致 | 通过 | Windows `pyproject.toml`/`uv.lock`/`release_meta.py`/RC3 ZIP = `0.2.0`；Android `build.gradle.kts` = `0.1.0-beta.3`（`versionCode = 14`） |
| 依赖与引擎完整性 | 通过 | `python -B -m link_downloader.release_meta` 返回 `errors: []`、`META_EXIT=0`（19 项锁定 Python 依赖 + `ffmpeg`/`ffprobe`/`deno`/`pan-engine` SHA-256 全匹配） |
| 敏感信息扫描 | 通过 | `git diff -U0` 扫描私钥、AWS/GH token、硬编码 R2/secret 赋值：**0 命中** |
| 开源许可与声明 | 通过 | `android/src/main/assets/third_party_licenses.txt` 已更新至 `0.1.0-beta.3 (14)`，运行时依赖 272 个坐标、**0 未确认**，无 `INTERNAL DRAFT` 阻断；主体 GPL-3.0-or-later |
| 更新机制安全 | 通过 | `android/update/stable.json` 仍安全指向已签名 `0.1.0-beta.2 (13)`，发布正式签名 `beta.3` APK 后再重签并更新，避免破坏线上用户更新 |
| **Android 正式签名** | **阻断（待注入环境变量）** | 当前会话无 `LUMA_ANDROID_KEYSTORE`/`ALIAS`/`STORE_PASSWORD`/`KEY_PASSWORD`/`CERT_SHA256`。现有 RC3 APK (`ea9f90a84007`) 为 Dev 签名 `app.link.mobile.m3verify`，**不可**直接作为公开发布包上传或覆盖正式版 |
| **GitHub 现有发布状态** | 就绪 | `sonder123i/luma-downloader` 上已存在 `v0.2.0` **Draft**、`android-v0.1.0-beta.2` **Pre-release**、`v0.1.0` **Latest**；`gh 2.97.0` 已登录 |
| **工作区临时文件** | 注意 | 根目录有 15 个未跟踪临时文件（`c02_*.json`、`c03_*.json`、`c06_*.json`、`comic_entry.json`、`tmpwebapp-node-modulesprepare.log`），提交前必须排除，禁止 `git add .` |

## 二、已复用的有效本地验收证据

- **Windows RC3 便携包**：`build/m3-rc3/windows/LumaDownloader-0.2.0-win64-portable.zip`（199,161,181 字节，3,588 文件，SHA-256 `3b5a189e26af4b442c5e1a561c2a31ebbc06069a1f2a6ae2b435dd738ac51380`）—— `verify_portable.py --expect-pan123` **全部本地项通过**（55.1s，`WIN_VERIFY_EXIT=0`，`warnings=0`，2,233 份 AppData 元数据无变更）。
- **Android RC3**：`build/m3-rc3/android/link-mobile-dev.apk`（Dev 签名，SHA-256 `ea9f90a840077af4b4c874138fae77f3e88b61d93239756f5b513c481b52cd10`）—— realme 真机修复深浅色底栏发灰与图标裁切，含 320 dp / 1.3 倍字体窄屏加固。
- **M4/M5/M6/M7-1 离线验收**：F07～F10 `14/14`、M5 六类来源 Windows `548/548` + Android `1,333` 断言、M6 `64/64` + 漫画 `28/28` + S16 `45` + `SmartLibraryChecks` `134`、M7-1 `check_lan_sync` `104` + `test_lan_discovery/sync` `20/20` + 幂等/状态查询 `1/1`（均 `EXIT=0`）。

## 三、GitHub Pre-release 发布说明草稿

### Windows `v0.2.0`（更新既有 Draft）

> **微光下载器 Windows v0.2.0（公开测试版）**
>
> **主要更新**
> - 工作台与下载队列增强：支持部分失败仅重试网络项、文件占用与磁盘满引导、失效画质重解析、同条目刷新按分集键保留勾选。
> - 资源库与自动化：完善预设默认作用域（`content_type` 精确匹配优先、错配拒绝、损坏导入拦截），强化命名模板与重名 `rename`/`skip` 安全落盘。
> - 局域网协作（实验）：服务端新增 `POST /v1/handoff` 请求幂等去重与 `GET /v1/handoff/<id>` 鉴权状态查询（不回传原始链接）。
> - 更新器：点击检查/下载即时锁定状态、镜像切换不跨站续传、安装前后台复核大小与 SHA-256。
>
> **安装与校验**
> - 下载便携包 `LumaDownloader-0.2.0-win64-portable.zip`（SHA-256 见同版 `SHA256SUMS.txt`），解压至新目录运行 `Luma.cmd`（经典界面 `Luma-Classic.cmd`）。
> - 本版未做 Authenticode 签名，Windows SmartScreen 可能提示未知发布者。
>
> **已知问题与公测范围**
> - 真实 123 账号、各站点真实公网 L3/L5 与真实媒体库 NFO 导入欢迎在公测中反馈（反馈时请脱敏账号/Cookie/口令/签名链接）。
> - BT、磁力及插件扩展暂缓，不包含在本版正式支持范围。

### Android `android-v0.1.0-beta.3`（新建 Pre-release，不占用 Latest）

> **微光下载器 Android 0.1.0-beta.3（公开测试版 · 版本码 14）**
>
> **主要更新**
> - 修复实时切换深色/浅色模式后底部导航栏发灰与当前选中图标裁切问题。
> - 优化 320 dp 窄屏与 1.3 倍大字体下首页、下载队列标题与筛选/快捷按钮布局。
> - 修复智能资源库 `external` 与 `external_primary` 反向重复收录问题，补充同名同大小异内容隔离保护。
> - 完善清理确认竞态保护（复核队列代次与持久化代次），保留原磁盘文件。
>
> **安装与升级**
> - Android 12 及以上通用包，安装前请对照 `SHA256SUMS.txt` 校验。
> - 正式签名与 `0.1.0-beta.2` 保持一致（`8FCEF3C8...768E1A`），可覆盖升级并保留本地记录。
> - 更新通道仍为 R2 → GitHub，应用内更新失败时可从浏览器兜底。
>
> **已知问题**
> - 320 dp / 1.3 倍字体真机目视复核、真实公网/账号样本及双真机跨路由器局域网传回留待公测收集。
> - 正式签名的 `Luma-0.1.0-beta.3.apk` 与重签后的 `android/update/stable.json` 待维护者注入正式签名环境变量后生成并上传。

## 四、待你确认后执行的发布步骤

1. **整理 Git 提交**（显式路径 `git add`，排除根目录 15 个临时文件），并在发布 `beta.3` 的同一提交中将 `README.md` / `README.en.md` 安装包名从 `Luma-0.1.0-beta.2.apk` 同步为 `Luma-0.1.0-beta.3.apk`。
2. **构建正式签名 Android `0.1.0-beta.3` APK**：注入 `LUMA_ANDROID_KEYSTORE` / `ALIAS` / `STORE_PASSWORD` / `KEY_PASSWORD` / `CERT_SHA256` 后执行 `assembleRelease` + `lintVitalRelease` + 签名指纹/16 KB 对齐/许可核验。
3. **重签更新清单**：更新 `android/update/stable.json` 至 `versionCode=14` / `0.1.0-beta.3`，同步 R2 与 GitHub Pre-release 附件（唯一完整通用 APK + 对应源码清单与 `SHA256SUMS.txt`）。
4. **发布确认**：将 Windows `v0.2.0` Draft 更新附件与说明，新建 `android-v0.1.0-beta.3` Pre-release（均不推送至正式 `Latest` 直至公测完成）。
