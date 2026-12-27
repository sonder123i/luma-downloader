package app.link.mobile;

import app.link.mobile.MediaContainerRules.AudioOutputPlan;
import app.link.mobile.MediaContainerRules.Compatibility;
import app.link.mobile.MediaContainerRules.Container;
import app.link.mobile.MediaContainerRules.OutputMode;

public final class S11ContainerRulesChecks {

    private static int checks = 0;

    private S11ContainerRulesChecks() {
    }

    public static void main(String[] args) {
        checkContainerEnum();
        checkCodecAliases();
        checkMp4Rules();
        checkMkvRules();
        checkWebmRules();
        checkPureAudioContainers();
        checkTsRules();
        checkSubtitleMatrix();
        checkPlanAudioOutput();
        checkGlobalInvariants();
        System.out.println("PASS " + checks + " S11ContainerRulesChecks");
    }

    private static void checkContainerEnum() {
        checkEquals(Container.MP4.extension(), ".mp4", "MP4 扩展名");
        checkEquals(Container.MKV.extension(), ".mkv", "MKV 扩展名");
        checkEquals(Container.WEBM.extension(), ".webm", "WEBM 扩展名");
        checkEquals(Container.M4A.extension(), ".m4a", "M4A 扩展名");
        checkEquals(Container.MP3.extension(), ".mp3", "MP3 扩展名");
        checkEquals(Container.TS.extension(), ".ts", "TS 扩展名");
        for (Container container : Container.values()) {
            check(container.extension().startsWith("."), container + " 扩展名应以点开头");
            checkEquals(container.extension(), container.extension().toLowerCase(java.util.Locale.ROOT),
                    container + " 扩展名应为小写");
            check(container.displayName() != null && !container.displayName().trim().isEmpty(),
                    container + " 应有中文显示名");
        }
        check(Container.M4A.isAudioOnlyContainer(), "M4A 是纯音频容器");
        check(Container.MP3.isAudioOnlyContainer(), "MP3 是纯音频容器");
        check(!Container.MP4.isAudioOnlyContainer(), "MP4 不是纯音频容器");
        check(!Container.MKV.isAudioOnlyContainer(), "MKV 不是纯音频容器");
        check(!Container.WEBM.isAudioOnlyContainer(), "WEBM 不是纯音频容器");
        check(!Container.TS.isAudioOnlyContainer(), "TS 不是纯音频容器");
    }

    private static void checkCodecAliases() {
        checkEquals(MediaContainerRules.normalizeCodec("avc1"), "h264", "avc1 归一为 h264");
        checkEquals(MediaContainerRules.normalizeCodec("avc"), "h264", "avc 归一为 h264");
        checkEquals(MediaContainerRules.normalizeCodec("x264"), "h264", "x264 归一为 h264");
        checkEquals(MediaContainerRules.normalizeCodec(" AVC1 "), "h264", "别名 trim 并小写");
        checkEquals(MediaContainerRules.normalizeCodec("hev1"), "hevc", "hev1 归一为 hevc");
        checkEquals(MediaContainerRules.normalizeCodec("hvc1"), "hevc", "hvc1 归一为 hevc");
        checkEquals(MediaContainerRules.normalizeCodec("h265"), "hevc", "h265 归一为 hevc");
        checkEquals(MediaContainerRules.normalizeCodec("x265"), "hevc", "x265 归一为 hevc");
        checkEquals(MediaContainerRules.normalizeCodec("MP4A"), "aac", "mp4a 归一为 aac");
        checkEquals(MediaContainerRules.normalizeCodec("opus"), "opus", "opus 保持");
        checkEquals(MediaContainerRules.normalizeCodec(" OPUS "), "opus", "opus 大小写与空白归一");
        checkEquals(MediaContainerRules.normalizeCodec("mp3"), "mp3", "mp3 保持");
        checkEquals(MediaContainerRules.normalizeCodec("mp3float"), "mp3", "mp3float 归一为 mp3");
        checkEquals(MediaContainerRules.normalizeCodec("vp8"), "vp8", "vp8 保持");
        checkEquals(MediaContainerRules.normalizeCodec("vp9"), "vp9", "vp9 保持");
        checkEquals(MediaContainerRules.normalizeCodec("av1"), "av1", "av1 保持");
        checkEquals(MediaContainerRules.normalizeCodec("FLAC"), "flac", "未知编码小写原样返回");
        checkEquals(MediaContainerRules.normalizeCodec("  E-AC-3 "), "e-ac-3", "未知编码 trim 小写原样返回");
        expectIllegalArgument(() -> MediaContainerRules.normalizeCodec(null), "normalizeCodec(null)");
        expectIllegalArgument(() -> MediaContainerRules.normalizeCodec(""), "normalizeCodec 空串");
        expectIllegalArgument(() -> MediaContainerRules.normalizeCodec("   "), "normalizeCodec 空白");
    }

