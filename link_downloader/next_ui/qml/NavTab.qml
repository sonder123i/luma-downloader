import QtQuick
import QtQuick.Templates as T

// R15 liquid-glass segmented navigation tab. The shared floating pill lives in
// the slot (Main.qml); this tab only draws its label, hover tint, queue dot and
// keyboard focus ring, so selection never stacks fill + ink + underline.
T.AbstractButton {
    id: tab
    required property var paletteTokens
    property bool selected: false
    property int inset: 17
    property bool showDot: false

    implicitWidth: contentItem.implicitWidth
    implicitHeight: paletteTokens.navInnerHeight
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    Accessible.name: text

    Keys.onReturnPressed: click()
    Keys.onEnterPressed: click()

    readonly property color ink: selected ? paletteTokens.accentBlue
        : hovered ? paletteTokens.textPrimary : paletteTokens.textSecondary

    scale: down && !paletteTokens.isSafe ? 0.965 : 1
    Behavior on scale {
        enabled: !tab.paletteTokens.isSafe
        NumberAnimation { duration: tab.paletteTokens.animMsFast; easing.type: Easing.OutCubic }
    }

    background: Item {
        Rectangle {
            anchors.fill: parent
            radius: height / 2
            color: tab.hovered && !tab.selected ? tab.paletteTokens.hoverFill : "transparent"
        }
        Rectangle {
            anchors.fill: parent
            anchors.margins: -3
            radius: height / 2
            color: "transparent"
            border.width: 2
            border.color: tab.paletteTokens.focusRing
            visible: tab.visualFocus
        }
    }

    contentItem: Item {
        implicitWidth: labelRow.implicitWidth + tab.inset * 2
        implicitHeight: labelRow.implicitHeight
        Row {
            id: labelRow
            anchors.centerIn: parent
            spacing: 4
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: tab.text
                textFormat: Text.PlainText
                color: tab.ink
                font.family: tab.paletteTokens.fontFamily
                font.pixelSize: 14
                font.weight: tab.selected ? Font.DemiBold : Font.Normal
                Behavior on color {
                    enabled: !tab.paletteTokens.isSafe
                    ColorAnimation { duration: tab.paletteTokens.animMsFast; easing.type: Easing.OutQuad }
                }
            }
            Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                visible: tab.showDot
                width: 5; height: 5; radius: 2.5
                color: tab.paletteTokens.accentBlue
            }
        }
    }
}
