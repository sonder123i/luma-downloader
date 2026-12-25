# 13 · 设计系统与 UI 工程质量审计

- 审计日期：2026-12-24（+08:00）
- 基线：`E:\link`，`main` / `7349831460df991b769a8d0bcbab0643299b51ed`（v0.1.0 已发布，tag `v0.1.0` → `22bd813`）
- 范围：Windows 微光 QML 工作台（`link_downloader/next_ui/qml/`、`link_downloader/next_ui/tokens.py`、`link_downloader/ui/theme.py`、`link_downloader/settings.py`、相关测试与预览/规范文档）、Android A11 Compose（`android/compose/app/link/mobile/`、`android/res/`、`android/build.gradle.kts`、`android/README.md`）、`README.md` 截图与 `design/next_ui/`
- 方法：只读源码静态审查 + Python 正则统计硬编码颜色/字号/圆角/组件声明 + 既有文档/测试/截图记录核对。**未修改任何 QML、Compose、Python 或测试；未启动正式应用、模拟器或真机；未运行耗时性能测试。**
- 权威视觉方向：负责人已确认「不要改动原版 Luma 品牌图标/徽章」「克制、干净、单一色调，不要花花绿绿的多色渐变/彩虹边框/分模块炫彩背景」。本报告所有建议以此为约束，**不建议重做 UI**。
- 局限：未实机目视走查；未做真实读屏、I/O 输入法、物理多屏与 DPI 热切换验证；`docs/NEXT.md`、`docs/README.md` 为工作区未提交修改，仅作背景参考；统计口径为文本扫描，不等同运行时渲染结果。

## 1. 结论摘要

1. **已有可用的令牌骨架**：Windows 以 `link_downloader/next_ui/qml/StageTokens.qml` 集中管理三档主题（day/night/contrast）、字号阶梯、圆角、间距与动效时长，`isSafe`/高对比有降级；Android 以 `android/compose/app/link/mobile/ui/theme/LinkTheme.kt` 接入 Material 3 Expressive 与 Typography/Shapes。
2. **但不存在单一令牌来源**（`UI-001`，P1）：`link_downloader/next_ui/qml/StageTokens.qml`（中性 obsidian/zinc）、`link_downloader/next_ui/tokens.py` 的 `THEME_TOKENS`（旧蓝调 `#0B1020` 等，未被界面消费）、`design/next_ui/DESIGN_SYSTEM.md`（仍写旧色值）与 Android `android/compose/app/link/mobile/ui/theme/LinkTheme.kt`（Gemini 蓝紫 + 动态壁纸色）各自为政。文档与代码已经漂移。
3. **负责人已否定的多色渐变/彩虹光效仍存在于核心控件**（`UI-002`，P2）：`link_downloader/next_ui/qml/SpectrumEdge.qml` 五色发光被 `LinkButton` 的 `luminous` 主按钮加载（`link_downloader/next_ui/qml/PanLibrary.qml:131`），`link_downloader/next_ui/qml/CommandDock.qml` 输入胶囊下方有四色 aurora，`link_downloader/next_ui/qml/TransferRow.qml` 运行中进度条为青绿-蓝-紫三色渐变，`link_downloader/next_ui/qml/TransferChart.qml` 曲线为多段多色渐变，`link_downloader/next_ui/qml/PosterStage.qml` 使用蓝/青/紫 `EnergyRim`。
4. **硬编码仍多**（`UI-003`，P2）：42 个 QML 文件（不含 `link_downloader/next_ui/qml/StageTokens.qml`）有 141 处十六进制颜色、102 处 `font.pixelSize` 字面量；Android 4 个界面文件有 213 处字面 dp/sp、若干主题外圆角与额外成功绿。
5. **组件重复定义与业务规则下沉**（`UI-004`/`UI-005`，P2）：9 处本地 `component Label`、8 处本地 `component Action`；`QueueIsland` 与 `TransferRow` 两套任务行动作判定；速度/字节格式化、状态色映射、范围语法校验写在 QML。
6. **自动化护栏不足**（`UI-006`，P2）：Windows 有离屏 QML 测试但无入库像素基线；Android 无 Compose UI/instrumentation 测试、无 `@Preview`/`testTag`；100/150/200% 与深浅高对比截图均在 `.tmp/optic*` 一次性目录。
7. **可访问性与适配缺口**（`UI-007`/`UI-008`/`UI-009`，P2）：展开态队列岛任务按钮是仅鼠标的 `MouseArea` 且主按钮无 `Accessible.name`；Windows 字号仅 90–120%，Android 未验证大字体；Android 仅 840dp 单阈值双栏且未处理折叠姿态。
8. **品牌标识未被改动且双端几何一致**：Windows `link_downloader/assets/luma-day.svg`、`link_downloader/assets/luma-night.svg`、`link_downloader/assets/luma-contrast.svg` 与 `link_downloader/assets/luma.ico` 与 Android `android/res/drawable/ic_luma_mark.xml`（注释注明与 `link_downloader/assets/luma-day.svg` 同几何）均保留原徽章；本次建议**不改图标/徽章**，仅收敛颜色与控件表现。
9. Android 主题与 Windows 中性单色体系缺少统一策略（`UI-010`，P2）；状态/撤销/已完成操作跨端不一致（`UI-011`，P3）。

