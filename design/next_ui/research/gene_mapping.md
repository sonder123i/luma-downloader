# 开源基因 → 下载器模块映射卡（P1）

- 调研时间：2026-12-19（所有 GitHub 数据取自 `api.github.com` 当日返回；星标/推送时间为当时快照）
- 核验方式与访问状态分级：
  - **已读源码**：拉取到仓库文件树 + 至少 1 个关键源文件正文（并标出路径）；
  - **已读文档**：拉取到 README（仓库元数据来自 GitHub API）；
  - **仅目录**：仅拿到仓库文件树（看到文件命名与结构，未读正文）；
  - **未能在线核验**：网络/权限限制，标注已知来源，不编造细节。
- 本机网络实测：`github.com` 与 `api.github.com` 可直连（HTTP 200）；`raw.githubusercontent.com` 不可达（SSL 失败），因此源码/README 均改走 GitHub API contents/readme 接口。四个灵感站均可直连（HTTP 200，见 §3）。
- 参考约束：本机 PySide6-Essentials 6.12.0 **无 qsb / ShaderEffect 文本着色器不可用**（详见 `qt_qml_env.md` §3），因此下文所有着色器基因只取**数学模型与参数**，落地一律改写成 `Canvas` / `Shapes` / `Rectangle.gradient` / `MultiEffect`（或将来补 `qsb` 后走 `.qsb`）。

我们待映射的 7 个模块（下文简写）：

| 代号 | 模块 |
| --- | --- |
| M1 | 悬浮命令坞 |
| M2 | GPU 氛围画布 |
| M3 | 光学玻璃前景层 |
| M4 | 海报舞台 / 光轴网盘分栏 / 时间胶片历史 |
| M5 | 多轨能量波形与阶段灯珠 |
| M6 | 共享元素飞入悬浮队列岛 |
| M7 | 磁吸侧滑参数舱 |

---

## 1. Qt / GLSL / 材质 / 动效源码

### 1.1 `BroNekoX/QueMusic` — 基于 QtQuick 的 C++20/Qt6 音乐播放器

- 来源：https://github.com/BroNekoX/QueMusic ｜ 访问状态：**已读源码**（README、文件树 685 项、`web: cpp/module/SpringAnimator.cpp`、`shaders/cardblur.frag` 已读正文；其余着色器仅目录）
- 事实：Qt 6.12.1、C++20 + QML、C++ 语言、Apache-2.0（GitHub API，⚠️ 见 `license_compliance.md` 的 README 附加声明）、约 291 stars、最后推送 2026-12-10。
- **只偷最封神的 1 个设计**：「**整条玻璃卡片链路合并进一个着色器**」——README 明说旧方案是 `ShaderEffectSource + MultiEffect(模糊+饱和) + 圆角遮罩`，新版把「取样 → 模糊 → 提饱和 → 圆角裁剪」合进 `shaders/cardblur.frag`：同一 mip 层级、stride-1 的 7×7 2D tent 核（`lod0 = clamp(log2(radius/TAPS/2), 0, 5)`，权重全用 float 避免 GLSL ES 严格驱动报错）+ 亮度公式 `gray = dot(col.rgb, vec3(0.299,0.587,0.114))` 做饱和度混合 + 预乘 alpha 补底色 `col.rgb += fillColor.rgb * (1.0 - col.a)` + 圆角 `roundedBoxSDF` 的 `smoothstep` 抗锯齿裁切。这是「光学玻璃前景层」最省的数学结构。
- 另可偷（次级）：「**解析解阻尼弹簧动画器**」`cpp/module/SpringAnimator.cpp`：`ω = 8 / duration`、`ζ = 1 - 0.5 * bounce`（bounce∈[0,1]），临界/欠阻尼两套解析解、`dt` 截断到 50 ms、相对静止阈值 `max(1e-6, 1e-4*peak)`。见 `motion_shader_params.md` §1。
- **明确弃什么**：
  - 弃其 `ShaderEffect.fragmentShader` 运行时 GLSL 路线——本机缺 qsb，装不上就直接不出图（`qt_qml_env.md` §3/§4）；我们只把公式搬去做 Canvas/MultiEffect 近似或预编译 `.qsb`。
  - 弃其自研音频引擎、多平台音源接入、插件体系等整包复杂度（与本下载器无关）。
  - 弃其 README 的「仅供学习研究、禁止商用」附加声明下的任何资源（logo/截图/字体/音频样式）。
- **映射模块**：**M3（光学玻璃前景层）** 主供；**M2（氛围画布）** 取其 `shaders/bg_*.frag` 的分层思路（仅目录级证据：`bg_cubes/bg_stage/bg_stars/bg_void/fluid.frag`）；**M7（磁吸侧滑参数舱）** 与 M6 用其弹簧参数语义。

### 1.2 `amll-dev/applemusic-like-lyrics` — 类 Apple Music 逐字歌词/流体背景组件库

