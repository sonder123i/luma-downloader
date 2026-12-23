# Qt 6 / QML 环境实测预检（P1 任务包）

- 实测时间：2026-12-19
- 实测解释器：`.\.venv\Scripts\python.exe`（.\.venv）
- 实测主机：Windows 11 Pro for Workstations（`platform.platform()` = `Windows-11-10.0.26100-SP0`，见 `ROADMAP` 之外的机器信息仅作环境标识）
- 探针脚本与原始日志：`.\.tmp\next_ui_p1\env_probe*.py`（均只读运行，未写入 `link_downloader/`、`scripts/`、`tests/` 或任何受保护目录）
- 结论口径：**只记录本机真实跑出的结果**；未实测的项标「未验证」。

---

## 1. 版本矩阵

| 项 | 实测值 | 证据/命令 |
| --- | --- | --- |
| Python | 3.12.16（MSC v.1944 64-bit, AMD64） | `sys.version` |
| PySide6 发行版 | `PySide6-Essentials 6.12.0` + `shiboken6 6.12.0`（`pip list` 无输出，按 `site-packages/*.dist-info` 核对；只有 Essentials，**未安装** `PySide6-Addons` / 完整 `PySide6`） | `.venv/Lib/site-packages/pyside6_essentials-6.12.0.dist-info/METADATA` |
| `PySide6.__version__` | `6.12.0` | 探针 |
| Qt 运行时版本 | `QtCore.qVersion()` = `6.12.0` | 探针 |
| 默认 `QT_QPA_PLATFORM`（本机桌面） | `windows`，默认场景图后端 `GraphicsApi.Direct3D11` | `env_probe3.py` |
| PySide6 元数据许可证声明 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`（另有 `LicenseRef-Qt-Commercial`） | `pyside6_essentials-6.12.0.dist-info/METADATA` |

---

## 2. QML 模块 / 类型可用性

以下均为「Python 侧 import + QML `import` 并实例化」双重核对（见 `env_probe.py` / `env_probe3.py` / `env_probe4.py` / `env_probe5.py`，均无 QML 警告、`QQmlComponent.status == Ready`）。

| 模块 / 类型 | 状态 | 证据 |
| --- | --- | --- |
| `PySide6.QtCore / QtGui / QtQml / QtQuick / QtQuickWidgets / QtQuickControls2` | 可 import | 直接 import 成功 |
| `PySide6.QtShaderTools` | **不可用**（`ModuleNotFoundError`） | import 失败；`site-packages/PySide6` 下无 `Qt6ShaderTools.dll`（仅有 `Qt6UiTools.dll`） |
| `import QtQuick` | 可用 | `QQuickView` / `QQmlApplicationEngine` 加载成功 |
| `import QtQuick.Window` | 可用 | 探针中 `Window` 根对象创建成功 |
| `import QtQuick.Controls` | 可用（组件类型可实例化） | 见 §5「Controls 在 offscreen 的坑」：类型可用 ≠ offscreen 下可绘制 |
| `QtQuick.Effects`（`MultiEffect`） | 类型可用；**仅在 RHI 后端（D3D11/OpenGL/Vulkan）真正出图**，Software 后端静默失效 | `qml/QtQuick/Effects/` 含 `BlurItem.qml`、`effectsplugin.dll`；`env_probe4.py` 像素采样 |
| `QtQuick.Layouts` | 可用 | `RowLayout` 等；offscreen 下随 Controls 一起不绘制（见 §5） |
| `QtQml`（`QtQml.Models / WorkerScript / XmlListModel / StateMachine` 等） | 可用 | `qml/QtQml/` 目录存在且 `import QtQml` 成功 |
| `ShaderEffect` | **类型可解析、不报错，但 GLSL 字符串着色器在所有后端都不出图（静默）** | `env_probe4.py`：D3D11/OpenGL/Vulkan/Software 下采样像素均为 `#000000`，`eng.warnings` 为空 |
| `QtQuick.Shapes`（含 `ShapePath` + `RadialGradient`） | 可用，Software 与 D3D11 都能画 | `env_probe5.py`：radial 中心 `#fc8a3b`、边缘 `#140b04` |
| `Canvas`（含 `createRadialGradient`） | 可用，Software 与 D3D11 都能画 | `env_probe5.py`：glow 中心 `#fc8a3b`、边缘 `#150b05` |
| `Rectangle.gradient` | 可用，所有后端可画 | 探针中 `#381d5a` 等采样命中 |
| 其它已随包模块（`QtQuick.Dialogs`、`Templates`、`VirtualKeyboard`、`Particles`、`Timeline`、`Pdf`、`NativeStyle`、`VectorImage`、`LocalStorage`、`Scene2D/Scene3D` 目录、`QtQuick.tooling`、`QtCore/QtNetwork/QtTest` 顶层 QML 模块） | 目录/DLL 存在（未逐个实例化） | `qml/` 目录清单、体积见 §6 |

