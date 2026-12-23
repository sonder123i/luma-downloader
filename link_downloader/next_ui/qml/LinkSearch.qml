import QtQuick

Rectangle {
    id: field
    required property var paletteTokens
    required property string placeholder
    required property string query
    signal edited(string value)
    function activate() {
        editor.forceActiveFocus()
        editor.selectAll()
    }

    implicitWidth: 248
    implicitHeight: 38
    radius: paletteTokens.radiusControl
    color: paletteTokens.field
    border.width: 1
    border.color: editor.activeFocus ? paletteTokens.focusRing : paletteTokens.borderHairline
    TextInput {
        id: editor
        anchors.fill: parent
        anchors.leftMargin: 16
        anchors.rightMargin: 16
        verticalAlignment: TextInput.AlignVCenter
        color: field.paletteTokens.textPrimary
        clip: true
        activeFocusOnTab: true
        Accessible.name: field.placeholder
        font.family: field.paletteTokens.fontFamily
        font.pixelSize: 13
        text: field.query
        onTextEdited: field.edited(text)
        Text {
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width
            text: field.placeholder + "    Ctrl + F"
            elide: Text.ElideRight
            color: field.paletteTokens.textMuted
            font: editor.font
            visible: !editor.text && !editor.activeFocus
        }
    }
}
