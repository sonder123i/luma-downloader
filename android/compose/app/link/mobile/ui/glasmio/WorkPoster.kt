package app.link.mobile

import androidx.core.graphics.createBitmap
import android.graphics.Paint
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.*
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import app.link.mobile.ui.components.LumaCoverImage
import app.link.mobile.ui.components.rememberLumaReducedMotion
import app.link.mobile.ui.theme.LumaTheme
import android.content.Intent
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.platform.LocalDensity
import kotlin.math.*

// PosterStage.qml: keep the delay, lift and scale independent of network latency.
@Composable
internal fun Modifier.resultEntrance(item: LinkPlanner.Item): Modifier {
    if (rememberLumaReducedMotion()) return this
    val lift = remember(item) { Animatable(0f) }
    LaunchedEffect(item) { lift.animateTo(1f, tween(430, 75, LinearEasing)) }
    return graphicsLayer {
        val remaining = 1f - EaseOutCubic.transform(lift.value)
        translationY = 26.dp.toPx() * remaining
        scaleX = 1f - .032f * remaining
        scaleY = scaleX
        alpha = EaseOutCubic.transform((lift.value * 430f / 300f).coerceAtMost(1f))
    }
}
@Composable
internal fun WorkPoster(
    source: String, url: String?, title: String, referer: String?, pending: Boolean,
    badge: String = "", preview: (() -> Unit)? = null,
) {
    val p = LumaTheme.palette
    val shape = RoundedCornerShape(18.dp)
    Box(Modifier.fillMaxWidth().aspectRatio(16f / 9f).clip(shape)
        .border(.5.dp, p.separator, shape)
        .then(if (preview != null) Modifier.clickable(onClickLabel = "预览大图", onClick = preview) else Modifier)) {
        LumaCoverImage(
            url = url?.takeIf { it.isNotBlank() }, contentDescription = title,
            placeholderIcon = Icons.Rounded.Image, referer = referer,
            modifier = Modifier.fillMaxSize(), enableTapToRetry = true,
            animateCachedPoster = true,
            posterPlaceholder = { loading ->
                PosterBackground(pending || loading, p.isDark)
            },
        )
        Box(Modifier.matchParentSize().background(Brush.verticalGradient(
            0f to Color.Transparent, .62f to Color.Transparent, 1f to Color.Black.copy(alpha = .33f))))
        Row(Modifier.align(Alignment.BottomStart).fillMaxWidth().padding(12.dp),
            horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            PosterBadge(source)
            if (badge.isNotEmpty()) PosterBadge(badge)
        }
        if (preview != null) {
            Icon(Icons.Rounded.Fullscreen, "预览大图", Modifier.align(Alignment.TopEnd).padding(10.dp)
                .background(Color.Black.copy(alpha = .46f), CircleShape).padding(6.dp).size(20.dp), tint = Color.White)
        }
    }
}

@Composable
private fun PosterBadge(text: String) {
    Text(text, Modifier.background(Color(0x990B0E14), CircleShape).padding(horizontal = 10.dp, vertical = 4.dp),
        color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.Medium, maxLines = 1)
}

@Composable
internal fun PosterBackground(waiting: Boolean, dark: Boolean) {
    val motion = !rememberLumaReducedMotion()
    var visible by remember(waiting) { mutableStateOf(false) }
    LaunchedEffect(waiting, motion) {
        if (waiting && motion) {
            delay(35)
            visible = true
        }
    }
    Box(Modifier.fillMaxSize().background(if (dark) Color(0xFF191A20) else Color(0xFFF1F0F2)),
        contentAlignment = Alignment.Center) {
        if (visible && motion) {
            val phase = rememberInfiniteTransition(label = "cover").animateFloat(
                0f, (2 * PI).toFloat(), infiniteRepeatable(tween(8200, easing = LinearEasing)), label = "phase")
            val fade = remember { Animatable(0f) }
            LaunchedEffect(Unit) { fade.animateTo(1f, tween(125, easing = EaseOutCubic)) }
            Spacer(Modifier.matchParentSize().graphicsLayer { alpha = fade.value }
                .drawWithCache {
                    val field = RippleGrid(size.width, size.height, density, dark)
                    onDrawBehind { drawIntoCanvas { field.draw(it.nativeCanvas, phase.value) } }
                })
        }
        if (!waiting || !motion) Image(painterResource(R.drawable.ic_luma_mark), null, Modifier.size(38.dp), alpha = .72f)
    }
}

