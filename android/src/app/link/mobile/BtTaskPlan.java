package app.link.mobile;

import java.net.URI;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;
import java.util.regex.Pattern;
import java.util.zip.CRC32;

/** Offline v1 torrent planning. No DNS, file access, or engine callbacks. */
public final class BtTaskPlan {
    private BtTaskPlan() {}
    private static final Pattern HASH = Pattern.compile("[0-9a-fA-F]{40}");
    private static final Pattern DEVICE = Pattern.compile("(?i)CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]");
    private static String hexLower(byte[] data) {
        final char[] d = "0123456789abcdef".toCharArray();
        char[] out = new char[data.length * 2];
        for (int i = 0; i < data.length; i++) {
            int v = data[i] & 0xff;
            out[i * 2] = d[v >>> 4];
            out[i * 2 + 1] = d[v & 15];
        }
        return new String(out);
    }

    private static byte[] parseHex(String text) {
        if ((text.length() & 1) != 0) throw new IllegalArgumentException("奇数位十六进制");
        byte[] out = new byte[text.length() / 2];
        for (int i = 0; i < out.length; i++) {
            int hi = Character.digit(text.charAt(i * 2), 16);
            int lo = Character.digit(text.charAt(i * 2 + 1), 16);
            if (hi < 0 || lo < 0) throw new IllegalArgumentException("非法十六进制");
            out[i] = (byte) ((hi << 4) | lo);
        }
        return out;
    }

    private static String urlDecodeUtf8(String value) {
        try {
            return URLDecoder.decode(value, "UTF-8");
        } catch (java.io.UnsupportedEncodingException impossible) {
            throw new IllegalArgumentException(impossible);
        }
    }

    private static void require(boolean ok, String message) {
        if (!ok) throw new IllegalArgumentException(message);
    }

    private static String hash(String value) {
        require(value != null && HASH.matcher(value).matches(), "需要 40 位十六进制摘要");
        return value.toLowerCase(Locale.ROOT);
    }

    private static String btih(String xt) {
        if (!xt.regionMatches(true, 0, "urn:btih:", 0, 9)) return null;
        String value = xt.substring(9);
        if (HASH.matcher(value).matches()) return hash(value);
        if (!value.matches("[a-zA-Z2-7]{32}")) return null;
        byte[] bytes = new byte[20];
        int buffer = 0, bits = 0, index = 0;
        for (char c : value.toUpperCase(Locale.ROOT).toCharArray()) {
            buffer = (buffer << 5) | "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c);
            bits += 5;
            if (bits >= 8) {
                bits -= 8;
                bytes[index++] = (byte) (buffer >>> bits);
            }
        }
        return hexLower(bytes);
    }

    // Reject IP shorthand, IPv6 literals and numeric aliases conservatively.
    // The future transport must also check resolved addresses at connection time.
    private static boolean publicHost(String raw) {
        if (raw == null || raw.isEmpty()) return false;
        String host = raw.toLowerCase(Locale.ROOT);
        if (host.endsWith(".")) host = host.substring(0, host.length() - 1);
        if (host.contains(":") || host.equals("localhost") || host.endsWith(".localhost")) return false;
        if (!host.matches("[0-9.]+")) return !host.matches("0x[0-9a-f]+");
        String[] octets = host.split("\\.", -1);
        if (octets.length != 4) return false;
        for (String part : octets) {
            if (!part.matches("0|[1-9][0-9]{0,2}") || Integer.parseInt(part) > 255) return false;
        }
        int a = Integer.parseInt(octets[0]), b = Integer.parseInt(octets[1]);
        return a != 0 && a != 10 && a != 127 && a < 224
                && !(a == 192 && b == 168) && !(a == 172 && b >= 16 && b <= 31)
                && !(a == 169 && b == 254) && !(a == 100 && b >= 64 && b <= 127);
    }

    public record Magnet(String infoHashHex, String name, List<String> trackers, int ignoredTrackers) {
        public Magnet { trackers = List.copyOf(trackers); }
        @Override public String toString() { return "Magnet[trackers=" + trackers.size() + "]"; }
    }

