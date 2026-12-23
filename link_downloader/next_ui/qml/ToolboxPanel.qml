import QtQuick

Item {
    id: panel
    onVisibleChanged: if (visible) backButton.forceActiveFocus()
    Keys.onEscapePressed: panel.visible = false
    required property var tokens
    required property var service
    readonly property var job: service.state
    property string mode: "clip"
    property string container: "mp4"

    component Label: Text {
        color: panel.tokens.textPrimary
        font.family: panel.tokens.fontFamily
        font.pixelSize: 14
        textFormat: Text.PlainText
        elide: Text.ElideMiddle
    }
    component Button: LinkButton {
        paletteTokens: panel.tokens
        soft: true
        size: 14
    }
    component Field: Rectangle {
        id: field
        required property string hint
        property alias value: editor.text
        width: 170
        height: 38
        radius: 12
        color: panel.tokens.field
        border.color: editor.activeFocus ? panel.tokens.focusRing : panel.tokens.borderHairline
        TextInput {
            id: editor
            anchors.fill: parent
            anchors.margins: 10
            verticalAlignment: TextInput.AlignVCenter
            color: panel.tokens.textPrimary
            font.family: panel.tokens.fontFamily
            font.pixelSize: 14
            maximumLength: 18
            activeFocusOnTab: true
            Accessible.name: field.hint
            clip: true
            Label { text: field.hint; visible: !editor.text; color: panel.tokens.textMuted }
        }
    }
    component Picker: Row {
        id: picker
        required property string key
        required property string caption
        width: parent.width
        spacing: 12
        Button { text: picker.caption; primary: picker.key === "source" && !panel.job.source; width: 118; onClicked: panel.service.choose(picker.key) }
        Label {
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - 210
            text: panel.job[picker.key] || (picker.key === "source" ? "选择本地音视频文件" : "UTF-8 · SRT / VTT")
        }
        Button {
            visible: picker.key !== "source" && Boolean(panel.job[picker.key])
            text: "移除"
            onClicked: panel.service.clearSubtitle(picker.key)
        }
    }

    Column {
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(740, parent.width - 40)
        spacing: 16
        Item {
            width: parent.width
            height: 44
            Label { text: "音视频工具箱"; font.pixelSize: panel.tokens.typeDisplay + 2; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
            Button { id: backButton; text: "返回资源库"; anchors.right: parent.right; onClicked: panel.visible = false }
        }
        Column {
            width: parent.width
            enabled: !panel.job.busy
            spacing: 14
            Rectangle {
                width: parent.width; height: 72; radius: panel.tokens.radiusContent
                color: panel.tokens.field
                border.width: panel.tokens.isContrast ? 1 : 0
                border.color: panel.tokens.focusRing
                Picker {
                    anchors.verticalCenter: parent.verticalCenter
                    x: 16; width: parent.width - 32
                    key: "source"; caption: panel.job.source ? "更换文件" : "选择文件"
                }
            }
            Row {
                spacing: 8
                Repeater {
                    model: [["clip","无损裁剪"], ["audio","提取音轨"], ["remux","换封装"], ["subtitle","合并软字幕"]]
                    Button {
                        required property var modelData
                        objectName: "tool_" + modelData[0]
                        text: modelData[1]
                        selected: panel.mode === modelData[0]
                        onClicked: panel.mode = modelData[0]
                    }
                }
            }
            Row {
                visible: panel.mode === "clip"
                spacing: 12
                Field { id: fromTime; hint: "开始（秒）"; value: "0" }
                Field { id: toTime; hint: "结束（秒）" }
                Label { text: "起点受关键帧限制"; anchors.verticalCenter: parent.verticalCenter }
            }
            Row {
                visible: panel.mode === "audio"
                spacing: 12
                Field { id: track; hint: "音轨编号"; value: "1" }
                Label { text: "按原文件顺序，从 1 开始  ·  M4A 或 MKA"; anchors.verticalCenter: parent.verticalCenter }
            }
            Row {
                visible: panel.mode === "clip" || panel.mode === "remux"
                spacing: 10
                Label { text: "输出格式"; anchors.verticalCenter: parent.verticalCenter }
                Button { text: "MP4"; selected: panel.container === "mp4"; onClicked: panel.container = "mp4" }
                Button { text: "MKV"; selected: panel.container === "mkv"; onClicked: panel.container = "mkv" }
            }
            Picker { visible: panel.mode === "subtitle"; key: "zho"; caption: "中文字幕" }
            Picker { visible: panel.mode === "subtitle"; key: "eng"; caption: "英文字幕" }
        }
        Rectangle { width: parent.width; height: 3; color: tokens.softFill
            Rectangle { width: parent.width * panel.job.percent / 100; height: 3; color: tokens.textPrimary }
        }
        Row {
            spacing: 14
            Button {
                objectName: "toolRun"
                primary: true
                enabled: Boolean(panel.job.source)
                text: panel.job.busy ? "取消" : panel.job.source ? "开始处理" : "请先选择文件"
                onClicked: {
                    if (panel.job.busy) panel.service.cancel()
                    else panel.service.start(panel.mode, fromTime.value, toTime.value, track.value, panel.container)
                }
            }
            Label {
                anchors.verticalCenter: parent.verticalCenter
                width: Math.max(0, panel.width - 190)
                text: panel.job.message || (panel.mode === "subtitle" ? "按中、英顺序追加到新 MKV" : "同目录另存，保留原文件")
            }
        }
        TextEdit {
            width: parent.width
            text: panel.job.result
            color: tokens.textPrimary
            font.family: tokens.fontFamily
            font.pixelSize: 14
            readOnly: true
            selectByMouse: true
            wrapMode: TextEdit.WrapAnywhere
            textFormat: TextEdit.PlainText
        }
    }
}
