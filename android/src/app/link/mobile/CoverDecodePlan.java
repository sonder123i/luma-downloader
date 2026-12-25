package app.link.mobile;

/**
 * Pure-JVM helpers for bounded cover decoding and byte-budget memory caching.
 * Keeps max-edge sampling and cache byte caps independent from Android UI so they
 * can be verified offline with javac/java.
 */
public final class CoverDecodePlan {
    public static final int MAX_CACHE_BYTES = 16 * 1024 * 1024; // 16 MiB
    public static final int MAX_EDGE_PX = 600;
    public static final int MAX_SOURCE_BYTES = 24 * 1024 * 1024; // 24 MiB compressed cap

    private CoverDecodePlan() {}

    /** Power-of-two downsample factor so decoded max edge is at most maxEdge (or closest power-of-two above half). */
    public static int inSampleSize(int width, int height, int maxEdge) {
        if (width <= 0 || height <= 0) return 1;
        int edge = Math.max(1, maxEdge);
        int longest = Math.max(width, height);
        int sample = 1;
        while (longest / (sample * 2L) >= edge && sample < 64) {
            sample *= 2;
        }
        return sample;
    }

    public static int bitmapByteCost(long byteCount) {
        if (byteCount <= 0) return 1;
        return byteCount > Integer.MAX_VALUE ? Integer.MAX_VALUE : (int) byteCount;
    }

    /** Returns true when reading a stream of already-count bytes plus next chunk stays within compressed cap. */
    public static boolean withinSourceCap(long bytesRead, int nextChunk, int maxBytes) {
        long cap = maxBytes > 0 ? maxBytes : MAX_SOURCE_BYTES;
        return bytesRead + Math.max(0, nextChunk) <= cap;
    }
}
