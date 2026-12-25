import QtQuick

QtObject {
    id: tokens

    property string themeTier: "night"
    property string substrate: "obsidian" // "obsidian" | "warm" | "crystal" | "alabaster"
    property bool oledPureBlack: false
    property int fontScale: 100
    property string uiFontFamily: "Microsoft YaHei UI"
    property string renderTier: "full"
    property string graphicsApiName: "Direct3D11"
    property real windowWidth: 1200

    // V4 optical fusion: cover-extracted accent set from controller.palette (never hardcoded tint).
    property color glowC1: "#F7C2E4"
    property color glowC2: "#C6A8FC"
    property color glowC3: "#87A8FF"
    property real glowPower: 0.65
    property bool glyphBackdropEnabled: true

    readonly property bool isDay: themeTier === "day" || substrate === "crystal" || substrate === "alabaster"
    readonly property bool isWarmSubstrate: substrate === "warm" || substrate === "alabaster"
    readonly property bool isContrast: themeTier === "contrast"
    readonly property bool isSafe: renderTier === "safe" || isContrast || graphicsApiName.toLowerCase().indexOf("software") !== -1
    readonly property bool isBalanced: !isSafe && renderTier === "balanced"
    readonly property bool isFull: !isSafe && renderTier === "full"

    // V4 5-step tonal elevation ladder (Obsidian / Warm Charcoal / Crystal / Alabaster)
    readonly property color tonal0: isContrast ? "#000000" : (isDay ? (isWarmSubstrate ? "#EAE4D8" : "#E6EDF7") : (oledPureBlack ? "#000000" : (isWarmSubstrate ? "#0E0D0C" : "#08090C")))
    readonly property color tonal1: isContrast ? "#050505" : (isDay ? (isWarmSubstrate ? "#F6F4EE" : "#F4F7FB") : (oledPureBlack ? "#000000" : (isWarmSubstrate ? "#141312" : "#0D0F14")))
    readonly property color tonal2: isContrast ? "#0A0A0A" : (isDay ? (isWarmSubstrate ? "#FFFEFB" : "#FFFFFF") : (isWarmSubstrate ? "#1B1917" : "#141418"))
    readonly property color tonal3: isContrast ? "#141414" : (isDay ? (isWarmSubstrate ? "#EFEAE0" : "#EDF3FB") : (isWarmSubstrate ? "#23201D" : "#1C1E26"))
    readonly property color tonal4: isContrast ? "#1C1C1C" : (isDay ? "#FFFFFF" : (isWarmSubstrate ? "#2B2723" : "#232630"))
    readonly property color keycapBg: isContrast ? "#0A0A0A" : (isDay ? (isWarmSubstrate ? "#FFFEFB" : "#FFFFFF") : (isWarmSubstrate ? "#1B1917" : "#131418"))
    readonly property color keycapRim: isContrast ? "#FFFFFF" : (isDay ? (isWarmSubstrate ? "#212A2014" : "#1F0F172A") : (isWarmSubstrate ? "#1FF5F0E6" : "#1CFFFFFF"))
    readonly property color specularLip: isContrast ? "#FFFFFF" : (isDay ? "#EBFFFFFF" : (isWarmSubstrate ? "#26FFF8EC" : "#24FFFFFF"))

    // Media and task colors never tint the workspace.
    // Pure neutral obsidian/zinc scale in dark mode (zero blue cast); crisp neutral light mode.
    readonly property color stageBg0: isContrast ? "#000000" : (isDay ? "#F5F5F6" : (oledPureBlack ? "#000000" : "#0B0B0C"))
    readonly property color stageBg1: isContrast ? "#0A0A0A" : (isDay ? "#FFFFFF" : "#111113")
    readonly property color stageBg2: isContrast ? "#141414" : (isDay ? "#ECECEE" : "#17171A")
    readonly property color textPrimary: isContrast ? "#FFFFFF" : (isDay ? "#18181B" : "#F4F4F5")
    readonly property color textSecondary: isContrast ? "#EEEEEE" : (isDay ? "#52525B" : "#A1A1AA")
    readonly property color textMuted: isContrast ? "#DDDDDD" : (isDay ? "#71717A" : "#71717A")

    readonly property color glassTint: isContrast ? "#FF0A0A0A" : (isDay ? "#D8FFFFFF" : "#12FFFFFF")
    readonly property color matteTop: isContrast ? "#0A0A0A" : (isDay ? "#FFFFFF" : "#18181B")
    readonly property color matteBottom: isContrast ? "#0A0A0A" : (isDay ? "#F7F7F8" : "#121214")
    readonly property color matteFlat: isContrast ? "#0A0A0A" : (isDay ? "#FFFFFF" : "#141416")
    readonly property color cardSurface: isContrast ? "#101010" : (isDay ? "#FFFFFF" : "#141416")
    readonly property color rimStart: isContrast || isDay ? "#FFFFFF" : "#38FFFFFF"
    readonly property color rimEnd: isContrast ? "#FFFFFF" : (isDay ? "#E4E4E7" : "#12FFFFFF")
    readonly property color matteTopRim: isContrast || isDay ? "#FFFFFF" : "#1CFFFFFF"
    readonly property color borderHairline: isContrast ? "#FFFFFF" : (isDay ? "#14000000" : "#16FFFFFF")

    // High-contrast monochrome primary action (white-on-dark / ink-on-light), Vercel/Raycast style.
    readonly property color focusRing: isContrast ? "#FFD60A" : (isDay ? "#18181B" : "#E4E4E7")
    readonly property color progress: isContrast ? focusRing : (isDay ? "#18181B" : "#E4E4E7")
    readonly property color stateError: isContrast ? "#FF6B6B" : (isDay ? "#C43232" : "#EE6A6A")
    readonly property color stateVerified: isContrast ? "#4ADE80" : (isDay ? "#10825A" : "#34C38F")
    readonly property color stateWarning: isContrast ? "#FFD60A" : (isDay ? "#A16207" : "#E5A93C")
    readonly property color action: isContrast ? focusRing : (isDay ? "#18181B" : "#F4F4F5")
    readonly property color actionText: isContrast ? "#000000" : (isDay ? "#FFFFFF" : "#09090B")
    readonly property color selection: isContrast ? stageBg0 : (isDay ? "#E4E4E7" : "#27272A")
    readonly property color hoverFill: isDay ? "#0D000000" : "#14FFFFFF"
    readonly property color softFill: isDay ? "#EFEFF1" : "#202023"
    readonly property color field: isContrast ? "#000000" : (isDay ? "#F4F4F5" : "#111113")
    readonly property color controlFace: isDay ? "#FFFFFF" : "#111113"
    readonly property color scrim: isDay ? "#40000000" : "#99000000"

    // Typography (DESIGN_SYSTEM 2.2 aligned + user font scale)
    readonly property string fontFamily: uiFontFamily || "Microsoft YaHei UI"
    readonly property real _fs: Math.max(0.9, Math.min(1.2, fontScale / 100.0))
    readonly property int typePoster: Math.round((windowWidth < 1080 ? 28 : 34) * _fs)
    readonly property int typeDisplay: Math.round(24 * _fs)
    readonly property int typeTitle: Math.round(18 * _fs)
    readonly property int typeBody: Math.round(14 * _fs)
    readonly property int typeMeta: Math.round(13 * _fs)
    readonly property int typeMicro: Math.round(12 * _fs)

    // Radii & Spacing (unified geometry across buttons, inputs, cards and panels)
    readonly property int radiusContent: 12
    readonly property int radiusControl: 9
    readonly property int radiusPill: 18
    readonly property int radiusGlass: 16
    readonly property int stageGutter: windowWidth >= 1280 ? 24 : (windowWidth >= 1080 ? 20 : 16)

    // Motion constants (Qt 6.12 tested bounds)
    readonly property int animMsFast: isSafe ? 1 : 120
    readonly property int animMsEnter: isSafe ? 1 : 175
    readonly property int animMsAccent: isSafe ? 1 : (isBalanced ? 360 : 600)

    // Restrained translucent nav slot. Pure neutral hairline rim.
    readonly property color navSlotFill: isContrast ? stageBg0 : (isDay ? "#B0FFFFFF" : "#10FFFFFF")
    readonly property color navSlotRim: isContrast ? borderHairline : (isDay ? "#14000000" : "#1EFFFFFF")

    // R15 liquid-glass floating chrome in neutral obsidian/zinc.
    readonly property color accentBlue: isContrast ? focusRing : (isDay ? "#18181B" : "#F4F4F5")
    readonly property color grooveFill: isContrast ? stageBg0 : (isDay ? "#EFEFF1" : "#151517")
    readonly property color grooveRim: isContrast ? borderHairline : (isDay ? "#14000000" : "#1AFFFFFF")
    readonly property color floatFillTop: isContrast ? "#0A0A0A" : (isDay ? "#F0FFFFFF" : "#EE202023")
    readonly property color floatFillBottom: isContrast ? "#0A0A0A" : (isDay ? "#E0FFFFFF" : "#E018181B")
    readonly property color floatRim: isContrast ? borderHairline : (isDay ? "#14000000" : "#1AFFFFFF")
    readonly property color floatSheen: isContrast ? "#FFFFFF" : (isDay ? "#D9FFFFFF" : "#1CFFFFFF")
    readonly property color floatShadow: isContrast ? "#00000000" : (isDay ? "#12000000" : "#45000000")
    // Selected navigation pill: slightly brighter neutral fill plus a clear 1px
    // white top lip so the dark-theme pill edge reads cleanly against the neutral groove.
    readonly property color navFloatTop: isContrast ? "#0A0A0A" : (isDay ? "#F5FFFFFF" : "#F228282C")
    readonly property color navFloatBottom: isContrast ? "#0A0A0A" : (isDay ? "#E6FFFFFF" : "#EB1E1E22")
    readonly property color navFloatRim: isContrast ? borderHairline : (isDay ? "#1F000000" : "#2EFFFFFF")
    readonly property color navFloatSheen: isContrast ? "#FFFFFF" : (isDay ? "#F2FFFFFF" : "#3EFFFFFF")
    readonly property color cardTopRim: isContrast ? "#FFFFFF" : (isDay ? "#E6FFFFFF" : "#12FFFFFF")
    readonly property color cardBorder: isContrast ? borderHairline : (isDay ? "#14000000" : "#18FFFFFF")

    // R15 concentric radii & fluid motion bounds (safe tier collapses to instant).
    readonly property int navOuterHeight: 42
    readonly property int navInnerHeight: 34
    readonly property int navPadding: 4
    readonly property int radiusNavOuter: 21
    readonly property int radiusNavInner: 17
    readonly property int radiusPanel: 22
    readonly property int radiusCard: 18
    readonly property int animMsSlide: isSafe ? 1 : 300
    readonly property int animMsFloat: isSafe ? 1 : 300

    function sourceColor(accentRole) {
        switch (accentRole) {
        case "src-bilibili": return isDay ? "#DB2777" : "#FF7AA8";
        case "src-youtube": return isDay ? "#DC2626" : "#FF6B6B";
        case "src-baidu": return isDay ? "#2563EB" : "#6EA8FF";
        case "src-quark": return isDay ? "#7C3AED" : "#B79CFF";
        case "src-pan123": return isDay ? "#0891B2" : "#5ED3E8";
        case "src-mega": return isDay ? "#E11D48" : "#FF8A7A";
        case "src-torrent": return isDay ? "#D97706" : "#F59E0B";
        case "src-telegram": return isDay ? "#0284C7" : "#38AECC";
        case "src-pikpak": return isDay ? "#4F46E5" : "#8B7CFF";
        default: return isDay ? "#0284C7" : "#38BDF8";
        }
    }

    function statusColor(levelOrStatus) {
        switch (levelOrStatus) {
        case "success":
        case "verified":
        case "completed":
            return stateVerified;
        case "error":
        case "failed":
        case "issue":
            return stateError;
        case "warning":
        case "paused":
        case "waiting":
            return stateWarning;
        default:
            return progress;
        }
    }

    function formatSpeed(bps) {
        if (bps <= 0) return "0 B/s";
        if (bps < 1024) return Math.round(bps) + " B/s";
        if (bps < 1048576) return (bps / 1024).toFixed(1) + " KiB/s";
        return (bps / 1048576).toFixed(1) + " MiB/s";
    }

    function formatBytes(bytes) {
        if (bytes < 0) return "—";
        if (bytes < 1024) return bytes + " B";
        if (bytes < 1048576) return (bytes / 1024).toFixed(1) + " KiB";
        if (bytes < 1073741824) return (bytes / 1048576).toFixed(1) + " MiB";
        return (bytes / 1073741824).toFixed(2) + " GiB";
    }

    function formatDecimalBytes(bytes) {
        if (bytes < 0) return "—";
        if (bytes < 1000) return bytes + " B";
        if (bytes < 1000000) return Math.round(bytes / 1000) + " KB";
        if (bytes < 1000000000) return (bytes / 1000000).toFixed(1) + " MB";
        return (bytes / 1000000000).toFixed(2) + " GB";
    }

    function formatDuration(ms) {
        if (ms < 0) return "";
        var s = Math.floor(ms / 1000);
        var m = Math.floor(s / 60);
        var h = Math.floor(m / 60);
        m = m % 60;
        var sec = s % 60;
        var pad = function(n) { return n < 10 ? "0" + n : "" + n; };
        return h > 0 ? (pad(h) + ":" + pad(m) + ":" + pad(sec)) : (pad(m) + ":" + pad(sec));
    }
}