> 说明：`QQuickMultiEffect` 在 Python 侧没有导出为 `PySide6.QtQuick.QQuickMultiEffect`（`ImportError`），它是纯 QML 类型，只能通过 `import QtQuick.Effects` 在 QML 中使用。

---

## 3. `qsb` 着色器编译工具（与主对话结论交叉复核）

| 检查项 | 结果 |
| --- | --- |
| `.venv/Scripts/pyside6-qsb.exe` | **存在**（47,104 字节包装器，写入 `pyside6_essentials-6.12.0.dist-info/RECORD`） |
| 运行 `pyside6-qsb.exe --version` | **失败**：`FileNotFoundError: [WinError 2] 系统找不到指定的文件`（`pyside_tool.py: qsb() -> qt_tool_wrapper("qsb", ...)` 找不到同目录 `PySide6/qsb` 可执行文件），退出码 1 |
| `qsb` 原生二进制（`PySide6/qsb*.exe`、`PySide6/Qt/**`、`C:\Qt`、`.\.tools`、`Program Files`） | 全盘常见路径搜索均为 0 个（`shutil.which("qsb")` / `which("pyside6-qsb")` 为 `None`）；`PySide6/Qt` 目录不存在（DLL 全部平铺在 `site-packages/PySide6/`） |
| `Qt6ShaderTools.dll` | 不存在（`Qt6*Tools*.dll` 只有 `Qt6UiTools.dll`） |
| `PySide6.QtShaderTools` | `ModuleNotFoundError` |

**结论**：本机 PySide6-Essentials 6.12.0 **不具备**运行时 GLSL→QSB 编译能力，也不能在本地预编译 `.qsb`。因此：
1. `ShaderEffect { fragmentShader: "varying..." }` 内联 GLSL 字符串路线在本机**不可用**（实测静默不出图，连警告都没有，容易误判为代码写错）；
2. 任何依赖自定义片段的方案必须改为：**MultiEffect（预编译在 `Qt6QuickEffects.dll`/`effectsplugin.dll` 内的效果）+ Canvas / Shapes / Rectangle 渐变**（路线 A），或等具备 qsb 工具链后再走 **预编译 `.qsb` 二进制**（路线 B，本机未验证；见 `motion_shader_params.md` §4）。

---

## 4. 渲染后端矩阵（实测）

固定场景：`Window 400×260`，`Rectangle.gradient` 背景 + 白色圆角卡片（被 `MultiEffect blur=1.0 blurMax=40` 包裹）+ `Canvas` 圆弧 + `Text`；`env_probe4.py` 额外放置一个绿色 `ShaderEffect` 方块与红→紫渐变条；每次 `processEvents()` 35–40 次后 `grabWindow()`。

