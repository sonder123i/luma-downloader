import QtQuick

Item {
    id: historyRoot

    required property var tokens
    required property var stage
    readonly property var hModel: stage.historyArchiveModel

    Column {
        anchors.fill: parent
        spacing: 14

        // Top Filter & Refresh Strip
        Rectangle {
            width: parent.width
            height: 54
            radius: tokens.radiusContent
            color: tokens.isContrast ? "#0A0A0A" : Qt.rgba(tokens.stageBg1.r, tokens.stageBg1.g, tokens.stageBg1.b, tokens.isDay ? 0.90 : 0.76)
            border.width: 1; border.color: tokens.borderHairline

            Row {
                anchors.fill: parent
                anchors.leftMargin: 14; anchors.rightMargin: 14
                spacing: 10

                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.min(240, Math.max(150, historyRoot.width * 0.24))
                    height: 34; radius: tokens.radiusControl
                    color: tokens.stageBg2
                    border.width: 1; border.color: hSearchInput.activeFocus ? tokens.focusRing : tokens.borderHairline
                    TextInput {
                        id: hSearchInput
                        anchors.fill: parent; anchors.margins: 8
                        verticalAlignment: TextInput.AlignVCenter
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                        text: hModel.query
                        onTextChanged: hModel.query = text
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: "搜索历史标题/域名/路径 (Ctrl+F)"
                            color: tokens.textMuted; font: hSearchInput.font
                            visible: !hSearchInput.text && !hSearchInput.activeFocus
                        }
                    }
                }

                // File Presence Filters
                Row {
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6
                    Repeater {
                        model: [
                            { key: "all", label: "全部 (" + hModel.totalCount + ")" },
                            { key: "present", label: "已有本地文件" },
                            { key: "missing", label: "含缺失/移动" }
                        ]
                        delegate: Rectangle {
                            required property var modelData
                            width: hfLbl.width + 18; height: 30; radius: 15
                            color: hModel.fileFilter === modelData.key ? tokens.focusRing : tokens.cardSurface
                            border.width: 1; border.color: hModel.fileFilter === modelData.key ? tokens.focusRing : tokens.borderHairline
                            Text {
                                id: hfLbl; anchors.centerIn: parent; text: modelData.label
                                color: hModel.fileFilter === modelData.key ? (tokens.isDay ? "#FFFFFF" : "#07101F") : tokens.textPrimary
                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.DemiBold
                                font.features: ({ "tnum": 1 })
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: hModel.fileFilter = modelData.key
                            }
                        }
                    }
                }

                Item { width: Math.max(8, parent.width - 590); height: 1 }

                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 68; height: 32; radius: 16
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent; text: "刷新"
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: stage.historyRefresh()
                    }
                }
            }
        }

        // Empty State
        Rectangle {
            visible: hModel.visibleCount === 0
            width: parent.width
            height: parent.height - 68
            radius: tokens.radiusContent
            color: tokens.cardSurface
            border.width: 1; border.color: tokens.borderHairline

            Column {
                anchors.centerIn: parent
                spacing: 12
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "暂无匹配的历史胶片档案"
                    color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeTitle; font.weight: Font.DemiBold
                }
                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 210; height: 36; radius: 18
                    color: tokens.focusRing
                    Text {
                        anchors.centerIn: parent; text: "载入校验通过与时间胶片样例"
                        color: tokens.isDay ? "#FFFFFF" : "#07101F"
                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.Bold
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: stage.loadFixture("queue-verified")
                    }
                }
            }
        }

        // Time Filmstrip Master-Detail Layout
        Row {
            visible: hModel.visibleCount > 0
            width: parent.width
            height: parent.height - 68
            spacing: 16

            // Left Deduplicated Filmstrip Frame List
            ListView {
                id: filmList
                width: Math.min(360, Math.max(270, parent.width * 0.34))
                height: parent.height
                clip: true
                spacing: 10
                model: hModel

                delegate: Rectangle {
                    id: filmFrame
                    required property string historyId
                    required property string source
                    required property string sourceLabel
                    required property string displayTitle
                    required property string reopenDisplay
                    required property string lastParsedText
                    required property string statusText
                    required property int presentCount
                    required property int missingCount
                    required property bool hasMissing
                    required property bool active

                    readonly property color sColor: tokens.sourceColor("src-" + filmFrame.source)

                    width: filmList.width
                    height: 104
                    radius: tokens.radiusContent
                    color: active ? Qt.rgba(sColor.r, sColor.g, sColor.b, 0.16) : tokens.cardSurface
                    border.width: active ? 2 : 1
                    border.color: active ? sColor : tokens.borderHairline

                    // Subtle Sprocket Frame Perforations on Left Edge
                    Column {
                        anchors.left: parent.left; anchors.leftMargin: 6; anchors.verticalCenter: parent.verticalCenter
                        spacing: 6
                        Repeater {
                            model: 5
                            delegate: Rectangle {
                                width: 4; height: 8; radius: 2
                                color: Qt.rgba(filmFrame.sColor.r, filmFrame.sColor.g, filmFrame.sColor.b, 0.45)
                            }
                        }
                    }

                    Column {
                        anchors.fill: parent
                        anchors.leftMargin: 20; anchors.rightMargin: 12; anchors.topMargin: 10; anchors.bottomMargin: 10
                        spacing: 5

                        Row {
                            width: parent.width; spacing: 8
                            Rectangle {
                                width: hsTag.width + 12; height: 20; radius: 10
                                color: Qt.rgba(filmFrame.sColor.r, filmFrame.sColor.g, filmFrame.sColor.b, 0.22)
                                Text {
                                    id: hsTag; anchors.centerIn: parent; text: filmFrame.sourceLabel
                                    color: filmFrame.sColor; font.family: tokens.fontFamily; font.pixelSize: 10; font.weight: Font.Bold
                                }
                            }
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: filmFrame.lastParsedText
                                color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                font.features: ({ "tnum": 1 })
                            }
                        }

                        Text {
                            width: parent.width
                            text: filmFrame.displayTitle
                            color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeBody; font.weight: Font.DemiBold
                            elide: Text.ElideRight
                        }

                        Text {
                            width: parent.width
                            text: filmFrame.statusText + " · 存在 " + filmFrame.presentCount + (filmFrame.missingCount > 0 ? (" · 缺失 " + filmFrame.missingCount) : "")
                            color: filmFrame.hasMissing ? tokens.stateWarning : tokens.stateVerified
                            font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.features: ({ "tnum": 1 })
                            elide: Text.ElideRight
                        }
                    }

                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            stage.selectedHistoryId = filmFrame.historyId;
                            stage.setFocusRegion("history");
                        }
                    }
                }
            }

            // Right Active Record File & Action Sheet
            Item {
                width: parent.width - filmList.width - 16
                height: parent.height

                Repeater {
                    model: hModel
                    delegate: Rectangle {
                        id: detailSheet
                        required property string historyId
                        required property string sourceLabel
                        required property string displayTitle
                        required property string reopenDisplay
                        required property bool canReopen
                        required property string statusText
                        required property string lastParsedText
                        required property var files
                        required property bool active

                        visible: active
                        anchors.fill: parent
                        radius: tokens.radiusContent
                        color: tokens.isContrast ? "#0A0A0A" : Qt.rgba(tokens.stageBg1.r, tokens.stageBg1.g, tokens.stageBg1.b, tokens.isDay ? 0.92 : 0.78)
                        border.width: 1; border.color: tokens.borderHairline

                        Column {
                            anchors.fill: parent
                            anchors.margins: 18
                            spacing: 14

                            Row {
                                width: parent.width; spacing: 12
                                Column {
                                    width: parent.width - 140
                                    spacing: 4
                                    Text {
                                        width: parent.width
                                        text: detailSheet.displayTitle
                                        color: tokens.textPrimary; font.family: tokens.fontFamily
                                        font.pixelSize: tokens.typeDisplay; font.weight: Font.Bold
                                        elide: Text.ElideRight
                                    }
                                    Text {
                                        width: parent.width
                                        text: detailSheet.sourceLabel + " · " + detailSheet.reopenDisplay + " · 解析于 " + detailSheet.lastParsedText
                                        color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                        font.features: ({ "tnum": 1 }); elide: Text.ElideRight
                                    }
                                }
                                Rectangle {
                                    visible: detailSheet.canReopen
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 124; height: 38; radius: 19
                                    color: tokens.focusRing
                                    Text {
                                        anchors.centerIn: parent; text: "重开来源工作区"
                                        color: tokens.isDay ? "#FFFFFF" : "#07101F"
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.Bold
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.historyReopen(detailSheet.historyId)
                                    }
                                }
                            }

                            Text {
                                text: "关联本地文件（" + detailSheet.statusText + "）"
                                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                            }

                            ListView {
                                width: parent.width
                                height: parent.height - 110
                                clip: true
                                spacing: 10
                                model: detailSheet.files || []

                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool isPresent: modelData.status === "present"
                                    readonly property bool isMissing: modelData.status === "missing"

                                    width: parent ? parent.width : 400
                                    height: 80
                                    radius: tokens.radiusControl
                                    color: tokens.stageBg2
                                    border.width: 1; border.color: isPresent ? tokens.borderHairline : tokens.stateWarning

                                    Row {
                                        anchors.fill: parent; anchors.margins: 12; spacing: 10

                                        Column {
                                            width: parent.width - 260
                                            anchors.verticalCenter: parent.verticalCenter
                                            spacing: 3
                                            Row {
                                                width: parent.width; spacing: 8
                                                Text {
                                                    text: modelData.name
                                                    color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeBody; font.weight: Font.DemiBold
                                                }
                                                Rectangle {
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    width: fsTxt.width + 14; height: 20; radius: 10
                                                    color: isPresent
                                                           ? Qt.rgba(tokens.stateVerified.r, tokens.stateVerified.g, tokens.stateVerified.b, 0.18)
                                                           : Qt.rgba(tokens.stateWarning.r, tokens.stateWarning.g, tokens.stateWarning.b, 0.22)
                                                    Text {
                                                        id: fsTxt; anchors.centerIn: parent; text: modelData.statusText
                                                        color: isPresent ? tokens.stateVerified : tokens.stateWarning
                                                        font.family: tokens.fontFamily; font.pixelSize: 10; font.weight: Font.Bold
                                                    }
                                                }
                                            }
                                            Text {
                                                width: parent.width
                                                text: modelData.path + (modelData.sizeBytes >= 0 ? (" · " + tokens.formatBytes(modelData.sizeBytes)) : "")
                                                color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                                font.features: ({ "tnum": 1 }); elide: Text.ElideMiddle
                                            }
                                        }

                                        Row {
                                            anchors.verticalCenter: parent.verticalCenter
                                            spacing: 6

                                            Rectangle {
                                                visible: Boolean(modelData.canOpen)
                                                width: 68; height: 32; radius: 16
                                                color: tokens.focusRing
                                                Text {
                                                    anchors.centerIn: parent; text: "打开文件"
                                                    color: tokens.isDay ? "#FFFFFF" : "#07101F"; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.Bold
                                                }
                                                MouseArea {
                                                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                                    onClicked: stage.historyOpenFile(detailSheet.historyId, modelData.taskId)
                                                }
                                            }
                                            Rectangle {
                                                visible: Boolean(modelData.canCopyPath)
                                                width: 68; height: 32; radius: 16
                                                color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                                                Text {
                                                    anchors.centerIn: parent; text: "复制路径"
                                                    color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                                }
                                                MouseArea {
                                                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                                    onClicked: stage.historyCopyPath(detailSheet.historyId, modelData.taskId)
                                                }
                                            }
                                            Rectangle {
                                                visible: Boolean(modelData.canRelocate)
                                                width: 96; height: 32; radius: 16
                                                color: tokens.stateWarning
                                                Text {
                                                    anchors.centerIn: parent; text: "重新定位文件"
                                                    color: "#0B1020"; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.Bold
                                                }
                                                MouseArea {
                                                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                                    onClicked: stage.historyRelocate(detailSheet.historyId, modelData.taskId)
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
