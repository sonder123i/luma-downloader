package app.link.mobile;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/** Decisions shared by the update dialog, settings and foreground notification. */
final class AndroidUpdatePolicy {
    enum SignatureResult {
        MATCH,
        MISMATCH,
        UNREADABLE
    }

    static final class SignerInfo {
        final List<String> signers;
        final List<String> history;
        final boolean multiple;
        final List<String> legacySigners;

        SignerInfo(List<String> signers, List<String> history, boolean multiple, List<String> legacySigners) {
            this.signers = signers;
            this.history = history;
            this.multiple = multiple;
            this.legacySigners = legacySigners;
        }
    }

    private AndroidUpdatePolicy() {}

    /** PackageInstaller still enforces lineage capabilities and the final upgrade policy. */
    static SignatureResult compareSigners(SignerInfo current, SignerInfo incoming) {
        if (current == null || incoming == null) return SignatureResult.UNREADABLE;
        Set<String> mine = cleanSet(current.signers);
        Set<String> next = cleanSet(incoming.signers);
        if (!mine.isEmpty() && !next.isEmpty()) {
            if (current.multiple || incoming.multiple) {
                return current.multiple && incoming.multiple && mine.size() > 1 && mine.equals(next)
                        ? SignatureResult.MATCH : SignatureResult.MISMATCH;
            }
            if (mine.size() != 1 || next.size() != 1) return SignatureResult.MISMATCH;
            String oldSigner = mine.iterator().next();
            String newSigner = next.iterator().next();
            if (oldSigner.equals(newSigner)) return SignatureResult.MATCH;
            List<String> installedHistory = cleanList(current.history);
            if (installedHistory.contains(newSigner)) return SignatureResult.MISMATCH;
            List<String> candidateHistory = cleanList(incoming.history);
            if (candidateHistory.isEmpty()) return SignatureResult.MISMATCH;
            boolean validRotation = candidateHistory.get(candidateHistory.size() - 1).equals(newSigner)
                    && candidateHistory.contains(oldSigner);
            return validRotation ? SignatureResult.MATCH : SignatureResult.MISMATCH;
        }
        // On API 29 / some OEM ROMs getPackageArchiveInfo omits signingInfo; fall back to exact legacy set equality.
        Set<String> fallbackMine = mine.isEmpty() ? cleanSet(current.legacySigners) : mine;
        Set<String> fallbackNext = next.isEmpty() ? cleanSet(incoming.legacySigners) : next;
        if (fallbackMine.isEmpty() || fallbackNext.isEmpty()) return SignatureResult.UNREADABLE;
        return fallbackMine.equals(fallbackNext) ? SignatureResult.MATCH : SignatureResult.MISMATCH;
    }

    private static Set<String> cleanSet(List<String> values) {
        Set<String> result = new HashSet<>();
        if (values == null) return result;
        for (String value : values) {
            if (value != null && !value.trim().isEmpty()) {
                result.add(value);
            }
        }
        return result;
    }

    private static List<String> cleanList(List<String> values) {
        List<String> result = new ArrayList<>();
        if (values == null) return result;
        for (String value : values) {
            if (value != null && !value.trim().isEmpty()) {
                result.add(value);
            }
        }
        return result;
    }

    static boolean shouldPrompt(int version, boolean required, boolean inProgress,
                                int ignored, long remindAt, long now) {
        return required || (!inProgress && version != ignored && now >= remindAt);
    }

    static String permissionMessage(boolean allowed, long elapsedMillis) {
        if (!allowed) return "安装包已保留。请允许微光安装应用，然后重试。";
        if (elapsedMillis < 0 || elapsedMillis > 600_000L)
            return "已获得安装权限，安装包已保留。请点「重试安装」继续。";
        return null;
    }

    static String eta(long total, long done, long bytesPerSecond) {
        if (bytesPerSecond <= 0 || done < 0 || done >= total) return null;
        long seconds = 1 + (total - done - 1) / bytesPerSecond;
        if (seconds < 60) return "约剩 " + seconds + " 秒";
        if (seconds < 3600) return "约剩 " + (seconds + 59) / 60 + " 分钟";
        return "约剩 " + seconds / 3600 + " 小时 " + seconds % 3600 / 60 + " 分钟";
    }
}
