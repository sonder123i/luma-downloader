# 动效曲线与 Shader 数学模型参考（P1 → 供 P2/P3 落地）

- 成文：2026-12-19
- 依据：开源项目源码（QueMusic `SpringAnimator.cpp`、`cardblur.frag`；AMLL `mesh.frag.glsl`、`noise.frag.glsl`、`cp-generate.ts`；Prismal `SpringAnimator.kt` + README；Kyant `Shaders.kt`；ybouane `defaults.ts`/`shaders.ts`；SPlayer `BackgroundRender.vue`）＋ **本机实测**（见 `qt_qml_env.md`）＋ Qt 官方文档 `doc.qt.io/qt-6/qml-qtquick-springanimation.html`（2026-12-19 抓取）。
- 所有公式/常量均标注出处或实测方法；**本项目不复制 GPL/AGPL/无许可证代码**，只使用其中的物理/数学公式与参数，QML 实现按本机能力重写（Matplotlib 无依赖，全部手算，脚本在 `.\.tmp\next_ui_p1\`）。

---

## 1. 统一阻尼弹簧曲线参数

### 1.1 物理模型（两条参考实现）

欠阻尼谐振子：`x'' + 2ζω₀ x' + ω₀² x = 0`，其中

- `ω₀ = √(k/m)`（rad/s，劲度/质量）
- `ζ = c / (2√(k·m))`（阻尼比）
- 欠阻尼（ζ<1）解的包络按 `e^(−ζω₀t)` 衰减，**超出目标的最大过冲百分比**（仅由 ζ 决定）：

| ζ | 0.15 | 0.20 | 0.25 | 0.30 | 0.35 | 0.40 | 0.45 | 0.50 | 0.60 | 0.70 | 0.80 | 0.90 | 1.00 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 过冲 % | 62.1 | 52.7 | 44.4 | 37.2 | 30.9 | 25.4 | 20.5 | 16.3 | 9.5 | 4.6 | 1.5 | 0.2 | 0 |

（公式 `exp(−πζ/√(1−ζ²))`，本机脚本计算）

**QueMusic 的参数化（已读源码，`cpp/module/SpringAnimator.cpp`）**——最省事的「时长 ↔ 频率」映射：

```
kAlpha = 8.0
ω₀ = 8.0 / (duration_ms / 1000)      // 让包络在约一个 duration 内衰减到可忽略
ζ  = 1.0 − 0.5 * clamp(bounce, 0, 1) // bounce ∈ [0,1]：0 临界、1 → ζ=0.5（16.3% 过冲）
```

- 临界阻尼（ζ≥0.999）解析解：`e=exp(−ω₀·dt); u=v+ω₀·ε; x=to+e·(ε+u·dt); v=e·(v−ω₀·u·dt)`（ε=当前−目标）。
- 欠阻尼解析解：`ωd=ω₀√(1−ζ²); e=exp(−ζω₀dt); b=(v+ζω₀ε)/ωd; x=to+e·(ε·cos(ωd dt)+b·sin(ωd dt))`；`v=−ζω₀·ε′+e·ωd·(−ε·sin+b·cos)`。
- 工程细节：`dt = clamp(dt, 0, 0.05)`（掉帧不跨大步）；首帧用 `QQmlProperty` 清掉目标属性的 QML 绑定，之后写缓存 `QMetaProperty`；收尾阈值 `settle=max(1e-6, 1e-4*peak)` 且 `|v|<settle*20`；最长兜底 `3*duration` 强制落位；换目标时**保留速度 v**（打断重定向自然），只有显式 `from` 或外部改动才清零。
- **单调、帧率无关**——解析解不依赖帧间隔；这就是建议在 Qt 里自写一个 `SpringValue`（`QQuickWindow::afterAnimating` 或 QML `FrameAnimation` 驱动）时的首选实现。

**Prismal 的参数化（已读源码，`utils/SpringAnimator.kt`）**：

```
d = 2 * dampingRatio * sqrt(stiffness)
每帧：dt = min(dt, 0.048)
     按子步 longStep = 1/240 s 循环：
        force = −k*(x−target) − d*v;  v += force*step;  x += v*step
收敛：|x−target| < 0.001 && |v| < 0.01  → 落位
```

半隐式欧拉 + 240 Hz 子步，适合无法解析求解或参数随时间变化的场景（按住时动态改 k/c）。

### 1.2 QML `SpringAnimation` 实测（Qt 6.12.0，本机）

- 官方文档（2026-12-19 抓取）：`spring` 默认 0，**有效范围 0–5.0**；`damping` 默认 0，**有效范围 0–1.0**；`mass` 默认 1.0；`epsilon` 默认 0.01。**不是** `ω₀²`/`c` 的直接物理值——实测 `spring: 100` 会数值发散，`damping: 2/20/40` 回读一律被钳为 `1.0`。
- 本机实测方法：`QT_QPA_PLATFORM=windows` 真窗口，`Rectangle.x` 0→100，启动前等 400 ms，16 ms 采样 2.5 s（脚本 `.\.tmp\next_ui_p1\spring_test.qml` + 内联 Python）。过冲百分比受 16 ms 采样分辨率影响，峰值略低估；"落位"定义为之后所有采样 |x−100|<1.2。

