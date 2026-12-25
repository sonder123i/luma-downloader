package app.link.mobile;

/** Pure-JVM checks for cover cache byte cap and downsampling plan. */
public final class CoverDecodeChecks {
    private static int checks = 0;

    static void check(boolean ok, String msg) {
        checks++;
        if (!ok) throw new AssertionError(msg);
    }

    public static void main(String[] args) {
        check(CoverDecodePlan.MAX_CACHE_BYTES == 16L * 1024L * 1024L, "cache cap is 16 MiB");
        check(CoverDecodePlan.inSampleSize(1200, 1600, 600) == 2, "1200x1600 -> sample 2 (800x1067)");
        check(CoverDecodePlan.inSampleSize(2400, 3200, 600) == 4, "2400x3200 -> sample 4 (600x800)");
        check(CoverDecodePlan.inSampleSize(800, 600, 600) == 1, "800x600 small cover not over-downsampled");
        check(CoverDecodePlan.inSampleSize(0, 100, 600) == 1, "invalid bounds safe sample 1");
        check(CoverDecodePlan.inSampleSize(100000, 100000, 600) <= 64, "huge image sample capped at 64");
        check(CoverDecodePlan.bitmapByteCost(0) == 1, "zero bitmap bytes cost coerced to 1");
        check(CoverDecodePlan.bitmapByteCost(3_200_000L) == 3_200_000, "byte cost uses bytes not count");
        check(CoverDecodePlan.bitmapByteCost(Long.MAX_VALUE) == Integer.MAX_VALUE, "huge byte cost saturates");
        check(CoverDecodePlan.withinSourceCap(23 * 1024 * 1024, 1024 * 1024, CoverDecodePlan.MAX_SOURCE_BYTES),
                "boundary read fits cap");
        check(!CoverDecodePlan.withinSourceCap(24 * 1024 * 1024, 1, CoverDecodePlan.MAX_SOURCE_BYTES),
                "one extra byte beyond cap rejected");
        System.out.println("PASS CoverDecodeChecks " + checks + " checks");
    }
}
