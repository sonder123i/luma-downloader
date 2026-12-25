import QtQuick

Item {
    id: box
    property bool checked: false
    signal toggled(bool checked)

    implicitWidth: 32
    implicitHeight: 32
    width: 32
    height: 32

    Rectangle {
        anchors.centerIn: parent
        width: 16
        height: 16
        radius: 4
        color: box.checked ? "#F4F4F5" : "transparent"
        border.width: 1.5
        border.color: box.enabled ? "#A1A1AA" : "#52525B"
        Text {
            anchors.centerIn: parent
            text: "✓"
            font.pixelSize: 11
            font.weight: Font.Bold
            color: "#18181B"
            visible: box.checked
        }
    }
    MouseArea {
        anchors.fill: parent
        enabled: box.enabled
        onClicked: box.toggled(!box.checked)
    }
}