| spring | damping | 实测最大过冲 | 实测落位耗时（约） | 体感定位 |
| ---: | ---: | ---: | ---: | --- |
| 3 | 0.2 | 18.0% | 605 ms | 明显弹跳（适合按压回弹/图标） |
| 3 | 0.4 | 0% | 488 ms | 柔和无弹（面板） |
| 4 | 0.3 | 7.1% | 376 ms | 利落带一点弹（推荐通用） |
| 4 | 0.6 | 0% | 653 ms | 慢收敛（大块背景） |
| 5 | 0.2 | 28.6% | 607 ms | 强弹（慎用，仅小元素） |
| 5 | 0.4 | 1.6% | 326 ms | 最快、几乎无弹（轻点反馈） |
| 5 | 0.5 | 0% | 361 ms | 快速收敛 |
| 4.5 | 0.25 | 16.6% | 475 ms | 中强弹（共享元素落位） |
| 2.5 | 0.4 | 0% | 623 ms | 偏软（侧舱滑入可配解析弹簧另算） |
| 1.5 | 0.6 | −0.4%（未到 100） | 1920 ms | 过慢，不推荐 |

> 另发现：`offscreen` 平台下 `SpringAnimation` 不推进（无帧驱动，见 `qt_qml_env.md` §5.5），**动效验收必须在 `windows` 平台或真实桌面做**。

### 1.3 建议的交互分级（统一语义，两套引擎可选）

选型原则：**轻量级/需要打断重定向的用解析弹簧（§1.1 或自写 SpringValue）；一次性不打断、跨平台省心的用 QML `SpringAnimation`（取 §1.2 实测档）**；**纯视觉颜色/透明度淡入淡出用 `cubic-bezier` / `NumberAnimation`**。

| 交互 | 推荐引擎 | 物理参数（解析弹簧） | QueMusic `bounce` | 过冲 | 落位（2% 包络） | QML `SpringAnimation` 实测档 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **轻点反馈**（按钮/灯珠/图标按压缩放、触控光斑） | 解析弹簧或 QML | ζ=0.62，ω₀=44.4 rad/s（duration=180 ms，`spring=ω²≈1975`、`c=2ζω≈55`，mass=1） | 0.76 | 8.4% | ~142 ms | `spring: 5; damping: 0.4`（1.6%，~326 ms，偏稳）或 `spring: 4; damping: 0.3`（7.1%，~376 ms） | 按压放大/缩小 0.96→1.0；光斑半径 0→48 dp 放大后淡出；位移≤2 px 时禁止使用弹性过冲超过 2% 的档 |
| **面板滑入**（命令坞展开、结果卡进场） | QML `SpringAnimation` 或解析 | ζ=0.92，ω₀=23.5 rad/s（duration=340 ms） | 0.16（ζ=0.92） | ≈0% | ~180 ms | `spring: 3; damping: 0.4`（0%，~488 ms）；要更快用 `spring: 5; damping: 0.5`（0%，~361 ms） | 位移距离越大落位时间略增；配 opacity 线性 160 ms |
| **共享元素飞入队列岛**（源缩略图 → M6 队列岛槽位） | 解析弹簧（需中途重定向时保速） | ζ=0.86，ω₀=17.4 rad/s（duration=460 ms，`k≈302`, `c≈30`） | 0.28 | ≈0.6–1% | ~265 ms | `spring: 4.5; damping: 0.25`（16.6%，~475 ms，偏弹）或 `spring: 4; damping: 0.3`（7.1%，~376 ms，收一点） | **不要**用大过冲：几何大（几十~几百 px），过冲 5% 已是 10 px 级别；推荐过冲 ≤2% |
| **磁吸侧滑参数舱**（M7 开合/吸附） | 解析弹簧 + 手势速度作为初速 v₀ | 开：ζ=0.90，ω₀=21 rad/s（duration≈380 ms）；关：ζ=1.0，ω₀=26 rad/s（duration≈300 ms，无过冲）；吸附判定：预测落点 `x + v/ω₀` 更近哪条边| 0.20 / 0 | ≈0.1% / 0 | ~204 ms / ~130 ms | `spring: 4; damping: 0.6`（开）/ `spring: 5; damping: 0.5`（关） | 手势释放必须带 v₀；磁吸阈值：预测位置超过半程即吸附全开 |
| **背景主色过渡**（M2 换封面/切歌） | `NumberAnimation`/`ColorAnimation`（cubic-bezier）或极临界弹簧 | ζ=0.975，ω₀=8.9 rad/s（duration=900 ms） | 0.05 | ≈0% | ~451 ms | `spring: 4; damping: 0.6` 或 `ColorAnimation { duration: 800; easing.type: Easing.InOutQuad }` | 颜色通道按线性光（sRGB→linear→混合→sRGB）过渡更干净；无需过冲 |

**cubic-bezier 等价档（给非 Qt 侧/过渡用）**：
- 轻点淡入：`cubic-bezier(0.2, 0.0, 0.0, 1.0)`，120–160 ms
- 面板标准：`cubic-bezier(0.2, 0.0, 0.0, 1.0)`，200–260 ms；退场 `cubic-bezier(0.4, 0.0, 1.0, 1.0)`，160–200 ms
- 强调/背景：`cubic-bezier(0.35, 0.0, 0.15, 1.0)`，600–900 ms
- QML 里对应 `PropertyAnimation { easing.type: Easing.BezierSpline; easing.bezierCurve: [0.2, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0] }`（Qt 6 支持；若版本差异可用 `Easing.OutCubic` / `Easing.InOutQuad` 近似）。**弹簧类动效不建议用 bezier 近似**，要弹就真用弹簧。

