package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;

/** Offline JVM checks for S08 pure planning, subtitle SRT and danmaku ASS/XML modules. */
public final class BiliAttachmentChecks {
    private static int passed;
    private static final String BS = String.valueOf((char) 92);
    private static final String SHA_A = "a".repeat(64);
    private static final String SHA_B = "b".repeat(64);

    private static void check(boolean ok, String msg) {
        if (!ok) throw new AssertionError("BiliAttachmentChecks failed: " + msg);
        passed++;
    }

    private static void expectIllegal(Runnable r, String msg) {
        try { r.run(); } catch (IllegalArgumentException expected) { passed++; return; }
        throw new AssertionError("Expected IllegalArgumentException: " + msg);
    }

    private static void expectIllegalState(Runnable r, String msg) {
        try { r.run(); } catch (IllegalStateException expected) { passed++; return; }
        throw new AssertionError("Expected IllegalStateException: " + msg);
    }

    private static int dialogueCount(String ass) {
        return ass.split("Dialogue: ", -1).length - 1;
    }

    public static void main(String[] args) throws Exception {
        var row = new BiliOutputPlan.RowProgress(4);
        check(!row.blocked(null), "free output");
        row.submitted();
        check(row.blocked("saved") && row.blocked("queued") && !row.complete(), "partial row retained");
        row.submitted();
        check(row.complete(), "all requested outputs accounted for");
        for (String pending : new String[]{"checking","paused"}) {
            var retry = new BiliOutputPlan.RowProgress(2);
            retry.submitted();
            check(retry.blocked(pending) && !retry.complete(), "retry " + pending);
        }
        testOutputPlan();
        testSubtitle();
        testDanmaku();
        System.out.println("PASS " + passed + " BiliAttachmentChecks");
    }

