# TASK-008 交接 · 当前状态入口与历史文档纠偏（第一批）

- 任务 ID：TASK-008（第一批明确范围）
- 基线 HEAD：`7349831`；完成时 `git rev-parse --short HEAD` 仍为 `7349831`，未切换、重置或提交分支
- 时间：2026-12-24 08:25 +08:00
- 结论：**离线通过**
- 一句话范围：在 `docs/README.md` 明确当前交接唯一入口并标注历史资料，在四份旧文档标题后各插入一段历史提示，全部原文保留；不改业务源码、配置、测试或共享文档。

## 本单文件与 SHA-256（相对仓库根）

| 相对路径 | 用途 | 改前 SHA-256 | 改后 SHA-256 |
| --- | --- | --- | --- |
| `docs/README.md` | 当前/历史入口标注；保留原有链接与未提交 Android 行；新增发布说明目录与审计复核入口 | `24f31f7d4ecad170d0f3c40f81c4bdd379d65d219c4d94d3c02947593be2f519` | `159aabd223f38ea2028d6ae66f8123a24b7d6c069c92604221abc805e03875c5` |
| `docs/PROJECT-STATE.md` | 标题后插入 1 段历史状态快照提示（第 3 行） | `6beecd9fd57714cf8ce98429fbd84702e3c1127fdabdb203cf01bf5f38151003` | `6434e856e2ac5f5590095440c2d2129b84a6b381aab00120d6f063adaba61967` |
| `docs/MASTER-PLAN.md` | 标题后插入 1 段历史阶段总计划提示（第 3 行） | `4835610ace897244108ba389a41eea28b381f0b7bae7713e36254549d988dd10` | `3ed98134829cbe95ce92f348b834108490d8e7685c328811e7ecc3fff4544bd8` |
| `docs/LINK-HANDOFF.md` | 标题后插入 1 段历史包交接提示（第 3 行） | `5c9544ce2faeb61841fa320adeb5c63dffb0d12b7b131a1333594f10d61ce2d6` | `1fbd649a5b34f4083028f424c5c95af94398cb27c0737f685305ce765e845e74` |
| `ROADMAP.md` | 标题后插入 1 段历史对标路线提示（第 3 行） | `f761e749bc43ad13e8821c5ac9db6387279a41bdc76335fd3d6c3f10e696c2c7` | `2399df8d6f1732fdad60e2e543678118402f2357297665b09945e2b25ce2437c` |
| `docs/plans/engineering-audit/batch-1/handoff-008.md` | 本交接（新增；自哈希免） | NEW | NEW（本文件） |

- 改前字节快照（含临时验证脚本）在 `.tmp/batch-1/008/run-6b45cdac/`，仅临时输出，不作为正式链接。
- 编码/换行：五个文件均为 UTF-8 无 BOM、末尾有换行；`docs/README.md`、`docs/MASTER-PLAN.md`、`ROADMAP.md` 为 CRLF，`docs/PROJECT-STATE.md`、`docs/LINK-HANDOFF.md` 为 LF。新增内容沿用各文件原换行，未全文件转换或格式化。
- 既有未提交内容：开工时 `docs/README.md` 已有其他会话的 Android 行（`| Android | ... |`），本单原样保留并核对字节未变；`docs/NEXT.md` 的未提交改动属他人，本单未触碰。相对 HEAD 的 `M ROADMAP.md`、`M docs/LINK-HANDOFF.md`、`M docs/MASTER-PLAN.md`、`M docs/PROJECT-STATE.md` 为本单改动（原为干净），`M docs/README.md` 为既有 Android 行加本单改动。

## 关键行为、交叉核对与取舍

- `docs/README.md:3`：声明当前交接入口（链接目标 `NEXT.md`）是唯一当前状态入口，已知问题长期维护，发布说明与 Git 标签用于追溯版本，历史资料按需查看。
- `docs/README.md:7`：Android 行原样保留开源调研与 A11 原型入口；`docs/README.md:9` 末尾追加 `plans/engineering-audit/20-INDEPENDENT-REVIEW.md` 入口；`docs/README.md:11` 改为“Windows 阶段验收（历史）· 早期阶段记录”；`docs/README.md:14` 路线图/总计划标为历史；`docs/README.md:15` 放入“旧包交接（历史）”并保留原目标。
- 四份旧文档第 3 行提示均为单行引用块，分别写明旧版号（0.0.0 / preview 或 v2.7.0 时期）、当时的“当前”、待办与验收结论仅适用于记录时点，并指向对应 `NEXT.md`（根 `ROADMAP.md` 指向 `docs/NEXT.md`，其余指向 `NEXT.md`）；声明规划内容可参考而非全部作废。插入不动原标题、锚点、表格、历史命令与证据。
- 版本事实交叉核对（未改任何发布事实）：`git rev-parse --short 'v0.1.0^{commit}'` = `22bd813`；`pyproject.toml:3`、`link_downloader/brand.py:10` = `0.1.0`；`release-notes/v0.1.0.md` 与根 `README.md:15` 为 v0.1.0；`android/build.gradle.kts:18–19` 为 `versionCode = 11` / `versionName = "0.11.0-a11"`；`android/checks.json` 为 `0.10.0-a10` / code 10；`android/README.md:3` 标注实验性且 A10/A09 为历史验收。与预期一致，无偏差需报告。
- 未创建 TEST-MAP、局部 AGENTS、Skills 或新规范；未引用尚不存在的入口，未宣布其他并行任务通过。
- 三个问题的答案：当前交接读 `docs/NEXT.md`；已发布版本看 `release-notes/` 与 Git 标签 `v0.1.0`（发布说明和标签用于追溯）；Android 真实验收范围看 `android/README.md` 与 `docs/NEXT.md` 指向的 `docs/plans/engineering-audit/20-INDEPENDENT-REVIEW.md`（现存包为开发签名，A11 真机未验）。