- 来源：https://github.com/amll-dev/applemusic-like-lyrics ｜ 访问状态：**已读源码**（README、树 688 项、`packages/core/src/bg-render/shaders/noise.frag.glsl`、`mesh-renderer/cp-generate.ts`、`mesh-renderer/mesh.frag.glsl` 已读；`palette/*` 仅目录）
- 事实：TypeScript、AGPL-3.0、约 2,253 stars、最后推送 2026-11-28；作者标注「寻找协作者/维护者」。
- **只偷最封神的 1 个设计**：「**网格渐变背景（Mesh Gradient）的‘控制点 + 平滑 + 音频体积耦合 + 1/255 三角抖动’整套数学**」：
  - `mesh.frag.glsl`：`volumeEffect = u_volume * 2.0`，按 `u_volume` 做 UV 缩放/旋转（`rotatedUV * max(0.001, 1.0 - volumeEffect) + 0.5`，中心偏 `v_uv - vec2(0.2)`），亮度随音量 `max(0.5, 1.0 - u_volume*0.5)` 衰减，加 `smoothstep(0.8, 0.3, dist)` 暗角 `mask = 0.6 + vignette*0.4`；
  - `noise.frag.glsl`：抖动 `dither = (1/255)*gradientNoise(gl_FragCoord.xy) - (0.5/255)`，`gradientNoise(uv)=fract(52.9829189*fract(dot(uv, vec2(0.06711056,0.00583715))))`（Jiménez 交错梯度噪声，原文引用 Call of Duty 后处理分享）→ 直接解决大面积暗色渐变 8-bit 色带；
  - `cp-generate.ts`：随机控制点 + 3×3 `[1,2,1;2,4,2;1,2,1]/16` 核做 2 轮平滑，边缘固定，取代手写预设网格；
  - `palette/`：`kmeans.ts` / `octtree.ts` / `histogram.ts` / `color-utilities.ts` 做主色提取（仅目录级证据，未读正文）。
- **明确弃什么**：弃其 DOM/React/Vue 绑定、PIXI/canvas 渲染实现、TTML/逐字歌词数据链（我们不搬歌词渲染器）；弃 AGPL 代码本体（一律不复制实现代码，只取公开的数学公式与常量）。弃 60fps 全帧率重绘（SPlayer 实际降级为 30fps、`renderScale 0.5`，见 1.10）。
- **映射模块**：**M2（GPU 氛围画布）** 主供；其 `flowSpeed` / `lowFreqVolume` / `renderScale` 参数 → M5 的能量联动接口。

### 1.3 `Kyant0/AndroidLiquidGlass`（Backdrop）— Compose Multiplatform 液态玻璃效果库

- 来源：https://github.com/Kyant0/AndroidLiquidGlass ｜ 访问状态：**已读源码**（README、树 289 项、`backdrop/src/commonMain/kotlin/com/kyant/backdrop/internal/Shaders.kt` 已读）
- 事实：Kotlin、Apache-2.0、约 5,192 stars、默认分支 `kmp`、最后推送 2026-12-12；文档站 kyant.gitbook.io/backdrop。
- **只偷最封神的 1 个设计**：「**圆角矩形 SDF 折射采样，仅边缘一圈折射（refractionHeight），内部原样取样**」——`Shaders.kt` 的 AGSL 逻辑：
  - `sdRoundedRect(coord, halfSize, radius)`；`if (-sd >= refractionHeight) return content.eval(coord);`（内部不动）；
  - `circleMap(x) = 1 - sqrt(1 - x*x)`；`d = circleMap(1 - (-sd)/refractionHeight) * refractionAmount`；取 `gradient = normalize(gradSdRoundedRect(centeredCoord, halfSize, min(radius*1.5, min(halfSize.x, halfSize.y))) + depthEffect * normalize(centeredCoord))`；再采样 `content.eval(coord + d * grad)`；
  - 带色散版本加 `chromaticAberration * ((x*y)/(halfW*halfH))` 做 RGB 通道偏移（`RoundedRectRefractionWithDispersionShaderString`）。
  - 这是「用最少采样做出‘边缘透镜感’」的关键：只有在离圆角边缘 `refractionHeight` 像素内才偏移 UV，且偏移量沿圆弧拱高 `1 - sqrt(1 - x²)` 分布。
- **明确弃什么**：弃 AGSL/Skia RuntimeShader 运行时依赖、弃 Compose 组件 API（`LiquidButton/Slider/Toggle` 等，星标高但与我们 QML 架构无关）；弃其 `RuntimeShaderCache` 动态编译思路（本机无 qsb，跑不通）；只取几何/折射数学。
- **映射模块**：**M3（光学玻璃前景层）** 主供——QML 中不做真 UV 折射时，用「边缘 1–2px 高光带 + 圆角 SDF 同式渐变」模拟；若未来上 `.qsb`，这就是首选片元逻辑。

