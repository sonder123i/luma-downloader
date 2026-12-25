import QtQuick
import QtQuick.Layouts

// Lightweight cycle-select dropdown-free selector: click cycles options, arrow keys change.
Item {
    id: sel
    property var tokens: null
    property var options: []        // [{text, value}]
    property int currentIndex: 0
    readonly property var currentValue: options.length > currentIndex && currentIndex >= 0 ? options[currentIndex].value : ""
    signal activated(string value)

    implicitWidth: 128
    implicitHeight: 32

    Rectangle {
        anchors.fill: parent
        radius: 7
        color: sel.tokens ? sel.tokens.field : "#111113"
        border.width: 1
        border.color: sel.tokens ? sel.tokens.borderHairline : "#333333"
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 10
            anchors.rightMargin: 8
            spacing: 4
            Text {
                Layout.fillWidth: true
                text: sel.currentIndex >= 0 && sel.currentIndex < sel.options.length ? sel.options[sel.currentIndex].text : ""
                elide: Text.ElideRight
                font.pixelSize: 12
                color: sel.tokens ? sel.tokens.textPrimary : "#F4F4F5"
            }
            Text {
                text: "▾"
                font.pixelSize: 11
                color: sel.tokens ? sel.tokens.textSecondary : "#A1A1AA"
            }
        }
    }
    focusPolicy: Qt.StrongFocus
    Keys.onDownPressed: step(1)
    Keys.onRightPressed: step(1)
    Keys.onUpPressed: step(-1)
    Keys.onLeftPressed: step(-1)
    Keys.onReturnPressed: step(1)

    function step(delta) {
        if (!options || !options.length) return
        currentIndex = (currentIndex + delta + options.length) % options.length
        activated(currentValue)
    }
    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: sel.step(1)
    }
}
