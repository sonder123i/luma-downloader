package app.link.mobile

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInWindow
import androidx.compose.ui.unit.dp
import app.link.mobile.ui.components.rememberLumaReducedMotion

// Keep only window geometry, never a screenshot of the user's preview or private link.
internal class HomeHandoff {
    var source = Rect.Zero
    var queue = Rect.Zero
    var origin = Offset.Zero
    var from = Rect.Zero
    var to = Offset.Zero
    var armed = false
}

@Composable
internal fun HomeQueueFlight(
    route: HomeHandoff, submitted: Boolean, tab: PreviewTab, visible: Boolean, dark: Boolean,
) {
    val reduced = rememberLumaReducedMotion()
    val progress = remember { Animatable(1f) }
    val onRoute = tab == PreviewTab.Home || tab == PreviewTab.Queue
    LaunchedEffect(submitted, visible, reduced, onRoute) {
        progress.snapTo(1f)
        if (!submitted) {
            // Navigation events can arrive one composition before the service receipt.
            if (!onRoute) route.armed = false
            return@LaunchedEffect
        }
        val launch = route.armed && visible && !reduced && onRoute
        route.armed = false
        if (!launch || route.queue.isEmpty || route.source.isEmpty) return@LaunchedEffect
        route.from = route.source
        route.to = route.queue.center
        progress.snapTo(0f)
        // Let the destination complete its first layout before advancing the flight clock.
        androidx.compose.runtime.withFrameNanos { }
        progress.animateTo(1f, tween(460, easing = LinearEasing))
    }
    if (reduced || !visible) return
    val halo = remember { Brush.radialGradient(listOf(Color(0xAA4CBBFF), Color(0x557B61FF), Color.Transparent),
        center = Offset.Zero, radius = 1f) }
    Canvas(Modifier.fillMaxSize().onGloballyPositioned { route.origin = it.positionInWindow() }) {
        val t = progress.value
        if (t >= 1f) return@Canvas
        val from = route.from.center - route.origin
        val to = route.to - route.origin
        val travel = t * t * (3f - 2f * t)
        val center = Offset(from.x + (to.x - from.x) * travel,
            from.y + (to.y - from.y) * travel - 38.dp.toPx() * 4f * t * (1f - t))
        val shrink = (1f - t) * (1f - t)
        val width = 20.dp.toPx() + (route.from.width * .85f - 20.dp.toPx()) * shrink
        val height = 20.dp.toPx() + 38.dp.toPx() * shrink
        val alpha = minOf(1f, t * 8f, (1f - t) * 4f)
        val corner = CornerRadius(height / 2f)
        val start = center - Offset(width / 2f, height / 2f)
        translate(center.x, center.y) {
            scale(width * .75f, height * .98f, Offset.Zero) { drawCircle(halo, 1f, Offset.Zero, alpha) }
        }
        drawRoundRect(if (dark) Color.White else Color.Black, start, Size(width, height), corner, alpha = alpha * .84f)
        val r = 8.dp.toPx() * (1f - .4f * t)
        val ink = (if (dark) Color.Black else Color.White).copy(alpha = alpha)
        val stroke = 2.dp.toPx()
        val tip = center + Offset(0f, r)
        drawLine(ink, center - Offset(0f, r), tip, stroke, StrokeCap.Round)
        drawLine(ink, center - Offset(.8f * r, -.2f * r), tip, stroke, StrokeCap.Round)
        drawLine(ink, center + Offset(.8f * r, .2f * r), tip, stroke, StrokeCap.Round)
    }
}
