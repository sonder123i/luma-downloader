import QtQuick

Item {
    id: settingsRoot

    required property var tokens
    required property var stage
    property Item backdropSource: null
    // Desktop lifecycle bridge (null in isolated QML harnesses without `desktop` context).
    property var desktopBridge: null

    visible: stage.settingsOpen
    onVisibleChanged: {
        if (visible) {
            if (typeof stage.refreshRuntimeDiagnostics === "function")
                stage.refreshRuntimeDiagnostics()
            closeSettingsButton.forceActiveFocus()
        }
    }
    Keys.onEscapePressed: stage.closeSettings()
    Keys.onPressed: function(event) {
        if (event.key !== Qt.Key_Tab && event.key !== Qt.Key_Backtab) return
        const current = Window.window.activeFocusItem
        const forward = event.key === Qt.Key_Tab && !(event.modifiers & Qt.ShiftModifier)
        const next = current.nextItemInFocusChain(forward)
        let node = next
        while (node && node !== settingsRoot) node = node.parent
        const target = node ? next : closeSettingsButton
        target.forceActiveFocus(forward ? Qt.TabFocusReason : Qt.BacktabFocusReason)
        if (target !== closeSettingsButton) {
            const y = target.mapToItem(setCol, 0, 0).y
            const bottom = y + target.height + 6
            if (bottom > settingsScroll.contentY + settingsScroll.height)
                settingsScroll.contentY = bottom - settingsScroll.height
            else if (y < settingsScroll.contentY) settingsScroll.contentY = Math.max(0, y - 6)
        }
        event.accepted = true
    }
    anchors.fill: parent

    component DesktopToggle: Rectangle {
        id: row
        activeFocusOnTab: true
        Accessible.name: label
        Keys.onReturnPressed: row.toggled()
        Keys.onSpacePressed: row.toggled()
        Rectangle { anchors.fill: parent; color: "transparent"; radius: parent.radius; border.width: parent.activeFocus ? 2 : 0; border.color: settingsRoot.tokens.progress }
        property string label: ""
        property bool checked: false
        property string controlName: ""
        signal toggled()
        width: parent ? parent.width : 0
        height: 46
        radius: settingsRoot.tokens.radiusContent
        color: settingsRoot.tokens.cardSurface
        border.width: 1
        border.color: settingsRoot.tokens.borderHairline
        Row {
            anchors.fill: parent
            anchors.leftMargin: 14
            anchors.rightMargin: 14
            spacing: 12
            Text {
                anchors.verticalCenter: parent.verticalCenter
                width: parent.width - 52
                elide: Text.ElideRight
                text: row.label
                color: settingsRoot.tokens.textPrimary
                font.family: settingsRoot.tokens.fontFamily
                font.pixelSize: settingsRoot.tokens.typeMeta
            }
            // Modern sliding toggle switch
            Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                width: 40
                height: 22
                radius: 11
                color: row.checked ? settingsRoot.tokens.focusRing : settingsRoot.tokens.softFill
                border.width: settingsRoot.tokens.isContrast ? 1 : (row.checked ? 0 : 1)
                border.color: row.checked ? settingsRoot.tokens.focusRing : settingsRoot.tokens.borderHairline
                Behavior on color { enabled: !settingsRoot.tokens.isSafe; ColorAnimation { duration: 140 } }
                Rectangle {
                    y: 2
                    x: row.checked ? parent.width - width - 2 : 2
                    width: 18
                    height: 18
                    radius: 9
                    color: "#FFFFFF"
                    Behavior on x { enabled: !settingsRoot.tokens.isSafe; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                }
            }
        }
        MouseArea {
            objectName: row.controlName
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: row.toggled()
        }
    }

    component DesktopChip: Rectangle {
        id: chip
        activeFocusOnTab: true
        Accessible.name: label
        Keys.onReturnPressed: chip.clicked()
        Keys.onSpacePressed: chip.clicked()
        Rectangle { anchors.fill: parent; color: "transparent"; radius: parent.radius; border.width: parent.activeFocus ? 2 : 0; border.color: settingsRoot.tokens.progress }
        property string label: ""
        property string controlName: ""
        property bool selected: false
        property bool fixedWidth: false
        signal clicked()
        width: fixedWidth ? 64 : chipTxt.implicitWidth + 26
        height: 32
        radius: 16
        color: selected ? settingsRoot.tokens.focusRing : settingsRoot.tokens.cardSurface
        border.width: 1
        border.color: selected ? settingsRoot.tokens.focusRing : settingsRoot.tokens.borderHairline
        Text {
            id: chipTxt
            anchors.centerIn: parent
            text: chip.label
            color: chip.selected ? settingsRoot.tokens.actionText : settingsRoot.tokens.textPrimary
            font.family: settingsRoot.tokens.fontFamily
            font.pixelSize: settingsRoot.tokens.typeMicro
            font.weight: Font.DemiBold
        }
        MouseArea {
            objectName: chip.controlName
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: chip.clicked()
        }
    }

    Rectangle {
        anchors.fill: parent
        color: tokens.scrim
        MouseArea {
            anchors.fill: parent
            onClicked: stage.closeSettings()
        }
    }

    GlassSurface {
        anchors.centerIn: parent
        width: Math.min(680, parent.width - 40)
        height: Math.min(540, parent.height - 40)
        tokens: settingsRoot.tokens
        backdropSource: settingsRoot.backdropSource
        panelRadius: tokens.radiusGlass
        enableShadow: true
        denseFrost: true

        MouseArea { anchors.fill: parent } // Prevent click-through close

        Column {
            anchors.fill: parent; anchors.margins: 22; spacing: 16

            Row {
                width: parent.width; height: 42
                Text {
                    width: parent.width - 70; anchors.verticalCenter: parent.verticalCenter
                    text: "设置"
                    color: tokens.textPrimary; font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeTitle + 1; font.weight: Font.Bold
                }
                LinkButton {
                    id: closeSettingsButton
                    objectName: "closeSettingsButton"
                    anchors.verticalCenter: parent.verticalCenter
                    paletteTokens: settingsRoot.tokens
                    width: 68; height: 34; soft: true; size: 13; inset: 12
                    text: "关闭"
                    onClicked: stage.closeSettings()
                }
            }
            Rectangle { width: parent.width; height: 1; color: tokens.borderHairline }

            Flickable {
                id: settingsScroll
                objectName: "settingsScroll"
                width: parent.width
                height: parent.height - 76
                contentWidth: width
                contentHeight: setCol.implicitHeight + 10
                clip: true

                Column {
                    id: setCol
                    width: parent.width
                    spacing: 16

                    SubscriptionPanel {
                        width: parent.width
                        tokens: settingsRoot.tokens
                        service: settingsRoot.stage.subscriptions || null
                    }

                    // 1. Theme Tier Switcher (calm segmented control)
                    Column {
                        width: parent.width; spacing: 8
                        Text {
                            text: "外观"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Rectangle {
                            width: parent.width; height: 42; radius: tokens.radiusControl + 2
                            color: tokens.field; border.width: 1; border.color: tokens.borderHairline
                            Row {
                                id: themeRow
                                anchors.fill: parent; anchors.margins: 3; spacing: 3
                                Repeater {
                                    id: themeRepeater
                                    model: settingsRoot.desktopBridge
                                        ? [
                                            { key: "system", label: "跟随系统" },
                                            { key: "night", label: "深色" },
                                            { key: "day", label: "浅色" },
                                            { key: "contrast", label: "高对比" }
                                          ]
                                        : [
                                            { key: "night", label: "深色" },
                                            { key: "day", label: "浅色" },
                                            { key: "contrast", label: "高对比" }
                                          ]
                                    delegate: Rectangle {
                                        required property var modelData
                                        readonly property bool systemPref: settingsRoot.desktopBridge
                                            ? settingsRoot.desktopBridge.themePreference === "system" : false
                                        readonly property bool sel: modelData.key === "system"
                                            ? (systemPref && stage.themeTier !== "contrast")
                                            : (stage.themeTier === modelData.key
                                               && !(systemPref && modelData.key !== "contrast"))
                                        width: (parent.width - 3 * (themeRepeater.count - 1)) / themeRepeater.count
                                        height: parent.height; radius: tokens.radiusControl - 1
                                        color: sel ? (tokens.isContrast ? tokens.focusRing : tokens.cardSurface) : "transparent"
                                        activeFocusOnTab: true
                                        Accessible.name: modelData.label + (sel ? "，当前" : "")
                                        Accessible.role: Accessible.Button
                                        Keys.onReturnPressed: themeHit.choose()
                                        Keys.onSpacePressed: themeHit.choose()
                                        border.width: activeFocus ? 2 : (sel && !tokens.isContrast ? 1 : 0)
                                        border.color: activeFocus ? tokens.focusRing : tokens.borderHairline
                                        Behavior on color { enabled: !tokens.isSafe; ColorAnimation { duration: 120 } }
                                        Text {
                                            anchors.centerIn: parent; text: modelData.label
                                            color: sel ? (tokens.isContrast ? tokens.actionText : tokens.textPrimary) : tokens.textMuted
                                            font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                            font.weight: sel ? Font.DemiBold : Font.Normal
                                        }
                                        MouseArea {
                                            id: themeHit
                                            objectName: "desktopTheme_" + modelData.key
                                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                            onClicked: choose()
                                            function choose() {
                                                if (modelData.key === "system") {
                                                    if (settingsRoot.desktopBridge) settingsRoot.desktopBridge.setThemePreference("system")
                                                } else {
                                                    stage.setThemeTier(modelData.key)
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // 2. Render Tier Switcher (calm segmented control + plain description)
                    Column {
                        width: parent.width; spacing: 8
                        Row {
                            width: parent.width; spacing: 8
                            Text {
                                text: "界面动效"
                                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                            }
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: stage.renderTier === "full" ? "过渡流畅" : stage.renderTier === "balanced" ? "兼顾流畅与省电" : "关闭复杂动画"
                                color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                        }
                        Rectangle {
                            width: parent.width; height: 42; radius: tokens.radiusControl + 2
                            color: tokens.field; border.width: 1; border.color: tokens.borderHairline
                            Row {
                                anchors.fill: parent; anchors.margins: 3; spacing: 3
                                Repeater {
                                    model: [
                                        { key: "full", label: "流畅" },
                                        { key: "balanced", label: "均衡" },
                                        { key: "safe", label: "精简" }
                                    ]
                                    delegate: Rectangle {
                                        required property var modelData
                                        readonly property bool sel: stage.renderTier === modelData.key
                                        width: (parent.width - 6) / 3; height: parent.height; radius: tokens.radiusControl - 1
                                        color: sel ? (tokens.isContrast ? tokens.focusRing : tokens.cardSurface) : "transparent"
                                        activeFocusOnTab: true
                                        Accessible.name: modelData.label + (sel ? "，当前" : "")
                                        Accessible.role: Accessible.Button
                                        Keys.onReturnPressed: stage.setRenderTier(modelData.key)
                                        Keys.onSpacePressed: stage.setRenderTier(modelData.key)
                                        border.width: activeFocus ? 2 : (sel && !tokens.isContrast ? 1 : 0)
                                        border.color: activeFocus ? tokens.focusRing : tokens.borderHairline
                                        Behavior on color { enabled: !tokens.isSafe; ColorAnimation { duration: 120 } }
                                        Text {
                                            anchors.centerIn: parent; text: modelData.label
                                            color: sel ? (tokens.isContrast ? tokens.actionText : tokens.textPrimary) : tokens.textMuted
                                            font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                            font.weight: sel ? Font.DemiBold : Font.Normal
                                        }
                                        MouseArea {
                                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                            onClicked: stage.setRenderTier(modelData.key)
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // 3. Real Runtime Status & Engine Control
                    Column {
                        width: parent.width; spacing: 8
                        Text {
                            text: "服务与状态"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }
                        Rectangle {
                            width: parent.width; height: engRow.implicitHeight + 24
                            radius: tokens.radiusContent; color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                            Row {
                                id: engRow
                                anchors.fill: parent; anchors.margins: 12; spacing: 12
                                Column {
                                    width: parent.width - 120; spacing: 4
                                    Row {
                                        spacing: 7
                                        Rectangle {
                                            anchors.verticalCenter: parent.verticalCenter
                                            width: 8; height: 8; radius: 4
                                            color: stage.engineOnline ? tokens.stateVerified : tokens.stateWarning
                                        }
                                        Text {
                                            text: "网盘服务" + (stage.engineOnline ? "正常" : (" · " + (({"stopped":"未启动", "starting":"正在启动", "connecting":"正在连接", "offline":"未连接", "failed":"启动失败", "error":"连接失败"})[stage.engineState] || "未连接")))
                                            color: tokens.textPrimary
                                            font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                                        }
                                    }
                                    Text {
                                        width: parent.width; elide: Text.ElideMiddle
                                        text: "数据位置：" + stage.dataDirText
                                        color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                    }
                                }
                                Rectangle {
                                    visible: !stage.engineOnline
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 96; height: 34; radius: tokens.radiusControl
                                    color: tokens.focusRing
                                    Text {
                                        anchors.centerIn: parent; text: "重连引擎"
                                        color: tokens.actionText; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.Bold
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        activeFocusOnTab: true
                                Accessible.name: "重连引擎"
                                Keys.onReturnPressed: stage.panReconnect()
                                Keys.onSpacePressed: stage.panReconnect()
                                Rectangle {
                                    anchors.fill: parent; radius: settingsRoot.tokens.radiusControl
                                    color: "transparent"; border.width: parent.activeFocus ? 2 : 0
                                    border.color: settingsRoot.tokens.progress
                                }
                                onClicked: stage.panReconnect()
                                    }
                                }
                            }
                        }
                        // Local runtime & session health status (read-only, no secrets)
                        Rectangle {
                            objectName: "runtimeDiagnosticsCard"
                            width: parent.width; height: diagRow.implicitHeight + 24
                            radius: tokens.radiusContent; color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                            Row {
                                id: diagRow
                                anchors.fill: parent; anchors.margins: 10; spacing: 12
                                Column {
                                    width: parent.width - 110; spacing: 3
                                    Text {
                                        width: parent.width; elide: Text.ElideRight
                                        text: "解析内核：" + (stage.coreUpdateStatusText || "当前使用内置解析内核")
                                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.DemiBold
                                    }
                                    Text {
                                        width: parent.width; elide: Text.ElideRight
                                        text: "长效登录：" + (stage.biliTvStatusText || "未检查")
                                        color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                    }
                                    Text {
                                        width: parent.width; elide: Text.ElideRight
                                        text: "会话健康：" + (stage.loginHealthStatusText || "未检查")
                                        color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                    }
                                }
                                Rectangle {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 86; height: 32; radius: tokens.radiusControl
                                    color: tokens.cardSurface
                                    border.width: 1; border.color: tokens.borderHairline
                                    Text {
                                        anchors.centerIn: parent; text: "检查状态"
                                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.DemiBold
                                    }
                                    MouseArea {
                                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                        activeFocusOnTab: true
                                        objectName: "refreshRuntimeDiagnosticsBtn"
                                        Accessible.name: "检查内核与登录状态"
                                        Keys.onReturnPressed: if (typeof stage.refreshRuntimeDiagnostics === "function") stage.refreshRuntimeDiagnostics()
                                        Keys.onSpacePressed: if (typeof stage.refreshRuntimeDiagnostics === "function") stage.refreshRuntimeDiagnostics()
                                        Rectangle {
                                            anchors.fill: parent; radius: settingsRoot.tokens.radiusControl
                                            color: "transparent"; border.width: parent.activeFocus ? 2 : 0
                                            border.color: settingsRoot.tokens.progress
                                        }
                                        onClicked: if (typeof stage.refreshRuntimeDiagnostics === "function") stage.refreshRuntimeDiagnostics()
                                    }
                                }
                            }
                        }
                        // Signed app update card (ECDSA P-256, opt-in check, multi-mirror)
                        Rectangle {
                            id: appUpdateCard
                            objectName: "appUpdateCard"
                            readonly property var upd: stage.updater || null
                            width: parent.width; height: updCol.implicitHeight + 24
                            radius: tokens.radiusContent; color: tokens.cardSurface; border.width: 1
                            border.color: (upd && upd.available) ? tokens.accentBlue : tokens.borderHairline
                            Column {
                                id: updCol
                                anchors.fill: parent; anchors.margins: 10; spacing: 8
                                Row {
                                    width: parent.width; spacing: 10
                                    Column {
                                        width: Math.max(80, parent.width - updActions.implicitWidth - 10); spacing: 2
                                        Text {
                                            width: parent.width; elide: Text.ElideRight
                                            text: {
                                                const u = appUpdateCard.upd
                                                if (!u) return "软件更新"
                                                if (u.available) {
                                                    const sz = u.sizeLabel ? (" · " + u.sizeLabel) : ""
                                                    return "发现新版本 v" + u.version + sz
                                                }
                                                return "当前版本 v" + u.currentVersion
                                            }
                                            color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.DemiBold
                                        }
                                        Text {
                                            width: parent.width; wrapMode: Text.Wrap
                                            text: (appUpdateCard.upd && appUpdateCard.upd.message)
                                                ? appUpdateCard.upd.message
                                                : "使用 ECDSA 签名清单与 SHA-256 校验，仅在点击时联网检查。"
                                            color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                        }
                                    }
                                    Row {
                                        id: updActions
                                        anchors.verticalCenter: parent.verticalCenter
                                        spacing: 6
                                        LinkButton {
                                            objectName: "openReleasesBtn"
                                            paletteTokens: tokens
                                            visible: Boolean(appUpdateCard.upd && (appUpdateCard.upd.status === "error" || (appUpdateCard.upd.message && appUpdateCard.upd.message.indexOf("尚未配置") >= 0)))
                                            soft: true
                                            size: 12; inset: 8
                                            text: "发布页"
                                            onClicked: if (appUpdateCard.upd) appUpdateCard.upd.openReleasesPage()
                                        }
                                        LinkButton {
                                            objectName: "checkAppUpdateBtn"
                                            paletteTokens: tokens
                                            soft: true
                                            size: 12; inset: 10
                                            text: {
                                                const u = appUpdateCard.upd
                                                if (!u) return "检查更新"
                                                if (u.status === "checking") return "检查中…"
                                                if (u.status === "downloading") return u.progress + "%"
                                                if (u.canInstall) return "安装重启"
                                                if (u.status === "error" && u.available) return "重试下载"
                                                if (u.available) return "下载更新"
                                                return "检查更新"
                                            }
                                            enabled: {
                                                const u = appUpdateCard.upd
                                                return Boolean(u && u.status !== "checking" && u.status !== "downloading")
                                            }
                                            onClicked: {
                                                const u = appUpdateCard.upd
                                                if (!u) return
                                                if (u.canInstall) u.installUpdate()
                                                else if (u.available) u.downloadUpdate()
                                                else u.checkForUpdates()
                                            }
                                        }
                                    }
                                }
                                Rectangle {
                                    objectName: "appUpdateProgressBar"
                                    visible: Boolean(appUpdateCard.upd && appUpdateCard.upd.status === "downloading")
                                    width: parent.width; height: 4; radius: 2
                                    color: tokens.borderHairline
                                    Rectangle {
                                        height: parent.height; radius: 2
                                        width: parent.width * Math.max(0, Math.min(100, appUpdateCard.upd ? appUpdateCard.upd.progress : 0)) / 100
                                        color: tokens.accentBlue
                                        Behavior on width { NumberAnimation { duration: 120 } }
                                    }
                                }
                                Row {
                                    visible: Boolean(appUpdateCard.upd && appUpdateCard.upd.available && appUpdateCard.upd.mirrors && appUpdateCard.upd.mirrors.length > 1)
                                    spacing: 6
                                    Repeater {
                                        model: (appUpdateCard.upd && appUpdateCard.upd.mirrors) ? appUpdateCard.upd.mirrors : []
                                        delegate: LinkButton {
                                            required property var modelData
                                            required property int index
                                            paletteTokens: tokens
                                            size: 12; inset: 9
                                            soft: true
                                            selected: Boolean(appUpdateCard.upd && appUpdateCard.upd.selectedMirrorIndex === index)
                                            text: String(modelData.name || modelData.id || ("线路 " + (index + 1)))
                                            onClicked: if (appUpdateCard.upd) appUpdateCard.upd.selectMirror(index)
                                        }
                                    }
                                }
                                Text {
                                    visible: Boolean(appUpdateCard.upd && appUpdateCard.upd.available && appUpdateCard.upd.releaseNotes)
                                    width: parent.width; wrapMode: Text.Wrap
                                    text: appUpdateCard.upd ? String(appUpdateCard.upd.releaseNotes || "") : ""
                                    color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                }
                            }
                        }
                        // Clipboard Watch Switch (modern sliding toggle)
                        Rectangle {
                            width: parent.width; height: 46; radius: tokens.radiusContent
                            color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                            Row {
                                anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14; spacing: 12
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter; width: parent.width - 52
                                    elide: Text.ElideRight
                                    text: "自动识别剪贴板链接"
                                    color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                }
                                Rectangle {
                                    anchors.verticalCenter: parent.verticalCenter; width: 40; height: 22; radius: 11
                                    color: stage.clipboardWatch ? tokens.focusRing : tokens.softFill
                                    border.width: tokens.isContrast ? 1 : (stage.clipboardWatch ? 0 : 1)
                                    border.color: stage.clipboardWatch ? tokens.focusRing : tokens.borderHairline
                                    Behavior on color { enabled: !tokens.isSafe; ColorAnimation { duration: 140 } }
                                    Rectangle {
                                        y: 2
                                        x: stage.clipboardWatch ? parent.width - width - 2 : 2
                                        width: 18; height: 18; radius: 9
                                        color: "#FFFFFF"
                                        Behavior on x { enabled: !tokens.isSafe; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                                    }
                                }
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                activeFocusOnTab: true
                                Accessible.name: "检测剪贴板中的链接"
                                Keys.onReturnPressed: stage.setClipboardWatch(!stage.clipboardWatch)
                                Keys.onSpacePressed: stage.setClipboardWatch(!stage.clipboardWatch)
                                Rectangle {
                                    anchors.fill: parent; radius: settingsRoot.tokens.radiusControl
                                    color: "transparent"; border.width: parent.activeFocus ? 2 : 0
                                    border.color: settingsRoot.tokens.progress
                                }
                                onClicked: stage.setClipboardWatch(!stage.clipboardWatch)
                            }
                        }
                    }

                    // 4. Hotkey Reference
                    Rectangle {
                        width: parent.width; height: hkCol.implicitHeight + 20
                        radius: tokens.radiusContent; color: tokens.stageBg2; border.width: 1; border.color: tokens.borderHairline
                        Column {
                            id: hkCol; anchors.fill: parent; anchors.margins: 10; spacing: 4
                            Text {
                                text: "快捷键"
                                color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.Bold
                            }
                            Text {
                                width: parent.width; wrapMode: Text.Wrap
                                text: "Ctrl+1 至 4 切换页面 · Ctrl+L 输入链接 · Ctrl+I 导入文件 · Ctrl+Enter 解析多行链接 · Esc 收起"
                                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                        }
                    }

                    // 5. Desktop lifecycle, directories, notifications, hotkey & about (classic desktop settings)
                    Column {
                        id: desktopCol
                        visible: !!settingsRoot.desktopBridge
                        width: parent.width; spacing: 8
                        readonly property var d: settingsRoot.desktopBridge

                        Text {
                            text: "桌面与通知"
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                        }

                        DesktopToggle {
                            label: "关闭窗口时最小化到系统托盘"
                            checked: !!desktopCol.d && desktopCol.d.minimizeToTray
                            controlName: "desktopMinimizeToTray"
                            onToggled: if (desktopCol.d) desktopCol.d.setMinimizeToTray(!desktopCol.d.minimizeToTray)
                        }
                        DesktopToggle {
                            label: "下载完成后发送桌面通知"
                            checked: !!desktopCol.d && desktopCol.d.notifyOnComplete
                            controlName: "desktopNotifyOnComplete"
                            onToggled: if (desktopCol.d) desktopCol.d.setNotifyOnComplete(!desktopCol.d.notifyOnComplete)
                        }
                        Text {
                            objectName: "desktopTrayStatus"
                            width: parent.width; wrapMode: Text.Wrap
                            text: !desktopCol.d ? "" : (desktopCol.d.trayAvailable
                                ? "系统托盘：可用。关闭窗口会收进托盘并继续下载。"
                                : "系统托盘：不可用。关闭窗口时如有任务运行会先提示，不会留下无入口的后台进程。")
                            color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                        }

                        // Download directories
                        Rectangle {
                            width: parent.width; height: dirCol.implicitHeight + 20
                            radius: tokens.radiusContent; color: tokens.stageBg2; border.width: 1; border.color: tokens.borderHairline
                            Column {
                                id: dirCol
                                anchors.fill: parent; anchors.margins: 10; spacing: 6
                                Text {
                                    text: "默认保存目录"
                                    color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                }
                                Row {
                                    width: parent.width; spacing: 8
                                    Text {
                                        width: parent.width - 144; anchors.verticalCenter: parent.verticalCenter
                                        elide: Text.ElideMiddle
                                        text: desktopCol.d ? desktopCol.d.defaultDownloadDir : ""
                                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                    }
                                    DesktopChip {
                                        label: "更改"; controlName: "desktopChooseDefaultDir"; fixedWidth: true
                                        onClicked: if (desktopCol.d) desktopCol.d.chooseDirectory("default")
                                    }
                                    DesktopChip {
                                        label: "恢复默认"; controlName: "desktopResetDefaultDir"; fixedWidth: true
                                        onClicked: if (desktopCol.d) desktopCol.d.resetDirectory("default")
                                    }
                                }
                                Text {
                                    text: "视频独立默认目录（可选）"
                                    color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                }
                                Row {
                                    width: parent.width; spacing: 8
                                    Text {
                                        width: parent.width - 144; anchors.verticalCenter: parent.verticalCenter
                                        elide: Text.ElideMiddle
                                        text: desktopCol.d ? desktopCol.d.videoDownloadDirDisplay : ""
                                        color: desktopCol.d && desktopCol.d.videoDownloadDir.length > 0 ? tokens.textPrimary : tokens.textMuted
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                    }
                                    DesktopChip {
                                        label: "更改"; controlName: "desktopChooseVideoDir"; fixedWidth: true
                                        onClicked: if (desktopCol.d) desktopCol.d.chooseDirectory("video")
                                    }
                                    DesktopChip {
                                        label: "恢复跟随"; controlName: "desktopResetVideoDir"; fixedWidth: true
                                        onClicked: if (desktopCol.d) desktopCol.d.resetDirectory("video")
                                    }
                                }
                                Text {
                                    objectName: "desktopDirectoryError"
                                    visible: !!desktopCol.d && desktopCol.d.directoryError.length > 0
                                    width: parent.width; wrapMode: Text.Wrap
                                    text: desktopCol.d ? desktopCol.d.directoryError : ""
                                    color: tokens.stateWarning; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                }
                            }
                        }

                        // Single-video default output
                        Column {
                            width: parent.width; spacing: 6
                            Text {
                                text: "单视频默认输出（批量下载仍按视频处理）"
                                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                            Row {
                                width: parent.width; spacing: 8
                                DesktopChip {
                                    label: "视频成品"; controlName: "desktopOutput_video"
                                    selected: !!desktopCol.d && desktopCol.d.videoDefaultOutput === "video"
                                    onClicked: if (desktopCol.d) desktopCol.d.setVideoDefaultOutput("video")
                                }
                                DesktopChip {
                                    label: "仅音频"; controlName: "desktopOutput_audio"
                                    selected: !!desktopCol.d && desktopCol.d.videoDefaultOutput === "audio"
                                    onClicked: if (desktopCol.d) desktopCol.d.setVideoDefaultOutput("audio")
                                }
                                DesktopChip {
                                    label: "仅封面"; controlName: "desktopOutput_cover"
                                    selected: !!desktopCol.d && desktopCol.d.videoDefaultOutput === "cover"
                                    onClicked: if (desktopCol.d) desktopCol.d.setVideoDefaultOutput("cover")
                                }
                            }
                        }

                        // Global hotkey
                        Rectangle {
                            width: parent.width; height: hotkeyCol.implicitHeight + 20
                            radius: tokens.radiusContent; color: tokens.stageBg2; border.width: 1; border.color: tokens.borderHairline
                            Column {
                                id: hotkeyCol
                                anchors.fill: parent; anchors.margins: 10; spacing: 8
                                DesktopToggle {
                                    label: "全局快捷键唤出窗口"
                                    checked: !!desktopCol.d && desktopCol.d.hotkeyEnabled
                                    controlName: "desktopHotkeyEnabled"
                                    onToggled: if (desktopCol.d) desktopCol.d.setHotkeyEnabled(!desktopCol.d.hotkeyEnabled)
                                }
                                Row {
                                    width: parent.width; spacing: 8
                                    Rectangle {
                                        width: parent.width - 76; height: 34; radius: 10
                                        color: tokens.cardSurface
                                        border.width: 1; border.color: hkInput.activeFocus ? tokens.focusRing : tokens.borderHairline
                                        TextInput {
                                            id: hkInput
                                            objectName: "desktopHotkeyInput"
                                            anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10
                                            verticalAlignment: TextInput.AlignVCenter
                                            color: tokens.textPrimary
                                            font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                            selectByMouse: true; maximumLength: 64
                                            text: desktopCol.d ? desktopCol.d.hotkey : ""
                                            onAccepted: {
                                                if (!desktopCol.d) return
                                                desktopCol.d.setHotkey(hkInput.text)
                                                hkInput.text = Qt.binding(function() { return desktopCol.d ? desktopCol.d.hotkey : "" })
                                            }
                                        }
                                    }
                                    DesktopChip {
                                        id: hotkeyApply
                                        label: "应用"; controlName: "desktopHotkeyApply"; fixedWidth: true
                                        onClicked: {
                                            if (!desktopCol.d) return
                                            desktopCol.d.setHotkey(hkInput.text)
                                            hkInput.text = Qt.binding(function() { return desktopCol.d ? desktopCol.d.hotkey : "" })
                                        }
                                    }
                                }
                                Text {
                                    objectName: "desktopHotkeyError"
                                    visible: !!desktopCol.d && desktopCol.d.hotkeyError.length > 0
                                    width: parent.width; wrapMode: Text.Wrap
                                    text: desktopCol.d ? desktopCol.d.hotkeyError : ""
                                    color: tokens.stateWarning; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                }
                                Text {
                                    objectName: "desktopHotkeyUnsupported"
                                    visible: !!desktopCol.d && !desktopCol.d.hotkeySupported
                                    width: parent.width; wrapMode: Text.Wrap
                                    text: "当前系统不支持全局快捷键。"
                                    color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                }
                            }
                        }

                        Text {
                            objectName: "desktopSettingsError"
                            visible: !!desktopCol.d && desktopCol.d.settingsError.length > 0
                            width: parent.width; wrapMode: Text.Wrap
                            text: desktopCol.d ? desktopCol.d.settingsError : ""
                            color: tokens.stateWarning; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                        }

                        Row {
                            width: parent.width; spacing: 10
                            DesktopChip {
                                label: "退出应用…"; controlName: "desktopQuitButton"
                                onClicked: if (desktopCol.d) desktopCol.d.requestQuit()
                            }
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: "有任务运行时先确认，再暂停并保存队列"
                                color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                        }

                        // About & third-party notice (classic settings entry)
                        Rectangle {
                            width: parent.width; height: aboutCol.implicitHeight + 20
                            radius: tokens.radiusContent; color: tokens.stageBg2; border.width: 1; border.color: tokens.borderHairline
                            Column {
                                id: aboutCol
                                anchors.fill: parent; anchors.margins: 10; spacing: 6
                                Text {
                                    objectName: "desktopAboutVersion"
                                    text: desktopCol.d ? desktopCol.d.versionText : ""
                                    color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.Bold
                                }
                                Text {
                                    width: parent.width; wrapMode: Text.Wrap
                                    text: desktopCol.d ? desktopCol.d.tagline : ""
                                    color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                }
                                DesktopChip {
                                    label: "关于与第三方声明"; controlName: "desktopOpenAbout"
                                    onClicked: if (desktopCol.d) desktopCol.d.showAbout()
                                }
                                Text {
                                    objectName: "desktopAboutNotice"
                                    width: parent.width; wrapMode: Text.Wrap
                                    text: desktopCol.d ? desktopCol.d.aboutNotice : ""
                                    color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
