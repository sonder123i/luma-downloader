# 12 · 开发工具链与 CI/CD 审计

- 范围：原审计任务第 12 节：GitHub Actions 全部 5 个工作流、Windows/Android 构建入口、Python/uv/引擎/Gradle 依赖、虚拟环境、构建产物验证、版本一致性、Release tag 与源码绑定、缓存、自动发布条件、回滚、可复现性、许可证材料、依赖更新，以及 18 项候选工具评估。
- 基线：`E:/link`，`main` @ `7349831460df991b769a8d0bcbab0643299b51ed`；tag `v0.1.0` → `22bd813`；当前 `pyproject.toml`/`uv.lock`/`brand.py` 版本均为 `0.1.0`；审计日期 2026-12-24。
- 方法：只读审查配置文件、脚本与文档；用 `.venv` Python 计算锁文件/配置摘要、统计测试引用，查看现有 `dist/LumaDownloader-0.1.0-win64-portable.zip` 中央目录中的许可证条目。**未触发任何工作流、未修改任何工作流/脚本/配置、未联网访问 GitHub/R2、未重新构建或重装软件。**
- 机器可读：`docs/plans/engineering-audit/data/tool-evaluation.csv`；发现编号 `CICD-001`～`CICD-014`（在 `.tmp/engineering-audit/parts/findings-AI-03.json`）。

## 1. 结论摘要

1. **P1 发布门禁缺口**：Release 发布前不要求真实 `Luma-Setup.exe` 的安装/卸载验收；完整验收只在手动 `acceptance-install.yml` 中，且验收脚本/工作流硬编码版本 `0.1.0`（`CICD-001`、`CICD-003`）。
2. **P1 测试门禁缺口**：CI 仅跑 15/194、Release 仅跑 16/194 个测试模块（详见 05 号报告 `TEST-001`）。
3. **版本绑定已修且有保护**：`release.yml:33-81` 显式 checkout 目标 tag、校验 HEAD == tag commit == 远端 tag commit，并核对 `pyproject.toml`/`brand.py` 与 tag 基础版本一致；`release_meta.py` 对三份锁/配置文件的字节摘要与已安装依赖做预检。但仍存在多处硬编码 `0.1.0`（安装器字符串/验收脚本）和 `release_meta` 摘要与 Dependabot 更新脱节（`CICD-002`、`CICD-003`）。
4. **Android 构件链未达到可持续 CI 水平**：无 committed Gradle wrapper、无依赖锁定/验证、无 Android CI job、`lint { abortOnError = false }`（`CICD-006`、`CICD-007`）。
5. **可复现性边界**：便携 ZIP 通过 `SOURCE_DATE_EPOCH` + 归一化时间 + 摘要清单设计为可复现；安装器链路使用本机 `csc.exe`/ISCC 且未验证重复构建一致性（`CICD-014`）。许可证材料 Windows 侧较完整（dist 包内 71 个 `licenses/` 条目），Android 完全缺失且 Windows 清单未自动核对（`CICD-013`）。

## 2. GitHub Actions 工作流盘点

