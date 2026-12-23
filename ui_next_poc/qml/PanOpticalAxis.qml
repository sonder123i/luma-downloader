import QtQuick

Item {
    id: panRoot

    required property var tokens
    required property var stage
    readonly property var pan: stage.panBrowserModel
    readonly property color provColor: tokens.sourceColor("src-" + (pan.provider || "quark"))

    // Empty / Provider Showcase Switcher when no pan share loaded yet
    Item {
        visible: !pan.sessionActive
        anchors.fill: parent

        Column {
            anchors.centerIn: parent
            width: Math.min(640, parent.width - 40)
            spacing: 16

            Text {
                width: parent.width; horizontalAlignment: Text.AlignHCenter
                text: "网盘光轴工作区"
                color: tokens.textPrimary; font.family: tokens.fontFamily
                font.pixelSize: tokens.typeDisplay; font.weight: Font.Bold
            }
            Text {
                width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap
                text: "选择一个网盘或 BT 合成会话体验三栏光轴目录、跨目录检索、123 清理态、MEGA 匿名分享与离线校验："
                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeBody
            }

            Flow {
                width: parent.width
                spacing: 10
                anchors.horizontalCenter: parent.horizontalCenter
                Repeater {
                    model: [
                        { id: "pan-quark", label: "夸克网盘（已登录 · 临时转存）", role: "src-quark" },
                        { id: "pan-baidu", label: "百度网盘（未登录态引导）", role: "src-baidu" },
                        { id: "pan-pan123", label: "123云盘（清理态 · 匿名称）", role: "src-pan123" },
                        { id: "mega", label: "MEGA（免登录 · 匿名配额）", role: "src-mega" }
                    ]
                    delegate: Rectangle {
                        required property var modelData
                        width: plbl.width + 26; height: 38; radius: 19
                        color: tokens.cardSurface; border.width: 1
                        border.color: tokens.sourceColor(modelData.role)
                        Text {
                            id: plbl; anchors.centerIn: parent
                            text: modelData.label; color: tokens.textPrimary
                            font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                        }
                        MouseArea {
                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                            onClicked: stage.loadFixture(modelData.id)
                        }
                    }
                }
            }
        }
    }

    // Active Optical Axis Pan Workspace
    Column {
        visible: pan.sessionActive
        anchors.fill: parent
        spacing: 14

        // 1. Top Optical Breadcrumb Axis + Provider & Account Strip
        Rectangle {
            width: parent.width
            height: 54
            radius: tokens.radiusContent
            color: tokens.isContrast ? "#0A0A0A" : Qt.rgba(tokens.stageBg1.r, tokens.stageBg1.g, tokens.stageBg1.b, tokens.isDay ? 0.90 : 0.78)
            border.width: 1
            border.color: tokens.borderHairline

            Row {
                anchors.fill: parent
                anchors.leftMargin: 12; anchors.rightMargin: 12
                spacing: 10

                // Back button (Alt+Left)
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 64; height: 32; radius: 16
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    opacity: pan.breadcrumbs.length > 1 ? 1.0 : 0.45
                    Text {
                        anchors.centerIn: parent; text: "← 上级"
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                    }
                    MouseArea {
                        anchors.fill: parent; enabled: pan.breadcrumbs.length > 1
                        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                        onClicked: stage.panGoBack()
                    }
                }

                // Glowing Optical Breadcrumbs
                Row {
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.max(160, parent.width - 490)
                    spacing: 4
                    clip: true

                    Repeater {
                        model: pan.breadcrumbs
                        delegate: Row {
                            required property var modelData
                            required property int index
                            spacing: 4
                            Text {
                                visible: index > 0
                                anchors.verticalCenter: parent.verticalCenter
                                text: "›"
                                color: tokens.textMuted
                                font.pixelSize: tokens.typeBody
                            }
                            Rectangle {
                                anchors.verticalCenter: parent.verticalCenter
                                width: cTxt.width + 18; height: 28; radius: 14
                                color: index === pan.breadcrumbs.length - 1
                                       ? Qt.rgba(provColor.r, provColor.g, provColor.b, 0.24)
                                       : "transparent"
                                border.width: index === pan.breadcrumbs.length - 1 ? 1 : 0
                                border.color: provColor
                                Text {
                                    id: cTxt
                                    anchors.centerIn: parent
                                    text: modelData.name
                                    color: index === pan.breadcrumbs.length - 1 ? tokens.textPrimary : tokens.textSecondary
                                    font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                    font.weight: index === pan.breadcrumbs.length - 1 ? Font.Bold : Font.Normal
                                }
                                MouseArea {
                                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                    onClicked: stage.panJumpBreadcrumb(modelData.index)
                                }
                            }
                        }
                    }
                }

                // Provider Quick Switch Pills
                Row {
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 6
                    Repeater {
                        model: [
                            { id: "pan-quark", name: "夸克", prov: "quark" },
                            { id: "pan-baidu", name: "百度", prov: "baidu" },
                            { id: "pan-pan123", name: "123", prov: "pan123" },
                            { id: "mega", name: "MEGA", prov: "mega" }
                        ]
                        delegate: Rectangle {
                            required property var modelData
                            width: 44; height: 26; radius: 13
                            color: pan.provider === modelData.prov ? Qt.rgba(provColor.r, provColor.g, provColor.b, 0.24) : "transparent"
                            border.width: 1; border.color: pan.provider === modelData.prov ? provColor : tokens.borderHairline
                            Text {
                                anchors.centerIn: parent; text: modelData.name
                                color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: stage.loadFixture(modelData.id)
                            }
                        }
                    }
                }

                // Account State Badge (Strictly no 123 nickname!)
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: accLbl.width + 22; height: 30; radius: 15
                    color: pan.accountState === "logged_in" || pan.accountState === "loginless"
                           ? Qt.rgba(tokens.stateVerified.r, tokens.stateVerified.g, tokens.stateVerified.b, 0.16)
                           : Qt.rgba(tokens.stateWarning.r, tokens.stateWarning.g, tokens.stateWarning.b, 0.18)
                    border.width: 1
                    border.color: pan.accountState === "logged_in" || pan.accountState === "loginless" ? tokens.stateVerified : tokens.stateWarning
                    Text {
                        id: accLbl
                        anchors.centerIn: parent
                        text: pan.providerLabel + " · " + pan.accountLabel
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                        font.weight: Font.DemiBold
                    }
                }
            }
        }

        // 2. Three-Axis / Two-Axis Body
        Row {
            width: parent.width
            height: parent.height - 68
            spacing: 14

            // Axis 1: Left Search, Filter & Quick Login Rail (collapsed into compact strip when narrow)
            Rectangle {
                id: panLeftAxis
                width: panRoot.width >= 1120 ? 236 : 204
                height: parent.height
                radius: tokens.radiusContent
                color: tokens.isContrast ? "#0A0A0A" : Qt.rgba(tokens.stageBg1.r, tokens.stageBg1.g, tokens.stageBg1.b, tokens.isDay ? 0.88 : 0.72)
                border.width: 1; border.color: tokens.borderHairline

                Column {
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 12

                    Text {
                        width: parent.width
                        text: pan.shareTitle
                        color: tokens.textPrimary
                        font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeTitle
                        font.weight: Font.DemiBold
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                    }

                    // Search box (Ctrl+F)
                    Rectangle {
                        width: parent.width; height: 34; radius: tokens.radiusControl
                        color: tokens.stageBg2
                        border.width: 1; border.color: panSearchInput.activeFocus ? tokens.focusRing : tokens.borderHairline

                        TextInput {
                            id: panSearchInput
                            anchors.fill: parent; anchors.margins: 8
                            verticalAlignment: TextInput.AlignVCenter
                            color: tokens.textPrimary
                            font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                            text: pan.searchQuery
                            onTextChanged: stage.panSearch(text)
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: "跨目录检索文件名 (Ctrl+F)"
                                color: tokens.textMuted; font: panSearchInput.font
                                visible: !panSearchInput.text && !panSearchInput.activeFocus
                            }
                        }
                    }

                    Text {
                        visible: pan.scanText.length > 0
                        width: parent.width
                        text: pan.scanText
                        color: provColor
                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                        font.features: ({ "tnum": 1 })
                    }

                    // Keep Across Filters Switch
                    Rectangle {
                        width: parent.width; height: 36; radius: tokens.radiusControl
                        color: pan.keepAcrossFilters ? Qt.rgba(provColor.r, provColor.g, provColor.b, 0.14) : tokens.cardSurface
                        border.width: 1; border.color: pan.keepAcrossFilters ? provColor : tokens.borderHairline
                        Row {
                            anchors.fill: parent; anchors.margins: 8; spacing: 8
                            Rectangle {
                                anchors.verticalCenter: parent.verticalCenter
                                width: 16; height: 16; radius: 4
                                color: pan.keepAcrossFilters ? provColor : "transparent"
                                border.width: 1.5; border.color: provColor
                                Text {
                                    anchors.centerIn: parent; text: pan.keepAcrossFilters ? "✓" : ""
                                    color: "#0B1020"; font.pixelSize: 10; font.weight: Font.Bold
                                }
                            }
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: "跨筛选保留已勾选项"
                                color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                        }
                        MouseArea {
                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                            onClicked: stage.panSetKeepAcrossFilters(!pan.keepAcrossFilters)
                        }
                    }

                    Row {
                        width: parent.width; spacing: 8
                        Rectangle {
                            width: (parent.width - 8) / 2; height: 30; radius: 15
                            color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                            Text {
                                anchors.centerIn: parent; text: "全选当前"
                                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: stage.panSelectAllVisible(true)
                            }
                        }
                        Rectangle {
                            width: (parent.width - 8) / 2; height: 30; radius: 15
                            color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                            Text {
                                anchors.centerIn: parent; text: "清空选择"
                                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked: stage.panClearChecked()
                            }
                        }
                    }

                    // Guide Note Banner
                    Rectangle {
                        width: parent.width; height: gLbl.implicitHeight + 16
                        radius: tokens.radiusControl
                        color: Qt.rgba(provColor.r, provColor.g, provColor.b, 0.10)
                        border.width: 1; border.color: Qt.rgba(provColor.r, provColor.g, provColor.b, 0.35)
                        Text {
                            id: gLbl; anchors.fill: parent; anchors.margins: 8
                            text: pan.guideText
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            wrapMode: Text.Wrap
                        }
                    }

                    // Mock Login Trigger when needsLogin && logged_out
                    Rectangle {
                        visible: pan.needsLogin && pan.accountState === "logged_out"
                        width: parent.width; height: 36; radius: 18
                        color: tokens.stateWarning
                        Text {
                            anchors.centerIn: parent; text: "模拟扫码授权登录"
                            color: "#0B1020"; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.Bold
                        }
                        MouseArea {
                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                            onClicked: stage.panLogin(pan.provider)
                        }
                    }
                }
            }

            // Axis 2: Center Directory / File Rows Canvas
            Rectangle {
                id: panCenterAxis
                width: parent.width - panLeftAxis.width - panRightAxis.width - 28
                height: parent.height
                radius: tokens.radiusContent
                color: tokens.isContrast ? "#0A0A0A" : Qt.rgba(tokens.stageBg1.r, tokens.stageBg1.g, tokens.stageBg1.b, tokens.isDay ? 0.90 : 0.72)
                border.width: 1; border.color: tokens.borderHairline

                ListView {
                    id: panRowsList
                    anchors.fill: parent
                    anchors.margins: 12
                    clip: true
                    spacing: 6
                    model: pan

                    delegate: Rectangle {
                        id: panRowItem
                        required property string rowKey
                        required property string rowType
                        required property string name
                        required property string path
                        required property bool isDir
                        required property var sizeBytes
                        required property bool sizeKnown
                        required property bool checked
                        required property bool selectable
                        required property bool locked
                        required property string statusText
                        required property string transferState
                        required property string transferText

                        visible: rowType !== "breadcrumb"
                        width: visible ? panRowsList.width : 0
                        height: visible ? (transferText.length > 0 ? 64 : 48) : 0
                        radius: tokens.radiusControl
                        color: checked ? Qt.rgba(provColor.r, provColor.g, provColor.b, 0.14) : tokens.stageBg2
                        border.width: 1
                        border.color: locked ? tokens.stateVerified : (checked ? provColor : tokens.borderHairline)
                        opacity: locked ? 0.80 : 1.0

                        Row {
                            anchors.fill: parent
                            anchors.leftMargin: 12; anchors.rightMargin: 12
                            spacing: 10

                            // Checkbox OR Folder Icon
                            Rectangle {
                                anchors.verticalCenter: parent.verticalCenter
                                width: 22; height: 22; radius: isDir ? 6 : 6
                                color: isDir
                                       ? Qt.rgba(provColor.r, provColor.g, provColor.b, 0.22)
                                       : (locked ? tokens.stateVerified : (checked ? provColor : "transparent"))
                                border.width: 1.5
                                border.color: isDir ? provColor : (locked ? tokens.stateVerified : (checked ? provColor : tokens.textMuted))

                                Text {
                                    anchors.centerIn: parent
                                    text: isDir ? ">" : (locked || checked ? "✓" : "")
                                    color: isDir ? provColor : "#0B1020"
                                    font.pixelSize: 12; font.weight: Font.Bold
                                }
                            }

                            Column {
                                anchors.verticalCenter: parent.verticalCenter
                                width: parent.width - 150
                                spacing: 2

                                Row {
                                    width: parent.width; spacing: 8
                                    Text {
                                        text: name
                                        color: tokens.textPrimary; font.family: tokens.fontFamily
                                        font.pixelSize: tokens.typeBody; font.weight: isDir ? Font.DemiBold : Font.Normal
                                        elide: Text.ElideRight
                                    }
                                    Rectangle {
                                        visible: locked || transferState === "cleanup_pending"
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: lockTxt.width + 12; height: 18; radius: 9
                                        color: locked
                                               ? Qt.rgba(tokens.stateVerified.r, tokens.stateVerified.g, tokens.stateVerified.b, 0.20)
                                               : Qt.rgba(tokens.stateWarning.r, tokens.stateWarning.g, tokens.stateWarning.b, 0.20)
                                        Text {
                                            id: lockTxt; anchors.centerIn: parent
                                            text: locked ? statusText : "临时转存·自动清理"
                                            color: locked ? tokens.stateVerified : tokens.stateWarning
                                            font.family: tokens.fontFamily; font.pixelSize: 10; font.weight: Font.Bold
                                        }
                                    }
                                }

                                Text {
                                    visible: transferText.length > 0 || (pan.viewMode === "search" && path.length > 0)
                                    width: parent.width
                                    text: transferText.length > 0 ? transferText : path
                                    color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                                    elide: Text.ElideRight
                                }
                            }

                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                width: 92
                                horizontalAlignment: Text.AlignRight
                                text: isDir ? "进入目录 →" : (sizeKnown ? tokens.formatBytes(sizeBytes) : "大小未知")
                                color: isDir ? provColor : tokens.textSecondary
                                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                                font.features: ({ "tnum": 1 })
                            }
                        }

                        MouseArea {
                            anchors.fill: parent
                            enabled: isDir || (selectable && !locked)
                            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                            onClicked: stage.panActivateRow(rowKey)
                        }
                    }
                }
            }

            // Axis 3: Right Selection Summary & Submit Dock
            Rectangle {
                id: panRightAxis
                width: panRoot.width >= 1120 ? 256 : 228
                height: parent.height
                radius: tokens.radiusContent
                color: tokens.isContrast ? "#0A0A0A" : Qt.rgba(tokens.stageBg1.r, tokens.stageBg1.g, tokens.stageBg1.b, tokens.isDay ? 0.90 : 0.72)
                border.width: 1; border.color: tokens.borderHairline

                Column {
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 12

                    Text {
                        text: "选中摘要与空间检查"
                        color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                    }

                    Text {
                        text: pan.selectedCount + " 个文件"
                        color: tokens.textPrimary; font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeDisplay; font.weight: Font.Bold
                        font.features: ({ "tnum": 1 })
                    }

                    Text {
                        width: parent.width; wrapMode: Text.Wrap
                        text: "已知体积 " + tokens.formatBytes(pan.selectedBytes) + (pan.selectedUnknownCount > 0 ? (" · 另有 " + pan.selectedUnknownCount + " 项未知") : "")
                        color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                        font.features: ({ "tnum": 1 })
                    }

                    Rectangle {
                        width: parent.width; height: 42; radius: tokens.radiusControl
                        color: pan.spaceSufficient
                               ? Qt.rgba(tokens.stateVerified.r, tokens.stateVerified.g, tokens.stateVerified.b, 0.12)
                               : Qt.rgba(tokens.stateError.r, tokens.stateError.g, tokens.stateError.b, 0.18)
                        border.width: 1; border.color: pan.spaceSufficient ? tokens.stateVerified : tokens.stateError
                        Text {
                            anchors.centerIn: parent
                            text: (pan.freeBytes >= 0 ? ("目标盘可用 " + tokens.formatBytes(pan.freeBytes)) : "目标空间未检测") + (pan.spaceSufficient ? " · 充足" : " · 不足")
                            color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                            font.features: ({ "tnum": 1 })
                        }
                    }

                    // Directory selector button
                    Rectangle {
                        width: parent.width; height: 34; radius: tokens.radiusControl
                        color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                        Text {
                            anchors.centerIn: parent; width: parent.width - 16
                            elide: Text.ElideMiddle; horizontalAlignment: Text.AlignHCenter
                            text: "目录：" + stage.params.saveDirectory
                            color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                        }
                        MouseArea {
                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                            onClicked: stage.panChooseDestination()
                        }
                    }

                    // Offline Verify Button for Torrent/Archive validation
                    Rectangle {
                        width: parent.width; height: 34; radius: tokens.radiusControl
                        color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                        Text {
                            anchors.centerIn: parent
                            text: pan.verifyState === "passed" ? pan.verifyText : "离线校验分块模拟"
                            color: pan.verifyState === "passed" ? tokens.stateVerified : tokens.textSecondary
                            font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                        }
                        MouseArea {
                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                            onClicked: stage.panStartOfflineVerify()
                        }
                    }

                    Item { width: 1; height: Math.max(8, panRightAxis.height - 340) }

                    // Submit Primary CTA
                    Rectangle {
                        width: parent.width; height: 42; radius: 21
                        color: pan.canAdd ? provColor : tokens.cardSurface
                        opacity: pan.canAdd ? 1.0 : 0.45
                        Text {
                            anchors.centerIn: parent
                            text: pan.needsLogin && pan.accountState === "logged_out" ? "请先扫码登录" : ("提交选中 (" + pan.selectedCount + ")")
                            color: pan.canAdd ? "#0B1020" : tokens.textMuted
                            font.family: tokens.fontFamily; font.pixelSize: tokens.typeBody; font.weight: Font.Bold
                            font.features: ({ "tnum": 1 })
                        }
                        MouseArea {
                            anchors.fill: parent; enabled: pan.canAdd
                            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                            onClicked: stage.panDownloadSelected()
                        }
                    }
                }
            }
        }
    }
}