**共享元素 M6 逐帧阶段表（建议 P3 验收用，参照 60fps.design 的帧拆法）**：

| 阶段 | 时间 | 内容 |
| --- | --- | --- |
| 0 捕获 | t=0 | 源项（列表/卡片）记录 快照位置+尺寸+圆角；源项淡出（opacity 150 ms） |
| 1 起飞 | 0–80 ms | 快照从源位置出发，缩放插值（只对 `scale`/`x`/`y`/`radius` 用同一 ζ=0.86, ω₀=17.4），队列岛目标槽位占位释放（相邻项让位用同弹簧） |
| 2 落位 | 80–265 ms | 快照趋近槽位，圆角从源圆角→槽位圆角线性映射（进度 = 归一化位移） |
| 3 交接 | 落位后 | 快照隐藏、槽位真身显示；队列岛计数灯珠用轻点弹簧弹一下 |

**减少动态（可选）**：尊重 `QStyleHints`/系统动画开关时，把所有弹簧退化为 `NumberAnimation 120 ms / Easing.OutQuad`。

### 1.4 参考实现骨架（QML，不依赖 qsb）

```qml
// 方案 A：QML 内建（参数取实测档）
Behavior on x { SpringAnimation { spring: 4; damping: 0.3; epsilon: 0.5 } }

// 方案 B（推荐用于大几何/需重定向）：自写解析弹簧 —— 把 QueMusic 公式改写成 JS/QML 或小 QObject
// ω = 8/duration_s; ζ = 1 - 0.5*bounce; 每帧解析步进; dt 截断 0.05; 落位阈值 max(1e-6,1e-4*peak)
```

> P3 若用 QML `FrameAnimation`/`Timer` 驱动，注意 `offscreen` 不推帧，自动化测试里用「手动调用一次 step(dt)」的纯函数做单测。

---

## 2. 动态氛围背景（M2）数学模型

### 2.1 取自 AMLL 的已验证公式（已读源码）

1. **抖动去色带**（`noise.frag.glsl`，引用 Jiménez "Next Generation Post Processing in Call of Duty: Advanced Warfare"）：

```
gradientNoise(p) = fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715))))
dither = (1/255) * gradientNoise(gl_FragCoord.xy) - (0.5/255)
color += dither   // 每通道 ±0.5 LSB 的三角分布噪声，消除 8-bit 暗部渐变色带
```
（AMLL 的 `mesh.frag.glsl` 里同样用 `GRADIENT_NOISE_A = 52.9829189, GRADIENT_NOISE_B = vec2(0.06711056, 0.00583715)`，常量已在两个文件互证。）

2. **音频体积耦合**（`mesh.frag.glsl`，`u_volume ∈ [0,1]`）：

```
volumeEffect = u_volume * 2.0
rotatedUV = rot(u_sinAngle, u_cosAngle) * (v_uv - vec2(0.2))
finalUV   = rotatedUV * max(0.001, 1.0 - volumeEffect) + vec2(0.5)   // 声音越大，UV 向中心收缩（画面“放大”）
alphaVolumeFactor = u_alpha * max(0.5, 1.0 - u_volume * 0.5)
vignette = smoothstep(0.8, 0.3, distance(v_uv, vec2(0.5)))
mask = 0.6 + vignette * 0.4
```

3. **运行预算默认值**（SPlayer `BackgroundRender.vue`，使用 AMLL `MeshGradientRenderer`）：`fps: 30`、`flowSpeed: 2`、`lowFreqVolume: 1.0`、`renderScale: 0.5`、`hasLyric: true`、`renderer: MeshGradientRenderer`。→ **我们直接采用：氛围层 30 fps、半分辨率渲染再放大、能量由低频 0–1 驱动。**

4. **控制点平滑**（AMLL `cp-generate.ts`）：在 w×h 控制点网格上做 2 轮 3×3 核 `[1,2,1; 2,4,2; 1,2,1]/16` 平滑（边缘控制点固定），用 `smoothstep(0,1,t)=t²(3−2t)` 约束范围——用于生成/稳定 4 个光核的随机漂移轨道，避免“生硬换位”。

### 2.2 我们的 4 光核氛围场（可在 Canvas / 位图 / 未来 `.qsb` 中实现）

定义在归一化坐标 `p∈[0,1]²`（时间 `t` 秒、能量 `e∈[0,1]`）：

