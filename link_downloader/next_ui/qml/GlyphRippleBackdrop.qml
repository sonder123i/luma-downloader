import QtQuick

// Luma V4 Goldilocks optical glyph ripple backdrop (whisper-subtle, 0fps idle sleep).
// Automatically degrades to zero overhead on `tokens.isSafe` or when disabled.
Item {
    id: backdrop
    required property var tokens
    property bool activeScene: true
    property real pointerX: -9999
    property real pointerY: -9999
    property bool pointerInside: false
    property real rippleX: width * 0.5
    property real rippleY: height * 0.55
    property real rippleAge: 99.0
    property bool awake: false

    readonly property bool enabledOptical: activeScene && tokens.glyphBackdropEnabled && !tokens.isSafe && !tokens.isContrast
    visible: enabledOptical
    enabled: false

    function triggerRipple(x, y) {
        if (!enabledOptical) return
        rippleX = x
        rippleY = y
        rippleAge = 0.0
        awake = true
        frameTimer.start()
        glyphCanvas.requestPaint()
    }

    function wake() {
        if (!enabledOptical) return
        awake = true
        sleepTimer.restart()
        if (!frameTimer.running) frameTimer.start()
        glyphCanvas.requestPaint()
    }

    Timer {
        id: sleepTimer
        interval: 2600
        onTriggered: {
            if (backdrop.rippleAge > 2.6) {
                backdrop.awake = false
                frameTimer.stop()
            }
        }
    }

    Timer {
        id: frameTimer
        interval: 33
        repeat: true
        running: false
        onTriggered: {
            if (!backdrop.enabledOptical) {
                frameTimer.stop()
                return
            }
            if (backdrop.rippleAge <= 2.6) backdrop.rippleAge += 0.033
            glyphCanvas.requestPaint()
            if (!backdrop.awake && backdrop.rippleAge > 2.6) frameTimer.stop()
        }
    }

    Canvas {
        id: glyphCanvas
        anchors.fill: parent
        renderTarget: Canvas.FramebufferObject
        renderStrategy: Canvas.Cooperative

        readonly property string glyphs: "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
        readonly property int cellW: 7
        readonly property int cellH: 15

        onPaint: {
            var ctx = getContext("2d")
            var w = width
            var h = height
            ctx.clearRect(0, 0, w, h)
            if (w <= 0 || h <= 0) return

            var dark = !backdrop.tokens.isDay
            var idleCap = dark ? 0.155 : 0.137
            var maxAlpha = dark ? 0.50 : 0.36
            var baseRgb = dark ? [146, 148, 156] : [74, 90, 118]
            var waveRgb = dark ? [214, 218, 228] : [37, 99, 235]

            ctx.font = "10px Consolas, monospace"
            ctx.textBaseline = "top"

            var cols = Math.ceil(w / cellW)
            var rows = Math.ceil(h / cellH)
            var cx = w * 0.5
            var cy = h * 0.45
            var maxR = Math.sqrt(cx * cx + cy * cy)
            var rAge = backdrop.rippleAge

            for (var r = 0; r < rows; r++) {
                var y = r * cellH
                var yn = y / h
                var topFeather = Math.max(0, Math.min(1, (yn - 0.02) / 0.16))
                if (topFeather <= 0.02) continue

                for (var c = 0; c < cols; c++) {
                    var x = c * cellW
                    var hash = Math.abs(Math.sin(c * 12.9898 + r * 78.233) * 43758.5453)
                    var frac = hash - Math.floor(hash)
                    var patch = 0.3 + 0.7 * frac

                    var dCenter = Math.sqrt((x - cx) * (x - cx) * 0.72 + (y - cy) * (y - cy) * 1.2) / maxR
                    var centerFade = 0.35 + 0.65 * Math.max(0, Math.min(1, (dCenter - 0.10) / 0.30))
                    var idleA = idleCap * patch * topFeather * centerFade

                    var waveE = 0.0
                    var warp = (frac - 0.5) * 44.0
                    if (backdrop.pointerInside) {
                        var pd = Math.sqrt((x - backdrop.pointerX) * (x - backdrop.pointerX) + (y - backdrop.pointerY) * (y - backdrop.pointerY)) + warp * 0.35
                        if (pd < 250) {
                            var fall = 1.0 - pd / 250.0
                            waveE += fall * fall * 0.48
                        }
                    }
                    if (rAge < 2.6) {
                        var dist = Math.sqrt((x - backdrop.rippleX) * (x - backdrop.rippleX) + (y - backdrop.rippleY) * (y - backdrop.rippleY)) + warp
                        var ringR = rAge * 280.0
                        var halfW = 96.0 + rAge * 46.0
                        var d = Math.abs(dist - ringR)
                        if (d < halfW) {
                            var env = Math.pow(Math.max(0, 1.0 - rAge / 2.6), 1.45)
                            var soft = 1.0 - d / halfW
                            waveE += soft * soft * env * 0.58 * (0.48 + 0.52 * patch)
                        }
                    }

                    var alpha = Math.min(maxAlpha, idleA + waveE * 0.64)
                    if (alpha < 0.018) continue

                    var mix = Math.min(1.0, waveE * 2.2)
                    var cr = Math.round(baseRgb[0] + (waveRgb[0] - baseRgb[0]) * mix)
                    var cg = Math.round(baseRgb[1] + (waveRgb[1] - baseRgb[1]) * mix)
                    var cb = Math.round(baseRgb[2] + (waveRgb[2] - baseRgb[2]) * mix)
                    ctx.fillStyle = "rgba(" + cr + "," + cg + "," + cb + "," + alpha.toFixed(3) + ")"
                    ctx.fillText(glyphs.charAt(Math.floor(frac * glyphs.length)), x, y)
                }
            }
        }
    }
}
