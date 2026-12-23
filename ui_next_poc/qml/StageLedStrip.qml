import QtQuick

Item {
    id: stripRoot

    required property var tokens
    property var stages: []
    property bool compact: false

    implicitHeight: compact ? 22 : 34

    Row {
        id: row
        anchors.verticalCenter: parent.verticalCenter
        spacing: stripRoot.compact ? 6 : 10

        Repeater {
            model: stripRoot.stages || []

            delegate: Item {
                required property var modelData
                required property int index

                readonly property string st: modelData.state || "pending"
                readonly property color beadColor: st === "done"
                    ? tokens.stateVerified
                    : (st === "active"
                       ? tokens.focusRing
                       : (st === "failed"
                          ? tokens.stateError
                          : (st === "skipped" ? Qt.rgba(tokens.textMuted.r, tokens.textMuted.g, tokens.textMuted.b, 0.35) : tokens.textMuted)))

                implicitWidth: compact ? dot.width + (lbl.visible ? lbl.width + 4 : 0) : Math.max(46, dotRow.width)
                implicitHeight: stripRoot.implicitHeight

                Row {
                    id: dotRow
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 5

                    Rectangle {
                        id: dot
                        anchors.verticalCenter: parent.verticalCenter
                        width: stripRoot.compact ? 8 : 10
                        height: stripRoot.compact ? 8 : 10
                        radius: width / 2
                        color: st === "pending" ? "transparent" : beadColor
                        border.width: st === "pending" ? 1.5 : (st === "active" ? 2 : 0)
                        border.color: st === "active" ? "#88FFFFFF" : beadColor

                        Behavior on color { ColorAnimation { duration: tokens.animMsFast } }
                    }

                    Text {
                        id: lbl
                        anchors.verticalCenter: parent.verticalCenter
                        visible: !stripRoot.compact || st === "active" || st === "failed"
                        text: modelData.label || ""
                        color: st === "active" || st === "done" ? tokens.textPrimary : (st === "failed" ? tokens.stateError : tokens.textMuted)
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMicro
                        font.weight: st === "active" ? Font.DemiBold : Font.Normal
                        font.strikeout: st === "skipped"
                    }
                }
            }
        }
    }
}
