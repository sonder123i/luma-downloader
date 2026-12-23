import QtQuick

// Static color falloff on the action capsule. Focus changes opacity only.
Canvas {
    id: edge
    required property bool day
    onDayChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onPaint: {
        const ctx = getContext("2d")
        ctx.reset()
        ctx.clearRect(0, 0, width, height)
        const inset = 12
        const w = width - 2*inset, h = height - 2*inset
        if (w < h || h <= 0) return
        const r = h / 2
        ctx.beginPath()
        ctx.roundedRect(inset, inset, w, h, r, r)
        function glow(px, py, spread, rgb) {
            const x = inset + px, y = inset + py
            const g = ctx.createRadialGradient(x, y, 0, x, y, spread)
            function shade(a) { return Qt.rgba(rgb[0], rgb[1], rgb[2], a) }
            g.addColorStop(0, shade(1))
            g.addColorStop(0.55, shade(0.53))
            g.addColorStop(1, shade(0))
            ctx.strokeStyle = g
            for (let i = 9; i > 0; --i) {
                ctx.globalAlpha = (day ? 0.065 : 0.086) * (1 - i/12)
                ctx.lineWidth = i * 2.4
                ctx.stroke()
            }
            ctx.globalAlpha = day ? 0.76 : 0.94
            ctx.lineWidth = 1.5
            ctx.stroke()
        }
        glow(w * 0.25, h, 24, [0.04, 0.81, 0.59])
        glow(w * 0.51, h, 23, [0.49, 0.90, 0.22])
        glow(w * 0.74, h, 19, [1, 0.79, 0.14])
        glow(w - 3, h * 0.75, 19, [1, 0.26, 0.39])
        glow(w - 3, h * 0.26, 20, [0.32, 0.53, 1])
    }
}
