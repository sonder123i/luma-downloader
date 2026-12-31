package app.link.mobile.ui.comic

import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.text.TextUtils
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.*
import androidx.compose.foundation.layout.*
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.core.view.isEmpty
import androidx.core.view.isNotEmpty
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.viewinterop.AndroidView
import app.link.mobile.ComicController
import app.link.mobile.ComicDiscoverItem
import app.link.mobile.ComicUiState
import app.link.mobile.ui.components.cachedComicThumb
import app.link.mobile.ui.components.comicThumb
import app.link.mobile.ui.theme.LumaTheme
import kotlinx.coroutines.*
import kotlin.math.roundToInt

/** Recycle fixed-size views during flings. Keep network and decode off the scrolling path. */
@Composable
internal fun CompactFeed(st: ComicUiState, controller: ComicController, columns: Int, rows: Boolean) {
    val p = LumaTheme.palette
    val latest by rememberUpdatedState(st)
    val positionKey = st.activeSourceId + "_" + st.browseMode
    key(st.feedQuery, columns, p.isDark) {
        val scope = rememberCoroutineScope()
        val feedAdapter = remember {
            FeedAdapter(scope, rows, p.textPrimary.toArgb(), p.textSecondary.toArgb(),
                p.surface.toArgb(), p.accent.toArgb())
        }
        Column(Modifier.fillMaxSize()) {
            // AndroidView can draw a partially recycled row over the fixed filter bar.
            AndroidView(modifier = Modifier.fillMaxWidth().weight(1f).clipToBounds(), factory = { ctx ->
                GridView(ctx).apply {
                    numColumns = columns
                    horizontalSpacing = ctx.dp(8)
                    verticalSpacing = ctx.dp(10)
                    isVerticalScrollBarEnabled = false
                    clipChildren = true
                    clipToPadding = true
                    setPadding(0, ctx.dp(2), 0, ctx.dp(18))
                    val pos = controller.savedGridPosition(positionKey)
                    feedAdapter.submit(st.discoverItems)
                    this.adapter = feedAdapter
                    setRecyclerListener { feedAdapter.recycle(it) }
                    var restoring = pos[0] in feedAdapter.items.indices && (pos[0] > 0 || pos[1] > 0)
                    setOnItemClickListener { _, _, index, _ ->
                        feedAdapter.items.getOrNull(index)?.let(controller::openDiscoverItem)
                    }
                    setOnScrollListener(object : AbsListView.OnScrollListener {
                        private var idle = true
                        private fun next(view: AbsListView) {
                            val state = latest
                            if (!restoring && idle && state.feedMore && !state.feedFailed && !state.discoverBusy &&
                                !state.busy && view.lastVisiblePosition >= feedAdapter.count - 4) {
                                view.post {
                                    val now = controller.state.value
                                    if (isAttachedToWindow && idle && state.feedQuery == now.feedQuery &&
                                        state.discoverItems === now.discoverItems && view.lastVisiblePosition >= feedAdapter.count - 4 &&
                                        !now.feedFailed && !now.discoverBusy) controller.loadDiscover(append = true)
                                }
                            }
                        }
                        override fun onScrollStateChanged(view: AbsListView, state: Int) {
                            if (state == AbsListView.OnScrollListener.SCROLL_STATE_TOUCH_SCROLL) restoring = false
                            idle = state == AbsListView.OnScrollListener.SCROLL_STATE_IDLE
                            if (idle && view.isNotEmpty()) {
                                controller.saveGridPosition(positionKey, view.firstVisiblePosition,
                                    (view.paddingTop - view.getChildAt(0).top).coerceAtLeast(0))
                                next(view)
                            }
                        }
                        override fun onScroll(view: AbsListView, first: Int, count: Int, total: Int) {
                            if (count > 0 && total > 0) next(view)
                        }
                    })
                    // GridView in touch mode can pass -1 to fillSpecific even when
                    // setSelectionFromTop is posted after layout. Scroll measured rows
                    // instead, with bounded work per frame and no synthetic selection.
                    if (restoring) postOnAnimation(object : Runnable {
                        private var previous = Int.MIN_VALUE
                        override fun run() {
                            if (!restoring || !isAttachedToWindow || isEmpty() ||
                                pos[0] !in feedAdapter.items.indices || firstVisiblePosition < 0) {
                                restoring = false
                                return
                            }
                            val rowHeight = getChildAt(0).height + verticalSpacing
                            val step = height - paddingTop - paddingBottom - 1
                            if (rowHeight <= 0 || step <= 0) {
                                restoring = false
                                return
                            }
                            val target = pos[0] / columns * rowHeight + pos[1].coerceAtMost(rowHeight - 1)
                            repeat(3) {
                                val first = getChildAt(0) ?: return@repeat
                                val current = firstVisiblePosition / columns * rowHeight + paddingTop - first.top
                                val delta = target - current
                                if (current == previous || delta == 0 || !canScrollList(if (delta > 0) 1 else -1)) {
                                    restoring = false
                                    return
                                }
                                previous = current
                                scrollListBy(delta.coerceIn(-step, step))
                            }
                            postOnAnimation(this)
                        }
                    })
                }
            }, update = { feedAdapter.submit(st.discoverItems) })
            if (st.feedFailed && st.feedMore) TextButton(onClick = { controller.loadDiscover(append = true) }) {
                Text("加载失败 · 点按重试", color = p.accent)
            }
        }
    }
}

private fun Context.dp(value: Int) = (resources.displayMetrics.density * value).roundToInt()

