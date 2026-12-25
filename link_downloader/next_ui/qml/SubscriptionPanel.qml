import QtQuick

Column {
    id: panel
    required property var service
    required property var tokens
    property bool expanded: false
    property bool newOnly: true
    property string notice: ""
    visible: !!service
    spacing: 8

    // Briefly pin the enclosing Flickable's contentY to a target computed from live layout
    // until layout settles (max 240ms), so small windows (e.g. 940x620) never push the
    // expanded form or first subscription's action row outside the visible viewport.
    property bool pinScroll: false
    property var flickRef: null
    property var actionAnchor: null

    Timer {
        id: pinTimer
        interval: 45
        repeat: true
        property int ticks: 0
        onTriggered: {
            ticks += 1
            panel.applyPinnedScroll()
            if (ticks >= 5) { pinScrollStop() }
        }
        function pinScrollStop() {
            ticks = 0
            stop()
            panel.pinScroll = false
        }
        onRunningChanged: if (running) ticks = 0
    }

    function ensurePanelVisible() {
        var node = panel.parent
        while (node) {
            if (node.contentY !== undefined && node.contentHeight !== undefined && node.contentItem) {
                flickRef = node
                pinScroll = true
                pinTimer.restart()
                applyPinnedScroll()
                return
            }
            node = node.parent
        }
    }

    function applyPinnedScroll() {
        if (!pinScroll || !flickRef || !panel.actionAnchor) {
            // Before rows exist, pin to input form bottom.
        }
        var p = flickRef
        if (!p) return
        var targetItem = panel.actionAnchor !== null && panel.actionAnchor.height > 0 ? panel.actionAnchor : addFormCol
        if (!targetItem || !targetItem.parent) return
        var bottomInContent = targetItem.mapToItem(p.contentItem, 0, targetItem.height).y
        var topInContent = addFormCol.mapToItem(p.contentItem, 0, 0).y
        var desired
        if (bottomInContent - topInContent < p.height - 30)
            desired = bottomInContent - (p.height - 30)
        else
            desired = Math.max(0, topInContent - 6)
        // Direct assignment works even before contentHeight property refresh because Flickable clamps to contentItem height
        var contentH = Math.max(p.contentHeight, p.contentItem.height)
        var maxY = Math.max(0, contentH - p.height)
        p.contentY = Math.max(0, Math.min(desired, maxY))
    }

    Connections {
        target: panel
        function onActionAnchorChanged() { if (panel.pinScroll) panel.applyPinnedScroll() }
    }

    component Label: Text {
        font.family: panel.tokens.fontFamily
        font.pixelSize: panel.tokens.typeMeta
        color: panel.tokens.textSecondary
        textFormat: Text.PlainText
        verticalAlignment: Text.AlignVCenter
    }
    component Action: LinkButton {
        paletteTokens: panel.tokens
        height: 32
        inset: 12
        size: 13
        soft: true
    }
    component Field: Rectangle {
        property alias input: edit
        width: 46
        height: 32
        radius: 8
        color: panel.tokens.stageBg2
        border.color: edit.activeFocus ? panel.tokens.focusRing : panel.tokens.borderHairline
        TextInput {
            id: edit
            anchors.fill: parent
            anchors.leftMargin: 8
            anchors.rightMargin: 8
            clip: true
            selectByMouse: true
            verticalAlignment: TextInput.AlignVCenter
            color: panel.tokens.textPrimary
            font.family: panel.tokens.fontFamily
            font.pixelSize: 13
            maximumLength: 3
            validator: IntValidator { bottom: 0; top: 100 }
        }
    }

    Row {
        width: parent.width
        Label {
            width: parent.width - toggle.width
            height: toggle.height
            text: "订阅与自动下载  ·  " + (panel.service ? panel.service.rows.length : 0)
            font.weight: Font.DemiBold
            color: panel.tokens.textPrimary
        }
        Action {
            id: toggle
            objectName: "subscriptionToggle"
            text: panel.expanded ? "收起" : "管理订阅"
            onClicked: {
                panel.expanded = !panel.expanded
                if (panel.expanded) panel.ensurePanelVisible()
            }
        }
    }

    Column {
        id: addFormCol
        visible: panel.expanded
        width: parent.width
        spacing: 8
        Label {
            width: parent.width
            wrapMode: Text.Wrap
            text: "B 站 UP 主、合集、收藏夹、分 P 或抖音剧集。工作台运行时每小时检查，按画质优先下载到添加时的默认目录。取消订阅会保留队列和文件。"
        }
        Field {
            width: parent.width
            id: source
            input.objectName: "subscriptionSource"
            input.maximumLength: 2048
            input.validator: null
            Label {
                anchors.fill: parent
                anchors.leftMargin: 8
                visible: !source.input.text
                text: "粘贴 HTTPS 列表链接"
            }
        }
        Row {
            spacing: 8
            Label { height: 32; text: "时段" }
            Field { id: fromHour; input.text: "0" }
            Label { height: 32; text: "至" }
            Field { id: untilHour; input.text: "0" }
            Label { height: 32; text: "时（相同为全天）   每轮" }
            Field { id: batch; input.text: "3" }
            Label { height: 32; text: "每日" }
            Field { id: daily; input.text: "10" }
        }
        Row {
            spacing: 8
            Action {
                text: "只收新集"
                selected: panel.newOnly
                onClicked: panel.newOnly = true
            }
            Action {
                text: "含现有列表"
                selected: !panel.newOnly
                onClicked: panel.newOnly = false
            }
            Action {
                objectName: "subscriptionAdd"
                text: "订阅并开启自动下载"
                primary: true
                enabled: !!panel.service && !panel.service.problem && !!source.input.text.trim()
                         && !!fromHour.input.text && !!untilHour.input.text && !!daily.input.text && !!batch.input.text
                onClicked: {
                    panel.notice = panel.service.subscribe(source.input.text, panel.newOnly,
                        Number(fromHour.input.text), Number(untilHour.input.text),
                        Number(batch.input.text), Number(daily.input.text))
                    if (!panel.notice) {
                        source.input.clear()
                        panel.ensurePanelVisible()
                    }
                }
            }
        }
        Label {
            visible: !!text
            text: panel.service ? panel.service.problem || panel.notice : ""
        }
        Repeater {
            model: panel.service ? panel.service.rows : []
            delegate: Column {
                id: subRowCol
                required property var modelData
                required property int index
                width: panel.width
                spacing: 4
                Rectangle { width: parent.width; height: 1; color: panel.tokens.borderHairline }
                Label {
                    width: parent.width
                    elide: Text.ElideMiddle
                    text: modelData.url
                    color: panel.tokens.textPrimary
                }
                Label { text: modelData.detail }
                Label { text: modelData.status; color: panel.tokens.textPrimary }
                Row {
                    spacing: 8
                    Component.onCompleted: if (index === 0) panel.actionAnchor = this
                    Action {
                        objectName: "subscriptionPause"
                        text: modelData.enabled ? "暂停" : "恢复"
                        onClicked: panel.service.action(modelData.url, modelData.enabled ? "pause" : "resume")
                    }
                    Action {
                        text: "立即检查"
                        enabled: modelData.enabled && !modelData.busy
                        onClicked: panel.service.action(modelData.url, "check")
                    }
                    Action {
                        objectName: "subscriptionRemove"
                        text: "取消订阅"
                        onClicked: panel.service.action(modelData.url, "remove")
                    }
                }
            }
        }
    }
}
