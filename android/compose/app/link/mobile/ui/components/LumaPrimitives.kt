package app.link.mobile.ui.components

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.core.net.toUri
import android.provider.Settings
import android.util.LruCache
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.ErrorOutline
import androidx.compose.material.icons.rounded.Info
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import com.valentinilk.shimmer.shimmer
import androidx.compose.ui.composed
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import app.link.mobile.CoverDecodePlan
import app.link.mobile.ui.theme.LumaMotion
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileInputStream
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL

/**
 * Checks whether system animator scale is 0 (reduced motion / animations disabled).
 */
@Composable
fun rememberLumaReducedMotion(): Boolean {
    val ctx = LocalContext.current
    return remember(ctx) {
        try {
            Settings.Global.getFloat(
                ctx.contentResolver,
                Settings.Global.ANIMATOR_DURATION_SCALE,
                1f,
            ) == 0f
        } catch (_: Exception) {
            false
        }
    }
}

/**
 * Subtle tactile press scale (0.97f, 80/120ms non-bouncy deceleration).
 * Applies only via graphicsLayer so layout and 48dp touch targets stay unchanged.
 */
fun Modifier.lumaPressScale(
    interactionSource: MutableInteractionSource? = null,
    enabled: Boolean = true,
    targetScale: Float = 0.97f,
): Modifier = composed {
    val reduced = rememberLumaReducedMotion()
    if (!enabled || reduced) return@composed this
    val src = interactionSource ?: remember { MutableInteractionSource() }
    val pressed by src.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (pressed) targetScale else 1f,
        animationSpec = tween(
            durationMillis = if (pressed) 80 else 120,
            easing = LumaMotion.EaseOut,
        ),
        label = "lumaPressScale",
    )
    this.graphicsLayer {
        scaleX = scale
        scaleY = scale
    }
}

/**
 * Inset grouped container inspired by Apple Files/Settings:
 * quiet solid surface, crisp 0.5dp hairline edge, zero heavy elevation spam.
 */
@Composable
fun LumaInsetGroup(
    modifier: Modifier = Modifier,
    cornerRadius: Dp = 20.dp,
    containerColor: Color = LumaTheme.palette.grouped,
    content: @Composable ColumnScope.() -> Unit,
) {
    val p = LumaTheme.palette
    Surface(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(cornerRadius),
        color = containerColor,
        border = BorderStroke(0.5.dp, p.separator),
        tonalElevation = 0.dp,
        shadowElevation = 0.dp,
    ) {
        Column(content = content)
    }
}

/** Crisp 0.5dp separator with optional leading inset for grouped rows. */
@Composable
fun LumaHairline(
    modifier: Modifier = Modifier,
    startIndent: Dp = 0.dp,
) {
    HorizontalDivider(
        modifier = modifier.padding(start = startIndent),
        thickness = 0.5.dp,
        color = LumaTheme.palette.separator,
    )
}

/** Quiet caption heading placed directly above an InsetGroup. */
@Composable
fun LumaSectionHeader(
    text: String,
    modifier: Modifier = Modifier,
    trailing: (@Composable () -> Unit)? = null,
) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = LumaSpace.Sm, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.labelMedium,
            color = LumaTheme.palette.textSecondary,
            fontWeight = FontWeight.Medium,
        )
        if (trailing != null) trailing()
    }
}

/**
 * Compact semantic status badge pairing a dot and short label so meaning
 * never relies on color alone (WCAG / ui-design-system review.md).
 */
@Composable
fun LumaStatusPill(
    label: String,
    tint: Color,
    modifier: Modifier = Modifier,
) {
    Surface(
        modifier = modifier,
        shape = CircleShape,
        color = tint.copy(alpha = 0.14f),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                modifier = Modifier
                    .size(6.dp)
                    .clip(CircleShape)
                    .background(tint),
            )
            Spacer(Modifier.width(5.dp))
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall,
                color = tint,
                fontWeight = FontWeight.Medium,
            )
        }
    }
}

/**
 * Unified sliding-thumb segmented control inspired by Apple segmented controls.
 * Uses animateDpAsState sliding pill + subtle haptic tick, respecting reduced motion.
 */
