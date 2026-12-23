import QtQuick

// First-run guide (L-06): shown once for a brand-new profile, reusing the
// classic three steps. Both buttons close it and write the shared classic
// `first_run_done` flag so the classic entry does not show the welcome again.
// `bridge` is null when the engine has no `desktop` context.
Item {
    id: onboardRoot
    objectName: "desktopOnboarding"

    required property var tokens
    property var bridge: null

    readonly property bool opened: !!bridge && !!bridge.onboardingVisible
    Component.onCompleted: Qt.callLater(function() {
        if (onboardRoot.opened) primaryKey.forceActiveFocus(Qt.TabFocusReason)
    })
    visible: opened
    onVisibleChanged: if (visible) Qt.callLater(function() {
        if (onboardRoot.visible) primaryKey.forceActiveFocus(Qt.TabFocusReason)
    })
    anchors.fill: parent
    z: 72

    Rectangle {
        anchors.fill: parent
        color: tokens.scrim
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
        }
    }

    Rectangle {
        anchors.centerIn: parent
        width: Math.min(560, onboardRoot.width - 48)
        height: onboardCol.implicitHeight + 44
        radius: tokens.radiusGlass
        color: tokens.stageBg2
        border.width: 1
        border.color: tokens.borderHairline

        MouseArea { anchors.fill: parent }

        Column {
            id: onboardCol
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 24
            spacing: 12

            Text {
                objectName: "desktopOnboardingTitle"
                width: parent.width
                text: onboardRoot.bridge ? onboardRoot.bridge.welcomeTitle : ""
                color: tokens.textPrimary; font.family: tokens.fontFamily
                font.pixelSize: tokens.typeTitle; font.weight: Font.Bold
                wrapMode: Text.Wrap
            }
            Text {
                objectName: "desktopOnboardingSubtitle"
                width: parent.width
                text: onboardRoot.bridge ? onboardRoot.bridge.welcomeSubtitle : ""
                color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
            }

            Repeater {
                model: onboardRoot.bridge ? onboardRoot.bridge.onboardingSteps : []
                delegate: Rectangle {
                    required property var modelData
                    width: parent ? parent.width : 0
                    height: stepCol.implicitHeight + 22
                    radius: tokens.radiusContent
                    color: tokens.stageBg2
                    border.width: 1
                    border.color: tokens.borderHairline
                    Column {
                        id: stepCol
                        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                        anchors.margins: 12
                        spacing: 3
                        Text {
                            objectName: "desktopOnboardingStepTitle"
                            text: modelData.title
                            color: tokens.textPrimary; font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeBody; font.weight: Font.Bold
                        }
                        Text {
                            width: parent.width; wrapMode: Text.Wrap
                            text: modelData.detail
                            color: tokens.textSecondary; font.family: tokens.fontFamily
                            font.pixelSize: tokens.typeMicro
                        }
                    }
                }
            }

            // Optional extra "do not show again" note; the flag is always written
            // on first close, matching the classic behaviour.
            Row {
                spacing: 8
                Rectangle {
                    id: hideNextKey
                    KeyNavigation.tab: skipKey
                    objectName: "desktopOnboardingHideNext"
                    activeFocusOnTab: true
                    Keys.onSpacePressed: onboardRoot.bridge.setOnboardingHideNext(!onboardRoot.bridge.onboardingHideNext)
                    Rectangle { anchors.fill: parent; anchors.margins: -3; radius: 4; color: "transparent"
                        border.width: parent.activeFocus ? 2 : 0; border.color: tokens.focusRing }
                    width: 18; height: 18; radius: 4
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent
                        visible: !!onboardRoot.bridge && onboardRoot.bridge.onboardingHideNext
                        text: "✓"; color: tokens.textPrimary
                        font.family: tokens.fontFamily; font.pixelSize: 11
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            if (onboardRoot.bridge) onboardRoot.bridge.setOnboardingHideNext(!onboardRoot.bridge.onboardingHideNext)
                        }
                    }
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "以后启动时不再显示"
                    color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                }
            }

            Row {
                anchors.right: parent.right
                spacing: 10

                Rectangle {
                    id: skipKey
                    KeyNavigation.tab: primaryKey
                    objectName: "desktopOnboardingSkip"
                    activeFocusOnTab: true
                    Keys.onReturnPressed: onboardRoot.bridge.skipOnboarding()
                    Keys.onSpacePressed: onboardRoot.bridge.skipOnboarding()
                    Rectangle { anchors.fill: parent; radius: parent.radius; color: "transparent"
                        border.width: parent.activeFocus ? 2 : 0; border.color: tokens.focusRing }
                    width: 76; height: 34; radius: 17
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent; text: "跳过"
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: if (onboardRoot.bridge) onboardRoot.bridge.skipOnboarding()
                    }
                }
                Rectangle {
                    id: primaryKey
                    KeyNavigation.tab: hideNextKey
                    KeyNavigation.backtab: skipKey
                    objectName: "desktopOnboardingStart"
                    activeFocusOnTab: true
                    Keys.onReturnPressed: onboardRoot.bridge.startOnboarding()
                    Keys.onSpacePressed: onboardRoot.bridge.startOnboarding()
                    Rectangle { anchors.fill: parent; anchors.margins: -3; radius: parent.radius + 3
                        color: "transparent"; border.width: parent.activeFocus ? 2 : 0; border.color: tokens.focusRing }
                    width: 104; height: 34; radius: 17
                    color: tokens.focusRing
                    Text {
                        anchors.centerIn: parent; text: "开始使用"
                        color: tokens.actionText; font.family: tokens.fontFamily
                        font.pixelSize: tokens.typeBody; font.weight: Font.Bold
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: if (onboardRoot.bridge) onboardRoot.bridge.startOnboarding()
                    }
                }
            }
        }
    }
}
