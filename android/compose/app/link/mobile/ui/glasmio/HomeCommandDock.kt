package app.link.mobile

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.animation.core.*
import androidx.compose.foundation.*
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.*
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.lerp
import kotlin.math.abs
import kotlinx.coroutines.delay
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.neoruaa.glasmio.glass.render.backdrops.layerBackdrop
import io.github.neoruaa.glasmio.glass.render.backdrops.rememberLayerBackdrop
import io.github.neoruaa.glasmio.glass.render.drawBackdrop
import io.github.neoruaa.glasmio.glass.render.effects.blur
import io.github.neoruaa.glasmio.glass.render.effects.lens

@Composable
internal fun HomeCommandDock(
    state: LinkUiState,
    dark: Boolean,
    glass: Boolean,
    editing: Boolean,
    onChange: (String) -> Unit,
    onClear: () -> Unit,
    onPaste: () -> Unit,
    onIdentify: () -> Unit,
    onImport: () -> Unit,
    onAccounts: () -> Unit,
    onSettings: () -> Unit,
) {
    val ink = if (dark) Color(0xFFF4F4F6) else Color(0xFF17181C)
    val muted = if (dark) Color(0xFFA8ABB5) else Color(0xFF63666F)
    val buttonTop = if (dark) Color(0xFFF5F5F7) else Color(0xFF2B2D34)
    val buttonBottom = if (dark) Color(0xFFDCDEE4) else Color(0xFF15161A)
    val buttonContent = if (dark) Color(0xFF15161A) else Color(0xFFF7F7F9)
    val haptic = LocalHapticFeedback.current
    val focus = LocalFocusManager.current
    val showingResults = !state.homeSubmitted && state.plannedItems.isNotEmpty()
    val compact = editing || showingResults
    val gap by animateDpAsState(
        with(LocalDensity.current) { if (compact) 0.dp else (LocalWindowInfo.current.containerSize.height * .205f).toDp().coerceIn(32.dp, 212.dp) },
        spring(dampingRatio = Spring.DampingRatioNoBouncy, stiffness = Spring.StiffnessMediumLow), label = "home_spacing",
    )
    val parsing = state.cnStates.values.any { it.loading } || state.biliStates.values.any { it.loading } ||
        state.dropboxStates.values.any { it is AsyncPanelState.Loading }
    Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
        AnimatedVisibility(!showingResults) {
            Row(Modifier.fillMaxWidth().padding(start = 21.dp, end = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                Image(painterResource(R.drawable.ic_luma_mark), null, Modifier.size(29.dp))
                Text("Luma", Modifier.weight(1f).padding(start = 6.dp), fontSize = 23.sp,
                    fontWeight = FontWeight.Bold, letterSpacing = (-.7).sp, color = ink)
                val loginSurface = if (dark) Color(0xFF1C1C1E).copy(alpha = 0.82f) else Color.White.copy(alpha = 0.88f)
                Surface(
                    onClick = {
                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                        focus.clearFocus()
                        onAccounts()
                    },
                    shape = CircleShape,
                    color = loginSurface,
                    border = BorderStroke(
                        width = 0.75.dp,
                        brush = Brush.verticalGradient(
                            listOf(
                                if (dark) Color.White.copy(alpha = 0.22f) else Color.White.copy(alpha = 0.95f),
                                ink.copy(alpha = 0.10f),
                            )
                        ),
                    ),
                    shadowElevation = if (dark) 0.dp else 1.5.dp,
                ) {
                    Row(
                        Modifier.padding(horizontal = 13.dp, vertical = 7.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(5.dp),
                    ) {
                        Icon(Icons.Rounded.AccountCircle, contentDescription = null, modifier = Modifier.size(18.dp), tint = ink.copy(alpha = 0.80f))
                        Text("登录", fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = ink)
                    }
                }
            }
        }
        Spacer(Modifier.height(gap))
        AnimatedVisibility(!compact) {
            Text(
                "粘贴链接，开始下载",
                Modifier.padding(bottom = 12.dp),
                fontSize = 27.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = (-0.5).sp,
                color = ink,
            )
        }
        val backdrop = rememberLayerBackdrop()
        val surface = if (dark) Color(0xFF1C1C1E) else Color.White
        val layer = if (glass) Modifier.drawBackdrop(
            backdrop = backdrop, shape = { CircleShape },
            effects = { blur(8.dp.toPx()); lens(12.dp.toPx(), 6.dp.toPx()) },
            shadow = null, onDrawSurface = { drawRect(surface.copy(alpha = if (dark) 0.78f else 0.86f)) },
        ) else Modifier.background(surface.copy(alpha = 0.94f), CircleShape)
        val dockRim = Brush.verticalGradient(
            listOf(
                if (dark) Color.White.copy(alpha = 0.24f) else Color.White.copy(alpha = 0.95f),
                ink.copy(alpha = if (dark) 0.12f else 0.09f),
            )
        )
        Box(Modifier.widthIn(max = 580.dp).fillMaxWidth(), contentAlignment = Alignment.Center) {
            if (glass) DockLight(Modifier.matchParentSize().layerBackdrop(backdrop), parsing, dark)
            Row(
                Modifier.padding(horizontal = 18.dp, vertical = 16.dp).fillMaxWidth()
                    .shadow(
                        elevation = if (dark) 0.dp else 8.dp,
                        shape = CircleShape,
                        ambientColor = Color.Black.copy(alpha = 0.05f),
                        spotColor = Color.Black.copy(alpha = 0.07f),
                    )
                    .then(layer)
                    .border(1.dp, dockRim, CircleShape)
                    .padding(start = 16.dp, end = 6.dp, top = 6.dp, bottom = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(Icons.Rounded.Link, null, Modifier.size(21.dp), tint = muted)
                val empty = state.inputText.isBlank()
                BasicTextField(
                    value = state.inputText, onValueChange = onChange,
                    modifier = Modifier.weight(1f).padding(start = 8.dp).heightIn(min = 44.dp),
                    textStyle = TextStyle(color = ink, fontSize = 15.sp),
                    cursorBrush = SolidColor(ink), maxLines = if (showingResults && !editing) 1 else 3,
                    decorationBox = { input ->
                        Box(contentAlignment = Alignment.CenterStart) {
                            if (state.inputText.isEmpty()) Text("输入或粘贴链接", color = muted,
                                fontSize = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            input()
                        }
                    },
                )
                if (state.inputText.isNotEmpty()) {
                    IconButton(onClick = onClear, modifier = Modifier.size(38.dp)) {
                        Icon(Icons.Rounded.Cancel, "清空", Modifier.size(18.dp), tint = muted.copy(alpha = 0.8f))
                    }
                }

                // Understated Obsidian / Titanium glass button (zero bounce, stable width)
                val parseInteraction = remember { MutableInteractionSource() }
                val parsePressed by parseInteraction.collectIsPressedAsState()
                val parseScale by animateFloatAsState(
                    targetValue = if (parsePressed) 0.97f else 1f,
                    animationSpec = spring(dampingRatio = Spring.DampingRatioNoBouncy, stiffness = Spring.StiffnessHigh),
                    label = "parse_btn_scale",
                )
                val parseFill = Brush.verticalGradient(listOf(buttonTop, buttonBottom))
                val parseRim = Brush.verticalGradient(
                    listOf(
                        if (dark) Color.White.copy(alpha = 0.65f) else Color.White.copy(alpha = 0.28f),
                        if (dark) Color.Black.copy(alpha = 0.08f) else Color.White.copy(alpha = 0.05f),
                    )
                )
                Box(
                    modifier = Modifier
                        .graphicsLayer {
                            scaleX = parseScale
                            scaleY = parseScale
                        }
                        .shadow(
                            elevation = if (dark || parsePressed) 0.dp else 4.dp,
                            shape = CircleShape,
                            ambientColor = Color.Black.copy(alpha = 0.16f),
                            spotColor = Color.Black.copy(alpha = 0.20f),
                        )
                        .clip(CircleShape)
                        .background(parseFill)
                        .border(0.75.dp, parseRim, CircleShape)
                        .clickable(
                            interactionSource = parseInteraction,
                            indication = ripple(color = buttonContent),
                            enabled = !parsing,
                        ) {
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            focus.clearFocus()
                            if (empty) onPaste() else onIdentify()
                        }
                        .widthIn(min = 96.dp)
                        .heightIn(min = 44.dp)
                        .padding(horizontal = 12.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        if (parsing) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(14.dp),
                                strokeWidth = 1.8.dp,
                                color = buttonContent,
                            )
                            Text(
                                text = "解析中",
                                fontWeight = FontWeight.Medium,
                                fontSize = 14.sp,
                                letterSpacing = 0.1.sp,
                                color = buttonContent,
                                maxLines = 1,
                                softWrap = false,
                            )
                        } else {
                            Icon(
                                imageVector = if (empty) Icons.Rounded.ContentPaste else Icons.Rounded.ArrowUpward,
                                contentDescription = null,
                                modifier = Modifier.size(15.dp),
                                tint = buttonContent.copy(alpha = 0.90f),
                            )
                            Text(
                                text = if (empty) "粘贴解析" else "解析",
                                fontWeight = FontWeight.Medium,
                                fontSize = 14.sp,
                                letterSpacing = 0.1.sp,
                                color = buttonContent,
                                maxLines = 1,
                                softWrap = false,
                            )
                        }
                    }
                }
            }
        }
        AnimatedVisibility(!compact || editing) {
            val chipBg = if (dark) Color(0xFF1C1C1E).copy(alpha = 0.72f) else Color.White.copy(alpha = 0.78f)
            val chipBorder = BorderStroke(
                0.75.dp,
                if (dark) Color.White.copy(alpha = 0.12f) else ink.copy(alpha = 0.08f),
            )
            Row(
                modifier = Modifier
                    .padding(top = 2.dp)
                    .horizontalScroll(rememberScrollState())
                    .padding(horizontal = 16.dp),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Surface(
                    onClick = {
                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                        focus.clearFocus()
                        onPaste()
                    },
                    shape = CircleShape,
                    color = chipBg,
                    border = chipBorder,
                ) {
                    Row(
                        Modifier.padding(horizontal = 14.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Icon(Icons.Rounded.ContentPaste, null, Modifier.size(16.dp), tint = muted)
                        Text("从剪贴板粘贴", color = ink.copy(alpha = 0.85f), fontSize = 13.sp, fontWeight = FontWeight.Medium, maxLines = 1, softWrap = false)
                    }
                }
                Surface(
                    onClick = {
                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                        focus.clearFocus()
                        onImport()
                    },
                    shape = CircleShape,
                    color = chipBg,
                    border = chipBorder,
                ) {
                    Row(
                        Modifier.padding(horizontal = 14.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Icon(Icons.Rounded.FolderOpen, null, Modifier.size(17.dp), tint = muted)
                        Text("导入文件", color = ink.copy(alpha = 0.85f), fontSize = 13.sp, fontWeight = FontWeight.Medium, maxLines = 1, softWrap = false)
                    }
                }
            }
        }
        AnimatedVisibility(!compact) {
            ChannelCarousel(ink = ink, muted = muted)
        }
    }
}
private data class CarouselChannel(val iconRes: Int, val name: String, val hint: String, val brand: Color)

@Composable
private fun ChannelCarousel(ink: Color, muted: Color) {
    val channels = remember(ink) {
        listOf(
            CarouselChannel(R.drawable.ic_channel_bilibili, "哔哩哔哩", "视频、分集与合集", Color(0xFFED689A)),
            CarouselChannel(R.drawable.ic_channel_tiktok, "抖音", "作品与分享短链", ink),
            CarouselChannel(R.drawable.ic_channel_kuaishou, "快手", "作品与分享短链", Color(0xFFFF6825)),
            CarouselChannel(R.drawable.ic_channel_xiaohongshu, "小红书", "公开笔记与图集", Color(0xFFFF3656)),
            CarouselChannel(R.drawable.ic_channel_pan123, "123 云盘", "分享链接 · 需登录", Color(0xFF3978FF)),
        )
    }
    val count = channels.size
    var target by remember { mutableIntStateOf(0) }
    val pos by animateFloatAsState(
        targetValue = target.toFloat(),
        animationSpec = tween(durationMillis = 720, easing = FastOutSlowInEasing),
        label = "channel_carousel_pos",
    )
    LaunchedEffect(Unit) {
        while (true) {
            delay(3200)
            target += 1
        }
    }
    val activeIdx = ((target % count) + count) % count
    val current = channels[activeIdx]
    val pitch = 52.dp

    Column(
        modifier = Modifier.fillMaxWidth().padding(top = 18.dp, bottom = 30.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Box(
            modifier = Modifier.width(pitch * count).height(34.dp),
            contentAlignment = Alignment.Center,
        ) {
            channels.forEachIndexed { index, ch ->
                var offset = ((index - pos) % count + count) % count
                if (offset > count / 2f) offset -= count
                val dist = abs(offset)
                val emphasis = (1f - dist / 1.65f).coerceIn(0f, 1f)
                val chroma = (0.85f * emphasis).coerceAtLeast((0.50f - dist * 0.18f).coerceAtLeast(0f))
                val tint = lerp(muted, ch.brand, chroma)
                val iconScale = 0.80f + 0.36f * emphasis
                val alpha = (0.42f + 0.58f * emphasis).coerceIn(0f, 1f)
                Box(
                    modifier = Modifier
                        .offset(x = pitch * offset)
                        .graphicsLayer {
                            scaleX = iconScale
                            scaleY = iconScale
                            this.alpha = alpha
                        }
                        .clip(CircleShape)
                        .clickable {
                            var step = index - ((target % count) + count) % count
                            if (step > count / 2) step -= count
                            if (step < -count / 2) step += count
                            target += step
                        }
                        .padding(6.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        painter = painterResource(ch.iconRes),
                        contentDescription = ch.name,
                        modifier = Modifier.size(20.dp),
                        tint = tint,
                    )
                }
            }
        }
        Text(
            text = "${current.name}  ·  ${current.hint}",
            fontSize = 12.sp,
            color = muted,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

// Rich 3D volumetric Google/Gemini-style aurora mist rendered strictly in the draw phase.
@Composable
private fun DockLight(modifier: Modifier, parsing: Boolean, dark: Boolean) {
    val transition = rememberInfiniteTransition(label = "dock_aurora")
    val phase by transition.animateFloat(
        initialValue = 0f,
        targetValue = (Math.PI * 2.0).toFloat(),
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = if (parsing) 3000 else 10000, easing = LinearEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "aurora_phase",
    )
    val breath by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = if (parsing) 900 else 3800, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "aurora_breath",
    )

    Spacer(
        modifier.drawWithCache {
            val w = size.width
            val h = size.height
            val baseR = (w * 0.36f).coerceAtLeast(1f)

            // Signature luminous Gemini spectrum tuned for calm light & rich dark backgrounds
            val palette = listOf(
                Color(0xFF3E8BFF), // Vivid Sapphire
                Color(0xFF7B61FF), // Deep Iris Violet
                Color(0xFFB968FF), // Luminous Orchid
                Color(0xFF28C3F5), // Crisp Gemini Aqua
                Color(0xFFF26CA7), // Soft Velvet Rose
            )
            val brushes = palette.map { color ->
                Brush.radialGradient(
                    colorStops = arrayOf(
                        0.00f to color.copy(alpha = 0.95f),
                        0.28f to color.copy(alpha = 0.68f),
                        0.60f to color.copy(alpha = 0.24f),
                        1.00f to color.copy(alpha = 0.00f),
                    ),
                    center = Offset.Zero,
                    radius = baseR,
                )
            }
            val ambientBrush = Brush.radialGradient(
                colorStops = arrayOf(
                    0.00f to Color(0xFF6B8BFF).copy(alpha = 0.65f),
                    0.45f to Color(0xFFA77BFF).copy(alpha = 0.26f),
                    1.00f to Color.Transparent,
                ),
                center = Offset.Zero,
                radius = baseR * 1.45f,
            )
            val crestBrush = Brush.radialGradient(
                colorStops = arrayOf(
                    0.00f to Color(0xFFEAF4FF).copy(alpha = 0.92f),
                    0.38f to Color(0xFF7AC5FF).copy(alpha = 0.45f),
                    1.00f to Color.Transparent,
                ),
                center = Offset.Zero,
                radius = baseR * 0.68f,
            )

            onDrawBehind {
                val p = phase
                val b = breath
                val energy = if (parsing) 1.32f else 1.0f
                val masterAlpha = ((if (dark) 0.42f else 0.34f) * energy + b * (if (parsing) 0.18f else 0.07f))
                    .coerceIn(0f, 0.78f)

                // Plane 0: Broad atmospheric cushion enveloping top, sides & bottom of the dock
                val ambX = w * (0.50f + 0.09f * kotlin.math.sin(p * 1.0f))
                val ambY = h * (0.56f + 0.08f * kotlin.math.cos(p * 1.0f))
                translate(ambX, ambY) {
                    scale(1.30f, 0.56f, Offset.Zero) {
                        drawCircle(ambientBrush, baseR * 1.45f, Offset.Zero, (masterAlpha * 0.56f).coerceIn(0f, 0.65f))
                    }
                }

                // Plane 1: Far soft horizontal aurora wash (gives true multi-layer depth)
                val farX = w * (0.48f - 0.18f * kotlin.math.sin(p * 1.0f + 1.1f))
                val farY = h * (0.48f + 0.14f * kotlin.math.cos(p * 1.0f))
                translate(farX, farY) {
                    scale(1.50f, 0.44f, Offset.Zero) {
                        drawCircle(brushes[2], baseR, Offset.Zero, (masterAlpha * 0.62f).coerceIn(0f, 0.72f))
                    }
                }

                // Plane 2: 5 counter-orbiting 3D volumetric lobes across full dock width
                val count = brushes.size
                for (i in 0 until count) {
                    val f = i.toFloat()
                    val a = p + f * (Math.PI.toFloat() * 2f / count)
                    val z = (kotlin.math.cos(a) + 1f) * 0.5f // 0 = far, 1 = near
                    val ox = w * (0.50f + 0.34f * kotlin.math.sin(a) + 0.07f * kotlin.math.cos(p * 2f + f * 1.3f))
                    val oy = h * (0.58f + 0.24f * kotlin.math.sin(a * 1.0f + f * 0.8f) - 0.14f * z)
                    val sx = (0.76f + 0.44f * z) * (0.94f + 0.12f * b)
                    val sy = (0.30f + 0.24f * z) * (0.92f + 0.16f * b)
                    val lobeAlpha = (masterAlpha * (0.42f + 0.68f * z)).coerceIn(0f, 0.85f)
                    translate(ox, oy) {
                        scale(sx, sy, Offset.Zero) {
                            drawCircle(brushes[i], baseR, Offset.Zero, lobeAlpha)
                        }
                    }
                }

                // Plane 3: Crisp luminous aqua-pearl crest kissing the lower capsule bevel
                val crestX = w * (0.50f + 0.26f * kotlin.math.sin(p * 1.5f + 0.6f))
                val crestY = h * 0.76f
                translate(crestX, crestY) {
                    scale(1.12f, 0.17f, Offset.Zero) {
                        drawCircle(
                            crestBrush,
                            baseR * 0.68f,
                            Offset.Zero,
                            ((if (dark) 0.48f else 0.38f) * (0.78f + 0.22f * b) * energy).coerceIn(0f, 0.72f),
                        )
                    }
                }
            }
        }
    )
}
