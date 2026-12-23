import QtQuick
import QtQuick.Templates as T

// Google AI Mode · Aurora Mist (方案 1): a restrained 4-color low-saturation
// mist lives strictly behind the home CommandDock capsule. The only accent
// inside the dock is the high-contrast monochrome primary pill; the brandMark
// and every other surface stay untouched.

Item {
    id: dock
    required property var tokens
    required property var stage
    required property bool welcome
    readonly property bool expanded: stage.commandDockExpanded
    readonly property bool multi: editor.text.indexOf("\n") !== -1
    readonly property bool focused: editor.activeFocus
    readonly property bool hasDraft: editor.text.length > 0 || editor.inputMethodComposing
    width: Math.min(parent.width - 32, welcome ? 740 : 636)
    height: expanded ? 204 : (welcome ? 62 : 56)

    Behavior on width {
        enabled: !tokens.isSafe
        NumberAnimation { duration: tokens.animMsEnter; easing.type: Easing.OutCubic }
    }
    function focusEditor() {
        editor.forceActiveFocus()
        editor.reveal()
    }
    function pasteDraft() {
        focusEditor()
        if (!pasteImage()) editor.paste()
    }
    function pasteImage() {
        if (editor.inputMethodComposing || !stage.clipboardImageDraft) return false
        const draft = stage.clipboardImageDraft()
        if (!draft.handled) return false
        if (draft.text) {
            const start = editor.selectionStart
            const end = editor.selectionEnd
            const before = start && editor.text[start - 1] !== "\n" ? "\n" : ""
            const after = end < editor.length && editor.text[end] !== "\n" ? "\n" : ""
            editor.remove(start, end)
            editor.insert(start, before + draft.text + after)
            editor.reveal()
        }
        return true
    }
    readonly property bool justSubmitted: submitGuard.running
    // Transient condense pulse when Parse is clicked (drives Scheme 1 aurora surge).
    readonly property bool parseSurging: parseSurgeTimer.running
    Timer { id: submitGuard; interval: 350 }
    Timer { id: parseSurgeTimer; interval: 720 }
    function submit() {
        if (editor.inputMethodComposing) return
        if (!editor.text.trim()) {
            focusEditor()
            return
        }
        submitGuard.restart()
        if (!tokens.isSafe) parseSurgeTimer.restart()
        stage.submitMixedText(editor.text)
        editor.clear()
        if (stage.commandDockExpanded) stage.commandDockExpanded = false
        dock.forceActiveFocus()
    }
    onExpandedChanged: {
        if (expanded) Qt.callLater(focusEditor)
        else if (editor.activeFocus) editor.reveal()
    }
    onMultiChanged: if (multi && !expanded) stage.commandDockExpanded = true

    HoverHandler { id: dockHover }

    // Outer ambient aurora mist (Google AI Mode style): sits COMPLETELY BEHIND
    // the solid obsidian/white capsule and feathers softly into the background.
    // The text field itself stays 100% pure and distraction-free.
    Canvas {
        id: mist
        objectName: "auroraMist"
        z: -2
        anchors.fill: surface
        anchors.leftMargin: dock.welcome ? -110 : -40
        anchors.rightMargin: dock.welcome ? -110 : -40
        anchors.topMargin: dock.welcome ? -60 : -22
        anchors.bottomMargin: dock.welcome ? -96 : -30
        antialiasing: true
        readonly property bool active: dock.focused || dockHover.hovered || dock.justSubmitted
                                       || dock.parseSurging || stage.busyOperation !== ""
        property real phase: 0.14
        visible: !tokens.isContrast
        opacity: dock.parseSurging ? 1.0 : (mist.active ? 0.96 : (dock.welcome ? (tokens.isDay ? 0.80 : 0.88) : 0.36))
        Behavior on opacity {
            enabled: !tokens.isSafe
            NumberAnimation { duration: tokens.animMsEnter; easing.type: Easing.OutCubic }
        }
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPhaseChanged: requestPaint()
        onActiveChanged: requestPaint()
        Component.onCompleted: requestPaint()
        Connections {
            target: tokens
            function onIsDayChanged() { mist.requestPaint() }
            function onIsContrastChanged() { mist.requestPaint() }
        }
        onPaint: {
            const ctx = getContext("2d")
            ctx.reset()
            ctx.clearRect(0, 0, width, height)
            if (width <= 0 || height <= 0 || tokens.isContrast) return

            const padL = dock.welcome ? 110 : 40
            const padR = dock.welcome ? 110 : 40
            const padT = dock.welcome ? 60 : 22
            const padB = dock.welcome ? 96 : 30
            const pillW = Math.max(1, width - padL - padR)
            const pillH = Math.max(1, height - padT - padB)
            const t = phase * Math.PI * 2
            const boost = dock.parseSurging ? 1.48 : (mist.active ? 1.24 : 1.0)
            const base = (tokens.isDay ? 0.30 : 0.44) * boost

            // Draw soft elliptical clouds using stretched unit radial gradients
            // (6-stop cubic-like falloff = zero banding, creamy atmospheric blur).
            function cloud(cx, cy, rx, ry, rgb, alpha) {
                if (rx <= 1 || ry <= 1) return
                ctx.save()
                ctx.translate(cx, cy)
                ctx.scale(rx, ry)
                const g = ctx.createRadialGradient(0, 0, 0, 0, 0, 1)
                g.addColorStop(0.00, Qt.rgba(rgb[0], rgb[1], rgb[2], alpha))
                g.addColorStop(0.24, Qt.rgba(rgb[0], rgb[1], rgb[2], alpha * 0.72))
                g.addColorStop(0.46, Qt.rgba(rgb[0], rgb[1], rgb[2], alpha * 0.38))
                g.addColorStop(0.68, Qt.rgba(rgb[0], rgb[1], rgb[2], alpha * 0.14))
                g.addColorStop(0.86, Qt.rgba(rgb[0], rgb[1], rgb[2], alpha * 0.035))
                g.addColorStop(1.00, Qt.rgba(rgb[0], rgb[1], rgb[2], 0))
                ctx.fillStyle = g
                ctx.beginPath()
                ctx.arc(0, 0, 1, 0, Math.PI * 2)
                ctx.fill()
                ctx.restore()
            }

            // Use screen blending in dark mode for velvety luminous aurora glow.
            ctx.globalCompositeOperation = tokens.isDay ? "source-over" : "screen"
            const cyLow = padT + pillH * 0.92
            const cyMid = padT + pillH * 0.62
            const rY = dock.welcome ? (pillH * 0.98) : (pillH * 0.65)
            const rXBase = pillW * 0.28

            // Google AI Mode dreamy 4-hue aurora drifting underneath the capsule.
            // #4285F4 Blue
            cloud(padL + pillW * (0.16 + 0.08 * Math.sin(t)),
                  cyLow + 6 * Math.cos(t),
                  rXBase * 1.15, rY,
                  [0.259, 0.522, 0.957], base * 1.00)
            // #8B5CF6 Violet-Indigo
            cloud(padL + pillW * (0.39 + 0.10 * Math.sin(t + 1.5)),
                  cyLow + 10 * Math.cos(t + 1.1),
                  rXBase * 1.22, rY * 1.08,
                  [0.545, 0.361, 0.965], base * 0.95)
            // #EC4899 Soft Rose-Pink
            cloud(padL + pillW * (0.63 + 0.09 * Math.sin(t + 3.0)),
                  cyLow + 8 * Math.cos(t + 2.4),
                  rXBase * 1.18, rY * 1.04,
                  [0.925, 0.282, 0.600], base * 0.80)
            // #38BDF8 Airy Sky-Cyan
            cloud(padL + pillW * (0.85 + 0.07 * Math.sin(t + 4.4)),
                  cyMid + 10 * Math.cos(t + 3.6),
                  rXBase * 1.05, rY * 0.92,
                  [0.220, 0.741, 0.973], base * 0.86)
            // Subtle upper wrap whisper (keeps top rim kissed with soft light)
            cloud(padL + pillW * (0.50 + 0.14 * Math.sin(t + 2.2)),
                  padT + pillH * 0.12,
                  pillW * 0.34, pillH * 0.62,
                  [0.376, 0.525, 0.980], base * 0.36)
        }
        // Idle ~10.5s cycle; active ~5.5s. Stopped completely on isSafe.
        Timer {
            id: drift
            objectName: "auroraMistDrift"
            interval: 60
            repeat: true
            running: !tokens.isSafe && dock.visible
            onTriggered: mist.phase = (mist.phase + (dock.parseSurging ? 0.024 : (mist.active ? 0.0108 : 0.0057))) % 1
        }
    }

    // Crisp, pure solid capsule surface — NO gradient mud inside the text field.
    Rectangle {
        id: surface
        objectName: "inputSurface"
        z: 0
        anchors.fill: parent
        radius: dock.expanded ? tokens.radiusPanel : height / 2
        color: tokens.isContrast ? "#000000" : (tokens.isDay ? "#FFFFFF" : "#141821")
        border.width: dock.focused && tokens.isContrast ? 2 : 1
        border.color: dock.focused
                      ? (tokens.isContrast ? tokens.focusRing : (tokens.isDay ? "#260F172A" : "#30FFFFFF"))
                      : (tokens.isDay ? "#180F172A" : "#22FFFFFF")
        Behavior on border.color { ColorAnimation { duration: tokens.animMsFast } }
        Behavior on radius {
            enabled: !tokens.isSafe
            NumberAnimation { duration: tokens.animMsEnter; easing.type: Easing.OutCubic }
        }
        // Subtle frosted top specular hairline
        Rectangle {
            anchors.top: parent.top
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.topMargin: 1
            anchors.leftMargin: Math.min(parent.radius, 26)
            anchors.rightMargin: Math.min(parent.radius, 26)
            height: 1
            radius: 0.5
            visible: !tokens.isContrast
            color: tokens.isDay ? "#CCFFFFFF" : "#26FFFFFF"
        }
    }
    LinkGlyph {
        id: symbol
        x: 20; y: dock.expanded ? 18 : (parent.height-height)/2
        width: 22
        name: "chain"
        ink: dock.focused ? (tokens.isContrast ? tokens.focusRing : tokens.textPrimary) : tokens.textSecondary
    }
    FontMetrics { id: metrics; font: editor.font }
    Flickable {
        id: viewport
        anchors.left: symbol.right
        anchors.leftMargin: 13
        anchors.right: dock.expanded ? parent.right : tools.left
        anchors.rightMargin: dock.expanded ? 20 : 10
        y: dock.expanded ? 17 : Math.round((dock.height-height)/2)
        height: dock.expanded ? 118 : Math.ceil(metrics.height)
        clip: true
        contentWidth: Math.max(width, editor.contentWidth+3)
        contentHeight: Math.max(height, editor.contentHeight+2)
        boundsBehavior: Flickable.StopAtBounds
        interactive: dock.expanded
        TextEdit {
            id: editor
            objectName: "linkEditor"
            width: viewport.width
            height: Math.max(viewport.height, contentHeight)
            textFormat: TextEdit.PlainText
            wrapMode: dock.expanded ? TextEdit.Wrap : TextEdit.NoWrap
            verticalAlignment: dock.expanded ? TextEdit.AlignTop : TextEdit.AlignVCenter
            font.family: tokens.fontFamily
            font.pixelSize: dock.welcome ? 16 : 15
            color: tokens.textPrimary
            selectByMouse: true
            selectionColor: tokens.action
            selectedTextColor: tokens.actionText
            activeFocusOnTab: true
            Accessible.name: "链接或分享文案"
            onActiveFocusChanged: if (activeFocus) stage.setFocusRegion("dock")
            function reveal() {
                const rect = cursorRectangle
                viewport.contentX = dock.expanded ? 0 : Math.max(0, Math.min(rect.x,
                    Math.max(viewport.contentX, rect.x + 3 - viewport.width)))
                viewport.contentY = Math.max(0, Math.min(rect.y,
                    Math.max(viewport.contentY, rect.y + rect.height - viewport.height)))
            }
            onCursorRectangleChanged: reveal()
            Keys.onPressed: function(event) {
                if (event.matches(StandardKey.Paste) && dock.pasteImage()) {
                    event.accepted = true
                    return
                }
                if (event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter) return
                if (inputMethodComposing) return
                if (event.modifiers & Qt.ControlModifier || (!dock.expanded && !(event.modifiers & Qt.ShiftModifier))) {
                    event.accepted = true
                    dock.submit()
                }
            }
            Text {
                visible: !editor.text && !editor.preeditText
                width: parent.width
                y: dock.expanded ? 0 : Math.round((parent.height - height)/2)
                text: dock.expanded ? "每行一个链接，可附带提取码" : "视频、网盘分享或磁力链接"
                font: editor.font
                color: tokens.textMuted
                elide: Text.ElideRight
            }
        }
    }

    Row {
        id: tools
        anchors.right: parent.right
        anchors.rightMargin: 11
        y: dock.expanded ? dock.height - height - 11 : Math.round((dock.height - height)/2)
        spacing: 6
        Rectangle {
            id: keycap
            visible: dock.expanded ? dock.width >= 600 : !dock.hasDraft
            anchors.verticalCenter: parent.verticalCenter
            width: keycapLabel.implicitWidth + 16
            height: 24
            radius: height / 2
            color: tokens.isContrast ? "#000000" : (tokens.isDay ? "#08000000" : "#12FFFFFF")
            border.width: 1
            border.color: tokens.isContrast ? "#FFFFFF" : (tokens.isDay ? "#12000000" : "#1AFFFFFF")
            Text {
                id: keycapLabel
                anchors.centerIn: parent
                text: dock.expanded ? "Ctrl + Enter 解析" : "Ctrl + L"
                font.family: tokens.fontFamily
                font.pixelSize: 11
                color: tokens.textMuted
            }
        }
        LinkButton {
            objectName: "toggleMultiline"
            anchors.verticalCenter: parent.verticalCenter
            paletteTokens: dock.tokens
            height: 32
            inset: 11
            size: 13
            text: dock.expanded ? "收起" : (dock.multi ? editor.lineCount + " 行" : "多行")
            onClicked: stage.commandDockExpanded = !dock.expanded
        }
        MonoPillButton {
            objectName: "pasteDraftButton"
            visible: !dock.hasDraft && !dock.expanded
            anchors.verticalCenter: parent.verticalCenter
            paletteTokens: dock.tokens
            pillHeight: 40
            text: "粘贴解析"
            onClicked: dock.pasteDraft()
        }
        MonoPillButton {
            objectName: "parseLink"
            visible: dock.hasDraft || dock.expanded
            anchors.verticalCenter: parent.verticalCenter
            paletteTokens: dock.tokens
            pillHeight: 40
            glyphName: "arrow"
            text: "解析"
            onClicked: dock.submit()
        }
    }
    Row {
        visible: dock.expanded
        anchors.left: parent.left
        anchors.leftMargin: 10
        anchors.verticalCenter: tools.verticalCenter
        LinkButton {
            paletteTokens: dock.tokens
            text: "导入文件"
            glyph: "file"
            onClicked: stage.importFromFile()
        }
        LinkButton {
            objectName: "parseWebLink"
            paletteTokens: dock.tokens
            text: "识别网页"
            inset: 10
            onClicked: {
                if (!editor.inputMethodComposing && stage.submitWebText(editor.text)) {
                    editor.clear()
                    dock.forceActiveFocus()
                }
            }
        }
        LinkButton {
            paletteTokens: dock.tokens
            text: "清空"
            enabled: editor.text.length > 0
            onClicked: { editor.clear(); dock.focusEditor() }
        }
    }
component MonoPillButton: T.AbstractButton {
    id: pill
    required property var paletteTokens
    property int pillHeight: 44
    property string glyphName: ""
    implicitWidth: labelRow.implicitWidth
    implicitHeight: pill.pillHeight
    height: pill.pillHeight
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    opacity: enabled ? 1 : 0.5
    scale: down && !paletteTokens.isSafe ? 0.96 : 1
    Accessible.name: text
    Keys.onReturnPressed: click()
    Keys.onEnterPressed: click()

    readonly property color face: paletteTokens.isContrast ? "#FFFFFF"
                                  : (paletteTokens.isDay ? "#141821" : "#F1F5F9")
    readonly property color hoverFace: paletteTokens.isContrast ? "#E6E6E6"
                                       : (paletteTokens.isDay ? "#252c3a" : "#FFFFFF")
    readonly property color ink: paletteTokens.isContrast ? "#0A0A0A"
                                 : (paletteTokens.isDay ? "#FFFFFF" : "#0F141E")

    Behavior on scale {
        enabled: !pill.paletteTokens.isSafe
        NumberAnimation { duration: pill.paletteTokens.animMsFast; easing.type: Easing.OutCubic }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    background: Rectangle {
        radius: height / 2
        color: {
            if (pill.down) return Qt.tint(pill.face, pill.paletteTokens.isDay ? "#14FFFFFF" : "#14000000")
            return pill.hovered ? pill.hoverFace : pill.face
        }
        border.width: pill.visualFocus ? 2 : 0
        border.color: pill.visualFocus ? pill.paletteTokens.focusRing : "transparent"
        Behavior on color {
            enabled: !pill.paletteTokens.isSafe
            ColorAnimation { duration: pill.paletteTokens.animMsFast; easing.type: Easing.OutQuad }
        }
    }
    contentItem: Item {
        implicitWidth: labelRow.implicitWidth
        implicitHeight: labelRow.implicitHeight
        Row {
            id: labelRow
            anchors.centerIn: parent
            spacing: 5
            leftPadding: 17
            rightPadding: 17
            LinkGlyph {
                visible: pill.glyphName !== ""
                anchors.verticalCenter: parent.verticalCenter
                width: 15
                name: pill.glyphName
                ink: pill.ink
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: pill.text
                textFormat: Text.PlainText
                color: pill.ink
                font.family: pill.paletteTokens.fontFamily
                font.pixelSize: 13
                font.weight: Font.DemiBold
            }
        }
    }
}
}
