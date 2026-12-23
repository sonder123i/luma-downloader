import QtQuick
import QtQuick.Effects

Item {
    id: glassRoot

    required property var tokens
    property Item backdropSource: null
    property real panelRadius: tokens.radiusGlass
    property real blurAmount: tokens.isBalanced ? 0.28 : 0.45
    property int blurMaxPx: tokens.isBalanced ? 16 : 32
    property bool allowBlur: true
    property bool enableShadow: false
    property color customBorder: "transparent"

    readonly property bool rhiGlassActive: !tokens.isSafe && allowBlur && backdropSource !== null && width > 2 && height > 2

    default property alias content: innerContainer.data

    // Rounded alpha mask used ONLY when RHI MultiEffect blur is active
    Item {
        id: roundedMask
        width: glassRoot.width
        height: glassRoot.height
        visible: false
        layer.enabled: glassRoot.rhiGlassActive
        Rectangle {
            anchors.fill: parent
            radius: glassRoot.panelRadius
            color: "#FFFFFFFF"
        }
    }

    // Optional soft drop shadow layer in RHI full mode
    Rectangle {
        anchors.fill: parent
        anchors.topMargin: 3
        anchors.bottomMargin: -3
        radius: glassRoot.panelRadius
        visible: !tokens.isContrast && glassRoot.enableShadow && tokens.isFull
        color: tokens.isDay ? "#18141926" : "#4A000000"
    }

    // L0 / L1 RHI Glass Pass via MultiEffect (never instantiated in safe/offscreen/Software!)
    Loader {
        anchors.fill: parent
        active: glassRoot.rhiGlassActive
        sourceComponent: Component {
            Item {
                anchors.fill: parent

                ShaderEffectSource {
                    id: regionCapture
                    sourceItem: glassRoot.backdropSource
                    sourceRect: {
                        var pt = glassRoot.mapToItem(glassRoot.backdropSource, 0, 0);
                        return Qt.rect(pt.x, pt.y, glassRoot.width, glassRoot.height);
                    }
                    visible: false
                    live: true
                }

                MultiEffect {
                    anchors.fill: parent
                    source: regionCapture
                    blurEnabled: true
                    blur: glassRoot.blurAmount
                    blurMax: glassRoot.blurMaxPx
                    saturation: tokens.isDay ? 1.05 : 1.12
                    maskEnabled: true
                    maskSource: roundedMask
                }
            }
        }
    }

    // Base translucent frost (RHI: smoky optical frost preventing underlying text bleed) OR opaque matte (L2 safe/offscreen/contrast)
    Rectangle {
        anchors.fill: parent
        radius: glassRoot.panelRadius
        gradient: Gradient {
            GradientStop {
                position: 0.0
                color: glassRoot.rhiGlassActive
                       ? (tokens.isDay ? "#D8FFFFFF" : "#D111182C")
                       : tokens.matteTop
            }
            GradientStop {
                position: 1.0
                color: glassRoot.rhiGlassActive
                       ? (tokens.isDay ? "#E2F2F6FE" : "#E00B1020")
                       : tokens.matteBottom
            }
        }
        border.width: 1
        border.color: glassRoot.customBorder !== Qt.rgba(0, 0, 0, 0)
                      ? glassRoot.customBorder
                      : (tokens.isContrast ? tokens.borderHairline : (tokens.isDay ? "#D4DFEE" : "#42FFFFFF"))
    }

    // Crisp 1px top highlight sheen mimicking Fresnel optical bevel
    Rectangle {
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: Math.min(glassRoot.panelRadius * 0.75, 18)
        anchors.rightMargin: Math.min(glassRoot.panelRadius * 0.75, 18)
        anchors.topMargin: 1
        height: 1
        visible: !tokens.isContrast
        color: tokens.matteTopRim
    }

    Item {
        id: innerContainer
        anchors.fill: parent
    }
}
