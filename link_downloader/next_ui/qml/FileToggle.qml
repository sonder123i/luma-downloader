import QtQuick

Item {
    id: tgl
    property var tokens: null
    property string label: ""
    property bool checked: false
    signal toggled(bool checked)

    implicitWidth: row.implicitWidth
    implicitHeight: Math.max(row.implicitHeight, 22)

    Row {
        id: row
        spacing: 6
        Text {
            visible: tgl.label.length > 0
            anchors.verticalCenter: parent.verticalCenter
            text: tgl.label
            font.pixelSize: 12
            color: tgl.tokens ? tgl.tokens.textSecondary : "#A1A1AA"
        }
        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            width: 34
            height: 20
            radius: 10
            color: tgl.checked ? (tgl.tokens ? tgl.tokens.textPrimary : "#F4F4F5") : "transparent"
            border.width: 1
            border.color: tgl.tokens ? (tgl.checked ? tgl.tokens.textPrimary : tgl.tokens.borderHairline) : "#A1A1AA"
            Rectangle {
                width: 14; height: 14; radius: 7
                anchors.verticalCenter: parent.verticalCenter
                x: tgl.checked ? parent.width - width - 3 : 3
                color: tgl.checked ? (tgl.tokens ? tgl.tokens.stageBg0 : "#0B0B0C") : (tgl.tokens ? tgl.tokens.textSecondary : "#A1A1AA")
            }
        }
    }
    Accessible.name: label
    MouseArea {
        anchors.fill: parent
        onClicked: tgl.toggled(!tgl.checked)
    }
}
