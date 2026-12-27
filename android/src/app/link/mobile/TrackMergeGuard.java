package app.link.mobile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;

/**
 * Pure-JDK pre-merge track integrity guard and temporary-staging cleanup order
 * planner.
 *
 * <p>Admission evaluates immutable metadata snapshots only; it performs no
 * file IO. Cleanup planning only classifies explicit candidate paths and never
 * deletes anything itself. Public originals are always protected and only
 * paths strictly under the current task's private staging prefix may be
 * scheduled for deletion.</p>
 */
public final class TrackMergeGuard {
    private TrackMergeGuard() {}

    public record TrackSnapshot(String role, String localPathToken, long byteLength,
                                long expectedLength, String expectedSha256Hex,
                                String actualSha256HexOrNull,
                                boolean hasCheckpointSidecar,
                                boolean hasSegmentMetaSidecar,
                                boolean ledgerCompleted, String ownerTaskId,
                                String ownerFolderId) {
        public TrackSnapshot {
            role = requireText(role, "role").toLowerCase(Locale.ROOT);
            localPathToken = requireText(localPathToken, "localPathToken");
            expectedSha256Hex = normalizeHash(expectedSha256Hex);
            actualSha256HexOrNull = normalizeHash(actualSha256HexOrNull);
            if (ownerTaskId == null) throw new IllegalArgumentException("ownerTaskId 不能为空");
            if (ownerFolderId == null) throw new IllegalArgumentException("ownerFolderId 不能为空");
            ownerTaskId = ownerTaskId.trim();
            ownerFolderId = ownerFolderId.trim();
        }
    }

    public record Admission(boolean allowed, List<String> blockers, List<String> warnings,
                            boolean singleTrackMode) {
        public Admission {
            blockers = immutableStrings(blockers, "blockers");
            warnings = immutableStrings(warnings, "warnings");
        }
    }

    public enum Stage {
        BEFORE_JOIN,
        DURING_JOIN,
        JOINED_NOT_PUBLISHED,
        PUBLISHED_NOT_INDEXED,
        PUBLISHED_AND_INDEXED
    }

    public record CleanupDecision(boolean mayReportSuccess,
                                  boolean mustNotDeletePublicOriginal,
                                  List<String> protectedPublicPaths,
                                  List<String> tempFilesToDelete,
                                  List<String> keepForResumePaths,
                                  List<String> refusedPaths) {
        public CleanupDecision {
            protectedPublicPaths = immutableStrings(protectedPublicPaths, "protectedPublicPaths");
            tempFilesToDelete = immutableStrings(tempFilesToDelete, "tempFilesToDelete");
            keepForResumePaths = immutableStrings(keepForResumePaths, "keepForResumePaths");
            refusedPaths = immutableStrings(refusedPaths, "refusedPaths");
        }
    }

    public static Admission evaluate(TrackSnapshot video, TrackSnapshot audioOrNull,
                                     String currentTaskId) {
        return evaluate(video, audioOrNull, currentTaskId, false);
    }

    public static Admission evaluate(TrackSnapshot video, TrackSnapshot audioOrNull,
                                     String currentTaskId,
                                     boolean allowCheckpointAfterVerifiedComplete) {
        List<String> blockers = new ArrayList<>();
        List<String> warnings = new ArrayList<>();
        String taskId = currentTaskId == null ? "" : currentTaskId.trim();
        boolean singleTrackMode = video != null && "single".equals(video.role())
                && audioOrNull == null;
        if (taskId.isEmpty())
            blockers.add("当前任务 ID 为空，无法核对轨道归属");

        if (video == null) {
            blockers.add("video/单轨视频快照为空，无法准入合并");
            return new Admission(false, blockers, warnings, singleTrackMode);
        }

        if (!"video".equals(video.role()) && !"single".equals(video.role())) {
            blockers.add("视频轨角色非法：" + video.role() + "（允许 video 或 single）");
        }
        if (audioOrNull != null) {
            if (!"audio".equals(audioOrNull.role())) {
                blockers.add("音频轨角色非法：" + audioOrNull.role() + "（期望 audio）");
            }
            if ("single".equals(video.role())) {
                blockers.add("单轨模式 single 不应同时提供 audio 轨");
            }
        } else if ("video".equals(video.role())) {
            blockers.add("双轨模式 video 缺少 audio 轨，禁止合并");
        }

        checkOwnership(label(video), video, taskId, blockers);
        evaluateTrack(label(video), video, allowCheckpointAfterVerifiedComplete,
                blockers, warnings);
        if (audioOrNull != null) {
            checkOwnership(label(audioOrNull), audioOrNull, taskId, blockers);
            evaluateTrack(label(audioOrNull), audioOrNull,
                    allowCheckpointAfterVerifiedComplete, blockers, warnings);
        }
        return new Admission(blockers.isEmpty(), blockers, warnings, singleTrackMode);
    }