    private static void checkMp4Rules() {
        checkCompatible(MediaContainerRules.canRemux(Container.MP4, "h264", "aac", null),
                "MP4 h264+aac 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.MP4, "avc1", "mp4a", null),
                "MP4 avc1+mp4a 别名直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.MP4, "hevc", "aac", null),
                "MP4 hevc+aac 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.MP4, "av1", "aac", null),
                "MP4 av1+aac 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.MP4, "h264", "mp3", null),
                "MP4 h264+mp3 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.MP4, null, "aac", null),
                "MP4 允许纯音频 aac 轨");

        Compatibility vp8 = MediaContainerRules.canRemux(Container.MP4, "vp8", "aac", null);
        checkIncompatible(vp8, "MP4 拒绝 vp8 视频轨");
        check(vp8.requiresTranscode(), "MP4 拒绝 vp8 时 requiresTranscode 应提示需转码或换容器");

        Compatibility vp9 = MediaContainerRules.canRemux(Container.MP4, "vp9", "aac", null);
        checkIncompatible(vp9, "MP4 拒绝 vp9 视频轨");
        checkReasonContains(vp9, "VP9", "MP4 vp9 拒绝原因应指明 VP9");
        checkReasonContains(vp9, "MKV", "MP4 vp9 拒绝原因应建议改用 MKV/WebM");

        Compatibility opus = MediaContainerRules.canRemux(Container.MP4, "h264", "opus", null);
        checkIncompatible(opus, "MP4 拒绝 opus 音轨直封装");
        checkReasonContains(opus, "Opus", "MP4 opus 原因应提及 Opus");
        checkReasonContains(opus, "AAC", "MP4 opus 原因应建议转 AAC");
        checkReasonContains(opus, "MKV/WebM", "MP4 opus 原因应建议换 MKV/WebM");

        Compatibility vorbis = MediaContainerRules.canRemux(Container.MP4, "h264", "vorbis", null);
        checkIncompatible(vorbis, "MP4 拒绝 vorbis 音轨直封装");
        checkReasonContains(vorbis, "Vorbis", "MP4 vorbis 原因应提及 Vorbis");
        checkReasonContains(vorbis, "AAC", "MP4 vorbis 原因应建议转 AAC");

        Compatibility ac3 = MediaContainerRules.canRemux(Container.MP4, "h264", "ac3", null);
        checkIncompatible(ac3, "MP4 保守拒绝 ac3 音轨直封装");
        checkReasonContains(ac3, "AAC", "MP4 ac3 原因应建议转 AAC");

        Compatibility mpeg4 = MediaContainerRules.canRemux(Container.MP4, "mpeg4", "aac", null);
        checkIncompatible(mpeg4, "MP4 拒绝未知视频编码 mpeg4");

        // canRemux 只判音视频，字幕不干扰其结论（字幕另由 canEmbedSubtitle 判定）。
        checkCompatible(MediaContainerRules.canRemux(Container.MP4, "h264", "aac", "srt"),
                "canRemux 不因非空 subtitleFormat 参数改变音视频结论");
        expectIllegalArgument(
                () -> MediaContainerRules.canRemux(null, "h264", "aac", null),
                "canRemux 容器为 null");
        expectIllegalArgument(
                () -> MediaContainerRules.canRemux(Container.MP4, " ", "aac", null),
                "canRemux 视频编码为空白");
    }

