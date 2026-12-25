import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Comic workspace: local book building, chapter picker, online source search,
// output confirmation summary, queue progress and download history.
Item {
    id: root
    objectName: "comicWorkspace"
    required property var tokens
    required property var cb

    property int pageTab: 0
    property string rangeDraft: ""
    readonly property bool hasCoolingSource: {
        const list = root.cb.sourceStatuses || [];
        for (let i = 0; i < list.length; ++i) {
            if ((list[i].cooldownRemainingSec || 0) > 0) return true;
        }
        return false;
    }

    Timer {
        id: cooldownRefreshTimer
        objectName: "sourceCooldownTimer"
        interval: 1000
        repeat: true
        running: root.visible && root.pageTab === 3 && root.hasCoolingSource
        onTriggered: root.cb.refreshSourceStatuses()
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
        anchors.margins: 22
        spacing: 14

        RowLayout {
            Layout.fillWidth: true
            spacing: 10

            Repeater {
                model: ["作品与选话", "漫画任务", "成品与历史", "来源状态"]
                delegate: Rectangle {
                    required property int index
                    required property string modelData
                    Layout.preferredHeight: 34
                    Layout.preferredWidth: label.implicitWidth + 28
                    radius: 17
                    color: root.pageTab === index ? root.tokens.textPrimary : "transparent"
                    border.width: 1
                    border.color: root.pageTab === index ? root.tokens.textPrimary : root.tokens.borderHairline
                    Text {
                        id: label
                        anchors.centerIn: parent
                        text: modelData
                        font.pixelSize: 13
                        color: root.pageTab === index ? root.tokens.stageBg0 : root.tokens.textPrimary
                    }
                    MouseArea { anchors.fill: parent; onClicked: root.pageTab = index }
                }
            }

            Item { Layout.fillWidth: true }

            Text { text: "在线来源"; font.pixelSize: 12; color: root.tokens.textSecondary }
            Switch {
                objectName: "comicOnlineSwitch"
                checked: root.cb.onlineEnabled
                onToggled: root.cb.setOnlineEnabled(checked)
                Accessible.name: "启用在线漫画来源"
            }
            Text { text: "MangaDex"; font.pixelSize: 12; color: root.tokens.textSecondary }
            Text { text: root.cb.enabled ? "功能开" : "功能关"; font.pixelSize: 11; color: root.tokens.textSecondary }
            Switch {
                objectName: "comicMasterSwitch"
                checked: root.cb.enabled
                onToggled: root.cb.setComicEnabled(checked)
                Accessible.name: "启用漫画功能"
            }
        }

        Rectangle {
            Layout.fillWidth: true
            visible: root.cb.errorText.length > 0 || root.cb.noticeText.length > 0
            Layout.preferredHeight: bannerText.implicitHeight + 18
            radius: 10
            color: root.tokens.hoverFill
            border.width: 1
            border.color: root.cb.errorText.length > 0 ? root.tokens.stateError : root.tokens.borderHairline
            Text {
                id: bannerText
                anchors.fill: parent
                anchors.margins: 9
                text: root.cb.errorText.length > 0 ? root.cb.errorText : root.cb.noticeText
                wrapMode: Text.Wrap
                font.pixelSize: 13
                color: root.cb.errorText.length > 0 ? root.tokens.stateError : root.tokens.textPrimary
            }
        }

        // ---- Page 0: detail + chapter picker ----
        RowLayout {
            visible: root.pageTab === 0
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 16

            ColumnLayout {
                Layout.preferredWidth: Math.min(330, root.width * 0.32)
                Layout.fillHeight: true
                spacing: 10

                Text { text: "来源输入"; font.pixelSize: 13; color: root.tokens.textSecondary }
                Rectangle {
                    Layout.fillWidth: true
                    height: 34
                    radius: 8
                    color: root.tokens.controlFace
                    border.width: 1
                    border.color: "#D4D4D8"
                    TextInput {
                        id: linkInput
                        objectName: "comicLinkInput"
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        anchors.rightMargin: 10
                        verticalAlignment: TextInput.AlignVCenter
                        font.pixelSize: 13
                        color: "#18181B"
                    }
                    Text {
                        anchors.left: parent.left
                        anchors.leftMargin: 10
                        anchors.verticalCenter: parent.verticalCenter
                        text: "粘贴漫画链接或输入关键词（MangaDex）"
                        font.pixelSize: 13
                        color: "#8E8E93"
                        visible: linkInput.text.length === 0 && !linkInput.activeFocus
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    ComicButton {
                        objectName: "comicSearchBtn"
                        text: root.cb.busy ? "解析中…" : "搜索/目录"
                        enabled: root.cb.onlineEnabled && !root.cb.busy && linkInput.text.trim().length > 0
                        onClicked: root.cb.searchOrOpen(linkInput.text)
                    }
                    ComicButton {
                        objectName: "comicLocalImportBtn"
                        text: "本地图片目录"
                        enabled: !root.cb.busy
                        onClicked: root.cb.chooseLocalDirectory()
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    radius: 12
                    color: root.tokens.hoverFill
                    border.width: 1
                    border.color: root.tokens.borderHairline
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 14
                        spacing: 6
                        Text {
                            Layout.fillWidth: true
                            text: root.cb.workTitle || "尚未加载作品"
                            font.pixelSize: 17
                            font.weight: Font.DemiBold
                            color: root.tokens.textPrimary
                            wrapMode: Text.Wrap
                        }
                        Text { text: "作者：" + (root.cb.workAuthor || "未知"); font.pixelSize: 12; color: root.tokens.textSecondary }
                        Text {
                            Layout.fillWidth: true
                            text: "来源：" + (root.cb.workSourceLabel || "待定") + " · " + (root.cb.workStatusText || "未知")
                            wrapMode: Text.Wrap
                            font.pixelSize: 12
                            color: root.tokens.textSecondary
                        }
                        Text { text: "目录条目：" + root.cb.chapterTotal + " 条"; font.pixelSize: 12; color: root.tokens.textSecondary }
                        Text {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            text: root.cb.workDescription || "选择本地图片目录可离线成书；搜索或粘贴链接可获取在线目录。"
                            wrapMode: Text.Wrap
                            elide: Text.ElideRight
                            maximumLineCount: 12
                            font.pixelSize: 12
                            color: root.tokens.textSecondary
                        }
                        ComicButton {
                            visible: !root.cb.isLocalBook
                            text: "刷新目录"
                            enabled: !root.cb.busy
                            onClicked: root.cb.refreshCatalog()
                        }
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 300
                Layout.fillHeight: true
                spacing: 8

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Rectangle {
                        width: 128
                        height: 32
                        radius: 8
                        color: root.tokens.controlFace
                        border.width: 1
                        border.color: "#D4D4D8"
                        Text {
                            anchors.centerIn: parent
                            text: "分组: " + (root.cb.groupFilter === "all" ? "全部" : root.cb.groupFilter.replace("lang:", ""))
                            font.pixelSize: 12
                            color: "#18181B"
                        }
                        MouseArea {
                            anchors.fill: parent
                            onClicked: {
                                var gs = root.cb.groups
                                if (!gs || gs.length === 0) return
                                if (root.cb.groupFilter === "all") root.cb.setGroupFilter(gs[0].groupId)
                                else {
                                    for (var i = 0; i < gs.length; i++) {
                                        if (gs[i].groupId === root.cb.groupFilter) {
                                            root.cb.setGroupFilter(i + 1 < gs.length ? gs[i + 1].groupId : "all")
                                            return
                                        }
                                    }
                                    root.cb.setGroupFilter("all")
                                }
                            }
                        }
                    }
                    ComicButton {
                        text: root.cb.sortDesc ? "倒序" : "正序"
                        onClicked: root.cb.setSortDesc(!root.cb.sortDesc)
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        height: 32
                        radius: 8
                        color: root.tokens.controlFace
                        border.width: 1
                        border.color: "#D4D4D8"
                        TextInput {
                            id: filterInput
                            anchors.fill: parent
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            verticalAlignment: TextInput.AlignVCenter
                            font.pixelSize: 12
                            color: "#18181B"
                            onTextChanged: root.cb.setSearchFilter(text)
                        }
                        Text {
                            anchors.left: parent.left
                            anchors.leftMargin: 10
                            anchors.verticalCenter: parent.verticalCenter
                            text: "筛选章节标题（不改变勾选）"
                            font.pixelSize: 12
                            color: "#8E8E93"
                            visible: filterInput.text.length === 0 && !filterInput.activeFocus
                        }
                    }
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 6
                    ComicButton { text: "全选/取消"; onClicked: root.cb.selectAllVisible() }
                    ComicButton { text: "反选"; onClicked: root.cb.invertVisible() }
                    ComicButton { text: "清空"; onClicked: root.cb.clearSelection() }
                    ComicButton { text: "撤销"; enabled: root.cb.selectionSummary.canUndo; onClicked: root.cb.undoSelection() }
                    ComicButton { text: "仅选未下载"; onClicked: root.cb.selectOnlyNotDownloaded() }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Rectangle {
                        Layout.preferredWidth: 128
                        height: 32
                        radius: 8
                        color: root.tokens.controlFace
                        border.width: 1
                        border.color: "#D4D4D8"
                        TextInput {
                            id: rangeInput
                            anchors.fill: parent
                            anchors.leftMargin: 8
                            verticalAlignment: TextInput.AlignVCenter
                            font.pixelSize: 12
                            color: "#18181B"
                            onTextChanged: root.rangeDraft = text
                            onAccepted: { root.cb.selectRange(root.rangeDraft); root.rangeDraft = ""; text = "" }
                        }
                        Text {
                            anchors.left: parent.left
                            anchors.leftMargin: 8
                            anchors.verticalCenter: parent.verticalCenter
                            text: "范围 1-5,8"
                            font.pixelSize: 12
                            color: "#8E8E93"
                            visible: rangeInput.text.length === 0 && !rangeInput.activeFocus
                        }
                    }
                    ComicButton {
                        text: "勾选范围"
                        enabled: root.rangeDraft.trim().length > 0
                        onClicked: { root.cb.selectRange(root.rangeDraft); root.rangeDraft = "" }
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        text: "已选 " + (root.cb.selectionSummary.selectedCount || 0)
                              + (root.cb.selectionSummary.hiddenSelectedCount > 0 ? "（隐藏 " + root.cb.selectionSummary.hiddenSelectedCount + "）" : "")
                        font.pixelSize: 12
                        color: root.tokens.textPrimary
                    }
                }

                ListView {
                    id: chapterList
                    objectName: "comicChapterList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 2
                    model: root.cb.chapterModel
                    delegate: Rectangle {
                        id: chapterDelegate
                        required property string chapterId
                        required property string groupId
                        required property string title
                        required property string groupTitle
                        required property int pageCount
                        required property bool checked
                        required property bool previewed
                        required property bool downloaded
                        width: chapterList.width
                        height: 44
                        radius: 8
                        color: previewed ? root.tokens.hoverFill : "transparent"
                        border.width: previewed ? 1 : 0
                        border.color: root.tokens.textPrimary
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 8
                            anchors.rightMargin: 8
                            spacing: 8
                            ComicCheckBox {
                                checked: chapterDelegate.checked
                                Accessible.name: "选择" + chapterDelegate.title
                                onToggled: function(c) { root.cb.setChapterChecked(chapterDelegate.groupId, chapterDelegate.chapterId, c) }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: title + (downloaded ? " · 已下载" : "")
                                elide: Text.ElideRight
                                font.pixelSize: 13
                                color: root.tokens.textPrimary
                                MouseArea { anchors.fill: parent; onClicked: root.cb.previewChapter(groupId, chapterId) }
                            }
                            Text {
                                text: pageCount > 0 ? pageCount + " 页" : groupTitle
                                font.pixelSize: 11
                                color: root.tokens.textSecondary
                            }
                        }
                    }
                }

                Text {
                    text: root.cb.previewText || "点击标题预览；勾选决定下载集合。修改筛选不会清除已勾选章节。"
                    font.pixelSize: 11
                    color: root.tokens.textSecondary
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
            }

            ColumnLayout {
                Layout.preferredWidth: Math.min(320, root.width * 0.31)
                Layout.fillHeight: true
                spacing: 8

                Text { text: "输出与确认单"; font.pixelSize: 14; font.weight: Font.DemiBold; color: root.tokens.textPrimary }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ComicButton {
                        Layout.fillWidth: true
                        text: root.cb.format === "cbz" ? "● CBZ" : "CBZ"
                        onClicked: root.cb.setFormat("cbz")
                    }
                    ComicButton {
                        Layout.fillWidth: true
                        text: root.cb.format === "epub" ? "● EPUB" : "EPUB"
                        onClicked: root.cb.setFormat("epub")
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ComicButton {
                        Layout.fillWidth: true
                        text: "方向：" + (root.cb.direction === "rtl" ? "右至左" : "左至右")
                        onClicked: root.cb.setDirection(root.cb.direction === "rtl" ? "ltr" : "rtl")
                    }
                    ComicButton {
                        Layout.fillWidth: true
                        text: "每话"
                        onClicked: root.cb.setUnitMode("chapter")
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ComicButton { Layout.fillWidth: true; text: "合卷"; onClicked: root.cb.setUnitMode("selection") }
                    ComicButton { Layout.fillWidth: true; text: "分卷草稿"; onClicked: root.cb.setUnitMode("volume2") }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Rectangle {
                        Layout.fillWidth: true
                        height: 32
                        radius: 8
                        color: root.tokens.controlFace
                        border.width: 1
                        border.color: "#D4D4D8"
                        TextInput {
                            id: outDirInput
                            anchors.fill: parent
                            anchors.leftMargin: 8
                            anchors.rightMargin: 8
                            verticalAlignment: TextInput.AlignVCenter
                            font.pixelSize: 12
                            color: "#18181B"
                            text: root.cb.outputDir
                            onAccepted: root.cb.setOutputDir(text)
                        }
                    }
                    ComicButton { text: "浏览"; onClicked: root.cb.chooseOutputDir() }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: confirmCol.implicitHeight + 22
                    radius: 10
                    color: root.tokens.hoverFill
                    border.width: 1
                    border.color: root.tokens.borderHairline
                    ColumnLayout {
                        id: confirmCol
                        anchors.fill: parent
                        anchors.margins: 11
                        spacing: 4
                        Text { text: "作品：" + (root.cb.workTitle || "待定"); font.pixelSize: 12; color: root.tokens.textPrimary; wrapMode: Text.Wrap; Layout.fillWidth: true }
                        Text { text: "来源：" + (root.cb.workSourceLabel || "待定"); font.pixelSize: 12; color: root.tokens.textSecondary }
                        Text { text: "章节数：" + (root.cb.outputPreview.chapterCount || 0) + " · 成品数：" + (root.cb.outputPreview.productCount || 0); font.pixelSize: 12; color: root.tokens.textSecondary }
                        Text { text: "格式：" + (root.cb.outputPreview.format || "") + " · " + (root.cb.outputPreview.directionLabel || ""); font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true; color: root.tokens.textSecondary }
                        Text { text: "预计大小：" + (root.cb.outputPreview.sizeText || "待定"); font.pixelSize: 12; color: root.tokens.textSecondary }
                        Text { text: "文件名示例：" + (root.cb.outputPreview.sampleName || "—"); font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true; color: root.tokens.textSecondary }
                        Text { text: "冲突处理：" + (root.cb.outputPreview.conflictText || "不覆盖已有文件"); font.pixelSize: 11; color: root.tokens.textSecondary }
                        Repeater {
                            model: root.cb.outputPreview.problems || []
                            delegate: Text {
                                required property string modelData
                                text: "注意：" + modelData
                                wrapMode: Text.Wrap
                                Layout.fillWidth: true
                                font.pixelSize: 11
                                color: root.tokens.stateError
                            }
                        }
                    }
                }

                ComicButton {
                    objectName: "comicStartBtn"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 40
                    text: root.cb.enabled ? "确认并开始下载 / 成书" : "漫画功能已关闭（仍可查看任务与成品）"
                    enabled: root.cb.enabled && root.cb.outputPreview.ready === true
                    onClicked: root.cb.startSelected()
                }

                Text {
                    text: "成功章节独立发布，缺页或损坏章节不会伪装成完整书。"
                    font.pixelSize: 11
                    color: root.tokens.textSecondary
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }
            }
        }

        // ---- Page 1: comic task queue ----
        Item {
            visible: root.pageTab === 1
            Layout.fillWidth: true
            Layout.fillHeight: true
            ListView {
                id: taskListView
                anchors.fill: parent
                clip: true
                spacing: 8
                model: root.cb.taskModel
                delegate: Rectangle {
                    required property string taskId
                    required property string title
                    required property string subtitle
                    required property string statusText
                    required property string currentChapter
                    required property int completedPages
                    required property int totalPages
                    required property int failedPages
                    required property string speedText
                    required property bool canPause
                    required property bool canResume
                    required property bool canCancel
                    required property bool canOpen
                    required property bool canRetry
                    width: ListView.view.width
                    height: 96
                    radius: 10
                    color: root.tokens.hoverFill
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 12
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 3
                            Text { text: title + " · " + subtitle; font.pixelSize: 14; font.weight: Font.DemiBold; color: root.tokens.textPrimary }
                            Text { text: currentChapter || statusText; font.pixelSize: 12; color: root.tokens.textSecondary; elide: Text.ElideRight; Layout.fillWidth: true }
                            Text {
                                text: statusText + " · 页 " + completedPages + "/" + (totalPages > 0 ? totalPages : "待定")
                                      + (failedPages > 0 ? " · 失败 " + failedPages : "") + (speedText ? " · " + speedText : "")
                                font.pixelSize: 12
                                color: root.tokens.textSecondary
                            }
                        }
                        ComicButton { visible: canPause; text: "暂停"; onClicked: root.cb.pauseTask(taskId) }
                        ComicButton { visible: canResume; text: "恢复"; onClicked: root.cb.resumeTask(taskId) }
                        ComicButton { visible: canCancel; text: "取消"; onClicked: root.cb.cancelTask(taskId) }
                        ComicButton { visible: canRetry; text: "重试"; onClicked: root.cb.retryTask(taskId) }
                        ComicButton { visible: canOpen; text: "打开成品"; onClicked: root.cb.openTaskProduct(taskId) }
                        ComicButton { visible: canOpen; text: "位置"; onClicked: root.cb.revealTaskProduct(taskId) }
                    }
                }
            }
            Text {
                anchors.centerIn: parent
                visible: taskListView.count === 0
                text: "暂无漫画任务。勾选章节并确认输出后会显示在这里。"
                color: root.tokens.textSecondary
            }
        }

        // ---- Page 2: history / library ----
        Item {
            visible: root.pageTab === 2
            Layout.fillWidth: true
            Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent
                spacing: 8
                RowLayout {
                    Layout.fillWidth: true
                    Text { text: "已保存的漫画成品（重启保留）"; font.pixelSize: 13; color: root.tokens.textSecondary; Layout.fillWidth: true }
                    ComicButton { text: "打开保存目录"; onClicked: Qt.openUrlExternally("file:///" + root.cb.outputDir.replace(/\\/g, "/")) }
                }
                ListView {
                    id: historyListView
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 6
                    model: root.cb.historyModel
                    delegate: Rectangle {
                        required property string productPath
                        required property string title
                        required property string statusText
                        required property bool canOpen
                        width: ListView.view.width
                        height: 68
                        radius: 10
                        color: root.tokens.hoverFill
                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 12
                            ColumnLayout {
                                Layout.fillWidth: true
                                Text { text: title; font.pixelSize: 13; color: root.tokens.textPrimary }
                                Text { text: statusText + " · " + productPath; font.pixelSize: 11; color: root.tokens.textSecondary; elide: Text.ElideMiddle; Layout.fillWidth: true }
                            }
                            ComicButton { visible: canOpen; text: "打开"; onClicked: root.cb.openProductPath(productPath) }
                            ComicButton { text: "所在位置"; onClicked: Qt.openUrlExternally("file:///" + productPath) }
                        }
                    }
                }
            }
        }

        // ---- Page 3: source health & status ----
        ColumnLayout {
            visible: root.pageTab === 3
            objectName: "comicSourceStatusPanel"
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 10

            Text {
                text: "来源状态与健康诊断（仅记录错误类别与冷却时间，不记录链接、令牌或凭据）"
                font.pixelSize: 12
                color: root.tokens.textSecondary
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }

            Text {
                visible: root.cb.sourceStatuses.length === 0
                text: "暂无已注册的在线漫画来源。"
                font.pixelSize: 13
                color: root.tokens.textSecondary
                Layout.fillWidth: true
            }

            ListView {
                id: sourceStatusList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 8
                model: root.cb.sourceStatuses
                delegate: Rectangle {
                    required property var modelData
                    width: sourceStatusList.width
                    height: statusCol.implicitHeight + 22
                    radius: 10
                    color: root.tokens.hoverFill
                    border.width: 1
                    border.color: (modelData.healthState === "rate_limited" || modelData.healthState === "auth_required"
                        || modelData.healthState === "unreachable" || modelData.healthState === "schema_changed"
                        || modelData.healthState === "degraded")
                        ? root.tokens.stateError : root.tokens.borderHairline

                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 11
                        spacing: 12

                        ColumnLayout {
                            id: statusCol
                            Layout.fillWidth: true
                            spacing: 4
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Text {
                                    text: (modelData.name || modelData.id) + "  v" + (modelData.version || "1.0.0")
                                    font.pixelSize: 13
                                    font.bold: true
                                    color: root.tokens.textPrimary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Rectangle {
                                    radius: 8
                                    color: "transparent"
                                    border.width: 1
                                    border.color: root.tokens.borderHairline
                                    Layout.preferredHeight: 20
                                    Layout.preferredWidth: stateLbl.implicitWidth + 14
                                    Text {
                                        id: stateLbl
                                        anchors.centerIn: parent
                                        text: modelData.healthLabel || "未检测"
                                        font.pixelSize: 11
                                        color: modelData.healthState === "healthy" ? root.tokens.textPrimary : root.tokens.textSecondary
                                    }
                                }
                            }
                            Text {
                                text: (modelData.note ? modelData.note + " · " : "")
                                    + "成功 " + (modelData.okCount || 0) + " / 失败 " + (modelData.failCount || 0)
                                    + ((modelData.cooldownRemainingSec || 0) > 0 ? " · 冷却 " + Math.ceil(modelData.cooldownRemainingSec) + "s" : "")
                                font.pixelSize: 11
                                color: root.tokens.textSecondary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                visible: (modelData.recoveryHint || "").length > 0
                                text: modelData.recoveryHint || ""
                                wrapMode: Text.Wrap
                                font.pixelSize: 11
                                color: root.tokens.textSecondary
                                Layout.fillWidth: true
                            }
                            PixelHeatmap {
                                tokens: root.tokens
                                mode: "health"
                                title: "来源健康状态分布"
                                summary: "成功 " + (modelData.okCount || 0) + " · 失败 " + (modelData.failCount || 0)
                                Layout.fillWidth: true
                                Layout.preferredHeight: 54
                                visible: (modelData.okCount || 0) + (modelData.failCount || 0) > 0
                                values: {
                                    var ok = Math.min(22, Number(modelData.okCount || 0))
                                    var fail = Number(modelData.failCount || 0)
                                    var arr = []
                                    for (var i = 0; i < 28; i++) {
                                        if (i < ok) arr.push("ok")
                                        else if (i < ok + fail) arr.push("warn")
                                        else arr.push("idle")
                                    }
                                    return arr
                                }
                            }
                        }

                        ComicButton {
                            visible: (modelData.cooldownRemainingSec || 0) > 0
                            text: "解除冷却"
                            onClicked: root.cb.resetSourceCooldown(modelData.id)
                        }
                        Switch {
                            checked: !!modelData.enabled
                            onToggled: root.cb.setSourceEnabled(modelData.id, checked)
                            Accessible.name: "切换来源 " + (modelData.name || modelData.id)
                        }
                    }
                }
            }
        }
    }
}
