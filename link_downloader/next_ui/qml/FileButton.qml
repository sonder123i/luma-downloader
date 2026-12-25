import QtQuick

Rectangle {
    id: btn
    property var tokens: null
    property string text: ""
    property bool primary: false
    property bool flat: false
    signal clicked()

    implicitWidth: label.implicitWidth + 24
    implicitHeight: 32
    radius: 8
    opacity: btn.enabled ? 1.0 : 0.45
    color: {
        if (!btn.tokens) return "#E4E4E7"
        if (btn.primary) return btn.enabled ? btn.tokens.textPrimary : btn.tokens.softFill
        if (btn.flat) return "transparent"
        return ma.containsMouse ? btn.tokens.selection : "transparent"
    }
    border.width: btn.flat ? 0 : 1
    border.color: btn.tokens ? (btn.primary ? btn.tokens.textPrimary : btn.tokens.borderHairline) : "#D4D4D8"

    Text {
        id: label
        anchors.centerIn: parent
        text: btn.text
        font.pixelSize: 12
        color: btn.tokens ? (btn.primary && btn.enabled ? btn.tokens.stageBg0 : btn.tokens.textPrimary) : "#18181B"
    }
    MouseArea {
        id: ma
        anchors.fill: parent
        enabled: btn.enabled
        hoverEnabled: true
        cursorShape: btn.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: btn.clicked()
    }
}
