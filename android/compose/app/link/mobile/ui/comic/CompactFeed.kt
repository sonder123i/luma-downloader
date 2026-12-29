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
                    // Give GridView a populated adapter before selection. Restoring during
                    // its first layout can leave OEM GridView.fillSpecific at INVALID_POSITION.
                    this.adapter = feedAdapter
                    if (pos[0] > 0 || pos[1] > 0) post {
                        if (isAttachedToWindow && pos[0] in feedAdapter.items.indices)
                            setSelectionFromTop(pos[0], -pos[1])
                    }
                    setOnItemClickListener { _, _, index, _ ->
                        feedAdapter.items.getOrNull(index)?.let(controller::openDiscoverItem)
                    }
                    setOnScrollListener(object : AbsListView.OnScrollListener {
                        private var idle = true
                        private fun next(view: AbsListView) {
                            val state = latest
                            if (idle && state.feedMore && !state.feedFailed && !state.discoverBusy &&
                                !state.busy && view.lastVisiblePosition >= feedAdapter.count - 4) {
                                view.post {
                                    if (isAttachedToWindow && idle && latest.feedQuery == controller.state.value.feedQuery &&
                                        !latest.feedFailed && !latest.discoverBusy) controller.loadDiscover(append = true)
                                }
                            }
                        }
                        override fun onScrollStateChanged(view: AbsListView, state: Int) {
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
    override fun getItem(position: Int) = items[position]
    override fun getItemId(position: Int) = position.toLong()
    override fun getView(position: Int, convertView: View?, parent: ViewGroup): View =
        (convertView as? Cell ?: Cell(parent.context)).apply { bind(items[position]) }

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
                info!!.orientation = LinearLayout.VERTICAL
                info.addView(title)
                info.addView(chapter)
                info.addView(subtitle)
                chapter?.setPadding(0, ctx.dp(4), 0, 0)
                subtitle?.setPadding(0, ctx.dp(4), 0, 0)
                addView(info, LayoutParams(-1, -2, Gravity.CENTER_VERTICAL))
            } else {
                addView(photo, LayoutParams(-1, -1))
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

        fun bind(item: ComicDiscoverItem) {
            title.text = item.title
            if (rows) {
                val margin = if (item.rank > 0) context.dp(52) else 0
                (photo.layoutParams as LayoutParams).leftMargin = margin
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
            if (current == url) return
            current = url
            task?.cancel()
            val cached = cachedComicThumb(url)
            photo.setImageBitmap(cached)
            if (cached == null && url.isNotBlank()) task = scope.launch {
                delay(120)
                val bitmap = comicThumb(context, url)
                if (current == url) photo.setImageBitmap(bitmap)
            }
        }
    }
}