@Composable
fun LumaSegmentedControl(
    items: List<String>,
    selectedIndex: Int,
    onSelect: (Int) -> Unit,
    modifier: Modifier = Modifier,
    height: Dp = 38.dp,
) {
    if (items.isEmpty()) return
    val p = LumaTheme.palette
    val haptic = LocalHapticFeedback.current
    val reduced = rememberLumaReducedMotion()
    val safeIndex = selectedIndex.coerceIn(0, items.lastIndex)

    Surface(
        modifier = modifier.fillMaxWidth(),
        shape = CircleShape,
        color = p.surface,
        border = BorderStroke(0.5.dp, p.separator),
    ) {
        BoxWithConstraints(
            modifier = Modifier
                .fillMaxWidth()
                .padding(3.dp)
                .height(height),
        ) {
            val itemWidth = maxWidth / items.size
            val thumbOffset by animateDpAsState(
                targetValue = itemWidth * safeIndex,
                animationSpec = if (reduced) snap() else tween(LumaMotion.TabMs, easing = LumaMotion.EaseOut),
                label = "lumaSegThumb",
            )
            Box(
                modifier = Modifier
                    .offset { IntOffset(x = thumbOffset.roundToPx(), y = 0) }
                    .width(itemWidth)
                    .fillMaxHeight()
                    .clip(CircleShape)
                    .background(p.activePill),
            )
            Row(modifier = Modifier.fillMaxSize()) {
                items.forEachIndexed { idx, label ->
                    val isSel = idx == safeIndex
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxHeight()
                            .clip(CircleShape)
                            .semantics {
                                this.selected = isSel
                            }
                            .clickable(role = Role.Tab) {
                                if (idx != safeIndex) {
                                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                    onSelect(idx)
                                }
                            },
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            text = label,
                            style = MaterialTheme.typography.labelLarge,
                            fontWeight = if (isSel) FontWeight.SemiBold else FontWeight.Medium,
                            color = if (isSel) p.textPrimary else p.textSecondary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }
    }
}

/**
 * Unified 14dp hairline text field with built-in optional clear button (48dp touch area).
 */
@Composable
fun LumaTextField(
    value: String,
    onValueChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    readOnly: Boolean = false,
    singleLine: Boolean = true,
    isError: Boolean = false,
    showClearButton: Boolean = true,
    label: (@Composable () -> Unit)? = null,
    placeholder: (@Composable () -> Unit)? = null,
    leadingIcon: (@Composable () -> Unit)? = null,
    trailingIcon: (@Composable () -> Unit)? = null,
    supportingText: (@Composable () -> Unit)? = null,
    visualTransformation: VisualTransformation = VisualTransformation.None,
    keyboardOptions: KeyboardOptions = KeyboardOptions.Default,
) {
    val p = LumaTheme.palette
    val resolvedTrailing: (@Composable () -> Unit)? = when {
        trailingIcon != null -> trailingIcon
        showClearButton && value.isNotEmpty() && enabled && !readOnly -> {
            {
                IconButton(onClick = { onValueChange("") }) {
                    Icon(
                        Icons.Rounded.Close,
                        contentDescription = "清空",
                        tint = p.textMuted,
                        modifier = Modifier.size(18.dp),
                    )
                }
            }
        }
        else -> null
    }
    OutlinedTextField(
        value = value,
        onValueChange = onValueChange,
        modifier = modifier,
        enabled = enabled,
        readOnly = readOnly,
        singleLine = singleLine,
        isError = isError,
        label = label,
        placeholder = placeholder,
        leadingIcon = leadingIcon,
        trailingIcon = resolvedTrailing,
        supportingText = supportingText,
        visualTransformation = visualTransformation,
        keyboardOptions = keyboardOptions,
        shape = RoundedCornerShape(14.dp),
        colors = OutlinedTextFieldDefaults.colors(
            focusedContainerColor = p.surface,
            unfocusedContainerColor = p.surface,
            disabledContainerColor = p.surface.copy(alpha = 0.6f),
            focusedBorderColor = p.accent,
            unfocusedBorderColor = p.separator,
            disabledBorderColor = p.separator,
            focusedTextColor = p.textPrimary,
            unfocusedTextColor = p.textPrimary,
            focusedLabelColor = p.accent,
            unfocusedLabelColor = p.textSecondary,
            cursorColor = p.accent,
        ),
    )
}

/** Shared lightweight in-memory cover image cache (zero third-party image deps). */
private object LumaCoverMemCache {
    private val mem = object : LruCache<String, Bitmap>(CoverDecodePlan.MAX_CACHE_BYTES) {
        override fun sizeOf(key: String, value: Bitmap): Int =
            CoverDecodePlan.bitmapByteCost(value.byteCount.toLong())
    }
    fun get(url: String): Bitmap? = mem.get(url)
    fun put(url: String, bmp: Bitmap) { mem.put(url, bmp) }
}

private val mangaCoverDispatcher = Dispatchers.IO.limitedParallelism(4)

private fun thumbKey(url: String?, sourceId: String?) = "thumb:${sourceId.orEmpty()}:$url"

internal fun cachedComicThumb(url: String, sourceId: String) = LumaCoverMemCache.get(thumbKey(url, sourceId))

internal suspend fun comicThumb(context: Context, url: String, sourceId: String) = withContext(mangaCoverDispatcher) {
    cachedComicThumb(url, sourceId) ?: loadCoverBitmap(context.applicationContext, url, null, thumbKey(url, sourceId), true, sourceId)
}

private suspend fun loadCoverBitmap(context: Context, url: String, referer: String?, cacheKey: String, thumbnail: Boolean, comicSourceId: String?): Bitmap? {
    var conn: HttpURLConnection? = null
    return try {
        val comicCover = url.startsWith("https://uploads.mangadex.org/covers/")
                || url.contains("komiic.com/")
                || url.contains("baozimh.org/")
                || url.contains(".mangafunb.fun/")
                || url.startsWith("https://images.zaimanhua.com/")
                || url.contains(".6wm.top/")
                || url.contains("weebcentral.com/")
                || url.contains(".compsci88.com/")
                || url.contains(".planeptune.us/")
        val bytes = if (comicCover) {
            // The comic transport already returns a bounded byte array. Avoid two extra copies.
            val raw = app.link.mobile.loadMangaCover(url, thumbnail, comicSourceId) ?: return null
            if (raw.size > CoverDecodePlan.MAX_SOURCE_BYTES) return null
            raw
        } else {
            val input: InputStream? = when {
                url.startsWith("content://") -> context.contentResolver.openInputStream(url.toUri())
                url.startsWith("file://") -> {
                    val path = url.toUri().path
                    if (path.isNullOrBlank()) null else FileInputStream(File(path))
                }
                url.startsWith("/") -> FileInputStream(File(url))
                url.startsWith("https://") || url.startsWith("http://") -> {
                    val c = (URL(url).openConnection() as HttpURLConnection).apply {
                        connectTimeout = 8000
                        readTimeout = 10000
                        setRequestProperty("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/122.0")
                        if (!referer.isNullOrBlank()) setRequestProperty("Referer", referer)
                        instanceFollowRedirects = true
                    }
                    conn = c
                    if (c.responseCode != 200) return null
                    c.inputStream
                }
                else -> null
            } ?: return null

            val streamIn = input ?: return null
            streamIn.use { stream ->
                val out = ByteArrayOutputStream()
                val buf = ByteArray(16 * 1024)
                var total = 0L
                while (true) {
                    val n = stream.read(buf)
                    if (n < 0) break
                    if (!CoverDecodePlan.withinSourceCap(total, n, CoverDecodePlan.MAX_SOURCE_BYTES)) return null
                    out.write(buf, 0, n)
                    total += n
                }
                out.toByteArray()
            }
        }
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
        if (bounds.outWidth <= 0 || bounds.outHeight <= 0) return null
        val opts = BitmapFactory.Options().apply {
            inPreferredConfig = Bitmap.Config.RGB_565
            inSampleSize = CoverDecodePlan.inSampleSize(
                bounds.outWidth, bounds.outHeight, if (thumbnail) 300 else CoverDecodePlan.MAX_EDGE_PX,
            )
        }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts)?.also {
            if (thumbnail) it.prepareToDraw()
            LumaCoverMemCache.put(cacheKey, it)
        }
    } catch (e: kotlinx.coroutines.CancellationException) {
        throw e
    } catch (_: Exception) {
        null
    } finally {
        conn?.disconnect()
    }
}

/**
 * Async cover loader shared by Bilibili cards, comic discovery/detail and LAN resolve cards.
 * Byte-budget LruCache (16 MiB) + <=600px RGB_565 decode; supports http(s), content://, file://.
 * Soft placeholder while loading; failed loads show a tap-anywhere retry affordance.
 */
@Composable
fun LumaCoverImage(
    url: String?,
    contentDescription: String,
    placeholderIcon: ImageVector,
    modifier: Modifier = Modifier,
    referer: String? = null,
    enableTapToRetry: Boolean = false,
    thumbnail: Boolean = false,
    animateCachedPoster: Boolean = false,
    comicSourceId: String? = null,
    posterPlaceholder: (@Composable (loading: Boolean) -> Unit)? = null,
) {
    val p = LumaTheme.palette
    val context = LocalContext.current
    val manga = url?.startsWith("https://uploads.mangadex.org/covers/") == true
    val cacheKey = if (thumbnail) thumbKey(url, comicSourceId) else url.orEmpty()
    var bitmap by remember(cacheKey) { mutableStateOf(LumaCoverMemCache.get(cacheKey)) }
    var failed by remember(url) { mutableStateOf(false) }
    var reloadTick by remember(url) { mutableStateOf(0) }

    LaunchedEffect(cacheKey, reloadTick) {
        if (url.isNullOrBlank()) {
            bitmap = null
            failed = false
            return@LaunchedEffect
        }
        val cached = LumaCoverMemCache.get(cacheKey)
        if (cached != null) {
            bitmap = cached
            failed = false
            return@LaunchedEffect
        }
        failed = false
        // Let a passing thumbnail leave composition before opening a network connection.
        if (thumbnail && reloadTick == 0) kotlinx.coroutines.delay(100)
        val loaded = withContext(if (manga || thumbnail) mangaCoverDispatcher else Dispatchers.IO) {
            LumaCoverMemCache.get(cacheKey) ?:
                loadCoverBitmap(context.applicationContext, url, referer, cacheKey, thumbnail, comicSourceId)
        }
        if (loaded != null) {
            bitmap = loaded
            failed = false
        } else {
            failed = true
        }
    }

    val retryModifier = if (failed && enableTapToRetry) {
        Modifier.clickable(role = Role.Button, onClickLabel = "封面加载失败，点击重试") { reloadTick++ }
    } else Modifier

    Box(
        modifier = modifier.background(p.surface).then(retryModifier),
        contentAlignment = Alignment.Center,
    ) {
        val bmp = bitmap
        val reveal = if (posterPlaceholder != null) {
            val still = rememberLumaReducedMotion()
            val fade = remember(cacheKey) { androidx.compose.animation.core.Animatable(if (bmp == null || animateCachedPoster) 0f else 1f) }
            // Do not stall metadata, options or download actions. Only the image crossfades.
            val waitingSince = remember(cacheKey) { android.os.SystemClock.elapsedRealtime() }

            LaunchedEffect(bmp, still) {
                if (bmp != null) {
                    if (still) fade.snapTo(1f) else if (fade.value < 1f) {
                        val elapsed = android.os.SystemClock.elapsedRealtime() - waitingSince
                        kotlinx.coroutines.delay((920L - elapsed).coerceAtLeast(0L))
                        fade.animateTo(1f, tween(330))
                    }
                }
            }
            if (fade.value < 1f) posterPlaceholder(!url.isNullOrBlank() && !failed)
            fade
        } else null
        if (bmp != null) {
            Image(
                bitmap = bmp.asImageBitmap(),
                contentDescription = contentDescription,
                contentScale = ContentScale.Crop,
                modifier = if (reveal == null) Modifier.fillMaxSize() else Modifier.fillMaxSize()
                    .graphicsLayer { alpha = reveal.value },
            )
        } else if (posterPlaceholder != null) {
            if (failed) Text("轻点重试封面", Modifier.align(Alignment.BottomCenter).padding(bottom = 44.dp),
                color = p.textSecondary, style = MaterialTheme.typography.labelSmall)
        } else {
            if (failed && manga && thumbnail) {
                IconButton(onClick = { reloadTick++ }, modifier = Modifier.align(Alignment.TopEnd)) {
                    Icon(Icons.Rounded.Refresh, "重试加载封面", tint = p.textSecondary)
                }
            }
            val iconMod = if (!thumbnail && !failed && !url.isNullOrBlank()) Modifier.size(26.dp).shimmer() else Modifier.size(26.dp)
            Icon(
                imageVector = placeholderIcon,
                contentDescription = null,
                tint = if (failed) p.textMuted else p.textMuted.copy(alpha = 0.55f),
                modifier = iconMod,
            )
        }
    }
}

/** Placeholder skeleton block; static when system animator scale is 0 (reduced motion). */
@Composable
fun LumaSkeleton(
    modifier: Modifier = Modifier,
    cornerRadius: Dp = 12.dp,
) {
    val p = LumaTheme.palette
    val reduced = rememberLumaReducedMotion()
    val alpha = if (reduced) {
        0.65f
    } else {
        val transition = rememberInfiniteTransition(label = "lumaSkeleton")
        val anim by transition.animateFloat(
            initialValue = 0.45f,
            targetValue = 0.85f,
            animationSpec = infiniteRepeatable(
                animation = tween(900),
                repeatMode = RepeatMode.Reverse,
            ),
            label = "lumaSkeletonAlpha",
        )
        anim
    }
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(cornerRadius))
            .background(p.activePill.copy(alpha = alpha)),
    )
}