## 2. 设计系统现状盘点

### 2.1 品牌标识

| 项目 | 现状 | 证据 |
|---|---|---|
| Windows 应用/托盘图标 | 使用 `link_downloader/assets/luma.ico`，窗口图标由 `brand.app_icon()` 设置 | `link_downloader/brand.py:18-29`；`tests/test_next_ui_motion.py:98-108` 断言原产品身份与图标非空 |
| Windows 工作台标识 | `brandLockup`/`brandMark` 加载 按 `themeTier` 取 `link_downloader/assets/luma-day.svg` / `link_downloader/assets/luma-night.svg` / `link_downloader/assets/luma-contrast.svg` | `link_downloader/next_ui/qml/Main.qml:282-291` |
| Android 标识 | `android/res/drawable/ic_luma_mark.xml`（含 night 版本），顶栏 `Icon` 不改色（`tint = Color.Unspecified`），旁边 `Luma` 文本使用 `MaterialTheme.colorScheme.primary` | `android/res/drawable/ic_luma_mark.xml:1-8`；`android/res/drawable-night/ic_luma_mark.xml`；`android/compose/app/link/mobile/MainActivity.kt:191-212` |
| Android 启动图标 | adaptive icon foreground/background/monochrome 齐备 | `android/res/mipmap-anydpi-v26/ic_launcher.xml`、`android/res/drawable/ic_launcher_monochrome.xml` |
| README 截图 | `design/next_ui/preview/Luma-day.png`、`design/next_ui/preview/Luma-night.png` 作为浅/深工作台示意 | `README.md:26` |

结论：标识文件本身统一且受测试保护，不需要也不应修改。需要关注的是 Android 将 `Luma` 字标着主题 `primary` 色，会随 Material You 动态色变化（见 `UI-010`）。

### 2.2 配色与深浅主题

| 维度 | Windows | Android | 评估 |
|---|---|---|---|
| 主题档位 | `themeTier`: `night`（默认）/`day`/`contrast`；另有 `oledPureBlack` | 跟随系统深/浅色；Android 12+ `dynamicDark/LightColorScheme`，10/11 用 Gemini 蓝紫 | Windows 三档完整；Android 仅两档且无应用内主题/对比度选项 |
| 主背景/文字 | 中性 obsidian/zinc：night `#0B0B0C/#F4F4F5`，day `#F5F5F6/#18181B`，contrast 纯黑/白；强调色 `focusRing` night `#E4E4E7`、day `#18181B`，高对比 `#FFD60A` | Light `background #F3F6FC / primary #1A65D6`，Dark `background #0D121B / primary #A8C7FA`，12+ 被壁纸色替换 | 视觉方向、命名与色值均不同 |
| 状态色 | `stateError/stateVerified/stateWarning`，三档分别调值 | Material `error`，另定义 `LinkSuccessGreenLight/Dark` 游离于色板 | Android 存在主题外颜色；Windows 状态色已令牌化 |
| 来源色 | `StageTokens.sourceColor()` 10 个来源色；`link_downloader/next_ui/tokens.py` `SOURCE_ACCENTS` 另存一份十六进制 | 无来源色体系，卡片用 `secondaryContainer` | 来源色双份定义，且 windows 的 sourceColor 未与 link_downloader/next_ui/tokens.py 共享 |
| 对比度保证 | 有 `link_downloader/next_ui/tokens.py` WCAG 计算与 `enforce_ambient_palette` 钳制封面取色，但界面主题色未走同一自动校验 | 无对比度测试记录 | 有工具未形成门禁 |

### 2.3 字体

- Windows：`link_downloader/next_ui/qml/StageTokens.qml:54-62` 定义 `fontFamily`（默认 `Microsoft YaHei UI`，可在设置切换，见 `link_downloader/next_ui/qml/SettingsOverlay.qml:595-604`）与 `typePoster/typeDisplay/typeTitle/typeBody/typeMeta/typeMicro`，`_fs` 由 `fontScale/100` 钳制到 `0.9–1.2`。`link_downloader/settings.py:132-137` 只接受 `90/100/110/120`。
- Windows 问题：仍有 102 处 `font.pixelSize` 字面量（例如 `link_downloader/next_ui/qml/TransferRow.qml:206` 16、`:218` 17/13、`link_downloader/next_ui/qml/AccountCenter.qml` 23/15/12、`link_downloader/next_ui/qml/PosterStage.qml` 10/9 等），不随 `type*` 比例变化。
- Android：`android/compose/app/link/mobile/ui/theme/LinkTheme.kt:103-140` 定义 7 个 `TextStyle`（24sp headlineSmall … 12sp labelSmall），使用系统默认字体，sp 随系统字体缩放。
- 缺口：两端没有共同字号阶梯映射规范；Android 无大字体验收数据（`UI-008`）。

### 2.4 间距、圆角与几何

