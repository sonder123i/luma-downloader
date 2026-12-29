package app.link.mobile

import kotlin.math.PI
import kotlin.math.exp

/** Seconds and normalized dock coordinates. No frame-count dependent easing. */
internal class DockLightMotion {
    var phase = 0f
    var breath = 0f
    var resolved = false
    var bloom = 0f
    var load = 0f
    var edit = 0f
    var x = .5f
    var press = 0f
    private var velocity = 0f
    private var pulseAge = 1f

    fun step(dt: Float, touch: Float?, busy: Boolean, editing: Boolean, ready: Boolean) {
        val ease = 1f - exp(-dt * 7f)
        load += ((if (busy) 1f else 0f) - load) * ease
        edit += ((if (editing) 1f else 0f) - edit) * ease
        // The crest uses 1.5x the main frequency, so its full period is two turns.
        phase = (phase + dt * TURN * (.1f + load * (1f / 3f - .1f))) % (2f * TURN)
        breath = (breath + dt * TURN * (1f / 7.6f + load * (1f / 1.8f - 1f / 7.6f))) % TURN
        val target = touch ?: x
        // Closed form of a critically damped spring. Retain momentum on direction changes.
        val delta = x - target
        val impulse = velocity + 28f * delta
        val decay = exp(-28f * dt)
        x = (target + (delta + impulse * dt) * decay).coerceIn(0f, 1f)
        velocity = (velocity - 28f * impulse * dt) * decay
        press += if (touch != null) (1f - press) * (1f - decay) else -press * ease
        if (ready && !resolved) pulseAge = 0f
        if (!ready) pulseAge = 1f
        resolved = ready
        pulseAge = (pulseAge + dt / .62f).coerceAtMost(1f)
        bloom = 6.75f * pulseAge * (1f - pulseAge) * (1f - pulseAge)
    }

    private companion object { const val TURN = (2 * PI).toFloat() }
}
