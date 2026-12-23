import QtQuick

Item {
    id: chart
    required property var tokens
    required property var samples
    required property bool live
    property int seconds: 60
    property bool foreground: Window.active
    readonly property bool motion: visible && foreground && !tokens.isSafe && !tokens.isBalanced
    readonly property int count: samples.length
    readonly property real latest: count ? samples[count - 1].time : 0
    readonly property real peak: samples.reduce((n, p) => Math.max(n, p.speed), 0)
    readonly property real average: count ? samples.reduce((n, p) => n + p.speed, 0) / count : 0
    readonly property real ceiling: Math.max(1, peak * 1.12)
    readonly property real startX: 9
    readonly property real endX: width - 12
    readonly property real base: height - 11
    property real advance: 1
    readonly property int hoverIndex: {
        if (!tracker.containsMouse || !count) return -1
        let best = -1, dist = 0.75
        const stamp = latest - (endX - tracker.mouseX) * seconds / (endX - startX)
        for (let i = count - 1; i >= 0; --i) {
            let delta = Math.abs(samples[i].time - stamp)
            if (delta < dist) { dist = delta; best = i }
        }
        return best
    }
    function px(stamp) { return endX - (latest - stamp) * (endX-startX) / seconds }
    onSecondsChanged: plot.requestPaint()
    function py(speed) { return base - speed / ceiling * (base - 6) }
    onSamplesChanged: {
        shift.stop()
        if (motion && samples.length > 1 && !tracker.containsMouse) shift.start()
        else advance = 1
        plot.requestPaint()
    }
    onMotionChanged: if (!motion) { shift.stop(); advance = 1 }
    onAdvanceChanged: plot.requestPaint()
    onLiveChanged: plot.requestPaint()
    NumberAnimation {
        id: shift
        target: chart; property: "advance"
        from: 0; to: 1; duration: 470
        easing.type: Easing.OutCubic
    }

    Canvas {
        id: plot
        anchors.fill: parent
        property color grid: chart.tokens.textMuted
        property bool day: chart.tokens.isDay
        property bool contrast: chart.tokens.isContrast
        onGridChanged: requestPaint()
        onDayChanged: requestPaint()
        onContrastChanged: requestPaint()
        onVisibleChanged: if (visible) requestPaint()
        onPaint: {
            const c = getContext("2d")
            c.reset()
            c.clearRect(0,0,width,height)
            const l = chart.startX, r = chart.endX, b = chart.base
            if (r <= l || b < 10) return
            // Quarter-window intervals. Leave unsampled time blank.
            c.fillStyle = grid
            c.globalAlpha = contrast ? 0.36 : 0.19
            for (let j = 0; j <= 4; j++) {
                let x = l + (r-l)*j/4
                for (let y = 8; y < b; y += 6) c.fillRect(x,y,1,1.6)
            }
            c.fillRect(l,b,r-l,1)
            c.globalAlpha = 1
            const pts = chart.samples, n = pts.length
            if (!n) return
            const last = pts[n-1]
            const prev = n > 1 ? pts[n-2] : last
            const a = last.time - prev.time > 2.5 ? 1 : chart.advance
            const dx = (1-a)*(last.time-prev.time)*(r-l)/chart.seconds
            const tip = chart.py(prev.speed + (last.speed-prev.speed)*a)
            const color = contrast ? "#ffd60a" : day ? "#684ef5" : "#b098ff"
            let spectrum = c.createLinearGradient(l,0,r,0)
            spectrum.addColorStop(0,day ? "#00a386" : "#65f7c5")
            spectrum.addColorStop(.36,day ? "#00ace0" : "#46dfff")
            spectrum.addColorStop(.7,day ? "#377aff" : "#609dff")
            spectrum.addColorStop(1,color)
            const fade = c.createLinearGradient(0,0,0,b)
            fade.addColorStop(0,day ? "#839fff" : "#4966ed")
            fade.addColorStop(1,day ? "#00839fff" : "#004966ed")
            let start = 0
            // Split the trace if the machine slept or the event loop was suspended.
            for (let end = 0; end < n; end++) {
                if (end < n-1 && pts[end+1].time-pts[end].time <= 2.5) continue
                let x0 = start === n-1 ? r : chart.px(pts[start].time)+dx
                let x = x0, y = chart.py(pts[start].speed)
                let slope = 0
                c.beginPath()
                c.moveTo(x,y)
                for (let k = start+1; k <= end; k++) {
                    const next = k === n-1 ? r : chart.px(pts[k].time)+dx
                    const value = k === n-1 ? tip : chart.py(pts[k].speed)
                    // Flatten extrema and limit each tangent to its shallower neighbour.
                    const handle = (next-x)/3
                    const left = (value-y) / Math.max(.001,next-x)
                    let right = 0
                    if (k < end) {
                        const nx = k+1 === n-1 ? r : chart.px(pts[k+1].time)+dx
                        const ny = k+1 === n-1 ? tip : chart.py(pts[k+1].speed)
                        right = (ny-value) / Math.max(.001,nx-next)
                    }
                    const tangent = left*right > 0 ? Math.sign(left)*Math.min(Math.abs(left),Math.abs(right)) : 0
                    c.bezierCurveTo(x+handle,y+handle*slope,next-handle,value-handle*tangent,next,value)
                    slope = tangent
                    x = next; y = value
                }
                c.lineJoin = "round"
                c.strokeStyle = contrast ? color : spectrum
                if (!contrast) {
                    c.globalAlpha = .09
                    c.lineWidth = 7
                    c.stroke()
                }
                c.globalAlpha = 1
                c.lineWidth = 2.5
                c.stroke()
                if (!contrast && end > start) {
                    c.lineTo(x,b); c.lineTo(x0,b); c.closePath()
                    c.fillStyle = fade
                    c.globalAlpha = day ? .26 : .36
                    c.fill()
                    c.save()
                    c.clip()
                    c.fillStyle = spectrum
                    c.globalAlpha = day ? .22 : .29
                    for (let xx = Math.ceil(x0/6)*6; xx < x; xx += 6) {
                        const wave = Math.sin((xx-r-dx)*.024 + last.time*.55)
                        for (let yy = 4; yy < b; yy += 6) {
                            let w = .5 + .5 * Math.cos(yy*.074 + wave*2.4)
                            let size = .9 + w*.95
                            c.fillRect(xx+wave*yy*.035,yy+wave*1.8,size,size)
                        }
                    }
                    c.restore()
                }
                start = end+1
            }
            if (!chart.live) return
            c.globalAlpha = .19
            c.fillStyle = color
            c.beginPath(); c.arc(r,tip,9,0,Math.PI*2); c.fill()
            c.globalAlpha = 1
            c.beginPath(); c.arc(r,tip,4.4,0,Math.PI*2); c.fill()
        }
    }
    Rectangle {
        id: ripple
        visible: chart.motion && chart.live && chart.count > 0 && !chart.tokens.isContrast && !tracker.containsMouse
        property real phase: 0
        readonly property real current: chart.count ? chart.samples[chart.count-1].speed : 0
        readonly property real previous: chart.count > 1 && chart.latest - chart.samples[chart.count-2].time <= 2.5 ?
            chart.samples[chart.count-2].speed : current
        width: 9 + phase * 15; height: width; radius: width/2
        x: chart.endX - radius
        y: chart.py(previous + chart.advance*(current-previous)) - radius
        color: "transparent"
        border.color: chart.tokens.isDay ? "#684ef5" : "#b098ff"
        border.width: 1.5
        opacity: (1 - phase) * .65
        NumberAnimation on phase {
            from: 0; to: 1; duration: 1600
            loops: Animation.Infinite; running: ripple.visible && ripple.current > 0
        }
    }
    MouseArea {
        id: tracker
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.NoButton
    }
    Item {
        visible: chart.hoverIndex >= 0
        readonly property var point: chart.hoverIndex >= 0 ? chart.samples[chart.hoverIndex] : null
        x: point ? chart.px(point.time) : 0
        height: parent.height
        Rectangle { width: 1; height: chart.base; color: tokens.textMuted; opacity: .65 }
        Rectangle {
            y: parent.point ? chart.py(parent.point.speed)-4 : 0
            x: -4; width: 8; height: 8; radius: 4
            color: tokens.textPrimary
        }
        Rectangle {
            width: tipText.implicitWidth + 22
            height: tipText.implicitHeight + 12
            x: Math.min(chart.width-parent.x-width, Math.max(-parent.x, -width/2))
            y: parent.point && chart.py(parent.point.speed) < height+6 ? chart.base-height : 0
            radius: 12
            color: tokens.textPrimary
            Text {
                id: tipText
                anchors.centerIn: parent
                text: parent.parent.point ? Math.round(chart.latest-parent.parent.point.time) + " 秒前   "
                        + tokens.formatSpeed(parent.parent.point.speed) : ""
                color: tokens.stageBg0
                font.family: tokens.fontFamily; font.pixelSize: 12
            }
        }
    }
}
