# 光学媒体工作台 PySide6 + Qt 6 QML 原型实机验收报告（P4）

- **验收日期**：2026-12-19
- **关联工单**：[光学媒体工作台：融合 UI 规划与 QML 原型](item:112)（零污染独立原型轨 `ui_next_poc/`）
- **实测环境**：Windows 11 (`.\.venv\Scripts\python.exe`, Python 3.12.16, `PySide6-Essentials 6.12.0` / Qt `6.12.0`)
- **交付范围**：`ui_next_poc/` 共 `32` 个源文件（含 `8` 个合规合成 JSON fixture、`11` 个 QML 组件与主壳、`5` 个 `QAbstractListModel`、`MockStageController`、`MockImageProvider`、`3` 套自动化验收套件），源码合计 **`445.1 KiB`**（不含 `__pycache__`）。

---

## 1. 自动化验收与零污染结论（改动收口后实跑）

执行命令：`PYTHONPATH=. .\.venv\Scripts\python.exe -m unittest discover -s .\ui_next_poc\tests -v`

- **结果**：**`Ran 16 tests in 4.890s` → `OK`（0 失败、0 错误、0 跳过）**
- **覆盖矩阵**：
  - **`S1–S6` 六大招牌交互**（`test_controller_scenarios.py`）：
    - `S1`：命令坞多行混合文本原位裂变（B 站+提取码自动剥离掩码 + 夸克 + 无效隔离行不阻塞就绪条卡），只写口令验证 `provideSecret` 通过/拒绝行为，全模型角色与日志无明文口令/原始 URL；
    - `S2`：海报舞台与氛围调色板切换，`contrastPassed == True`，分 P `done`/`todo` 勾选权限锁定；
    - `S3`：网盘三栏光轴目录浏览（夸克/百度未登录/123云盘清理态/MEGA免登录）、面包屑进退、跨目录搜索、`keepAcrossFilters=False` 联动取消隐藏勾选、`locked` 行禁止修改、123 不暴露昵称、`cleanup_pending` 状态展示；
    - `S4`：入队发射 `entryEnqueued` 并向 `DownloadQueueModel` 置顶插入运行中任务、`queue-verified` 完成态清空 `transferText`/`speedBytesPerSec`/`chunkMap`/`waveform`、`queue-failed-retry` 复制脱敏诊断（无路径/无 URL）；
    - `S5`：时间胶片历史按 `activityAtMs` 倒序去重、缺失文件 `historyRelocate` 原位恢复为 `present`、仅复制本地路径、历史重开正确切换 `entry`/`pan`；
    - `S6`：参数舱 `updateParams` 白名单与耦合校验（`webSpeedLimitKiB > 0` 与 `webConnections != 1` 原子拒绝；单改限速自动强制单连接；未知键与越界并发拒绝；`proxyMode="system-readonly"` 只读锁定）；
  - **`K1–K8` 键盘流**（`test_k1_k8_keyboard_routing_and_escape_stack`）：`Ctrl+1..4`/`Ctrl+5`（历史兼容）/`Ctrl+,`、`Ctrl+V`、`Escape` 逐层关闭设置→参数舱→命令坞且不退出应用；
  - **`T1`/`T3` 与 `O1–O3` 双后端实测**（`test_qml_render_and_isolation.py`）：
    - `QT_QPA_PLATFORM=windows` 默认 `Direct3D11`（`renderTier="full"` 0 警告）；强制 `QT_QUICK_BACKEND=software` 时自动检测 `GraphicsApi.Software` 并降级 `renderTier="safe"` 且无黑屏/0 警告；
    - `QT_QPA_PLATFORM=offscreen QT_QUICK_CONTROLS_STYLE=Basic LINK_RENDER_TIER=safe` 下遍历全部 `8` 个 fixture × `4` 个路由 × `940×620` / `1200×880` 双尺寸，场景树静态与运行时检查确认**0 个激活的 `MultiEffect` / `ShaderEffect` / `SpinBox`**，抓帧色彩非单色且 `warnings=0`；
  - **`Z1–Z6` 零污染与契约审计**：
    - `Z1` 边界核对：`link_downloader/`、`tests/`、`scripts/`、`design/next_ui/research/` 自阶段 3 第 2 批基线以来 `0` 文件变动；`build/a10/Link-A10-android.apk`（`19F4761E...`）、`build/c38/Link-C38-Setup.exe`（`BB681C09...`）、`build/c38/LinkDownload-0.0.0-win64-portable.zip`（`2D630AA5...`）SHA-256 字节校验完全未变；
    - `Z2` 静态 AST 扫描 `ui_next_poc/`：`0` 条 `link_downloader` 导入；
    - `Z3` 运行前后对比 `%LOCALAPPDATA%\LinkDownloadDesktop`：`0` 新增/修改文件；
    - `Z4` 扫描所有 `.qml` / `.json`：`0` 条原始 `http(s)://` URL、`0` 条内联 `ShaderEffect`、`0` 个 `QSpinBox`；
    - `Z5` 重跑现网冒烟 `.\.venv\Scripts\python.exe .\scripts\check.py`：**9 项全部 `OK`（退出码 0）**；
    - `Z6` `MetaObject` 反射核对：`MockStageController` 全部核心属性与 5 个 `QAbstractListModel`（分别 `34`/`19`/`52`/`22`/`5` 个 roleName）完整对齐 `bridge_contract.md`。
