package app.link.mobile;

import app.link.mobile.BiliTrackPlan.*;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Offline JVM checks for S06 per-episode tracks, quality confirmation and auth boundaries. */
final class S06TrackChecks {
    private static int passed = 0;

    private static void check(boolean ok, String msg) {
        if (!ok) throw new AssertionError(msg);
        passed++;
    }

    private static void expectIllegalArgument(Runnable action, String msg) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            passed++;
            return;
        }
        throw new AssertionError(msg + "：未抛出 IllegalArgumentException");
    }

    private static Spec spec(String qualityId, String codec, int fps, String audioId,
                             boolean hasAudioTrack, Long estimatedBytes) {
        return new Spec(qualityId, codec, fps, audioId, hasAudioTrack, estimatedBytes);
    }

    private static TrackOption free(Spec spec) {
        return TrackOption.free(spec);
    }

    private static void loadAll(BiliTrackPlan.Session session, EpisodeAvailability... episodes) {
        for (EpisodeAvailability episode : episodes) {
            long token = session.beginLoad();
            check(session.completeLoad(token, episode), "加载分集 " + episode.episodeKey());
        }
    }

    public static void main(String[] args) {
        final String e1 = "BV1S06TEST:1001";
        final String e2 = "BV1S06TEST:1002";
        final String e3 = "BV1S06TEST:1003";

        final Spec s1080 = spec("80", "h264", 30, "30280", true, 100_000_000L);
        final Spec s720h264 = spec("64", "h264", 30, "30280", true, 50_000_000L);
        final Spec s1080hevc = spec("80", "hevc", 30, "30280", true, null);
        final Spec s720hevc = spec("64", "hevc", 30, "30232", true, 40_000_000L);
        final Spec s1080vip = spec("80", "h264", 30, "30280", true, 110_000_000L);
        final Spec s480h264 = spec("32", "h264", 30, "30232", true, 20_000_000L);
        final Spec s360h264 = spec("16", "h264", 30, "30232", true, 10_000_000L);

        final EpisodeAvailability a1 = new EpisodeAvailability(e1, "第 1 集 开场",
                List.of(free(s1080), free(s720h264)), true, false);
        final EpisodeAvailability a2 = new EpisodeAvailability(e2, "第 2 集 转折",
                List.of(free(s1080hevc), free(s720hevc)), true, false);
        final EpisodeAvailability a3 = new EpisodeAvailability(e3, "第 3 集 终局",
                List.of(TrackOption.vipOnly(s1080vip), free(s480h264)), true, false);

        // 1. Spec value semantics: unknown size is always 待定 and never 0 B / 0 MB.
        Spec silent = new Spec("80", "h264", 0, "none", false, 0L);
        check("待定".equals(silent.displaySize()), "0 大小不得作为已知显示");
        check("未知帧率".equals(silent.fpsLabel()), "未知帧率文案");
        check(silent.audioLabel().contains("无音轨") && silent.audioLabel().contains("仅视频"),
                "明确无声/仅视频音轨文案");
        Spec unknownAudio = new Spec("80", "h264", 30, "", false, null);
        check("待定".equals(unknownAudio.displaySize()), "null 大小显示待定");
        check(unknownAudio.audioLabel().contains("未提供音轨信息"), "未提供音轨信息文案");
        Spec withAudio = new Spec("80", "h264", 30, "30280", true, 1024L);
        check(withAudio.audioLabel().contains("30280"), "有音轨显示编号");
        check(withAudio.displaySize().contains("KB") && !withAudio.displaySize().startsWith("0"),
                "已知大小显示可读值");
        check(!s1080hevc.equals(new Spec("80", "hevc", 30, "30232", true, null)),
                "音轨不同则 Spec 不相等");

        // 2. Tier classification: visibility, permission and device are separate.
        check(BiliTrackPlan.classifyTier("80", "h264", 1920, 1080, false, false, true)
                == BiliTrackPlan.QualityTier.VISIBLE_ONLY, "未登录 1080P 仅可见");
        check(BiliTrackPlan.classifyTier("80", "h264", 1920, 1080, true, false, true)
                == BiliTrackPlan.QualityTier.DOWNLOADABLE, "已登录 1080P 可下载");
        check(BiliTrackPlan.classifyTier("80", "av1", 1920, 1080, true, false, false)
                == BiliTrackPlan.QualityTier.DEVICE_INCOMPATIBLE, "设备不支持 AV1");
        check(BiliTrackPlan.classifyTier("112", "h264", 1920, 1080, true, false, true)
                == BiliTrackPlan.QualityTier.VISIBLE_ONLY, "非会员 1080P+ 不可下");
        check(BiliTrackPlan.classifyTier("32", "h264", 854, 480, false, false, true)
                == BiliTrackPlan.QualityTier.DOWNLOADABLE, "未登录 480P 公开可下载");
        check(TrackOption.deviceUnsupported(s1080).tier(true, false)
                == BiliTrackPlan.QualityTier.DEVICE_INCOMPATIBLE, "显式设备不支持");
        check(TrackOption.loginOnly(s1080).tier(false, false)
                == BiliTrackPlan.QualityTier.VISIBLE_ONLY, "显式登录锁定");
        check(TrackOption.loginOnly(s1080).tier(true, false)
                == BiliTrackPlan.QualityTier.DOWNLOADABLE, "登录后解锁");

        // 3. Unified 1080P h264 over three heterogeneous episodes.
        BiliTrackPlan.MismatchReport report = BiliTrackPlan.applyUnifiedQuality(
                List.of(a1, a2, a3), "80", "h264");
        BiliTrackPlan.Plan p0 = report.plan();
        check(report.needsExplicitResolution(), "存在未处理不匹配时需要明确处置");
        check(report.mismatches().size() == 2, "应列出 2 项不匹配，实际 "
                + report.mismatches().size());
        check(p0.mismatches().size() == 2 && p0.needsExplicitResolution(), "计划保留未处理项");
        check(!p0.canSubmit(), "未处置前禁止提交");
        check(p0.submittableChoices().size() == 1
                && p0.submittableChoices().get(0).episodeKey().equals(e1), "只可提交已明确匹配的继承项");
        check(p0.choice(e1).confirmed() && p0.choice(e1).spec().equals(s1080)
                && p0.choice(e1).source() == BiliTrackPlan.Source.INHERITED_UNIFIED,
                "第 1 集继承统一档 1080P h264");
        check(!p0.choice(e2).confirmed() && !p0.choice(e3).confirmed(), "不匹配集未确认");

        BiliTrackPlan.Mismatch m2 = report.mismatches().get(0);
        check(m2.episodeKey().equals(e2), "第一项不匹配为第 2 集");
        check(m2.reason().contains("编码") && m2.reason().contains("h264")
                && m2.reason().contains("hevc"), "第 2 集原因说明编码不一致：" + m2.reason());
        check(m2.candidates().contains(s1080hevc) && m2.candidates().contains(s720hevc),
                "第 2 集列出可用候选");
        check(m2.closest() != null && m2.closest().equals(s1080hevc), "第 2 集最接近规格");
        BiliTrackPlan.Mismatch m3 = report.mismatches().get(1);
        check(m3.episodeKey().equals(e3), "第二项不匹配为第 3 集");
        check(m3.reason().contains("会员"), "第 3 集原因说明会员锁定：" + m3.reason());
        check(m3.candidates().contains(s480h264) && !m3.candidates().contains(s1080vip),
                "锁定 VIP 档不得作为可下载候选");
        check(m3.closest() != null && m3.closest().equals(s480h264), "第 3 集最接近可用规格");

        check(p0.tierCounts().visible() == 6, "可见档位计数");
        check(p0.tierCounts().downloadable() == 5, "实际可下载计数（排除 VIP 锁定）");
        check(p0.tierCounts().deviceProcessable() == 6, "设备可处理计数");
        check(p0.episodeTierCounts(e3).downloadable() == 1
                && p0.episodeTierCounts(e3).visible() == 2, "每集档位分层计数");

        List<String> p0Lines = p0.previewLines();
        check(p0Lines.size() == 3, "逐集预览 3 行");
        for (String line : p0Lines) {
            check(line.contains(" | "), "预览行含分隔符");
            check(!line.contains("0 B") && !line.contains("0 MB"), "预览不得出现 0 大小");
        }
        check(p0Lines.get(0).contains(e1) && p0Lines.get(0).contains("80")
                && p0Lines.get(0).contains("h264") && p0Lines.get(0).contains("30 fps")
                && p0Lines.get(0).contains("30280"), "第 1 集预览字段");
        check(p0Lines.get(1).contains("待确认") && p0Lines.get(1).contains("待定"),
                "未确认行显示待确认且未知大小为待定");

        // 4. Explicit override accepts only real downloadable candidates.
        BiliTrackPlan.Plan p1 = BiliTrackPlan.resolveByOverride(p0, e2, s1080hevc, a2);
        check(!p1.token().equals(p0.token()), "改选后签发新 token");
        check(p1.acceptsToken(p1.token()) && !p1.acceptsToken(p0.token()), "旧 token 对新计划失效");
        BiliTrackPlan.EpisodeChoice c2 = p1.choice(e2);
        check(c2.confirmed() && c2.spec().equals(s1080hevc)
                && c2.source() == BiliTrackPlan.Source.EXPLICIT_PER_EPISODE, "第 2 集显式改选");
        check(p1.mismatches().size() == 1 && p1.mismatches().get(0).episodeKey().equals(e3),
                "改选后只剩第 3 集不匹配");
        check(!p1.canSubmit(), "仍有一项未处理时禁止提交");
        check(p1.submittableChoices().size() == 2, "已确认继承项与显式项均可提交");
        check(p0.mismatches().size() == 2 && !p0.choice(e2).confirmed()
                && p0.choice(e2).source() == BiliTrackPlan.Source.INHERITED_UNIFIED,
                "旧计划不可变");

        final Spec unavailableH264 = spec("80", "h264", 30, "30280", true, 120_000_000L);
        expectIllegalArgument(() -> BiliTrackPlan.resolveByOverride(p1, e2, unavailableH264, a2),
                "不在可用列表的规格必须拒绝");
        expectIllegalArgument(() -> BiliTrackPlan.resolveByOverride(p1, e3, s1080vip, a3),
                "VIP 锁定不可下载档必须拒绝");

        final Spec av1Spec = spec("80", "av1", 60, "30280", true, 200_000_000L);
        final String devKey = "BV1S06DEV:1";
        final EpisodeAvailability devAvailability = new EpisodeAvailability(devKey, "设备边界",
                List.of(TrackOption.deviceUnsupported(av1Spec)), true, true);
        BiliTrackPlan.MismatchReport devReport = BiliTrackPlan.applyUnifiedQuality(
                List.of(devAvailability), "80", "av1");
        check(devReport.mismatches().size() == 1
                && devReport.mismatches().get(0).reason().contains("设备"), "设备不支持产生不匹配");
        expectIllegalArgument(() -> BiliTrackPlan.resolveByOverride(
                devReport.plan(), devKey, av1Spec, devAvailability), "设备不支持档必须拒绝改选");

        // 5. Explicit skip removes mismatch and excluded episode from submission.
        BiliTrackPlan.Plan p2 = BiliTrackPlan.resolveBySkip(p1, e3);
        check(!p2.token().equals(p1.token()), "跳过签发新 token");
        check(p2.choice(e3).source() == BiliTrackPlan.Source.SKIPPED
                && !p2.choice(e3).confirmed(), "第 3 集标记跳过且不确认");
        check(p2.mismatches().isEmpty() && !p2.needsExplicitResolution(), "跳过清空未处理项");
        check(p2.canSubmit(), "逐集改选并跳过某项后可提交");
        check(p2.submittableChoices().size() == 2
                && p2.submittableChoices().get(0).episodeKey().equals(e1)
                && p2.submittableChoices().get(1).episodeKey().equals(e2), "跳过集不进入待下载集合");
        for (BiliTrackPlan.EpisodeChoice choice : p2.submittableChoices())
            check(!choice.episodeKey().equals(e3), "SKIPPED 未混入提交集合");
        check(!p1.canSubmit(), "旧计划仍未完成");

        List<String> p2Lines = p2.previewLines();
        check(p2Lines.get(1).contains("hevc") && p2Lines.get(1).contains("待定")
                && !p2Lines.get(1).contains("待确认"), "改选未知大小显示待定");
        check(p2Lines.get(2).contains("已跳过") && p2Lines.get(2).contains("待定"),
                "跳过行明确标注且未知大小待定");
        for (String line : p2Lines)
            check(!line.contains("0 B") && !line.contains("0 MB"), "预览不得出现 0 大小");

        // 6. Actual downloaded specs must match the confirmed plan exactly.
        Map<String, Spec> actual = new LinkedHashMap<>();
        actual.put(e1, s1080);
        actual.put(e2, s1080hevc);
        check(p2.assertDownloadMatches(actual).isEmpty(), "完全一致返回空差异");

        Map<String, Spec> codecChanged = new LinkedHashMap<>(actual);
        codecChanged.put(e2, spec("80", "av1", 30, "30280", true, null));
        List<BiliTrackPlan.DownloadDiff> codecDiffs = p2.assertDownloadMatches(codecChanged);
        check(codecDiffs.size() == 1 && codecDiffs.get(0).episodeKey().equals(e2)
                && codecDiffs.get(0).reason().contains("编码"), "换编码被检出");

        Map<String, Spec> audioChanged = new LinkedHashMap<>(actual);
        audioChanged.put(e2, spec("80", "hevc", 30, "30232", true, null));
        List<BiliTrackPlan.DownloadDiff> audioDiffs = p2.assertDownloadMatches(audioChanged);
        check(audioDiffs.size() == 1 && audioDiffs.get(0).episodeKey().equals(e2)
                && audioDiffs.get(0).reason().contains("音轨"), "换音轨被检出");

        Map<String, Spec> firstAudioChanged = new LinkedHashMap<>(actual);
        firstAudioChanged.put(e1, spec("80", "h264", 30, "30232", true, 100_000_000L));
        List<BiliTrackPlan.DownloadDiff> firstAudioDiffs = p2.assertDownloadMatches(firstAudioChanged);
        check(firstAudioDiffs.size() == 1 && firstAudioDiffs.get(0).episodeKey().equals(e1)
                && firstAudioDiffs.get(0).reason().contains("音轨"), "任意分集换音轨均检出");

        Map<String, Spec> missing = new LinkedHashMap<>();
        missing.put(e2, s1080hevc);
        List<BiliTrackPlan.DownloadDiff> missingDiffs = p2.assertDownloadMatches(missing);
        check(missingDiffs.size() == 1 && missingDiffs.get(0).episodeKey().equals(e1)
                && missingDiffs.get(0).reason().contains("缺少"), "缺少实际下载轨道被检出");

        Map<String, Spec> extra = new LinkedHashMap<>(actual);
        extra.put(e3, s480h264);
        List<BiliTrackPlan.DownloadDiff> extraDiffs = p2.assertDownloadMatches(extra);
        check(extraDiffs.size() == 1 && extraDiffs.get(0).episodeKey().equals(e3)
                && extraDiffs.get(0).reason().contains("跳过"), "已跳过集不应出现实际下载轨道");

        check(!p1.assertDownloadMatches(actual).isEmpty(), "未完成确认的计划不得通过下载核对");

        // 7. S06-2: first-read failure retry rejects stale generation callbacks.
        BiliTrackPlan.Session staleSession = new BiliTrackPlan.Session("tag-A");
        long firstGeneration = staleSession.beginLoad();
        staleSession.loadFailed(e1);
        long retryGeneration = staleSession.beginLoad();
        check(retryGeneration > firstGeneration, "重试使用新 generation");
        check(!staleSession.completeLoad(firstGeneration, a1), "旧 generation 回调被拒绝");
        check(staleSession.availability(e1) == null, "迟到结果不覆盖新状态");
        check(staleSession.completeLoad(retryGeneration, a1), "新 generation 回调接受");
        EpisodeAvailability staleResult = new EpisodeAvailability(e1, "旧结果",
                List.of(free(s360h264)), true, false);
        check(!staleSession.completeLoad(firstGeneration, staleResult), "迟到旧回调仍被拒绝");
        check(staleSession.availability(e1).equals(a1), "缓存保持新结果");

        // 8. S06-2: select episode preserves per-episode plan; confirm ticket is single-use.
        BiliTrackPlan.Session flow = new BiliTrackPlan.Session("tag-A");
        loadAll(flow, a1, a2, a3);
        BiliTrackPlan.MismatchReport flowReport = flow.applyUnifiedQuality("80", "h264");
        check(flowReport.mismatches().size() == 2 && !flow.canSubmit()
                && !flow.confirmationValid(), "会话统一档初始状态正确");
        check(!flow.consumeConfirm(flow.confirmTicket()), "未处理不匹配时票据不可消费");
        flow.resolveByOverride(e2, s1080hevc, a2);
        flow.resolveBySkip(e3);
        check(flow.canSubmit() && flow.confirmationValid(), "逐集处置后会话可提交");
        String planTokenBeforeSelect = flow.plan().token();
        flow.selectEpisode(e2);
        check(flow.focusedEpisodeKey().equals(e2), "切集更新焦点");
        check(flow.plan().token().equals(planTokenBeforeSelect)
                && flow.plan().choice(e2).source() == BiliTrackPlan.Source.EXPLICIT_PER_EPISODE
                && flow.plan().choice(e3).source() == BiliTrackPlan.Source.SKIPPED,
                "切集保留已保存逐集计划");
        check(flow.canSubmit(), "切集后可提交状态不变");
        String ticket = flow.confirmTicket();
        check(ticket != null && ticket.equals(flow.qualityContextToken()), "票据即当前 token");
        check(flow.consumeConfirm(ticket), "首次消费成功");
        check(!flow.consumeConfirm(ticket), "同票据第二次消费失败（防双击）");
        check(!flow.consumeConfirm(flow.confirmTicket()), "重新读取票据仍不可重复消费");

        // 9. S06-2: audio -> video restores original quality, invalidates old token.
        BiliTrackPlan.Session modeSession = new BiliTrackPlan.Session("tag-A");
        loadAll(modeSession, a1, a2, a3);
        modeSession.applyUnifiedQuality("80", "h264");
        modeSession.resolveByOverride(e2, s1080hevc, a2);
        modeSession.resolveBySkip(e3);
        check(modeSession.canSubmit() && modeSession.confirmationValid(), "切模式前准备完成");
        String beforeModeTicket = modeSession.confirmTicket();
        String planTokenBeforeMode = modeSession.plan().token();
        BiliTrackPlan.ModeSwitchResult toAudio = modeSession.switchOutputMode("audio");
        check(toAudio.mode().equals("audio") && modeSession.outputMode().equals("audio"),
                "切到音频模式");
        check(!modeSession.confirmationValid(), "切模式使 confirmationValid 为 false");
        check(!beforeModeTicket.equals(modeSession.qualityContextToken()), "切模式刷新上下文 token");
        check(!modeSession.consumeConfirm(beforeModeTicket), "切模式旧 token 失效");
        check(modeSession.plan().choice(e2).source() == BiliTrackPlan.Source.EXPLICIT_PER_EPISODE
                && modeSession.plan().choice(e3).source() == BiliTrackPlan.Source.SKIPPED,
                "切模式不清空逐集计划");

        BiliTrackPlan.ModeSwitchResult backVideo = modeSession.switchOutputMode("video");
        check(backVideo.restoredOriginal(), "原画质仍可用则恢复原档位");
        check("80".equals(backVideo.qualityId()) && "h264".equals(backVideo.codec()),
                "恢复原 1080P h264");
        check(backVideo.reason().isEmpty(), "恢复原档位无需改档原因");
        check(modeSession.canSubmit(), "恢复后计划仍可提交");
        check(modeSession.plan().choice(e2).source() == BiliTrackPlan.Source.EXPLICIT_PER_EPISODE
                && modeSession.plan().choice(e3).source() == BiliTrackPlan.Source.SKIPPED,
                "恢复视频模式保留逐集处置");
        check(!modeSession.plan().token().equals(planTokenBeforeMode), "恢复后计划 token 更新");
        check(!modeSession.confirmationValid(), "切回视频仍需重新确认");
        check(!modeSession.consumeConfirm(beforeModeTicket), "切回后旧 token 仍失效");
        String afterModeTicket = modeSession.confirmTicket();
        check(afterModeTicket != null && !afterModeTicket.equals(beforeModeTicket),
                "切回后签发新确认 token");
        check(modeSession.consumeConfirm(afterModeTicket), "重新确认成功");
        check(!modeSession.consumeConfirm(afterModeTicket), "重新确认票据只消费一次");

        // 10. S06-2: original quality disappears -> explained fallback and invalid confirmation.
        BiliTrackPlan.Session fallbackSession = new BiliTrackPlan.Session("tag-A");
        loadAll(fallbackSession, a1);
        fallbackSession.applyUnifiedQuality("80", "h264");
        check(fallbackSession.canSubmit() && fallbackSession.confirmationValid(), "回退前准备完成");
        String beforeFallbackTicket = fallbackSession.confirmTicket();
        fallbackSession.switchOutputMode("audio");
        check(!fallbackSession.confirmationValid()
                && !fallbackSession.consumeConfirm(beforeFallbackTicket), "切音频旧 token 失效");
        EpisodeAvailability only480 = new EpisodeAvailability(e1, "第 1 集 开场",
                List.of(free(s480h264), free(s360h264)), true, false);
        BiliTrackPlan.RefreshResult lost = fallbackSession.refreshEpisodeTracks(e1, only480);
        check(!lost.retained() && lost.invalidated(), "刷新后原轨道消失使确认失效");
        check(lost.message().contains("消失") || lost.message().contains("失效"),
                "失效原因文案：" + lost.message());
        check(fallbackSession.plan().choice(e1).spec().equals(s1080),
                "确认失效后不得自动改用别的轨");
        check(!fallbackSession.plan().choice(e1).confirmed(), "原确认标记清除");
        check(lost.mismatch() != null && lost.mismatch().expected().equals(s1080),
                "失效产生 mismatch 且期望规格为原确认轨道");
        check(lost.mismatch().candidates().contains(s480h264)
                && !lost.mismatch().candidates().contains(s1080), "mismatch 只列当前可下载候选");
        check(fallbackSession.plan().needsExplicitResolution() && !fallbackSession.canSubmit(),
                "失效后禁止沿用旧确认提交");

        BiliTrackPlan.ModeSwitchResult fallback = fallbackSession.switchOutputMode("video");
        check(!fallback.restoredOriginal(), "原画质消失时回退到最高可用");
        check("32".equals(fallback.qualityId()) && "h264".equals(fallback.codec()),
                "回退选择最高可用 480P");
        check("原画质已不可用，已选最高可用 480P".equals(fallback.reason()),
                "回退给出中文原因：" + fallback.reason());
        check(!fallbackSession.confirmationValid(), "回退后确认失效");
        check(!fallbackSession.consumeConfirm(beforeFallbackTicket), "回退后旧 token 失效");
        check(fallbackSession.plan().choice(e1).confirmed()
                && fallbackSession.plan().choice(e1).spec().equals(s480h264),
                "回退后的新计划明确为 480P");
        check(fallbackSession.canSubmit(), "回退后的计划可按新档位提交");
        String fallbackTicket = fallbackSession.confirmTicket();
        check(fallbackTicket != null && !fallbackTicket.equals(beforeFallbackTicket)
                && fallbackSession.consumeConfirm(fallbackTicket), "回退后重新确认成功");

        // 11. S06-2: refresh keeps confirmation when track and permission are unchanged.
        BiliTrackPlan.Session refreshSession = new BiliTrackPlan.Session("tag-A");
        loadAll(refreshSession, a1);
        refreshSession.applyUnifiedQuality("80", "h264");
        String refreshTicket = refreshSession.confirmTicket();
        String refreshPlanToken = refreshSession.plan().token();
        EpisodeAvailability refreshed = new EpisodeAvailability(e1, "第 1 集 开场（刷新）",
                List.of(free(s1080), free(s720h264), free(s480h264)), true, false);
        BiliTrackPlan.RefreshResult kept = refreshSession.refreshEpisodeTracks(e1, refreshed);
        check(kept.retained() && !kept.invalidated(), "轨道仍在且权限未变时确认保留");
        check("已核对刷新".equals(kept.message()), "刷新保留文案为已核对刷新");
        check(kept.mismatch() == null, "刷新保留不产生 mismatch");
        check(refreshSession.plan().token().equals(refreshPlanToken), "刷新保留沿用计划 token");
        check(refreshSession.confirmationValid() && refreshSession.canSubmit(), "刷新保留确认有效");
        check(refreshSession.plan().choice(e1).confirmed()
                && refreshSession.plan().choice(e1).spec().equals(s1080), "刷新保留原轨道规格");
        check(refreshSession.plan().episodeTierCounts(e1).visible() == 3, "刷新后档位计数更新");
        check(refreshTicket.equals(refreshSession.confirmTicket()), "刷新保留不改当前票据");

        EpisodeAvailability permissionTightened = new EpisodeAvailability(e1, "第 1 集 开场",
                List.of(free(s1080), free(s720h264)), false, false);
        BiliTrackPlan.RefreshResult tightened = refreshSession.refreshEpisodeTracks(
                e1, permissionTightened);
        check(!tightened.retained() && tightened.invalidated(), "权限变化使确认自动失效");
        check(!refreshSession.canSubmit() && refreshSession.plan().needsExplicitResolution(),
                "权限变化产生待处理不匹配");

        // 12. S06-2: auth tag change invalidates only non-public confirmations.
        final String authA = "BV1S06AUTH:1";
        final String authB = "BV1S06AUTH:2";
        final Spec login1080 = spec("80", "h264", 30, "30280", true, 130_000_000L);
        final Spec public720 = spec("64", "h264", 30, "30280", true, 60_000_000L);
        final EpisodeAvailability authEpisodeA = new EpisodeAvailability(authA, "第 A 集",
                List.of(TrackOption.loginOnly(login1080), free(s480h264)), true, true);
        final EpisodeAvailability authEpisodeB = new EpisodeAvailability(authB, "第 B 集",
                List.of(free(public720), free(s360h264)), true, true);
        BiliTrackPlan.Session authSession = new BiliTrackPlan.Session("tag-A");
        loadAll(authSession, authEpisodeA, authEpisodeB);
        BiliTrackPlan.MismatchReport authReport = authSession.applyUnifiedQuality("80", "h264");
        check(authReport.mismatches().size() == 1
                && authReport.mismatches().get(0).episodeKey().equals(authB), "登录专属档初始匹配");
        authSession.resolveByOverride(authB, public720, authEpisodeB);
        check(authSession.canSubmit() && authSession.confirmationValid(), "授权前准备完成");
        String beforeAuthTicket = authSession.confirmTicket();
        BiliTrackPlan.AuthChangeResult sameAuth = authSession.onAuthChanged("tag-A");
        check(!sameAuth.changed() && sameAuth.invalidatedEpisodes().isEmpty(), "相同登录标签不失效");
        check(sameAuth.plan().token().equals(authSession.plan().token()), "相同标签保留 token");
        BiliTrackPlan.AuthChangeResult changedAuth = authSession.onAuthChanged("tag-B");
        check(changedAuth.changed(), "登录标签变化触发处置");
        check(changedAuth.invalidatedEpisodes().contains(authA)
                && !changedAuth.invalidatedEpisodes().contains(authB), "仅非公开免费档失效");
        check("tag-B".equals(changedAuth.plan().loginSessionTag()), "计划登录标签更新为新值");
        check(!changedAuth.plan().choice(authA).confirmed(), "非公开档确认失效");
        check(changedAuth.plan().choice(authB).confirmed()
                && changedAuth.plan().choice(authB).source()
                == BiliTrackPlan.Source.EXPLICIT_PER_EPISODE, "公开免费档确认保留");
        check(!authSession.confirmationValid(), "登录变化使确认失效");
        check(!authSession.consumeConfirm(beforeAuthTicket), "登录变化旧 token 失效");
        check(!authSession.plan().canSubmit() && authSession.plan().needsExplicitResolution(),
                "登录变化后计划不可提交");
        check(changedAuth.plan().mismatches().size() == 1
                && changedAuth.plan().mismatches().get(0).episodeKey().equals(authA),
                "失效集产生 mismatch");

        // 13. S06-2: logout clears cached login-only qualities, keeps public tiers only.
        final String logoutKey = "BV1S06OUT:1";
        final EpisodeAvailability logoutEpisode = new EpisodeAvailability(logoutKey, "第 L 集",
                List.of(TrackOption.loginOnly(login1080), free(s480h264)), true, true);
        BiliTrackPlan.Session logoutSession = new BiliTrackPlan.Session("tag-A");
        loadAll(logoutSession, logoutEpisode);
        logoutSession.applyUnifiedQuality("80", "h264");
        check(logoutSession.canSubmit() && logoutSession.confirmationValid(), "注销前高画质可下");
        String beforeLogoutTicket = logoutSession.confirmTicket();
        BiliTrackPlan.AuthChangeResult loggedOut = logoutSession.onLogout();
        check(loggedOut.changed(), "注销产生状态变化");
        check(loggedOut.invalidatedEpisodes().contains(logoutKey), "注销使登录专属档确认失效");
        check("anonymous".equals(loggedOut.plan().loginSessionTag()), "注销后计划登录标签为匿名");
        check(!logoutSession.canSubmit() && loggedOut.plan().needsExplicitResolution(),
                "注销后不可继续提交旧高画质");
        check(!loggedOut.plan().choice(logoutKey).confirmed(), "注销后原确认清除");
        check(loggedOut.plan().choice(logoutKey).spec().equals(login1080),
                "注销后不得静默换轨");
        check(loggedOut.plan().mismatches().get(0).candidates().contains(s480h264)
                && !loggedOut.plan().mismatches().get(0).candidates().contains(login1080),
                "注销后候选仅剩公开档");
        check(logoutSession.availability(logoutKey).tracks().size() == 1,
                "注销清空缓存登录专属档");
        check(logoutSession.availability(logoutKey).tracks().get(0).spec().equals(s480h264),
                "注销缓存仅保留公开 480P");
        check(!logoutSession.availability(logoutKey).loggedIn()
                && !logoutSession.availability(logoutKey).vipAllowed(), "注销后缓存权限归零");
        check(!logoutSession.confirmationValid(), "注销后确认无效");
        check(!logoutSession.consumeConfirm(beforeLogoutTicket), "注销旧 token 失效");
        BiliTrackPlan.MismatchReport afterLogout80 = logoutSession.applyUnifiedQuality("80", "h264");
        check(afterLogout80.needsExplicitResolution()
                && afterLogout80.mismatches().get(0).candidates().contains(s480h264)
                && !afterLogout80.mismatches().get(0).candidates().contains(login1080),
                "注销后重新规划 1080P 只能看到公开候选");

        System.out.println("S06TrackChecks: PASS " + passed + " checks");
    }
}
