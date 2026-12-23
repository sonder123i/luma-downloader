# R2 镜像发布与防护（2026-12-23）

更新镜像使用已配置的 Cloudflare R2 公开源 `LUMA_MIRROR_BASE_URL`（`luma-releases` 的 `r2.dev` 地址）。GitHub Releases 始终是主发布源，R2 只做可选镜像；本轮仅离线模拟验证，未读取真实密钥、未调用真实 R2、未推送、未打 tag、未发版、未启用付费服务。

## 发布流程与不变量

1. [release.yml](../.github/workflows/release.yml) 先构建、验证便携包与安装包并生成 `SHA256SUMS.txt`。
2. 签名步骤生成两份清单：`build/release/<channel>.json` 为不含 R2 地址的基线清单；`build/release/<channel>.r2.json` 为包含 `https://<LUMA_MIRROR_BASE_URL>/<prefix>/<tag>/Luma-Setup.exe` 的候选清单。候选清单签名失败只告警并继续用基线清单。
3. `scripts/publish_r2_mirror.py` 在联网前重新用仓库固定公钥验签候选清单，并用清单中的 `size` / `sha256` 校验安装包；只允许文件名 `Luma-Setup.exe`。验签或校验失败立即中止镜像发布。
4. 仅上传三个对象，全部位于专用前缀下：`<prefix>/<tag>/Luma-Setup.exe`、`<prefix>/<tag>/<channel>.json`、`<prefix>/<channel>.json`。每次 PUT 后立即 HEAD 核对大小、`x-amz-meta-sha256` 与标准存储；核验失败则跳过镜像。
5. R2 步骤 `continue-on-error: true`。缺凭据、缺配置、用量异常或无法核实、超限、上传失败、上传后核验失败都输出 `published=false` 并告警；GitHub Release 使用基线清单，绝不发布指向未核验对象的 R2 链接。只有 `published=true` 时才把候选清单覆盖为 GitHub Release 附件。
6. 客户端 [updater_bridge.py](../link_downloader/next_ui/updater_bridge.py) 保留 Range 安全断点续传与有限退避；选中镜像发生网络/传输错误时按顺序回退 GitHub，清单验签失败或安装包大小/SHA-256 校验失败立即中止，不再回退。

## 配置项与最小权限

| 名称 | 类型/值格式或默认 | 说明 |
| --- | --- | --- |
| `LUMA_MIRROR_BASE_URL` | 仓库 Variable，已配置 | `luma-releases` 桶的 `r2.dev` 公开只读根地址，格式 `https://pub-<hash>.r2.dev`；仅 HTTPS、根路径、无用户信息/查询串；脚本拼接 `/<prefix>/<tag>/Luma-Setup.exe`，不可填 S3 endpoint |
| `LUMA_R2_ENDPOINT` | 仓库 Variable，必填 | R2 S3 API 端点 `https://<account_id>.r2.cloudflarestorage.com`；仅 HTTPS、根路径、无查询串，主机必须为 `*.r2.cloudflarestorage.com`；缺失或不符则跳过镜像 |
| `LUMA_R2_BUCKET` | 仓库 Variable，固定 `luma-releases` | 脚本硬校验仅允许 `luma-releases`，其它值跳过镜像 |
| `LUMA_R2_ACCESS_KEY_ID` | GitHub Secret，必填 | R2 API Token 的 Access Key ID；非空、无首尾空白，只给 `luma-releases` 桶 |
| `LUMA_R2_SECRET_ACCESS_KEY` | GitHub Secret，必填 | 对应 Secret Access Key；非空、无首尾空白；脚本与日志不输出 |
| `LUMA_R2_PREFIX` | 仓库 Variable，建议 `releases` | 默认 `releases`；单段 `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`，不含 `/` 或 `..`；`smoke` 保留给烟雾测试且发布镜像禁止使用；清单 URL 与上传前缀必须一致 |
| `LUMA_R2_MAX_OBJECT_BYTES` | 默认 `314572800`（300 MiB） | 正整数，单对象上限；安装包或清单超限即停传 |
| `LUMA_R2_MAX_TOTAL_BYTES` | 默认 `1073741824`（1 GiB） | 正整数，专用前缀总用量上限；当前或预计超限即停传 |
| `LUMA_R2_WARN_TOTAL_BYTES` | 可选 | 正整数且不超过总上限；未设时按 `LUMA_R2_WARN_RATIO` 计算 |
| `LUMA_R2_WARN_RATIO` | 默认 `0.8` | 预警阈值占总上限比例，范围 `(0, 1]` |
| `LUMA_R2_RETAIN_VERSIONS` | 默认 `3`，范围 1..3 | 最近成功版本保留数量 |
| `LUMA_R2_UPLOAD_ATTEMPTS` | 默认 `3`，范围 1..5 | 单对象上传/HEAD 重试上限 |
| `LUMA_R2_RETRY_BASE_SECONDS` / `LUMA_R2_RETRY_MAX_SECONDS` | 默认 `1.0` / `8.0` | 指数退避基数与上限；403/404 等非瞬态错误不重试 |
| `LUMA_R2_TIMEOUT_SECONDS` | 默认 `60` | 单次 S3 请求超时；workflow 已传入该 Variable |
| `LUMA_UPDATE_SIGNING_KEY_PEM` | GitHub Secret，既有 | 更新签名私钥 PEM；仅清单签名步骤使用，不传给 R2 步骤 |
| `GITEE_REPO_OWNER` | 仓库 Variable，可选 | 既有 Gitee 镜像地址护栏，与本轮 R2 凭据无关 |

