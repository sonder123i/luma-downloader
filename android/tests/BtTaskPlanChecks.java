package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.zip.CRC32;
import static app.link.mobile.BtTaskPlan.*;

public final class BtTaskPlanChecks {
    private static final String ID = "000102030405060708090a0b0c0d0e0f10111213";
    private static final String LINK = "magnet:?xt=urn:btih:";
    private static final int K = 16384;
    private static int passed;

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        passed++;
    }
    private static void reject(Runnable action, String label) {
        try { action.run(); }
        catch (IllegalArgumentException expected) { check(true, label); return; }
        throw new AssertionError("未拒绝：" + label);
    }
    private static void frozen(Runnable action, String label) {
        try { action.run(); }
        catch (UnsupportedOperationException expected) { check(true, label); return; }
        throw new AssertionError("可变：" + label);
    }

    private static void magnets() {
        String b32 = "AAAQEAYEAUDAOCAJBIFQYDIOB4IBCEQT";
        for (String s : List.of(ID, ID.toUpperCase(Locale.ROOT), b32, b32.toLowerCase(Locale.ROOT)))
            check(parseMagnet(LINK + s).infoHashHex().equals(ID), "统一为小写摘要 " + s.length());
        check(parseMagnet(LINK + "7".repeat(32)).infoHashHex().equals("f".repeat(40)), "最高位");
        check(parseMagnet("magnet:?xt=no&xt=urn%3Abtih%3A" + ID).infoHashHex().equals(ID), "多个主题");
        check(parseMagnet(LINK + ID + "&xt=urn:btih:" + "f".repeat(40)).infoHashHex().equals(ID), "首个合法主题");
        for (String bad : List.of("", "magnet:", "magnet://?xt=urn:btih:" + ID,
                "http://example.org/?xt=urn:btih:" + ID, "magnet:?xt=https://example.org/" + ID,
                LINK + "z".repeat(40), LINK + ID.substring(1), LINK + ID + "0",
                LINK + "1".repeat(32), LINK + "0".repeat(32), LINK + "A".repeat(31),
                LINK + b32 + "=", LINK + "%XX", LINK + ID + "#fragment", LINK + ID + "&" + "a".repeat(16384)))
            reject(() -> parseMagnet(bad), "非法磁链 " + bad.length());
        reject(() -> parseMagnet(null), "空引用磁链");
        String base = LINK + ID;
        check(parseMagnet(base + "&dn=%E5%BE%AE+%2F%5C%00%0A光").name().equals("微 光"), "名称清洗");
        check(parseMagnet(base + "&dn=" + "😀".repeat(121)).name().equals("😀".repeat(120)), "按码点截断");
        check(parseMagnet(base + "&dn=%00/").name().startsWith("download-"), "默认名称");
        for (String tr : List.of("http://good.org/a", "file:///a", "udp:///a", "https://user:pw@a.org",
                "https://@a.org", "https://localhost", "udp://LOCALHOST.:80", "udp://a.localhost",
                "udp://0.1.2.3", "udp://10.8.9.1", "https://127.1.1.1", "https://192.168.0.2",
                "udp://172.16.1.1", "udp://172.31.9.1", "udp://169.254.1.2", "https://[::1]",
                "https://2130706433", "https://127.1", "https://0177.0.0.1", "https://a.org:65536",
                "https://a.org:0", "%ZZ", "https://broken host/", "")) {
            Magnet m = parseMagnet(base + "&tr=" + tr);
            check(m.trackers().isEmpty() && m.ignoredTrackers() == 1, "过滤地址 " + tr);
        }
        Magnet safe = parseMagnet(base + "&token=outerSecret&password=otherSecret&dn=privateName"
                + "&tr=https%3A%2F%2Fa.org%2Fa%3Ftoken%3DinnerSecret&tr=udp://172.32.1.1:80"
                + "&tr=udp://172.15.1.1:99&tr=udp://172.32.1.1:80");
        check(safe.trackers().size() == 3 && safe.ignoredTrackers() == 1, "合法地址去重");
        check(!safe.toString().contains("Secret") && !safe.toString().contains("privateName"), "日志脱敏");
        frozen(() -> safe.trackers().clear(), "地址列表");
        StringBuilder many = new StringBuilder(base);
        for (int i = 0; i < 23; i++) many.append("&tr=https://t").append(i).append(".example.org");
        Magnet capped = parseMagnet(many.toString());
        check(capped.trackers().size() == 20 && capped.ignoredTrackers() == 3, "地址上限");
    }

    private static Plan single(String path, long size) {
        return plan("/Download", List.of(new Entry(path, size)), Set.of(0));
    }
    private static void paths() {
        for (String bad : List.of("", " ", ".", "..", "a/../b", "a/./b", "/abc", "a//b", "a/",
                "a\\b", "\\\\server\\a", "C:abc", "z:/abc", "a:b", "a\0b", "x\n", "x\u007f",
                "CON", "con.txt", "a/PrN", "AUX.a.b", "NUL", "com1.txt", "CoM9", "lpT1",
                "a/LPT9.zip", "a./b", "a /b", "z.", "b ", "NUL .txt", "a?b"))
            reject(() -> single(bad, 1), "危险路径 " + bad);
        for (String root : List.of("", " ", ".", "../out", "/out/../dir", "a\\..\\b", "out\0dir"))
            reject(() -> plan(root, List.of(new Entry("a", 1)), Set.of(0)), "危险根目录");
        check(single("com10/.ok", 0).totalBytes() == 0, "零长度和普通文件名");
        reject(() -> single("x", -1), "负数");
        Entry a = new Entry("dir/A.txt", 1);
        reject(() -> plan("out", List.of(a, new Entry("..", 2)), Set.of(0)), "跳过项也须安全");
        reject(() -> plan("out", List.of(a, new Entry("dir", Long.MAX_VALUE)), Set.of(0)), "总量溢出");
        reject(() -> plan("out", List.of(a), Set.of(-1)), "负索引");
        reject(() -> plan("out", List.of(a), Set.of(1)), "索引越界");
        reject(() -> plan("out", List.of(new Entry("DIR", 1), a), Set.of(0, 1)), "文件占用目录");
        reject(() -> plan("out", Collections.nCopies(2001, a), Set.of()), "文件过多");
        check(plan("out", Collections.nCopies(2000, a), Set.of()).selectedFiles().isEmpty(), "未选不自动补选");
        Plan p = plan("out", List.of(a, new Entry("skip", 3), new Entry("DIR/a.txt", 2)), Set.of(0, 2));
        check(p.selectedFiles().size() == 2 && p.totalBytes() == 6, "仅发布两项");
        check(p.files().get(1).skip() && p.files().get(1).target().isEmpty(), "跳过无目标");
        FilePlan last = p.selectedFiles().get(1);
        check(last.entryId() == 2 && last.offset() == 4, "保留原索引和偏移");
        check(last.target().equals("DIR/a (2).txt") && !last.reason().isBlank(), "忽略大小写去重");
        frozen(() -> p.files().clear(), "文件清单");
        frozen(() -> p.selectedFiles().clear(), "发布清单");
    }

    private static String ledger(String bitmap) {
        String body = "v1:" + ID + ":3:" + bitmap;
        CRC32 crc = new CRC32();
        crc.update(body.getBytes(StandardCharsets.US_ASCII));
        return body + ":" + Long.toHexString(crc.getValue());
    }
    private static void pieces() {
        for (int bad : new int[]{0, -1, K / 2, K + 1, 3 * K, 1 << 25})
            reject(() -> new Pieces(0, bad, List.of()), "非法块长 " + bad);
        reject(() -> new Pieces(-1, K, List.of()), "负总量");
        reject(() -> new Pieces(Long.MAX_VALUE, K, List.of()), "超大总量");
        reject(() -> new Pieces(1, K, List.of()), "摘要不足");
        reject(() -> new Pieces(0, K, List.of(ID)), "摘要过多");
        reject(() -> new Pieces(1, K, List.of("z".repeat(40))), "非十六进制摘要");
        reject(() -> new Pieces(1, K, List.of(ID.substring(1))), "短摘要");
        check(new Pieces(0, K, List.of()).pieceCount() == 0, "空种子块数");
        check(new Pieces(K, K, List.of(ID)).lengthAt(0) == K, "整块");
        check(new Pieces(1, 1 << 24, List.of(ID)).lengthAt(0) == 1, "最大块长");
        Pieces pieces = new Pieces(K + 3, K, List.of(ID, "a9993e364706816aba3e25717850c26c9cd0d89d"));
        check(pieces.pieceCount() == 2 && pieces.lengthAt(1) == 3, "尾块");
        check(pieces.verify(1, new byte[]{97, 98, 99}), "已知 SHA-1");
        check(!pieces.verify(1, new byte[]{97, 98, 98}), "错误内容");
        check(!pieces.verify(1, new byte[2]), "长度不符");
        reject(() -> pieces.lengthAt(2), "块越界");
        Set<Integer> verified = Set.of(0, 2);
        String saved = serializeVerified(ID, 3, verified);
        check(restoreVerified(ID, 3, saved).equals(verified), "位图往返");
        check(restoreVerified("f".repeat(40), 3, saved).isEmpty(), "错误身份");
        check(restoreVerified(ID, 4, saved).isEmpty(), "错误块数");
        for (String bad : List.of("", saved + "0", saved.replace(":05:", ":07:"), ledger("0d"),
                ledger("0101"), ledger("0"), ledger("zz"), ledger("0500")))
            check(restoreVerified(ID, 3, bad).isEmpty(), "损坏位图 " + bad.length());
        check(pruneVerified(Set.of(-1, 0, 2, 3), 3).equals(verified), "修剪越界块");
        check(restoreVerified(ID, 10, serializeVerified(ID, 10, Set.of(9))).equals(Set.of(9)), "跨字节");
        Plan p = plan("out", List.of(new Entry("a", 2), new Entry("b", K - 3),
                new Entry("c", 4)), Set.of(0, 2));
        check(pieces.remainingBytes(p, Set.of()) == 6, "只计已选");
        check(pieces.remainingBytes(p, Set.of(1)) == 3, "跨文件边界");
        Set<Integer> done = new HashSet<>(Set.of(0));
        long left = pieces.remainingBytes(p, done);
        check(left == 3, "不重复下载");
        DiskDecision disk = enoughDiskSpace(left, 2);
        check(!disk.enough() && !disk.reason().isEmpty() && done.equals(Set.of(0)), "空间不足保留已验块");
        check(enoughDiskSpace(left, 3).enough(), "刚好足够");
        check(pieces.remainingBytes(p, Set.of(0, 1)) == 0, "全部验证");
        reject(() -> enoughDiskSpace(-1, 0), "非法剩余量");
    }

    private static void sessions() {
        Magnet m = parseMagnet(LINK + ID + "&dn=样例&tr=https://a.org/privateValue");
        Plan p = single("a", 5);
        Session slow = new Session(m);
        check(slow.state() == State.IDLE && !slow.canTransfer(), "空闲");
        slow.start(10);
        check(slow.tick(120009) == State.METADATA_LOADING, "超时前");
        slow.metadataReady(120010, p);
        check(slow.state() == State.TIMED_OUT && !slow.canTransfer(), "迟到元数据超时");
        slow.cancel();
        check(slow.state() == State.CANCELLED, "超时可取消");
        Session s = new Session(m);
        s.network(true, false);
        s.start(0);
        check(s.state() == State.PAUSED && !s.canTransfer(), "等待无线网络");
        s.network(true, true);
        check(s.canTransfer() && !s.canUpload(), "元数据不上传");
        reject(() -> s.metadataReady(1, plan("out", List.of(new Entry("a", 5)), Set.of())), "未选不可提交");
        s.metadataReady(1, p);
        check(s.state() == State.DOWNLOADING && s.canUpload(), "下载时显示上传");
        s.progress(2, 9, 10);
        check(s.uploadedBytes() == 9, "上传计数");
        s.pause();
        s.network(true, false);
        s.network(true, true);
        check(s.state() == State.PAUSED && !s.canUpload(), "手停优先");
        s.resume();
        check(s.canTransfer(), "主动恢复");
        s.network(true, false);
        s.progress(5, 10, 12);
        check(!s.canTransfer() && !s.canUpload() && s.uploadedBytes() == 9, "非无线网络拦截回调");
        s.network(false, false);
        reject(() -> s.progress(6, 10, 15), "进度越界");
        s.progress(5, 11, 20);
        check(s.state() == State.FINISHED && !s.canTransfer() && !s.canUpload(), "完成即停");
        History h = s.close();
        check(h.infoHashHex().equals(ID) && h.name().equals("样例"), "历史身份");
        check(h.completedBytes() == 5 && h.selectedCount() == 1 && h.completedAtMillis() == 20, "历史完成信息");
        check(!h.toString().contains("privateValue") && h.uploadedBytes() == 11, "历史无地址凭证");
        History copy = new History(h.infoHashHex(), "变更", 0, 0, 0, 0, State.ERROR);
        s.cancel();
        s.progress(5, 99, 30);
        check(!copy.equals(h) && h.equals(s.close()), "替换快照及迟到事件不改变历史");
        check(Arrays.stream(History.class.getDeclaredFields()).allMatch(f ->
                java.lang.reflect.Modifier.isFinal(f.getModifiers())
                && (f.getType().isPrimitive() || f.getType() == String.class || f.getType().isEnum())),
                "快照仅含不可变字段");
        Session stopped = new Session(m);
        stopped.start(0);
        stopped.cancel();
        stopped.metadataReady(1, p);
        check(stopped.close().state() == State.CANCELLED && !stopped.canUpload(), "取消后不复活");
    }

    public static void main(String[] args) {
        magnets();
        paths();
        pieces();
        sessions();
        System.out.println("PASS " + passed + " BtTaskPlanChecks");
    }
}
