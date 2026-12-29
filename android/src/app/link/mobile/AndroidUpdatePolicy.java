package app.link.mobile;

/** Decisions shared by the update dialog, settings and foreground notification. */
final class AndroidUpdatePolicy {
    private AndroidUpdatePolicy() {}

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
