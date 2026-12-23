import QtQuick

// About panel: version, tagline, third-party components and notice (L-07).
// `bridge` is null when the engine has no `desktop` context (isolated harnesses).
// The optional reward entry appears only when a valid local image exists and is
// opened only by an explicit click; it never opens a browser or external link.
Item {
    id: aboutRoot
    objectName: "desktopAboutPanel"

    required property var tokens
    property var bridge: null

    readonly property bool opened: !!bridge && !!bridge.aboutOpen
    visible: opened
    onVisibleChanged: if (visible) Qt.callLater(function() {
        if (aboutRoot.visible) primaryKey.forceActiveFocus(Qt.TabFocusReason)
    })
    anchors.fill: parent
    z: 68

    Rectangle {
        anchors.fill: parent
        color: tokens.scrim
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
            onClicked: if (aboutRoot.bridge) aboutRoot.bridge.closeAbout()
        }
    }

    Rectangle {
        anchors.centerIn: parent
        width: Math.min(620, aboutRoot.width - 48)
        height: Math.min(aboutBody.implicitHeight + 252, 560, aboutRoot.height - 48)
        radius: tokens.radiusGlass
        color: tokens.stageBg2
        border.width: 1
        border.color: tokens.borderHairline

        MouseArea { anchors.fill: parent }

        Column {
            id: aboutCol
            anchors.fill: parent
            anchors.margins: 22
            spacing: 10

            Row {
                width: parent.width
                spacing: 10
                Text {
                    objectName: "desktopAboutTitle"
                    width: parent.width - 90
                    anchors.verticalCenter: parent.verticalCenter
                    text: "关于与第三方声明"
                    color: tokens.textPrimary
                    font.family: tokens.fontFamily
                    font.pixelSize: tokens.typeTitle
                    font.weight: Font.Bold
                }
                Rectangle {
                    id: primaryKey
                    objectName: "desktopAboutClose"
                    activeFocusOnTab: true
                    Keys.onReturnPressed: aboutRoot.bridge.closeAbout()
                    Keys.onSpacePressed: aboutRoot.bridge.closeAbout()
                    Rectangle { anchors.fill: parent; anchors.margins: -3; radius: parent.radius + 3
                        color: "transparent"; border.width: parent.activeFocus ? 2 : 0; border.color: tokens.focusRing }
                    anchors.verticalCenter: parent.verticalCenter
                    width: 64; height: 32; radius: 16
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent; text: "关闭"
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: if (aboutRoot.bridge) aboutRoot.bridge.closeAbout()
                    }
                }
            }

            Text {
                objectName: "desktopAboutVersion"
                text: aboutRoot.bridge ? aboutRoot.bridge.versionText : ""
                color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.Bold
            }
            Text {
                objectName: "desktopAboutTagline"
                width: parent.width; wrapMode: Text.Wrap
                text: aboutRoot.bridge ? aboutRoot.bridge.tagline : ""
                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
            }

            Flickable {
                objectName: "desktopAboutScroll"
                width: parent.width
                height: aboutCol.height - 200
                contentWidth: width
                contentHeight: aboutBody.implicitHeight + 8
                clip: true

                Column {
                    id: aboutBody
                    width: parent.width
                    spacing: 6
                    Text {
                        text: "第三方组件"
                        color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.DemiBold
                    }
                    Repeater {
                        model: aboutRoot.bridge ? aboutRoot.bridge.aboutComponents : []
                        delegate: Text {
                            required property var modelData
                            objectName: "desktopAboutComponent"
                            width: parent.width; wrapMode: Text.Wrap
                            text: modelData.name + " · " + modelData.license + " · " + modelData.purpose
                            color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                        }
                    }
                    Text {
                        objectName: "desktopAboutNotice"
                        width: parent.width; wrapMode: Text.Wrap; topPadding: 6
                        text: aboutRoot.bridge ? aboutRoot.bridge.aboutNotice : ""
                        color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                    }
                }
            }

            Row {
                width: parent.width
                spacing: 10

                Rectangle {
                    objectName: "desktopRewardEntry"
                    visible: !!aboutRoot.bridge && aboutRoot.bridge.rewardCredentialPresent
                    width: 96; height: 32; radius: 16
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent; text: "赞赏作者"
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: if (aboutRoot.bridge) aboutRoot.bridge.showReward()
                    }
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "赞赏完全自愿，不影响任何下载功能。"
                    color: tokens.textMuted; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                }
            }
        }
    }

    // Local reward image panel (only after an explicit click; no external links).
    Rectangle {
        id: rewardPanel
        objectName: "desktopRewardPanel"
        visible: !!aboutRoot.bridge && aboutRoot.bridge.rewardVisible
        anchors.fill: parent
        color: tokens.scrim
        z: 1
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
            onClicked: if (aboutRoot.bridge) aboutRoot.bridge.closeReward()
        }
        Rectangle {
            anchors.centerIn: parent
            width: Math.min(440, parent.width - 48)
            height: rewardCol.implicitHeight + 44
            radius: tokens.radiusGlass
            color: tokens.stageBg2
            border.width: 1
            border.color: tokens.borderHairline
            MouseArea { anchors.fill: parent }
            Column {
                id: rewardCol
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                anchors.margins: 22
                spacing: 10
                Text {
                    text: "感谢你的支持"
                    color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeTitle; font.weight: Font.Bold
                }
                Text {
                    width: parent.width; wrapMode: Text.Wrap
                    text: "请用手机扫码，并在付款前核对收款人。"
                    color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                }
                Image {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 200; height: 200
                    fillMode: Image.PreserveAspectFit
                    cache: false
                    source: rewardPanel.visible ? "image://desktopReward/reward" : ""
                }
                Rectangle {
                    anchors.right: parent.right
                    width: 64; height: 32; radius: 16
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent; text: "关闭"
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: if (aboutRoot.bridge) aboutRoot.bridge.closeReward()
                    }
                }
            }
        }
    }
}