## 验收核对

| 项目 | 可重跑命令 | 预期 | 实际 | 退出码 | 耗时 | 结果 |
| --- | --- | --- | --- | --- | --- | --- |
| 四份旧文档可逆性（静态/只读） | `.venv/Scripts/python.exe -B .tmp/batch-1/008/run-6b45cdac/verify_008.py` | 去插入提示+空行后与改前字节逐字相等；各唯一、位于旧正文前、指向正确 NEXT | 4/4 `restored_equal=True`、`insert_count=1`；插入位置 byte/行：PROJECT-STATE 39/3、MASTER-PLAN 30/3、LINK-HANDOFF 46/3、ROADMAP 44/3；`old_content_after=True`、`next_target_ok=True` | 0 | 122 ms | PASS |
| README 目标列表与未提交 Android 行（静态/只读） | 同上（Target 用正则提取 `\]\(([^)\r\n]+)\)` 计数比较） | 原有目标不丢失；Android 行原样；新增相对链接可达 | 改前 38 个目标/38 次，改后 40/40；缺失 0；新增 `../release-notes/`、`plans/engineering-audit/20-INDEPENDENT-REVIEW.md` 均可达；Android 行未变；全部本地链接可达 | 0 | 122 ms | PASS |
| 差异范围 | `git diff --stat -- docs/README.md docs/PROJECT-STATE.md docs/MASTER-PLAN.md docs/LINK-HANDOFF.md ROADMAP.md` | 仅小补丁，无大面积重写 | 5 files changed, 14 insertions(+), 5 deletions(-)；四份旧文档各 +2 行；README +6/-5（含既有 Android 行） | 0 | 108 ms | PASS |
| 空白/冲突标记 | `git diff --check` | exit 0 | 无输出，exit 0（仅 CRLF 提示 warning） | 0 | 129 ms | PASS |
| 泄漏扫描（静态） | `.venv/Scripts/python.exe -B scripts/scan_leaks.py` | 0 issues | `scan_leaks: 0 issues` | 0 | 638 ms | PASS |
| 工作区审计（静态） | `.\scripts\workspace_audit.ps1` | 0 issues | `93 documents checked, 0 issues` | 0 | 5728 ms | PASS |
| 新增文件自检（静态） | 虚拟环境脚本检查 UTF-8、行尾空白、本地链接/脚本语法 | 无异常 | 交接 UTF-8 无 BOM、54 行、行尾空白 0、Markdown 链接缺失 0；2 个临时脚本语法编译通过 | 0 | 118 ms | PASS |
| `git status --short --untracked-files=all` | 同左 | 仅本单 5 文件与交接新增，其余为既有改动 | 本单：`M ROADMAP.md`、`M docs/LINK-HANDOFF.md`、`M docs/MASTER-PLAN.md`、`M docs/PROJECT-STATE.md`、`M docs/README.md`、`?? docs/plans/engineering-audit/batch-1/handoff-008.md`；`M docs/NEXT.md` 及其他审计/TASK 未跟踪文件均为开工前既有；共 47 行 | 0 | 110 ms | PASS |

未执行：产品测试、Gradle、JVM、构建、发布（本单为文档改动，无需执行）。未做远程查询。

## 未验证项、风险与回退

- 未验证：Windows/Android 真实运行与验收结论（本单只改文档，不构成发布或设备验收证据）；未核对远端标签或线上资产。
- 依赖：不依赖其他三单产物；`docs/NEXT.md` 等其他会话改动未被本单修改或验证。禁止据此推断其他批次任务已通过或 Android A11 已实机验收。
- 建议下一步：主控合并前复核 `docs/README.md` 的入口措辞，并按需统一更新 `docs/NEXT.md`。
- 回退本单（不执行）：仅移除四份旧文档第 3 行提示及其后空行，并将 `docs/README.md` 恢复为改前字节（快照在 `.tmp/batch-1/008/run-6b45cdac/`，保留既有 Android 行）；删除新增 `handoff-008.md`。
- 最希望主控复核的两个风险：1）`docs/README.md` 把旧包交接移入“历史”行并改写首段措辞是否与原导航习惯一致；2）四份旧文档提示中的“旧版号/历史时点”表述是否与主控对历史资料的定位一致。