    private static void checkMkvRules() {
        checkCompatible(MediaContainerRules.canRemux(Container.MKV, "h264", "opus", null),
                "MKV h264+opus 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.MKV, "h264", "ac3", null),
                "MKV h264+ac3 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.MKV, "hevc", "aac", null),
                "MKV hevc+aac 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.MKV, "av1", "flac", null),
                "MKV av1+flac 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.MKV, "vp8", "vorbis", null),
                "MKV vp8+vorbis 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.MKV, "vp9", "mp3", null),
                "MKV vp9+mp3 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.MKV, "h264", null, null),
                "MKV 允许无音轨");
        checkCompatible(MediaContainerRules.canRemux(Container.MKV, null, "opus", null),
                "MKV 允许纯音频 opus");
        checkIncompatible(MediaContainerRules.canRemux(Container.MKV, "mpeg2video", "aac", null),
                "MKV 拒绝列表外视频编码");
        checkIncompatible(MediaContainerRules.canRemux(Container.MKV, "h264", "pcm_s16le", null),
                "MKV 拒绝列表外音轨编码");

        check(MediaContainerRules.canEmbedSubtitle(Container.MKV, "srt"), "MKV 支持内嵌 srt");
        check(MediaContainerRules.canEmbedSubtitle(Container.MKV, "ass"), "MKV 支持内嵌 ass");
        check(MediaContainerRules.canEmbedSubtitle(Container.MKV, "SRT"), "MKV 字幕格式大小写归一");
        check(MediaContainerRules.canEmbedSubtitle(Container.MKV, "webvtt"), "MKV 支持内嵌 webvtt");
        check(!MediaContainerRules.canEmbedSubtitle(Container.MKV, "mov_text"),
                "MKV 规则不包含 mov_text");
    }

    private static void checkWebmRules() {
        checkCompatible(MediaContainerRules.canRemux(Container.WEBM, "vp9", "opus", null),
                "WEBM vp9+opus 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.WEBM, "vp8", "vorbis", null),
                "WEBM vp8+vorbis 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.WEBM, "av1", "opus", null),
                "WEBM av1+opus 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.WEBM, null, "opus", null),
                "WEBM 允许纯音频（WebM 音频合法）");

        Compatibility h264aac = MediaContainerRules.canRemux(Container.WEBM, "h264", "aac", null);
        checkIncompatible(h264aac, "WebM 拒绝 h264+aac");
        checkReasonContains(h264aac, "WebM", "WebM h264 原因应提及 WebM");
        checkReasonContains(h264aac, "H.264", "WebM h264 原因应提及 H.264");
        checkReasonContains(h264aac, "转码", "WebM h264 原因应提及转码");
        checkReasonContains(h264aac, "MKV/MP4", "WebM h264 原因应建议改用 MKV/MP4");

        Compatibility hevcOpus = MediaContainerRules.canRemux(Container.WEBM, "hevc", "opus", null);
        checkIncompatible(hevcOpus, "WebM 拒绝 hevc 视频轨");
        checkReasonContains(hevcOpus, "H.265", "WebM hevc 原因应提及 H.265");

        Compatibility vp9aac = MediaContainerRules.canRemux(Container.WEBM, "vp9", "aac", null);
        checkIncompatible(vp9aac, "WebM 拒绝 aac 音轨");
        checkReasonContains(vp9aac, "WebM", "WebM aac 原因应提及 WebM");
        checkReasonContains(vp9aac, "AAC", "WebM aac 原因应提及 AAC");
        checkReasonContains(vp9aac, "Opus", "WebM aac 原因应建议转 Opus/Vorbis");

        checkIncompatible(MediaContainerRules.canRemux(Container.WEBM, "vp8", "mp3", null),
                "WebM 拒绝 mp3 音轨");
        checkIncompatible(MediaContainerRules.canRemux(Container.WEBM, "h264", "opus", null),
                "WebM 拒绝 h264+opus（视频轨不合规）");
    }

