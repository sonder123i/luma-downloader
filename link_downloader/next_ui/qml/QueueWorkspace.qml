import QtQuick
import QtQuick.Templates as T

Item {
    id: queueRoot
    required property var tokens
    required property var stage
    readonly property var qModel: stage.downloadQueueModel
    readonly property var summary: qModel.overview
    readonly property var counts: qModel.batchCounts
    readonly property var actions: [{key:"pause", label:"暂停", icon:"pause"},
                                    {key:"resume", label:"继续", icon:"play"},
                                    {key:"retry", label:"重试", icon:"retry"}]
    readonly property bool compact: height < 650
    property bool chartExpanded: false
    readonly property bool ultraCompact: height < 540
    readonly property bool motion: visible && Window.active && !tokens.isSafe && !tokens.isBalanced
                                   && !stage.modalOpen && !stage.inspectorOpen && !stage.islandExpanded
    readonly property var groups: ({"attention":"需处理", "running":"进行中", "queued":"等待中", "paused":"已暂停",
                                    "completed":"已完成", "failed":"失败", "ended":"已结束"})
    property string expandedKey: ""
    T.Popup {
        id: productConfirm
        readonly property var pending: queueRoot.stage.pendingRelocate || ({})
        visible: queueRoot.visible && Boolean(pending.fromQueue && pending.active)
        modal: true; focus: true
        anchors.centerIn: parent
        width: Math.min(420, queueRoot.width - 24)
        height: productPrompt.implicitHeight + 32
        padding: 16
        background: Rectangle { color: tokens.cardSurface; radius: tokens.radiusContent; border.width: 1; border.color: tokens.borderHairline }
        onClosed: if (pending.fromQueue) queueRoot.stage.cancelHistoryRelocate()
        contentItem: Column {
            id: productPrompt
            spacing: 12
            Label { width: parent.width; text: productConfirm.pending.fileName || ""; font.bold: true; elide: Text.ElideMiddle }
            Label { width: parent.width; text: productConfirm.pending.message || ""; wrapMode: Text.Wrap; maximumLineCount: 8 }
            Row {
                anchors.right: parent.right
                spacing: 8
                Action { text: "取消"; onClicked: queueRoot.stage.cancelHistoryRelocate() }
                Action {
                    objectName: "confirmQueueProduct"
                    text: "确认关联"; primary: true
                    onClicked: queueRoot.stage.confirmHistoryRelocate()
                }
            }
        }
    }
    PanRecoveryPanel {
        tokens: queueRoot.tokens
        bridge: queueRoot.stage.panRecovery || null
    }
    function focusSearch() { qSearchInput.activate() }
    function addLink() {
        stage.navigate("entry")
        stage.commandDockExpanded = true
    }
    onVisibleChanged: if (!visible) {
        batchMenu.close()
        removeMenu.close()
        sourceMenu.close()
        if (stage.panRecovery && stage.panRecovery.visible) stage.panRecovery.close()
    }

    component Label: Text {
        textFormat: Text.PlainText
        font.family: queueRoot.tokens.fontFamily
        font.pixelSize: 13
        color: queueRoot.tokens.textSecondary
        elide: Text.ElideRight
        maximumLineCount: 1
        verticalAlignment: Text.AlignVCenter
    }
    component Action: LinkButton {
        paletteTokens: queueRoot.tokens
        height: Math.max(primary ? 42 : 36, contentItem.implicitHeight + 12)
        inset: 12
        size: 13
    }
    component Segment: LinkButton {
        paletteTokens: queueRoot.tokens
        height: Math.max(28, contentItem.implicitHeight + 6)
        size: 12; inset: 11
        primary: selected
    }

    Item {
        id: content
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(parent.width - (parent.width > 1000 ? 72 : 26), 1120)
        height: parent.height
        Column {
            id: header
            width: parent.width
            y: compact ? 4 : 16
            spacing: compact ? 10 : 18

            Item {
                width: parent.width
                height: Math.max(44, headActions.height, title.implicitHeight)
                Label {
                    id: title
                    text: "下载队列"
                    anchors.verticalCenter: parent.verticalCenter
                    font.pixelSize: compact ? tokens.typeDisplay : tokens.typeDisplay + 2
                    font.weight: Font.DemiBold
                    color: tokens.textPrimary
                }
                Row {
                    id: headActions
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 14
                    Action {
                        objectName: "queueRecovery"
                        text: stage.engineOnline ? "网盘恢复" : "网盘离线"
                        Accessible.name: enabled ? "恢复暂停或失败的网盘任务" : "网盘引擎离线，请先重新连接"
                        enabled: stage.engineOnline && !!stage.panRecovery
                        anchors.verticalCenter: parent.verticalCenter
                        onClicked: stage.openPanRecovery()
                    }
                    Action {
                        id: sourceButton
                        objectName: "queueSource"
                        anchors.verticalCenter: parent.verticalCenter
                        text: (qModel.queueSources[qModel.sourceFilter] || "全部来源") + "  ▾"
                        Accessible.name: "筛选任务来源，" + text
                        selected: qModel.sourceFilter !== "all"
                        soft: true
                        onClicked: sourceMenu.open()
                        T.Popup {
                            id: sourceMenu
                            y: sourceButton.height + 5
                            width: sourceGrid.implicitWidth + 20
                            height: sourceGrid.implicitHeight + 20
                            padding: 10
                            focus: true
                            background: Rectangle {
                                color: tokens.cardSurface; radius: 18
                                border.width: 1; border.color: tokens.borderHairline
                            }
                            contentItem: Grid {
                                id: sourceGrid
                                columns: 3
                                spacing: 4
                                Repeater {
                                    model: ["all", "video", "torrent", "baidu", "quark", "pan123", "mega", "pikpak", "telegram"]
                                    delegate: Action {
                                        required property string modelData
                                        objectName: "queueSource-" + modelData
                                        width: 100
                                        text: qModel.queueSources[modelData]
                                        selected: qModel.sourceFilter === modelData
                                        onClicked: {
                                            sourceMenu.close()
                                            qModel.sourceFilter = modelData
                                        }
                                    }
                                }
                            }
                        }
                    }
                    LinkSearch {
                        id: qSearchInput
                        objectName: "queueSearch"
                        anchors.verticalCenter: parent.verticalCenter
                        paletteTokens: queueRoot.tokens
                        placeholder: "搜索任务"
                        query: qModel.query
                        onEdited: value => qModel.query = value
                        width: Math.min(310, content.width * 0.37)
                        height: 42
                    }
                    Action {
                        objectName: "queueAdd"
                        anchors.verticalCenter: parent.verticalCenter
                        text: "添加链接"; primary: true; size: 14; inset: 20; glyph: "plus"
                        onClicked: queueRoot.addLink()
                    }
                }
            }

            Rectangle {
                id: panel
                objectName: "queueOverview"
                readonly property bool slimSummary: (ultraCompact || !qModel.totalCount) && !queueRoot.chartExpanded
                width: parent.width
                height: slimSummary ? 68 : (compact ? 112 : 160)
                radius: 18
                color: tokens.isDay ? tokens.cardSurface : tokens.stageBg1
                border.width: 1
                border.color: tokens.isContrast ? tokens.borderHairline : tokens.cardBorder
                Column {
                    id: metrics
                    x: compact ? 24 : 30
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.min(panel.width*.42, Math.max(panel.width*.29, scopes.width, value.implicitWidth + unit.implicitWidth + 26))
                    spacing: compact ? 4 : 8
                    Row {
                        id: scopes
                        spacing: 2
                        Repeater {
                            model: [{key:"all", label:"总速"}, {key:"video", label:"视频与直链"}, {key:"pan", label:"网盘"}]
                            delegate: Segment {
                                required property var modelData
                                text: modelData.label
                                objectName: "queueScope-" + modelData.key
                                selected: qModel.scope === modelData.key
                                Accessible.name: "查看" + text + "和对应任务"
                                onClicked: qModel.scope = modelData.key
                            }
                        }
                    }
                    Row {
                        id: reading
                        readonly property var parts: tokens.formatSpeed(queueRoot.summary.rate).split(" ")
                        spacing: 8
                        Label {
                            id: value
                            objectName: "queueRate"
                            text: reading.parts[0]
                            font.family: "Segoe UI"
                            font.pixelSize: panel.slimSummary ? 26 : (compact ? 38 : 48)
                            font.weight: Font.DemiBold
                            font.letterSpacing: -1.5
                            font.features: ({ "tnum": 1 })
                            color: tokens.textPrimary
                            width: Math.min(implicitWidth, metrics.width - unit.implicitWidth - 8)
                            fontSizeMode: Text.HorizontalFit
                            minimumPixelSize: 22
                        }
                        Label {
                            id: unit
                            anchors.baseline: value.baseline
                            text: reading.parts[1]
                            font.family: "Segoe UI"
                            font.pixelSize: panel.slimSummary ? 14 : 17
                            color: tokens.textMuted
                        }
                    }
                    Label {
                        visible: !panel.slimSummary
                        width: parent.width
                        text: queueRoot.summary.running + " 项进行中    ·    " + queueRoot.summary.queued + " 项等待中"
                        color: tokens.textMuted
                    }
                }

                Action {
                    visible: panel.slimSummary && qModel.totalCount > 0
                    anchors.right: parent.right; anchors.rightMargin: 18
                    anchors.verticalCenter: parent.verticalCenter
                    text: "展开速率图"
                    onClicked: queueRoot.chartExpanded = true
                }

                Item {
                    id: plotArea
                    visible: !panel.slimSummary
                    anchors.left: metrics.right; anchors.leftMargin: 16
                    anchors.right: parent.right; anchors.rightMargin: compact ? 20 : 28
                    anchors.top: parent.top; anchors.topMargin: compact ? 14 : 20
                    anchors.bottom: parent.bottom; anchors.bottomMargin: compact ? 12 : 17
                    Label {
                        id: stats
                        x: 9; width: periods.x - 14; height: periods.height
                        text: chart.count ? "均速 " + tokens.formatSpeed(chart.average) + "     峰值 " + tokens.formatSpeed(chart.peak)
                                          : "等待传输"
                        font.features: ({ "tnum": 1 })
                    }
                    Row {
                        id: periods
                        anchors.right: parent.right; spacing: 2
                        Repeater {
                            model: [60, 300]
                            delegate: Segment {
                                required property int modelData
                                objectName: "queuePeriod-" + modelData
                                text: modelData === 60 ? "1 分钟" : "5 分钟"
                                selected: qModel.windowSeconds === modelData
                                primary: false
                                onClicked: qModel.windowSeconds = modelData
                            }
                        }
                    }
                    TransferChart {
                        id: chart
                        objectName: "queueChart"
                        anchors.top: stats.bottom
                        anchors.bottom: axis.top
                        width: parent.width
                        tokens: queueRoot.tokens
                        samples: qModel.speedHistory
                        foreground: queueRoot.motion
                        live: queueRoot.summary.running > 0
                        seconds: qModel.windowSeconds
                    }
                    Item {
                        id: axis
                        width: parent.width
                        height: now.implicitHeight
                        anchors.bottom: parent.bottom
                        Label { x: 9; text: chart.seconds === 60 ? "60 秒前" : "5 分钟前"; color: tokens.textMuted; font.pixelSize: 12 }
                        Label { anchors.horizontalCenter: parent.horizontalCenter; text: chart.seconds === 60 ? "30 秒前" : "2 分 30 秒前"; color: tokens.textMuted; font.pixelSize: 12 }
                        Label { id: now; anchors.right: parent.right; anchors.rightMargin: 8; text: "现在"; color: tokens.textMuted; font.pixelSize: 12 }
                    }
                }
            }

            Item {
                width: parent.width
                height: Math.max(filters.height, batch.height, selectionTools.height) + (compact ? 8 : 14)
                Row {
                    id: filters
                    visible: !qModel.picking
                    spacing: compact ? 0 : 3
                    Repeater {
                        model: ["all", "attention", "running", "queued", "paused", "failed", "completed", "ended"]
                        delegate: Action {
                            required property string modelData
                            readonly property int amount: queueRoot.summary[modelData]
                            objectName: "queueFilter-" + modelData
                            visible: (modelData !== "ended" && modelData !== "attention") || amount > 0 || selected
                            text: (modelData === "all" ? "全部" : queueRoot.groups[modelData])
                                  + (amount && (selected || (content.width >= 1000 && size <= 14)) ? "  " + amount : "")
                            inset: content.width < 1000 ? 8 : 13
                            selected: qModel.statusFilter === modelData
                            onClicked: qModel.statusFilter = modelData
                        }
                    }
                }
                Row {
                    id: toolbar
                    visible: !qModel.picking
                    anchors.right: parent.right
                    spacing: 4
                    Action {
                        objectName: "queueClearCompleted"
                        visible: qModel.visibleCompletedCount > 0
                        soft: true; text: "清除已完成 (" + qModel.visibleCompletedCount + ")"
                        Accessible.name: "清除当前筛选下已完成任务记录，不删除硬盘文件"
                        onClicked: stage.clearVisibleCompleted()
                    }
                    Action {
                        objectName: "queueSelect"
                        soft: true; text: "多选"
                        enabled: qModel.visibleCount > 0
                        onClicked: { queueRoot.expandedKey = ""; qModel.picking = true }
                    }
                    Action {
                        id: batch
                        objectName: "queueBatch"
                        glyph: "options"; text: "批量操作"
                        enabled: queueRoot.counts.pause + queueRoot.counts.resume + queueRoot.counts.retry > 0
                        onClicked: batchMenu.open()
                    }
                }
                Row {
                    id: picks
                    visible: qModel.picking
                    spacing: 10
                    Action {
                        objectName: "queueSelectAll"
                        text: qModel.visibleCount && qModel.pickedCount === qModel.visibleCount ? "取消全选" : "全选当前"
                        soft: true
                        onClicked: qModel.toggleVisible()
                    }
                    Label {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "已选 " + qModel.pickedCount + " 项" + (qModel.manualCount ? "   ·   " + qModel.manualCount + " 项单独处理" : "")
                        color: tokens.textPrimary
                        width: Math.min(implicitWidth, Math.max(0,selectionTools.x - x - 10))
                    }
                }
                Row {
                    id: selectionTools
                    visible: qModel.picking
                    anchors.right: parent.right
                    spacing: 4
                    Repeater {
                        model: queueRoot.actions
                        delegate: Action {
                            required property var modelData
                            objectName: "pick-" + modelData.key
                            readonly property int amount: queueRoot.counts[modelData.key]
                            visible: !qModel.pickedRemovableCount || amount > 0
                            enabled: amount > 0
                            text: modelData.label + "  " + amount
                            glyph: modelData.icon
                            onClicked: stage.queueBatch(modelData.key)
                        }
                    }
                    Action {
                        objectName: "queueRemoveSelected"
                        text: "移出所选  " + qModel.pickedRemovableCount
                        visible: qModel.pickedRemovableCount > 0
                        Accessible.name: "移出所选记录并清理未完成下载"
                        onClicked: { removeMenu.snapshot = stage.pickedRemovableSnapshot(); removeMenu.open() }
                    }
                    Action {
                        objectName: "queueSelectDone"
                        text: "完成"; primary: true
                        onClicked: qModel.picking = false
                    }
                }
                T.Popup {
                    id: removeMenu
                    property string snapshot: ""
                    focus: true; modal: true
                    x: parent.width - width; y: selectionTools.height + 3
                    width: confirmBox.implicitWidth + 36; height: confirmBox.implicitHeight + 30
                    padding: 15
                    background: Rectangle { color: tokens.cardSurface; radius: tokens.radiusContent; border.width: 1; border.color: tokens.borderHairline }
                    contentItem: Column {
                        id: confirmBox
                        spacing: 12
                        Label { text: "移除将删除未完成任务已下载的内容，保留成品和历史记录。" }
                        Row {
                            anchors.right: parent.right
                            spacing: 8
                            Action { text: "取消"; onClicked: removeMenu.close() }
                            Action {
                                objectName: "confirmQueueRemoval"
                                text: "确认移出"; primary: true
                                onClicked: { removeMenu.close(); stage.removePickedTasks(removeMenu.snapshot) }
                            }
                        }
                    }
                }
                Rectangle {
                    anchors.bottom: parent.bottom
                    height: 1; width: parent.width; color: tokens.borderHairline
                }
                T.Popup {
                    id: batchMenu
                    x: parent.width-width; y: batch.height + 4
                    width: options.implicitWidth + 24
                    height: options.implicitHeight + 20
                    padding: 10
                    focus: true
                    background: Rectangle { color: tokens.cardSurface; radius: tokens.radiusContent; border.width: 1; border.color: tokens.borderHairline }
                    contentItem: Column {
                        id: options
                        spacing: 4
                        Label { leftPadding: 12; bottomPadding: 4; text: "当前列表 · " + qModel.visibleCount + " 项"; color: tokens.textMuted }
                        Repeater {
                            model: queueRoot.actions
                            delegate: Action {
                                required property var modelData
                                objectName: "batch-" + modelData.key
                                readonly property int amount: queueRoot.counts[modelData.key]
                                enabled: amount > 0
                                text: (modelData.key === "retry" ? "重试失败项" : modelData.label) + "  (" + amount + ")"
                                glyph: modelData.icon
                                onClicked: { batchMenu.close(); stage.queueBatch(modelData.key) }
                            }
                        }
                        Label {
                            visible: qModel.manualCount > 0
                            leftPadding: 12; rightPadding: 12
                            text: qModel.manualCount + " 项需单独处理"; color: tokens.textMuted
                        }
                    }
                }
            }
            Flow {
                objectName: "queueFailureReasons"
                visible: qModel.statusFilter === "failed"
                width: parent.width
                spacing: 4
                Repeater {
                    model: qModel.statusFilter === "failed" ? qModel.failureCategories : []
                    delegate: Segment {
                        required property string modelData
                        objectName: "queueReason-" + modelData
                        text: modelData || "全部原因"
                        selected: qModel.failureFilter === modelData
                        onClicked: qModel.failureFilter = modelData
                    }
                }
            }
        }

        ListView {
            id: taskList
            objectName: "queueTasks"
            anchors.top: header.bottom; anchors.bottom: parent.bottom
            width: parent.width
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            model: qModel
            T.ScrollBar.vertical: T.ScrollBar {
                id: scroll
                width: 8
                padding: 2
                minimumSize: Math.min(1, 32 / Math.max(1, height))
                visible: size < 1
                contentItem: Rectangle {
                    radius: 2
                    color: queueRoot.tokens.textMuted
                    opacity: scroll.active ? .85 : .28
                }
            }
            section.property: qModel.statusFilter === "all" ? "queueGroup" : ""
            section.delegate: Label {
                required property string section
                visible: qModel.statusFilter === "all"
                clip: true
                text: queueRoot.groups[section] || section
                font.weight: Font.DemiBold
                color: tokens.textMuted
                leftPadding: 8
                topPadding: 6
                height: qModel.statusFilter === "all" ? Math.max(36, implicitHeight+10) : 0
            }
            delegate: TransferRow {
                width: taskList.width
                paletteTokens: queueRoot.tokens
                stage: queueRoot.stage
                compact: queueRoot.compact
                expanded: queueRoot.expandedKey === taskKey
                animate: queueRoot.motion && y + height >= taskList.contentY && y < taskList.contentY + taskList.height
                onToggleRequested: key => queueRoot.expandedKey = queueRoot.expandedKey === key ? "" : key
            }
            Column {
                visible: !qModel.visibleCount
                anchors.centerIn: parent
                spacing: 12
                Image {
                    visible: !qModel.totalCount && !tokens.isContrast && taskList.height > 185
                    anchors.horizontalCenter: parent.horizontalCenter
                    height: Math.min(118, taskList.height * .36)
                    width: height * 1.6
                    source: "../../assets/luma-transfer.svg"
                    sourceSize.width: 480
                    fillMode: Image.PreserveAspectFit
                }
                LinkGlyph {
                    visible: (tokens.isContrast || qModel.totalCount > 0) && taskList.height > 155
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 34; name: qModel.totalCount ? "search" : "download"; ink: tokens.textMuted
                }
                Label {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: qModel.totalCount ? "当前筛选下没有任务" : "还没有下载任务"
                    font.pixelSize: 18; font.weight: Font.DemiBold; color: tokens.textPrimary
                }
                Action {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: qModel.totalCount ? "清除筛选" : "去工作台粘贴链接"
                    soft: true
                    onClicked: {
                        if (qModel.totalCount) {
                            qModel.query = ""
                            qModel.statusFilter = "all"
                            qModel.sourceFilter = "all"
                            qModel.scope = "all"
                        } else queueRoot.addLink()
                    }
                }
            }
        }
    }
}
