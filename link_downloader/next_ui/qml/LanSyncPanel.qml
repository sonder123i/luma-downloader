import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Zero-cloud LAN collaboration panel (v0.6: X25519 key-confirmed pairing + LAN IP picker
// + handoff domain preview + config preview + lock-free transfer cleanup).
Item {
    id: root
    objectName: "lanSyncPanel"
    required property var tokens
    required property var lan

    property string selectedHost: "127.0.0.1"

    Rectangle {
        anchors.fill: parent
        color: root.tokens.stageBg0
        radius: 18
        border.width: 1
        border.color: root.tokens.borderHairline
    }

    ScrollView {
        anchors.fill: parent
        anchors.margins: 18
        clip: true
        contentWidth: availableWidth

        ColumnLayout {
            width: parent.width
            spacing: 12

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Text {
                    text: "局域网协作（零云端 · X25519 配对）"
                    font.pixelSize: 16
                    font.bold: true
                    color: root.tokens.textPrimary
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
                Text {
                    text: root.lan.running ? ("运行中 " + root.lan.bindHost + ":" + root.lan.port) : "已关闭"
                    font.pixelSize: 12
                    color: root.tokens.textSecondary
                }
                ComicButton {
                    objectName: "lanSyncToggleBtn"
                    text: root.lan.running ? "停止服务" : "开启服务"
                    onClicked: root.lan.running ? root.lan.stopServer() : root.lan.startServer(root.selectedHost)
                }
            }

            // Bind address selector (disabled while running).
            Flow {
                Layout.fillWidth: true
                spacing: 6
                Text {
                    text: "绑定地址："
                    font.pixelSize: 12
                    color: root.tokens.textSecondary
                    height: 28
                    verticalAlignment: Text.AlignVCenter
                }
                Repeater {
                    model: root.lan.localLanAddresses
                    delegate: ComicButton {
                        required property string modelData
                        text: (root.selectedHost === modelData ? "● " : "") + modelData
                        enabled: !root.lan.running
                        onClicked: root.selectedHost = modelData
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: root.lan.errorText.length > 0 || root.lan.noticeText.length > 0
                Layout.preferredHeight: lanBanner.implicitHeight + 16
                radius: 10
                color: root.tokens.hoverFill
                border.width: 1
                border.color: root.lan.errorText.length > 0 ? root.tokens.stateError : root.tokens.borderHairline
                Text {
                    id: lanBanner
                    anchors.fill: parent
                    anchors.margins: 8
                    text: root.lan.errorText.length > 0 ? root.lan.errorText : root.lan.noticeText
                    wrapMode: Text.Wrap
                    font.pixelSize: 12
                    color: root.lan.errorText.length > 0 ? root.tokens.stateError : root.tokens.textPrimary
                }
            }

            // Pairing row
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: pairRow.implicitHeight + 20
                radius: 10
                color: root.tokens.hoverFill
                border.width: 1
                border.color: root.tokens.borderHairline
                RowLayout {
                    id: pairRow
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 12
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text {
                            text: root.lan.pairingCode.length > 0 ? ("一次性配对码：" + root.lan.pairingCode) : "未生成配对码（配对成功后立即失效）"
                            font.pixelSize: 13
                            font.bold: root.lan.pairingCode.length > 0
                            color: root.tokens.textPrimary
                        }
                        Text {
                            text: root.lan.pairingUri.length > 0
                                ? ("HTTPS/TLS 指纹钉扎已就绪（约 " + Math.ceil(root.lan.pairingExpiresInSec) + " 秒内有效，不传输会话密钥）")
                                : "配对采用一次性 X25519 + HKDF 密钥确认" + (root.lan.tlsEnabled ? "与 TLS 指纹钉扎" : "") + "，会话密钥永不经网络明文发送；绝不传 Cookie 或登录令牌。"
                            font.pixelSize: 11
                            color: root.tokens.textSecondary
                            wrapMode: Text.Wrap
                            Layout.fillWidth: true
                        }
                        TextEdit {
                            visible: root.lan.pairingUri.length > 0
                            text: root.lan.pairingUri
                            readOnly: true
                            selectByMouse: true
                            wrapMode: TextEdit.WrapAnywhere
                            font.pixelSize: 10
                            color: root.tokens.textSecondary
                            Layout.fillWidth: true
                        }
                    }
                    ComicButton {
                        text: "生成配对码"
                        enabled: root.lan.running
                        onClicked: root.lan.refreshPairingCode()
                    }
                }
            }

            // Paired devices
            Text { text: "已配对设备（" + root.lan.pairedDevices.length + "）"; font.pixelSize: 12; color: root.tokens.textSecondary }
            Text {
                visible: root.lan.pairedDevices.length === 0
                text: "暂无已配对设备。"
                font.pixelSize: 12
                color: root.tokens.textSecondary
            }
            Repeater {
                model: root.lan.pairedDevices
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredHeight: 42
                    radius: 8
                    color: root.tokens.hoverFill
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        Text {
                            text: modelData.deviceName + " (" + modelData.deviceId + ")"
                            font.pixelSize: 12
                            color: root.tokens.textPrimary
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                        ComicButton { text: "撤销"; onClicked: root.lan.revokeDevice(modelData.deviceId) }
                    }
                }
            }

            // Pending handoff inbox (shows domain preview, never auto-downloads)
            Text { text: "待确认接力任务（" + root.lan.handoffInbox.length + "）"; font.pixelSize: 12; color: root.tokens.textSecondary }
            Text {
                visible: root.lan.handoffInbox.length === 0
                text: "收件箱为空；来自对端的链接仅进入预览，不会自动下载。"
                font.pixelSize: 12
                color: root.tokens.textSecondary
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            Repeater {
                model: root.lan.handoffInbox
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredHeight: hoCol.implicitHeight + 16
                    radius: 8
                    color: root.tokens.hoverFill
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 8
                        ColumnLayout {
                            id: hoCol
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                text: modelData.links.length + " 条链接 · 模式 " + modelData.mode
                                    + (modelData.domains && modelData.domains.length > 0 ? " · " + modelData.domains.join(" / ") : "")
                                font.pixelSize: 12
                                color: root.tokens.textPrimary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                visible: (modelData.note || "").length > 0
                                text: modelData.note || ""
                                font.pixelSize: 11
                                color: root.tokens.textSecondary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                        ComicButton { text: "导入预览"; onClicked: root.lan.acceptHandoff(modelData.id) }
                        ComicButton { text: "忽略"; onClicked: root.lan.dismissHandoff(modelData.id) }
                    }
                }
            }

            // Pending scrubbed config inbox
            Text { text: "待确认脱敏配置（" + root.lan.configInbox.length + "）"; font.pixelSize: 12; color: root.tokens.textSecondary }
            Text {
                visible: root.lan.configInbox.length === 0
                text: "无待导入配置；已自动剥离 Cookie、令牌与本地保存目录。"
                font.pixelSize: 12
                color: root.tokens.textSecondary
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            Repeater {
                model: root.lan.configInbox
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredHeight: 46
                    radius: 8
                    color: root.tokens.hoverFill
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 8
                        Text {
                            text: "来源 " + modelData.peerId + " · 字段 " + Object.keys(modelData.bundle || {}).join(", ")
                            font.pixelSize: 12
                            color: root.tokens.textPrimary
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                        ComicButton { text: "载入预览"; onClicked: root.lan.acceptConfig(modelData.id) }
                        ComicButton { text: "忽略"; onClicked: root.lan.dismissConfig(modelData.id) }
                    }
                }
            }

            // Incoming file transfers
            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: "接收中的文件（" + root.lan.transfers.length + "）"
                    font.pixelSize: 12
                    color: root.tokens.textSecondary
                    Layout.fillWidth: true
                }
                ComicButton {
                    visible: root.lan.transfers.length > 0
                    text: "清理过期"
                    onClicked: root.lan.pruneTransfers()
                }
            }
            Text {
                visible: root.lan.transfers.length === 0
                text: "暂无文件传输任务。"
                font.pixelSize: 12
                color: root.tokens.textSecondary
            }
            Repeater {
                model: root.lan.transfers
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredHeight: 52
                    radius: 8
                    color: root.tokens.hoverFill
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 8
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                text: modelData.filename + " · " + modelData.status
                                font.pixelSize: 12
                                color: root.tokens.textPrimary
                                elide: Text.ElideMiddle
                                Layout.fillWidth: true
                            }
                            Text {
                                text: modelData.receivedBytes + " / " + modelData.totalSize + " B"
                                    + (modelData.error ? " · " + modelData.error : "")
                                font.pixelSize: 11
                                color: root.tokens.textSecondary
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                        ComicButton {
                            visible: modelData.status === "receiving"
                            text: "取消"
                            onClicked: root.lan.cancelTransfer(modelData.transferId, modelData.peerId)
                        }
                    }
                }
            }
        }
    }
}