| 工作流 | 触发 | Runner/超时/权限 | 实际步骤（关键） | 评估 |
|---|---|---|---|---|
| `ci.yml` | `push` main、`pull_request` main | `windows-latest` / 15 min / `contents: read` | checkout v4 → setup-python 3.12 → pip 安装 `uv==0.13.13` → `uv sync --locked` → `scan_leaks.py` → 内联 workspace audit（非脚本）→ 4 个安装/更新 unittest → Inno stub 编译/静默安装/卸载/数据哨兵冒烟 → 3 个 `test_next_ui_*` → `test_tray_coalesce` 独立进程 → 7 个 `test_upstream_parity_*` | 无缓存；无 `scripts/check.py`、`release_meta`；测试仅 15 模块；Python 用浮动的 3.12 小版本；内联审计与脚本分叉；Inno runner 没预装时 `choco install` |
| `release.yml` | push tag `v*`；`workflow_dispatch`（输入 tag/channel） | `windows-latest` / 30 min / `contents: write` | checkout 指定 tag（`persist-credentials:false`, `fetch-depth:0`）→ tag/HEAD/远端 tag/版本一致性校验 → 要求 `release-notes/<tag>.md` → `setup.ps1`（bootstrap Python/引擎/check.py）→ `scan_leaks` → `release_meta` → 16 个 unittest → build_portable → ISCC 要求存在 → build_inno_setup → verify_portable --expect-pan123 → SHA256SUMS → 可选签名清单（Secrets 未配置则跳过）→ 可选 R2 镜像（`continue-on-error:true`）→ `gh release create` | 源码绑定严格；但未跑真实安装验收、未跑完整测试；手工 dispatch channel 默认值有误发布风险（`CICD-005`）；无 concurrency；发布后无回滚流程 |
| `acceptance-install.yml` | 仅 `workflow_dispatch`，且 `github.ref == refs/heads/main` | `windows-latest` / 45 min / `contents: read` | `uv sync --locked --managed-python` → `fetch_engines.py` → `build_channels.ps1` → build_portable → build_inno_setup `--version 0.1.0` → verify_portable → `acceptance_install_check.py`（静默安装/启动/种子数据/卸载/注册表/数据哈希） | 内容有价值但仅手动、未与 Release 绑定、版本硬编码；不会在 PR/tag 自动运行 |
| `r2-preflight.yml` | 仅手动，main 分支 | `windows-latest` / 10 min / `contents: read` | 仅安装 `pycryptodomex==3.24.2`；注入 R2 变量/Secrets；`publish_r2_mirror.py --preflight` 只做 ListObjectsV2 只读核对；缺配置/凭据直接失败 | 设计符合最小权限/只读；真实端点未验证（`docs/R2-MIRROR.md` 记录）；本次未运行 |
| `r2-smoke.yml` | 仅手动，main 分支 | `ubuntu-latest` / 10 min / `contents: read` | 安装 pycryptodomex；`r2_smoke_test.py upload` 上传 64 KiB 合成对象到 `smoke/`，再 `verify` 校验全量 GET/Range 206/分段 SHA-256 | 仅烟雾且手动；真实 R2 未验证；只在 main 分支允许运行 |

共性观察：
- 所有工作流均未固定第三方 actions 到 commit SHA（使用 `actions/checkout@v4`、`actions/setup-python@v5`），由 Dependabot 的 github-actions 生态跟踪；无 `actions/cache`。
- Secrets 隔离设计较严谨：checkout `persist-credentials:false`；R2 凭据仅进入 R2 步骤，签名私钥仅进入签名步骤并在 `finally` 删除临时文件；Release 步骤只有 `github.token`（`docs/R2-MIRROR.md:42-48`）。
- `release.yml` 与 `ci.yml` 各自运行测试但无 `needs`/结果复用；Release 在自己 checkout 的 tag 提交上重跑，避免依赖不可信分支状态，但集合不完备。

## 3. Windows 构建入口与发布链路

