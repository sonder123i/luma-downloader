import QtQuick

Item {
    id: podRoot

    required property var tokens
    required property var stage
    property Item backdropSource: null

    readonly property bool isOpen: stage.inspectorOpen
    readonly property var p: stage.params
    readonly property var opts: stage.paramOptions

    visible: isOpen || podSurface.x < width + 8
    anchors.fill: parent

    // Background dim scrim behind slide-out pod
    Rectangle {
        anchors.fill: parent
        color: tokens.isDay ? "#660B1020" : "#99050812"
        opacity: isOpen ? 1.0 : 0.0
        Behavior on opacity { NumberAnimation { duration: tokens.animMsFast } }
        MouseArea {
            anchors.fill: parent
            enabled: isOpen
            onClicked: stage.setInspectorOpen(false)
        }
    }

    // Slide-out Optical Pod Container anchored right below topHeader (keeps route pills & island unobstructed!)
    Item {
        id: podTrack
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.right: parent.right
        anchors.topMargin: 68
        anchors.bottomMargin: 16
        anchors.rightMargin: 16
        width: Math.min(400, Math.max(348, podRoot.width * 0.34))

        GlassSurface {
            id: podSurface
            width: parent.width
            height: parent.height
            x: isOpen ? 0 : (parent.width + 28)
            tokens: podRoot.tokens
            backdropSource: podRoot.backdropSource
            panelRadius: tokens.radiusGlass
            allowBlur: !tokens.isBalanced && !tokens.isSafe
            enableShadow: true

            Behavior on x {
                enabled: !tokens.isSafe
                SpringAnimation { spring: 3.4; damping: 0.44 }
            }

            // Header bar with magnetic drag handle
            Item {
                id: podHeader
                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                height: 54

                Row {
                    anchors.fill: parent; anchors.leftMargin: 18; anchors.rightMargin: 14
                    spacing: 10

                    Rectangle {
                        anchors.verticalCenter: parent.verticalCenter
                        width: 5; height: 22; radius: 2.5
                        color: tokens.focusRing
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - 90
                        text: "参数舱 · 实时生效"
                        color: tokens.textPrimary; font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeTitle; font.weight: Font.Bold
                    }
                    Rectangle {
                        anchors.verticalCenter: parent.verticalCenter
                        width: 62; height: 32; radius: 16
                        color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                        Text {
                            anchors.centerIn: parent; text: "关闭"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                        }
                        MouseArea {
                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                            onClicked: stage.setInspectorOpen(false)
                        }
                    }
                }
            }

            // Scrollable Parameter Body (strictly bounded above Pinned Footer!)
            Flickable {
                id: podFlick
                anchors.top: podHeader.bottom
                anchors.bottom: podFooter.top
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.leftMargin: 16
                anchors.rightMargin: 16
                contentWidth: width
                contentHeight: formCol.implicitHeight + 16
                clip: true

                Column {
                    id: formCol
                    width: podFlick.width
                    spacing: 16

                    // 1. Output Modes
                    Column {
                        width: parent.width; spacing: 8
                        Text {
                            text: "输出模式"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Flow {
                            width: parent.width; spacing: 6
                            Repeater {
                                model: opts.outputModes || []
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: p.outputMode === modelData.key
                                    readonly property bool en: Boolean(modelData.enabled)
                                    width: omTxt.width + 20; height: 32; radius: 16
                                    color: sel ? tokens.focusRing : tokens.stageBg2
                                    border.width: 1; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    opacity: en ? 1.0 : 0.45
                                    Text {
                                        id: omTxt; anchors.centerIn: parent; text: modelData.label
                                        color: sel ? (tokens.isDay ? "#FFFFFF" : "#07101F") : tokens.textPrimary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.DemiBold
                                    }
                                    MouseArea {
                                        anchors.fill: parent; enabled: en
                                        cursorShape: en ? Qt.PointingHandCursor : Qt.ForbiddenCursor
                                        onClicked: stage.updateParams({ "outputMode": modelData.key })
                                    }
                                }
                            }
                        }
                    }

                    // 2. Codec & Strategy Policy
                    Column {
                        width: parent.width; spacing: 8
                        Text {
                            text: "视频编码与源策略"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Flow {
                            width: parent.width; spacing: 6
                            Repeater {
                                model: opts.codecs || []
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: p.videoCodec === modelData.value
                                    width: cdTxt.width + 18; height: 30; radius: 15
                                    color: sel ? Qt.rgba(tokens.focusRing.r, tokens.focusRing.g, tokens.focusRing.b, 0.24) : tokens.stageBg2
                                    border.width: 1; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Text {
                                        id: cdTxt; anchors.centerIn: parent; text: modelData.label
                                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.updateParams({ "videoCodec": modelData.value })
                                    }
                                }
                            }
                        }
                        Flow {
                            width: parent.width; spacing: 6
                            Repeater {
                                model: opts.policies || []
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: p.policy === modelData.value
                                    width: polTxt.width + 18; height: 30; radius: 15
                                    color: sel ? Qt.rgba(tokens.focusRing.r, tokens.focusRing.g, tokens.focusRing.b, 0.24) : tokens.stageBg2
                                    border.width: 1; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Text {
                                        id: polTxt; anchors.centerIn: parent; text: modelData.label
                                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.updateParams({ "policy": modelData.value })
                                    }
                                }
                            }
                        }
                    }

                    // 3. Naming Template & Conflict Policy
                    Column {
                        width: parent.width; spacing: 8
                        Text {
                            text: "命名模板与重名处理"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Flow {
                            width: parent.width; spacing: 6
                            Repeater {
                                model: [
                                    { value: "", label: "默认命名" },
                                    { value: "{title}", label: "{title}" },
                                    { value: "{author} - {title}", label: "作者 - 标题" },
                                    { value: "{collection} - {index} - {title}", label: "合集 - 序号" }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: p.namingTemplate === modelData.value
                                    width: ntTxt.width + 18; height: 30; radius: 15
                                    color: sel ? Qt.rgba(tokens.focusRing.r, tokens.focusRing.g, tokens.focusRing.b, 0.24) : tokens.stageBg2
                                    border.width: 1; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Text {
                                        id: ntTxt; anchors.centerIn: parent; text: modelData.label
                                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.updateParams({ "namingTemplate": modelData.value })
                                    }
                                }
                            }
                        }
                        Row {
                            width: parent.width; spacing: 8
                            Repeater {
                                model: [
                                    { value: "rename", label: "重名自动重命名" },
                                    { value: "skip", label: "重名跳过" }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: p.conflict === modelData.value
                                    width: (parent.width - 8) / 2; height: 32; radius: tokens.radiusControl
                                    color: sel ? Qt.rgba(tokens.focusRing.r, tokens.focusRing.g, tokens.focusRing.b, 0.22) : tokens.stageBg2
                                    border.width: 1; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Text {
                                        anchors.centerIn: parent; text: modelData.label
                                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.updateParams({ "conflict": modelData.value })
                                    }
                                }
                            }
                        }
                    }

                    // 4. Tactile Steppers (ZERO QSpinBox! Hit targets strictly >= 32x32!)
                    Column {
                        width: parent.width; spacing: 10
                        Text {
                            text: "并发与直链限速（步进器）"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }

                        // Local Concurrency (1..2)
                        Rectangle {
                            width: parent.width; height: 48; radius: tokens.radiusControl
                            color: tokens.stageBg2; border.width: 1; border.color: tokens.borderHairline
                            Row {
                                anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 8; spacing: 8
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width - 124
                                    text: "本地视频并发 (1–2)"
                                    color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                }
                                Rectangle {
                                    anchors.verticalCenter: parent.verticalCenter; width: 32; height: 32; radius: 16
                                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                                    Text { anchors.centerIn: parent; text: "−"; color: tokens.textPrimary; font.pixelSize: 15 }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.updateParams({ "localConcurrency": Math.max(1, Number(p.localConcurrency) - 1) })
                                    }
                                }
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter; width: 28; horizontalAlignment: Text.AlignHCenter
                                    text: String(p.localConcurrency)
                                    color: tokens.focusRing; font.family: tokens.fontFamily; font.pixelSize: tokens.typeBody; font.weight: Font.Bold
                                    font.features: ({ "tnum": 1 })
                                }
                                Rectangle {
                                    anchors.verticalCenter: parent.verticalCenter; width: 32; height: 32; radius: 16
                                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                                    Text { anchors.centerIn: parent; text: "+"; color: tokens.textPrimary; font.pixelSize: 15 }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.updateParams({ "localConcurrency": Math.min(2, Number(p.localConcurrency) + 1) })
                                    }
                                }
                            }
                        }

                        // Direct Link Speed Limit + Auto-Locked Connections (1..4)
                        Rectangle {
                            width: parent.width; height: 48; radius: tokens.radiusControl
                            color: tokens.stageBg2; border.width: 1; border.color: tokens.borderHairline
                            opacity: Number(p.webSpeedLimitKiB) > 0 ? 0.65 : 1.0
                            Row {
                                anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 8; spacing: 8
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width - 124
                                    text: Number(p.webSpeedLimitKiB) > 0 ? "直链连接 (限速强制 1)" : "直链连接数 (1–4)"
                                    color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                }
                                Rectangle {
                                    anchors.verticalCenter: parent.verticalCenter; width: 32; height: 32; radius: 16
                                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                                    Text { anchors.centerIn: parent; text: "−"; color: tokens.textPrimary; font.pixelSize: 15 }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.updateParams({ "webConnections": Math.max(1, Number(p.webConnections) - 1) })
                                    }
                                }
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter; width: 28; horizontalAlignment: Text.AlignHCenter
                                    text: String(p.webConnections)
                                    color: tokens.focusRing; font.family: tokens.fontFamily; font.pixelSize: tokens.typeBody; font.weight: Font.Bold
                                    font.features: ({ "tnum": 1 })
                                }
                                Rectangle {
                                    anchors.verticalCenter: parent.verticalCenter; width: 32; height: 32; radius: 16
                                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                                    Text { anchors.centerIn: parent; text: "+"; color: tokens.textPrimary; font.pixelSize: 15 }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.updateParams({ "webConnections": Math.min(4, Number(p.webConnections) + 1) })
                                    }
                                }
                            }
                        }

                        // Speed Limit Quick Step Pills
                        Flow {
                            width: parent.width; spacing: 6
                            Repeater {
                                model: [
                                    { v: 0, l: "不限速" },
                                    { v: 1024, l: "限速 1 MiB/s" },
                                    { v: 4096, l: "限速 4 MiB/s" }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: Number(p.webSpeedLimitKiB) === modelData.v
                                    width: spLbl.width + 16; height: 32; radius: 16
                                    color: sel ? tokens.focusRing : tokens.stageBg2
                                    border.width: 1; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Text {
                                        id: spLbl; anchors.centerIn: parent; text: modelData.l
                                        color: sel ? (tokens.isDay ? "#FFFFFF" : "#07101F") : tokens.textPrimary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                        font.features: ({ "tnum": 1 })
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.updateParams({ "webSpeedLimitKiB": modelData.v })
                                    }
                                }
                            }
                        }
                    }

                    // 5. Directory & Read-only Proxy Mode
                    Column {
                        width: parent.width; spacing: 8
                        Text {
                            text: "目录与网络代理"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Rectangle {
                            width: parent.width; height: 38; radius: tokens.radiusControl
                            color: tokens.stageBg2; border.width: 1; border.color: tokens.borderHairline
                            Text {
                                anchors.fill: parent; anchors.margins: 10
                                verticalAlignment: Text.AlignVCenter; elide: Text.ElideMiddle
                                text: "保存路径：" + p.saveDirectory
                                color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: stage.chooseDirectory("video")
                            }
                        }
                        Rectangle {
                            width: parent.width; height: 34; radius: tokens.radiusControl
                            color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                            Text {
                                anchors.fill: parent; anchors.margins: 8
                                verticalAlignment: Text.AlignVCenter
                                text: "代理通道：跟随系统代理（当前契约只读锁定）"
                                color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                        }
                    }
                }
            }

            // Pinned Non-Scrollable Footer (Clipped flat divider at top, rounded bottom edge!)
            Item {
                id: podFooter
                anchors.bottom: parent.bottom
                anchors.left: parent.left
                anchors.right: parent.right
                height: stage.paramsError.length > 0 ? 86 : 62

                Rectangle {
                    anchors.fill: parent
                    anchors.margins: 1
                    radius: tokens.radiusGlass - 1
                    color: tokens.isContrast ? "#0A0A0A" : (tokens.isDay ? "#F8FAFE" : "#F20E1424")
                }
                Rectangle {
                    anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                    height: 20
                    color: tokens.isContrast ? "#0A0A0A" : (tokens.isDay ? "#F8FAFE" : "#F20E1424")
                }
                Rectangle {
                    anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                    height: 1; color: tokens.borderHairline
                }

                Column {
                    anchors.fill: parent; anchors.margins: 10; spacing: 6

                    Text {
                        visible: stage.paramsError.length > 0
                        width: parent.width
                        text: "参数校验提示：" + stage.paramsError
                        color: tokens.stateError
                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.Bold
                        elide: Text.ElideRight
                    }

                    Row {
                        width: parent.width; spacing: 10
                        Rectangle {
                            width: (parent.width - 10) / 2; height: 36; radius: 18
                            color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                            Text {
                                anchors.centerIn: parent; text: "重置默认"
                                color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: stage.resetParams()
                            }
                        }
                        Rectangle {
                            width: (parent.width - 10) / 2; height: 36; radius: 18
                            color: tokens.focusRing
                            Text {
                                anchors.centerIn: parent; text: "完成配置"
                                color: tokens.isDay ? "#FFFFFF" : "#07101F"
                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.Bold
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: stage.setInspectorOpen(false)
                            }
                        }
                    }
                }
            }
        }
    }
}
