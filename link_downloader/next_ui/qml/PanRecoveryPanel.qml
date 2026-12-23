import QtQuick
import QtQuick.Templates as T

T.Popup {
    id: panel
    required property var tokens
    required property var bridge
    anchors.centerIn: parent
    width: Math.min(660, parent.width - 36)
    height: Math.min(490, parent.height - 18)
    padding: 22
    modal: true
    focus: true
    closePolicy: T.Popup.CloseOnEscape
    visible: !!bridge && bridge.visible
    onClosed: if (bridge && bridge.visible) bridge.close()
    background: Rectangle {
        color: panel.tokens.cardSurface
        radius: 24
        border.color: panel.tokens.borderHairline
    }
    component Label: Text {
        textFormat: Text.PlainText
        color: panel.tokens.textSecondary
        font.family: panel.tokens.fontFamily
        font.pixelSize: 13
        wrapMode: Text.Wrap
    }
    component Action: LinkButton {
        paletteTokens: panel.tokens
        anchors.verticalCenter: parent.verticalCenter
    }
    contentItem: Item {
        Column {
            id: heading
            width: parent.width
            spacing: 6
            Label {
                text: "恢复网盘任务"
                font.pixelSize: 21
                font.weight: Font.DemiBold
                color: panel.tokens.textPrimary
            }
            Label { width: parent.width; text: "重试可能重新转存，请先核对账号。这里只继续已有任务，不删除网盘文件。" }
            Label { width: parent.width; text: panel.bridge ? panel.bridge.cleanupNote : "" }
        }
        ListView {
            id: list
            anchors.top: heading.bottom
            anchors.topMargin: 14
            anchors.bottom: footer.top
            anchors.bottomMargin: 10
            width: parent.width
            clip: true
            spacing: 3
            boundsBehavior: Flickable.StopAtBounds
            model: panel.bridge ? panel.bridge.rows : []
            delegate: T.AbstractButton {
                id: line
                required property var modelData
                required property int index
                objectName: "recoveryRow-" + index
                enabled: modelData.enabled && !panel.bridge.busy
                Accessible.name: [modelData.name, modelData.source, modelData.state].join(" ")
                Accessible.role: Accessible.CheckBox
                Accessible.checked: modelData.checked
                width: list.width
                height: 46
                background: Rectangle {
                    radius: 12
                    color: line.modelData.checked ? panel.tokens.selection : panel.tokens.softFill
                    border.width: line.visualFocus ? 2 : 0
                    border.color: panel.tokens.focusRing
                }
                contentItem: Row {
                    leftPadding: 12
                    spacing: 8
                    Label { width: 22; anchors.verticalCenter: parent.verticalCenter; text: line.modelData.checked ? "☑" : "☐"; font.pixelSize: 18 }
                    Label {
                        width: list.width - 244
                        anchors.verticalCenter: parent.verticalCenter
                        text: line.modelData.name
                        color: panel.tokens.textPrimary
                        maximumLineCount: 1
                        elide: Text.ElideMiddle
                    }
                    Label { width: 90; anchors.verticalCenter: parent.verticalCenter; text: line.modelData.source }
                    Label { width: 78; anchors.verticalCenter: parent.verticalCenter; text: line.modelData.state }
                }
                onClicked: panel.bridge.toggle(index)
            }
        }
        Column {
            id: footer
            width: parent.width
            anchors.bottom: parent.bottom
            spacing: 12
            Label { width: parent.width; text: panel.bridge ? panel.bridge.message : "" }
            Item {
                height: 44
                width: parent.width
                Action {
                    objectName: "recoveryPaused"
                    text: "全选暂停项"
                    soft: true
                    enabled: !!panel.bridge && !panel.bridge.busy && list.count > 0
                    onClicked: panel.bridge.selectPaused()
                }
                Row {
                    anchors.right: parent.right
                    height: parent.height
                    spacing: 8
                    Action {
                        objectName: "recoveryClose"
                        text: panel.bridge && panel.bridge.busy ? "停止后续恢复" : "关闭"
                        onClicked: panel.bridge.close()
                    }
                    Action {
                        objectName: "recoverySubmit"
                        text: "恢复勾选任务"
                        primary: true
                        enabled: !!panel.bridge && !panel.bridge.busy && panel.bridge.rows.some(r => r.checked && r.enabled)
                        onClicked: panel.bridge.submit()
                    }
                }
            }
        }
    }
}