```
底：  I₀(p)  —— 垂直双色渐变（顶 #0B1020 → 底随主色，输出前做色域/亮度约束，见 2.3）
核 i∈{1..4}： 中心 c_i(t) = c_i0 + A_i * vec2( sin(ω_i1 t + φ_i1), cos(ω_i2 t + φ_i2) )
              其中 A_i ≈ 0.06–0.12（屏宽归一化），频率 ω_i ∈ {0.05, 0.083, 0.11, 0.147} rad/s（互不成整数比 → 周期极长、无重复感）
              半径（高斯 σ_i 或径向渐变半径 R_i）：σ_i(t) = σ_i0 * (0.85 + 0.3 e)
              权重/不透明度：α_i(t) = α_i0 * (0.75 + 0.35 e)
合成：  I(p,t) = I₀(p) ⊕ Σ_i α_i(t) · K_i( |p − c_i(t)| / R_i )   （K 取径向渐变 α:(1−d)^2 或高斯 exp(−d²/2)）
       饱和度：整体乘 sat(e) = 0.9 + 0.15e（AMLL 的饱和度基准 1.0，低能量时略收）
       暗角：vignette = mix(0.6, 1.0, smoothstep(0.8, 0.3, |p−0.5|))  （直接采用 AMLL 系数）
       抖动：每像素加 §2.1 的 dither（±0.5/255）
```

- **图层预算**：4 个核每个都是「纯径向渐变色块 + 变换」，不需要逐像素 shader：QML 可用 4 个 `Rectangle`+`Canvas` 径向渐变（或 `Shapes` RadialGradient 圆）叠放，外加一张静态底图；每核用 30fps 的慢速 `x/y/scale` 动画驱动（周期 20–60 s 的轨道用 2–3 段关键帧或 `FrameAnimation` 按上式算）。能量 `e` 用 `lowFreqVolume` 0–1 采样映射（建议平滑包络：上升 60 ms、下降 250 ms）。
- **色带检查**：若 Canvas 逐像素做（低分辨率 0.5× 渲染到 `Canvas` 再 `layer` 放大），每像素加抖动；若用色块叠放，色块本身是线性渐变、跳变少，仍保留一张低分辨率噪声底图（重复纹理或一次性 Canvas 噪声）抗色带。

### 2.3 主色提取与对比度约束（硬性 ≥ 4.5:1）

WCAG 相对亮度与对比度（sRGB，阈值 0.04045/12.92 或 ((c+0.055)/1.055)^2.4）：

```
L(c) = 0.2126 R + 0.7152 G + 0.0722 B
CR(a,b) = (max(L_a,L_b)+0.05) / (min(L_a,L_b)+0.05)
```

本机脚本算出的关键边界（背景务必在这之内）：

| 文本色 | L_text | 保证 4.5:1 的**最大**背景亮度 L_bg |
| --- | ---: | ---: |
| 主文字 `#F5F7FA` | 0.9284 | **0.1674** |
| 纯白 `#FFFFFF` | 1.0000 | 0.1833 |
| 次文字 `#C4CCDC`（若用于 4.5:1 以上正文/标签） | 0.6009 | **0.0946** |

推荐规则（可直接写进 P2 设计令牌 + P3 代码）：
1. **底与核的合成后最亮处**：`L_bg_max ≤ 0.10`（给主文字 ≥ 6.4:1、次文字 `#C4CCDC` ≥ 4.5:1 留余量；在最亮处 `#7A3B99` L=0.0957 时，主文字 6.72:1、`#C4CCDC` 4.47:1（略低），如需更稳取 **0.09**）。
2. 主色从封面/画面提取（k-means 或 8 叉树量化后取出现最多的非灰非黑簇；算法形态参考 AMLL `palette/kmeans.ts`、`octtree.ts`，仅目录级证据）。提取得到的强调色**不得直接做大面积底色**，必须做 HSL 约束：
   - 限亮度：`L(HSL) ∈ [0.28, 0.42]` 且 `L(linear) ≤ 0.10`（例：`#5B2A86` L=0.056 → 对 `#F5F7FA` 9.23:1、`#C4CCDC` 6.14:1，**安全**；`#7A3B99` L=0.096 → 主文字 6.72 但次文字 4.47 **临界**；`#9E4FB5` L=0.162 → 主文字 4.62、次文字 3.07 **不合格**；`#C46BD0` L=0.268 → 3.08 **不合格**）。
   - 限饱和度：背景面 `S(HSL) ≤ 0.55` 且限制单核不透明度 `α_i ≤ 0.35`（在 `#0B1020` 上 25% 叠 `#C46BD0` 得 `#39274C`，主文字 12.47:1；叠 `#FF8C3C` 得 `#482F27`，11.43:1，均安全）。
   - 亮度钳制：把合成背景 `I(p)` 的每个像素 `L` 软钳到 ≤0.09（`I' = I * (0.09/L)^k` 或仅对超限区域 `smoothstep` 压暗），并把最终结果缓存为「亮度上限检查」函数供验收单测。
3. 可读性兜底：玻璃/哑光面板内文本区域再加一层独立暗底（§5），保证任何氛围动画帧都 ≥ 4.5:1。

---

## 3. 光学玻璃前景层（M3）参数

### 3.1 参考项目给的「观感基线」（已读源码/README 的数值）

