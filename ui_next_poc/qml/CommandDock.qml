import QtQuick

Item {
    id: dockRoot

    required property var tokens
    required property var stage
    property Item backdropSource: null

    readonly property bool expanded: stage.commandDockExpanded
    readonly property real dockWidth: Math.min(680, Math.max(420, parent.width * 0.56))

    width: dockWidth
    height: expanded ? 204 : 52

    Behavior on height {
        enabled: !tokens.isSafe
        SpringAnimation { spring: 3.8; damping: 0.42 }
    }

    GlassSurface {
        id: dockGlass
        anchors.fill: parent
        tokens: dockRoot.tokens
        backdropSource: dockRoot.backdropSource
        panelRadius: dockRoot.expanded ? tokens.radiusGlass : 26
        enableShadow: true
        customBorder: (inputField.activeFocus || dockInputArea.activeFocus) ? tokens.focusRing : "transparent"

        Column {
            anchors.fill: parent
            anchors.leftMargin: 16
            anchors.rightMargin: 12
            anchors.topMargin: 8
            anchors.bottomMargin: 8
            spacing: 8

            // Collapsed single-line bar OR top header row of expanded drawer
            Row {
                width: parent.width
                height: 36
                spacing: 10

                // Optical Sparkle Emblem (pure geometry diamond star: never hits missing-glyph boxes)
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 28; height: 28; radius: 14
                    color: Qt.rgba(tokens.focusRing.r, tokens.focusRing.g, tokens.focusRing.b, 0.18)
                    border.width: 1
                    border.color: Qt.rgba(tokens.focusRing.r, tokens.focusRing.g, tokens.focusRing.b, 0.45)

                    Canvas {
                        anchors.centerIn: parent
                        width: 14; height: 14
                        onPaint: {
                            var ctx = getContext("2d");
                            ctx.clearRect(0, 0, width, height);
                            ctx.fillStyle = tokens.focusRing;
                            ctx.beginPath();
                            ctx.moveTo(7, 1);
                            ctx.lineTo(9, 5);
                            ctx.lineTo(13, 7);
                            ctx.lineTo(9, 9);
                            ctx.lineTo(7, 13);
                            ctx.lineTo(5, 9);
                            ctx.lineTo(1, 7);
                            ctx.lineTo(5, 5);
                            ctx.closePath();
                            ctx.fill();
                        }
                    }
                }

                // Collapsed Single-Line Quick Input
                TextInput {
                    id: inputField
                    visible: !dockRoot.expanded
                    width: parent.width - 170
                    anchors.verticalCenter: parent.verticalCenter
                    color: tokens.textPrimary
                    selectionColor: tokens.focusRing
                    font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeBody
                    clip: true

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "粘贴任意链接、提取码文案、磁力或网盘分享（Ctrl+L）"
                        color: tokens.textMuted
                        font: inputField.font
                        visible: !inputField.text && !inputField.activeFocus
                        elide: Text.ElideRight
                        width: parent.width
                    }

                    onActiveFocusChanged: {
                        if (activeFocus) {
                            stage.setFocusRegion("dock");
                        }
                    }

                    Keys.onPressed: function(ev) {
                        if ((ev.key === Qt.Key_Return || ev.key === Qt.Key_Enter)) {
                            if (inputField.text.trim().length > 0) {
                                stage.submitMixedText(inputField.text);
                                inputField.text = "";
                            } else {
                                stage.commandDockExpanded = true;
                            }
                            ev.accepted = true;
                        }
                    }
                }

                Text {
                    visible: dockRoot.expanded
                    width: parent.width - 170
                    anchors.verticalCenter: parent.verticalCenter
                    text: "多行混合输入工作区 · 支持同时粘贴链接与提取码"
                    color: tokens.textSecondary
                    font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeMeta
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }

                // Expand / Collapse multiline drawer toggle
                Rectangle {
                    id: expandBtn
                    anchors.verticalCenter: parent.verticalCenter
                    width: 44; height: 32; radius: 16
                    color: expandMouse.containsMouse ? Qt.rgba(tokens.textPrimary.r, tokens.textPrimary.g, tokens.textPrimary.b, 0.14) : "transparent"
                    border.width: 1; border.color: tokens.borderHairline

                    Text {
                        anchors.centerIn: parent
                        text: dockRoot.expanded ? "收起" : "多行"
                        color: tokens.textSecondary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMeta
                    }

                    MouseArea {
                        id: expandMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            stage.commandDockExpanded = !stage.commandDockExpanded;
                            if (stage.commandDockExpanded) {
                                if (inputField.text.length > 0 && dockInputArea.text.length === 0) {
                                    dockInputArea.text = inputField.text;
                                    inputField.text = "";
                                }
                                dockInputArea.forceActiveFocus();
                            }
                        }
                    }
                }

                // Primary Parse Action Pill
                Rectangle {
                    id: parseBtn
                    anchors.verticalCenter: parent.verticalCenter
                    width: 72; height: 34; radius: 17
                    color: parseMouse.pressed ? Qt.darker(tokens.focusRing, 1.15) : tokens.focusRing
                    scale: parseMouse.pressed ? 0.96 : 1.0
                    Behavior on scale {
                        enabled: !tokens.isSafe
                        SpringAnimation { spring: 5.0; damping: 0.40 }
                    }

                    Text {
                        anchors.centerIn: parent
                        text: "解析"
                        color: tokens.isDay ? "#FFFFFF" : "#07101F"
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeBody
                        font.weight: Font.Bold
                    }

                    MouseArea {
                        id: parseMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            var payload = dockRoot.expanded ? dockInputArea.text : inputField.text;
                            if (payload.trim().length > 0) {
                                stage.submitMixedText(payload);
                                inputField.text = "";
                                dockInputArea.text = "";
                            } else {
                                stage.submitMixedText("bilibili BV0000000001 提取码 mock88\nquark pan.quark.cn/s/mock01\ninvalid line test");
                            }
                        }
                    }
                }
            }

            // Expanded Multiline Input Drawer
            Rectangle {
                visible: dockRoot.expanded
                width: parent.width - 4
                height: 102
                radius: tokens.radiusContent
                color: tokens.isContrast ? "#000000" : (tokens.isDay ? "#F3F6FC" : "#990A0E1C")
                border.width: 1
                border.color: dockInputArea.activeFocus ? tokens.focusRing : tokens.borderHairline

                Flickable {
                    id: editorFlick
                    anchors.fill: parent
                    anchors.margins: 10
                    contentWidth: width
                    contentHeight: Math.max(height, dockInputArea.paintedHeight + 4)
                    clip: true

                    TextEdit {
                        id: dockInputArea
                        width: editorFlick.width
                        height: Math.max(editorFlick.height, paintedHeight + 4)
                        wrapMode: TextEdit.Wrap
                        color: tokens.textPrimary
                        selectionColor: tokens.focusRing
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeBody
                        Text {
                            width: parent.width
                            wrapMode: Text.Wrap
                            text: "支持一次粘贴多行：视频链接、B站/YouTube合集、百度/夸克/123分享（含提取码一行）、BT磁力、异常文本自动隔离..."
                            color: tokens.textMuted
                            font: dockInputArea.font
                            visible: !dockInputArea.text && !dockInputArea.activeFocus
                        }
                        onActiveFocusChanged: {
                            if (activeFocus) stage.setFocusRegion("dock");
                        }
                    }
                }
            }

            // Expanded Footer Tools
            Row {
                visible: dockRoot.expanded
                width: parent.width - 4
                height: 32
                spacing: 8

                Rectangle {
                    width: sampleLbl.width + 20; height: 28; radius: 14
                    color: Qt.rgba(tokens.textPrimary.r, tokens.textPrimary.g, tokens.textPrimary.b, 0.08)
                    border.width: 1; border.color: tokens.borderHairline
                    Text {
                        id: sampleLbl
                        anchors.centerIn: parent
                        text: "填充混合样例（B站+提取码+夸克+无效行）"
                        color: tokens.textSecondary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMeta
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: dockInputArea.text = "bilibili.com/video/BV0000000001 提取码 mk88\npan.quark.cn/s/mock001\n这段文字不是有效链接"
                    }
                }

                Rectangle {
                    width: importLbl.width + 18; height: 28; radius: 14
                    color: "transparent"
                    border.width: 1; border.color: tokens.borderHairline
                    Text {
                        id: importLbl
                        anchors.centerIn: parent
                        text: "导入 .torrent / 文本 (Ctrl+I)"
                        color: tokens.textSecondary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMeta
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: stage.handleKey("I", "Ctrl")
                    }
                }

                Item { width: Math.max(10, parent.width - sampleLbl.width - importLbl.width - 140); height: 1 }

                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Ctrl+Enter 解析"
                    color: tokens.textMuted
                    font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeMicro
                }
            }
        }
    }

    // Clipboard Offer Pill tucked gracefully below dock (collapsed only so expanded drawer doesn't stack)
    GlassSurface {
        visible: stage.clipboardOfferVisible && !dockRoot.expanded
        anchors.top: dockGlass.bottom
        anchors.topMargin: 8
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(dockRoot.width, offerRow.width + 28)
        height: 40
        tokens: dockRoot.tokens
        backdropSource: dockRoot.backdropSource
        panelRadius: 20

        Row {
            id: offerRow
            anchors.centerIn: parent
            spacing: 10

            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: "剪贴板识别：" + stage.clipboardOfferPreview
                color: tokens.textPrimary
                font.family: tokens.fontFamily
                font.pixelSize: tokens.typeMeta
            }

            Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                width: 68; height: 26; radius: 13
                color: tokens.focusRing
                Text {
                    anchors.centerIn: parent
                    text: "一键导入"
                    color: tokens.isDay ? "#FFFFFF" : "#07101F"
                    font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeMicro
                    font.weight: Font.Bold
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: stage.acceptClipboardOffer()
                }
            }

            Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                width: 44; height: 26; radius: 13
                color: "transparent"
                border.width: 1; border.color: tokens.borderHairline
                Text {
                    anchors.centerIn: parent
                    text: "忽略"
                    color: tokens.textSecondary
                    font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeMicro
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: stage.dismissClipboardOffer()
                }
            }
        }
    }
}
