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

    // Media and task colors never tint the workspace.
    readonly property color stageBg0: isDay ? "#FFFFFF" : "#000000"
    readonly property color stageBg1: isContrast ? "#0A0A0A" : (isDay ? "#FFFFFF" : "#141414")
    readonly property color stageBg2: isContrast ? "#141414" : (isDay ? "#F5F7FB" : "#20232D")
    readonly property color textPrimary: isContrast ? "#FFFFFF" : (isDay ? "#141414" : "#FAFAFA")
    readonly property color textSecondary: isContrast ? "#EEEEEE" : (isDay ? "#414141" : "#D4D4D4")
    readonly property color textMuted: isContrast ? "#DDDDDD" : (isDay ? "#656565" : "#A5A5A5")

    readonly property color glassTint: isContrast ? "#FF0A0A0A" : (isDay ? "#D8FFFFFF" : "#14FFFFFF")
    readonly property color matteTop: isContrast ? "#0A0A0A" : (isDay ? "#FFFFFF" : "#202020")
    readonly property color matteBottom: isContrast ? "#0A0A0A" : (isDay ? "#FAFAFA" : "#161616")
    readonly property color matteFlat: isContrast ? "#0A0A0A" : (isDay ? "#FFFFFF" : "#181818")
    readonly property color cardSurface: isContrast ? "#101010" : (isDay ? "#FFFFFF" : "#161616")
    readonly property color rimStart: isContrast || isDay ? "#FFFFFF" : "#52FFFFFF"
    readonly property color rimEnd: isContrast ? "#FFFFFF" : (isDay ? "#DEDEDE" : "#14FFFFFF")
    readonly property color matteTopRim: isContrast || isDay ? "#FFFFFF" : "#25FFFFFF"
    readonly property color borderHairline: isContrast ? "#FFFFFF" : (isDay ? "#E2E2E2" : "#333333")

    readonly property color focusRing: isContrast ? "#FFD60A" : (isDay ? "#2563EB" : "#5B8CFF")
    readonly property color progress: isContrast ? focusRing : (isDay ? "#2563EB" : "#5B8CFF")
    readonly property color stateError: isContrast ? "#FF6B6B" : (isDay ? "#BC2433" : "#FF8787")
    readonly property color stateVerified: isContrast ? "#4ADE80" : (isDay ? "#09754B" : "#59DAA2")
    readonly property color stateWarning: isContrast ? "#FFD60A" : (isDay ? "#935500" : "#FBBF24")
    readonly property color action: focusRing
    readonly property color actionText: stageBg0
    readonly property color selection: isContrast ? stageBg0 : (isDay ? "#E8ECFF" : "#292F50")
    readonly property color hoverFill: isDay ? "#10000000" : "#1FFFFFFF"
    readonly property color softFill: isDay ? "#F2F4F9" : "#252833"
    readonly property color field: isContrast ? "#000000" : (isDay ? "#F0F3FA" : "#1B1E28")
    readonly property color controlFace: isDay ? "#FFFFFF" : "#080808"
    readonly property color scrim: isDay ? "#52000000" : "#A1000000"

    // Typography (DESIGN_SYSTEM 2.2 aligned)
    readonly property string fontFamily: "Microsoft YaHei UI"
    readonly property int typePoster: windowWidth < 1080 ? 28 : 34
    readonly property int typeDisplay: 24
    readonly property int typeTitle: 18
    readonly property int typeBody: 14
    readonly property int typeMeta: 13
    readonly property int typeMicro: 12

    // Radii & Spacing (DESIGN_SYSTEM 2.3 aligned: Glass >= 2x Content)
    readonly property int radiusContent: 10
    readonly property int radiusControl: 8
    readonly property int radiusPill: 18
    readonly property int radiusGlass: 16
    readonly property int stageGutter: windowWidth >= 1280 ? 24 : (windowWidth >= 1080 ? 20 : 16)

    // Motion constants (Qt 6.12 tested bounds)
    readonly property int animMsFast: isSafe ? 1 : 120
    readonly property int animMsEnter: isSafe ? 1 : 175
    readonly property int animMsAccent: isSafe ? 1 : (isBalanced ? 360 : 600)

    // Restrained translucent nav slot. One blue brand accent only.
    readonly property color navSlotFill: isContrast ? stageBg0 : (isDay ? "#A6FFFFFF" : "#12FFFFFF")
    readonly property color navSlotRim: isContrast ? borderHairline : (isDay ? "#332563EB" : "#2A3A5A")

    // R15 iOS-26-inspired liquid-glass floating chrome. One restrained blue accent.
    readonly property color accentBlue: isContrast ? focusRing : (isDay ? "#2563EB" : "#5B8CFF")
    readonly property color grooveFill: isContrast ? stageBg0 : (isDay ? "#EEF1F6" : "#1A1F29")
    readonly property color grooveRim: isContrast ? borderHairline : (isDay ? "#140F172A" : "#1AFFFFFF")
    readonly property color floatFillTop: isContrast ? "#0A0A0A" : (isDay ? "#EDFFFFFF" : "#EE262A33")
    readonly property color floatFillBottom: isContrast ? "#0A0A0A" : (isDay ? "#DBFFFFFF" : "#E01C2028")
    readonly property color floatRim: isContrast ? borderHairline : (isDay ? "#140F172A" : "#1AFFFFFF")
    readonly property color floatSheen: isContrast ? "#FFFFFF" : (isDay ? "#D9FFFFFF" : "#1FFFFFFF")
    readonly property color floatShadow: isContrast ? "#00000000" : (isDay ? "#120F172A" : "#45000000")
    // Selected navigation pill: slightly brighter neutral fill plus a clear 1px
    // white top lip so the dark-theme pill edge reads against the slate groove.
    readonly property color navFloatTop: isContrast ? "#0A0A0A" : (isDay ? "#F2FFFFFF" : "#F22C313D")
    readonly property color navFloatBottom: isContrast ? "#0A0A0A" : (isDay ? "#E0FFFFFF" : "#EB20242D")
    readonly property color navFloatRim: isContrast ? borderHairline : (isDay ? "#1F0F172A" : "#33FFFFFF")
    readonly property color navFloatSheen: isContrast ? "#FFFFFF" : (isDay ? "#F2FFFFFF" : "#47FFFFFF")
    readonly property color cardTopRim: isContrast ? "#FFFFFF" : (isDay ? "#E6FFFFFF" : "#14FFFFFF")
    readonly property color cardBorder: isContrast ? borderHairline : (isDay ? "#140F172A" : "#1AFFFFFF")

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
