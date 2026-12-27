package app.link.mobile;

import java.util.Locale;
import java.util.Objects;

/**
 * S11 / S08 容器与编码重封装兼容性矩阵（纯静态规则，不调用 MediaMuxer / FFmpeg）。
 *
 * <p>本类只描述“容器格式 + 编码”的理论兼容能力，用于决定原音轨/原视频轨能否无损直接重封装（remux）。
 * 它不代表某台 Android 设备上的 MediaMuxer / MediaCodec 一定支持：真机实际可封装与可编码能力
 * 取决于设备 API、芯片硬件编码器与系统解复用实现，接线方必须在真机验证后给出最终结论。
 */
public final class MediaContainerRules {

    private MediaContainerRules() {
    }

    /** 支持的目标容器；extension 为带点小写后缀，displayName 为中文显示名。 */
    public enum Container {
        MP4(".mp4", "MP4 视频"),
        MKV(".mkv", "Matroska 视频"),
        WEBM(".webm", "WebM 视频"),
        M4A(".m4a", "M4A 音频"),
        MP3(".mp3", "MP3 音频"),
        TS(".ts", "MPEG-TS 视频");

        private final String extension;
        private final String displayName;

        Container(String extension, String displayName) {
            this.extension = extension;
            this.displayName = displayName;
        }

        public String extension() {
            return extension;
        }

        public String displayName() {
            return displayName;
        }

        /** M4A 与 MP3 视为纯音频容器，不允许包含视频轨。 */
        public boolean isAudioOnlyContainer() {
            return this == M4A || this == MP3;
        }
    }

    /** 直接重封装兼容性结果；compatible=true 时 requiresTranscode 恒为 false。 */
    public record Compatibility(boolean compatible, boolean requiresTranscode, String reason) {
        public Compatibility {
            Objects.requireNonNull(reason, "reason");
            if (compatible && requiresTranscode) {
                throw new IllegalArgumentException("compatible=true 时 requiresTranscode 必须为 false");
            }
        }
    }

    /** 音频输出决策模式：原音轨直封装，或必须真实编码转码。 */
    public enum OutputMode {
        DIRECT_REMUX,
        NEEDS_TRANSCODE
    }

    /** 音频输出计划：目标后缀、模式、是否需要转码与可读原因。 */
    public record AudioOutputPlan(
            String targetExtension,
            OutputMode mode,
            boolean transcodeRequired,
            String reason) {
        public AudioOutputPlan {
            Objects.requireNonNull(targetExtension, "targetExtension");
            Objects.requireNonNull(mode, "mode");
            Objects.requireNonNull(reason, "reason");
            if (mode == OutputMode.DIRECT_REMUX && transcodeRequired) {
                throw new IllegalArgumentException("DIRECT_REMUX 不允许 transcodeRequired=true");
            }
            if (mode == OutputMode.NEEDS_TRANSCODE && !transcodeRequired) {
                throw new IllegalArgumentException("NEEDS_TRANSCODE 必须 transcodeRequired=true");
            }
        }
    }

    /**
     * 规范化编码名：trim + 小写，并把常见别名归一为统一名。
     * 未知编码小写原样返回；null/空白抛 IllegalArgumentException。
     */
    public static String normalizeCodec(String rawCodec) {
        if (rawCodec == null) {
            throw new IllegalArgumentException("编码名不能为空");
        }
        String value = rawCodec.trim().toLowerCase(Locale.ROOT);
        if (value.isEmpty()) {
            throw new IllegalArgumentException("编码名不能为空");
        }
        switch (value) {
            case "avc1":
            case "avc":
            case "x264":
                return "h264";
            case "hev1":
            case "hvc1":
            case "h265":
            case "x265":
                return "hevc";
            case "mp4a":
                return "aac";
            case "mp3float":
                return "mp3";
            default:
                // opus / mp3 / vp8 / vp9 / av1 以及其他未知编码均保持小写原名。
                return value;
        }
    }

