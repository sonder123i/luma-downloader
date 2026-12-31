package app.link.mobile;

import java.io.IOException;
import java.net.HttpURLConnection;
import java.util.HashSet;
import java.util.List;
import java.util.Collections;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Pure-JVM online comic source contract. No android.* dependencies.
 * Implementations must never fall back to chapter 1 when a chapter is missing.
 */
interface ComicSource {
    String id();
    String displayName();
    String version();
    boolean isDownloadAllowed();
    boolean canHandle(String urlOrId);

    static boolean looksLikeLink(String text) {
        String s = text.trim();
        return s.startsWith("/") || s.contains("\\") || s.contains("://")
                || s.matches("(?is)^[a-z][a-z0-9+.-]*\\s*:.*")
                || s.matches("(?is).*[^\\s/]+\\.[\\p{L}\\p{N}-]+(?:[/:?#].*|$)")
                || s.matches("(?s).*[/#?][^\\s]*=.*");
    }

    List<SearchItem> search(String query, CancelToken cancel) throws ComicSourceException;
    default List<SearchItem> browse(String mode, CancelToken cancel) throws ComicSourceException {
        return Collections.emptyList();
    }
    ComicPlan.Work getCatalog(String workId, CancelToken cancel) throws ComicSourceException;
    List<PageSpec> getPages(String workId, String groupId, String chapterId, CancelToken cancel)
            throws ComicSourceException;
    byte[] fetchPage(PageSpec spec, CancelToken cancel) throws ComicSourceException;

    /**
     * Stream a comic page directly into dest file to avoid whole-image heap buffering (A08).
     * Mock sources may keep implementing fetchPage(); streaming sources override this method.
     */
    default void fetchPageToFile(PageSpec spec, java.io.File dest, CancelToken cancel)
            throws ComicSourceException, IOException {
        byte[] bytes = fetchPage(spec, cancel);
        if (bytes == null || bytes.length == 0) {
            throw new ComicSourceException("page_invalid", "图片内容为空", false);
        }
        java.nio.file.Files.write(dest.toPath(), bytes);
    }

    /** Cooperative cancellation token shared with source network loops. */
    final class CancelToken {
        private final AtomicBoolean cancelled = new AtomicBoolean(false);

        private final HashSet<HttpURLConnection> sockets = new HashSet<>();
        private volatile java.util.function.BooleanSupplier permitted = () -> true;

        void requirePermission(java.util.function.BooleanSupplier policy) {
            permitted = policy;
        }

        private boolean held, paused;
        private long epoch;

        public void cancel() {
            Runnable close = beginCancel();
            if (close != null) close.run();
        }

        /** Marks cancelled immediately and returns any socket disconnect work for off-main execution. */
        Runnable beginCancel() {
            cancelled.set(true);
            HttpURLConnection[] open;
            synchronized (this) {
                epoch++;
                open = sockets.toArray(new HttpURLConnection[0]);
                notifyAll();
            }
            if (open.length == 0) return null;
            return () -> {
                for (HttpURLConnection c : open) {
                    try { c.disconnect(); } catch (RuntimeException ignored) {}
                }
            };
        }

        void setHeld(boolean value) { change(value, true); }
        void setPaused(boolean value) { change(value, false); }

        private void change(boolean value, boolean policy) {
            synchronized (this) {
                if ((policy ? held : paused) == value) return;
                if (policy) held = value; else paused = value;
                if (!value) { notifyAll(); return; }
            }
            interruptRequests();
        }

        private void interruptRequests() {
            HttpURLConnection[] open;
            synchronized (this) {
                epoch++;
                open = sockets.toArray(new HttpURLConnection[0]);
                notifyAll();
            }
            for (HttpURLConnection c : open) {
                try { c.disconnect(); } catch (RuntimeException ignored) {}
            }
        }

        synchronized long awaitRequest() throws ComicSourceException {
            while (!isCancelled() && (held || paused)) {
                try { wait(); }
                catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    throw new ComicSourceException("cancelled", "操作已取消", false);
                }
            }
            check();
            return epoch;
        }

        synchronized boolean interrupted(long generation) {
            return held || paused || isCancelled() || generation != epoch;
        }

        synchronized void track(HttpURLConnection connection, long generation) throws IOException {
            if (interrupted(generation)) throw new IOException("comic request suspended");
            sockets.add(connection);
        }
        synchronized void untrack(HttpURLConnection connection) { sockets.remove(connection); }
        synchronized boolean held() { return held; }
        public boolean isCancelled() { return cancelled.get() || !permitted.getAsBoolean(); }

        public void check() throws ComicSourceException {
            if (isCancelled()) throw new ComicSourceException("cancelled", "操作已取消", false);
        }
    }

    /** Lightweight search result row. */
    final class SearchItem {
        public final String workId, title, author, statusText, description, coverUrl, sourceId;

        public SearchItem(String workId, String title, String author, String statusText,
                          String description, String coverUrl, String sourceId) {
            this.workId = workId;
            this.title = title;
            this.author = author == null ? "" : author;
            this.statusText = statusText == null ? "未知" : statusText;
            this.description = description == null ? "" : description;
            this.coverUrl = coverUrl;
            this.sourceId = sourceId;
        }
    }

    /** Per-page fetch descriptor bound to a chapter identity. */
    final class PageSpec {
        public final int ordinal;
        public final String pageId, url, sourceId, workId, groupId, chapterId;
        public final Integer totalDeclared;
        final String referer;

        public PageSpec(int ordinal, String pageId, String url, String sourceId, String workId,
                        String groupId, String chapterId, Integer totalDeclared) {
            this(ordinal, pageId, url, sourceId, workId, groupId, chapterId, totalDeclared, null);
        }

        PageSpec(int ordinal, String pageId, String url, String sourceId, String workId,
                 String groupId, String chapterId, Integer totalDeclared, String referer) {
            this.referer = referer;
            this.ordinal = ordinal;
            this.pageId = pageId;
            this.url = url;
            this.sourceId = sourceId;
            this.workId = workId;
            this.groupId = groupId;
            this.chapterId = chapterId;
            this.totalDeclared = totalDeclared;
        }
    }
}

/** Typed source error with stable machine-readable code (aligned with Windows error codes). */
class ComicSourceException extends Exception {
    public final String code;
    public final boolean retryable;

    ComicSourceException(String code, String message) {
        this(code, message, defaultRetryable(code), null);
    }

    ComicSourceException(String code, String message, boolean retryable) {
        this(code, message, retryable, null);
    }

    ComicSourceException(String code, String message, boolean retryable, Throwable cause) {
        super(message, cause);
        this.code = code;
        this.retryable = retryable;
    }

    // Never echo transport exception messages: they may contain signed URLs or addresses.
    String networkHint() {
        Throwable cause = getCause();
        for (int i = 0; i < 5 && cause != null; i++, cause = cause.getCause()) {
            if (cause instanceof java.net.SocketTimeoutException)
                return "来源响应超时，请重试或切换漫画源。";
            if (cause instanceof java.net.UnknownHostException)
                return "无法解析来源地址，请检查网络或 DNS 设置。";
            if (cause instanceof java.net.SocketException) {
                String message = String.valueOf(cause.getMessage()).toLowerCase(java.util.Locale.ROOT);
                if (message.contains("reset"))
                    return "连接被重置，请检查当前网络或 VPN 线路，也可切换漫画源。";
            }
        }
        return "网络连接失败，请检查网络后重试。";
    }

    private static boolean defaultRetryable(String code) {
        return "network_failed".equals(code) || "http_429".equals(code)
                || "search_timeout".equals(code) || "source_unavailable".equals(code);
    }
}
