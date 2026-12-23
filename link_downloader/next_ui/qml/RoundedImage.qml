import QtQuick
import QtQuick.Effects

// Anti-aliased rounded-corner image using QtQuick.Effects MultiEffect on RHI tiers.
// Falls back cleanly to a plain Image on safe/software/minimal tiers with zero warnings.
Item {
    id: root

    required property var tokens
    property url source: ""
    property real radius: 10
    property int fillMode: Image.PreserveAspectCrop
    property bool asynchronous: true
    property bool cache: true
    property color frameColor: "transparent"
    property real frameWidth: 0
    readonly property int status: img.status
    readonly property bool rhiActive: !tokens.isSafe && width > 2 && height > 2 && radius > 0
    readonly property bool fitMode: fillMode === Image.PreserveAspectFit && img.paintedWidth > 2 && img.paintedHeight > 2
    readonly property real maskW: fitMode ? img.paintedWidth : width
    readonly property real maskH: fitMode ? img.paintedHeight : height
    readonly property real maskX: fitMode ? (width - img.paintedWidth) / 2 : 0
    readonly property real maskY: fitMode ? (height - img.paintedHeight) / 2 : 0

    Image {
        id: img
        anchors.fill: parent
        source: root.source
        fillMode: root.fillMode
        asynchronous: root.asynchronous
        cache: root.cache
        smooth: true
        mipmap: true
        visible: !root.rhiActive
        layer.enabled: root.rhiActive
    }

    Item {
        id: maskShape
        width: root.width
        height: root.height
        visible: false
        layer.enabled: root.rhiActive
        layer.smooth: true
        Rectangle {
            x: root.maskX
            y: root.maskY
            width: root.maskW
            height: root.maskH
            radius: Math.min(root.radius, Math.min(width, height) / 2)
            color: "#FFFFFFFF"
        }
    }

    Loader {
        anchors.fill: parent
        active: root.rhiActive && root.visible
        sourceComponent: Component {
            MultiEffect {
                anchors.fill: parent
                source: img
                maskEnabled: true
                maskSource: maskShape
                maskThresholdMin: 0.5
                maskSpreadAtMin: 1.0
                autoPaddingEnabled: false
            }
        }
    }

    // Optional hairline border rendered on top of the masked corners for crisp definition.
    Rectangle {
        x: root.maskX
        y: root.maskY
        width: root.maskW
        height: root.maskH
        visible: root.frameWidth > 0 && root.rhiActive
        radius: Math.min(root.radius, Math.min(width, height) / 2)
        color: "transparent"
        border.width: root.frameWidth
        border.color: root.frameColor
    }
}