- Windows：`link_downloader/next_ui/qml/StageTokens.qml:64-69,98-107` 定义 `radiusContent 12 / radiusControl 9 / radiusPill 18 / radiusGlass 16 / radiusNavOuter 21 / radiusNavInner 17 / radiusPanel 22 / radiusCard 18`，间距仅 `stageGutter`（1280→24、1080→20、否则 16），其余内边距几乎都是组件内字面数字。`link_downloader/next_ui/qml/Main.qml` 有 11 处字面圆角、`link_downloader/next_ui/qml/PosterStage.qml` 10 处、`link_downloader/next_ui/qml/AccountCenter.qml` 2 处、`link_downloader/next_ui/qml/QueueIsland.qml` 任务行 `radius: 14`。
- Android：`android/compose/app/link/mobile/ui/theme/LinkTheme.kt:95-101` 定义 `extraSmall 10 / small 14 / medium 18 / large 24 / extraLarge 28`，但 `android/compose/app/link/mobile/ui/components/TasksSurface.kt:316,334,473` 另用 `22.dp`、`8.dp`、`22.dp`，`android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt`、`android/compose/app/link/mobile/ui/components/PanBrowserSheet.kt`、`android/compose/app/link/mobile/ui/components/DialogsAndSheets.kt` 内也散布字面圆角/间距；`android/compose/app/link/mobile/ui/theme/LinkTheme.kt:92-93` 的 `LinkSuccessGreenLight/Dark` 为色板外颜色。
- 结论：圆角存在两套“令牌 + 字面值”并行，间距未令牌化。

### 2.5 图标

- Windows：`link_downloader/next_ui/qml/LinkGlyph.qml` 为 Canvas 自绘线性图标（约 20 个 `name` 分支，含 pause/play/video/audio/retry/more/plus/search/check/download/document 等），统一 24 视框、`ink` 颜色；`LinkButton` 图标与文字同源颜色。优点是无位图依赖、易保原版；注意用 `Accessible.name` 或伴随文本保证可朗读。
- Android：`material-icons-extended:1.7.8` 配合 Compose `1.12.0` / Material3 `1.5.0`（`android/build.gradle.kts:93`），统一 Rounded 风格。
- 缺口：两端没有统一图标语义名对照；Android 大量 `contentDescription = null`（扫描到 25 处，含 `android/compose/app/link/mobile/ui/components/TasksSurface.kt:398,408,419,437`、`android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt:296,309,328,396,404,412,493,503,711,722` 等），多数旁边有文字标签，但纯图标或状态图标的读屏名称需实测。

### 2.6 动效

| 项目 | Windows | Android |
|---|---|---|
| 时长令牌 | `animMsFast 120 / animMsEnter 175 / animMsAccent 360(balanced)/600(full) / animMsSlide 300 / animMsFloat 300`，`isSafe` 时全部 1 ms | `MaterialExpressiveTheme(motionScheme = MotionScheme.expressive())`（`android/compose/app/link/mobile/ui/theme/LinkTheme.kt:157-163`），使用弹簧物理 |
| 降级 | `isContrast`、`renderTier=="safe"` 或软件图形 API 即 `isSafe`；大量组件 `enabled: !tokens.isSafe` 跳过动画与发光 | 未见应用内“减少动态效果”开关；依赖系统动画缩放与 Compose 自身行为，无专项记录 |
| 风险点 | `SpectrumEdge`/`EnergyRim`/`CommandDock` aurora 仍为持续/高亮多色动效；`link_downloader/next_ui/qml/CommandDock.qml:178-185` 60ms Timer 驱动云雾，在非 safe 下持续重绘 | `AnimatedVisibility`、`animateFloatAsState` 等常规使用；无性能或减少动效测试 |

### 2.7 共享组件与重复定义

静态扫描结果：