| 参数 | Prismal（README，Android dp/px） | ybouane/liquidglass（`defaults.ts`） | Kyant（`Shaders.kt`） | 本机 Qt 6 起点建议 |
| --- | --- | --- | --- | --- |
| 折射强度 | `IOR 1.5–2.0`，基线配方 `1.55`；`thickness`、`lensRefractionScale`、`refractionInset` | `refraction: 0.69` | `refractionAmount`（像素偏移量） | **不做真 UV 折射**；用「边缘内描边+渐变」模拟（见 §3.2） |
| 背景模糊半径 | `blurRadius 2.0–2.5 dp` 起（大卡片按 `PrismalLiquidGlass.applyBase()` 配方，小控件 `auto` 近 0） | 9-tap 高斯 × 6 遍（H/V 交替） | —（Skia 图层 blur） | `MultiEffect.blurMax` 建议 **12–24 px**（卡片）/ **28–40 px**（大面板）；`blur` 0.35–0.6（0–1 归一强度）；**仅 RHI** |
| 边缘高光（rim） | `fresnelReflect`、双 Blinn-Phong `specular/shininess`、`caustics`；卡片边缘 1 px 高光 | `edgeHighlight 0.05`、`specular 0`、`fresnel 1.0` | 同 AGSL 配方 | 1 px 内描边：上/左 `rgba(255,255,255,0.32)` → 下/右 `rgba(255,255,255,0.08)`（实测合成：`0.32` 白叠 `#0B1020`≈`#595C67`，叠 `#5B2A86`≈`#8F6EAD`） |
| 色散（chromatic） | `chromaticAberration 2.0 px`（按压时 3.5 px）；`rgbSplit` 仅边缘 | `chromAberration 0.05` | `chromaticAberration * (x*y)/(halfW*halfH)`（仅边角最强） | **不做通道分离**；用「边缘冷色/暖色各 1px 偏移副描边 α≈0.06，仅在圆角区域」近似，或直接省略 |
| 着色/饱和度 | `transmittance`、`tintStrength` | `saturation 0`（不调）；`tintStrength 0`（冷蓝染色）、`brightness 0` | — | 面板底色 `rgba(255,255,255,0.06–0.10)` + `MultiEffect.saturation` ∈ [0.9, 1.15]；实测 8% 白叠 `#3A1D5C` → `#4A2F69`，主文字 10.29:1 / 次文字 6.85:1（安全） |
| 投影 | `shadowSoftness`、`drop shadow` | `shadowOpacity 0.30`、`shadowSpread 10`、`shadowOffsetY 1` | — | 下方偏移 1–2 px、模糊 8–16 px、`rgba(0,0,0,0.32)`；用 `MultiEffect.shadowEnabled`（RHI）或预画一层模糊暗矩形（Software 兜底） |
| 圆角 | 半径随控件（24 dp 控件用 auto） | `cornerRadius 65`、`zRadius 40`、`bevelMode 0/1` | `sdRoundedRect` + `radii` 四角 | 面板 16–20 px、胶囊 999（`radius = height/2`）、小控件 12 px；用 `Rectangle.radius` + 圆角 SDF 同式即 `d = length(max(q,0)) + min(max(q.x,q.y),0) − r`（仅作为遮罩/描边设计依据） |

### 3.2 Qt 6 下的实现方案（无 qsb，本机实测约束）

**RHI 后端（windows 桌面默认 D3D11 / OpenGL / Vulkan）**——`MultiEffect` 链路（实测有效）：
```
源层（背景/封面快照，放在底层的 Item 或 ShaderEffectSource 等价：用 layer.enabled 或直接 MultiEffect.source 指向背景 Item）
   → MultiEffect { blurEnabled: true; blur: 0.35–0.6; blurMax: 12–40; saturation: 1.0–1.12; brightness: 0–0.04 }
   → 圆角遮罩：把 MultiEffect 放在一个 radius 相同的 Rectangle 里并 clip？注意 clip 只矩形裁剪，
      圆角裁剪做法：外层 Rectangle { radius: R; clip: true } + 子项填满（clip 是矩形，圆角需用 MultiEffect.maskEnabled/maskSource 指向圆角 alpha 遮罩）；
   → 叠加 rim：1px 内描边两层（上/左 & 下/右 线性渐变矩形，或 Shape 描边）；
   → 叠加 tint：rgba(255,255,255,0.06–0.10) 铺底；
   → 叠加投影：MultiEffect.shadowEnabled（或独立暗渐变层）。
```
**性能注意点**：
- 每启用一个带 blur 的 `MultiEffect` 就会把 `source` 渲染进一次离屏纹理（FBO pass）再做模糊；层级叠加时**先把同一背景只做一次模糊**（对应 Prismal 的共享捕获 `BackdropCaptureBatch`：一次抓取 + 一次最大半径模糊，多个玻璃面复用同一模糊底图，靠遮罩/偏移各自裁出），避免 N 个面板 N 次模糊。
- `blurMax` 越大采样半径越大、成本近似线性上升；且有 0–上限的钳制与默认值需以本机版本为准（P3 首轮实测）。本机只验证了 `blurMax 24/32/40` 在 `blur 0.4–1.0` 下工作。
- 模糊对象尺寸尽量限定在面板大小而非全屏；全屏氛围层不要挂 `MultiEffect`，其本身就可以是低分辨率 Canvas 图。
- `grabWindow` 验证：D3D11 下 halo 像素 `#310000/#280000`（红块源）——说明模糊真实生效；`offscreen/Software` 下是 `#000000`（静默失效），**不能**用它验玻璃效果。