private class FeedAdapter(
    val scope: CoroutineScope, val rows: Boolean, val ink: Int, val muted: Int,
    val surface: Int, val accent: Int,
) : BaseAdapter() {
    var items = emptyList<ComicDiscoverItem>()
        private set
    fun submit(next: List<ComicDiscoverItem>) {
        if (items === next) return
        items = next
        notifyDataSetChanged()
    }
    override fun getCount() = items.size
    override fun getItem(position: Int) = items.getOrNull(position)
    override fun getItemId(position: Int) = position.toLong()
    fun recycle(view: View) { (view as? Cell)?.release() }
    override fun getView(position: Int, convertView: View?, parent: ViewGroup): View {
        val cell = convertView as? Cell ?: Cell(parent.context)
        val item = getItem(position)
        if (item == null) {
            cell.release()
            cell.visibility = View.INVISIBLE
        } else {
            cell.visibility = View.VISIBLE
            cell.bind(item)
        }
        return cell
    }

    private inner class Cell(ctx: Context) : FrameLayout(ctx) {
        private val photo = ImageView(ctx).apply {
            scaleType = ImageView.ScaleType.CENTER_CROP
            background = GradientDrawable().apply { setColor(surface); cornerRadius = ctx.dp(11).toFloat() }
            clipToOutline = true
        }
        private fun label(size: Float, tint: Int, lines: Int = 1) = TextView(context).apply {
            textSize = size
            setTextColor(tint)
            maxLines = lines
            ellipsize = TextUtils.TruncateAt.END
            includeFontPadding = false
        }
        private val title = label(if (rows) 16f else 13f, if (rows) ink else Color.WHITE, 2)
        private val retry = label(12f, muted, 2).apply {
            text = "重试封面"
            gravity = Gravity.CENTER
            visibility = GONE
        }
        private val number = if (rows) label(19f, ink, 2) else null
        private val chapter = if (rows) label(14f, accent) else null
        private val subtitle = if (rows) label(13f, muted) else null
        private val info = if (rows) LinearLayout(ctx) else null
        private var current: String? = null
        private var task: Job? = null

        init {
            layoutParams = AbsListView.LayoutParams(-1, -2)
            title.setTypeface(Typeface.DEFAULT, Typeface.BOLD)
            if (rows) {
                addView(number, LayoutParams(ctx.dp(44), -2, Gravity.CENTER_VERTICAL))
                number?.gravity = Gravity.CENTER
                addView(photo, LayoutParams(ctx.dp(68), ctx.dp(94), Gravity.CENTER_VERTICAL))
                addView(retry, LayoutParams(ctx.dp(68), ctx.dp(48), Gravity.CENTER_VERTICAL))
                info!!.orientation = LinearLayout.VERTICAL
                info.addView(title)
                info.addView(chapter)
                info.addView(subtitle)
                chapter?.setPadding(0, ctx.dp(4), 0, 0)
                subtitle?.setPadding(0, ctx.dp(4), 0, 0)
                addView(info, LayoutParams(-1, -2, Gravity.CENTER_VERTICAL))
            } else {
                addView(photo, LayoutParams(-1, -1))
                addView(retry, LayoutParams(-1, ctx.dp(48), Gravity.CENTER))
                title.background = GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                    intArrayOf(Color.TRANSPARENT, 0xe6000000.toInt()))
                title.setPadding(ctx.dp(7), ctx.dp(18), ctx.dp(7), ctx.dp(7))
                addView(title, LayoutParams(-1, -2, Gravity.BOTTOM))
                background = GradientDrawable().apply { setColor(surface); cornerRadius = ctx.dp(11).toFloat() }
                clipToOutline = true
            }
        }

        override fun onMeasure(w: Int, h: Int) {
            val height = if (rows) context.dp(102) else (MeasureSpec.getSize(w) / .72f).roundToInt()
            super.onMeasure(w, MeasureSpec.makeMeasureSpec(height, MeasureSpec.EXACTLY))
        }

        fun release() {
            task?.cancel()
            current = null
            retry.visibility = GONE
            retry.setOnClickListener(null)
            photo.setImageDrawable(null)
        }

        fun bind(item: ComicDiscoverItem) {
            title.text = item.title
            if (rows) {
                val margin = if (item.rank > 0) context.dp(52) else 0
                (photo.layoutParams as LayoutParams).leftMargin = margin
                (retry.layoutParams as LayoutParams).leftMargin = margin
                (info!!.layoutParams as LayoutParams).leftMargin = margin + context.dp(80)
                number!!.text = if (item.rank > 0) item.rank.toString() else ""
                number.setTextColor(if (item.rank in 1..3) accent else ink)
                val trend = when {
                    item.rankChange > 0 -> "↑ ${item.rankChange}"
                    item.rankChange < 0 -> "↓ ${-item.rankChange}"
                    else -> ""
                }
                chapter!!.text = item.chapter
                chapter.visibility = if (item.chapter.isBlank()) GONE else VISIBLE
                subtitle!!.text = listOf(trend, item.date, item.author).filter { it.isNotBlank() }.joinToString(" · ")
            }
            val url = item.coverUrl.orEmpty()
            val key = "${item.sourceId}:$url"
            if (current == key) return
            release()
            current = key
            val cached = cachedComicThumb(url, item.sourceId)
            photo.setImageBitmap(cached)
            if (cached == null && url.isNotBlank()) task = scope.launch {
                delay(120)
                val bitmap = comicThumb(context, url, item.sourceId)
                if (current != key) return@launch
                photo.setImageBitmap(bitmap)
                if (bitmap == null) {
                    retry.visibility = VISIBLE
                    retry.setOnClickListener {
                        current = null
                        bind(item)
                    }
                }
            }
        }
    }
}
