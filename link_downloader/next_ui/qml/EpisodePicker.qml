import QtQuick
import QtQuick.Templates as T

Column {
    id: picker
    property string previewText: ""
    objectName: "episodePicker"
    required property var tokens
    required property var stage
    required property var entry
    required property real available

    readonly property var epModel: (stage && stage.episodeListModel) ? stage.episodeListModel : null
    readonly property var groups: entry.episodeGroups || []
    readonly property string entryKey: entry.entryKey || ""
    readonly property var activeSummary: (stage && stage.parsedModel && stage.parsedModel.activeSummary && stage.parsedModel.activeSummary.entryKey === entryKey)
                                         ? stage.parsedModel.activeSummary : ({})
    readonly property string focusKey: activeSummary.focusItemKey !== undefined ? String(activeSummary.focusItemKey) : String(entry.focusItemKey || "")
    // Keyboard cursor owned by the controller (B3); never mixed with focusKey.
    readonly property string keyboardKey: (stage && typeof stage.episodeKeyboardKey !== "undefined" && stage.episodeKeyboardKey) ? String(stage.episodeKeyboardKey) : ""
    property string group: entry.episodeGroup || ""
    property string query: ""
    property string rangeText: ""
    property bool hideSelected: false
    property string rangeMessage: ""
    property string rangeState: ""

    readonly property bool hasQuery: String(query || "").trim().length > 0
    readonly property bool hasFilters: hasQuery || hideSelected
    readonly property bool multi: groups.length > 1
    readonly property bool modelReady: Boolean(epModel && epModel.entryKey === entryKey)
    readonly property bool reviewing: modelReady && epModel.reviewing
    property string returnKey: ""
    function toggleReview() {
        if (!modelReady) return
        const key = entryKey
        if (!reviewing) {
            const top = grid.indexAt(1, grid.contentY + 1)
            returnKey = epModel.visibleKeys()[Math.max(0, top)] || ""
            epModel.reviewSelection(true)
            grid.positionViewAtBeginning()
        } else {
            epModel.reviewSelection(false)
            Qt.callLater(function() {
                if (!modelReady || entryKey !== key || reviewing) return
                const index = epModel.visibleKeys().indexOf(returnKey)
                if (index >= 0) grid.positionViewAtIndex(index, GridView.Beginning)
            })
        }
    }
    readonly property int totalCount: modelReady ? Number(epModel.totalCount || 0) : Number((entry.subItems || []).length)
    readonly property int selected: modelReady ? Number(epModel.selectedCount || 0) : Number(entry.selectedCount || 0)
    readonly property int selectableCount: modelReady ? Number(epModel.selectableCount || 0) : totalCount
    readonly property int here: modelReady ? Number(epModel.hereSelected || 0) : 0
    readonly property int filteredCount: modelReady ? Number(epModel.filteredCount || 0) : 0
    readonly property int hiddenSelected: modelReady ? Number(epModel.hiddenSelected || 0) : 0
    readonly property bool canCheck: modelReady ? Boolean(epModel.canCheck) : false
    readonly property bool canInvert: modelReady ? Boolean(epModel.canInvert) : false
    readonly property string selectionSummary: modelReady ? String(epModel.selectionSummary || "") : String(entry.selectionSummary || "")
    readonly property bool undoVisible: Boolean(stage && stage.episodeUndoEntryKey === entryKey && String(stage.episodeUndoText || "").length > 0)
    readonly property string selectionPreview: {
        if (selected <= 0) return "选择预览：尚未选择分集"
        var text = selectionSummary
        if (text.length > 48) text = text.slice(0, 45) + "…"
        return "选择预览：" + text + "（共 " + selected + " 集）"
    }
    spacing: 8

    function syncFilter() {
        if (epModel && epModel.entryKey === entryKey) {
            epModel.setFilter(group, query, hideSelected)
        }
    }
    signal cursorRevealed(real bottom)
    onSelectedChanged: if (keyboardKey && modelReady) Qt.callLater(revealCursor)
    onKeyboardKeyChanged: if (keyboardKey && modelReady) Qt.callLater(revealCursor)
    function revealCursor() {
        if (!keyboardKey || !modelReady || !visible) return
        const index = epModel.visibleKeys().indexOf(keyboardKey)
        if (index < 0) return
        grid.positionViewAtIndex(index, GridView.Contain)
        cursorRevealed(grid.y + grid.height)
    }
    function locate() {
        if (!grid.count) return
        grid.positionViewAtBeginning()
    }
    onEntryKeyChanged: {
        previewText = ""
        query = ""; rangeText = ""; hideSelected = false; rangeMessage = ""; rangeState = ""
        group = entry.episodeGroup || ""
        Qt.callLater(function() { syncFilter(); locate() })
    }
    onGroupChanged: { previewText = ""; syncFilter(); Qt.callLater(locate) }
    onQueryChanged: { previewText = ""; syncFilter(); Qt.callLater(locate) }
    onHideSelectedChanged: { syncFilter(); Qt.callLater(locate) }
    Component.onCompleted: { syncFilter(); Qt.callLater(locate) }

    function setRangeMessage(text, state) {
        rangeMessage = String(text || "")
        rangeState = String(state || "")
    }
    function applySelection(checkKeys, uncheckKeys) {
        if ((!checkKeys || !checkKeys.length) && (!uncheckKeys || !uncheckKeys.length)) return 0
        if (typeof stage.setSubItemsBatch === "function") {
            return stage.setSubItemsBatch(entryKey, checkKeys || [], uncheckKeys || []) || 0
        }
        var n = 0, i
        for (i = 0; i < (checkKeys || []).length; i++) { stage.setSubItemChecked(entryKey, checkKeys[i], true); n++ }
        for (i = 0; i < (uncheckKeys || []).length; i++) { stage.setSubItemChecked(entryKey, uncheckKeys[i], false); n++ }
        return n
    }
    function selectAllFiltered() {
        if (!modelReady) return
        if (multi && !hasQuery && !hideSelected && typeof stage.setGroupChecked === "function") {
            stage.setGroupChecked(entryKey, group, true)
            setRangeMessage("", "")
            return
        }
        var check = epModel.visibleUncheckedKeys()
        var changed = applySelection(check, [])
        setRangeMessage(changed > 0 ? ("已选筛选结果新增 " + changed + " 项") : "筛选结果均已在已选中", "")
    }
    function invertFiltered() {
        if (!modelReady) return
        var allVis = epModel.visibleSelectableKeys()
        var checkedVis = epModel.visibleCheckedKeys()
        var checkedSet = {}
        for (var i = 0; i < checkedVis.length; i++) checkedSet[checkedVis[i]] = true
        var check = [], uncheck = []
        for (var j = 0; j < allVis.length; j++) {
            var k = allVis[j]
            if (checkedSet[k]) uncheck.push(k)
            else check.push(k)
        }
        var changed = applySelection(check, uncheck)
        setRangeMessage(changed > 0 ? ("反选筛选结果，变更 " + changed + " 项") : "筛选结果没有可反选的条目", "")
    }
    function applyRange() {
        if (!modelReady) return false
        var result = epModel.rangeSelection(rangeText)
        if (result.error) {
            setRangeMessage(result.error, "error")
            return false
        }
        var check = result.keys
        if (!check.length) {
            setRangeMessage("该范围与当前筛选没有新增可选条目", "")
            return true
        }
        var added = applySelection(check, [])
        setRangeMessage("按范围新增 " + added + " 项", "")
        return true
    }
    function clearAll() {
        stage.setAllSubItemsChecked(entryKey, false)
        setRangeMessage("", "")
    }
    function clearFilters() {
        query = ""
        hideSelected = false
        rangeText = ""
        rangeMessage = ""
        rangeState = ""
        Qt.callLater(locate)
    }

    component Label: Text {
        font.family: picker.tokens.fontFamily
        color: picker.tokens.textSecondary
        font.pixelSize: 13
        textFormat: Text.PlainText
        elide: Text.ElideRight
        maximumLineCount: 1
        verticalAlignment: Text.AlignVCenter
    }
    component Action: LinkButton {
        paletteTokens: picker.tokens
        size: 13
        inset: 10
        height: 32
    }
    component InputField: Rectangle {
        id: field
        property alias text: input.text
        property alias input: input
        property string placeholder: ""
        property string accessibleName: ""
        width: 160; height: 32; radius: 10
        color: tokens.field
        border.width: 1; border.color: tokens.borderHairline
        TextInput {
            id: input
            anchors.fill: parent
            anchors.leftMargin: 10; anchors.rightMargin: 10
            verticalAlignment: TextInput.AlignVCenter
            color: tokens.textPrimary
            selectionColor: tokens.focusRing
            selectedTextColor: tokens.actionText
            font.family: tokens.fontFamily
            font.pixelSize: 13
            selectByMouse: true
            clip: true
            Accessible.name: field.accessibleName
        }
        Text {
            anchors.fill: parent
            anchors.leftMargin: 10; anchors.rightMargin: 10
            verticalAlignment: Text.AlignVCenter
            visible: !input.text && !input.activeFocus
            text: field.placeholder
            color: tokens.textMuted
            font.family: tokens.fontFamily
            font.pixelSize: 12
            elide: Text.ElideRight
        }
    }

    Rectangle { height: 1; width: parent.width; color: picker.tokens.borderHairline }
    Item {
        width: parent.width
        height: Math.max(heading.implicitHeight, summaryLbl.implicitHeight)
        Label {
            id: heading
            anchors.left: parent.left
            anchors.right: summaryLbl.left; anchors.rightMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            text: (picker.entry.episodeTitle || "选集") + "  ·  " + picker.totalCount + " 集"
            font.weight: Font.DemiBold
            font.pixelSize: 18
            color: picker.tokens.textPrimary
        }
        Label {
            id: summaryLbl
            visible: picker.multi && picker.selected > picker.here
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: "已选 " + picker.selected + " 集" +
                  (picker.selected > picker.here && picker.hiddenSelected === 0 ? "，其他组 " + (picker.selected - picker.here) + " 集" : "")
            color: picker.tokens.textMuted
        }
    }
    Flow {
        id: actions
        width: parent.width
        spacing: 6
        Action {
            objectName: "episodeSelectGroup"
            visible: !picker.reviewing
            text: picker.hasFilters ? "全选筛选结果" : picker.multi ? "全选本组" : "全选"
            enabled: picker.canCheck
            onClicked: picker.selectAllFiltered()
        }
        Action {
            objectName: "episodeInvert"
            visible: !picker.reviewing
            text: "反选"
            enabled: picker.canInvert
            selected: false
            onClicked: picker.invertFiltered()
        }
        Action {
            objectName: "episodeHideSelected"
            visible: !picker.reviewing
            text: picker.hideSelected ? "显示已选" : "隐藏已选"
            selected: picker.hideSelected
            onClicked: picker.hideSelected = !picker.hideSelected
        }
        Action {
            objectName: "episodeSelectGroupAll"
            visible: !picker.reviewing && picker.hasFilters
            text: picker.hasQuery ? "跨组全选" : "全选本组"
            enabled: picker.modelReady && (picker.hasQuery || picker.multi) &&
                     (picker.hasQuery ? picker.epModel.allUncheckedKeys().length > 0 : picker.epModel.groupUncheckedKeys(picker.group).length > 0)
            onClicked: {
                if (!picker.modelReady) return
                var check = picker.hasQuery ? picker.epModel.allUncheckedKeys() : picker.epModel.groupUncheckedKeys(picker.group)
                picker.applySelection(check, [])
            }
        }
        Action {
            objectName: "episodeClear"
            visible: !picker.reviewing
            text: "全部清空"
            enabled: picker.selected > 0
            onClicked: picker.clearAll()
        }
        Action {
            objectName: "episodeUndo"
            visible: picker.undoVisible
            soft: true
            text: "撤销（" + String(stage.episodeUndoText || "") + "）"
            onClicked: stage.undoEpisodeSelection(picker.entryKey)
        }
        Action {
            objectName: "episodeShowHiddenSelected"
            visible: picker.reviewing || picker.hiddenSelected > 0
            soft: true
            text: picker.reviewing ? "返回原列表" : "核对全部已选 (" + picker.selected + ")"
            onClicked: picker.toggleReview()
        }
        Action {
            objectName: "episodeClearFilters"
            text: "清除筛选"
            visible: !picker.reviewing && picker.hasFilters
            onClicked: picker.clearFilters()
        }
    }
    Row {
        width: parent.width
        visible: !picker.reviewing
        spacing: 6
        InputField {
            id: searchField
            objectName: "episodeSearch"
            width: Math.max(120, (parent.width - rangeField.width - rangeBtn.width - 12) * 0.48)
            placeholder: "搜索标题"
            accessibleName: "标题搜索"
            text: picker.query
            onTextChanged: if (picker.query !== input.text) picker.query = input.text
        }
        InputField {
            id: rangeField
            objectName: "episodeRange"
            width: Math.max(140, (parent.width - 12) * 0.34)
            placeholder: "序号范围，如 1-3,5,8"
            accessibleName: "序号范围"
            text: picker.rangeText
            onTextChanged: if (picker.rangeText !== input.text) picker.rangeText = input.text
            input.onAccepted: picker.applyRange()
        }
        Action {
            id: rangeBtn
            objectName: "episodeApplyRange"
            text: "选中范围"
            enabled: picker.totalCount > 0
            onClicked: picker.applyRange()
        }
    }
    Text {
        objectName: "episodeStats"
        visible: picker.reviewing || picker.hasFilters || picker.selected > 1 || picker.hiddenSelected > 0
        width: parent.width
        textFormat: Text.PlainText
        text: picker.reviewing ? "全部已选 · " + picker.selected + " 项" :
              "已选 " + picker.selected + " / 共 " + picker.totalCount + " 项 · 可下载 " +
              picker.selectableCount + " 项 · 筛选结果 " + picker.filteredCount + " / " +
              picker.totalCount + " 项" +
              (picker.hiddenSelected > 0 ? " · 隐藏已选 " + picker.hiddenSelected + " 项" : "")
        color: picker.tokens.textMuted
        font.family: picker.tokens.fontFamily
        font.pixelSize: picker.tokens.typeMeta
        elide: Text.ElideRight
    }
    Text {
        objectName: "episodeSelectionPreview"
        visible: !!picker.previewText || picker.selected > 1
        width: parent.width
        textFormat: Text.PlainText
        text: picker.previewText ? "预览 · " + picker.previewText + "  ·  " + picker.selectionPreview : picker.selectionPreview
        color: picker.tokens.textSecondary
        font.family: picker.tokens.fontFamily
        font.pixelSize: picker.tokens.typeMeta
        elide: Text.ElideRight
    }
    Text {
        objectName: "episodeRangeMessage"
        width: parent.width
        visible: text.length > 0
        textFormat: Text.PlainText
        text: picker.rangeMessage
        color: picker.rangeState === "error" ? picker.tokens.stateError : picker.tokens.textSecondary
        font.family: picker.tokens.fontFamily
        font.pixelSize: picker.tokens.typeMeta
        wrapMode: Text.Wrap
    }
    Text {
        objectName: "episodeEmpty"
        width: parent.width
        visible: picker.filteredCount === 0 && picker.totalCount > 0
        horizontalAlignment: Text.AlignHCenter
        textFormat: Text.PlainText
        text: picker.reviewing ? "暂无已选分集，返回原列表继续选择" :
              picker.hasQuery ? ("没有符合条件的剧集（搜索：“" + picker.query.trim() + "”）") :
              (picker.hideSelected ? "没有可显示的剧集（已隐藏已选）" : "没有符合条件的剧集")
        color: picker.tokens.textMuted
        font.family: picker.tokens.fontFamily
        font.pixelSize: 12
        topPadding: 6; bottomPadding: 6
    }
    Flow {
        id: tabs
        width: parent.width
        visible: !picker.reviewing && picker.multi && !picker.hasQuery
        spacing: 4
        Repeater {
            model: picker.groups
            delegate: Action {
                required property string modelData
                objectName: "episodeGroup-" + modelData
                selected: modelData === picker.group
                text: modelData
                onClicked: picker.group = modelData
            }
        }
    }
    Text {
        objectName: "episodeFilterNote"
        width: parent.width
        visible: !picker.reviewing && picker.hasQuery && picker.multi
        text: "搜索范围为全部 " + picker.groups.length + " 组"
        color: picker.tokens.textMuted
        font.family: picker.tokens.fontFamily
        font.pixelSize: picker.tokens.typeMeta
    }
    GridView {
        id: grid
        objectName: "episodeGrid"
        width: parent.width
        readonly property int columns: width >= 820 ? 3 : 2
        cellWidth: (width - 4) / columns
        cellHeight: 54
        height: cellHeight * Math.min(Math.ceil(count / columns), Math.max(2, Math.min(5,
                Math.floor((picker.available - y) / cellHeight))))
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        model: picker.modelReady ? picker.epModel : 0
        T.ScrollBar.vertical: T.ScrollBar {
            id: bar
            width: 4
            minimumSize: .09
            visible: size < 1
            contentItem: Rectangle { color: picker.tokens.textMuted; radius: 2; opacity: bar.active ? .85 : .32 }
        }
        delegate: T.AbstractButton {
            id: episode
            readonly property string epKey: String(model.itemKey || "")
            readonly property string epGroup: String(model.group || "")
            readonly property string epTitle: String(model.title || "")
            readonly property int epDurationMs: Number(model.durationMs ?? -1)
            readonly property bool epCurrent: Boolean(model.current)
            readonly property bool epSelectable: model.selectable !== false
            readonly property string epStateVal: String(model.epState || "")
            readonly property string epQualityState: String(model.qualityState || "")
            readonly property string epReason: String(model.reason || "")
            objectName: "episodeRow-" + epKey
            readonly property bool cursorHere: !!picker.keyboardKey && epKey === picker.keyboardKey
            width: grid.cellWidth - 8
            height: grid.cellHeight - 8
            enabled: epSelectable
            checked: Boolean(model.checked)
            hoverEnabled: true
            Accessible.name: [epGroup || picker.group, epTitle, note.text, checked ? "已选" : ""].join(" ")
            HoverHandler { cursorShape: episode.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor }
            onClicked: if (episode.epSelectable)
                           picker.stage.setSubItemChecked(picker.entryKey, episode.epKey, !episode.checked)
            background: Rectangle {
                radius: picker.tokens.radiusControl
                Behavior on color {
                    enabled: !picker.tokens.isSafe
                    ColorAnimation { duration: picker.tokens.animMsFast; easing.type: Easing.OutQuad }
                }
                color: episode.checked ? picker.tokens.selection : episode.hovered ? picker.tokens.hoverFill : picker.tokens.field
                border.width: episode.visualFocus || (picker.tokens.isContrast && episode.checked) ||
                              episode.cursorHere ? 2 : 0
                border.color: picker.tokens.focusRing
            }
            contentItem: Item {
                MouseArea {
                    objectName: "episode-" + episode.epKey
                    width: 40; height: parent.height
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        picker.previewText = ""
                        picker.stage.setSubItemChecked(picker.entryKey, episode.epKey, !episode.checked)
                    }
                }
                T.AbstractButton {
                    objectName: "previewEpisode-" + episode.epKey
                    anchors.fill: parent; anchors.leftMargin: 40
                    Accessible.name: "预览 " + episode.epTitle
                    focusPolicy: Qt.StrongFocus
                    background: Rectangle {
                        color: "transparent"; radius: picker.tokens.radiusControl
                        border.width: parent.visualFocus ? 2 : 0
                        border.color: picker.tokens.focusRing
                    }
                    onClicked: picker.previewText = [episode.epGroup, episode.epTitle, note.text].filter(Boolean).join(" · ")
                }
                Rectangle {
                    id: tick
                    x: 12; width: 17; height: 17; radius: 6
                    anchors.verticalCenter: parent.verticalCenter
                    color: episode.checked ? picker.tokens.action : "transparent"
                    border.width: episode.checked ? 0 : 1
                    border.color: picker.tokens.textMuted
                    LinkGlyph {
                        anchors.centerIn: parent
                        width: 14; name: "check"
                        ink: picker.tokens.actionText
                        visible: episode.checked
                    }
                }
                Label {
                    anchors.left: tick.right; anchors.leftMargin: 10
                    anchors.right: note.left; anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    font.pixelSize: 14
                    font.weight: episode.checked ? Font.DemiBold : Font.Normal
                    color: !episode.epSelectable ? picker.tokens.textMuted : picker.tokens.textPrimary
                    text: episode.epTitle
                }
                Label {
                    id: note
                    anchors.right: parent.right; anchors.rightMargin: 12
                    anchors.verticalCenter: parent.verticalCenter
                    color: !episode.epSelectable ? picker.tokens.stateWarning : picker.tokens.textMuted
                    font.pixelSize: 12
                    text: episode.epStateVal === "done" ? "已入队" :
                          (!episode.epSelectable && episode.epReason ? episode.epReason :
                          [
                           ({"unknown":"待查", "loading":"读取中", "ready":"已核对", "failed":"失败"})[episode.epQualityState],
                           picker.tokens.formatDuration(episode.epDurationMs)]
                          .filter(Boolean).join("  "))
                }
            }
        }
    }
}