// Forward-map the desktop CoverRipple.frag lattice. Batch points by channel and
// intensity instead of issuing a draw call per dot, including on Android 12.
private class RippleGrid(val w: Float, val h: Float, density: Float, private val dark: Boolean) {
    private val scale = (w + h) / 2f
    private val pitch = max(6.4f * density, .0147f * scale)
    private val nx = ceil(w / pitch / .86f).toInt() + 8
    private val ny = ceil(h / pitch).toInt() + 8
    private val points = Array(18) { FloatArray(nx * ny * 2) }
    private val used = IntArray(18)
    private val inks = if (dark) intArrayOf(0xFFFF7777.toInt(),0xFF66FFAB.toInt(),0xFF739DFF.toInt())
        else intArrayOf(0xFF008AB6.toInt(),0xFFC75095.toInt(),0xFF7664CE.toInt())
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        strokeCap = Paint.Cap.ROUND
        strokeWidth = pitch * if (dark) .484f else .362f
    }

    // The broad, bending light band carries most of the motion in the desktop
    // shader. Sample it on a small grid, then filter it behind the sharp dots.
    private val width = 80
    private val height = (width * h / w.coerceAtLeast(1f)).roundToInt().coerceIn(24, 120)
    private val pixels = IntArray(width*height)
    private val band = createBitmap(width, height)
    private val frame = android.graphics.RectF(0f, 0f, w, h)
    private val filter = Paint(Paint.FILTER_BITMAP_FLAG)
    private val colors = IntArray(257) { index ->
        val z = index / 256f
        fun channel(offset: Float): Int {
            val v = sin(3.28f*(z + offset))/3.28f
            val light = exp(-25f*v*v)
            return if (dark) (23 + 106*light).toInt() else (228 + 27*light).toInt()
        }
        android.graphics.Color.rgb(channel(.036f), channel(0f), channel(-.036f))
    }
    private var lastPhase = Float.NEGATIVE_INFINITY

    private fun lightBand(canvas: android.graphics.Canvas, t: Float, c: Float, s: Float, bend: Float, offset: Float) {
        if (abs(t-lastPhase) > .022f) {
            lastPhase = t
            for (y in 0 until height) {
                val py = ((y+.5f)/height-.5f)*h/scale
                for (x in 0 until width) {
                    val px = ((x+.5f)/width-.5f)*w/scale
                    val u = c*px - s*py
                    val v = s*px + c*py
                    val crest = v + .076f*sin(4.6f*u-2*t+.7f) + .043f*sin(7.3f*u+2.7f*v+3*t) + bend*u*u + offset
                    val color = colors[(abs(crest)*256).roundToInt().coerceAtMost(256)]
                    pixels[y*width+x] = if (crest >= 0) color else
                        android.graphics.Color.rgb(color and 255, (color shr 8) and 255, (color shr 16) and 255)
                }
            }
            band.setPixels(pixels, 0, width, 0, 0, width, height)
        }
        canvas.drawBitmap(band, null, frame, filter)
    }

    fun draw(canvas: android.graphics.Canvas, t: Float) {
        used.fill(0)
        val c = cos(-.72f - t)
        val s = sin(-.72f - t)
        val foldOffset = .062f * cos(3*t)
        val bend = .36f * sin(t + .5f)
        lightBand(canvas, t, c, s, bend, foldOffset)
        val dx = sin(t) * .42f
        val dy = cos(t) * .42f
        for (row in 0 until ny) {
            val y = (row - ny / 2) * pitch / scale
            for (col in 0 until nx) {
                val x = (col - nx / 2 + (row % 2) * .5f) * pitch / scale
                val u = c*x - s*y
                val v = s*x + c*y
                val swell = sin(4.6f*u - 2*t + .7f)
                val fold = sin(7.3f*u + 2.7f*v + 3*t)
                val crest = v + .076f*swell + .043f*fold + foldOffset + bend*u*u
                if (abs(crest) > .39f) continue
                val px = w/2 + scale*(x + .020f*sin(7*y + 3*x + t))
                val py = h/2 + scale*(y + .020f*cos(6*x - 4*y - 2*t))
                for (ch in 0..2) {
                    val wave = sin(3.28f*(crest + (1-ch)*.072f)) / 3.28f
                    val level = ((1.15f*exp(-24f*wave*wave) - .15f)*6f).roundToInt()
                    if (level <= 0) continue
                    val k = ch*6 + level - 1
                    val i = used[k]
                    points[k][i] = px + pitch*((ch-1)*(.34f*swell + dx) + ch*.21f)
                    points[k][i+1] = py + pitch*((ch-1)*(.34f*fold + dy) + ch*.32f)
                    used[k] = i + 2
                }
            }
        }
        for (k in used.indices) if (used[k] > 0) {
            paint.color = inks[k/6]
            paint.alpha = (k%6+1) * if (dark) 13 else 5
            canvas.drawPoints(points[k], 0, used[k], paint)
        }
    }
}

