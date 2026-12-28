import QtQuick

Item {
    id: settingsRoot

    required property var tokens
    required property var stage
    property Item backdropSource: null
    property var desktopBridge: null
    property string activeTab: "general"
    property string coreMessage: ""

    readonly property var d: settingsRoot.desktopBridge
    readonly property var pf: (d && d.prefs) ? d.prefs : ({})
    readonly property var navItems: [
        { key: "general",  label: "常规",       glyph: "settings" },
        { key: "fonts",    label: "字体",       glyph: "document" },
        { key: "download", label: "下载",       glyph: "arrow" },
        { key: "danmaku",  label: "字幕与弹幕", glyph: "options" },
        { key: "notify",   label: "通知",       glyph: "check" },
        { key: "network",  label: "网络与登录", glyph: "chain" },
        { key: "core",     label: "解析内核",   glyph: "retry" },
        { key: "cloud",    label: "云盘备份",   glyph: "cloud" },
        { key: "lan",      label: "局域网协作", glyph: "chain" },
        { key: "help",     label: "新手帮助",   glyph: "more" },
        { key: "about",    label: "关于",       glyph: "account" }
    ]

    function showAppUpdate() {
        activeTab = "about"
        settingsScroll.cancelFlick()
        settingsScroll.contentY = 0
        stage.openSettings()
    }

    function prefBool(key, fallback) {
        if (pf && pf[key] !== undefined) return Boolean(pf[key])
        return Boolean(fallback)
    }
    function prefVal(key, fallback) {
        if (pf && pf[key] !== undefined && pf[key] !== null) return pf[key]
        return fallback
    }
    function setPref(key, val) {
        if (d && typeof d.setPref === "function") d.setPref(key, val)
    }
    function tabTitle() {
        for (let i = 0; i < navItems.length; i++) {
            if (navItems[i].key === activeTab) return navItems[i].label
        }
        return "设置"
    }

    visible: stage.settingsOpen
    onVisibleChanged: {
        if (visible) {
            coreMessage = ""
            if (typeof stage.refreshRuntimeDiagnostics === "function")
                stage.refreshRuntimeDiagnostics()
            closeSettingsButton.forceActiveFocus()
        }
    }
    Keys.onEscapePressed: stage.closeSettings()
    Keys.onTabPressed: function(event) {
        // Keep Tab focus trapped inside the open settings overlay.
        event.accepted = true
        closeSettingsButton.forceActiveFocus()
    }
    Keys.onBacktabPressed: function(event) {
        event.accepted = true
        closeSettingsButton.forceActiveFocus()
    }
    anchors.fill: parent

    // --------------------------------------------------------- reusable parts
    component Hairline: Rectangle {
        width: parent ? parent.width : 0
        height: 1
        color: settingsRoot.tokens.borderHairline
    }

    component SectionHeading: Text {
        color: settingsRoot.tokens.textPrimary
        font.family: settingsRoot.tokens.fontFamily
        font.pixelSize: settingsRoot.tokens.typeMeta
        font.weight: Font.DemiBold
        topPadding: 14
        bottomPadding: 4
    }

    component ToggleSwitch: Rectangle {
        id: sw
        property bool checked: false
        property string controlName: ""
        property string accessibleLabel: ""
        signal toggled()
        activeFocusOnTab: true
        Accessible.name: accessibleLabel
        Keys.onReturnPressed: sw.toggled()
        Keys.onSpacePressed: sw.toggled()
        width: 42; height: 24; radius: 12
        color: sw.checked ? settingsRoot.tokens.action : settingsRoot.tokens.softFill
        border.width: settingsRoot.tokens.isContrast ? 1 : (sw.checked ? 0 : 1)
        border.color: sw.checked ? settingsRoot.tokens.action : settingsRoot.tokens.borderHairline
        Behavior on color { enabled: !settingsRoot.tokens.isSafe; ColorAnimation { duration: 140 } }
        Rectangle {
            y: 3
            x: sw.checked ? parent.width - width - 3 : 3
            width: 18; height: 18; radius: 9
            color: sw.checked ? settingsRoot.tokens.actionText : (settingsRoot.tokens.isDay ? "#FFFFFF" : "#D4D4D8")
            Behavior on x { enabled: !settingsRoot.tokens.isSafe; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
        }
        MouseArea {
            objectName: sw.controlName
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: sw.toggled()
        }
    }

    component SettingRow: Item {
        id: srow
        property string title: ""
        property string hint: ""
        property bool divider: true
        default property alias control: ctrlSlot.data
        width: parent ? parent.width : 0
        height: Math.max(58, txtCol.implicitHeight + 22, ctrlSlot.implicitHeight + 22)

        Column {
            id: txtCol
            anchors.left: parent.left
            anchors.right: ctrlSlot.left
            anchors.rightMargin: 18
            anchors.verticalCenter: parent.verticalCenter
            spacing: 3
            Text {
                width: parent.width
                text: srow.title
                color: settingsRoot.tokens.textPrimary
                font.family: settingsRoot.tokens.fontFamily
                font.pixelSize: settingsRoot.tokens.typeBody
                font.weight: Font.DemiBold
                wrapMode: Text.Wrap
            }
            Text {
                visible: srow.hint.length > 0 && settingsRoot.prefBool("show_hints", true)
                width: parent.width
                text: srow.hint
                color: settingsRoot.tokens.textMuted
                font.family: settingsRoot.tokens.fontFamily
                font.pixelSize: settingsRoot.tokens.typeMicro
                wrapMode: Text.Wrap
                lineHeight: 1.32
            }
        }
        Row {
            id: ctrlSlot
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: 6
        }
        Hairline {
            visible: srow.divider
            anchors.bottom: parent.bottom
        }
    }

    component DesktopChip: Rectangle {
        id: chip
        activeFocusOnTab: true
        Accessible.name: label
        Keys.onReturnPressed: chip.clicked()
        Keys.onSpacePressed: chip.clicked()
        property string label: ""
        property string controlName: ""
        property bool selected: false
        property bool primaryStyle: false
        property bool fixedWidth: false
        signal clicked()
        width: fixedWidth ? 76 : Math.max(62, chipTxt.implicitWidth + 24)
        height: 32
        radius: settingsRoot.tokens.radiusControl
        color: (selected || primaryStyle) ? settingsRoot.tokens.focusRing : settingsRoot.tokens.softFill
        border.width: activeFocus ? 2 : (settingsRoot.tokens.isContrast || !(selected || primaryStyle) ? 1 : 0)
        border.color: activeFocus ? settingsRoot.tokens.progress : (selected || primaryStyle) ? settingsRoot.tokens.focusRing : settingsRoot.tokens.borderHairline
        Behavior on color { enabled: !settingsRoot.tokens.isSafe; ColorAnimation { duration: 120 } }
        Text {
            id: chipTxt
            anchors.centerIn: parent
            text: chip.label
            color: (chip.selected || chip.primaryStyle) ? settingsRoot.tokens.actionText : settingsRoot.tokens.textPrimary
            font.family: settingsRoot.tokens.fontFamily
            font.pixelSize: settingsRoot.tokens.typeMicro
            font.weight: (chip.selected || chip.primaryStyle) ? Font.DemiBold : Font.Normal
        }
        MouseArea {
            objectName: chip.controlName
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: chip.clicked()
        }
    }

    component SegGroup: Rectangle {
        id: seg
        property var items: []
        property var currentValue: ""
        signal picked(var value)
        height: 36
        width: segRow.implicitWidth + 6
        radius: settingsRoot.tokens.radiusControl + 1
        color: settingsRoot.tokens.field
        border.width: 1
        border.color: settingsRoot.tokens.borderHairline
        Row {
            id: segRow
            anchors.centerIn: parent
            spacing: 2
            Repeater {
                model: seg.items
                delegate: Rectangle {
                    required property var modelData
                    readonly property bool sel: String(seg.currentValue) === String(modelData.value)
                    width: Math.max(52, sTxt.implicitWidth + 20)
                    height: 30
                    radius: settingsRoot.tokens.radiusControl - 2
                    color: sel ? (settingsRoot.tokens.isContrast ? settingsRoot.tokens.focusRing : settingsRoot.tokens.cardSurface) : "transparent"
                    border.width: sel && !settingsRoot.tokens.isContrast ? 1 : 0
                    border.color: settingsRoot.tokens.borderHairline
                    Text {
                        id: sTxt
                        anchors.centerIn: parent
                        text: modelData.label
                        color: sel ? (settingsRoot.tokens.isContrast ? settingsRoot.tokens.actionText : settingsRoot.tokens.textPrimary) : settingsRoot.tokens.textMuted
                        font.family: settingsRoot.tokens.fontFamily
                        font.pixelSize: settingsRoot.tokens.typeMicro
                        font.weight: sel ? Font.DemiBold : Font.Normal
                    }
                    MouseArea {
                        objectName: modelData.objectName || ""
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: seg.picked(modelData.value)
                    }
                }
            }
        }
    }

    // -------------------------------------------------------------- backdrop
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
        width: Math.min(860, parent.width - 40)
        height: Math.min(612, parent.height - 40)
        tokens: settingsRoot.tokens
        backdropSource: settingsRoot.backdropSource
        panelRadius: tokens.radiusGlass
        enableShadow: true
        denseFrost: true

        MouseArea { anchors.fill: parent } // Prevent click-through close

        Row {
            anchors.fill: parent

            // ----------------------------------------------- Left nav sidebar
            Rectangle {
                width: 184
                height: parent.height
                color: tokens.isContrast ? tokens.stageBg1 : tokens.field
                radius: tokens.radiusGlass

                // Square off right corners to meet divider seamlessly
                Rectangle {
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    width: tokens.radiusGlass
                    color: parent.color
                }

                Column {
                    anchors.fill: parent
                    anchors.topMargin: 22
                    anchors.leftMargin: 12
                    anchors.rightMargin: 12
                    spacing: 3

                    Text {
                        text: "设置"
                        color: tokens.textPrimary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeTitle + 2
                        font.weight: Font.Bold
                        leftPadding: 10
                        bottomPadding: 12
                    }

                    Repeater {
                        model: settingsRoot.navItems
                        delegate: Rectangle {
                            required property var modelData
                            readonly property bool active: settingsRoot.activeTab === modelData.key
                            width: parent.width
                            height: 38
                            radius: tokens.radiusControl
                            color: active ? tokens.softFill : navHit.containsMouse ? tokens.hoverFill : "transparent"
                            Behavior on color { enabled: !tokens.isSafe; ColorAnimation { duration: 110 } }
                            Row {
                                anchors.fill: parent
                                anchors.leftMargin: 12
                                anchors.rightMargin: 10
                                spacing: 10
                                LinkGlyph {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 16
                                    name: modelData.glyph
                                    ink: active ? tokens.textPrimary : tokens.textMuted
                                }
                                Text {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: modelData.label
                                    color: active ? tokens.textPrimary : tokens.textSecondary
                                    font.family: tokens.fontFamily
                                    font.pixelSize: tokens.typeMeta
                                    font.weight: active ? Font.DemiBold : Font.Normal
                                }
                            }
                            MouseArea {
                                id: navHit
                                objectName: "settingsTab_" + modelData.key
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    settingsRoot.activeTab = modelData.key
                                    settingsScroll.contentY = 0
                                }
                            }
                        }
                    }
                }
            }

            // Vertical divider
            Rectangle {
                width: 1
                height: parent.height
                color: tokens.borderHairline
            }

            // --------------------------------------------- Right content pane
            Rectangle {
                width: parent.width - 185
                height: parent.height
                color: tokens.cardSurface
                radius: tokens.radiusGlass
                // Square off left corners to meet vertical divider cleanly
                Rectangle {
                    anchors.left: parent.left
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    width: tokens.radiusGlass
                    color: parent.color
                }

                // Sticky pane header
                Item {
                    id: paneHeader
                    anchors.top: parent.top
                    anchors.left: parent.left
                    anchors.right: parent.right
                    height: 60

                    Text {
                        anchors.left: parent.left
                        anchors.leftMargin: 28
                        anchors.verticalCenter: parent.verticalCenter
                        text: settingsRoot.tabTitle()
                        color: tokens.textPrimary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeTitle
                        font.weight: Font.Bold
                    }
                    LinkButton {
                        id: closeSettingsButton
                        objectName: "closeSettingsButton"
                        anchors.right: parent.right
                        anchors.rightMargin: 18
                        anchors.verticalCenter: parent.verticalCenter
                        paletteTokens: settingsRoot.tokens
                        width: 68; height: 34; soft: true; size: 13; inset: 12
                        text: "关闭"
                        onClicked: stage.closeSettings()
                    }
                    Hairline {
                        anchors.bottom: parent.bottom
                        anchors.left: parent.left
                        anchors.right: parent.right
                    }
                }

                Flickable {
                    id: settingsScroll
                    objectName: "settingsScroll"
                    anchors.top: paneHeader.bottom
                    anchors.bottom: parent.bottom
                    anchors.left: parent.left
                    anchors.right: parent.right
                    contentWidth: width
                    contentHeight: Math.max(height, activeCol.implicitHeight + 48)
                    clip: true

                    Column {
                        id: activeCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.leftMargin: 28
                        anchors.rightMargin: 28
                        anchors.top: parent.top
                        anchors.topMargin: 10
                        spacing: 0

                        // ==================================== 1. 常规
                        Column {
                            visible: settingsRoot.activeTab === "general"
                            width: parent.width

                            SettingRow {
                                title: "外观"
                                hint: "跟随 Windows 系统深浅色，或手动固定主题。"
                                SegGroup {
                                    currentValue: {
                                        const sysPref = settingsRoot.d ? settingsRoot.d.themePreference === "system" : false
                                        if (stage.themeTier === "contrast") return "contrast"
                                        if (sysPref) return "system"
                                        return stage.themeTier
                                    }
                                    items: settingsRoot.d
                                        ? [
                                            { value: "system", label: "跟随系统", objectName: "desktopTheme_system" },
                                            { value: "night", label: "深色", objectName: "desktopTheme_night" },
                                            { value: "day", label: "浅色", objectName: "desktopTheme_day" },
                                            { value: "contrast", label: "高对比", objectName: "desktopTheme_contrast" }
                                          ]
                                        : [
                                            { value: "night", label: "深色", objectName: "desktopTheme_night" },
                                            { value: "day", label: "浅色", objectName: "desktopTheme_day" },
                                            { value: "contrast", label: "高对比", objectName: "desktopTheme_contrast" }
                                          ]
                                    onPicked: function(val) {
                                        if (val === "system") {
                                            if (settingsRoot.d) settingsRoot.d.setThemePreference("system")
                                        } else {
                                            stage.setThemeTier(val)
                                        }
                                    }
                                }
                            }

                            SectionHeading { text: "光学氛围（V4）" }
                            SettingRow {
                                title: "冷暖基底"
                                hint: "黑曜石 / 暖炭为深色护眼，水晶白 / 暖纸白为浅色通透。"
                                SegGroup {
                                    currentValue: tokens.substrate
                                    items: [
                                        { value: "obsidian",  label: "黑曜石", objectName: "substrateObsidian" },
                                        { value: "warm",      label: "暖炭",   objectName: "substrateWarm" },
                                        { value: "crystal",   label: "水晶白", objectName: "substrateCrystal" },
                                        { value: "alabaster", label: "暖纸白", objectName: "substrateAlabaster" }
                                    ]
                                    onPicked: function(val) {
                                        tokens.substrate = val
                                        if (d && typeof d.setPref === "function") d.setPref("ui_substrate", val)
                                        if (typeof stage.setThemeTier === "function") {
                                            stage.setThemeTier((val === "crystal" || val === "alabaster") ? "day" : "night")
                                        }
                                    }
                                }
                            }
                            SettingRow {
                                title: "暗场字符波纹"
                                hint: "仅在首页空白处轻柔呼吸，网盘/队列/历史/选集列表保持纯底；静止自动 0fps 休眠。"
                                ToggleSwitch {
                                    checked: tokens.glyphBackdropEnabled
                                    accessibleLabel: "底部环境光雾"
                                    onToggled: {
                                        tokens.glyphBackdropEnabled = !tokens.glyphBackdropEnabled
                                        if (d && typeof d.setPref === "function") d.setPref("ui_glyph_backdrop", tokens.glyphBackdropEnabled)
                                    }
                                }
                            }
                            SettingRow {
                                title: "光晕强度"
                                hint: "控制光雾与波纹的氛围浓度。"
                                SegGroup {
                                    currentValue: tokens.glowPower <= 0.45 ? "soft" : (tokens.glowPower >= 0.85 ? "vivid" : "std")
                                    items: [
                                        { value: "soft",  label: "柔和" },
                                        { value: "std",   label: "标准" },
                                        { value: "vivid", label: "浓郁" }
                                    ]
                                    onPicked: function(val) {
                                        tokens.glowPower = val === "soft" ? 0.40 : (val === "vivid" ? 0.90 : 0.65)
                                        if (d && typeof d.setPref === "function") d.setPref("ui_glow_power", tokens.glowPower)
                                    }
                                }
                            }

                            SettingRow {
                                visible: !!settingsRoot.d
                                title: "深色时使用纯黑背景"
                                hint: "适合 OLED 屏幕，降低夜晚视觉亮度。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("oled_pure_black", false)
                                    accessibleLabel: "深色时使用纯黑背景"
                                    onToggled: settingsRoot.setPref("oled_pure_black", !settingsRoot.prefBool("oled_pure_black", false))
                                }
                            }

                            SettingRow {
                                title: "界面动效"
                                hint: stage.renderTier === "full" ? "启用完整过渡动画。" : stage.renderTier === "balanced" ? "兼顾流畅感与省电。" : "关闭复杂动画，响应最干脆。"
                                SegGroup {
                                    currentValue: stage.renderTier
                                    items: [
                                        { value: "full", label: "流畅" },
                                        { value: "balanced", label: "均衡" },
                                        { value: "safe", label: "精简" }
                                    ]
                                    onPicked: function(val) { stage.setRenderTier(val) }
                                }
                            }

                            SettingRow {
                                visible: !!settingsRoot.d
                                title: "显示功能说明"
                                hint: "在每个设置项下方显示简短中文说明，帮助快速理解用途。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("show_hints", true)
                                    accessibleLabel: "显示功能说明"
                                    onToggled: settingsRoot.setPref("show_hints", !settingsRoot.prefBool("show_hints", true))
                                }
                            }

                            SettingRow {
                                title: "自动识别剪贴板链接"
                                hint: "复制视频或网盘链接后温和提示导入。"
                                ToggleSwitch {
                                    checked: stage.clipboardWatch
                                    accessibleLabel: "自动识别剪贴板链接"
                                    onToggled: stage.setClipboardWatch(!stage.clipboardWatch)
                                }
                            }

                            SettingRow {
                                visible: !!settingsRoot.d
                                title: "关闭窗口时最小化到系统托盘"
                                hint: !settingsRoot.d ? "" : (settingsRoot.d.trayAvailable
                                    ? "关闭窗口后继续在后台完成下载，点击托盘图标可随时唤回。"
                                    : "当前系统托盘不可用；关闭窗口时若有任务运行会先确认。")
                                ToggleSwitch {
                                    controlName: "desktopMinimizeToTray"
                                    checked: !!settingsRoot.d && settingsRoot.d.minimizeToTray
                                    accessibleLabel: "关闭窗口时最小化到系统托盘"
                                    onToggled: if (settingsRoot.d) settingsRoot.d.setMinimizeToTray(!settingsRoot.d.minimizeToTray)
                                }
                            }

                            SettingRow {
                                visible: !!settingsRoot.d
                                title: "全局快捷键唤出窗口"
                                hint: "任意软件下快速唤出 Luma 主窗口。"
                                divider: false
                                ToggleSwitch {
                                    controlName: "desktopHotkeyEnabled"
                                    checked: !!settingsRoot.d && settingsRoot.d.hotkeyEnabled
                                    accessibleLabel: "全局快捷键唤出窗口"
                                    onToggled: if (settingsRoot.d) settingsRoot.d.setHotkeyEnabled(!settingsRoot.d.hotkeyEnabled)
                                }
                            }
                            Row {
                                visible: !!settingsRoot.d
                                width: parent.width; spacing: 8; bottomPadding: 14
                                Rectangle {
                                    width: Math.min(280, parent.width - 88); height: 34; radius: tokens.radiusControl
                                    color: tokens.field; border.width: 1
                                    border.color: hkInput.activeFocus ? tokens.focusRing : tokens.borderHairline
                                    TextInput {
                                        id: hkInput
                                        objectName: "desktopHotkeyInput"
                                        anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10
                                        verticalAlignment: TextInput.AlignVCenter
                                        color: tokens.textPrimary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                        selectByMouse: true; maximumLength: 64
                                        text: settingsRoot.d ? settingsRoot.d.hotkey : ""
                                        onAccepted: {
                                            if (!settingsRoot.d) return
                                            settingsRoot.d.setHotkey(hkInput.text)
                                            hkInput.text = Qt.binding(function() { return settingsRoot.d ? settingsRoot.d.hotkey : "" })
                                        }
                                    }
                                }
                                DesktopChip {
                                    label: "应用"; controlName: "desktopHotkeyApply"; fixedWidth: true
                                    onClicked: {
                                        if (!settingsRoot.d) return
                                        settingsRoot.d.setHotkey(hkInput.text)
                                        hkInput.text = Qt.binding(function() { return settingsRoot.d ? settingsRoot.d.hotkey : "" })
                                    }
                                }
                            }
                            Text {
                                objectName: "desktopHotkeyError"
                                visible: !!settingsRoot.d && settingsRoot.d.hotkeyError.length > 0
                                width: parent.width; wrapMode: Text.Wrap; bottomPadding: 8
                                text: settingsRoot.d ? settingsRoot.d.hotkeyError : ""
                                color: tokens.stateWarning; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                            Hairline { visible: !!settingsRoot.d }

                            SubscriptionPanel {
                                width: parent.width
                                tokens: settingsRoot.tokens
                                service: settingsRoot.stage.subscriptions || null
                            }
                        }

                        // ==================================== 2. 字体
                        Column {
                            visible: settingsRoot.activeTab === "fonts"
                            width: parent.width

                            SettingRow {
                                title: "界面字号"
                                hint: "调整文字大小以适配不同屏幕距离与分辨率。"
                                SegGroup {
                                    currentValue: String(settingsRoot.prefVal("font_scale", 100))
                                    items: [
                                        { value: "90", label: "小" },
                                        { value: "100", label: "标准" },
                                        { value: "110", label: "大" },
                                        { value: "120", label: "特大" }
                                    ]
                                    onPicked: function(val) { settingsRoot.setPref("font_scale", Number(val)) }
                                }
                            }

                            SettingRow {
                                title: "界面字体"
                                hint: "默认使用 Windows 内置微软雅黑 UI，切换后即时生效。"
                                SegGroup {
                                    currentValue: String(settingsRoot.prefVal("ui_font_family", "Microsoft YaHei UI"))
                                    items: [
                                        { value: "Microsoft YaHei UI", label: "微软雅黑" },
                                        { value: "Segoe UI", label: "Segoe UI" },
                                        { value: "SimSun", label: "宋体" }
                                    ]
                                    onPicked: function(val) { settingsRoot.setPref("ui_font_family", String(val)) }
                                }
                            }

                            SectionHeading { text: "效果预览" }
                            Rectangle {
                                width: parent.width; height: prevCol.implicitHeight + 28
                                radius: tokens.radiusContent; color: tokens.cardSurface
                                border.width: 1; border.color: tokens.borderHairline
                                Column {
                                    id: prevCol
                                    anchors.fill: parent; anchors.margins: 14; spacing: 6
                                    Text {
                                        text: "轻触微光，收藏所爱。"
                                        color: tokens.textPrimary
                                        font.family: tokens.fontFamily
                                        font.pixelSize: tokens.typeTitle
                                        font.weight: Font.Bold
                                    }
                                    Text {
                                        text: "极简桌面设计拆解 · 1080P 60fps · 预计剩余 12 秒 · 4.2 MiB/s"
                                        color: tokens.textSecondary
                                        font.family: tokens.fontFamily
                                        font.pixelSize: tokens.typeMeta
                                        wrapMode: Text.Wrap
                                    }
                                }
                            }
                        }

                        // ==================================== 3. 下载
                        Column {
                            visible: settingsRoot.activeTab === "download"
                            width: parent.width

                            SectionHeading { text: "保存与命名" }
                            SettingRow {
                                visible: !!settingsRoot.d
                                title: "默认保存目录"
                                hint: settingsRoot.d ? settingsRoot.d.defaultDownloadDir : ""
                                DesktopChip {
                                    label: "更改"; controlName: "desktopChooseDefaultDir"; fixedWidth: true
                                    onClicked: if (settingsRoot.d) settingsRoot.d.chooseDirectory("default")
                                }
                                DesktopChip {
                                    label: "恢复默认"; controlName: "desktopResetDefaultDir"
                                    onClicked: if (settingsRoot.d) settingsRoot.d.resetDirectory("default")
                                }
                            }
                            SettingRow {
                                visible: !!settingsRoot.d
                                title: "视频独立目录（可选）"
                                hint: settingsRoot.d ? settingsRoot.d.videoDownloadDirDisplay : ""
                                DesktopChip {
                                    label: "更改"; controlName: "desktopChooseVideoDir"; fixedWidth: true
                                    onClicked: if (settingsRoot.d) settingsRoot.d.chooseDirectory("video")
                                }
                                DesktopChip {
                                    label: "跟随默认"; controlName: "desktopResetVideoDir"
                                    onClicked: if (settingsRoot.d) settingsRoot.d.resetDirectory("video")
                                }
                            }
                            Text {
                                objectName: "desktopDirectoryError"
                                visible: !!settingsRoot.d && settingsRoot.d.directoryError.length > 0
                                width: parent.width; wrapMode: Text.Wrap; topPadding: 4
                                text: settingsRoot.d ? settingsRoot.d.directoryError : ""
                                color: tokens.stateWarning; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                            SettingRow {
                                visible: !!settingsRoot.d
                                title: "单视频默认输出"
                                hint: "仅影响单条视频解析时的默认选择，批量任务仍按视频处理。"
                                SegGroup {
                                    currentValue: settingsRoot.d ? settingsRoot.d.videoDefaultOutput : "video"
                                    items: [
                                        { value: "video", label: "视频成品", objectName: "desktopOutput_video" },
                                        { value: "audio", label: "仅音频", objectName: "desktopOutput_audio" },
                                        { value: "cover", label: "仅封面", objectName: "desktopOutput_cover" }
                                    ]
                                    onPicked: function(val) { if (settingsRoot.d) settingsRoot.d.setVideoDefaultOutput(val) }
                                }
                            }
                            SettingRow {
                                title: "自动按平台分文件夹"
                                hint: "下载时按来源站点或合集自动建子目录，保持下载文件夹整洁。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("auto_subfolder", false)
                                    accessibleLabel: "自动按平台分文件夹"
                                    onToggled: settingsRoot.setPref("auto_subfolder", !settingsRoot.prefBool("auto_subfolder", false))
                                }
                            }

                            SectionHeading { text: "画质与封面" }
                            SettingRow {
                                title: "显示 HDR / 杜比视界版本"
                                hint: "解析时展示高动态范围画质选项（需播放器支持）。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("show_hdr", false)
                                    accessibleLabel: "显示 HDR 与杜比视界版本"
                                    onToggled: settingsRoot.setPref("show_hdr", !settingsRoot.prefBool("show_hdr", false))
                                }
                            }
                            SettingRow {
                                title: "保存抖音/小红书实况图"
                                hint: "遇到实况作品时一并保留对应动态视频。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("douyin_live_photo", true)
                                    accessibleLabel: "保存实况图"
                                    onToggled: settingsRoot.setPref("douyin_live_photo", !settingsRoot.prefBool("douyin_live_photo", true))
                                }
                            }
                            SettingRow {
                                title: "同时保存封面图片"
                                hint: "下载视频时顺便保存原图封面。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("save_cover", false)
                                    accessibleLabel: "同时保存封面图片"
                                    onToggled: settingsRoot.setPref("save_cover", !settingsRoot.prefBool("save_cover", false))
                                }
                            }
                            SettingRow {
                                title: "把封面写入视频文件"
                                hint: "在资源管理器与播放器中直接显示缩略图封面。"
                                divider: false
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("embed_cover", false)
                                    accessibleLabel: "把封面写入视频文件"
                                    onToggled: settingsRoot.setPref("embed_cover", !settingsRoot.prefBool("embed_cover", false))
                                }
                            }
                        }

                        // ==================================== 4. 字幕与弹幕
                        Column {
                            visible: settingsRoot.activeTab === "danmaku"
                            width: parent.width

                            SectionHeading { text: "B站弹幕" }
                            SettingRow {
                                title: "下载弹幕文件（ASS）"
                                hint: "支持配合常见播放器加载观看。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("download_danmaku", false)
                                    accessibleLabel: "下载弹幕文件"
                                    onToggled: settingsRoot.setPref("download_danmaku", !settingsRoot.prefBool("download_danmaku", false))
                                }
                            }
                            SettingRow {
                                title: "生成「弹幕版」视频"
                                hint: "将弹幕直接烧录到画面中，任意设备打开都能看。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("burn_danmaku", false)
                                    accessibleLabel: "生成弹幕版视频"
                                    onToggled: settingsRoot.setPref("burn_danmaku", !settingsRoot.prefBool("burn_danmaku", false))
                                }
                            }
                            SettingRow {
                                title: "弹幕显示范围"
                                hint: "觉得弹幕挡画面时可调小，仅对后续下载生效。"
                                SegGroup {
                                    currentValue: String(settingsRoot.prefVal("danmaku_area", 50))
                                    items: [
                                        { value: "10", label: "10%" },
                                        { value: "25", label: "25%" },
                                        { value: "50", label: "50%" },
                                        { value: "75", label: "75%" },
                                        { value: "100", label: "100%" }
                                    ]
                                    onPicked: function(val) { settingsRoot.setPref("danmaku_area", Number(val)) }
                                }
                            }
                            SettingRow {
                                title: "弹幕版帧率"
                                hint: "4K 视频生成弹幕版时最高限制 60 帧以兼顾体积与耗时。"
                                SegGroup {
                                    currentValue: String(settingsRoot.prefVal("danmaku_fps", "source"))
                                    items: [
                                        { value: "source", label: "跟随原片" },
                                        { value: "30", label: "30 帧" },
                                        { value: "60", label: "60 帧" }
                                    ]
                                    onPicked: function(val) { settingsRoot.setPref("danmaku_fps", String(val)) }
                                }
                            }
                            SettingRow {
                                title: "生成弹幕版后保留原视频"
                                hint: "保留一份无弹幕纯净版，方便存档或二次剪辑。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("keep_original_after_danmaku", true)
                                    accessibleLabel: "生成弹幕版后保留原视频"
                                    onToggled: settingsRoot.setPref("keep_original_after_danmaku", !settingsRoot.prefBool("keep_original_after_danmaku", true))
                                }
                            }

                            SectionHeading { text: "字幕" }
                            SettingRow {
                                title: "下载字幕"
                                hint: "作品包含字幕轨时一并保存。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("download_subtitle", false)
                                    accessibleLabel: "下载字幕"
                                    onToggled: settingsRoot.setPref("download_subtitle", !settingsRoot.prefBool("download_subtitle", false))
                                }
                            }
                            SettingRow {
                                title: "字幕语言偏好"
                                hint: "自动优先挑选最符合你阅读习惯的字幕轨。"
                                SegGroup {
                                    currentValue: String(settingsRoot.prefVal("subtitle_lang", "zh-Hans"))
                                    items: [
                                        { value: "zh-Hans", label: "简中" },
                                        { value: "zh-Hant", label: "繁中" },
                                        { value: "en", label: "英文" },
                                        { value: "orig", label: "原声" }
                                    ]
                                    onPicked: function(val) { settingsRoot.setPref("subtitle_lang", String(val)) }
                                }
                            }
                            SettingRow {
                                title: "把字幕嵌入视频"
                                hint: "合并成单个视频文件，播放器内可自由开关字幕。"
                                divider: false
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("embed_subtitle", false)
                                    accessibleLabel: "把字幕嵌入视频"
                                    onToggled: settingsRoot.setPref("embed_subtitle", !settingsRoot.prefBool("embed_subtitle", false))
                                }
                            }
                        }

                        // ==================================== 5. 通知
                        Column {
                            visible: settingsRoot.activeTab === "notify"
                            width: parent.width

                            SettingRow {
                                visible: !!settingsRoot.d
                                title: "下载完成后发送系统通知"
                                hint: "批量任务会智能合并提醒，避免连续弹窗刷屏。"
                                ToggleSwitch {
                                    controlName: "desktopNotifyOnComplete"
                                    checked: !!settingsRoot.d && settingsRoot.d.notifyOnComplete
                                    accessibleLabel: "下载完成后发送系统通知"
                                    onToggled: if (settingsRoot.d) settingsRoot.d.setNotifyOnComplete(!settingsRoot.d.notifyOnComplete)
                                }
                            }
                            SettingRow {
                                title: "完成提示音"
                                hint: "下载全部完成时播放轻柔提示音。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("notify_sound", true)
                                    accessibleLabel: "完成提示音"
                                    onToggled: settingsRoot.setPref("notify_sound", !settingsRoot.prefBool("notify_sound", true))
                                }
                            }
                            SettingRow {
                                title: "下载完成后自动打开保存文件夹"
                                hint: "适合单条临时下载；批量任务开启时建议关闭。"
                                divider: false
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("open_folder_on_complete", false)
                                    accessibleLabel: "下载完成后自动打开保存文件夹"
                                    onToggled: settingsRoot.setPref("open_folder_on_complete", !settingsRoot.prefBool("open_folder_on_complete", false))
                                }
                            }
                        }

                        // ==================================== 6. 网络与登录
                        Column {
                            visible: settingsRoot.activeTab === "network"
                            width: parent.width

                            SectionHeading { text: "网络代理" }
                            SettingRow {
                                title: "代理方式"
                                hint: "访问海外站点时建议跟随系统代理或手动填写本地端口。"
                                SegGroup {
                                    currentValue: String(settingsRoot.prefVal("proxy_mode", "system"))
                                    items: [
                                        { value: "system", label: "跟随系统" },
                                        { value: "direct", label: "直连" },
                                        { value: "manual", label: "手动" }
                                    ]
                                    onPicked: function(val) { settingsRoot.setPref("proxy_mode", String(val)) }
                                }
                            }
                            Row {
                                visible: String(settingsRoot.prefVal("proxy_mode", "system")) === "manual"
                                width: parent.width; spacing: 8; bottomPadding: 14
                                Rectangle {
                                    width: parent.width - 88; height: 34; radius: tokens.radiusControl
                                    color: tokens.field; border.width: 1
                                    border.color: proxyInput.activeFocus ? tokens.focusRing : tokens.borderHairline
                                    TextInput {
                                        id: proxyInput
                                        anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10
                                        verticalAlignment: TextInput.AlignVCenter
                                        color: tokens.textPrimary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                        selectByMouse: true
                                        text: String(settingsRoot.prefVal("proxy_url", ""))
                                        onEditingFinished: settingsRoot.setPref("proxy_url", proxyInput.text)
                                        Text {
                                            anchors.verticalCenter: parent.verticalCenter
                                            visible: !proxyInput.text && !proxyInput.activeFocus
                                            text: "例如 http://127.0.0.1:7890"
                                            color: tokens.textMuted; font: proxyInput.font
                                        }
                                    }
                                }
                                DesktopChip {
                                    label: "保存"; fixedWidth: true
                                    onClicked: settingsRoot.setPref("proxy_url", proxyInput.text)
                                }
                            }

                            SectionHeading { text: "账号与会话健康" }
                            SettingRow {
                                title: "账号中心"
                                hint: "集中管理 B站、YouTube、抖音、小红书、快手、网盘与 Telegram 登录状态。"
                                DesktopChip {
                                    label: "打开账号中心"; primaryStyle: true
                                    onClicked: {
                                        stage.closeSettings()
                                        if (stage.accounts && typeof stage.accounts.open === "function")
                                            stage.accounts.open()
                                    }
                                }
                            }
                            SettingRow {
                                title: "网盘服务"
                                hint: "数据位置：" + stage.dataDirText
                                DesktopChip {
                                    visible: !stage.engineOnline
                                    label: "重新连接"; primaryStyle: true
                                    onClicked: stage.panReconnect()
                                }
                                Text {
                                    visible: stage.engineOnline
                                    text: "已连接"
                                    color: tokens.stateVerified
                                    font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                                }
                            }
                            SettingRow {
                                title: "登录状态与会话检查"
                                hint: "长效登录：" + (stage.biliTvStatusText || "未检查") + "  ·  会话健康：" + (stage.loginHealthStatusText || "未检查")
                                divider: false
                                DesktopChip {
                                    controlName: "refreshRuntimeDiagnosticsBtn"
                                    label: "检查状态"
                                    onClicked: if (typeof stage.refreshRuntimeDiagnostics === "function") stage.refreshRuntimeDiagnostics()
                                }
                            }
                        }

                        // ==================================== 7. 解析内核
                        Column {
                            visible: settingsRoot.activeTab === "core"
                            width: parent.width

                            Rectangle {
                                objectName: "runtimeDiagnosticsCard"
                                width: parent.width; height: coreCardCol.implicitHeight + 2
                                color: "transparent"
                                Column {
                                    id: coreCardCol
                                    width: parent.width
                                    SectionHeading { text: "解析内核（yt-dlp）" }
                                    SettingRow {
                                        title: stage.coreUpdateStatusText || "当前使用内置解析内核"
                                        hint: (settingsRoot.d && settingsRoot.d.coreUpdateMessage)
                                            ? settingsRoot.d.coreUpdateMessage
                                            : (settingsRoot.coreMessage.length > 0 ? settingsRoot.coreMessage : "仅在开启启动检查或点击按钮时访问 PyPI 官方 HTTPS 源，校验 SHA-256。")
                                        DesktopChip {
                                            label: (settingsRoot.d && settingsRoot.d.coreUpdateBusy) ? "检查中…" : "检查更新"
                                            primaryStyle: true
                                            enabled: !(settingsRoot.d && settingsRoot.d.coreUpdateBusy)
                                            onClicked: {
                                                if (typeof stage.refreshRuntimeDiagnostics === "function")
                                                    stage.refreshRuntimeDiagnostics()
                                                if (settingsRoot.d && typeof settingsRoot.d.checkCoreUpdate === "function")
                                                    settingsRoot.d.checkCoreUpdate()
                                            }
                                        }
                                    }
                                    SettingRow {
                                        title: "更新通道"
                                        hint: "预览版跟进网站改版最快，偶尔有新问题；一般用稳定版就够了。"
                                        SegGroup {
                                            currentValue: String(settingsRoot.prefVal("core_update_channel", "stable"))
                                            items: [
                                                { value: "stable", label: "稳定版" },
                                                { value: "nightly", label: "预览版" }
                                            ]
                                            onPicked: function(val) { settingsRoot.setPref("core_update_channel", String(val)) }
                                        }
                                    }
                                    SettingRow {
                                        title: "启动时检查新版本"
                                        hint: "解析失败、看起来像是内核过期时也会提示检查。"
                                        ToggleSwitch {
                                            checked: settingsRoot.prefBool("core_check_on_start", true)
                                            accessibleLabel: "启动时检查新版本"
                                            onToggled: settingsRoot.setPref("core_check_on_start", !settingsRoot.prefBool("core_check_on_start", true))
                                        }
                                    }
                                    SettingRow {
                                        title: "自动下载新内核"
                                        hint: "校验通过后准备就绪，重启后生效；关闭则仅提示有新版本。"
                                        ToggleSwitch {
                                            checked: settingsRoot.prefBool("core_auto_download", false)
                                            accessibleLabel: "自动下载新内核"
                                            onToggled: settingsRoot.setPref("core_auto_download", !settingsRoot.prefBool("core_auto_download", false))
                                        }
                                    }
                                    SettingRow {
                                        title: "恢复为内置版本"
                                        hint: "在线更新后反而出问题时使用，重启后生效。"
                                        DesktopChip {
                                            label: "恢复"
                                            onClicked: {
                                                if (settingsRoot.d && typeof settingsRoot.d.resetCoreToBuiltin === "function")
                                                    settingsRoot.coreMessage = settingsRoot.d.resetCoreToBuiltin()
                                            }
                                        }
                                    }

                                    SectionHeading { text: "YouTube 组件（Deno）" }
                                    SettingRow {
                                        title: "运行环境状态"
                                        hint: settingsRoot.d ? settingsRoot.d.denoStatusText : "随包已包含运行组件检测能力。"
                                        divider: false
                                        DesktopChip {
                                            label: "重新检测"
                                            onClicked: settingsRoot.coreMessage = settingsRoot.d ? settingsRoot.d.denoStatusText : ""
                                        }
                                    }
                                }
                            }
                        }

                        // ==================================== 8. 云盘备份
                        Column {
                            visible: settingsRoot.activeTab === "cloud"
                            width: parent.width

                            SectionHeading { text: "谷歌云盘自动备份（自备密钥）" }
                            Rectangle {
                                width: parent.width
                                height: cloudLimitBanner.implicitHeight + 16
                                radius: tokens.radiusControl
                                color: tokens.tonal1
                                border.width: 1
                                border.color: tokens.stateWarning
                                Text {
                                    id: cloudLimitBanner
                                    objectName: "cloudAlwaysVisibleLimit"
                                    anchors.fill: parent
                                    anchors.margins: 8
                                    text: "尚未启用 · 当前仅保存偏好配置，不会发起后台上传或访问云盘。"
                                    wrapMode: Text.Wrap
                                    font.family: tokens.fontFamily
                                    font.pixelSize: tokens.typeMicro
                                    color: tokens.stateWarning
                                }
                            }
                            SettingRow {
                                title: "启用下载后自动上传备份"
                                hint: "需自备 Google API 密钥并在后续版本完成网页授权；当前仅保存偏好配置，不发起后台上传。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("gdrive_enabled", false)
                                    accessibleLabel: "启用云盘自动备份"
                                    onToggled: settingsRoot.setPref("gdrive_enabled", !settingsRoot.prefBool("gdrive_enabled", false))
                                }
                            }
                            SettingRow {
                                title: "上传后保留本地文件"
                                hint: "建议保持开启，避免误删本地成品。"
                                ToggleSwitch {
                                    checked: settingsRoot.prefBool("gdrive_keep_local", true)
                                    accessibleLabel: "上传后保留本地文件"
                                    onToggled: settingsRoot.setPref("gdrive_keep_local", !settingsRoot.prefBool("gdrive_keep_local", true))
                                }
                            }
                            SettingRow {
                                title: "云盘目标文件夹"
                                hint: "当前：" + String(settingsRoot.prefVal("gdrive_folder", "LumaDownloads"))
                                divider: false
                                Rectangle {
                                    width: 180; height: 34; radius: tokens.radiusControl
                                    color: tokens.field; border.width: 1
                                    border.color: gdInput.activeFocus ? tokens.focusRing : tokens.borderHairline
                                    TextInput {
                                        id: gdInput
                                        anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10
                                        verticalAlignment: TextInput.AlignVCenter
                                        color: tokens.textPrimary
                                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                        text: String(settingsRoot.prefVal("gdrive_folder", "LumaDownloads"))
                                        onEditingFinished: settingsRoot.setPref("gdrive_folder", gdInput.text)
                                    }
                                }
                            }
                        }

                        // ==================================== 9. 新手帮助
                        Column {
                            visible: settingsRoot.activeTab === "help"
                            width: parent.width
                            spacing: 0

                            SettingRow {
                                title: "快速上手引导"
                                hint: "重新查看首次打开时的三步使用提示。"
                                DesktopChip {
                                    label: "重新查看"
                                    onClicked: {
                                        stage.closeSettings()
                                        if (settingsRoot.d && typeof settingsRoot.d.reopenOnboarding === "function")
                                            settingsRoot.d.reopenOnboarding()
                                    }
                                }
                            }
                            SettingRow {
                                title: "常用快捷键"
                                hint: "Ctrl+1~4 切换页面 · Ctrl+L 输入链接 · Ctrl+I 导入文件 · Ctrl+Enter 批量解析 · Esc 收起面板"
                                divider: true
                            }
                            SettingRow {
                                title: "遇到安全软件拦截或下载失败？"
                                hint: "安装提示占用时请点「重试」勿点「跳过」；海外站点连不上请确认系统代理；B站/网盘提示失效请到账号中心重新登录。"
                                divider: false
                            }
                        }

                        // ==================================== 10. 关于
                        Column {
                            visible: settingsRoot.activeTab === "about"
                            width: parent.width

                            Rectangle {
                                id: appUpdateCard
                                objectName: "appUpdateCard"
                                readonly property var upd: stage.updater || null
                                width: parent.width; height: updCol.implicitHeight + 2
                                color: "transparent"
                                Column {
                                    id: updCol
                                    width: parent.width
                                    SectionHeading { text: "软件更新" }
                                    SettingRow {
                                        title: {
                                            const u = appUpdateCard.upd
                                            if (!u) return settingsRoot.d ? settingsRoot.d.versionText : "Luma Downloader"
                                            if (u.available) {
                                                const sz = u.sizeLabel ? (" · " + u.sizeLabel) : ""
                                                return "发现新版本 v" + u.version + sz
                                            }
                                            return "当前版本 v" + u.currentVersion
                                        }
                                        hint: (appUpdateCard.upd && appUpdateCard.upd.message)
                                            ? appUpdateCard.upd.message
                                            : "使用 ECDSA 签名清单与 SHA-256 校验，仅在点击时联网检查。"
                                        DesktopChip {
                                            controlName: "skipAppUpdateBtn"
                                            visible: Boolean(appUpdateCard.upd && appUpdateCard.upd.available && !appUpdateCard.upd.canInstall && appUpdateCard.upd.status !== "downloading" && appUpdateCard.upd.status !== "verifying" && appUpdateCard.upd.status !== "installing")
                                            label: "跳过此版"
                                            onClicked: if (appUpdateCard.upd && typeof appUpdateCard.upd.skipCurrentUpdate === "function") appUpdateCard.upd.skipCurrentUpdate()
                                        }
                                        DesktopChip {
                                            controlName: "cancelAppUpdateInstallBtn"
                                            visible: Boolean(appUpdateCard.upd && appUpdateCard.upd.confirmInstallPending)
                                            label: "稍后"
                                            onClicked: if (appUpdateCard.upd && typeof appUpdateCard.upd.cancelInstallConfirm === "function") appUpdateCard.upd.cancelInstallConfirm()
                                        }
                                        DesktopChip {
                                            controlName: "openReleasesBtn"
                                            visible: Boolean(appUpdateCard.upd && (appUpdateCard.upd.status === "error" || (appUpdateCard.upd.message && appUpdateCard.upd.message.indexOf("尚未配置") >= 0)))
                                            label: "发布页"
                                            onClicked: if (appUpdateCard.upd) appUpdateCard.upd.openReleasesPage()
                                        }
                                        DesktopChip {
                                            controlName: "checkAppUpdateBtn"
                                            enabled: Boolean(appUpdateCard.upd && !["checking", "downloading", "verifying", "installing"].includes(appUpdateCard.upd.status))
                                            primaryStyle: true
                                            label: {
                                                const u = appUpdateCard.upd
                                                if (!u) return "检查更新"
                                                if (u.status === "verifying") return "校验中…"
                                                if (u.status === "installing") return "安装中…"
                                                if (u.status === "checking") return "检查中…"
                                                if (u.status === "downloading") return u.progress + "%"
                                                if (u.confirmInstallPending) return "确认安装"
                                                if (u.canInstall) return "安装重启"
                                                if (u.status === "error" && u.available) return "重试下载"
                                                if (u.available) return "下载更新"
                                                return "检查更新"
                                            }
                                            onClicked: {
                                                const u = appUpdateCard.upd
                                                if (!u) return
                                                if (u.status === "ready" || u.canInstall) u.requestInstall()
                                                else if (u.available) u.downloadUpdate()
                                                else u.checkForUpdates()
                                            }
                                        }
                                    }
                                    Column {
                                        visible: Boolean(appUpdateCard.upd && appUpdateCard.upd.notesSections && appUpdateCard.upd.notesSections.length > 0)
                                        width: parent.width
                                        spacing: 6
                                        topPadding: 8
                                        bottomPadding: 10
                                        Repeater {
                                            model: (appUpdateCard.upd && appUpdateCard.upd.notesSections) ? appUpdateCard.upd.notesSections : []
                                            delegate: Column {
                                                required property var modelData
                                                width: parent ? parent.width : 0
                                                spacing: 3
                                                Text {
                                                    visible: Boolean(modelData.title)
                                                    text: modelData.title || ""
                                                    color: tokens.textPrimary
                                                    font.family: tokens.fontFamily
                                                    font.pixelSize: tokens.typeMicro
                                                    font.weight: Font.DemiBold
                                                }
                                                Repeater {
                                                    model: modelData.items || []
                                                    delegate: Text {
                                                        required property string modelData
                                                        width: parent ? parent.width : 0
                                                        text: "· " + modelData
                                                        wrapMode: Text.Wrap
                                                        color: tokens.textSecondary
                                                        font.family: tokens.fontFamily
                                                        font.pixelSize: tokens.typeMicro
                                                    }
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
                                        }
                                    }
                                }
                            }

                            SectionHeading { text: "数据与许可" }
                            SettingRow {
                                visible: !!settingsRoot.d
                                title: settingsRoot.d ? settingsRoot.d.versionText : "Luma Downloader"
                                hint: settingsRoot.d ? (settingsRoot.d.tagline + "  ·  " + settingsRoot.d.aboutNotice) : ""
                                Text {
                                    objectName: "desktopAboutVersion"
                                    visible: false
                                    text: settingsRoot.d ? settingsRoot.d.versionText : ""
                                }
                                Text {
                                    objectName: "desktopAboutNotice"
                                    visible: false
                                    text: settingsRoot.d ? settingsRoot.d.aboutNotice : ""
                                }
                                DesktopChip {
                                    controlName: "desktopOpenAbout"
                                    label: "第三方声明"
                                    onClicked: if (settingsRoot.d) settingsRoot.d.showAbout()
                                }
                            }
                            SettingRow {
                                visible: !!settingsRoot.d
                                title: "打开数据文件夹"
                                hint: stage.dataDirText
                                DesktopChip {
                                    label: "打开"
                                    onClicked: if (settingsRoot.d) settingsRoot.d.openDataFolder()
                                }
                            }
                            SettingRow {
                                visible: !!settingsRoot.d
                                title: "退出应用"
                                hint: "有任务运行时会先确认，再安全暂停并保存队列。"
                                divider: false
                                DesktopChip {
                                    controlName: "desktopQuitButton"
                                    label: "退出应用…"
                                    onClicked: if (settingsRoot.d) settingsRoot.d.requestQuit()
                                }
                            }
                        }
                    }

                    // LAN Collaboration (v0.6: loaded only when `lan` bridge is provided)
                    Loader {
                        id: lanSettingsLoader
                        width: parent ? parent.width : 0
                        height: Math.max(400, settingsScroll.height - 24)
                        visible: settingsRoot.activeTab === "lan"
                        active: visible && (typeof lan !== "undefined" && lan !== null)
                        sourceComponent: LanSyncPanel {
                            tokens: settingsRoot.tokens
                            lan: (typeof lan !== "undefined" && lan !== null) ? lan : null
                        }
                    }
                }
            }
        }
    }
}