### 1.4 `styropyr0/Prismal` — Android OpenGL ES 2.0 液态玻璃渲染库

- 来源：https://github.com/styropyr0/Prismal ｜ 访问状态：**已读源码**（README 全文 47KB、树 204 项、`Prismal/src/main/java/com/matrix/prismal/utils/SpringAnimator.kt` 已读；`res/raw/fragment_shader.glsl` 等仅目录）
- 事实：Kotlin、MIT、约 71 stars、最后推送 2026-11-07；README 指向后继 `PrismalAGSL`（AGSL/RuntimeShader，GPU/内存更省，未核验）。
- **只偷最封神的 1 个设计**：「**光学参数配方 + 按压双弹簧**」：
  - 参数表（README 实录）：`IOR 1.55`（范围 1.0–2.0）、`blurRadius 2.0–2.5 dp`、`chromaticAberration 2.0 px`、`thickness`/`refractionHeight`、`minSmoothing 1.0`、`specular/shininess`（Blinn-Phong）、`fresnelReflect`、`lensRefractionScale`、`shadowSoftness`、`transmittance`、`captureDownsample`（off/subtle/balanced/aggressive，按模糊半径自动）；
  - 按压反馈同时跑两条弹簧：**scale 弹簧 + optics 弹簧**（按住时模糊→0、色散→3.5 px、透镜放大；释放回弹），`setOnClickWithAnimationListener` 默认按压缩放 0.96 + 径向触控光晕；
  - `BackdropCaptureBatch`/`PrismalScene`：多块玻璃共享一次根视图捕获 + 一次最大半径模糊（单块 1 张纹理 → 共享 1 次抓取 + 每成员 1 层），并在 README 给出「单块 vs 共享」的 GL surface 开销对比；
  - `SpringAnimator.kt`：`d = 2 * dampingRatio * sqrt(stiffness)`、半隐式欧拉、子步长上限 `MAX_STEP = 1/240 s`、`dt` 上限 0.048 s、阈值 `0.001f`/`|v| < threshold*10`——帧率无关的稳定积分器写法。
- **明确弃什么**：弃每块玻璃各自抓背景的默认模式（多面板场景开销大；我们学它的「共享抓取/共享一次模糊」）；弃真实折射模糊在低端设备的全开（参数给上限：`blurRadius ≤ 2.5*?` 需 P3 实测）；弃 Android View/Bitmap 捕获方案（我们是 QML，无此问题）。
- **映射模块**：**M3（光学玻璃前景层）** 参数源；**M6 / M7** 的按压与展开回弹用它的「双弹簧」思想；`BackdropCaptureBatch` 的共享捕获思路 → M3 多层玻璃只做一次模糊底图。

### 1.5 `ybouane/liquidglass` — WebGL 液态玻璃 JS 库

- 来源：https://github.com/ybouane/liquidglass ｜ 访问状态：**已读源码**（README、树 22 项、`src/shaders.ts` 头部 110 行、`src/defaults.ts` 全文已读；`src/LiquidGlass.ts` 仅目录）
- 事实：TypeScript、**GitHub API `license = null`（仓库无 LICENSE 文件）**、约 736 stars、最后推送 2026-09-30；demo `liquid-glass.ybouane.com`（未访问）。
- **只偷最封神的 1 个设计**：「**一份可调默认值 + 9-tap 可分离高斯（6 遍）+ 双层（清晰背景/预模糊背景）混合采样**」：
  - `defaults.ts` 默认：`blurAmount 0`、`refraction 0.69`、`chromAberration 0.05`、`edgeHighlight 0.05`、`specular 0`、`fresnel 1.0`、`distortion 0`、`cornerRadius 65`、`zRadius 40`、`opacity 1.0`、`saturation 0`、`tintStrength 0`、`brightness 0`、`shadowOpacity 0.30 / spread 10 / offsetY 1`、`bevelMode 0`（双凸药丸截面）/`1`（圆顶）；`BLUR_ITERATIONS = 6`、`SHADOW_PAD = 20`；
  - `shaders.ts`：9-tap 单方向高斯权重 `[0.227027, 0.194594×2, 0.121622×2, 0.054054×2, 0.016216×2]`（H/V 交替共 6 遍）；玻璃片元同时采 `u_bgTex`（清晰）与 `u_blurTex`（预模糊），按边缘权重混合；`FS_GLASS` 注释列出圆角 SDF + 双凸截面高度场 + 双面折射 + 色散 + Fresnel + 多光源 Blinn-Phong + 冷色 tint + 内描边 + 投影 + AA mask；
  - 架构上把「DOM/Canvas 抓帧 → blit → 模糊 → 玻璃合成 → 逐层写回」拆成固定阶段，玻璃在前一层之上能折射到下面那块玻璃（由于是 Web，我们必须换实现，但**阶段划分**可照抄）。
