import QtQuick

// Plain-text media details. Only fetch a snapshot while expanded.
Rectangle {
    id: root
    objectName: "detailsPanel"

    required property var tokens
    required property var stage
    required property string entryKey
    property bool open: false
    property string status: ""
    property var revision
    onEntryKeyChanged: { open = false; status = "" }

    readonly property bool wired: !!(stage && typeof stage.mediaDetails === "function")
    readonly property var details: (wired && open && revision) ? (stage.mediaDetails(entryKey) || ({})) : ({})
    readonly property var fields: details.fields || []

    visible: wired && !!entryKey
    width: parent ? parent.width : 360
    height: visible ? col.implicitHeight + 24 : 0
    radius: tokens.radiusContent
    color: tokens.isContrast ? "#0A0A0A" : tokens.cardSurface
    border.width: 1
    border.color: tokens.borderHairline

    component TapChip: Rectangle {
        id: chip
        property string label: ""
        property bool chipEnabled: true
        signal clicked()
        width: chipLabel.implicitWidth + 22
        height: 30
        radius: 15
        color: tokens.stageBg2
        border.width: 1
        border.color: tokens.borderHairline
        opacity: chip.chipEnabled ? 1.0 : 0.45
        Text {
            id: chipLabel
            anchors.centerIn: parent
            text: chip.label
            color: tokens.textPrimary
            font.family: tokens.fontFamily
            font.pixelSize: tokens.typeMicro
            font.weight: Font.DemiBold
        }
        MouseArea {
            anchors.fill: parent
            enabled: chip.chipEnabled
            cursorShape: chip.chipEnabled ? Qt.PointingHandCursor : Qt.ForbiddenCursor
            onClicked: chip.clicked()
        }
    }

    Column {
        id: col
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 12
        spacing: 6
        TapChip {
            objectName: "detailsToggle"
            label: root.open ? "收起详情" : "媒体详情"
            onClicked: root.open = !root.open
        }
        Text {
            visible: root.open
            objectName: "detailsText"
            width: parent.width
            text: String(root.details.text || "")
            textFormat: Text.PlainText
            color: tokens.textPrimary
            font.family: tokens.fontFamily
            font.pixelSize: tokens.typeMicro
            wrapMode: Text.Wrap
            maximumLineCount: 12
            elide: Text.ElideRight
        }
        Flow {
            width: parent.width
            visible: root.open
            spacing: 6
            TapChip {
                objectName: "detailsCopy"
                label: "复制详情"
                onClicked: {
                    root.status = root.stage.copyMediaDetails(0) ? "已复制详情。" : "没有可复制的详情。"
                }
            }
            TapChip {
                objectName: "detailsCopyImage"
                label: "复制预览图"
                chipEnabled: !!root.details.hasImage
                onClicked: {
                    root.status = root.stage.copyMediaPreview() ? "已复制预览图。" : "当前没有可用的封面预览。"
                }
            }
            TapChip {
                objectName: "detailsSaveImage"
                label: "保存预览图"
                chipEnabled: !!root.details.hasImage
                onClicked: {
                    root.status = root.stage.saveMediaPreview("") ? "已保存预览图。" : ""
                }
            }
            TapChip {
                objectName: "detailsClose"
                label: "关闭"
                onClicked: { root.open = false }
            }
        }
        Text {
            objectName: "detailsStatus"
            width: parent.width
            visible: root.open && text.length > 0
            text: root.status
            color: tokens.textSecondary
            font.family: tokens.fontFamily
            font.pixelSize: tokens.typeMicro
        }
    }
}
