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

| 名称 | 类型/默认 | 说明 |
| --- | --- | --- |
| `LUMA_MIRROR_BASE_URL` | 仓库 Variable，已配置 | R2 公开只读基址（`luma-releases` 的 `r2.dev`），仅 HTTPS、无凭据 |
| `LUMA_R2_ENDPOINT` | 仓库 Variable，必填 | R2 S3 API 端点 `https://<account_id>.r2.cloudflarestorage.com`；缺失则跳过镜像 |
| `LUMA_R2_BUCKET` | 仓库 Variable，默认 `luma-releases` | 仅标准存储桶 |
| `LUMA_R2_ACCESS_KEY_ID` | GitHub Secret，必填 | R2 API Token 的 Access Key ID |
| `LUMA_R2_SECRET_ACCESS_KEY` | GitHub Secret，必填 | 对应 Secret Access Key；脚本与日志不输出 |
| `LUMA_R2_PREFIX` | 仓库 Variable，默认 `releases` | 单段专用前缀；非法或越界 key 直接拒绝 |
| `LUMA_R2_MAX_OBJECT_BYTES` | 默认 `314572800`（300 MiB） | 单对象上限，安装包或清单超限即停传 |
| `LUMA_R2_MAX_TOTAL_BYTES` | 默认 `1073741824`（1 GiB） | 专用前缀总用量上限，当前或预计超限即停传 |
| `LUMA_R2_WARN_TOTAL_BYTES` | 可选 | 用量预警阈值；未设时按 `LUMA_R2_WARN_RATIO` 计算 |
| `LUMA_R2_WARN_RATIO` | 默认 `0.8` | 预警阈值占总上限比例，范围 `(0, 1]` |
| `LUMA_R2_RETAIN_VERSIONS` | 默认 `3`，范围 1..3 | 最近成功版本保留数量 |
| `LUMA_R2_UPLOAD_ATTEMPTS` | 默认 `3`，范围 1..5 | 单对象上传/HEAD 重试上限 |
| `LUMA_R2_RETRY_BASE_SECONDS` / `LUMA_R2_RETRY_MAX_SECONDS` | 默认 `1.0` / `8.0` | 指数退避基数与上限；403/404 等非瞬态错误不重试 |
| `LUMA_R2_TIMEOUT_SECONDS` | 默认 `60` | 单次 S3 请求超时 |

最小权限建议：

- R2 桶 `luma-releases` 仅用标准存储（Standard），不配置低频/归档或付费增强功能；`r2.dev` 公开访问仅授予只读，不开放公共写。
- 为发布创建仅限该桶的 R2 API Token（Object Read & Write，供 S3 `ListObjectsV2` / `HeadObject` / `GetObject` / `PutObject` 使用）；如控制台支持按前缀收窄则限制到 `releases/`。不要使用 Cloudflare 账户级 API Token、计费、Zone 或 Workers 权限。
- 脚本没有 DELETE 方法；不覆盖已存在的不同内容版本对象；旧版本仅做保留计划与告警，禁止实际删除。
- 现有更新签名私钥仍只存于 GitHub Secret `LUMA_UPDATE_SIGNING_KEY_PEM`，R2 脚本只读仓库内固定公钥清单，不接触私钥。

## 用量与保留边界

- 用量通过专用前缀的 `ListObjectsV2` 累加对象大小；列表失败、分页截断、越界 key、负大小或非标准存储对象均视为“不可核实/异常”，跳过镜像并告警。
- 预警阈值只告警不阻断；当前用量或本次预计用量超过总上限时停止上传并告警。此机制只能阻止后续上传，**不能截断已公开对象的公网读取或 r2.dev 流量**；要停止公网读取需负责人在 Cloudflare 侧关闭公开访问、轮换凭据或人工清理对象，本轮未执行这些操作。
- 成功版本指同时存在 `<prefix>/<tag>/Luma-Setup.exe` 与 `<prefix>/<tag>/{stable,test}.json` 的版本目录。脚本只允许发布位于最近 3 个成功版本内的 tag；更旧版本只列入 `stale_versions` 并告警，不调用任何删除 API。因此实际桶内可能暂时多于 3 个版本，人工清理或经负责人批准的生命周期策略仍是剩余阻塞。上传中途失败也可能留下已核验的安装包或版本清单孤儿对象，按禁止删除策略不自动清理，需人工核对。

## 离线测试证据

仅使用合成密钥、内存假传输与假 HTTP 响应，不访问真实 R2、GitHub 或网络：

```powershell
.\.venv\Scripts\python.exe -m compileall -q link_downloader scripts/publish_r2_mirror.py scripts/make_update_manifest.py tests/test_r2_mirror.py tests/test_updater_bridge.py
.\.venv\Scripts\python.exe -m unittest tests.test_r2_mirror tests.test_updater_bridge tests.test_update_manifest tests.test_inno_setup -v
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/workspace_audit.ps1
```

本轮记录：上述 4 个测试模块共 46 项通过（R2 17 项、更新器 20 项、签名清单 6 项、Inno 相关 3 项）；`compileall` 通过；`workspace_audit.ps1` 已执行，新增/修改文档链接无问题，但审计仍报告 6 条既有缺失（`LINK-HANDOFF.md` 引用的 `archives/source` 归档与 `WINDOWS-QUEUE-V2.md` 引用的设计 mp4，与本次改动无关）。R2 用例覆盖成功发布、缺凭据跳过、验签失败中止、安装包损坏拒绝、清单缺 R2 地址跳过、用量不可核实/异常、单对象与总量停传、预警告警、最近 3 个成功版本保留且不删除、拒绝覆盖不同内容、有限退避重试、非瞬态错误不重试、上传后核验失败跳过、SigV4 离线签名与无密钥泄漏、工作流接线。更新器用例覆盖中断续传、206、200 忽略 Range、416、资源变化、损坏拒绝安装、有限退避、网络错误回退 GitHub 与校验失败不回退。

## 剩余阻塞与未验范围

- 真实 R2 端点、桶、凭据、公开 `r2.dev` 访问与 SigV4 兼容性未实测；需要负责人在获授权的测试发布中做小对象 canary 验证。
- 用量只按专用前缀对象列表估算，不含请求次数、公网读取/出口流量或 Cloudflare 账单口径；真实 R2 列表分页与权限行为未验证。
- 上传闸门无法限制已公开对象的公网读取；自动删除旧版本被禁止且未实现，超过 3 个版本需人工清理或另行批准生命周期策略。
- `release.yml` 未在 GitHub Actions runner 实际执行；候选/基线清单切换、PowerShell 步骤与 GitHub Release 附件选择仅做静态接线断言。
- 客户端真实 GitHub/R2 网络下的 Range、限速、416 与回退未实测；本轮仅为离线模拟。未推送、未发版、未开 PR、未读取真实密钥、未启用付费服务。