    /**
     * Classify cleanup at five interruption stages. Success may only be reported
     * when publication is indexed, confirmed, and public bytes match the
     * expected published size. Private staging is kept for resume unless the
     * task has truly succeeded or the user explicitly cancelled.
     */
    public static CleanupDecision cleanupPlan(Stage stage, boolean publishConfirmed,
                                              boolean publicFileExists, long publicBytes,
                                              long expectedPublishedBytes,
                                              String publicPath,
                                              List<String> candidateTempPaths,
                                              String ownedTaskDirPrefix,
                                              boolean userCancelled) {
        if (stage == null) throw new IllegalArgumentException("stage 不能为空");
        boolean mayReportSuccess = stage == Stage.PUBLISHED_AND_INDEXED
                && publishConfirmed && publicFileExists
                && publicBytes == expectedPublishedBytes;
        boolean mustNotDeletePublicOriginal = true;

        LinkedHashSet<String> protectedPublic = new LinkedHashSet<>();
        String publicNorm = normalizePath(publicPath);
        if (publicFileExists && publicNorm != null) protectedPublic.add(publicNorm);
        if (publicFileExists && publicNorm != null && publicBytes != expectedPublishedBytes)
            protectedPublic.add(publicNorm);

        String prefixNorm = normalizePrefix(ownedTaskDirPrefix);
        LinkedHashSet<String> refused = new LinkedHashSet<>();
        List<String> ownedSafe = new ArrayList<>();
        List<String> candidates = candidateTempPaths == null
                ? Collections.<String>emptyList() : candidateTempPaths;
        for (String raw : candidates) {
            if (raw == null || raw.trim().isEmpty()) {
                refused.add(raw == null ? "" : raw);
                continue;
            }
            String cleaned = raw.trim();
            String normalized = normalizePath(cleaned);
            if (normalized == null) {
                refused.add(cleaned);
                continue;
            }
            boolean isPublicPath = (publicNorm != null && normalized.equals(publicNorm))
                    || looksLikePublicPath(normalized);
            if (isPublicPath) {
                refused.add(cleaned);
                if (publicFileExists) protectedPublic.add(normalized);
                continue;
            }
            if (prefixNorm == null || !isStrictlyUnderPrefix(normalized, prefixNorm)) {
                refused.add(cleaned);
                continue;
            }
            ownedSafe.add(normalized);
        }

        boolean mayCleanPrivateTemp = mayReportSuccess || userCancelled;
        List<String> tempDelete = mayCleanPrivateTemp
                ? new ArrayList<>(ownedSafe) : Collections.<String>emptyList();
        List<String> keepResume = mayCleanPrivateTemp
                ? Collections.<String>emptyList() : new ArrayList<>(ownedSafe);
        return new CleanupDecision(mayReportSuccess, mustNotDeletePublicOriginal,
                new ArrayList<>(protectedPublic), tempDelete, keepResume,
                new ArrayList<>(refused));
    }

    private static void checkOwnership(String trackLabel, TrackSnapshot track,
                                       String currentTaskId, List<String> blockers) {
        if (!track.ownerTaskId().equals(currentTaskId)) {
            blockers.add(trackLabel + " 归属任务不符：ownerTaskId=" + track.ownerTaskId()
                    + "，当前任务=" + currentTaskId + "，禁止跨任务拼接");
        }
        if (!track.ownerFolderId().equals(currentTaskId)) {
            blockers.add(trackLabel + " 暂存目录归属不符：ownerFolderId="
                    + track.ownerFolderId() + "，当前任务=" + currentTaskId
                    + "，禁止使用其他任务目录的残留轨");
        }
    }

