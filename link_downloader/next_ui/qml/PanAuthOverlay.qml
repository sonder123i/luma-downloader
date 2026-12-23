import QtQuick

Item {
    id: authRoot

    required property var tokens
    required property var stage
    property Item backdropSource: null

    visible: stage.panAuthOpen
    anchors.fill: parent

    Rectangle {
        anchors.fill: parent
        color: tokens.scrim
        MouseArea {
            anchors.fill: parent
            onClicked: stage.panAuthClose()
        }
    }

    GlassSurface {
        anchors.centerIn: parent
        width: Math.min(420, parent.width - 40)
        height: Math.min(stage.panAuthMode === "captcha" ? 390 : 470, parent.height - 40)
        tokens: authRoot.tokens
        backdropSource: authRoot.backdropSource
        panelRadius: tokens.radiusGlass
        enableShadow: true
        denseFrost: true

        MouseArea { anchors.fill: parent } // Prevent click-through close

        Column {
            anchors.fill: parent
            anchors.margins: 22
            spacing: 14

            Row {
                width: parent.width; height: 32
                Text {
                    width: parent.width - 66; anchors.verticalCenter: parent.verticalCenter
                    text: stage.panAuthTitle
                    color: tokens.textPrimary; font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeTitle; font.weight: Font.Bold
                    elide: Text.ElideRight
                }
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 60; height: 30; radius: 15
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent; text: "关闭"
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: stage.panAuthClose()
                    }
                }
            }

            Text {
                width: parent.width; wrapMode: Text.Wrap
                text: stage.panAuthInstruction
                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
            }

            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: stage.panAuthMode === "captcha" ? 260 : 236
                height: stage.panAuthMode === "captcha" ? 104 : 236
                radius: tokens.radiusContent
                color: "#FFFFFF"
                border.width: 1; border.color: tokens.borderHairline

                Image {
                    anchors.fill: parent; anchors.margins: 10
                    source: stage.panAuthImageKey ? ("image://stage/auth/" + stage.panAuthImageKey) : ""
                    fillMode: Image.PreserveAspectFit
                    cache: false
                    smooth: true
                    asynchronous: false
                }

                Text {
                    visible: !stage.panAuthImageKey
                    anchors.centerIn: parent
                    text: stage.panAuthError ? "暂无图片" : "正在加载…"
                    color: "#646464"; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                }
            }

            Text {
                visible: stage.panAuthStatus.length > 0 || stage.panAuthError.length > 0
                width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap
                text: stage.panAuthError ? stage.panAuthError : stage.panAuthStatus
                color: stage.panAuthError ? tokens.stateError : tokens.focusRing
                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
            }

            // Captcha Input Row
            Column {
                visible: stage.panAuthMode === "captcha"
                width: parent.width; spacing: 10

                Rectangle {
                    width: parent.width; height: 40; radius: tokens.radiusControl
                    color: tokens.stageBg2
                    border.width: 1; border.color: captchaInput.activeFocus ? tokens.focusRing : tokens.borderHairline
                    TextInput {
                        id: captchaInput
                        anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                        verticalAlignment: TextInput.AlignVCenter
                        color: tokens.textPrimary
                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeBody
                        maximumLength: 32
                        onAccepted: {
                            if (text.trim().length > 0) {
                                stage.panSubmitCaptcha("", text);
                                text = "";
                            }
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: "请输入图中验证码"
                            color: tokens.textMuted; font: captchaInput.font
                            visible: !captchaInput.text && !captchaInput.activeFocus
                        }
                    }
                }

                Row {
                    anchors.right: parent.right; spacing: 10
                    Rectangle {
                        width: 82; height: 34; radius: 17
                        color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                        Text {
                            anchors.centerIn: parent; text: "取消"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                        }
                        MouseArea {
                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                captchaInput.text = "";
                                stage.panAuthClose();
                            }
                        }
                    }
                    Rectangle {
                        width: 96; height: 34; radius: 17
                        color: captchaInput.text.trim().length > 0 ? tokens.focusRing : tokens.cardSurface
                        opacity: captchaInput.text.trim().length > 0 ? 1.0 : 0.45
                        Text {
                            anchors.centerIn: parent; text: "提交验证码"
                            color: captchaInput.text.trim().length > 0 ? tokens.actionText : tokens.textMuted
                            font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.Bold
                        }
                        MouseArea {
                            anchors.fill: parent
                            enabled: captchaInput.text.trim().length > 0
                            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                            onClicked: {
                                stage.panSubmitCaptcha("", captchaInput.text);
                                captchaInput.text = "";
                            }
                        }
                    }
                }
            }

            // QR Refresh Button
            Row {
                visible: stage.panAuthMode === "qr"
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 12
                Rectangle {
                    width: 126; height: 36; radius: 18
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent; text: "换一张二维码"
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: stage.panAuthRefresh()
                    }
                }
            }
        }
    }
}
