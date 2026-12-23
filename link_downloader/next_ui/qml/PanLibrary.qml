import QtQuick
import QtQuick.Templates as T

Item {
    id: library
    required property var tokens
    required property var stage
    readonly property bool busy: stage.busyOperation === "opening"
    readonly property bool compact: height < 610
    readonly property var shares: stage.historyArchiveModel.recentShares
    property bool editing: false

    function focusSearch() { filter.forceActiveFocus(); filter.selectAll() }
    function compose(paste) {
        editing = true
        link.forceActiveFocus()
        if (paste) { link.selectAll(); link.paste() }
    }
    function closeEditor() { editing = false; link.clear(); if (visible) composeButton.forceActiveFocus() }
    function openShare() {
        if (!busy && !link.inputMethodComposing && stage.panOpenText(link.text)) closeEditor()
    }
    onVisibleChanged: if (!visible) closeEditor()

    component Caption: Text {
        textFormat: Text.PlainText
        font.family: library.tokens.fontFamily
        font.pixelSize: 14
        color: library.tokens.textSecondary
        elide: Text.ElideRight
        maximumLineCount: 1
        verticalAlignment: Text.AlignVCenter
    }
    component Action: LinkButton {
        paletteTokens: library.tokens
        height: Math.max(primary ? 42 : 38, contentItem.implicitHeight + 12)
    }

    Column {
        id: header
        width: parent.width
        y: compact ? 6 : 24
        spacing: compact ? 14 : 24
        Item {
            width: parent.width
            height: Math.max(48, title.implicitHeight, actions.height)
            Caption {
                id: title
                text: "网盘分享"
                font.pixelSize: tokens.typeDisplay + 2; font.weight: Font.DemiBold
                anchors.verticalCenter: parent.verticalCenter
                color: tokens.textPrimary
            }
            Row {
                id: actions
                anchors.verticalCenter: parent.verticalCenter
                anchors.right: parent.right
                spacing: 8
                Action {
                    visible: !stage.engineOnline
                    anchors.verticalCenter: parent.verticalCenter
                    text: "重新连接"; soft: true
                    onClicked: stage.panReconnect()
                }
                Action {
                    visible: !editing
                    anchors.verticalCenter: parent.verticalCenter
                    text: "从剪贴板粘贴"
                    glyph: "paste"
                    enabled: !busy
                    onClicked: library.compose(true)
                }
                Action {
                    objectName: "panCompose"
                    anchors.verticalCenter: parent.verticalCenter
                    text: busy ? "正在打开…" : editing ? "取消" : "打开分享"
                    enabled: !busy
                    primary: !editing
                    glyph: editing ? "" : "chain"
                    inset: 20
                    id: composeButton
                    onClicked: editing ? library.closeEditor() : library.compose(false)
                }
            }
        }
        Rectangle {
            visible: editing
            width: parent.width
            height: 92
            radius: tokens.radiusGlass
            color: tokens.field
            border.width: tokens.isContrast ? 1 : 0; border.color: tokens.focusRing
            Flickable {
                id: viewport
                anchors.fill: parent
                anchors.margins: 18
                anchors.rightMargin: openButton.width + 32
                clip: true
                contentHeight: link.height
                boundsBehavior: Flickable.StopAtBounds
                TextEdit {
                    id: link
                    objectName: "panShareEditor"
                    width: viewport.width
                    height: Math.max(viewport.height, contentHeight)
                    color: tokens.textPrimary
                    font.family: tokens.fontFamily; font.pixelSize: 15
                    textFormat: TextEdit.PlainText
                    wrapMode: TextEdit.Wrap
                    selectByMouse: true
                    Accessible.name: "分享链接和提取码"
                    onCursorRectangleChanged: viewport.contentY = Math.max(0, Math.min(cursorRectangle.y,
                        Math.max(viewport.contentY, cursorRectangle.y + cursorRectangle.height - viewport.height)))
                    Keys.onReturnPressed: event => {
                        if (event.modifiers & Qt.ShiftModifier) event.accepted = false
                        else library.openShare()
                    }
                    Keys.onEscapePressed: library.closeEditor()
                    Caption {
                        visible: !link.text && !link.preeditText
                        text: "粘贴一条网盘分享链接，可附带提取码"
                        width: parent.width; color: tokens.textMuted
                    }
                }
            }
            Action {
                id: openButton
                objectName: "panOpenShare"
                anchors.verticalCenter: parent.verticalCenter
                anchors.right: parent.right; anchors.rightMargin: 16
                luminous: true
                text: "打开"
                glyph: "arrow"
                enabled: link.text.trim().length > 0 && !busy
                onClicked: library.openShare()
            }
        }

        // Show only the provider and sign-in state. Account identifiers stay private.
        Rectangle {
            visible: !editing
            width: parent.width
            height: Math.max(compact ? 80 : 96, providers.implicitHeight + 24)
            radius: tokens.radiusGlass
            color: tokens.field
            border.width: tokens.isContrast ? 1 : 0; border.color: tokens.borderHairline
            Row {
                id: providers
                anchors.verticalCenter: parent.verticalCenter
                width: parent.width
                Repeater {
                    model: [
                        {key:"baidu", label:"百度网盘", tint:"#367eff"},
                        {key:"quark", label:"夸克网盘", tint:"#865ffc"},
                        {key:"pan123", label:"123 云盘", tint:"#00ad95"},
                        {key:"mega", label:"MEGA", tint:"#ff626c"}
                    ]
                    delegate: T.AbstractButton {
                        id: provider
                        required property var modelData
                        required property int index
                        readonly property bool guest: modelData.key === "mega"
                        readonly property bool signedIn: stage.engineOnline && stage.panSignedInProviders.includes(modelData.key)
                        width: providers.width / 4
                        height: Math.max(52, labels.height + 8)
                        anchors.verticalCenter: parent.verticalCenter
                        enabled: stage.engineOnline && !guest && !signedIn
                        hoverEnabled: true
                        Accessible.name: modelData.label + " " + detail.text
                        onClicked: stage.panLogin(modelData.key)
                        HoverHandler { enabled: provider.enabled; cursorShape: Qt.PointingHandCursor }
                        Rectangle {
                            x: 0; width: 1; height: 32; anchors.verticalCenter: parent.verticalCenter
                            visible: provider.index > 0; color: tokens.borderHairline
                        }
                        Rectangle {
                            anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10
                            radius: 16
                            color: provider.hovered && provider.enabled ? tokens.hoverFill : "transparent"
                            border.width: provider.visualFocus ? 2 : 0
                            border.color: tokens.focusRing
                        }
                        Item {
                            anchors.verticalCenter: parent.verticalCenter
                            x: 22; width: 34; height: width
                            LinkGlyph { width: parent.width; name: "cloud"; ink: tokens.textPrimary }
                            Rectangle {
                                x: 22; y: 21; width: 10; height: width; radius: 5
                                color: tokens.isContrast ? tokens.focusRing : provider.modelData.tint
                            }
                        }
                        Column {
                            id: labels
                            x: 68; width: parent.width - x - 8
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 3
                            Caption {
                                width: parent.width; text: provider.modelData.label
                                color: tokens.textPrimary; font.weight: Font.DemiBold
                                font.pixelSize: 15
                            }
                            Caption {
                                id: detail
                                width: parent.width
                                text: provider.guest ? "无需登录" : !stage.engineOnline ? "未连接" : provider.signedIn ? "已登录" : "扫码登录  ›"
                                color: tokens.textMuted; font.pixelSize: 12
                            }
                        }
                    }
                }
            }
        }
        Item {
            width: parent.width
            height: Math.max(filterBox.height, heading.implicitHeight) + 12
            Caption {
                id: heading
                anchors.verticalCenter: filterBox.verticalCenter
                text: "最近分享"
                font.pixelSize: 18; font.weight: Font.DemiBold
                color: tokens.textPrimary
            }
            Rectangle {
                id: filterBox
                anchors.right: parent.right
                width: Math.min(320, parent.width * 0.35)
                height: Math.max(40, filter.implicitHeight + 14)
                color: tokens.field
                radius: height / 2
                border.width: filter.activeFocus || tokens.isContrast ? 1 : 0
                border.color: tokens.focusRing
                LinkGlyph { x: 15; anchors.verticalCenter: parent.verticalCenter; name: "search"; ink: tokens.textMuted }
                TextInput {
                    id: filter
                    objectName: "panRecentSearch"
                    anchors.fill: parent; anchors.leftMargin: 42; anchors.rightMargin: 16
                    clip: true
                    activeFocusOnTab: true
                    selectByMouse: true
                    color: tokens.textPrimary
                    verticalAlignment: TextInput.AlignVCenter
                    font.family: tokens.fontFamily; font.pixelSize: 14
                    Accessible.name: "搜索最近分享"
                    Keys.onEscapePressed: clear()
                    Caption {
                        visible: !filter.text && !filter.preeditText
                        text: "搜索名称或网盘"
                        anchors.verticalCenter: parent.verticalCenter
                        color: tokens.textMuted
                    }
                }
            }
            Rectangle {
                anchors.bottom: parent.bottom
                width: parent.width; height: 1; color: tokens.borderHairline
            }
        }
    }
    ListView {
        id: recent
        objectName: "recentShares"
        anchors.top: header.bottom
        anchors.bottom: parent.bottom
        width: parent.width
        clip: true
        topMargin: 8
        boundsBehavior: Flickable.StopAtBounds
        model: library.shares.filter(item => (item.displayTitle + " " + item.sourceLabel).toLowerCase().includes(filter.text.trim().toLowerCase()))
        delegate: T.AbstractButton {
            id: share
            required property var modelData
            width: recent.width
            height: Math.max(62, shareName.implicitHeight + 26)
            hoverEnabled: true
            enabled: !library.busy
            Accessible.name: modelData.displayTitle + " " + modelData.sourceLabel
            onClicked: {
                if (modelData.canReopen) stage.historyReopen(modelData.historyId)
                else library.compose(false)
            }
            HoverHandler { cursorShape: Qt.PointingHandCursor }
            background: Rectangle {
                radius: 14
                color: share.hovered ? tokens.hoverFill : "transparent"
                border.width: share.visualFocus ? 2 : 0
                border.color: tokens.focusRing
            }
            LinkGlyph { x: 14; anchors.verticalCenter: parent.verticalCenter; name: "file"; width: 22; ink: tokens.textSecondary }
            Caption {
                id: shareName
                x: 50; width: parent.width * 0.44 - x - 16
                anchors.verticalCenter: parent.verticalCenter
                text: share.modelData.displayTitle
                color: tokens.textPrimary; font.pixelSize: 15
            }
            Caption {
                x: parent.width * 0.44; width: parent.width * 0.15
                anchors.verticalCenter: parent.verticalCenter
                text: share.modelData.sourceLabel
            }
            Caption {
                x: parent.width * 0.60; width: parent.width * 0.24
                anchors.verticalCenter: parent.verticalCenter
                text: share.modelData.lastParsedText
                color: tokens.textMuted; font.pixelSize: 13
            }
            Caption {
                anchors.right: parent.right; anchors.rightMargin: 16
                anchors.verticalCenter: parent.verticalCenter
                text: share.modelData.canReopen ? "打开  ›" : "补充链接  ›"
            }
        }
        Column {
            visible: recent.count === 0
            anchors.centerIn: parent
            spacing: 10
            Image {
                visible: !filter.text && recent.height > 185
                width: Math.min(222, recent.height * 0.66); height: width * 146/240
                anchors.horizontalCenter: parent.horizontalCenter
                source: "../../assets/pan-folder.svg"
                sourceSize.width: 480
            }
            Caption {
                anchors.horizontalCenter: parent.horizontalCenter
                text: stage.historyError || (filter.text ? "没有匹配的分享，试试网盘名称或清空搜索" : "打开过的分享会显示在这里")
                width: Math.min(recent.width, implicitWidth)
                color: tokens.textMuted
            }
        }
    }
}
