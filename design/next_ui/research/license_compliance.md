# 开源协议与合规清单（P1）

- 核验时间：2026-12-19；许可证数据来源：`GET https://api.github.com/repos/{owner}/{repo}` 返回的 `license.spdx_id`（GitHub 许可证检测器对仓库 LICENSE 文件/清单识别结果），并对照各仓库 README 中的 License 徽章/声明。
- 原始证据：`.\.tmp\next_ui_p1\gh\*.json`（元数据）、`readme_*.md`（README，仅用于核对声明，未复制进交付目录）。
- 免责：本文件是**工程合规清单**，不是法律意见；商业发行前请法务复核。

---

## 1. 逐项目许可证与核验状态

| 项目 | GitHub 仓库 | `spdx_id`（API 实测） | 依据 / 交叉核对 | 访问状态 |
| --- | --- | --- | --- | --- |
| QueMusic | `BroNekoX/QueMusic` | **Apache-2.0** | API `license.spdx_id`；README 徽章 `License: Apache-2.0`；`SpringAnimator.cpp`/`cardblur.frag` 文件头 `SPDX-License-Identifier: Apache-2.0` | 已读源码 |
| applemusic-like-lyrics | `amll-dev/applemusic-like-lyrics` | **AGPL-3.0** | API | 已读源码 |
| AndroidLiquidGlass | `Kyant0/AndroidLiquidGlass` | **Apache-2.0** | API；`Shaders.kt` 文件头 "Licensed under the Apache License, Version 2.0" | 已读源码 |
| Prismal | `styropyr0/Prismal` | **MIT** | API；README 徽章 `License: MIT` | 已读源码 |
| liquidglass（ybouane） | `ybouane/liquidglass` | **无（API `license: null`，未检测到 LICENSE 文件）** | API；文件树 22 项中无 LICENSE | 已读源码（部分） |
| Nosved-Player | `DevSon1024/Nosved-Player` | **MIT** | API；README 徽章 `License: MIT` | README + 目录 |
| Cider (v1) | `ciderapp/Cider` | **AGPL-3.0** | API；README 说明仓库为 Cider v1 已归档，v2 闭源（cider.sh） | 已读源码（部分） |
| Kazumi | `Predidit/Kazumi` | **GPL-3.0** | API | README + 目录 |
| tsukimi | `tsukinaha/tsukimi` | **GPL-3.0** | API；README 徽章 `License-GPL-3.0` | 已读源码（部分） |
| SPlayer（`imsyy/SPlayer` → 301 → `SPlayer-Dev/SPlayer`） | `SPlayer-Dev/SPlayer` | **AGPL-3.0** | API（跟随重定向后）；README 正文有 AGPL-3.0「严肃警告」条款 | 已读源码（部分） |
| Parabolic | `NickvisionApps/Parabolic` | **MIT** | API | README + 目录 |
| AB Download Manager | `amir1376/ab-download-manager` | **Apache-2.0** | API | README + 目录 |
| yt-dlp-gui | `imsyy/yt-dlp-gui` | **MIT** | API；README 徽章链接 `LICENSE` | README + 目录 |
| Raycast Extensions | `raycast/extensions` | **MIT** | API | README + 目录（树截断） |
| Raycast 应用本体 | raycast.com（无公开仓库） | **闭源商业软件（未核验 EULA）** | 仓库 README 只说明 Raycast 本体为产品、该仓库为 Store 扩展；应用许可**待核实** | 未能在线核验 |
| Cider v2 | cider.sh（无公开仓库） | **闭源商业软件（未核验 EULA）** | Cider v1 README 指引用户转向 Cider v2 下载 | 未能在线核验 |

> **与任务书举例的偏差（实测纠正）**：任务书提到「GPLv3/强传染项目（如 QueMusic、Parabolic、PySide6-Fluent-Widgets 等）」，但 API 实测 **QueMusic = Apache-2.0、Parabolic = MIT**，两者并非 GPL/强传染；真正的强传染项是 **AMLL、Cider(v1)、SPlayer（AGPL-3.0）** 与 **Kazumi、tsukimi（GPL-3.0）**。`PySide6-Fluent-Widgets` 本轮未列入调研也未核验（**待核实**）。另有 **QueMusic README 的附加声明**（见 §3.1）与 **ybouane/liquidglass 无许可证**（见 §3.3）两处需单独处理。

### 1.1 弹窗：本机运行时 Qt/PySide6 的许可