| 平台 × 后端（环境变量） | 实际 `rendererInterface().graphicsApi()` | 抓帧 | Rectangle/渐变 | Canvas | Shapes | MultiEffect 模糊 | ShaderEffect(GLSL 字符串) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `offscreen`（默认） | `GraphicsApi.Software` | 400×260 非空 | 是 | 是 | 是 | **否**（源方外光晕采样 `#000000`，且无警告） | **否** |
| `offscreen` + `QSG_RHI_BACKEND=d3d11` | `Software`（环境变量被忽略） | 同上 | 是 | 是 | — | **否** | **否** |
| `offscreen` + `QSG_RHI_BACKEND=vulkan` | `Software` | 同上 | 是 | 是 | — | **否** | **否** |
| `offscreen` + `QSG_RHI_BACKEND=opengl` | `Software` | 同上 | 是 | 是 | — | **否** | **否** |
| `offscreen` + `QSG_RHI_BACKEND=metal` | `Software` | 同上 | 是 | 是 | — | **否** | **否** |
| `offscreen` + `QSG_RHI_BACKEND=software` | `Software` | 同上 | 是 | 是 | — | **否** | **否** |
| `windows`（默认） | `Direct3D11` | 非空 | 是 | 是 | — | **是**（halo `#310000` / `#280000`） | **否**（`#000000`） |
| `windows` + `QSG_RHI_BACKEND=d3d11` | `Direct3D11` | 非空 | 是 | 是 | — | 是 | 否 |
| `windows` + `QSG_RHI_BACKEND=d3d12` | `Direct3D12` | 非空 | 是 | — | — | 未单独采样（同 RHI） | — |
| `windows` + `QSG_RHI_BACKEND=vulkan` | `Vulkan` | 非空 | 是 | 是 | — | 是 | 否 |
| `windows` + `QSG_RHI_BACKEND=opengl` | `OpenGL` | 非空 | 是 | 是 | — | 是 | 否 |
| `windows` + `QT_QUICK_BACKEND=software` | `Software` | 非空 | 是 | 是 | — | **否**（halo `#000000`） | 否 |

关键观察：
- **`offscreen` 平台无论设什么 `QSG_RHI_BACKEND`，场景图一律走 `Software`**；`run flags` 里 `QSG_RHI_BACKEND=software` 在 `windows` 平台也被忽略，强制软件渲染要用 `QT_QUICK_BACKEND=software`。
- **`MultiEffect` 在 `Software` 后端被静默跳过**（不报 warning、不报错，只是不生效）。在 RHI 后端（D3D11/OpenGL/Vulkan/D3D12）正常输出模糊。
- **`ShaderEffect` 在所有后端都不出图**，根因是缺少 qsb / Qt6ShaderTools（§3），不是后端差异。
- `QQuickView` 与 `QQmlApplicationEngine` 两条加载路径在 offscreen 下**退出码均为 0**（`env_probe.py`、`env_probe3.py` 实测 `exit=0`；`grabWindow()` 得到非空 400×260 图像）。

### 退出码记录（offscreen）
- `env_probe.py`（`QGuiApplication` + `QQmlComponent`（MultiEffect/ShaderEffect/Button/ColumnLayout/SpringAnimation 同屏）+ `QQuickView` 抓帧 + `QQmlApplicationEngine` 抓帧）：`exit=0`
- `env_probe3.py`（offscreen 默认/各后端）：`exit=0`
- `env_probe4.py` / `env_probe5.py`（offscreen）：`exit=0`

---

## 5. 离屏（offscreen）验收的坑（实测，务必告知 P2/P3 与验收脚本）

1. **字体库为空**：`QFontDatabase.families()` 在 `offscreen` 下返回 0（与长期记忆一致）。截图里中文/文字为方框或缺失，**不要拿离屏截图的字形当视觉证据**。
2. **Controls 默认样式在 offscreen 下静默不画**：本机 `QQuickStyle.name()` 默认是 `Windows`（原生样式，offscreen 与 windows 平台读到的默认名相同）。实测 `QT_QPA_PLATFORM=offscreen` 下 `Button`、`RowLayout` 内控件在抓帧中 0 个非背景像素，且无任何 QML 警告；加 `QT_QUICK_CONTROLS_STYLE=Basic` 或 `Fusion` 后正常绘制（`nonbg_button 1000 / 979`，`nonbg_row 1406 / 786`）。`windows` + `QT_QUICK_BACKEND=software` 下默认样式也能画。
   - 因此：**offscreen 自动化验收若用 QtQuick.Controls，必须显式 `QT_QUICK_CONTROLS_STYLE=Basic`（或 `Fusion`）**；否则控件「消失」并非布局 bug。