    public static Magnet parseMagnet(String link) {
        require(link != null && link.length() <= 16384 && link.regionMatches(true, 0, "magnet:?", 0, 8)
                && !link.contains("#"), "磁链格式或长度错误");
        String id = null, name = "";
        Set<URI> trackers = new LinkedHashSet<>();
        int ignored = 0;
        for (String field : link.substring(8).split("&")) {
            int eq = field.indexOf('=');
            String key = "";
            try {
                key = urlDecodeUtf8(eq < 0 ? field : field.substring(0, eq));
                String value = eq < 0 ? "" : urlDecodeUtf8(field.substring(eq + 1));
                if (key.equals("xt") && id == null) id = btih(value);
                if (key.equals("dn") && name.isEmpty()) {
                    StringBuilder clean = new StringBuilder();
                    value.codePoints().filter(c -> !Character.isISOControl(c) && c != '/' && c != '\\')
                            .limit(120).forEach(clean::appendCodePoint);
                    name = clean.toString().strip();
                }
                if (key.equals("tr")) {
                    URI uri = URI.create(value);
                    if (!("https".equalsIgnoreCase(uri.getScheme()) || "udp".equalsIgnoreCase(uri.getScheme()))
                            || !publicHost(uri.getHost()) || uri.getRawUserInfo() != null
                            || uri.getRawFragment() != null || uri.getPort() == 0 || uri.getPort() > 65535
                            || trackers.size() >= 20 || !trackers.add(uri)) ignored++;
                }
            } catch (IllegalArgumentException malformedField) {
                if (key.equals("tr")) ignored++;
            }
        }
        require(id != null, "磁链缺少有效 BTIH");
        if (name.isBlank() || name.equals(".") || name.equals("..")) name = "download-" + id.substring(0, 12);
        return new Magnet(id, name, Collections.unmodifiableList(trackers.stream().map(URI::toString).collect(java.util.stream.Collectors.toList())), ignored);
    }

    public record Entry(String path, long sizeBytes) {}
    public record FilePlan(int entryId, long offset, long sizeBytes, boolean skip,
                           String target, String reason) {}
    public record Plan(String root, List<FilePlan> files, long totalBytes) {
        public Plan { files = List.copyOf(files); }
        public List<FilePlan> selectedFiles() { return Collections.unmodifiableList(files.stream().filter(f -> !f.skip()).collect(java.util.stream.Collectors.toList())); }
    }

    private static void validatePath(String path) {
        require(path != null && !path.isBlank() && path.codePoints().noneMatch(Character::isISOControl),
                "路径为空或含控制字符");
        for (String part : path.split("/", -1)) {
            require(!part.isEmpty() && !part.endsWith(".") && !part.endsWith(" ")
                    && part.chars().noneMatch(c -> "\\:<>\"|?*".indexOf(c) >= 0), "路径段非法");
            String base = part.split("\\.", 2)[0].stripTrailing();
            require(!DEVICE.matcher(base).matches(), "路径含保留设备名");
        }
    }

    /** All paths must be safe, even skipped ones. Only selected entries receive a target. */
    public static Plan plan(String root, List<Entry> entries, Set<Integer> selected) {
        require(root != null && !root.isBlank(), "缺少目标目录");
        validatePath(root.startsWith("/") ? root.substring(1) : root);
        require(!entries.isEmpty() && entries.size() <= 2000, "种子文件数越界");
        for (Integer id : selected) require(id != null && id >= 0 && id < entries.size(), "选择索引越界");
        List<FilePlan> files = new ArrayList<>();
        Set<String> names = new TreeSet<>(String.CASE_INSENSITIVE_ORDER);
        Set<String> dirs = new TreeSet<>(String.CASE_INSENSITIVE_ORDER);
        long offset = 0;
        for (Entry e : entries) {
            int id = files.size();
            validatePath(e.path());
            require(e.sizeBytes() >= 0 && e.sizeBytes() <= Long.MAX_VALUE - offset, "文件大小非法或总量溢出");
            boolean skip = !selected.contains(id);
            String target = "", reason = skip ? "未选择" : "";
            if (!skip) {
                String path = e.path();
                for (int i = path.indexOf('/'); i >= 0; i = path.indexOf('/', i + 1)) {
                    String dir = path.substring(0, i);
                    require(!names.contains(dir), "目录与文件冲突");
                    dirs.add(dir);
                }
                int dot = path.lastIndexOf('.');
                int cut = dot > path.lastIndexOf('/') + 1 ? dot : path.length();
                target = path;
                for (int n = 2; dirs.contains(target) || !names.add(target); n++) {
                    target = path.substring(0, cut) + " (" + n + ")" + path.substring(cut);
                    reason = "目标重名，已追加序号";
                }
            }
            files.add(new FilePlan(id, offset, e.sizeBytes(), skip, target, reason));
            offset += e.sizeBytes();
        }
        return new Plan(root, files, offset);
    }