@Composable
internal fun OutputDetails(
    summary: String, files: List<String>, wifi: Boolean, onWifi: (Boolean) -> Unit,
    expansion: MutableState<Boolean> = remember { mutableStateOf(false) },
) {
    val p = LumaTheme.palette
    var expanded by expansion
    val bring = remember { BringIntoViewRequester() }
    val scope = rememberCoroutineScope()
    val bottom = with(LocalDensity.current) { 216.dp.toPx() }
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(p.bg)) {
        Row(Modifier.fillMaxWidth().clickable {
            expanded = !expanded
            if (expanded) scope.launch {
                // Reserve the action row plus the floating tab and transfer bars.
                delay(300)
                if (expanded) bring.bringIntoView(Rect(0f, 0f, 1f, bottom))
            }
        }.padding(12.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Icon(Icons.Rounded.Tune, null, Modifier.size(20.dp), tint = p.textSecondary)
            Column(Modifier.weight(1f)) {
                Text("下载选项", color = p.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                Text(summary + if (wifi) " · 仅 Wi-Fi" else "", fontSize = 12.sp, color = p.textSecondary)
            }
            val angle by animateFloatAsState(if (expanded) 180f else 0f, tween(160), label = "options")
            Icon(Icons.Rounded.ExpandMore, if (expanded) "收起" else "展开",
                Modifier.graphicsLayer { rotationZ = angle }, tint = p.textSecondary)
        }
        AnimatedVisibility(expanded) {
            Column(Modifier.padding(horizontal = 14.dp, vertical = 4.dp)) {
                Text("保存到 Download / Link", color = p.textSecondary, fontSize = 13.sp)
                if (files.isNotEmpty()) {
                    androidx.compose.foundation.lazy.LazyColumn(Modifier.heightIn(max = 144.dp)) {
                        items(files) { file ->
                            Text(file, Modifier.padding(top = 5.dp), color = p.textPrimary,
                                fontSize = 13.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        }
                    }
                }
                TransferPreference("仅使用 Wi-Fi", wifi, onWifi)
                Spacer(Modifier.size(1.dp).bringIntoViewRequester(bring))
            }
        }
    }
}

@Composable
internal fun QualityStrip(stream: PublicMedia.Stream, busy: Boolean, openAll: () -> Unit, choose: (Int) -> Unit) {
    val p = LumaTheme.palette
    val context = LocalContext.current
    val biliAuthStatus by produceState(initialValue = false to false, key1 = stream) {
        value = withContext(Dispatchers.IO) {
            val hasRecord = runCatching { AccountVault.instance.hasRecord(SiteAuth.Site.BILI) }.getOrDefault(false)
            val hasValid = if (hasRecord) {
                runCatching { AccountVault.instance.read(SiteAuth.Site.BILI) != null }.getOrDefault(false)
            } else false
            hasRecord to hasValid
        }
    }
    val openAccounts: () -> Unit = {
        context.startActivity(Intent(context, AccountsActivity::class.java))
    }
    val choices = stream.choices.entries.sortedByDescending { it.key }
    val guidance = remember(stream, biliAuthStatus) {
        BiliQualityGuidance.describe(stream, biliAuthStatus.first, biliAuthStatus.second)
    }
    val lockedTiers = guidance.lockedTiers
    val list = androidx.compose.foundation.lazy.rememberLazyListState()
    LaunchedEffect(stream) {
        val target = choices.indexOfFirst { it.key == stream.quality }.coerceAtLeast(0)
        val layout = list.layoutInfo
        if (layout.visibleItemsInfo.none { it.index == target && it.offset >= 0 &&
                it.offset + it.size <= layout.viewportEndOffset }) list.animateScrollToItem(target)
    }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text("画质", Modifier.weight(1f), fontWeight = FontWeight.SemiBold, color = p.textPrimary)
            if (choices.size > 1) TextButton(onClick = openAll, enabled = !busy) { Text("全部画质") }
        }
        LazyRow(state = list, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(lockedTiers, key = { "locked_${it.quality}" }) { tier ->
                Surface(
                    onClick = openAccounts,
                    shape = CircleShape,
                    color = p.textPrimary.copy(alpha = if (p.isDark) 0.08f else 0.04f),
                    border = BorderStroke(0.75.dp, p.separator),
                ) {
                    Row(
                        modifier = Modifier.height(32.dp).padding(horizontal = 11.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        Icon(Icons.Rounded.Lock, contentDescription = null, modifier = Modifier.size(12.dp), tint = p.textMuted)
                        Text(tier.label, fontSize = 12.sp, fontWeight = FontWeight.Medium, color = p.textSecondary)
                    }
                }
            }
            items(choices, key = { it.key }) { option ->
                val selected = option.key == stream.quality
                FilterChip(
                    selected = selected,
                    enabled = !busy,
                    onClick = { if (!selected) choose(option.key) },
                    label = { Text(option.value) },
                    shape = CircleShape,
                    leadingIcon = if (selected) { { Icon(Icons.Rounded.Check, null, Modifier.size(16.dp)) } } else null,
                )
            }
        }
        if (guidance.showBanner()) {
            val interactive = guidance.actionLabel.isNotEmpty()
            Surface(
                onClick = { if (interactive) openAccounts() },
                enabled = interactive,
                shape = RoundedCornerShape(10.dp),
                color = p.textPrimary.copy(alpha = if (p.isDark) 0.06f else 0.032f),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 11.dp, vertical = 7.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Lock,
                        contentDescription = null,
                        modifier = Modifier.size(12.dp),
                        tint = p.textMuted,
                    )
                    Text(
                        text = guidance.bannerText,
                        fontSize = 12.sp,
                        color = p.textSecondary,
                        modifier = Modifier.weight(1f),
                    )
                    if (interactive) {
                        Text(
                            text = guidance.actionLabel,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Medium,
                            color = p.textPrimary,
                        )
                    }
                }
            }
        }
    }
}
