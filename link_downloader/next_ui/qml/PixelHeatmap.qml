import QtQuick

// Reusable 28-cell optical pixel-dot heatmap (V4).
// Supports `mode: "activity"` (levels 0..4) and `mode: "health"` ("ok" | "warn" | "err" | "idle").
Item {
    id: root
    required property var tokens
    property string title: "近 28 天活跃度"
    property string summary: ""
    property string mode: "activity" // "activity" | "health"
    property var values: []

    implicitHeight: headerRow.implicitHeight + 8 + grid.implicitHeight
    width: parent ? parent.width : 320

    function cellColor(v) {
        if (root.mode === "health") {
            if (v === "ok") return root.tokens.stateVerified
            if (v === "warn") return root.tokens.stateWarning
            if (v === "err") return root.tokens.stateError
            return root.tokens.tonal0
        }
        var lv = Number(v) || 0
        if (lv >= 4) return root.tokens.glowC2
        if (lv === 3) return root.tokens.glowC3
        if (lv === 2) return Qt.rgba(root.tokens.glowC3.r, root.tokens.glowC3.g, root.tokens.glowC3.b, 0.55)
        if (lv === 1) return Qt.rgba(root.tokens.glowC3.r, root.tokens.glowC3.g, root.tokens.glowC3.b, 0.28)
        return root.tokens.tonal0
    }

    Row {
        id: headerRow
        width: parent.width
        spacing: 8
        Text {
            text: root.title
            color: root.tokens.textSecondary
            font.family: root.tokens.fontFamily
            font.pixelSize: root.tokens.typeMicro
        }
        Item { width: Math.max(0, headerRow.width - parent.children[0].implicitWidth - summaryTxt.implicitWidth - 16); height: 1 }
        Text {
            id: summaryTxt
            text: root.summary
            color: root.tokens.textMuted
            font.family: root.tokens.fontFamily
            font.pixelSize: root.tokens.typeMicro
        }
    }

    Grid {
        id: grid
        anchors.top: headerRow.bottom
        anchors.topMargin: 8
        width: parent.width
        columns: Math.min(28, Math.max(14, Math.floor((width + 4) / 14)))
        spacing: 4

        readonly property real cellSize: Math.max(6, Math.floor((width - spacing * (columns - 1)) / columns))

        Repeater {
            model: root.values
            delegate: Rectangle {
                required property var modelData
                width: grid.cellSize
                height: grid.cellSize
                radius: 3
                color: root.cellColor(modelData)
                border.width: 1
                border.color: root.tokens.borderHairline
            }
        }
    }
}