3. **MultiEffect / ShaderEffect 在 offscreen 静默失效**（见 §4）。离屏截图只能验证几何布局、颜色块、Canvas/Shapes/渐变；玻璃模糊、氛围着色器效果必须到 `windows` 桌面（默认 D3D11）上验，或程序化断言。
4. `offscreen` 下 `QQuickWindow.grabWindow()` 可用（`env_probe.py` 得到 `#23173e` 等真实像素），Canvas 绘制在 offscreen 可用。
5. `Animation` 类（`SpringAnimation`）在 `offscreen` 不推进（无曝光/帧驱动，1200ms 内属性停在初值）；在 `windows` 平台可正常推进并采样（见 `motion_shader_params.md` §1）。
6. 环境变量提示：`offscreen` 脚本里把 `QT_QUICK_CONTROLS_STYLE=Basic` 作为标配；若要测 `MultiEffect`，用 `QT_QPA_PLATFORM=windows`（真实桌面可用）。

---

## 6. PySide6 模块体积摸底（只读统计）

统计方式：Python 递归累加文件字节数（逻辑大小，MiB = 1024²），并对照 `du -sh`（磁盘占用）。`.venv` 整体 `du -sh` ≈ 256 MB；`site-packages/PySide6` 逻辑大小 **208.57 MiB**（218,696,785 bytes；`du -sh` 214 MB 为簇对齐后占用），`shiboken6` 2.96 MiB。

| 目录 / 模块 | 逻辑大小 (MiB) | 说明 |
| --- | ---: | --- |
| `PySide6` 合计 | 208.57 | 仅 Essentials（不含 Addons） |
| `PySide6/qml` 合计 | 13.24 | 全部 QML 运行时资源 |
| └ `QtQuick` | 10.44 | |
| └ └ `Controls` | 3.39 | 样式拆分见下 |
| └ └ └ `FluentWinUI3` | 1.97 | 默认相关样式，可裁剪候选 |
| └ └ └ `Material` | 0.25 | |
| └ └ └ `Imagine` | 0.21 | |
| └ └ └ `Basic` | 0.19 | 建议保留（离屏验收/降级兜底） |
| └ └ └ `Universal` | 0.19 | |
| └ └ └ `Fusion` | 0.19 | |
| └ └ └ `Windows` | 0.12 | 原生样式 |
| └ └ └ `Native` | 0.03 | |
| └ └ `VirtualKeyboard` | 4.78 | 桌面不需要，可裁剪候选 |
| └ └ `Dialogs` | 0.37 | |
| └ └ `Templates` | 0.33 | Controls 依赖，保留 |
| └ └ `Particles` / `Pdf` / `Shapes` / `Timeline` / `Effects` / `Layouts` / `Window` / `NativeStyle` / `VectorImage` | 0.12 / 0.12 / 0.11 / 0.07 / 0.04 / 0.06 / 0.03 / 0.09 / 0.07 | 都较小 |
| └ `QtQml` | 0.29 | |
| └ `Qt` | 1.95 | |
| `plugins` | 9.97 | `platforms` 2.15、`imageformats` 2.35、`qmltooling` 1.26、其它 4.21 |
| `resources`（`icudtl.dat`） | 9.98 | |
| `translations` | 13.41 | qm 翻译，非必需时可裁剪 |
| `shiboken6` | 2.96 | 运行时绑定库 |

其它已观测的大文件（`du -sh`）：`opengl32sw.dll` 20M（Mesa 软件 OpenGL 兜底）、各 `Qt6*.dll`（`Qt6Core.dll` 10M、`Qt6Gui.dll` 9.3M、`Qt6Quick.dll` 6.5M、`Qt6Qml.dll` 5.2M、`Qt6QuickControls2.dll` 等）。

