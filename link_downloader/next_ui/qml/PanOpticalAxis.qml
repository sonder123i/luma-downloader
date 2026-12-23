import QtQuick
import QtQuick.Templates as T

Item {
    id: panRoot
    required property var tokens
    required property var stage
    property string notice: ""
    property string noticeLevel: "info"
    readonly property var pan: stage.panBrowserModel
    readonly property bool login: pan.needsLogin && pan.accountState === "logged_out"
    readonly property bool scanning: pan.scanState === "scanning"
    readonly property bool adding: pan.operation === "add"
    readonly property bool allChecked: pan.visibleSelectableCount > 0
                                        && pan.visibleCheckedCount === pan.visibleSelectableCount
    readonly property bool compact: height < 610

    function focusSearch() {
        if (!pan.sessionActive) library.focusSearch()
        else if (search.visible) {
            search.forceActiveFocus()
            search.selectAll()
        }
    }
    function moveFileCursor(key) {
        if (!files.visible || !pan.sessionActive || !pan.visibleEntryCount) return false
        if (["Home", "End", "Up", "Down"].indexOf(key) < 0) return false
        // Breadcrumbs are model rows but are not part of the file list.
        const first = files.count - pan.visibleEntryCount
        const last = files.count - 1
        let next = files.currentIndex
        if (key === "Home") next = first
        else if (key === "End") next = last
        else if (!files.activeFocus || next < first) next = key === "Down" ? first : last
        else next += key === "Down" ? 1 : -1
        files.currentIndex = Math.max(first, Math.min(last, next))
        files.positionViewAtIndex(files.currentIndex, ListView.Contain)
        if (files.currentItem) files.currentItem.forceActiveFocus()
        return true
    }
    function scan() {
        if (scanning) stage.panStopSearch()
        else if (pan.scanState === "stopped") stage.panContinueSearch()
        else if (pan.unreadDirs > 0) stage.panRetryUnreadDirs()
        else stage.panStartScan()
    }

    component Label: Text {
        textFormat: Text.PlainText
        font.family: panRoot.tokens.fontFamily
        font.pixelSize: 13
        color: panRoot.tokens.textSecondary
        elide: Text.ElideRight
        maximumLineCount: 1
        verticalAlignment: Text.AlignVCenter
    }
    component Action: LinkButton {
        paletteTokens: panRoot.tokens
        inset: 12
        size: 13
        height: Math.max(primary ? 42 : 36, contentItem.implicitHeight + 12)
    }
    component Rule: Rectangle {
        width: parent.width
        height: 1
        color: panRoot.tokens.borderHairline
        opacity: panRoot.tokens.isContrast ? 0.55 : 0.8
    }

    Rectangle {
        id: btConfirm
        objectName: "panConfirmBar"
        visible: !!stage.panConfirm.text
        z: 6
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 16
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(parent.width - 32, 720)
        height: Math.max(52, confirmText.implicitHeight + 22)
        radius: 16
        color: tokens.field
        border.width: 1; border.color: tokens.stateWarning
        Label {
            id: confirmText
            objectName: "panConfirmText"
            anchors.left: parent.left; anchors.leftMargin: 14
            anchors.right: confirmArea.left; anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            text: (stage.panConfirm.label ? stage.panConfirm.label + "：" : "") + (stage.panConfirm.text || "")
            maximumLineCount: 3; wrapMode: Text.Wrap
            color: tokens.textPrimary
            font.pixelSize: 13
        }
        Row {
            id: confirmArea
            anchors.right: parent.right; anchors.rightMargin: 8
            anchors.verticalCenter: parent.verticalCenter
            spacing: 4
            Action {
                id: confirmDismiss
                objectName: "panConfirmDismiss"
                text: "取消"; size: 12; inset: 10; soft: true
                onClicked: stage.panDismissConfirm()
            }
            Action {
                id: confirmGo
                objectName: "panConfirmGo"
                text: "继续解析"; size: 12; inset: 12; primary: true
                onClicked: stage.panConfirmOpen(Number(stage.panConfirm.token || 0))
            }
        }
    }

    PanSchedulePanel {
        id: schedulePanel
        anchors.top: parent.top
        anchors.topMargin: 8
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(parent.width - 32, 1120)
        tokens: panRoot.tokens
        stage: panRoot.stage
    }

    PanLibrary {
        id: library
        visible: !pan.sessionActive
        anchors.top: schedulePanel.bottom
        anchors.topMargin: 8
        anchors.horizontalCenter: parent.horizontalCenter
        width: workspace.width
        height: parent.height - schedulePanel.height - 16
        tokens: panRoot.tokens
        stage: panRoot.stage
    }

    Item {
        id: workspace
        visible: pan.sessionActive
        anchors.top: schedulePanel.bottom
        anchors.topMargin: 8
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(parent.width - (parent.width > 1000 ? 72 : 26), 1120)
        height: parent.height - schedulePanel.height - 16
        readonly property int stateWidth: Math.round(width * 0.37)
        readonly property int sizeWidth: Math.round(width * 0.15)
        onVisibleChanged: if (!visible) more.close()

        Column {
            id: top
            width: parent.width
            y: compact ? 6 : 24
            spacing: compact ? 8 : 16

            Item {
                width: parent.width
                height: Math.max(60, identity.height, tools.height)
                Item {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 48; height: width
                    LinkGlyph { width: parent.width; name: "cloud"; ink: tokens.textPrimary }
                    Rectangle {
                        x: 32; y: 30; width: 14; height: width; radius: 7
                        gradient: Gradient {
                            GradientStop { position: 0; color: tokens.isContrast ? tokens.focusRing : "#47e4d8" }
                            GradientStop { position: 0.62; color: tokens.isContrast ? tokens.focusRing : "#3785ff" }
                            GradientStop { position: 1; color: tokens.isContrast ? tokens.focusRing : "#8966ff" }
                        }
                    }
                }
                Column {
                    id: identity
                    anchors.verticalCenter: parent.verticalCenter
                    x: 63
                    width: tools.x - x - 16
                    spacing: 4
                    Label {
                        objectName: "panTitle"
                        width: parent.width
                        text: pan.shareTitle || "网盘分享"
                        color: tokens.textPrimary
                        font.pixelSize: compact ? 22 : 26
                        font.weight: Font.DemiBold
                    }
                    Label {
                        width: parent.width
                        color: tokens.textMuted
                        text: [pan.providerLabel, pan.accountState === "loginless" ? "无需登录" : pan.accountLabel,
                               pan.visibleEntryCount + " 项"].filter(Boolean).join("  ·  ")
                    }
                }
                Row {
                    id: tools
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 8
                    Rectangle {
                        width: Math.min(350, workspace.width * 0.32)
                        height: Math.max(44, search.implicitHeight + 14)
                        radius: height / 2
                        color: tokens.field
                        border.width: search.activeFocus || tokens.isContrast ? 1 : 0
                        border.color: search.activeFocus ? tokens.focusRing : tokens.borderHairline
                        LinkGlyph {
                            x: 16; anchors.verticalCenter: parent.verticalCenter
                            name: "search"; ink: tokens.textSecondary; width: 19
                        }
                        TextInput {
                            id: search
                            objectName: "panSearchInput"
                            anchors.fill: parent
                            anchors.leftMargin: 44; anchors.rightMargin: 60
                            clip: true
                            verticalAlignment: TextInput.AlignVCenter
                            color: tokens.textPrimary
                            font.family: tokens.fontFamily
                            font.pixelSize: 14
                            selectByMouse: true
                            activeFocusOnTab: true
                            Accessible.name: "搜索分享文件"
                            text: pan.searchQuery
                            onTextEdited: stage.panSearch(text)
                            Keys.onEscapePressed: { stage.panSearch(""); focus = false }
                            Label {
                                visible: !search.text && !search.preeditText
                                width: parent.width
                                anchors.verticalCenter: parent.verticalCenter
                                text: "搜索文件名"
                                color: tokens.textMuted
                                font.pixelSize: 14
                            }
                        }
                        Label {
                            visible: !search.text && !search.preeditText
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.right: parent.right; anchors.rightMargin: 16
                            text: "Ctrl F"; color: tokens.textMuted; font.pixelSize: 12
                        }
                        Action {
                            visible: !!search.text
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.right: parent.right; anchors.rightMargin: 4
                            text: "清除"; size: 12; inset: 8
                            onClicked: { stage.panSearch(""); search.forceActiveFocus() }
                        }
                    }
                    Action {
                        objectName: "panScan"
                        anchors.verticalCenter: parent.verticalCenter
                        text: scanning ? "停止扫描" : pan.scanState === "stopped" ? "继续扫描"
                              : pan.unreadDirs > 0 ? "重试未读" : "扫描子目录"
                        onClicked: panRoot.scan()
                    }
                    Action {
                        id: moreButton
                        objectName: "panMore"
                        anchors.verticalCenter: parent.verticalCenter
                        text: "•••"; inset: 12
                        Accessible.name: "更多分享操作"
                        soft: true
                        onClicked: more.open()
                    }
                }
            }

            Row {
                width: parent.width
                visible: pan.breadcrumbs.length > 1 || pan.scanState !== "idle" || !!pan.searchQuery
                spacing: 8
                Action {
                    id: back
                    visible: pan.breadcrumbs.length > 1
                    text: "‹  上级"; soft: true
                    onClicked: stage.panGoBack()
                }
                Flickable {
                    width: parent.width - (back.visible ? back.width + 8 : 0) - (returnDir.visible ? returnDir.width + 8 : 0)
                    height: Math.max(36, crumbs.height)
                    clip: true
                    contentWidth: crumbs.width
                    onContentWidthChanged: contentX = Math.max(0, contentWidth - width)
                    boundsBehavior: Flickable.StopAtBounds
                    Row {
                        id: crumbs
                        Repeater {
                            model: pan.breadcrumbs
                            delegate: Action {
                                required property var modelData
                                required property int index
                                text: (index > 0 ? "›   " : "") + modelData.name
                                inset: 6
                                onClicked: stage.panJumpBreadcrumb(modelData.index)
                            }
                        }
                    }
                }
                Action {
                    id: returnDir
                    visible: pan.scanState !== "idle" || !!pan.searchQuery
                    text: "返回目录"
                    onClicked: stage.panCloseSearch()
                }
            }

            Item {
                width: parent.width
                height: Math.max(38, all.height, sizeHeader.implicitHeight + 12)
                Action {
                    id: all
                    objectName: "panAll"
                    text: allChecked ? "取消全选" : "全选"
                    enabled: pan.visibleSelectableCount > 0
                    onClicked: stage.panSelectAllVisible(!allChecked)
                }
                Label {
                    anchors.left: all.right; anchors.leftMargin: 14
                    anchors.verticalCenter: parent.verticalCenter
                    text: "文件名"
                    color: tokens.textMuted
                }
                Label {
                    x: parent.width - workspace.stateWidth
                    anchors.verticalCenter: parent.verticalCenter
                    text: "状态"; color: tokens.textMuted
                }
                Label {
                    id: sizeHeader
                    anchors.right: parent.right; anchors.rightMargin: 18
                    anchors.verticalCenter: parent.verticalCenter
                    text: "大小"; color: tokens.textMuted
                }
                Rule { anchors.bottom: parent.bottom }
            }
        }

        ListView {
            id: files
            objectName: "panFiles"
            keyNavigationEnabled: false
            anchors.top: top.bottom
            anchors.bottom: feedback.top
            anchors.bottomMargin: 8
            width: parent.width
            clip: true
            reuseItems: true
            boundsBehavior: Flickable.StopAtBounds
            model: pan
            delegate: PanFileRow {
                width: files.width
                paletteTokens: panRoot.tokens
                stateWidth: workspace.stateWidth
                sizeWidth: workspace.sizeWidth
                compact: panRoot.compact
                searching: pan.viewMode === "search"
                onActivated: key => stage.panActivateRow(key)
                onExplain: message => stage.toast(message, "warning")
            }
            Label {
                anchors.centerIn: parent
                visible: pan.visibleEntryCount === 0
                text: scanning ? "正在扫描子目录…" : pan.searchQuery ? "没有匹配的文件" : "这个文件夹是空的"
                color: tokens.textMuted
                font.pixelSize: 15
            }
        }

        // Feedback occupies its own space. File scrolling never covers the primary action.
        Column {
            id: feedback
            width: parent.width
            anchors.bottom: dock.top
            anchors.bottomMargin: 10
            spacing: 6
            Item {
                width: parent.width
                visible: pan.unknownRowCount > 0
                height: Math.max(ack.height, review.implicitHeight)
                Label {
                    id: review
                    objectName: "panUnknownWarning"
                    anchors.verticalCenter: parent.verticalCenter
                    width: ack.x - 8
                    text: (pan.restoredUnknownRowCount ? "上次提交中有 " : "有 ") + pan.unknownRowCount
                          + " 项结果未知。请先核对下载队列，确认未入队后再重试。"
                    maximumLineCount: 3; wrapMode: Text.Wrap
                    color: tokens.stateWarning
                }
                Action {
                    id: ack
                    objectName: "panAcknowledge"
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    text: "已核对，可重新勾选"
                    soft: true
                    onClicked: stage.panAcknowledgeUnknown()
                }
            }
            Flickable {
                id: messages
                visible: notes.height > 0
                width: parent.width
                height: Math.min(notes.height, Math.max(48, workspace.height * 0.16))
                contentHeight: notes.height
                boundsBehavior: Flickable.StopAtBounds
                clip: true
                Column {
                    id: notes
                    width: parent.width
                    spacing: 5
                    Label {
                        objectName: "panReceiptWarning"
                        visible: !!text
                        width: parent.width
                        text: pan.receiptWarning
                        maximumLineCount: 8; wrapMode: Text.Wrap
                        color: tokens.stateWarning
                    }
                    Label {
                        visible: !!text
                        width: parent.width
                        text: pan.scanText
                        maximumLineCount: 3; wrapMode: Text.Wrap
                    }
                    Label {
                        visible: !!text
                        width: parent.width
                        text: pan.verifyActive ? "正在校验种子文件" + (pan.verifyPercent >= 0 ? "  " + pan.verifyPercent + "%" : "…") : pan.verifyText
                        color: pan.verifyState === "failed" ? tokens.stateError : tokens.textSecondary
                        maximumLineCount: 3; wrapMode: Text.Wrap
                    }
                    Label {
                        objectName: "panNotice"
                        visible: !!text
                        width: parent.width
                        text: panRoot.notice
                        maximumLineCount: 6; wrapMode: Text.Wrap
                        color: noticeLevel === "error" && !pan.unknownRowCount ? tokens.stateError : tokens.textSecondary
                        onTextChanged: if (panRoot.notice) Qt.callLater(function() { messages.contentY = Math.max(0, notes.height - messages.height) })
                    }
                }
            }
        }

        Rectangle {
            id: dock
            objectName: "panDownloadBar"
            anchors.bottom: parent.bottom
            anchors.bottomMargin: compact ? 0 : 12
            width: parent.width
            height: Math.max(74, destination.height + 24, selection.height + 24, submit.height + 22)
            radius: 24
            color: tokens.field
            border.width: tokens.isContrast ? 1 : 0
            border.color: tokens.borderHairline
            T.AbstractButton {
                id: destination
                objectName: "panDestination"
                x: 20
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(parent.width * 0.49, selection.x - x - 16)
                height: Math.max(44, location.height)
                hoverEnabled: true
                Accessible.name: "更改网盘保存目录 " + stage.panParams.saveDirectory
                onClicked: stage.panChooseDestination()
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                LinkGlyph {
                    anchors.verticalCenter: parent.verticalCenter
                    name: "file"; width: 22; ink: tokens.textSecondary
                }
                Column {
                    id: location
                    x: 34
                    width: parent.width - x
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 3
                    Label {
                        width: parent.width
                        text: stage.panParams.saveDirectory || "选择保存位置"
                        elide: Text.ElideMiddle
                        font.underline: destination.hovered || destination.visualFocus
                        font.pixelSize: 14
                        color: tokens.textPrimary
                    }
                    Label {
                        width: parent.width
                        text: pan.freeBytes < 0 ? "尚未检测可用空间" : (pan.spaceSufficient ? "可用空间 " : "空间不足，剩余 ") + tokens.formatBytes(pan.freeBytes)
                        color: pan.spaceSufficient ? tokens.textMuted : tokens.stateError
                        font.pixelSize: 12
                    }
                }
            }
            Column {
                id: selection
                anchors.verticalCenter: parent.verticalCenter
                anchors.right: submit.left
                anchors.rightMargin: 18
                spacing: 3
                Label {
                    anchors.right: parent.right
                    color: tokens.textPrimary
                    text: pan.selectedCount ? "已选 " + pan.selectedCount + " 项" : "未选择文件"
                    font.weight: Font.DemiBold
                    font.pixelSize: 14
                }
                Label {
                    visible: pan.selectedCount > 0
                    anchors.right: parent.right
                    color: tokens.textMuted
                    text: tokens.formatBytes(pan.selectedBytes) + (pan.selectedUnknownCount ? " + " + pan.selectedUnknownCount + " 项未知" : "")
                    font.pixelSize: 12
                }
            }
            Action {
                id: submit
                objectName: "panSubmit"
                anchors.right: parent.right; anchors.rightMargin: 14
                anchors.verticalCenter: parent.verticalCenter
                enabled: adding || login || pan.canAdd
                primary: true; size: 14; inset: 22
                glyph: !adding && !login ? "download" : ""
                text: adding ? "停止提交  " + pan.addDone + "/" + pan.addTotal : login ? "扫码登录" : "加入下载队列"
                onClicked: {
                    if (adding) stage.panStopSubmitting()
                    else if (login) stage.panLogin(pan.provider)
                    else stage.panDownloadSelected()
                }
            }
        }

        T.Popup {
            id: more
            parent: workspace
            x: workspace.width - width
            y: top.y + tools.y + tools.height + 6
            width: Math.min(workspace.width, Math.max(270, actions.implicitWidth + 32))
            height: Math.min(workspace.height - y, actions.height + 24)
            padding: 12
            focus: true
            closePolicy: T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutside
            background: Rectangle {
                color: tokens.cardSurface
                border.width: 1; border.color: tokens.borderHairline
                radius: 22
            }
            contentItem: Flickable {
                clip: true
                contentHeight: actions.height
                boundsBehavior: Flickable.StopAtBounds
                Column {
                    id: actions
                    spacing: 4
                    Label {
                        visible: !!text
                        x: 10; width: more.width - 44
                        text: pan.guideText
                        maximumLineCount: 6; wrapMode: Text.Wrap
                        bottomPadding: 8; topPadding: 4
                        color: tokens.textMuted
                    }
                    Action {
                        objectName: "panKeepSelection"
                        text: "跨筛选保留选择"
                        glyph: pan.keepAcrossFilters ? "check" : ""
                        selected: pan.keepAcrossFilters
                        onClicked: stage.panSetKeepAcrossFilters(!pan.keepAcrossFilters)
                    }
                    Action {
                        objectName: "panClear"
                        text: "清空所有选择"
                        enabled: pan.checkedCount > 0
                        onClicked: { more.close(); stage.panClearChecked() }
                    }
                    Action {
                        objectName: "panVerify"
                        text: pan.verifyActive ? "停止校验" : "离线校验 .torrent 文件"
                        onClicked: {
                            more.close()
                            if (pan.verifyActive) stage.panCancelOfflineVerify()
                            else stage.panChooseTorrentFile()
                        }
                    }
                    Action {
                        objectName: "panClose"
                        text: "关闭分享"
                        onClicked: { more.close(); stage.panCloseShare() }
                    }
                }
            }
        }
    }
}