**Software 后端（offscreen / `QT_QUICK_BACKEND=software` / 省电）**——不要调用 `MultiEffect`（会被静默忽略，不会报错但白费代码路径）：
- 改用 §5 的「高不透明哑光多层」：`Rectangle` 圆角 + 纵向渐变（`#121826` 88% → `#0E1420` 92%）+ 顶部 1px 亮线（`rgba(255,255,255,0.28)`）+ 底部 1px 暗线 + 预烤暗影（静态渐变矩形）+ 极淡内发光（Shape/Canvas 一次性渲染缓存）。
- 视觉上与 RHI 玻璃不同（没有模糊），但层级、圆角、对比度、描边一致 → 布局验收与功能验收在离屏/软件下仍然有效。

### 3.3 「边缘折射」近似（若想在没有 shader 的情况下多一点透镜感）

Kyant 公式只影响距边缘 `refractionHeight` 内的采样；在 QML 中无法改采样 UV，可用两个廉价替代：
1. **内阴影/内高光渐变带**：面板内边缘 2–4 px 宽的环形渐隐（可用 `Shape` 的圆角矩形描边 + `LinearGradient`，或四边 `Rectangle.gradient` 拼角；视觉上是“边缘拱起聚光”）。
2. **圆角处的高光弧**：在四个圆角各放一个小 `Canvas` 弧线（`arc`）白→透明渐变，按 `fresnel` 权重调 α（0.12–0.25）；在按压态（对应 Prismal 的 optics 弹簧）让弧亮度和 `scale` 同步微调（`+0.02` 过渡 120 ms）。

---

## 4. 两条落地路线对比（回应协调者补充：无 runtime qsb 依赖的两条路线）

| 维度 | 路线 A：`MultiEffect` + `Canvas`/`Shapes`/`Rectangle.gradient`（**本机立即可用**） | 路线 B：外部 qsb 预编译 `.qsb` 二进制 + `ShaderEffect`（**本机当前不可用，未验证**） |
| --- | --- | --- |
| 依赖 | 仅现有 PySide6-Essentials 6.12.0（已实测：MultiEffect 在 RHI 生效、Canvas/Shapes/渐变在所有后端生效） | 需要 `qsb.exe`（Qt SDK 或 `PySide6-Addons`/完整 PySide6 安装）+ 对应 `QShader` 加载链路；本机 `.venv` **无** qsb、无 `Qt6ShaderTools.dll`、`PySide6.QtShaderTools` import 失败（`qt_qml_env.md` §3） |
| 可做的事 | 模糊（MultiEffect）、饱和度/亮度/遮罩（MultiEffect）、径向/线性渐变（Canvas/Shapes）、圆角 SDF 遮罩、抖动（Canvas 逐像素或噪声底图）、动态氛围（低分辨率 Canvas/色块动画 + 变换） | 任意 GLSL 片段：真 UV 折射、Fresnel/Blinn-Phong、色散、Mesh 渐变、逐像素噪声。可原样搬 Prismal/Kyant/AMLL 的数学 |
| 性能 | 中：Canvas 全屏逐像素是 CPU 栅格慢（必须 0.5× 分辨率 + 30fps + 缓存/只在需要时重绘）；MultiEffect 每次离屏 pass（按面板数增长） | 高（GPU 一次片元完成全链路，如 QueMusic 的 cardblur 单 frag、AMLL 的 mesh） |
| 视觉上限 | 玻璃「柔光/磨砂 + 描边高光」够用；真折射/色散/液体感有限 | 液态玻璃（iOS 26 风）完整质感 |
| 体积/合规 | 无新增；沿用 LGPLv3/GPLv3 的 PySide6-Essentials | 新增 Addons/SDK 体积（未测），许可证另评（PySide6 附加模块商业/开源条款不同，需核对） |
| 风险 | Canvas 掉帧、代码里误用 `MultiEffect` 于 Software 后端（静默无效） | qsb 版本须与 Qt 6.12 RHI 匹配；本机无法出包验收；ShaderEffect 加载失败仍是**静默不出图**，必须加运行时像素自检 |
| 落地建议 | **P2/P3 首选**：玻璃=MultiEffect 面板（RHI）+ 哑光降级（Software/off)；氛围=低分辨率 Canvas 径向渐变 + 慢速变换；严禁写内联 `ShaderEffect` 字符串 | 作为后续增强项（需先引入 qsb 工具链并重测；见 §5.4 升级路径） |

> 补充：`ShaderEffect` 在本机即使写成正确 GLSL 也**静默不出图且无 warning**（实测 `#000000`，`eng.warnings` 为空）——所以 P3 若保留任何 `ShaderEffect` 代码路径，必须有检测（比如检查 `GraphicsApi`/提前约定不启用），否则线上会出现“空白块”。

---

## 5. 软件渲染 / 省电 / `offscreen` 降级方案

### 5.1 判定顺序

1. **启动前**：`os.environ.get("QT_QUICK_BACKEND") == "software"` → 直接走 L2（软件）；`QT_QPA_PLATFORM == "offscreen"` → 也按软件态准备（实测 offscreen 实际 API 恒为 Software，且字体为空、Controls 默认样式不绘制）。
2. **窗口首帧后**：`win.rendererInterface().graphicsApi()`：
   - `GraphicsApi.Software` → L2
   - `Direct3D11 / OpenGL / Vulkan / Direct3D12` → L0（若用户开了省电/低电量 → L1）