- 43 个 QML 组件文件（不含 `link_downloader/next_ui/qml/StageTokens.qml` 共 42 个被扫描组件，总 13,725 行；`link_downloader/next_ui/qml/Main.qml` 1,113 行、`link_downloader/next_ui/qml/SettingsOverlay.qml` 1,287 行、`link_downloader/next_ui/qml/PosterStage.qml` 1,475 行最大）。
- 已存在可复用基础组件：`link_downloader/next_ui/qml/LinkButton.qml`（`AbstractButton`、`focusPolicy: StrongFocus`、`Accessible.name: text`、`Enter/Return` 触发、`LinkGlyph` 图标、primary/luminous/soft/selected 变体）、`link_downloader/next_ui/qml/LinkGlyph.qml`、`link_downloader/next_ui/qml/GlassSurface.qml`、`link_downloader/next_ui/qml/RoundedImage.qml`、`Glow`/`EnergyRim`/`SpectrumEdge`、`link_downloader/next_ui/qml/StageLedStrip.qml`、`link_downloader/next_ui/qml/CoverRipple.qml`。
- 但 `component Label: Text` 在 9 个文件重复定义（`link_downloader/next_ui/qml/AccountCenter.qml:51`、`link_downloader/next_ui/qml/EpisodePicker.qml:171`、`link_downloader/next_ui/qml/PanOpticalAxis.qml:48`、`link_downloader/next_ui/qml/PanRecoveryPanel.qml:22`、`link_downloader/next_ui/qml/QueueWorkspace.qml:36`、`link_downloader/next_ui/qml/SubscriptionPanel.qml:13`、`link_downloader/next_ui/qml/TimeFilmArchive.qml:34`、`link_downloader/next_ui/qml/ToolboxPanel.qml:13`、`link_downloader/next_ui/qml/TransferRow.qml:114`）。
- `component Action: LinkButton` 在 8 个文件重复定义（`link_downloader/next_ui/qml/EpisodePicker.qml:180`、`link_downloader/next_ui/qml/PanLibrary.qml:34`、`link_downloader/next_ui/qml/PanOpticalAxis.qml:57`、`link_downloader/next_ui/qml/PanRecoveryPanel.qml:29`、`link_downloader/next_ui/qml/QueueWorkspace.qml:45`、`link_downloader/next_ui/qml/SubscriptionPanel.qml:20`、`link_downloader/next_ui/qml/TimeFilmArchive.qml:41`、`link_downloader/next_ui/qml/TransferRow.qml:122`），内联 `Action {` 共约 82 处；`link_downloader/next_ui/qml/BatchBar.qml:71` 另有 `component Chip`；`link_downloader/next_ui/qml/SettingsOverlay.qml:104,188` 独有 `SettingRow`/`SegGroup`。
- 下载任务组件存在多种实现：`link_downloader/next_ui/qml/QueueIsland.qml`（752 行，任务行内联 Rectangle+MouseArea）、`link_downloader/next_ui/qml/TransferRow.qml`（431 行，LinkButton）、`link_downloader/next_ui/qml/QueueWorkspace.qml`（523 行，包装模型与筛选）、完整队列/岛/历史各自维护状态文案与动作（`UI-004`/`UI-005`）。
- Android 界面集中在 4 个文件：`android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt`（902 行）、`android/compose/app/link/mobile/ui/components/TasksSurface.kt`（500 行）、`android/compose/app/link/mobile/ui/components/DialogsAndSheets.kt`（244 行）、`android/compose/app/link/mobile/ui/components/PanBrowserSheet.kt`（303 行）与 `android/compose/app/link/mobile/MainActivity.kt`（424 行）。复用 Material 基础组件较好，但没有项目级共享组件封装；`LinkUiState` 131-170、`TasksSnapshot`、`LinkViewModel` 承担状态与展示数据准备。

### 2.8 功能组件覆盖矩阵（按任务要求逐项）

