import QtQuick

// Queue-row attachment state + single-flight retry action (F-02 / L-13).
//
// Reads the per-row descriptor from ``attachmentQueue.actionsFor(taskKey)``
// and invokes ``attachmentQueue.retryTask(taskKey)``.  It never decides by
// itself which child to retry: completed/queued/running/cancelled children,
// single-flight and parent/child association are enforced by
// ``attachments_queue.AttachmentQueueBridge``.  The component is only shown
// when the row has an attachment bundle that needs user attention (a failed
// child, a cancelled child, a missing task record, or a deferred retry); it
// disappears once every attachment has completed or been handled.
Row {
    id: root
    objectName: "attachmentQueueActions"

    required property var tokens
    required property var stage
    required property string taskKey

    readonly property var bridge: (stage && stage.attachmentQueue) ? stage.attachmentQueue : null
    // Reading ``bridge.states`` (a notify property) makes the row action
    // re-evaluate whenever the queue or the single-flight state changes.
    readonly property var states: bridge ? (bridge.states || ({})) : ({})
    readonly property var action: (states && states[taskKey]) ? states[taskKey] : ({})
    readonly property bool hasEvent: Boolean(action && action.display && action.hasAttachments)
    readonly property bool retryable: Boolean(action && action.retryable)
    readonly property bool inFlight: Boolean(action && action.inFlight)

    visible: hasEvent
    spacing: 8
    height: visible ? Math.max(34, retryButton.height, hintText.implicitHeight) : 0

    function isRetryButton(item) {
        return item && item.objectName === "attachRetry_" + taskKey
    }

    component RowAction: Rectangle {
        id: control
        required property var tokensRef
        required property string label
        required property string glyphName
        readonly property bool canClick: enabled
        width: actionLabel.implicitWidth + 44
        height: 34
        radius: 17
        color: tokensRef.stageBg2
        border.width: 1
        border.color: tokensRef.borderHairline
        opacity: canClick ? 1.0 : 0.45
        Accessible.name: label

        Rectangle {
            id: glyphBox
            visible: control.glyphName.length > 0
            anchors.left: parent.left
            anchors.leftMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            width: 14
            height: 14
            radius: 7
            color: "transparent"
            LinkGlyph {
                anchors.centerIn: parent
                width: 14
                name: control.glyphName
                ink: control.tokensRef.textPrimary
            }
        }
        Text {
            id: actionLabel
            anchors.left: glyphBox.visible ? glyphBox.right : parent.left
            anchors.leftMargin: glyphBox.visible ? 6 : 14
            anchors.right: parent.right
            anchors.rightMargin: 14
            anchors.verticalCenter: parent.verticalCenter
            text: control.label
            color: control.tokensRef.textPrimary
            font.family: control.tokensRef.fontFamily
            font.pixelSize: control.tokensRef.typeMeta
            font.weight: Font.DemiBold
        }
        signal clicked()
        MouseArea {
            anchors.fill: parent
            enabled: control.canClick
            cursorShape: control.canClick ? Qt.PointingHandCursor : Qt.ForbiddenCursor
            onClicked: control.clicked()
        }
    }

    RowAction {
        id: retryButton
        objectName: "attachRetry_" + root.taskKey
        visible: root.retryable
        enabled: root.retryable && !root.inFlight
        tokensRef: root.tokens
        label: (root.action && root.action.retryLabel) ? String(root.action.retryLabel) : "重试失败附件"
        glyphName: root.inFlight ? "" : "retry"
        onClicked: {
            if (root.retryable && !root.inFlight)
                root.bridge.retryTask(root.taskKey)
        }
    }

    Text {
        id: hintText
        objectName: "attachRetryHint_" + root.taskKey
        visible: Boolean(root.action && root.action.detail)
        width: root.retryable
               ? Math.min(300, Math.max(80, root.width - retryButton.width - 16))
               : Math.min(380, Math.max(120, root.width - 8))
        text: (root.action && root.action.detail) ? String(root.action.detail) : ""
        color: root.tokens.textSecondary
        font.family: root.tokens.fontFamily
        font.pixelSize: root.tokens.typeMicro
        wrapMode: Text.Wrap
        maximumLineCount: 2
        elide: Text.ElideRight
        anchors.verticalCenter: parent.verticalCenter
    }
}
