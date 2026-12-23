import QtQuick

Item {
    id: queueRoot

    required property var tokens
    required property var stage
    readonly property var qModel: stage.downloadQueueModel

    Column {
        anchors.fill: parent
        spacing: 14

        // Top Filter & Batch Strip (zero 7-button bottom wall, zero QSpinBox!)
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

                // Search input
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.min(220, Math.max(140, queueRoot.width * 0.22))
                    height: 34; radius: tokens.radiusControl
                    color: tokens.stageBg2
                    border.width: 1; border.color: qSearchInput.activeFocus ? tokens.focusRing : tokens.borderHairline
                    TextInput {
                        id: qSearchInput
                        anchors.fill: parent; anchors.margins: 8
                        verticalAlignment: TextInput.AlignVCenter
                        color: tokens.textPrimary
                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                        text: qModel.query
                        onTextChanged: qModel.query = text
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: "筛选任务名称 (Ctrl+F)"
                            color: tokens.textMuted; font: qSearchInput.font
                            visible: !qSearchInput.text && !qSearchInput.activeFocus
                        }
                    }
                }

                // Status Filter Pills
                Row {
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6
                    Repeater {
                        model: [
                            { key: "all", label: "全部 (" + qModel.totalCount + ")" },
                            { key: "running", label: "进行中 (" + qModel.activeCount + ")" },
                            { key: "paused", label: "已暂停 (" + qModel.pausedCount + ")" },
                            { key: "failed", label: "失败 (" + qModel.failedCount + ")" },
                            { key: "completed", label: "已完成 (" + qModel.completedCount + ")" }
                        ]
                        delegate: Rectangle {
                            required property var modelData
                            width: sLbl.width + 18; height: 30; radius: 15
                            color: qModel.statusFilter === modelData.key ? tokens.focusRing : tokens.cardSurface
                            border.width: 1; border.color: qModel.statusFilter === modelData.key ? tokens.focusRing : tokens.borderHairline
                            Text {
                                id: sLbl; anchors.centerIn: parent
                                text: modelData.label
                                color: qModel.statusFilter === modelData.key ? (tokens.isDay ? "#FFFFFF" : "#07101F") : tokens.textPrimary
                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                font.weight: Font.DemiBold; font.features: ({ "tnum": 1 })
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: qModel.statusFilter = modelData.key
                            }
                        }
                    }
                }

                Item { width: Math.max(4, parent.width - 780); height: 1 }

                // Batch Pause/Resume & Retry Failed
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 96; height: 32; radius: 16
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent; text: "全部暂停/继续"
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: stage.toggleBatch()
                    }
                }

                Rectangle {
                    visible: qModel.retryableFailedCount > 0
                    anchors.verticalCenter: parent.verticalCenter
                    width: rfLbl.width + 20; height: 32; radius: 16
                    color: tokens.stateError
                    Text {
                        id: rfLbl; anchors.centerIn: parent
                        text: "重试失败项 (" + qModel.retryableFailedCount + ")"
                        color: "#0B1020"; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                        font.weight: Font.Bold; font.features: ({ "tnum": 1 })
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: stage.retryFailedTasks()
                    }
                }
            }
        }

        // Empty Queue Guidance
        Rectangle {
            visible: qModel.visibleCount === 0
            width: parent.width
            height: parent.height - 68
            radius: tokens.radiusContent
            color: tokens.cardSurface
            border.width: 1; border.color: tokens.borderHairline
            Column {
                anchors.centerIn: parent
                spacing: 10
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "当前筛选下暂无下载任务"
                    color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeTitle; font.weight: Font.DemiBold
                }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 10
                    Repeater {
                        model: [
                            { id: "youtube-playlist", title: "载入进行中波形任务" },
                            { id: "queue-failed-retry", title: "载入失败诊断与配额重试" },
                            { id: "queue-verified", title: "载入校验通过成品" }
                        ]
                        delegate: Rectangle {
                            required property var modelData
                            width: qChip.width + 22; height: 34; radius: 17
                            color: tokens.stageBg2; border.width: 1; border.color: tokens.focusRing
                            Text {
                                id: qChip; anchors.centerIn: parent; text: modelData.title
                                color: tokens.focusRing; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: stage.loadFixture(modelData.id)
                            }
                        }
                    }
                }
            }
        }

        // Task Cards ListView
        ListView {
            id: queueList
            visible: qModel.visibleCount > 0
            width: parent.width
            height: parent.height - 68
            clip: true
            spacing: 12
            model: qModel

            delegate: Rectangle {
                id: queueRowDelegate
                required property string taskKey
                required property string provider
                required property string providerLabel
                required property string lane
                required property string name
                required property string status
                required property string statusLabel
                required property string statusText
                required property real progress
                required property string progressText
                required property string transferText
                required property string quality
                required property string operationLabel
                required property string locationText
                required property int priority
                required property bool verified
                required property string errorText
                required property string errorCategory
                required property string errorHint
                required property string diagnosticText
                required property string recoveryText
                required property var retryAtMs
                required property var chunkMap
                required property var waveform
                required property var stages
                required property int mediaHeight
                required property string mediaCodec
                required property int mediaFps
                required property string dynamicRange
                required property bool canPause
                required property bool canResume
                required property bool canCancel
                required property bool canRetry
                required property bool canPrioritize
                required property bool canRemoveCompleted
                required property bool canRetryInDirectory
                required property bool canOpenLocation
                required property bool focused

                readonly property color stColor: tokens.statusColor(queueRowDelegate.verified ? "verified" : queueRowDelegate.status)
                readonly property string laneLabel: lane === "local" ? "本地视频轨" : (lane === "web" ? "网页直链轨" : "网盘/引擎轨")

                width: queueList.width
                height: cardInnerCol.implicitHeight + 28
                radius: tokens.radiusContent
                color: tokens.isContrast ? "#0A0A0A" : Qt.rgba(tokens.stageBg1.r, tokens.stageBg1.g, tokens.stageBg1.b, tokens.isDay ? 0.94 : 0.80)
                border.width: focused ? 2 : 1
                border.color: focused ? tokens.focusRing : tokens.borderHairline

                Column {
                    id: cardInnerCol
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    anchors.margins: 14
                    spacing: 10

                    // Row 1: Title, Lane/Provider Badges, Progress & Inline Controls
                    Row {
                        width: parent.width
                        spacing: 10

                        Column {
                            width: parent.width - 330
                            spacing: 4

                            Row {
                                width: parent.width; spacing: 8
                                Rectangle {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: laneTxt.width + 14; height: 22; radius: 11
                                    color: Qt.rgba(tokens.sourceColor("src-" + queueRowDelegate.provider).r,
                                                   tokens.sourceColor("src-" + queueRowDelegate.provider).g,
                                                   tokens.sourceColor("src-" + queueRowDelegate.provider).b, 0.22)
                                    Text {
                                        id: laneTxt; anchors.centerIn: parent
                                        text: queueRowDelegate.laneLabel + " · " + queueRowDelegate.providerLabel
                                        color: tokens.sourceColor("src-" + queueRowDelegate.provider)
                                        font.family: tokens.fontFamily; font.pixelSize: 10; font.weight: Font.Bold
                                    }
                                }

                                Rectangle {
                                    visible: queueRowDelegate.priority > 0
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 40; height: 22; radius: 11
                                    color: Qt.rgba(tokens.stateWarning.r, tokens.stateWarning.g, tokens.stateWarning.b, 0.24)
                                    Text {
                                        anchors.centerIn: parent; text: "优先"
                                        color: tokens.stateWarning; font.family: tokens.fontFamily; font.pixelSize: 10; font.weight: Font.Bold
                                    }
                                }

                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: Math.max(120, parent.width - laneTxt.width - 80)
                                    text: queueRowDelegate.name
                                    color: tokens.textPrimary
                                    font.family: tokens.fontFamily; font.pixelSize: tokens.typeTitle; font.weight: Font.DemiBold
                                    elide: Text.ElideRight
                                }
                            }

                            Text {
                                width: parent.width
                                text: queueRowDelegate.statusText + (queueRowDelegate.quality ? (" · " + queueRowDelegate.quality) : "") + (queueRowDelegate.transferText ? (" · " + queueRowDelegate.transferText) : "")
                                color: queueRowDelegate.status === "failed" ? tokens.stateError : tokens.textSecondary
                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                font.features: ({ "tnum": 1 })
                                elide: Text.ElideRight
                            }
                        }

                        // Right Progress & Controls Cluster
                        Row {
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 8

                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: queueRowDelegate.progressText
                                color: queueRowDelegate.stColor
                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeTitle; font.weight: Font.Bold
                                font.features: ({ "tnum": 1 })
                            }

                            Repeater {
                                model: [
                                    { act: "pause", lbl: "暂停", vis: queueRowDelegate.canPause, hl: true },
                                    { act: "resume", lbl: "继续", vis: queueRowDelegate.canResume && queueRowDelegate.status !== "failed", hl: true },
                                    { act: "retry", lbl: "重试", vis: queueRowDelegate.canRetry && queueRowDelegate.status === "failed", hl: true },
                                    { act: "retryDir", lbl: "换目录", vis: queueRowDelegate.canRetryInDirectory, hl: false },
                                    { act: "prio", lbl: queueRowDelegate.priority > 0 ? "取消优先" : "置顶", vis: queueRowDelegate.canPrioritize, hl: false },
                                    { act: "loc", lbl: "位置", vis: queueRowDelegate.canOpenLocation, hl: false },
                                    { act: "cancel", lbl: "取消", vis: queueRowDelegate.canCancel, hl: false },
                                    { act: "remove", lbl: "移出", vis: queueRowDelegate.canRemoveCompleted, hl: false }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    visible: modelData.vis
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: bTxt.width + 18; height: 32; radius: 16
                                    color: modelData.hl ? tokens.focusRing : tokens.cardSurface
                                    border.width: modelData.hl ? 0 : 1; border.color: tokens.borderHairline
                                    Text {
                                        id: bTxt; anchors.centerIn: parent; text: modelData.lbl
                                        color: modelData.hl ? (tokens.isDay ? "#FFFFFF" : "#07101F") : tokens.textPrimary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.DemiBold
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: {
                                            stage.setSelectedTask(queueRowDelegate.taskKey);
                                            if (modelData.act === "pause") stage.pauseTask(queueRowDelegate.taskKey);
                                            else if (modelData.act === "resume") stage.resumeTask(queueRowDelegate.taskKey);
                                            else if (modelData.act === "retry") stage.retryTask(queueRowDelegate.taskKey);
                                            else if (modelData.act === "retryDir") stage.retryTaskInDirectory(queueRowDelegate.taskKey);
                                            else if (modelData.act === "prio") stage.setTaskPriority(queueRowDelegate.taskKey, queueRowDelegate.priority > 0 ? 0 : 1);
                                            else if (modelData.act === "loc") stage.openSaveLocation(queueRowDelegate.taskKey);
                                            else if (modelData.act === "cancel") stage.cancelTask(queueRowDelegate.taskKey);
                                            else if (modelData.act === "remove") stage.removeCompletedTask(queueRowDelegate.taskKey);
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // Row 2: Honest Energy Waveform & ChunkMap (hidden cleanly if empty!)
                    DownloadWaveformCanvas {
                        visible: (queueRowDelegate.waveform && queueRowDelegate.waveform.length > 0) || (queueRowDelegate.chunkMap && queueRowDelegate.chunkMap.length > 0)
                        width: parent.width
                        tokens: queueRoot.tokens
                        waveform: queueRowDelegate.waveform
                        chunkMap: queueRowDelegate.chunkMap
                        strokeColor: queueRowDelegate.stColor
                        active: queueRowDelegate.status === "running"
                    }

                    // Row 3: 6-Node Stage LED Strip
                    StageLedStrip {
                        width: parent.width
                        tokens: queueRoot.tokens
                        stages: queueRowDelegate.stages
                        compact: false
                    }

                    // Row 4: Honest Recovery Note / Quota Auto-Retry / Sanitized Diagnostic Strip
                    Rectangle {
                        visible: queueRowDelegate.diagnosticText.length > 0 || queueRowDelegate.recoveryText.length > 0 || Number(queueRowDelegate.retryAtMs) > 0
                        width: parent.width
                        height: diagRow.implicitHeight + 14
                        radius: tokens.radiusControl
                        color: queueRowDelegate.errorText.length > 0
                               ? Qt.rgba(tokens.stateError.r, tokens.stateError.g, tokens.stateError.b, 0.12)
                               : Qt.rgba(tokens.focusRing.r, tokens.focusRing.g, tokens.focusRing.b, 0.10)
                        border.width: 1
                        border.color: queueRowDelegate.errorText.length > 0
                                      ? Qt.rgba(tokens.stateError.r, tokens.stateError.g, tokens.stateError.b, 0.36)
                                      : tokens.borderHairline

                        Row {
                            id: diagRow
                            anchors.fill: parent; anchors.margins: 7; spacing: 10

                            Column {
                                width: parent.width - (diagCopyBtn.visible ? 120 : 8)
                                spacing: 2
                                Text {
                                    visible: queueRowDelegate.errorCategory.length > 0
                                    width: parent.width; wrapMode: Text.Wrap
                                    text: "归类：" + queueRowDelegate.errorCategory + " · " + queueRowDelegate.errorHint
                                    color: tokens.stateError; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.Bold
                                }
                                Text {
                                    visible: queueRowDelegate.recoveryText.length > 0
                                    width: parent.width; wrapMode: Text.Wrap
                                    text: "恢复说明：" + queueRowDelegate.recoveryText
                                    color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                }
                                Text {
                                    visible: Number(queueRowDelegate.retryAtMs) > 0
                                    text: "已排入自动配额重试计划"
                                    color: tokens.stateWarning; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                }
                            }

                            Rectangle {
                                id: diagCopyBtn
                                visible: queueRowDelegate.diagnosticText.length > 0
                                anchors.verticalCenter: parent.verticalCenter
                                width: 106; height: 28; radius: 14
                                color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                                Text {
                                    anchors.centerIn: parent; text: "复制脱敏诊断"
                                    color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                }
                                MouseArea {
                                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                    onClicked: stage.copyDiagnostic(queueRowDelegate.taskKey)
                                }
                            }
                        }
                    }
                }

                MouseArea {
                    anchors.fill: parent
                    z: -1
                    onClicked: {
                        stage.setSelectedTask(queueRowDelegate.taskKey);
                        stage.setFocusRegion("queue");
                    }
                }
            }
        }
    }
}
