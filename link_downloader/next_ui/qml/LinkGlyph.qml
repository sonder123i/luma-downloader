import QtQuick

Canvas {
    id: icon
    required property string name
    required property color ink
    implicitWidth: 18
    implicitHeight: width
    onInkChanged: requestPaint()
    onNameChanged: requestPaint()
    onPaint: {
        const c = getContext("2d")
        c.reset()
        c.clearRect(0, 0, width, height)
        c.scale(width/24, height/24)
        c.lineWidth = 1.9
        c.lineCap = "round"
        c.lineJoin = "round"
        c.strokeStyle = ink
        function line(x1,y1,x2,y2) {
            c.beginPath()
            c.moveTo(x1,y1)
            c.lineTo(x2,y2)
            c.stroke()
        }
        function box(x,y,w,h,r) {
            c.beginPath()
            c.roundedRect(x,y,w,h,r,r)
            c.stroke()
        }
        switch (name) {
        case "pause":
            c.lineWidth = 3.3
            line(8,5,8,19); line(16,5,16,19)
            break
        case "play":
        case "video":
            if (name === "video") {
                box(1.5,4,21,16,4)
                c.translate(6,6)
                c.scale(0.5,0.5)
            }
            c.beginPath()
            c.moveTo(6,4); c.lineTo(20,12); c.lineTo(6,20); c.closePath()
            c.fillStyle = ink; c.fill()
            break
        case "audio":
            line(9,17,9,5); line(9,5,20,3); line(20,3,20,15)
            box(3,15,6,5,2.5); box(14,13,6,5,2.5)
            break
        case "retry":
            c.beginPath(); c.arc(12,12,8,Math.PI*1.14,Math.PI*2.87); c.stroke()
            line(3.5,4,3.5,9); line(3.5,9,9,9)
            break
        case "more":
            c.fillStyle = ink
            for (let n = 0; n < 3; n++) {
                c.beginPath(); c.arc(5 + 7*n,12,1.8,0,2*Math.PI); c.fill()
            }
            break
        case "plus":
            line(5,12,19,12); line(12,5,12,19)
            break
        case "search":
            c.beginPath()
            c.arc(10,10,6.8,0,2*Math.PI)
            c.stroke()
            line(15,15,21,21)
            break
        case "check":
            c.lineWidth = 2.6
            line(5,12,10,17); line(10,17,20,6)
            break
        case "download":
            line(12,3,12,15); line(6,9,12,15); line(12,15,18,9)
            line(4,20,20,20)
            break
        case "document":
            c.beginPath()
            c.moveTo(13,2); c.lineTo(19,8); c.lineTo(19,20)
            c.quadraticCurveTo(19,22,17,22); c.lineTo(7,22)
            c.quadraticCurveTo(5,22,5,20); c.lineTo(5,4)
            c.quadraticCurveTo(5,2,7,2); c.closePath(); c.stroke()
            line(13,2,13,8); line(13,8,19,8); line(9,13,15,13); line(9,16,13,16)
            break
        case "cloud":
            c.beginPath()
            c.moveTo(13,19); c.lineTo(6,19)
            c.bezierCurveTo(0,19,0,10,5.5,10)
            c.bezierCurveTo(6,2,17,2,18.5,10)
            c.bezierCurveTo(21,10,22.5,12,22,14)
            c.stroke()
            break
        case "chain":
            c.translate(12,12)
            c.rotate(Math.PI/4)
            c.lineWidth = 2.15
            for (let half = 0; half < 2; ++half) {
                c.beginPath()
                c.moveTo(-4.45,-3.45)
                c.lineTo(-4.45,-6.2)
                c.arc(0,-6.2,4.45,Math.PI,2*Math.PI)
                c.lineTo(4.45,-1.9)
                c.arc(0,-1.9,4.45,0,Math.PI*0.65)
                c.stroke()
                c.rotate(Math.PI)
            }
            break
        case "paste":
            box(4,5,16,16,3)
            box(9,2,6,5,1.5)
            line(8,12,16,12)
            line(8,16,14,16)
            break
        case "file":
            c.beginPath()
            c.moveTo(2.5,9)
            c.lineTo(2.5,6)
            c.quadraticCurveTo(2.5,4,5,4)
            c.lineTo(9,4)
            c.lineTo(11.5,6.5)
            c.lineTo(19.5,6.5)
            c.quadraticCurveTo(21.5,6.5,21.5,9)
            c.stroke()
            box(2.5,9,19,11,2)
            break
        case "options":
            line(3,7,7,7); line(12,7,21,7); box(7,4.5,5,5,2.5)
            line(3,17,13,17); line(18,17,21,17); box(13,14.5,5,5,2.5)
            break
        case "account":
            c.beginPath()
            c.arc(12,12,9.6,0,Math.PI*2)
            c.stroke()
            c.beginPath()
            c.arc(12,9.5,3.1,0,Math.PI*2)
            c.stroke()
            c.beginPath()
            c.moveTo(5.4,18.6)
            c.bezierCurveTo(7,13.1,17,13.1,18.6,18.6)
            c.stroke()
            break
        case "dismiss":
            line(6,6,18,18); line(6,18,18,6)
            break
        case "settings":
            c.translate(12,12)
            box(-3,-3,6,6,3)
            c.beginPath()
            for (let i = 0; i < 8; ++i) {
                c.lineTo(-1.5,-9.8); c.lineTo(1.5,-9.8); c.lineTo(2.1,-7.9)
                c.rotate(Math.PI/4)
                c.lineTo(-2.1,-7.9)
            }
            c.closePath()
            c.stroke()
            break
        case "arrow":
            line(4,12,20,12); line(14,6,20,12); line(14,18,20,12)
            break
        }
    }
}
