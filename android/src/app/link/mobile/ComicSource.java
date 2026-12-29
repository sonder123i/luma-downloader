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
            while (!cancelled.get() && (held || paused)) {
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
            return held || paused || cancelled.get() || generation != epoch;
        }

        synchronized void track(HttpURLConnection connection, long generation) throws IOException {
            if (interrupted(generation)) throw new IOException("comic request suspended");
            sockets.add(connection);
        }
        synchronized void untrack(HttpURLConnection connection) { sockets.remove(connection); }
        synchronized boolean held() { return held; }
        public boolean isCancelled() { return cancelled.get(); }

        public void check() throws ComicSourceException {
            if (cancelled.get()) throw new ComicSourceException("cancelled", "操作已取消", false);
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

        public PageSpec(int ordinal, String pageId, String url, String sourceId, String workId,
                        String groupId, String chapterId, Integer totalDeclared) {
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

    private static boolean defaultRetryable(String code) {
        return "network_failed".equals(code) || "http_429".equals(code)
                || "search_timeout".equals(code) || "source_unavailable".equals(code);
    }
}
