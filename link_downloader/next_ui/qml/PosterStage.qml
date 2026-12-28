import QtQuick
import QtQuick.Templates as T

Item {
    id: posterRoot

    required property var tokens
    required property var stage
    property bool editing: false
    property real reservedHeight: 0

    readonly property var parsedModel: stage.parsedEntriesModel
    readonly property var currentEntry: parsedModel.activeEntry || ({})
    readonly property int entryCount: parsedModel.count

    readonly property bool single: entryCount === 1
    property int _prevEntryCount: 0
    signal pasteRequested()

    onEntryCountChanged: {
        const entering = _prevEntryCount === 0 && entryCount > 0
        _prevEntryCount = entryCount
        if (entering) {
            enterAnim.stop()
            if (tokens.isSafe) {
                resultsLift.y = 0
                resultsStage.scale = 1.0
                resultsStage.opacity = 1.0
            } else {
                resultsLift.y = 26
                resultsStage.scale = 0.968
                resultsStage.opacity = 0.0
                enterAnim.start()
            }
        }
    }

    ParallelAnimation {
        id: enterAnim
        objectName: "parseEnterAnim"
        SequentialAnimation {
            PauseAnimation { duration: 75 }
            ParallelAnimation {
                NumberAnimation { target: resultsLift; property: "y"; from: 26; to: 0; duration: 430; easing.type: Easing.OutCubic }
                NumberAnimation { target: resultsStage; property: "scale"; from: 0.968; to: 1.0; duration: 430; easing.type: Easing.OutCubic }
                NumberAnimation { target: resultsStage; property: "opacity"; from: 0.0; to: 1.0; duration: 300; easing.type: Easing.OutCubic }
            }
        }
    }

    Column {
        id: welcomeActions
        anchors.horizontalCenter: parent.horizontalCenter
        width: parent.width
        visible: posterRoot.entryCount === 0 && !stage.commandDockExpanded
        readonly property real room: posterRoot.height - posterRoot.reservedHeight
        spacing: Math.min(22, Math.max(10, (room - shortcuts.height - sources.height - 80) / 3))
        Row {
            id: shortcuts
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 6
            LinkButton {
                paletteTokens: posterRoot.tokens
                objectName: "pasteLink"
                glyph: "paste"
                text: "从剪贴板粘贴"
                onClicked: posterRoot.pasteRequested()
            }
            LinkButton {
                paletteTokens: posterRoot.tokens
                glyph: "file"
                text: "导入文件"
                onClicked: stage.importFromFile()
            }
        }
        ChannelRail {
            id: sources
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(implicitWidth, parent.width - 32)
            tokens: posterRoot.tokens
            visible: welcomeActions.room >= shortcuts.height + height + welcomeActions.spacing
            idle: !posterRoot.editing && !stage.modalOpen && !stage.inspectorOpen && !stage.islandExpanded
            opacity: posterRoot.editing && !activeFocus ? .62 : 1
            Behavior on opacity { NumberAnimation { duration: posterRoot.tokens.animMsEnter } }
        }
        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            visible: stage.historyArchiveModel.visibleCount > 0 && welcomeActions.room >=
                     shortcuts.height + sources.height + 66 + welcomeActions.spacing * 2
            spacing: 12
            Repeater {
                model: stage.historyArchiveModel.recentEntries
                delegate: Rectangle {
                    required property var modelData
                    width: 212; height: 66; radius: tokens.radiusGlass
                    color: recentHover.hovered ? tokens.hoverFill : tokens.cardSurface
                    border.color: tokens.cardBorder
                    HoverHandler { id: recentHover; cursorShape: Qt.PointingHandCursor }
                    Column {
                        anchors.centerIn: parent
                        width: parent.width - 32
                        spacing: 5
                        Text {
                            width: parent.width
                            text: (modelData.sourceLabel || "链接") + "  ·  最近打开"
                            color: tokens.textMuted
                            font.family: tokens.fontFamily; font.pixelSize: 12
                            elide: Text.ElideRight
                        }
                        Text {
                            width: parent.width
                            textFormat: Text.PlainText
                            text: modelData.displayTitle || modelData.statusText || "查看记录"
                            color: tokens.textPrimary
                            font.family: tokens.fontFamily; font.pixelSize: 14
                            elide: Text.ElideRight
                        }
                    }
                    TapHandler { onTapped: stage.historyReopen(modelData.historyId) }
                }
            }
        }
    }

    Item {
        id: resultsStage
        objectName: "resultsStage"
        visible: posterRoot.entryCount > 0
        width: posterRoot.single ? Math.min(950, parent.width - 56) : parent.width
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: posterRoot.reservedHeight
        anchors.top: parent.top
        anchors.topMargin: !posterRoot.single || parent.height < 420 ? 0 : parent.height < 520 ? 10 : posterRoot.currentEntry.episodeGroups ? 12 : Math.min(76, parent.height * 0.10)
        transformOrigin: Item.Top
        transform: Translate { id: resultsLift; y: 0 }

        Row {
            anchors.fill: parent
            spacing: 18

            // Left Fission Cards Rail (with isolated Issue tray)
            Rectangle {
                id: fissionRail
                visible: !posterRoot.single
                width: posterRoot.width < 1060 ? 256 : 292
                height: parent.height
                radius: tokens.radiusPanel
                color: tokens.isContrast ? "#0A0A0A" : Qt.rgba(tokens.stageBg1.r, tokens.stageBg1.g, tokens.stageBg1.b, tokens.isDay ? 0.85 : 0.72)
                border.width: 1
                border.color: tokens.cardBorder
                Rectangle {
                    anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                    anchors.topMargin: 1; anchors.leftMargin: Math.min(parent.radius, 18); anchors.rightMargin: Math.min(parent.radius, 18)
                    height: 1; radius: 0.5; z: 1
                    visible: !tokens.isContrast
                    color: tokens.cardTopRim
                }

                Column {
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 10

                    Row {
                        width: parent.width
                        height: 28
                        Text {
                            width: parent.width - batchAllBtn.width - 8
                            anchors.verticalCenter: parent.verticalCenter
                            text: "链接 " + (parsedModel.count - parsedModel.issueCount) +
                                  (parsedModel.issueCount ? " · 需检查 " + parsedModel.issueCount : "")
                            color: tokens.textSecondary
                            font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMeta
                            font.weight: Font.DemiBold
                            elide: Text.ElideRight
                        }

                        Rectangle {
                            id: batchAllBtn
                            visible: parsedModel.count > 1
                            anchors.verticalCenter: parent.verticalCenter
                            width: batchAllLbl.width + 16; height: 26; radius: 13
                            color: "transparent"
                            border.width: 1; border.color: tokens.borderHairline
                            Text {
                                id: batchAllLbl
                                anchors.centerIn: parent
                                text: "批量入队"
                                color: tokens.textSecondary
                                font.family: tokens.fontFamily
                                font.pixelSize: 10
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: stage.addAllReady()
                            }
                        }
                    }

                    Text {
                        id: duplicateNotice
                        objectName: "duplicateNotice"
                        width: parent.width
                        visible: text.length > 0
                        text: parsedModel.duplicateSummary || ""
                        color: tokens.textSecondary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMeta
                        elide: Text.ElideRight
                    }

                    ListView {
                        id: entriesList
                        width: parent.width
                        height: Math.max(0, parent.height - 38 - (duplicateNotice.visible ? duplicateNotice.height + 10 : 0))
                        clip: true
                        spacing: 8
                        model: parsedModel

                        delegate: Rectangle {
                            id: cardItem
                            required property string entryKey
                            required property int line
                            required property string source
                            required property string sourceLabel
                            required property string displayHost
                            required property string title
                            required property string subtitle
                            required property string status
                            required property string statusText
                            required property string statusLevel
                            required property string issueCode
                            required property string mode
                            required property string cardKind
                            required property string accentRole
                            required property string passwordState
                            required property bool active

                            readonly property bool isIssue: status === "issue"
                            readonly property color accent: isIssue ? tokens.stateError : tokens.sourceColor(accentRole)

                            width: entriesList.width
                            height: cardCol.implicitHeight + 20
                            radius: tokens.radiusContent
                            color: active ? tokens.selection : (hover.hovered ? tokens.hoverFill : "transparent")
                            border.width: tokens.isContrast && active ? 2 : 0
                            border.color: tokens.focusRing
                            HoverHandler { id: hover }

                            Column {
                                id: cardCol
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 10
                                spacing: 5

                                Row {
                                    width: parent.width
                                    spacing: 6

                                    Rectangle {
                                        width: srcTag.width + 12; height: 20; radius: 10
                                        color: Qt.rgba(cardItem.accent.r, cardItem.accent.g, cardItem.accent.b, 0.20)
                                        Text {
                                            id: srcTag
                                            anchors.centerIn: parent
                                            text: isIssue ? "检查第 " + line + " 行" : sourceLabel
                                            color: cardItem.accent
                                            font.family: tokens.fontFamily
                                            font.pixelSize: 10
                                            font.weight: Font.Bold
                                        }
                                    }

                                    Text {
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: parent.width - srcTag.width - 56
                                        text: displayHost
                                        color: tokens.textMuted
                                        font.family: tokens.fontFamily
                                        font.pixelSize: tokens.typeMicro
                                        elide: Text.ElideRight
                                    }

                                    Rectangle {
                                        visible: passwordState === "provided"
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: 38; height: 18; radius: 9
                                        color: Qt.rgba(tokens.stateVerified.r, tokens.stateVerified.g, tokens.stateVerified.b, 0.2)
                                        Text {
                                            anchors.centerIn: parent
                                            text: "口令✓"
                                            color: tokens.stateVerified
                                            font.pixelSize: 9
                                        }
                                    }
                                }

                                Text {
                                    width: parent.width
                                    textFormat: Text.PlainText
                                    text: title.length > 0 ? title : subtitle
                                    color: tokens.textPrimary
                                    font.family: tokens.fontFamily
                                    font.pixelSize: tokens.typeBody
                                    font.weight: Font.DemiBold
                                    maximumLineCount: 2
                                    wrapMode: Text.Wrap
                                    elide: Text.ElideRight
                                }

                                Text {
                                    width: parent.width
                                    text: cardItem.status === "ready" ? (cardItem.mode === "share" ? "可打开网盘" : "可下载") : cardItem.statusText
                                    color: isIssue ? tokens.stateError : tokens.textSecondary
                                    font.family: tokens.fontFamily
                                    font.pixelSize: tokens.typeMicro
                                    maximumLineCount: 2
                                    wrapMode: Text.Wrap
                                    elide: Text.ElideRight
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    stage.activateEntry(entryKey);
                                    stage.setFocusRegion("results");
                                }
                            }
                        }
                    }
                }
            }

            // Right Asymmetric Hero Poster Stage (selected entry driven)
            Item {
                id: heroDetailPane
                width: parent.width - (fissionRail.visible ? fissionRail.width + 18 : 0)
                height: parent.height

                // Hero detail is instantiated only for the selected entry via Loader.
                Loader {
                    id: heroDetailLoader
                    anchors.fill: parent
                    active: parsedModel.count > 0 && posterRoot.currentEntry.entryKey !== undefined
                    sourceComponent: heroDetailComponent
                }

                Component {
                    id: heroDetailComponent

                    Item {
                        id: heroDetailItem
                        property var row: posterRoot.currentEntry
                        readonly property string entryKey: String(row.entryKey || "")
                        readonly property string sourceLabel: String(row.sourceLabel || "")
                        readonly property string displayHost: String(row.displayHost || "")
                        readonly property string title: String(row.title || "")
                        readonly property string subtitle: String(row.subtitle || "")
                        readonly property string status: String(row.status || "")
                        readonly property string statusText: String(row.statusText || "")
                        readonly property string statusLevel: String(row.statusLevel || "")
                        readonly property string mode: String(row.mode || "")
                        readonly property string cardKind: String(row.cardKind || "")
                        readonly property string coverState: String(row.coverState || "empty")
                        readonly property string coverKey: String(row.coverKey || "")
                        readonly property string accentRole: String(row.accentRole || "src-video")
                        readonly property int durationMs: Number(row.durationMs !== undefined && row.durationMs !== null ? row.durationMs : -1)
                        readonly property bool isLive: Boolean(row.isLive)
                        readonly property string platform: String(row.platform || "")
                        readonly property string author: String(row.author || "")
                        readonly property string published: String(row.published || "")
                        readonly property var qualities: row.qualities || []
                        readonly property var audioStreams: row.audioStreams || []
                        readonly property var lockedQualities: row.lockedQualities || []
                        readonly property var currentQuality: qualities.find(q => q.value === Number(stage.params.qualityHeight)) || ({})
                        readonly property bool codecConflict: output === "video" && !otherEpisodes && !row.channelVideo &&
                            !!stage.params.videoCodec && !!currentQuality.codecs && !!currentQuality.codecs.length &&
                            !currentQuality.codecs.includes(stage.params.videoCodec)
                        readonly property bool tuned: !!stage.params.videoCodec || !!stage.params.policy ||
                                                     (stage.params.qualityHeight < 0 && stage.params.heightLimit > 0)
                        readonly property string profile: {
                            const q = currentQuality
                            if (!q || output !== "video" || otherEpisodes || status !== "ready" ||
                                    row.channelVideo || row.isLive || row.publicDouyin ||
                                    row.audioOnly || row.videoAvailable === false) return ""
                            const codec = stage.params.videoCodec
                            const policy = stage.params.policy
                            if (codecConflict) return "这档画质没有所选编码，可恢复默认编码再下载。"
                            if (row.qualityReset && q.value < 0 && !tuned) return statusText
                            if (q.value < 0 && stage.params.heightLimit > 0) return "自动选择不超过 " + stage.params.heightLimit + "p 的片源。"
                            if (!tuned && row.biliPublic) return row.permissionHint || statusText
                            if (policy) return (q.policies || {})[policy + (codec ? "-" + codec : "")] || ""
                            if (codec) return ""
                            return ""
                        }
                        readonly property var entrySummary: (parsedModel && parsedModel.activeSummary && parsedModel.activeSummary.entryKey === entryKey)
                                                             ? parsedModel.activeSummary : ({})
                        readonly property int selectedCount: entrySummary.selectedCount !== undefined ? Number(entrySummary.selectedCount) : Number(row.selectedCount || 0)
                        readonly property string selectionSummary: entrySummary.selectionSummary !== undefined ? String(entrySummary.selectionSummary) : String(row.selectionSummary || "")
                        readonly property string focusHint: entrySummary.focusHint !== undefined ? String(entrySummary.focusHint) : String(row.focusHint || "")
                        readonly property var subItems: row.subItems || []
                        readonly property bool otherEpisodes: entrySummary.otherEpisodes !== undefined ? Boolean(entrySummary.otherEpisodes)
                            : ((mode === "parts" || mode === "collection") && subItems.some(item => item.checked && !item.current))
                        readonly property bool needsCheck: entrySummary.needsCheck !== undefined ? Boolean(entrySummary.needsCheck)
                            : ((mode === "parts" || mode === "collection") && subItems.some(item => item.checked && item.qualityState !== "ready"))
                        readonly property string episodeNote: {
                            if (status !== "ready" || !otherEpisodes) return ""
                            const hasFailed = entrySummary.hasFailedEpisode !== undefined ? Boolean(entrySummary.hasFailedEpisode)
                                : subItems.some(s => s.checked && s.qualityState === "failed")
                            if (hasFailed)
                                return "部分分集读取失败，请重新读取或取消勾选。"
                            const hasLoading = entrySummary.hasLoadingEpisode !== undefined ? Boolean(entrySummary.hasLoadingEpisode)
                                : subItems.some(s => s.checked && s.qualityState === "loading")
                            if (hasLoading)
                                return "正在逐集核对所选画质…"
                            if (row.qualityReset) return statusText
                            return needsCheck ? "未核对的分集按各自最佳画质下载。" : "仅显示所选分集共有的画质。"
                        }
                        readonly property string passwordState: String(row.passwordState || "none")
                        readonly property string passwordLabel: String(row.passwordLabel || "")
                        readonly property bool canEnqueue: Boolean(row.canEnqueue)
                        readonly property bool canReopen: Boolean(row.canReopen)
                        readonly property string output: (mode === "gallery" || mode === "web") ? "media" :
                                                         String(stage.params.outputMode || "video")
                        readonly property string outputNote: {
                            if (status !== "ready" || output === "media") return ""
                            if (output === "clip") return stage.clipFeedback && stage.clipFeedback.valid
                                ? "视频片段  ·  " + stage.params.clipStart + " – " + stage.params.clipEnd + "  ·  " + stage.clipFeedback.message
                                : "请在下载选项中填写有效的起止时间"
                            if (output === "subtitle") {
                                const track = (stage.paramOptions.subtitleTracks || []).find(t => t.value === stage.params.subtitleTrack)
                                return track ? "仅下载字幕  ·  " + track.label : "请选择字幕轨道"
                            }
                            if (output === "video") return ""
                            const option = stage.paramOptions.outputModes.find(t => t.key === output)
                            return option ? "输出  ·  " + option.label : ""
                        }

                        anchors.fill: parent
                        readonly property color entryAccent: tokens.sourceColor(accentRole)
                        readonly property bool verticalArt: mode === "gallery" || mode === "xiaohongshu" || mode === "instagram"

                        Rectangle {
                            id: actionBar
                            z: 2
                            property string failure: ""
                            Connections {
                                target: heroDetailItem
                                function onEntryKeyChanged() { actionBar.failure = "" }
                                function onSelectedCountChanged() { actionBar.failure = "" }
                            }
                            objectName: "downloadActionBar"
                            anchors.bottom: parent.bottom
                            width: parent.width
                            height: visible ? 80 : 0
                            visible: heroDetailItem.status === "ready" && (heroDetailItem.canEnqueue || heroDetailItem.subItems.length > 0)
                            radius: tokens.radiusCard
                            color: "transparent"
                            gradient: Gradient {
                                GradientStop { position: 0.0; color: tokens.floatFillTop }
                                GradientStop { position: 1.0; color: tokens.floatFillBottom }
                            }
                            border.width: 1
                            border.color: tokens.isContrast ? tokens.focusRing : tokens.floatRim
                            Rectangle {
                                anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                                anchors.topMargin: 1; anchors.leftMargin: Math.min(parent.radius, 16); anchors.rightMargin: Math.min(parent.radius, 16)
                                height: 1; radius: 0.5; z: 3
                                visible: !tokens.isContrast
                                color: tokens.floatSheen
                            }
                            Text {
                                anchors.left: pathLabel.left; anchors.bottom: summary.top; anchors.bottomMargin: 4
                                width: Math.max(1, review.x - 30); textFormat: Text.PlainText
                                text: actionBar.failure || (heroDetailItem.subItems.length && !heroDetailItem.selectedCount
                                      ? "尚未选择下载项 · 请在列表中勾选" : heroDetailItem.title || heroDetailItem.displayHost)
                                elide: Text.ElideRight; color: tokens.textPrimary
                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeBody; font.weight: Font.DemiBold
                            }
                            Text {
                                objectName: "destinationSummary"
                                id: summary
                                x: pathLabel.x + pathLabel.width + 5; y: 43
                                width: Math.max(1, review.x - x - 12)
                                visible: heroDetailItem.status === "ready" && (canEnqueue || subItems.length > 0)
                                readonly property string plan: {
                                    if (heroDetailItem.output === "video")
                                        return heroDetailItem.otherEpisodes || heroDetailItem.tuned
                                            ? "视频 · 按方案" : "视频 · " + (heroDetailItem.currentQuality.label || "画质待定")
                                    if (heroDetailItem.output === "media") return "媒体"
                                    if (heroDetailItem.output === "audio") return "音频 · 转为 MP3"
                                    if (heroDetailItem.output === "original_audio") {
                                        const stream = heroDetailItem.audioStreams.find(t => t.format_id && String(t.format_id) === String(stage.params.audioFormatId))
                                        return "原音轨 · " + (stream && stream.container || "原始格式")
                                    }
                                    const modes = stage.paramOptions.outputModes || []
                                    const mode = modes.find(m => m.key === heroDetailItem.output)
                                    return mode ? mode.label : "格式待定"
                                }
                                text: stage.params.saveDirectory || "默认目录"
                                activeFocusOnTab: true
                                Accessible.name: "保存到 " + text
                                Accessible.role: Accessible.StaticText
                                HoverHandler { id: pathHover }
                                Rectangle {
                                    anchors.fill: parent; anchors.margins: -2
                                    visible: summary.activeFocus
                                    color: "transparent"; border.width: 2; border.color: tokens.focusRing
                                }
                                textFormat: Text.PlainText
                                elide: Text.ElideMiddle
                                font.family: tokens.fontFamily
                                font.pixelSize: tokens.typeBody
                                color: tokens.textSecondary
                            }
                            Text {
                                id: pathLabel
                                x: 18; y: 43
                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeBody
                                color: tokens.textSecondary
                                text: (heroDetailItem.subItems.length ? (selectedCount ? "已选 " + selectedCount + " 项" : "已选 0 项") : "1 项")
                                      + "  ·  " + summary.plan
                                      + "  ·  保存到 "
                            }
                            Rectangle {
                                visible: summary.activeFocus || pathHover.hovered
                                anchors.bottom: parent.top; anchors.bottomMargin: 6
                                x: 12; width: parent.width - 24
                                height: fullPath.implicitHeight + 20
                                color: tokens.cardSurface; radius: tokens.radiusControl
                                border.color: tokens.focusRing
                                Text {
                                    id: fullPath
                                    objectName: "fullDestination"
                                    x: 12; y: 10; width: parent.width - 24
                                    text: summary.text; textFormat: Text.PlainText; wrapMode: Text.WrapAnywhere
                                    color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeBody
                                }
                            }
                            LinkButton {
                                id: review
                                objectName: "reviewOutput"
                                enabled: submit.enabled && heroDetailItem.selectedCount <= 1
                                visible: actionBar.width > 640 && heroDetailItem.output !== "media"
                                width: visible ? implicitWidth : 0
                                anchors.right: options.left; anchors.rightMargin: 4
                                anchors.verticalCenter: parent.verticalCenter
                                paletteTokens: posterRoot.tokens
                                text: "核对输出"
                                Accessible.description: "Ctrl + Shift + Enter"
                                onClicked: stage.openOutputConfirmation(heroDetailItem.entryKey)
                            }
                            LinkButton {
                                id: options; anchors.right: submit.left; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter
                                paletteTokens: posterRoot.tokens
                                visible: heroDetailItem.status === "ready" && !canReopen
                                soft: true
                                text: "下载选项"
                                onClicked: stage.toggleInspector()
                            }
                            LinkButton {
                                id: submit; anchors.right: parent.right; anchors.rightMargin: 16; anchors.verticalCenter: parent.verticalCenter
                                objectName: "enqueueEntry"
                                width: Math.max(subItems.length ? 144 : 104, implicitWidth)
                                paletteTokens: posterRoot.tokens
                                visible: heroDetailItem.status === "ready" && (canEnqueue || subItems.length > 0)
                                enabled: stage.canEnqueueSelected && !heroDetailItem.codecConflict && (heroDetailItem.output !== "clip" || Boolean(stage.clipFeedback && stage.clipFeedback.valid))
                                primary: true
                                text: subItems.length
                                    ? (!selectedCount ? "请选择分集" : "下载 " + selectedCount + (heroDetailItem.episodeUnit || " 集"))
                                    : "下载"
                                Accessible.description: summary.text + "。Ctrl + Shift + Enter 核对输出"
                                onClicked: {
                                    actionBar.failure = ""
                                    if (!stage.enqueueEntry(heroDetailItem.entryKey) && !stage.outputConfirmOpen)
                                        actionBar.failure = stage.paramsError || "未能开始下载，请核对下载选项后重试"
                                }
                            }
                        }
                        Flickable {
                            id: stageScroll
                            objectName: "resultScroll"
                            anchors.bottomMargin: actionBar.height + (actionBar.visible ? 8 : 0)
                            boundsBehavior: Flickable.StopAtBounds
                            anchors.fill: parent
                            contentWidth: width
                            contentHeight: stageCol.implicitHeight + 12
                            clip: true

                            Column {
                                id: stageCol
                                width: stageScroll.width
                                spacing: 18

                                // Artwork and details
                                Row {
                                    id: overview
                                    width: parent.width
                                    spacing: 28

                                    // Compact banner on short screens or multi-episode collections so selection is visible immediately.
                                    Rectangle {
                                        id: posterFrame
                                        readonly property bool compactCollection: subItems.length >= 6 || posterRoot.height < 760
                                        width: Math.round((parent.width - 28) * (verticalArt ? 0.42 : 0.52))
                                        height: compactCollection ? 138 : (verticalArt ? Math.min(340, width * 1.15) : Math.min(320, Math.round(width * 0.5625)))
                                        radius: tokens.radiusCard
                                        clip: false
                                        color: heroImg.visible ? "transparent" : tokens.stageBg2
                                        border.width: heroImg.visible ? 0 : 1
                                        border.color: tokens.cardBorder
                                        Rectangle {
                                            anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                                            anchors.topMargin: 1; anchors.leftMargin: parent.radius; anchors.rightMargin: parent.radius
                                            height: 1; radius: 0.5; z: 3
                                            visible: !tokens.isContrast && parent.border.width === 0
                                            color: tokens.floatSheen
                                        }

                                        Rectangle {
                                            anchors.fill: parent
                                            radius: parent.radius
                                            visible: !heroImg.visible
                                            color: tokens.stageBg2
                                            Column {
                                                anchors.centerIn: parent
                                                visible: !(ripple.eligible && ripple.waiting)
                                                spacing: 12
                                                Image {
                                                    anchors.horizontalCenter: parent.horizontalCenter
                                                    source: "../../assets/luma-" + (tokens.isContrast ? "contrast" : tokens.isDay ? "day" : "night") + ".svg"
                                                    width: Math.min(52, posterFrame.height * 0.27); height: width
                                                    sourceSize: Qt.size(104, 104)
                                                    opacity: tokens.isContrast ? 1 : 0.72
                                                }
                                                Text {
                                                    anchors.horizontalCenter: parent.horizontalCenter
                                                    text: displayHost || sourceLabel
                                                    color: tokens.textSecondary
                                                    font.family: tokens.fontFamily
                                                    font.pixelSize: 14
                                                }
                                            }
                                        }

                                        CoverRipple {
                                            id: ripple
                                            objectName: "coverRipple"
                                            anchors.fill: parent
                                            corner: posterFrame.radius
                                            day: posterRoot.tokens.isDay
                                            safe: posterRoot.tokens.isSafe
                                            balanced: posterRoot.tokens.isBalanced
                                            exposed: stageScroll.contentY < posterFrame.height && !stage.modalOpen
                                                     && !stage.inspectorOpen && !stage.islandExpanded
                                            requestKey: (feedback.pending || (heroDetailItem.status === "ready"
                                                        && (heroDetailItem.coverState === "loading" || heroImg.status === Image.Loading)))
                                                        && !heroImg.visible ? heroDetailItem.entryKey : ""
                                            revealing: heroImg.visible && heroImg.opacity < 1
                                        }

                                        RoundedImage {
                                            id: heroImg
                                            anchors.fill: parent
                                            tokens: posterRoot.tokens
                                            radius: posterFrame.radius
                                            visible: coverState === "ready" && coverKey.length > 0 && status === Image.Ready
                                            source: (coverKey.length > 0 && coverState === "ready") ? ("image://stage/poster/" + coverKey) : ""
                                            fillMode: Image.PreserveAspectCrop
                                            opacity: visible ? 1 : 0
                                            Behavior on opacity { NumberAnimation { duration: tokens.animMsEnter } }
                                            asynchronous: true
                                            cache: true
                                            frameWidth: 1
                                            frameColor: tokens.borderHairline
                                        }

                                        MouseArea {
                                            objectName: "heroGalleryPreviewArea"
                                            anchors.fill: parent
                                            visible: heroDetailItem.row.mode === "gallery"
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: {
                                                const subs = heroDetailItem.row.subItems || []
                                                const first = subs.find(s => s && s.selectable !== false && s.mediaKind !== "audio" && s.itemKey)
                                                if (first)
                                                    stage.requestGalleryPreview(heroDetailItem.entryKey, String(first.itemKey))
                                            }
                                        }

                                        // Duration + Source Overlay Badges on Poster
                                        LinkButton {
                                            objectName: "saveCurrentCover"
                                            anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 12
                                            paletteTokens: posterRoot.tokens
                                            text: "保存封面"; size: 12; inset: 12; height: 30
                                            visible: heroImg.visible && !heroDetailItem.row.channelVideo &&
                                                     ["ready", "queued"].includes(heroDetailItem.status)
                                            background: Rectangle {
                                                radius: 15; color: tokens.controlFace
                                                opacity: parent.hovered ? 1 : 0.91
                                                border.width: parent.visualFocus || tokens.isContrast ? 2 : 0
                                                border.color: tokens.focusRing
                                            }
                                            onClicked: stage.saveCurrentCover(heroDetailItem.entryKey)
                                        }
                                        Rectangle {
                                            anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 12
                                            visible: heroImg.visible && !heroDetailItem.row.episodeGroups
                                            width: Math.min(parent.width - 116, badgeTxt.implicitWidth + 20); height: 26; radius: 13
                                            color: "#BF000000"
                                            border.width: 1; border.color: Qt.rgba(entryAccent.r, entryAccent.g, entryAccent.b, 0.65)
                                            Text {
                                                id: badgeTxt
                                                width: parent.width - 20; elide: Text.ElideRight
                                                anchors.centerIn: parent
                                                text: heroDetailItem.mode === "gallery"
                                                    ? ("图文" + (platform ? " · " + platform : ""))
                                                    : (sourceLabel + (platform && platform !== sourceLabel ? " · " + platform : ""))
                                                color: "#FFFFFF"
                                                font.family: tokens.fontFamily
                                                font.pixelSize: tokens.typeMeta
                                                font.weight: Font.Bold
                                            }
                                        }

                                        Rectangle {
                                            visible: durationMs > 0 && !ripple.active
                                            anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 12
                                            width: durTxt.width + 18; height: 24; radius: 12
                                            color: "#CC000000"
                                            Text {
                                                id: durTxt
                                                anchors.centerIn: parent
                                                text: (heroDetailItem.subItems.length ? "预览 · " : "") + tokens.formatDuration(durationMs)
                                                color: "#FFFFFF"
                                                font.family: tokens.fontFamily
                                                font.pixelSize: tokens.typeMeta
                                                font.features: ({ "tnum": 1 })
                                            }
                                        }
                                    }

                                    // Metadata and primary actions
                                    Column {
                                        width: parent.width - posterFrame.width - 28
                                        spacing: 10
                                        y: Math.max(0, (posterFrame.height - implicitHeight) / 2)

                                        Text {
                                            width: parent.width
                                            textFormat: Text.PlainText
                                            text: heroDetailItem.status === "parsing" ? "已识别视频链接" : (title || displayHost)
                                            color: tokens.textPrimary
                                            font.family: tokens.fontFamily
                                            font.pixelSize: parent.width < 320 ? 22 : 26
                                            font.weight: Font.DemiBold
                                            lineHeight: 1.15
                                            maximumLineCount: 2
                                            wrapMode: Text.Wrap
                                            elide: Text.ElideRight
                                        }

                                        Text {
                                            width: parent.width
                                            visible: text.length > 0
                                            textFormat: Text.PlainText
                                            text: author || published ? [author, published].filter(Boolean).join("  ·  ") : ""
                                            color: tokens.textSecondary
                                            font.family: tokens.fontFamily
                                            font.pixelSize: tokens.typeMeta
                                            wrapMode: Text.Wrap
                                        }

                                        Rectangle {
                                            width: parent.width
                                            id: feedback
                                            objectName: "entryFeedback"
                                            readonly property bool pending: heroDetailItem.status === "parsing"
                                            readonly property bool failed: (heroDetailItem.status === "failed" && !row.canAuthorize) || heroDetailItem.status === "issue"
                                            height: pending || failed ? Math.max(44, statusLbl.implicitHeight + 20) : statusLbl.implicitHeight
                                            radius: Math.min(22, height / 2)
                                            color: failed ? Qt.rgba(tokens.stateError.r, tokens.stateError.g, tokens.stateError.b, 0.09)
                                                : pending ? tokens.controlFace : "transparent"
                                            border.width: pending ? 1 : 0
                                            border.color: tokens.borderHairline
                                            EnergyRim {
                                                id: rim
                                                objectName: "entryRim"
                                                reduceMotion: ripple.active
                                                anchors.fill: parent
                                                corner: feedback.radius
                                                day: posterRoot.tokens.isDay
                                                safe: posterRoot.tokens.isSafe
                                                balanced: posterRoot.tokens.isBalanced
                                                property string requestKey: feedback.pending && visible ? heroDetailItem.entryKey : ""
                                                property bool sustained: false
                                                function restartDelay() {
                                                    sustained = false
                                                    delay.stop()
                                                    if (requestKey) delay.start()
                                                }
                                                Component.onCompleted: restartDelay()
                                                onRequestKeyChanged: restartDelay()
                                                Timer { id: delay; interval: 160; onTriggered: rim.sustained = true }
                                                busy: requestKey !== "" && sustained && !stage.modalOpen
                                                      && !stage.inspectorOpen && !stage.islandExpanded
                                                      && feedback.y + feedback.parent.y + feedback.height > stageScroll.contentY
                                                      && feedback.y < stageScroll.contentY + stageScroll.height
                                            }
                                            Text {
                                                id: statusLbl
                                                x: feedback.pending || feedback.failed ? 16 : 0
                                                width: parent.width - x * 2
                                                anchors.verticalCenter: parent.verticalCenter
                                                text: heroDetailItem.outputNote || heroDetailItem.focusHint ||
                                                      heroDetailItem.episodeNote || heroDetailItem.profile ||
                                                      (heroDetailItem.statusText === "视频信息已就绪，请选择画质。" ? "视频信息已就绪" : heroDetailItem.statusText)
                                                textFormat: Text.PlainText
                                                color: heroDetailItem.codecConflict ? tokens.stateWarning :
                                                       feedback.pending || feedback.failed ? tokens.textPrimary : tokens.textSecondary
                                                horizontalAlignment: feedback.pending ? Text.AlignHCenter : Text.AlignLeft
                                                font.family: tokens.fontFamily
                                                font.pixelSize: heroDetailItem.profile ? 13 : 14
                                                wrapMode: Text.Wrap
                                            }
                                        }

                                        Text {
                                            objectName: "focusSummary"
                                            width: parent.width
                                            visible: text.length > 0
                                            text: String(row.focusSummary || "")
                                            textFormat: Text.PlainText
                                            color: tokens.textMuted
                                            font.family: tokens.fontFamily
                                            font.pixelSize: tokens.typeMicro
                                            elide: Text.ElideRight
                                        }

                                        // Quick reversible output mode bar (DEVELOPMENT-RULES §6)
                                        Flow {
                                            width: parent.width
                                            id: quickOutputModeRow
                                            objectName: "quickOutputModes"
                                            spacing: 6
                                            visible: heroDetailItem.status === "ready" && canEnqueue &&
                                                     ["single", "parts", "collection"].includes(heroDetailItem.mode) &&
                                                     !row.channelVideo &&
                                                     ["video", "audio", "original_audio"].includes(heroDetailItem.output)
                                            Repeater {
                                                model: [
                                                    { key: "video", label: "视频成品" },
                                                    { key: "original_audio", label: "原音轨" },
                                                    { key: "audio", label: "MP3" }
                                                ]
                                                delegate: LinkButton {
                                                    required property var modelData
                                                    readonly property var modeInfo: {
                                                        const list = (stage.paramOptions && stage.paramOptions.outputModes) ? stage.paramOptions.outputModes : [];
                                                        for (let i = 0; i < list.length; i++) {
                                                            if (String(list[i].key) === modelData.key) return list[i];
                                                        }
                                                        return null;
                                                    }
                                                    readonly property bool mp3Option: modelData.key === "audio" && heroDetailItem.audioStreams.some(t => t.mode === "audio")
                                                    objectName: mp3Option ? "audio-mp3" : "quickMode-" + modelData.key
                                                    paletteTokens: posterRoot.tokens
                                                    height: 32; size: 12; inset: 12
                                                    soft: true
                                                    enabled: modeInfo === null ? true : Boolean(modeInfo.enabled)
                                                    selected: heroDetailItem.output === modelData.key
                                                    primary: selected && !tokens.isContrast
                                                    text: mp3Option ? "仅音频 · 转为 MP3" : modelData.label
                                                    Accessible.name: modelData.label + (selected ? "，已选中" : "") + (!enabled && modeInfo && modeInfo.reason ? "，" + modeInfo.reason : "")
                                                    onClicked: {
                                                        const patch = { "outputMode": modelData.key };
                                                        if (modelData.key !== "original_audio") patch["audioFormatId"] = "";
                                                        stage.updateParams(patch);
                                                    }
                                                }
                                            }
                                        }

                                        // Quality Pills Preview
                                        Flow {
                                            width: parent.width
                                            spacing: 6
                                            visible: heroDetailItem.status === "ready" && canEnqueue && qualities && qualities.length > 0 &&
                                                     row.videoAvailable !== false && !row.audioOnly &&
                                                     ["video", "clip", "live", "audio", "original_audio"].includes(heroDetailItem.output)

                                            LinkButton {
                                                objectName: "preflightSelected"
                                                visible: heroDetailItem.needsCheck && typeof stage.preflightSelected === "function"
                                                paletteTokens: posterRoot.tokens
                                                height: 32; size: 12; inset: 10; soft: true
                                                text: "读取所选画质"
                                                onClicked: stage.preflightSelected(heroDetailItem.entryKey)
                                            }
                                            Repeater {
                                                model: qualities || []
                                                delegate: LinkButton {
                                                    required property var modelData
                                                    objectName: "quality-" + modelData.value
                                                    paletteTokens: posterRoot.tokens
                                                    height: 32; size: 12; inset: 10
                                                    selected: ["video", "clip", "live"].includes(heroDetailItem.output) && Number(modelData.value) === Number(stage.params.qualityHeight)
                                                    primary: selected && !tokens.isContrast
                                                    soft: true
                                                    text: modelData.label
                                                    Accessible.name: text + (modelData.description ? "，" + modelData.description : "") + (selected ? "，已选中" : "")
                                                    onClicked: {
                                                        const patch = { "qualityHeight": Number(modelData.value) };
                                                        if (["audio", "original_audio"].includes(heroDetailItem.output))
                                                            patch["outputMode"] = "video";
                                                        stage.updateParams(patch);
                                                    }
                                                }
                                            }
                                            Text {
                                                objectName: "qualitySize"
                                                readonly property var option: heroDetailItem.currentQuality
                                                visible: option.sizeBytes > 0 && !heroDetailItem.otherEpisodes && !heroDetailItem.tuned &&
                                                         heroDetailItem.output === "video" && !qualityDetail.visible
                                                text: visible ? ((option.estimated ? "约 " : "") + tokens.formatDecimalBytes(option.sizeBytes)) : ""
                                                height: 32; leftPadding: 4; verticalAlignment: Text.AlignVCenter
                                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                                color: tokens.textMuted
                                            }
                                            LinkButton {
                                                objectName: "resetCodec"
                                                visible: heroDetailItem.codecConflict
                                                paletteTokens: posterRoot.tokens
                                                height: 32; size: 12; inset: 10; soft: true
                                                text: "恢复默认编码"
                                                onClicked: stage.updateParams({"videoCodec":""})
                                            }
                                        }

                                        // Write-only Secret Capsule when Share Requires Password/Key
                                        Rectangle {
                                            visible: passwordState === "required" || passwordState === "rejected"
                                            width: parent.width
                                            height: 44
                                            radius: tokens.radiusControl
                                            color: tokens.cardSurface
                                            border.width: 1
                                            border.color: passwordState === "rejected" ? tokens.stateError : tokens.stateWarning

                                            Row {
                                                anchors.fill: parent
                                                anchors.margins: 6
                                                spacing: 8

                                                TextInput {
                                                    id: secretField
                                                    width: parent.width - 90
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    echoMode: TextInput.Password
                                                    color: tokens.textPrimary
                                                    font.family: tokens.fontFamily
                                                    font.pixelSize: tokens.typeBody
                                                    Text {
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        text: "输入" + (passwordLabel || "提取码") + "（只写不回显）"
                                                        color: tokens.textMuted
                                                        font: secretField.font
                                                        visible: !secretField.text && !secretField.activeFocus
                                                    }
                                                }

                                                Rectangle {
                                                    width: 78; height: 32; radius: 16
                                                    color: tokens.focusRing
                                                    Text {
                                                        anchors.centerIn: parent
                                                        text: "提交验证"
                                                        color: tokens.actionText
                                                        font.family: tokens.fontFamily
                                                        font.pixelSize: tokens.typeMicro
                                                        font.weight: Font.Bold
                                                    }
                                                    MouseArea {
                                                        anchors.fill: parent
                                                        cursorShape: Qt.PointingHandCursor
                                                        onClicked: {
                                                            stage.provideSecret(entryKey, secretField.text);
                                                            secretField.text = "";
                                                        }
                                                    }
                                                }
                                            }
                                        }

                                        Rectangle {
                                            objectName: "backfillHintBanner"
                                            readonly property var hint: (stage && stage.activeBackfillHint) ? stage.activeBackfillHint : ({})
                                            visible: Boolean(hint.hasSaved) && heroDetailItem.status === "ready"
                                            width: parent.width
                                            height: hintRow.implicitHeight + 14
                                            radius: 12
                                            color: tokens.isDay ? "#F3F6FA" : "#1F2630"
                                            border.width: 1
                                            border.color: tokens.borderHairline
                                            Row {
                                                id: hintRow
                                                anchors.fill: parent
                                                anchors.leftMargin: 12; anchors.rightMargin: 8
                                                spacing: 8
                                                Text {
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    width: parent.width - histJumpBtn.width - 8
                                                    text: String(parent.parent.hint.text || "")
                                                    color: tokens.textSecondary
                                                    font.family: tokens.fontFamily
                                                    font.pixelSize: tokens.typeMicro
                                                    wrapMode: Text.Wrap
                                                }
                                                LinkButton {
                                                    id: histJumpBtn
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    paletteTokens: posterRoot.tokens
                                                    soft: true; size: 12; inset: 10; height: 28
                                                    text: "查看历史"
                                                    onClicked: stage.navigate("history")
                                                }
                                            }
                                        }

                                        Flow {
                                            width: parent.width
                                            spacing: 8
                                            LinkButton {
                                                paletteTokens: posterRoot.tokens
                                                visible: canReopen
                                                primary: true
                                                enabled: stage.busyOperation !== "opening"
                                                text: enabled ? (row.source === "telegram" ? "打开 Telegram" : "打开网盘") : "正在打开…"
                                                onClicked: stage.openInPan(heroDetailItem.entryKey)
                                            }
                                            LinkButton {
                                                objectName: "authorizeChannels"
                                                paletteTokens: posterRoot.tokens
                                                visible: heroDetailItem.status === "failed" && Boolean(row.canAuthorize)
                                                text: "用元宝解析"
                                                primary: true
                                                onClicked: stage.authorizeChannels(heroDetailItem.entryKey)
                                            }
                                            LinkButton {
                                                objectName: "retryEntry"
                                                paletteTokens: posterRoot.tokens
                                                visible: heroDetailItem.status === "failed" && row.source === "video"
                                                text: row.canAuthorize ? "重试公开页" : "重新读取"
                                                primary: !row.canAuthorize
                                                onClicked: stage.triggerParse(heroDetailItem.entryKey)
                                            }
                                            LinkButton {
                                                objectName: "openChannelsShare"
                                                paletteTokens: posterRoot.tokens
                                                visible: heroDetailItem.status === "failed" &&
                                                         ["weixin.qq.com", "channels.weixin.qq.com"].includes(row.displayHost)
                                                text: "打开分享页"
                                                soft: true
                                                onClicked: stage.openChannelsShare(heroDetailItem.entryKey)
                                            }
                                            LinkButton {
                                                objectName: "cancelRead"
                                                paletteTokens: posterRoot.tokens
                                                visible: feedback.pending
                                                text: parsedModel.parsingCount > 1 ? "取消全部读取" : "取消读取"
                                                soft: true
                                                onClicked: stage.cancelParsing()
                                            }
                                            LinkButton {
                                                paletteTokens: posterRoot.tokens
                                                visible: heroDetailItem.status === "queued"
                                                primary: true
                                                text: "查看队列"
                                                onClicked: stage.navigate("queue")
                                            }
                                            LinkButton {
                                                objectName: "entryWebLogin"
                                                paletteTokens: posterRoot.tokens
                                                visible: ["failed", "ready"].includes(heroDetailItem.status) &&
                                                    !(row.subItems || []).length && !!row.displayHost &&
                                                    !!stage.accounts.webSite(heroDetailItem.entryKey)
                                                glyph: "account"
                                                text: "网页辅助"
                                                onClicked: stage.accounts.pickVideo(heroDetailItem.entryKey)
                                            }
                                        }
                                    }
                                }

                                // Use the full content width for track choices and access notes.
                                Column {
                                    id: trackDetails
                                    objectName: "trackDetails"
                                    width: parent.width
                                    spacing: 10
                                    visible: implicitHeight > 0

                                    // Full parameter line of the selected tier (clarity · codec · bitrate · size)
                                    Text {
                                        id: qualityDetail
                                        objectName: "qualityDetail"
                                        width: parent.width
                                        readonly property string detailText: String(heroDetailItem.currentQuality.description || "")
                                        visible: heroDetailItem.status === "ready" && heroDetailItem.output === "video" && detailText.length > 0
                                        text: detailText
                                        color: tokens.textMuted
                                        font.family: tokens.fontFamily
                                        font.pixelSize: tokens.typeMicro
                                        wrapMode: Text.Wrap
                                        maximumLineCount: 2
                                        elide: Text.ElideRight
                                    }

                                    // Audio-only streams (AAC/M4A) and the MP3 conversion
                                    Flow {
                                        id: audioFlow
                                        objectName: "audioOptions"
                                        width: parent.width
                                        spacing: 6
                                        visible: heroDetailItem.status === "ready" && canEnqueue &&
                                                 heroDetailItem.audioStreams && heroDetailItem.audioStreams.length > 0 &&
                                                 ["video", "audio", "original_audio", "clip", "live"].includes(heroDetailItem.output)
                                        Repeater {
                                            model: heroDetailItem.audioStreams.filter(t => !quickOutputModeRow.visible || t.mode !== "audio")
                                            delegate: LinkButton {
                                                required property var modelData
                                                objectName: "audio-" + (modelData.format_id || "mp3")
                                                paletteTokens: posterRoot.tokens
                                                height: 32; size: 12; inset: 10
                                                soft: true
                                                selected: heroDetailItem.output === modelData.mode &&
                                                          String(stage.params.audioFormatId || "") === String(modelData.format_id || "")
                                                primary: selected && !tokens.isContrast
                                                text: modelData.label
                                                Accessible.name: text + (selected ? "，已选中" : "")
                                                onClicked: {
                                                    if (modelData.mode === "audio")
                                                        stage.updateParams({ "outputMode": "audio", "audioFormatId": "" });
                                                    else
                                                        stage.updateParams({ "outputMode": "original_audio", "audioFormatId": String(modelData.format_id || "") });
                                                }
                                            }
                                        }
                                    }

                                    Text {
                                        objectName: "audioOutputHint"
                                        width: parent.width
                                        visible: heroDetailItem.status === "ready" &&
                                                 ["audio", "original_audio"].includes(heroDetailItem.output)
                                        text: "当前为仅音频输出，点击「视频成品」或视频画质即可切回"
                                        textFormat: Text.PlainText
                                        color: tokens.textMuted
                                        font.family: tokens.fontFamily
                                        font.pixelSize: tokens.typeMicro
                                        wrapMode: Text.Wrap
                                    }

                                    Row {
                                        width: parent.width
                                        spacing: 12
                                        Text {
                                            id: lockedNotes
                                            objectName: "lockedQualities"
                                            visible: heroDetailItem.status === "ready" && heroDetailItem.lockedQualities.length > 0
                                            width: parent.width - (accountLink.visible ? accountLink.width + parent.spacing : 0)
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: {
                                                const groups = []
                                                for (const tier of heroDetailItem.lockedQualities) {
                                                    let group = groups.find(g => g.reason === tier.reason)
                                                    if (!group) {
                                                        group = { reason: tier.reason, qualities: [] }
                                                        groups.push(group)
                                                    }
                                                    group.qualities.push(tier.label)
                                                }
                                                return groups.map(g => g.qualities.join("、") + "  ·  " + g.reason).join("    ")
                                            }
                                            textFormat: Text.PlainText
                                            font.family: tokens.fontFamily
                                            font.pixelSize: tokens.typeMicro
                                            color: tokens.textMuted
                                            wrapMode: Text.Wrap
                                        }
                                        LinkButton {
                                            id: accountLink
                                            anchors.verticalCenter: parent.verticalCenter
                                            objectName: "entryAccount"
                                            paletteTokens: posterRoot.tokens
                                            readonly property string provider: (row.displayHost && heroDetailItem.entryKey) ?
                                                stage.accounts.entryPlatform(heroDetailItem.entryKey) : ""
                                            visible: !!provider && ["failed", "ready"].includes(heroDetailItem.status)
                                            glyph: "account"
                                            size: 12; inset: 10; height: 30
                                            text: provider === "bilibili" ? "B 站账号" : "YouTube 会话"
                                            onClicked: stage.accounts.forEntry(heroDetailItem.entryKey)
                                        }
                                    }
                                }

                                Loader {
                                    width: parent.width
                                    active: !!heroDetailItem.row.episodeGroups
                                    visible: active
                                    id: episodeLoader
                                    property real lastTop: -1
                                    onYChanged: {
                                        const old = lastTop
                                        lastTop = y
                                        if (old < 0 || !item || !item.keyboardKey || stageScroll.moving) return
                                        const offset = stageScroll.contentY
                                        if (old < offset + stageScroll.height && old + height > offset)
                                            stageScroll.contentY = Math.max(0, offset + y - old)
                                    }
                                    sourceComponent: EpisodePicker {
                                        onCursorRevealed: function(bottom) {
                                            const edge = episodeLoader.y + bottom
                                            const top = edge - height
                                            const y = stageScroll.contentY
                                            if (edge > y + stageScroll.height || top < y)
                                                stageScroll.contentY = Math.max(0, Math.min(stageScroll.contentHeight - stageScroll.height, edge - stageScroll.height + 4))
                                        }
                                        tokens: posterRoot.tokens
                                        stage: posterRoot.stage
                                        entry: heroDetailItem.row
                                        available: stageScroll.height - overview.height - stageCol.spacing - 12
                                                   - (trackDetails.visible ? trackDetails.height + stageCol.spacing : 0)
                                    }
                                }

                                Loader {
                                    width: parent.width
                                    active: heroDetailItem.row.mode === "gallery"
                                    visible: active
                                    sourceComponent: GalleryParity {
                                        tokens: posterRoot.tokens
                                        stage: posterRoot.stage
                                        entry: heroDetailItem.row
                                    }
                                }

                                // Batch tools apply to the full result list.
                                Loader {
                                    width: parent.width
                                    active: heroDetailItem.entryKey.length > 0 && (posterRoot.entryCount > 1 ||
                                            !!heroDetailItem.row.episodeGroups || !!heroDetailItem.row.isLive ||
                                            heroDetailItem.row.mode === "gallery")
                                    visible: active
                                    sourceComponent: BatchBar {
                                        tokens: posterRoot.tokens
                                        stage: posterRoot.stage
                                        entry: heroDetailItem.row
                                        entryCount: posterRoot.entryCount
                                    }
                                }
                                Loader {
                                    width: parent.width
                                    active: heroDetailItem.entryKey.length > 0
                                    visible: active
                                    sourceComponent: DetailsPanel {
                                        tokens: posterRoot.tokens
                                        stage: posterRoot.stage
                                        entryKey: heroDetailItem.entryKey
                                        revision: heroDetailItem.row
                                    }
                                }

                                // SubItems Episode / Collection / Gallery Selection Filmstrip
                                Rectangle {
                                    visible: !heroDetailItem.row.episodeGroups && subItems && subItems.length > 0
                                    width: parent.width
                                    height: subCol.implicitHeight + 24
                                    radius: tokens.radiusCard
                                    color: tokens.isContrast ? "#0A0A0A" : Qt.rgba(tokens.stageBg1.r, tokens.stageBg1.g, tokens.stageBg1.b, tokens.isDay ? 0.88 : 0.72)
                                    border.width: 1
                                    border.color: tokens.cardBorder
                                    Rectangle {
                                        anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                                        anchors.topMargin: 1; anchors.leftMargin: parent.radius; anchors.rightMargin: parent.radius
                                        height: 1; radius: 0.5; z: 1
                                        visible: !tokens.isContrast
                                        color: tokens.cardTopRim
                                    }

                                    Column {
                                        id: subCol
                                        anchors.fill: parent
                                        anchors.margins: 12
                                        spacing: 10

                                        Row {
                                            width: parent.width
                                            height: 30
                                            spacing: 10

                                            Text {
                                                anchors.verticalCenter: parent.verticalCenter
                                                width: parent.width - 170
                                                text: (heroDetailItem.mode === "web" ? "公开音视频" : "选集与分项") + "（" + (selectionSummary || "可选多项") + "）"
                                                color: tokens.textPrimary
                                                font.family: tokens.fontFamily
                                                font.pixelSize: tokens.typeTitle
                                                font.weight: Font.DemiBold
                                                font.features: ({ "tnum": 1 })
                                                elide: Text.ElideRight
                                            }

                                            Rectangle {
                                                width: 66; height: 28; radius: 14
                                                color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                                                Text {
                                                    anchors.centerIn: parent; text: "全选可选"
                                                    color: tokens.textSecondary; font.pixelSize: tokens.typeMicro
                                                    font.family: tokens.fontFamily
                                                }
                                                MouseArea {
                                                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                                    onClicked: stage.setAllSubItemsChecked(entryKey, true)
                                                }
                                            }

                                            Rectangle {
                                                width: 66; height: 28; radius: 14
                                                color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                                                Text {
                                                    anchors.centerIn: parent; text: "清空选择"
                                                    color: tokens.textSecondary; font.pixelSize: tokens.typeMicro
                                                    font.family: tokens.fontFamily
                                                }
                                                MouseArea {
                                                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                                    onClicked: stage.setAllSubItemsChecked(entryKey, false)
                                                }
                                            }
                                        }

                                        Text {
                                            id: itemPreview
                                            property string ownerKey: ""
                                            property string preview: ""
                                            text: ownerKey === heroDetailItem.entryKey && preview ? preview : "点标题预览，勾选要下载的项目"
                                            width: parent.width; elide: Text.ElideRight
                                            textFormat: Text.PlainText
                                            color: tokens.textSecondary; font.pixelSize: tokens.typeBody
                                        }
                                        // SubItems Interactive Grid
                                        Flow {
                                            width: parent.width
                                            spacing: 8

                                            Repeater {
                                                model: heroDetailItem.row.episodeGroups ? [] : subItems || []

                                                delegate: Rectangle {
                                                    required property var modelData
                                                    readonly property bool isDone: modelData.state === "done"
                                                    readonly property bool isFailed: modelData.state === "failed"
                                                    readonly property bool isSel: Boolean(modelData.selectable)
                                                    readonly property bool isChk: Boolean(modelData.checked)

                                                    width: Math.max(210, (subCol.width - 16) / 3 - 4)
                                                    height: 58
                                                    radius: tokens.radiusControl
                                                    color: isChk && isSel
                                                           ? tokens.selection
                                                           : tokens.stageBg2
                                                    border.width: isChk && isSel ? 1.5 : 1
                                                    border.color: isDone
                                                                  ? tokens.stateVerified
                                                                  : (isChk && isSel ? entryAccent : (isFailed ? tokens.stateError : tokens.borderHairline))
                                                    opacity: isSel ? 1.0 : 0.72

                                                    Row {
                                                        anchors.fill: parent
                                                        anchors.margins: 10
                                                        spacing: 10

                                                        Rectangle {
                                                            anchors.verticalCenter: parent.verticalCenter
                                                            width: 22; height: 22; radius: 6
                                                            color: isDone ? tokens.stateVerified : (isChk ? entryAccent : "transparent")
                                                            border.width: 1.5
                                                            border.color: isDone ? tokens.stateVerified : (isChk ? entryAccent : tokens.textMuted)
                                                            Text {
                                                                anchors.centerIn: parent
                                                                text: isDone || isChk ? "✓" : ""
                                                                color: tokens.actionText
                                                                font.pixelSize: 12
                                                                font.weight: Font.Bold
                                                            }
                                                        }

                                                        Column {
                                                            width: parent.width - 36
                                                            anchors.verticalCenter: parent.verticalCenter
                                                            spacing: 3

                                                            Row {
                                                                width: parent.width
                                                                spacing: 6
                                                                Text {
                                                                    text: modelData.label || ("#" + modelData.number)
                                                                    color: isDone ? tokens.stateVerified : entryAccent
                                                                    font.family: tokens.fontFamily
                                                                    font.pixelSize: tokens.typeMicro
                                                                    font.weight: Font.Bold
                                                                }
                                                                Text {
                                                                    text: [modelData.durationMs > 0 ? tokens.formatDuration(modelData.durationMs) : "",
                                                                           ({"unknown":"画质待查", "loading":"读取中", "ready":"已核对", "failed":"读取失败"})[modelData.qualityState]]
                                                                          .filter(Boolean).join(" · ")
                                                                    color: tokens.textMuted
                                                                    font.family: tokens.fontFamily
                                                                    font.pixelSize: tokens.typeMicro
                                                                    font.features: ({ "tnum": 1 })
                                                                }
                                                                Text {
                                                                    visible: Boolean(modelData.reason)
                                                                    text: "· " + modelData.reason
                                                                    color: isDone ? tokens.stateVerified : tokens.stateWarning
                                                                    font.family: tokens.fontFamily
                                                                    font.pixelSize: 10
                                                                }
                                                            }

                                                            Text {
                                                                width: parent.width
                                                                text: modelData.title || ""
                                                                color: tokens.textPrimary
                                                                font.family: tokens.fontFamily
                                                                font.pixelSize: tokens.typeMeta
                                                                elide: Text.ElideRight
                                                            }
                                                        }
                                                    }

                                                    T.AbstractButton {
                                                        focusPolicy: Qt.StrongFocus
                                                        Accessible.name: (isChk ? "取消勾选 " : "勾选 ") + (modelData.title || modelData.label || "")
                                                        background: Rectangle {
                                                            color: "transparent"; radius: tokens.radiusControl
                                                            border.width: parent.visualFocus ? 2 : 0
                                                            border.color: tokens.focusRing
                                                        }
                                                        HoverHandler { cursorShape: Qt.PointingHandCursor }
                                                        anchors.fill: parent; anchors.rightMargin: parent.width - 42
                                                        enabled: isSel
                                                        onClicked: stage.setSubItemChecked(entryKey, modelData.itemKey, !isChk)
                                                    }
                                                    T.AbstractButton {
                                                        focusPolicy: Qt.StrongFocus
                                                        Accessible.name: "预览 " + (modelData.title || modelData.label || "")
                                                        background: Rectangle {
                                                            color: "transparent"; radius: tokens.radiusControl
                                                            border.width: parent.visualFocus ? 2 : 0
                                                            border.color: tokens.focusRing
                                                        }
                                                        HoverHandler { cursorShape: Qt.PointingHandCursor }
                                                        anchors.fill: parent; anchors.leftMargin: 42
                                                        onClicked: {
                                                            itemPreview.ownerKey = heroDetailItem.entryKey
                                                            itemPreview.preview = "预览 · " + [modelData.label, modelData.title, modelData.reason].filter(Boolean).join(" · ")
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
