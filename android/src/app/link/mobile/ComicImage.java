package app.link.mobile;

import java.io.*;
import java.util.*;
import java.security.MessageDigest;
import java.util.zip.*;

/** Pure-JVM JPEG/PNG verification and WebP container/frame checks. */
final class ComicImage {
    static final class Info {
        final int width, height;
        final String ext;
        final long size;
        final String sha256;
        Info(int width, int height, String ext, long size, String sha256) {
            this.width = width; this.height = height; this.ext = ext; this.size = size; this.sha256 = sha256;
        }
    }

    static final class BadImage extends IOException {
        final String reason;
        BadImage(String reason) { super(reason); this.reason = reason; }
    }

    private ComicImage() {}

    static Info inspect(File file, long maxPixels) throws IOException {
        if (!file.isFile()) throw new BadImage("missing");
        long len = file.length();
        if (len > 64L * 1024 * 1024) throw new BadImage("oversize");
        // Avoid the growing output buffer and a second full-page allocation per worker.
        byte[] all = new byte[(int) len];
        try (DataInputStream in = new DataInputStream(new BufferedInputStream(new FileInputStream(file)))) {
            in.readFully(all);
            if (in.read() != -1) throw new BadImage("size_changed");
        }
        return inspectBytes(all, maxPixels);
    }

    static Info inspectWithWebp(File file, long maxPixels) throws IOException {
        if (!file.isFile()) throw new BadImage("missing");
        long len = file.length();
        if (len > 64L * 1024 * 1024) throw new BadImage("oversize");
        byte[] all = new byte[(int) len];
        try (DataInputStream in = new DataInputStream(new BufferedInputStream(new FileInputStream(file)))) {
            in.readFully(all);
            if (in.read() != -1) throw new BadImage("size_changed");
        }
        return inspectBytesWithWebp(all, maxPixels);
    }

    static Info inspectBytesWithWebp(byte[] all, long maxPixels) throws IOException {
        if (all.length >= 20 && all[0] == 'R' && all[1] == 'I' && all[2] == 'F' && all[3] == 'F'
                && all[8] == 'W' && all[9] == 'E' && all[10] == 'B' && all[11] == 'P') {
            int len = all.length;
            if (len > 64L * 1024 * 1024) throw new BadImage("oversize");
            if (webpSize(all, 4) != len - 8) throw new BadImage("truncated");
            int[] wh = webpChunks(all, 12, len, false);
            if ((long) wh[0] * wh[1] > maxPixels) throw new BadImage("oversize");
            return new Info(wh[0], wh[1], ".webp", len, sha256(all));
        }
        return inspectBytes(all, maxPixels);
    }

    private static int le24(byte[] b, int p) {
        return (b[p] & 255) | ((b[p + 1] & 255) << 8) | ((b[p + 2] & 255) << 16);
    }

    private static long webpSize(byte[] b, int p) {
        return le24(b, p) | ((b[p + 3] & 255L) << 24);
    }

