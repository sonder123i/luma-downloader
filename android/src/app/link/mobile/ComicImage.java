package app.link.mobile;

import java.io.*;
import java.util.*;
import java.security.MessageDigest;
import java.util.zip.*;

/** Pure-JVM JPEG/PNG structural & stream verification without Android dependencies. */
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
        byte[] all;
        try (InputStream in = new FileInputStream(file)) {
            java.io.ByteArrayOutputStream bufOut = new java.io.ByteArrayOutputStream();
            byte[] chunk = new byte[65536];
            for (int n; (n = in.read(chunk)) != -1; ) bufOut.write(chunk, 0, n);
            all = bufOut.toByteArray();
        }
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
            int[] wh = checkJpeg(all);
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
        java.io.ByteArrayOutputStream idatBuf = new java.io.ByteArrayOutputStream();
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
                if (!(depth == 8 || depth == 16 || (color == 3 && (depth == 1 || depth == 2 || depth == 4)))) throw new BadImage("corrupt");
                expectedRawLocal = expectedRawBytes(w, h, ch * depth, interlace);
            } else if (ctype == 0x49444154) {
                idat = true;
                idatBuf.write(data, pos + 8, len);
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
            inf.setInput(idatBuf.toByteArray());
            byte[] buf = new byte[65536];
            long total = 0;
            final long expectedRaw = expectedRawLocal;
            while (!inf.finished()) {
                int n = inf.inflate(buf);
                total += n;
                if (total > expectedRaw) throw new BadImage("corrupt");
                if (n == 0 && inf.needsInput() && !inf.finished()) throw new BadImage("corrupt");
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

    private static int[] checkJpeg(byte[] d) throws IOException {
        int pos = 2;
        int w = 0, h = 0;
        boolean sof = false, sos = false;
        int last = -1;
        while (pos < d.length) {
            int b = d[pos++] & 255;
            if (b != 0xFF) {
                if (sos) { last = b; continue; }
                throw new BadImage("corrupt");
            }
            while (pos < d.length && d[pos] == (byte) 0xFF) pos++;
            if (pos >= d.length) throw new BadImage("truncated");
            int marker = d[pos++] & 255;
            if (marker == 0x00) {
                if (sos) { last = 0xFF; continue; }
                throw new BadImage("corrupt");
            }
            if (marker == 0xD9) { last = 0xD9; break; }
            if (marker == 0x01 || (marker >= 0xD0 && marker <= 0xD7)) continue;
            if (pos + 2 > d.length) throw new BadImage("truncated");
            int segLen = ((d[pos] & 255) << 8) | (d[pos + 1] & 255);
            pos += 2;
            if (segLen < 2 || pos + segLen - 2 > d.length) throw new BadImage("truncated");
            if (isSof(marker)) {
                h = ((d[pos + 1] & 255) << 8) | (d[pos + 2] & 255);
                w = ((d[pos + 3] & 255) << 8) | (d[pos + 4] & 255);
                if (w <= 0 || h <= 0) throw new BadImage("corrupt");
                sof = true;
            } else if (marker == 0xDA) {
                sos = true;
            }
            pos += segLen - 2;
        }
        if (!sof || !sos || last != 0xD9 || pos != d.length) throw new BadImage("truncated");
        return new int[]{w, h};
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
