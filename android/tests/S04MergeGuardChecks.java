package app.link.mobile;

import java.util.ArrayList;
import java.util.List;

/** Offline JVM checks for TrackMergeGuard admission and cleanup-order planning. */
final class S04MergeGuardChecks {
    private static int checks = 0;

    private static void check(boolean ok, String msg) {
        checks++;
        if (!ok) throw new AssertionError(msg);
    }

    private static boolean hasText(List<String> list, String... parts) {
        for (String value : list) {
            boolean all = true;
            for (String part : parts) if (!value.contains(part)) all = false;
            if (all) return true;
        }
        return false;
    }

    private static S04MergeGuardChecks.TrackSnapshotBuilder snapshot(String role, String path,
                                                                     long bytes, long expected) {
        return new TrackSnapshotBuilder(role, path, bytes, expected);
    }

    private static final class TrackSnapshotBuilder {
        private final String role;
        private final String path;
        private final long bytes;
        private final long expected;
        private String expectedSha;
        private String actualSha;
        private boolean checkpoint;
        private boolean segmentMeta;
        private boolean ledger = true;
        private String ownerTask = "task-A";
        private String ownerFolder = "task-A";

        TrackSnapshotBuilder(String role, String path, long bytes, long expected) {
            this.role = role;
            this.path = path;
            this.bytes = bytes;
            this.expected = expected;
            this.expectedSha = "sha-" + role;
            this.actualSha = "sha-" + role;
        }

        TrackSnapshotBuilder sha(String expectedSha, String actualSha) {
            this.expectedSha = expectedSha;
            this.actualSha = actualSha;
            return this;
        }

        TrackSnapshotBuilder checkpoint(boolean value) {
            this.checkpoint = value;
            return this;
        }

        TrackSnapshotBuilder segmentMeta(boolean value) {
            this.segmentMeta = value;
            return this;
        }

        TrackSnapshotBuilder ledger(boolean value) {
            this.ledger = value;
            return this;
        }

        TrackSnapshotBuilder owners(String ownerTask, String ownerFolder) {
            this.ownerTask = ownerTask;
            this.ownerFolder = ownerFolder;
            return this;
        }

        TrackMergeGuard.TrackSnapshot build() {
            return new TrackMergeGuard.TrackSnapshot(role, path, bytes, expected,
                    expectedSha, actualSha, checkpoint, segmentMeta, ledger,
                    ownerTask, ownerFolder);
        }
    }

    private static TrackMergeGuard.CleanupDecision cleanup(
            TrackMergeGuard.Stage stage, boolean publishConfirmed, boolean publicExists,
            long publicBytes, long expectedPublishedBytes, String publicPath,
            List<String> candidates, boolean userCancelled) {
        return TrackMergeGuard.cleanupPlan(stage, publishConfirmed, publicExists,
                publicBytes, expectedPublishedBytes, publicPath, candidates,
                "/files/transfers/task-A", userCancelled);
    }