    // ANMF contains one image, never another animation. Check padding inside each parent.
    private static int[] webpChunks(byte[] b, int start, int end, boolean frame) throws BadImage {
        int w = 0, h = 0;
        int frames = 0;
        long rawAlphaSamples = -1;
        boolean animated = false, animHeader = false, image = false, alpha = false;
        for (int pos = start; pos < end; ) {
            if (end - pos < 8) throw new BadImage("truncated");
            int p = pos + 8;
            long size = webpSize(b, pos + 4);
            long next = p + size + (size & 1);
            if (next > end) throw new BadImage("truncated");
            if ((size & 1) != 0 && b[(int) next - 1] != 0) throw new BadImage("corrupt");
            String tag = new String(b, pos, 4, java.nio.charset.StandardCharsets.US_ASCII);
            if ("VP8X".equals(tag)) {
                if (frame || pos != start || size != 10) throw new BadImage("corrupt");
                animated = (b[p] & 2) != 0;
                w = 1 + le24(b, p + 4);
                h = 1 + le24(b, p + 7);
                if ((long) w * h > 0xffffffffL) throw new BadImage("oversize");
            } else if ("ANIM".equals(tag)) {
                if (!animated || animHeader || size != 6) throw new BadImage("corrupt");
                animHeader = true;
            } else if ("ANMF".equals(tag)) {
                if (!animHeader || size < 16) throw new BadImage("corrupt");
                if (++frames > 512) throw new BadImage("oversize");
                int fw = 1 + le24(b, p + 6), fh = 1 + le24(b, p + 9);
                if (2 * le24(b, p) + fw > w || 2 * le24(b, p + 3) + fh > h)
                    throw new BadImage("corrupt");
                int[] actual = webpChunks(b, p + 16, p + (int) size, true);
                if (actual[0] != fw || actual[1] != fh) throw new BadImage("corrupt");
                image = true;
            } else if ("ALPH".equals(tag)) {
                if (animated || image || alpha || (!frame && pos == start) || size < 2
                        || (b[p] & 0xc0) != 0 || (b[p] & 3) > 1 || (b[p] & 0x30) > 0x10)
                    throw new BadImage("corrupt");
                alpha = true;
                if ((b[p] & 3) == 0) rawAlphaSamples = size - 1;
            } else if ("VP8L".equals(tag) || "VP8 ".equals(tag)) {
                if (animated || image) throw new BadImage("corrupt");
                int iw, ih;
                if ("VP8L".equals(tag)) {
                    // Five-byte header, then at least three flags and five prefix codes (>= 4 bits each).
                    if (alpha || size < 8 || b[p] != 0x2f || (b[p + 4] & 0xe0) != 0) throw new BadImage("corrupt");
                    int first = p + 5;
                    while (first < p + size && b[first] == 0) first++;
                    if (first == p + size) throw new BadImage("corrupt");
                    // At most 40 bits remain. Only subtract-green needs no auxiliary image.
                    if (size <= 10) {
                        int limit = ((int) size - 5) * 8;
                        long stream = 0;
                        for (int n = 0; n < limit; n += 8)
                            stream |= (long) (b[p + 5 + n / 8] & 255) << n;
                        int bitPos = (stream & 7) == 5 ? 3 : 0;
                        if (((stream >>> bitPos++) & 1) != 0) throw new BadImage("corrupt");
                        if (((stream >>> bitPos++) & 1) != 0) {
                            int cacheBits = (int) (stream >>> bitPos) & 15;
                            if (cacheBits == 0 || cacheBits > 11) throw new BadImage("corrupt");
                            bitPos += 4;
                        }
                        if (((stream >>> bitPos++) & 1) != 0) throw new BadImage("corrupt");
                        int pixelBits = 0;
                        for (int i = 0; i < 5; i++) {
                            if (bitPos + 4 > limit) throw new BadImage("corrupt");
                            int header = (int) (stream >>> bitPos);
                            if ((header & 1) == 0) {
                                // Normal code: length descriptors, max-symbol flag and remaining trees.
                                int lengths = 3 * (4 + ((header >>> 1) & 15));
                                if (bitPos + 5 + lengths + 1 + 4 * (4 - i) + pixelBits > limit
                                        || ((stream >>> (bitPos + 5)) & ((1L << lengths) - 1)) == 0)
                                    throw new BadImage("corrupt");
                                break; // Full normal tree decoding belongs to the decoder.
                            }
                            int width = (header & 4) == 0 ? 1 : 8;
                            int symbol = (header >>> 3) & ((1 << width) - 1);
                            // Green has >=280 symbols, RGB companions 256, distance only 40.
                            int alphabet = i == 4 ? 40 : i == 0 ? 280 : 256;
                            if (symbol >= alphabet) throw new BadImage("corrupt");
                            bitPos += 3 + width;
                            if ((header & 2) != 0) {
                                int second = (int) (stream >>> bitPos) & 255;
                                if (second >= alphabet || second == symbol) throw new BadImage("corrupt");
                                bitPos += 8;
                                if (i < 4) pixelBits++;
                            }
                            if (bitPos + pixelBits > limit) throw new BadImage("corrupt");
                        }
                    }
                    int bits = (int) webpSize(b, p + 1);
                    iw = 1 + (bits & 0x3fff);
                    ih = 1 + ((bits >>> 14) & 0x3fff);
                } else {
                    if (size <= 10) throw new BadImage("truncated");
                    int tagBits = le24(b, p), partition = tagBits >>> 5;
                    if ((tagBits & 0x11) != 0x10 || (tagBits & 14) > 6 || partition == 0 || partition >= size - 10
                            || (b[p + 3] & 255) != 0x9d || b[p + 4] != 1 || b[p + 5] != 0x2a)
                        throw new BadImage("corrupt");
                    iw = le24(b, p + 6) & 0x3fff;
                    ih = ((b[p + 8] & 255) | ((b[p + 9] & 63) << 8));
                }
                if (iw == 0 || ih == 0 || (w != 0 && (w != iw || h != ih))) throw new BadImage("corrupt");
                if (rawAlphaSamples >= 0 && rawAlphaSamples != (long) iw * ih) throw new BadImage("corrupt");
                w = iw;
                h = ih;
                image = true;
            } else if (!frame && pos == start) {
                throw new BadImage("corrupt");
            }
            pos = (int) next;
        }
        if (!image) throw new BadImage("truncated");
        return new int[]{w, h};
    }

