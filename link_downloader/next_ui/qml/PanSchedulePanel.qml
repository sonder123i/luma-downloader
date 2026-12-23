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
    color: tokens.field
    border.width: 1
    border.color: tokens.borderHairline
    radius: 16
    height: content.implicitHeight + 18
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

    Column {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        spacing: 6

        Row {
            width: parent.width
            spacing: 10
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: "网盘引擎调度"
                color: tokens.textPrimary
                font.family: tokens.fontFamily
                font.pixelSize: 13
                font.weight: Font.DemiBold
            }
            Text {
                objectName: "panScheduleHint"
                anchors.verticalCenter: parent.verticalCenter
                text: panel.editable ? "修改后保存并读回校验" : "网盘引擎离线，暂不可改"
                color: tokens.textMuted
                font.family: tokens.fontFamily
                font.pixelSize: 11
            }
            Text {
                objectName: "panScheduleError"
                visible: !!panel.errorText
                anchors.verticalCenter: parent.verticalCenter
                width: Math.max(0, parent.width - x)
                elide: Text.ElideRight
                text: panel.errorText
                color: tokens.stateError
                font.family: tokens.fontFamily
                font.pixelSize: 11
            }
        }

        Row {
            id: fields
            spacing: 14

            component Field: Row {
                id: field
                required property string caption
                required property string param
                required property int low
                required property int high
                required property int step
                required property string suffix
                anchors.verticalCenter: parent.verticalCenter
                spacing: 4

                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: field.caption
                    color: tokens.textSecondary
                    font.family: tokens.fontFamily
                    font.pixelSize: 12
                }
                LinkButton {
                    objectName: "panSchedule" + field.param + "Dec"
                    anchors.verticalCenter: parent.verticalCenter
                    paletteTokens: panel.tokens
                    text: "−"
                    size: 12
                    inset: 8
                    soft: true
                    Accessible.name: field.caption + " 减小"
                    enabled: panel.editable && Number(panel.p[field.param]) > field.low
                    onClicked: panel.nudge(field.param, -field.step, field.low, field.high)
                }
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 68
                    height: 30
                    radius: 8
                    color: tokens.stageBg2
                    border.width: 1
                    border.color: input.activeFocus ? tokens.focusRing : tokens.borderHairline
                    TextInput {
                        id: input
                        objectName: "panSchedule" + field.param + "Input"
                        anchors.fill: parent
                        horizontalAlignment: TextInput.AlignHCenter
                        verticalAlignment: TextInput.AlignVCenter
                        color: tokens.textPrimary
                        font.family: tokens.fontFamily
                        font.pixelSize: 12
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
                }
                LinkButton {
                    objectName: "panSchedule" + field.param + "Inc"
                    anchors.verticalCenter: parent.verticalCenter
                    paletteTokens: panel.tokens
                    text: "+"
                    size: 12
                    inset: 8
                    soft: true
                    Accessible.name: field.caption + " 增大"
                    enabled: panel.editable && Number(panel.p[field.param]) < field.high
                    onClicked: panel.nudge(field.param, field.step, field.low, field.high)
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: field.suffix
                    color: tokens.textMuted
                    font.family: tokens.fontFamily
                    font.pixelSize: 11
                }
            }

            Field { caption: "引擎并发"; param: "engineMaxConcurrent"; low: 1; high: 20; step: 1; suffix: "项" }
            Field { caption: "引擎限速"; param: "engineSpeedLimitKB"; low: 0; high: 1048576; step: 256; suffix: "KB/s" }
            Field { caption: "自动重试"; param: "engineMaxAutoRetries"; low: 0; high: 20; step: 1; suffix: "次" }
        }
    }
}