| 组件 | 本机版本 | 元数据声明（`*.dist-info/METADATA`） | 备注 |
| --- | --- | --- | --- |
| `PySide6_Essentials` | 6.12.0 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`（含 `LicenseRef-Qt-Commercial`） | 便携包随附整个 site-packages；LGPL 路线下需履行 LGPLv3 义务（保留声明/许可证文本、允许用户替换库等），具体以 Qt 官方 LGPL 说明与法务意见为准 |
| `shiboken6` | 6.12.0 | 同上 | 同上 |
| `PySide6-Addons` / 完整 `PySide6` | **未安装** | — | 若为 qsb/ShaderTools 引入，需另核验其许可与体积（**待核实**） |

---

## 2. 可用边界总则（给 P2/P3 的硬规则）

1. **只学思想、交互与公开数学公式**：弹簧方程与解析解、WCAG 对比度、径向/线性渐变、SDF 圆角、9-tap 高斯权重、Blinn-Phong、Schlick Fresnel、Snell 折射、Jiménez 梯度噪声常量、Colors/矢量/AI 提示参数等属于公开数学/物理/常识，不受版权保护；**可以**用自己的代码实现。
2. **GPL-3.0 / AGPL-3.0 项目（AMLL、Cider、SPlayer、Kazumi、tsukimi）**：
   - ⛔ 不复制、不粘贴、不改写（close translation）其源代码、QML/着色器/样式/资源到任何本仓库文件；
   - ⛔ 不引入其依赖（如 `@applemusic-like-lyrics/core` 包、Prismal/SPlayer 资源）；
   - ✅ 可阅读后提炼「设计思路、参数范围、数学关系」，在**独立笔记**（本目录 `gene_mapping.md`/`motion_shader_params.md`）中记录并注明出处；自己的实现需体现独立编写（参数命名、结构不同）。
3. **MIT（Prismal、Nosved-Player、Parabolic、yt-dlp-gui、raycast/extensions）**：
   - 若**真的**要逐字复用代码片段：必须在该文件保留原作者版权声明 + MIT 许可全文，并在仓库的第三方声明清单登记（路径、仓库、commit、作者、许可证）；同时遵守「as-is、无担保」。
   - 本轮交付的策略仍是**零代码复用**（仅取参数/思想），因此不触发署名条款；但下文模板保留，便于日后确需引用时补办。
4. **Apache-2.0（QueMusic、AndroidLiquidGlass、ABDM）**：
   - 若复用代码片段：保留版权与 SPDX 头、附 Apache-2.0 许可文本；若上游仓库有 `NOTICE` 文件须一并保留并注明修改。文件树核对：QueMusic 存在 `LICENSE` 与 `NOTICE`（`NOTICE` 正文本轮未读）；AndroidLiquidGlass、ABDM 树中只有 `LICENSE`、无 `NOTICE`。
   - QueMusic 另有 README 附加声明（§3.1），按更严格口径执行。
5. **无许可证（ybouane/liquidglass）**：
   - 默认**保留全部权利（All rights reserved）**：禁止复制代码/着色器文本/默认值文件进我们的代码库；仅可观察与使用公知数学（SDF、Blinn-Phong、Fresnel、9-tap 高斯权重等）。
   - 参数「数值」本身（如 `refraction: 0.69`）不构成可版权表达，但为避免争议，我们在文档中仅作「参考项目基线」记录，不把 `defaults.ts` 的字段名/结构照搬成我们的配置结构。
6. **闭源商业产品（Raycast 本体、Cider 2）**：
   - ⛔ 不反编译、不提取资源（图标/主题/音效/字体）；只参考公开可见的交互范式（命令面板形态），不照搬其品牌资产与文案。
7. **资产（图片/图标/字体/截图/音频）**：本轮未下载任何第三方图片/图标/字体/截图；所有来自 README 的截图仅作为理解界面，不作为素材复用。特别地，**Kazumi README 明确其图标来自画师且不可自由使用**，连其图标 URL 都不得放入我们资源。
8. **许可证事实变更**：项目可随时改证（尤其 `ybouane/liquidglass` 当前无证）；在真正分发或引入任何片段前，需按当时 HEAD 重新核验（记录 commit SHA + 日期）。

---

## 3. 需单独留意的三处细节

### 3.1 QueMusic：Apache-2.0 与 README 附加声明并存

- LICENSE（由 API 识别）为 Apache-2.0，文件头带 `SPDX-License-Identifier: Apache-2.0`；
- README 的「WARNING」段声明：「本项目仅供学习与研究使用，禁止用于任何商业用途或非法用途」等 5 条。
- **处理**：即便许可证文本是 Apache-2.0（允许商用），项目作者在 README 表达了限制意图。我们不复制其代码/资源，只使用其公开描述的数学方法（cardblur 的 SDF+tent 思路、SpringAnimator 的 ω=8/duration 参数化），即不落入其版权许可范围；若 P3 真要用到其代码片段，按 Apache-2.0 义务 + 该附加声明一并评估（建议直接不用）。**待法务核实**该附加声明与 Apache-2.0 的关系。

### 3.2 SPlayer：AGPL-3.0 且 README 追加限制

- AGPL-3.0 是强网络传染协议；README 又附加「禁止在二开项目中修改程序原版权信息、售卖需提供源码及原链接」等警告。**任何情况下不引用其代码/资源**；我们只记录其公开的参数默认值（30fps、flowSpeed 2、renderScale 0.5、lowFreqVolume 1.0）作为「同类产品的性能预算参考」。

### 3.3 `ybouane/liquidglass`：无许可证

- GitHub API `license: null`；文件树无 `LICENSE`/`COPYING`。按《伯尔尼公约》默认版权归作者所有：**不得拷贝任何源代码/着色器/文档文本**。
- 我们的文档中仅出现其**公开 README/defaults 中的数值**（如 `refraction 0.69`、9-tap 权重数组）作为参考；这些常量属于公开信号处理/图形学常识（9-tap 权重即 [1/…] 离散发明的标准二项式/高斯近似），且我们不使用其结构/命名，不构成复制。

---

## 4. 本项目交付物的合规自查

| 检查项 | 结果 |
| --- | --- |
| `research/` 四份文档是否含第三方源代码片段 | 否——只有数学公式、参数表、文件路径引用与短小的公式/注释引用；QML/Python 代码块为本项目新写（`qt_qml_env.md` 探针、`motion_shader_params.md` 骨架） |
| 是否有 GPL/AGPL 代码进入本仓库 | 否 |
| 是否下载了第三方图片/图标/字体/音频 | 否（四个灵感站只读 HTML 元信息；GitHub 只取文本元数据/README/少量源码文本存入 `.tmp/next_ui_p1/`，未进交付） |
| 是否引入新依赖 | 否（未 pip install、未改 `pyproject.toml`/`uv.lock`/`engines.lock.json`） |
| 是否含 Token/密钥 | 否；GitHub API 均为只读匿名请求（6/10 次限流消耗记录于探针输出），未写入任何凭据 |
| 许可证事实是否标出依据链接 | 是（`https://github.com/<owner>/<repo>` + API `license.spdx_id`，日期 2026-12-19） |