    static Info inspectBytes(byte[] all, long maxPixels) throws IOException {
        int len = all.length;
        if (len > 64L * 1024 * 1024) throw new BadImage("oversize");
        if (all.length < 4) throw new BadImage("truncated");
        if (all[0] == 'R' && all[1] == 'I' && all[2] == 'F' && all[3] == 'F') throw new BadImage("unsupported");
        if (all[0] == '<') throw new BadImage("html");
        String sha = sha256(all);
        int w, h;
        String ext;
        if (all[0] == (byte) 0x89 && all[1] == 'P' && all[2] == 'N' && all[3] == 'G') {
            int[] wh = checkPng(all, maxPixels);
            w = wh[0]; h = wh[1];
            ext = ".png";
        } else if ((all[0] & 255) == 0xFF && (all[1] & 255) == 0xD8 && (all[2] & 255) == 0xFF) {
            int[] wh = checkJpeg(all, maxPixels);
            w = wh[0]; h = wh[1]; ext = ".jpg";
        } else {
            throw new BadImage("unsupported");
        }
        return new Info(w, h, ext, len, sha);
    }

    private static int[] checkPng(byte[] data, long maxPixels) throws IOException {
        long expectedRawLocal = 0;
        int pos = 8;
        boolean ihdr = false, idat = false, iend = false;
        int w = 0, h = 0;
        while (pos + 12 <= data.length) {
            int len = readBeInt(data, pos);
            if (len < 0 || pos + 12L + len > data.length) throw new BadImage("truncated");
            int ctype = readBeInt(data, pos + 4);
            CRC32 crc = new CRC32();
            crc.update(data, pos + 4, 4 + len);
            int expected = readBeInt(data, pos + 8 + len);
            if ((int) crc.getValue() != expected) throw new BadImage("corrupt");
            if (!ihdr && ctype != 0x49484452) throw new BadImage("corrupt"); // IHDR
            if (ctype == 0x49484452) {
                if (ihdr || len != 13) throw new BadImage("corrupt");
                ihdr = true;
                w = readBeInt(data, pos + 8);
                h = readBeInt(data, pos + 12);
                int depth = data[pos + 16] & 255, color = data[pos + 17] & 255, interlace = data[pos + 20] & 255;
                if (w <= 0 || h <= 0 || (long) w * h > maxPixels) throw new BadImage("oversize");
                int ch = color == 0 || color == 3 ? 1 : color == 2 ? 3 : color == 4 ? 2 : color == 6 ? 4 : -1;
                if (ch < 0 || data[pos + 18] != 0 || data[pos + 19] != 0 || (interlace != 0 && interlace != 1)) throw new BadImage("corrupt");
                boolean depthOk = color == 0 ? (depth == 1 || depth == 2 || depth == 4 || depth == 8 || depth == 16)
                    : color == 3 ? (depth == 1 || depth == 2 || depth == 4 || depth == 8)
                    : (depth == 8 || depth == 16);
                if (!depthOk) throw new BadImage("corrupt");
                expectedRawLocal = expectedRawBytes(w, h, ch * depth, interlace);
            } else if (ctype == 0x49444154) {
                idat = true;
            } else if (ctype == 0x49454e44) {
                if (len != 0 || !idat) throw new BadImage("corrupt");
                iend = true;
                if (pos + 12 != data.length) throw new BadImage("corrupt");
                break;
            }
            pos += 12 + len;
        }
        if (!iend || !idat) throw new BadImage("truncated");
        Inflater inf = new Inflater();
        try {
            // Feed validated IDAT slices directly, without assembling another full page.
            int chunk = 8;
            byte[] buf = new byte[65536];
            long total = 0;
            final long expectedRaw = expectedRawLocal;
            while (!inf.finished()) {
                if (Thread.currentThread().isInterrupted()) throw new java.io.InterruptedIOException("interrupted");
                if (inf.needsInput()) {
                    if (chunk >= pos) throw new BadImage("truncated");
                    int len = readBeInt(data, chunk);
                    if (readBeInt(data, chunk + 4) == 0x49444154 && len > 0) {
                        inf.setInput(data, chunk + 8, len);
                    }
                    chunk += 12 + len;
                    if (inf.needsInput()) continue;
                }
                int n = inf.inflate(buf);
                total += n;
                if (total > expectedRaw) throw new BadImage("corrupt");
                if (inf.needsDictionary() || (n == 0 && !inf.finished() && !inf.needsInput())) throw new BadImage("corrupt");
            }
            if (total != expectedRaw) throw new BadImage("corrupt");
        } catch (DataFormatException e) {
            throw new BadImage("corrupt");
        } finally {
            inf.end();
        }
        return new int[]{w, h};
    }