- **明确弃什么**：**代码一行都不抄**（无许可证，默认版权保留；只可阅读学习公知数学：SDF、Blinn-Phong、Fresnel、9-tap 高斯权重本身是公开标准）；弃其 HTML→canvas 抓帧（`html-to-image`/SVG foreignObject，重且不适合 Qt）；弃 WebGL1 的 `mediump` 精度假设。
- **映射模块**：**M3（光学玻璃前景层）** 参数表与「先预模糊一次、每块玻璃按边缘权重混合清晰/模糊双采样」的省算力结构；`zRadius`/`bevelMode` 用于 M1 命令坞胶囊的拱面感。

### 1.6 `DevSon1024/Nosved-Player` — Material 3 Expressive + mpv 的 Android 视频播放器

- 来源：https://github.com/DevSon1024/Nosved-Player ｜ 访问状态：**仅目录 + 已读文档**（README、树 476 项；Kotlin 源文件未读）
- 事实：Kotlin、Jetpack Compose、MIT、约 80 stars、最后推送 2026-12-17；引擎从 ExoPlayer 迁到 `mpv-android`；README 强调 Material You 动态取色、AMOLED 纯黑、深色主题、Compose 状态驱动动画。
- **只偷最封神的 1 个设计**：「**从封面/画面取色的动态主题（Material You 动态色）作为整窗唯一色彩源，并提供 AMOLED 纯黑档**」——把「色彩来自内容、壳层不另造颜色」做成系统；同时保留一个纯黑档（OLED/省电）而非仅暗色。
- **明确弃什么**：弃其完整视频播放器 UI 骨架（底部抽屉控制台、播放列表卡片等 Material 3 组件堆叠，移动端手势逻辑不迁移到桌面）；源文件未读，**不引用任何具体动画时长/缓动数值**。
- **映射模块**：**M2（GPU 氛围画布）** 的主色提取产品语义（氛围色只源于当前封面/视频帧）；**M4（海报舞台）** 的「AMOLED 纯黑」省电/降级主题档。

---

## 2. 交互与空间结构标杆

### 2.1 `ciderapp/Cider` — Apple Music 客户端 Cider 1（Electron + Vue2）

- 来源：https://github.com/ciderapp/Cider ｜ 访问状态：**已读源码**（README、树 553 项、`src/renderer/views/components/queue.ejs` 已读；Cider 2 闭源）
- 事实：JavaScript（Electron + Vue 2 + Webpack）、AGPL-3.0、约 7,093 stars、README 声明仓库已归档（最后推送 2024-12-10）；Cider v2 为闭源商业客户端（cider.sh，未核验）。
- **只偷最封神的 1 个设计**：「**播放队列 = 独立可拖拽重排的列表面板，当前项置顶（queue[0] 永远=正在播放），带 History 双页签**」——`queue.ejs` 用 `<draggable v-model="queueItems">`，渲染时跳过 `position===0` 的当前播放项，其后每行「32px 封面 + 标题/艺人—专辑两行 + explicit 徽标 + 时长」，支持多选（`selectedItems`）、双击播放、右键菜单、底部批量操作栏、Header 右侧无限循环（autoplay）开关。`history` 与 `queue` 共用面板，仅 `v-if="page == 'queue'"` 切换头部文案与列表。
- **明确弃什么**：弃 Electron/Vue 整包实现与 AGPL 代码；弃其把「现在播放」隐式混在队列数组 0 号位的做法（我们队列岛应把「当前/待下」在数据模型上分开，视觉连续但状态别耦合）；弃 v1 已归档的组件栈。
- **映射模块**：**M6（共享元素飞入悬浮队列岛）** 主供（队列岛就是「队列 + 历史」双页签 + 当前项悬停顶部）；**M4（时间胶片历史）** 取 History 复用同一面板的思路。

### 2.2 `Predidit/Kazumi` — Flutter 番剧采集/在线观看

- 来源：https://github.com/Predidit/Kazumi ｜ 访问状态：**仅目录 + 已读文档**（README、树 858 项）
- 事实：Dart/Flutter、GPL-3.0、约 46,425 stars、最后推送 2026-12-18；多端（Android/Windows/macOS/Linux/iOS/HarmonyOS/Web）；规则用最多 5 行 XPath 选择器；实时 Anime4K 超分；README 明示图标版权归画师且**不可自由使用**。
- **只偷最封神的 1 个设计**：「**‘规则即内容’的自描述采集卡**」——用户可编辑 5 行 XPath 规则，规则可导入/导出/分享；页面结构（`lib/pages/info/info_page.dart` + `info_tabview.dart` 34KB/22KB，`lib/pages/collect/collect_*` 收藏库，`lib/pages/history/history_*` 历史，`lib/pages/download/download_episode_sheet.dart` 选集下载弹层，`lib/pages/settings/theme_settings_page.dart` 主题设置）都围绕「条目详情页 → 剧集/来源切换 → 下载/收藏」这条轴。
- **明确弃什么**：弃其自建规则分享/爬虫采集体系（合规与维护成本高）；弃其图标/截图/美术资源；弃 Flutter 桌面渲染路线的性能取舍对比（不搬实现，GPL 代码不碰）。
- **映射模块**：**M4（海报舞台：条目详情→分集/来源切换）** 与 **M5（阶段灯珠：解析→选集→下载→完成 的状态阶段可读化，对应其 `download_episode_sheet` 的选集弹层心智）**；不直接映射代码。