| 领域 | Windows 现状与证据 | Android 现状与证据 | 统一实现 / 重复 / 缺口 |
|---|---|---|---|
| 下载任务组件 | `link_downloader/next_ui/qml/QueueIsland.qml`（悬浮岛）+ `link_downloader/next_ui/qml/TransferRow.qml`（完整队列行）+ `link_downloader/next_ui/qml/QueueWorkspace.qml`；岛内用 MouseArea，完整队列用 LinkButton | `android/compose/app/link/mobile/ui/components/TasksSurface.kt:290-460 ExpressiveTaskCard`（Material Surface + WavyProgress + FlowRow 按钮）、`LegacyTaskCard` | 重复：任务行动作判定两套；跨端无共享任务行规格 |
| 视频解析卡片 | `link_downloader/next_ui/qml/PosterStage.qml`（1475 行，封面/标题/画质/输出/确认动作）；`link_downloader/next_ui/qml/CommandDock.qml` 输入胶囊 | `android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt:524 ParsedResultCard` + `WorkspaceHeroEmpty` + `BiliSection` | 两端独立实现，均未抽共享“解析卡”规格；未见统一字段映射测试 |
| 图集组件 | `link_downloader/next_ui/qml/GalleryParity.qml:9-59`（媒体类型统计、懒加载可见范围缩略图请求、`requestGalleryThumbs`）、`link_downloader/next_ui/gallery_preview.py` | Android 搜索未发现 gallery/图集实现（`grep` 无结果） | Windows 有专门组件；Android 未发现实现（产品范围差异，建议记入双端能力矩阵） |
| 分集选择 | `link_downloader/next_ui/qml/EpisodePicker.qml`（筛选、范围、撤销、隐藏已选、键盘优先）+ `EpisodeListModel`（`link_downloader/next_ui/models.py:111` 虚拟化，`link_downloader/next_ui/controller.py:562` 注入）；60/200/1000 集基准（`LUMA-A-E-REPORT:48-54`） | `android/compose/app/link/mobile/ui/components/DialogsAndSheets.kt:153-205` 中 `ModalBottomSheet` 的分集/画质 `LazyColumn`；`android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt:781 BiliSection` 内联选择 | 两端独立；Android 缺少范围选择、撤销、隐藏已选提示；Windows 有虚拟化证据 |
| 文件选择（网盘/本地） | `link_downloader/next_ui/qml/PanOpticalAxis.qml`（光轴/面包屑/搜索）、`link_downloader/next_ui/qml/PanLibrary.qml`、`link_downloader/next_ui/qml/PanFileRow.qml`、`link_downloader/next_ui/qml/PanRecoveryPanel.qml`、`link_downloader/next_ui/qml/PanSchedulePanel.qml`；历史文件重新关联在 `link_downloader/next_ui/qml/TimeFilmArchive.qml` | `android/compose/app/link/mobile/ui/components/PanBrowserSheet.kt`（ModalBottomSheet+安全标记，目录 LazyColumn，令牌输入 `semantics contentDescription`）；系统 SAF 文件选择；`android/compose/app/link/mobile/ui/components/DialogsAndSheets.kt:210 PickerChoiceRow` | 两端独立；共同缺少统一的文件行/选择摘要组件规范 |
| 进度条 | `link_downloader/next_ui/qml/TransferRow.qml:224-247`（4px 自绘 Rectangle + 三色 Gradient）；`link_downloader/next_ui/qml/QueueIsland.qml:564-570`（另一段自绘进度）；`link_downloader/next_ui/qml/StageLedStrip.qml` 阶段灯；`link_downloader/next_ui/qml/TransferChart.qml` 曲线 | `android/compose/app/link/mobile/ui/components/TasksSurface.kt:361-378` `LinearWavyProgressIndicator`（确定百分比用 `animateFloatAsState`，未知进度不显示百分比） | 三种/两种不同实现；Windows 进度色被多色渐变覆盖（`UI-002`） |
| 空状态 | 各页内联文案：`link_downloader/next_ui/qml/QueueIsland.qml:372-386`、`link_downloader/next_ui/qml/PanOpticalAxis.qml:360`、`link_downloader/next_ui/qml/TimeFilmArchive.qml:301`、`EpisodePicker` 等 | `WorkspaceHeroEmpty`（`android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt:342`）、各面板内联 Empty/Loading/Error sealed state（`android/compose/app/link/mobile/LinkViewModel.kt:47-49,107-124`） | 无共享状态组件；文案风格尚一致但靠人工维护 |
| 错误状态 | 任务行 `errorText`（`link_downloader/next_ui/qml/QueueIsland.qml:446`）、`PosterStage` failure、`PanOpticalAxis` 回执未知提示（`:383`）、失败面板与帮助 | `TasksSurface` 状态色与错误文案；`PanBrowserSheet` 空/错；`DialogsAndSheets` 确认对话框；`AsyncPanelState.Error` | 无统一 ErrorView；Windows 失败恢复动作较完整，Android 需实测覆盖 |
| 加载状态 | 多处 `正在…` 文案与禁用态（如 `link_downloader/next_ui/qml/PanOpticalAxis.qml:360,426`、`CommandDock` parseSurging 动效）；无统一 Spinner 组件 | `ContainedLoadingIndicator`（`android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt:445,794`、`android/compose/app/link/mobile/ui/components/PanBrowserSheet.kt:167`、`android/compose/app/link/mobile/LinkViewModel.kt:47`） | Windows 缺少统一 loading 视觉，且解析中依赖多色云雾动效 |
| 取消/重试/撤销 | 重试/取消在队列与选集；撤销仅本地选集（`link_downloader/next_ui/controller.py:3483-3509 undoEpisodeSelection`，`link_downloader/next_ui/qml/EpisodePicker.qml:41,289`） | 确认对话框与重试按钮齐备（`android/compose/app/link/mobile/ui/components/DialogsAndSheets.kt:59-150`、`android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt:616-624,797-846`）；未发现 `undo` | 撤销能力 Windows 仅选集、Android 未发现；取消/重试双端各写 |
| 已完成任务操作 | `link_downloader/next_ui/qml/TimeFilmArchive.qml:532-555`：打开文件、重新关联、定位（在文件夹中定位）、复制路径、工具箱；移除记录保留文件（`:281` 等确认） | `android/compose/app/link/mobile/ui/components/TasksSurface.kt:388-460`：打开文件、恢复/继续、重新连接 123、移除任务和临时文件、移除记录 | Android 缺“所在文件夹/复制路径/工具箱”对等动作，移除有确认；能力矩阵见 `UI-011` |
| 用户反馈 | 应用内 notice/toast 与失败面板、队列岛回执定位；普通成功不弹模态窗规则见 `docs/DEVELOPMENT-RULES.md` 第 6 节 | `UiEvent.Toast` 经系统 `Toast.makeText`（`android/compose/app/link/mobile/MainActivity.kt:106-121`）；错误在卡片内保留；无 Snackbar | Android 事件级反馈仅为瞬时系统 Toast（无操作按钮），与“重要问题不能只用瞬时提示”准则存在差距，建议后续评估 |
| 无障碍 | 71 处 `Accessible.*`、125 处焦点相关属性、`LinkButton` 强焦点；但展开岛内主/移除按钮 MouseArea 不可聚焦（`UI-007`）；离屏读屏未验 | 25 处 `contentDescription`；多数图标 null 但伴随文本；`android/compose/app/link/mobile/ui/components/PanBrowserSheet.kt:126` 令牌输入有语义；无 TalkBack/无障碍测试 | 两端均无自动化无障碍测试；Windows 控件体系较完整但局部缺口明确 |
| 高分屏 | 100%/150%/200% 曾以 Qt 缩放与独立桌面抓图验证，窗口边缘无暗边，QML warnings=0（`docs/plans/LUMA-EXPERIENCE.md:126`）；仅 `link_downloader/next_ui/qml/Main.qml:290` 使用 `Screen.devicePixelRatio` 做 `sourceSize` | dp/sp + `enableEdgeToEdge`；Material 资源有 mdpi–xxxhdpi 启动图标；真机 DPI 未验 | Windows 有模拟/独立桌面证据，但物理多屏、DPI 热切换未验；Android 真机 HiDPI 未取证 |
| 大字体 | 仅 90/100/110/120 四档，102 处字面字号（`UI-008`）；150% 大字号下输入框占位省略为历史已知细节差距（`docs/PROJECT-STATE.md:5`） | sp 随系统缩放；固定 dp 容器尺寸多；未找到大字体测试 | 两端均缺大字体边界验收 |
| 宽屏/平板/折叠屏 | 940×620 最小窗、1200×880 默认、1366/1680/1920 宽窗有截图/布局约束；`StageTokens` 仅随 `windowWidth` 调 `typePoster` 与 `stageGutter` | `android/compose/app/link/mobile/MainActivity.kt:178-180` `maxWidth >= 840.dp` 切左右双栏（0.45 权重）；`material3-window-size-class` 已声明未使用；无折叠铰链处理；仅 1280×800dp 模拟器补验（`docs/PROJECT-STATE.md:13`） | Windows 响应式证据较多；Android 仅单阈值，`UI-009` |