    private static void checkPureAudioContainers() {
        checkCompatible(MediaContainerRules.canRemux(Container.M4A, null, "aac", null),
                "M4A 无视频轨+aac 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.M4A, null, "alac", null),
                "M4A 无视频轨+alac 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.M4A, null, "MP4A", null),
                "M4A mp4a 别名直封装");

        Compatibility m4aVideo = MediaContainerRules.canRemux(Container.M4A, "h264", "aac", null);
        checkIncompatible(m4aVideo, "M4A 拒绝含视频轨");
        checkEquals(m4aVideo.reason(), "目标为纯音频容器，不包含视频轨", "M4A 含视频轨原因");

        Compatibility m4aOpus = MediaContainerRules.canRemux(Container.M4A, null, "opus", null);
        checkIncompatible(m4aOpus, "M4A 拒绝 opus 音轨");
        checkReasonContains(m4aOpus, "Opus", "M4A opus 原因应提及 Opus");
        checkReasonContains(m4aOpus, "AAC", "M4A opus 原因应建议转 AAC");

        Compatibility m4aMp3 = MediaContainerRules.canRemux(Container.M4A, null, "mp3", null);
        checkIncompatible(m4aMp3, "M4A 保守拒绝 mp3 音轨");
        checkReasonContains(m4aMp3, "AAC", "M4A mp3 原因应建议转 AAC");

        checkCompatible(MediaContainerRules.canRemux(Container.MP3, null, "mp3", null),
                "MP3 无视频轨+mp3 直封装");

        Compatibility mp3Aac = MediaContainerRules.canRemux(Container.MP3, null, "aac", null);
        checkIncompatible(mp3Aac, "MP3 容器拒绝直接封装 AAC 音轨");
        checkEquals(mp3Aac.reason(),
                "AAC 原音轨不能直接改后缀当 MP3，需编码转换为 MP3",
                "MP3 拒绝 AAC 的关键原因");
        checkReasonContains(mp3Aac, "不能直接改后缀", "MP3 拒绝 AAC 原因强调不能改后缀");
        checkReasonContains(mp3Aac, "编码转换", "MP3 拒绝 AAC 原因强调需编码转换");
        check(mp3Aac.requiresTranscode(), "MP3 拒绝 AAC 时 transcodeRequired 应为 true");

        Compatibility mp3Video = MediaContainerRules.canRemux(Container.MP3, "h264", "mp3", null);
        checkIncompatible(mp3Video, "MP3 拒绝含视频轨");
        checkEquals(mp3Video.reason(), "目标为纯音频容器，不包含视频轨", "MP3 含视频轨原因");

        Compatibility mp3Opus = MediaContainerRules.canRemux(Container.MP3, null, "opus", null);
        checkIncompatible(mp3Opus, "MP3 拒绝 opus 音轨");
        checkReasonContains(mp3Opus, "MP3 编码器", "MP3 拒绝 opus 原因应提示调用 MP3 编码器");

        Compatibility mp3Vorbis = MediaContainerRules.canRemux(Container.MP3, null, "vorbis", null);
        checkIncompatible(mp3Vorbis, "MP3 拒绝 vorbis 音轨");
        checkReasonContains(mp3Vorbis, "转码", "MP3 拒绝 vorbis 原因应提示转码");
    }