| 入口 | 作用 | 关键事实/证据 |
|---|---|---|
| `setup.ps1` | 安装固定 `uv==0.13.13`、`uv sync --locked --managed-python`（读 `.python-version`=3.12.16）、`fetch_engines.py`、`build_channels.ps1`、`scripts/check.py` | `setup.ps1:4-33`；`setup.ps1` 没有新版本号硬编码 |
| `scripts/fetch_engines.py` + `engines.lock.json` | 下载两个锁定归档（上游 `LinkDownloader-2.8.1-windows.zip`、`deno-x86_64-pc-windows-msvc.zip`），校验 sha256 后按锁定 members 抽取 | `engines.lock.json:1-25`；`fetch_engines.py:13-64`；无重试机制，失败即抛错 |
| `scripts/build_channels.ps1` | 下载 NuGet `microsoft.web.webview2.1.0.3537.50.nupkg`，SHA-256 硬编码校验，提取 DLL/NOTICE/LICENSE 并用系统 `csc.exe` 编译 `LumaChannels.exe`、`LumaSites.exe` | 版本与哈希在脚本内（`:3-11`），不在 `engines.lock.json`；`.tools/channels` 为 `--include-next-ui` 可选输入 |
| `scripts/build_portable.py` | 组装便携 ZIP：校验 Python 3.12.16 运行时/锁文件摘要/已安装依赖版本/引擎/通道资产 → 复制 `link_downloader`、资源、`licenses/` → 写 `build-info.json`（`SOURCE_DATE_EPOCH`）、`normalise_times`、`SHA256SUMS.txt` | `build_portable.py:614-696,728-760,840-944`；损坏输入时在触碰输出前失败 |
| `scripts/build_inno_setup.py` + `build_modern_ui.py` + `luma_installer.iss` + `LumaInstallerUI.cs` | 从便携 ZIP 解压 → 编译现代卸载器壳 → ISCC 用 `lzma2/max` 生成 kernel（`Luma-Setup-kernel.exe`）→ 用 .NET Framework 4 `csc.exe` 将 kernel 嵌入最终 `Luma-Setup.exe` 并删除中间 kernel | `build_inno_setup.py:153-228`；`build_modern_ui.py:26-31,89-142`；安装器 AppVersion 默认 `0.1.0`，UI 主版本文本来自 `installer_strings.json` 硬编码 `v0.1.0`（`CICD-003`） |
| `scripts/verify_portable.py --zip ... --expect-pan123` | 独立验证 ZIP：成员路径/符号链接、SHA256SUMS、布局/静态清单、运行时与包内导入来源、无用户数据、启动/引擎/worker/QML 工作台/pan123 套件/SSRF/回环媒体/重开/启动器；报告含 `blocked`、`failures` | `verify_portable.py:212-346,429-565,566-765,884-1430`；只有 FAIL 才退出 1，BLOCKED 仍 0（已由 `CICD-001`/`TEST-003` 记录语义问题） |
| `scripts/acceptance_install_check.py` | 真实安装包静默安装/版本探测/启动/种子数据/卸载注册项/数据哈希/Uninstall 清理 | 手动工作流使用；硬编码 `0.1.0`（`:228-230`）；维护路径与注册项跑在 `%LOCALAPPDATA%` 真实用户目录结构，必须只在隔离 runner 使用 |
| `link_downloader/release_meta.py` | 发布前只读预检：`INPUTS` 固定 sha256（`pyproject.toml`、`uv.lock`、`engines.lock.json`），版本一致，CPython 3.12，已安装依赖与 `uv.lock` 对比，引擎归档/成员 sha256 | 当前三份实际摘要与 `INPUTS` 一致；Release 执行、CI 不执行（`CICD-002`） |

## 4. Android 构建入口