    /**
     * 判断给定音视频轨组合能否直接重封装进目标容器（不转码）。
     *
     * <p>字幕不参与本方法判定：为避免把“字幕需转换”与“音视频需转码”混为一谈，
     * 字幕内嵌能力请单独调用 {@link #canEmbedSubtitle(Container, String)}。
     * subtitleFormatOrNull 仅为调用方传递完整意图保留，可为 null，且不影响音视频兼容性结果。
     */
    public static Compatibility canRemux(
            Container container,
            String videoCodecOrNull,
            String audioCodecOrNull,
            String subtitleFormatOrNull) {
        if (container == null) {
            throw new IllegalArgumentException("目标容器不能为空");
        }
        String video = videoCodecOrNull == null ? null : normalizeCodec(videoCodecOrNull);
        String audio = audioCodecOrNull == null ? null : normalizeCodec(audioCodecOrNull);

        if (container.isAudioOnlyContainer() && video != null) {
            return incompatible("目标为纯音频容器，不包含视频轨");
        }
        if (video != null) {
            String videoReason = checkVideoCodec(container, video);
            if (videoReason != null) {
                return incompatible(videoReason);
            }
        }
        if (audio != null) {
            String audioReason = checkAudioCodec(container, audio);
            if (audioReason != null) {
                return incompatible(audioReason);
            }
        }
        return new Compatibility(
                true,
                false,
                "目标容器 " + container.displayName() + " 支持该音视频编码组合，可直接重封装（不转码）");
    }

    /**
     * 判断目标容器能否内嵌指定字幕格式。
     *
     * <p>仅做 trim + 小写规范化，不把 srt/ass 归一为 mov_text，避免绕过
     * “MP4 内嵌字幕仅允许 mov_text”的边界。MKV 支持 srt/ass/webvtt；MP4 仅支持 mov_text；
     * 其他容器在当前规则下不支持内嵌字幕。
     */
    public static boolean canEmbedSubtitle(Container container, String subtitleFormat) {
        if (container == null) {
            throw new IllegalArgumentException("目标容器不能为空");
        }
        if (subtitleFormat == null) {
            throw new IllegalArgumentException("字幕格式不能为空");
        }
        String format = subtitleFormat.trim().toLowerCase(Locale.ROOT);
        if (format.isEmpty()) {
            throw new IllegalArgumentException("字幕格式不能为空");
        }
        switch (container) {
            case MKV:
                return format.equals("srt") || format.equals("ass") || format.equals("webvtt");
            case MP4:
                return format.equals("mov_text");
            case WEBM:
            case M4A:
            case MP3:
            case TS:
            default:
                return false;
        }
    }

    /**
     * “原音轨不无谓转码”决策入口：根据源音轨编码与期望输出后缀（m4a/mp3）给出直封装或转码计划。
     *
     * <p>期望输出后缀接受 "m4a"/"mp3"（也容忍带前导点的 ".m4a"/".mp3"、大小写与首尾空白），
     * 其他后缀抛 IllegalArgumentException。m4a 仅 aac 可直封装；mp3 仅 mp3 可直封装，
     * 非 mp3 必须调用真实 MP3 编码器转码，绝不改后缀冒充 MP3。
     */
    public static AudioOutputPlan planAudioOutput(String sourceAudioCodec, String targetExtLower) {
        String source = normalizeCodec(sourceAudioCodec);
        if (targetExtLower == null) {
            throw new IllegalArgumentException("目标音频输出后缀不能为空");
        }
        String target = targetExtLower.trim().toLowerCase(Locale.ROOT);
        if (target.startsWith(".")) {
            target = target.substring(1);
        }
        if (target.isEmpty()) {
            throw new IllegalArgumentException("目标音频输出后缀不能为空");
        }
        if (!target.equals("m4a") && !target.equals("mp3")) {
            throw new IllegalArgumentException("不支持的目标音频输出后缀，仅支持 m4a 或 mp3");
        }
        if (target.equals("m4a")) {
            if (source.equals("aac")) {
                return new AudioOutputPlan(
                        ".m4a",
                        OutputMode.DIRECT_REMUX,
                        false,
                        "原 AAC 音轨直接封装 M4A，无转码损失");
            }
            return new AudioOutputPlan(
                    ".m4a",
                    OutputMode.NEEDS_TRANSCODE,
                    true,
                    "源音轨 " + source + " 不是 AAC，不能只改后缀冒充 M4A，需调用 AAC 编码器实际转码为 M4A");
        }
        if (source.equals("mp3")) {
            return new AudioOutputPlan(
                    ".mp3",
                    OutputMode.DIRECT_REMUX,
                    false,
                    "原 MP3 音轨直接封装 MP3，无转码损失");
        }
        return new AudioOutputPlan(
                ".mp3",
                OutputMode.NEEDS_TRANSCODE,
                true,
                "源音轨 " + source + " 不是 MP3，需调用 MP3 编码器实际转码，不能只重命名后缀");
    }

    private static Compatibility incompatible(String reason) {
        return new Compatibility(false, true, reason);
    }