    private static void checkTsRules() {
        checkCompatible(MediaContainerRules.canRemux(Container.TS, "h264", "aac", null),
                "TS h264+aac 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.TS, "hevc", "mp3", null),
                "TS hevc+mp3 直封装");
        checkCompatible(MediaContainerRules.canRemux(Container.TS, null, "aac", null),
                "TS 允许纯音频 aac");

        Compatibility tsOpus = MediaContainerRules.canRemux(Container.TS, "h264", "opus", null);
        checkIncompatible(tsOpus, "TS 拒绝 opus 音轨");
        checkReasonContains(tsOpus, "TS", "TS opus 原因应提及 TS");
        checkReasonContains(tsOpus, "Opus", "TS opus 原因应提及 Opus");
        checkReasonContains(tsOpus, "转码", "TS opus 原因应提及转码");

        Compatibility tsHevcOpus = MediaContainerRules.canRemux(Container.TS, "hevc", "opus", null);
        checkIncompatible(tsHevcOpus, "TS hevc+opus 拒绝");

        Compatibility tsAv1 = MediaContainerRules.canRemux(Container.TS, "av1", "aac", null);
        checkIncompatible(tsAv1, "TS 拒绝 av1 视频轨");
        checkReasonContains(tsAv1, "AV1", "TS av1 原因应提及 AV1");

        checkIncompatible(MediaContainerRules.canRemux(Container.TS, "vp9", "aac", null),
                "TS 拒绝 vp9 视频轨");
        checkIncompatible(MediaContainerRules.canRemux(Container.TS, "h264", "vorbis", null),
                "TS 拒绝 vorbis 音轨");
    }

    private static void checkSubtitleMatrix() {
        // MP4 内嵌字幕仅允许 mov_text，不能把 srt/ass 归一成 mov_text 绕过。
        check(!MediaContainerRules.canEmbedSubtitle(Container.MP4, "srt"), "MP4 拒绝直接内嵌 srt");
        check(!MediaContainerRules.canEmbedSubtitle(Container.MP4, "ass"), "MP4 拒绝直接内嵌 ass");
        check(!MediaContainerRules.canEmbedSubtitle(Container.MP4, "webvtt"), "MP4 拒绝直接内嵌 webvtt");
        check(MediaContainerRules.canEmbedSubtitle(Container.MP4, "mov_text"), "MP4 接受 mov_text");
        check(MediaContainerRules.canEmbedSubtitle(Container.MP4, "MOV_TEXT"), "MP4 mov_text 大小写归一");
        check(MediaContainerRules.canEmbedSubtitle(Container.MP4, " mov_text "), "MP4 mov_text 空白归一");
        checkEquals(MediaContainerRules.normalizeCodec("srt"), "srt", "srt 不被归一为 mov_text");

        check(!MediaContainerRules.canEmbedSubtitle(Container.WEBM, "srt"), "WebM 当前规则不支持内嵌 srt");
        check(!MediaContainerRules.canEmbedSubtitle(Container.WEBM, "webvtt"), "WebM 当前规则不支持内嵌 webvtt");
        check(!MediaContainerRules.canEmbedSubtitle(Container.TS, "srt"), "TS 当前规则不支持内嵌字幕");
        check(!MediaContainerRules.canEmbedSubtitle(Container.M4A, "srt"), "M4A 不支持内嵌字幕");
        check(!MediaContainerRules.canEmbedSubtitle(Container.MP3, "srt"), "MP3 不支持内嵌字幕");

        expectIllegalArgument(() -> MediaContainerRules.canEmbedSubtitle(null, "srt"),
                "canEmbedSubtitle 容器为 null");
        expectIllegalArgument(() -> MediaContainerRules.canEmbedSubtitle(Container.MKV, null),
                "canEmbedSubtitle 字幕格式为 null");
        expectIllegalArgument(() -> MediaContainerRules.canEmbedSubtitle(Container.MKV, "  "),
                "canEmbedSubtitle 字幕格式为空白");
    }

