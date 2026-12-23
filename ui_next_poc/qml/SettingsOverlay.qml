import QtQuick

Item {
    id: settingsRoot

    required property var tokens
    required property var stage
    property Item backdropSource: null

    visible: stage.settingsOpen
    anchors.fill: parent

    Rectangle {
        anchors.fill: parent
        color: "#88050812"
        MouseArea {
            anchors.fill: parent
            onClicked: stage.closeSettings()
        }
    }

    GlassSurface {
        anchors.centerIn: parent
        width: Math.min(680, parent.width - 40)
        height: Math.min(540, parent.height - 40)
        tokens: settingsRoot.tokens
        backdropSource: settingsRoot.backdropSource
        panelRadius: tokens.radiusGlass
        enableShadow: true

        MouseArea { anchors.fill: parent } // Prevent click-through close

        Column {
            anchors.fill: parent; anchors.margins: 22; spacing: 16

            Row {
                width: parent.width; height: 36
                Text {
                    width: parent.width - 70; anchors.verticalCenter: parent.verticalCenter
                    text: "舞台视觉、渲染档与场景预览设置 (Ctrl+,)"
                    color: tokens.textPrimary; font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeTitle; font.weight: Font.Bold
                }
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 64; height: 32; radius: 16
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent; text: "关闭"
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: stage.closeSettings()
                    }
                }
            }

            Flickable {
                width: parent.width
                height: parent.height - 52
                contentWidth: width
                contentHeight: setCol.implicitHeight + 10
                clip: true

                Column {
                    id: setCol
                    width: parent.width
                    spacing: 16

                    // 1. Theme Tier Switcher
                    Column {
                        width: parent.width; spacing: 8
                        Text {
                            text: "主题档 (themeTier)"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Row {
                            width: parent.width; spacing: 10
                            Repeater {
                                model: [
                                    { key: "night", label: "深邃夜幕 (night)" },
                                    { key: "day", label: "浅色日光 (day)" },
                                    { key: "contrast", label: "纯黑高对比 (contrast)" }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: stage.themeTier === modelData.key
                                    width: (parent.width - 20) / 3; height: 38; radius: 19
                                    color: sel ? tokens.focusRing : tokens.stageBg2
                                    border.width: 1; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Text {
                                        anchors.centerIn: parent; text: modelData.label
                                        color: sel ? (tokens.isDay ? "#FFFFFF" : "#07101F") : tokens.textPrimary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.setThemeTier(modelData.key)
                                    }
                                }
                            }
                        }
                    }

                    // 2. Render Tier Switcher + Runtime Diagnostics
                    Column {
                        width: parent.width; spacing: 8
                        Text {
                            text: "渲染性能降级档 (renderTier) · 当前后端：" + stage.graphicsApiName
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Row {
                            width: parent.width; spacing: 10
                            Repeater {
                                model: [
                                    { key: "full", label: "L0 全效玻璃 (full)" },
                                    { key: "balanced", label: "L1 低耗均衡 (balanced)" },
                                    { key: "safe", label: "L2 哑光降级 (safe)" }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: stage.renderTier === modelData.key
                                    width: (parent.width - 20) / 3; height: 38; radius: 19
                                    color: sel ? tokens.focusRing : tokens.stageBg2
                                    border.width: 1; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Text {
                                        anchors.centerIn: parent; text: modelData.label
                                        color: sel ? (tokens.isDay ? "#FFFFFF" : "#07101F") : tokens.textPrimary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.setRenderTier(modelData.key)
                                    }
                                }
                            }
                        }
                    }

                    // 3. Builtin Showcase Fixtures
                    Column {
                        width: parent.width; spacing: 8
                        Text {
                            text: "切换内置合成验收场景 (P3 Fixtures)"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Flow {
                            width: parent.width; spacing: 8
                            Repeater {
                                model: stage.availableFixtures
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: stage.activeFixtureId === modelData.id
                                    width: fxLbl.width + 22; height: 34; radius: 17
                                    color: sel ? Qt.rgba(tokens.focusRing.r, tokens.focusRing.g, tokens.focusRing.b, 0.24) : tokens.stageBg2
                                    border.width: 1; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Text {
                                        id: fxLbl; anchors.centerIn: parent; text: modelData.label
                                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: {
                                            stage.loadFixture(modelData.id);
                                            if (modelData.id.indexOf("pan-") === 0 || modelData.id === "mega") stage.navigate("pan");
                                            else if (modelData.id.indexOf("queue-") === 0) stage.navigate("queue");
                                            else stage.navigate("entry");
                                            stage.closeSettings();
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // 4. Hotkey Reference
                    Rectangle {
                        width: parent.width; height: hkCol.implicitHeight + 20
                        radius: tokens.radiusContent; color: tokens.stageBg2; border.width: 1; border.color: tokens.borderHairline
                        Column {
                            id: hkCol; anchors.fill: parent; anchors.margins: 10; spacing: 4
                            Text {
                                text: "键盘流快捷键"
                                color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.Bold
                            }
                            Text {
                                width: parent.width; wrapMode: Text.Wrap
                                text: "Ctrl+1..4 切换工作台/网盘/队列/历史 · Ctrl+L 唤出命令坞 · Ctrl+F 路由搜索 · Ctrl+I 导入 · Space 勾选/暂停/展开岛 · Enter/Ctrl+Enter 主操作 · Esc 逐层收起"
                                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                        }
                    }
                }
            }
        }
    }
}
