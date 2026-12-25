import QtQuick

Rectangle {
    id: cbBox
    property bool checked: false
    signal toggled(bool checked)
    width: 22
    height: 22
    radius: 5
    color: cbBox.checked ? "#18181B" : "#FFFFFF"
    border.width: 1.5
    border.color: "#18181B"

    Rectangle {
        anchors.centerIn: parent
        width: 8
        height: 3
        radius: 1
        color: "#FFFFFF"
        visible: cbBox.checked
        rotation: -45
    }
    MouseArea {
        anchors.fill: parent
        onClicked: cbBox.toggled(!cbBox.checked)
    }
}
