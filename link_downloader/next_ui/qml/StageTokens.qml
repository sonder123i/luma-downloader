import QtQuick

QtObject {
    id: tokens

    property string themeTier: "night"
    property bool oledPureBlack: false
    property int fontScale: 100
    property string uiFontFamily: "Microsoft YaHei UI"
    property string renderTier: "full"
    property string graphicsApiName: "Direct3D11"
    property real windowWidth: 1200

    readonly property bool isDay: themeTier === "day"
    readonly property bool isContrast: themeTier === "contrast"
    readonly property bool isSafe: renderTier === "safe" || isContrast || graphicsApiName.toLowerCase().indexOf("software") !== -1
    readonly property bool isBalanced: !isSafe && renderTier === "balanced"
    readonly property bool isFull: !isSafe && renderTier === "full"

    // Media and task colors never tint the workspace.
    // Restrained elevated obsidian neutrals in dark mode; crisp cool-neutral light mode.
    readonly property color stageBg0: isContrast ? "#000000" : (isDay ? "#F6F7FA" : (oledPureBlack ? "#000000" : "#0E1117"))
    readonly property color stageBg1: isContrast ? "#0A0A0A" : (isDay ? "#FFFFFF" : "#141820")
    readonly property color stageBg2: isContrast ? "#141414" : (isDay ? "#EEF1F6" : "#1A1F29")
    readonly property color textPrimary: isContrast ? "#FFFFFF" : (isDay ? "#111827" : "#F3F5F8")
    readonly property color textSecondary: isContrast ? "#EEEEEE" : (isDay ? "#475569" : "#B6C0CF")
    readonly property color textMuted: isContrast ? "#DDDDDD" : (isDay ? "#64748B" : "#7E8B9E")

    readonly property color glassTint: isContrast ? "#FF0A0A0A" : (isDay ? "#D8FFFFFF" : "#14FFFFFF")
    readonly property color matteTop: isContrast ? "#0A0A0A" : (isDay ? "#FFFFFF" : "#1C212C")
    readonly property color matteBottom: isContrast ? "#0A0A0A" : (isDay ? "#F8FAFC" : "#151922")
    readonly property color matteFlat: isContrast ? "#0A0A0A" : (isDay ? "#FFFFFF" : "#181C25")
    readonly property color cardSurface: isContrast ? "#101010" : (isDay ? "#FFFFFF" : "#191E28")
    readonly property color rimStart: isContrast || isDay ? "#FFFFFF" : "#42FFFFFF"
    readonly property color rimEnd: isContrast ? "#FFFFFF" : (isDay ? "#E2E8F0" : "#12FFFFFF")
    readonly property color matteTopRim: isContrast || isDay ? "#FFFFFF" : "#1EFFFFFF"
    readonly property color borderHairline: isContrast ? "#FFFFFF" : (isDay ? "#140F172A" : "#17FFFFFF")

    // One calm royal-blue brand accent with crisp white foreground in both day and night modes.
    readonly property color focusRing: isContrast ? "#FFD60A" : (isDay ? "#2563EB" : "#3B78E7")
    readonly property color progress: isContrast ? focusRing : (isDay ? "#2563EB" : "#3B78E7")
    readonly property color stateError: isContrast ? "#FF6B6B" : (isDay ? "#C43232" : "#EE6A6A")
    readonly property color stateVerified: isContrast ? "#4ADE80" : (isDay ? "#10825A" : "#34C38F")
    readonly property color stateWarning: isContrast ? "#FFD60A" : (isDay ? "#A16207" : "#E5A93C")
    readonly property color action: focusRing
    readonly property color actionText: isContrast ? "#000000" : "#FFFFFF"
    readonly property color selection: isContrast ? stageBg0 : (isDay ? "#EBF2FF" : "#1B2A44")
    readonly property color hoverFill: isDay ? "#0D0F172A" : "#14FFFFFF"
    readonly property color softFill: isDay ? "#EEF1F6" : "#212733"
    readonly property color field: isContrast ? "#000000" : (isDay ? "#F1F4F9" : "#141821")
    readonly property color controlFace: isDay ? "#FFFFFF" : "#12161E"
    readonly property color scrim: isDay ? "#400F172A" : "#9907090D"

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
