package app.link.mobile;

import java.io.*;
import java.util.*;
import java.util.function.BooleanSupplier;

/** Signed [old offset, new offset, length] ranges seed the normal resumable transfer. */
final class AndroidUpdateDelta {
    final String baseSha;
    private final List<long[]> ranges;

    private AndroidUpdateDelta(String sha, List<long[]> ranges) {
        this.baseSha = sha;
        this.ranges = ranges;
    }

    static AndroidUpdateDelta parse(Object value, long targetSize) {
        if (!(value instanceof Map<?, ?> map) || !(map.get("baseSha256") instanceof String sha)
                || !sha.matches("[0-9a-f]{64}") || !(map.get("ranges") instanceof List<?> rows)
                || rows.isEmpty() || rows.size() > 4) return null;
        long cursor = 0;
        List<long[]> ranges = new ArrayList<>();
        for (Object row : rows) {
            if (!(row instanceof List<?> r) || r.size() != 3 || !(r.get(0) instanceof Long src)
                    || !(r.get(1) instanceof Long dst) || !(r.get(2) instanceof Long len)
                    || src < 0 || dst < cursor || len <= 0 || len > targetSize - dst) return null;
            cursor = dst + len;
            ranges.add(new long[]{src, dst, len});
        }
        return new AndroidUpdateDelta(sha, ranges);
    }

    List<long[]> seed(File base, File part, long total, BooleanSupplier cancelled) throws IOException {
        List<long[]> segments = new ArrayList<>();
        byte[] buffer = new byte[65536];
        try (RandomAccessFile in = new RandomAccessFile(base, "r");
             RandomAccessFile out = new RandomAccessFile(part, "rw")) {
            out.setLength(total);
            if (ranges.get(0)[1] > 0) segments.add(new long[]{0, ranges.get(0)[1], 0});
            for (int i = 0; i < ranges.size(); i++) {
                long[] r = ranges.get(i);
                if (r[0] > in.length() - r[2]) throw new IOException("旧版本区段超出范围");
                in.seek(r[0]);
                out.seek(r[1]);
                for (long left = r[2]; left > 0;) {
                    if (cancelled.getAsBoolean()) throw new java.util.concurrent.CancellationException();
                    int count = (int) Math.min(left, buffer.length);
                    in.readFully(buffer, 0, count);
                    out.write(buffer, 0, count);
                    left -= count;
                }
                long end = i + 1 < ranges.size() ? ranges.get(i + 1)[1] : total;
                segments.add(new long[]{r[1], end, r[2]});
            }
            out.getFD().sync();
        }
        return segments;
    }
}