enum class LumaToastTone { Info, Success, Error }

data class LumaToastMessage(
    val id: Long,
    val text: String,
    val tone: LumaToastTone = LumaToastTone.Info,
    val count: Int = 1,
    val actionLabel: String? = null,
    val onAction: (() -> Unit)? = null,
)

/**
 * Sonner-inspired top floating toast controller with deduplication/coalescing.
 * Never logs notification text to system logcat for privacy.
 */
class LumaToastController {
    var current by mutableStateOf<LumaToastMessage?>(null)
        private set
    private var nextId = 1L
    private var lastShownMs = 0L

    fun show(
        text: String,
        tone: LumaToastTone = inferTone(text),
        actionLabel: String? = null,
        onAction: (() -> Unit)? = null,
    ) {
        val clean = text.trim()
        if (clean.isEmpty()) return
        val now = System.currentTimeMillis()
        val prev = current
        if (prev != null && prev.text == clean && now - lastShownMs < 2400L) {
            current = prev.copy(count = prev.count + 1, tone = tone)
        } else {
            current = LumaToastMessage(
                id = nextId++,
                text = clean,
                tone = tone,
                count = 1,
                actionLabel = actionLabel,
                onAction = onAction,
            )
        }
        lastShownMs = now
    }

    fun dismiss() {
        current = null
    }

