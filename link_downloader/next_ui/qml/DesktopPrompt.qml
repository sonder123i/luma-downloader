import QtQuick

// Desktop lifecycle prompt (close while tasks run without tray / explicit quit).
// `bridge` is null when the engine has no `desktop` context (isolated QML harnesses).
Item {
    id: promptRoot
    objectName: "desktopPrompt"

    required property var tokens
    property var bridge: null

    visible: !!bridge && !!bridge.promptVisible
    anchors.fill: parent
    z: 70

    Rectangle {
        anchors.fill: parent
        color: tokens.scrim
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
            onWheel: function(wheel) { wheel.accepted = true }
        }
    }

    Rectangle {
        anchors.centerIn: parent
        width: Math.min(500, promptRoot.width - 48)
        height: promptCol.implicitHeight + 44
        radius: tokens.radiusGlass
        color: tokens.stageBg2
        border.width: 1
        border.color: tokens.borderHairline

        Column {
            id: promptCol
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 22
            spacing: 14

            Text {
                objectName: "desktopPromptTitle"
                width: parent.width
                text: promptRoot.bridge ? promptRoot.bridge.promptTitle : ""
                color: tokens.textPrimary
                font.family: tokens.fontFamily
                font.pixelSize: tokens.typeTitle
                font.weight: Font.Bold
                wrapMode: Text.Wrap
            }

            Text {
                objectName: "desktopPromptText"
                width: parent.width
                text: promptRoot.bridge ? promptRoot.bridge.promptText : ""
                color: tokens.textSecondary
                font.family: tokens.fontFamily
                font.pixelSize: tokens.typeMeta
                wrapMode: Text.Wrap
                lineHeight: 1.15
            }

            Row {
                anchors.right: parent.right
                spacing: 10

                Rectangle {
                    objectName: "desktopPromptCancel"
                    width: Math.max(84, cancelTxt.implicitWidth + 28)
                    height: 34
                    radius: tokens.radiusControl
                    color: tokens.cardSurface
                    border.width: 1
                    border.color: tokens.borderHairline
                    Text {
                        id: cancelTxt
                        anchors.centerIn: parent
                        text: promptRoot.bridge ? promptRoot.bridge.promptCancelLabel : "取消"
                        color: tokens.textPrimary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMeta
                        font.weight: Font.DemiBold
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: if (promptRoot.bridge) promptRoot.bridge.cancelPrompt()
                    }
                }

                Rectangle {
                    objectName: "desktopPromptConfirm"
                    width: Math.max(112, confirmTxt.implicitWidth + 30)
                    height: 34
                    radius: tokens.radiusControl
                    color: tokens.focusRing
                    Text {
                        id: confirmTxt
                        anchors.centerIn: parent
                        text: promptRoot.bridge ? promptRoot.bridge.promptConfirmLabel : "确定"
                        color: tokens.actionText
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMeta
                        font.weight: Font.Bold
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: if (promptRoot.bridge) promptRoot.bridge.confirmPrompt()
                    }
                }
            }
        }
    }
}
