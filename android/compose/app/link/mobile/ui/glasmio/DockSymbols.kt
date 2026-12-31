package app.link.mobile

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.*
import androidx.compose.ui.graphics.*
import androidx.compose.ui.graphics.drawscope.*
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.rememberVectorPainter
import androidx.compose.ui.input.pointer.*
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInWindow
import androidx.compose.ui.unit.dp
import app.link.mobile.ui.components.rememberLumaReducedMotion
import io.github.neoruaa.glasmio.icons.*
import io.github.neoruaa.glasmio.ui.*
import io.github.neoruaa.glasmio.glass.render.Backdrop
import io.github.neoruaa.glasmio.core.LocalGlassColors
import kotlin.math.*
import kotlinx.coroutines.*

private class SpringAxis {
    var x = 0f
    var v = 0f
    fun step(dt: Float, target: Float, w: Float, damping: Float): Boolean {
        val d = x - target
        val b = w * damping
        val k = sqrt(w*w - b*b)
        val e = exp(-b*dt)
        val h = sin(k*dt)/k
        val c = cos(k*dt)
        x = target + e * (d*c + (v+b*d)*h)
        v = e * (v*c - (w*w*d+b*v)*h)
        if (abs(x-target) > .002f || abs(v) > .03f) return true
        x = target
        v = 0f
        return false
    }
}

private class TabMotion(val key: DockAction) {
    var icon by mutableStateOf(Rect.Zero)
    var hit = Rect.Zero
    val press = SpringAxis()
    val bounce = SpringAxis()
    val lag = SpringAxis()
    var tick by mutableIntStateOf(0)
    var held = false
    var angle = 0f
    private var job: Job? = null

    fun run(scope: CoroutineScope, click: Boolean = false) {
        if (click) {
            held = false
            if (key == DockAction.Settings) {
                if (angle - bounce.x < 30f) angle += 45f
            } else bounce.v = min(37f, bounce.v + 33f)
        }
        if (job?.isActive == true) return
        job = scope.launch {
            var last = withFrameNanos { it }
            do {
                val now = withFrameNanos { it }
                val dt = ((now-last)*1e-9f).coerceAtMost(.06f)
                last = now
                val down = press.step(dt, if (held) 1f else 0f, 34f, .82f)
                val moving = if (key == DockAction.Settings) bounce.step(dt, angle, 16f, .79f)
                    else bounce.step(dt, 0f, 18f, .65f)
                val tail = key != DockAction.Settings && lag.step(dt, bounce.x, 23f, .85f)
                tick++
            } while (down || moving || tail)
        }
    }
}

private val emptySymbol = ImageVector.Builder("DockSlot",24.dp,24.dp,24f,24f).build()
private val slotResolver = GlasmioIconResolver { emptySymbol }

@Composable
internal fun AnimatedGlassDock(
    items: List<GlasmioTabItem<DockAction>>, selected: DockAction, progress: State<Float>,
    backdrop: Backdrop, onSelect: (DockAction) -> Unit, onRepeat: (DockAction) -> Unit,
    onExpand: () -> Unit, onBounds: (DockAction, Rect) -> Unit,
) {
    val scope = rememberCoroutineScope()
    val reduced = rememberLumaReducedMotion()
    val tabs = remember(items) { items.associate { it.key to TabMotion(it.key) } }
    val resolver = LocalGlasmioIconResolver.current
    val colors = LocalGlassColors.current
    var origin by remember { mutableStateOf(Offset.Zero) }
    Box(Modifier.fillMaxWidth().onGloballyPositioned { origin = it.positionInWindow() }
        .pointerInput(tabs, reduced) {
            if (reduced) return@pointerInput
            awaitPointerEventScope {
                var held: TabMotion? = null
                try {
                    while (true) {
                        val event = awaitPointerEvent(PointerEventPass.Initial)
                        val finger = event.changes.firstOrNull { it.pressed }
                        val next = finger?.let { f -> tabs.values.firstOrNull { it.hit.contains(f.position + origin) } }
                        if (held !== next) {
                            held?.let { it.held = false; it.run(scope) }
                            held = next
                            next?.let { it.held = true; it.run(scope) }
                        }
                    }
                } finally { held?.let { it.held = false; it.run(scope) } }
            }
        }) {
        CompositionLocalProvider(LocalGlasmioIconResolver provides slotResolver) {
            GlasmioNavigationBar(
                items = items, selectedKey = selected, compactProgress = progress,
                compactSize = CompactBottomControlSize, backdrop = backdrop, modifier = Modifier.fillMaxWidth(),
                onExpand = onExpand,
                onSelected = { if (!reduced) tabs.getValue(it).run(scope,true); onSelect(it) },
                onReselect = { if (!reduced) tabs.getValue(it).run(scope,true); onRepeat(it) },
                onItemBoundsChanged = { key, rect -> tabs.getValue(key).hit = rect; onBounds(key,rect) },
                onItemIconBoundsChanged = { key, rect -> tabs.getValue(key).icon = rect },
            )
        }
        items.forEach { item ->
            val tab = tabs.getValue(item.key)
            val painter = rememberVectorPainter(requireNotNull(resolver.resolve(item.symbol.systemName)))
            val tint = ColorFilter.tint(if (item.key == selected) colors.accent else colors.content)
            Canvas(Modifier.matchParentSize()) {
                if (tab.icon.isEmpty || tab.tick < 0) return@Canvas
                val box = tab.icon
                val side = box.width.coerceAtMost(box.height)
                val pos = box.center - origin
                val a = tab.bounce.x
                val lag = tab.lag.x
                val p = tab.press.x
                fun glyph() = with(painter) { draw(Size(side,side), colorFilter = tint) }
                translate(pos.x-side/2, pos.y-side/2 + p * 1.dp.toPx()) {
                    val mid = Offset(side/2,side/2)
                    scale(1f-p*.065f,1f-p*.095f,mid) {
                        when (item.key) {
                            DockAction.Settings -> rotate(a,mid) { glyph() }
                            DockAction.Queue -> {
                                val split = side * .715f
                                translate(top = (a*2.8f-lag*1.6f).dp.toPx()) {
                                    clipRect(0f,0f,side,split) { glyph() }
                                }
                                translate(top = lag.dp.toPx()) {
                                    clipRect(0f,split,side,side) { glyph() }
                                }
                            }
                            DockAction.Comics -> {
                                scale(1f-lag*.08f,1f,mid) { clipRect(0f,0f,mid.x,side) { glyph() } }
                                scale(1f-a*.36f,1f+a*.05f,mid) { clipRect(mid.x,0f,side,side) { glyph() } }
                            }
                            DockAction.Library, DockAction.Files -> rotate(a*5.5f,Offset(side*.2f,side*.8f)) {
                                translate(top = -a * 1.5.dp.toPx()) { glyph() }
                            }
                            else -> translate(top = -a*2.5.dp.toPx()) {
                                scale(1f+a*.03f,1f+a*.055f,mid) { glyph() }
                            }
                        }
                    }
                }
            }
        }
    }
}