### 2.3 `tsukinaha/tsukimi` — Rust/GTK4 的 Jellyfin 桌面客户端

- 来源：https://github.com/tsukinaha/tsukimi ｜ 访问状态：**已读源码**（README、树 534 项、`crates/tsukimi/src/ui/mpv/control_sidebar.rs` 头部已读）
- 事实：Rust、GPL-3.0、约 3,112 stars、最后推送 2026-12-14；GTK4/libadwaita + GStreamer/mpv（`crates/mutsumi` 提供 mpv gpu-next 嵌入与 `control_sidebar.blp`/`player.blp` 蓝图）。
- **只偷最封神的 1 个设计**：「**播放器右侧滑出的‘控制侧栏’（MPVControlSidebar）**」——模板独立成 `control_sidebar.blp`/`.ui`，把播放速度、快进/快退步长、视频缩放（`video_upscale`）、音频声道、硬件解码互操作、字幕描边样式、弹幕缩放/搜索/同步等参数都收进一个可滑动抽屉，用 `options_matcher` 把 UI 值映射为后端选项并立即写回；主界面其余部分保持干净。这正是「参数多但平时不占屏」的空间解。
- **明确弃什么**：弃 GTK/libadwaita 控件与 Rust 代码；弃其 `mpv` 嵌入与弹幕生态（非下载器职责）；弃 Linux-only 的交互假设（我们的参数舱是跨平台自绘）。
- **映射模块**：**M7（磁吸侧滑参数舱）** 主供（参数分组、打开即用、改完即生效、关闭不打断当前任务流）。

### 2.4 `SPlayer-Dev/SPlayer`（原 `imsyy/SPlayer`，GitHub 301 重定向）— Vue3 + Electron 音乐播放器

- 来源：https://github.com/SPlayer-Dev/SPlayer ｜ 访问状态：**已读源码**（README、树 820 项、`src/components/AMLL/BackgroundRender.vue` 已读）
- 事实：TypeScript/Vue3/Naive UI/Electron、**AGPL-3.0**（README 有「严肃警告」条款，要求衍生同样 AGPL 并保留版权）、约 7,338 stars、最后推送 2026-06-10；README 声明项目进入维护模式，后续转 SPlayer-Next（未核验）。`imsyy/SPlayer` 现 301 到此仓库。
- **只偷最封神的 1 个设计**：「**把歌词/背景渲染外包给 AMLL Core，并用一组‘量化好的默认运行时参数’直接约束性能预算**」——`BackgroundRender.vue` 用 `@applemusic-like-lyrics/core` 的 `MeshGradientRenderer`，默认 `fps: 30`、`flowSpeed: 2`、`hasLyric: true`、`lowFreqVolume: 1.0`、`renderScale: 0.5`、`playing: true`，以 props 统一驱动 `setAlbum / setFPS / setFlowSpeed / setRenderScale / setLowFreqVolume / setHasLyric`。这给了我们一套**可直接抄作业的默认值**（低分辨率渲染再放大 + 30fps + 音量驱动流速/缩放）。
- **明确弃什么**：弃 AGPL 代码与 Naive UI 组件链；弃其 Web 端 30 帧全屏 mesh 可持续性在桌面 Qt 里原样重放（我们改用 Canvas/少量大模糊光斑，见 `motion_shader_params.md`）；弃「网络音乐源」相关一切。
- **映射模块**：**M2（GPU 氛围画布）** 主供默认参数与 `lowFreqVolume` 接口；**M5（多轨能量波形）** 复用其「低频能量 0–1 → 视觉」的映射。

### 2.5 `raycast`（应用本体闭源；公开仓库 `raycast/extensions`）

- 来源：https://github.com/raycast/extensions ｜ 访问状态：**已读文档**（README、树 69,400 条目截断；Raycast 主应用为闭源商业软件，**未能在线核验其内部实现**）
- 事实：`raycast/extensions` 为 TypeScript、MIT、约 7,901 stars、最后推送 2026-12-18，含 Raycast Store 全部扩展与开发者文档入口（developers.raycast.com）。
- **只偷最封神的 1 个设计**：「**全局热键唤起的单入口命令面板（Command Palette）——输入即搜索，结果列表 + 右侧详情/操作（Action Panel）两栏，快捷动作随时可呼出**」——这一交互范式属于产品层公开形态（本卡不对其闭源实现/私有 API 作任何源码级断言）；`extensions` 仓库仅作为「扩展清单 + 命令模型（每个扩展声明 commands）」的公开佐证。
- **明确弃什么**：弃 Raycast 应用本体（闭源，不可复制资源/主题/图标）；弃其扩展运行时与 React API；弃「everything 皆命令」的过深抽象（下载器只需链接输入、队列操作、历史回看几类命令）。
- **映射模块**：**M1（悬浮命令坞）** 主供（全局唤出、搜索/粘贴即解析、结果 + 动作双栏、键盘优先）；**M6（队列岛）** 取「操作不离开当前上下文」的 Action 浮层习惯。

