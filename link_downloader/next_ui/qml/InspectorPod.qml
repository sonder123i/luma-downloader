import QtQuick

Item {
    id: podRoot
    objectName: "inspectorPod"

    required property var tokens
    required property var stage
    property Item backdropSource: null

    readonly property bool isOpen: stage.inspectorOpen
    readonly property bool canSingleCustomOutput: !stage.selectedEntry
        || Number(stage.selectedEntry.selectedCount === undefined ? 1 : (stage.selectedEntry.selectedCount || 0)) <= 1
    property bool advancedOpen: false
    onIsOpenChanged: if (isOpen) Qt.callLater(function() {
        if (podRoot.isOpen) podClose.forceActiveFocus(Qt.TabFocusReason)
    })
    readonly property var p: stage.params
    readonly property var opts: stage.paramOptions
    readonly property var clipResult: p.outputMode === "clip" ? (stage.clipFeedback || {}) : ({})

    component TimeField: Column {
        required property string field
        required property string caption
        required property string hint
        spacing: 5
        Text {
            text: parent.caption
            color: tokens.textSecondary
            font.family: tokens.fontFamily
            font.pixelSize: tokens.typeMicro
        }
        Rectangle {
            width: parent.width
            height: Math.max(38, input.implicitHeight + 16)
            radius: 12
            color: tokens.stageBg2
            border.color: input.activeFocus ? tokens.focusRing : tokens.borderHairline
            TextInput {
                id: input
                objectName: parent.parent.field
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                verticalAlignment: TextInput.AlignVCenter
                clip: true
                color: tokens.textPrimary
                font.family: tokens.fontFamily
                font.pixelSize: tokens.typeMeta
                font.features: ({ "tnum": 1 })
                maximumLength: 16
                selectByMouse: true
                activeFocusOnTab: true
                Accessible.name: parent.parent.caption
                text: p[parent.parent.field] || ""
                onTextEdited: {
                    let change = {}
                    change[parent.parent.field] = text
                    stage.updateParams(change)
                }
                onAccepted: nextItemInFocusChain().forceActiveFocus()
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: !input.text.length && !input.activeFocus
                    text: input.parent.parent.hint
                    font: input.font
                    color: tokens.textSecondary
                }
            }
        }
    }

    // Slide progress: 0 = fully open on screen, 1 = parked off the right edge.
    // Only this progress animates, so startup layout and window resizes never
    // replay the spring and can never flash the closed pod into view.
    property real slide: isOpen ? 0 : 1
    Behavior on slide {
        enabled: !tokens.isSafe
        SpringAnimation { spring: 4.5; damping: 0.78 }
    }

    visible: isOpen || podSurface.x < podTrack.width + 16
    clip: true
    anchors.fill: parent

    // Background dim scrim behind slide-out pod
    Rectangle {
        anchors.fill: parent
        color: tokens.scrim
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
        // Clamp the slide-out pod to the window so the footer actions stay fully
        // inside the viewport at the 940px minimum width (and 1200px wide).
        width: Math.min(400, Math.max(Math.min(348, podRoot.width - 32), podRoot.width * 0.34))

        GlassSurface {
            id: podSurface
            objectName: "inspectorSurface"
            width: parent.width
            height: parent.height
            x: podRoot.slide * (parent.width + 28)
            tokens: podRoot.tokens
            backdropSource: podRoot.backdropSource
            panelRadius: tokens.radiusGlass
            allowBlur: !tokens.isBalanced && !tokens.isSafe
            denseFrost: true
            enableShadow: true

            // Header bar (clean, restrained — matches Settings and Library)
            Item {
                id: podHeader
                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                height: Math.max(56, podTitle.implicitHeight + 24)

                Text {
                    id: podTitle
                    anchors.left: parent.left; anchors.leftMargin: 20
                    anchors.right: podClose.left; anchors.rightMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                    text: "下载选项"
                    color: tokens.textPrimary; font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeTitle; font.weight: Font.Bold
                    elide: Text.ElideRight
                }
                LinkButton {
                    id: podClose
                    objectName: "inspectorClose"
                    anchors.right: parent.right; anchors.rightMargin: 14
                    anchors.verticalCenter: parent.verticalCenter
                    paletteTokens: podRoot.tokens
                    soft: true; size: 13; inset: 12; height: 34
                    text: "关闭"
                    onClicked: stage.setInspectorOpen(false)
                }
                Rectangle {
                    anchors.bottom: parent.bottom; anchors.left: parent.left; anchors.right: parent.right
                    height: 1; color: tokens.borderHairline
                }
            }

            // Scrollable Parameter Body (strictly bounded above Pinned Footer!)
            Flickable {
                id: podFlick
                anchors.top: podHeader.bottom
                anchors.topMargin: 8
                // Flush to the footer divider: the viewport ends exactly where the
                // pinned footer begins, and contentHeight carries its own bottom
                // padding so the last row keeps breathing room when scrolled to end.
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

                    // 0. Quick Download Presets (Phase 4)
                    Column {
                        width: parent.width; spacing: 8
                        visible: Boolean(stage && stage.downloadPresets && stage.downloadPresets.length)
                        Text {
                            text: "常用方案"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Flow {
                            width: parent.width; spacing: 6
                            Repeater {
                                model: (stage && stage.downloadPresets) ? stage.downloadPresets : []
                                delegate: Rectangle {
                                    required property var modelData
                                    objectName: "downloadPreset_" + modelData.key
                                    readonly property bool sel: stage.activeDownloadPreset === modelData.key
                                    width: presetTxt.implicitWidth + 22; height: 32; radius: tokens.radiusControl
                                    color: sel ? tokens.focusRing : tokens.softFill
                                    border.width: tokens.isContrast ? 1 : 0; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Behavior on color { enabled: !tokens.isSafe; ColorAnimation { duration: 120 } }
                                    Text {
                                        id: presetTxt; anchors.centerIn: parent; text: modelData.label
                                        color: sel ? tokens.actionText : tokens.textSecondary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                        font.weight: sel ? Font.DemiBold : Font.Normal
                                    }
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.applyDownloadPreset(modelData.key)
                                    }
                                }
                            }
                        }
                    }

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
                                    objectName: "outputMode_" + modelData.key
                                    readonly property bool sel: p.outputMode === modelData.key
                                    readonly property bool en: Boolean(modelData.enabled)
                                    width: omTxt.width + 22; height: 32; radius: tokens.radiusControl
                                    color: sel ? tokens.focusRing : tokens.softFill
                                    border.width: tokens.isContrast ? 1 : 0; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    opacity: en ? 1.0 : 0.42
                                    Behavior on color { enabled: !tokens.isSafe; ColorAnimation { duration: 120 } }
                                    Text {
                                        id: omTxt; anchors.centerIn: parent; text: modelData.label
                                        color: sel ? tokens.actionText : tokens.textSecondary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                        font.weight: sel ? Font.DemiBold : Font.Normal
                                    }
                                    MouseArea {
                                        anchors.fill: parent; enabled: en
                                        cursorShape: en ? Qt.PointingHandCursor : Qt.ForbiddenCursor
                                        onClicked: stage.updateParams({ "outputMode": modelData.key })
                                    }
                                }
                            }
                        }

                        Column {
                            visible: p.outputMode === "clip"
                            width: parent.width
                            spacing: 8
                            Row {
                                width: parent.width
                                spacing: 10
                                TimeField {
                                    width: (parent.width - 10) / 2
                                    field: "clipStart"; caption: "开始时间"; hint: "00:00:00"
                                }
                                TimeField {
                                    width: (parent.width - 10) / 2
                                    field: "clipEnd"; caption: "结束时间"; hint: "00:00:30"
                                }
                            }
                            Text {
                                width: parent.width
                                text: "输入秒数或 时:分:秒  ·  全长 " + Number((opts.durationMs || 0) / 1000) + " 秒"
                                color: tokens.textSecondary
                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                wrapMode: Text.Wrap
                            }
                            Text {
                                width: parent.width
                                text: clipResult.message || ""
                                color: clipResult.valid ? tokens.textPrimary :
                                       p.clipStart && p.clipEnd ? tokens.stateError : tokens.textSecondary
                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                wrapMode: Text.Wrap
                            }
                        }
                        Column {
                            width: parent.width; spacing: 6
                            visible: p.outputMode === "subtitle"
                            Text {
                                text: "选择字幕语言"
                                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                            }
                            Flow {
                                width: parent.width; spacing: 6
                                Repeater {
                                    model: p.outputMode === "subtitle" ? opts.subtitleTracks || [] : []
                                    delegate: LinkButton {
                                        required property var modelData
                                        objectName: "track_" + modelData.value
                                        paletteTokens: podRoot.tokens
                                        text: modelData.label
                                        primary: p.subtitleTrack === modelData.value
                                        soft: !primary
                                        onClicked: stage.updateParams({"subtitleTrack": modelData.value})
                                    }
                                }
                            }
                        }
                        // Live capture finite duration presets (valid: 60..21600s, multiples of 60)
                        Column {
                            visible: p.outputMode === "live"
                            width: parent.width; spacing: 6
                            Text {
                                text: "直播定时录制时长（整分钟）"
                                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                            Flow {
                                width: parent.width; spacing: 6
                                Repeater {
                                    model: [
                                        { sec: 60, lbl: "1 分钟" },
                                        { sec: 300, lbl: "5 分钟" },
                                        { sec: 600, lbl: "10 分钟" },
                                        { sec: 1800, lbl: "30 分钟" },
                                        { sec: 3600, lbl: "60 分钟" }
                                    ]
                                    delegate: Rectangle {
                                        required property var modelData
                                        readonly property bool sel: Number(p.liveSeconds) === modelData.sec
                                        width: lvTxt.width + 16; height: 28; radius: 14
                                        color: sel ? tokens.focusRing : tokens.stageBg2
                                        border.width: 1; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                        Text {
                                            id: lvTxt; anchors.centerIn: parent; text: modelData.lbl
                                            color: sel ? tokens.actionText : tokens.textPrimary
                                            font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.DemiBold
                                            font.features: ({ "tnum": 1 })
                                        }
                                        MouseArea {
                                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                            onClicked: stage.updateParams({ "liveSeconds": modelData.sec })
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // Progressive disclosure for save folder (always visible everyday item)
                    Column {
                        width: parent.width; spacing: 8
                        Text {
                            text: "保存位置"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Rectangle {
                            width: parent.width; height: 40; radius: tokens.radiusControl
                            color: tokens.field; border.width: 1; border.color: tokens.borderHairline
                            Text {
                                anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                                verticalAlignment: Text.AlignVCenter; elide: Text.ElideMiddle
                                text: p.saveDirectory
                                color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: stage.chooseDirectory("video")
                            }
                        }
                    }

                    // Collapsible Advanced Options (keeps drawer calm by default)
                    Rectangle {
                        width: parent.width; height: 44; radius: tokens.radiusContent
                        color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                        Row {
                            anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14; spacing: 8
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: "高级选项"
                                color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                            }
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                width: Math.max(0, parent.width - 104)
                                elide: Text.ElideRight
                                text: (p.conflict === "skip" ? "跳过已下" : "自动重命名") + " · " + (p.localConcurrency || 2) + " 并发" + (p.localSpeedLimitKiB ? (" · 限速 " + (p.localSpeedLimitKiB / 1024) + " MB/s") : "")
                                color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: podRoot.advancedOpen ? "收起" : "展开"
                                color: tokens.focusRing; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.DemiBold
                            }
                        }
                        MouseArea {
                            objectName: "inspectorAdvancedToggle"
                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                            onClicked: podRoot.advancedOpen = !podRoot.advancedOpen
                        }
                    }

                    // 2. Codec & Strategy Policy (inside Advanced)
                    Column {
                        visible: podRoot.advancedOpen && p.outputMode === "video"
                        width: parent.width; spacing: 8
                        Text {
                            text: "视频编码与画质策略"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Flow {
                            width: parent.width; spacing: 6
                            Repeater {
                                model: opts.codecs || []
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: p.videoCodec === modelData.value
                                    width: cdTxt.width + 20; height: 30; radius: tokens.radiusControl
                                    color: sel ? tokens.focusRing : tokens.softFill
                                    border.width: tokens.isContrast ? 1 : 0; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Text {
                                        id: cdTxt; anchors.centerIn: parent; text: modelData.label
                                        color: sel ? tokens.actionText : tokens.textSecondary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                        font.weight: sel ? Font.DemiBold : Font.Normal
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
                                    width: polTxt.width + 20; height: 30; radius: tokens.radiusControl
                                    color: sel ? tokens.focusRing : tokens.softFill
                                    border.width: tokens.isContrast ? 1 : 0; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Text {
                                        id: polTxt; anchors.centerIn: parent; text: modelData.label
                                        color: sel ? tokens.actionText : tokens.textSecondary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                        font.weight: sel ? Font.DemiBold : Font.Normal
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.updateParams({ "policy": modelData.value })
                                    }
                                }
                            }
                        }
                    }

                    // 3. Naming Template & Conflict Policy (inside Advanced)
                    Column {
                        visible: podRoot.advancedOpen && p.outputMode === "video"
                        width: parent.width; spacing: 8
                        Text {
                            text: "文件命名与重名处理"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Flow {
                            width: parent.width; spacing: 6
                            Repeater {
                                model: [
                                    { value: "", label: "默认命名" },
                                    { value: "{title}", label: "仅标题" },
                                    { value: "{author} - {title}", label: "作者 - 标题" },
                                    { value: "{collection} - {index} - {title}", label: "合集 - 序号" }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: p.namingTemplate === modelData.value
                                    width: ntTxt.width + 20; height: 30; radius: tokens.radiusControl
                                    color: sel ? tokens.focusRing : tokens.softFill
                                    border.width: tokens.isContrast ? 1 : 0; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Text {
                                        id: ntTxt; anchors.centerIn: parent; text: modelData.label
                                        color: sel ? tokens.actionText : tokens.textSecondary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                        font.weight: sel ? Font.DemiBold : Font.Normal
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
                                    { value: "skip", label: "跳过已有成品" }
                                ]
                                delegate: Rectangle {
                                    required property var modelData
                                    readonly property bool sel: p.conflict === modelData.value
                                    width: (parent.width - 8) / 2; height: 32; radius: tokens.radiusControl
                                    color: sel ? tokens.focusRing : tokens.softFill
                                    border.width: tokens.isContrast ? 1 : 0; border.color: sel ? tokens.focusRing : tokens.borderHairline
                                    Text {
                                        anchors.centerIn: parent; text: modelData.label
                                        color: sel ? tokens.actionText : tokens.textSecondary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                        font.weight: sel ? Font.DemiBold : Font.Normal
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        onClicked: stage.updateParams({ "conflict": modelData.value })
                                    }
                                }
                            }
                        }
                    }

                    AttachmentOptions {
                        id: attachmentOptions
                        width: parent.width
                        visible: podRoot.advancedOpen
                        tokens: podRoot.tokens
                        stage: podRoot.stage
                    }

                    Column {
                        width: parent.width; spacing: 14
                        visible: podRoot.advancedOpen
                        Text {
                            text: "传输与限速"
                            color: tokens.textSecondary; font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        component Choices: Column {
                            id: choices
                            required property string caption
                            required property string param
                            property bool rate: false
                            width: parent.width; spacing: 6
                            Text {
                                text: choices.caption + (choices.rate ? " · MB/s" : "")
                                color: tokens.textMuted; font.family: tokens.fontFamily
                                font.pixelSize: tokens.typeMicro
                            }
                            Flow {
                                width: parent.width; spacing: 6
                                Repeater {
                                    model: choices.rate ? [0, 512, 1024, 2048, 4096, 8192, 16384]
                                         : (choices.param === "videoConnections" || choices.param === "webConnections" ? [1, 2, 3, 4, 6, 8] : [1, 2, 3, 4])
                                    LinkButton {
                                        required property int modelData
                                        objectName: "transport-" + choices.param + "-" + modelData
                                        text: choices.rate ? (modelData ? String(modelData / 1024) : "不限") : String(modelData)
                                        Accessible.name: choices.caption + " " + text
                                        paletteTokens: podRoot.tokens
                                        selected: Number(podRoot.p[choices.param]) === modelData
                                        primary: selected
                                        soft: !selected
                                        size: 13; inset: choices.rate ? 9 : 16
                                        width: Math.max(36, implicitWidth)
                                        height: 32
                                        enabled: choices.param !== "webConnections" || !podRoot.p.webSpeedLimitKiB
                                        onClicked: {
                                            let patch = {}
                                            patch[choices.param] = modelData
                                            podRoot.stage.updateParams(patch)
                                        }
                                    }
                                }
                            }
                        }
                        Choices { caption: "同时下载任务数"; param: "localConcurrency" }
                        Choices { caption: "总下载限速"; param: "localSpeedLimitKiB"; rate: true }
                        Choices { caption: "视频分段连接数"; param: "videoConnections" }
                        Choices { caption: "直链连接数"; param: "webConnections" }
                        Choices { caption: "单条直链限速"; param: "webSpeedLimitKiB"; rate: true }
                        Text {
                            width: parent.width; wrapMode: Text.Wrap
                            text: "连接数用于新任务，原生 HLS/DASH 最多 4 路。普通视频、直链、原生音频与图集共享总限速。直播、外部剪辑及网盘独立运行。"
                                  + (p.webSpeedLimitKiB ? " 已启用单条直链限速，自动改为单连接。" : "")
                            color: tokens.textMuted; font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMicro; lineHeight: 1.3
                        }
                    }

                    // 5. Read-only Proxy Mode (inside Advanced)
                    Rectangle {
                        visible: podRoot.advancedOpen
                        width: parent.width; height: 36; radius: tokens.radiusControl
                        color: tokens.field; border.width: 1; border.color: tokens.borderHairline
                        Text {
                            anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                            verticalAlignment: Text.AlignVCenter
                            text: "网络代理：跟随 Windows 系统设置"
                            color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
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
                // Fit the real content height: a pinned footer with a fixed 62/86px
                // height overlapped the scrolled body once "large text" inflated
                // the button label and the validation hint.
                readonly property real btnHeight: Math.max(36, Math.max(footerResetTxt.implicitHeight, footerDoneTxt.implicitHeight) + 14)
                readonly property real confirmBtnHeight: (stage.activeRoute === "entry" && stage.selectedEntryKey.length > 0) ? 34 : 0
                readonly property real hintHeight: stage.paramsError.length > 0 ? footerErrorTxt.implicitHeight + 2 : 0
                height: 12 + (confirmBtnHeight > 0 ? confirmBtnHeight + 8 : 0) + hintHeight + (hintHeight > 0 ? 6 : 0) + btnHeight + 10

                Rectangle {
                    anchors.fill: parent
                    anchors.margins: 1
                    radius: tokens.radiusGlass - 1
                    color: tokens.matteBottom
                }
                Rectangle {
                    anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                    height: 20
                    color: tokens.matteBottom
                }
                Rectangle {
                    anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                    height: 1; color: tokens.borderHairline
                }

                Column {
                    anchors.left: parent.left; anchors.right: parent.right
                    anchors.top: parent.top; anchors.topMargin: 12
                    anchors.leftMargin: 12; anchors.rightMargin: 12
                    spacing: 6

                    LinkButton {
                        id: customOutputBtn
                        objectName: "openOutputConfirm"
                        visible: stage.activeRoute === "entry" && stage.selectedEntryKey.length > 0
                        enabled: podRoot.canSingleCustomOutput
                        width: parent.width
                        height: 34
                        paletteTokens: podRoot.tokens
                        soft: true
                        text: podRoot.canSingleCustomOutput ? "自定义输出预览…" : "自定义输出仅支持单集（请只勾选 1 项）"
                        onClicked: {
                            if (podRoot.canSingleCustomOutput) stage.openOutputConfirmation(stage.selectedEntryKey)
                        }
                    }

                    Text {
                        id: footerErrorTxt
                        visible: stage.paramsError.length > 0
                        width: parent.width
                        text: "参数校验提示：" + stage.paramsError
                        color: tokens.stateError
                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.Bold
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                    }

                    Row {
                        width: parent.width; spacing: 10
                        height: podFooter.btnHeight
                        Rectangle {
                            width: (parent.width - 10) / 2; height: parent.height; radius: height / 2
                            color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                            Text {
                                id: footerResetTxt
                                anchors.centerIn: parent; text: "重置默认"
                                color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: stage.resetParams()
                            }
                        }
                        Rectangle {
                            width: (parent.width - 10) / 2; height: parent.height; radius: height / 2
                            color: tokens.focusRing
                            objectName: "outputDone"
                            enabled: p.outputMode !== "clip" || Boolean(clipResult.valid)
                            opacity: enabled ? 1 : 0.4
                            Text {
                                id: footerDoneTxt
                                anchors.centerIn: parent; text: "完成配置"
                                color: tokens.actionText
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
