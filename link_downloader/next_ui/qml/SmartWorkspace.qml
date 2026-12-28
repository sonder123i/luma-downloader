import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Unified Smart Library, Dedup, Bookshelf, Subscriptions, Presets & Automation workspace.
// Black-and-white body, restrained accent for selection / actionable states.
Item {
    id: root
    objectName: "smartWorkspace"
    required property var tokens
    required property var sb

    property int pageTab: 0
    property bool confirmRemoveOpen: false
    property bool confirmAutoOpen: false
    property bool confirmOrganizeOpen: false
    property string selectedTagInput: ""
    property string shelfMessage: ""
    property string activeBookWorkId: ""

    readonly property color bg: tokens ? tokens.stageBg0 : "#0f0f11"
    readonly property color panel: tokens ? tokens.stageBg1 : "#17171a"
    readonly property color hairline: tokens ? tokens.borderHairline : "#2a2a30"
    readonly property color fg: tokens ? tokens.textPrimary : "#f4f4f5"
    readonly property color muted: tokens ? tokens.textSecondary : "#a1a1aa"
    readonly property color faint: tokens ? tokens.textMuted : "#71717a"
    readonly property color accent: "#4f7cff"
    readonly property color accentSoft: "#29417d"
    readonly property color danger: tokens ? tokens.stateError : "#e05656"

    component SButton: Rectangle {
        property string text: ""
        property bool primary: false
        property bool enabledBtn: true
        signal clicked()
        implicitWidth: Math.max(64, sbLabel.implicitWidth + 22)
        implicitHeight: 30
        radius: 8
        opacity: enabledBtn ? 1 : 0.45
        color: primary ? fg : (ma.containsMouse ? panel : "transparent")
        border.width: 1
        border.color: primary ? fg : hairline
        Text {
            id: sbLabel
            anchors.centerIn: parent
            text: parent.text
            font.pixelSize: 13
            color: parent.primary ? bg : fg
        }
        MouseArea {
            id: ma
            anchors.fill: parent
            enabled: parent.enabledBtn
            hoverEnabled: true
            cursorShape: parent.enabledBtn ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: parent.clicked()
        }
    }

    component Chip: Rectangle {
        property string label: ""
        property bool activeChip: false
        property bool toggledState: false
        signal clicked()
        implicitWidth: Math.max(52, chipText.implicitWidth + 20)
        implicitHeight: 28
        radius: 14
        color: activeChip ? fg : (toggledState ? accentSoft : "transparent")
        border.width: 1
        border.color: activeChip || toggledState ? (activeChip ? fg : accent) : hairline
        Text {
            id: chipText
            anchors.centerIn: parent
            text: label
            font.pixelSize: 12
            color: activeChip ? bg : fg
        }
        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: parent.clicked() }
    }

    Rectangle {
        anchors.fill: parent
        color: bg
        radius: 18
        border.width: 1
        border.color: hairline
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 10

        // Section switcher
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Repeater {
                model: ["资源库", "智能补下", "批量整理", "漫画书架", "订阅中心", "下载方案", "自动化"]
                delegate: Chip {
                    required property int index
                    required property string modelData
                    objectName: "smartPageTab_" + index
                    label: modelData
                    activeChip: root.pageTab === index
                    onClicked: root.pageTab = index
                }
            }
            Item { Layout.fillWidth: true }
            Text {
                visible: root.sb.workerBusy
                text: "后台处理中…"
                font.pixelSize: 12
                color: root.muted
            }
        }

        // Confirm Remove Bar (replaces modal dialogs)
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: root.confirmRemoveOpen ? 44 : 0
            visible: root.confirmRemoveOpen
            color: root.panel
            radius: 8
            border.width: 1
            border.color: root.hairline
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 14
                anchors.rightMargin: 14
                spacing: 12
                Text {
                    Layout.fillWidth: true
                    text: "仅从资源库移出选中记录？磁盘上的原文件、下载历史和订阅全部保留，不会删除任何文件。"
                    font.pixelSize: 13
                    color: root.fg
                    elide: Text.ElideRight
                }
                SButton {
                    objectName: "smartConfirmRemoveYes"
                    text: "确认移出记录"
                    primary: true
                    onClicked: {
                        root.sb.removeFromLibrary([])
                        root.confirmRemoveOpen = false
                    }
                }
                SButton { text: "取消"; onClicked: root.confirmRemoveOpen = false }
            }
        }

        // ============================================================
        // 0. Resource Library
        // ============================================================
        ColumnLayout {
            visible: root.pageTab === 0
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 10

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                property bool narrow: root.width < 1060
                Rectangle {
                    Layout.preferredWidth: parent.narrow ? 210 : 260
                    Layout.preferredHeight: 34
                    radius: 8
                    color: root.panel
                    border.width: 1
                    border.color: root.hairline
                    TextInput {
                        id: searchInput
                        objectName: "smartLibrarySearch"
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        anchors.rightMargin: 10
                        verticalAlignment: TextInput.AlignVCenter
                        color: root.fg
                        font.pixelSize: 13
                        clip: true
                        text: root.sb.queryText
                        onTextChanged: if (text !== root.sb.queryText) root.sb.setQueryText(text)
                    }
                    Text {
                        visible: searchInput.text.length === 0
                        anchors.left: parent.left
                        anchors.leftMargin: 10
                        anchors.verticalCenter: parent.verticalCenter
                        text: "搜索标题、作者、标签、来源…"
                        font.pixelSize: 13
                        color: root.faint
                    }
                }
                SButton { text: "旧历史时间轴 →"; onClicked: ctrl.navigate("history") }
                SButton { text: "同步业务入库"; enabledBtn: !root.sb.workerBusy; onClicked: root.sb.syncAllSourcesAsync() }
                SButton { text: "检查文件状态"; enabledBtn: !root.sb.workerBusy; onClicked: root.sb.recheckAllAsync() }
                Item { Layout.fillWidth: true }
                SButton { visible: !parent.narrow; text: "封面墙"; primary: root.sb.viewMode === "grid"; onClicked: root.sb.setViewMode("grid") }
                SButton { visible: !parent.narrow; text: "列表"; primary: root.sb.viewMode === "list"; onClicked: root.sb.setViewMode("list") }
                SButton { text: "不分组"; primary: root.sb.groupMode === "none"; onClicked: root.sb.setGroupMode("none") }
                SButton { visible: !parent.narrow; text: "按作品"; primary: root.sb.groupMode === "work"; onClicked: root.sb.setGroupMode("work") }
                SButton { visible: !parent.narrow; text: "按作者"; primary: root.sb.groupMode === "author"; onClicked: root.sb.setGroupMode("author") }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Repeater {
                    model: [
                        { k: "all", l: "全部" }, { k: "recent", l: "最近下载" }, { k: "opened", l: "最近打开" },
                        { k: "favorite", l: "收藏" }, { k: "video", l: "视频" }, { k: "audio", l: "音乐" },
                        { k: "image", l: "图片" }, { k: "comic", l: "漫画" }, { k: "pan", l: "网盘" },
                        { k: "file", l: "文件" }, { k: "issues", l: "文件异常" }
                    ]
                    delegate: Chip {
                        required property var modelData
                        objectName: "smartCat_" + modelData.k
                        label: modelData.l
                        activeChip: root.sb.category === modelData.k
                        onClicked: root.sb.setCategory(modelData.k)
                    }
                }
                Item { Layout.fillWidth: true }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Text {
                    text: "共 " + root.sb.totalCount + " 项" + (root.sb.multiSelectedCount > 0 ? " · 已勾选 " + root.sb.multiSelectedCount + " 项" : "")
                    font.pixelSize: 12
                    color: root.muted
                }
                SButton { text: "本页全选"; onClicked: root.sb.selectPageAll() }
                SButton { text: "取消勾选"; enabledBtn: root.sb.multiSelectedCount > 0; onClicked: root.sb.clearMultiSelect() }
                SButton { text: "收藏切换"; enabledBtn: root.sb.totalCount > 0; onClicked: root.sb.setFavorite([], !(root.sb.detail.favorite === true)) }
                Rectangle {
                    Layout.preferredWidth: 120
                    Layout.preferredHeight: 30
                    radius: 8
                    color: root.panel
                    border.width: 1
                    border.color: root.hairline
                    TextInput {
                        id: tagInput
                        objectName: "smartTagInput"
                        anchors.fill: parent
                        anchors.margins: 6
                        color: root.fg
                        font.pixelSize: 12
                        verticalAlignment: TextInput.AlignVCenter
                        onAccepted: root.sb.addTag([], text)
                    }
                    Text { visible: tagInput.text.length === 0; anchors.left: parent.left; anchors.leftMargin: 8; anchors.verticalCenter: parent.verticalCenter; text: "加标签后回车"; font.pixelSize: 12; color: root.faint }
                }
                Item { Layout.fillWidth: true }
                PixelHeatmap {
                    tokens: root.tokens
                    mode: "activity"
                    title: ""
                    summary: ""
                    Layout.preferredWidth: 260
                    Layout.preferredHeight: 12
                    visible: root.sb.totalCount > 0
                    values: {
                        var n = Math.max(0, Number(root.sb.totalCount || 0))
                        var arr = []
                        for (var i = 0; i < 28; i++) {
                            arr.push(n > 0 ? Math.min(4, Math.ceil(n * ((i * 7 % 11 + 1) / 12))) : 0)
                        }
                        return arr
                    }
                }
                SButton { text: "打开文件"; enabledBtn: root.sb.selectedId !== ""; onClicked: root.sb.openSelected() }
                SButton { text: "定位目录"; enabledBtn: root.sb.selectedId !== ""; onClicked: root.sb.revealSelected() }
                SButton { text: "移出记录"; enabledBtn: root.sb.selectedId !== "" || root.sb.multiSelectedCount > 0; onClicked: root.confirmRemoveOpen = true }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 10

                // Main results (grid or list) or grouped list + dedicated non-overlapping footer
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 6
                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                    Text {
                        anchors.centerIn: parent
                        visible: root.sb.groupMode === "none" && root.sb.model.count === 0
                        text: "当前分类下暂无成品资源。\n下载完成的视频、音频、图集、网盘、漫画与通用文件会自动入库；\n也可点上方「同步业务入库」导入已有历史成品（不存在的文件不会入库）。"
                        horizontalAlignment: Text.AlignHCenter
                        font.pixelSize: 14
                        color: root.muted
                        lineHeight: 1.5
                    }

                    // Cover grid
                    GridView {
                        id: gridView
                        objectName: "smartLibraryGrid"
                        anchors.fill: parent
                        visible: root.sb.groupMode === "none" && root.sb.viewMode === "grid"
                        cellWidth: Math.max(170, width / Math.max(2, Math.floor(width / 200)))
                        cellHeight: 222
                        clip: true
                        model: root.sb.model
                        delegate: Rectangle {
                            required property var modelData
                            required property int index
                            objectName: "smartCard_" + index
                            width: gridView.cellWidth - 10
                            height: gridView.cellHeight - 10
                            radius: 12
                            color: modelData.selected ? root.accentSoft : root.panel
                            border.width: modelData.selected ? 2 : 1
                            border.color: modelData.selected ? root.accent : root.hairline

                            ColumnLayout {
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 6
                                Rectangle {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 112
                                    radius: 8
                                    color: "#26262b"
                                    clip: true
                                    Image {
                                        anchors.fill: parent
                                        visible: modelData.cover !== ""
                                        source: modelData.cover !== "" ? "file:///" + modelData.cover.replace(/\\/g, "/") : ""
                                        fillMode: Image.PreserveAspectCrop
                                        asynchronous: true
                                    }
                                    Text {
                                        anchors.centerIn: parent
                                        visible: modelData.cover === ""
                                        text: modelData.formatText
                                        font.pixelSize: 20
                                        font.bold: true
                                        color: "#d4d4d8"
                                    }
                                    Rectangle {
                                        anchors.top: parent.top
                                        anchors.right: parent.right
                                        anchors.margins: 6
                                        width: 24; height: 24; radius: 6
                                        color: modelData.multiChecked ? root.accent : "#d81a1a1e"
                                        Text { anchors.centerIn: parent; text: modelData.multiChecked ? "✓" : ""; color: "#fff"; font.pixelSize: 13 }
                                        MouseArea {
                                            anchors.fill: parent
                                            onClicked: root.sb.toggleMultiSelect(modelData.resourceId)
                                        }
                                    }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.title
                                    font.pixelSize: 13
                                    color: root.fg
                                    maximumLineCount: 1
                                    elide: Text.ElideRight
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.author || modelData.sourceId
                                    font.pixelSize: 11
                                    color: root.muted
                                    maximumLineCount: 1
                                    elide: Text.ElideRight
                                }
                                RowLayout {
                                    spacing: 6
                                    Text { text: modelData.qualityText; font.pixelSize: 11; color: root.muted }
                                    Text { text: "· " + modelData.sizeText; font.pixelSize: 11; color: root.faint }
                                }
                                RowLayout {
                                    spacing: 6
                                    Text {
                                        text: (modelData.favorite ? "★ " : "") + modelData.stateText
                                        font.pixelSize: 11
                                        color: modelData.summaryState === "ok" ? root.muted : root.accent
                                    }
                                    Item { Layout.fillWidth: true }
                                }
                            }
                            MouseArea {
                                anchors.fill: parent
                                acceptedButtons: Qt.LeftButton
                                onClicked: function(mouse) {
                                    if (mouse.x > width - 36 && mouse.y < 36) return
                                    root.sb.selectResource(modelData.resourceId)
                                }
                            }
                            MouseArea {
                                anchors.fill: parent
                                propagateComposedEvents: true
                                acceptedButtons: Qt.RightButton
                                onClicked: {
                                    root.sb.selectResource(modelData.resourceId)
                                    root.sb.toggleMultiSelect(modelData.resourceId)
                                }
                            }
                        }
                    }

                    // Compact list
                    ListView {
                        id: listView
                        objectName: "smartLibraryList"
                        anchors.fill: parent
                        visible: root.sb.groupMode === "none" && root.sb.viewMode === "list"
                        clip: true
                        spacing: 4
                        model: root.sb.model
                        delegate: Rectangle {
                            required property var modelData
                            required property int index
                            objectName: "smartListRow_" + index
                            width: listView.width
                            height: 52
                            radius: 8
                            color: modelData.selected ? root.accentSoft : root.panel
                            border.width: 1
                            border.color: modelData.selected ? root.accent : "transparent"
                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                spacing: 12
                                Rectangle {
                                    width: 20; height: 20; radius: 4
                                    color: modelData.multiChecked ? root.accent : "transparent"
                                    border.width: 1
                                    border.color: root.muted
                                    Text { anchors.centerIn: parent; text: modelData.multiChecked ? "✓" : ""; color: "#fff"; font.pixelSize: 12 }
                                    MouseArea { anchors.fill: parent; onClicked: root.sb.toggleMultiSelect(modelData.resourceId) }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Text { Layout.fillWidth: true; text: modelData.title; font.pixelSize: 13; color: root.fg; elide: Text.ElideRight }
                                    Text { Layout.fillWidth: true; text: modelData.author || modelData.sourceId; font.pixelSize: 11; color: root.muted; elide: Text.ElideRight }
                                }
                                Text { text: modelData.formatText + " " + modelData.qualityText; font.pixelSize: 12; color: root.muted; Layout.preferredWidth: 90 }
                                Text { text: modelData.sizeText; font.pixelSize: 12; color: root.muted; Layout.preferredWidth: 72 }
                                Text { text: modelData.stateText; font.pixelSize: 12; color: modelData.summaryState === "ok" ? root.muted : root.accent; Layout.preferredWidth: 92 }
                                Text { text: modelData.updatedText; font.pixelSize: 12; color: root.faint }
                            }
                            MouseArea { anchors.fill: parent; onClicked: root.sb.selectResource(modelData.resourceId) }
                        }
                    }

                    // Grouped aggregation list
                    ListView {
                        anchors.fill: parent
                        visible: root.sb.groupMode !== "none"
                        clip: true
                        spacing: 6
                        model: root.sb.groupModel
                        delegate: Rectangle {
                            required property var modelData
                            width: ListView.view.width
                            height: 56
                            radius: 8
                            color: root.panel
                            border.width: 1
                            border.color: root.hairline
                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 12
                                Text { Layout.fillWidth: true; text: modelData.title + (modelData.author ? "  ·  " + modelData.author : ""); font.pixelSize: 14; color: root.fg; elide: Text.ElideRight }
                                Text { text: "成品 " + modelData.downloadedCount + "/" + modelData.itemCount; font.pixelSize: 12; color: root.muted }
                            }
                        }
                    }

                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 32
                        spacing: 12
                        visible: root.sb.groupMode === "none" && root.sb.totalCount > 0
                        Item { Layout.fillWidth: true }
                        SButton { text: "上一页"; enabledBtn: root.sb.pageIndex > 0; onClicked: root.sb.prevPage() }
                        Text { text: (root.sb.pageIndex + 1) + " / " + root.sb.pageCount; color: root.muted; font.pixelSize: 12; Layout.alignment: Qt.AlignVCenter }
                        SButton { text: "下一页"; enabledBtn: root.sb.pageIndex + 1 < root.sb.pageCount; onClicked: root.sb.nextPage() }
                        Item { Layout.fillWidth: true }
                    }
                }

                // Detail side pane
                Rectangle {
                    Layout.preferredWidth: root.width < 1060 ? 230 : 300
                    Layout.fillHeight: true
                    visible: root.sb.selectedId !== ""
                    color: root.panel
                    radius: 12
                    border.width: 1
                    border.color: root.hairline
                    ScrollView {
                        anchors.fill: parent
                        anchors.margins: 14
                        contentWidth: width
                        ColumnLayout {
                            width: parent.width
                            spacing: 8
                            Text { text: "资源详情"; font.pixelSize: 12; color: root.faint }
                            Text { Layout.fillWidth: true; text: root.sb.detail.title || ""; font.pixelSize: 16; color: root.fg; wrapMode: Text.Wrap }
                            Text { Layout.fillWidth: true; text: (root.sb.detail.workTitle || "") + "  ·  " + (root.sb.detail.author || "未知作者"); font.pixelSize: 12; color: root.muted; wrapMode: Text.Wrap }
                            Text { Layout.fillWidth: true; text: "来源：" + (root.sb.detail.sourceId || "") + " · 类型：" + (root.sb.detail.contentType || ""); font.pixelSize: 12; color: root.muted; wrapMode: Text.Wrap }
                            Text {
                                Layout.fillWidth: true
                                visible: (root.sb.detail.missingAttachments || 0) > 0
                                text: "提示：缺少部分附件，可在「智能补下」选择「仅补附件」。"
                                font.pixelSize: 12
                                color: root.accent
                                wrapMode: Text.Wrap
                            }
                            Text { text: "版本与附件成品"; font.pixelSize: 13; color: root.fg }
                            Repeater {
                                model: root.sb.detail.artifacts || []
                                delegate: Rectangle {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    implicitHeight: artCol.implicitHeight + 16
                                    radius: 8
                                    color: bg
                                    border.width: 1
                                    border.color: root.hairline
                                    ColumnLayout {
                                        id: artCol
                                        anchors.left: parent.left
                                        anchors.right: parent.right
                                        anchors.top: parent.top
                                        anchors.margins: 8
                                        spacing: 4
                                        Text { Layout.fillWidth: true; text: (modelData.format || "").toUpperCase() + " · " + (modelData.quality || "标准") + " · " + modelData.sizeText; font.pixelSize: 12; color: root.fg; wrapMode: Text.Wrap }
                                        Text { Layout.fillWidth: true; text: "状态：" + modelData.fileState + " · 校验：" + modelData.integrity; font.pixelSize: 11; color: root.muted }
                                        Text { Layout.fillWidth: true; text: modelData.locator; font.pixelSize: 10; color: root.faint; wrapMode: Text.WrapAnywhere }
                                    }
                                }
                            }
                            SButton { Layout.fillWidth: true; text: "文件被移动？重新定位"; onClicked: root.sb.pickRelocateSelected() }
                            Text { text: "关联任务"; font.pixelSize: 13; color: root.fg }
                            Text { Layout.fillWidth: true; text: root.sb.detail.taskSummary || ""; font.pixelSize: 11; color: root.muted; wrapMode: Text.Wrap }
                            Text { text: "标签：" + ((root.sb.detail.tags || []).join("、") || "无"); font.pixelSize: 12; color: root.muted }
                            RowLayout {
                                SButton { text: "收藏/取消"; onClicked: root.sb.setFavorite([], !(root.sb.detail.favorite === true)) }
                                SButton { text: "查看来源网页"; enabledBtn: (root.sb.detail.sourceUrl || "") !== ""; onClicked: root.sb.openSourceUrl() }
                            }
                        }
                    }
                }
            }
        }

        // ============================================================
        // 1. Smart Dedup / Backfill (S02)
        // ============================================================
        ColumnLayout {
            visible: root.pageTab === 1
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 10

            Text { text: "粘贴合集/分集链接（每行一个 URL）或 JSON 候选列表，自动核对已下载与缺失项："; font.pixelSize: 13; color: root.muted }
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 84
                radius: 8
                color: root.panel
                border.width: 1
                border.color: root.hairline
                TextEdit {
                    id: precheckInput
                    objectName: "smartPrecheckInput"
                    anchors.fill: parent
                    anchors.margins: 8
                    color: root.fg
                    font.pixelSize: 12
                    wrapMode: TextEdit.Wrap
                }
                Text {
                    visible: precheckInput.text.length === 0
                    anchors.left: parent.left; anchors.leftMargin: 10; anchors.top: parent.top; anchors.topMargin: 8
                    text: "https://www.bilibili.com/video/BV…?p=1\nhttps://www.bilibili.com/video/BV…?p=2"
                    color: root.faint; font.pixelSize: 12
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                SButton {
                    text: "核对选择范围"
                    primary: true
                    objectName: "smartRunPrecheck"
                    onClicked: {
                        var t = precheckInput.text.trim()
                        if (t.startsWith("[")) {
                            root.sb.precheckJson(t)
                        } else {
                            var lines = t.split(/\r?\n/).filter(function(l) { return l.trim().length > 0 }).map(function(l) { return {url: l.trim(), title: l.trim().split("/").pop()} })
                            root.sb.precheckItems(lines)
                        }
                    }
                }
                SButton { text: "仅选未下载"; onClicked: root.sb.precheckBatchMode("only_undownloaded") }
                SButton { text: "仅缺失和损坏"; onClicked: root.sb.precheckBatchMode("missing_and_corrupt") }
                SButton { text: "仅可升级画质"; onClicked: root.sb.precheckBatchMode("only_upgrade") }
                SButton { text: "仅补附件"; onClicked: root.sb.precheckBatchMode("only_attachments") }
                SButton { text: "全部重下"; onClicked: root.sb.precheckBatchMode("redownload_all") }
                SButton { text: "保留现有"; onClicked: root.sb.precheckBatchMode("keep_selection") }
                SButton { text: "清空选择"; objectName: "smartPrecheckClear"; onClicked: root.sb.precheckClearAll() }
                SButton { text: "撤销改选"; enabledBtn: root.sb.precheckCanUndo; onClicked: root.sb.precheckUndoSelection() }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Rectangle {
                    Layout.preferredWidth: 260
                    Layout.preferredHeight: 32
                    radius: 8
                    color: root.panel
                    border.width: 1
                    border.color: root.hairline
                    TextInput {
                        id: preFilter
                        objectName: "smartPrecheckFilter"
                        anchors.fill: parent; anchors.margins: 8
                        color: root.fg; font.pixelSize: 12
                        onTextChanged: root.sb.setPrecheckFilter(text)
                    }
                    Text { visible: preFilter.text.length === 0; anchors.left: parent.left; anchors.leftMargin: 8; anchors.verticalCenter: parent.verticalCenter; text: "筛选显示（不改变勾选）…"; font.pixelSize: 12; color: root.faint }
                }
                Text { text: "已选 " + root.sb.precheckSelectedCount + " 项" + (root.sb.precheckHiddenSelectedCount > 0 ? "（其中筛选外隐藏 " + root.sb.precheckHiddenSelectedCount + " 项）" : ""); font.pixelSize: 12; color: root.muted }
                SButton { text: "清除筛选"; onClicked: { preFilter.text = ""; root.sb.setPrecheckFilter("") } }
                Item { Layout.fillWidth: true }
                SButton { text: "下载已勾选 " + root.sb.precheckSelectedCount + " 项"; primary: root.sb.precheckSelectedCount > 0; objectName: "smartPrecheckEnqueue"; onClicked: root.sb.precheckEnqueueSelected() }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Text { text: "下载方案（手动/批量补下）："; color: root.muted; font.pixelSize: 12 }
                ListView {
                    id: precheckPresetRow
                    objectName: "smartPrecheckPresetRow"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 32
                    orientation: ListView.Horizontal
                    spacing: 6
                    clip: true
                    model: root.sb.precheckPresetChoices
                    delegate: Chip {
                        required property var modelData
                        width: implicitWidth
                        label: modelData.name
                        activeChip: root.sb.precheckPresetId === modelData.presetId
                        onClicked: root.sb.setPrecheckPreset(modelData.presetId)
                    }
                }
            }
            Text { Layout.fillWidth: true; text: root.sb.precheckSummary || "尚未核对。仅根据稳定资源身份/回执认定已下载，绝不凭同名标题自动合并。"; font.pixelSize: 12; color: root.fg; wrapMode: Text.Wrap }

            ListView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 4
                model: root.sb.precheckModel
                delegate: Rectangle {
                    required property var modelData
                    width: ListView.view.width
                    height: 42
                    radius: 6
                    color: modelData.checked ? root.accentSoft : root.panel
                    border.width: 1
                    border.color: modelData.checked ? root.accent : "transparent"
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 10; anchors.rightMargin: 10
                        spacing: 10
                        Rectangle {
                            width: 20; height: 20; radius: 4
                            color: modelData.checked ? root.accent : "transparent"
                            border.width: 1; border.color: root.muted
                            Text { anchors.centerIn: parent; text: modelData.checked ? "✓" : ""; color: "#fff"; font.pixelSize: 12 }
                            MouseArea { anchors.fill: parent; onClicked: root.sb.precheckToggle(modelData.id, !modelData.checked) }
                        }
                        Text { text: "#" + modelData.position; color: root.faint; font.pixelSize: 12; Layout.preferredWidth: 40 }
                        Text { Layout.fillWidth: true; text: modelData.title; color: root.fg; font.pixelSize: 13; elide: Text.ElideRight }
                        Text { text: modelData.statusLabel; color: modelData.checked ? "#ffffff" : (modelData.suggested ? root.accent : root.muted); font.pixelSize: 12 }
                    }
                    MouseArea {
                        anchors.fill: parent
                        acceptedButtons: Qt.RightButton
                        onClicked: root.sb.precheckToggle(modelData.id, !modelData.checked)
                    }
                }
            }
            Text { text: "操作提示：左键点行文字查看/预览详情不影响勾选；勾选框决定下载集合。清空后保持零选择，批量改选支持撤销。"; font.pixelSize: 11; color: root.faint }
        }

        // ============================================================
        // 2. Batch Organize & Naming Templates (S03)
        // ============================================================
        ColumnLayout {
            visible: root.pageTab === 2
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 10
            Text { text: "先在「资源库」勾选或选中要整理的资源。所有整理先预览、确认后执行、支持安全撤销；从不覆盖原文件。"; font.pixelSize: 13; color: root.muted }

            GridLayout {
                columns: 2
                columnSpacing: 12
                rowSpacing: 8
                Layout.fillWidth: true

                Text { text: "命名模板（支持 {作者} {作品名} {合集} {序号:03} {标题} {扩展名} 等有限字段）"; color: root.muted; font.pixelSize: 12; Layout.columnSpan: 2 }
                Rectangle {
                    Layout.fillWidth: true; Layout.preferredHeight: 34; radius: 8; color: root.panel; border.width: 1; border.color: root.hairline
                    TextInput { id: orgTemplate; objectName: "smartOrgTemplate"; anchors.fill: parent; anchors.margins: 8; text: "{作者}/{序号:03} - {标题}.{扩展名}"; color: root.fg; font.pixelSize: 13; onTextChanged: if (root.sb) root.sb.previewTemplate(text, catRow.orgCat)
                        onTextEdited: { root.confirmOrganizeOpen = false; root.sb.invalidateOrganizePreview() }
                    }
                }
                RowLayout {
                    spacing: 6
                    Text { text: "自动分类："; color: root.muted; font.pixelSize: 12 }
                    property string orgCat: "none"
                    id: catRow
                    onOrgCatChanged: if (root.sb) { root.confirmOrganizeOpen = false; root.sb.invalidateOrganizePreview() }
                    Chip { label: "不分类"; activeChip: catRow.orgCat === "none"; onClicked: { catRow.orgCat = "none"; root.sb.previewTemplate(orgTemplate.text, "none") } }
                    Chip { label: "按类型"; activeChip: catRow.orgCat === "type"; onClicked: { catRow.orgCat = "type"; root.sb.previewTemplate(orgTemplate.text, "type") } }
                    Chip { label: "按作者"; activeChip: catRow.orgCat === "author"; onClicked: { catRow.orgCat = "author"; root.sb.previewTemplate(orgTemplate.text, "author") } }
                    Chip { label: "按月"; activeChip: catRow.orgCat === "month"; onClicked: { catRow.orgCat = "month"; root.sb.previewTemplate(orgTemplate.text, "month") } }
                }
                Text { text: "目标目录（留空则原地整理到原目录子目录）："; color: root.muted; font.pixelSize: 12; Layout.columnSpan: 2 }
                Rectangle {
                    Layout.fillWidth: true; Layout.preferredHeight: 34; radius: 8; color: root.panel; border.width: 1; border.color: root.hairline
                    TextInput { id: orgBaseDir; objectName: "smartOrgBaseDir"; anchors.fill: parent; anchors.margins: 8; color: root.fg; font.pixelSize: 12
                        onTextEdited: { root.confirmOrganizeOpen = false; root.sb.invalidateOrganizePreview() }
                    }
                }
                RowLayout {
                    spacing: 8
                    SButton { text: "生成整理预览"; primary: true; objectName: "smartOrgPreview"; onClicked: { root.confirmOrganizeOpen = false; root.sb.previewOrganizeSelected(orgTemplate.text, orgBaseDir.text, catRow.orgCat) } }
                    SButton { text: "执行移动（需确认）"; enabledBtn: root.sb.canExecuteOrganize; onClicked: root.confirmOrganizeOpen = true }
                    SButton { text: "安全撤销上次整理"; enabledBtn: root.sb.canUndoOrganize; onClicked: root.sb.undoOrganizeConfirmed() }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: root.confirmOrganizeOpen ? 40 : 0
                visible: root.confirmOrganizeOpen
                radius: 8; color: root.panel; border.width: 1; border.color: root.hairline
                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                    Text { Layout.fillWidth: true; text: "确认按上方操作清单移动/改名？" + root.sb.organizeSummary; color: root.fg; font.pixelSize: 12; elide: Text.ElideRight }
                    SButton { text: "确认执行"; primary: true; objectName: "smartOrgExecYes"; onClicked: { root.confirmOrganizeOpen = false; root.sb.executeOrganizeConfirmed() } }
                    SButton { text: "取消"; onClicked: root.confirmOrganizeOpen = false }
                }
            }
            Text { Layout.fillWidth: true; text: root.sb.organizeSummary; font.pixelSize: 12; color: root.accent; wrapMode: Text.Wrap }

            Text { text: "模板实时预览（与执行共用同一输出规划器）：\n" + root.sb.templatePreviewText; font.pixelSize: 11; color: root.muted; wrapMode: Text.Wrap }

            ListView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 4
                model: root.sb.organizeModel
                delegate: Rectangle {
                    required property var modelData
                    width: ListView.view.width; height: 56; radius: 6; color: root.panel
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 6; spacing: 2
                        Text { Layout.fillWidth: true; text: "源：" + modelData.src; color: root.muted; font.pixelSize: 11; elide: Text.ElideMiddle }
                        Text { Layout.fillWidth: true; text: "目标：" + modelData.target + (modelData.error ? "（跳过：" + modelData.error + "）" : ""); color: modelData.ok ? root.fg : root.faint; font.pixelSize: 11; elide: Text.ElideMiddle }
                    }
                }
            }
        }

        // ============================================================
        // 3. Comic Bookshelf (S05)
        // ============================================================
        ColumnLayout {
            visible: root.pageTab === 3
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Repeater {
                    model: [
                        { k: "all", l: "全部漫画" }, { k: "favorite", l: "收藏" }, { k: "following", l: "正在追更" },
                        { k: "has_updates", l: "有更新" }, { k: "completed", l: "已完结" },
                        { k: "local", l: "本地导入" }, { k: "issues", l: "文件异常" }, { k: "recent_opened", l: "最近打开" }
                    ]
                    delegate: Chip {
                        required property var modelData
                        label: modelData.l
                        activeChip: root.sb.bookCategory === modelData.k
                        onClicked: root.sb.setBookCategory(modelData.k)
                    }
                }
                Item { Layout.fillWidth: true }
            }
            Text {
                Layout.fillWidth: true
                text: root.shelfMessage || "阅读进度仅在有真实阅读器回执时记录，不会把「最近打开」伪装成阅读进度；没有默认阅读器时不会重新下载已保存文件。"
                font.pixelSize: 12; color: root.muted; wrapMode: Text.Wrap
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 10
                ListView {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: root.activeBookWorkId === ""
                    clip: true
                    spacing: 8
                    model: root.sb.shelfModel
                    delegate: Rectangle {
                        required property var modelData
                        width: ListView.view.width
                        height: 92
                        radius: 10
                        color: root.panel
                        border.width: 1; border.color: root.hairline
                        RowLayout {
                            anchors.fill: parent; anchors.margins: 12; spacing: 14
                            Rectangle {
                                width: 56; height: 68; radius: 6; color: "#27272c"
                                Text { anchors.centerIn: parent; text: "CBZ"; color: root.muted; font.pixelSize: 12; font.bold: true }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true; spacing: 4
                                Text { Layout.fillWidth: true; text: modelData.title + " · " + modelData.author; font.pixelSize: 15; color: root.fg; elide: Text.ElideRight }
                                Text {
                                    Layout.fillWidth: true
                                    text: "已下载 " + modelData.downloadedCount + (modelData.knownTotalExact ? " / " + modelData.knownTotal : " 话") + " · 最新：" + (modelData.latestChapter || "—") + " · " + modelData.updateState + " · 缺失/待补 " + modelData.missingCount
                                    font.pixelSize: 12; color: root.muted; elide: Text.ElideRight
                                }
                                Text { text: modelData.followState + (modelData.favorite ? " · 已收藏" : ""); font.pixelSize: 11; color: root.accent }
                            }
                            SButton {
                                text: modelData.following ? "暂停追更" : "开启追更"
                                onClicked: { root.sb.bookFlag(modelData.workId, "following", !modelData.following); root.sb.setBookCategory(root.sb.bookCategory) }
                            }
                            SButton {
                                text: modelData.favorite ? "取消收藏" : "收藏"
                                onClicked: { root.sb.bookFlag(modelData.workId, "favorite", !modelData.favorite); root.sb.setBookCategory(root.sb.bookCategory) }
                            }
                            SButton { text: "章节详情"; primary: true; onClicked: { root.activeBookWorkId = modelData.workId; root.sb.openBookChapters(modelData.workId) } }
                        }
                    }
                }

                // Chapter detail view
                ColumnLayout {
                    visible: root.activeBookWorkId !== ""
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 8
                    RowLayout {
                        spacing: 8
                        SButton { text: "← 返回书架"; onClicked: { root.activeBookWorkId = ""; root.sb.openBookChapters(""); root.sb.setBookCategory(root.sb.bookCategory) } }
                        SButton { text: "补全部缺失章节"; onClicked: { var m0 = root.sb.bookDownloadAction(root.activeBookWorkId, "missing_only"); root.shelfMessage = m0 } }
                        SButton { text: "仅补缺失章节"; primary: true; onClicked: { var m = root.sb.bookDownloadAction(root.activeBookWorkId, "missing_only"); root.shelfMessage = m } }
                        SButton { text: "补勾选章节"; onClicked: { var m2 = root.sb.bookDownloadAction(root.activeBookWorkId, "selected"); root.shelfMessage = m2 } }
                        SButton { text: "重新下载勾选"; onClicked: { var m3 = root.sb.bookDownloadAction(root.activeBookWorkId, "redownload"); root.shelfMessage = m3 } }
                        SButton { text: "EPUB 追加新卷预览"; onClicked: { root.shelfMessage = root.sb.epubUpdatePlanText(root.activeBookWorkId, "append_volume") } }
                        SButton { text: "EPUB 重新合卷预览"; onClicked: { root.shelfMessage = root.sb.epubUpdatePlanText(root.activeBookWorkId, "rebuild_volume") } }
                    }
                    ListView {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 3
                        model: root.sb.chapterModel
                        delegate: Rectangle {
                            required property var modelData
                            width: ListView.view.width; height: 38; radius: 6
                            color: modelData.checked ? root.accentSoft : root.panel
                            RowLayout {
                                anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10; spacing: 10
                                Rectangle {
                                    width: 18; height: 18; radius: 4; color: modelData.checked ? root.accent : "transparent"; border.width: 1; border.color: root.muted
                                    MouseArea { anchors.fill: parent; onClicked: root.sb.chapterToggle(modelData.key, !modelData.checked) }
                                }
                                Text { Layout.fillWidth: true; text: modelData.title + "  (" + modelData.groupId + ")"; color: root.fg; font.pixelSize: 12; elide: Text.ElideRight }
                                Text { text: modelData.statusText + (modelData.language ? " · " + modelData.language : ""); color: modelData.status === "downloaded" ? root.muted : root.accent; font.pixelSize: 12 }
                            }
                        }
                    }
                }
            }
        }

        // ============================================================
        // 4. Subscription Center (S04)
        // ============================================================
        ColumnLayout {
            visible: root.pageTab === 4
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 10
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: subForm.implicitHeight + 20
                radius: 10; color: root.panel; border.width: 1; border.color: root.hairline
                ColumnLayout {
                    id: subForm
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 10
                    spacing: 8
                    Text { text: "添加统一订阅（首次默认只收未来新增，不会误下数百个历史文件；开启自动下载需明确勾选确认）"; font.pixelSize: 12; color: root.muted }
                    RowLayout {
                        spacing: 8
                        Layout.fillWidth: true
                        Rectangle {
                            Layout.fillWidth: true; Layout.preferredHeight: 32; radius: 6; color: bg; border.width: 1; border.color: root.hairline
                            TextInput { id: subUrl; objectName: "smartSubUrl"; anchors.fill: parent; anchors.margins: 6; color: root.fg; font.pixelSize: 12; verticalAlignment: TextInput.AlignVCenter }
                            Text { visible: subUrl.text.length === 0; anchors.left: parent.left; anchors.leftMargin: 8; anchors.verticalCenter: parent.verticalCenter; text: "B站作者空间 / 公开合集 / 收藏夹 / 分P / 抖音合集 / 漫画作品页"; font.pixelSize: 11; color: root.faint }
                        }
                        Rectangle {
                            Layout.preferredWidth: 140; Layout.preferredHeight: 32; radius: 6; color: bg; border.width: 1; border.color: root.hairline
                            TextInput { id: subMode; anchors.fill: parent; anchors.margins: 6; text: "future_only"; color: root.fg; font.pixelSize: 12 }
                            ToolTip.visible: false
                        }
                        Rectangle {
                            Layout.preferredWidth: 130; Layout.preferredHeight: 32; radius: 6; color: bg; border.width: 1; border.color: root.hairline
                            TextInput { id: subAction; anchors.fill: parent; anchors.margins: 6; text: "notify_only"; color: root.fg; font.pixelSize: 12 }
                        }
                        Rectangle {
                            width: 24; height: 24; radius: 4
                            color: confirmAutoCheck.checked ? root.accent : "transparent"
                            border.width: 1; border.color: root.muted
                            property alias checked: confirmAutoCheck.checked
                            QtObject { id: confirmAutoCheck; property bool checked: false }
                            Text { anchors.centerIn: parent; text: parent.checked ? "✓" : ""; color: "#fff"; font.pixelSize: 13 }
                            MouseArea { anchors.fill: parent; onClicked: confirmAutoCheck.checked = !confirmAutoCheck.checked }
                        }
                        Text { text: "已明确同意自动下载"; font.pixelSize: 11; color: root.muted }
                        SButton {
                            text: "添加并检查"; primary: true; objectName: "smartSubAdd"
                            onClicked: {
                                var err = root.sb.addSubscription(subUrl.text, subMode.text, subAction.text, "", confirmAutoCheck.checked)
                                root.shelfMessage = err || "订阅已添加，正在后台读取列表建立基线…"
                                if (!err) { subUrl.text = ""; confirmAutoCheck.checked = false }
                            }
                        }
                    }
                    Text { Layout.fillWidth: true; text: "策略参数：future_only（只收未来新增）/ import_choose（导入现有待勾选）/ include_existing（含现有分批）；动作 notify_only（仅提醒）/ manual_pick（手动勾选）/ auto（自动下载）。当前策略自动开启定时检查，但新安装默认无订阅不运行。"; font.pixelSize: 11; color: root.faint; wrapMode: Text.Wrap }
                }
            }
            RowLayout {
                SButton { text: "检查全部已启用订阅"; onClicked: root.sb.checkAllSubscriptionsNow() }
                Item { Layout.fillWidth: true }
            }
            ListView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 8
                model: root.sb.subscriptionModel
                delegate: Rectangle {
                    required property var modelData
                    width: ListView.view.width
                    height: 86
                    radius: 10; color: root.panel; border.width: 1; border.color: root.hairline
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 10; spacing: 4
                        RowLayout {
                            Layout.fillWidth: true
                            Text { Layout.fillWidth: true; text: (modelData.title || modelData.url) + "  ·  " + modelData.statusText; font.pixelSize: 14; color: root.fg; elide: Text.ElideRight }
                            SButton { text: "立即检查"; onClicked: root.sb.checkSubscriptionNow(modelData.subscriptionId) }
                            SButton { text: modelData.enabled ? "暂停" : "恢复"; onClicked: root.sb.subscriptionAction(modelData.subscriptionId, modelData.enabled ? "pause" : "resume") }
                            SButton { text: "取消订阅"; onClicked: root.sb.subscriptionAction(modelData.subscriptionId, "remove") }
                        }
                        Text { Layout.fillWidth: true; text: modelData.detail + " · 首次策略 " + modelData.mode + " · 动作 " + modelData.actionMode + " · 上次检查 " + modelData.lastCheckedText; font.pixelSize: 11; color: root.muted; elide: Text.ElideRight }
                    }
                }
            }
        }

        // ============================================================
        // 5. Download Presets (S06)
        // ============================================================
        ColumnLayout {
            visible: root.pageTab === 5
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 10
            RowLayout {
                spacing: 8
                Text { text: "内置方案 8 个（对应真实能力，不展示未实现选项）。优先级：本次选择 > 任务覆盖 > 订阅/规则指定方案 > 类型默认方案 > 系统默认。"; color: root.muted; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.Wrap }
                SButton { text: "新建自定义方案"; onClicked: { var err = root.sb.createPreset("自定义预设 " + (root.sb.presetModel.count - 7), "{\"qualityMode\":\"best\",\"audioMode\":\"video\",\"skipDownloaded\":true,\"template\":\"{作者}/{标题}.{扩展名}\"}"); root.shelfMessage = err || "已创建自定义预设" } }
            }
            ListView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 6
                model: root.sb.presetModel
                delegate: Rectangle {
                    required property var modelData
                    width: ListView.view.width; height: 58; radius: 8
                    color: modelData.isDefault ? root.accentSoft : root.panel
                    border.width: 1; border.color: modelData.isDefault ? root.accent : root.hairline
                    RowLayout {
                        anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14
                        Text { text: modelData.name + (modelData.builtin ? "（内置）" : "（自定义）"); font.pixelSize: 14; color: root.fg; Layout.preferredWidth: 170 }
                        Text { Layout.fillWidth: true; text: modelData.summary + (modelData.isDefault ? "  · 默认方案" : ""); font.pixelSize: 12; color: root.muted; elide: Text.ElideRight }
                        SButton { text: "设为默认"; enabledBtn: !modelData.isDefault; onClicked: root.sb.setDefaultPreset(modelData.presetId) }
                        SButton { text: "复制"; onClicked: root.sb.duplicatePreset(modelData.presetId) }
                        SButton { text: "删除"; enabledBtn: !modelData.builtin; onClicked: root.sb.deletePreset(modelData.presetId) }
                    }
                }
            }
        }

        // ============================================================
        // 6. Automation Rules (S07)
        // ============================================================
        ColumnLayout {
            visible: root.pageTab === 6
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 8
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Text { text: "自动化规则（默认关闭；禁止执行脚本、删除文件或覆盖成品；具备去重、防循环、预算上限与急停）"; color: root.muted; font.pixelSize: 12; Layout.fillWidth: true }
                SButton {
                    text: root.sb.globalAutomationEnabled ? "全局已开启（点击关闭）" : "开启全局自动化"
                    primary: root.sb.globalAutomationEnabled
                    onClicked: {
                        if (!root.sb.globalAutomationEnabled) root.confirmAutoOpen = true
                        else root.sb.setGlobalAutomation(false)
                    }
                }
                SButton { text: "紧急全部停用"; objectName: "smartGlobalPause"; onClicked: root.sb.globalPauseAutomation() }
            }
            Rectangle {
                Layout.fillWidth: true; implicitHeight: root.confirmAutoOpen ? 40 : 0; visible: root.confirmAutoOpen
                radius: 8; color: root.panel; border.width: 1; border.color: root.accent
                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                    Text { Layout.fillWidth: true; text: "开启后，仅「已单独启用」的规则会在事件匹配时执行下载/标签等白名单动作，并受预算与防循环保护。"; font.pixelSize: 12; color: root.fg }
                    SButton { text: "我已了解并开启"; primary: true; onClicked: { root.confirmAutoOpen = false; root.sb.setGlobalAutomation(true) } }
                    SButton { text: "取消"; onClicked: root.confirmAutoOpen = false }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Text { text: "内置模板一键新建（新建后默认停用，需手动开启）："; color: root.muted; font.pixelSize: 12 }
                Repeater {
                    model: [
                        { id: "tpl.comic_new_cbz", l: "漫画更新成CBZ" },
                        { id: "tpl.video_wifi_only", l: "Wi-Fi自动下新视频" },
                        { id: "tpl.tag_image_on_success", l: "图片完成打标签" },
                        { id: "tpl.retry_network", l: "网络失败有限重试" }
                    ]
                    delegate: SButton {
                        required property var modelData
                        text: "+ " + modelData.l
                        onClicked: { root.sb.createRuleFromTemplate(modelData.id); root.testRuleInfo = "" }
                    }
                }
                Item { Layout.fillWidth: true }
            }
            property string testRuleInfo: ""
            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 12
                ListView {
                    Layout.fillHeight: true
                    Layout.preferredWidth: root.width < 1100 ? 390 : 480
                    clip: true
                    spacing: 8
                    model: root.sb.ruleModel
                    delegate: Rectangle {
                        required property var modelData
                        width: ListView.view.width
                        implicitHeight: ruleCol.implicitHeight + 18
                        radius: 8; color: root.panel; border.width: 1; border.color: root.hairline
                        ColumnLayout {
                            id: ruleCol
                            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 10
                            spacing: 4
                            RowLayout {
                                Layout.fillWidth: true
                                Text { Layout.fillWidth: true; text: modelData.name + "  ·  " + (modelData.enabled ? "已启用" : "已停用"); font.pixelSize: 14; color: root.fg; elide: Text.ElideRight }
                                SButton { text: modelData.enabled ? "停用" : "启用"; onClicked: root.sb.setRuleEnabled(modelData.ruleId, !modelData.enabled) }
                                SButton { text: "试运行"; primary: true; onClicked: root.sb.testRunRule(modelData.ruleId) }
                                SButton { text: "删除"; onClicked: root.sb.deleteRule(modelData.ruleId) }
                            }
                            Text { Layout.fillWidth: true; text: modelData.summary; color: root.muted; font.pixelSize: 11; wrapMode: Text.Wrap }
                            Text { text: "上次结果：" + modelData.lastOutcome + " · " + modelData.lastRunText; color: root.faint; font.pixelSize: 11 }
                        }
                    }
                }
                ColumnLayout {
                    spacing: 8
                    Layout.fillWidth: true
                    Text { text: "试运行与命中解释（合成样本，绝不产生真实副作用）"; font.pixelSize: 13; color: root.fg }
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        radius: 8; color: root.panel; border.width: 1; border.color: root.hairline
                        TextEdit {
                            objectName: "smartRulePreviewText"
                            anchors.fill: parent; anchors.margins: 12
                            text: root.sb.rulePreviewText || "选择任意规则点击「试运行」查看自然语言条件解释、命中原因、将下载哪些内容和预计保存位置。"
                            readOnly: true; wrapMode: TextEdit.Wrap; color: root.muted; font.pixelSize: 12
                        }
                    }
                    Text { text: "最近执行记录"; font.pixelSize: 12; color: root.muted }
                    ListView {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 120
                        clip: true
                        model: root.sb.runModel
                        delegate: Text {
                            required property var modelData
                            text: modelData.startedText + " · " + modelData.outcome + " · " + modelData.ruleId.slice(0, 12)
                            color: root.faint; font.pixelSize: 11
                        }
                    }
                }
            }
        }
    }
}
