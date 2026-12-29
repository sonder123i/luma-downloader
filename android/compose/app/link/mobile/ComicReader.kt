package app.link.mobile

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.content.pm.ActivityInfo
import android.graphics.BitmapFactory
import android.graphics.BitmapRegionDecoder
import android.graphics.Rect
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.*
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.interaction.collectIsDraggedAsState
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ScreenLockRotation
import androidx.compose.material.icons.rounded.ScreenRotation
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.core.content.edit
import androidx.lifecycle.compose.LifecycleResumeEffect
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import me.saket.telephoto.zoomable.coil3.ZoomableAsyncImage
import kotlin.math.*

private data class ReadingViewport(
    val head: Long?, val tail: Long?, val moving: Boolean, val end: Boolean, val bottom: Boolean,
)

private val pixels = Dispatchers.Default.limitedParallelism(1)

private tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun ComicReader(book: ReadingBook, exit: () -> Unit) {
    val context = LocalContext.current
    val activity = remember(context) { context.findActivity() }
    var rotationLocked by remember { mutableStateOf(false) }
    DisposableEffect(activity) {
        val previous = activity?.requestedOrientation ?: ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        onDispose { activity?.requestedOrientation = previous }
    }
    fun toggleRotationLock() {
        val next = !rotationLocked
        rotationLocked = next
        activity?.requestedOrientation = if (next) {
            ActivityInfo.SCREEN_ORIENTATION_LOCKED
        } else {
            ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
    }
    val prefs = remember { context.getSharedPreferences("comicReader", Context.MODE_PRIVATE) }
    var chapter by remember(book) { mutableIntStateOf(book.initial) }
    var navigation by remember(book) { mutableIntStateOf(0) }
    fun navigate(to: Int) {
        chapter = to
        navigation++
    }
    var mode by remember { mutableIntStateOf(prefs.getInt("layout", 0)) }
    var chrome by remember { mutableStateOf(true) }
    var directory by remember { mutableStateOf(false) }
    var zoom by remember { mutableStateOf<ReadingImage?>(null) }
    var active by remember { mutableStateOf(true) }
    LifecycleResumeEffect(Unit) {
        active = true
        onPauseOrDispose { active = false; zoom = null }
    }
    val close = {
        when {
            directory -> directory = false
            zoom != null -> zoom = null
            else -> exit()
        }
    }
    Dialog(onDismissRequest = close, properties = DialogProperties(
        usePlatformDefaultWidth = false, decorFitsSystemWindows = false,
    )) {
        val view = LocalView.current
        DisposableEffect(view) {
            val window = (view.parent as? DialogWindowProvider)?.window
            val bars = window?.let { WindowInsetsControllerCompat(it, view) }
            bars?.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            bars?.hide(WindowInsetsCompat.Type.systemBars())
            onDispose { bars?.show(WindowInsetsCompat.Type.systemBars()) }
        }
        Box(Modifier.fillMaxSize().background(Color(0xff101113)), contentAlignment = Alignment.Center) {
            val window = remember(book, active) { ReaderWindow(book) }
            DisposableEffect(window) { onDispose { window.close() } }
            val current = book.chapters[chapter]
            var retry by remember(navigation) { mutableIntStateOf(0) }
            var failed by remember(navigation, retry, active) { mutableStateOf(false) }
            key(navigation, retry, active) {
                val timeline = remember { mutableStateMapOf<Int, ReadingPages>() }
                val initial = remember { chapter }
                if (active) LaunchedEffect(window, initial, retry) {
                    window.select(initial)
                    try { timeline[initial] = window.pages(initial) }
                    catch (e: CancellationException) { throw e }
                    catch (_: Exception) { failed = true }
                }
                val data = timeline[chapter]
                if (failed) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text("无法读取章节或文件", color = Color.White)
                        TextButton(onClick = { retry++ }) { Text("重新加载") }
                    }
                } else if (data == null) Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    CircularProgressIndicator(color = Color.White, modifier = Modifier.size(26.dp), strokeWidth = 2.dp)
                    Spacer(Modifier.height(12.dp))
                    Text("正在打开章节…", style = MaterialTheme.typography.bodySmall, color = Color.LightGray)
                }
                else {
                    val progressKey = remember(chapter) { readingId(book.id + current.key) }
                    val start = remember { prefs.getInt(progressKey, 0).coerceIn(0, data.count - 1) }
                    var page by remember(chapter) { mutableIntStateOf(if (chapter == initial) start else 0) }
                    var drag by remember { mutableStateOf<Float?>(null) }
                    val scope = rememberCoroutineScope()
                    val list = rememberLazyListState(start)
                    var restore by remember { mutableIntStateOf(if (mode == 0) prefs.getInt(progressKey + "_y", 0) else 0) }
                    val pager = rememberPagerState(initialPage = start) { data.count }
                    val sectionStart = timeline.filterKeys { it < chapter }.values.sumOf { it.count }
                    val keyForPage = { at: Int, i: Int -> (at.toLong() shl 32) or i.toLong() }
                    val lowRam = remember {
                        context.getSystemService(android.app.ActivityManager::class.java).isLowRamDevice
                    }
                    val vertical = mode == 0
                    val lean = lowRam || Runtime.getRuntime().maxMemory() <= (384L shl 20)
                    val speed = remember(chapter, mode) { ReadingPace() }
                    val dragging by (if (vertical) list.interactionSource else pager.interactionSource)
                        .collectIsDraggedAsState()
                    LaunchedEffect(dragging) { if (dragging) chrome = false }
                    val dimensions = remember { mutableMapOf<Long, Float>() }
                    var boundaryError by remember(chapter) { mutableStateOf(false) }
                    var reload by remember { mutableIntStateOf(0) }
                    val selected = chapter
                    fun persist() {
                        if (restore > 0 && vertical && page == start) return
                        val offset = if (vertical && list.layoutInfo.visibleItemsInfo.firstOrNull()?.key ==
                            keyForPage(selected, page))
                            list.firstVisibleItemScrollOffset else 0
                        prefs.edit {
                            putString(book.id, current.key).putInt(progressKey, page)
                                .putInt(progressKey + "_y", offset)
                        }
                    }
                    DisposableEffect(mode, progressKey) { onDispose { persist() } }
                    val session = navigation
                    LaunchedEffect(mode, selected, reload) {
                        snapshotFlow {
                            if (vertical) {
                                val info = list.layoutInfo
                                val visible = info.visibleItemsInfo
                                val head = visible.firstOrNull { it.key is Long }?.key as? Long
                                val tail = visible.lastOrNull { it.key is Long }?.key as? Long
                                ReadingViewport(head, tail, list.isScrollInProgress,
                                    visible.lastOrNull()?.key == "end", !list.canScrollForward && list.canScrollBackward)
                            } else {
                                val key = keyForPage(selected, pager.currentPage)
                                ReadingViewport(key, key, pager.isScrollInProgress, false, false)
                            }
                        }.collectLatest { view ->
                            if (navigation != session || selected != chapter) return@collectLatest
                            // An appended chapter must not change progress under a stationary finger.
                            val head = if (view.bottom && view.end && view.tail != null &&
                                (view.tail shr 32).toInt() == book.chapters.lastIndex) view.tail
                                else view.head ?: return@collectLatest
                            val owner = (head shr 32).toInt()
                            if (owner !in timeline) return@collectLatest
                            val first = head.toInt()
                            if (owner != chapter) {
                                chapter = owner
                                restore = 0
                                drag = null
                                return@collectLatest
                            }
                            val last = if (view.tail != null && view.tail shr 32 == owner.toLong())
                                view.tail.toInt() else data.count - 1
                            page = first
                            if (view.moving || first != start) restore = 0
                            window.focus(owner, first, last)
                            val distance = speed.observe(first, android.os.SystemClock.elapsedRealtime(), lean)
                            if (!view.moving) persist()
                            if (timeline.keys.any { abs(it - owner) > 1 }) {
                                timeline.keys.filter { abs(it - owner) > 1 }.forEach { timeline.remove(it) }
                                dimensions.keys.removeAll { abs((it shr 32).toInt() - owner) > 1 }
                            }
                            window.retain(owner)
                            val next = owner + 1
                            val nearEnd = last >= data.count - distance
                            val allowReadAhead = !view.moving && !lowRam && current.online &&
                                (last < data.count - 1 || next < book.chapters.size) &&
                                !context.getSystemService(android.os.PowerManager::class.java).isPowerSaveMode &&
                                !context.getSystemService(android.net.ConnectivityManager::class.java).isActiveNetworkMetered
                            if (vertical && next < book.chapters.size && next !in timeline && !boundaryError &&
                                (view.end || (nearEnd && !view.moving && (allowReadAhead || !current.online)))) {
                                if (!view.end) delay(120)
                                try { timeline[next] = window.pages(next) }
                                catch (e: CancellationException) { throw e }
                                catch (_: Exception) { if (view.end) boundaryError = true }
                            }
                            if (allowReadAhead) {
                                delay(140)
                                window.plan(owner, last, data.count, distance)
                            }
                        }
                    }
                    val toggle = { chrome = !chrome }
                    val render: @Composable (Int, Int) -> Unit = { at, index ->
                        val identity = keyForPage(at, index)
                        var attempt by remember(identity) { mutableIntStateOf(0) }
                        var error by remember(identity) { mutableStateOf(false) }
                        var image by remember(identity) { mutableStateOf(window.cached(at, index)) }
                        var slow by remember(identity, attempt) { mutableStateOf(false) }
                        LaunchedEffect(identity, attempt) {
                            if (image != null) return@LaunchedEffect
                            error = false
                            val timer = launch { delay(4500); slow = true }
                            try {
                                val loaded = window.image(at, index)
                                image = loaded
                            }
                            catch (e: CancellationException) { throw e }
                            catch (_: Exception) { error = true }
                            finally { timer.cancel() }
                        }
                        val picture = image
                        if (picture != null && identity !in dimensions) SideEffect {
                            dimensions[identity] = (picture.width.toFloat() / picture.height).coerceIn(.04f, 8f)
                        }
                        if (picture == null) {
                            Box(Modifier.fillMaxWidth().aspectRatio(dimensions[identity] ?: .72f).background(Color(0xff17181c))
                                .clickable { if (error || slow) { window.retry(at, index); attempt++ } else toggle() },
                                contentAlignment = Alignment.Center) {
                                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                    if (!error) CircularProgressIndicator(Modifier.size(20.dp),
                                        color = Color.LightGray, strokeWidth = 2.dp)
                                    Spacer(Modifier.height(10.dp))
                                    val hint = when {
                                        error -> "加载失败 · 点按重试"
                                        slow -> "加载较慢 · 点按重试"
                                        else -> "正在加载"
                                    }
                                    Text("第 ${index + 1} 页  ·  $hint", color = Color.LightGray,
                                        style = MaterialTheme.typography.bodySmall)
                                }
                            }
                        } else if (vertical) {
                            if (at == initial && index == start && restore > 0) LaunchedEffect(picture) {
                                withFrameNanos { }
                                val info = list.layoutInfo.visibleItemsInfo.firstOrNull { it.index == start }
                                if (info != null && restore > 0 && !list.isScrollInProgress) {
                                    list.scrollToItem(start, restore.coerceAtMost((info.size - 1).coerceAtLeast(0)))
                                }
                                restore = 0
                            }
                            StripPage(picture, list, identity, toggle) { zoom = picture }
                        } else {
                            ZoomableAsyncImage(model = picture.file, contentDescription = "第 ${index + 1} 页",
                                modifier = Modifier.fillMaxSize(), onClick = { toggle() })
                        }
                    }
                    if (vertical) LazyColumn(Modifier.fillMaxSize(), state = list) {
                        val order = timeline.keys.sorted()
                        order.forEach { at ->
                            items(timeline.getValue(at).count, key = { keyForPage(at, it) }) { render(at, it) }
                        }
                        item(key = "end") {
                            val next = order.last() < book.chapters.lastIndex
                            val shortChapter = next && order.last() > chapter && !list.canScrollForward
                            Box(Modifier.fillMaxWidth().height(116.dp)
                                .clickable {
                                    if (shortChapter) navigate(order.last() + 1)
                                    else if (next) { boundaryError = false; reload++ }
                                    else chrome = true
                                }, contentAlignment = Alignment.Center) {
                                Text(when {
                                    !next -> "已读至末页"
                                    shortChapter -> "继续阅读下一话"
                                    boundaryError -> "下一话加载失败 · 点按重试"
                                    else -> "正在衔接下一话…"
                                }, color = Color.LightGray, style = MaterialTheme.typography.bodyMedium)
                            }
                        }
                    } else HorizontalPager(state = pager, reverseLayout = mode == 2,
                        modifier = Modifier.fillMaxSize()) { render(chapter, it) }

                    AnimatedVisibility(visible = chrome && zoom == null, enter = fadeIn(), exit = fadeOut(),
                        modifier = Modifier.align(Alignment.BottomCenter).navigationBarsPadding()
                            .windowInsetsPadding(WindowInsets.displayCutout.only(WindowInsetsSides.Horizontal))) {
                        Column(Modifier.padding(14.dp).widthIn(max = 520.dp).fillMaxWidth()
                            .clip(RoundedCornerShape(26.dp)).background(Color(0xf0232428)).padding(horizontal = 16.dp, vertical = 8.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text("${(drag?.roundToInt() ?: page) + 1} / ${data.count}", color = Color.White,
                                    modifier = Modifier.widthIn(min = 68.dp), style = MaterialTheme.typography.labelLarge)
                                Spacer(Modifier.width(8.dp))
                                val progress = drag ?: page.toFloat()
                                val end = max(1, data.count - 1).toFloat()
                                Box(Modifier.weight(1f), contentAlignment = Alignment.Center) {
                                    val fraction = (progress / end).coerceIn(0f, 1f)
                                    Canvas(Modifier.fillMaxWidth().height(40.dp)) {
                                        val radius = 9.dp.toPx()
                                        val left = radius
                                        val right = max(left, size.width - radius)
                                        val y = size.height / 2
                                        val x = left + fraction * (right - left)
                                        val a = androidx.compose.ui.geometry.Offset(left, y)
                                        val b = androidx.compose.ui.geometry.Offset(x, y)
                                        drawLine(Color.White.copy(alpha = .28f), a,
                                            androidx.compose.ui.geometry.Offset(right, y), 4.dp.toPx())
                                        drawLine(Color.White, a, b, 4.dp.toPx())
                                        drawCircle(Color.White, radius, b)
                                    }
                                    Slider(value = progress, onValueChange = { drag = it },
                                        modifier = Modifier.drawWithContent { /* drawn by the track above */ },
                                        enabled = data.count > 1, valueRange = 0f..end,
                                        onValueChangeFinished = {
                                            val target = drag?.roundToInt() ?: page
                                            scope.launch {
                                                if (vertical) list.scrollToItem(sectionStart + target) else pager.scrollToPage(target)
                                                page = target
                                                drag = null
                                            }
                                        })
                                }
                            }
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                val single = book.chapters.size == 1
                                val back = if (single) page > 0 else chapter > 0
                                val forward = if (single) page < data.count - 1 else chapter < book.chapters.lastIndex
                                fun move(delta: Int) {
                                    if (!single) navigate(chapter + delta)
                                    else scope.launch {
                                        val at = (page + delta).coerceIn(0, data.count - 1)
                                        if (vertical) list.scrollToItem(at) else pager.animateScrollToPage(at)
                                    }
                                }
                                TextButton(enabled = back, onClick = { move(-1) }) {
                                    Text(if (single) "上一页" else "上一话", color = if (back) Color.White else Color.Gray)
                                }
                                TextButton(onClick = {
                                    val next = (mode + 1) % 3
                                    scope.launch {
                                        if (next == 0) list.requestScrollToItem(sectionStart + page) else pager.requestScrollToPage(page)
                                        mode = next
                                        prefs.edit { putInt("layout", mode) }
                                    }
                                }) { Text(listOf("上下滚动", "向左翻页", "向右翻页")[mode], color = Color.White) }
                                TextButton(enabled = forward, onClick = { move(1) }) {
                                    Text(if (single) "下一页" else "下一话", color = if (forward) Color.White else Color.Gray)
                                }
                            }
                        }
                    }
                }
            }
            zoom?.let {
                ZoomableAsyncImage(model = it.file, contentDescription = current.title,
                    modifier = Modifier.fillMaxSize().background(Color.Black))
            }
            AnimatedVisibility(visible = chrome || zoom != null || failed, enter = fadeIn(), exit = fadeOut(),
                modifier = Modifier.align(Alignment.TopCenter).statusBarsPadding()
                    .windowInsetsPadding(WindowInsets.displayCutout.only(WindowInsetsSides.Horizontal))) {
                Row(Modifier.padding(14.dp).clip(RoundedCornerShape(24.dp)).background(Color(0xe0232428))
                    .padding(horizontal = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = close) { Text(if (zoom != null) "完成" else "返回", color = Color.White) }
                    Text(current.title.substringBeforeLast(".cbz").substringBeforeLast(".epub").trim(), Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis, color = Color.White)
                    IconButton(onClick = ::toggleRotationLock) {
                        Icon(
                            imageVector = if (rotationLocked) Icons.Rounded.ScreenLockRotation else Icons.Rounded.ScreenRotation,
                            contentDescription = if (rotationLocked) "解除旋转锁定" else "锁定当前方向",
                            tint = if (rotationLocked) Color(0xff75baff) else Color.White,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                    if (zoom == null && book.chapters.size > 1) {
                        TextButton(onClick = { directory = true }) { Text("目录", color = Color.White) }
                    } else if (zoom == null && mode == 0) Text("双击看图", color = Color.LightGray,
                        style = MaterialTheme.typography.labelSmall)
                }
            }
            if (directory) {
                Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = .45f))
                    .clickable { directory = false })
                Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().fillMaxHeight(.66f)
                    .clip(RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp))
                    .background(Color(0xff202124)).navigationBarsPadding().padding(16.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(book.title, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium,
                            maxLines = 1, overflow = TextOverflow.Ellipsis, color = Color.White)
                        TextButton(onClick = { directory = false }) { Text("完成", color = Color.White) }
                    }
                    LazyColumn(state = rememberLazyListState(max(0, chapter - 2))) {
                        items(book.chapters.size) { at ->
                            val selected = at == chapter
                            Text(book.chapters[at].title, Modifier.fillMaxWidth().clip(RoundedCornerShape(13.dp))
                                .background(if (selected) Color.White.copy(alpha = .12f) else Color.Transparent)
                                .clickable { directory = false; navigate(at) }
                                .padding(horizontal = 12.dp, vertical = 14.dp),
                                maxLines = 2, overflow = TextOverflow.Ellipsis,
                                color = if (selected) Color(0xff75baff) else Color.White)
                        }
                    }
                }
            }
        }
    }
}

