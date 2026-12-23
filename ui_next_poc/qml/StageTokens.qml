import QtQuick

QtObject {
    id: tokens

    property string themeTier: "night"
    property string renderTier: "full"
    property string graphicsApiName: "Direct3D11"
    property real windowWidth: 1200

    readonly property bool isDay: themeTier === "day"
    readonly property bool isContrast: themeTier === "contrast"
    readonly property bool isSafe: renderTier === "safe" || isContrast || graphicsApiName.toLowerCase().indexOf("software") !== -1
    readonly property bool isBalanced: !isSafe && renderTier === "balanced"
    readonly property bool isFull: !isSafe && renderTier === "full"

    // Surface Tokens (DESIGN_SYSTEM 2.1.1 aligned)
    readonly property color stageBg0: isContrast ? "#000000" : (isDay ? "#F3F6FC" : "#0B1020")
    readonly property color stageBg1: isContrast ? "#0A0A0A" : (isDay ? "#FFFFFF" : "#10172A")
    readonly property color stageBg2: isContrast ? "#141414" : (isDay ? "#E9EEF7" : "#161E34")

    readonly property color textPrimary: isContrast ? "#FFFFFF" : (isDay ? "#141926" : "#F5F7FA")
    readonly property color textSecondary: isContrast ? "#E2E8F0" : (isDay ? "#3E4A61" : "#C4CCDC")
    readonly property color textMuted: isContrast ? "#CBD5E1" : (isDay ? "#5E6B84" : "#8C98B2")

    readonly property color glassTint: isContrast ? "#FF0A0A0A" : (isDay ? "#D8FFFFFF" : "#14FFFFFF")
    readonly property color matteTop: isContrast ? "#FF0A0A0A" : (isDay ? "#F7FFFFFF" : "#F0141A2C")
    readonly property color matteBottom: isContrast ? "#FF0A0A0A" : (isDay ? "#F7EEF3FB" : "#F00D1320")
    readonly property color matteFlat: isContrast ? "#FF0A0A0A" : (isDay ? "#FAFFFFFF" : "#E0121826")
    readonly property color cardSurface: isContrast ? "#101010" : (isDay ? "#EBFFFFFF" : "#CC121826")
    readonly property color rimStart: isContrast ? "#FFFFFFFF" : (isDay ? "#FFFFFFFF" : "#52FFFFFF")
    readonly property color rimEnd: isContrast ? "#FF94A3B8" : (isDay ? "#FFD6DFEE" : "#14FFFFFF")
    readonly property color matteTopRim: isContrast ? "#FFFFFFFF" : (isDay ? "#FFFFFFFF" : "#47FFFFFF")
    readonly property color borderHairline: isContrast ? "#FFFFFFFF" : (isDay ? "#26141926" : "#24FFFFFF")

    readonly property color focusRing: isContrast ? "#FFD60A" : (isDay ? "#2563EB" : "#7CC4FF")
    readonly property color stateError: isContrast ? "#FF6B6B" : (isDay ? "#DC2626" : "#F87171")
    readonly property color stateVerified: isContrast ? "#4ADE80" : (isDay ? "#059669" : "#34D399")
    readonly property color stateWarning: isContrast ? "#FFD60A" : (isDay ? "#D97706" : "#FBBF24")

    // Typography (DESIGN_SYSTEM 2.2 aligned)
    readonly property string fontFamily: "Microsoft YaHei UI"
    readonly property int typePoster: windowWidth < 1080 ? 28 : 34
    readonly property int typeDisplay: 24
    readonly property int typeTitle: 17
    readonly property int typeBody: 14
    readonly property int typeMeta: 12
    readonly property int typeMicro: 11

    // Radii & Spacing (DESIGN_SYSTEM 2.3 aligned: Glass >= 2x Content)
    readonly property int radiusContent: 10
    readonly property int radiusControl: 8
    readonly property int radiusPill: 18
    readonly property int radiusGlass: 22
    readonly property int stageGutter: windowWidth >= 1280 ? 24 : (windowWidth >= 1080 ? 20 : 16)

    // Motion constants (Qt 6.12 tested bounds)
    readonly property int animMsFast: isSafe ? 1 : 120
    readonly property int animMsEnter: isSafe ? 1 : 200
    readonly property int animMsAccent: isSafe ? 1 : (isBalanced ? 360 : 600)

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
            return focusRing;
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
