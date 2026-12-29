package app.link.mobile;

import java.io.File;
import java.io.IOException;
import java.io.RandomAccessFile;

/**
 * Production integrity verifier for single-file media before publication (A03).
 * Keeps exact single-file media size separate from the Pan "expected" Intent
 * extra, never treats DASH estimatedBytes as an exact size, and validates MP4
 * top-level box structure in O(boxes) without loading the file into memory.
 */
public final class SingleFileIntegrity {
    private static final int MAX_TOP_LEVEL_BOXES = 4096;

    private SingleFileIntegrity() {}

    /**
     * Returns the server-declared exact byte size ONLY for non-DASH single-file
     * streams (audio == null && size > 0). Returns -1 for DASH or unknown size.
     */
    public static long exactMediaSize(PublicMedia.Stream stream) {
        if (stream == null || stream.audio != null || stream.size <= 0L) {
            return -1L;
        }
        return stream.size;
    }

    /**
     * Returns true when a single-file staged media artifact must undergo
     * content/container verification prior to MediaStore publication.
     */
    public static boolean shouldVerifyContainer(
            RecoveryPlan.Kind kind,
            boolean hasSeparateAudio,
            boolean isDoc,
            boolean biliCover,
            boolean webMp4,
            boolean cnReferer) {
        if (isDoc || hasSeparateAudio) {
            return false;
        }
        return kind == RecoveryPlan.Kind.BILI
                || kind == RecoveryPlan.Kind.PGC
                || biliCover
                || webMp4
                || cnReferer;
    }

    /**
     * Verifies a staged single-file media output before publication:
     * 1. Non-empty file.
     * 2. If exactSize > 0 (trusted server size such as Bili durl.size), file length
     *    must match exactly (rejects self-consistent truncated HTTP responses).
     * 3. Shared magic-byte / HTML-error-page / MIME-family check via CnMediaGuard.
     * 4. If requireMp4Container is true, walks ISO BMFF top-level boxes to confirm
     *    intact ftyp + moov + mdat/moof structure with no truncated trailing box.
     */
    public static void verifyStagedMedia(
            File file,
            String fileName,
            long exactSize,
            boolean requireMp4Container) throws IOException {
        if (file == null || !file.isFile() || file.length() <= 0L) {
            throw new RangeFile.Invalid();
        }
        if (exactSize > 0L && file.length() != exactSize) {
            throw new RangeFile.Invalid();
        }
        String expectedFamily = CnMediaGuard.expectedMimeFamilyFromName(fileName);
        try {
            CnMediaGuard.verifyStagedFile(file, expectedFamily);
        } catch (CnMediaModels.CnMediaError invalid) {
            throw new RangeFile.Invalid();
        }
        if (requireMp4Container) {
            verifyMp4Container(file);
        }
    }

    /**
     * Walks top-level ISO BMFF / MP4 boxes via RandomAccessFile.
     * Rejects truncated boxes, invalid box sizes, missing ftyp, missing moov,
     * or missing media payload (mdat / moof).
     */
    public static void verifyMp4Container(File file) throws IOException {
        if (file == null || !file.isFile()) {
            throw new RangeFile.Invalid();
        }
        long fileLen = file.length();
        if (fileLen < 24L) {
            throw new RangeFile.Invalid();
        }
        boolean hasFtyp = false;
        boolean hasMoov = false;
        boolean hasMedia = false;
        long offset = 0L;
        int boxCount = 0;
        byte[] header = new byte[16];
        try (RandomAccessFile raf = new RandomAccessFile(file, "r")) {
            while (offset < fileLen) {
                if (++boxCount > MAX_TOP_LEVEL_BOXES) {
                    throw new RangeFile.Invalid();
                }
                if (fileLen - offset < 8L) {
                    throw new RangeFile.Invalid();
                }
                raf.seek(offset);
                raf.readFully(header, 0, 8);
                long size32 = ((header[0] & 0xFFL) << 24)
                        | ((header[1] & 0xFFL) << 16)
                        | ((header[2] & 0xFFL) << 8)
                        | (header[3] & 0xFFL);
                int type = ((header[4] & 0xFF) << 24)
                        | ((header[5] & 0xFF) << 16)
                        | ((header[6] & 0xFF) << 8)
                        | (header[7] & 0xFF);
                long boxSize;
                if (size32 == 0L) {
                    boxSize = fileLen - offset;
                } else if (size32 == 1L) {
                    if (fileLen - offset < 16L) {
                        throw new RangeFile.Invalid();
                    }
                    raf.readFully(header, 8, 8);
                    boxSize = ((header[8] & 0xFFL) << 56)
                            | ((header[9] & 0xFFL) << 48)
                            | ((header[10] & 0xFFL) << 40)
                            | ((header[11] & 0xFFL) << 32)
                            | ((header[12] & 0xFFL) << 24)
                            | ((header[13] & 0xFFL) << 16)
                            | ((header[14] & 0xFFL) << 8)
                            | (header[15] & 0xFFL);
                    if (boxSize < 16L) {
                        throw new RangeFile.Invalid();
                    }
                } else {
                    if (size32 < 8L) {
                        throw new RangeFile.Invalid();
                    }
                    boxSize = size32;
                }
                if (boxSize <= 0L || boxSize > fileLen - offset) {
                    throw new RangeFile.Invalid();
                }
                if (type == 0x66747970) { // 'ftyp'
                    if (boxSize < 16L) {
                        throw new RangeFile.Invalid();
                    }
                    hasFtyp = true;
                } else if (type == 0x6D6F6F76) { // 'moov'
                    if (boxSize <= 8L) {
                        throw new RangeFile.Invalid();
                    }
                    hasMoov = true;
                } else if (type == 0x6D646174 || type == 0x6D6F6F66) { // 'mdat' or 'moof'
                    hasMedia = true;
                }
                offset += boxSize;
            }
        }
        if (!hasFtyp || !hasMoov || !hasMedia) {
            throw new RangeFile.Invalid();
        }
    }
}