    private static void evaluateTrack(String trackLabel, TrackSnapshot track,
                                      boolean allowCheckpointAfterVerifiedComplete,
                                      List<String> blockers, List<String> warnings) {
        if (track.byteLength() <= 0L) {
            blockers.add(trackLabel + " 文件不存在或字节数无效（byteLength="
                    + track.byteLength() + "），禁止合并");
        }
        if (track.expectedLength() > 0L && track.byteLength() != track.expectedLength()) {
            blockers.add(trackLabel + " 字节未齐：实际 " + track.byteLength()
                    + " 字节，预期 " + track.expectedLength() + " 字节，禁止合并");
        }
        if (track.expectedLength() <= 0L) {
            warnings.add(trackLabel + " 预期字节数未知（expectedLength="
                    + track.expectedLength() + "），仅按现有长度与完成账本核验");
        }
        if (!track.ledgerCompleted()) {
            blockers.add(trackLabel + " 完成账本未记录该轨核验完成，禁止将未下完轨送入合并");
        }
        if (track.hasSegmentMetaSidecar()) {
            blockers.add(trackLabel + " 仍存在分段元数据 .seg.meta，说明分段下载未正常收尾，禁止合并");
        }

        boolean shaOk = true;
        String expectedSha = track.expectedSha256Hex();
        String actualSha = track.actualSha256HexOrNull();
        if (expectedSha != null && actualSha != null) {
            if (!expectedSha.equals(actualSha)) {
                shaOk = false;
                blockers.add(trackLabel + " SHA-256 不一致：预期 " + expectedSha
                        + "，实际 " + actualSha + "（内容可能被改动或错拼），禁止合并");
            }
        } else if (actualSha == null) {
            warnings.add(trackLabel + " 未提供实际重算 SHA-256，仅按长度与完成账本核验");
        } else if (expectedSha == null) {
            warnings.add(trackLabel + " 未提供预期 SHA-256，仅按长度与完成账本核验");
        }

        if (track.hasCheckpointSidecar()) {
            boolean verifiedComplete = track.ledgerCompleted() && track.byteLength() > 0L
                    && (track.expectedLength() <= 0L
                    || track.byteLength() == track.expectedLength()) && shaOk;
            if (allowCheckpointAfterVerifiedComplete && verifiedComplete) {
                warnings.add(trackLabel + " 完成核验后仍残留 .checkpoint"
                        + "（allowCheckpointAfterVerifiedComplete=true 已豁免），建议清理断点记录");
            } else {
                blockers.add(trackLabel + " 存在未完成断点文件，需先核对或清理断点记录"
                        + "（.checkpoint），禁止合并");
            }
        }
    }

    private static String label(TrackSnapshot track) {
        if ("single".equals(track.role())) return "单轨(single)";
        if ("audio".equals(track.role())) return "音频轨(audio)";
        return "视频轨(video)";
    }

    private static String normalizeHash(String value) {
        if (value == null) return null;
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed.toLowerCase(Locale.ROOT);
    }

    private static String normalizePath(String raw) {
        if (raw == null) return null;
        String value = raw.trim().replace('\\', '/');
        if (value.isEmpty() || value.indexOf('\0') >= 0) return null;
        for (String part : value.split("/", -1)) {
            if ("..".equals(part)) return null;
        }
        return value;
    }

    private static String normalizePrefix(String raw) {
        String normalized = normalizePath(raw);
        if (normalized == null) return null;
        while (normalized.length() > 1 && normalized.endsWith("/"))
            normalized = normalized.substring(0, normalized.length() - 1);
        if (normalized.isEmpty() || "/".equals(normalized)) return null;
        return normalized;
    }

    private static boolean isStrictlyUnderPrefix(String normalizedPath, String normalizedPrefix) {
        if (!normalizedPath.startsWith(normalizedPrefix)) return false;
        if (normalizedPath.length() <= normalizedPrefix.length()) return false;
        if (normalizedPrefix.endsWith("/")) return normalizedPath.length() > normalizedPrefix.length();
        return normalizedPath.charAt(normalizedPrefix.length()) == '/'
                && normalizedPath.length() > normalizedPrefix.length() + 1;
    }

    private static boolean looksLikePublicPath(String normalizedPath) {
        return normalizedPath.startsWith("/sdcard/Download/")
                || normalizedPath.startsWith("/storage/emulated/0/Download/")
                || normalizedPath.startsWith("/Download/");
    }

    private static String requireText(String value, String label) {
        if (value == null || value.trim().isEmpty())
            throw new IllegalArgumentException(label + " 不能为空");
        return value.trim();
    }

    private static List<String> immutableStrings(List<String> values, String label) {
        if (values == null) throw new IllegalArgumentException(label + " 不能为空");
        List<String> copy = new ArrayList<>();
        for (String value : values) {
            if (value == null) throw new IllegalArgumentException(label + " 不能包含空项");
            copy.add(value);
        }
        return Collections.unmodifiableList(copy);
    }
}
