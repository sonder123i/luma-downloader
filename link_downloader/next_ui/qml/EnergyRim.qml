import QtQuick

// Decorative overlay. The underlying control owns text, focus and accessibility.
Item {
    id: rim
    required property bool busy
    property bool day: false
    property bool safe: false
    property bool balanced: false
    property bool reduceMotion: false
    property bool foreground: Window.active
    property real corner: height / 2
    property int period: 1800
    property color base: day ? "#2563EB" : "#6E93E8"
    property color light: day ? "#3B82F6" : "#8FB4FF"
    property color crossing: day ? "#60A5FA" : "#A9C6FF"
    readonly property bool drawLight: busy && visible && foreground && !safe && !reduceMotion
                                      && width > 10 && height > 10

    // Unload the drawing surface completely outside the active state.
    Loader {
        anchors.fill: parent
        anchors.margins: -14
        active: rim.drawLight
        sourceComponent: Canvas {
            id: paint
            property real phase: 0.12
            property double startTime: Date.now()
            property real radius: rim.corner
            property color blue: rim.base
            property color cyan: rim.light
            property color violet: rim.crossing
            onRadiusChanged: requestPaint()
            onBlueChanged: requestPaint()
            onCyanChanged: requestPaint()
            onVioletChanged: requestPaint()
            property bool simple: rim.balanced
            onSimpleChanged: requestPaint()
            Timer {
                interval: 33
                repeat: true
                running: rim.drawLight && !rim.balanced
                onTriggered: {
                    paint.phase = (0.12 + (Date.now() - paint.startTime) / Math.max(600, rim.period)) % 1
                    paint.requestPaint()
                }
            }
            onPaint: {
                const c = getContext("2d")
                c.clearRect(0, 0, width, height)
                const pad = 14, w = width - 28, h = height - 28
                if (w <= 0 || h <= 0) return
                const r = Math.max(0, Math.min(radius, w/2, h/2))
                const dx = w - 2*r, dy = h - 2*r, q = Math.PI*r/2
                const length = 2*(dx + dy) + 4*q
                // Distance along the perimeter, starting at the top left tangent.
                function spot(f) {
                    let d = ((f % 1 + 1) % 1)*length
                    const half = d >= length/2
                    if (half) d -= length/2
                    let x, y
                    if (d < dx) { x = r+d; y = 0 }
                    else if (d < dx+q) {
                        const a = (d-dx)/r
                        x = w-r+r*Math.sin(a); y = r-r*Math.cos(a)
                    } else if (d < dx+q+dy) { x = w; y = r+d-dx-q }
                    else {
                        const a = (d-dx-q-dy)/Math.max(r,0.001)
                        x = w-r+r*Math.cos(a); y = h-r+r*Math.sin(a)
                    }
                    return [pad+(half ? w-x : x), pad+(half ? h-y : y)]
                }
                c.beginPath()
                c.roundedRect(pad, pad, w, h, r, r)
                function ink(col, a) { return Qt.rgba(col.r, col.g, col.b, a) }
                function beam(f, size, color, alpha, weight) {
                    const p = spot(f)
                    const g = c.createRadialGradient(p[0],p[1],0,p[0],p[1],size)
                    g.addColorStop(0, ink(color, alpha))
                    g.addColorStop(0.4, ink(color, 0.55*alpha))
                    g.addColorStop(1, ink(color, 0))
                    c.strokeStyle = g
                    c.lineWidth = weight
                    c.stroke()
                }
                const s = Math.min(w*0.41, h*1.24)
                const gain = rim.day ? 0.65 : 1
                if (!rim.balanced) {
                    for (let i = 1; i <= 10; ++i)
                        beam(phase-0.05, s*1.1, blue, gain*0.07, 2.4*i)
                    beam(phase-0.12, s, violet, gain*0.42, 2)
                }
                beam(phase-0.04, s, blue, 0.95, 2)
                beam(phase, s*0.53, cyan, 0.96, 1.6)
                beam(phase-0.055, s*0.29, violet, 0.94, 1.6)
            }
        }
    }
}