    private static void checkPlanAudioOutput() {
        AudioOutputPlan aacM4a = MediaContainerRules.planAudioOutput("aac", "m4a");
        checkEquals(aacM4a.targetExtension(), ".m4a", "aac->m4a 目标扩展名");
        check(aacM4a.mode() == OutputMode.DIRECT_REMUX, "aac->m4a 应 DIRECT_REMUX");
        check(!aacM4a.transcodeRequired(), "aac->m4a 不转码");
        checkEquals(aacM4a.reason(), "原 AAC 音轨直接封装 M4A，无转码损失", "aac->m4a 原因");

        AudioOutputPlan mp4aM4a = MediaContainerRules.planAudioOutput("MP4A", "M4A");
        check(mp4aM4a.mode() == OutputMode.DIRECT_REMUX, "mp4a 别名 aac->m4a 应 DIRECT_REMUX");
        check(!mp4aM4a.transcodeRequired(), "mp4a 别名 aac->m4a 不转码");
        checkEquals(mp4aM4a.reason(), "原 AAC 音轨直接封装 M4A，无转码损失", "mp4a 别名原因一致");

        AudioOutputPlan dotM4a = MediaContainerRules.planAudioOutput("aac", ".m4a");
        check(dotM4a.mode() == OutputMode.DIRECT_REMUX, "带点后缀 .m4a 应被接受");
        checkEquals(dotM4a.targetExtension(), ".m4a", "带点后缀 .m4a 输出规范");

        AudioOutputPlan opusM4a = MediaContainerRules.planAudioOutput("opus", "m4a");
        check(opusM4a.mode() == OutputMode.NEEDS_TRANSCODE, "opus->m4a 应 NEEDS_TRANSCODE");
        check(opusM4a.transcodeRequired(), "opus->m4a 需转码");
        checkEquals(opusM4a.targetExtension(), ".m4a", "opus->m4a 目标扩展名");
        checkReasonContains(opusM4a, "转码", "opus->m4a 原因须说明转码");
        checkReasonContains(opusM4a, "AAC", "opus->m4a 原因须说明转 AAC");
        checkReasonContains(opusM4a, "不能只改后缀", "opus->m4a 原因须强调不可只改后缀");

        AudioOutputPlan mp3M4a = MediaContainerRules.planAudioOutput("mp3", "m4a");
        check(mp3M4a.mode() == OutputMode.NEEDS_TRANSCODE, "mp3->m4a 应 NEEDS_TRANSCODE");
        check(mp3M4a.transcodeRequired(), "mp3->m4a 需转码");
        checkReasonContains(mp3M4a, "转码", "mp3->m4a 原因须说明转码");
        checkReasonContains(mp3M4a, "AAC", "mp3->m4a 原因须说明转 AAC");

        AudioOutputPlan mp3Mp3 = MediaContainerRules.planAudioOutput("mp3", "mp3");
        checkEquals(mp3Mp3.targetExtension(), ".mp3", "mp3->mp3 目标扩展名");
        check(mp3Mp3.mode() == OutputMode.DIRECT_REMUX, "mp3->mp3 应 DIRECT_REMUX");
        check(!mp3Mp3.transcodeRequired(), "mp3->mp3 不转码");
        checkReasonContains(mp3Mp3, "无转码损失", "mp3->mp3 原因说明无转码损失");

        AudioOutputPlan mp3floatMp3 = MediaContainerRules.planAudioOutput("mp3float", "mp3");
        check(mp3floatMp3.mode() == OutputMode.DIRECT_REMUX, "mp3float 别名 mp3->mp3 应 DIRECT_REMUX");
        check(!mp3floatMp3.transcodeRequired(), "mp3float 别名 mp3->mp3 不转码");

        AudioOutputPlan aacMp3 = MediaContainerRules.planAudioOutput("aac", "mp3");
        checkEquals(aacMp3.targetExtension(), ".mp3", "aac->mp3 目标扩展名");
        check(aacMp3.mode() == OutputMode.NEEDS_TRANSCODE, "aac->mp3 应 NEEDS_TRANSCODE");
        check(aacMp3.transcodeRequired(), "aac->mp3 需转码");
        checkReasonContains(aacMp3, "需调用 MP3 编码器实际转码，不能只重命名后缀",
                "aac->mp3 原因须明确调用 MP3 编码器实际转码");
        checkReasonContains(aacMp3, "转码", "aac->mp3 原因须含转码");

        AudioOutputPlan opusMp3 = MediaContainerRules.planAudioOutput("opus", "mp3");
        check(opusMp3.mode() == OutputMode.NEEDS_TRANSCODE, "opus->mp3 应 NEEDS_TRANSCODE");
        check(opusMp3.transcodeRequired(), "opus->mp3 需转码");
        checkReasonContains(opusMp3, "转码", "opus->mp3 原因须含转码");
        checkReasonContains(opusMp3, "不能只重命名后缀", "opus->mp3 原因禁止改后缀冒充");

        expectIllegalArgument(() -> MediaContainerRules.planAudioOutput("aac", "wav"),
                "planAudioOutput 非法后缀 wav");
        expectIllegalArgument(() -> MediaContainerRules.planAudioOutput("aac", "mp4"),
                "planAudioOutput 非法后缀 mp4");
        expectIllegalArgument(() -> MediaContainerRules.planAudioOutput("aac", ""),
                "planAudioOutput 空后缀");
        expectIllegalArgument(() -> MediaContainerRules.planAudioOutput("aac", "   "),
                "planAudioOutput 空白后缀");
        expectIllegalArgument(() -> MediaContainerRules.planAudioOutput("aac", null),
                "planAudioOutput 后缀为 null");
        expectIllegalArgument(() -> MediaContainerRules.planAudioOutput(null, "m4a"),
                "planAudioOutput 源编码为 null");
        expectIllegalArgument(() -> MediaContainerRules.planAudioOutput("  ", "mp3"),
                "planAudioOutput 源编码为空白");
    }

