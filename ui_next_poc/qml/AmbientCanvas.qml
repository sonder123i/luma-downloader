import QtQuick

Item {
    id: ambientRoot

    required property var tokens
    required property var paletteData
    property real totalSpeed: 0.0

    property color dominantColor: (paletteData && paletteData.dominant) ? paletteData.dominant : "#1D2A44"
    property color secondaryColor: (paletteData && paletteData.secondary) ? paletteData.secondary : "#10172A"
    property color accentColor: (paletteData && paletteData.accent) ? paletteData.accent : "#7CC4FF"
    property real phaseTime: 0.0
    readonly property real energy: Math.min(1.0, Math.max(0.0, totalSpeed / (6 * 1048576)))
    readonly property bool animateLoop: !tokens.isSafe && !tokens.isContrast && visible && Qt.application.state === Qt.ApplicationActive

    Behavior on dominantColor { ColorAnimation { duration: tokens.animMsAccent; easing.type: Easing.InOutQuad } }
    Behavior on secondaryColor { ColorAnimation { duration: tokens.animMsAccent; easing.type: Easing.InOutQuad } }
    Behavior on accentColor { ColorAnimation { duration: tokens.animMsAccent; easing.type: Easing.InOutQuad } }

    onDominantColorChanged: auraCanvas.requestPaint()
    onSecondaryColorChanged: auraCanvas.requestPaint()
    onAccentColorChanged: auraCanvas.requestPaint()
    onWidthChanged: auraCanvas.requestPaint()
    onHeightChanged: auraCanvas.requestPaint()

    // Base static backdrop layer
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: tokens.stageBg0 }
            GradientStop { position: 1.0; color: tokens.isContrast ? "#000000" : (tokens.isDay ? "#E5ECF8" : ambientRoot.secondaryColor) }
        }
    }

    // 4-Core Optical Aurora Field (0.5x scaled Canvas; paused/static in safe/contrast)
    Canvas {
        id: auraCanvas
        anchors.centerIn: parent
        width: Math.max(16, Math.round(parent.width * 0.5))
        height: Math.max(16, Math.round(parent.height * 0.5))
        scale: 2.0
        visible: !tokens.isContrast
        renderTarget: Canvas.Image

        onPaint: {
            var ctx = getContext("2d");
            var w = width;
            var h = height;
            ctx.clearRect(0, 0, w, h);

            if (tokens.isDay) {
                var dg = ctx.createRadialGradient(w * 0.25, h * 0.22, 10, w * 0.25, h * 0.22, w * 0.65);
                dg.addColorStop(0.0, Qt.rgba(accentColor.r, accentColor.g, accentColor.b, 0.14));
                dg.addColorStop(1.0, "rgba(255,255,255,0)");
                ctx.fillStyle = dg;
                ctx.fillRect(0, 0, w, h);

                var dg2 = ctx.createRadialGradient(w * 0.78, h * 0.75, 10, w * 0.78, h * 0.75, w * 0.55);
                dg2.addColorStop(0.0, Qt.rgba(dominantColor.r, dominantColor.g, dominantColor.b, 0.10));
                dg2.addColorStop(1.0, "rgba(255,255,255,0)");
                ctx.fillStyle = dg2;
                ctx.fillRect(0, 0, w, h);
                return;
            }

            var t = tokens.isSafe ? 0.0 : ambientRoot.phaseTime;
            var e = tokens.isSafe ? 0.0 : ambientRoot.energy;
            var coreCount = tokens.isSafe ? 2 : (tokens.isBalanced ? 3 : 4);

            // Core specs aligned to P1 AMLL math: irrational frequency ratios + alpha <= 0.35
            var cores = [
                { cx: 0.24 + 0.09 * Math.sin(0.050 * t + 0.4), cy: 0.28 + 0.08 * Math.cos(0.083 * t), r: 0.52 * (0.88 + 0.22 * e), col: dominantColor, a: 0.33 },
                { cx: 0.76 + 0.08 * Math.sin(0.083 * t + 1.7), cy: 0.70 + 0.09 * Math.cos(0.110 * t + 0.8), r: 0.48 * (0.85 + 0.25 * e), col: accentColor, a: 0.22 * (0.85 + 0.2 * e) },
                { cx: 0.68 + 0.10 * Math.sin(0.110 * t + 2.5), cy: 0.22 + 0.07 * Math.cos(0.147 * t + 1.2), r: 0.40, col: secondaryColor, a: 0.30 },
                { cx: 0.30 + 0.07 * Math.sin(0.147 * t + 3.1), cy: 0.78 + 0.06 * Math.cos(0.050 * t + 2.2), r: 0.44, col: dominantColor, a: 0.25 }
            ];

            var maxD = Math.max(w, h);
            for (var i = 0; i < coreCount; i++) {
                var c = cores[i];
                var px = w * c.cx;
                var py = h * c.cy;
                var rr = maxD * c.r;
                var grad = ctx.createRadialGradient(px, py, 0, px, py, rr);
                grad.addColorStop(0.0, Qt.rgba(c.col.r, c.col.g, c.col.b, c.a));
                grad.addColorStop(0.55, Qt.rgba(c.col.r, c.col.g, c.col.b, c.a * 0.42));
                grad.addColorStop(1.0, "rgba(0,0,0,0)");
                ctx.fillStyle = grad;
                ctx.fillRect(0, 0, w, h);
            }

            // AMLL subtle radial vignette (0.6..1.0 falloff scrim)
            var vig = ctx.createRadialGradient(w * 0.5, h * 0.45, maxD * 0.25, w * 0.5, h * 0.5, maxD * 0.78);
            vig.addColorStop(0.0, "rgba(11,16,32,0.0)");
            vig.addColorStop(1.0, "rgba(6,8,16,0.48)");
            ctx.fillStyle = vig;
            ctx.fillRect(0, 0, w, h);
        }
    }

    // Fine anti-banding micro-grain shimmer overlay (static, zero frame cost)
    Rectangle {
        anchors.fill: parent
        visible: !tokens.isContrast
        color: tokens.isDay ? "transparent" : "#0A070A12"
    }

    Timer {
        interval: tokens.isBalanced ? 50 : 33
        repeat: true
        running: ambientRoot.animateLoop
        onTriggered: {
            ambientRoot.phaseTime += interval / 1000.0;
            auraCanvas.requestPaint();
        }
    }
}
