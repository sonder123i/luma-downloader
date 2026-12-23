import QtQuick
import QtQuick.Templates as T

T.AbstractButton {
    id: button
    required property var paletteTokens
    property bool primary: false
    property bool luminous: false
    property bool emphasized: false
    property bool selected: false
    property bool soft: false
    property int size: 14
    property int inset: 16
    property string glyph: ""
    implicitWidth: contentItem.implicitWidth
    implicitHeight: primary ? 42 : 38
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    opacity: enabled ? 1 : 0.5
    Accessible.name: text
    Keys.onReturnPressed: click()
    Keys.onEnterPressed: click()
    readonly property bool solid: primary && (!selected || paletteTokens.isContrast)
    readonly property color ink: luminous ? paletteTokens.textPrimary : solid ? paletteTokens.actionText
        : selected ? paletteTokens.textPrimary : paletteTokens.textSecondary

    scale: down && !paletteTokens.isSafe ? 0.975 : 1
    Behavior on scale {
        enabled: !button.paletteTokens.isSafe
        NumberAnimation { duration: button.paletteTokens.animMsFast; easing.type: Easing.OutCubic }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    background: Rectangle {
        radius: button.luminous ? height / 2 : button.paletteTokens.radiusControl
        color: {
            const t = button.paletteTokens
            if (button.luminous) return button.down ? t.selection : t.controlFace
            if (button.solid) {
                if (button.down) return Qt.tint(t.action, t.isDay ? "#35FFFFFF" : "#2D000000")
                if (button.hovered) return Qt.tint(t.action, t.isDay ? "#22FFFFFF" : "#18000000")
                return t.action
            }
            if (t.isContrast) return t.stageBg0
            if (button.selected) return t.selection
            if (button.down || button.hovered) return t.hoverFill
            return button.soft ? t.softFill : "transparent"
        }
        Rectangle {
            visible: button.visualFocus && button.solid
            anchors.fill: parent
            anchors.margins: -3
            radius: button.luminous ? height / 2 : button.paletteTokens.radiusControl
            color: "transparent"
            border.width: 2
            border.color: button.paletteTokens.focusRing
        }
        border.width: button.visualFocus || (button.selected && button.paletteTokens.isContrast) ? 2
                      : (button.luminous || button.selected || (button.soft && !button.solid)) ? 1 : 0
        border.color: button.visualFocus || button.paletteTokens.isContrast
                      ? button.paletteTokens.focusRing
                      : button.selected ? (button.paletteTokens.isDay ? "#2E000000" : "#38FFFFFF")
                      : button.paletteTokens.borderHairline
        Loader {
            anchors.fill: parent
            anchors.margins: -12
            active: button.luminous && !button.paletteTokens.isContrast
            sourceComponent: SpectrumEdge {
                day: button.paletteTokens.isDay
                opacity: button.emphasized || button.hovered || button.visualFocus ? 1 : 0.60
                Behavior on opacity { NumberAnimation { duration: button.paletteTokens.animMsEnter } }
            }
        }
        Behavior on color {
            enabled: !button.paletteTokens.isSafe
            ColorAnimation { duration: button.paletteTokens.animMsFast; easing.type: Easing.OutQuad }
        }
    }
    contentItem: Item {
        implicitWidth: labelRow.implicitWidth
        implicitHeight: labelRow.implicitHeight
        Row {
            id: labelRow
            anchors.centerIn: parent
            spacing: 8
            leftPadding: button.inset
            rightPadding: button.inset
            LinkGlyph {
                visible: button.glyph !== ""
                anchors.verticalCenter: parent.verticalCenter
                name: button.glyph
                ink: button.ink
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: button.text
                textFormat: Text.PlainText
                color: button.ink
                font.family: button.paletteTokens.fontFamily
                font.pixelSize: button.size
                font.weight: button.primary || button.selected ? Font.DemiBold : Font.Normal
            }
        }
    }
}
