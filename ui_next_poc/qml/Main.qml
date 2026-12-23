import QtQuick
import QtQuick.Window

Window {
    id: appWindow

    readonly property var ctrl: stage

    width: 1200
    height: 880
    minimumWidth: 940
    minimumHeight: 620
    visible: true
    title: "解析下载器 · 光学媒体工作台 (Qt 6 QML POC)"
    color: tokens.stageBg0

    StageTokens {
        id: tokens
        themeTier: ctrl.themeTier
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

        function modsToStr(m) {
            var arr = [];
            if (m & Qt.ControlModifier) arr.push("Ctrl");
            if (m & Qt.ShiftModifier) arr.push("Shift");
            if (m & Qt.AltModifier) arr.push("Alt");
            if (m & Qt.MetaModifier) arr.push("Meta");
            return arr.join("+");
        }

        Keys.onPressed: function(event) {
            var kn = qtKeyToName(event.key);
            if (!kn) return;
            var ms = modsToStr(event.modifiers);
            // Let TextInput / TextArea handle printable keys/arrows unless Ctrl or Escape is pressed
            if (kn === "Escape" || ms.indexOf("Ctrl") !== -1 || ms.indexOf("Alt") !== -1) {
                if (ctrl.handleKey(kn, ms)) {
                    event.accepted = true;
                }
            } else if (!activeFocusItem || activeFocusItem === rootFocus) {
                if (ctrl.handleKey(kn, ms)) {
                    event.accepted = true;
                }
            }
        }

        // Captured Scene World (Ambient + Header + Route Body)
        Item {
            id: frostedWorld
            anchors.fill: parent

            AmbientCanvas {
                id: ambientBackdrop
                anchors.fill: parent
                tokens: tokens
                paletteData: ctrl.ambientPalette
                totalSpeed: ctrl.totalSpeedBytesPerSec
            }

            // Top Spatial Header Strip (Left Route Pills + Right Utility Strip; Center hosts Floating Island)
            Item {
                id: topHeader
            anchors.top: parent.top
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.topMargin: 14
            anchors.leftMargin: tokens.stageGutter
            anchors.rightMargin: tokens.stageGutter
            height: 44
            z: 22

            // Left: Slim Route Segmented Pill (replaces boxy QWidget sidebar!)
            Row {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                spacing: 6

                Repeater {
                    model: [
                        { key: "entry", label: "工作台" },
                        { key: "pan", label: "网盘光轴" },
                        { key: "queue", label: "队列" + (ctrl.downloadQueueModel.totalCount > 0 ? (" " + ctrl.downloadQueueModel.totalCount) : "") },
                        { key: "history", label: "胶片档案" }
                    ]
                    delegate: Rectangle {
                        required property var modelData
                        readonly property bool sel: ctrl.activeRoute === modelData.key
                        width: rLbl.width + (appWindow.width < 1040 ? 16 : 22)
                        height: 36; radius: 18
                        color: sel ? tokens.focusRing : tokens.cardSurface
                        border.width: 1; border.color: sel ? tokens.focusRing : tokens.borderHairline

                        Text {
                            id: rLbl; anchors.centerIn: parent
                            text: modelData.label
                            color: sel ? (tokens.isDay ? "#FFFFFF" : "#07101F") : tokens.textPrimary
                            font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
                            font.features: ({ "tnum": 1 })
                        }
                        MouseArea {
                            anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                            onClicked: ctrl.navigate(modelData.key)
                        }
                    }
                }
            }

            // Right: Engine Badge + Render Tier Pill + Inspector Toggle + Settings Gear
            Row {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8

                // Render/Theme Quick Pill
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: rtLbl.width + 20; height: 34; radius: 17
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        id: rtLbl; anchors.centerIn: parent
                        text: ctrl.renderTier.toUpperCase() + " · " + (ctrl.themeTier === "night" ? "夜" : (ctrl.themeTier === "day" ? "昼" : "对比"))
                        color: tokens.textSecondary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            var order = ["full", "balanced", "safe"];
                            var nxt = order[(order.indexOf(ctrl.renderTier) + 1) % order.length];
                            ctrl.setRenderTier(nxt);
                        }
                    }
                }

                // Inspector Pod Toggle Button
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 68; height: 34; radius: 17
                    color: ctrl.inspectorOpen ? tokens.focusRing : tokens.cardSurface
                    border.width: 1; border.color: ctrl.inspectorOpen ? tokens.focusRing : tokens.borderHairline
                    Text {
                        anchors.centerIn: parent; text: "参数舱"
                        color: ctrl.inspectorOpen ? (tokens.isDay ? "#FFFFFF" : "#07101F") : tokens.textPrimary
                        font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro; font.weight: Font.DemiBold
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: ctrl.toggleInspector()
                    }
                }

                // Settings Modal Button
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 48; height: 34; radius: 17
                    color: tokens.cardSurface; border.width: 1; border.color: tokens.borderHairline
                    Text {
                        anchors.centerIn: parent; text: "设置"
                        color: tokens.textPrimary; font.family: tokens.fontFamily; font.pixelSize: tokens.typeMicro
                    }
                    MouseArea {
                        anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                        onClicked: ctrl.openSettings()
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

            // M1: Floating Command Dock (visible on Entry route at top center above PosterStage)
            CommandDock {
                id: commandDock
                visible: ctrl.activeRoute === "entry"
                anchors.top: parent.top
                anchors.horizontalCenter: parent.horizontalCenter
                tokens: tokens
                stage: appWindow.ctrl
                backdropSource: ambientBackdrop
                z: 18
            }

            // Active Route View Area
            Item {
                anchors.top: commandDock.visible ? commandDock.bottom : parent.top
                anchors.topMargin: commandDock.visible ? 16 : 0
                anchors.bottom: parent.bottom
                anchors.left: parent.left
                anchors.right: parent.right

                PosterStage {
                    visible: ctrl.activeRoute === "entry"
                    anchors.fill: parent
                    tokens: tokens
                    stage: appWindow.ctrl
                    backdropSource: ambientBackdrop
                }

                PanOpticalAxis {
                    visible: ctrl.activeRoute === "pan"
                    anchors.fill: parent
                    tokens: tokens
                    stage: appWindow.ctrl
                }

                QueueWorkspace {
                    visible: ctrl.activeRoute === "queue"
                    anchors.fill: parent
                    tokens: tokens
                    stage: appWindow.ctrl
                }

                TimeFilmArchive {
                    visible: ctrl.activeRoute === "history"
                    anchors.fill: parent
                    tokens: tokens
                    stage: appWindow.ctrl
                }
            }
        }
        } // end frostedWorld

        // M6: Top-Centered Floating Queue Island (Expands gracefully below header bar without overlapping route tabs!)
        QueueIsland {
            id: queueIsland
            anchors.top: parent.top
            anchors.topMargin: ctrl.islandExpanded ? 66 : 14
            anchors.horizontalCenter: parent.horizontalCenter
            tokens: tokens
            stage: appWindow.ctrl
            backdropSource: frostedWorld
            z: 30
        }

        // M7: Magnetic Slide-Out Parameter Pod
        InspectorPod {
            id: inspectorPod
            tokens: tokens
            stage: appWindow.ctrl
            backdropSource: frostedWorld
            z: 40
        }

        // Non-Blocking Toast Banner
        Rectangle {
            id: toastPill
            property string messageText: ""
            property string messageLevel: "info"
            property bool shown: false

            visible: shown && messageText.length > 0
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 22
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(parent.width - 60, toastTxt.width + 36)
            height: 40; radius: 20
            color: tokens.isContrast ? "#0A0A0A" : "#E6121826"
            border.width: 1; border.color: tokens.statusColor(messageLevel)
            z: 55

            Text {
                id: toastTxt; anchors.centerIn: parent
                text: toastPill.messageText
                color: "#F5F7FA"
                font.family: tokens.fontFamily; font.pixelSize: tokens.typeMeta; font.weight: Font.DemiBold
            }

            Timer {
                id: toastHideTimer
                interval: 3400
                onTriggered: toastPill.shown = false
            }

            Connections {
                target: ctrl
                function onToast(text, level) {
                    toastPill.messageText = text;
                    toastPill.messageLevel = level || "info";
                    toastPill.shown = true;
                    toastHideTimer.restart();
                }
            }
        }

        // Settings Modal Overlay
        SettingsOverlay {
            tokens: tokens
            stage: appWindow.ctrl
            backdropSource: frostedWorld
            z: 60
        }
    }
}