- **WCAG 对比度数学验证**（`test_wcag_ambient_luminance_clamp_and_matte_contrast`）：极端亮色（含纯白、亮粉、亮橙）经过 `enforce_ambient_palette` 钳制后背景线性亮度均 `<= 0.095`（实测压至 `<= 0.09`），正文 `#F5F7FA` 对比度 `>= 6.4:1`、次文 `#C4CCDC` 对比度 `>= 4.5:1`；L2 哑光合成底（`#121826@0.88`）主/次文对比度均 `>= 9.8:1`。

---

## 2. 实机渲染、性能与打包体积实测基线

### 2.1 性能与渲染实测数据

| 指标 | 实测值 | 测试条件 |
| --- | --- | --- |
| D3D11 全效冷启+首帧抓帧（`--grab`） | **`673.3 – 795.8 ms`**（含 8 fixture 初始化稳定态 `1065.1 ms`） | `QT_QPA_PLATFORM=windows`，`Direct3D11`，`1200×880` |
| `offscreen` 哑光降级首帧抓帧 | **`137.0 ms`** | `QT_QPA_PLATFORM=offscreen`，`Basic` 样式，`GraphicsApi.Software` |
| 进程内存常驻（Working Set RSS） | `full` **`218.0 MiB`** / `safe` 首启 **`210.7 MiB`** | `GetProcessMemoryInfo` 实测（含 Python + Qt 6.12 + 图像供应商） |
| 失焦 / 闲置 CPU 占用与帧率 | CPU **`3.9%`** / **`0.8 fps`**（自动停循环） | `AmbientCanvas` 在非激活或 `safe` 档自动关闭动画计时器 |
| QML 编译与运行期警告 | **`0 warnings`** | 全部 8 个截图场景（Direct3D11 `full`/`balanced`/`safe` + `offscreen`） |

> 注：受限于无交互自动化隐藏窗口坐标（`(-20000,-20000)`），Windows DWM 会节流离屏桌面窗口的 `frameSwapped` 交换频率（未能在无桌面焦点下压测持续 60Hz 拖拽波形帧率），交互实时帧率待真机窗口肉眼复测。

### 2.2 `PySide6-Essentials 6.12.0` 增量体积审计（便携包可行性评估）

现行 `scripts/build_portable.py` 为纯 QWidget 体积优化，默认裁剪了 `PySide6/qml`。若阶段二正式迁移至 QML：