| 项目 | 现状 | 证据 |
|---|---|---|
| 构建脚本 | `android/build.py`：解析 `ANDROID_HOME`（或 `android/local.properties`）→ 要求 Build Tools 36.0.0；要求 `JAVA_HOME`（JDK 21 注释）；定位 Gradle：`android/gradlew.bat` → `GRADLE_HOME` → `~/.gradle/wrapper/dists/gradle-9.4.1-bin/*` → PATH；生成 `.tmp/a01/debug.keystore`（密码硬编码为开发用）→ `assembleRelease/Debug --no-daemon` → 复制到 `build/a11/Link-A11-android.apk` → `apksigner verify` + `zipalign -c 4` | `android/build.py:12-33,36-55,58-103` |
| Gradle/AGP/Kotlin | AGP `9.1.0`、Compose 插件 `2.3.10`、compileSdk 37、targetSdk 35、minSdk 29、versionCode 11、versionName `0.11.0-a11`、Java/Kotlin JVM 11；Compose/material3 等 13 个依赖硬编码；`lint { abortOnError = false }`；Release 使用开发签名 `signingConfigs.dev`（`.tmp/a01/debug.keystore`） | `android/build.gradle.kts:3-20,46-70,79-92`；`android/README.md:3,58-72` |
| Wrapper/锁定/CI | `android/` 无 `gradlew.bat`/`gradlew`/`gradle-wrapper.properties`，无 `gradle.lockfile`/`verification-metadata.xml`；`.github/workflows` 无 Android 构建或测试 job | 目录清单与 `grep android .github/workflows` 无结果；`CICD-006` |
| 离线测试 | `check_parser.py`、`check_range.py`、`check_a08.py`、`check_a09.py`（纯 Java 断言，非 JUnit）；无模拟器自动化 | `android/tests/`；`TEST-007` |
| 证据状态 | `android/checks.json` 为 A10（`version_code: 10`、APK 哈希、237 断言离线结果、模拟器记录、unverified 列表），非 A11；`android/build.py` 产物目录已为 `build/a11` | `android/checks.json:1-89`；`TEST-006` |

## 5. 依赖管理、虚拟环境与引擎锁定

| 对象 | 现状 | 评价/缺口 |
|---|---|---|
| Python 直接依赖 | `pyproject.toml:7-13` 精确固定：`PySide6-Essentials==6.12.0`、`yt-dlp[default,curl-cffi]==2026.11.23`、`yt-dlp-ejs==0.8.0`、`qrcode==8.2`、`zxing-cpp==3.2.2`；要求 `>=3.12,<3.13`；`[tool.uv] package=false`、仅 win32 AMD64 | 固定明确；无 dev/test 依赖组（无 pytest/ruff/coverage） |
| `uv.lock` | 21 个 package 条目（含项目 `link-download-desktop 0.1.0` 与仅非 CPython 使用的 `brotlicffi`）；项目声明与 pyproject 一致 | 项目 `.venv` 实测 19 个已安装发行包，与 `release_meta.locked_dependencies` 排除 `brotlicffi` 后一致（本轮读取 `importlib.metadata` 核对）；`uv.lock` 被 `release_meta` 固定摘要保护（`CICD-002`） |
| Python 运行时 | `.python-version` = `3.12.16`；`setup.ps1` 与 `acceptance-install.yml` 用 `uv sync --locked --managed-python`；`release.yml` 经 `setup.ps1` 使用 3.12.16；`ci.yml` 用 `setup-python` 的浮动 `3.12` | 只有 CI 补丁版本不锁定（`CICD-012`）；便携包 CPython 由 `.tools/python` 验证 |
| uv 版本 | `setup.ps1:6`、`ci.yml:33`、`acceptance-install.yml:52` 均装 `uv==0.13.13` | 已固定；每次 CI 重新 pip 安装且不缓存（`CICD-011`） |
| 引擎/第三方二进制 | `engines.lock.json` 固定两个归档 URL + sha256 + members（pan-engine/FFmpeg 7 DLL/Deno）；`release_meta.verify_engine_files` 与 `build_portable.validate_build_inputs` 校验归档与提取文件摘要；`THIRD-PARTY-NOTICES.md` 记录版本/commit 来源 | 锁定强；WebView2 `1.0.3537.50` 与 SHA 仅在 `build_channels.ps1` 内；无自动升级 PR（`CICD-004`） |
| Android Gradle 依赖 | 13 个依赖版本硬编码（`build.gradle.kts:79-92`）；AGP/Kotlin 插件版本硬编码 | 无 wrapper、无 lockfile/verification metadata、Dependabot 未覆盖 gradle（`CICD-004`、`CICD-006`） |
| Dependabot | `.github/dependabot.yml` 配置 `github-actions` 与 `uv`，每周、commit 前缀 `ci`/`deps`；uv 限开 3 个 PR | 已采用；缺 gradle/engines；uv 更新会触发 `release_meta` 摘要问题（`CICD-002`） |