最小权限建议：

- R2 桶 `luma-releases` 仅用标准存储（Standard），不配置低频/归档或付费增强功能；`r2.dev` 公开访问仅授予只读，不开放公共写。
- 为发布创建仅限 `luma-releases` 桶的 R2 API Token（Object Read & Write，供 S3 `ListObjectsV2` / `HeadObject` / `GetObject` / `PutObject` 使用）；如控制台支持按前缀收窄则限制到 `releases/`。不要使用 Cloudflare 账户级 API Token、计费、Zone 或 Workers 权限。R2 Token 若只能在桶级授权读写，脚本侧仍不提供 DELETE、拒绝覆盖不同内容版本并限定前缀。
- 脚本没有 DELETE 方法；不覆盖已存在的不同内容版本对象；已有 3 个成功版本时在写入前跳过新增版本并告警人工清理，禁止实际删除。
- 现有更新签名私钥仍只存于 GitHub Secret `LUMA_UPDATE_SIGNING_KEY_PEM`，R2 脚本只读仓库内固定公钥清单，不接触私钥。

## 凭据隔离与无发布联调

- Secrets 只在对应步骤的 `env` 注入：`LUMA_UPDATE_SIGNING_KEY_PEM` 仅进入清单签名步骤并在 `finally` 删除临时密钥文件；`LUMA_R2_ACCESS_KEY_ID` / `LUMA_R2_SECRET_ACCESS_KEY` 仅进入 R2 发布步骤；GitHub Release 步骤仅拿到 `github.token` 与 `published` 输出。Checkout 已设 `persist-credentials: false`，避免把 GitHub 凭据持久化给后续步骤。
- 脚本不打印环境变量、凭据或请求头；`R2Config` 的 `repr` 隐藏 Access Key ID 与 Secret Access Key，告警/原因输出前脱敏；网络请求拒绝重定向并禁用代理，且端点主机必须为 `*.r2.cloudflarestorage.com`，避免 SigV4 头被发往其它主机。Workflow 只向 R2 步骤传入凭据，不向构建、签名清单或 GitHub Release 步骤传递。
- 无发布联调方式：1) 运行离线测试与假传输/假 HTTP 用例；2) 不触发 `release.yml`、tag、push 或任何 GitHub Release；3) 如主对话要用真实凭据做只读联调，可手动触发独立只读预检工作流 [r2-preflight.yml](../.github/workflows/r2-preflight.yml)（Actions → R2 Mirror Read-Only Preflight → Run workflow，必须选 `main` 分支）；该工作流仅 `workflow_dispatch`、`contents: read`、checkout 不持久化凭据，只安装锁定版本 `pycryptodomex==3.24.2` 而不执行构建/打包，仅预检步骤注入 R2 Variables/Secrets，不含签名或发布密钥、不含 GitHub 写权限；缺 `LUMA_MIRROR_BASE_URL` / `LUMA_R2_ENDPOINT` / `LUMA_R2_ACCESS_KEY_ID` / `LUMA_R2_SECRET_ACCESS_KEY` 时明确 `Write-Error` 并 `exit 1`，脚本返回跳过（配置/凭据/用量核验失败）时也 `exit 1`，不输出秘密；它复用 `scripts/publish_r2_mirror.py --preflight`，只做 `ListObjectsV2` 只读核对，不 PUT/HEAD/DELETE、不修改任何对象。也可在本地以同样命令只读预检（由主对话设置环境变量，禁止把值写入命令历史或日志）：
  `.\\.venv\\Scripts\\python.exe scripts\\publish_r2_mirror.py --preflight --base-url "$env:LUMA_MIRROR_BASE_URL" --github-output .tmp\\r2-preflight.txt`
- 核对 GitHub 配置时只看名称与更新时间（例如 `gh secret list` / `gh variable list` 或网页 UI），不读取、回显或导出 Secret 值；本轮未运行任何真实 R2/ GitHub 请求。

