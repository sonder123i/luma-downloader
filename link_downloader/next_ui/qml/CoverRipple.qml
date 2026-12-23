import QtQuick

// One surface per selected cover. The image above it owns the crossfade.
Loader {
    id: ripple
    required property string requestKey
    required property bool exposed
    required property bool day
    required property bool safe
    required property bool balanced
    required property real corner
    required property bool revealing
    property bool foreground: Window.active
    readonly property bool eligible: !safe && exposed && visible && foreground
    readonly property bool waiting: requestKey.length > 0
    property string sustainedKey: ""
    readonly property bool sustained: sustainedKey !== ""
    active: eligible && sustained

    // Metadata, cover state and Image.status can change in the same turn.
    // Let the bindings settle before deciding whether to restart the delay.
    function syncRequest() {
        if (revealing || (waiting && sustainedKey === requestKey)) return
        delay.stop()
        sustainedKey = ""
        if (waiting) delay.start()
    }
    onRequestKeyChanged: Qt.callLater(syncRequest)
    onRevealingChanged: Qt.callLater(syncRequest)
    Component.onCompleted: Qt.callLater(syncRequest)
    Timer {
        id: delay
        interval: 160
        onTriggered: ripple.sustainedKey = ripple.requestKey
    }

    sourceComponent: ShaderEffect {
        id: surface
        objectName: "rippleSurface"
        readonly property vector2d extent: Qt.vector2d(width, height)
        readonly property real daylight: ripple.day ? 1 : 0
        readonly property real corner: ripple.corner
        property real phase: 0
        fragmentShader: "CoverRipple.frag.qsb"

        NumberAnimation on phase {
            running: !ripple.balanced
            loops: Animation.Infinite
            from: 0
            to: 2 * Math.PI
            duration: 16000
        }
        NumberAnimation on opacity {
            from: 0
            to: 1
            duration: 240
            easing.type: Easing.OutCubic
        }
    }
}