    private static String checkVideoCodec(Container container, String video) {
        switch (container) {
            case MP4:
                // 容器标准允许 AV1 in MP4；VP9 部分支持但为保兼容保守拒绝，VP8 不标准。
                // Android MediaMuxer 对 AV1/HEVC 的实际支持取决于设备 API，见类注释。
                switch (video) {
                    case "h264":
                    case "hevc":
                    case "av1":
                        return null;
                    case "vp8":
                        return "MP4 容器不标准支持 VP8 视频轨，需转码或改用 MKV/WebM";
                    case "vp9":
                        return "MP4 容器对 VP9 视频轨兼容性不保证，保守按不支持处理，需转码或改用 MKV/WebM";
                    default:
                        return "MP4 容器不支持视频编码 " + video + "，需转码或改用 MKV";
                }
            case MKV:
                switch (video) {
                    case "h264":
                    case "hevc":
                    case "av1":
                    case "vp8":
                    case "vp9":
                        return null;
                    default:
                        return "MKV 容器不支持视频编码 " + video + "，需转码";
                }
            case WEBM:
                switch (video) {
                    case "vp8":
                    case "vp9":
                    case "av1":
                        return null;
                    case "h264":
                    case "hevc":
                        return "WebM 容器不支持 H.264/H.265 视频轨，需转码或改用 MKV/MP4";
                    default:
                        return "WebM 容器仅支持 VP8/VP9/AV1 视频轨，不支持视频编码 " + video
                                + "，需转码或改用 MKV/MP4";
                }
            case TS:
                switch (video) {
                    case "h264":
                    case "hevc":
                        return null;
                    case "av1":
                        return "TS 容器不常规支持 AV1 视频轨，需转码或改用 MKV/MP4";
                    default:
                        return "TS 容器仅支持 H.264/H.265 视频轨，不支持视频编码 " + video
                                + "，需转码或改用 MKV/MP4";
                }
            case M4A:
            case MP3:
                return "目标为纯音频容器，不包含视频轨";
            default:
                return "未知目标容器";
        }
    }

    private static String checkAudioCodec(Container container, String audio) {
        switch (container) {
            case MP4:
                switch (audio) {
                    case "aac":
                    case "mp3":
                        return null;
                    case "opus":
                    case "vorbis":
                        return "MP4 容器对 Opus/Vorbis 音轨兼容性受限，需转 AAC 或换 MKV/WebM";
                    default:
                        return "MP4 容器不支持音轨编码 " + audio + "，需转 AAC 或换 MKV";
                }
            case M4A:
                switch (audio) {
                    case "aac":
                    case "alac":
                        return null;
                    case "opus":
                    case "vorbis":
                        return "M4A 容器对 Opus/Vorbis 音轨兼容性受限，需转 AAC 或换 MKV/WebM";
                    case "mp3":
                        return "M4A 容器不支持 MP3 音轨，需转 AAC 或改用 MP4/MP3";
                    default:
                        return "M4A 容器仅支持 AAC（可选 ALAC）音轨，不支持音轨编码 " + audio + "，需转 AAC";
                }
            case MP3:
                switch (audio) {
                    case "mp3":
                        return null;
                    case "aac":
                        return "AAC 原音轨不能直接改后缀当 MP3，需编码转换为 MP3";
                    default:
                        return "MP3 容器仅支持 MP3 音轨，不支持音轨编码 " + audio + "，需调用 MP3 编码器实际转码";
                }
            case MKV:
                switch (audio) {
                    case "aac":
                    case "mp3":
                    case "opus":
                    case "vorbis":
                    case "ac3":
                    case "flac":
                        return null;
                    default:
                        return "MKV 容器不支持音轨编码 " + audio + "，需转码";
                }
            case WEBM:
                switch (audio) {
                    case "opus":
                    case "vorbis":
                        return null;
                    case "aac":
                        return "WebM 容器不支持 AAC 音轨，需转码为 Opus/Vorbis 或改用 MKV/MP4";
                    default:
                        return "WebM 容器仅支持 Opus/Vorbis 音轨，不支持音轨编码 " + audio
                                + "，需转码或改用 MKV/MP4";
                }
            case TS:
                switch (audio) {
                    case "aac":
                    case "mp3":
                        return null;
                    case "opus":
                        return "TS 容器不支持 Opus 音轨，需转码或改用 MKV";
                    default:
                        return "TS 容器仅支持 AAC/MP3 音轨，不支持音轨编码 " + audio + "，需转码或改用 MKV";
                }
            default:
                return "未知目标容器";
        }
    }
}
