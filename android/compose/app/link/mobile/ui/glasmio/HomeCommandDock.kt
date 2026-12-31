package app.link.mobile

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.layout
import androidx.compose.ui.unit.constrainHeight
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.Role
import app.link.mobile.ui.components.rememberLumaReducedMotion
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
import kotlin.math.roundToInt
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

private enum class DockTitle(val first: String, val second: String) {
    Idle("粘贴链接", "开始下载"),
    Loading("粘贴链接", "正在解析"),
    Video("视频链接", "解析完成"),
    Gallery("图集链接", "解析完成"),
    ListReady("合集链接", "解析完成"),
    Post("分享链接", "解析完成"),
    Failed("检查链接", "重新解析"),
    Queued("下载任务", "已入队列");

    val resolved get() = this == Video || this == Gallery || this == ListReady || this == Post
}

private fun LinkUiState.dockTitle(parsing: Boolean): DockTitle {
    if (homeSubmitted) return DockTitle.Queued
    if (parsing) return DockTitle.Loading
    val id = plannedItems.singleOrNull()?.cardId ?: return DockTitle.Idle
    val video = biliStates[id]
    val list = biliListStates[id]
    val post = cnStates[id]
    val gallery = biliOpusStates[id]
    return when {
        video?.error != null || list?.error != null || post?.error != null || gallery?.error != null -> DockTitle.Failed
        video?.video != null -> DockTitle.Video
        gallery?.gallery != null -> DockTitle.Gallery
        list != null && (list.archives.isNotEmpty() || list.bangumi.isNotEmpty()) -> DockTitle.ListReady
        post?.post != null -> DockTitle.Post
        else -> DockTitle.Idle
    }
}

