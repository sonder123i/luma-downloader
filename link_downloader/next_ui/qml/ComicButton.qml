import QtQuick

Rectangle {
    id: cbBtn
    property string text: ""
    property bool enabled: true
    signal clicked()

    width: Math.max(64, label.implicitWidth + 22)
    height: 32
    radius: 8
    color: !cbBtn.enabled ? "#ECECEE" : (mouseArea.pressed ? "#E4E4E7" : (mouseArea.containsMouse ? "#F4F4F5" : "#FFFFFF"))
    border.width: 1
    border.color: "#D4D4D8"

    Text {
        id: label
        anchors.centerIn: parent
        text: cbBtn.text
        font.pixelSize: 13
        color: cbBtn.enabled ? "#18181B" : "#8E8E93"
    }
    MouseArea {
        id: mouseArea
        anchors.fill: parent
        enabled: cbBtn.enabled
        hoverEnabled: true
        cursorShape: cbBtn.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: cbBtn.clicked()
    }
}
