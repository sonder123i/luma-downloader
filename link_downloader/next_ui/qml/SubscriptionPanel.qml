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
            onClicked: panel.expanded = !panel.expanded
        }
    }

    Column {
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
                    if (!panel.notice) source.input.clear()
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
                required property var modelData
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
