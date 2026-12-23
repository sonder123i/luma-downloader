import QtQuick

Rectangle {
    id: row
    required property var paletteTokens
    required property int stateWidth
    required property int sizeWidth
    required property bool compact
    required property bool searching
    required property string rowKey
    required property string rowType
    required property string name
    required property string path
    required property bool isDir
    required property var sizeBytes
    required property bool sizeKnown
    required property bool checked
    required property bool selectable
    required property bool locked
    required property string lockState
    required property string statusText
    required property string transferState
    required property string transferText
    signal activated(string key)
    signal explain(string message)
    readonly property var t: paletteTokens
    readonly property bool unknown: lockState === "unknown"
    readonly property bool pending: lockState === "pending"
    readonly property bool selected: checked && !locked && !pending && !unknown
    readonly property bool canSelect: selectable && !locked && !unknown && !pending
    readonly property bool attention: pending || unknown
    function open() {
        // Restored rows carry the persisted-receipt wording in statusText; keep
        // it in the click hint so a restart-locked row is distinguishable from
        // a same-session unknown receipt.
        if (unknown) explain(statusText.indexOf("上次提交") === 0
                             ? statusText + "；请先核对下载队列后再决定是否重新提交。"
                             : "该项结果未知，请先核对下载队列后再决定是否重新提交。")
        else if (pending) explain("该项已发送，等待网盘回执，请先核对下载队列。")
        else if (canSelect || isDir) activated(rowKey)
    }
    objectName: "panRow-" + rowKey
    visible: rowType !== "breadcrumb"
    height: rowType === "breadcrumb" ? 0 : Math.max(compact ? 52 : 62,
        fileName.implicitHeight + (detail.text ? detail.implicitHeight + names.spacing : 0) + 16,
        stateLabel.implicitHeight + 16, bytes.implicitHeight + 16)
    radius: 13
    color: selected ? t.selection : hit.containsMouse && hit.enabled ? t.hoverFill : "transparent"
    border.width: activeFocus || (t.isContrast && selected) ? 2 : 0
    border.color: t.focusRing
    activeFocusOnTab: visible && hit.enabled
    Accessible.name: [name, stateLabel.text, bytes.text].join(" ")
    Accessible.role: isDir ? Accessible.Button : Accessible.CheckBox
    Accessible.checked: selected
    Accessible.onPressAction: open()
    Keys.onSpacePressed: open()
    Keys.onReturnPressed: open()

    Rectangle {
        x: 16
        anchors.verticalCenter: parent.verticalCenter
        width: 18; height: width; radius: 5
        visible: canSelect
        color: selected ? t.action : "transparent"
        border.width: 1
        border.color: selected ? t.action : t.textMuted
        LinkGlyph { visible: selected; anchors.centerIn: parent; width: 16; name: "check"; ink: t.actionText }
    }
    LinkGlyph {
        x: 50
        anchors.verticalCenter: parent.verticalCenter
        name: isDir ? "file" : "document"
        ink: isDir ? t.textPrimary : t.textMuted
        width: 21
    }
    Column {
        id: names
        x: 84
        width: parent.width - x - row.stateWidth - 18
        anchors.verticalCenter: parent.verticalCenter
        spacing: 3
        Text {
            id: fileName
            width: parent.width
            textFormat: Text.PlainText
            text: row.name
            elide: Text.ElideMiddle
            color: row.locked && !row.attention ? row.t.textSecondary : row.t.textPrimary
            font.family: row.t.fontFamily; font.pixelSize: 15
            font.weight: row.isDir || row.selected ? Font.DemiBold : Font.Normal
        }
        Text {
            id: detail
            visible: !!text
            width: parent.width
            textFormat: Text.PlainText
            text: row.transferText || (row.searching && row.path !== row.name ? row.path : "")
            elide: Text.ElideMiddle
            color: row.t.textMuted
            font.family: row.t.fontFamily; font.pixelSize: 12
        }
    }
    Rectangle {
        x: row.width - row.stateWidth
        anchors.verticalCenter: parent.verticalCenter
        visible: row.locked || row.attention
        width: 7; height: 7; radius: 4
        color: row.attention ? row.t.stateWarning : row.t.stateVerified
    }
    Text {
        id: stateLabel
        x: row.width - row.stateWidth + (row.locked || row.attention ? 15 : 0)
        width: row.width - row.sizeWidth - x - 8
        anchors.verticalCenter: parent.verticalCenter
        textFormat: Text.PlainText
        text: row.unknown ? "结果未知" : row.pending ? "等待回执" : row.locked ? (row.statusText || "已提交")
              : row.transferState === "cleanup_pending" ? "临时转存 · 自动清理" : row.isDir ? "文件夹" : "—"
        color: row.attention ? row.t.stateWarning : row.t.textSecondary
        font.family: row.t.fontFamily; font.pixelSize: 13
        wrapMode: Text.Wrap
        maximumLineCount: 2
        elide: Text.ElideRight
    }
    Text {
        id: bytes
        anchors.right: parent.right; anchors.rightMargin: 18
        anchors.verticalCenter: parent.verticalCenter
        width: row.sizeWidth - 18
        horizontalAlignment: Text.AlignRight
        text: row.isDir ? "›" : row.sizeKnown ? row.t.formatBytes(row.sizeBytes) : "大小未知"
        color: row.t.textSecondary
        font.family: row.t.fontFamily; font.pixelSize: row.isDir ? 22 : 13
        font.features: ({ "tnum": 1 })
        elide: Text.ElideRight
    }
    MouseArea {
        id: hit
        anchors.fill: parent
        enabled: row.isDir || row.attention || row.canSelect
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: row.open()
    }
}
