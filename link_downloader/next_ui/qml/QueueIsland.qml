import QtQuick

// Redesigned Optical Queue Island (inspired by Chrome/Safari download popovers,
// Arc and Dynamic Island): prioritizes active/needs-attention items, folds older
// completed items, supports one-click "clear completed" (hides from island only,
// never deletes files), drops dead waveform placeholders and 5-dot noise, and
// puts "Open folder" directly on completed rows.
Item {
    id: islandRoot

    required property var tokens
    required property var stage
    property Item backdropSource: null

    readonly property var summary: stage.islandSummary
    readonly property int totalActive: (stage.downloadQueueModel.activeCount || 0) + (stage.downloadQueueModel.queuedCount || 0)
    readonly property int failedCount: stage.downloadQueueModel.failedCount || 0
    readonly property int pausedCount: stage.downloadQueueModel.pausedCount || 0
    readonly property int attentionCount: totalActive + failedCount + pausedCount
    readonly property int completedCount: stage.downloadQueueModel.completedCount || 0
    readonly property bool expanded: stage.islandExpanded
    readonly property bool hasAnyTask: stage.downloadQueueModel.totalCount > 0

    objectName: "queueReceiptIsland"
    activeFocusOnTab: visible && !expanded
    Accessible.role: Accessible.Button
    Accessible.name: expanded ? "进入完整队列" : "展开下载队列"
    onExpandedChanged: {
        if (expanded) {
            forceActiveFocus(Qt.TabFocusReason)
            if (receiptKey) {
                islandTab = 0
                const idx = stage.downloadQueueModel.receiptRow(receiptKey)
                if (idx >= 0) taskList.positionViewAtIndex(idx, ListView.Contain)
            }
        }
        else if (activeFocus && !visible) focus = false
    }
    Keys.onEscapePressed: stage.setIslandExpanded(false)
    Keys.onReturnPressed: {
        if (expanded) {
            stage.setIslandExpanded(false)
            stage.navigate("queue")
        } else stage.toggleIsland()
    }
    Keys.onSpacePressed: stage.toggleIsland()
    Rectangle {
        anchors.fill: parent; radius: height / 2
        visible: islandRoot.activeFocus && !islandRoot.expanded
        color: "transparent"; border.width: 2; border.color: tokens.focusRing; z: 2
    }
    property int islandTab: 0  // 0 = active & recent queue, 1 = history summary
    property real badgeScale: 1.0
    property bool showAllCompleted: false

    readonly property int visibleCompletedTotal: {
        const _tot = stage.downloadQueueModel.totalCount
        const _c = completedCount
        const m = stage.downloadQueueModel
        if (!m || typeof m.completedTaskKeys !== "function")
            return _c
        return m.completedTaskKeys().length
    }
    readonly property bool hasClearableCompleted: completedCount > 0

    property string receiptKey: ""
    property real arrival: 0
    SequentialAnimation {
        id: arrivalAnim
        NumberAnimation { target: islandRoot; property: "arrival"; to: 1; duration: 140; easing.type: Easing.OutCubic }
        NumberAnimation { target: islandRoot; property: "arrival"; to: 0; duration: 360; easing.type: Easing.InOutQuad }
    }
    Rectangle {
        objectName: "receiptAccent"
        anchors.fill: parent; radius: islandRoot.expanded ? tokens.radiusPanel : height / 2
        color: "transparent"; border.width: 2; border.color: tokens.accentBlue
        opacity: islandRoot.arrival * 0.72
        z: 2
    }
    Timer { id: receipt; interval: 3000; onTriggered: islandRoot.receiptKey = "" }
    // Resolve only acknowledged tasks. Never infer a receipt from queue growth.
    Connections {
        target: stage
        function onEntryEnqueued(entryKey, taskKey) {
            islandRoot.receiptKey = taskKey
            receipt.restart()
            if (!tokens.isSafe) { bumpAnim.restart(); arrivalAnim.restart() }
        }
    }

    property real availableWidth: 410
    readonly property real desiredHeight: {
        if (!expanded) return 44
        if (islandTab === 1) return Math.min(460, Math.max(220, 88 + Math.max(1, Math.min(5, stage.historyArchiveModel.visibleCount)) * 62))
        const shownCompleted = showAllCompleted ? visibleCompletedTotal : Math.min(2, visibleCompletedTotal)
        const shown = Math.min(5, attentionCount + shownCompleted)
        if (shown <= 0) return 196
        return Math.min(460, Math.max(200, 68 + shown * 64 + (visibleCompletedTotal > 2 ? 32 : 0)))
    }
    width: expanded ? Math.min(680, Math.max(380, parent.width - 32)) : Math.min(availableWidth, 410, Math.max(270, parent.width * 0.30))
    height: desiredHeight

    Behavior on width {
        enabled: !tokens.isSafe
        NumberAnimation { duration: tokens.animMsFloat; easing.type: Easing.OutBack; easing.overshoot: 1.02 }
    }
    Behavior on height {
        enabled: !tokens.isSafe
        NumberAnimation { duration: tokens.animMsFloat; easing.type: Easing.OutBack; easing.overshoot: 1.02 }
    }

    SequentialAnimation {
        id: bumpAnim
        NumberAnimation { target: islandRoot; property: "badgeScale"; to: 1.18; duration: 95; easing.type: Easing.OutQuad }
        NumberAnimation { target: islandRoot; property: "badgeScale"; to: 1; duration: tokens.animMsFast; easing.type: Easing.OutCubic }
    }

    // Track completed order indices so older completed items fold cleanly after the first 2.
    property var _completedOrder: ({})
    function recomputeCompletedOrder() {
        const order = {}
        let seen = 0
        for (let i = 0; i < taskList.count; i++) {
            const it = taskList.itemAtIndex(i)
            if (!it) continue
            const st = it.status
            if (st === "completed" || st === "cancelled" || st === "skipped") {
                order[it.taskKey] = seen++
            }
        }
        _completedOrder = order
    }

    GlassSurface {
        anchors.fill: parent
        tokens: islandRoot.tokens
        backdropSource: islandRoot.backdropSource
        panelRadius: islandRoot.expanded ? tokens.radiusPanel : height / 2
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

                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 26; height: 26; radius: 13
                    scale: islandRoot.badgeScale
                    color: failedCount > 0 && totalActive === 0
                           ? tokens.stateError
                           : (totalActive > 0 ? tokens.action : tokens.cardSurface)
                    border.width: 1
                    border.color: tokens.borderHairline

                    Text {
                        anchors.centerIn: parent
                        text: {
                            if (totalActive > 0) return totalActive > 99 ? "99+" : String(totalActive)
                            if (failedCount > 0) return failedCount > 99 ? "99+" : String(failedCount)
                            if (pausedCount > 0) return pausedCount > 99 ? "99+" : String(pausedCount)
                            if (completedCount > 0) return "✓"
                            return "0"
                        }
                        color: (totalActive > 0 || failedCount > 0) ? tokens.actionText
                             : completedCount > 0 ? tokens.stateVerified : tokens.textSecondary
                        font.family: tokens.fontFamily
                        font.pixelSize: 11
                        font.weight: Font.Bold
                        font.features: ({ "tnum": 1 })
                    }
                }

                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.max(0, parent.width - (parent.width < 190 ? 36 : 120))
                    objectName: "transferSummary"
                    clip: true
                    maximumLineCount: width < 128 ? 2 : 1
                    wrapMode: width < 128 ? Text.WrapAnywhere : Text.NoWrap
                    textFormat: Text.PlainText
                    transform: Translate { x: 6 * islandRoot.arrival }
                    text: {
                        if (islandRoot.receiptKey && stage.downloadQueueModel.totalCount) {
                            const name = stage.downloadQueueModel.receiptName(islandRoot.receiptKey)
                            if (name) {
                                const label = name.replace(/[\r\n]+/g, " ")
                                return width < 128 ? "已入队\n" + label : "已入队 · " + label
                            }
                        }
                        if (summary.activeCount > 0 && width < 125) return summary.activeCount + " 项下载中\n" + tokens.formatSpeed(summary.totalSpeed || 0)
                        if (summary.activeCount > 0)
                            return summary.activeCount + " 项下载中  ·  " + tokens.formatSpeed(summary.totalSpeed || 0)
                        if (summary.queuedCount > 0) return summary.queuedCount + " 项等待中"
                        if (failedCount > 0) return failedCount + " 项需处理"
                        if (pausedCount > 0) return pausedCount + " 项已暂停"
                        if (completedCount > 0) return completedCount + " 项已完成"
                        return "查看队列"
                    }
                    color: tokens.textPrimary
                    font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeMeta
                    font.weight: Font.DemiBold
                    font.features: ({ "tnum": 1 })
                    elide: Text.ElideRight
                }

                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: parent.width >= 190
                    width: 64; height: 32; radius: tokens.radiusControl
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
                    stage.toggleIsland()
                    stage.setFocusRegion("island")
                    Qt.callLater(islandRoot.recomputeCompletedOrder)
                }
            }
        }

        // Expanded Popover
        Column {
            anchors.fill: parent
            anchors.margins: 14
            visible: islandRoot.expanded
            spacing: 10

            // Top bar: tabs + clear completed + view queue + collapse
            Item {
                width: parent.width
                height: 30

                Row {
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6

                    Repeater {
                        model: [
                            attentionCount > 0 ? ("进行中 (" + attentionCount + ")") : "当前队列",
                            "最近历史"
                        ]
                        delegate: Rectangle {
                            required property string modelData
                            required property int index
                            width: Math.ceil(tabLbl.implicitWidth) + 22; height: 28; radius: 14
                            color: islandRoot.islandTab === index ? tokens.focusRing : "transparent"
                            border.width: islandRoot.islandTab === index ? 0 : 1
                            border.color: tokens.borderHairline
                            Text {
                                id: tabLbl
                                anchors.centerIn: parent
                                text: modelData
                                color: islandRoot.islandTab === index ? tokens.actionText : tokens.textSecondary
                                font.family: tokens.fontFamily
                                font.pixelSize: tokens.typeMicro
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
                }

                Row {
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6

                    Rectangle {
                        objectName: "islandClearCompleted"
                        visible: islandRoot.islandTab === 0 && islandRoot.hasClearableCompleted
                        width: clrTxt.implicitWidth + 18; height: 28; radius: 14
                        color: clrHover.hovered ? tokens.hoverFill : "transparent"
                        HoverHandler { id: clrHover; cursorShape: Qt.PointingHandCursor }
                        Text {
                            id: clrTxt
                            anchors.centerIn: parent
                            text: "清除全部已完成"
                            color: tokens.textSecondary
                            font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMicro
                        }
                        Accessible.name: "清除已完成记录，不删除硬盘文件"
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                islandRoot.showAllCompleted = false
                                stage.clearCompletedTasks()
                            }
                        }
                    }

                    Rectangle {
                        width: qLinkTxt.implicitWidth + 18; height: 28; radius: 14
                        color: qHover.hovered ? tokens.hoverFill : tokens.cardSurface
                        border.width: 1; border.color: tokens.borderHairline
                        HoverHandler { id: qHover; cursorShape: Qt.PointingHandCursor }
                        Text {
                            id: qLinkTxt
                            anchors.centerIn: parent
                            text: "查看队列"
                            color: tokens.textPrimary
                            font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMicro
                            font.weight: Font.DemiBold
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                stage.setIslandExpanded(false)
                                stage.navigate("queue")
                            }
                        }
                    }

                    Rectangle {
                        width: 28; height: 28; radius: 14
                        color: closeHover.hovered ? tokens.hoverFill : "transparent"
                        HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
                        Text {
                            anchors.centerIn: parent
                            text: "×"
                            color: tokens.textSecondary
                            font.family: tokens.fontFamily
                            font.pixelSize: 16
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: stage.setIslandExpanded(false)
                        }
                    }
                }
            }

            // Tab 0: Clean Active & Recent List
            Item {
                visible: islandRoot.islandTab === 0
                width: parent.width
                height: parent.height - 40

                // Empty state when nothing active and completed items cleared
                Column {
                    anchors.centerIn: parent
                    spacing: 8
                    visible: islandRoot.attentionCount === 0 && islandRoot.visibleCompletedTotal === 0
                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: "当前没有正在处理的任务"
                        color: tokens.textPrimary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMeta
                        font.weight: Font.DemiBold
                    }
                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: "已完成的文件仍保留在硬盘与历史记录中"
                        color: tokens.textMuted
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMicro
                    }
                }

                ListView {
                    id: taskList
                    anchors.top: parent.top
                    anchors.bottom: foldBar.visible ? foldBar.top : parent.bottom
                    anchors.bottomMargin: foldBar.visible ? 6 : 0
                    width: parent.width
                    clip: true
                    spacing: 6
                    model: stage.downloadQueueModel
                    onCountChanged: Qt.callLater(islandRoot.recomputeCompletedOrder)

                    delegate: Item {
                        id: slot
                        required property int index
                        required property string taskKey
                        required property string name
                        required property string providerLabel
                        required property string operationLabel
                        required property string status
                        required property string statusText
                        required property string errorText
                        required property real progress
                        required property string progressText
                        required property string transferText
                        required property var waveform
                        required property bool canPause
                        required property bool canResume
                        required property bool canRetry
                        required property bool canOpenLocation
                        required property real speedBytesPerSec

                        readonly property bool isRunning: status === "running"
                        readonly property bool isPaused: status === "paused"
                        readonly property bool isFailed: status === "failed"
                        readonly property bool isDone: status === "completed" || status === "cancelled" || status === "skipped"
                        readonly property bool canDismissRecord: isDone || isFailed || isPaused
                        readonly property bool hiddenByFold: {
                            if (!isDone || islandRoot.showAllCompleted) return false
                            const _tot = stage.downloadQueueModel.totalCount
                            const m = stage.downloadQueueModel
                            if (!m || typeof m.completedTaskKeys !== "function") return false
                            const keys = m.completedTaskKeys()
                            for (let i = 0; i < keys.length; i++) {
                                if (String(keys[i] || "") === taskKey) return i >= 2
                            }
                            return false
                        }
                        readonly property bool rowShown: !hiddenByFold
                        readonly property string displaySource: {
                            if (providerLabel === "视频" && operationLabel && operationLabel !== "视频")
                                return operationLabel.replace("媒体", "图文")
                            return providerLabel || "下载"
                        }
                        readonly property string subtitleText: {
                            if (isFailed)
                                return errorText.length > 0 ? errorText : (statusText || "下载失败")
                            if (isRunning)
                                return transferText.length > 0 ? transferText : (statusText || "正在下载")
                            if (isPaused)
                                return (transferText.length > 0 ? transferText.split(" · 预计剩余")[0] : "已暂停")
                            return status === "completed" ? "已保存到本地" : (statusText || "已结束")
                        }

                        visible: rowShown
                        width: taskList.width
                        height: rowShown ? (rowContent.implicitHeight + 18) : 0

                        Rectangle {
                            anchors.fill: parent
                            radius: 14
                            color: rowHover.hovered ? tokens.hoverFill : Qt.rgba(tokens.stageBg2.r, tokens.stageBg2.g, tokens.stageBg2.b, tokens.isDay ? 0.85 : 0.72)
                            border.width: 1
                            border.color: slot.taskKey === islandRoot.receiptKey ? tokens.progress : slot.isFailed ? Qt.rgba(tokens.stateError.r, tokens.stateError.g, tokens.stateError.b, 0.35) : tokens.borderHairline
                            HoverHandler { id: rowHover }

                            Item {
                                id: rowContent
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.verticalCenter: parent.verticalCenter
                                anchors.leftMargin: 12
                                anchors.rightMargin: 10
                                implicitHeight: Math.max(36, infoCol.implicitHeight, rightOps.implicitHeight)

                                // Compact semantic status emblem
                                Rectangle {
                                    id: badge
                                    anchors.left: parent.left
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 30; height: 30; radius: 10
                                    color: slot.isDone && slot.status === "completed"
                                           ? Qt.rgba(tokens.stateVerified.r, tokens.stateVerified.g, tokens.stateVerified.b, 0.16)
                                           : slot.isFailed
                                             ? Qt.rgba(tokens.stateError.r, tokens.stateError.g, tokens.stateError.b, 0.16)
                                             : slot.isRunning
                                               ? Qt.rgba(tokens.focusRing.r, tokens.focusRing.g, tokens.focusRing.b, 0.18)
                                               : Qt.rgba(tokens.textMuted.r, tokens.textMuted.g, tokens.textMuted.b, 0.14)
                                    Text {
                                        anchors.centerIn: parent
                                        text: slot.status === "completed" ? "✓"
                                            : slot.isFailed ? "!"
                                            : slot.isRunning ? "↓"
                                            : slot.isPaused ? "Ⅱ"
                                            : "·"
                                        color: slot.status === "completed" ? tokens.stateVerified
                                             : slot.isFailed ? tokens.stateError
                                             : slot.isRunning ? tokens.focusRing
                                             : tokens.textSecondary
                                        font.family: tokens.fontFamily
                                        font.pixelSize: 13
                                        font.weight: Font.Bold
                                    }
                                }

                                // Main info column (no dead dots, thin progress bar only when active/paused)
                                Column {
                                    id: infoCol
                                    anchors.left: badge.right
                                    anchors.leftMargin: 10
                                    anchors.right: rightOps.left
                                    anchors.rightMargin: 10
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: 3

                                    Item {
                                        width: parent.width
                                        height: Math.max(nameTxt.implicitHeight, pctTxt.implicitHeight)
                                        Text {
                                            id: nameTxt
                                            anchors.left: parent.left
                                            anchors.right: pctTxt.left
                                            anchors.rightMargin: 8
                                            text: slot.name
                                            textFormat: Text.PlainText
                                            color: tokens.textPrimary
                                            font.family: tokens.fontFamily
                                            font.pixelSize: tokens.typeMeta
                                            font.weight: Font.DemiBold
                                            elide: Text.ElideMiddle
                                        }
                                        Text {
                                            id: pctTxt
                                            anchors.right: parent.right
                                            text: slot.isFailed ? "失败"
                                                : slot.status === "completed" ? "已完成"
                                                : slot.isPaused && slot.progress >= 0 ? ("已暂停 · " + Math.round(slot.progress * 100) + "%")
                                                : slot.progress >= 0 ? (Math.round(slot.progress * 100) + "%")
                                                : slot.progressText
                                            color: slot.isFailed ? tokens.stateError
                                                 : slot.status === "completed" ? tokens.stateVerified
                                                 : slot.isRunning ? tokens.focusRing
                                                 : tokens.textMuted
                                            font.family: tokens.fontFamily
                                            font.pixelSize: tokens.typeMicro
                                            font.weight: Font.DemiBold
                                            font.features: ({ "tnum": 1 })
                                        }
                                    }

                                    Text {
                                        width: parent.width
                                        text: slot.displaySource + " · " + slot.subtitleText
                                        color: slot.isFailed ? tokens.stateError : tokens.textSecondary
                                        font.family: tokens.fontFamily
                                        font.pixelSize: 11
                                        font.features: ({ "tnum": 1 })
                                        wrapMode: slot.isFailed ? Text.Wrap : Text.NoWrap
                                        maximumLineCount: slot.isFailed ? 2 : 1
                                        elide: Text.ElideRight
                                    }

                                    // Clean 3px progress bar only when actively downloading or paused
                                    Rectangle {
                                        visible: (slot.isRunning || slot.isPaused) && slot.progress >= 0
                                        width: parent.width
                                        height: 3; radius: 1.5
                                        color: Qt.rgba(tokens.textMuted.r, tokens.textMuted.g, tokens.textMuted.b, 0.22)
                                        Rectangle {
                                            width: parent.width * Math.max(0, Math.min(1, slot.progress))
                                            height: parent.height; radius: 1.5
                                            color: slot.isPaused ? tokens.textMuted : tokens.focusRing
                                            Behavior on width {
                                                enabled: !tokens.isSafe && slot.isRunning
                                                NumberAnimation { duration: 220; easing.type: Easing.OutCubic }
                                            }
                                        }
                                    }
                                }

                                // Right controls: waveform ONLY when actually running; crisp context actions
                                Row {
                                    id: rightOps
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: 6

                                    DownloadWaveformCanvas {
                                        visible: slot.isRunning && slot.waveform && slot.waveform.length > 0
                                        width: 64; height: 26
                                        anchors.verticalCenter: parent.verticalCenter
                                        tokens: islandRoot.tokens
                                        waveform: slot.waveform
                                        chunkMap: []
                                        active: slot.isRunning
                                    }

                                    Rectangle {
                                        id: primaryBtn
                                        readonly property bool showRetry: slot.isFailed && slot.canRetry
                                        readonly property bool showResume: !slot.isFailed && slot.canResume
                                        readonly property bool showOpen: slot.isDone && slot.status === "completed" && slot.canOpenLocation
                                        visible: slot.canPause || showRetry || showResume || showOpen
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: btnLbl.implicitWidth + 20; height: 28; radius: 14
                                        color: showOpen ? tokens.cardSurface
                                             : showRetry ? Qt.rgba(tokens.stateError.r, tokens.stateError.g, tokens.stateError.b, 0.14)
                                             : tokens.focusRing
                                        border.width: showOpen || showRetry ? 1 : 0
                                        border.color: showRetry ? tokens.stateError : tokens.borderHairline
                                        Text {
                                            id: btnLbl
                                            anchors.centerIn: parent
                                            text: slot.canPause ? "暂停"
                                                : primaryBtn.showRetry ? "重试"
                                                : primaryBtn.showResume ? "继续"
                                                : "打开"
                                            color: primaryBtn.showOpen ? tokens.textPrimary
                                                 : primaryBtn.showRetry ? tokens.stateError
                                                 : tokens.actionText
                                            font.family: tokens.fontFamily
                                            font.pixelSize: tokens.typeMicro
                                            font.weight: Font.DemiBold
                                        }
                                        MouseArea {
                                            anchors.fill: parent
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: {
                                                if (slot.canPause) stage.pauseTask(slot.taskKey)
                                                else if (primaryBtn.showRetry) stage.retryTask(slot.taskKey)
                                                else if (primaryBtn.showResume) stage.resumeTask(slot.taskKey)
                                                else stage.openSaveLocation(slot.taskKey)
                                            }
                                        }
                                    }

                                    Rectangle {
                                        objectName: "islandRemove-" + slot.taskKey
                                        id: islandRemove
                                        property string pending: ""
                                        readonly property string identity: JSON.stringify([slot.taskKey, slot.status])
                                        onIdentityChanged: pending = ""
                                        onVisibleChanged: pending = ""
                                        Timer { id: islandReset; interval: 4000; onTriggered: islandRemove.pending = "" }
                                        visible: slot.canDismissRecord
                                        readonly property bool discardPartial: slot.isPaused || slot.isFailed || slot.status === "cancelled"
                                        Accessible.name: discardPartial ? (pending ? "确认清理未完成的下载" : "移除并清理未完成的下载") : "移出记录，保留成品"
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: discardPartial ? 80 : 24; height: 24; radius: 12
                                        color: xHover.hovered ? tokens.hoverFill : "transparent"
                                        HoverHandler { id: xHover; cursorShape: Qt.PointingHandCursor }
                                        Text {
                                            anchors.centerIn: parent
                                            text: parent.discardPartial ? (parent.pending ? "确认清理？" : "移除并清理") : "×"
                                            color: xHover.hovered ? tokens.textPrimary : tokens.textMuted
                                            font.family: tokens.fontFamily
                                            font.pixelSize: 13
                                        }
                                        MouseArea {
                                            anchors.fill: parent
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: {
                                                if (islandRemove.discardPartial && islandRemove.pending !== islandRemove.identity) {
                                                    islandRemove.pending = islandRemove.identity
                                                    islandReset.restart()
                                                    return
                                                }
                                                islandRemove.pending = ""
                                                stage.removeTask(slot.taskKey)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // Fold/expand older completed rows bar
                Rectangle {
                    id: foldBar
                    visible: islandRoot.visibleCompletedTotal > 2
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: 28; radius: 10
                    color: foldHover.hovered ? tokens.hoverFill : "transparent"
                    HoverHandler { id: foldHover; cursorShape: Qt.PointingHandCursor }
                    Text {
                        anchors.centerIn: parent
                        text: islandRoot.showAllCompleted
                              ? "收起已完成记录"
                              : ("还有 " + (islandRoot.visibleCompletedTotal - 2) + " 项已完成  ·  点击展开")
                        color: tokens.textMuted
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMicro
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            islandRoot.showAllCompleted = !islandRoot.showAllCompleted
                            Qt.callLater(islandRoot.recomputeCompletedOrder)
                        }
                    }
                }
            }

            // Tab 1: Quick History Summary inside Island
            ListView {
                visible: islandRoot.islandTab === 1
                width: parent.width
                height: parent.height - 40
                clip: true
                spacing: 6
                model: stage.historyArchiveModel

                delegate: Rectangle {
                    required property string historyId
                    required property string sourceLabel
                    required property string displayTitle
                    required property string statusText
                    width: parent ? parent.width : 500
                    height: 54
                    radius: 14
                    color: Qt.rgba(tokens.stageBg2.r, tokens.stageBg2.g, tokens.stageBg2.b, tokens.isDay ? 0.85 : 0.72)
                    border.width: 1; border.color: tokens.borderHairline

                    Row {
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 12
                        Column {
                            width: parent.width - 96
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                width: parent.width; text: displayTitle; color: tokens.textPrimary
                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                                elide: Text.ElideRight
                            }
                            Text {
                                text: sourceLabel + " · " + statusText
                                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: 11
                            }
                        }
                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            width: 72; height: 28; radius: 14
                            color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                            Text {
                                anchors.centerIn: parent; text: "重新解析"
                                color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    stage.setIslandExpanded(false)
                                    stage.historyReopen(historyId)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
