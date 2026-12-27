package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.List;

/** Offline JVM checks for cross-restart attachment receipt ledger and retry planning. */
final class S08AttachLedgerChecks {
    private static int checks = 0;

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

    private static void expectIllegalState(Runnable action, String expectedMessage, String msg) {
        try {
            action.run();
        } catch (IllegalStateException expected) {
            checks++;
            if (expectedMessage != null && !expectedMessage.equals(expected.getMessage()))
                throw new AssertionError(msg + "：异常消息不符，实际=" + expected.getMessage());
            return;
        }
        throw new AssertionError(msg + "：未抛出 IllegalStateException");
    }

    private static String b64(String value) {
        return Base64.getUrlEncoder().withoutPadding()
                .encodeToString(value.getBytes(StandardCharsets.UTF_8));
    }

    public static void main(String[] args) {
        final String shaMain = "a".repeat(64);
        final String shaCover = "b".repeat(64);
        final String shaZh = "c".repeat(64);
        final String shaEn = "d".repeat(64);
        final String shaAss = "e".repeat(64);
        final AttachmentReceiptLedger.MainFile main = new AttachmentReceiptLedger.MainFile(
                "BV1TEST:101", "downloads/BV1TEST/101.mp4", shaMain, true);
        final AttachmentReceiptLedger.Attachment cover = new AttachmentReceiptLedger.Attachment(
                "cover", "封面", "attachments/cover.jpg");
        final AttachmentReceiptLedger.Attachment zh = new AttachmentReceiptLedger.Attachment(
                "sub:zh-CN", "字幕(zh-CN)", "attachments/zh-CN.srt");
        final AttachmentReceiptLedger.Attachment en = new AttachmentReceiptLedger.Attachment(
                "sub:en", "字幕(en)", "attachments/en.srt");
        final AttachmentReceiptLedger.Attachment ass = new AttachmentReceiptLedger.Attachment(
                "danmaku:ass", "弹幕(ASS)", "attachments/danmaku.ass");

        // 1. Round 1 main + cover + zh success, en failed, ASS transcode cancelled.
        AttachmentReceiptLedger ledger = new AttachmentReceiptLedger();
        ledger.setMainFile(main);
        ledger.registerAttachment(cover);
        ledger.registerAttachment(zh);
        ledger.registerAttachment(en);
        ledger.registerAttachment(ass);
        ledger.recordReceipt(AttachmentReceiptLedger.Receipt.success(
                "cover", "attachments/cover.jpg", shaCover));
        ledger.recordReceipt(AttachmentReceiptLedger.Receipt.success(
                "sub:zh-CN", "attachments/zh-CN.srt", shaZh));
        ledger.recordFailure("sub:en", "HTTP_TIMEOUT");
        ledger.recordTranscodeResult(ass, true, true, "attachments/danmaku.ass", shaAss);
        check(ledger.state("cover") == AttachmentReceiptLedger.State.SUCCESS
                && ledger.state("sub:zh-CN") == AttachmentReceiptLedger.State.SUCCESS
                && ledger.state("sub:en") == AttachmentReceiptLedger.State.FAILED
                && ledger.state("danmaku:ass") == AttachmentReceiptLedger.State.FAILED,
                "第 1 轮附件状态：封面/中文字幕成功，英文字幕失败，ASS 转码取消失败");
        check("转码已取消".equals(ledger.failureReason("danmaku:ass"))
                && ledger.receiptSha256("danmaku:ass") == null
                && ledger.receiptPath("danmaku:ass") == null,
                "取消转码即使 success=true 也强制 FAILED 且清空回执");
        check(ledger.summarize() == AttachmentReceiptLedger.OverallStatus.PARTIAL_SUCCESS,
                "主文件成功 + 失败附件 => PARTIAL_SUCCESS");
        check(ledger.retryPlan().equals(List.of(en, ass)),
                "retryPlan 只含失败/未成功附件（英文字幕、ASS），不含主文件/成功项");
        check(ledger.pendingOrFailedKeys().equals(List.of("sub:en", "danmaku:ass")),
                "pendingOrFailedKeys 与 retryPlan 对齐");
        check(ledger.successCount() == 2 && ledger.failedCount() == 2
                && ledger.pendingCount() == 0 && ledger.registeredCount() == 4,
                "第 1 轮附件计数");
        final String mainShaBefore = ledger.mainFile().sha256Hex();
        final List<String> round1Lines = ledger.toLines();

        // 2. Cold-start restore from serialized lines (new ledger instance).
        AttachmentReceiptLedger restored = AttachmentReceiptLedger.fromLines(round1Lines);
        check(restored.mainFile() != null && restored.mainFile().equals(main)
                && restored.mainFile().verified()
                && mainShaBefore.equals(restored.mainFile().sha256Hex()),
                "冷启恢复主文件记录与 sha256 完全一致");
        check(restored.summarize() == AttachmentReceiptLedger.OverallStatus.PARTIAL_SUCCESS,
                "冷启恢复后仍为 PARTIAL_SUCCESS");
        check(restored.state("cover") == AttachmentReceiptLedger.State.SUCCESS
                && restored.state("sub:zh-CN") == AttachmentReceiptLedger.State.SUCCESS
                && restored.state("sub:en") == AttachmentReceiptLedger.State.FAILED
                && restored.state("danmaku:ass") == AttachmentReceiptLedger.State.FAILED,
                "冷启恢复所有附件状态");
        check(shaCover.equals(restored.receiptSha256("cover"))
                && "attachments/cover.jpg".equals(restored.receiptPath("cover")),
                "冷启恢复成功附件回执 sha/path");
        check("HTTP_TIMEOUT".equals(restored.failureReason("sub:en"))
                && "转码已取消".equals(restored.failureReason("danmaku:ass")),
                "冷启恢复失败原因码");
        check(restored.retryPlan().equals(List.of(en, ass))
                && restored.pendingOrFailedKeys().equals(List.of("sub:en", "danmaku:ass")),
                "冷启后只补英文字幕与弹幕 ASS 两项，封面/中文字幕不重下");
        check(restored.successCount() == 2 && restored.failedCount() == 2,
                "冷启恢复成功/失败计数");

        restored.recordReceipt(AttachmentReceiptLedger.Receipt.success(
                "sub:en", "attachments/en.srt", shaEn));
        check(restored.summarize() == AttachmentReceiptLedger.OverallStatus.PARTIAL_SUCCESS,
                "补下英文字幕后 ASS 仍失败，保持 PARTIAL_SUCCESS");
        restored.recordTranscodeResult(ass, true, false, "attachments/danmaku.ass", shaAss);
        check(restored.summarize() == AttachmentReceiptLedger.OverallStatus.COMPLETED,
                "两项补下成功后 summarize 变 COMPLETED");
        restored.markPublished();
        check(restored.isPublished()
                && restored.summarize() == AttachmentReceiptLedger.OverallStatus.COMPLETED,
                "markPublished 后 COMPLETED 且已发布标记");
        check(restored.retryPlan().isEmpty() && restored.pendingOrFailedKeys().isEmpty(),
                "全部成功后再重试 retryPlan 为空");
        check(mainShaBefore.equals(restored.mainFile().sha256Hex())
                && restored.successCount() == 4 && restored.failedCount() == 0,
                "主文件 sha256 始终未变，4 附件全部成功");
        AttachmentReceiptLedger republished = AttachmentReceiptLedger.fromLines(restored.toLines());
        check(republished.isPublished()
                && republished.summarize() == AttachmentReceiptLedger.OverallStatus.COMPLETED
                && mainShaBefore.equals(republished.mainFile().sha256Hex()),
                "完成态与 published 标记再次往返一致");

        // 3. Main file unverified/missing is always NOT_READY; main digest lock.
        AttachmentReceiptLedger noMain = new AttachmentReceiptLedger();
        check(noMain.summarize() == AttachmentReceiptLedger.OverallStatus.NOT_READY
                && noMain.summarize(true) == AttachmentReceiptLedger.OverallStatus.NOT_READY,
                "无主文件 NOT_READY");
        AttachmentReceiptLedger unverified = new AttachmentReceiptLedger();
        unverified.setMainFile(new AttachmentReceiptLedger.MainFile(
                "ep-1", "downloads/ep-1.mp4", shaMain, false));
        unverified.registerAttachment(cover);
        unverified.recordReceipt(AttachmentReceiptLedger.Receipt.success(
                "cover", "attachments/cover.jpg", shaCover));
        check(unverified.summarize() == AttachmentReceiptLedger.OverallStatus.NOT_READY
                && unverified.summarize(true) == AttachmentReceiptLedger.OverallStatus.NOT_READY,
                "主文件未 verified 时附件全成功也返回 NOT_READY，不假完成");
        expectIllegalState(unverified::markPublished, null, "NOT_READY 禁止 markPublished");

        AttachmentReceiptLedger lock = new AttachmentReceiptLedger();
        lock.setMainFile(main);
        lock.setMainFile(main); // same verified sha: idempotent
        check(lock.mainFile().sha256Hex().equals(shaMain) && lock.mainFile().verified(),
                "verified 主文件相同 sha 重复 set 幂等");
        lock.setMainFile(new AttachmentReceiptLedger.MainFile(
                "BV1TEST:101", "downloads/other.mp4", shaMain, false));
        check(lock.mainFile().verified() && lock.mainFile().sha256Hex().equals(shaMain),
                "相同 sha 不会把 verified 主文件降级为未验证");
        final String otherSha = "f".repeat(64);
        expectIllegalState(() -> lock.setMainFile(new AttachmentReceiptLedger.MainFile(
                "BV1TEST:101", "downloads/other.mp4", otherSha, true)),
                "主文件成品摘要已锁定，拒绝覆盖不同成品",
                "已锁定主文件摘要拒绝不同 sha256");
        check(lock.mainFile().sha256Hex().equals(shaMain),
                "拒绝覆盖后主文件摘要保持不变");
        AttachmentReceiptLedger replaceUnverified = new AttachmentReceiptLedger();
        replaceUnverified.setMainFile(new AttachmentReceiptLedger.MainFile(
                "ep", "p.mp4", shaMain, false));
        replaceUnverified.setMainFile(new AttachmentReceiptLedger.MainFile(
                "ep", "p.mp4", otherSha, true));
        check(replaceUnverified.mainFile().sha256Hex().equals(otherSha)
                && replaceUnverified.mainFile().verified(),
                "未 verified 主文件允许替换为已核验新摘要");
        expectIllegalArgument(() -> new AttachmentReceiptLedger.MainFile(
                "ep", "p.mp4", "A".repeat(64), true), "MainFile 大写 sha 拒绝");
        expectIllegalArgument(() -> new AttachmentReceiptLedger.MainFile(
                "ep", "p.mp4", "abc", true), "MainFile 非 64 位 sha 拒绝");
        expectIllegalArgument(() -> new AttachmentReceiptLedger.MainFile(
                " ", "p.mp4", shaMain, true), "MainFile 空分集键拒绝");
        expectIllegalArgument(() -> new AttachmentReceiptLedger.MainFile(
                "ep", " ", shaMain, true), "MainFile 空相对路径拒绝");

        // 4. Receipt validation, status state machine, duplicate success idempotency.
        expectIllegalArgument(() -> new AttachmentReceiptLedger.Receipt(
                "cover", true, shaCover, "  "), "成功回执空 path 抛异常");
        expectIllegalArgument(() -> new AttachmentReceiptLedger.Receipt(
                "cover", true, "not-a-sha", "attachments/cover.jpg"),
                "成功回执非法 sha 抛异常");
        AttachmentReceiptLedger.Receipt noShaReceipt = new AttachmentReceiptLedger.Receipt(
                "cover", true, null, "attachments/cover.jpg");
        check(noShaReceipt.success() && noShaReceipt.sha256OrNull() == null,
                "成功回执 sha 可空仍记为成功来源");
        expectIllegalArgument(() -> new AttachmentReceiptLedger.Attachment(
                " ", "封面", "cover.jpg"), "Attachment 空 key 拒绝");
        expectIllegalArgument(() -> new AttachmentReceiptLedger.Attachment(
                "cover", " ", "cover.jpg"), "Attachment 空显示名拒绝");

        AttachmentReceiptLedger stateMachine = new AttachmentReceiptLedger();
        stateMachine.setMainFile(main);
        stateMachine.registerAttachment(cover);
        stateMachine.registerAttachment(en);
        check(stateMachine.summarize() == AttachmentReceiptLedger.OverallStatus.IN_PROGRESS
                && stateMachine.summarize(true) == AttachmentReceiptLedger.OverallStatus.PARTIAL_SUCCESS,
                "主文件就绪+PENDING：实时 IN_PROGRESS，batchFinished=true 为 PARTIAL_SUCCESS");
        stateMachine.recordReceipt("cover", true, null, "attachments/cover.jpg");
        check(stateMachine.state("cover") == AttachmentReceiptLedger.State.SUCCESS
                && stateMachine.receiptSha256("cover") == null
                && stateMachine.summarize() == AttachmentReceiptLedger.OverallStatus.IN_PROGRESS,
                "成功回执 sha 可空记成功；仍有 PENDING 时 IN_PROGRESS");
        stateMachine.recordFailure("sub:en", "NETWORK");
        check(stateMachine.summarize() == AttachmentReceiptLedger.OverallStatus.PARTIAL_SUCCESS
                && stateMachine.summarize(true) == AttachmentReceiptLedger.OverallStatus.PARTIAL_SUCCESS,
                "存在 FAILED 时优先 PARTIAL_SUCCESS");
        AttachmentReceiptLedger onlyMain = new AttachmentReceiptLedger();
        onlyMain.setMainFile(main);
        check(onlyMain.summarize() == AttachmentReceiptLedger.OverallStatus.COMPLETED,
                "仅 verified 主文件、0 附件也可 COMPLETED");

        AttachmentReceiptLedger duplicate = new AttachmentReceiptLedger();
        duplicate.setMainFile(main);
        duplicate.registerAttachment(cover);
        duplicate.recordReceipt(AttachmentReceiptLedger.Receipt.success(
                "cover", "attachments/cover.jpg", shaCover));
        duplicate.recordReceipt(AttachmentReceiptLedger.Receipt.success(
                "cover", "attachments/cover.jpg", shaCover));
        duplicate.recordReceipt(AttachmentReceiptLedger.Receipt.failure("cover"));
        duplicate.recordFailure("cover", "SHOULD_NOT_OVERWRITE");
        check(duplicate.state("cover") == AttachmentReceiptLedger.State.SUCCESS
                && shaCover.equals(duplicate.receiptSha256("cover"))
                && "attachments/cover.jpg".equals(duplicate.receiptPath("cover"))
                && duplicate.successCount() == 1 && duplicate.retryPlan().isEmpty()
                && duplicate.summarize() == AttachmentReceiptLedger.OverallStatus.COMPLETED,
                "同 key 重复成功幂等，后续失败回调不擦除已有成功回执");
        AttachmentReceiptLedger.Attachment coverNew = new AttachmentReceiptLedger.Attachment(
                "cover", "新封面", "attachments/cover-new.jpg");
        duplicate.registerAttachment(coverNew);
        check(duplicate.attachment("cover").equals(coverNew)
                && duplicate.state("cover") == AttachmentReceiptLedger.State.SUCCESS
                && shaCover.equals(duplicate.receiptSha256("cover"))
                && "attachments/cover.jpg".equals(duplicate.receiptPath("cover")),
                "同 key 重复登记更新元数据但保留已有成功回执");
        AttachmentReceiptLedger unknown = new AttachmentReceiptLedger();
        expectIllegalArgument(() -> unknown.recordReceipt(AttachmentReceiptLedger.Receipt.success(
                "missing", "p", shaCover)), "未登记附件回执拒绝");

        // 5. Cancelled batch / uncancel retry resets only non-success, keeps receipts.
        AttachmentReceiptLedger cancelLedger = new AttachmentReceiptLedger();
        cancelLedger.setMainFile(main);
        cancelLedger.registerAttachment(cover);
        cancelLedger.registerAttachment(zh);
        cancelLedger.registerAttachment(en);
        cancelLedger.recordReceipt(AttachmentReceiptLedger.Receipt.success(
                "cover", "attachments/cover.jpg", shaCover));
        cancelLedger.recordFailure("sub:zh-CN", "NETWORK");
        cancelLedger.cancelBatch();
        check(cancelLedger.isCancelled()
                && cancelLedger.summarize() == AttachmentReceiptLedger.OverallStatus.CANCELLED
                && cancelLedger.summarize(true) == AttachmentReceiptLedger.OverallStatus.CANCELLED,
                "cancelBatch 后 summarize 恒为 CANCELLED 不报 COMPLETED");
        expectIllegalState(cancelLedger::markPublished, null, "取消批次禁止 markPublished");
        check(cancelLedger.retryPlan().equals(List.of(zh, en))
                && shaCover.equals(cancelLedger.receiptSha256("cover")),
                "取消保留封面成功回执，只补未成功附件");
        cancelLedger.uncancelForRetry();
        check(!cancelLedger.isCancelled()
                && cancelLedger.state("cover") == AttachmentReceiptLedger.State.SUCCESS
                && shaCover.equals(cancelLedger.receiptSha256("cover"))
                && "attachments/cover.jpg".equals(cancelLedger.receiptPath("cover")),
                "uncancelForRetry 复位取消且保留已成功附件回执");
        check(cancelLedger.state("sub:zh-CN") == AttachmentReceiptLedger.State.PENDING
                && cancelLedger.failureReason("sub:zh-CN") == null
                && cancelLedger.state("sub:en") == AttachmentReceiptLedger.State.PENDING
                && cancelLedger.summarize() == AttachmentReceiptLedger.OverallStatus.IN_PROGRESS,
                "uncancelForRetry 将非成功项复位 PENDING 并清失败原因，不假完成");
        check(cancelLedger.retryPlan().equals(List.of(zh, en)),
                "新一轮 retryPlan 只补未成功的两项");
        cancelLedger.recordReceipt(AttachmentReceiptLedger.Receipt.success(
                "sub:zh-CN", "attachments/zh-CN.srt", shaZh));
        cancelLedger.recordReceipt(AttachmentReceiptLedger.Receipt.success(
                "sub:en", "attachments/en.srt", shaEn));
        cancelLedger.markPublished();
        check(cancelLedger.summarize() == AttachmentReceiptLedger.OverallStatus.COMPLETED
                && cancelLedger.retryPlan().isEmpty(), "补下全部成功后完成");

        // 6. Transcode guard and failure sanitization.
        AttachmentReceiptLedger transcode = new AttachmentReceiptLedger();
        transcode.setMainFile(main);
        AttachmentReceiptLedger.Attachment mp3 = new AttachmentReceiptLedger.Attachment(
                "audio:mp3", "MP3", "attachments/audio.mp3");
        transcode.recordTranscodeResult(mp3, true, true, "attachments/audio.mp3", shaAss);
        check(transcode.registeredCount() == 1
                && transcode.state("audio:mp3") == AttachmentReceiptLedger.State.FAILED
                && "转码已取消".equals(transcode.failureReason("audio:mp3"))
                && transcode.retryPlan().equals(List.of(mp3))
                && transcode.summarize() == AttachmentReceiptLedger.OverallStatus.PARTIAL_SUCCESS
                && transcode.mainFile().equals(main),
                "取消转码强制 FAILED 且主文件不受影响、进入只补列表");
        transcode.recordTranscodeResult(mp3, false, false, null, null);
        check(transcode.state("audio:mp3") == AttachmentReceiptLedger.State.FAILED
                && "转码失败".equals(transcode.failureReason("audio:mp3")),
                "非取消转码失败记 FAILED 原因");
        expectIllegalArgument(() -> transcode.recordTranscodeResult(
                mp3, true, false, " ", shaAss), "转码成功回执 path 空抛异常");
        transcode.recordTranscodeResult(mp3, true, false, "attachments/audio.mp3", shaAss);
        check(transcode.state("audio:mp3") == AttachmentReceiptLedger.State.SUCCESS
                && transcode.summarize() == AttachmentReceiptLedger.OverallStatus.COMPLETED
                && transcode.retryPlan().isEmpty(), "转码成功后 COMPLETED 且不再补下");

        AttachmentReceiptLedger sanitize = new AttachmentReceiptLedger();
        sanitize.registerAttachment(en);
        sanitize.recordFailure("sub:en",
                "https://cdn.example.invalid/private/secret?token=placeholder");
        String urlReason = sanitize.failureReason("sub:en");
        check("FAILED".equals(urlReason) && !urlReason.contains("cdn.example")
                && !urlReason.contains("token") && !urlReason.contains("http"),
                "失败原因不保存原始 URL/查询参数");
        sanitize.recordFailure("sub:en",
                "java.lang.IllegalStateException: boom\n\tat a.b.C(Secret.java:1)");
        String stackReason = sanitize.failureReason("sub:en");
        check(!stackReason.contains("\n") && stackReason.length() <= 48
                && stackReason.contains("IllegalStateException"),
                "失败原因不保存换行长堆栈并截断为脱敏码");

        // 7. Cold-start corruption tolerance and Base64 field escaping.
        AttachmentReceiptLedger corrupted = new AttachmentReceiptLedger();
        corrupted.setMainFile(main);
        corrupted.registerAttachment(cover);
        corrupted.registerAttachment(zh);
        corrupted.recordReceipt(AttachmentReceiptLedger.Receipt.success(
                "cover", "attachments/cover.jpg", shaCover));
        corrupted.recordFailure("sub:zh-CN", "NETWORK");
        List<String> damagedLines = new ArrayList<>(corrupted.toLines());
        damagedLines.add(0, "\uFEFF");
        damagedLines.add("   ");
        damagedLines.add("# comment line");
        damagedLines.add("garbage not a ledger line");
        damagedLines.add("att=%%%\t" + b64("x") + "\t" + b64("p") + "\tSUCCESS\t\t\t");
        damagedLines.add("att=" + b64("broken") + "\tmissing-fields");
        damagedLines.add("att=" + b64("broken2") + "\t" + b64("坏") + "\t" + b64("p")
                + "\tNOPE\t\t\t");
        damagedLines.add("main=badbadbad");
        damagedLines.add("version=2");
        damagedLines.add("unknown=value");
        AttachmentReceiptLedger tolerant = AttachmentReceiptLedger.fromLines(damagedLines);
        check(tolerant.mainFile() != null && tolerant.mainFile().sha256Hex().equals(shaMain),
                "损坏/注释/坏版本行不破坏有效主文件记录");
        check(tolerant.state("cover") == AttachmentReceiptLedger.State.SUCCESS
                && shaCover.equals(tolerant.receiptSha256("cover"))
                && tolerant.state("sub:zh-CN") == AttachmentReceiptLedger.State.FAILED
                && "NETWORK".equals(tolerant.failureReason("sub:zh-CN")),
                "损坏行被跳过，其余有效附件记录继续解析");
        check(tolerant.registeredCount() == 2
                && tolerant.summarize() == AttachmentReceiptLedger.OverallStatus.PARTIAL_SUCCESS,
                "损坏行不产生额外附件或状态异常");

        String invalidMainText = "version=1\ncancelled=0\n"
                + "main=" + b64("ep-x") + "\t" + b64("ep-x.mp4") + "\t"
                + b64("not-a-valid-sha256") + "\t1\n"
                + "att=" + b64("cover") + "\t" + b64("封面") + "\t"
                + b64("cover.jpg") + "\tSUCCESS\t" + b64(shaCover) + "\t"
                + b64("cover.jpg") + "\t" + b64("") + "\n";
        AttachmentReceiptLedger badMain = AttachmentReceiptLedger.fromLines(
                Arrays.asList(invalidMainText.split("\n", -1)));
        check(badMain.mainFile() == null
                && badMain.summarize() == AttachmentReceiptLedger.OverallStatus.NOT_READY
                && badMain.state("cover") == AttachmentReceiptLedger.State.SUCCESS
                && shaCover.equals(badMain.receiptSha256("cover")),
                "非法主文件 sha256 记录被忽略视为未验证，有效附件仍恢复");

        List<String> versionMismatch = new ArrayList<>(corrupted.toLines());
        versionMismatch.set(0, "version=2");
        AttachmentReceiptLedger v2 = AttachmentReceiptLedger.fromLines(versionMismatch);
        check(v2.mainFile() != null && v2.state("cover") == AttachmentReceiptLedger.State.SUCCESS
                && v2.state("sub:zh-CN") == AttachmentReceiptLedger.State.FAILED,
                "版本行不符仅跳过版本行，其他有效行继续解析");

        check(AttachmentReceiptLedger.fromLines(null).registeredCount() == 0
                && AttachmentReceiptLedger.fromLines(null).summarize()
                == AttachmentReceiptLedger.OverallStatus.NOT_READY,
                "null 行列表安全返回空账本");
        AttachmentReceiptLedger emptyParts = AttachmentReceiptLedger.fromLines(
                Arrays.asList("", "  ", "# only comment", "version=1", "main=", "att="));
        check(emptyParts.registeredCount() == 0 && emptyParts.mainFile() == null,
                "空/缺字段行安全跳过不崩溃");

        AttachmentReceiptLedger.Attachment weird = new AttachmentReceiptLedger.Attachment(
                "sub:\tzh\nCN", "字幕\t(zh)\n第二行", "附件/子 目录/a\tb\nc.srt");
        AttachmentReceiptLedger rich = new AttachmentReceiptLedger();
        rich.setMainFile(main);
        rich.registerAttachment(weird);
        rich.recordReceipt(AttachmentReceiptLedger.Receipt.success(
                "sub:\tzh\nCN", "附件/子 目录/a\tb\nc.srt", shaZh));
        AttachmentReceiptLedger richBack = AttachmentReceiptLedger.fromLines(rich.toLines());
        check(richBack.attachment("sub:\tzh\nCN") != null
                && richBack.attachment("sub:\tzh\nCN").equals(weird)
                && richBack.state("sub:\tzh\nCN") == AttachmentReceiptLedger.State.SUCCESS
                && "附件/子 目录/a\tb\nc.srt".equals(richBack.receiptPath("sub:\tzh\nCN"))
                && shaZh.equals(richBack.receiptSha256("sub:\tzh\nCN")),
                "Base64 URL 无填充编码保护含制表符/换行字段往返不破坏格式");

        System.out.println("PASS " + checks + " S08AttachLedgerChecks");
    }
}