## 6. 构建产物验证、版本一致性与 Release 绑定

**版本一致性（当前 0.1.0 基线）**：

| 位置 | 当前值/来源 | 是否由 release 校验 |
|---|---|---|
| `pyproject.toml:3`、`uv.lock:99-101` | `0.1.0` | `release_meta` 校验 pyproject+uv.lock 与 `brand.VERSION` 一致；`release.yml:75-81` 校验 pyproject/brand 与 tag base 一致 |
| `link_downloader/brand.py:10` | `VERSION="0.1.0"`、`CHANNEL="preview"`、`RELEASE_LABEL="未签名测试版"` | 是（release.yml） |
| `scripts/build_portable.py:748-755` | 从 pyproject 读取 version 生成 `LumaDownloader-0.1.0-win64-portable.zip` | 是（构建时） |
| `scripts/luma_installer.iss:15`、`build_modern_ui.py:148` | 默认 `AppVersion "0.1.0"` / `--version default 0.1.0` | release/acceptance 显式传 version；**默认值/其他调用可能漂移** |
| `scripts/installer_strings.json:5,48,74,117` | `"version": "v0.1.0"`、升级完成文案含 `v0.1.0`（中/英） | **未被 release 校验**；UI 主界面 `LumaInstallerUI.cs:1284` 使用该文案 |
| `scripts/acceptance_install_check.py:228-230`、`.github/workflows/acceptance-install.yml:75` | 硬编码检查 `version=0.1.0` / 传 `--version 0.1.0` | **未被 release 校验**，下个版本必改（`CICD-003`） |
| `android/build.gradle.kts:18-19` | `versionCode 11` / `0.11.0-a11` | 独立实验端，未接入发布；checks.json 仍旧 A10 |

**Release tag 与源码绑定（已验证为强约束）**：`release.yml:33-82` 依次校验：checkout ref 取输入 tag 或触发 ref（`fetch-depth: 0`）；tag 格式 `^v\d+\.\d+\.\d+(-[A-Za-z0-9.-]+)?$`；`HEAD == git rev-parse <tag>^{commit}`；tag push 时 `HEAD == GITHUB_SHA`；远端 `refs/tags/<tag>^{}` 指向提交与 HEAD 一致；tag base 版本与 `pyproject.toml`、`brand.py` 一致。`make_update_manifest.py` 接收 `--source-sha <head>` 写入清单 `sourceSha`（`release.yml:150,173`），`gh release create --target <source-sha>`（`:296`）。当前 `v0.1.0` 本地 tag 指向 `22bd813`，`main` 已在其后 3 个提交 `7349831`，因发布只能按 tag checkout，手动 dispatch `v0.1.0` 仍构建 `22bd813`，不会用 main 新提交。局限：未校验 tag 是否在 main 分支可达；未要求 CI 对该 SHA 成功（因为 release 自己重跑子集）。

## 7. 缓存、自动发布条件、回滚、可复现性、许可证、依赖更新

