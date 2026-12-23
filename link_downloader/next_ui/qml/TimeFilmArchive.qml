import QtQuick
import QtQuick.Templates as T

Item {
    id: archive
    required property var tokens
    required property var stage
    readonly property var hModel: stage.historyArchiveModel
    readonly property var current: hModel.selected
    property bool cards: true
    property string removing: ""
    property bool clearingCovers: false
    property string clearCoversSummary: ""
    function focusSearch() { if (!tools.visible) search.activate() }
    ToolboxPanel {
        id: tools
        onVisibleChanged: if (!visible && archive.visible) toolLauncher.forceActiveFocus()
        anchors.fill: parent
        tokens: archive.tokens
        service: archive.stage.toolbox
        visible: false
    }
    function applyFilters() {
        removing = ""
        hModel.filterLibrary(site.value, kind.value, stateChoice.value, dates.value)
    }
    onVisibleChanged: {
        removing = ""
        clearingCovers = false
        if (visible) stage.historyRefresh()
    }
    onCurrentChanged: if (removing !== current.historyId) removing = ""

    component Label: Text {
        color: archive.tokens.textPrimary
        font.family: archive.tokens.fontFamily
        font.pixelSize: 14
        textFormat: Text.PlainText
        elide: Text.ElideRight
    }
    component Action: LinkButton {
        paletteTokens: archive.tokens
        size: 13
        inset: 11
    }
    component Choice: Action {
        id: control
        required property string caption
        required property var choices
        property string value: ""
        readonly property var picked: choices.find(item => item[0] === value)
        text: (picked ? picked[1] : caption) + "  ▾"
        selected: value !== ""
        soft: true
        onClicked: menu.open()
        T.Popup {
            id: menu
            focus: true
            onOpened: {
                choicesView.currentIndex = Math.max(0, choicesView.model.findIndex(option => option[0] === control.value))
                choicesView.forceActiveFocus()
            }
            onClosed: if (control.visible) control.forceActiveFocus()
            y: control.height + 4
            width: 156
            height: Math.min(304, (control.choices.length + 1) * 38 + 12)
            padding: 6
            closePolicy: T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutside
            background: Rectangle {
                color: archive.tokens.cardSurface
                radius: 14
                border.color: archive.tokens.borderHairline
            }
            contentItem: ListView {
                id: choicesView
                keyNavigationEnabled: true
                Keys.onReturnPressed: if (currentItem) currentItem.click()
                Keys.onSpacePressed: if (currentItem) currentItem.click()
                clip: true
                model: [["", control.caption]].concat(control.choices)
                delegate: Action {
                    required property var modelData
                    objectName: control.objectName + "_" + modelData[0]
                    width: ListView.view.width
                    text: modelData[1]
                    selected: control.value === modelData[0]
                    Rectangle {
                        anchors.fill: parent; radius: archive.tokens.radiusControl
                        border.width: parent.ListView.isCurrentItem && choicesView.activeFocus ? 2 : 0
                        border.color: archive.tokens.progress; color: "transparent"
                    }
                    onClicked: {
                        control.value = modelData[0]
                        menu.close()
                        archive.applyFilters()
                    }
                }
            }
        }
    }
    component Cover: Rectangle {
        id: artwork
        required property string url
        required property string fallback
        radius: 10
        color: archive.tokens.softFill
        Label {
            anchors.centerIn: parent
            width: parent.width - 14
            horizontalAlignment: Text.AlignHCenter
            text: artwork.fallback
            visible: photo.status !== Image.Ready
            color: archive.tokens.textMuted
            font.weight: Font.DemiBold
        }
        Image {
            id: photo
            anchors.fill: parent
            source: artwork.url
            sourceSize.width: 520
            asynchronous: true
            fillMode: Image.PreserveAspectFit
        }
    }

    Column {
        visible: !tools.visible
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(parent.width - 36, 1180)
        height: parent.height
        spacing: 10
        Item {
            width: parent.width
            height: 44
            Label {
                anchors.verticalCenter: parent.verticalCenter
                text: "下载资源库"
                font.pixelSize: tokens.typeDisplay + 2
                font.weight: Font.DemiBold
            }
            Row {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                LinkSearch {
                    id: search
                    objectName: "librarySearch"
                    width: Math.min(320, archive.width * .32)
                    paletteTokens: archive.tokens
                    placeholder: "标题、作品 ID 或文件路径"
                    query: hModel.query
                    onEdited: value => hModel.query = value
                }
                Action {
                    objectName: "libraryView"
                    text: archive.cards ? "列表" : "封面"
                    onClicked: archive.cards = !archive.cards
                }
                Action { text: "刷新"; soft: true; onClicked: stage.historyRefresh() }
                Action {
                    objectName: "libraryClearCovers"
                    text: "清除封面缓存"
                    soft: true
                    onClicked: {
                        const info = stage.coverCacheUsage()
                        archive.clearCoversSummary = (info && info.summary) ? info.summary : "将清除会话预览与本地封面缓存，保留历史与下载文件。"
                        archive.clearingCovers = true
                    }
                }
                Action { id: toolLauncher; objectName: "libraryTools"; text: "工具箱"; soft: true; onClicked: tools.visible = true }
            }
        }
        Item {
            width: parent.width
            height: 38
            Row {
                spacing: 6
                Choice {
                    id: site
                    objectName: "librarySite"
                    caption: "全部站点"
                    readonly property var names: ({"bilibili":"哔哩哔哩", "youtube":"YouTube", "douyin":"抖音",
                        "kuaishou":"快手", "xiaohongshu":"小红书", "video":"其他视频", "baidu":"百度网盘",
                        "quark":"夸克网盘", "pan123":"123 云盘", "mega":"MEGA"})
                    choices: hModel.sites.map(key => [key, names[key] || key])
                }
                Choice {
                    id: kind
                    objectName: "libraryKind"
                    caption: "全部类型"
                    choices: [["video","视频"],["clip","片段"],["audio","音频"],["image","图片"],
                              ["cover","封面"],["subtitle","字幕"],["danmaku","弹幕"],["comments","评论"],["file","文件"]]
                }
                Choice {
                    id: stateChoice
                    objectName: "libraryStatus"
                    caption: "全部状态"
                    choices: [["present","本地可用"],["missing","缺失或已删除"],["moved","已移动"],
                              ["replaced","已替换"],["unavailable","无法访问"],["parsed","仅解析"]]
                }
                Choice {
                    id: dates
                    objectName: "libraryDate"
                    caption: "全部日期"
                    choices: [["today","今天"],["week","近七天"],["month","本月"]]
                }
                Action {
                    text: "重置"
                    visible: Boolean(hModel.query || site.value || kind.value || stateChoice.value || dates.value)
                    onClicked: {
                        hModel.query = ""
                        site.value = kind.value = stateChoice.value = dates.value = ""
                        archive.applyFilters()
                    }
                }
            }
            Label {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                text: hModel.matchCount + " 条记录"
                color: tokens.textMuted
            }
        }

        Rectangle {
            id: clearBar
            objectName: "libraryClearCoversConfirmBar"
            visible: archive.clearingCovers
            width: parent.width
            height: clearRow.implicitHeight + 12
            radius: 10
            color: tokens.softFill
            Row {
                id: clearRow
                anchors.fill: parent
                anchors.margins: 6
                spacing: 8
                Label {
                    width: parent.width - 170
                    anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.Wrap
                    elide: Text.ElideNone
                    font.pixelSize: 12
                    text: archive.clearCoversSummary
                }
                Action {
                    objectName: "libraryClearCoversCancel"
                    text: "取消"
                    onClicked: archive.clearingCovers = false
                }
                Action {
                    objectName: "libraryClearCoversConfirm"
                    text: "确认清除"
                    primary: true
                    onClicked: {
                        archive.clearingCovers = false
                        stage.clearCoverCache()
                    }
                }
            }
        }
        Item {
            width: parent.width
            height: parent.height - 112 - (archive.clearingCovers ? clearBar.height + 10 : 0)
            Label {
                anchors.centerIn: parent
                visible: !hModel.visibleCount
                text: stage.historyError || (hModel.totalCount ? "没有符合条件的记录，请清空搜索或调整筛选" : "解析或下载后，作品会出现在这里")
                color: tokens.textSecondary
            }
            Column {
                visible: hModel.visibleCount > 0
                width: Math.floor(parent.width * .49)
                height: parent.height
                GridView {
                    id: wall
                    objectName: "libraryWall"
                    width: parent.width
                    height: parent.height - 44
                    clip: true
                    visible: archive.cards
                    model: visible ? hModel : null
                    cellWidth: width / Math.max(2, Math.floor(width / 192))
                    cellHeight: 198
                    onCountChanged: positionViewAtBeginning()
                    Connections {
                        target: hModel
                        function onPageChanged() { wall.positionViewAtBeginning() }
                    }
                    delegate: Rectangle {
                        id: tile
                        required property string historyId
                        required property string displayTitle
                        required property double activityAtMs
                        readonly property string day: Qt.formatDate(new Date(activityAtMs), "yyyy-MM-dd")
                        required property string coverKey
                        required property string sourceLabel
                        required property bool active
                        required property string statusText
                        required property bool hasMissing
                        width: wall.cellWidth - 10
                        height: wall.cellHeight - 8
                        color: active ? tokens.selection : hover.hovered ? tokens.hoverFill : "transparent"
                        radius: 14
                        Column {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 5
                            Cover {
                                width: parent.width
                                height: 98
                                url: tile.coverKey
                                fallback: tile.sourceLabel
                            }
                            Label { width: parent.width; text: tile.displayTitle; font.weight: Font.DemiBold }
                            Label { width: parent.width; text: tile.day + "   ·   " + tile.statusText
                                color: tile.hasMissing ? tokens.textPrimary : tokens.textMuted; font.pixelSize: 12 }
                        }
                        HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
                        TapHandler { onTapped: stage.selectedHistoryId = tile.historyId }
                    }
                }
                ListView {
                    id: timeline
                    objectName: "libraryTimeline"
                    width: parent.width
                    height: parent.height - 44
                    visible: !archive.cards
                    clip: true
                    model: visible ? hModel : null
                    Connections {
                        target: hModel
                        function onPageChanged() { timeline.positionViewAtBeginning() }
                    }
                    delegate: Column {
                        id: line
                        required property int index
                        required property string historyId
                        required property string displayTitle
                        required property string sourceLabel
                        required property string statusText
                        required property double activityAtMs
                        required property bool active
                        width: timeline.width
                        Label {
                            text: hModel.heading(line.index)
                            visible: text.length > 0
                            height: 36
                            verticalAlignment: Text.AlignVCenter
                            font.weight: Font.DemiBold
                        }
                        Rectangle {
                            width: parent.width
                            height: 66
                            radius: 12
                            color: line.active ? tokens.selection : rowHover.hovered ? tokens.hoverFill : "transparent"
                            Column {
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 4
                                Label { width: parent.width; text: line.displayTitle; font.weight: Font.DemiBold }
                                Label {
                                    width: parent.width
                                    text: Qt.formatTime(new Date(line.activityAtMs), "hh:mm") + "    ·    " +
                                          line.sourceLabel + "    ·    " + line.statusText
                                    color: tokens.textSecondary
                                    font.pixelSize: 12
                                }
                            }
                            HoverHandler { id: rowHover; cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: stage.selectedHistoryId = line.historyId }
                        }
                    }
                }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 10
                    Action { text: "上一页"; enabled: hModel.pageIndex > 0; onClicked: hModel.goToPage(hModel.pageIndex - 1) }
                    Label { anchors.verticalCenter: parent.verticalCenter; text: (hModel.pageIndex + 1) + " / " + hModel.pageCount }
                    Action { objectName: "libraryNext"; text: "下一页"; enabled: hModel.pageIndex + 1 < hModel.pageCount; onClicked: hModel.goToPage(hModel.pageIndex + 1) }
                }
            }

            Column {
                id: details
                readonly property var relocatePending: stage.pendingRelocate || ({"active": false})
                visible: hModel.visibleCount > 0
                anchors.right: parent.right
                width: Math.floor(parent.width * .49)
                height: parent.height
                spacing: 8
                Label { width: parent.width; text: current.displayTitle || ""; font.pixelSize: 20; font.weight: Font.DemiBold }
                Label { width: parent.width; text: (current.sourceLabel || "") + "    ·    " + (current.day || "") + "    ·    " + (current.statusText || ""); color: tokens.textSecondary }
                Cover {
                    visible: Boolean(current.coverSource) && details.height > 355
                    width: parent.width
                    height: Math.min(168, details.height * .29)
                    url: current.coverSource || ""
                    fallback: current.sourceLabel || ""
                }
                Row {
                    spacing: 4
                    visible: !archive.removing
                    Action { text: "重新解析"; visible: Boolean(current.canReopen); soft: true; onClicked: stage.historyReopen(current.historyId) }
                    Action { objectName: "libraryRemove"; text: "移出记录"; onClicked: archive.removing = current.historyId }
                }
                Row {
                    visible: Boolean(archive.removing)
                    spacing: 3
                    Label { text: "仅移出记录，保留本地文件"; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 13 }
                    Action { objectName: "libraryCancel"; text: "取消"; onClicked: archive.removing = "" }
                    Action {
                        objectName: "libraryConfirm"
                        text: "确认移出"
                        primary: true
                        onClicked: {
                            const id = archive.removing
                            archive.removing = ""
                            stage.historyRemove(id)
                        }
                    }
                }
                Rectangle {
                    objectName: "libraryRelocateConfirmBar"
                    visible: Boolean(details.relocatePending && details.relocatePending.active)
                    width: parent.width
                    height: relocCol.implicitHeight + 14
                    radius: 10
                    color: tokens.softFill
                    Column {
                        id: relocCol
                        anchors.fill: parent
                        anchors.margins: 7
                        spacing: 6
                        Label {
                            width: parent.width
                            wrapMode: Text.Wrap
                            elide: Text.ElideNone
                            font.pixelSize: 12
                            text: (details.relocatePending && details.relocatePending.message) || ""
                        }
                        Row {
                            spacing: 6
                            Action {
                                objectName: "libraryRelocateCancel"
                                text: "取消"
                                onClicked: stage.cancelHistoryRelocate()
                            }
                            Action {
                                objectName: "libraryRelocateConfirm"
                                text: "确认关联"
                                primary: true
                                onClicked: stage.confirmHistoryRelocate()
                            }
                        }
                    }
                }
                ListView {
                    id: files
                    width: parent.width
                    height: Math.max(0, details.height - y)
                    clip: true
                    spacing: 10
                    model: current.files || []
                    delegate: Rectangle {
                        id: product
                        required property var modelData
                        width: files.width
                        height: 126
                        radius: 12
                        color: tokens.softFill
                        Column {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 4
                            Label { width: parent.width; text: product.modelData.name; font.weight: Font.DemiBold }
                            Label { width: parent.width; text: product.modelData.statusText + "   ·   " + product.modelData.specText; font.pixelSize: 13 }
                            Label { width: parent.width; text: product.modelData.path; elide: Text.ElideMiddle; color: tokens.textMuted; font.pixelSize: 12 }
                            Row {
                                Action { text: "打开文件"; visible: Boolean(product.modelData.canOpen); onClicked: stage.historyOpenFile(current.historyId, product.modelData.taskId) }
                                Action { text: "定位"; primary: true; Accessible.name: "在文件夹中定位 " + product.modelData.name; onClicked: stage.historyOpenFolder(current.historyId, product.modelData.taskId) }
                                Action { text: "复制路径"; visible: Boolean(product.modelData.canCopyPath); onClicked: stage.historyCopyPath(current.historyId, product.modelData.taskId) }
                                Action {
                                    objectName: "fileTools"
                                    text: "工具箱"
                                    visible: Boolean(product.modelData.canOpen) && /\.(mp4|mkv|mov|webm|m4a|mka|mp3|flac)$/i.test(product.modelData.name)
                                    onClicked: {
                                        stage.historyToolbox(current.historyId, product.modelData.taskId)
                                        tools.visible = true
                                    }
                                }
                                Action { text: "重新关联"; visible: Boolean(product.modelData.canRelocate); onClicked: stage.historyRelocate(current.historyId, product.modelData.taskId) }
                            }
                        }
                    }
                }
            }
        }
    }
}