    private static void checkGlobalInvariants() {
        String[] videos = {null, "h264", "hevc", "av1", "vp8", "vp9", "mpeg4"};
        String[] audios = {null, "aac", "mp3", "opus", "vorbis", "ac3", "flac", "alac"};
        int compatibleCount = 0;
        for (Container container : Container.values()) {
            for (String video : videos) {
                for (String audio : audios) {
                    Compatibility c = MediaContainerRules.canRemux(container, video, audio, null);
                    check(c.reason() != null && !c.reason().trim().isEmpty(),
                            "组合 " + container + "/" + video + "/" + audio + " 应有可读原因");
                    if (c.compatible()) {
                        compatibleCount++;
                        check(!c.requiresTranscode(),
                                "组合 " + container + "/" + video + "/" + audio + " 兼容时不得要求转码");
                    } else {
                        check(c.requiresTranscode(),
                                "组合 " + container + "/" + video + "/" + audio + " 不兼容时应标记需转码/换容器");
                    }
                }
            }
        }
        check(compatibleCount > 0, "兼容矩阵应至少包含若干可行组合");
    }

    private static void checkEquals(String actual, String expected, String label) {
        check(expected.equals(actual), label + "（期望 " + expected + "，实际 " + actual + "）");
    }

    private static void checkCompatible(Compatibility c, String label) {
        check(c.compatible(), label + " 应兼容（实际原因：" + c.reason() + "）");
        check(!c.requiresTranscode(), label + " 兼容时 requiresTranscode 必须为 false");
    }

    private static void checkIncompatible(Compatibility c, String label) {
        check(!c.compatible(), label + " 应不兼容");
        check(c.reason() != null && !c.reason().trim().isEmpty(), label + " 应给出不兼容原因");
    }

    private static void checkReasonContains(Compatibility c, String part, String label) {
        check(c.reason() != null && c.reason().contains(part),
                label + "（原因应包含「" + part + "」，实际：" + c.reason() + "）");
    }

    private static void checkReasonContains(AudioOutputPlan p, String part, String label) {
        check(p.reason() != null && p.reason().contains(part),
                label + "（原因应包含「" + part + "」，实际：" + p.reason() + "）");
    }

    private static void expectIllegalArgument(Runnable action, String label) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            checks++;
            return;
        }
        throw new AssertionError("期望抛出 IllegalArgumentException: " + label);
    }

    private static void check(boolean condition, String label) {
        checks++;
        if (!condition) {
            throw new AssertionError("断言失败: " + label);
        }
    }
}
