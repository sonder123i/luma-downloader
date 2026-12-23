pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Window

Window {
    id: demo
    width: 740; height: 420
    minimumWidth: 500; minimumHeight: 360
    visible: true
    title: "Link · 解析状态研究"
    property bool day: false
    property bool still: false
    property int step: 1
    property bool activeDemo: active
    readonly property color ink: day ? "#141926" : "#F5F7FA"
    readonly property color sub: day ? "#495971" : "#B9C5DB"
    readonly property color blue: day ? "#215CCA" : "#89C8FF"
    readonly property color panel: day ? "#FFFFFF" : "#161E34"
    readonly property string family: "Microsoft YaHei UI"
    color: day ? "#F3F6FC" : "#0B1020"
    Shortcut { sequence: "Space"; onActivated: demo.step = (demo.step + 1) % 4 }
    Shortcut { sequence: "T"; onActivated: demo.day = !demo.day }
    Shortcut { sequence: "M"; onActivated: demo.still = !demo.still }
    Row {
        anchors.top: parent.top; anchors.topMargin: 26
        anchors.horizontalCenter: parent.horizontalCenter
        spacing: 5
        Repeater {
            model: ["输入", "读取", "就绪", "失败", demo.day ? "夜间" : "日间", demo.still ? "开启动效" : "减少动效"]
            delegate: Rectangle {
                id: option
                required property int index
                required property string modelData
                width: lbl.implicitWidth + 22; height: 34; radius: 17
                color: demo.step === index ? (demo.day ? "#D9E8FF" : "#203963") : "transparent"
                Text {
                    id: lbl
                    anchors.centerIn: parent
                    font.family: demo.family; font.pixelSize: 13
                    color: demo.step === option.index ? demo.blue : demo.sub
                    text: option.modelData
                }
                MouseArea {
                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        if (option.index < 4) demo.step = option.index
                        else if (option.index === 4) demo.day = !demo.day
                        else demo.still = !demo.still
                    }
                }
            }
        }
    }
    Column {
        anchors.centerIn: parent
        spacing: 25
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            font.family: demo.family; font.pixelSize: 25; font.weight: Font.DemiBold
            color: demo.ink
            text: ["粘贴链接，开始下载", "已识别 1 条视频链接", "冰岛 · 极光之夜", "无法读取视频信息"][demo.step]
        }
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            width: demo.step === 0 ? Math.min(520, demo.width-56) : 276
            height: 52; radius: height/2
            color: demo.panel
            border.color: demo.step === 0 ? demo.blue : demo.day ? "#D1DCEE" : "#303C58"
            border.width: demo.step === 0 ? 2 : 1
            EnergyRim {
                anchors.fill: parent
                busy: demo.step === 1
                day: demo.day
                foreground: demo.activeDemo
                reduceMotion: demo.still
            }
            Text {
                anchors.centerIn: parent
                font.family: demo.family; font.pixelSize: 15
                color: demo.step === 3 ? (demo.day ? "#AD1937" : "#FFA2AD") : demo.ink
                text: ["粘贴视频、网盘或磁力链接     Ctrl+L", "正在读取视频信息…", "1080p    ·    03:42    ·    MP4", "连接超时，请重试"][demo.step]
            }
        }
    }
    Text {
        anchors.bottom: parent.bottom; anchors.bottomMargin: 25
        anchors.horizontalCenter: parent.horizontalCenter
        font.family: demo.family; font.pixelSize: 12; color: demo.sub
        text: "模拟数据     /     空格切换状态     ·     T 切换主题     ·     M 切换动效"
    }
}