| 维度 | 现状 | 发现/建议 |
|---|---|---|
| 构建缓存 | 工作流无 `actions/cache`；CI 每次 pip 安装 uv、`uv sync --locked`，Inno 缺失时 choco 安装；acceptance 每次 fetch engines/build_channels | `CICD-011`（P3）：缓存 uv cache 目录即可，无需缓存 `.venv`；不要改变门禁语义 |
| 自动发布条件 | tag push `v*` 自动发布；或手动 `workflow_dispatch`（tag 必填，channel 默认 stable）。自动 tag 路径按 tag 含 `-` 推断 test 并加 `--prerelease`；手动路径因输入非空优先用输入 | `CICD-005`（P2 RISK）：手动发布 prerelease tag 使用默认 stable 会发布为正式 Release/stable 清单；应统一由 tag 推导或检测矛盾即拒绝 |
| 发布前门禁 | Release 仅 `release_meta` + 16 unittest + `verify_portable`；不要求真实安装验收、不跑 CI 全部门禁 | `CICD-001`（P1）、`TEST-001`（P1） |
| 回滚能力 | 无回滚工作流/渠道清单回退脚本；R2 不提供 DELETE、旧版本需人工清理（`docs/R2-MIRROR.md:54`）；客户端 `update_manifest` 在 `require_newer` 下拒绝更低/相同 versionCode（`update_manifest.py:144-148`）；旧 tag/assets 保留，但无成文 Release 撤回/降级 runbook（仅有数据回退/引擎回退说明） | `CICD-009`（P2 RISK）：补负责人确认的回滚 runbook（主策略建议前滚修复版本、数据备份、渠道清单保留/重签、GitHub 预发布/隐藏、R2 人工清理权限与不得自动删除） |
| 可复现性 | 便携包：固定 `SOURCE_DATE_EPOCH=1767225600`（release/acceptance env）、`build-info.json` 时间取 epoch、`normalise_times`、SHA256SUMS；输入锁摘要由 `release_meta` 固定。安装器：`build_modern_ui.py` 取本机 `Framework64\v4.0.*\csc.exe`（无 `/deterministic` 参数），ISCC 构建无时间戳/版本记录，无重复构建哈希对比；`make_update_manifest.py` 的 `publishedAt` 是签名时刻（预期） | `CICD-014`（P3 RISK）：文档明确只对便携 ZIP 声称可复现；安装器记录 csc/ISCC 版本并做一次同环境重复构建对比，或调整表述。`ci.yml` 的浮动 3.12 与 `.python-version` 3.12.16 不一致也降低 CI 代表性（`CICD-012`） |
| 许可证材料 | Windows：`THIRD-PARTY-NOTICES.md`（盘点日期 2026-12-23）列 FFmpeg/pan-engine/Deno/CPython/Qt/PySide6 与 19 个 Python 包，写明对应源码 commit/构建边界；`build_portable.py` 生成顶层 `licenses/`（复制项目 LICENSE、THIRD-PARTY-NOTICES、`third_party/license_texts`、dist-info LICENSE/NOTICE、上游 ffmpeg LICENSE 与 README）；本轮只读查看 `dist/LumaDownloader-0.1.0-win64-portable.zip` 目录，含 71 个 `licenses/` 条目（含 `ffmpeg-LICENSE.txt`、`ffmpeg-build-info.txt`、Qt LGPL/GPL、Deno、CPython、Python 包许可证/NOTICE）。Android：`THIRD-PARTY-NOTICES.md:47` 明确 Gradle/Kotlin/AndroidX 传递依赖未生成清单 | Windows 材料较完整但手工清单无自动一致性校验、无 SBOM；Android 对外分发前必须补许可证/依赖清单（`CICD-013`，P2）。不构成法律意见 |
| 依赖更新 | Dependabot 已覆盖 `github-actions` 与 `uv`；无自动引擎升级（`docs/ENGINE-UPGRADE.md` 为人工流程），无 gradle 覆盖 | `CICD-004`（P3）：保留 Dependabot，Android 正式开发前增加 gradle 配置；`CICD-002`（P2）：把 `release_meta` 预检接入 CI，避免 uv 更新 PR 在合并后才让发布失败 |

## 8. 候选工具评估（每项回答 7 问）

完整逐项字段（是否已有相同能力、解决什么问题、维护成本、历史告警、仅查新增修改、渐进引入、现在是否值得、建议、证据、理由）见 `docs/plans/engineering-audit/data/tool-evaluation.csv`。要点：