- **QML 资源目录（`PySide6/qml`）**：全量 `13.24 MiB`，其中本项目仅依赖 `QtQuick/Window`、`Effects`（仅 **`0.04 MiB`**）、`Shapes`、`Layouts`、`Templates`、`Controls/Basic` 与 `QtQml`；可安全裁剪 `VirtualKeyboard`（单模块 **`4.78 MiB`**）与其余未使用样式（`FluentWinUI3` `1.97 MiB` 等），**QML 资源净增量可压缩至约 `6–7 MiB`**。
- **Qt 6 Core/Quick 运行时 DLL（未压缩磁盘体积）**：核心必需约 **`~18.4 MiB`**（`Qt6Quick.dll 6.44 MiB`、`Qt6Qml.dll 5.14 MiB`、`Qt6QuickControls2Basic.dll 2.42 MiB`、`Qt6QuickTemplates2.dll 1.95 MiB`、`Qt6QmlModels.dll 0.97 MiB`、`Qt6QuickEffects.dll 0.43 MiB`、`Qt6QuickShapes.dll 0.33 MiB` 等）；因原型已规避 `QtQuick.Controls` 重样式与复杂控件，可从打包白名单剔除 `FluentWinUI3` (`3.69 MiB`)、`Imagine` (`3.44 MiB`)、`Material` (`2.87 MiB`)、`Universal` (`2.28 MiB`)、`Fusion` (`2.25 MiB`)、`Dialogs2` (`3.41 MiB`) 等共计 **`~20+ MiB`** 非必需样式与插件 DLL。
- **免 `.qsb` 工具链结论**：已实测在仅使用随带 `PySide6-Essentials` 的环境下，`MultiEffect`（RHI）+ 0.5× 分辨率 `Canvas`（仅激活时推进）+ L2 哑光兜底即可实现高水准光学磨砂玻璃与封面取色氛围场，无需引入大体积且许可证复杂的 `PySide6-Addons` / Qt SDK。

---

## 3. 已完成并核验的关键帧视觉证据

所有 9 帧截图已在 `QT_QPA_PLATFORM=windows`（`Direct3D11`）及 `offscreen` 下生成并逐张视觉检视（临时目录 `.\.tmp\next_ui_shots\`，已剔除 watermark 与按钮文字重叠、毛玻璃透字、940px 窄窗队列岛拥挤等问题）：

1. `01_bili_d3d11.png`：D3D11 `full` / `night` / B 站 3P 海报舞台（62:38 布局、`done/todo/failed` 分集卡、命令坞）。
2. `02_yt_island_expanded.png`：D3D11 展开悬浮队列岛（双页签、顶栏零遮挡、RHI 真实模糊底层舞台 + 能量波形 + 阶段灯珠）。
3. `03_pan_quark_axis.png`：夸克网盘三栏光轴（发光面包屑、临时转存提示、已提交锁定行、目标盘可用空间校验）。
4. `04_queue_failed_waveform.png`：`balanced` 档多任务队列（分轨标签、诚实 `chunkMap` 渲染、配额重试提示、脱敏诊断复制）。
5. `05_history_film_verified.png`：时间胶片历史（胶片齿孔卡、100% 校验完成态、`missing` 文件一键重定位按钮）。
6. `06_inspector_dock.png`：命令坞多行展开 + 磁吸参数舱同时开启态（含固定底部操作栏与 `tnum` 步进器）。
7. `07_compact_day_safe.png`：`940×620` 最小窗口 + `day` 浅色主题 + `safe` 降级档 + 参数舱（无横向溢出、固定页脚完整可达）。
8. `08_offscreen_safe.png`：`offscreen` 软件渲染零缺字方块验证。
9. `09_contrast_empty.png`：`contrast` 纯黑高对比无障碍档 + 空态首屏推荐芯片与最近胶片预览。

---

## 4. 阶段二迁移前置评估与去留结论

| 模块 / 技术决策 | 结论 | 说明 |
| --- | --- | --- |
| `MultiEffect + Canvas` 光学层体系 | **保留并推荐正式采用** | 零 `qsb.exe` 依赖、0 QML 警告、`0.04 MiB` 增量，L2 哑光无缝降级 |
| `AppStageController` + 5 模型契约 | **可直接冻结进入阶段二适配器开发** | 已覆盖现网全量核心概念且隔离 `link_downloader` 内部实现 |
| 纯 `QtQuick` 自绘轻控件替代重 `Controls` 样式 | **强烈推荐保留** | 消除 Windows 原生样式 `background` 报警，节省 `20+ MiB` 样式 DLL |
| 桌面端下一步建议（待负责人拍板） | **阶段二正式旁路接入** | 建议先保留现网 QWidget 底座不回滚，新建 `--next-ui` 入口旁路对接真实 `VideoQueue`/`PanEngine`/`HistoryBridge`，同步按 `DESIGN_SYSTEM.md` 第 8 节与 `bridge_contract.md` 第 6 节逐一确认开放项后取代旧 5 页 |

> **剩余未覆盖边界（诚实声明）**：本轮原型基于合成 JSON fixture 运行，未启动真实 `PanEngine` / `yt-dlp` 下载进程；真实桌面的持续 60Hz 拖拽/高 DPI（`dpr != 1`）缩放与便携包精简打包白名单脚本改动，须进入阶段二获得负责人批准后执行并复测。