## 3. 主要问题清单（与 findings JSON 一一对应）

| ID | 严重度 | 类别 | 摘要 | 关键证据 |
|---|---|---|---|---|
| `UI-001` | P1 | FACT | 令牌多源、文档与实现漂移、双端无共享来源 | `link_downloader/next_ui/qml/StageTokens.qml:20-68`；`link_downloader/next_ui/tokens.py:94-155`；`design/next_ui/DESIGN_SYSTEM.md:94-96`；`android/compose/app/link/mobile/ui/theme/LinkTheme.kt:28-90` |
| `UI-002` | P2 | FACT | 多色渐变/彩虹发光仍在核心控件，违背单色克制方向 | `link_downloader/next_ui/qml/SpectrumEdge.qml:37-41`；`link_downloader/next_ui/qml/LinkButton.qml:64-71`；`link_downloader/next_ui/qml/PanLibrary.qml:131`；`link_downloader/next_ui/qml/CommandDock.qml:150-175`；`link_downloader/next_ui/qml/TransferRow.qml:234-241`；`link_downloader/next_ui/qml/TransferChart.qml:81-89` |
| `UI-003` | P2 | FACT | 硬编码颜色/字号/圆角/间距绕过令牌 | 141 处 QML hex、102 处字面字号；`link_downloader/next_ui/qml/TransferRow.qml:206-241`、`link_downloader/next_ui/qml/Main.qml:887-1010`、`link_downloader/next_ui/qml/PosterStage.qml:994-1272`；`android/compose/app/link/mobile/ui/components/TasksSurface.kt:301-345`；`android/compose/app/link/mobile/ui/theme/LinkTheme.kt:92-101` |
| `UI-004` | P2 | FACT | 组件原语重复定义，队列任务行两套并行实现 | 9 处 `component Label`、8 处 `component Action`；`link_downloader/next_ui/qml/QueueIsland.qml:430-460` vs `link_downloader/next_ui/qml/TransferRow.qml:284-309`；`LUMA-A-E-REPORT:96` 曾修复岛失败按钮不一致 |
| `UI-005` | P2 | FACT | 格式化、状态映射、范围校验等规则写入 QML | `link_downloader/next_ui/qml/StageTokens.qml:109-175`；`link_downloader/next_ui/qml/EpisodePicker.qml:120-157`；`link_downloader/next_ui/qml/QueueIsland.qml:438-452`；`link_downloader/next_ui/tokens.py:39-67` |
| `UI-006` | P2 | FACT | 无像素级截图回归基线，Android 无 Compose UI 测试 | `tests/test_next_ui_motion.py:193-219`；`android/build.gradle.kts:79-93`；`docs/plans/LUMA-EXPERIENCE.md:93-127` |
| `UI-007` | P2 | FACT | 展开队列岛任务按钮仅鼠标，主按钮无 Accessible.name | `link_downloader/next_ui/qml/QueueIsland.qml:25-49,600-650`；对照 `link_downloader/next_ui/qml/LinkButton.qml:15-19` |
| `UI-008` | P2 | RISK | 大字体仅四级且字面字号不随阶梯；Android 大字体未验 | `link_downloader/settings.py:132-137`；`link_downloader/next_ui/qml/StageTokens.qml:54-62`；`link_downloader/next_ui/qml/SettingsOverlay.qml:578-592`；`android/compose/app/link/mobile/ui/theme/LinkTheme.kt:103-140` |
| `UI-009` | P2 | FACT | Android 仅 840dp 单阈值双栏、未用窗口分级/折叠姿态 | `android/compose/app/link/mobile/MainActivity.kt:178-183,259-270`；`android/build.gradle.kts:90`；`docs/PROJECT-STATE.md:13` |
| `UI-010` | P2 | FACT | Android 动态壁纸色 + Gemini 蓝紫与 Windows 中性单色体系无统一策略 | `android/compose/app/link/mobile/ui/theme/LinkTheme.kt:28-90,92-93,142-164`；`android/compose/app/link/mobile/MainActivity.kt:191-212` |
| `UI-011` | P3 | FACT | 状态/撤销/已完成操作覆盖不一致，无统一状态组件规格 | `link_downloader/next_ui/qml/TimeFilmArchive.qml:532-555`；`android/compose/app/link/mobile/ui/components/TasksSurface.kt:388-460`；`link_downloader/next_ui/controller.py:3483-3509`；`android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt:440-450` |

