import QtQuick
import QtQuick.Shapes
import QtQuick.Templates as T
import "ChannelMarks.js" as Marks

FocusScope {
    id: hub
    required property var stage
    required property var tokens
    readonly property var center: stage.accounts
    readonly property string page: center.page
    readonly property bool overview: page === ""
    readonly property bool removing: page.indexOf("remove-") === 0
    readonly property bool youtube: page.endsWith("youtube")
    readonly property bool scan: page === "scan"
    readonly property bool channels: page === "channels"
    readonly property string siteName: ({"douyin":"抖音","xiaohongshu":"小红书","kuaishou":"快手"})[page.replace("remove-", "")] || ""
    readonly property var sites: [
        {key:"douyin", mark:"tiktok", name:"抖音", ink:tokens.textPrimary},
        {key:"xiaohongshu", name:"小红书", ink:"#f03757"},
        {key:"kuaishou", name:"快手", ink:"#ff652e"}
    ]
    readonly property string driveName: ({"baidu":"百度网盘","quark":"夸克网盘","pan123":"123 云盘"})[page.replace("remove-", "")] || ""
    readonly property bool hasShare: Boolean(stage.parsedEntriesModel.activeEntry.canAuthorize)
    readonly property bool compact: height < 700
    readonly property var services: [
        {key:"bilibili", name:"哔哩哔哩", ink:"#eb6393"},
        {key:"youtube", name:"YouTube", ink:"#ff3144"},
        {key:"channels", name:"微信视频号", ink:"#ed9634"},
        {key:"telegram", name:"Telegram", ink:"#309bdf"},
        {key:"baidu", name:"百度网盘", ink:"#2895ff"},
        {key:"quark", name:"夸克网盘", ink:"#786bff"},
        {key:"pan123", name:"123 云盘", ink:"#09ad8f"}
    ]
    anchors.fill: parent
    visible: center.visible
    enabled: !stage.panAuthOpen
    objectName: "accountCenter"
    onVisibleChanged: {
        enter.stop()
        if (visible) {
            forceActiveFocus()
            if (!tokens.isSafe) enter.restart()
            else { panel.opacity = 1; panel.scale = 1 }
        }
    }
    onPageChanged: if (visible) forceActiveFocus()
    onEnabledChanged: if (enabled && visible) forceActiveFocus()
    Keys.onEscapePressed: { if (overview) center.close(); else center.back() }

    component Label: Text {
        font.family: hub.tokens.fontFamily
        font.pixelSize: 14
        color: hub.tokens.textPrimary
        textFormat: Text.PlainText
    }
    component Mark: Shape {
        id: symbol
        required property var service
        width: 24; height: 24
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: -1
            fillColor: hub.tokens.isContrast ? hub.tokens.textPrimary : symbol.service.ink
            fillRule: ShapePath.OddEvenFill
            PathSvg { path: Marks.paths[symbol.service.mark || symbol.service.key] }
        }
    }
    Rectangle {
        anchors.fill: parent
        color: tokens.scrim
        MouseArea { anchors.fill: parent; onClicked: center.close(); onWheel: wheel => wheel.accepted = true }
    }
    Rectangle {
        id: panel
        anchors.centerIn: parent
        width: Math.min(overview ? 566 : 432, parent.width - 40)
        height: overview ? Math.min(parent.height - 36, compact ? 540 : 596) :
                scan ? 480 : Math.max(244, detail.y + detail.implicitHeight + 100)
        radius: tokens.radiusGlass
        color: tokens.matteFlat
        border.color: tokens.borderHairline
        border.width: 1
        MouseArea { anchors.fill: parent; onWheel: wheel => wheel.accepted = true }
        ParallelAnimation {
            id: enter
            NumberAnimation { target: panel; property: "opacity"; from: 0; to: 1; duration: tokens.animMsFast }
            NumberAnimation { target: panel; property: "scale"; from: 0.97; to: 1; duration: tokens.animMsEnter; easing.type: Easing.OutCubic }
        }

        Label {
            id: title
            x: 30; y: compact ? 20 : 25
            text: overview ? "账号中心" : removing ? "清除本机会话" : scan ? "扫码登录哔哩哔哩" :
                  siteName ? siteName + "网页登录" : driveName ? driveName : channels ? "微信视频号" : youtube ? "YouTube 会话" : "哔哩哔哩"
            font.pixelSize: 23
            font.weight: Font.DemiBold
            Accessible.role: Accessible.Heading
        }
        T.AbstractButton {
            id: close
            objectName: "closeAccounts"
            anchors.right: parent.right; anchors.rightMargin: 20
            anchors.verticalCenter: title.verticalCenter
            width: 36; height: 36
            Accessible.name: "关闭账号中心"
            hoverEnabled: true
            focusPolicy: Qt.StrongFocus
            Keys.onReturnPressed: click()
            background: Rectangle {
                color: close.hovered ? tokens.hoverFill : "transparent"
                border.width: close.visualFocus ? 2 : 0; border.color: tokens.focusRing; radius: 18
            }
            LinkGlyph { anchors.centerIn: parent; name: "dismiss"; ink: tokens.textSecondary; width: 20 }
            HoverHandler { cursorShape: Qt.PointingHandCursor }
            onClicked: center.close()
        }
        Column {
            visible: overview
            x: 20; y: compact ? 63 : 72
            width: parent.width - 40
            Repeater {
                model: hub.services
                delegate: Column {
                    id: item
                    required property var modelData
                    required property int index
                    readonly property string platform: modelData.key
                    readonly property bool pan: index >= 4
                    readonly property bool offline: index >= 3 && !stage.engineOnline
                    readonly property string state: pan ? (stage.panLoginStates[platform] || "unavailable")
                                                        : (center.states[platform] || "")
                    readonly property bool connected: !offline && (state === "valid" || state === "imported")
                    width: parent.width
                    Item {
                        visible: item.index === 0 || item.index === 4
                        height: (item.index === 0 ? 25 : 38)
                        width: parent.width
                        Rectangle {
                            visible: item.index === 4
                            x: 10; y: 3; height: 1; width: parent.width - 20
                            color: tokens.borderHairline
                        }
                        Label {
                            x: 10; anchors.bottom: parent.bottom; anchors.bottomMargin: 3
                            text: item.index === 0 ? "视频与频道" : "网盘"
                            color: tokens.textMuted; font.pixelSize: 12; font.weight: Font.DemiBold
                        }
                    }
                    Item {
                        width: parent.width; height: hub.compact ? 43 : 49
                        Mark { x: 11; anchors.verticalCenter: parent.verticalCenter; service: item.modelData }
                        Label {
                            anchors.verticalCenter: parent.verticalCenter; x: 50
                            text: item.modelData.name; font.weight: Font.DemiBold; font.pixelSize: 15
                        }
                        Label {
                            x: 218; anchors.verticalCenter: parent.verticalCenter
                            text: item.offline ? (stage.engineState === "connecting" ? "连接中…" : "引擎未连接") :
                                  item.platform === "channels" ? "按链接授权" :
                                  item.state === "imported" ? "已导入 · 未验证" :
                                  item.connected ? "已登录" :
                                  item.state === "expired" ? "登录已过期" :
                                  item.state === "invalid" ? "会话不可用" :
                                  item.state === "setup" ? "待配置" :
                                  item.state === "unknown" ? "查询中…" :
                                  item.state === "unavailable" ? "状态未知" :
                                  item.platform === "youtube" ? "未导入" : "未登录"
                            color: item.connected ? tokens.stateVerified : tokens.textMuted
                            font.pixelSize: 13
                            id: stateLabel
                        }
                        LinkButton {
                            objectName: "account-" + item.platform
                            anchors.right: parent.right; anchors.rightMargin: 8
                            anchors.verticalCenter: parent.verticalCenter
                            paletteTokens: hub.tokens
                            height: 34; inset: 15; size: 13; soft: true
                            enabled: !item.offline || stage.engineState !== "connecting"
                            text: item.offline ? "重新连接" :
                                  item.platform === "channels" ? (hub.hasShare ? "授权解析" : "如何授权") :
                                  item.connected || item.state === "invalid" || item.state === "expired" ? "管理" :
                                  item.platform === "youtube" ? "导入会话" :
                                  item.platform === "telegram" ? (item.state === "setup" ? "配置账号" : "登录") : "扫码登录"
                            Accessible.name: item.modelData.name + "，" + stateLabel.text + "，" + text
                            onClicked: item.offline ? stage.panReconnect() : center.choose(item.platform)
                        }
                    }
                    Row {
                        visible: item.index === 3
                        x: 10; spacing: 8; height: 48; width: parent.width - 20
                        Repeater {
                            model: item.index === 3 ? hub.sites : []
                            delegate: T.AbstractButton {
                                id: siteButton
                                required property var modelData
                                objectName: "account-" + modelData.key
                                width: (parent.width - 16) / 3; height: 36; y: 5
                                Accessible.name: modelData.name + "网页登录"
                                background: Rectangle {
                                    radius: tokens.radiusControl; color: siteButton.hovered ? tokens.hoverFill : "transparent"
                                    border.width: siteButton.visualFocus ? 2 : 1
                                    border.color: siteButton.visualFocus ? tokens.focusRing : tokens.borderHairline
                                }
                                Row {
                                    anchors.centerIn: parent; spacing: 6
                                    Mark { service: siteButton.modelData; scale: 0.76 }
                                    Label {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: siteButton.modelData.name + "登录"; font.pixelSize: 13
                                    }
                                }
                                HoverHandler { cursorShape: Qt.PointingHandCursor }
                                onClicked: center.choose(modelData.key)
                            }
                        }
                    }
                }
            }
        }
        Label {
            visible: overview
            anchors.left: parent.left; anchors.leftMargin: 30
            anchors.right: parent.right; anchors.rightMargin: 30
            anchors.bottom: parent.bottom; anchors.bottomMargin: compact ? 20 : 27
            color: center.notice ? tokens.stateVerified : tokens.textMuted
            text: center.notice || "短视频优先公开解析。需要登录时，在作品下方选择「网页辅助」。"
            font.pixelSize: 12; wrapMode: Text.Wrap
        }

        Column {
            id: detail
            x: 30; y: 76; width: parent.width - 60; spacing: 14
            visible: !overview
            Label {
                width: parent.width
                wrapMode: Text.Wrap; lineHeight: 1.4
                text: removing && siteName ? ("确定清除 Luma 中的" + siteName + "网页数据吗？待下载的作品可能需要重新选择，其他浏览器不受影响。") :
                      siteName ? ("在独立窗口登录" + siteName + "，登录状态以官网为准。回到工作台，选择「网页辅助」并播放作品，再点击「使用当前视频」。仅支持允许保存的普通 MP4。") :
                      removing && driveName ? ("确定退出本机的" + driveName + "账号吗？待下载和需要重新验证的任务可能需要再次登录。") :
                      driveName ? "重新扫码可以更换账号。切换或退出前，请确认当前网盘的下载任务已完成。" :
                      removing ? ("确定清除本机保存的 " + (youtube ? "YouTube" : "哔哩哔哩") + " 会话吗？已开始的下载和浏览器登录不受影响。") :
                      scan ? "请用哔哩哔哩 App 扫一扫，并在手机上确认。" :
                      channels ? "先在工作台解析视频号分享。如果公开页没有视频地址，可在独立窗口登录腾讯元宝。确认后只发送选中的这条链接，关闭窗口即结束本次登录。" :
                      youtube ? "从本机选择你自己导出的 Netscape 格式 cookies.txt。文件包含登录凭据，请勿分享。导入后仅在本机加密保存，账号是否有效需解析视频时确认。" :
                      center.states.bilibili !== "valid" ? "本机会话已过期或不可用，请重新扫码或清除旧会话。" :
                      "本机会话可用于读取账号有权访问的画质和内容。可重新扫码切换账号，也可以退出本机登录。"
                color: tokens.textSecondary
            }
            Rectangle {
                visible: scan
                anchors.horizontalCenter: parent.horizontalCenter
                width: 224; height: 224; radius: 20
                color: "white"
                Image {
                    anchors.fill: parent; anchors.margins: 9
                    source: center.imageKey ? "image://stage/auth/" + center.imageKey : ""
                    fillMode: Image.PreserveAspectFit; smooth: false; cache: false
                }
                Label {
                    anchors.centerIn: parent
                    visible: !center.imageKey
                    text: center.notice.includes("正在") ? "正在准备二维码…" : "等待获取二维码"
                    color: "#555555"
                }
            }
            Label {
                width: parent.width
                text: center.notice
                visible: !!text
                font.pixelSize: 13; wrapMode: Text.Wrap
                horizontalAlignment: scan ? Text.AlignHCenter : Text.AlignLeft
                color: scan && !text.includes("失败") ? tokens.textSecondary : tokens.stateError
            }
        }
        Row {
            visible: !overview
            anchors.right: parent.right; anchors.rightMargin: 24
            anchors.bottom: parent.bottom; anchors.bottomMargin: 22
            spacing: 6
            LinkButton {
                objectName: "accountBack"
                paletteTokens: hub.tokens; text: "返回"
                onClicked: center.back()
            }
            LinkButton {
                objectName: "accountRemove"
                visible: (!removing && (!!driveName || !!siteName)) || page === "bilibili" || (page === "youtube" && center.states.youtube !== "missing")
                paletteTokens: hub.tokens; soft: true
                text: youtube || siteName ? "清除会话" : "退出登录"
                onClicked: center.confirmRemoval()
            }
            LinkButton {
                objectName: "accountConfirm"
                paletteTokens: hub.tokens; primary: true
                enabled: !driveName || stage.engineOnline
                text: removing ? "确认清除" : siteName ? "打开官网" : scan ? "换一张" :
                      channels ? (hub.hasShare ? "用元宝解析" : "前往工作台") :
                      youtube ? "选择文件" : "重新扫码"
                onClicked: {
                    if (removing) center.removeLocal()
                    else if (siteName) center.webLogin()
                    else if (driveName) center.switchDrive()
                    else if (channels) center.channels()
                    else if (youtube) center.importSession()
                    else center.scan()
                }
            }
        }
    }
}