    private static void testOutputPlan() {
        List<BiliOutputPlan.Episode> eps = List.of(
            new BiliOutputPlan.Episode("work1", "ep1", "第一集", 5000L, 2000L, 1000L),
            new BiliOutputPlan.Episode("work1", "ep2", "同名", 6000L, 2100L, 1100L),
            new BiliOutputPlan.Episode("work1", "ep3", "同名", null, null, null)
        );
        BiliOutputPlan.Options opts = new BiliOutputPlan.Options(true, List.of("zh-CN", "en"), true, true, true, 50);
        BiliOutputPlan plan = new BiliOutputPlan("80", "Download/Luma", opts, eps);
        check(plan.mode == BiliOutputPlan.Mode.VIDEO && plan.qualityId.equals("80"), "default video mode quality");
        check(plan.previews.size() == 3, "3 preview rows");
        BiliOutputPlan.Preview p0 = plan.previews.get(0);
        check(p0.filename().endsWith(".mp4") && p0.embed(), "video preview mp4 and embed flag");
        check(p0.attachments().size() == 5, "cover(1) + subtitles(2) + xml(1) + ass(1) = 5 attachments, got " + p0.attachments().size());
        check(p0.attachments().get(0).label().equals("封面") && p0.attachments().get(3).label().contains("弹幕"),
            "attachment labels localized");
        check(plan.previews.get(1).filename().equals(plan.previews.get(2).filename().replace(" P", " P")) == false
            && !plan.previews.get(1).filename().equals(plan.previews.get(2).filename()), "duplicate titles get distinct filenames");
        check(plan.previews.get(2).estimatedBytes() == null && plan.previews.get(2).sizeLabel().equals("待定"),
            "null estimated size displayed as 待定 not 0");

        // Windows reserved name and illegal chars cleaning
        BiliOutputPlan weird = new BiliOutputPlan("80", "Download/Luma", opts,
            List.of(new BiliOutputPlan.Episode("w", "e1", "CON", 100L, 50L, 50L),
                    new BiliOutputPlan.Episode("w", "e2", "a/b:c*?", 100L, 50L, 50L)));
        check(weird.previews.get(0).filename().startsWith("_CON"), "Windows reserved name CON prefixed with _");
        check(!weird.previews.get(1).filename().matches(".*[/:*?].*"), "illegal filename chars replaced with underscore");

        // Mode switching and token invalidation
        BiliOutputPlan orig = plan.withMode(BiliOutputPlan.Mode.AUDIO_ORIGINAL);
        BiliOutputPlan mp3 = plan.withMode(BiliOutputPlan.Mode.AUDIO_MP3);
        check(orig.mode.format.equals("m4a") && orig.previews.get(0).filename().endsWith(".m4a") && orig.qualityId == null,
            "original audio mode m4a and clears video qualityId");
        check(!orig.previews.get(0).embed() && orig.previews.get(0).estimatedBytes() == 2000L, "audio original uses originalBytes and disables embed");
        check(mp3.mode.requiresEncoding() && mp3.previews.get(0).filename().endsWith(".mp3") && mp3.previews.get(0).estimatedBytes() == 1000L,
            "MP3 mode marked encoding-required and uses mp3Bytes");
        check(!orig.planToken.equals(plan.planToken) && !mp3.planToken.equals(orig.planToken), "each plan revision has distinct planToken");
        check(mp3.submit(mp3.planToken).size() == 3, "submit with current token returns previews");
        expectIllegalState(() -> mp3.submit(plan.planToken), "stale plan token rejected on submit");

        // Restore quality or explain fallback
        BiliOutputPlan.Quality kept = BiliOutputPlan.restoreQualityOrFallback("32", List.of("64", "32"));
        check(kept.qualityId().equals("32") && kept.reason().isEmpty(), "original quality restored when available without reason");
        BiliOutputPlan.Quality fb = BiliOutputPlan.restoreQualityOrFallback("80", List.of("64", "32"));
        check(fb.qualityId().equals("64") && fb.reason().contains("原画质不可用"), "fallback quality explained when original gone");
        BiliOutputPlan.Quality none = BiliOutputPlan.restoreQualityOrFallback("80", List.of());
        check(none.qualityId() == null && !none.reason().isEmpty(), "empty available qualities yields null and clear message");

        // Validation boundaries
        expectIllegal(() -> new BiliOutputPlan.Options(false, List.of("zh-CN", "ZH-cn"), false, false, false, 50), "duplicate language case-insensitive rejected");
        expectIllegal(() -> new BiliOutputPlan.Options(false, List.of(), false, false, true, 50), "embed without language rejected");
        expectIllegal(() -> new BiliOutputPlan.Options(false, List.of(), false, false, false, 30), "invalid area percent rejected");
        expectIllegal(() -> new BiliOutputPlan("80", "a//b", opts, eps), "empty path segment rejected");
        expectIllegal(() -> new BiliOutputPlan("80", "../x", opts, eps), "relative dir with unclean segment rejected");
        expectIllegal(() -> new BiliOutputPlan.Episode("w/1", "e1", "t", 1L, 1L, 1L), "workKey containing slash rejected");
        expectIllegal(() -> new BiliOutputPlan("80", "ok", opts, List.of(
            new BiliOutputPlan.Episode("w", "dup", "a", 1L, 1L, 1L),
            new BiliOutputPlan.Episode("w", "dup", "b", 1L, 1L, 1L))), "duplicate episode key rejected");

        // Partial success, retry-only-failed, and main digest unchanged
        BiliOutputPlan.Options subOpts = new BiliOutputPlan.Options(true, List.of("zh-CN"), false, true, false, 25);
        BiliOutputPlan subPlan = new BiliOutputPlan("80", "out", subOpts,
            List.of(new BiliOutputPlan.Episode("w", "ep", "集", 1000L, 500L, 300L)));
        BiliOutputPlan.Preview pv = subPlan.previews.get(0);
        check(pv.attachments().size() == 3, "partial test plan has 3 attachments");
        BiliOutputPlan.Attachment cov = pv.attachments().get(0), sub = pv.attachments().get(1), ass = pv.attachments().get(2);
        List<BiliOutputPlan.AttachmentReceipt> partialRcpts = List.of(
            new BiliOutputPlan.AttachmentReceipt(cov, true, "out/c.jpg", SHA_A),
            new BiliOutputPlan.AttachmentReceipt(sub, false, null, null)
            // ass intentionally omitted -> missing receipt counts as failed
        );
        BiliOutputPlan.Result res = pv.evaluate(new BiliOutputPlan.MainReceipt(true, SHA_A), partialRcpts, false);
        check(res.status() == BiliOutputPlan.Status.PARTIAL_SUCCESS && res.failed().size() == 2
            && res.failed().contains(sub) && res.failed().contains(ass), "failed and missing receipts marked failed -> PARTIAL_SUCCESS");
        BiliOutputPlan.Retry retry = res.retryOnlyFailedAttachments();
        check(retry.attachments().size() == 2 && !retry.downloadMain() && retry.expectedMainSha256().equals(SHA_A),
            "retry downloads only 2 failed attachments and never re-downloads main file");
        retry.verifyMain(SHA_A);
        expectIllegalState(() -> retry.verifyMain(SHA_B), "main digest change detected on verifyMain");
        // After retry succeeds, re-evaluate cumulative receipts -> COMPLETED
        List<BiliOutputPlan.AttachmentReceipt> allOk = List.of(
            new BiliOutputPlan.AttachmentReceipt(cov, true, "out/c.jpg", SHA_A),
            new BiliOutputPlan.AttachmentReceipt(sub, true, "out/s.srt", SHA_B),
            new BiliOutputPlan.AttachmentReceipt(ass, true, "out/a.ass", SHA_B)
        );
        BiliOutputPlan.Result okRes = pv.evaluate(new BiliOutputPlan.MainReceipt(true, SHA_A), allOk, false);
        check(okRes.status() == BiliOutputPlan.Status.COMPLETED && okRes.failed().isEmpty(), "all attachments present -> COMPLETED");
        expectIllegalState(() -> okRes.retryOnlyFailedAttachments(), "retryOnlyFailedAttachments throws when COMPLETED");

        check(pv.evaluate(new BiliOutputPlan.MainReceipt(false, null), List.of(), false).status() == BiliOutputPlan.Status.FAILED,
            "failed main file -> FAILED even with receipts");
        BiliOutputPlan.Result cancelledRes = pv.evaluate(new BiliOutputPlan.MainReceipt(true, SHA_A), List.of(), true);
        check(cancelledRes.status() == BiliOutputPlan.Status.CANCELLED, "cancelled flag -> CANCELLED, never fake completion");
        expectIllegalState(() -> cancelledRes.retryOnlyFailedAttachments(), "cannot run partial retry on CANCELLED result");

        expectIllegal(() -> new BiliOutputPlan.AttachmentReceipt(cov, true, "out/c.jpg", "bad"), "short sha rejected on success receipt");
        expectIllegal(() -> new BiliOutputPlan.AttachmentReceipt(cov, true, "  ", SHA_A), "blank path rejected on success receipt");
        expectIllegal(() -> pv.evaluate(new BiliOutputPlan.MainReceipt(true, SHA_A), List.of(
            new BiliOutputPlan.AttachmentReceipt(cov, true, "out/c1.jpg", SHA_A),
            new BiliOutputPlan.AttachmentReceipt(cov, true, "out/c2.jpg", SHA_A)
        ), false), "duplicate receipt for same attachment rejected");
        check(new BiliOutputPlan.Preview("k", "f.mp4", "mp4", "d", 0L, List.of(), false).sizeLabel().equals("待定"),
            "non-positive size estimate 0 coerced to null and displayed as 待定");
    }

