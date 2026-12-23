import QtQuick

Item {
    id: posterRoot

    required property var tokens
    required property var stage
    property Item backdropSource: null

    readonly property var parsedModel: stage.parsedEntriesModel
    readonly property int entryCount: parsedModel.count

    function getActiveEntry() {
        var idx = parsedModel.selectedEntryIndex;
        if (idx < 0 && parsedModel.count > 0) idx = 0;
        if (idx < 0) return null;
        return {
            entryKey: stage.selectedEntryKey,
            index: idx
        };
    }

    // State 0: Empty Optical Welcome Stage (eliminates legacy giant empty white textbox)
    Item {
        visible: posterRoot.entryCount === 0
        anchors.fill: parent

        Column {
            anchors.centerIn: parent
            anchors.verticalCenterOffset: 24
            width: Math.min(760, parent.width - 48)
            spacing: 22

            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: "光学媒体工作台"
                color: tokens.textPrimary
                font.family: tokens.fontFamily
                font.pixelSize: tokens.typePoster
                font.weight: Font.DemiBold
            }

            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                text: "单条命令坞裂变为多媒体海报舞台、光轴网盘分栏、能量波形队列与时间胶片档案"
                color: tokens.textSecondary
                font.family: tokens.fontFamily
                font.pixelSize: tokens.typeBody
            }

            // Quick Interactive Showcase Chips
            Flow {
                width: parent.width
                spacing: 10
                anchors.horizontalCenter: parent.horizontalCenter

                Repeater {
                    model: [
                        { id: "bili-parts", title: "B站 3P 分集舞台", role: "src-bilibili" },
                        { id: "youtube-playlist", title: "YouTube 播放列表与进行中波形", role: "src-youtube" },
                        { id: "pan-quark", title: "夸克网盘三栏光轴", role: "src-quark" },
                        { id: "queue-failed-retry", title: "失败诊断与配额重试", role: "src-baidu" },
                        { id: "queue-verified", title: "校验通过与时间胶片历史", role: "src-pan123" }
                    ]

                    delegate: Rectangle {
                        required property var modelData
                        width: chipRow.width + 26
                        height: 38
                        radius: 19
                        color: chipHover.containsMouse
                               ? Qt.rgba(tokens.sourceColor(modelData.role).r, tokens.sourceColor(modelData.role).g, tokens.sourceColor(modelData.role).b, 0.22)
                               : tokens.cardSurface
                        border.width: 1
                        border.color: chipHover.containsMouse ? tokens.sourceColor(modelData.role) : tokens.borderHairline

                        Row {
                            id: chipRow
                            anchors.centerIn: parent
                            spacing: 8
                            Rectangle {
                                anchors.verticalCenter: parent.verticalCenter
                                width: 8; height: 8; radius: 4
                                color: tokens.sourceColor(modelData.role)
                            }
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: modelData.title
                                color: tokens.textPrimary
                                font.family: tokens.fontFamily
                                font.pixelSize: tokens.typeMeta
                            }
                        }

                        MouseArea {
                            id: chipHover
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                stage.loadFixture(modelData.id);
                                if (modelData.id.indexOf("pan-") === 0) stage.navigate("pan");
                                else if (modelData.id.indexOf("queue-") === 0) stage.navigate("queue");
                            }
                        }
                    }
                }
            }

            // Recent Filmstrip Cards (up to 3)
            Row {
                visible: stage.historyArchiveModel.visibleCount > 0
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 14

                Repeater {
                    model: stage.historyArchiveModel

                    delegate: Rectangle {
                        required property string historyId
                        required property string sourceLabel
                        required property string displayTitle
                        required property string statusText
                        required property int index

                        visible: index < 3
                        width: visible ? 220 : 0
                        height: visible ? 72 : 0
                        radius: tokens.radiusContent
                        color: tokens.cardSurface
                        border.width: 1
                        border.color: tokens.borderHairline

                        Column {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 4
                            Text {
                                text: sourceLabel + " · 最近记录"
                                color: tokens.focusRing
                                font.family: tokens.fontFamily
                                font.pixelSize: tokens.typeMicro
                            }
                            Text {
                                width: parent.width
                                text: displayTitle
                                color: tokens.textPrimary
                                font.family: tokens.fontFamily
                                font.pixelSize: tokens.typeMeta
                                font.weight: Font.DemiBold
                                elide: Text.ElideRight
                            }
                            Text {
                                text: statusText
                                color: tokens.textMuted
                                font.family: tokens.fontFamily
                                font.pixelSize: tokens.typeMicro
                            }
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: stage.historyReopen(historyId)
                        }
                    }
                }
            }
        }
    }

    // State 1: Populated Asymmetric Poster Stage + Fission Cards Rail
    Item {
        visible: posterRoot.entryCount > 0
        anchors.fill: parent

        Row {
            anchors.fill: parent
            spacing: 18

            // Left Fission Cards Rail (with isolated Issue tray)
            Rectangle {
                id: fissionRail
                width: posterRoot.width < 1060 ? 256 : 292
                height: parent.height
                radius: tokens.radiusContent
                color: tokens.isContrast ? "#0A0A0A" : Qt.rgba(tokens.stageBg1.r, tokens.stageBg1.g, tokens.stageBg1.b, tokens.isDay ? 0.85 : 0.72)
                border.width: 1
                border.color: tokens.borderHairline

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
                            text: "裂变条卡 (" + parsedModel.readyCount + " 就绪 / " + parsedModel.issueCount + " 隔离)"
                            color: tokens.textSecondary
                            font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMeta
                            font.weight: Font.DemiBold
                            elide: Text.ElideRight
                        }

                        Rectangle {
                            id: batchAllBtn
                            anchors.verticalCenter: parent.verticalCenter
                            width: batchAllLbl.width + 16; height: 26; radius: 13
                            color: "transparent"
                            border.width: 1; border.color: tokens.borderHairline
                            Text {
                                id: batchAllLbl
                                anchors.centerIn: parent
                                text: "批量加单视频"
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

                    ListView {
                        id: entriesList
                        width: parent.width
                        height: parent.height - 38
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
                            color: active
                                   ? Qt.rgba(accent.r, accent.g, accent.b, tokens.isDay ? 0.14 : 0.18)
                                   : (isIssue ? Qt.rgba(tokens.stateError.r, tokens.stateError.g, tokens.stateError.b, 0.08) : tokens.cardSurface)
                            border.width: active ? 2 : 1
                            border.color: active ? accent : (isIssue ? Qt.rgba(tokens.stateError.r, tokens.stateError.g, tokens.stateError.b, 0.45) : tokens.borderHairline)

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
                                            text: isIssue ? "异常隔离 #" + line : sourceLabel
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
                                    text: isIssue ? (issueCode + " · " + statusText) : statusText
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
                width: parent.width - fissionRail.width - 18
                height: parent.height

                // Bind directly to selected row via clean Repeater or helper proxy
                Repeater {
                    model: parsedModel

                    delegate: Item {
                        required property string entryKey
                        required property string sourceLabel
                        required property string displayHost
                        required property string title
                        required property string subtitle
                        required property string status
                        required property string statusText
                        required property string statusLevel
                        required property string mode
                        required property string cardKind
                        required property string coverState
                        required property string coverKey
                        required property string accentRole
                        required property int durationMs
                        required property bool isLive
                        required property string platform
                        required property string author
                        required property string published
                        required property var qualities
                        required property int selectedCount
                        required property string selectionSummary
                        required property var subItems
                        required property string passwordState
                        required property string passwordLabel
                        required property bool canEnqueue
                        required property bool canReopen
                        required property bool active

                        visible: active
                        anchors.fill: parent

                        readonly property color entryAccent: tokens.sourceColor(accentRole)
                        readonly property bool verticalArt: mode === "gallery" || mode === "xiaohongshu" || mode === "instagram"

                        Flickable {
                            id: stageScroll
                            anchors.fill: parent
                            contentWidth: width
                            contentHeight: stageCol.implicitHeight + 12
                            clip: true

                            Column {
                                id: stageCol
                                width: stageScroll.width
                                spacing: 18

                                // 62 : 38 Hero Split Card
                                Row {
                                    width: parent.width
                                    spacing: 22

                                    // 62% Hero Poster Art Canvas (never collapses even if coverState == failed/empty)
                                    Rectangle {
                                        id: posterFrame
                                        width: Math.round((parent.width - 22) * (verticalArt ? 0.42 : 0.56))
                                        height: verticalArt ? Math.min(340, width * 1.15) : Math.min(320, Math.round(width * 0.5625))
                                        radius: tokens.radiusContent
                                        clip: true
                                        color: tokens.stageBg2
                                        border.width: 1
                                        border.color: Qt.rgba(entryAccent.r, entryAccent.g, entryAccent.b, 0.45)

                                        Image {
                                            id: heroImg
                                            anchors.fill: parent
                                            visible: coverState === "ready" && coverKey.length > 0 && status === Image.Ready
                                            source: (coverKey.length > 0 && coverState === "ready") ? ("image://stage/poster/" + coverKey) : ""
                                            fillMode: Image.PreserveAspectCrop
                                            asynchronous: true
                                            cache: true
                                        }

                                        // Clean architectural fallback when cover unavailable / failed
                                        Item {
                                            anchors.fill: parent
                                            visible: !heroImg.visible

                                            Rectangle {
                                                anchors.fill: parent
                                                gradient: Gradient {
                                                    GradientStop { position: 0.0; color: Qt.rgba(entryAccent.r, entryAccent.g, entryAccent.b, 0.34) }
                                                    GradientStop { position: 1.0; color: tokens.stageBg2 }
                                                }
                                            }
                                            Column {
                                                anchors.centerIn: parent
                                                spacing: 8
                                                Text {
                                                    anchors.horizontalCenter: parent.horizontalCenter
                                                    text: sourceLabel
                                                    color: entryAccent
                                                    font.family: tokens.fontFamily
                                                    font.pixelSize: tokens.typeDisplay
                                                    font.weight: Font.Bold
                                                }
                                                Text {
                                                    anchors.horizontalCenter: parent.horizontalCenter
                                                    text: coverState === "failed" ? "封面未取回 · 已退守来源主色" : displayHost
                                                    color: tokens.textSecondary
                                                    font.family: tokens.fontFamily
                                                    font.pixelSize: tokens.typeMeta
                                                }
                                            }
                                        }

                                        // Duration + Source Overlay Badges on Poster
                                        Rectangle {
                                            anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 12
                                            width: badgeTxt.width + 20; height: 26; radius: 13
                                            color: "#BF090D18"
                                            border.width: 1; border.color: Qt.rgba(entryAccent.r, entryAccent.g, entryAccent.b, 0.65)
                                            Text {
                                                id: badgeTxt
                                                anchors.centerIn: parent
                                                text: sourceLabel + (platform ? " · " + platform : "")
                                                color: entryAccent
                                                font.family: tokens.fontFamily
                                                font.pixelSize: tokens.typeMeta
                                                font.weight: Font.Bold
                                            }
                                        }

                                        Rectangle {
                                            visible: durationMs > 0
                                            anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 12
                                            width: durTxt.width + 18; height: 24; radius: 12
                                            color: "#CC070B14"
                                            Text {
                                                id: durTxt
                                                anchors.centerIn: parent
                                                text: tokens.formatDuration(durationMs)
                                                color: "#F5F7FA"
                                                font.family: tokens.fontFamily
                                                font.pixelSize: tokens.typeMeta
                                                font.features: ({ "tnum": 1 })
                                            }
                                        }
                                    }

                                    // 38% Editorial Metadata + Primary Actions
                                    Column {
                                        width: parent.width - posterFrame.width - 22
                                        spacing: 12

                                        Text {
                                            width: parent.width
                                            text: title.length > 0 ? title : displayHost
                                            color: tokens.textPrimary
                                            font.family: tokens.fontFamily
                                            font.pixelSize: tokens.typePoster
                                            font.weight: Font.DemiBold
                                            lineHeight: 1.15
                                            maximumLineCount: 2
                                            wrapMode: Text.Wrap
                                            elide: Text.ElideRight
                                        }

                                        Text {
                                            width: parent.width
                                            text: subtitle
                                            color: tokens.textSecondary
                                            font.family: tokens.fontFamily
                                            font.pixelSize: tokens.typeMeta
                                            wrapMode: Text.Wrap
                                        }

                                        Rectangle {
                                            width: parent.width
                                            height: statusLbl.implicitHeight + 14
                                            radius: tokens.radiusControl
                                            color: Qt.rgba(tokens.statusColor(statusLevel).r, tokens.statusColor(statusLevel).g, tokens.statusColor(statusLevel).b, 0.14)
                                            border.width: 1
                                            border.color: Qt.rgba(tokens.statusColor(statusLevel).r, tokens.statusColor(statusLevel).g, tokens.statusColor(statusLevel).b, 0.40)

                                            Text {
                                                id: statusLbl
                                                anchors.fill: parent
                                                anchors.margins: 7
                                                text: statusText
                                                color: tokens.textPrimary
                                                font.family: tokens.fontFamily
                                                font.pixelSize: tokens.typeMeta
                                                wrapMode: Text.Wrap
                                            }
                                        }

                                        // Quality Pills Preview
                                        Flow {
                                            width: parent.width
                                            spacing: 6
                                            visible: qualities && qualities.length > 0

                                            Repeater {
                                                model: qualities || []
                                                delegate: Rectangle {
                                                    required property var modelData
                                                    width: qLbl.width + 18; height: 26; radius: 13
                                                    color: Number(modelData.value) === Number(stage.params.qualityHeight)
                                                           ? Qt.rgba(tokens.focusRing.r, tokens.focusRing.g, tokens.focusRing.b, 0.24)
                                                           : tokens.cardSurface
                                                    border.width: 1
                                                    border.color: Number(modelData.value) === Number(stage.params.qualityHeight) ? tokens.focusRing : tokens.borderHairline
                                                    Text {
                                                        id: qLbl
                                                        anchors.centerIn: parent
                                                        text: modelData.label + (modelData.sizeBytes >= 0 ? (" · " + tokens.formatBytes(modelData.sizeBytes)) : "")
                                                        color: tokens.textPrimary
                                                        font.family: tokens.fontFamily
                                                        font.pixelSize: tokens.typeMicro
                                                        font.features: ({ "tnum": 1 })
                                                    }
                                                    MouseArea {
                                                        anchors.fill: parent
                                                        cursorShape: Qt.PointingHandCursor
                                                        onClicked: stage.updateParams({ "qualityHeight": Number(modelData.value) })
                                                    }
                                                }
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
                                                        color: tokens.isDay ? "#FFFFFF" : "#07101F"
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

                                        // Primary Stage CTAs
                                        Row {
                                            width: parent.width
                                            spacing: 10

                                            Rectangle {
                                                id: enqueueBtn
                                                visible: canEnqueue || (subItems && subItems.length > 0)
                                                width: 148; height: 40; radius: 20
                                                color: stage.canEnqueueSelected ? entryAccent : tokens.cardSurface
                                                opacity: stage.canEnqueueSelected ? 1.0 : 0.48
                                                scale: enqMouse.pressed ? 0.96 : 1.0
                                                Behavior on scale {
                                                    enabled: !tokens.isSafe
                                                    SpringAnimation { spring: 5.0; damping: 0.40 }
                                                }

                                                Text {
                                                    anchors.centerIn: parent
                                                    text: (subItems && subItems.length > 0)
                                                          ? ("加入队列 (" + selectedCount + ")")
                                                          : "加入队列"
                                                    color: stage.canEnqueueSelected ? "#0B1020" : tokens.textMuted
                                                    font.family: tokens.fontFamily
                                                    font.pixelSize: tokens.typeBody
                                                    font.weight: Font.Bold
                                                    font.features: ({ "tnum": 1 })
                                                }

                                                MouseArea {
                                                    id: enqMouse
                                                    anchors.fill: parent
                                                    enabled: stage.canEnqueueSelected
                                                    cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                                    onClicked: stage.enqueueEntry(entryKey)
                                                }
                                            }

                                            Rectangle {
                                                visible: canReopen
                                                width: 144; height: 40; radius: 20
                                                color: entryAccent
                                                Text {
                                                    anchors.centerIn: parent
                                                    text: "打开光轴网盘浏览"
                                                    color: "#0B1020"
                                                    font.family: tokens.fontFamily
                                                    font.pixelSize: tokens.typeMeta
                                                    font.weight: Font.Bold
                                                }
                                                MouseArea {
                                                    anchors.fill: parent
                                                    cursorShape: Qt.PointingHandCursor
                                                    onClicked: stage.openInPan(entryKey)
                                                }
                                            }

                                            Rectangle {
                                                width: 96; height: 40; radius: 20
                                                color: tokens.cardSurface
                                                border.width: 1; border.color: tokens.borderHairline
                                                Text {
                                                    anchors.centerIn: parent
                                                    text: "参数调节"
                                                    color: tokens.textPrimary
                                                    font.family: tokens.fontFamily
                                                    font.pixelSize: tokens.typeMeta
                                                    font.weight: Font.DemiBold
                                                }
                                                MouseArea {
                                                    anchors.fill: parent
                                                    cursorShape: Qt.PointingHandCursor
                                                    onClicked: stage.toggleInspector()
                                                }
                                            }
                                        }
                                    }
                                }

                                // SubItems Episode / Collection / Gallery Selection Filmstrip
                                Rectangle {
                                    visible: subItems && subItems.length > 0
                                    width: parent.width
                                    height: subCol.implicitHeight + 24
                                    radius: tokens.radiusContent
                                    color: tokens.isContrast ? "#0A0A0A" : Qt.rgba(tokens.stageBg1.r, tokens.stageBg1.g, tokens.stageBg1.b, tokens.isDay ? 0.88 : 0.72)
                                    border.width: 1
                                    border.color: tokens.borderHairline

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
                                                text: "选集与分项（" + (selectionSummary || "可选多项") + "）"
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

                                        // SubItems Interactive Grid
                                        Flow {
                                            width: parent.width
                                            spacing: 8

                                            Repeater {
                                                model: subItems || []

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
                                                           ? Qt.rgba(entryAccent.r, entryAccent.g, entryAccent.b, tokens.isDay ? 0.14 : 0.18)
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
                                                                color: "#0B1020"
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
                                                                    text: modelData.durationMs > 0 ? tokens.formatDuration(modelData.durationMs) : ""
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

                                                    MouseArea {
                                                        anchors.fill: parent
                                                        enabled: isSel
                                                        cursorShape: isSel ? Qt.PointingHandCursor : Qt.ForbiddenCursor
                                                        onClicked: stage.setSubItemChecked(entryKey, modelData.itemKey, !isChk)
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
