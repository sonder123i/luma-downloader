import QtQuick

Rectangle {
    id: panel
    objectName: "panSchedulePanel"
    required property var tokens
    required property var stage
    readonly property var p: (stage && stage.params) ? stage.params : ({})
    readonly property bool editable: !!(stage && stage.paramOptions && stage.paramOptions.engineSettingsEditable)
    readonly property string errorText: (stage && stage.paramsError) ? stage.paramsError : ""
    readonly property bool synced: editable && p.engineMaxConcurrent !== undefined
        && p.engineSpeedLimitKB !== undefined && p.engineMaxAutoRetries !== undefined
    property bool expanded: false
    readonly property string summaryText: {
        const conc = p.engineMaxConcurrent !== undefined ? (p.engineMaxConcurrent + " 并发") : "—"
        const spd = Number(p.engineSpeedLimitKB || 0) > 0 ? (p.engineSpeedLimitKB + " KB/s") : "不限速"
        const rty = p.engineMaxAutoRetries !== undefined ? ("重试 " + p.engineMaxAutoRetries + " 次") : ""
        return [conc, spd, rty].filter(Boolean).join(" · ")
    }
    color: expanded ? tokens.cardSurface : tokens.field
    border.width: 1
    border.color: tokens.borderHairline
    radius: expanded ? tokens.radiusContent : tokens.radiusControl
    height: expanded ? (content.implicitHeight + 28) : 38
    Behavior on height { enabled: !tokens.isSafe; NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
    clip: true

    function applyValue(param, raw) {
        const text = String(raw).trim()
        if (!/^-?[0-9]+$/.test(text)) return
        const v = Number(text)
        if (!Number.isInteger(v)) return
        if (Number(panel.p[param]) === v) return
        const patch = {}
        patch[param] = v
        stage.updateParams(patch)
    }

    function nudge(param, delta, low, high) {
        const cur = Number(panel.p[param])
        const base = Number.isFinite(cur) ? cur : low
        const next = Math.max(low, Math.min(high, base + delta))
        applyValue(param, next)
    }

    // Slim collapsed summary strip (38px, anchored quietly at bottom)
    Item {
        id: summaryBar
        anchors.fill: parent
        visible: !panel.expanded

        Row {
            anchors.left: parent.left; anchors.leftMargin: 14
            anchors.verticalCenter: parent.verticalCenter
            spacing: 10
            Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                width: 6; height: 6; radius: 3
                color: panel.editable ? tokens.stateVerified : tokens.textMuted
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: "传输调度"
                color: tokens.textSecondary
                font.family: tokens.fontFamily; font.pixelSize: 12; font.weight: Font.DemiBold
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: panel.summaryText
                color: tokens.textMuted
                font.family: tokens.fontFamily; font.pixelSize: 12
                font.features: ({ "tnum": 1 })
            }
            Text {
                objectName: "panScheduleHint"
                anchors.verticalCenter: parent.verticalCenter
                visible: !panel.editable || !!panel.errorText
                text: panel.errorText ? panel.errorText : "· 服务离线"
                color: panel.errorText ? tokens.stateError : tokens.textMuted
                font.family: tokens.fontFamily; font.pixelSize: 11
            }
        }
        Text {
            anchors.right: parent.right; anchors.rightMargin: 14
            anchors.verticalCenter: parent.verticalCenter
            text: "调整"
            color: tokens.focusRing
            font.family: tokens.fontFamily; font.pixelSize: 12; font.weight: Font.DemiBold
        }
        MouseArea {
            objectName: "panScheduleToggle"
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: panel.expanded = true
        }
    }

    Column {
        id: content
        visible: panel.expanded
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: 18
        anchors.rightMargin: 18
        spacing: 12

        Item {
            width: parent.width
            height: 24
            Row {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                spacing: 10
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "传输调度"
                    color: tokens.textPrimary
                    font.family: tokens.fontFamily
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: panel.editable ? "改动即时生效" : "网盘服务离线，暂不可修改"
                    color: tokens.textMuted
                    font.family: tokens.fontFamily
                    font.pixelSize: 12
                }
                Text {
                    objectName: "panScheduleError"
                    visible: !!panel.errorText
                    anchors.verticalCenter: parent.verticalCenter
                    text: panel.errorText
                    color: tokens.stateError
                    font.family: tokens.fontFamily
                    font.pixelSize: 12
                }
            }
            Text {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                text: "收起"
                color: tokens.focusRing
                font.family: tokens.fontFamily; font.pixelSize: 12; font.weight: Font.DemiBold
                MouseArea {
                    anchors.fill: parent; anchors.margins: -6
                    cursorShape: Qt.PointingHandCursor
                    onClicked: panel.expanded = false
                }
            }
        }

        Row {
            id: fields
            width: parent.width
            spacing: 16

            component Field: Column {
                id: field
                required property string caption
                required property string param
                required property int low
                required property int high
                required property int step
                required property string suffix
                property string zeroHint: ""
                readonly property bool isZero: Number(panel.p[field.param]) === 0 && field.zeroHint.length > 0
                width: (fields.width - 32) / 3
                spacing: 6

                Row {
                    width: parent.width
                    spacing: 6
                    Text {
                        text: field.caption
                        color: tokens.textSecondary
                        font.family: tokens.fontFamily
                        font.pixelSize: 12
                    }
                    Text {
                        text: field.isZero ? ("· " + field.zeroHint) : ("· " + field.suffix)
                        color: tokens.textMuted
                        font.family: tokens.fontFamily
                        font.pixelSize: 11
                    }
                }

                Rectangle {
                    width: parent.width
                    height: 36
                    radius: tokens.radiusControl
                    color: tokens.field
                    border.width: 1
                    border.color: input.activeFocus ? tokens.focusRing : tokens.borderHairline

                    Row {
                        anchors.fill: parent
                        anchors.leftMargin: 4
                        anchors.rightMargin: 4
                        LinkButton {
                            objectName: "panSchedule" + field.param + "Dec"
                            anchors.verticalCenter: parent.verticalCenter
                            paletteTokens: panel.tokens
                            width: 30; height: 28; inset: 0; size: 14
                            text: "−"
                            Accessible.name: field.caption + " 减小"
                            enabled: panel.editable && Number(panel.p[field.param]) > field.low
                            onClicked: panel.nudge(field.param, -field.step, field.low, field.high)
                        }
                        TextInput {
                            id: input
                            objectName: "panSchedule" + field.param + "Input"
                            width: parent.width - 60
                            height: parent.height
                            horizontalAlignment: TextInput.AlignHCenter
                            verticalAlignment: TextInput.AlignVCenter
                            color: tokens.textPrimary
                            font.family: tokens.fontFamily
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            font.features: ({ "tnum": 1 })
                            selectByMouse: true
                            enabled: panel.editable
                            validator: IntValidator { bottom: field.low; top: field.high }
                            text: panel.p[field.param] === undefined ? "" : String(panel.p[field.param])
                            Accessible.name: field.caption + " 当前 " + text
                            function commit() {
                                const typed = text
                                panel.applyValue(field.param, typed)
                                text = Qt.binding(function() {
                                    return panel.p[field.param] === undefined ? "" : String(panel.p[field.param])
                                })
                            }
                            onAccepted: commit()
                            onEditingFinished: if (!activeFocus) commit()
                        }
                        LinkButton {
                            objectName: "panSchedule" + field.param + "Inc"
                            anchors.verticalCenter: parent.verticalCenter
                            paletteTokens: panel.tokens
                            width: 30; height: 28; inset: 0; size: 14
                            text: "+"
                            Accessible.name: field.caption + " 增大"
                            enabled: panel.editable && Number(panel.p[field.param]) < field.high
                            onClicked: panel.nudge(field.param, field.step, field.low, field.high)
                        }
                    }
                }
            }

            Field { caption: "同时下载"; param: "engineMaxConcurrent"; low: 1; high: 20; step: 1; suffix: "项" }
            Field { caption: "下载限速"; param: "engineSpeedLimitKB"; low: 0; high: 1048576; step: 256; suffix: "KB/s"; zeroHint: "不限速" }
            Field { caption: "自动重试"; param: "engineMaxAutoRetries"; low: 0; high: 20; step: 1; suffix: "次" }
        }
    }
}
