import QtQuick
import QtQuick.Templates as T

Rectangle {
    id: task
    required property var paletteTokens
    required property var stage
    required property bool expanded
    required property bool compact
    required property bool animate
    required property string taskKey
    required property string providerLabel
    required property string lane
    required property string name
    required property string status
    required property string statusLabel
    required property string statusText
    required property real progress
    required property string progressText
    required property real speedBytesPerSec
    required property real totalBytes
    required property bool totalEstimated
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
    required property string recoveryAction
    required property bool stageHold
    required property real activityAtMs
    required property bool canAutoRetry
    required property int autoAttempt
    required property bool canLimit
    required property int limitKiB
    required property string transportText
    required property string throttledHint
    property real clockMs: Date.now()
    Timer {
        interval: 500; repeat: true; triggeredOnStart: true
        running: task.visible && task.recoveryAction === "waiting"
        onTriggered: task.clockMs = Date.now()
    }
    readonly property var model: stage.downloadQueueModel
    readonly property bool picking: model.picking
    readonly property bool picked: picking && !!model.pickedKeys[taskKey]
    readonly property string recoveryLabel: ({"account":"检查账号", "authorize":"重新授权", "repaste":"重新粘贴",
                                              "directory":"换目录", "reparse":"重新解析", "scheduled":"定时重试", "waiting":"停止重试"})[recoveryAction] || ""
    required property var retryAtMs
    required property var chunkMap
    required property var waveform
    required property var stages
    required property bool canPause
    required property bool canResume
    required property bool canCancel
    required property bool canRetry
    required property bool canPrioritize
    required property bool canRemoveCompleted
    required property bool canRetryInDirectory
    required property bool canOpenLocation
    signal toggleRequested(string key)
    readonly property var t: paletteTokens
    readonly property bool running: status === "running"
    readonly property bool failed: status === "failed"
    property string diagnosticKey: ""
    onTaskKeyChanged: { diagnosticKey = ""; removeAction.confirmPending = false }
    onStatusChanged: removeAction.confirmPending = false
    onExpandedChanged: if (!expanded) diagnosticKey = ""
    onFailedChanged: if (!failed) diagnosticKey = ""
    readonly property bool complete: status === "completed"
    readonly property bool paused: status === "paused"
    readonly property bool discardPartial: paused || failed || status === "cancelled"
    readonly property bool removable: status === "completed" || status === "failed" || status === "cancelled" || status === "paused" || status === "skipped"
    readonly property bool retryable: canRetry && (failed || status === "cancelled")
    readonly property string sourceName: lane === "web" ? "直链" : lane === "local" ? operationLabel : providerLabel
    readonly property string symbol: /\.(flac|wav|m4a|mp3|ogg|aac)$/i.test(name) ? "audio"
                                     : /\.(mkv|mov|mp4|webm|avi|m4v)$/i.test(name) || (lane === "local" && operationLabel === "视频") ? "video"
                                     : lane === "engine" ? "cloud" : "document"
    readonly property string sizeText: totalBytes > 0 ? (totalEstimated ? "约 " : "") + t.formatBytes(totalBytes) : ""
    readonly property string timeText: activityAtMs > 0 ? Qt.formatTime(new Date(activityAtMs), "hh:mm") : ""
    readonly property string meta: {
        if (stageHold) {
            return ["上次中断 · 待核查", timeText, "暂存已保留，未重新下载"]
                .filter(Boolean).join("  ·  ")
        }
        if (complete) {
            return [verified ? "已完成 · 校验通过" : "已完成", timeText,
                    quality === "自动最佳" ? "" : quality, sizeText]
                .filter(Boolean).join("  ·  ")
        }
        return [priority > 0 ? "优先" : "", sourceName, quality === "自动最佳" ? "" : quality,
            autoAttempt ? "自动重试 " + autoAttempt + "/3" : "",
            recoveryAction === "waiting" ? Math.max(0, Math.ceil((Number(retryAtMs)-clockMs)/1000)) + " 秒后重试" :
            recoveryAction === "scheduled" ? "将于 " + Qt.formatDateTime(new Date(Number(retryAtMs)), "MM-dd hh:mm") + " 自动重试" :
            recoveryAction === "repaste" ? recoveryText :
            failed ? (errorHint || errorText) :
            running ? (speedBytesPerSec <= 0 && statusText ? statusText : transferText || statusText) :
            paused ? (transferText.split(" · 预计剩余")[0] || sizeText) : sizeText,
            running && throttledHint ? throttledHint : ""].filter(Boolean).join("  ·  ")
    }

    function select() {
        stage.setSelectedTask(taskKey)
        stage.setFocusRegion("queue")
    }
    function toggle() {
        if (picking) { model.togglePick(taskKey); return }
        select(); toggleRequested(taskKey)
    }

    component Label: Text {
        color: task.t.textSecondary
        font.family: task.t.fontFamily
        font.pixelSize: 13
        textFormat: Text.PlainText
        elide: Text.ElideRight
        maximumLineCount: 1
    }
    component Action: LinkButton {
        paletteTokens: task.t
        size: 13
        inset: 12
        height: Math.max(36, contentItem.implicitHeight + 10)
    }

    objectName: "queueRow-" + taskKey
    property real reveal: expanded ? 1 : 0
    Behavior on reveal {
        enabled: task.animate
        NumberAnimation { duration: task.t.animMsEnter; easing.type: Easing.OutCubic }
    }
    height: main.height + details.height * reveal
    clip: reveal > 0 && reveal < 1
    radius: task.t.radiusContent
    color: picked ? t.selection : expanded ? t.field : hit.containsMouse ? t.hoverFill : "transparent"
    border.width: picked || (expanded && t.isContrast) ? 1 : 0
    border.color: picked && !t.isContrast ? t.stageBg0 : t.borderHairline
    Behavior on color { enabled: task.animate; ColorAnimation { duration: 140 } }

    Item {
        id: main
        width: parent.width
        height: Math.max(compact ? 76 : 86, summary.height + 28, controls.height + 22)
        MouseArea {
            id: hit
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: task.toggle()
        }
        Rectangle {
            id: emblem
            visible: !task.picking
            x: 9; width: 42; height: width; radius: 14
            anchors.verticalCenter: parent.verticalCenter
            color: task.expanded ? task.t.stageBg0 : task.t.field
            LinkGlyph {
                anchors.centerIn: parent
                width: 21
                name: task.complete ? "check" : task.symbol
                ink: task.complete ? task.t.stateVerified : task.failed ? task.t.stateError : task.t.textPrimary
            }
        }
        T.AbstractButton {
            objectName: "pickTask-" + task.taskKey
            visible: task.picking
            anchors.fill: emblem
            Accessible.name: task.name
            Accessible.role: Accessible.CheckBox
            Accessible.checked: task.picked
            onClicked: task.model.togglePick(task.taskKey)
            HoverHandler { cursorShape: Qt.PointingHandCursor }
            background: Item {
                Rectangle {
                    anchors.centerIn: parent
                    width: 22; height: 22; radius: 7
                    color: task.picked ? task.t.action : "transparent"
                    border.width: parent.parent.visualFocus ? 2 : 1
                    border.color: parent.parent.visualFocus ? task.t.focusRing : task.picked ? task.t.action : task.t.textMuted
                    LinkGlyph {
                        visible: task.picked
                        anchors.centerIn: parent
                        width: 16; name: "check"; ink: task.t.actionText
                    }
                }
            }
        }
        Column {
            id: summary
            anchors.left: emblem.right; anchors.leftMargin: 16
            anchors.right: controls.left; anchors.rightMargin: 22
            anchors.verticalCenter: parent.verticalCenter
            spacing: 6
            Item {
                width: parent.width
                height: Math.max(filename.implicitHeight, percent.implicitHeight)
                Label {
                    id: filename
                    anchors.left: parent.left; anchors.right: percent.left; anchors.rightMargin: 16
                    anchors.verticalCenter: parent.verticalCenter
                    text: task.name
                    color: task.t.textPrimary
                    font.weight: Font.DemiBold; font.pixelSize: 16
                    elide: Text.ElideMiddle
                }
                Label {
                    id: percent
                    width: Math.min(parent.width * 0.38, 84)
                    horizontalAlignment: Text.AlignRight
                    anchors.right: parent.right
                    text: task.failed ? "失败" : task.paused ? "已暂停" : task.complete ? "已完成"
                          : task.running && task.progress >= 0 ? Math.round(task.progress*100) + "%"
                          : task.running ? (task.progressText === "—" ? "传输中" : task.progressText)
                          : task.status === "cancelling" ? task.statusText : task.statusLabel
                    font.pixelSize: task.running ? 17 : 13
                    font.weight: Font.DemiBold
                    color: task.failed ? task.t.stateError : task.running ? task.t.textPrimary : task.t.textMuted
                    font.features: ({ "tnum": 1 })
                }
            }
            Rectangle {
                id: progressTrack
                objectName: "transferProgress"
                visible: (task.running || task.paused) && task.progress >= 0
                width: parent.width; height: 4; radius: 2
                color: task.t.isContrast ? "#535353" : task.t.isDay ? "#e7e7e7" : "#303030"
                Rectangle {
                    width: parent.width * Math.max(0,Math.min(1,task.progress))
                    height: parent.height; radius: 2
                    color: task.paused ? task.t.textMuted : task.t.focusRing
                    gradient: !task.running || task.t.isContrast ? null : flow
                    Gradient {
                        id: flow
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0; color: task.t.isDay ? "#12b6a3" : "#58ecc4" }
                        GradientStop { position: 0.48; color: "#35adfa" }
                        GradientStop { position: 1; color: task.t.isDay ? "#7161fb" : "#aa8fff" }
                    }
                    Behavior on width {
                        enabled: task.animate && task.running
                        NumberAnimation { duration: task.t.animMsEnter; easing.type: Easing.OutCubic }
                    }
                }
            }
            Item {
                width: parent.width
                height: Math.max(metaText.implicitHeight, speed.implicitHeight)
                Label {
                    id: metaText
                    objectName: "queueMeta-" + task.taskKey
                    anchors.left: parent.left; anchors.right: speed.left; anchors.rightMargin: 12
                    text: task.meta
                    color: task.stageHold || (task.complete && task.verified)
                          ? task.t.textSecondary : task.t.textMuted
                    font.weight: task.stageHold || (task.complete && task.verified) ? Font.DemiBold : Font.Normal
                    font.features: ({ "tnum": 1 })
                }
                Label {
                    id: speed
                    width: Math.min(parent.width * 0.38, 116)
                    horizontalAlignment: Text.AlignRight
                    anchors.right: parent.right
                    text: task.running && task.speedBytesPerSec > 0 ? task.t.formatSpeed(task.speedBytesPerSec) : ""
                    font.features: ({ "tnum": 1 })
                }
            }
            AttachmentQueueAction {
                objectName: "queueAttachmentActions-" + task.taskKey
                width: parent.width
                tokens: task.t
                stage: task.stage
                taskKey: task.taskKey
            }
        }
        Row {
            id: controls
            visible: !task.picking
            anchors.verticalCenter: parent.verticalCenter
            anchors.right: parent.right; anchors.rightMargin: 8
            spacing: 6
            Action {
                objectName: "queuePrimary-" + task.taskKey
                visible: task.canPause || task.retryable || task.canResume || task.canOpenLocation
                text: task.recoveryLabel || (task.canPause ? "暂停" : task.retryable ? "重试" : task.canResume ? "继续" : "位置")
                glyph: task.recoveryAction === "waiting" ? "dismiss" :
                       task.recoveryAction === "account" || task.recoveryAction === "authorize" ? "account" :
                       task.recoveryAction === "directory" ? "file" : task.canPause ? "pause" : task.retryable ? "retry" : task.canResume ? "play" : "file"
                enabled: task.recoveryAction !== "scheduled"
                soft: true
                onClicked: {
                    task.select()
                    if (task.recoveryAction) task.stage.recoverTask(task.taskKey)
                    else if (task.canPause) task.stage.pauseTask(task.taskKey)
                    else if (task.retryable) task.stage.retryTask(task.taskKey)
                    else if (task.canResume) task.stage.resumeTask(task.taskKey)
                    else task.stage.openSaveLocation(task.taskKey)
                }
            }
            Action {
                id: removeAction
                property bool confirmPending: false
                objectName: "queueRemove-" + task.taskKey
                visible: task.removable
                glyph: task.discardPartial ? "" : "dismiss"; inset: 8
                text: task.discardPartial ? (confirmPending ? "确认清理？" : "移除并清理") : ""
                Accessible.name: task.discardPartial ? (confirmPending ? "再次点击确认清理未完成的下载" : "移除并清理未完成的下载") : "移出记录，保留成品"
                onClicked: requestRemoval()
                function requestRemoval() {
                    if (task.discardPartial && !confirmPending) {
                        confirmPending = true
                        removeResetTimer.restart()
                        return
                    }
                    confirmPending = false
                    removeResetTimer.stop()
                    task.stage.removeTask(task.taskKey)
                }
                Timer {
                    id: removeResetTimer
                    interval: 4000
                    onTriggered: removeAction.confirmPending = false
                }
            }
            Action {
                objectName: "queueMore-" + task.taskKey
                glyph: "more"; inset: 8; selected: task.expanded
                Accessible.name: (task.expanded ? "收起" : "展开") + task.name + "的详情和操作"
                onClicked: task.toggle()
            }
        }
    }

    Loader {
        id: details
        anchors.top: main.bottom
        x: 26; width: parent.width-52
        active: task.expanded || task.reveal > 0
        opacity: task.reveal
        enabled: task.expanded
        sourceComponent: Column {
            spacing: 10
            bottomPadding: 16
            component Note: Text {
                width: parent.width
                visible: text.length > 0
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: task.t.textSecondary
                font.family: task.t.fontFamily; font.pixelSize: 13
            }
            Flow {
                visible: task.failed && !!task.diagnosticText
                width: parent.width; spacing: 6
                Action {
                    id: showDiagnostic
                    objectName: "queueDiagnostic-" + task.taskKey
                    visible: task.failed && !!task.diagnosticText
                    readonly property string diagnosticSummary: (task.diagnosticText + " · " + task.errorHint).trim()
                    selected: task.diagnosticKey === task.taskKey
                    text: selected ? "收起诊断" : "查看诊断"
                    onClicked: task.diagnosticKey = selected ? "" : task.taskKey
                }
                Action {
                    objectName: "queueCopyDiagnostic-" + task.taskKey
                    visible: showDiagnostic.visible
                    text: "复制脱敏诊断"
                    onClicked: task.stage.copyDiagnostic(task.taskKey)
                }
            }
            Note {
                objectName: "queueDiagnosticText-" + task.taskKey
                text: showDiagnostic.visible && showDiagnostic.selected ? showDiagnostic.diagnosticSummary : ""
            }
            Note { text: filename.truncated ? task.name : ""; font.weight: Font.DemiBold }
            Note { text: task.locationText }
            Note { text: task.transportText }
            Flow {
                visible: task.canLimit
                width: parent.width; spacing: 5
                Label { text: "任务限速   MiB/s  "; height: 34; verticalAlignment: Text.AlignVCenter }
                Repeater {
                    model: [0, 512, 1024, 2048, 4096, 8192, 16384]
                    Action {
                        required property int modelData
                        objectName: "queueRate-" + task.taskKey + "-" + modelData
                        text: modelData ? String(modelData / 1024) : "跟随设置"
                        Accessible.name: "任务限速 " + text
                        selected: task.limitKiB === modelData
                        primary: selected; soft: !selected
                        height: 34; inset: 12
                        onClicked: task.stage.setTaskLimit(task.taskKey, modelData)
                    }
                }
            }
            Note { text: task.failed ? [task.errorCategory, task.errorText].filter(Boolean).join("  ·  ")
                                     : task.running && (task.meta.includes(task.statusText) || task.statusText.startsWith("并发上限 ")) ? "" : task.statusText
                   color: task.failed ? task.t.stateError : task.t.textSecondary }
            Note {
                text: task.canAutoRetry && !task.autoAttempt ? "开启后，网络故障会依次等待 10、30、90 秒再试。退出应用后停止。" : ""
            }
            Note { text: task.recoveryText }
            Note { text: task.recoveryAction === "scheduled" ? "已安排自动重试  " + Qt.formatDateTime(new Date(Number(task.retryAtMs)), "MM-dd hh:mm") : "" }
            DownloadWaveformCanvas {
                visible: task.waveform.length > 0 || task.chunkMap.length > 0
                width: parent.width
                tokens: task.t; waveform: task.waveform; chunkMap: task.chunkMap
                strokeColor: task.t.progress; active: task.running
            }
            StageLedStrip {
                width: parent.width; visible: task.stages.length > 0
                tokens: task.t; stages: task.stages
            }
            Flow {
                width: parent.width; spacing: 6
                Action {
                    objectName: "queueAuto-" + task.taskKey
                    visible: (task.canAutoRetry || task.autoAttempt > 0) && task.recoveryAction !== "waiting"
                    text: task.autoAttempt ? "停止后续重试" : "自动重试 3 次"
                    soft: true
                    onClicked: task.stage.toggleNetworkRetry(task.taskKey)
                }
                Action {
                    visible: task.canPrioritize
                    text: task.priority ? "取消优先" : "优先下载"
                    onClicked: task.stage.setTaskPriority(task.taskKey, task.priority ? 0 : 1)
                }
                Action {
                    objectName: "queueProduct-" + task.taskKey
                    visible: task.complete
                    text: "打开或重新关联成品"
                    glyph: "file"
                    onClicked: task.stage.relinkTask(task.taskKey)
                }
                Action { visible: task.canOpenLocation; text: "打开目录"; glyph: "file"; onClicked: task.stage.openSaveLocation(task.taskKey) }
                Action { visible: task.canRetryInDirectory && task.recoveryAction !== "directory"; text: "换目录重试"; onClicked: task.stage.retryTaskInDirectory(task.taskKey) }
                Action {
                    visible: ["directory", "account", "scheduled", "waiting", "reparse"].includes(task.recoveryAction)
                    text: "立即重试"; glyph: "retry"
                    onClicked: task.stage.retryTask(task.taskKey)
                }
                Action { visible: task.canCancel; text: "取消任务"; onClicked: task.stage.cancelTask(task.taskKey) }
                Action {
                    visible: task.removable
                    objectName: "queueDetailRemove-" + task.taskKey
                    text: task.discardPartial ? (removeAction.confirmPending ? "确认清理？" : "移除并清理未完成下载") : "移出队列"
                    Accessible.name: text
                    onClicked: removeAction.requestRemoval()
                }
            }

        }
    }
}