    public record Pieces(long totalBytes, int pieceLength, List<String> hashes) {
        public Pieces {
            require(totalBytes >= 0 && pieceLength >= 16384 && pieceLength <= 16777216
                    && Integer.bitCount(pieceLength) == 1, "分片参数非法");
            long count = totalBytes == 0 ? 0 : 1 + (totalBytes - 1) / pieceLength;
            require(hashes.size() == count, "分片摘要数量错误");
            hashes = Collections.unmodifiableList(hashes.stream().map(BtTaskPlan::hash).collect(java.util.stream.Collectors.toList()));
        }
        public int pieceCount() { return hashes.size(); }
        public int lengthAt(int index) {
            require(index >= 0 && index < pieceCount(), "分片越界");
            return (int) Math.min(pieceLength, totalBytes - (long) index * pieceLength);
        }
        public boolean verify(int index, byte[] data) {
            if (lengthAt(index) != data.length) return false;
            try {
                return hexLower(MessageDigest.getInstance("SHA-1").digest(data)).equals(hashes.get(index));
            } catch (NoSuchAlgorithmException impossible) {
                throw new IllegalStateException(impossible);
            }
        }
        // Count only the selected portion of each unverified piece, including shared edges.
        public long remainingBytes(Plan plan, Set<Integer> verified) {
            require(plan.totalBytes() == totalBytes, "种子大小不一致");
            long remaining = 0;
            for (FilePlan file : plan.selectedFiles()) {
                long end = file.offset() + file.sizeBytes();
                for (long at = file.offset(); at < end;) {
                    int index = (int) (at / pieceLength);
                    long next = Math.min(end, (index + 1L) * pieceLength);
                    if (!verified.contains(index)) remaining += next - at;
                    at = next;
                }
            }
            return remaining;
        }
    }

    public static Set<Integer> pruneVerified(Set<Integer> verified, int count) {
        require(count >= 0, "分片数量非法");
        Set<Integer> clean = new HashSet<>();
        for (Integer i : verified) if (i != null && i >= 0 && i < count) clean.add(i);
        return Set.copyOf(clean);
    }

    // CRC detects accidental corruption only. Recheck bytes after external changes.
    private static String checksum(String body) {
        CRC32 crc = new CRC32();
        crc.update(body.getBytes(StandardCharsets.US_ASCII));
        return Long.toHexString(crc.getValue());
    }

    public static String serializeVerified(String infoHash, int count, Set<Integer> verified) {
        String prefix = "v1:" + hash(infoHash) + ":" + count + ":";
        BitSet bits = new BitSet();
        for (int i : pruneVerified(verified, count)) bits.set(i);
        String body = prefix + hexLower(bits.toByteArray());
        return body + ":" + checksum(body);
    }

    public static Set<Integer> restoreVerified(String infoHash, int count, String saved) {
        if (saved == null || count < 0 || infoHash == null || !HASH.matcher(infoHash).matches()) return Set.of();
        String prefix = "v1:" + hash(infoHash) + ":" + count + ":";
        int split = saved.lastIndexOf(':');
        if (!saved.startsWith(prefix) || split < prefix.length()
                || split - prefix.length() > 2 * ((count + 7L) / 8)
                || !checksum(saved.substring(0, split)).equals(saved.substring(split + 1))) return Set.of();
        try {
            String bitmap = saved.substring(prefix.length(), split);
            BitSet bits = BitSet.valueOf(parseHex(bitmap));
            if (bits.length() < 0 || bits.length() > count || !hexLower(bits.toByteArray()).equals(bitmap))
                return Set.of();
            Set<Integer> result = new HashSet<>();
            bits.stream().forEach(result::add);
            return Set.copyOf(result);
        } catch (IllegalArgumentException badHex) {
            return Set.of();
        }
    }

