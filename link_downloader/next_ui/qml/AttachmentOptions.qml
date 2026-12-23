import QtQuick

// Independent attachment options control (F-02 / F-06).
//
// The component is self-contained: it only reads ``stage.params`` and
// ``stage.paramOptions.attachments`` (built by attachment_parity) and writes
// through ``stage.updateParams``.  It can be embedded in InspectorPod or
// loaded standalone for verification without touching the shared QML tree.
Column {
    id: root
    objectName: "attachmentOptions"

    required property var tokens
    required property var stage

    readonly property var p: (stage && stage.params) ? stage.params : ({})
    readonly property var opts: (stage && stage.paramOptions) ? stage.paramOptions : ({})
    readonly property var fallbackOptions: ({
        "visible": false,
        "mode": "other",
        "outputMode": "other",
        "title": "附件",
        "note": "附件选项尚未接入。",
        "cover": {"visible": false, "enabled": false, "reason": "", "checked": false, "label": "附封面"},
        "subtitle": {"visible": false, "enabled": false, "reason": "", "checked": false,
                     "label": "附字幕", "tracks": [], "tracksVisible": false, "track": ""},
        "danmaku": {"visible": false, "enabled": false, "reason": "", "checked": false, "label": "附弹幕"},
        "embed": {"visible": false, "enabled": false, "reason": "", "checked": false,
                  "label": "内嵌字幕 MKV"},
        "area": {"visible": false, "enabled": false, "reason": "", "value": 100,
                 "choices": [], "label": "弹幕显示区域"},
        "issues": []
    })
    readonly property var ao: (opts && opts.attachments && typeof opts.attachments === "object")
                              ? opts.attachments : fallbackOptions

    width: 360
    spacing: 8
    visible: Boolean(ao && ao.visible !== false)

    function effectiveTrack() {
        var sub = (ao && ao.subtitle) ? ao.subtitle : ({})
        var tracks = sub.tracks || []
        var current = String(p.subtitleTrack || "")
        for (var i = 0; i < tracks.length; i++) {
            if (String(tracks[i].value) === current) return current
        }
        if (sub.track) return String(sub.track)
        return tracks.length ? String(tracks[0].value) : ""
    }

    function toggle(field, next) {
        var patch = {}
        patch[field] = Boolean(next)
        if (field === "withSubtitle" && next) {
            var track = effectiveTrack()
            if (track) patch["subtitleTrack"] = track
        }
        if (field === "embedSubtitle" && next) {
            patch["withSubtitle"] = true
            var embedTrack = effectiveTrack()
            if (embedTrack) patch["subtitleTrack"] = embedTrack
        }
        stage.updateParams(patch)
    }

    function selectTrack(value) {
        stage.updateParams({"subtitleTrack": String(value)})
    }

    function selectArea(value) {
        stage.updateParams({"danmakuArea": Number(value)})
    }

    function reasonText() {
        var out = []
        var o = ao || {}
        if (o.cover && o.cover.visible && !o.cover.enabled && o.cover.reason)
            out.push("封面：" + o.cover.reason)
        if (o.subtitle && o.subtitle.visible && !o.subtitle.enabled && o.subtitle.reason)
            out.push("字幕：" + o.subtitle.reason)
        if (o.danmaku && o.danmaku.visible && !o.danmaku.enabled && o.danmaku.reason)
            out.push("弹幕：" + o.danmaku.reason)
        if (o.embed && o.embed.visible && !o.embed.enabled && o.embed.reason)
            out.push("内嵌字幕：" + o.embed.reason)
        if (o.area && o.area.visible && !o.area.enabled && o.area.reason)
            out.push("弹幕区域：" + o.area.reason)
        var issues = o.issues || []
        for (var i = 0; i < issues.length; i++) {
            if (issues[i] && issues[i].reason && out.indexOf(String(issues[i].reason)) < 0)
                out.push(String(issues[i].reason))
        }
        return out.join(" · ")
    }

    component OptionToggle: Rectangle {
        id: toggleRoot
        required property var tokensRef
        required property var info
        required property string field
        readonly property bool checked: Boolean(root.p[field])
        readonly property bool canUse: Boolean(info && info.enabled)
        readonly property string label: (info && info.label) ? String(info.label) : ""
        visible: Boolean(info && info.visible)
        width: Math.min(root.width, Math.ceil(labelMetrics.advanceWidth) + 52)
        height: 34
        radius: 17
        color: checked ? tokensRef.focusRing : tokensRef.stageBg2
        border.width: 1
        border.color: checked ? tokensRef.focusRing : tokensRef.borderHairline
        opacity: canUse ? 1.0 : 0.45
        enabled: canUse
        Accessible.name: label

        TextMetrics {
            id: labelMetrics
            font.family: toggleRoot.tokensRef.fontFamily
            font.pixelSize: toggleRoot.tokensRef.typeMeta
            font.weight: Font.DemiBold
            text: toggleRoot.label
        }

        Rectangle {
            id: mark
            anchors.left: parent.left
            anchors.leftMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            width: 16
            height: 16
            radius: 4
            color: toggleRoot.checked ? toggleRoot.tokensRef.actionText : "transparent"
            border.width: 1
            border.color: toggleRoot.checked ? toggleRoot.tokensRef.actionText
                                             : toggleRoot.tokensRef.borderHairline
            Text {
                anchors.centerIn: parent
                visible: toggleRoot.checked
                text: "✓"
                color: toggleRoot.tokensRef.focusRing
                font.family: toggleRoot.tokensRef.fontFamily
                font.pixelSize: 11
                font.weight: Font.Bold
            }
        }
        Text {
            id: toggleLabel
            anchors.left: mark.right
            anchors.leftMargin: 8
            anchors.right: parent.right
            anchors.rightMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            text: toggleRoot.label
            elide: Text.ElideRight
            color: toggleRoot.checked ? toggleRoot.tokensRef.actionText
                                      : toggleRoot.tokensRef.textPrimary
            font.family: toggleRoot.tokensRef.fontFamily
            font.pixelSize: toggleRoot.tokensRef.typeMeta
            font.weight: Font.DemiBold
        }
        MouseArea {
            anchors.fill: parent
            enabled: toggleRoot.canUse
            cursorShape: toggleRoot.canUse ? Qt.PointingHandCursor : Qt.ForbiddenCursor
            onClicked: root.toggle(toggleRoot.field, !toggleRoot.checked)
        }
    }

    Text {
        width: root.width
        text: (ao && ao.title) ? String(ao.title) : "附件"
        color: tokens.textSecondary
        font.family: tokens.fontFamily
        font.pixelSize: tokens.typeMeta
        font.weight: Font.DemiBold
    }

    Text {
        visible: Boolean(ao && ao.note)
        width: root.width
        text: (ao && ao.note) ? String(ao.note) : ""
        color: tokens.textSecondary
        font.family: tokens.fontFamily
        font.pixelSize: tokens.typeMicro
        wrapMode: Text.Wrap
    }

    Flow {
        width: root.width
        spacing: 6
        OptionToggle {
            objectName: "attach_cover"
            tokensRef: root.tokens
            info: (root.ao && root.ao.cover) ? root.ao.cover : null
            field: "withCover"
        }
        OptionToggle {
            objectName: "attach_subtitle"
            tokensRef: root.tokens
            info: (root.ao && root.ao.subtitle) ? root.ao.subtitle : null
            field: "withSubtitle"
        }
        OptionToggle {
            objectName: "attach_danmaku"
            tokensRef: root.tokens
            info: (root.ao && root.ao.danmaku) ? root.ao.danmaku : null
            field: "withDanmaku"
        }
        OptionToggle {
            objectName: "attach_embed"
            tokensRef: root.tokens
            info: (root.ao && root.ao.embed) ? root.ao.embed : null
            field: "embedSubtitle"
        }
    }

    Column {
        visible: Boolean(root.ao && root.ao.subtitle && root.ao.subtitle.tracksVisible)
        width: root.width
        spacing: 5
        Text {
            text: "字幕轨道"
            color: tokens.textSecondary
            font.family: tokens.fontFamily
            font.pixelSize: tokens.typeMicro
        }
        Flow {
            width: parent.width
            spacing: 6
            Repeater {
                model: (root.ao && root.ao.subtitle && root.ao.subtitle.tracks)
                       ? root.ao.subtitle.tracks : []
                delegate: Rectangle {
                    required property var modelData
                    readonly property bool sel: root.effectiveTrack() === String(modelData.value)
                    readonly property bool canUse: Boolean(root.ao && root.ao.subtitle
                                                           && root.ao.subtitle.enabled)
                    objectName: "attachTrack_" + String(modelData.value)
                    width: trackLabel.implicitWidth + 20
                    height: 30
                    radius: 15
                    color: sel ? tokens.focusRing : tokens.stageBg2
                    border.width: 1
                    border.color: sel ? tokens.focusRing : tokens.borderHairline
                    opacity: canUse ? 1.0 : 0.45
                    enabled: canUse
                    Text {
                        id: trackLabel
                        anchors.centerIn: parent
                        text: String(modelData.label || modelData.value || "")
                        color: sel ? tokens.actionText : tokens.textPrimary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMicro
                        font.weight: Font.DemiBold
                    }
                    MouseArea {
                        anchors.fill: parent
                        enabled: parent.canUse
                        cursorShape: parent.canUse ? Qt.PointingHandCursor : Qt.ForbiddenCursor
                        onClicked: root.selectTrack(modelData.value)
                    }
                }
            }
        }
    }

    Column {
        visible: Boolean(root.ao && root.ao.area && root.ao.area.visible)
        width: root.width
        spacing: 5
        Text {
            text: (root.ao && root.ao.area && root.ao.area.label)
                  ? String(root.ao.area.label) : "弹幕显示区域"
            color: tokens.textSecondary
            font.family: tokens.fontFamily
            font.pixelSize: tokens.typeMicro
        }
        Flow {
            width: parent.width
            spacing: 6
            Repeater {
                model: (root.ao && root.ao.area && root.ao.area.choices)
                       ? root.ao.area.choices : []
                delegate: Rectangle {
                    required property var modelData
                    readonly property real rawValue: Number(root.p.danmakuArea || 0)
                    readonly property bool sel: rawValue === Number(modelData.value)
                        || (rawValue === 0 && Number(modelData.value) === Number(root.ao.area.value))
                    readonly property bool canUse: Boolean(root.ao && root.ao.area
                                                           && root.ao.area.enabled)
                    objectName: "danmakuArea_" + String(modelData.value)
                    width: areaLabel.implicitWidth + 18
                    height: 30
                    radius: 15
                    color: sel ? tokens.focusRing : tokens.stageBg2
                    border.width: 1
                    border.color: sel ? tokens.focusRing : tokens.borderHairline
                    opacity: canUse ? 1.0 : 0.45
                    enabled: canUse
                    Text {
                        id: areaLabel
                        anchors.centerIn: parent
                        text: String(modelData.label || (String(modelData.value) + "%"))
                        color: sel ? tokens.actionText : tokens.textPrimary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMicro
                        font.weight: Font.DemiBold
                    }
                    MouseArea {
                        anchors.fill: parent
                        enabled: parent.canUse
                        cursorShape: parent.canUse ? Qt.PointingHandCursor : Qt.ForbiddenCursor
                        onClicked: root.selectArea(modelData.value)
                    }
                }
            }
        }
    }

    Text {
        visible: reasonText().length > 0
        width: root.width
        text: reasonText()
        color: tokens.textSecondary
        font.family: tokens.fontFamily
        font.pixelSize: tokens.typeMicro
        wrapMode: Text.Wrap
    }
}