    private static void testSubtitle() {
        List<BiliSubtitle.SubtitleLine> lines = List.of(
            new BiliSubtitle.SubtitleLine(0.12, 2.5, "你好<br>第二行"),
            new BiliSubtitle.SubtitleLine(2.5, 4.0, "<b>粗体</b>{ok}"),
            new BiliSubtitle.SubtitleLine(5.0, 5.0, "倒退时间"),
            new BiliSubtitle.SubtitleLine(-3.0, 1.25, "负起始"),
            new BiliSubtitle.SubtitleLine(6.0, 7.0, "   "),
            new BiliSubtitle.SubtitleLine(59.9995, 60.2, "四舍五入")
        );
        String srt = BiliSubtitle.toSrt(lines);
        check(srt.startsWith("1\n00:00:00,120 --> 00:00:02,500\n你好\n第二行\n\n"), "first subtitle block exact SRT format");
        check(srt.contains("2\n00:00:02,500 --> 00:00:04,000\n粗体｛ok｝"), "HTML stripped and braces fullwidth, index 2");
        check(srt.contains("00:00:05,000 --> 00:00:05,001\n倒退时间"), "to<=from enforces minimal +1ms duration");
        check(srt.contains("00:00:00,000 --> 00:00:01,250\n负起始"), "negative fromSeconds clamped to zero");
        check(srt.contains("00:01:00,000 --> 00:01:00,200\n四舍五入"), "HALF_UP rounding at 59.9995s carries to next minute");
        String[] blocks = srt.trim().split("\n\n");
        check(blocks.length == 5, "5 non-empty subtitle blocks after skipping blank content, got " + blocks.length);
        check(BiliSubtitle.toSrt(List.of()).isEmpty(), "empty input yields empty SRT");
        expectIllegal(() -> BiliSubtitle.ticks(Double.NaN, 3), "NaN seconds rejected");

        check(BiliSubtitle.languageName("zh-CN").equals("中文（简中）"), "zh-CN label");
        check(BiliSubtitle.languageName("zh-TW").equals("中文（繁中）") && BiliSubtitle.languageName("zh-Hant").equals("中文（繁中）"), "traditional Chinese labels");
        check(BiliSubtitle.languageName("zh").equals("中文"), "bare zh label");
        check(BiliSubtitle.languageName("ai-en").equals("英语（自动）") && BiliSubtitle.languageName("ja").equals("日语"), "auto and ja labels");
    }

