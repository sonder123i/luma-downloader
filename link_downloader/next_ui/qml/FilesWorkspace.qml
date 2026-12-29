import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// General download manager workspace: black-and-white body, accent only for
// selection, progress and actionable states. Pure QML controls (Basic-free).
Item {
    id: root
    objectName: "filesWorkspace"
    required property var tokens
    required property var cb

    property int pageTab: 0
    property string statusFilter: "all"
    property string categoryFilter: "all"
    property string engineChoice: "auto"
    property bool advancedOpen: false
    property var detailData: root.cb.detail
    readonly property string detailIdentity: JSON.stringify([root.cb.selectedTaskId, detailData && detailData.status])
    property string pendingAction: ""
    onDetailIdentityChanged: pendingAction = ""
    Timer { id: detailReset; interval: 4000; onTriggered: root.pendingAction = "" }
    function confirmDetail(action) {
        if (!detailData || !detailData.taskId || detailData.taskId !== cb.selectedTaskId) return
        if (pendingAction !== action) {
            pendingAction = action
            detailReset.restart()
            return
        }
        pendingAction = ""
        if (action === "remove") cb.removeTask(detailData.taskId)
        else cb.restartFresh(detailData.taskId)
    }
    property int delayMinutes: 0
    property int segConnections: 4
    readonly property bool narrow: root.width < 1040

    Popup {
        id: rejoin
        property string taskKey: ""
        property bool rejected: false
        anchors.centerIn: parent
        width: Math.min(420, root.width - 20)
        modal: true
        focus: true
        onOpened: originalLink.forceActiveFocus()
        onClosed: { originalLink.clear(); taskKey = ""; rejected = false }
        contentItem: ColumnLayout {
            Label { text: "补回原链接并继续下载" }
            TextField {
                id: originalLink
                objectName: "filesOriginalLink"
                Layout.fillWidth: true
                placeholderText: "请粘贴创建此任务时的完整链接"
                echoMode: TextInput.Password
                onTextEdited: rejoin.rejected = false
            }
            Label {
                visible: rejoin.rejected
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: "未能接回任务。请核对原链接与任务状态。旧任务缺少来源记录时需新建下载。"
            }
            RowLayout {
                FileButton { tokens: root.tokens; text: "取消"; onClicked: rejoin.close() }
                FileButton {
                    objectName: "filesConfirmLink"
                    tokens: root.tokens
                    text: "继续下载"
                    onClicked: {
                        if (root.cb.resumeWithOriginalLink(rejoin.taskKey, originalLink.text)) rejoin.close()
                        else rejoin.rejected = true
                    }
                }
            }
        }
    }

    onVisibleChanged: {
        pendingAction = ""
        if (cb) cb.setPageVisible(visible)
    }
    Connections {
        target: root.cb
        function onBatchPageRequested() { root.pageTab = 1 }
    }

    component NumStepper: RowLayout {
        property alias value: rootValue.value
        property int minimum: 0
        property int maximum: 8
        property string label: ""
        QtObject {
            id: rootValue
            property int value: 0
        }
        spacing: 4
        Text { visible: label.length > 0; text: label; font.pixelSize: 11; color: root.tokens.textSecondary }
        FileButton { text: "-"; implicitWidth: 28; onClicked: rootValue.value = Math.max(minimum, rootValue.value - 1) }
        Text { text: rootValue.value; font.pixelSize: 12; color: root.tokens.textPrimary; horizontalAlignment: Text.AlignHCenter; Layout.minimumWidth: 22 }
        FileButton { text: "+"; implicitWidth: 28; onClicked: rootValue.value = Math.min(maximum, rootValue.value + 1) }
    }

    Rectangle {
        anchors.fill: parent
        color: root.tokens.stageBg0
        radius: 18
        border.width: 1
        border.color: root.tokens.borderHairline
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 20
        spacing: 10

        // Top toolbar
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            Repeater {
                model: ["下载任务", "批量导入", "下载设置"]
                delegate: Rectangle {
                    required property int index
                    required property string modelData
                    Layout.preferredHeight: 30
                    Layout.preferredWidth: tabLabel.implicitWidth + 26
                    radius: 15
                    color: root.pageTab === index ? root.tokens.textPrimary : "transparent"
                    border.width: 1
                    border.color: root.pageTab === index ? root.tokens.textPrimary : root.tokens.borderHairline
                    Text {
                        id: tabLabel
                        anchors.centerIn: parent
                        text: modelData
                        font.pixelSize: 13
                        color: root.pageTab === index ? root.tokens.stageBg0 : root.tokens.textPrimary
                    }
                    MouseArea { anchors.fill: parent; onClicked: root.pageTab = index }
                }
            }
            Text {
                text: "总速度 " + root.cb.speedTextFormat(root.cb.totalSpeedBps)
                      + "  ·  下载中 " + root.cb.activeCount + "  ·  等待 " + root.cb.queuedCount
                font.pixelSize: 12
                color: root.tokens.textSecondary
            }
            Item { Layout.fillWidth: true }
            Text {
                visible: root.cb.noticeText.length > 0
                Layout.maximumWidth: 320
                text: root.cb.noticeText
                elide: Text.ElideRight
                font.pixelSize: 12
                color: root.tokens.textSecondary
            }
            Text {
                visible: root.cb.errorText.length > 0
                Layout.maximumWidth: 300
                text: root.cb.errorText
                elide: Text.ElideMiddle
                font.pixelSize: 12
                color: root.tokens.stateError
            }
            FileToggle {
                label: "文件下载"
                tokens: root.tokens
                checked: root.cb.enabled
                onToggled: root.cb.setEnabled(checked)
            }
        }

        // ------------------------------ Tasks page
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 10
            visible: root.pageTab === 0

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 36
                    radius: 8
                    color: root.tokens.field
                    border.width: urlInput.activeFocus ? 2 : 1
                    border.color: urlInput.activeFocus ? root.tokens.focusRing : root.tokens.borderHairline
                    TextInput {
                        id: urlInput
                        objectName: "filesUrlInput"
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        anchors.rightMargin: 10
                        verticalAlignment: TextInput.AlignVCenter
                        clip: true
                        selectByMouse: true
                        text: root.cb.defaultInputUrl
                        font.pixelSize: 13
                        color: root.tokens.textPrimary
                        onAccepted: root.cb.previewDownload(text, root.engineChoice)
                        Text {
                            anchors.fill: parent
                            verticalAlignment: Text.AlignVCenter
                            visible: !urlInput.text.length
                            text: "粘贴文件链接，或到「批量导入」一次粘贴多行"
                            font.pixelSize: 12
                            color: root.tokens.textMuted
                        }
                    }
                }
                FileButton {
                    objectName: "filesNewBtn"
                    tokens: root.tokens
                    primary: true
                    Layout.preferredHeight: 36
                    text: root.cb.busy ? "探测中…" : "新建下载"
                    enabled: !root.cb.busy && root.cb.enabled
                    onClicked: root.cb.previewDownload(urlInput.text, root.engineChoice)
                }
                FileButton {
                    tokens: root.tokens
                    text: "识别剪贴板"
                    visible: !root.narrow && root.cb.clipboardEnabled
                    onClicked: {
                        var c = root.cb.readClipboardCandidate()
                        if (c) { urlInput.text = c; root.cb.previewDownload(c, root.engineChoice) }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 5
                Repeater {
                    model: [
                        {key: "all", label: "全部"}, {key: "downloading", label: "下载中"},
                        {key: "waiting", label: "等待中"}, {key: "paused", label: "已暂停"},
                        {key: "scheduled", label: "计划"}, {key: "completed", label: "已完成"},
                        {key: "failed", label: "失败"}
                    ]
                    delegate: Rectangle {
                        required property var modelData
                        Layout.preferredHeight: 27
                        Layout.preferredWidth: fLabel.implicitWidth + 18
                        radius: 13
                        color: root.statusFilter === modelData.key ? root.tokens.selection : "transparent"
                        border.width: 1
                        border.color: root.statusFilter === modelData.key ? root.tokens.textSecondary : root.tokens.borderHairline
                        Text {
                            id: fLabel
                            anchors.centerIn: parent
                            text: modelData.label
                            font.pixelSize: 12
                            color: root.tokens.textPrimary
                        }
                        MouseArea {
                            anchors.fill: parent
                            onClicked: { root.statusFilter = modelData.key; root.cb.setFilterStatus(modelData.key) }
                        }
                    }
                }
                Item { Layout.fillWidth: true }
                Rectangle {
                    Layout.preferredWidth: root.narrow ? 100 : 170
                    Layout.preferredHeight: 28
                    radius: 7
                    color: root.tokens.field
                    border.width: 1
                    border.color: root.tokens.borderHairline
                    TextInput {
                        anchors.fill: parent
                        anchors.leftMargin: 8
                        verticalAlignment: TextInput.AlignVCenter
                        clip: true
                        font.pixelSize: 12
                        color: root.tokens.textPrimary
                        onTextChanged: root.cb.setSearch(text)
                    }
                    Text {
                        anchors.left: parent.left
                        anchors.leftMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                        visible: parent.children[0].text.length === 0
                        text: "搜索"
                        font.pixelSize: 11
                        color: root.tokens.textMuted
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 5
                FileSelect {
                    tokens: root.tokens
                    options: [
                        {text: "全部类型", value: "all"}, {text: "视频", value: "video"},
                        {text: "音频", value: "audio"}, {text: "图片/图集", value: "image"},
                        {text: "文档", value: "document"}, {text: "软件", value: "software"},
                        {text: "压缩包", value: "archive"}, {text: "其他文件", value: "other"}
                    ]
                    onActivated: { root.categoryFilter = value; root.cb.setFilterCategory(value) }
                }
                FileSelect {
                    tokens: root.tokens
                    implicitWidth: 96
                    options: [
                        {text: "默认排序", value: "created"}, {text: "按名称", value: "name"},
                        {text: "按大小", value: "size"}, {text: "按速度", value: "speed"}
                    ]
                    onActivated: root.cb.setSortKey(value)
                }
                FileButton { tokens: root.tokens; text: "全选"; onClicked: root.cb.batchSelectTasks("all") }
                FileButton { tokens: root.tokens; text: "反选"; onClicked: root.cb.batchSelectTasks("invert") }
                FileButton { objectName: "filesBatchPause"; tokens: root.tokens; text: "批量暂停"; onClicked: root.cb.pauseTask("") }
                FileButton { tokens: root.tokens; text: "批量继续"; onClicked: root.cb.resumeTask("") }
                FileButton { tokens: root.tokens; text: "批量取消"; visible: !root.narrow; onClicked: root.cb.cancelTask("") }
                Item { Layout.fillWidth: true }
                FileToggle {
                    label: "剪贴板识别"
                    tokens: root.tokens
                    checked: root.cb.clipboardEnabled
                    onToggled: root.cb.setClipboardEnabled(checked)
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 12

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 700
                    Layout.minimumWidth: 260
                    Layout.fillHeight: true
                    radius: 12
                    color: root.tokens.stageBg1
                    border.width: 1
                    border.color: root.tokens.borderHairline
                    clip: true

                    ListView {
                        id: taskList
                        objectName: "filesTaskList"
                        anchors.fill: parent
                        anchors.margins: 6
                        model: root.cb.model
                        spacing: 4
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds

                        delegate: Rectangle {
                            required property string taskId
                            required property string filename
                            required property string statusText
                            required property string status
                            required property real progress
                            required property string sizeText
                            required property string speedText
                            required property string etaText
                            required property string errorText
                            required property bool canPause
                            required property bool canResume
                            required property bool needsLink
                            required property bool canCancel
                            required property bool canOpen
                            required property bool canRetry
                            required property bool checked

                            id: rowItem
                            width: taskList.width
                            height: errorText.length > 0 && status === "failed" ? 86 : 72
                            radius: 9
                            color: (taskId === root.cb.selectedTaskId) ? root.tokens.selection
                                   : (checked ? root.tokens.hoverFill : "transparent")
                            border.width: 1
                            border.color: (taskId === root.cb.selectedTaskId) ? root.tokens.textSecondary : "transparent"

                            MouseArea {
                                anchors.fill: parent
                                onClicked: root.cb.selectTask(taskId)
                            }

                            ColumnLayout {
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 5

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    FileCheckBox {
                                        checked: rowItem.checked
                                        onToggled: function(c) { root.cb.toggleTaskChecked(taskId) }
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: rowItem.filename
                                        elide: Text.ElideMiddle
                                        font.pixelSize: 14
                                        font.weight: Font.Medium
                                        color: root.tokens.textPrimary
                                        textFormat: Text.PlainText
                                    }
                                    Text {
                                        text: rowItem.statusText
                                        font.pixelSize: 12
                                        color: rowItem.status === "failed" ? root.tokens.stateError : root.tokens.textSecondary
                                    }
                                    Text {
                                        visible: !root.narrow
                                        text: rowItem.sizeText
                                        font.pixelSize: 12
                                        color: root.tokens.textSecondary
                                    }
                                }

                                Text {
                                    visible: rowItem.status === "failed" && rowItem.errorText.length > 0
                                    Layout.fillWidth: true
                                    text: rowItem.errorText
                                    elide: Text.ElideRight
                                    font.pixelSize: 11
                                    color: root.tokens.stateError
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 10
                                    Rectangle {
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: 5
                                        radius: 2.5
                                        color: root.tokens.hoverFill
                                        Rectangle {
                                            width: rowItem.progress >= 0 ? Math.max(0, Math.min(1, rowItem.progress)) * parent.width : 0
                                            height: parent.height
                                            radius: 2.5
                                            color: root.tokens.progress
                                        }
                                    }
                                    Text {
                                        Layout.preferredWidth: 72
                                        horizontalAlignment: Text.AlignRight
                                        text: rowItem.speedText
                                        font.pixelSize: 11
                                        color: root.tokens.textSecondary
                                    }
                                    Row {
                                        spacing: 4
                                        FileButton {
                                            visible: rowItem.canPause || rowItem.canResume
                                            tokens: root.tokens
                                            objectName: rowItem.needsLink ? "filesRejoin" : ""
                                            text: rowItem.needsLink ? "补原链接" : rowItem.canPause ? "暂停" : "继续"
                                            implicitHeight: 25
                                            onClicked: {
                                                if (rowItem.needsLink) {
                                                    rejoin.taskKey = rowItem.taskId
                                                    rejoin.open()
                                                } else if (rowItem.canPause) root.cb.pauseTask(rowItem.taskId)
                                                else root.cb.resumeTask(rowItem.taskId)
                                            }
                                        }
                                        FileButton {
                                            visible: rowItem.canRetry
                                            tokens: root.tokens
                                            text: "重试"
                                            implicitHeight: 25
                                            onClicked: root.cb.retryTask(rowItem.taskId)
                                        }
                                        FileButton {
                                            visible: rowItem.canOpen
                                            tokens: root.tokens
                                            text: "打开"
                                            implicitHeight: 25
                                            onClicked: root.cb.openTaskFile(rowItem.taskId)
                                        }
                                        FileButton {
                                            visible: rowItem.canCancel
                                            tokens: root.tokens
                                            text: "取消"
                                            implicitHeight: 25
                                            onClicked: root.cb.cancelTask(rowItem.taskId)
                                        }
                                    }
                                }
                            }
                        }

                        Text {
                            anchors.centerIn: parent
                            visible: taskList.count === 0
                            text: "还没有下载任务\n在上方粘贴文件链接，或切换到「批量导入」"
                            horizontalAlignment: Text.AlignHCenter
                            color: root.tokens.textMuted
                            font.pixelSize: 14
                            lineHeight: 1.6
                        }
                    }
                }

                ColumnLayout {
                    Layout.preferredWidth: root.narrow ? 240 : 310
                    Layout.minimumWidth: 230
                    Layout.fillHeight: true
                    spacing: 10

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 126
                        radius: 12
                        color: root.tokens.stageBg1
                        border.width: 1
                        border.color: root.tokens.borderHairline
                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 4
                            RowLayout {
                                Layout.fillWidth: true
                                Text { text: "实时速度"; font.pixelSize: 12; color: root.tokens.textSecondary }
                                Item { Layout.fillWidth: true }
                                Text {
                                    text: root.cb.speedTextFormat(root.cb.totalSpeedBps)
                                    font.pixelSize: 12
                                    color: root.tokens.textPrimary
                                }
                            }
                            Canvas {
                                id: speedCanvas
                                objectName: "filesSpeedCanvas"
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                property var samples: root.cb.speedSamples
                                Connections {
                                    target: root.cb
                                    function onSpeedSamplesChanged() { speedCanvas.requestPaint() }
                                }
                                onPaint: {
                                    var ctx = getContext("2d")
                                    ctx.clearRect(0, 0, width, height)
                                    var s = samples || []
                                    if (!s || s.length < 2) return
                                    var maxV = 1024
                                    for (var i = 0; i < s.length; i++) {
                                        if (s[i].speed > maxV) maxV = s[i].speed
                                    }
                                    maxV *= 1.15
                                    ctx.strokeStyle = root.tokens.textPrimary
                                    ctx.lineWidth = 1.8
                                    ctx.beginPath()
                                    var stepX = width / Math.max(1, s.length - 1)
                                    var penDown = false
                                    for (var j = 0; j < s.length; j++) {
                                        var x = j * stepX
                                        var y = height - Math.min(1, s[j].speed / maxV) * (height - 6)
                                        if (s[j].paused) { penDown = false; continue }
                                        if (!penDown) { ctx.moveTo(x, y); penDown = true }
                                        else ctx.lineTo(x, y)
                                    }
                                    ctx.stroke()
                                }
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        radius: 12
                        color: root.tokens.stageBg1
                        border.width: 1
                        border.color: root.tokens.borderHairline

                        Flickable {
                            anchors.fill: parent
                            anchors.margins: 12
                            clip: true
                            contentWidth: width
                            contentHeight: detailCol.height
                            ColumnLayout {
                                id: detailCol
                                width: parent.width
                                spacing: 8
                                property var d: root.cb.detail
                                Text {
                                    Layout.fillWidth: true
                                    text: detailData && detailData.filename ? detailData.filename : "选择一个任务查看详情"
                                    wrapMode: Text.WrapAnywhere
                                    font.pixelSize: 13
                                    font.weight: Font.Medium
                                    color: root.tokens.textPrimary
                                }
                                Text {
                                    visible: !!(detailData && detailData.taskId)
                                    Layout.fillWidth: true
                                    textFormat: Text.PlainText
                                    text: detailData && detailData.taskId ? (
                                        "引擎：" + (detailData.engineUsed || detailData.engineRequested || "auto") + "\n"
                                        + "大小：" + (detailData.sizeText || "待定") + "  已下载：" + (detailData.downloadedText || "0 B") + "\n"
                                        + "当前：" + (detailData.speedText || "—") + "  剩余：" + (detailData.etaText || "待定") + "\n"
                                        + "平均：" + (detailData.avgSpeedText || "待定") + "  峰值：" + (detailData.peakSpeedText || "待定") + "\n"
                                        + "分段：" + (detailData.segmentInfo || "单连接") + "  断点：" + (detailData.resumeSupported ? "支持" : "不支持") + "\n"
                                        + "校验：" + (detailData.checksumText || "—") + "\n"
                                        + "完成：" + (detailData.completedAtText || "—") + "\n"
                                        + "地址：" + (detailData.displayUrl || "") + "\n"
                                        + (detailData.errorMessage ? ("原因：" + detailData.errorMessage + "\n" + (detailData.errorActionHint || "")) : "")
                                    ) : ""
                                    font.pixelSize: 11
                                    lineHeight: 1.45
                                    color: root.tokens.textSecondary
                                    wrapMode: Text.WrapAnywhere
                                }
                                RowLayout {
                                    visible: !!(detailData && detailData.taskId)
                                    spacing: 5
                                    FileButton { tokens: root.tokens; text: "打开目录"; onClicked: root.cb.openTaskFolder(root.cb.selectedTaskId) }
                                    FileButton { tokens: root.tokens; text: "置顶"; visible: detailData && detailData.status === "queued"; onClicked: root.cb.setPriority(2, root.cb.selectedTaskId) }
                                    FileButton {
                                        tokens: root.tokens
                                        visible: !!(detailData && detailData.taskId && !["running", "probing"].includes(detailData.status))
                                        text: root.pendingAction === "remove" ? (detailData && detailData.status === "completed" ? "确认移出？" : "确认清理断点？") : "移除记录"
                                        onClicked: root.confirmDetail("remove")
                                    }
                                }
                                FileButton {
                                    visible: !!(detailData && (detailData.status === "failed" || detailData.status === "cancelled"))
                                    tokens: root.tokens
                                    text: root.pendingAction === "fresh" ? "确认放弃断点重新下载？" : "重新下载（全新）"
                                    onClicked: root.confirmDetail("fresh")
                                }
                            }
                        }
                    }
                }
            }
        }

        // ------------------------------ Batch import page
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 10
            visible: root.pageTab === 1

            Text {
                text: "粘贴多行 HTTP/HTTPS 链接，或从 TXT 导入。带参数的 URL 不会被错误合并；重复与无效项单独标记。"
                font.pixelSize: 12
                color: root.tokens.textSecondary
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 124
                radius: 8
                color: root.tokens.field
                border.width: 1
                border.color: root.tokens.borderHairline
                TextArea {
                    id: batchInput
                    objectName: "filesBatchInput"
                    anchors.fill: parent
                    anchors.margins: 8
                    placeholderText: "每行一个链接，例如：\nhttps://example.com/package.zip\nhttps://example.com/report.pdf"
                    font.pixelSize: 12
                    color: root.tokens.textPrimary
                    wrapMode: TextEdit.NoWrap
                    onTextChanged: {
                        root.cb.invalidateBatchPreview()
                        batchSummary.text = text.trim().length > 0 ? "输入已变更，请先点击「解析预览」" : ""
                    }
                }
            }
            RowLayout {
                spacing: 6
                FileButton {
                    tokens: root.tokens
                    text: "解析预览"
                    onClicked: {
                        var r = root.cb.parseBatchPreview(batchInput.text)
                        batchSummary.text = "有效 " + r.valid + " · 重复 " + r.duplicate + " · 无效 " + r.invalid + " · 已选 " + root.cb.batchSelectedCount()
                    }
                }
                FileButton {
                    tokens: root.tokens
                    text: "导入 TXT"
                    onClicked: {
                        var r = root.cb.previewTxtImport("", "")
                        if (r && r.total !== undefined)
                            batchSummary.text = "有效 " + r.valid + " · 重复 " + r.duplicate + " · 无效 " + r.invalid
                    }
                }
                FileButton { tokens: root.tokens; text: "全选"; onClicked: { root.cb.batchSelectMode("all"); batchSummary.text = "已选 " + root.cb.batchSelectedCount() } }
                FileButton { tokens: root.tokens; text: "反选"; onClicked: { root.cb.batchSelectMode("invert"); batchSummary.text = "已选 " + root.cb.batchSelectedCount() } }
                FileButton { tokens: root.tokens; text: "取消全选"; onClicked: { root.cb.batchSelectMode("none"); batchSummary.text = "已选 0" } }
                Text { id: batchSummary; font.pixelSize: 12; color: root.tokens.textSecondary }
                Item { Layout.fillWidth: true }
                FileButton {
                    tokens: root.tokens
                    primary: true
                    text: "批量创建任务"
                    enabled: root.cb.enabled && !root.cb.batchPreviewDirty
                    onClicked: {
                        var created = root.cb.createFromBatch("", root.engineChoice, "", 0)
                        if (created > 0 && root.cb.batchSelectedCount() === 0)
                            root.pageTab = 0
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 10
                color: root.tokens.stageBg1
                border.width: 1
                border.color: root.tokens.borderHairline
                ListView {
                    id: batchList
                    anchors.fill: parent
                    anchors.margins: 8
                    model: root.cb.batchModel
                    spacing: 4
                    clip: true
                    delegate: RowLayout {
                        required property int index
                        required property string url
                        required property string status
                        required property string reason
                        required property bool checked
                        width: batchList.width
                        height: 30
                        spacing: 8
                        FileCheckBox {
                            checked: parent.checked
                            enabled: parent.status === "valid"
                            onToggled: function(c) { root.cb.toggleBatchRow(index) }
                        }
                        Text {
                            Layout.fillWidth: true
                            text: parent.url
                            elide: Text.ElideMiddle
                            font.pixelSize: 12
                            color: root.tokens.textPrimary
                            textFormat: Text.PlainText
                        }
                        Text {
                            text: parent.status === "valid" ? "可下载" : (parent.reason || parent.status)
                            font.pixelSize: 11
                            color: parent.status === "invalid" ? root.tokens.stateError : root.tokens.textMuted
                        }
                    }
                }
            }
        }

        // ------------------------------ Settings page
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 10
            visible: root.pageTab === 2

            Flickable {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: width
                contentHeight: settingsCol.height
                ColumnLayout {
                    id: settingsCol
                    width: parent.width
                    spacing: 12
                    Text { text: "通用文件下载设置（保存后立即生效并持久化）"; font.pixelSize: 14; font.weight: Font.DemiBold; color: root.tokens.textPrimary }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Text { text: "默认保存目录"; Layout.preferredWidth: 130; color: root.tokens.textSecondary; font.pixelSize: 12 }
                        Rectangle {
                            Layout.fillWidth: true; Layout.preferredHeight: 30; radius: 6
                            color: root.tokens.field; border.width: 1; border.color: root.tokens.borderHairline
                            TextInput {
                                id: setSaveDir
                                anchors.fill: parent; anchors.leftMargin: 8
                                verticalAlignment: TextInput.AlignVCenter
                                text: root.cb.settings.save_dir || ""
                                color: root.tokens.textPrimary; font.pixelSize: 12
                            }
                        }
                        FileButton { tokens: root.tokens; text: "选择"; onClicked: { var d = root.cb.chooseSaveDir(setSaveDir.text); if (d) setSaveDir.text = d } }
                    }

                    RowLayout {
                        Layout.fillWidth: true; spacing: 16
                        NumStepper { id: setConcurrent; minimum: 1; maximum: 20; value: root.cb.settings.max_concurrent_tasks || 3; label: "同时下载任务数" }
                        NumStepper { id: setTaskConns; minimum: 1; maximum: 8; value: root.cb.settings.task_connection_budget || 4; label: "单任务连接预算" }
                        NumStepper { id: setGlobalConns; minimum: 4; maximum: 64; value: root.cb.settings.global_connection_budget || 12; label: "全局连接预算" }
                    }

                    RowLayout {
                        Layout.fillWidth: true; spacing: 16
                        NumStepper { id: setGlobalRateMib; minimum: 0; maximum: 1024; value: Math.round((root.cb.settings.global_speed_bps || 0) / 1048576); label: "全局限速（MiB/s，0 不限）" }
                        NumStepper { id: setRetries; minimum: 0; maximum: 10; value: root.cb.settings.auto_retries || 0; label: "自动重试次数" }
                    }

                    RowLayout {
                        Layout.fillWidth: true; spacing: 10
                        Text { text: "默认引擎"; color: root.tokens.textSecondary; font.pixelSize: 12 }
                        FileSelect {
                            id: setEngine
                            tokens: root.tokens
                            currentIndex: root.cb.settings.default_engine === "native" ? 1 : (root.cb.settings.default_engine === "aria2" ? 2 : 0)
                            options: [{text: "自动", value: "auto"}, {text: "原生", value: "native"}, {text: "aria2（需准入/开启）", value: "aria2"}]
                        }
                        Text { text: "同名文件"; color: root.tokens.textSecondary; font.pixelSize: 12 }
                        FileSelect {
                            id: setConflict
                            tokens: root.tokens
                            currentIndex: root.cb.settings.conflict_policy === "skip" ? 1 : 0
                            options: [{text: "自动重命名", value: "rename"}, {text: "跳过", value: "skip"}]
                        }
                        Text { text: "完成动作"; color: root.tokens.textSecondary; font.pixelSize: 12 }
                        FileSelect {
                            id: setCompletion
                            tokens: root.tokens
                            currentIndex: root.cb.settings.completion_action === "notify" ? 1 : (root.cb.settings.completion_action === "open_dir" ? 2 : 0)
                            options: [{text: "仅更新状态", value: "status"}, {text: "系统通知", value: "notify"}, {text: "打开目录", value: "open_dir"}]
                        }
                    }

                    RowLayout {
                        spacing: 24
                        FileToggle { tokens: root.tokens; label: "完成后系统通知"; checked: root.cb.settings.notify_on_complete !== false; onToggled: function(v) { root.cb.updateSettings({"notify_on_complete": v}) } }
                        FileToggle { tokens: root.tokens; label: "剪贴板识别（用户主动开启）"; checked: root.cb.clipboardEnabled; onToggled: function(v) { root.cb.setClipboardEnabled(v) } }
                    }

                    Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: root.tokens.borderHairline }
                    Text { text: "实验引擎独立开关（aria2 在 E01 实验中未准入，默认不进正式包，关闭不影响原生下载与历史记录）"; color: root.tokens.textSecondary; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
                    FileToggle {
                        tokens: root.tokens; label: "启用可选 aria2 引擎"
                        checked: root.cb.settings.aria2_enabled === true
                        onToggled: function(v) { root.cb.updateSettings({"aria2_enabled": v}) }
                    }

                    RowLayout {
                        spacing: 10
                        FileButton {
                            tokens: root.tokens; primary: true; text: "保存上述设置"
                            onClicked: {
                                root.cb.updateSettings({
                                    "save_dir": setSaveDir.text,
                                    "max_concurrent_tasks": setConcurrent.value,
                                    "task_connection_budget": setTaskConns.value,
                                    "global_connection_budget": setGlobalConns.value,
                                    "global_speed_bps": setGlobalRateMib.value * 1048576,
                                    "auto_retries": setRetries.value,
                                    "default_engine": setEngine.currentValue,
                                    "conflict_policy": setConflict.currentValue,
                                    "completion_action": setCompletion.currentValue
                                })
                            }
                        }
                        FileButton {
                            tokens: root.tokens; text: "恢复默认设置"
                            onClicked: {
                                root.cb.updateSettings({
                                    "max_concurrent_tasks": 3, "task_connection_budget": 4, "global_connection_budget": 12,
                                    "global_speed_bps": 0, "auto_retries": 3, "default_engine": "auto",
                                    "conflict_policy": "rename", "completion_action": "status", "aria2_enabled": false
                                })
                            }
                        }
                    }
                }
            }
        }
    }

    // ------------------------------ New download confirmation modal
    Rectangle {
        anchors.fill: parent
        visible: root.cb.previewOpen
        color: root.tokens.scrim
        radius: 18
        z: 20
        MouseArea { anchors.fill: parent; onClicked: {} }

        Rectangle {
            anchors.centerIn: parent
            width: Math.min(parent.width - 48, 580)
            height: Math.min(parent.height - 36, 610)
            radius: 14
            color: root.tokens.stageBg1
            border.width: 1
            border.color: root.tokens.borderHairline
            objectName: "filesConfirmCard"

            Flickable {
                anchors.fill: parent
                anchors.margins: 20
                clip: true
                contentHeight: confirmCol.height
                contentWidth: width

                ColumnLayout {
                    id: confirmCol
                    width: parent.width
                    spacing: 10
                    property var info: root.cb.previewInfo

                    Text { text: "新建文件下载"; font.pixelSize: 18; font.weight: Font.DemiBold; color: root.tokens.textPrimary }

                    Text {
                        visible: !!(confirmCol.info && confirmCol.info.loading)
                        text: "正在探测文件大小、服务器 Range 支持与文件名…"
                        color: root.tokens.textSecondary
                        font.pixelSize: 13
                    }

                    GridLayout {
                        columns: 2
                        columnSpacing: 14
                        rowSpacing: 7
                        Layout.fillWidth: true
                        visible: !(confirmCol.info && confirmCol.info.loading)
                        Text { text: "文件名称"; color: root.tokens.textSecondary; font.pixelSize: 12 }
                        Text { Layout.fillWidth: true; text: confirmCol.info.filename || "—"; color: root.tokens.textPrimary; font.pixelSize: 13; elide: Text.ElideMiddle }
                        Text { text: "文件大小"; color: root.tokens.textSecondary; font.pixelSize: 12 }
                        Text { text: confirmCol.info.sizeText || "待定"; color: root.tokens.textPrimary; font.pixelSize: 13 }
                        Text { text: "类型 / 来源"; color: root.tokens.textSecondary; font.pixelSize: 12 }
                        Text { text: (confirmCol.info.category || "other") + "  ·  " + (confirmCol.info.domain || ""); color: root.tokens.textPrimary; font.pixelSize: 12 }
                        Text { text: "断点续传"; color: root.tokens.textSecondary; font.pixelSize: 12 }
                        Text { Layout.fillWidth: true; text: confirmCol.info.resumeText || "—"; color: root.tokens.textPrimary; font.pixelSize: 12 }
                        Text { text: "下载策略"; color: root.tokens.textSecondary; font.pixelSize: 12 }
                        Text { Layout.fillWidth: true; text: confirmCol.info.strategyText || "智能选择"; color: root.tokens.textPrimary; font.pixelSize: 12 }
                    }

                    Text {
                        Layout.fillWidth: true
                        visible: !!(confirmCol.info && confirmCol.info.displayUrl)
                        text: (confirmCol.info && confirmCol.info.displayUrl) || ""
                        elide: Text.ElideMiddle
                        color: root.tokens.textMuted
                        font.pixelSize: 11
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Text { text: "保存目录"; font.pixelSize: 12; color: root.tokens.textSecondary }
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 30
                            radius: 6
                            color: root.tokens.field
                            border.width: 1
                            border.color: root.tokens.borderHairline
                            TextInput {
                                id: confirmDirInput
                                anchors.fill: parent
                                anchors.leftMargin: 8
                                verticalAlignment: TextInput.AlignVCenter
                                clip: true
                                text: root.cb.settings.save_dir || ""
                                font.pixelSize: 12
                                color: root.tokens.textPrimary
                            }
                        }
                        FileButton {
                            tokens: root.tokens
                            text: "选择"
                            onClicked: {
                                var d = root.cb.chooseSaveDir(confirmDirInput.text)
                                if (d) confirmDirInput.text = d
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Text { text: "引擎"; font.pixelSize: 12; color: root.tokens.textSecondary }
                        FileSelect {
                            tokens: root.tokens
                            options: [
                                {text: "自动（推荐）", value: "auto"},
                                {text: "原生下载器", value: "native"},
                                {text: "aria2（需开启）", value: "aria2"}
                            ]
                            onActivated: root.engineChoice = value
                        }
                        Text { text: "重名处理"; font.pixelSize: 12; color: root.tokens.textSecondary }
                        FileSelect {
                            id: confirmConflictSel
                            tokens: root.tokens
                            implicitWidth: 120
                            options: [{text: "自动重命名", value: "rename"}, {text: "跳过", value: "skip"}]
                        }
                        Item { Layout.fillWidth: true }
                    }

                    FileButton {
                        tokens: root.tokens
                        flat: true
                        text: root.advancedOpen ? "收起高级设置 ▴" : "展开高级设置 ▾"
                        onClicked: root.advancedOpen = !root.advancedOpen
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        visible: root.advancedOpen
                        RowLayout {
                            spacing: 8
                            Text { text: "自定义文件名"; font.pixelSize: 12; color: root.tokens.textSecondary }
                            Rectangle {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 28
                                radius: 6
                                color: root.tokens.field
                                border.width: 1
                                border.color: root.tokens.borderHairline
                                TextInput {
                                    id: confirmNameInput
                                    anchors.fill: parent
                                    anchors.leftMargin: 8
                                    verticalAlignment: TextInput.AlignVCenter
                                    clip: true
                                    text: (root.cb.previewInfo && root.cb.previewInfo.filename) || ""
                                    font.pixelSize: 12
                                    color: root.tokens.textPrimary
                                }
                            }
                        }
                        RowLayout {
                            spacing: 14
                            NumStepper { id: confirmConnsStep; minimum: 1; maximum: 8; value: 4; label: "连接数" }
                            NumStepper { id: confirmDelayStep; minimum: 0; maximum: 10080; value: 0; label: "分钟后开始" }
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 28
                            radius: 6
                            color: root.tokens.field
                            border.width: 1
                            border.color: root.tokens.borderHairline
                            TextInput {
                                id: confirmShaInput
                                anchors.fill: parent
                                anchors.leftMargin: 8
                                verticalAlignment: TextInput.AlignVCenter
                                clip: true
                                font.pixelSize: 12
                                color: root.tokens.textPrimary
                            }
                            Text {
                                anchors.left: parent.left
                                anchors.leftMargin: 8
                                anchors.verticalCenter: parent.verticalCenter
                                visible: confirmShaInput.text.length === 0
                                text: "可选：输入预期 SHA-256 用于完整性校验"
                                font.pixelSize: 11
                                color: root.tokens.textMuted
                            }
                        }
                    }

                    Item { Layout.fillHeight: true }
                    RowLayout {
                        Layout.fillWidth: true
                        Item { Layout.fillWidth: true }
                        FileButton { tokens: root.tokens; Layout.preferredHeight: 36; text: "取消"; onClicked: root.cb.closePreview() }
                        FileButton {
                            tokens: root.tokens
                            primary: true
                            Layout.preferredHeight: 36
                            text: "开始下载"
                            enabled: root.cb.previewInfo && !root.cb.previewInfo.loading && root.cb.enabled
                            onClicked: {
                                var snap = root.cb.previewInfo || {}
                                var delaySec = confirmDelayStep.value * 60
                                var startAt = delaySec > 0 ? (Math.floor(Date.now() / 1000) + delaySec) : 0
                                root.cb.confirmPreview(
                                    confirmNameInput.text, confirmDirInput.text, root.engineChoice,
                                    confirmConflictSel.currentValue, confirmShaInput.text, confirmConnsStep.value,
                                    startAt, Number(snap.probeId || 0))
                            }
                        }
                    }
                }
            }
        }
    }
}