    private static long expectedRawBytes(int w, int h, int bits, int interlace) {
        int[][] passes = interlace == 0 ? new int[][]{{0,0,1,1}} : new int[][]{
            {0,0,8,8},{4,0,8,8},{0,4,4,8},{2,0,4,4},{0,2,2,4},{1,0,2,2},{0,1,1,2}
        };
        long total = 0;
        for (int[] p : passes) {
            long pw = (w - p[0] + p[2] - 1) / p[2];
            long ph = (h - p[1] + p[3] - 1) / p[3];
            if (pw > 0 && ph > 0) {
                long rowBytes = (pw * bits + 7) / 8;
                total += (rowBytes + 1) * ph;
            }
        }
        return total;
    }

    private static int[] checkJpeg(byte[] d, long maxPixels) throws IOException {
        int pos = 2;
        int w = 0, h = 0;
        boolean scanning = false, completedScan = false;
        int scanBytes = 0;
        while (pos < d.length) {
            int b = d[pos++] & 255;
            if (b != 0xFF) {
                if (!scanning) throw new BadImage("corrupt");
                if (b != ' ' && (b < 9 || b > 13)) scanBytes++;
                continue;
            }
            while (pos < d.length && d[pos] == (byte) 0xFF) pos++;
            if (pos >= d.length) throw new BadImage("truncated");
            int marker = d[pos++] & 255;
            if (marker == 0x00) {
                if (scanning) { scanBytes++; continue; }
                throw new BadImage("corrupt");
            }
            if (marker == 0x01) continue;
            if (marker >= 0xD0 && marker <= 0xD7) {
                if (!scanning) throw new BadImage("corrupt");
                continue;
            }
            if (scanning) {
                if (scanBytes == 0) throw new BadImage("corrupt");
                completedScan = true;
                scanning = false;
            }
            if (marker == 0xD9) {
                if (!completedScan || pos != d.length) throw new BadImage("truncated");
                return new int[]{w, h};
            }
            if (marker == 0xD8) throw new BadImage("corrupt");
            if (pos + 2 > d.length) throw new BadImage("truncated");
            int segLen = ((d[pos] & 255) << 8) | (d[pos + 1] & 255);
            pos += 2;
            if (segLen < 2 || pos + segLen - 2 > d.length) throw new BadImage("truncated");
            if (isSof(marker)) {
                if (segLen < 9) throw new BadImage("corrupt");
                int components = d[pos + 5] & 255;
                if (components == 0 || segLen < 8 + 3 * components) throw new BadImage("corrupt");
                h = ((d[pos + 1] & 255) << 8) | (d[pos + 2] & 255);
                w = ((d[pos + 3] & 255) << 8) | (d[pos + 4] & 255);
                if (w <= 0 || h <= 0) throw new BadImage("corrupt");
                if ((long) w * h > maxPixels) throw new BadImage("oversize");
            } else if (marker == 0xDA) {
                if (w == 0 || segLen < 6) throw new BadImage("corrupt");
                int components = d[pos] & 255;
                if (components == 0 || segLen < 6 + 2 * components) throw new BadImage("corrupt");
                scanning = true;
                scanBytes = 0;
            }
            pos += segLen - 2;
        }
        throw new BadImage("truncated");
    }

    private static boolean isSof(int m) {
        return m == 0xC0 || m == 0xC1 || m == 0xC2 || m == 0xC3 || m == 0xC5 || m == 0xC6 || m == 0xC7
            || m == 0xC9 || m == 0xCA || m == 0xCB || m == 0xCD || m == 0xCE || m == 0xCF;
    }

    private static int readBeInt(byte[] b, int off) {
        return ((b[off] & 255) << 24) | ((b[off + 1] & 255) << 16) | ((b[off + 2] & 255) << 8) | (b[off + 3] & 255);
    }

    private static String sha256(byte[] data) {
        try {
            byte[] d = MessageDigest.getInstance("SHA-256").digest(data);
            StringBuilder sb = new StringBuilder();
            for (byte x : d) sb.append(String.format(Locale.ROOT, "%02x", x & 255));
            return sb.toString();
        } catch (Exception e) { throw new AssertionError(e); }
    }
}
