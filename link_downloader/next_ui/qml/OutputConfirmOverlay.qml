import QtQuick

Item {
    id: confirmRoot
    property Item previousFocus
    onIsOpenChanged: {
        if (isOpen) {
            previousFocus = Window.window ? Window.window.activeFocusItem : null
            Qt.callLater(function() { if (confirmRoot.isOpen) backButton.forceActiveFocus(Qt.TabFocusReason) })
        } else if (previousFocus && previousFocus.visible && previousFocus.enabled) {
            previousFocus.forceActiveFocus()
        }
    }
    Keys.onEscapePressed: stage.closeOutputConfirmation()

    required property var tokens
    required property var stage
    property Item backdropSource: null

    readonly property bool isOpen: Boolean(stage.outputConfirmOpen)
    readonly property var oc: stage.outputConfirm || ({})
    readonly property var previewNames: oc.displayNames || oc.names || []
    readonly property var warningsList: oc.warnings || []
    readonly property int itemCount: Number(oc.count || 0)
    readonly property bool canSubmit: Boolean(oc.canSubmit)

    enabled: isOpen
    visible: isOpen || opacity > 0
    opacity: isOpen ? 1 : 0
    Behavior on opacity {
        enabled: !confirmRoot.tokens.isSafe
        NumberAnimation { duration: confirmRoot.tokens.animMsFast; easing.type: Easing.OutCubic }
    }
    anchors.fill: parent
    KeyNavigation.tab: backButton
    Keys.onPressed: function(event) {
        if (event.key !== Qt.Key_Tab && event.key !== Qt.Key_Backtab && event.key !== Qt.Key_Escape)
            event.accepted = true
    }

    Rectangle {
        anchors.fill: parent
        color: tokens.scrim
        MouseArea {
            anchors.fill: parent
            onClicked: stage.closeOutputConfirmation()
        }
    }

    GlassSurface {
        id: card
        anchors.centerIn: parent
        width: Math.min(540, Math.max(360, confirmRoot.width - 48))
        height: Math.min(confirmRoot.height - 48, header.height + footer.height + bodyCol.implicitHeight + 28)
        scale: confirmRoot.isOpen ? 1 : 0.98
        Behavior on scale {
            enabled: !confirmRoot.tokens.isSafe
            NumberAnimation { duration: confirmRoot.tokens.animMsEnter; easing.type: Easing.OutCubic }
        }
        tokens: confirmRoot.tokens
        backdropSource: confirmRoot.backdropSource
        panelRadius: tokens.radiusGlass
        allowBlur: !tokens.isBalanced && !tokens.isSafe
        denseFrost: true
        enableShadow: true

        MouseArea {
            anchors.fill: parent
            onClicked: {}
        }

        // Pinned Header
        Item {
            id: header
            anchors.top: parent.top
            anchors.left: parent.left
            anchors.right: parent.right
            height: Math.max(54, titleTxt.implicitHeight + 22)

            Rectangle {
                anchors.left: parent.left; anchors.leftMargin: 18
                anchors.verticalCenter: parent.verticalCenter
                width: 5; height: Math.max(22, titleTxt.implicitHeight); radius: 2.5
                color: tokens.focusRing
            }
            Text {
                id: titleTxt
                anchors.left: parent.left; anchors.leftMargin: 33
                anchors.right: closeBtn.left; anchors.rightMargin: 10
                anchors.verticalCenter: parent.verticalCenter
                text: "确认下载"
                color: tokens.textPrimary
                font.family: tokens.fontFamily
                font.pixelSize: tokens.typeTitle
                font.weight: Font.Bold
                elide: Text.ElideRight
            }
            LinkButton {
                id: closeBtn
                KeyNavigation.tab: backButton
                objectName: "outputConfirmClose"
                anchors.right: parent.right; anchors.rightMargin: 14
                anchors.verticalCenter: parent.verticalCenter
                paletteTokens: confirmRoot.tokens
                soft: true
                text: "取消"
                onClicked: stage.closeOutputConfirmation()
            }
            Rectangle {
                anchors.bottom: parent.bottom; anchors.left: parent.left; anchors.right: parent.right
                height: 1; color: tokens.borderHairline
            }
        }

        // Scrollable Body
        Flickable {
            id: bodyFlick
            anchors.top: header.bottom
            anchors.bottom: footer.top
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: 18
            anchors.rightMargin: 18
            anchors.topMargin: 12
            contentWidth: width
            contentHeight: bodyCol.implicitHeight + 16
            clip: true

            Column {
                id: bodyCol
                width: bodyFlick.width
                spacing: 12

                Text {
                    width: parent.width
                    visible: previewNames.length === 0
                    text: oc.title || "当前作品"
                    color: tokens.textPrimary
                    font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeBody
                    font.weight: Font.DemiBold
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }

                // Error / disabled reason
                Rectangle {
                    visible: Boolean(oc.error)
                    width: parent.width
                    height: errTxt.implicitHeight + 18
                    radius: tokens.radiusControl
                    color: Qt.rgba(tokens.stateError.r, tokens.stateError.g, tokens.stateError.b, 0.14)
                    border.width: 1
                    border.color: tokens.stateError
                    Text {
                        id: errTxt
                        objectName: "outputConfirmError"
                        anchors.fill: parent
                        anchors.margins: 9
                        text: oc.error || ""
                        color: tokens.stateError
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMeta
                        wrapMode: Text.Wrap
                    }
                }

                // Preview names (up to first 3)
                Column {
                    visible: previewNames.length > 0
                    width: parent.width
                    spacing: 6
                    Text {
                        visible: itemCount > 1
                        text: "输出文件 · " + itemCount + " 项"
                        color: tokens.textSecondary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMeta
                        font.weight: Font.DemiBold
                    }
                    Repeater {
                        model: previewNames
                        delegate: Rectangle {
                            required property string modelData
                            width: parent.width
                            height: Math.max(34, fileTxt.implicitHeight + 12)
                            radius: tokens.radiusControl
                            color: tokens.stageBg2
                            border.width: 1
                            border.color: tokens.borderHairline
                            Text {
                                id: fileTxt
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                verticalAlignment: Text.AlignVCenter
                                text: modelData
                                textFormat: Text.PlainText
                                font.weight: Font.DemiBold
                                color: tokens.textPrimary
                                font.family: tokens.fontFamily
                                font.pixelSize: tokens.typeMeta
                                elide: Text.ElideMiddle
                            }
                        }
                    }
                    Text {
                        visible: itemCount > previewNames.length
                        text: "另有 " + (itemCount - previewNames.length) + " 项输出未展开预览"
                        color: tokens.textMuted
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMeta
                    }
                }

                // Estimate, free space, conflict policy
                Rectangle {
                    width: parent.width
                    height: metaCol.implicitHeight + 20
                    radius: tokens.radiusControl
                    color: tokens.cardSurface
                    border.width: 1
                    border.color: tokens.borderHairline

                    Column {
                        id: metaCol
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 6
                        Text {
                            width: parent.width
                            text: "预计大小：" + (oc.sizeLabel || "待定")
                            color: tokens.textPrimary
                            font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMeta
                            font.features: ({ "tnum": 1 })
                        }
                        Text {
                            width: parent.width
                            text: "可用空间：" + (oc.freeLabel || "待定")
                            color: tokens.textSecondary
                            font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMeta
                            font.features: ({ "tnum": 1 })
                        }
                        Text {
                            width: parent.width
                            text: "重名策略：" + (oc.conflictLabel || "重名自动重命名")
                            color: tokens.textSecondary
                            font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMeta
                        }
                        Text {
                            width: parent.width
                            text: "保存到  " + (oc.directory || "待定")
                            textFormat: Text.PlainText
                            font.weight: Font.DemiBold
                            color: tokens.textPrimary
                            font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMeta
                            elide: Text.ElideMiddle
                        }
                    }
                }

                // Warnings
                Column {
                    visible: warningsList.length > 0
                    width: parent.width
                    spacing: 4
                    Repeater {
                        model: warningsList
                        delegate: Text {
                            required property string modelData
                            width: parent.width
                            text: "提示：" + modelData
                            color: oc.stale ? tokens.stateWarning : tokens.textSecondary
                            font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMeta
                            wrapMode: Text.Wrap
                        }
                    }
                }
            }
        }

        // Pinned Footer
        Item {
            id: footer
            anchors.bottom: parent.bottom
            anchors.left: parent.left
            anchors.right: parent.right
            height: Math.max(60, btnRow.implicitHeight + 22)

            Rectangle {
                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                height: 1; color: tokens.borderHairline
            }
            Row {
                id: btnRow
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 18
                anchors.rightMargin: 18
                spacing: 10

                LinkButton {
                    id: backButton
                    KeyNavigation.tab: confirmButton.enabled ? confirmButton : closeBtn
                    objectName: "outputConfirmBack"
                    width: (parent.width - 10) / 2
                    paletteTokens: confirmRoot.tokens
                    soft: true
                    text: "返回修改"
                    onClicked: stage.closeOutputConfirmation()
                }
                LinkButton {
                    id: confirmButton
                    KeyNavigation.tab: backButton
                    objectName: "outputConfirmSubmit"
                    width: (parent.width - 10) / 2
                    paletteTokens: confirmRoot.tokens
                    primary: true
                    enabled: confirmRoot.canSubmit
                    text: itemCount > 1 ? "确认加入 (" + itemCount + ")" : "确认加入"
                    onClicked: stage.submitOutputConfirmation(String(oc.token || ""))
                }
            }
        }
    }
}