### 2.6 `NickvisionApps/Parabolic` — C#/GNOME 的 yt-dlp 前端

- 来源：https://github.com/NickvisionApps/Parabolic ｜ 访问状态：**仅目录 + 已读文档**（README、树 309 项）
- 事实：C#、**MIT**（GitHub API；并非任务书举例的 GPLv3，实测纠正见 `license_compliance.md`）、约 7,988 stars、最后推送 2026-12-15；提供 GNOME（WebKitGTK 蓝图）与 WinUI 两套前端（文件树实测存在 `Nickvision.Parabolic.GNOME/Blueprints/*.blp` 与 `Nickvision.Parabolic.WinUI/`、`Nickvision.Parabolic.Shared/`），功能：多格式、并发、元数据/字幕、Keyring、History 对话框、下载行 `DownloadRow.blp`。
- **只偷最封神的 1 个设计**：「**下载行（DownloadRow）作为唯一状态容器**」——单条任务行内合并：封面缩略图、标题、进度、速度/ETA、暂停/恢复/取消/重试、以及「完成后打开/查看文件」动作；`HistoryDialog` 用同一套行控件显示已完成项，`AddDownloadDialog` 只管解析与参数（质量/格式/字幕/分组）。历史与活动队列**共用行组件**，视觉语言统一。
- **明确弃什么**：弃 GNOME 原生样式/蓝图与 WinUI XAML 双栈维护成本；弃其重型依赖栈（WebKitGTK 等）；源文件未读，不引用其具体配色/动效数值。
- **映射模块**：**M5（多轨能量波形与阶段灯珠）+ M4（时间胶片历史）** 主供：同一「任务行」贯穿活动队列与历史胶片；**M6** 取「行内动作不外弹」原则。

### 2.7 `amir1376/ab-download-manager`（AB Download Manager）— Kotlin Compose Desktop 下载器

- 来源：https://github.com/amir1376/ab-download-manager ｜ 访问状态：**仅目录 + 已读文档**（README、树 1,789 项）
- 事实：Kotlin（Compose Multiplatform 桌面 + Android + 共享模块）、Apache-2.0、约 19,945 stars、最后推送 2026-12-14；特性：多连接提速、队列与调度器、浏览器扩展、多平台、多主题（Dark/Light/Black 等）。
- **只偷最封神的 1 个设计**：「**首页即‘列表页 + 分类/过滤器 + 队列’的仪表盘式布局，且把队列做成可多套的实体（QueuesPage / QueueInfoComponent / home/sections）**」——目录里 `desktop/.../pages/home/HomePage.kt`(35KB)、`sections/TableDownloadItem.kt`(14KB，表格式下载项)、`sections/DownloadList.kt`、`Filters.kt`、`category/Categories.kt`、`sections/queue/Queues.kt`(12KB)、`pages/queue/QueuesPage.kt`(16KB)；共享 `shared/.../theme/DefaultThemes.kt`、`ThemeManager.kt` 与 `MaterialRipple.kt`（自绘涟漪）。即：**下载项用‘表格式行 + 分类/过滤’承载高密度信息，队列是独立可管理对象，主题是内置多套+可配置**。
- **明确弃什么**：弃 Compose 实现与 Material 组件外观；弃「多连接/调度器」功能范围（与本项目无关）；源文件未读，不引用具体色值。
- **映射模块**：**M4（光轴网盘分栏 / 时间胶片历史：网盘来源分栏 + 过滤）**、**M1（命令坞的过滤/命令入口）**、**M5（表格式多任务行）**；其 `MaterialRipple` 想法 → 按压反馈改用我们自己的光斑（见 `motion_shader_params.md`）。

### 2.8 `imsyy/yt-dlp-gui` — Tauri 2 + Vue 的 yt-dlp 桌面 GUI