## 用量与保留边界

- 用量通过专用前缀的 `ListObjectsV2` 累加对象大小；列表失败、分页截断、越界 key、负大小或非标准存储对象均视为“不可核实/异常”，跳过镜像并告警。
- 预警阈值只告警不阻断；当前用量或本次预计用量超过总上限时停止上传并告警。此机制只能阻止后续上传，**不能截断已公开对象的公网读取或 r2.dev 流量**；要停止公网读取需负责人在 Cloudflare 侧关闭公开访问、轮换凭据或人工清理对象，本轮未执行这些操作。
- 成功版本指同时存在 `<prefix>/<tag>/Luma-Setup.exe` 与 `<prefix>/<tag>/{stable,test}.json` 的版本目录；`smoke/` 下的烟雾测试对象明确排除，不计入成功版本或专用前缀用量。已有 3 个（或此前已累积超过 3 个）成功版本时，发布新 tag 会在任何 PUT 之前跳过并明确告警人工清理，不会再让第四版累积；已存在的成功版本重试不会误计为新增版本，仍可复用已核验对象，但若已超出最近 3 个则仅列入 `stale_versions` 并告警，不调用任何删除 API。GitHub Release 仍使用基线清单独立发布；桶内已累积的旧版本仍需人工清理或经负责人批准的生命周期策略处理。上传中途失败也可能留下已核验的安装包或版本清单孤儿对象，按禁止删除策略不自动清理，需人工核对。

## 离线测试证据

仅使用合成密钥、内存假传输与假 HTTP 响应，不访问真实 R2、GitHub 或网络：

```powershell
.\.venv\Scripts\python.exe -m compileall -q link_downloader scripts/publish_r2_mirror.py scripts/make_update_manifest.py tests/test_r2_mirror.py tests/test_updater_bridge.py
.\.venv\Scripts\python.exe -m unittest tests.test_r2_mirror tests.test_r2_smoke tests.test_updater_bridge tests.test_update_manifest tests.test_inno_setup -v
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/workspace_audit.ps1
```

本轮记录：上述 5 个测试模块共 65 项通过（R2 27 项、烟雾 9 项、更新器 20 项、签名清单 6 项、Inno 相关 3 项）；`compileall` 通过；`workspace_audit.ps1` 已执行，新增/修改文档链接无问题，但审计仍报告 6 条既有缺失（`LINK-HANDOFF.md` 引用的 `archives/source` 归档与 `WINDOWS-QUEUE-V2.md` 引用的设计 mp4，与本次改动无关）。R2 用例覆盖成功发布、缺凭据跳过、验签失败中止、安装包损坏拒绝、清单缺 R2 地址跳过、用量不可核实/异常、单对象与总量停传、预警告警、已有 3/4 个成功版本时新增版本在写入前跳过并告警人工清理、第三个版本仍可上传、已存在版本重试不误计（含桶已超限时）、`smoke/` 对象排除、不覆盖不删除、有限退避重试、非瞬态错误不重试、上传后核验失败跳过、SigV4 离线签名与无密钥泄漏、端点/桶/公开根地址限制、重定向与代理禁用、凭据 repr/告警脱敏、只读预检、工作流接线与凭据步骤隔离，以及独立预检工作流仅手动触发/仅 main/只读权限/仅预检步骤注入 R2 密钥/缺凭据失败/无上传路径的静态检查。更新器用例覆盖中断续传、206、200 忽略 Range、416、资源变化、损坏拒绝安装、有限退避、网络错误回退 GitHub 与校验失败不回退。

## 剩余阻塞与未验范围

- 真实 R2 端点、桶、凭据、公开 `r2.dev` 访问与 SigV4 兼容性未实测；需要负责人在获授权的测试发布中做小对象 canary 验证。
- 用量只按专用前缀对象列表估算，不含请求次数、公网读取/出口流量或 Cloudflare 账单口径；真实 R2 列表分页与权限行为未验证。
- 上传闸门无法限制已公开对象的公网读取；自动删除旧版本被禁止且未实现，已有 3 个成功版本时新增发布会被跳过，历史累积或超过 3 个版本需人工清理或另行批准生命周期策略。
- `release.yml` 与独立 `r2-preflight.yml` 均未在 GitHub Actions runner 实际执行；候选/基线清单切换、PowerShell 步骤、GitHub Release 附件选择与手动预检触发仅做静态接线断言；真实 R2 只读预检需主对话在配置 Secrets/Variables 后手动触发。
- 客户端真实 GitHub/R2 网络下的 Range、限速、416 与回退未实测；本轮仅为离线模拟。未推送、未发版、未开 PR、未读取真实密钥、未启用付费服务。