**便携包增量评估（初判，未做打包实测）**：
- 若维持现有 `.venv` 全量随包：直接 +约 209–256 MB（不含 FFmpeg/Deno 等既有组件）。
- 若只为 Next-UI 最小 QML 运行时裁减：`QtQuick`（去掉 `VirtualKeyboard` 4.78、多余 Controls 样式约 0.6、`Pdf`/`Particles` 等可选）+ `QtQml` + `Effects` + `Layouts` + `Shapes` + `Templates` + `Basic` 样式 + `plugins/platforms`（仅保留 qwindows、qoffscreen）+ 必需 `Qt6*.dll`，QML 资源部分可从 13.24 MiB 压到 **约 6–7 MiB**（其中 `VirtualKeyboard` 就占 4.78）；大头仍是 DLL 本体（`Qt6Core/Qt6Gui/Qt6Quick/Qt6Qml/Qt6QuickControls2` 等）与 `icudtl.dat` 9.98、`translations` 13.41（可裁）、`opengl32sw.dll` 20M。
- 是否引入 `PySide6-Addons`（含 QtShaderTools/qsb.exe）需另行实测体积与许可证影响——**本轮未装、未测**。

---

## 7. 给 P2/P3 的环境约束清单

1. **QML 侧只用**：`Rectangle`（含 `gradient`）、`Canvas`、`Shapes`（`ShapePath` + `Linear/RadialGradient`）、`MultiEffect`（仅 RHI）、`SpringAnimation` / `Behavior` / `NumberAnimation` / `Timer`、`QtQuick.Controls`（配 `QT_QUICK_CONTROLS_STYLE=Basic` 兜底）。**不要写 `ShaderEffect` 文本着色器**（本机无效）。
2. **玻璃层实现**：RHI 下用 `MultiEffect`（模糊/饱和度/遮罩）；`Software` 或 offscreen 下立即切「静态多层渐变 + 高不透明哑光层」。检测方式：窗口创建后读 `win.rendererInterface().graphicsApi()`（实测字符串 `GraphicsApi.Software` / `GraphicsApi.Direct3D11` / `OpenGL` / `Vulkan` / `Direct3D12`），或在创建窗口前看 `QT_QUICK_BACKEND=software` 环境变量。
3. **验收脚本**：
   - 离屏：`QT_QPA_PLATFORM=offscreen` + `QT_QUICK_CONTROLS_STYLE=Basic` + `NO_PROXY=127.0.0.1,localhost`；只断言布局/可见性/属性/Canvas 像素；不要断言字体与模糊。
   - 真实观感：`QT_QPA_PLATFORM=windows`（默认 D3D11，MultiEffect 生效、字体可用）抓帧；或到真实桌面窗口核对。
4. 需要 `.qsb` / `ShaderEffect` 自定义着色器时，必须先补 `PySide6-Addons` 或 Qt SDK 的 `qsb.exe`，并在许可证与体积上另做评估（见 `license_compliance.md` 与 `motion_shader_params.md` §4）。

---

## 8. 未验证 / 待跟进

- `PySide6-Addons` / 完整 `PySide6` 安装后的 `qsb.exe` 行为、体积、`ShaderEffect` 是否恢复——未安装、未验证。
- `Qt6QuickControls2FluentWinUI3` 等各样式在 D3D11 下的完整绘制效果、`MultiEffect` 的 mask/shadow/highlight 子特性——未逐项采样。
- D3D12 只做了「`graphicsApi()==Direct3D12` + 抓帧非空」验证（`env_probe3.py`），未做 `MultiEffect` 像素级 halo 采样；D3D11、OpenGL、Vulkan 均已采样到 halo（`env_probe4.py`）。
- 真实桌面独占全屏、透明窗口、高 DPI（devicePixelRatio ≠ 1）未测（`grabWindow` 实测 dpr=1.0）。