### 3.1 硬编码扫描明细（口径：`link_downloader/next_ui/qml/` 目录下的 QML 文件（除 `link_downloader/next_ui/qml/StageTokens.qml`））

- 合计：42 文件，141 处 `#RGB/#RRGGBB/#AARRGGBB` 颜色字面量，102 处 `font.pixelSize` 字面量。
- 颜色最多文件：`link_downloader/next_ui/qml/CommandDock.qml` 30（其中 151-175 的四色 aurora RGB 分量与 195-199 的胶囊色）、`link_downloader/next_ui/qml/ChannelRail.qml` 16、`link_downloader/next_ui/qml/Main.qml` 15、`link_downloader/next_ui/qml/TransferChart.qml` 15、`link_downloader/next_ui/qml/GlassSurface.qml` 11、`link_downloader/next_ui/qml/AccountCenter.qml` 10、`link_downloader/next_ui/qml/PosterStage.qml` 8、`link_downloader/next_ui/qml/TransferRow.qml` 8、`link_downloader/next_ui/qml/EnergyRim.qml` 6、`link_downloader/next_ui/qml/LinkButton.qml` 6。
- 字面字号最多文件：`link_downloader/next_ui/qml/PanOpticalAxis.qml` 10、`link_downloader/next_ui/qml/PosterStage.qml` 8、`link_downloader/next_ui/qml/AccountCenter.qml` 8、`link_downloader/next_ui/qml/PanLibrary.qml` 8、`link_downloader/next_ui/qml/QueueWorkspace.qml` 6、`link_downloader/next_ui/qml/Main.qml` 5、`link_downloader/next_ui/qml/TransferRow.qml` 3。
- 代表性违规：`link_downloader/next_ui/qml/TransferRow.qml:206`（16px 文件名）、`:218`（17/13px 百分比）、`:229`（轨道色 `#e7e7e7/#303030`）、`:238-240`（三色 Gradient）；`link_downloader/next_ui/qml/PosterStage.qml:702,711,722,727`（纯黑白遮罩/字色）、`:994`（`#F3F6FA/#1F2630`）；`link_downloader/next_ui/qml/Main.qml:591`（关闭按钮 `#C42B1C`）、`:887-1010`；`link_downloader/next_ui/qml/CommandDock.qml:195-199`（胶囊自用一套深色 `#141821` 等，已在 2026-12-22 后实际发版）。
- Android 扫描：`android/compose/app/link/mobile/LinkViewModel.kt` 无颜色字面量、0 字面 dp/sp；`android/compose/app/link/mobile/ui/theme/LinkTheme.kt` 60 个 `Color(0x...)` 均在主题定义；界面层 `android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt` 116 处字面 dp/sp、`android/compose/app/link/mobile/ui/components/TasksSurface.kt` 60、`android/compose/app/link/mobile/ui/components/PanBrowserSheet.kt` 26、`android/compose/app/link/mobile/ui/components/DialogsAndSheets.kt` 11，`android/compose/app/link/mobile/MainActivity.kt` 4。

### 3.2 业务逻辑进入 UI 的具体点

- `link_downloader/next_ui/qml/StageTokens.qml:109-175`：`sourceColor`、`statusColor`、`formatSpeed`、`formatBytes`、`formatDecimalBytes`、`formatDuration` 全部由 QML 实现；Python `link_downloader/next_ui/tokens.py:39-67` 另有 `QUEUE_STATUS_LABELS`、`OPERATION_LABELS`、`HISTORY_SOURCE_LABELS`。
- `link_downloader/next_ui/qml/EpisodePicker.qml:120-157`：QML 解析并校验范围表达式（中文逗号归一、序号从 1 开始、倒序/越界提示），再调用 `epModel.rangeUncheckedKeys(rangeText)`；错误文案也在 QML。
- `link_downloader/next_ui/qml/TransferRow.qml:284-307`：按 `recoveryAction`、`canPause`、`retryable`、`canResume`、`canOpenLocation` 推导按钮文案、图标、启用状态与调用路径；`link_downloader/next_ui/qml/QueueIsland.qml:438-452,600-647` 另写一套显示来源/副标题/主按钮分支/`discardPartial` 判定。
- Android：`android/compose/app/link/mobile/ui/components/TasksSurface.kt:301-313` 在 UI 层用 `isSystemInDarkTheme()` 与 `card.phase` 映射颜色；`card.canOpen/canPause/...` 已由快照模型提供，可读性较好，但状态色与形状不在主题层。

## 4. 可复用组件缺口与建设方向（渐进式，不重做 UI）

### 4.1 短期（不改变视觉，先把真源与护栏落地）

