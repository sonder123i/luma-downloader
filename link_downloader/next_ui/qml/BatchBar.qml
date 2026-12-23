import QtQuick

// B4 batch options (L-19/L-20/L-21/L-23/L-28).
//
// Self-contained: reads stage.params / stage.batchPanel / stage.galleryPlan()
// when the shared controller is wired (isolated B4 copy patch), and falls back
// to plain updateParams() so quality-limit, naming, conflict and live presets
// work on the main tree today.  Sections that need controller slots show their
// reason instead of pretending to work.
Column {
    id: root
    objectName: "batchBar"

    required property var tokens
    required property var stage
    property var entry: ({})
    property int entryCount: 1
    readonly property bool singleGallery: Boolean(entry && entry.mode === "gallery" && entryCount <= 1)
    onEntryChanged: {
        if (singleGallery && wiredGallery)
            tab = "gallery"
    }
    Component.onCompleted: {
        if (singleGallery && wiredGallery)
            tab = "gallery"
    }

    readonly property var p: (stage && stage.params) ? stage.params : ({})
    readonly property var panel: (stage && typeof stage.batchPanel !== "undefined" && stage.batchPanel) ? stage.batchPanel : ({})
    readonly property var report: (stage && typeof stage.batchReport !== "undefined" && stage.batchReport) ? stage.batchReport : ({})
    readonly property bool wiredBatch: !!(stage && typeof stage.addAllReadyBatch === "function")
    readonly property bool wiredBili: !!(stage && typeof stage.setBiliBatch === "function")
    readonly property bool wiredGallery: !!(stage && typeof stage.galleryPlan === "function")
    readonly property int limit: {
        var v = Number(p.heightLimit || 0)
        return isFinite(v) ? v : 0
    }
    readonly property string template: String(p.namingTemplate || "")
    readonly property string conflict: String(p.conflict || "rename")
    property string tab: "options"
    property string actionNote: ""
    property string galleryChoice: "all"
    property int galleryRevision: 0
    Connections {
        target: root.stage
        ignoreUnknownSignals: true
        function onGalleryFormatChanged() { root.galleryRevision++ }
    }
    readonly property var gallery: (wiredGallery && galleryRevision >= 0) ? stage.galleryPlan(galleryChoice) : ({})
    readonly property var bili: (stage && typeof stage.biliBatch !== "undefined" && stage.biliBatch) ? stage.biliBatch : ({})
    readonly property var liveSeconds: Number(p.liveSeconds || 300)

    width: 380
    spacing: 8

    component SectionTitle: Text {
        width: parent.width
        color: root.tokens.textSecondary
        font.family: root.tokens.fontFamily
        font.pixelSize: root.tokens.typeMeta
        font.weight: Font.DemiBold
        wrapMode: Text.Wrap
    }
    component Hint: Text {
        width: parent.width
        color: root.tokens.textMuted
        font.family: root.tokens.fontFamily
        font.pixelSize: root.tokens.typeMicro
        wrapMode: Text.Wrap
    }
    component Chip: Rectangle {
        id: chip
        property string label: ""
        property bool selected: false
        signal clicked()
        width: chipLabel.implicitWidth + 22
        height: 30
        radius: 15
        color: selected ? tokens.focusRing : tokens.stageBg2
        border.width: 1
        border.color: selected ? tokens.focusRing : tokens.borderHairline
        opacity: enabled ? 1.0 : 0.45
        Text {
            id: chipLabel
            anchors.centerIn: parent
            text: chip.label
            color: chip.selected ? tokens.actionText : tokens.textPrimary
            font.family: tokens.fontFamily
            font.pixelSize: tokens.typeMicro
            font.weight: Font.DemiBold
        }
        MouseArea {
            anchors.fill: parent
            enabled: chip.enabled
            cursorShape: chip.enabled ? Qt.PointingHandCursor : Qt.ForbiddenCursor
            onClicked: chip.clicked()
        }
    }

    Row {
        width: parent.width
        spacing: 6
        Chip {
            objectName: "batchTab_options"
            label: "批量选项"
            selected: root.tab === "options"
            onClicked: root.tab = "options"
        }
        Chip {
            objectName: "batchTab_bili"
            label: "B 站批量"
            enabled: root.wiredBili
            selected: root.tab === "bili"
            onClicked: if (root.wiredBili) root.tab = "bili"
        }
        Chip {
            objectName: "batchTab_gallery"
            label: "图集补下"
            enabled: root.wiredGallery
            selected: root.tab === "gallery"
            onClicked: if (root.wiredGallery) { root.tab = "gallery"; root.galleryRevision++ }
        }
    }

    // ---------------------------------------------------------------- options
    Column {
        visible: root.tab === "options"
        width: parent.width
        spacing: 8

        SectionTitle { text: "批量画质上限" }
        Flow {
            width: parent.width
            spacing: 6
            Repeater {
                model: [
                    { value: 0, label: "各自最佳" },
                    { value: 2160, label: "≤2160P" },
                    { value: 1440, label: "≤1440P" },
                    { value: 1080, label: "≤1080P" },
                    { value: 720, label: "≤720P" },
                    { value: 480, label: "≤480P" },
                    { value: 360, label: "≤360P" }
                ]
                delegate: Chip {
                    required property var modelData
                    objectName: "batchHeight_" + modelData.value
                    label: modelData.label
                    enabled: root.wiredBatch
                    selected: root.limit === Number(modelData.value)
                    onClicked: if (root.wiredBatch) root.stage.updateParams({ "heightLimit": Number(modelData.value) })
                }
            }
        }
        Hint {
            objectName: "batchHeightNote"
            text: root.wiredBatch
                  ? (root.limit > 0
                     ? ("批量入队不超过 " + root.limit + "P；无匹配档位会跳过并说明，单条加入不受上限影响。")
                     : "各自最佳：批量入队不限制清晰度，单条加入不受上限影响。")
                  : "批量画质不可用，请为每条视频单独选择画质。"
        }

        SectionTitle { text: "批量命名与重名" }
        Flow {
            width: parent.width
            spacing: 6
            Repeater {
                model: [
                    { value: "", label: "原始命名" },
                    { value: "{index} - {title}", label: "{index} - {title}" },
                    { value: "{collection} - {index} - {title}", label: "合集 - 序号 - 标题" },
                    { value: "{author} - {title}", label: "作者 - 标题" }
                ]
                delegate: Chip {
                    required property var modelData
                    required property int index
                    objectName: "batchTemplate_" + index
                    label: modelData.label
                    selected: root.template === String(modelData.value)
                    onClicked: root.stage.updateParams({ "namingTemplate": String(modelData.value) })
                }
            }
        }
        Flow {
            width: parent.width
            spacing: 6
            Chip {
                objectName: "batchConflict_rename"
                label: "重名自动改名"
                selected: root.conflict === "rename"
                onClicked: root.stage.updateParams({ "conflict": "rename" })
            }
            Chip {
                objectName: "batchConflict_skip"
                label: "重名跳过"
                selected: root.conflict === "skip"
                onClicked: root.stage.updateParams({ "conflict": "skip" })
            }
        }
        Hint {
            objectName: "batchPreview"
            visible: text.length > 0
            text: {
                if (!root.panel || !root.panel.previewNames) return ""
                var names = root.panel.previewNames.names || []
                var count = Number(root.panel.previewNames.count || 0)
                if (!names.length) return count ? "没有可预览的成品名" : ""
                return "命名示例：" + names.join("　·　") + "（共 " + count + " 项）"
            }
        }
        Flow {
            width: parent.width
            spacing: 6
            Chip {
                objectName: "batchEnqueue"
                label: "批量入队"
                enabled: root.wiredBatch
                selected: root.wiredBatch
                onClicked: if (root.wiredBatch) root.stage.addAllReadyBatch()
            }
            Chip {
                objectName: "batchClearLimit"
                label: "取消上限"
                visible: root.limit > 0
                onClicked: root.stage.updateParams({ "heightLimit": 0 })
            }
        }
        Hint {
            objectName: "batchModeNote"
            text: root.wiredBatch
                  ? "批量入队只加入完整视频（与经典一致），合集/多 P/直播/网盘跳过并列出原因。"
                  : "批量入队不可用，请逐条确认后加入队列。"
        }
        Hint {
            objectName: "batchActionNote"
            visible: text.length > 0
            color: root.tokens.stateWarning
            text: root.actionNote
        }
        Hint {
            objectName: "batchPlanNote"
            visible: text.length > 0
            color: root.tokens.textSecondary
            text: {
                if (!root.panel || !root.panel.plan) return ""
                var plan = root.panel.plan
                var parts = []
                var skipped = plan.skipped || []
                for (var i = 0; i < skipped.length; i++)
                    parts.push(String(skipped[i].reason) + " " + Number(skipped[i].count))
                return "可批量入队 " + Number(plan.eligibleCount || 0) + " 条" +
                       (parts.length ? " · 将跳过：" + parts.join("、") : "")
            }
        }
        Hint {
            objectName: "batchResult"
            visible: text.length > 0
            color: root.tokens.textPrimary
            text: (root.report && root.report.summary) ? String(root.report.summary) : ""
        }

        SectionTitle { visible: !root.singleGallery; text: "直播定时录制时长" }
        Flow {
            visible: !root.singleGallery
            width: parent.width
            spacing: 6
            Repeater {
                model: [
                    { sec: 60, label: "1 分钟" }, { sec: 300, label: "5 分钟" },
                    { sec: 900, label: "15 分钟" }, { sec: 1800, label: "30 分钟" },
                    { sec: 3600, label: "60 分钟" }, { sec: 7200, label: "120 分钟" },
                    { sec: 10800, label: "180 分钟" }, { sec: 21600, label: "360 分钟" }
                ]
                delegate: Chip {
                    required property var modelData
                    objectName: "livePreset_" + modelData.sec
                    label: modelData.label
                    selected: root.liveSeconds === Number(modelData.sec)
                    onClicked: {
                        root.actionNote = ""
                        if (!root.stage.updateParams({ "liveSeconds": Number(modelData.sec) }))
                            root.actionNote = "直播时长未保存，请检查分钟数。"
                    }
                }
            }
        }
        Hint {
            visible: !root.singleGallery
            objectName: "livePresetNote"
            text: "仅公开直播且已确认真实直播元信息后可用；分钟数须为 1–360 的整数。"
        }
    }

    // ---------------------------------------------------------------- bili
    Column {
        visible: root.tab === "bili" && root.wiredBili
        width: parent.width
        spacing: 8
        SectionTitle { text: "B 站批量设置（逐集解析）" }
        Hint {
            objectName: "biliBatchNote"
            text: root.wiredBili
                  ? "适用于 B 站合集/分 P 与批量入队的 B 站单视频；非 B 站条目不受影响。字幕语言按每集独立解析。"
                  : "当前无法批量设置，请单独选择分集。"
        }
        Flow {
            width: parent.width
            spacing: 6
            Repeater {
                model: [
                    { key: "codec", value: "", label: "编码自动" },
                    { key: "codec", value: "h264", label: "H.264" },
                    { key: "codec", value: "hevc", label: "H.265" },
                    { key: "codec", value: "av1", label: "AV1" }
                ]
                delegate: Chip {
                    required property var modelData
                    objectName: "biliBatch_codec_" + (modelData.value || "auto")
                    label: modelData.label
                    enabled: root.wiredBili
                    selected: String(root.bili.codec || "") === String(modelData.value)
                    onClicked: root.stage.setBiliBatch({ "codec": modelData.value })
                }
            }
        }
        Flow {
            width: parent.width
            spacing: 6
            Repeater {
                model: [
                    { value: "", label: "不下载字幕" },
                    { value: "zh", label: "中文(人工优先)" },
                    { value: "en", label: "英文" },
                    { value: "ja", label: "日文" },
                    { value: "any", label: "任意语言" }
                ]
                delegate: Chip {
                    required property var modelData
                    objectName: "biliBatch_lang_" + (modelData.value || "none")
                    label: modelData.label
                    enabled: root.wiredBili
                    selected: String(root.bili.language || "") === String(modelData.value)
                    onClicked: root.stage.setBiliBatch({ "language": modelData.value })
                }
            }
        }
        Flow {
            width: parent.width
            spacing: 6
            Repeater {
                model: [
                    { value: "", label: "不下载弹幕" },
                    { value: "xml", label: "原始 XML" },
                    { value: 10, label: "ASS 10%" },
                    { value: 25, label: "ASS 25%" },
                    { value: 50, label: "ASS 50%" },
                    { value: 75, label: "ASS 75%" },
                    { value: 100, label: "ASS 100%" }
                ]
                delegate: Chip {
                    required property var modelData
                    objectName: "biliBatch_danmaku_" + String(modelData.value)
                    label: modelData.label
                    enabled: root.wiredBili
                    selected: String(root.bili.danmaku === undefined ? "" : root.bili.danmaku) === String(modelData.value)
                    onClicked: root.stage.setBiliBatch({ "danmaku": modelData.value })
                }
            }
        }
        Flow {
            width: parent.width
            spacing: 6
            Repeater {
                model: [
                    { key: "embed", label: "内嵌字幕 MKV" },
                    { key: "cover", label: "附封面" },
                    { key: "audio", label: "另存原音轨" },
                    { key: "skip", label: "跳过已校验主视频" }
                ]
                delegate: Chip {
                    required property var modelData
                    objectName: "biliBatch_toggle_" + modelData.key
                    label: modelData.label
                    enabled: root.wiredBili
                    selected: Boolean(root.bili[modelData.key])
                    onClicked: root.stage.setBiliBatch({ "toggle": modelData.key, "value": !Boolean(root.bili[modelData.key]) })
                }
            }
        }
        Hint {
            objectName: "biliBatchSummary"
            color: root.tokens.textPrimary
            text: {
                var b = root.bili || {}
                var on = []
                for (var k in b) if (b[k] && k !== "embedded_at") on.push(k)
                return on.length ? "已启用：" + on.join("、") : "未启用 B 站批量设置。"
            }
        }
    }

    // ---------------------------------------------------------------- gallery
    Column {
        visible: root.tab === "gallery" && root.wiredGallery
        width: parent.width
        spacing: 8
        SectionTitle { text: "图集批量补下" }
        Hint {
            objectName: "galleryBatchNote"
            text: root.wiredGallery
                  ? "仅补缺：已保存（文件指纹一致）与队列中的项目会跳过，确认前不修改队列。"
                  : "暂时无法批量下载图集。"
        }
        Flow {
            width: parent.width
            spacing: 6
            Repeater {
                model: [
                    { value: "checked", label: "仅已勾选" },
                    { value: "all", label: "全部媒体" },
                    { value: "image", label: "仅图片" },
                    { value: "live", label: "仅实况视频" },
                    { value: "audio", label: "仅背景音乐" }
                ]
                delegate: Chip {
                    required property var modelData
                    objectName: "galleryChoice_" + modelData.value
                    label: modelData.label
                    enabled: root.wiredGallery
                    selected: root.galleryChoice === modelData.value
                    onClicked: { root.galleryChoice = modelData.value; root.galleryRevision++ }
                }
            }
        }
        Hint {
            objectName: "galleryCounts"
            visible: root.wiredGallery
            color: root.tokens.textPrimary
            text: {
                var g = root.gallery || {}
                var c = g.counts || {}
                return "待下载 " + Number(c.missing || 0) + " · 已保存 " + Number(c.saved || 0) +
                       " · 队列中 " + Number(c.active || 0) + " · 重复 " + Number(c.duplicate || 0) +
                       " · 无效 " + Number(c.invalid || 0) + " · 本批后剩余 " + Number(g.remaining || 0)
            }
        }
        Chip {
            objectName: "galleryBatchSubmit"
            label: "补下缺失项" + (root.wiredGallery && root.gallery && Number(root.gallery.itemsCount || 0) > 0
                                  ? "（" + Number(root.gallery.itemsCount) + "）" : "")
            enabled: !!(root.wiredGallery && root.gallery && Number(root.gallery.itemsCount || 0) > 0)
            selected: enabled
            onClicked: { root.stage.gallerySubmit(root.galleryChoice); root.galleryRevision++ }
        }
    }
}