| 工具 | 已有相同能力？ | 解决的具体问题 | 维护成本 | 历史告警证据 | 仅查新增/修改？ | 渐进引入？ | 现在值得？ | 结论 |
|---|---|---|---|---|---|---|---|---|
| Ruff | 否（仅临时 compileall，无 linter/formatter） | 未定义名/未使用导入/明显错误；历史 QTimer 缺失导入只在运行期暴露（`CHANGELOG.md:24`） | 低-中（默认规则/格式化会产生大量 diff） | 未取证（未运行；需先统计） | 支持 | 可以（先仅 `F,E9` 窄规则、不格式化） | 条件性 | 仅 `dev.ps1 check` 对变更文件跑窄规则；不引入 formatter |
| Pyright / mypy | 否（无类型检查，大量动态 Qt/QML 桥接） | 协议字段/签名漂移 | 中-高（stub/注解成本） | 未取证（预计告警多） | 部分支持 | 仅纯协议模块试点 | 否 | 延后；最多对无 Qt 的纯规则模块试点 |
| pytest | 部分（193/194 模块用 unittest） | 更强筛选/xdist/--lf | 低-中（第二套运行器） | 不适用 | 支持 | 可与 unittest 共存 | 否 | 保持 unittest；由 dev.ps1 做选择，不引入重叠运行器 |
| coverage.py | 否（无配置/依赖/历史数据） | 量化测试盲区 | 中（插桩/基线/全量耗时） | 尚无基线 | 支持 | 先一次性核心基线 | 延后 | 不设百分比门禁；对核心模块跑一次基线留档 |
| import-linter | 否（无分层约束） | 防止架构边界继续退化 | 中-高（需先定分层与清理存量） | 未取证 | 部分 | 不宜先做 | 否 | 待 controller 拆分边界确定后再为最小契约引入 |
| Android Lint | 部分（AGP 自带 lint，但 `abortOnError=false`，build.py 不运行） | Manifest/权限/API/资源等官方静态问题 | 低（内置任务） | 未取证（无报告） | 支持（Gradle 任务） | 可以（report-only+baseline→只 error 失败） | 是（条件性） | 先报告/baseline，稳定后对 error 失败；正式 Android 阶段纳入 CI |
| detekt | 否 | Kotlin 复杂度/坏味道 | 中（新增插件/基线） | 未取证（Kotlin 仅 7 文件） | 支持 | 可以 | 否 | 规模太小，暂不引入 |
| ktlint | 否（仅 code.style 属性） | 格式一致性 | 低-中（一次性全量格式化 diff） | 未取证 | 支持 | 可以 | 否（可延后） | 正式 Android 开发起步时再格式化并检查改动文件 |
| JUnit | 否（现有 9 个纯 Java main 类检查） | 标准断言/报告/IDE/Gradle 集成 | 中（移植+test 依赖+sourceSets） | 不适用 | 支持 | 逐个迁移 | 条件性 | Android 正式开发/CI 启动时值得；当前脚本可继续 |
| Compose UI Test | 否（仅人工模拟器 + fixture） | UI 交互回归 | 高（模拟器/脆性/耗时） | 不适用 | 部分 | 先 1-2 个冒烟 | 否 | 无 Android CI 与稳定产品前不引入 |
| Macrobenchmark | 否 | Android 性能基线 | 中-高（设备/环境） | 不适用 | 不适用 | 产品稳定后 | 否 | 原型期无稳定目标与 Android 性能基线，暂不引入 |
| Gradle Version Catalog | 否（版本硬编码） | 集中依赖版本 | 低 | 不适用 | 不适用 | 可以 | 否 | 单模块 13 依赖收益小；优先 wrapper/依赖锁定 |
| pre-commit | 部分（CI 已有扫描，本地手动） | 提交前拦截 | 低-中（每克隆安装、多 bot 易绕过） | 不适用 | 支持 | 可以 | 否 | 用 dev.ps1 check + CI；不新增 hook 框架 |
| Dependabot | 已有（`.github/dependabot.yml`） | 自动更新 Actions/uv | 低 | 不适用 | 不适用 | 已有 | 已有，建议补强 | 保留；增加 gradle（Android 前）并联动 release_meta 摘要 |
| Renovate | 部分重叠（Dependabot 已覆盖两生态） | 更多生态/策略 | 中（外部应用/配置） | 不适用 | 不适用 | 不必要 | 否 | 不引入第二套依赖更新工具 |
| GitHub Actions Cache | 否（无缓存） | 复用 uv 缓存/安装、缩短 CI | 低（key/容量） | 不适用 | 不适用 | 先缓存 uv cache | 是（低成本） | 只缓存 uv cache（key 含 uv.lock），不缓存 .venv |
| 依赖清单生成工具（SBOM/许可证） | 部分（手工 THIRD-PARTY-NOTICES + 自动 dist-info 复制；无校验/SBOM；Android 无） | 依赖/许可证漂移、Android 分发材料 | 中（格式/流程/版本） | 不适用 | 支持 | 先轻量校验脚本→Android 清单 | 条件性 | Windows 先做小脚本一致性校验；Android 正式分发前补齐清单；不急于完整 SBOM 平台 |
| 自动生成发布说明 | 部分（人工 `release-notes/<tag>.md` + CHANGELOG，release 强制文件存在） | 减少人工整理提交摘要 | 低 | 不适用 | 不适用 | 可作附录 | 否（不建议替代人工） | 保留人工用户向说明；可选追加自动提交摘要 |