3. 运行中切换（用户切省电/最小化/窗口失焦且无动画需要）：降级到 L1 或 L2（可逆；恢复时**不要**重建整个 QML 树，只切换属性）。

### 5.2 三档降级表

| 档位 | 触发 | 氛围层（M2） | 玻璃前景层（M3） | 动效（M1/M6/M7） | 帧预算 |
| --- | --- | --- | --- | --- | --- |
| **L0 全效（RHI）** | D3D11/OpenGL/Vulkan/D3D12 且非省电 | 4 光核 + 能量耦合 + 抖动；30 fps（窗口失焦时暂停到 0 fps 或 5 fps） | `MultiEffect` 模糊（共享一次底图）+ tint + rim + 阴影 | 解析弹簧/QML 弹簧全量 | 30 fps 背景，交互 60 fps |
| **L1 RHI 低耗** | 省电/低电量/热节流 | 2–3 光核；20 fps；`flowSpeed` 减半；音量耦合幅度 ×0.5；无抖动或保留静态噪声底图 | `blurMax` 减半（12/16 px）、去掉阴影层、rim 保留 1px | 弹簧保留；背景色改 `ColorAnimation 600 ms`；氛围层停止时冻结当前帧 | 20 fps 背景 |
| **L2 软件 / 离屏 / 哑光** | `GraphicsApi.Software`、`QT_QUICK_BACKEND=software`、`offscreen` | **静态**预渲染渐变底图（一次性 Canvas 以 0.25–0.5× 分辨率画好 → 作为 `Image`/纹理复用；或纯 `Rectangle` 竖向渐变 + 2 个静态径向光斑），**不逐帧重绘**；最多允许 1 个静态噪点层 | 不用 MultiEffect；**高不透明哑光多层**：面板底色 `rgba(18,24,38,0.88)` + 顶部 1px 高光 `rgba(255,255,255,0.28)` + 底部 1px 暗边 `rgba(0,0,0,0.35)` + 静态暗影（预画渐变）+ 可选圆角小弧光（一次性 Canvas 缓存） | 动效退化为 `NumberAnimation 120–160 ms Easing.OutQuad`（无过冲、无逐帧 JS）；关闭共享元素快照动画，改 120 ms 淡入/位移 8 px | 静态，仅交互时 60 fps 必要重绘 |

### 5.3 L2 哑光层的对比度实测（本机脚本，保证 ≥ 4.5:1）

`#121826 @ 0.88` 叠在不同氛围背景上的成品（主文字 `#F5F7FA` / 次文字 `#C4CCDC` 对比度）：

| 底下氛围色 | 哑光合成色 | vs `#F5F7FA` | vs `#C4CCDC` |
| --- | --- | ---: | ---: |
| `#0B1020` | `#111725` | 16.68 | 11.10 |
| `#3A1D5C` | `#17192C` | 16.15 | 10.74 |
| `#5B2A86` | `#1B1A32` | 15.77 | 10.49 |
| `#7A3B99` | `#1E1C34` | 15.40 | 10.24 |
| `#9E4FB5`（若氛围超亮未钳制） | `#231F37` | 14.79 | 9.84 |

→ 哑光兜底对背景变化极不敏感（均 > 9.8:1），可放心作为软件/离屏的唯一面板样式；再叠加 §2.3 的亮度钳制（`L_bg ≤ 0.09–0.10`）作为双重保险。

### 5.4 升级到路线 B（`.qsb`）的前置检查清单（本机暂不可做）

1. 引入 `qsb.exe`（装 `PySide6-Addons` 或 Qt SDK），确认 `qsb --version` 与 Qt 6.12 运行时匹配；
2. 预编译 `.frag`/`.vert` → 生成 `.qsb`（如 `cardblur.frag.qsb`），随包分发（注意新增体积与许可证）；
3. `ShaderEffect { fragmentShader: "qsb路径" }` 在 **D3D11/OpenGL/Vulkan 全矩阵**实测出图像素（不可只测一后端；本机因缺工具未验证这条路）；
4. 保留路线 A 作为 `GraphicsApi.Software` 的降级；A/B 视觉差异需可接受（或仅在 RHI 启用 B）。

### 5.5 QML 检测/降级骨架（示意，P3 可直接改写）

```qml
// 首帧后判定（示例）
readonly property bool softwareBackend: win.rendererInterface().graphicsApi() ===
    QtQuick.QSGRendererInterface.GraphicsApi?.Software ?? false
// 更稳妥的写法（按实测枚举成员比较）：GraphicsApi.Software 是 QSGRendererInterface 的枚举成员；
// 启动前环境变量提前判：QT_QUICK_BACKEND === "software" 或 QT_QPA_PLATFORM === "offscreen"
```

```qml
// 哑光面板（L2）核心层叠，均为纯 Rectangle/Canvas，Software 与 offscreen 实测可绘制
Rectangle {
    radius: 18; color: "#E6121826"          // 约 90% 不透明 #121826（QML 颜色为 #AARRGGBB）
    border.width: 1; border.color: "#40FFFFFF" // 边缘 25% 白；下/右用内层渐变另画
    gradient: Gradient { GradientStop { position: 0; color: "#F0141A2C" } GradientStop { position: 1; color: "#F00D1320" } }
    // 高光/暗边/阴影：子 Rectangle 或一次性 Canvas 缓存层
}
```