    public static void main(String[] args) {
        final String videoPath = "/files/transfers/task-A/primary";
        final String audioPath = "/files/transfers/task-A/audio";
        final String publicPath = "/sdcard/Download/Link/joined.mp4";
        final TrackMergeGuard.TrackSnapshot videoOk = snapshot("video", videoPath, 1000L, 1000L)
                .build();
        final TrackMergeGuard.TrackSnapshot audioOk = snapshot("audio", audioPath, 500L, 500L)
                .build();

        // 1. Normal dual-track and single-track admission; warning-only paths.
        TrackMergeGuard.Admission normal = TrackMergeGuard.evaluate(videoOk, audioOk, "task-A");
        check(normal.allowed() && normal.blockers().isEmpty() && normal.warnings().isEmpty()
                && !normal.singleTrackMode(), "正常双轨准入通过且无告警");

        TrackMergeGuard.TrackSnapshot singleOk = snapshot("single", videoPath, 1000L, 1000L)
                .build();
        TrackMergeGuard.Admission single = TrackMergeGuard.evaluate(singleOk, null, "task-A");
        check(single.allowed() && single.blockers().isEmpty() && single.singleTrackMode(),
                "single 角色且 audio=null 为单轨模式并通过");

        TrackMergeGuard.TrackSnapshot videoNoSha = snapshot("video", videoPath, 1000L, 1000L)
                .sha("sha-video", null).build();
        TrackMergeGuard.Admission noSha = TrackMergeGuard.evaluate(videoNoSha, audioOk, "task-A");
        check(noSha.allowed() && noSha.blockers().isEmpty()
                && hasText(noSha.warnings(), "仅按长度与完成账本核验"),
                "未重算 SHA 时仅长度+账本核验放行并注明原因");

        TrackMergeGuard.TrackSnapshot videoUnknownLength = snapshot("video", videoPath,
                1000L, -1L).build();
        TrackMergeGuard.Admission unknownLength = TrackMergeGuard.evaluate(
                videoUnknownLength, audioOk, "task-A");
        check(unknownLength.allowed()
                && hasText(unknownLength.warnings(), "预期字节数未知"),
                "预期长度未知时给出告警但不阻断已核验完成轨");

        // 2. Half-finished / sidecar / ledger / length blockers.
        TrackMergeGuard.Admission lengthShort = TrackMergeGuard.evaluate(
                snapshot("video", videoPath, 800L, 1000L).build(), audioOk, "task-A");
        check(!lengthShort.allowed()
                && hasText(lengthShort.blockers(), "video", "字节未齐", "800", "1000"),
                "半成品字节未齐（800/1000）拒绝合并");
        TrackMergeGuard.Admission zeroLength = TrackMergeGuard.evaluate(
                snapshot("video", videoPath, 0L, 1000L).build(), audioOk, "task-A");
        check(!zeroLength.allowed() && hasText(zeroLength.blockers(), "byteLength"),
                "文件缺失/0 字节拒绝合并");
        TrackMergeGuard.Admission negativeLength = TrackMergeGuard.evaluate(
                snapshot("single", videoPath, -1L, 1000L).build(), null, "task-A");
        check(!negativeLength.allowed(), "负长度/缺失单轨文件拒绝");

        TrackMergeGuard.Admission ledgerFalse = TrackMergeGuard.evaluate(
                snapshot("video", videoPath, 1000L, 1000L).ledger(false).build(),
                audioOk, "task-A");
        check(!ledgerFalse.allowed()
                && hasText(ledgerFalse.blockers(), "video", "完成账本未记录", "未下完轨"),
                "账本未完成记录拒绝合并");
        TrackMergeGuard.Admission audioLedgerFalse = TrackMergeGuard.evaluate(
                videoOk, snapshot("audio", audioPath, 500L, 500L).ledger(false).build(),
                "task-A");
        check(!audioLedgerFalse.allowed()
                && hasText(audioLedgerFalse.blockers(), "audio", "完成账本未记录"),
                "音频轨账本未完成同样拒绝");

        TrackMergeGuard.Admission segMeta = TrackMergeGuard.evaluate(
                snapshot("video", videoPath, 1000L, 1000L).segmentMeta(true).build(),
                audioOk, "task-A");
        check(!segMeta.allowed()
                && hasText(segMeta.blockers(), "video", ".seg.meta", "分段"),
                "残留 .seg.meta 拒绝合并");

        TrackMergeGuard.Admission checkpointDefault = TrackMergeGuard.evaluate(
                snapshot("video", videoPath, 1000L, 1000L).checkpoint(true).build(),
                audioOk, "task-A");
        check(!checkpointDefault.allowed()
                && hasText(checkpointDefault.blockers(),
                "存在未完成断点文件，需先核对或清理断点记录", ".checkpoint"),
                "默认残留 .checkpoint 拒绝合并");
        TrackMergeGuard.Admission checkpointAllowed = TrackMergeGuard.evaluate(
                snapshot("video", videoPath, 1000L, 1000L).checkpoint(true).build(),
                audioOk, "task-A", true);
        check(checkpointAllowed.allowed() && checkpointAllowed.blockers().isEmpty()
                && hasText(checkpointAllowed.warnings(), ".checkpoint", "豁免"),
                "allowCheckpointAfterVerifiedComplete=true 时完整核验后仅告警豁免");
        TrackMergeGuard.Admission checkpointNotVerified = TrackMergeGuard.evaluate(
                snapshot("video", videoPath, 1000L, 1000L).checkpoint(true)
                        .ledger(false).build(), audioOk, "task-A", true);
        check(!checkpointNotVerified.allowed()
                && hasText(checkpointNotVerified.blockers(), ".checkpoint"),
                "未完成账本时即使 allowCheckpoint=true 仍拦截");

        // 3. Cross-task ownership: A video + B audio must never be merged.
        TrackMergeGuard.Admission crossTask = TrackMergeGuard.evaluate(videoOk,
                snapshot("audio", audioPath, 500L, 500L).owners("task-B", "task-B").build(),
                "task-A");
        check(!crossTask.allowed()
                && hasText(crossTask.blockers(), "audio", "归属任务不符", "task-B")
                && hasText(crossTask.blockers(), "audio", "暂存目录归属不符", "task-B"),
                "A 视频轨 + B 音频轨跨任务拼接被拦截");
        TrackMergeGuard.Admission badFolder = TrackMergeGuard.evaluate(
                snapshot("video", videoPath, 1000L, 1000L).owners("task-A", "task-B").build(),
                audioOk, "task-A");
        check(!badFolder.allowed()
                && hasText(badFolder.blockers(), "video", "暂存目录归属不符", "ownerFolder"),
                "同一 ownerTask 但目录归属不同也被拦截");
        TrackMergeGuard.Admission wrongCurrent = TrackMergeGuard.evaluate(videoOk, audioOk, "task-B");
        check(!wrongCurrent.allowed()
                && hasText(wrongCurrent.blockers(), "video", "归属任务不符")
                && hasText(wrongCurrent.blockers(), "audio", "归属任务不符"),
                "当前任务不匹配双轨归属被拦截");

        // 4. Equal length but SHA mismatch blocks; role configuration blockers.
        TrackMergeGuard.Admission shaMismatch = TrackMergeGuard.evaluate(
                snapshot("video", videoPath, 1000L, 1000L).sha("aaaa-bbbb", "cccc-dddd").build(),
                audioOk, "task-A");
        check(!shaMismatch.allowed()
                && hasText(shaMismatch.blockers(), "SHA-256 不一致", "aaaa-bbbb", "cccc-dddd"),
                "等长但 SHA 不一致被拦截");
        TrackMergeGuard.Admission shaCaseOk = TrackMergeGuard.evaluate(
                snapshot("video", videoPath, 1000L, 1000L).sha("AAAA-BBBB", "aaaa-bbbb").build(),
                audioOk, "task-A");
        check(shaCaseOk.allowed(), "SHA 大小写归一后一致通过");

        TrackMergeGuard.Admission badVideoRole = TrackMergeGuard.evaluate(
                snapshot("thumbnail", videoPath, 1000L, 1000L).build(), audioOk, "task-A");
        check(!badVideoRole.allowed() && hasText(badVideoRole.blockers(), "角色非法"),
                "非法视频轨角色拒绝");
        TrackMergeGuard.Admission badAudioRole = TrackMergeGuard.evaluate(videoOk,
                snapshot("video", audioPath, 500L, 500L).build(), "task-A");
        check(!badAudioRole.allowed()
                && hasText(badAudioRole.blockers(), "音频轨角色非法", "期望 audio"),
                "audio 轨角色非 audio 拒绝");
        TrackMergeGuard.Admission singleWithAudio = TrackMergeGuard.evaluate(singleOk, audioOk, "task-A");
        check(!singleWithAudio.allowed() && !singleWithAudio.singleTrackMode()
                && hasText(singleWithAudio.blockers(), "single", "audio"),
                "single 模式附带 audio 拒绝且 singleTrackMode=false");
        TrackMergeGuard.Admission videoWithoutAudio = TrackMergeGuard.evaluate(videoOk, null, "task-A");
        check(!videoWithoutAudio.allowed() && !videoWithoutAudio.singleTrackMode()
                && hasText(videoWithoutAudio.blockers(), "缺少 audio"),
                "video 角色不带 audio 拒绝");

        // 5. Five-stage success truth table and resume/cleanup behavior.
        final List<String> candidates = List.of(
                videoPath,
                audioPath,
                publicPath,
                "../other-task/primary",
                "/files/transfers/task-A/../task-B/primary",
                "/files/transfers/task-B/audio",
                "/files/transfers/task-AB/primary",
                "/storage/emulated/0/Download/Link/existing.mp4");
        final List<String> ownedSafe = List.of(videoPath, audioPath);
        TrackMergeGuard.Stage[] stages = TrackMergeGuard.Stage.values();
        check(stages.length == 5, "Stage 枚举包含五个阶段");
        for (TrackMergeGuard.Stage stage : stages) {
            TrackMergeGuard.CleanupDecision d = cleanup(stage, true, true, 1000L, 1000L,
                    publicPath, candidates, false);
            boolean expectedSuccess = stage == TrackMergeGuard.Stage.PUBLISHED_AND_INDEXED;
            check(d.mayReportSuccess() == expectedSuccess,
                    "五阶段真值表：" + stage + " mayReportSuccess=" + expectedSuccess);
            check(d.mustNotDeletePublicOriginal(), "五阶段均恒不删除公共原件：" + stage);
            if (expectedSuccess) {
                check(d.tempFilesToDelete().equals(ownedSafe)
                                && d.keepForResumePaths().isEmpty(),
                        "PUBLISHED_AND_INDEXED 成功后可清理本任务私有暂存");
            } else {
                check(d.tempFilesToDelete().isEmpty()
                                && d.keepForResumePaths().equals(ownedSafe),
                        "未完成阶段 userCancelled=false 仅保留断点不删除：" + stage);
            }
            check(d.refusedPaths().contains(publicPath)
                    && d.refusedPaths().contains("../other-task/primary")
                    && d.refusedPaths().contains("/files/transfers/task-A/../task-B/primary")
                    && d.refusedPaths().contains("/files/transfers/task-B/audio")
                    && d.refusedPaths().contains("/files/transfers/task-AB/primary"),
                    "危险/他任务/公共路径全部 refused：" + stage);
            for (String refused : d.refusedPaths()) {
                check(!d.tempFilesToDelete().contains(refused)
                        && !d.keepForResumePaths().contains(refused),
                        "refused 路径绝不进入删除/保留列表：" + refused);
            }
            for (String safe : ownedSafe) {
                check(!d.refusedPaths().contains(safe), "本任务安全暂存不被拒绝：" + safe);
            }
        }
        TrackMergeGuard.CleanupDecision publishedNotIndexed = cleanup(
                TrackMergeGuard.Stage.PUBLISHED_NOT_INDEXED, true, true, 1000L, 1000L,
                publicPath, candidates, false);
        check(!publishedNotIndexed.mayReportSuccess()
                && publishedNotIndexed.keepForResumePaths().equals(ownedSafe)
                && publishedNotIndexed.tempFilesToDelete().isEmpty(),
                "PUBLISHED_NOT_INDEXED 即使已拷贝成功也不得报成功且保留暂存");
        check(publishedNotIndexed.protectedPublicPaths().contains(publicPath)
                && publishedNotIndexed.protectedPublicPaths()
                .contains("/storage/emulated/0/Download/Link/existing.mp4"),
                "已存在公共目录/同名原件列入 protectedPublicPaths");

        TrackMergeGuard.CleanupDecision notConfirmed = cleanup(
                TrackMergeGuard.Stage.PUBLISHED_AND_INDEXED, false, true, 1000L, 1000L,
                publicPath, candidates, false);
        check(!notConfirmed.mayReportSuccess()
                && notConfirmed.tempFilesToDelete().isEmpty()
                && notConfirmed.keepForResumePaths().equals(ownedSafe),
                "publishConfirmed=false 不得报成功且保留暂存");
        TrackMergeGuard.CleanupDecision missingPublic = cleanup(
                TrackMergeGuard.Stage.PUBLISHED_AND_INDEXED, true, false, 1000L, 1000L,
                publicPath, candidates, false);
        check(!missingPublic.mayReportSuccess()
                && missingPublic.tempFilesToDelete().isEmpty()
                && missingPublic.keepForResumePaths().equals(ownedSafe),
                "公共成品不存在不得报成功且保留暂存");
        TrackMergeGuard.CleanupDecision sizeConflict = cleanup(
                TrackMergeGuard.Stage.PUBLISHED_AND_INDEXED, true, true, 700L, 1000L,
                publicPath, candidates, false);
        check(!sizeConflict.mayReportSuccess(),
                "公共长度与预期不符（外部同名冲突）不得报成功");
        check(sizeConflict.mustNotDeletePublicOriginal()
                && sizeConflict.protectedPublicPaths().contains(publicPath)
                && sizeConflict.refusedPaths().contains(publicPath),
                "同名冲突公共原件列入 protectedPublicPaths 且绝不删除");
        check(sizeConflict.tempFilesToDelete().isEmpty()
                && sizeConflict.keepForResumePaths().equals(ownedSafe),
                "冲突失败阶段保留本任务暂存供重试");
        check(!sizeConflict.protectedPublicPaths().contains(videoPath)
                && !sizeConflict.protectedPublicPaths().contains(audioPath),
                "私有暂存轨不进入公共原件保护列表");

        TrackMergeGuard.CleanupDecision cancelled = cleanup(
                TrackMergeGuard.Stage.BEFORE_JOIN, false, false, 0L, 1000L,
                publicPath, candidates, true);
        check(!cancelled.mayReportSuccess()
                && cancelled.tempFilesToDelete().equals(ownedSafe)
                && cancelled.keepForResumePaths().isEmpty(),
                "userCancelled=true 明确撤销才清理本任务私有暂存");
        check(cancelled.mustNotDeletePublicOriginal()
                && cancelled.refusedPaths().contains(publicPath)
                && !cancelled.tempFilesToDelete().contains(publicPath),
                "用户撤销也不得删除公共目录或越界路径");
        TrackMergeGuard.CleanupDecision cancelledMid = cleanup(
                TrackMergeGuard.Stage.PUBLISHED_NOT_INDEXED, true, true, 1000L, 1000L,
                publicPath, candidates, true);
        check(!cancelledMid.mayReportSuccess()
                && cancelledMid.tempFilesToDelete().equals(ownedSafe)
                && cancelledMid.keepForResumePaths().isEmpty(),
                "未入账阶段用户撤销可清暂存但仍不得报成功");

        System.out.println("PASS " + checks + " S04MergeGuardChecks");
    }
}
