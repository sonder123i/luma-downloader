# 参与贡献

感谢关注 **Luma Downloader · 微光下载器**！本项目遵循 [GPL-3.0-or-later](LICENSE)，参与贡献即表示同意遵守 [行为准则](CODE_OF_CONDUCT.md)。

## 提交 Issue 与 PR

- 缺陷与功能建议请使用仓库的 Issue 表单，并先阅读 [.github/SECURITY.md](.github/SECURITY.md) 的脱敏要求；安全漏洞请走私报渠道。
- PR 请填写 [PR 模板](.github/pull_request_template.md) 中的验证项与回滚说明；界面改动请附运行前后截图。

## 开发环境

- **平台**：Windows 10 / 11 x64（桌面端主线）
- **初始化**：在仓库根目录运行 `.\setup.ps1`（自动准备固定版本的 CPython `3.12.16`、`uv.lock` 依赖与 `engines.lock.json` 引擎）。
- **启动**：
  - `.\Luma.cmd` — 微光 QML 工作台（`--next-ui`，主要开发入口）
  - `.\Luma-Classic.cmd` — 经典五页界面（`--classic`，维护兼容）

## 提交前门禁（本地必跑）

```powershell
# 1. 泄漏与敏感信息扫描（必须 0 问题）
.\.venv\Scripts\python.exe scripts\scan_leaks.py

# 2. 环境与引擎离线自检
.\.venv\Scripts\python.exe scripts\check.py

# 3. 文档相对链接与根目录卫生审计（必须 0 问题）
powershell -ExecutionPolicy Bypass -File scripts\workspace_audit.ps1

# 4. Windows CI 分组，使用锁定的项目虚拟环境
.\.venv\Scripts\python.exe -B scripts\windows_test_inventory.py --check
.\.venv\Scripts\python.exe -B scripts\gate.py --suite fast
.\.venv\Scripts\python.exe -B scripts\gate.py --suite fault
# 首次准备可能联网。已有两个锁定缓存时可省略本行。
.\.venv\Scripts\python.exe -B scripts\fetch_engines.py --media-cache
.\.venv\Scripts\python.exe -B scripts\gate.py --suite media

# 5. 核心离线回归（按改动范围补充）
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_QPA_FONTDIR = 'C:\Windows\Fonts'
.\.venv\Scripts\python.exe -m unittest tests.test_setup_uninstall tests.test_next_ui_contracts tests.test_next_ui_motion tests.test_next_ui_integration
```

fast、fault、media 按模块隔离进程。0 表示实跑通过，1 表示失败，2 表示命令错误，3 表示验收不完整。加 --dry-run 只预览。原 --suite ci 对应四组常规 unittest。fault 会终止自建的离屏 Qt 子进程，fault 和 media 都要允许本机回环。media 校验两个缓存 ZIP 后独立解压 FFmpeg、FFprobe、配套 DLL 和 Deno，保留既有工具。真实网盘引擎仅在另行授权的隔离验收中运行。

增删测试模块或改变分组时，先运行 scripts/windows_test_inventory.py 预览。核对 scripts/gate.py、工作流和门禁单测后加 --write 更新[模块清单](docs/plans/engineering-audit/windows-test-inventory.json)，再运行 --check。清单只统计直接调用，不代表行覆盖率。

注意：
- `tests.test_tray_coalesce` 会单独创建 `QApplication`，请单独进程运行，不要和 `tests.test_next_ui_motion` 混跑。
- 本地运行 `tests/test_parity127_*` 套件前，请先执行 `.\.venv\Scripts\python.exe tests\parity127_fixtures\make_assets.py` 生成被 `.gitignore` 忽略的本地测试证书（`*.pem`）。

## 安全与工程红线

1. **严禁提交**任何 Cookie、API Key、Token、`accounts.dat/json`、`settings.json`、`*.sqlite3`、`*.pem/key/pfx` 或大体积构建产物。
2. **严禁弱化** `link_downloader/public_network.py`、`link_downloader/web_media.py` 的 SSRF 公网访问守卫与跳转白名单。
3. **诚实标注验证范围**：区分「离线夹具通过」「真实实机通过」「未验证」，不要把未跑通的真实账号/公网能力写成已通过。
4. **保持小而清晰的改动**：优先补针对性单元测试，确保 QML 运行 **0 警告**；涉及跨模块或数据结构变更请在 PR 描述里写清影响与回滚方式。

## 欢迎贡献的方向

- 站点解析适配与真实脱敏回归样本（B 站 / 小红书 / 抖音 / 快手 / YouTube 等）
- `next_ui` 工作台交互、可访问性、键盘流与高分屏细节打磨
- 便携包体积优化、安装器体验与文档完善
- 真实环境内测反馈（参见 [docs/BETA-TEST-CHECKLIST.md](docs/BETA-TEST-CHECKLIST.md)）