- 来源：https://github.com/imsyy/yt-dlp-gui ｜ 访问状态：**仅目录 + 已读文档**（README、树 454 项）
- 事实：Rust/Tauri 2 + Vue、MIT、约 861 stars、最后推送 2026-12-17；主打轻量（README 称 ~10 MB 安装包）、粘贴链接即预览标题/缩略图/时长/格式、队列支持暂停/恢复/取消、实时速度与 ETA、工具箱（缩略图/字幕/直播聊天归档/插件管理）。
- **只偷最封神的 1 个设计**：「**粘贴即预览的‘解析前卡’**」——首页把「粘贴 URL → 立即出视频信息卡（缩略图 + 标题 + 时长 + 格式/画质选择 + 下载行为开关）」做成第一屏主流程，`src/components/home/VideoInfoCard.vue` / `DownloadOptionsCard.vue` / `ExtraOptionsCard.vue` / `SubtitleCard.vue` / `DownloadBar.vue`，并用 `stores/download.ts`(21KB)、`stores/pending.ts` 管理排队/待定态；`ToolManager.vue` 把工具箱收进一个总入口而非平铺菜单。
- **明确弃什么**：弃 Tauri/Web 技术栈与具体组件实现；弃它的工具箱广度（直播存档、插件管理不必跟）；源文件未读，不引用视觉细节。
- **映射模块**：**M1（命令坞：粘贴→预览→确认的最小流）**、**M4（海报舞台：解析后的大封面信息卡）**、**M7（参数舱：画质/编码/字幕等高级选项收进抽屉）**。

---

## 3. 灵感库（动效与排版）

> 说明：四个站点均为商业/社区灵感库，**只作审美与结构参考**，不下载、不二次分发其截图或视频。站点可访问性于 2026-12-19 实测。

### 3.1 `60fps.design`

- 来源：https://60fps.design/ ｜ 访问状态：**已读首页元信息**（HTTP 200；`<title>` = "60fps: UI animations from the best iOS apps"，description = "Real interactions from the best iOS apps, recorded and broken down frame by frame..."）
- **只偷最封神的 1 个设计**：「**把动效拆成逐帧时间轴来讲**」——它把真实交互录屏按帧拆解，强调 duration / 缓动阶段 / 起始帧与结束帧状态。对我们：每个自制动效（M6 飞入、M7 侧滑、M1 命令坞展开）都应按「帧级阶段表」交付验收（见 `motion_shader_params.md` §1 分段时间表），而不是只写一个时长。
- **明确弃什么**：不把站点里的 iOS 视觉样式（大圆角液态玻璃原样）直接当设计规范；不抓取/复刻其截图与视频。仅用于参考「帧率 60fps 承诺、分段缓动」。
- **映射模块**：**M6（共享元素飞入队列岛的逐帧编排）**、**M7、M1** 的动效验收表。

### 3.2 `godly.website`

- 来源：https://godly.website/ ｜ 访问状态：**已读首页元信息**（HTTP 200；title "Recent — Design Inspiration"，desc "The best design inspiration on the Internet."）
- **只偷最封神的 1 个设计**：「**高对比排版 + 全幅沉浸式单屏英雄区（hero）的编辑感**」——面向网站设计的精选库里，最值得学的是它推崇的「大字号、强留白、每屏一个焦点」的海报式层次，用来约束我们海报舞台的字体层级与留白比例（具体页面未逐一核验，不引用特定站点样式）。
- **明确弃什么**：弃重营销页式滚动叙事与花哨进场（工具类客户端不需要长滚动动画）；不复制站点内收录的任何作品视觉。
- **映射模块**：**M4（海报舞台/封面主视觉的排版层级）**。

### 3.3 `layers.to`

- 来源：https://layers.to/ ｜ 访问状态：**已读首页元信息**（HTTP 200；title "Layers | A home for designers"，desc "Explore the latest design layers from the community"）
- **只偷最封神的 1 个设计**：「**把设计拆成可叠放/复用的‘layer（图层）’并带作品元数据卡（作者、标签、制作过程）展示**」——社区以「图层 + 过程」为最小单元组织内容。对我们：界面组件也按「层」治理——氛围层（M2）/ 玻璃前景层（M3）/ 内容层（M4）/ 浮层（M1、M6、M7）各自独立降级、独立对齐像素，不互相嵌套毁性能（与 QueMusic 的「少嵌套」同向）。
- **明确弃什么**：不把社区作品的视觉风格当模板；不抓取站内作品图。
- **映射模块**：**M3（分层渲染/降级分层的架构隐喻）**、**M2/M4 解耦**。

### 3.4 `mobbin.com`

- 来源：https://mobbin.com/ ｜ 访问状态：**已读首页元信息**（HTTP 200；title "Mobbin — UI & UX design inspiration for mobile & web apps"，desc 称 600,000+ 可搜索的移动/网页 App 截图）
- **只偷最封神的 1 个设计**：「**按流程（flow）逐屏看真实 App 任务流**」——相比单屏美图，它把「从入口到下钻到结果」的连续屏幕串成 flow。对我们：评审时把「粘贴链接 → 预览 → 入队 → 参数舱 → 下载 → 历史回看」串成同一 flow 的快照逐屏对比，而不是孤立评审每个页面。
- **明确弃什么**：付费截图库内容不下载、不作素材复用；莫把移动端底部 Tab 习惯原样搬到桌面（我们的空间骨架由 M4/M7 定义）。
- **映射模块**：全局验收流程（M1→M4→M7→M6→M5→M4 历史）的「flow 评审法」。

