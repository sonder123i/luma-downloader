import QtQuick

// Gallery summary, X GIF/MP4 switch and lazy visible-range thumbnail preview.
// Clicking a thumbnail only opens the large preview and never toggles selection.
Rectangle {
    id: root
    objectName: "galleryParity"

    required property var tokens
    required property var stage
    property var entry: ({})

    readonly property var subs: (entry && entry.subItems) ? entry.subItems : []
    readonly property string entryKey: (entry && entry.entryKey) ? String(entry.entryKey) : ""
    readonly property int imageCount: subs.filter(s => (s.mediaKind || "image") === "image" && s.state !== "failed").length
    readonly property int liveCount: subs.filter(s => s.mediaKind === "live").length
    readonly property int audioCount: subs.filter(s => s.mediaKind === "audio").length
    readonly property int videoCount: subs.filter(s => s.mediaKind === "video").length
    readonly property int invalidCount: subs.filter(s => s.selectable === false).length
    readonly property var gallery: (stage && stage.paramOptions && stage.paramOptions.gallery)
                                   ? stage.paramOptions.gallery : ({})
    readonly property var counts: (gallery && gallery.counts) ? gallery.counts : ({})
    readonly property var thumbs: (stage && stage.galleryThumbs) ? stage.galleryThumbs : ({})

    function requestVisibleThumbs() {
        if (!visible || !entryKey || !thumbStrip.count || !stage || typeof stage.requestGalleryThumbs !== "function")
            return
        const first = Math.max(0, Math.floor(thumbStrip.contentX / 96))
        const last = Math.min(subs.length - 1, Math.ceil((thumbStrip.contentX + thumbStrip.width) / 96))
        const keys = []
        for (let i = first; i <= last; i++) {
            const s = subs[i]
            if (s && s.selectable !== false && s.mediaKind !== "audio" && s.itemKey)
                keys.push(String(s.itemKey))
        }
        if (keys.length) stage.requestGalleryThumbs(entryKey, keys)
    }

    onVisibleChanged: if (visible) Qt.callLater(requestVisibleThumbs)
    onEntryKeyChanged: Qt.callLater(requestVisibleThumbs)

    visible: entry && entry.mode === "gallery"
    width: parent ? parent.width : 360
    height: col.implicitHeight + 24
    radius: tokens.radiusContent
    color: tokens.isContrast ? "#0A0A0A" : tokens.cardSurface
    border.width: 1
    border.color: tokens.borderHairline

    Column {
        id: col
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 12
        spacing: 8
        Text {
            objectName: "galleryKindCounts"
            width: parent.width
            text: "图片 " + root.imageCount + " · 实况 " + root.liveCount +
                  " · 视频 " + root.videoCount + " · 音频 " + root.audioCount +
                  (root.invalidCount ? " · 无效 " + root.invalidCount : "")
            color: tokens.textPrimary
            font.family: tokens.fontFamily
            font.pixelSize: tokens.typeMeta
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }
        Text {
            objectName: "galleryBackfillCounts"
            width: parent.width
            visible: root.counts && Object.keys(root.counts).length > 0
            text: root.counts && Object.keys(root.counts).length > 0
                  ? ("补下统计：待下载 " + Number(root.counts.missing || 0) +
                     " · 已保存 " + Number(root.counts.saved || 0) +
                     " · 队列中 " + Number(root.counts.active || 0) +
                     " · 重复 " + Number(root.counts.duplicate || 0) +
                     " · 无效 " + Number(root.counts.invalid || 0))
                  : ""
            color: tokens.textSecondary
            font.family: tokens.fontFamily
            font.pixelSize: tokens.typeMicro
            wrapMode: Text.Wrap
        }
        // Lazy visible-range thumbnail strip
        ListView {
            id: thumbStrip
            objectName: "galleryThumbStrip"
            visible: root.subs.length > 0
            width: parent.width
            height: 76
            orientation: ListView.Horizontal
            spacing: 8
            clip: true
            model: root.subs
            onContentXChanged: root.requestVisibleThumbs()
            onWidthChanged: root.requestVisibleThumbs()
            onCountChanged: Qt.callLater(root.requestVisibleThumbs)
            delegate: Rectangle {
                id: tile
                required property var modelData
                readonly property string ik: String(modelData.itemKey || "")
                readonly property string kind: String(modelData.mediaKind || "image")
                readonly property var info: root.thumbs[ik] || ({})
                readonly property string st: String(info.state || "idle")
                readonly property string imgUrl: String(info.imageUrl || "")
                objectName: "galleryThumb-" + ik
                width: 88
                height: 72
                radius: 10
                clip: false
                color: (tile.st === "ready" && tile.imgUrl.length > 0) ? "transparent" : tokens.stageBg2
                border.width: (tile.st === "ready" && tile.imgUrl.length > 0) ? 0 : 1
                border.color: st === "failed" ? tokens.stateError : tokens.borderHairline

                RoundedImage {
                    anchors.fill: parent
                    tokens: root.tokens
                    radius: tile.radius
                    visible: tile.st === "ready" && tile.imgUrl.length > 0
                    source: visible ? tile.imgUrl : ""
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                    cache: false
                    frameWidth: 1
                    frameColor: tile.st === "failed" ? tokens.stateError : tokens.borderHairline
                }
                Text {
                    anchors.centerIn: parent
                    width: parent.width - 8
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    visible: tile.st !== "ready"
                    text: tile.kind === "audio" ? "音频" :
                          tile.st === "loading" ? "加载中…" :
                          tile.st === "failed" ? "失败\n点此重试" :
                          ("#" + (modelData.number || ""))
                    color: tile.st === "failed" ? tokens.stateError : tokens.textMuted
                    font.family: tokens.fontFamily
                    font.pixelSize: 11
                }
                MouseArea {
                    anchors.fill: parent
                    z: 2
                    preventStealing: true
                    enabled: modelData.selectable !== false
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        if (tile.st === "failed")
                            root.stage.retryGalleryThumb(root.entryKey, tile.ik)
                        else
                            root.stage.requestGalleryPreview(root.entryKey, tile.ik)
                    }
                }
            }
        }
        Flow {
            width: parent.width
            visible: !!root.entry.animationFormat
            spacing: 6
            Repeater {
                model: ["gif", "mp4"]
                delegate: LinkButton {
                    required property string modelData
                    paletteTokens: root.tokens
                    objectName: "xAnimation-" + modelData
                    text: modelData === "gif" ? "动图 · GIF ≤ 1 MB" : "动图 · 原始 MP4"
                    selected: root.entry.animationFormat === modelData
                    enabled: root.subs.some(s => s.animated && s.selectable)
                    primary: selected
                    soft: !selected
                    onClicked: root.stage.setAnimationFormat(root.entry.entryKey, modelData)
                }
            }
        }
        Text {
            objectName: "galleryNote"
            width: parent.width
            text: "点击缩略图可预览大图（仅预览，不改变勾选）。"
            color: tokens.textMuted
            font.family: tokens.fontFamily
            font.pixelSize: tokens.typeMicro
            wrapMode: Text.Wrap
        }
    }
}