@Composable
private fun FocusTitle(title: DockTitle, right: Boolean, ink: Color, muted: Color, reduced: Boolean) {
    val progress by animateFloatAsState(
        if (right) 1f else 0f, if (reduced) snap() else spring(.9f, 420f), label = "title_focus",
    )
    val density = LocalDensity.current
    val compact = title != DockTitle.Idle && title != DockTitle.Queued
    BoxWithConstraints(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 5.dp),
        contentAlignment = Alignment.Center) {
        val font = with(density) { minOf(if (compact) 19f else 27f, (maxWidth / 10f).toSp().value).sp }
        val unit = with(density) { font.toDp() }
        Row(
            Modifier.clearAndSetSemantics { contentDescription = title.first + "，" + title.second }
                .drawWithCache {
                    val u = unit.toPx()
                    val length = u * .32f
                    val stroke = 1.3.dp.toPx()
                    val corners = Path().apply {
                        moveTo(0f, length)
                        quadraticTo(0f, 0f, length, 0f)
                    }
                    val pen = androidx.compose.ui.graphics.drawscope.Stroke(stroke, cap = StrokeCap.Round)
                    val tint = lerp(muted, Color(0xFF548BDA), .63f).copy(alpha = .64f)
                    onDrawBehind {
                        val x = progress * (size.width - 4.55f * u)
                        for (i in 0..3) {
                            val sx = if (i % 2 == 0) 1f else -1f
                            val sy = if (i < 2) 1f else -1f
                            translate(x + if (sx < 0) 4.55f * u else 0f, if (sy < 0) size.height else 0f) {
                                scale(sx, sy, Offset.Zero) { drawPath(corners, tint, style = pen) }
                            }
                        }
                    }
                },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            for (side in 0..1) {
                if (side == 1) Text("，", fontSize = font, color = muted,
                    modifier = Modifier.width(unit * .72f).offset(x = unit * .1f), softWrap = false)
                Row(Modifier.width(unit * 4.55f).height(unit * 1.62f), horizontalArrangement = Arrangement.Center,
                    verticalAlignment = Alignment.CenterVertically) {
                    val word = if (side == 0) title.first else title.second
                    val color = if ((side == 1) == right) ink else muted
                    // Equal-width Chinese glyph slots keep shared characters stationary.
                    for (i in word.indices) {
                        AnimatedContent(word[i], transitionSpec = {
                            (fadeIn(tween(145, i * 14)) + slideInVertically(tween(200, i * 14)) { it / 4 })
                                .togetherWith(fadeOut(tween(100)) + slideOutVertically(tween(130)) { -it / 5 })
                        }, label = "dock_glyph") { glyph ->
                            Text(glyph.toString(), color = color, fontSize = font, lineHeight = font * 1.25f,
                                fontWeight = FontWeight.Bold, letterSpacing = 0.sp, softWrap = false)
                        }
                    }
                }
            }
        }
    }
}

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
    val reduced = rememberLumaReducedMotion()
    val parsing = state.cnStates.values.any { it.loading } || state.biliStates.values.any { it.loading } ||
        state.biliListStates.values.any { it.loading } || state.biliOpusStates.values.any { it.loading } ||
        state.dropboxStates.values.any { it is AsyncPanelState.Loading }
    val status = state.dockTitle(parsing)
    var justQueued by remember { mutableStateOf(false) }
    var wasSubmitted by remember { mutableStateOf(state.homeSubmitted) }
    LaunchedEffect(state.homeSubmitted) {
        justQueued = state.homeSubmitted && !wasSubmitted
        wasSubmitted = state.homeSubmitted
        if (justQueued) {
            delay(1450)
            justQueued = false
        }
    }
    val title = if (status == DockTitle.Queued && !justQueued) DockTitle.Idle else status
    Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
        AnimatedVisibility(!showingResults) {
            Row(Modifier.fillMaxWidth().padding(start = 21.dp, end = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                val context = androidx.compose.ui.platform.LocalContext.current
                val configuration = androidx.compose.ui.platform.LocalConfiguration.current
                val mark = remember(context, configuration, dark) {
                    val config = android.content.res.Configuration(configuration)
                    val night = if (dark) android.content.res.Configuration.UI_MODE_NIGHT_YES
                        else android.content.res.Configuration.UI_MODE_NIGHT_NO
                    config.uiMode = (config.uiMode and android.content.res.Configuration.UI_MODE_NIGHT_MASK.inv()) or night
                    context.createConfigurationContext(config).getDrawable(R.drawable.ic_luma_mark)!!
                }
                Canvas(Modifier.size(29.dp)) {
                    mark.setBounds(0, 0, size.width.roundToInt(), size.height.roundToInt())
                    mark.draw(drawContext.canvas.nativeCanvas)
                }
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
        Spacer(Modifier.layout { _, constraints ->
            layout(0, constraints.constrainHeight(gap.roundToPx())) {}
        })
        AnimatedVisibility(!showingResults || (!editing && title != DockTitle.Idle)) {
            FocusTitle(title, title != DockTitle.Failed && (state.inputText.isNotBlank() || parsing),
                ink, muted, reduced)
        }
        val surface = if (dark) Color(0xFF1C1C1E) else Color.White
        // The only layer beneath this capsule is already a field of soft gradients.
        // Transmit it directly through the bevel instead of capturing and blurring it again.
        val layer = if (glass) Modifier.background(Brush.verticalGradient(listOf(
            surface.copy(alpha = if (dark) .84f else .92f),
            surface.copy(alpha = if (dark) .78f else .86f),
            surface.copy(alpha = if (dark) .73f else .80f),
        )), CircleShape) else Modifier.background(surface.copy(alpha = 0.94f), CircleShape)
        val dockRim = Brush.verticalGradient(
            listOf(
                if (dark) Color.White.copy(alpha = 0.24f) else Color.White.copy(alpha = 0.95f),
                ink.copy(alpha = if (dark) 0.12f else 0.09f),
            )
        )
        val contact = remember { mutableStateOf<Float?>(null) }
        val tracking = if (glass && !reduced) Modifier.pointerInput(Unit) {
            try {
                awaitPointerEventScope {
                    while (true) {
                        val event = awaitPointerEvent(PointerEventPass.Initial)
                        val down = event.changes.firstOrNull { it.pressed }
                        contact.value = down?.let { (it.position.x / size.width.coerceAtLeast(1)).coerceIn(.08f, .92f) }
                    }
                }
            } finally { contact.value = null }
        } else Modifier
        Box(Modifier.widthIn(max = 580.dp).fillMaxWidth().then(tracking), contentAlignment = Alignment.Center) {
            if (glass) DockLight(Modifier.matchParentSize().graphicsLayer(), parsing, dark,
                contact, editing, title.resolved, reduced)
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
                        .animateContentSize(spring(dampingRatio = .9f, stiffness = 560f))
                        .clickable(
                            interactionSource = parseInteraction,
                            indication = ripple(color = buttonContent),
                            enabled = !parsing,
                            role = Role.Button,
                        ) {
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            focus.clearFocus()
                            if (empty) onPaste() else onIdentify()
                        }
                        .widthIn(min = if (parsing) 48.dp else 96.dp)
                        .heightIn(min = 48.dp)
                        .padding(horizontal = 12.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        if (parsing) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(18.dp).clearAndSetSemantics { contentDescription = "解析中" },
                                strokeWidth = 1.8.dp,
                                color = buttonContent,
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
                    enabled = !parsing,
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
            ChannelCarousel(ink = ink, muted = muted, reduced = reduced)
        }
    }
}
private data class CarouselChannel(val iconRes: Int, val name: String, val hint: String, val brand: Color)

private fun slotDistance(index: Int, position: Float, count: Int): Float {
    val wrapped = ((index - position) % count + count) % count
    return if (wrapped > count / 2f) wrapped - count else wrapped
}

@Composable
private fun ChannelCarousel(ink: Color, muted: Color, reduced: Boolean) {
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
    LaunchedEffect(reduced) {
        if (reduced) return@LaunchedEffect
        while (true) {
            delay(3200)
            target += 1
        }
    }
    // Follow the icon crossing the center, not the destination of an unfinished swipe.
    val activeIdx by remember(count) { derivedStateOf { ((pos.roundToInt() % count) + count) % count } }
    val current = channels[activeIdx]
    val pitch = 52.dp

    Column(
        modifier = Modifier.fillMaxWidth().padding(top = 13.dp, bottom = 25.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Box(
            modifier = Modifier.width(pitch * count).height(44.dp),
            contentAlignment = Alignment.Center,
        ) {
            channels.forEachIndexed { index, ch ->
                val painter = painterResource(ch.iconRes)
                Box(
                    modifier = Modifier
                        .graphicsLayer {
                            val offset = slotDistance(index, pos, count)
                            val dist = abs(offset)
                            val emphasis = (1f - dist / 1.65f).coerceIn(0f, 1f)
                            translationX = pitch.toPx() * offset
                            scaleX = .80f + .36f * emphasis
                            scaleY = scaleX
                            // Fade the wrapping icon before it crosses the seam.
                            alpha = (.42f + .58f * emphasis) * ((count / 2f - dist) * 2f).coerceIn(0f, 1f)
                        }
                        .clip(CircleShape)
                        .clickable(role = Role.Button) {
                            var step = index - ((target % count) + count) % count
                            if (step > count / 2) step -= count
                            if (step < -count / 2) step += count
                            target += step
                        }
                        .size(44.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Canvas(Modifier.size(20.dp).clearAndSetSemantics { contentDescription = ch.name }) {
                        val dist = abs(slotDistance(index, pos, count))
                        val emphasis = (1f - dist / 1.65f).coerceIn(0f, 1f)
                        val chroma = (.85f * emphasis).coerceAtLeast((.50f - dist * .18f).coerceAtLeast(0f))
                        val tint = ColorFilter.tint(lerp(muted, ch.brand, chroma))
                        with(painter) { draw(size, colorFilter = tint) }
                    }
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
private fun DockLight(
    modifier: Modifier, parsing: Boolean, dark: Boolean, contact: State<Float?>,
    editing: Boolean, resolved: Boolean, reduced: Boolean,
) {
    // Integrate speed instead of replacing a repeating tween mid-orbit. Only the draw
    // layer reads the clock. A long pause must not propel the light across the screen.
    val busy by rememberUpdatedState(parsing)
    val typing by rememberUpdatedState(editing)
    val ready by rememberUpdatedState(resolved)
    var clock by remember { mutableFloatStateOf(0f) }
    val light = remember { DockLightMotion() }
    LaunchedEffect(reduced) {
        if (reduced) return@LaunchedEffect
        light.resolved = ready
        var previous = withFrameNanos { it }
        while (true) {
            withFrameNanos { now ->
                val dt = ((now - previous) / 1_000_000_000f).coerceIn(0f, .05f)
                previous = now
                light.step(dt, contact.value, busy, typing, ready)
                clock = light.phase
            }
        }
    }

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
                val p = if (reduced) 0f else clock
                val b = if (reduced) .5f else .5f - .5f * kotlin.math.cos(light.breath)
                val pull = if (reduced) 0f else light.press
                val bloom = if (reduced) 0f else light.bloom
                val energy = if (reduced) 1f else 1f + .32f * light.load + .09f * light.edit + .23f * bloom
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
                    val orbit = 0.50f + 0.34f * kotlin.math.sin(a) + 0.07f * kotlin.math.cos(p * 2f + f * 1.3f)
                    val ox = w * (orbit + (light.x - orbit) * pull * .24f)
                    val oy = h * (0.58f + 0.24f * kotlin.math.sin(a * 1.0f + f * 0.8f) - 0.14f * z)
                    val sx = (0.76f + 0.44f * z) * (0.94f + 0.12f * b)
                    val sy = (0.30f + 0.24f * z) * (0.92f + 0.16f * b + .22f * bloom)
                    val lobeAlpha = (masterAlpha * (0.42f + 0.68f * z)).coerceIn(0f, 0.85f)
                    translate(ox, oy) {
                        scale(sx, sy, Offset.Zero) {
                            drawCircle(brushes[i], baseR, Offset.Zero, lobeAlpha)
                        }
                    }
                }

                // Plane 3: Crisp luminous aqua-pearl crest kissing the lower capsule bevel
                val crest = 0.50f + 0.26f * kotlin.math.sin(p * 1.5f + 0.6f)
                val crestX = w * (crest + (light.x - crest) * pull)
                val crestY = h * 0.76f
                translate(crestX, crestY) {
                    scale(1.12f, 0.17f + .23f * pull, Offset.Zero) {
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