    public record DiskDecision(boolean enough, String reason) {}
    public static DiskDecision enoughDiskSpace(long remaining, long available) {
        require(remaining >= 0 && available >= 0, "磁盘字节数非法");
        return available >= remaining ? new DiskDecision(true, "")
                : new DiskDecision(false, "空间不足，请释放 " + (remaining - available) + " 字节后继续");
    }

    public enum State { IDLE, METADATA_LOADING, DOWNLOADING, PAUSED, TIMED_OUT, FINISHED, CANCELLED, ERROR }
    public record History(String infoHashHex, String name, long completedBytes, int selectedCount,
                          long completedAtMillis, long uploadedBytes, State state) {
        @Override public String toString() { return "History[state=" + state + "]"; }
    }

    /** Single owner. Supply monotonic milliseconds for metadata and wall time for completion. */
    public static final class Session {
        private final Magnet magnet;
        private int selectedCount;
        private long selectedBytes;
        private final long timeoutMillis;
        private State phase = State.IDLE;
        private boolean manual, wifiOnly, wifi, closed;
        private long started, completed, uploaded, finishedAt;

        public Session(Magnet magnet) { this(magnet, 120_000); }

        public Session(Magnet magnet, long timeoutMillis) {
            require(timeoutMillis > 0, "超时必须为正");
            this.magnet = magnet;
            this.timeoutMillis = timeoutMillis;
        }
        private boolean active() {
            return !closed && (phase == State.METADATA_LOADING || phase == State.DOWNLOADING);
        }
        public State state() {
            return active() && (manual || (wifiOnly && !wifi)) ? State.PAUSED : phase;
        }
        public boolean canTransfer() { return active() && state() != State.PAUSED; }
        public boolean canUpload() { return canTransfer() && phase == State.DOWNLOADING; }
        public long uploadedBytes() { return uploaded; }
        public void network(boolean onlyWifi, boolean onWifi) { wifiOnly = onlyWifi; wifi = onWifi; }
        public void pause() { if (active()) manual = true; }
        public void resume() { if (active()) manual = false; }
        public void start(long now) {
            require(!closed && phase == State.IDLE && now >= 0, "无法启动");
            phase = State.METADATA_LOADING;
            started = now;
        }
        public State tick(long now) {
            if (phase == State.METADATA_LOADING && now >= started && now - started >= timeoutMillis)
                phase = State.TIMED_OUT;
            return state();
        }
        public void metadataReady(long now, Plan plan) {
            if (tick(now) != State.METADATA_LOADING || now < started) return;
            List<FilePlan> chosen = plan.selectedFiles();
            require(!chosen.isEmpty(), "尚未选择文件");
            selectedCount = chosen.size();
            selectedBytes = chosen.stream().mapToLong(FilePlan::sizeBytes).sum();
            phase = State.DOWNLOADING;
        }
        public void progress(long verifiedSelectedBytes, long uploadedTotal, long wallMillis) {
            if (state() != State.DOWNLOADING) return;
            require(verifiedSelectedBytes >= completed && verifiedSelectedBytes <= selectedBytes
                    && uploadedTotal >= uploaded && wallMillis >= 0, "进度非法");
            completed = verifiedSelectedBytes;
            uploaded = uploadedTotal;
            if (completed == selectedBytes) {
                phase = State.FINISHED;
                finishedAt = wallMillis;
            }
        }
        public void cancel() {
            if (!closed && phase != State.FINISHED) phase = State.CANCELLED;
        }
        public void fail() { if (active()) phase = State.ERROR; }
        public History close() {
            if (active() || phase == State.IDLE) cancel();
            closed = true;
            return new History(magnet.infoHashHex(), magnet.name(), completed, selectedCount,
                    finishedAt, uploaded, phase);
        }
    }
}
