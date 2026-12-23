import QtQuick

Item {
    id: waveRoot

    required property var tokens
    property var waveform: []
    property var chunkMap: []
    property color strokeColor: tokens.focusRing
    property bool active: false

    implicitHeight: (chunkMap && chunkMap.length > 0) ? 46 : 34

    onWaveformChanged: waveCanvas.requestPaint()
    onChunkMapChanged: waveCanvas.requestPaint()
    onStrokeColorChanged: waveCanvas.requestPaint()
    onWidthChanged: waveCanvas.requestPaint()
    onHeightChanged: waveCanvas.requestPaint()

    Canvas {
        id: waveCanvas
        anchors.fill: parent
        renderTarget: Canvas.Image

        onPaint: {
            var ctx = getContext("2d");
            var w = width;
            var h = height;
            ctx.clearRect(0, 0, w, h);
            if (w <= 8 || h <= 8) return;

            var hasChunks = waveRoot.chunkMap && waveRoot.chunkMap.length > 0;
            var waveBottom = hasChunks ? (h - 12) : (h - 2);
            var waveTop = 4;
            var waveH = Math.max(8, waveBottom - waveTop);

            // Baseline track
            ctx.strokeStyle = Qt.rgba(tokens.textMuted.r, tokens.textMuted.g, tokens.textMuted.b, 0.25);
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(0, waveBottom);
            ctx.lineTo(w, waveBottom);
            ctx.stroke();

            var samples = waveRoot.waveform || [];
            if (samples.length >= 2) {
                var n = samples.length;
                ctx.beginPath();
                ctx.moveTo(0, waveBottom);
                for (var i = 0; i < n; i++) {
                    var x = (i / (n - 1)) * w;
                    var v = Math.max(0.0, Math.min(1.0, Number(samples[i])));
                    var y = waveBottom - v * waveH;
                    if (i === 0) {
                        ctx.lineTo(x, y);
                    } else {
                        var px = ((i - 1) / (n - 1)) * w;
                        var pv = Math.max(0.0, Math.min(1.0, Number(samples[i - 1])));
                        var py = waveBottom - pv * waveH;
                        var cx = (px + x) * 0.5;
                        ctx.bezierCurveTo(cx, py, cx, y, x, y);
                    }
                }
                ctx.lineTo(w, waveBottom);
                ctx.closePath();

                var grad = ctx.createLinearGradient(0, waveTop, 0, waveBottom);
                grad.addColorStop(0.0, Qt.rgba(strokeColor.r, strokeColor.g, strokeColor.b, 0.34));
                grad.addColorStop(1.0, Qt.rgba(strokeColor.r, strokeColor.g, strokeColor.b, 0.02));
                ctx.fillStyle = grad;
                ctx.fill();

                // Crisp signal curve stroke
                ctx.beginPath();
                for (var j = 0; j < n; j++) {
                    var sx = (j / (n - 1)) * w;
                    var sv = Math.max(0.0, Math.min(1.0, Number(samples[j])));
                    var sy = waveBottom - sv * waveH;
                    if (j === 0) {
                        ctx.moveTo(sx, sy);
                    } else {
                        var spx = ((j - 1) / (n - 1)) * w;
                        var spv = Math.max(0.0, Math.min(1.0, Number(samples[j - 1])));
                        var spy = waveBottom - spv * waveH;
                        var scx = (spx + sx) * 0.5;
                        ctx.bezierCurveTo(scx, spy, scx, sy, sx, sy);
                    }
                }
                ctx.strokeStyle = strokeColor;
                ctx.lineWidth = 2.0;
                ctx.stroke();

                // Glowing leading dot when active
                if (waveRoot.active) {
                    var lastV = Math.max(0.0, Math.min(1.0, Number(samples[n - 1])));
                    ctx.fillStyle = strokeColor;
                    ctx.beginPath();
                    ctx.arc(w - 3, waveBottom - lastV * waveH, 3.2, 0, Math.PI * 2);
                    ctx.fill();
                }
            }

            // Honest chunkMap visualization ONLY when real chunkMap array is non-empty!
            if (hasChunks) {
                var cm = waveRoot.chunkMap;
                var segCount = Math.min(cm.length, 64);
                var gap = 2;
                var segW = Math.max(3, (w - gap * (segCount - 1)) / segCount);
                var barY = h - 7;
                for (var k = 0; k < segCount; k++) {
                    var fillFrac = Math.max(0.0, Math.min(1.0, Number(cm[k])));
                    var bx = k * (segW + gap);
                    ctx.fillStyle = Qt.rgba(tokens.textMuted.r, tokens.textMuted.g, tokens.textMuted.b, 0.22);
                    ctx.fillRect(bx, barY, segW, 5);
                    if (fillFrac > 0.0) {
                        ctx.fillStyle = fillFrac >= 0.99 ? tokens.stateVerified : strokeColor;
                        ctx.fillRect(bx, barY, Math.max(1.5, segW * fillFrac), 5);
                    }
                }
            }
        }
    }
}
