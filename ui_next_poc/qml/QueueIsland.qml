import QtQuick

Item {
    id: islandRoot

    required property var tokens
    required property var stage
    property Item backdropSource: null

    readonly property var summary: stage.islandSummary
    readonly property int totalActive: (summary.activeCount || 0) + (summary.queuedCount || 0)
    readonly property bool expanded: stage.islandExpanded
    readonly property bool hasAnyTask: stage.downloadQueueModel.totalCount > 0

    property int islandTab: 0  // 0 = active/queue, 1 = completed/history summary
    property real badgeScale: 1.0

    // Flight Ghost state for M6 shared-element animation
    property bool flightActive: false
    property real flightX: 0
    property real flightY: 0
    property real flightW: 120
    property real flightH: 68
    property real flightOpacity: 0.0

    width: expanded ? Math.min(720, Math.max(360, parent.width - 32)) : Math.min(410, Math.max(270, parent.width * 0.30))
    height: expanded ? Math.min(420, Math.max(230, parent.height * 0.52)) : 44

    Behavior on width {
        enabled: !tokens.isSafe
        SpringAnimation { spring: 3.4; damping: 0.42 }
    }
    Behavior on height {
        enabled: !tokens.isSafe
        SpringAnimation { spring: 3.2; damping: 0.42 }
    }

    Connections {
        target: stage
        function onEntryEnqueued(entryKey, taskKey) {
            if (tokens.isSafe) {
                badgeScale = 1.0;
                return;
            }
            // Start M6 3-phase shared-element thumbnail flight toward island center
            flightX = Math.max(40, (islandRoot.parent ? islandRoot.parent.width * 0.34 : 300));
            flightY = Math.max(120, (islandRoot.parent ? islandRoot.parent.height * 0.42 : 260));
            flightW = 144;
            flightH = 82;
            flightOpacity = 0.95;
            flightActive = true;
            flightAnim.restart();
            bumpAnim.restart();
        }
    }

    SequentialAnimation {
        id: bumpAnim
        NumberAnimation { target: islandRoot; property: "badgeScale"; to: 1.18; duration: 95; easing.type: Easing.OutQuad }
        SpringAnimation { target: islandRoot; property: "badgeScale"; to: 1.0; spring: 4.5; damping: 0.25 }
    }

    ParallelAnimation {
        id: flightAnim
        NumberAnimation { target: islandRoot; property: "flightX"; to: islandRoot.width * 0.5 - 24; duration: 265; easing.type: Easing.OutCubic }
        NumberAnimation { target: islandRoot; property: "flightY"; to: 12; duration: 265; easing.type: Easing.InOutCubic }
        NumberAnimation { target: islandRoot; property: "flightW"; to: 48; duration: 265; easing.type: Easing.OutCubic }
        NumberAnimation { target: islandRoot; property: "flightH"; to: 28; duration: 265; easing.type: Easing.OutCubic }
        NumberAnimation { target: islandRoot; property: "flightOpacity"; to: 0.0; duration: 280; easing.type: Easing.InQuad }
        onFinished: islandRoot.flightActive = false
    }

    // Shared Element Ghost Sprite (positioned relative to parent overlay)
    Rectangle {
        visible: islandRoot.flightActive
        x: islandRoot.flightX
        y: islandRoot.flightY
        width: islandRoot.flightW
        height: islandRoot.flightH
        radius: 12
        opacity: islandRoot.flightOpacity
        color: Qt.rgba(tokens.focusRing.r, tokens.focusRing.g, tokens.focusRing.b, 0.35)
        border.width: 2
        border.color: tokens.focusRing
    }

    GlassSurface {
        anchors.fill: parent
        tokens: islandRoot.tokens
        backdropSource: islandRoot.backdropSource
        panelRadius: islandRoot.expanded ? tokens.radiusGlass : 22
        enableShadow: true

        // Collapsed Pill View
        Item {
            anchors.fill: parent
            visible: !islandRoot.expanded

            Row {
                anchors.fill: parent
                anchors.leftMargin: 14
                anchors.rightMargin: 12
                spacing: 10

                // Pulsing Status Bead with M6 spring bump
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 22; height: 22; radius: 11
                    scale: islandRoot.badgeScale
                    color: (summary.failedCount || 0) > 0 && totalActive === 0
                           ? tokens.stateError
                           : (totalActive > 0 ? tokens.stateVerified : tokens.cardSurface)
                    border.width: 1
                    border.color: tokens.borderHairline

                    Text {
                        anchors.centerIn: parent
                        text: hasAnyTask ? (totalActive > 0 ? String(totalActive) : String(stage.downloadQueueModel.totalCount)) : "0"
                        color: (totalActive > 0 || (summary.failedCount || 0) > 0) ? "#0B1020" : tokens.textSecondary
                        font.family: tokens.fontFamily
                        font.pixelSize: 11
                        font.weight: Font.Bold
                        font.features: ({ "tnum": 1 })
                    }
                }

                // Live Telemetry Summary (tnum)
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.max(60, parent.width - 124)
                    text: !hasAnyTask
                          ? "队列岛空闲 · 就绪后飞入"
                          : (totalActive > 0
                             ? (summary.activeCount + " 进行中 · " + tokens.formatSpeed(summary.totalSpeed || 0))
                             : ((summary.failedCount || 0) > 0
                                ? (summary.failedCount + " 项需处理 · 点击查看")
                                : (stage.downloadQueueModel.completedCount + " 项已完成")))
                    color: tokens.textPrimary
                    font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeMeta
                    font.weight: Font.DemiBold
                    font.features: ({ "tnum": 1 })
                    elide: Text.ElideRight
                }

                // Expand pill button
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 64; height: 28; radius: 14
                    color: Qt.rgba(tokens.textPrimary.r, tokens.textPrimary.g, tokens.textPrimary.b, 0.08)
                    border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent
                        text: "展开"
                        color: tokens.textSecondary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMicro
                    }
                }
            }

            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                    stage.toggleIsland();
                    stage.setFocusRegion("island");
                }
            }
        }

        // Expanded Dual-Tab Optical Queue Island Panel
        Column {
            anchors.fill: parent
            anchors.margins: 16
            visible: islandRoot.expanded
            spacing: 12

            Row {
                width: parent.width
                height: 32
                spacing: 8

                Repeater {
                    model: ["活动与队列 (" + stage.downloadQueueModel.totalCount + ")", "最近档案 (" + stage.historyArchiveModel.visibleCount + ")"]
                    delegate: Rectangle {
                        required property string modelData
                        required property int index
                        width: Math.ceil(tabLbl.implicitWidth) + 28; height: 30; radius: 15
                        color: islandRoot.islandTab === index ? tokens.focusRing : tokens.cardSurface
                        border.width: 1; border.color: tokens.borderHairline
                        Text {
                            id: tabLbl
                            anchors.centerIn: parent
                            text: modelData
                            color: islandRoot.islandTab === index ? (tokens.isDay ? "#FFFFFF" : "#07101F") : tokens.textPrimary
                            font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMeta
                            font.weight: Font.DemiBold
                            font.features: ({ "tnum": 1 })
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: islandRoot.islandTab = index
                        }
                    }
                }

                Item { width: Math.max(8, parent.width - 420); height: 1 }

                Rectangle {
                    width: 84; height: 30; radius: 15
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent
                        text: "全页队列 ↗"
                        color: tokens.focusRing
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMicro
                        font.weight: Font.DemiBold
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            stage.setIslandExpanded(false);
                            stage.navigate("queue");
                        }
                    }
                }

                Rectangle {
                    width: 52; height: 30; radius: 15
                    color: "transparent"; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent
                        text: "收起"
                        color: tokens.textSecondary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMicro
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: stage.setIslandExpanded(false)
                    }
                }
            }

            // Tab 0: Live Queue Tasks inside Island
            ListView {
                visible: islandRoot.islandTab === 0
                width: parent.width
                height: parent.height - 44
                clip: true
                spacing: 8
                model: stage.downloadQueueModel

                delegate: Rectangle {
                    id: islandTaskDelegate
                    required property string taskKey
                    required property string name
                    required property string providerLabel
                    required property string status
                    required property string statusText
                    required property real progress
                    required property string progressText
                    required property string transferText
                    required property var waveform
                    required property var stages
                    required property bool canPause
                    required property bool canResume

                    width: parent ? parent.width : 500
                    height: 82
                    radius: tokens.radiusContent
                    color: tokens.stageBg2
                    border.width: 1; border.color: tokens.borderHairline

                    Row {
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 12

                        Column {
                            width: parent.width - 190
                            spacing: 4
                            Row {
                                width: parent.width
                                spacing: 8
                                Text {
                                    width: parent.width - 80
                                    text: islandTaskDelegate.name
                                    color: tokens.textPrimary
                                    font.family: tokens.fontFamily
                                    font.pixelSize: tokens.typeBody
                                    font.weight: Font.DemiBold
                                    elide: Text.ElideRight
                                }
                                Text {
                                    text: islandTaskDelegate.progressText
                                    color: tokens.focusRing
                                    font.family: tokens.fontFamily
                                    font.pixelSize: tokens.typeMeta
                                    font.features: ({ "tnum": 1 })
                                }
                            }
                            Text {
                                width: parent.width
                                text: islandTaskDelegate.providerLabel + " · " + (islandTaskDelegate.transferText.length > 0 ? islandTaskDelegate.transferText : islandTaskDelegate.statusText)
                                color: tokens.textSecondary
                                font.family: tokens.fontFamily
                                font.pixelSize: tokens.typeMicro
                                font.features: ({ "tnum": 1 })
                                elide: Text.ElideRight
                            }
                            StageLedStrip {
                                width: parent.width
                                tokens: islandRoot.tokens
                                stages: islandTaskDelegate.stages
                                compact: true
                            }
                        }

                        DownloadWaveformCanvas {
                            width: 110; height: 42
                            anchors.verticalCenter: parent.verticalCenter
                            tokens: islandRoot.tokens
                            waveform: islandTaskDelegate.waveform
                            chunkMap: []
                            active: islandTaskDelegate.status === "running"
                        }

                        Rectangle {
                            visible: canPause || canResume
                            anchors.verticalCenter: parent.verticalCenter
                            width: 56; height: 32; radius: 16
                            color: tokens.focusRing
                            Text {
                                anchors.centerIn: parent
                                text: canPause ? "暂停" : "继续"
                                color: "#0B1020"
                                font.family: tokens.fontFamily
                                font.pixelSize: tokens.typeMicro
                                font.weight: Font.Bold
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: canPause ? stage.pauseTask(taskKey) : stage.resumeTask(taskKey)
                            }
                        }
                    }
                }
            }

            // Tab 1: Quick History Summary inside Island
            ListView {
                visible: islandRoot.islandTab === 1
                width: parent.width
                height: parent.height - 44
                clip: true
                spacing: 8
                model: stage.historyArchiveModel

                delegate: Rectangle {
                    required property string historyId
                    required property string sourceLabel
                    required property string displayTitle
                    required property string statusText
                    width: parent ? parent.width : 500
                    height: 54
                    radius: tokens.radiusContent
                    color: tokens.stageBg2
                    border.width: 1; border.color: tokens.borderHairline

                    Row {
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 12
                        Column {
                            width: parent.width - 90
                            spacing: 2
                            Text {
                                width: parent.width; text: displayTitle; color: tokens.textPrimary
                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                                elide: Text.ElideRight
                            }
                            Text {
                                text: sourceLabel + " · " + statusText
                                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                        }
                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            width: 72; height: 30; radius: 15
                            color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                            Text {
                                anchors.centerIn: parent; text: "重开解析"
                                color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    stage.setIslandExpanded(false);
                                    stage.historyReopen(historyId);
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
