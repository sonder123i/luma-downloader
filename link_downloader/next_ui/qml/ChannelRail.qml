import QtQuick
import QtQuick.Shapes
import "ChannelMarks.js" as Marks

Item {
    id: rail
    objectName: "channelRail"
    required property var tokens
    required property bool idle
    // These are curated examples, not a count of all yt-dlp extractors.
    readonly property var channels: [
        { key: "bilibili", name: "哔哩哔哩", hint: "视频、分集与合集", ink: "#ed689a" },
        { key: "youtube", name: "YouTube", hint: "视频与播放列表", ink: "#ff2746" },
        { key: "baidu", name: "百度网盘", hint: "分享链接 · 需登录", ink: "#239bff" },
        { key: "xiaohongshu", name: "小红书", hint: "公开笔记与图集", ink: "#ff3656" },
        { key: "quark", name: "夸克网盘", hint: "分享链接 · 需登录", ink: "#426bff" },
        { key: "instagram", name: "Instagram", hint: "公开帖子与图集", ink: "#df4987" },
        { key: "kuaishou", name: "快手", hint: "作品与分享短链", ink: "#ff6825" },
        { key: "mega", name: "MEGA", hint: "公开分享 · 免登录", ink: "#ed444a" },
        { key: "sinaweibo", name: "微博", hint: "公开页面音视频", ink: "#ef483e" },
        { key: "twitch", name: "Twitch", hint: "视频与直播录制", ink: "#9957ff" },
        { key: "pan123", name: "123 云盘", hint: "分享链接 · 需登录", ink: "#3978ff" },
        { key: "wechat", name: "微信公众号", hint: "公开文章音视频", ink: "#12be67" },
        { key: "pikpak", name: "PikPak", hint: "部分匿名分享 · 实验性", ink: "#4177ff" },
        { key: "bittorrent", name: "BT", hint: "磁力链接 · 种子下载请用经典版", ink: "#8667ef" },
        { key: "channels", name: "微信视频号", hint: "公开分享页 · 可选元宝登录", ink: "#ef9137" },
        { key: "x", name: "X", hint: "公开帖文与图集", ink: "" },
        { key: "telegram", name: "Telegram", hint: "频道媒体 · 账号中心登录", ink: "#28a8ec" },
        { key: "tiktok", name: "抖音", hint: "作品与分享短链", ink: "" }
    ]
    readonly property int count: channels.length
    readonly property int sideCount: 3
    readonly property real pitch: width / (2 * sideCount + 2)
    readonly property bool reduced: tokens.isSafe
    readonly property bool autoPlay: visible && Window.active && idle && !reduced
                                     && !pointer.containsMouse && !activeFocus && !slide.running
    property real position: 0
    readonly property int centerIndex: wrap(Math.round(position))
    readonly property int hoverOffset: Math.round((pointer.mouseX - width / 2) / pitch)
    property bool atPointer: false
    readonly property bool inspecting: atPointer && pointer.containsMouse && !slide.running &&
                                       Math.abs(hoverOffset) <= sideCount && pointer.mouseY < 36
    readonly property int selected: inspecting ? wrap(centerIndex + hoverOffset) : centerIndex
    readonly property var current: channels[selected]
    function wrap(index) { return (index % count + count) % count }
    function moveBy(steps, automatic = false) {
        atPointer = false
        const next = Math.round(position) + steps
        slide.stop()
        if (reduced) { position = wrap(next); return }
        slide.from = position
        slide.to = next
        slide.duration = automatic ? 720 : Math.abs(steps) > 1 ? 600 : 460
        slide.start()
    }
    implicitWidth: 304
    implicitHeight: caption.y + caption.implicitHeight
    activeFocusOnTab: true
    Accessible.role: Accessible.Slider
    Accessible.name: "下载来源，" + current.name + "，" + current.hint
    Accessible.description: "左右方向键切换来源，移开焦点后自动轮播"
    Accessible.onIncreaseAction: moveBy(1)
    Accessible.onDecreaseAction: moveBy(-1)
    Keys.onLeftPressed: moveBy(-1)
    Keys.onRightPressed: moveBy(1)
    onVisibleChanged: if (!visible) { slide.stop(); position = wrap(Math.round(position)); focus = false }
    Timer {
        running: rail.autoPlay
        interval: 3200
        onTriggered: rail.moveBy(1, true)
    }
    NumberAnimation {
        id: slide
        target: rail
        property: "position"
        easing.type: Easing.InOutSine
        onFinished: rail.position = rail.wrap(Math.round(rail.position))
    }

    Repeater {
        model: rail.channels
        delegate: Item {
            id: mark
            required property int index
            required property var modelData
            readonly property real offset: rail.wrap(index - rail.position + rail.count/2) - rail.count/2
            readonly property real distance: Math.abs(offset)
            property real attention: rail.inspecting ? (rail.selected === index ? 1 : -1) : 0
            Behavior on attention { NumberAnimation { duration: rail.tokens.animMsFast } }
            readonly property real emphasis: Math.max(attention, (1 + Math.min(0, attention)) * Math.max(0, 1 - distance / 1.65))
            readonly property real chroma: Math.max(attention, .8 * emphasis, .55 - distance * .2)
            readonly property color accent: modelData.ink || rail.tokens.textPrimary
            readonly property color neutral: rail.tokens.textSecondary
            readonly property color tint: rail.tokens.isContrast ? (emphasis > .75 ? rail.tokens.focusRing : neutral)
                                          : Qt.tint(neutral, Qt.rgba(accent.r, accent.g, accent.b, chroma))
            width: 24; height: 24
            x: rail.width/2 + offset*rail.pitch - 12
            y: 6
            scale: (16 + 3 * emphasis) / 24 * (modelData.key === "xiaohongshu" ? 1.36 : 1)
            opacity: rail.tokens.isContrast ? (distance < rail.sideCount + .5 ? 1 : 0) :
                     Math.max(attention, Math.min(1, Math.max(0, rail.sideCount + .9 - distance) / 1.9)
                              * (.54 + .34 * emphasis))
            visible: distance < rail.sideCount + .9
            Shape {
                anchors.fill: parent
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    strokeWidth: -1
                    fillColor: mark.tint
                    fillRule: ShapePath.OddEvenFill
                    PathSvg { path: Marks.paths[mark.modelData.key] }
                }
            }
        }
    }
    Text {
        id: caption
        objectName: "channelCaption"
        anchors.horizontalCenter: parent.horizontalCenter
        y: 36
        text: rail.current.name + "  ·  " + rail.current.hint
        font.family: rail.tokens.fontFamily
        font.pixelSize: 12
        color: rail.tokens.textMuted
        horizontalAlignment: Text.AlignHCenter
        opacity: !slide.running && (rail.activeFocus || rail.inspecting ||
                 (pointer.containsMouse && !rail.atPointer)) ? 1 : 0
        Behavior on opacity { enabled: !rail.reduced; NumberAnimation { duration: rail.tokens.animMsFast } }
    }
    Rectangle {
        anchors.fill: parent; anchors.margins: -6
        color: "transparent"; radius: 18
        border.color: rail.tokens.focusRing; border.width: 2
        visible: rail.activeFocus
    }
    MouseArea {
        id: pointer
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: rail.inspecting && rail.hoverOffset !== 0 ? Qt.PointingHandCursor : Qt.ArrowCursor
        onPositionChanged: rail.atPointer = true
        onExited: rail.atPointer = false
        onClicked: if (rail.inspecting && rail.hoverOffset !== 0) rail.moveBy(rail.hoverOffset)
        onWheel: event => {
            const delta = event.angleDelta.y || event.angleDelta.x
            if (delta && !slide.running) rail.moveBy(delta > 0 ? -1 : 1)
            event.accepted = true
        }
    }
}