---

## 5. 日后若确需复用 MIT/Apache 片段的登记模板（本轮未触发）

```markdown
| 日期 | 本仓库文件 | 上游仓库 | commit SHA | 许可证 | 原作者/版权行 | 修改说明 |
| 2026-xx-xx | path/to/file | https://github.com/owner/repo | abcdef1 | MIT | Copyright (c) 2025 Name | 仅摘录函数 X，改名 Y |
```

配套动作：保留原版权与许可文本 → 在发行包第三方声明（Third-Party Notices）中列出 → 若为 Apache-2.0 且上游含 `NOTICE`，随包附带 → 复核条款是否存在额外限制（如 QueMusic、SPlayer）。

---

## 6. 待核实清单

1. `ybouane/liquidglass` 后续是否新增 LICENSE（当前 2026-12-19 为 `null`）。
2. Apache 项目 NOTICE：QueMusic 文件树含 `LICENSE` + `NOTICE`（`NOTICE` 正文未读，若日后复用其代码需阅读并随附）；AndroidLiquidGlass、ABDM 文件树仅 `LICENSE` 无 `NOTICE`（已核对树）。
3. Raycast 应用本体与 Cider v2 的 EULA/商业条款（闭源，未下载、未阅读）。
4. `PySide6-Essentials` 在最终便携包分发方式下的 LGPLv3 义务履行细节（许可证文本随包、可替换性等）——需法务/发布负责人确认；`PySide6-Addons` 若引入另行核验。
5. `PySide6-Fluent-Widgets`（任务书举例提到、本轮不在调研清单内）实际许可证未核验。
6. AMLL / SPlayer / Kazumi / tsukimi / Cider 的 LICENSE 全文条款细节（本轮仅依据 API 的 SPDX 识别与 README 声明，未逐条解析法条）。