    private static void testDanmaku() throws Exception {
        String xml = "<?xml version=\"1.0\"?><i><d p=\"1.5,1,25,16711680,1000,0,abc,1\">你好</d>"
            + "<d p=\"bad,1,25,16711680\">畸形行</d>"
            + "<d p=\"2.0,4,25,1193046,1000,0,abc,2\">底部</d>"
            + "<d p=\"3.0,0,25,16711680\">模式非法</d>"
            + "<d p=\"4.0,5,25,16711680\">{注入}</d></i>";
        List<BiliDanmaku.DanmakuItem> items = BiliDanmaku.parseXml(xml);
        check(items.size() == 3, "invalid rows skipped individually while 3 valid rows kept, got " + items.size());
        check(items.get(2).mode() == 5 && items.get(1).mode() == 4, "mode=0 skipped leaving modes 1,4,5");
        check(!items.get(2).text().contains("{") && items.get(2).text().contains("｛"), "brace injection sanitized to fullwidth");

        Path secret = Files.createTempFile("s08-xxe-secret", ".txt");
        Files.writeString(secret, "TOP_SECRET_LOCAL_FILE_CONTENT_987", StandardCharsets.UTF_8);
        String xxe = "<?xml version=\"1.0\"?><!DOCTYPE i [<!ENTITY xxe SYSTEM \"file://" + secret.toUri().getPath() + "\">]><i><d p=\"1,1,25,1\">&xxe;</d></i>";
        try {
            BiliDanmaku.parseXml(xxe);
            throw new AssertionError("XXE DOCTYPE must be rejected with IllegalArgumentException");
        } catch (IllegalArgumentException expected) {
            passed++;
        } finally {
            Files.deleteIfExists(secret);
        }
        try {
            BiliDanmaku.parseXml("<root><d p=\"1,1,25,1\">x</d></root>");
            throw new AssertionError("non-<i> root must be rejected");
        } catch (IllegalArgumentException expected) {
            passed++;
        }

        expectIllegal(() -> new BiliDanmaku.DanmakuItem(-1, 1, 0, "x"), "negative seconds rejected");
        expectIllegal(() -> new BiliDanmaku.DanmakuItem(1, 0, 0, "x"), "mode 0 rejected");
        expectIllegal(() -> BiliDanmaku.toAss(List.of(items.get(0)), 1080, 1920, 30, "t"), "non-listed area percent rejected");
        expectIllegal(() -> BiliDanmaku.toAss(List.of(), 1080, 1920, 50, "t"), "empty items rejected");

        List<BiliDanmaku.DanmakuItem> many = new ArrayList<>();
        for (int i = 0; i < 20; i++) many.add(new BiliDanmaku.DanmakuItem(i * 0.5, i % 6 + 1, 0x123456, "弹幕" + i));
        int prev = 0;
        for (int area : new int[]{10, 25, 50, 75, 100}) {
            String ass = BiliDanmaku.toAss(many, 1080, 1920, area, "测试标题");
            int cnt = dialogueCount(ass);
            int expected = (int) ((20L * area + 99) / 100);
            check(cnt == expected && cnt >= prev, "area " + area + "% monotonic count " + cnt + " expected " + expected);
            prev = cnt;
            check(ass.contains("[Script Info]") && ass.contains("[V4+ Styles]") && ass.contains("[Events]"), "ASS sections present");
        }
        String assColor = BiliDanmaku.toAss(List.of(new BiliDanmaku.DanmakuItem(1.0, 1, 0x123456, "色")), 1920, 1080, 100, "t");
        check(assColor.contains(BS + "c&H563412&"), "BGR color byte order 0x123456 -> &H563412&");
        String assModes = BiliDanmaku.toAss(List.of(
            new BiliDanmaku.DanmakuItem(1, 4, 0, "底"),
            new BiliDanmaku.DanmakuItem(2, 5, 0, "顶"),
            new BiliDanmaku.DanmakuItem(3, 1, 0, "滚")
        ), 1920, 1080, 100, "t");
        check(assModes.contains(BS + "an2") && assModes.contains(BS + "an8") && assModes.contains(BS + "move("),
            "fixed bottom/top alignment and scroll move present");
        check(BiliDanmaku.originalXml("<i></i>").equals("<i></i>"), "originalXml passthrough");
    }
}
