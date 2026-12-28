import QtQuick
import QtQuick.Window

Window {
    id: appWindow

    readonly property var ctrl: stage
    readonly property var tokensRef: tokens
    // Desktop lifecycle bridge (absent in isolated QML harnesses that only inject `stage`).
    readonly property var desktopBridge: (typeof desktop !== "undefined" && desktop) ? desktop : null

    width: 1200
    height: 880
    minimumWidth: 940
    minimumHeight: 620
    visible: true
    title: Qt.application.displayName
    color: tokens.stageBg0

    StageTokens {
        id: tokens
        themeTier: ctrl.themeTier
        oledPureBlack: (typeof desktop !== "undefined" && desktop && desktop.prefs) ? Boolean(desktop.prefs.oled_pure_black) : false
        substrate: (typeof desktop !== "undefined" && desktop && desktop.prefs && desktop.prefs.ui_substrate)
            ? String(desktop.prefs.ui_substrate) : "obsidian"
        glyphBackdropEnabled: (typeof desktop !== "undefined" && desktop && desktop.prefs && desktop.prefs.ui_glyph_backdrop !== undefined)
            ? Boolean(desktop.prefs.ui_glyph_backdrop) : true
        glowPower: (typeof desktop !== "undefined" && desktop && desktop.prefs && desktop.prefs.ui_glow_power !== undefined)
            ? Number(desktop.prefs.ui_glow_power) : 0.65
        fontScale: (typeof desktop !== "undefined" && desktop && desktop.prefs && desktop.prefs.font_scale) ? Number(desktop.prefs.font_scale) : 100
        uiFontFamily: (typeof desktop !== "undefined" && desktop && desktop.prefs && desktop.prefs.ui_font_family) ? String(desktop.prefs.ui_font_family) : "Microsoft YaHei UI"
        renderTier: ctrl.renderTier
        graphicsApiName: ctrl.graphicsApiName
        windowWidth: appWindow.width
    }

    // Frosted World: Background Aurora + Header + Active Workspace (captured cleanly without self-recursion by Island & Pod)
    FocusScope {
        id: rootFocus
        anchors.fill: parent
        focus: true

        function qtKeyToName(key) {
            switch (key) {
            case Qt.Key_Return: return "Return";
            case Qt.Key_Enter: return "Enter";
            case Qt.Key_Escape: return "Escape";
            case Qt.Key_Space: return "Space";
            case Qt.Key_Up: return "Up";
            case Qt.Key_Down: return "Down";
            case Qt.Key_Left: return "Left";
            case Qt.Key_Right: return "Right";
            case Qt.Key_Tab: return "Tab";
            case Qt.Key_Backtab: return "Backtab";
            case Qt.Key_PageUp: return "PageUp";
            case Qt.Key_PageDown: return "PageDown";
            case Qt.Key_Home: return "Home";
            case Qt.Key_End: return "End";
            case Qt.Key_F5: return "F5";
            case Qt.Key_Comma: return ",";
            case Qt.Key_1: return "1";
            case Qt.Key_2: return "2";
            case Qt.Key_3: return "3";
            case Qt.Key_4: return "4";
            case Qt.Key_5: return "5";
            case Qt.Key_F: return "F";
            case Qt.Key_I: return "I";
            case Qt.Key_L: return "L";
            case Qt.Key_V: return "V";
            default: return "";
            }
        }

        // True when a TextInput / TextEdit (command dock, search fields,
        // selection filters, pan share editor...) currently owns keyboard
        // input: printable keys and navigation must stay with that editor.
        function editingText(item) {
            if (!item) return false;
            var cn = String(item);
            if (cn.indexOf("QQuickTextInput") === 0 || cn.indexOf("QQuickTextEdit") === 0
                    || cn.indexOf("QQuickTextField") === 0 || cn.indexOf("QQuickTextArea") === 0)
                return true;
            return cn.indexOf("TextInput") !== -1 || cn.indexOf("TextEdit") !== -1;
        }

        function modsToStr(m) {
            var arr = [];
            if (m & Qt.ControlModifier) arr.push("Ctrl");
            if (m & Qt.ShiftModifier) arr.push("Shift");
            if (m & Qt.AltModifier) arr.push("Alt");
            if (m & Qt.MetaModifier) arr.push("Meta");
            return arr.join("+");
        }

        Keys.onPressed: function(event) {
            var focused = appWindow.activeFocusItem;
            if (appWindow.desktopBridge && appWindow.desktopBridge.promptVisible) {
                if (event.key === Qt.Key_Escape) {
                    appWindow.desktopBridge.cancelPrompt();
                    event.accepted = true;
                }
                return;
            }
            if (appWindow.desktopBridge && appWindow.desktopBridge.rewardVisible) {
                if (event.key === Qt.Key_Escape) {
                    appWindow.desktopBridge.closeReward();
                    event.accepted = true;
                }
                return;
            }
            if (appWindow.desktopBridge && appWindow.desktopBridge.aboutOpen) {
                if (event.key === Qt.Key_Escape) {
                    appWindow.desktopBridge.closeAbout();
                    event.accepted = true;
                }
                return;
            }
            if (appWindow.desktopBridge && appWindow.desktopBridge.onboardingVisible) {
                return;
            }
            var kn = qtKeyToName(event.key);
            if (!kn) return;
            var ms = modsToStr(event.modifiers);
            var isText = editingText(focused);
            if (!isText && !ctrl.accounts.visible && !ctrl.panAuthOpen && commandDock.visible && ctrl.focusRegion === "results"
                    && !ctrl.modalOpen && !ctrl.inspectorOpen && !ctrl.settingsOpen
                    && !ctrl.outputConfirmOpen && !ctrl.islandExpanded && ctrl.canEnqueueSelected
                    && (kn === "Return" || kn === "Enter") && !event.isAutoRepeat
                    && (event.modifiers & Qt.ControlModifier) && (event.modifiers & Qt.ShiftModifier)) {
                ctrl.openOutputConfirmation(ctrl.selectedEntryKey)
                event.accepted = true
                return
            }
            // A repeated submit key must not become a download shortcut.
            if (commandDock.visible && !isText && ctrl.focusRegion === "results"
                    && (kn === "Return" || kn === "Enter")
                    && (commandDock.justSubmitted || event.isAutoRepeat)) {
                event.accepted = true
                return
            }
            if (kn === "V" && (event.modifiers & Qt.ControlModifier)) {
                // While a text editor has focus it pastes itself (QML default).
                if (isText) return;
                if (commandDock.visible && !ctrl.modalOpen && !ctrl.inspectorOpen && !ctrl.islandExpanded) {
                    commandDock.pasteDraft();
                    event.accepted = true;
                    return;
                }
                return;
            }
            if (kn === "F" && (event.modifiers & Qt.ControlModifier) && !ctrl.modalOpen && !ctrl.inspectorOpen) {
                if (ctrl.activeRoute === "queue") queuePage.focusSearch()
                else if (ctrl.activeRoute === "history") historyPage.focusSearch()
                else if (ctrl.activeRoute === "pan") panPage.focusSearch()
                else commandDock.focusEditor()
                event.accepted = true
                return
            }
            if (kn === "L" && (event.modifiers & Qt.ControlModifier)
                    && !ctrl.settingsOpen && !ctrl.panAuthOpen && !ctrl.modalOpen) {
                ctrl.closeOutputConfirmation()
                ctrl.setInspectorOpen(false)
                ctrl.setIslandExpanded(false)
                ctrl.handleKey(kn, ms)
                commandDock.focusEditor()
                event.accepted = true
                return
            }
            // Escape always walks the layer stack (also from a text editor when
            // the editor itself did not consume it); Ctrl/Alt shortcuts are
            // global.  Printable keys and navigation stay with text editors.
            if (kn === "Escape" || ms.indexOf("Ctrl") !== -1 || ms.indexOf("Alt") !== -1) {
                if (isText && kn !== "Escape" && ms.indexOf("Ctrl") === -1) return;
                if (ctrl.handleKey(kn, ms)) {
                    event.accepted = true;
                }
            } else if (!isText) {
                if (!ms && ctrl.activeRoute === "pan" && !ctrl.modalOpen &&
                        !ctrl.settingsOpen && !ctrl.panAuthOpen && !ctrl.inspectorOpen &&
                        !ctrl.islandExpanded && panPage.moveFileCursor(kn)) {
                    event.accepted = true
                    return
                }
                // Any non-text focus (root, buttons, rows): region keys are
                // handled by the controller; controls that consumed their own
                // key (e.g. LinkButton Return/Space, PanFileRow) already did.
                if (ctrl.handleKey(kn, ms)) {
                    event.accepted = true;
                }
            }
        }

        function localPathFromDropUrl(u) {
            if (typeof u === "string") {
                if (u.indexOf("file:///") === 0) {
                    try { return decodeURIComponent(u.substring(8)); } catch (e) { return ""; }
                }
                return "";
            }
            if (u && u.isLocalFile && u.isLocalFile) return String(u.toLocalFile());
            return "";
        }

        // Drag & drop (classic L-11): text files, QR images and .torrent files
        // are handled by the controller; plain text drops are appended.
        DropArea {
            id: windowDrop
            anchors.fill: parent
            z: 90
            keys: ["text/uri-list", "text/plain"]
            onDropped: function(drop) {
                if (ctrl.accounts.visible || ctrl.panAuthOpen) {
                    drop.accepted = false;
                    return;
                }
                var paths = [];
                if (drop.hasUrls) {
                    for (var i = 0; i < drop.urls.length; i++) {
                        var p = rootFocus.localPathFromDropUrl(drop.urls[i]);
                        if (p) paths.push(p);
                    }
                }
                var text = drop.hasText ? String(drop.text || "") : "";
                if (!paths.length && !text.trim()) {
                    drop.accepted = false;
                    return;
                }
                // Plain text dropped into a focused editor keeps the editor's
                // native insert behavior.
                if (!paths.length && rootFocus.editingText(appWindow.activeFocusItem)) {
                    drop.accepted = false;
                    return;
                }
                drop.acceptProposedAction();
                if (ctrl.activeRoute !== "entry" && paths.length) ctrl.navigate("entry");
                ctrl.importDropped(paths, paths.length ? "" : text);
            }
        }

        // When the controller moves keyboard focus from the dock/editor to the
        // results (after submit), release a lingering text-editor focus so the
        // results keys (Up/Down/Space/Return) are routed to handleKey.
        Connections {
            target: ctrl
            function onFocusRegionChanged() {
                if (ctrl.focusRegion === "results" && rootFocus.editingText(appWindow.activeFocusItem))
                    rootFocus.forceActiveFocus();
            }
        }

        // Backdrop, navigation and content for the floating panels
        Item {
            id: frostedWorld
            enabled: !ctrl.accounts.visible
            anchors.fill: parent

            AmbientCanvas {
                objectName: "workspaceBackground"
                anchors.fill: parent
                tokens: tokens
            }

            GlyphRippleBackdrop {
                id: homeGlyphRipple
                objectName: "homeGlyphRipple"
                anchors.fill: parent
                tokens: tokens
                activeScene: ctrl.activeRoute === "entry" && !ctrl.modalOpen && !ctrl.settingsOpen
                    && (!ctrl.parsedModel || ctrl.parsedModel.count === 0)
            }

            HoverHandler {
                enabled: homeGlyphRipple.activeScene && homeGlyphRipple.enabledOptical
                onPointChanged: {
                    homeGlyphRipple.pointerX = point.position.x
                    homeGlyphRipple.pointerY = point.position.y
                    homeGlyphRipple.pointerInside = true
                    homeGlyphRipple.wake()
                }
                onHoveredChanged: if (!hovered) homeGlyphRipple.pointerInside = false
            }

            Item {
                id: topHeader
                readonly property bool integratedFrame: (typeof winFrame !== "undefined" && winFrame && winFrame.active)
                anchors.top: parent.top
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.topMargin: integratedFrame ? 8 : 16
                anchors.leftMargin: tokens.stageGutter
                anchors.rightMargin: integratedFrame ? 8 : tokens.stageGutter
                height: 44
                z: 22

                // Empty title bar strip supports native window drag and double-click maximize.
                MouseArea {
                    id: headerDragArea
                    anchors.fill: parent
                    anchors.topMargin: -topHeader.anchors.topMargin
                    anchors.leftMargin: -topHeader.anchors.leftMargin
                    anchors.rightMargin: -topHeader.anchors.rightMargin
                    visible: topHeader.integratedFrame
                    z: -1
                    acceptedButtons: Qt.LeftButton
                    onPressed: appWindow.startSystemMove()
                    onDoubleClicked: if (typeof winFrame !== "undefined" && winFrame) winFrame.toggleMaximize()
                }
                Row {
                    id: brandLockup
                    objectName: "brandLockup"
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 5
                    Image {
                        objectName: "brandMark"
                        width: 32
                        height: width
                        sourceSize.width: Math.round(width * Screen.devicePixelRatio)
                        source: "../../assets/luma-" + tokens.themeTier + ".svg"
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "Luma"
                        font.family: "Segoe UI"
                        font.pixelSize: 24
                        font.weight: Font.DemiBold
                        font.letterSpacing: -1
                        color: tokens.textPrimary
                    }
                }
                // R15 Plan C: concentric capsule groove (42 / r21) with one shared
                // liquid sliding pill (34 / r17, padding 4). Selection uses one
                // restrained blue ink instead of fill + ink + underline.
                Rectangle {
                    id: navSlot
                    objectName: "navSlot"
                    readonly property bool compact: appWindow.width < 1050
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.left: brandLockup.right
                    anchors.leftMargin: compact ? 16 : 28
                    width: navigation.width + tokens.navPadding * 2
                    height: tokens.navOuterHeight
                    radius: height / 2
                    color: tokens.grooveFill
                    border.width: 1
                    border.color: tokens.grooveRim
                    z: -1

                    Rectangle {
                        objectName: "navSlotSheen"
                        anchors.top: parent.top
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.topMargin: 1
                        anchors.leftMargin: parent.radius
                        anchors.rightMargin: parent.radius
                        height: 1
                        radius: 0.5
                        visible: !tokens.isContrast
                        color: tokens.floatSheen
                    }

                    Rectangle {
                        id: navFloat
                        objectName: "navFloat"
                        property real baseX: navigation.tileX
                        property real baseW: navigation.tileW
                        property real stretch: 0
                        x: tokens.navPadding + baseX - stretch / 2
                        y: tokens.navPadding
                        width: baseW + stretch
                        height: tokens.navInnerHeight
                        radius: tokens.radiusNavInner
                        visible: navigation.tileW > 0
                        color: "transparent"
                        gradient: Gradient {
                            GradientStop { position: 0.0; color: tokens.navFloatTop }
                            GradientStop { position: 1.0; color: tokens.navFloatBottom }
                        }
                        border.width: 1
                        border.color: tokens.navFloatRim

                        Rectangle {
                            anchors.top: parent.top
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.topMargin: 1
                            anchors.leftMargin: Math.min(parent.radius, 16)
                            anchors.rightMargin: Math.min(parent.radius, 16)
                            height: 1
                            radius: 0.5
                            visible: !tokens.isContrast
                            color: tokens.navFloatSheen
                        }
                        Behavior on baseX {
                            enabled: !tokens.isSafe && navigation.ready
                            NumberAnimation { duration: tokens.animMsSlide; easing.type: Easing.OutCubic }
                        }
                        Behavior on baseW {
                            enabled: !tokens.isSafe && navigation.ready
                            NumberAnimation { duration: tokens.animMsSlide; easing.type: Easing.OutCubic }
                        }
                        SequentialAnimation {
                            id: stretchAnim
                            NumberAnimation {
                                target: navFloat; property: "stretch"
                                to: 7; duration: 75; easing.type: Easing.OutQuad
                            }
                            NumberAnimation {
                                target: navFloat; property: "stretch"
                                to: 0; duration: 225; easing.type: Easing.OutCubic
                            }
                        }
                    }
                }
                Row {
                    id: navigation
                    objectName: "navigation"
                    x: navSlot.x + tokens.navPadding
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 0
                    property real tileX: 0
                    property real tileW: 0
                    property bool ready: false
                    function findTab(key) {
                        for (var i = 0; i < children.length; i++) {
                            var c = children[i]
                            if (c && c.objectName === "route-" + key) return c
                        }
                        return null
                    }
                    function syncFloat() {
                        var target = findTab(ctrl.activeRoute)
                        if (!target) { tileX = 0; tileW = 0; return }
                        tileX = target.x
                        tileW = target.width
                        if (!ready && tileW > 0) Qt.callLater(function() { navigation.ready = true })
                    }
                    onWidthChanged: syncFloat()
                    Component.onCompleted: Qt.callLater(syncFloat)
                    Connections {
                        target: ctrl
                        function onActiveRouteChanged() {
                            navigation.syncFloat()
                            if (!tokens.isSafe && navigation.tileW > 0) stretchAnim.restart()
                        }
                    }
                    Repeater {
                        model: [
                            { key: "entry", label: "工作台" },
                            { key: "library", label: "资源库" },
                            { key: "comic", label: "漫画" },
                            { key: "files", label: "文件" },
                            { key: "pan", label: "网盘" },
                            { key: "queue", label: "队列" },
                            { key: "history", label: "历史" }
                        ]
                        delegate: NavTab {
                            required property var modelData
                            objectName: "route-" + modelData.key
                            paletteTokens: tokens
                            text: modelData.label
                            inset: navSlot.compact ? (appWindow.width < 940 ? 9 : 12) : 15
                            selected: ctrl.activeRoute === modelData.key
                            showDot: modelData.key === "queue"
                                     && ((ctrl.downloadQueueModel.activeCount || 0)
                                         + (ctrl.downloadQueueModel.queuedCount || 0)) > 0
                            onXChanged: navigation.syncFloat()
                            onWidthChanged: navigation.syncFloat()
                            onClicked: {
                                ctrl.setIslandExpanded(false)
                                ctrl.navigate(modelData.key)
                            }
                        }
                    }
                }
                Row {
                    id: headerActions
                    readonly property bool compact: appWindow.width < (topHeader.integratedFrame ? 1180 : 1080)
                    anchors.right: topHeader.integratedFrame ? captionControls.left : parent.right
                    anchors.rightMargin: topHeader.integratedFrame ? 8 : 0
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 4
                    LinkButton {
                        id: updateBadge
                        objectName: "updateAvailableBadge"
                        paletteTokens: tokens
                        visible: Boolean(ctrl.updater && ctrl.updater.available)
                        soft: true
                        text: {
                            const u = ctrl.updater
                            if (!u) return "新版本 · 查看"
                            if (u.canInstall) return "新版本 " + u.version + " · 安装"
                            return u.version ? ("新版本 " + u.version + " · 查看") : "新版本 · 查看"
                        }
                        inset: 10
                        size: 12
                        onClicked: settingsOverlay.showAppUpdate()
                    }
                    LinkButton {
                        paletteTokens: tokens
                        id: optionsLauncher
                        objectName: "optionsLauncher"
                        text: "下载选项"
                        glyph: headerActions.compact ? "" : "options"
                        inset: headerActions.compact ? 8 : 12
                        selected: ctrl.inspectorOpen
                        onClicked: ctrl.toggleInspector()
                    }
                    LinkButton {
                        paletteTokens: tokens
                        id: settingsLaunch
                        objectName: "settingsLaunch"
                        text: "设置"
                        glyph: headerActions.compact ? "" : "settings"
                        inset: headerActions.compact ? 8 : 12
                        onClicked: ctrl.openSettings()
                    }
                    LinkButton {
                        id: accountButton
                        objectName: "openAccounts"
                        paletteTokens: tokens
                        text: "账号"
                        glyph: "account"
                        inset: headerActions.compact ? 8 : 12
                        onClicked: ctrl.accounts.open()
                    }
                    LinkButton {
                        id: aboutLauncher
                        objectName: "desktopAboutButton"
                        visible: !!appWindow.desktopBridge
                        paletteTokens: tokens
                        text: "关于"
                        inset: headerActions.compact ? 8 : 12
                        onClicked: if (appWindow.desktopBridge) appWindow.desktopBridge.showAbout()
                    }
                }

                // Native-feel Windows 11 single-row caption buttons (Snap Layouts via HTMAXBUTTON).
                Row {
                    id: captionControls
                    objectName: "captionControls"
                    visible: topHeader.integratedFrame
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    height: 34
                    spacing: 2

                    function syncRects() {
                        if (!topHeader.integratedFrame || typeof winFrame === "undefined" || !winFrame)
                            return
                        const pMin = minCapBtn.mapToItem(null, 0, 0)
                        const pMax = maxCapBtn.mapToItem(null, 0, 0)
                        const pCls = clsCapBtn.mapToItem(null, 0, 0)
                        winFrame.setCaptionRects(
                            pMin.x, pMin.y, minCapBtn.width, minCapBtn.height,
                            pMax.x, pMax.y, maxCapBtn.width, maxCapBtn.height,
                            pCls.x, pCls.y, clsCapBtn.width, clsCapBtn.height
                        )
                    }

                    onXChanged: Qt.callLater(syncRects)
                    onYChanged: Qt.callLater(syncRects)
                    onWidthChanged: Qt.callLater(syncRects)
                    onVisibleChanged: if (visible) Qt.callLater(syncRects)
                    Component.onCompleted: Qt.callLater(syncRects)
                    Connections {
                        target: appWindow
                        function onWidthChanged() { Qt.callLater(captionControls.syncRects) }
                        function onHeightChanged() { Qt.callLater(captionControls.syncRects) }
                        function onVisibilityChanged() { Qt.callLater(captionControls.syncRects) }
                    }

                    Rectangle {
                        id: minCapBtn
                        objectName: "captionMinBtn"
                        readonly property bool hot: (typeof winFrame !== "undefined" && winFrame && winFrame.hoveredButton === "min")
                        width: 40; height: 34; radius: 10
                        color: hot ? (tokens.isDay ? "#14000000" : "#1FFFFFFF") : "transparent"
                        Accessible.name: "最小化"
                        Rectangle {
                            anchors.centerIn: parent
                            width: 11; height: 1.5; radius: 0.75
                            color: tokens.textPrimary
                        }
                    }
                    Rectangle {
                        id: maxCapBtn
                        objectName: "captionMaxBtn"
                        readonly property bool hot: (typeof winFrame !== "undefined" && winFrame && winFrame.hoveredButton === "max")
                        readonly property bool isMax: (typeof winFrame !== "undefined" && winFrame && winFrame.maximized)
                        width: 40; height: 34; radius: 10
                        color: hot ? (tokens.isDay ? "#14000000" : "#1FFFFFFF") : "transparent"
                        Accessible.name: isMax ? "还原" : "最大化"
                        Rectangle {
                            anchors.centerIn: parent
                            anchors.horizontalCenterOffset: maxCapBtn.isMax ? -1.5 : 0
                            anchors.verticalCenterOffset: maxCapBtn.isMax ? 1.5 : 0
                            width: maxCapBtn.isMax ? 8.5 : 10.5
                            height: maxCapBtn.isMax ? 8.5 : 10.5
                            radius: 2
                            color: "transparent"
                            border.width: 1.4
                            border.color: tokens.textPrimary
                        }
                        Rectangle {
                            visible: maxCapBtn.isMax
                            anchors.centerIn: parent
                            anchors.horizontalCenterOffset: 1.5
                            anchors.verticalCenterOffset: -1.5
                            width: 8.5; height: 8.5; radius: 2
                            color: "transparent"
                            border.width: 1.2
                            border.color: tokens.textSecondary
                        }
                    }
                    Rectangle {
                        id: clsCapBtn
                        objectName: "captionCloseBtn"
                        readonly property bool hot: (typeof winFrame !== "undefined" && winFrame && winFrame.hoveredButton === "close")
                        width: 40; height: 34; radius: 10
                        color: hot ? "#C42B1C" : "transparent"
                        Accessible.name: "关闭"
                        Item {
                            anchors.centerIn: parent
                            width: 10; height: 10
                            Rectangle {
                                anchors.centerIn: parent
                                width: 12; height: 1.5; radius: 0.75; rotation: 45
                                color: clsCapBtn.hot ? "#FFFFFF" : tokens.textPrimary
                            }
                            Rectangle {
                                anchors.centerIn: parent
                                width: 12; height: 1.5; radius: 0.75; rotation: -45
                                color: clsCapBtn.hot ? "#FFFFFF" : tokens.textPrimary
                            }
                        }
                    }
                }
            }

        // Main Workspace Stage Container
        Item {
            id: stageBody
            anchors.top: topHeader.bottom
            anchors.bottom: parent.bottom
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.topMargin: 16
            anchors.bottomMargin: tokens.stageGutter
            anchors.leftMargin: tokens.stageGutter
            anchors.rightMargin: tokens.stageGutter
            z: 5

            readonly property bool welcome: ctrl.parsedEntriesModel.count === 0
            readonly property int restingTop: Math.max(112, Math.round(height * 0.425) - 14)

            Text {
                id: heroHeadline
                visible: commandDock.visible && opacity > 0.01
                opacity: stageBody.welcome ? 1 : 0
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: commandDock.top
                anchors.bottomMargin: stageBody.height < 560 ? 16 : 26
                text: "粘贴链接，开始下载"
                font.family: tokens.fontFamily
                font.pixelSize: tokens.typePoster
                font.weight: Font.Medium
                color: tokens.textPrimary
                transform: Translate {
                    y: stageBody.welcome ? 0 : -14
                    Behavior on y {
                        enabled: !tokens.isSafe
                        NumberAnimation { duration: 280; easing.type: Easing.OutCubic }
                    }
                }
                Behavior on opacity {
                    enabled: !tokens.isSafe
                    NumberAnimation { duration: 190; easing.type: Easing.OutCubic }
                }
            }

            CommandDock {
                id: commandDock
                objectName: "commandDock"
                visible: ctrl.activeRoute === "entry"
                welcome: stageBody.welcome
                y: welcome ? stageBody.restingTop - (expanded ? 44 : 0) : 6
                Behavior on y {
                    enabled: !tokens.isSafe && commandDock.visible
                    NumberAnimation { duration: 440; easing.type: Easing.OutCubic }
                }
                anchors.horizontalCenter: parent.horizontalCenter
                tokens: tokens
                stage: appWindow.ctrl
                z: 18
            }

            LinkButton {
                anchors.left: commandDock.right
                anchors.leftMargin: 12
                anchors.verticalCenter: commandDock.verticalCenter
                objectName: "clearResults"
                paletteTokens: tokens
                visible: commandDock.visible && !stageBody.welcome && !commandDock.expanded
                opacity: visible ? 1 : 0
                Behavior on opacity {
                    enabled: !tokens.isSafe
                    NumberAnimation { duration: 260; easing.type: Easing.OutCubic }
                }
                text: "清空结果"
                size: 13
                inset: 10
                onClicked: {
                    ctrl.clearEntries()
                    commandDock.focusEditor()
                }
            }

            // Active Route View Area
            Item {
                anchors.top: parent.top
                anchors.topMargin: !commandDock.visible ? 0 :
                    (stageBody.welcome ? commandDock.y + commandDock.height + 16
                                       : (commandDock.expanded ? 228 : 84))
                anchors.bottom: parent.bottom
                anchors.left: parent.left
                anchors.right: parent.right

                PosterStage {
                    visible: ctrl.activeRoute === "entry"
                    editing: commandDock.focused || commandDock.hasDraft
                    reservedHeight: (toastPill.visible ? toastPill.height + 14 : 0) + (clipboardPill.visible ? 56 : 0)
                    anchors.fill: parent
                    onPasteRequested: commandDock.pasteDraft()
                    opacity: stageBody.welcome ? 1 : Math.max(0, 1 - Math.max(0, commandDock.y - 6) / 140)
                    tokens: tokens
                    stage: appWindow.ctrl
                }

                Loader {
                    id: comicPageLoader
                    active: (typeof comic !== "undefined" && comic) ? true : false
                    visible: active && ctrl.activeRoute === "comic"
                    anchors.fill: parent
                    sourceComponent: ComicWorkspace {
                        tokens: appWindow.tokensRef
                        cb: (typeof comic !== "undefined" && comic) ? comic : null
                    }
                }

                Loader {
                    id: filesPageLoader
                    active: (typeof files !== "undefined" && files) ? true : false
                    visible: active && ctrl.activeRoute === "files"
                    anchors.fill: parent
                    sourceComponent: FilesWorkspace {
                        tokens: appWindow.tokensRef
                        cb: (typeof files !== "undefined" && files) ? files : null
                    }
                }

                PanOpticalAxis {
                    id: panPage
                    visible: ctrl.activeRoute === "pan"
                    notice: toastPill.shown ? toastPill.messageText : ""
                    noticeLevel: toastPill.messageLevel
                    anchors.fill: parent
                    anchors.bottomMargin: clipboardPill.visible && ctrl.panBrowserModel.sessionActive ? 60 : 0
                    tokens: tokens
                    stage: appWindow.ctrl
                }

                QueueWorkspace {
                    id: queuePage
                    visible: ctrl.activeRoute === "queue"
                    anchors.fill: parent
                    anchors.bottomMargin: (toastPill.visible ? toastPill.height + 10 : 0) + (clipboardPill.visible ? 56 : 0)
                    tokens: tokens
                    stage: appWindow.ctrl
                }

                TimeFilmArchive {
                    id: historyPage
                    visible: ctrl.activeRoute === "history"
                    anchors.fill: parent
                    tokens: tokens
                    stage: appWindow.ctrl
                }

                Loader {
                    id: smartPageLoader
                    objectName: "smartPageLoader"
                    active: typeof smart !== "undefined" && smart !== null
                    visible: active && ctrl.activeRoute === "library"
                    anchors.fill: parent
                    sourceComponent: SmartWorkspace {
                        tokens: appWindow.tokensRef
                        sb: smart
                    }
                }
            }
        }
        } // end frostedWorld

        // M6: Top-Centered Floating Queue Island (Expands gracefully below header bar without overlapping route tabs!)
        QueueIsland {
            id: queueIsland
            enabled: !ctrl.accounts.visible
            visible: (hasAnyTask && ctrl.activeRoute !== "queue") || expanded
            anchors.top: parent.top
            anchors.topMargin: ctrl.islandExpanded ? (topHeader.integratedFrame ? 58 : 66) : (topHeader.integratedFrame ? 8 : 16)
            readonly property real navEnd: topHeader.x + navigation.x + navigation.width + 12
            readonly property real actionsStart: topHeader.x + headerActions.x - 12
            availableWidth: Math.max(0, actionsStart - navEnd)
            readonly property real centeredX: (parent.width - width) / 2
            x: expanded ? centeredX : Math.max(navEnd, Math.min(centeredX, actionsStart - width))
            tokens: tokens
            stage: appWindow.ctrl
            backdropSource: frostedWorld
            z: 30
        }

        // M7: Magnetic Slide-Out Parameter Pod
        InspectorPod {
            id: inspectorPod
            onIsOpenChanged: if (!isOpen && optionsLauncher.visible) optionsLauncher.forceActiveFocus(Qt.TabFocusReason)
            tokens: tokens
            stage: appWindow.ctrl
            backdropSource: frostedWorld
            z: 40
        }

        // Batch A: Custom Output Confirmation Overlay
        OutputConfirmOverlay {
            id: outputConfirmOverlay
            tokens: tokens
            stage: appWindow.ctrl
            backdropSource: frostedWorld
            z: 45
        }

        // Batch B: Gallery Large-Image Lightbox Overlay (preview only, never changes selection)
        Item {
            id: galleryLightbox
            objectName: "galleryLightbox"
            readonly property var gp: appWindow.ctrl.galleryPreview || ({})
            visible: Boolean(gp.open)
            anchors.fill: parent
            z: 48

            Rectangle {
                anchors.fill: parent
                color: tokens.scrim
                MouseArea {
                    anchors.fill: parent
                    onClicked: appWindow.ctrl.closeGalleryPreview()
                }
            }
            GlassSurface {
                anchors.centerIn: parent
                width: Math.min(820, Math.max(420, parent.width - 72))
                height: Math.min(680, Math.max(320, parent.height - 84))
                tokens: tokens
                backdropSource: frostedWorld
                panelRadius: tokens.radiusGlass
                denseFrost: true
                enableShadow: true

                MouseArea { anchors.fill: parent; onClicked: {} }

                Item {
                    id: lbHeader
                    anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
                    height: 50
                    Text {
                        anchors.left: parent.left; anchors.leftMargin: 18
                        anchors.right: lbClose.left; anchors.rightMargin: 10
                        anchors.verticalCenter: parent.verticalCenter
                        text: (galleryLightbox.gp.title || "图片预览") + "（仅预览，不改变勾选）"
                        color: tokens.textPrimary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeMeta
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                    LinkButton {
                        id: lbClose
                        objectName: "galleryLightboxClose"
                        anchors.right: parent.right; anchors.rightMargin: 14
                        anchors.verticalCenter: parent.verticalCenter
                        paletteTokens: tokens
                        soft: true
                        text: "关闭"
                        onClicked: appWindow.ctrl.closeGalleryPreview()
                    }
                }
                Item {
                    anchors.top: lbHeader.bottom; anchors.bottom: parent.bottom
                    anchors.left: parent.left; anchors.right: parent.right
                    anchors.margins: 16
                    RoundedImage {
                        anchors.fill: parent
                        tokens: tokens
                        radius: 14
                        visible: galleryLightbox.gp.state === "ready" && Boolean(galleryLightbox.gp.imageUrl)
                        source: visible ? String(galleryLightbox.gp.imageUrl) : ""
                        fillMode: Image.PreserveAspectFit
                        cache: false
                        frameWidth: 1
                        frameColor: tokens.borderHairline
                    }
                    Column {
                        anchors.centerIn: parent
                        spacing: 10
                        visible: galleryLightbox.gp.state !== "ready"
                        Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: galleryLightbox.gp.state === "loading" ? "正在读取大图…" :
                                  String(galleryLightbox.gp.error || "图片预览暂不可用。")
                            color: galleryLightbox.gp.state === "failed" ? tokens.stateError : tokens.textSecondary
                            font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMeta
                        }
                        LinkButton {
                            anchors.horizontalCenter: parent.horizontalCenter
                            visible: galleryLightbox.gp.state === "failed" && Boolean(galleryLightbox.gp.itemKey)
                            paletteTokens: tokens
                            soft: true
                            text: "重试预览"
                            onClicked: appWindow.ctrl.requestGalleryPreview(String(galleryLightbox.gp.entryKey || ""), String(galleryLightbox.gp.itemKey || ""))
                        }
                    }
                }
            }
        }

        // Non-Blocking Toast Banner
        Rectangle {
            id: toastPill
            property string messageText: ""
            property string messageLevel: "info"
            property bool shown: false

            visible: shown && messageText.length > 0 && !(panPage.visible && ctrl.panBrowserModel.sessionActive
                     && !ctrl.modalOpen && !ctrl.inspectorOpen && !ctrl.islandExpanded && !ctrl.panAuthOpen)
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 22
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(parent.width - 60, 640)
            height: Math.min(parent.height - 80, toastTxt.implicitHeight + 20); radius: tokens.radiusContent
            color: tokens.isContrast ? "#0A0A0A" : "#F0202020"
            border.width: 1; border.color: tokens.statusColor(messageLevel)
            z: 55

            Text {
                id: toastTxt
                anchors.left: parent.left; anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.margins: 10
                text: toastPill.messageText
                textFormat: Text.PlainText
                color: "#FFFFFF"
                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                wrapMode: Text.Wrap
                maximumLineCount: 3
                elide: Text.ElideRight
                horizontalAlignment: Text.AlignHCenter
            }

            Timer {
                id: toastHideTimer
                interval: 3400
                onTriggered: toastPill.shown = false
            }

            property string lastToastKey: ""
            property real lastToastAtMs: 0
            property int lastToastCount: 0

            Connections {
                target: ctrl
                function onToast(text, level) {
                    const lv = level || "info";
                    const now = Date.now();
                    const key = lv + "|" + text;
                    if ((lv === "warning" || lv === "error") && key === toastPill.lastToastKey && (now - toastPill.lastToastAtMs) <= 4000) {
                        toastPill.lastToastCount += 1;
                        toastPill.lastToastAtMs = now;
                        toastPill.messageText = text + "（×" + toastPill.lastToastCount + "）";
                    } else {
                        toastPill.lastToastKey = key;
                        toastPill.lastToastAtMs = now;
                        toastPill.lastToastCount = 1;
                        toastPill.messageText = text;
                    }
                    toastPill.messageLevel = lv;
                    toastPill.shown = true;
                    toastHideTimer.restart();
                }
            }
        }

        Rectangle {
            id: browserOffer
            readonly property var batch: ctrl.extensionOffer || ({})
            visible: !!batch.key
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: clipboardPill.visible ? clipboardPill.top : parent.bottom
            anchors.bottomMargin: 18
            width: Math.min(parent.width - 48, 580)
            height: browserRows.height + 104
            radius: 18
            color: tokens.isDay ? "#FFFFFF" : "#000000"
            border.color: tokens.borderHairline
            z: 53
            MouseArea { anchors.fill: parent }
            Text {
                x: 20; y: 15
                text: "来自浏览器 · " + browserRows.count + " 条链接"
                color: tokens.textPrimary
                font.family: tokens.fontFamily; font.pixelSize: 15; font.bold: true
            }
            ListView {
                id: browserRows
                x: 20; y: 44
                width: parent.width - 40; height: Math.min(count, 5) * 26
                clip: true
                model: browserOffer.batch.rows || []
                delegate: Text {
                    width: browserRows.width; height: 26
                    text: modelData; textFormat: Text.PlainText; elide: Text.ElideMiddle
                    color: tokens.textSecondary
                    font.family: tokens.fontFamily; font.pixelSize: 13
                }
            }
            Text {
                x: 20; y: parent.height - 39
                text: "导入后需另行确认下载"
                color: tokens.textSecondary
                font.family: tokens.fontFamily; font.pixelSize: 13
            }
            Row {
                anchors.right: parent.right; anchors.rightMargin: 18
                y: parent.height - 48; spacing: 10
                Repeater {
                    model: ["忽略", "导入预览"]
                    Rectangle {
                        objectName: index ? "extensionImport" : "extensionIgnore"
                        width: index ? 96 : 68; height: 34; radius: 17
                        color: index ? tokens.textPrimary : "transparent"
                        Text {
                            anchors.centerIn: parent; text: modelData
                            color: index ? browserOffer.color : tokens.textPrimary
                            font.family: tokens.fontFamily; font.pixelSize: 14
                        }
                        MouseArea {
                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                            onClicked: ctrl.resolveExtensionOffer(browserOffer.batch.key, index === 1)
                        }
                    }
                }
            }
        }

        // Clipboard Offer Pill (only visible when ClipboardWatcher detects link(s))
        Rectangle {
            id: clipboardPill
            visible: ctrl.clipboardOfferVisible
            anchors.bottom: toastPill.visible ? toastPill.top : parent.bottom
            anchors.bottomMargin: toastPill.visible ? 10 : 22
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(parent.width - 48, clipRow.implicitWidth + 28)
            height: 44; radius: 22
            color: tokens.isContrast ? "#0A0A0A" : (tokens.isDay ? "#F5FFFFFF" : "#F51A1A1A")
            border.width: 1; border.color: tokens.focusRing
            z: 52

            Row {
                id: clipRow
                anchors.centerIn: parent
                spacing: 12
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: ctrl.clipboardOfferPreview
                    color: tokens.textPrimary
                    font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                }
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 56; height: 28; radius: 14
                    color: tokens.focusRing
                    Text {
                        anchors.centerIn: parent; text: "导入"
                        color: tokens.actionText
                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.Bold
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: ctrl.acceptClipboardOffer()
                    }
                }
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 50; height: 28; radius: 14
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent; text: "忽略"
                        color: tokens.textSecondary
                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: ctrl.dismissClipboardOffer()
                    }
                }
            }
        }

        // Settings Modal Overlay
        SettingsOverlay {
            id: settingsOverlay
            property bool wasShown: false
            onVisibleChanged: {
                if (visible) wasShown = true
                else if (wasShown && settingsLaunch.visible) settingsLaunch.forceActiveFocus()
            }
            tokens: tokens
            stage: appWindow.ctrl
            backdropSource: frostedWorld
            desktopBridge: appWindow.desktopBridge
            z: 60
        }

        AccountCenter {
            tokens: tokens
            stage: appWindow.ctrl
            z: 62
            property bool wasShown: false
            onVisibleChanged: {
                if (visible) wasShown = true
                else if (wasShown) Qt.callLater(function() {
                    if (!ctrl.accounts.visible && accountButton.enabled && !ctrl.panAuthOpen)
                        accountButton.forceActiveFocus(Qt.TabFocusReason)
                })
            }
        }

        PanAuthOverlay {
            tokens: tokens
            stage: appWindow.ctrl
            backdropSource: frostedWorld
            z: 65
        }

        // Desktop lifecycle prompt (close without tray / explicit quit with active tasks)
        DesktopPrompt {
            tokens: tokens
            bridge: appWindow.desktopBridge
            z: 70
        }

        // First-run guide (L-06): once per brand-new profile, shares first_run_done
        DesktopOnboarding {
            onOpenedChanged: if (!opened && commandDock.visible) commandDock.focusEditor()
            tokens: tokens
            bridge: appWindow.desktopBridge
            z: 68
        }

        // About, version and third-party notice (L-07)
        DesktopAbout {
            onOpenedChanged: if (!opened && aboutLauncher.visible) aboutLauncher.forceActiveFocus(Qt.TabFocusReason)
            tokens: tokens
            bridge: appWindow.desktopBridge
            z: 72
        }
    }
}