// Keep page geometry independent of pixel lifetime. The list reports the viewport
// in physical pixels, so scrolling only changes composition at strip boundaries.
@Composable
private fun StripPage(
    page: ReadingImage, list: LazyListState, identity: Long, tap: () -> Unit, inspect: () -> Unit,
) {
    BoxWithConstraints(Modifier.fillMaxWidth().pointerInput(page) {
        detectTapGestures(onTap = { tap() }, onDoubleTap = { inspect() })
    }) {
        val width = constraints.maxWidth.coerceAtLeast(1)
        val height = ReaderGeometry.height(page.width, page.height, width)
        val density = LocalDensity.current
        val tile = ReaderGeometry.TILE
        val last = (height - 1) / tile
        val visible by remember(list, identity, height) {
            derivedStateOf {
                val layout = list.layoutInfo
                val item = layout.visibleItemsInfo.firstOrNull { it.key == identity }
                if (item == null) IntRange.EMPTY else {
                    val top = max(0, layout.viewportStartOffset - item.offset)
                    val bottom = min(height, layout.viewportEndOffset - item.offset)
                    max(0, top / tile - 1)..min(last, bottom / tile + 1)
                }
            }
        }
        val decoder = remember(page) { RegionReader(page) }
        DisposableEffect(decoder) {
            onDispose { pixels.dispatch(kotlin.coroutines.EmptyCoroutineContext, Runnable { decoder.close() }) }
        }
        Box(Modifier.fillMaxWidth().height(with(density) { height.toDp() })) {
            for (part in visible) key(part, width) {
                val y = part * tile
                val end = min(height, y + tile)
                var failed by remember { mutableStateOf(false) }
                val bitmap by produceState<androidx.compose.ui.graphics.ImageBitmap?>(null, decoder) {
                    try {
                        value = withContext(pixels) { decoder.read(y, end, height, width).asImageBitmap() }
                    } catch (e: CancellationException) { throw e }
                    catch (_: Exception) { failed = true }
                }
                val region = Modifier.offset { IntOffset(0, y) }.fillMaxWidth()
                    .height(with(density) { (end - y).toDp() })
                bitmap?.let { Image(it, "第 ${identity.toInt() + 1} 页", region, contentScale = ContentScale.FillBounds) }
                if (failed) Box(region.clickable(onClick = inspect), contentAlignment = Alignment.Center) {
                    Text("分块读取失败 · 查看单页", color = Color.White)
                }
            }
        }
    }
}

private class RegionReader(val page: ReadingImage) {
    private var decoder: BitmapRegionDecoder? = null
    private var closed = false

    fun read(y: Int, end: Int, height: Int, width: Int): android.graphics.Bitmap {
        check(!closed)
        val reader = decoder ?: (
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S) {
                BitmapRegionDecoder.newInstance(page.file.path)
            } else {
                @Suppress("DEPRECATION")
                BitmapRegionDecoder.newInstance(page.file.path, false)
            }
        ).also { decoder = it }
        val top = ReaderGeometry.sourceY(y, height, page.height)
        val bottom = max(top + 1, ReaderGeometry.sourceY(end, height, page.height))
        val bounds = Rect(0, top, page.width, bottom)
        val options = BitmapFactory.Options().apply {
            inSampleSize = ReaderGeometry.sample(page.width, bottom - top, width)
            inPreferredConfig = android.graphics.Bitmap.Config.RGB_565
        }
        return requireNotNull(reader.decodeRegion(bounds, options))
    }

    fun close() {
        closed = true
        decoder?.recycle()
        decoder = null
    }
}