---

## 4. 模块 → 设计来源总表

| 模块 | 主要基因来源 | 次级来源 | 本机落地约束（见 `qt_qml_env.md`） |
| --- | --- | --- | --- |
| **M1 悬浮命令坞** | raycast（命令面板+搜索/动作双栏）、imsyy/yt-dlp-gui（粘贴即预览） | ABDM（过滤/快命令）、Cider（队列页签双态） | 纯 QtQuick.Controls（`Basic` 兜底）+ 矩形/阴影；不依赖 shader |
| **M2 GPU 氛围画布** | AMLL（mesh 渐变公式、1/255 抖动、音频体积耦合）、SPlayer（30fps / renderScale 0.5 / flowSpeed 2 / lowFreqVolume）、Nosved（色彩源于内容+纯黑档） | QueMusic `bg_*.frag` 分层、godly 排版留白 | **不能**用 ShaderEffect 文本 GLSL：用 Canvas 径向渐变光斑 + 预渲染底图 + 慢速变换；RHI 可用 MultiEffect 模糊；Software/省电切静态 |
| **M3 光学玻璃前景层** | QueMusic `cardblur.frag`（SDF+提饱和+圆角单链）、Prismal（光学参数配方、双弹簧按压、共享捕获）、Kyant `Shaders.kt`（边缘圆角折射）、ybouane（默认值表、双采样混合） | — | RHI：`MultiEffect`（blur/saturation）+ 圆角遮罩 + 1px 渐变描边近似 Fresnel；Software：高不透明哑光层。**禁用 ShaderEffect** |
| **M4 海报舞台 / 光轴网盘分栏 / 时间胶片历史** | yt-dlp-gui（VideoInfoCard 主视觉）、Kazumi（详情→选集/来源）、Parabolic（DownloadRow 历史复用）、Cider（History 页签）、ABDM（分类/过滤仪表盘） | godly（海报排版）、layers.to（分层）、mobbin（flow 评审） | 常规 Item/ListView/GridLayout；胶片滚动给每项 `layer.enabled` 慎用，直接用静态渐变 |
| **M5 多轨能量波形与阶段灯珠** | Parabolic（行内状态容器）、SPlayer `lowFreqVolume`（0–1 能量映射）、Kazumi `download_episode_sheet`（阶段化选集流程） | ABDM 表格式行 | 波形用 `Canvas` 绘制（实测 Software 可画）；灯珠=小 Rect + 颜色状态 + Spring 过渡 |
| **M6 共享元素飞入悬浮队列岛** | Cider `queue.ejs`（队列岛当前项置顶 + History 双页签 + 拖拽重排）、60fps（逐帧编排） | Prismal 双弹簧、raycast Action 习惯 | 共享元素用「源项与目标项同图同尺寸起止的位移/缩放动画」；不能用 shader |
| **M7 磁吸侧滑参数舱** | tsukimi `control_sidebar`（参数收进侧滑抽屉、即时生效）、yt-dlp-gui（高级选项不占主屏） | QueMusic/Prismal 弹簧、60fps 帧表 | 用 `SpringAnimation` 实测区间（spring 3–5 / damping 0.2–0.5）或解析弹簧实现 |

---

## 5. 未能在线核验 / 局限声明

- **Raycast 应用本体**：闭源商业软件，仅核验到开源扩展仓库 `raycast/extensions`（MIT）与其 README；命令面板的内部实现、精确动效参数**未能在线核验**，卡内只描述公开的产品交互形态。
- **Cider 2**：闭源（cider.sh），未核验；卡内只基于已归档的 Cider 1 仓库源码。
- **`ybouane/liquidglass`**：仓库 `license = null`，未发现 LICENSE 文件；`src/LiquidGlass.ts`、`src/GlassRenderer.ts`、`site/*` 未读正文（仅目录+README+shaders head+defaults）。
- **PrismalAGSL**（Prismal 后继）与 **SPlayer-Next**：未访问、未核验，不在映射依据内。
- 除 QueMusic、AMLL、AndroidLiquidGlass、Prismal、ybouane、Cider、SPlayer、tsukimi 的上述列明文件外，其余仓库（Nosved、Kazumi、Parabolic、ABDM、yt-dlp-gui、raycast/extensions）**只到 README+目录级**，未读源文件正文，因此卡内不对其具体数值/类名作断言（只引用文件路径名与 README 表述）。
- 四个灵感库只核验了首页 HTTP 200 与 `<title>`/description 元信息，未逐页浏览。
- 未拉取任何第三方截图/图片/视频；`.\.tmp\next_ui_p1\gh\` 下仅存 GitHub API 的文本元数据、README 与少量源码文本（用于核对，未进入交付目录）。