1. **单一语义令牌清单**：以现有 `link_downloader/next_ui/qml/StageTokens.qml` 语义为基准，形成机器可读清单（颜色角色、字号阶梯、间距/圆角、动效时长、三档主题覆盖），生成或校验 QML/Python；同步 `design/next_ui/DESIGN_SYSTEM.md` 示例并把 `link_downloader/next_ui/tokens.py` 的 `THEME_TOKENS` 标注为未消费/待移除（`UI-001`）。Android 先建立与清单的显式映射表，不在本轮改视觉。
2. **清理多色视觉**：保留 Luma 原图标/徽章；按 `UI-002` 把 `SpectrumEdge` 五色 glow、`CommandDock` 四色 aurora、`TransferRow` 进度三色渐变、`TransferChart` 多色渐变与 `EnergyRim` 改为单色/同色阶透明，依赖 `focusRing`/`progress`/`state*` 令牌，并保留 `isSafe`/高对比即时反馈。
3. **把工具脚本变成门禁**：在 `scripts/workspace_audit.ps1` 或独立只读脚本中加入“硬编码颜色/字号/多色渐变数量只降不升”的检查，报告文件与行号；不阻断探索性提交但进入审查清单。
4. **最小截图回归**：复用 `docs/plans/LUMA-EXPERIENCE.md:93-127` 的隔离桌面/离屏方法，固定字体与窗口尺寸（至少 940×620、1200×880），主题 day/night/contrast、safe 渲染、关键状态（空态、解析结果、选集、队列运行/失败、历史、网盘、确认框），生成可比对基线；把阈值判定与不可控封面剔除写清楚（`UI-006`）。

### 4.2 中期（共享组件与规则归位）

5. **抽取最小共享控件**：在 QML 中提供单一 `LumaLabel`、`LumaAction`（包装 `LinkButton`）、`LumaStateView`（空/加载/错误）与 `LumaTaskRow` 的动作描述接口，消除 9 处 `component Label`、8 处 `component Action` 的重复定义；`QueueIsland` 与 `TransferRow` 共用控制器给出的任务行动作模型（`UI-004`、`UI-007`）。
6. **规则回归模型**：把 `format*`、`statusColor`、任务动作映射与范围解析迁到 Python/模型中，QML 只读结果；补纯 Python 单测，覆盖已存在的 60/200/1000 集与队列模型行为（`UI-005`）。
7. **可访问性与输入**：为展开队列岛任务按钮接入可聚焦控件、`Accessible.role/name`、键盘激活与焦点环；统一图标可读名称规则；把 Windows 120% 字号与 Android fontScale 1.3/1.5/2.0 纳入截图/设备验收（`UI-007`、`UI-008`）。
8. **Android 主题与自适应策略定案**：与负责人确认 Android 是否默认保持 Luma 中性单色（动态取色可选/关闭）；接入已声明的 WindowSizeClass 或删除未用依赖并记录 600/840dp 与折叠姿态规则（`UI-009`、`UI-010`）。

### 4.3 长期（双端共享设计系统）

9. **共享 Token 与组件契约**：以 JSON/规范形式共享语义角色、状态、动效与文案键，Windows 由 QML 读取，Android 由 Compose Token 映射；共享测试向量（状态→文案/动作、格式示例、对比度算法）而无需共享 UI 框架代码。
10. **状态与动作矩阵**：把空/加载/错误/取消/重试/撤销/已完成动作固化为跨端规格表并逐项标注“已实现并有测试 / 部分实现 / 未实现 / 不适用”，每新增状态必须登记（`UI-011`）。

## 5. 截图回归与 Token 共享可行性结论

- **截图回归可行性：可行且成本可控**。项目已有 `create_production_engine` 离屏引擎、隔离数据目录、固定 940×620/1200×880 窗口、safe/full 渲染与 `warnings=0` 断言（`docs/plans/LUMA-EXPERIENCE.md:80-127`、`tests/test_next_ui_motion.py`），但缺少入库基线与稳定字体处理（`docs/KNOWN-ISSUES.md` 记录离屏 Qt 字体库为空需加载 `C:/Windows/Fonts`）。建议只对核心页面/核心控件做少量金色图，并把像素阈值与遮罩区域显式配置，避免随机封面、时间、系统动画导致抖动。Android 待正式开发阶段引入 Compose UI Test/Paparazzi 小套件，先用组件级而非全应用基线。
- **Token 共享可行性：高，但需先解决单一真源**。Windows 的语义角色命名已相对完整（`link_downloader/next_ui/qml/StageTokens.qml`），最大障碍是三套令牌/文档漂移（`UI-001`）与 Android Material 动态色的映射决策（`UI-010`）。建议先以“规范 + 机器可读清单 + 生成/校验脚本”共享，不强制两端共享渲染代码；等双端需求稳定后再评估是否生成 Compose Token。

## 6. 未验证与边界

- 未在可见桌面逐页人工目视验证；未验证读屏（NVDA/TalkBack）、中文输入法组词快捷键冲突、真实 100%–200% 物理多屏 DPI 切换、Android 真机/折叠屏/大字体与动态取色实际观感。
- 未运行任何应用或模拟器；所有“有证据”均来自源码静态核对与历史文档/测试记录，历史截图与基准不作为当前实机结论。
- 本报告不评价经典五页 QWidget 界面的审美升级需求，仅记录其仍保留 `Luma-Classic.cmd` 兼容入口与 `link_downloader/ui/theme.py` 独立色板（与本报告 Windows QML 工作台并行维护，属长期双重维护成本）。
- 未修改任何业务源码、QML、Compose、测试或既有文档；仅新增本报告、`docs/plans/engineering-audit/data/performance-matrix.csv` 与 `.tmp/engineering-audit/parts/findings-AI-06.json`（以及 `.tmp/engineering-audit/AI-06/` 下只读扫描脚本与中间数据）。