    private fun inferTone(msg: String): LumaToastTone = when {
        msg.contains("失败") || msg.contains("错误") || msg.contains("未找到") || msg.contains("无法") -> LumaToastTone.Error
        msg.contains("已保存") || msg.contains("已复制") || msg.contains("已加入") || msg.contains("完成") -> LumaToastTone.Success
        else -> LumaToastTone.Info
    }
}

@Composable
fun rememberLumaToastController(): LumaToastController = remember { LumaToastController() }

/** Top-anchored floating toast capsule (avoids colliding with bottom floating dock). */
@Composable
fun LumaToastHost(
    controller: LumaToastController,
    modifier: Modifier = Modifier,
) {
    val msg = controller.current
    val p = LumaTheme.palette
    val reduced = rememberLumaReducedMotion()

    LaunchedEffect(msg?.id, msg?.count) {
        if (msg == null) return@LaunchedEffect
        val timeout = if (msg.tone == LumaToastTone.Error) 4200L else 2400L
        delay(timeout)
        controller.dismiss()
    }

    Box(
        modifier = modifier
            .fillMaxWidth()
            .statusBarsPadding()
            .padding(top = 8.dp, start = 16.dp, end = 16.dp),
        contentAlignment = Alignment.TopCenter,
    ) {
        AnimatedVisibility(
            visible = msg != null,
            enter = if (reduced) fadeIn(tween(100)) else fadeIn(tween(160)) + slideInVertically(tween(200, easing = LumaMotion.EaseOut)) { -it / 2 },
            exit = if (reduced) fadeOut(tween(100)) else fadeOut(tween(120)) + slideOutVertically(tween(140, easing = LumaMotion.EaseIn)) { -it / 2 },
        ) {
            if (msg != null) {
                val (icon, tint) = when (msg.tone) {
                    LumaToastTone.Success -> Icons.Rounded.CheckCircle to p.success
                    LumaToastTone.Error -> Icons.Rounded.ErrorOutline to p.danger
                    LumaToastTone.Info -> Icons.Rounded.Info to p.accent
                }
                Surface(
                    onClick = { controller.dismiss() },
                    shape = RoundedCornerShape(20.dp),
                    color = p.raised,
                    border = BorderStroke(0.5.dp, p.chromeBorder),
                    shadowElevation = if (p.isDark) 6.dp else 10.dp,
                    modifier = Modifier.semantics {
                        liveRegion = if (msg.tone == LumaToastTone.Error) LiveRegionMode.Assertive else LiveRegionMode.Polite
                    },
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(18.dp))
                        Text(
                            text = msg.text,
                            style = MaterialTheme.typography.bodyMedium,
                            color = p.textPrimary,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f, fill = false),
                        )
                        if (msg.count > 1) {
                            Text(
                                text = "×${msg.count}",
                                style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                                color = p.textMuted,
                            )
                        }
                        if (msg.actionLabel != null && msg.onAction != null) {
                            Text(
                                text = msg.actionLabel,
                                style = MaterialTheme.typography.labelMedium,
                                fontWeight = FontWeight.SemiBold,
                                color = p.accent,
                                modifier = Modifier
                                    .clip(CircleShape)
                                    .clickable {
                                        msg.onAction.invoke()
                                        controller.dismiss()
                                    }
                                    .padding(horizontal = 6.dp, vertical = 2.dp),
                            )
                        }
                    }
                }
            }
        }
    }
}

