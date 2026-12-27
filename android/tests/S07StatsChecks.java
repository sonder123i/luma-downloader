package app.link.mobile;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** Offline JVM checks for S07TransferStats meters, timings and track verification report. */
final class S07StatsChecks {
    private static int checks = 0;
    private static final long MB = 1024L * 1024L;

    private static void check(boolean ok, String msg) {
        checks++;
        if (!ok) throw new AssertionError(msg);
    }

    private static void expectIllegalArgument(Runnable action, String msg) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            checks++;
            return;
        }
        throw new AssertionError(msg + "：未抛出 IllegalArgumentException");
    }

    private static S07TransferStats.TrackExpect expect(String id, long durationMs,
                                                       long startPtsMs) {
        return new S07TransferStats.TrackExpect(id, durationMs, startPtsMs,
                id + "-first-md5", id + "-middle-md5", id + "-last-md5");
    }

    private static S07TransferStats.TrackActual actual(String id, long durationMs,
                                                       long startPtsMs, String first,
                                                       String middle, String last,
                                                       boolean decodeClean) {
        return new S07TransferStats.TrackActual(id, durationMs, startPtsMs,
                first, middle, last, decodeClean);
    }

    private static S07TransferStats.TrackActual exactActual(S07TransferStats.TrackExpect expect) {
        return actual(expect.trackId(), expect.expectedDurationMs(),
                expect.expectedStartPtsMs(), expect.referenceFirstFrameMd5(),
                expect.referenceMiddleFrameMd5(), expect.referenceLastFrameMd5(), true);
    }

    public static void main(String[] args) {
        // 1. Meter grouping, byte counters, status buckets, space peak.
        S07TransferStats book = new S07TransferStats();
        S07TransferStats.Meter video = book.meter("video");
        S07TransferStats.Meter videoAgain = book.meter("video");
        S07TransferStats.Meter audio = book.meter("audio");
        S07TransferStats.Meter probe = book.meter("probe");
        check(video == videoAgain, "相同 trackLabel 返回同一 Meter");
        check(book.trackLabels().equals(List.of("video", "audio", "probe")),
                "Meter 按轨道标签保序分组");
        check("probe".equals(probe.trackLabel()) && "video".equals(video.trackLabel()),
                "Meter trackLabel 保留");

        video.addProbeBytes(1 * MB);
        video.addProbeBytes(2 * MB);
        video.addEffectiveBytes(10 * MB, 1000L);
        video.addRedownloadBytes(5 * MB);
        video.addRequest();
        video.addRequest();
        video.addRequest();
        video.recordHttpStatus(200);
        video.recordHttpStatus(302);
        video.recordHttpStatus(301);
        video.recordHttpStatus(429);
        video.recordHttpStatus(429);
        video.recordHttpStatus(403);
        video.recordHttpStatus(404);
        video.recordHttpStatus(500);
        video.recordHttpStatus(503);
        video.recordSpaceUsage(8 * MB);
        video.recordSpaceUsage(3 * MB);
        video.recordSpaceUsage(12 * MB);
        video.recordSpaceUsage(-1L);
        check(video.probeBytes() == 3 * MB && video.effectiveBytes() == 10 * MB
                && video.redownloadBytes() == 5 * MB, "probe/effective/redownload 累计正确");
        check(video.httpRequests() == 3, "httpRequests 计数");
        check(video.status429Count() == 2 && video.status4xxOtherCount() == 2
                && video.status5xxCount() == 2, "429/其他 4xx/5xx 分类正确");
        check(video.peakSpaceBytes() == 12 * MB, "峰值空间只增不减且忽略负数");
        expectIllegalArgument(() -> video.addProbeBytes(-1L), "负 probeBytes 拒绝");
        expectIllegalArgument(() -> video.addEffectiveBytes(-1L, 1000L), "负 effectiveBytes 拒绝");
        expectIllegalArgument(() -> video.addRedownloadBytes(-1L), "负 redownloadBytes 拒绝");

        // 2. Timings: unstarted -1, in-progress snapshotAt(nowMs), first mark wins.
        S07TransferStats.Meter timing = new S07TransferStats.Meter("video");
        S07TransferStats.Snapshot unstarted = timing.snapshotAt(9000L);
        check(unstarted.downloadElapsedMs() == -1L && unstarted.muxElapsedMs() == -1L,
                "未开始阶段耗时返回 -1 而不是 0");
        check(unstarted.summaryLine().contains("下载耗时 未发生")
                && unstarted.summaryLine().contains("合并耗时 未发生"),
                "未发生耗时摘要显示未发生");
        check(unstarted.wasteRatio() == 0.0, "分母为 0 时 wasteRatio 返回 0.0");

        timing.begin(1000L);
        timing.addProbeBytes(1 * MB);
        timing.addEffectiveBytes(10 * MB, 1000L);
        timing.addRedownloadBytes(1 * MB);
        timing.markDownloadFinished(13000L);
        timing.markDownloadFinished(18000L); // must not overwrite 13000
        timing.markMuxStart(14000L);
        timing.markMuxStart(16000L); // must not overwrite 14000
        S07TransferStats.Snapshot muxRunning = timing.snapshotAt(20000L);
        check(muxRunning.downloadElapsedMs() == 12000L,
                "下载耗时 13000-1000=12000ms（重复 mark 不覆盖首次）");
        check(muxRunning.muxElapsedMs() == 6000L,
                "合并未结束时按 snapshotAt(nowMs) 计算 20000-14000=6000ms");
        check(timing.downloadFinishedAtMs() == 13000L
                && timing.muxStartedAtMs() == 14000L,
                "重复 mark 保持首次时间戳");
        timing.markMuxEnd(26000L);
        timing.markMuxEnd(30000L); // must not overwrite 26000
        S07TransferStats.Snapshot finished = timing.snapshotAt(99000L);
        check(finished.muxElapsedMs() == 12000L && finished.muxFinishedAtMs() == 26000L,
                "合并耗时 26000-14000=12000ms（重复 mark 不覆盖首次）");
        check(finished.downloadElapsedMs() == 12000L,
                "结束后下载耗时不再随 snapshot nowMs 增长");
        check(timing.muxElapsedMs(50000L) == 12000L,
                "合并结束后耗时固定不随查询 nowMs 变化");
        S07TransferStats.Meter noMux = new S07TransferStats.Meter("audio");
        noMux.begin(0L);
        check(noMux.snapshotAt(5000L).downloadElapsedMs() == 5000L
                && noMux.snapshotAt(5000L).muxElapsedMs() == -1L,
                "下载进行中按 nowMs 计算，未开始合并返回 -1");

        S07TransferStats.Meter space = new S07TransferStats.Meter("primary");
        space.recordSpaceUsage(500L);
        space.recordSpaceUsage(250L);
        space.recordSpaceUsage(900L);
        space.recordSpaceUsage(-10L);
        check(space.peakSpaceBytes() == 900L, "峰值空间只增不减");

        // 3. Snapshot summary and wasteRatio.
        S07TransferStats.Snapshot stats = video.snapshotAt(13000L);
        double expectedRatio = 5.0 / (10.0 + 5.0 + 3.0);
        check(Math.abs(stats.wasteRatio() - expectedRatio) < 1e-9,
                "wasteRatio = redownload/(effective+redownload+probe)");
        String summary = stats.summaryLine();
        check(summary.contains("请求 3 次"), "摘要请求次数");
        check(summary.contains("探测 3.0 MB") && summary.contains("有效 10.0 MB")
                && summary.contains("重取 5.0 MB"), "摘要字节 MB 保留 1 位");
        check(summary.contains("429=2 次") && summary.contains("峰值空间 12.0 MB"),
                "摘要 429 与峰值空间");
        check(summary.contains(" | "), "摘要字段分隔");
        check(stats.downloadElapsedMs() == 12000L && stats.muxElapsedMs() == -1L,
                "快照未结束阶段按 nowMs 计算已耗，未开始阶段为 -1");
        S07TransferStats.Snapshot finishedSummary = timing.snapshotAt(99000L);
        check(finishedSummary.summaryLine().contains("下载耗时 12.0 s")
                && finishedSummary.summaryLine().contains("合并耗时 12.0 s"),
                "摘要耗时显示秒");
        S07TransferStats.Meter zero = new S07TransferStats.Meter("probe");
        check(zero.snapshotAt(0L).wasteRatio() == 0.0, "全零快照 wasteRatio 0.0");
        Map<String, S07TransferStats.Snapshot> all = book.snapshotAllAt(13000L);
        check(all.size() == 3 && all.get("video").trackLabel().equals("video"),
                "snapshotAllAt 按标签返回全部快照");

        // 4. verifyTracks: exact pass, duration boundary, track set mismatch.
        final List<S07TransferStats.TrackExpect> expects = List.of(
                expect("video", 3_660_000L, -80L),
                expect("audio", 3_660_000L, -21L));
        final List<S07TransferStats.TrackActual> exactActuals = List.of(
                exactActual(expects.get(0)), exactActual(expects.get(1)));
        S07TransferStats.VerifyReport exact = S07TransferStats.verifyTracks(
                expects, exactActuals, 1000L);
        check(exact.pass() && exact.failures().isEmpty() && exact.warnings().isEmpty(),
                "完全匹配通过且无告警");
        check(exact.expectedTrackCount() == 2 && exact.actualTrackCount() == 2,
                "VerifyReport 轨道计数");

        List<S07TransferStats.TrackActual> duration999 = List.of(
                actual("video", 3_660_000L + 999L, -80L,
                        expects.get(0).referenceFirstFrameMd5(),
                        expects.get(0).referenceMiddleFrameMd5(),
                        expects.get(0).referenceLastFrameMd5(), true),
                exactActual(expects.get(1)));
        S07TransferStats.VerifyReport ok999 = S07TransferStats.verifyTracks(
                expects, duration999, 1000L);
        check(ok999.pass() && ok999.failures().isEmpty(),
                "时长差 999ms <=1000ms 通过");

        List<S07TransferStats.TrackActual> duration1001 = List.of(
                actual("video", 3_660_000L + 1001L, -80L,
                        expects.get(0).referenceFirstFrameMd5(),
                        expects.get(0).referenceMiddleFrameMd5(),
                        expects.get(0).referenceLastFrameMd5(), true),
                exactActual(expects.get(1)));
        S07TransferStats.VerifyReport bad1001 = S07TransferStats.verifyTracks(
                expects, duration1001, 1000L);
        check(!bad1001.pass() && bad1001.failures().size() == 1
                && bad1001.failures().get(0).contains("video")
                && bad1001.failures().get(0).contains("1001")
                && bad1001.failures().get(0).contains("超过容差 1000 ms"),
                "时长差 1001ms 拒绝并指明轨道和差值");

        S07TransferStats.VerifyReport missing = S07TransferStats.verifyTracks(
                expects, List.of(exactActuals.get(0)), 1000L);
        check(!missing.pass() && missing.failures().size() == 1
                && missing.failures().get(0).contains("缺少轨道 audio"),
                "缺轨拒绝并指明轨道");
        List<S07TransferStats.TrackActual> extraActuals = new ArrayList<>(exactActuals);
        extraActuals.add(actual("subtitle", 1000L, 0L, "s-first", "s-mid", "s-last", true));
        S07TransferStats.VerifyReport extra = S07TransferStats.verifyTracks(
                expects, extraActuals, 1000L);
        check(!extra.pass() && extra.failures().size() == 1
                && extra.failures().get(0).contains("多出未预期轨道 subtitle"),
                "多轨拒绝并指明多出轨道");

        // 5. Frame hash first/middle/last mismatch and decodeClean failure.
        S07TransferStats.TrackActual v = exactActuals.get(0);
        S07TransferStats.VerifyReport firstBad = S07TransferStats.verifyTracks(expects, List.of(
                actual("video", v.actualDurationMs(), v.actualStartPtsMs(),
                        "wrong-first", v.actualMiddleFrameMd5(),
                        v.actualLastFrameMd5(), true),
                exactActuals.get(1)), 1000L);
        check(!firstBad.pass() && firstBad.failures().size() == 1
                && firstBad.failures().get(0).contains("video")
                && firstBad.failures().get(0).contains("首帧"),
                "首帧哈希不符拒绝并指明首帧");
        S07TransferStats.VerifyReport middleBad = S07TransferStats.verifyTracks(expects, List.of(
                actual("video", v.actualDurationMs(), v.actualStartPtsMs(),
                        v.actualFirstFrameMd5(), "wrong-middle",
                        v.actualLastFrameMd5(), true),
                exactActuals.get(1)), 1000L);
        check(!middleBad.pass() && middleBad.failures().size() == 1
                && middleBad.failures().get(0).contains("video")
                && middleBad.failures().get(0).contains("中帧"),
                "中帧哈希不符拒绝并指明中帧");
        S07TransferStats.VerifyReport lastBad = S07TransferStats.verifyTracks(expects, List.of(
                actual("video", v.actualDurationMs(), v.actualStartPtsMs(),
                        v.actualFirstFrameMd5(), v.actualMiddleFrameMd5(),
                        "wrong-last", true),
                exactActuals.get(1)), 1000L);
        check(!lastBad.pass() && lastBad.failures().size() == 1
                && lastBad.failures().get(0).contains("video")
                && lastBad.failures().get(0).contains("尾帧"),
                "尾帧/尾标哈希不符拒绝并指明尾帧");
        S07TransferStats.VerifyReport dirtyDecode = S07TransferStats.verifyTracks(expects, List.of(
                actual("video", v.actualDurationMs(), v.actualStartPtsMs(),
                        v.actualFirstFrameMd5(), v.actualMiddleFrameMd5(),
                        v.actualLastFrameMd5(), false),
                exactActuals.get(1)), 1000L);
        check(!dirtyDecode.pass() && dirtyDecode.failures().size() == 1
                && dirtyDecode.failures().get(0).contains("video")
                && dirtyDecode.failures().get(0).contains("decodeClean=false"),
                "decodeClean=false 拒绝并指明轨道");

        // 6. Negative start PTS: <=100ms warning only, >100ms still warned not hidden.
        List<S07TransferStats.TrackActual> ptsWithin = List.of(
                actual("video", v.actualDurationMs(), 0L,
                        v.actualFirstFrameMd5(), v.actualMiddleFrameMd5(),
                        v.actualLastFrameMd5(), true),
                exactActuals.get(1));
        S07TransferStats.VerifyReport ptsWarn = S07TransferStats.verifyTracks(
                expects, ptsWithin, 1000L);
        check(ptsWarn.pass() && ptsWarn.failures().isEmpty()
                && ptsWarn.warnings().size() == 1
                && ptsWarn.warnings().get(0).contains("video")
                && ptsWarn.warnings().get(0).contains("80 ms")
                && ptsWarn.warnings().get(0).contains("归一化"),
                "负起始 PTS 偏移 80ms 只告警不失败");
        List<S07TransferStats.TrackActual> ptsBoundary = List.of(
                actual("video", v.actualDurationMs(), 20L,
                        v.actualFirstFrameMd5(), v.actualMiddleFrameMd5(),
                        v.actualLastFrameMd5(), true),
                exactActuals.get(1));
        S07TransferStats.VerifyReport boundaryWarn = S07TransferStats.verifyTracks(
                expects, ptsBoundary, 1000L);
        check(boundaryWarn.pass() && boundaryWarn.warnings().size() == 1,
                "起始 PTS 恰好偏移 100ms 仍归编辑列表容差告警");
        List<S07TransferStats.TrackActual> ptsOver = List.of(
                actual("video", v.actualDurationMs(), -213L,
                        v.actualFirstFrameMd5(), v.actualMiddleFrameMd5(),
                        v.actualLastFrameMd5(), true),
                exactActuals.get(1));
        S07TransferStats.VerifyReport overWarn = S07TransferStats.verifyTracks(
                expects, ptsOver, 1000L);
        check(overWarn.pass() && overWarn.failures().isEmpty()
                && overWarn.warnings().size() == 1
                && overWarn.warnings().get(0).contains("video")
                && overWarn.warnings().get(0).contains("133 ms")
                && overWarn.warnings().get(0).contains("超过"),
                "起始 PTS 偏移超过 100ms 明确告警且不掩盖");
        expectIllegalArgument(() -> S07TransferStats.verifyTracks(expects, exactActuals, -1L),
                "负时长容差拒绝");
        expectIllegalArgument(() -> S07TransferStats.verifyTracks(expects, exactActuals, 1000L, -1L),
                "负起始 PTS 容差拒绝");

        // 7. Markdown row: README seven-column table format (outer pipes + 6 inner separators).
        String row = exact.toMarkdownRow();
        check(row.startsWith("| ") && row.endsWith(" |"),
                "Markdown 行符合七列表格首尾管道格式");
        long totalPipes = row.chars().filter(ch -> ch == '|').count();
        check(totalPipes == 8L, "七列行共 8 个 |（首尾 2 个 + 6 个列分隔），实际 " + totalPipes);
        String inner = row.substring(1, row.length() - 1);
        String[] cells = inner.split("\\|", -1);
        check(cells.length == 7, "Markdown 行拆分为 7 列，实际 " + cells.length);
        check(cells[3].trim().equals("离线通过"), "通过状态列显示离线通过");
        String failRow = bad1001.toMarkdownRow();
        check(failRow.startsWith("| ") && failRow.endsWith(" |")
                && failRow.contains("离线未通过") && failRow.contains("video"),
                "失败报告生成离线未通过行并带失败轨道");
        String warnRow = overWarn.toMarkdownRow();
        check(warnRow.contains("离线通过") && warnRow.contains("告警")
                && warnRow.contains("超过"),
                "仅有告警时行状态仍为离线通过但差异列保留告警");
        String customRow = exact.toMarkdownRow("S07-3 自定义场景", "样本", "证据路径",
                "复测步骤");
        check(customRow.chars().filter(ch -> ch == '|').count() == 8L
                && customRow.contains("S07-3 自定义场景")
                && customRow.contains("证据路径"), "自定义元数据行仍保持七列");

        System.out.println("PASS " + checks + " S07StatsChecks");
    }
}