## 9. 建议优先级（跨报告引用）

| 优先级 | 建议 | 对应发现 |
|---|---|---|
| P1 | Release 发布前增加真实产物隔离安装/卸载检查（或强制前置 acceptance 成功）；去掉验收脚本/工作流的 0.1.0 硬编码 | `CICD-001`、`CICD-003` |
| P1 | CI/Release 门禁扩充到核心可靠性与回归测试，Release 不少于 CI 核心集 | `TEST-001` |
| P2 | Release 与依赖更新联动：CI 跑 `release_meta`，文档化锁更新需同步 `INPUTS`；Dependabot 保留并逐步补 gradle | `CICD-002`、`CICD-004` |
| P2 | 修正手动 dispatch channel 推导，禁止 prerelease tag 被发布为 stable | `CICD-005` |
| P2 | Android 构建工程化：提交固定 wrapper、依赖锁定/验证、开启 lint 报告/失败门禁、增加离线 JVM CI job、后续评估 JUnit | `CICD-006`、`CICD-007`、`TEST-007` |
| P2 | 泄漏扫描范围补 `tests/` 等目录并说明边界；统一 workspace audit 实现 | `CICD-008`、`CICD-010` |
| P2 | 编写并演练 Release 回滚 runbook（前滚策略为主、保留清单/备份、R2 人工边界） | `CICD-009` |
| P2 | 许可证/依赖清单：Windows 加摘要一致性校验，Android 分发前补清单；明确安装器可复现性边界 | `CICD-013`、`CICD-014` |
| P3 | CI 增加 uv cache；CI Python 精确为 3.12.16；非必要工具（pytest/coverage 门禁/detekt/ktlint/Renovate/pre-commit 等）按评估表延后或不引入 | `CICD-011`、`CICD-012`、`tool-evaluation.csv` |

## 10. 未取证与阻塞

- 未连接 GitHub API/读取 Actions 远端运行日志或耗时；未确认远端 Secrets/Variables 实际配置状态（按仓库文档与 workflow 静态代码判断）。
- 未触发 release/acceptance/r2 工作流；真实 R2、签名清单生成、真实 Secrets 未验证（与 `docs/R2-MIRROR.md:68-74` 记录一致）。
- 未重新构建安装器/便携包，未实测安装器可复现性；`dist/` 文件只做了 ZIP 目录级只读查看（71 个 licenses 条目），未逐文件校验哈希。
- Android 未构建、未运行 Gradle/lint/模拟器；JDK/Gradle 版本要求来自 `android/README.md` 与 `android/build.py` 注释，未在本轮验证环境可用性。