/** Clean centered empty state with optional concrete-verb primary action. */
@Composable
fun LumaEmptyState(
    icon: ImageVector,
    title: String,
    message: String,
    modifier: Modifier = Modifier,
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null,
) {
    val p = LumaTheme.palette
    Column(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = LumaSpace.Xl, vertical = LumaSpace.Section),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Box(
            modifier = Modifier
                .size(52.dp)
                .clip(CircleShape)
                .background(p.surface),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = p.textMuted,
                modifier = Modifier.size(24.dp),
            )
        }
        Spacer(Modifier.height(LumaSpace.Md))
        Text(
            text = title,
            style = MaterialTheme.typography.titleMedium,
            color = p.textPrimary,
            textAlign = TextAlign.Center,
        )
        Spacer(Modifier.height(6.dp))
        Text(
            text = message,
            style = MaterialTheme.typography.bodyMedium,
            color = p.textSecondary,
            textAlign = TextAlign.Center,
        )
        if (actionLabel != null && onAction != null) {
            Spacer(Modifier.height(LumaSpace.Lg))
            val interaction = remember { MutableInteractionSource() }
            Button(
                onClick = onAction,
                interactionSource = interaction,
                shape = CircleShape,
                colors = ButtonDefaults.buttonColors(
                    containerColor = MaterialTheme.colorScheme.primary,
                    contentColor = MaterialTheme.colorScheme.onPrimary,
                ),
                modifier = Modifier.lumaPressScale(interaction),
            ) {
                Text(actionLabel, style = MaterialTheme.typography.labelLarge)
            }
        }
    }
}
