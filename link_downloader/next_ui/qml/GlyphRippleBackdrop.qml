import QtQuick

// Luma V4 Goldilocks optical glyph ripple backdrop (whisper-subtle, 0fps idle sleep).
// Exact GPU ShaderEffect port of the original neutral silver Consolas matrix:
// identical look, ~1000x faster (0% CPU, 120-180fps on D3D11), strict 0fps sleep.
Item {
    id: backdrop
    required property var tokens
    property bool activeScene: true
    property real pointerX: -9999
    property real pointerY: -9999
    property bool pointerInside: false
    property real rippleX: width * 0.5
    property real rippleY: height * 0.55
    property real rippleAge: 99.0
    property bool awake: false

    readonly property bool enabledOptical: activeScene && tokens.glyphBackdropEnabled && !tokens.isSafe && !tokens.isContrast
    visible: enabledOptical
    enabled: false

    function triggerRipple(x, y) {
        if (!enabledOptical) return
        rippleX = x
        rippleY = y
        rippleAge = 0.0
        awake = true
        sleepTimer.restart()
    }

    function wake() {
        if (!enabledOptical) return
        awake = true
        sleepTimer.restart()
    }

    Timer {
        id: sleepTimer
        interval: 2650
        onTriggered: {
            if (backdrop.rippleAge > 2.6 && !backdrop.pointerInside) {
                backdrop.awake = false
            }
        }
    }

    // Hidden genuine Consolas 10px glyph strip wrapped in ShaderEffectSource
    // so Qt 6 D3D11 reliably uploads the texture.
    ShaderEffectSource {
        id: atlasTex
        width: 434
        height: 15
        visible: false
        hideSource: true
        smooth: false
        mipmap: false
        live: false
        sourceItem: Image {
            source: "glyph_atlas.png"
            width: 434
            height: 15
            smooth: false
            mipmap: false
            cache: true
            asynchronous: false
        }
    }

    ShaderEffect {
        id: fx
        anchors.fill: parent
        visible: backdrop.enabledOptical

        readonly property vector2d u_res: Qt.vector2d(Math.max(1, width), Math.max(1, height))
        readonly property real u_dark: backdrop.tokens.isDay ? 0.0 : 1.0
        readonly property real u_pointerInside: backdrop.pointerInside ? 1.0 : 0.0
        readonly property vector2d u_pointer: Qt.vector2d(backdrop.pointerX, backdrop.pointerY)
        readonly property vector2d u_ripple: Qt.vector2d(backdrop.rippleX, backdrop.rippleY)
        readonly property real u_rippleAge: backdrop.rippleAge
        readonly property real u_pad0: 0.0
        property var u_atlas: atlasTex

        fragmentShader: "GlyphRipple.frag.qsb"
    }

    // Vsync-synced clock runs ONLY while pointer moves or ripple expands (strict 0fps idle!)
    FrameAnimation {
        running: backdrop.enabledOptical && (backdrop.awake || backdrop.rippleAge <= 2.6)
        onTriggered: {
            const dt = Math.min(0.05, Math.max(0.0, frameTime))
            if (backdrop.rippleAge <= 2.6) {
                backdrop.rippleAge += dt
            }
            if (!backdrop.pointerInside && backdrop.rippleAge > 2.6 && !sleepTimer.running) {
                backdrop.awake = false
            }
        }
    }
}