> 注意 QML `color` 字符串为 `#AARRGGBB`（alpha 在前），上文 `rgba(r,g,b,a)` 为设计标注，转写时别把通道顺序写反。

---

## 6. 参数速查 & 验收清单

**一句话参数卡**
- 弹簧：轻点 `ζ=0.62, dur 180ms`（或 QML `spring 5 / damping 0.4`）；面板 `ζ=0.92, dur 340ms`（或 `spring 3 / damping 0.4`）；共享元素 `ζ=0.86, dur 460ms`（或 `spring 4.5 / damping 0.25`，过冲≤1%）；背景色 `NumberAnimation 800–900ms`；扫尾阈值 `1e-4*peak`、`dt≤50ms`、兜底 `3×duration`。
- 氛围：底 `#0B1020`；4 核高斯/径向，中心漂移 `A≈0.06–0.12`，`ω∈{0.05,0.083,0.11,0.147}`；`α_i≤0.35`、背景合成亮度 `L≤0.09–0.10`；能量 `e` 影响 σ、α、sat；抖动 `±0.5/255`（Jiménez 常量）；30 fps / 0.5× 分辨率；失焦暂停。
- 玻璃：`blur` 0.35–0.6、`blurMax` 12–24 px（卡片）/ 28–40 px（大面板，仅 RHI）；tint 白 6–10%；rim 1px 白 0.32→0.08；阴影 `rgba(0,0,0,0.32)` 偏移 1–2 px；圆角 12/16–20/胶囊。微观参数（折射/色散）只取参考项目基线：Prismal `IOR 1.55 / blur 2–2.5dp / chroma 2px`，ybouane `refraction 0.69 / chromAberration 0.05 / fresnel 1.0 / shadow 0.30`，仅作 `.qsb` 路线的参数起点。
- 降级：Software/offscreen/省电 → 静态渐变 + 哑光面板（`#121826` 88–90% + 1px 高光/暗边），动效 `NumberAnimation 120–160ms OutQuad`，`MultiEffect` 与 `ShaderEffect` 一律不启用。

**P3 自测清单（可直接转成测试项）**
1. `SpringAnimation` 参数只用 `spring∈[0,5]`、`damping∈[0,1]`；不会出现 `spring: 100` 这类数值发散配置。
2. 共享元素飞入时队列岛相邻项让位用同一曲线；目标槽位可用时无抖动/无回跳（过冲 ≤2% 落位时间 ≤ 300 ms）。
3. 氛围场 30 帧连续采样 10 s：无 8-bit 色带（暗部站点直方图无明显阶梯）、背景区域亮度钳制后任意像素 `L≤0.10`（脚本断言）。
4. 取任意封面主色（含亮粉、亮橙）生成氛围后，主文字/次文字在**每一帧**上的对比度均 ≥ 4.5:1（用合成像素算 WCAG 对比度，而非拍脑袋）。
5. `QT_QPA_PLATFORM=offscreen` + `QT_QUICK_CONTROLS_STYLE=Basic` 跑：不因调用 `MultiEffect`/`ShaderEffect` 而出现空白或报错；所有面板是哑光样式且可抓帧核对。
6. `QT_QPA_PLATFORM=windows`（D3D11）跑：玻璃模糊生效（像素级 halo 断言），且与 L2 哑光切换无布局跳动（同一套几何尺寸/圆角/内边距）。
7. 切换 L0→L1→L2→L0 不重建界面、不丢焦点、不打断正在进行的输入。
8. 无 qsb 的当前环境下，代码库里 `ShaderEffect` 出现次数 = 0（或全部在开关关闭的未启用路径并有明确注释）。

---

## 7. 出处与未验证声明

- 公式/常量出处：QueMusic `cpp/module/SpringAnimator.cpp`、`shaders/cardblur.frag`（Apache-2.0，标注 SPDX，**未复制代码，仅阅读数学**）；AMLL `noise.frag.glsl`、`mesh.frag.glsl`、`cp-generate.ts`（AGPL-3.0，**仅取公式**）；Prismal README + `SpringAnimator.kt`（MIT）；Kyant `Shaders.kt`（Apache-2.0）；ybouane `defaults.ts`/`shaders.ts`（**无许可证**，仅取公开数学常数）；SPlayer `BackgroundRender.vue`（AGPL-3.0，仅取默认值参数）；Qt 官方文档 `qml-qtquick-springanimation.html`（2026-12-19 抓取）。
- 本机实测：QML `SpringAnimation` 参数表（windows/D3D11，16 ms 采样，过冲略低估、落位时间 ±32 ms）；对比度/亮度数值由本机脚本以标准 sRGB/WCAG 公式计算（脚本：`.\.tmp\next_ui_p1\` 内联命令与 `env_probe*.py`，未写入受保护目录）。
- **未验证**：`MultiEffect` 的 mask/shadow/colorization 具体能力与上限（本机只采样了 blur + saturation）；`.qsb` 路线全链路；Vulkan/D3D12 下的 MultiEffect 像素级输出；高 DPI（dpr≠1）与窗口透明/亚克力背景；`Easing.BezierSpline` 在 6.12 的实际可用性（按 Qt 6 文档，本机未单独测试）。
