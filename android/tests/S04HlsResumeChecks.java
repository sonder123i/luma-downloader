package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** Offline JVM checks for S04-2 public unencrypted HLS resume and playlist-change decisions. */
final class S04HlsResumeChecks {
    private static int checks = 0;

    private static void check(boolean ok, String msg) {
        checks++;
        if (!ok) throw new AssertionError(msg);
    }

    private static void expectIllegalArgument(Runnable action, String msg) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            checks++;
            return;
        }
        throw new AssertionError(msg + "：未抛出 IllegalArgumentException");
    }

    private static HlsResumePlan.SegmentSpec seg(long seq, String name, long durationMs,
                                                boolean discontinuity) {
        return new HlsResumePlan.SegmentSpec(seq, "https://media.example/hls/" + name,
                durationMs, -1, -1, discontinuity);
    }

    private static HlsResumePlan.SegmentSpec seg(long seq, String name) {
        return seg(seq, name, 4000, false);
    }

    private static HlsResumePlan.Playlist playlist(String identity, long mediaSeq,
                                                  boolean endList, String initMapUri,
                                                  HlsResumePlan.SegmentSpec... segments) {
        return HlsResumePlan.Playlist.of(identity, mediaSeq, 4000, endList,
                Arrays.asList(segments), initMapUri);
    }

    private static String sha(String text) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] bytes = digest.digest(text.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder();
            for (byte b : bytes) hex.append(String.format("%02x", b & 255));
            return hex.toString();
        } catch (Exception failed) {
            throw new AssertionError(failed);
        }
    }

    private static final class Store {
        final Map<String, HlsResumePlan.LocalSegment> locals = new LinkedHashMap<>();
        final Map<String, HlsResumePlan.LocalDiskFacts> disk = new LinkedHashMap<>();

        void addStrong(HlsResumePlan.SegmentSpec spec, long bytes) {
            String hash = sha(spec.segmentKey() + ":" + bytes);
            locals.put(spec.segmentKey(), new HlsResumePlan.LocalSegment(
                    spec.segmentKey(), bytes, hash, "etag-" + bytes));
            disk.put(spec.segmentKey(), new HlsResumePlan.LocalDiskFacts(bytes, hash));
        }

        void addStrong(HlsResumePlan.SegmentSpec spec) {
            addStrong(spec, 1000L);
        }

        HlsResumePlan.LocalDiskFacts inspect(HlsResumePlan.SegmentSpec spec) {
            return disk.get(spec.segmentKey());
        }

        void addForeign() {
            String key = "foreign-task-seg";
            locals.put(key, new HlsResumePlan.LocalSegment(key, 777L, sha("foreign"), "etag-f"));
            disk.put(key, new HlsResumePlan.LocalDiskFacts(777L, sha("foreign")));
        }
    }

    private static void checkOrder(HlsResumePlan.Plan plan,
                                   List<HlsResumePlan.SegmentSpec> expected,
                                   String label) {
        check(plan.orderedActions().size() == expected.size(), label + " 动作数量");
        for (int i = 0; i < expected.size(); i++)
            check(plan.orderedActions().get(i).target().equals(expected.get(i)),
                    label + " 第 " + i + " 项顺序");
    }

    public static void main(String[] args) {
        final HlsResumePlan.SegmentSpec s1 = seg(100, "seg-100.ts");
        final HlsResumePlan.SegmentSpec s2 = seg(101, "seg-101.ts");
        final HlsResumePlan.SegmentSpec s3 = seg(102, "seg-102.ts");
        final HlsResumePlan.SegmentSpec s4 = seg(103, "seg-103.ts");
        final HlsResumePlan.SegmentSpec s5 = seg(104, "seg-104.ts");
        final HlsResumePlan.SegmentSpec s6 = seg(105, "seg-105.ts");

        // 1. Value objects, identity key and immutable validation.
        HlsResumePlan.SegmentSpec sameKeySpec = seg(100, "seg-100.ts");
        check(s1.equals(sameKeySpec) && s1.segmentKey().equals(sameKeySpec.segmentKey()),
                "相同输入得到相同分片身份键");
        String baseKey = HlsResumePlan.computeSegmentKey(100,
                "https://media.example/hls/seg-100.ts", -1, -1, false);
        check(baseKey.equals(s1.segmentKey()), "静态身份键与构造结果一致");
        check(!baseKey.equals(HlsResumePlan.computeSegmentKey(101,
                "https://media.example/hls/seg-100.ts", -1, -1, false)), "序号进入身份键");
        check(!baseKey.equals(HlsResumePlan.computeSegmentKey(100,
                "https://media.example/hls/seg-101.ts", -1, -1, false)), "URI 进入身份键");
        check(!baseKey.equals(HlsResumePlan.computeSegmentKey(100,
                "https://media.example/hls/seg-100.ts", 0, 100, false)), "字节区间进入身份键");
        HlsResumePlan.SegmentSpec discSame = new HlsResumePlan.SegmentSpec(100,
                "https://media.example/hls/seg-100.ts", 4000, -1, -1, true);
        check(!discSame.segmentKey().equals(s1.segmentKey()),
                "discontinuity=true 的分片键与普通段不同");
        HlsResumePlan.SegmentSpec ranged = new HlsResumePlan.SegmentSpec(100,
                "https://media.example/hls/seg-100.ts", 4000, 0, 100, false);
        check(ranged.hasByteRange(), "BYTERANGE 标记");
        expectIllegalArgument(() -> new HlsResumePlan.SegmentSpec(100,
                "https://media.example/hls/seg-100.ts", 4000, -1, 100, false),
                "半截 BYTERANGE 必须拒绝");
        expectIllegalArgument(() -> new HlsResumePlan.SegmentSpec(100,
                "https://media.example/hls/seg-100.ts", 4000, 0, 0, false),
                "长度为 0 的 BYTERANGE 必须拒绝");
        expectIllegalArgument(() -> new HlsResumePlan.SegmentSpec(100,
                "https://media.example/hls/seg-100.ts", 4000, -1, -1, false, "wrong-key"),
                "身份键与字段不一致必须拒绝");
        expectIllegalArgument(() -> HlsResumePlan.Playlist.of("stream-a", 100, 4000, true,
                List.of(), null), "空分片列表必须拒绝");
        expectIllegalArgument(() -> HlsResumePlan.Playlist.of("stream-a", -1, 4000, true,
                List.of(s1), null), "负起始序号必须拒绝");
        expectIllegalArgument(() -> HlsResumePlan.Playlist.of("stream-a", 100, -1, true,
                List.of(s1), null), "负目标时长必须拒绝");
        expectIllegalArgument(() -> HlsResumePlan.Playlist.of("stream-a", 100, 4000, true,
                List.of(seg(102, "gap.ts")), null), "分片序号不连续必须拒绝");
        expectIllegalArgument(() -> HlsResumePlan.Playlist.of(" ", 100, 4000, true,
                List.of(s1), null), "空清单身份必须拒绝");
        HlsResumePlan.Playlist blankMap = HlsResumePlan.Playlist.of("stream-a", 100, 4000,
                true, List.of(s1), "   ");
        check(blankMap.initMapUri() == null, "空白 EXT-X-MAP 归一为 null");
        List<HlsResumePlan.SegmentSpec> mutableSegments = new ArrayList<>(List.of(s1, s2));
        HlsResumePlan.Playlist copiedPlaylist = HlsResumePlan.Playlist.of("stream-a", 100,
                4000, false, mutableSegments, null);
        mutableSegments.clear();
        check(copiedPlaylist.segments().size() == 2, "Playlist 持有分片不可变副本");

        // 2. verifyLocal: identity, length, SHA-256 strong verify and weak fallbacks.
        final HlsResumePlan.SegmentSpec target = s1;
        final String targetHash = sha("segment-100-bytes");
        final HlsResumePlan.LocalSegment localStrong = new HlsResumePlan.LocalSegment(
                target.segmentKey(), 1000L, targetHash, "etag-1");
        HlsResumePlan.VerifyResult strong = HlsResumePlan.verifyLocal(
                localStrong, target, 1000L, targetHash);
        check(strong.reusable() && strong.strongVerified()
                && strong.reason().contains("SHA-256"), "强核验通过");
        HlsResumePlan.VerifyResult upperHash = HlsResumePlan.verifyLocal(
                localStrong, target, 1000L, targetHash.toUpperCase(Locale.ROOT));
        check(upperHash.reusable() && upperHash.strongVerified(), "摘要大小写归一后强核验通过");
        HlsResumePlan.VerifyResult lengthOnly = HlsResumePlan.verifyLocal(
                localStrong, target, 1000L, null);
        check(lengthOnly.reusable() && !lengthOnly.strongVerified()
                && lengthOnly.reason().contains("仅长度核验"), "未重算实际摘要时降级仅长度核验");
        HlsResumePlan.VerifyResult weakNoHash = HlsResumePlan.verifyLocal(
                new HlsResumePlan.LocalSegment(target.segmentKey(), 1000L), target, 1000L, null);
        check(weakNoHash.reusable() && !weakNoHash.strongVerified()
                && weakNoHash.reason().contains("弱核验"), "无 SHA 记录标记弱核验");
        HlsResumePlan.VerifyResult badSha = HlsResumePlan.verifyLocal(
                localStrong, target, 1000L, sha("different-bytes"));
        check(!badSha.reusable() && badSha.reason().contains("SHA-256"), "SHA 不符判定损坏");
        HlsResumePlan.VerifyResult badLength = HlsResumePlan.verifyLocal(
                localStrong, target, 999L, targetHash);
        check(!badLength.reusable() && badLength.reason().contains("字节数"), "长度不符判定损坏");
        HlsResumePlan.VerifyResult wrongIdentity = HlsResumePlan.verifyLocal(
                localStrong, s2, 1000L, targetHash);
        check(!wrongIdentity.reusable() && wrongIdentity.reason().contains("身份"),
                "分片身份不一致禁止复用");
        HlsResumePlan.VerifyResult zeroLocal = HlsResumePlan.verifyLocal(
                new HlsResumePlan.LocalSegment(target.segmentKey(), 0L), target, 0L, targetHash);
        check(!zeroLocal.reusable(), "记录字节数非正拒绝复用");
        HlsResumePlan.VerifyResult zeroDisk = HlsResumePlan.verifyLocal(
                localStrong, target, 0L, targetHash);
        check(!zeroDisk.reusable(), "磁盘字节数非正拒绝复用");

        // 3. Same playlist: reuse all valid segments, partial pause/resume, fetch results.
        HlsResumePlan.Playlist samePlaylist = playlist("stream-main", 100, true, null,
                s1, s2, s3);
        Store fullStore = new Store();
        fullStore.addStrong(s1);
        fullStore.addStrong(s2);
        fullStore.addStrong(s3);
        HlsResumePlan.Plan reuseAll = HlsResumePlan.decideReuse(samePlaylist, samePlaylist,
                fullStore.locals, fullStore::inspect);
        check(reuseAll.kind() == HlsResumePlan.Kind.SAME_PLAYLIST, "相同清单类型");
        check(reuseAll.countReuse() == 3 && reuseAll.countFetch() == 0, "相同清单全部复用");
        check(reuseAll.toDownload().isEmpty(), "相同清单无需下载");
        check(reuseAll.discardedLocalKeys().isEmpty() && reuseAll.expiredLocalKeys().isEmpty(),
                "相同清单无清理项");
        checkOrder(reuseAll, List.of(s1, s2, s3), "相同清单");
        for (HlsResumePlan.Action action : reuseAll.orderedActions())
            check(action.action() == HlsResumePlan.ActionKind.REUSE && !action.discardStale()
                    && !action.reason().isEmpty(), "相同清单动作均为复用且有原因");
        check(reuseAll.allFinishedAfterApplying(Map.of()), "全部复用无需 FETCH 结果即完成");
        check(!reuseAll.allFinishedAfterApplying(
                Map.of(s1.segmentKey(), Boolean.FALSE)), "复用段失效时不得假完成");

        Store partialStore = new Store();
        partialStore.addStrong(s1);
        HlsResumePlan.Plan partial = HlsResumePlan.decideReuse(samePlaylist, samePlaylist,
                partialStore.locals, partialStore::inspect);
        check(partial.kind() == HlsResumePlan.Kind.SAME_PLAYLIST, "暂停恢复仍为相同清单");
        check(partial.countReuse() == 1 && partial.countFetch() == 2, "暂停后只取剩余段");
        checkOrder(partial, List.of(s1, s2, s3), "暂停恢复");
        check(partial.orderedActions().get(0).action() == HlsResumePlan.ActionKind.REUSE
                && partial.orderedActions().get(1).action() == HlsResumePlan.ActionKind.FETCH
                && partial.orderedActions().get(2).action() == HlsResumePlan.ActionKind.FETCH,
                "暂停恢复按原顺序标记复用/重取");
        check(partial.toDownload().equals(List.of(s2, s3)), "暂停后下载顺序严格为剩余段");
        check(!partial.allFinishedAfterApplying(null), "无任何 FETCH 结果不计完成");
        Map<String, Boolean> cancelled = new LinkedHashMap<>();
        cancelled.put(s2.segmentKey(), false);
        cancelled.put(s3.segmentKey(), false);
        check(!partial.allFinishedAfterApplying(cancelled), "取消/断网零成功不计完成");
        Map<String, Boolean> oneDone = new LinkedHashMap<>();
        oneDone.put(s2.segmentKey(), true);
        check(!partial.allFinishedAfterApplying(oneDone), "仅部分 FETCH 成功不计完成");
        oneDone.put(s3.segmentKey(), false);
        check(!partial.allFinishedAfterApplying(oneDone), "任一 FETCH 失败不计完成");
        oneDone.put(s3.segmentKey(), true);
        check(partial.allFinishedAfterApplying(oneDone), "全部 FETCH 成功且复用有效才完成");

        // 4. Single damaged segment triggers only that segment refetch.
        Store lengthDamage = new Store();
        lengthDamage.addStrong(s1);
        lengthDamage.addStrong(s2);
        lengthDamage.addStrong(s3);
        lengthDamage.disk.put(s2.segmentKey(), new HlsResumePlan.LocalDiskFacts(600L,
                sha("partial-101")));
        HlsResumePlan.Plan lengthPlan = HlsResumePlan.decideReuse(samePlaylist, samePlaylist,
                lengthDamage.locals, lengthDamage::inspect);
        check(lengthPlan.countReuse() == 2 && lengthPlan.countFetch() == 1,
                "长度损坏只重取该段");
        check(lengthPlan.toDownload().equals(List.of(s2)), "长度损坏重取顺序");
        check(lengthPlan.orderedActions().get(0).action() == HlsResumePlan.ActionKind.REUSE
                && lengthPlan.orderedActions().get(1).action() == HlsResumePlan.ActionKind.FETCH
                && lengthPlan.orderedActions().get(2).action() == HlsResumePlan.ActionKind.REUSE,
                "长度损坏前后健康段复用");
        check(lengthPlan.orderedActions().get(1).reason().contains("字节数"),
                "长度损坏原因说明");

        Store shaDamage = new Store();
        shaDamage.addStrong(s1);
        shaDamage.addStrong(s2);
        shaDamage.addStrong(s3);
        shaDamage.disk.put(s2.segmentKey(), new HlsResumePlan.LocalDiskFacts(1000L,
                sha("corrupted-101")));
        HlsResumePlan.Plan shaPlan = HlsResumePlan.decideReuse(samePlaylist, samePlaylist,
                shaDamage.locals, shaDamage::inspect);
        check(shaPlan.countReuse() == 2 && shaPlan.countFetch() == 1
                && shaPlan.toDownload().equals(List.of(s2)), "SHA 损坏只重取该段");
        check(shaPlan.orderedActions().get(0).action() == HlsResumePlan.ActionKind.REUSE
                && shaPlan.orderedActions().get(1).action() == HlsResumePlan.ActionKind.FETCH
                && shaPlan.orderedActions().get(2).action() == HlsResumePlan.ActionKind.REUSE,
                "SHA 损坏前后健康段复用");
        check(shaPlan.orderedActions().get(1).reason().contains("SHA-256"),
                "SHA 损坏原因说明");

        // 5. Live tail append uses EXTEND_SAME_STREAM and reuses the overlap.
        HlsResumePlan.Playlist oldAppend = playlist("stream-live", 100, false, null,
                s1, s2, s3);
        HlsResumePlan.Playlist newAppend = playlist("stream-live", 100, false, null,
                s1, s2, s3, s4, s5);
        Store appendStore = new Store();
        appendStore.addStrong(s1);
        appendStore.addStrong(s2);
        appendStore.addStrong(s3);
        HlsResumePlan.Plan appendPlan = HlsResumePlan.decideReuse(oldAppend, newAppend,
                appendStore.locals, appendStore::inspect);
        check(appendPlan.kind() == HlsResumePlan.Kind.EXTEND_SAME_STREAM, "尾部追加为同流延续");
        check(appendPlan.countReuse() == 3 && appendPlan.countFetch() == 2, "尾部追加复用重叠段");
        checkOrder(appendPlan, newAppend.segments(), "尾部追加");
        check(appendPlan.toDownload().equals(List.of(s4, s5)), "新增段按序下载");
        check(appendPlan.expiredLocalKeys().isEmpty() && appendPlan.discardedLocalKeys().isEmpty(),
                "尾部追加无过期或废弃段");
        check(!appendPlan.allFinishedAfterApplying(Map.of()), "新增段未完成时不计完成");
        check(appendPlan.allFinishedAfterApplying(Map.of(
                s4.segmentKey(), Boolean.TRUE, s5.segmentKey(), Boolean.TRUE)),
                "新增段全部成功才完成");

        // 6. Sliding window forward reuses valid overlap and expires evicted old locals.
        Store windowStore = new Store();
        windowStore.addStrong(s1);
        windowStore.addStrong(s2);
        windowStore.addStrong(s3);
        windowStore.addStrong(s4);
        windowStore.addForeign();
        HlsResumePlan.Playlist oldWindow = playlist("stream-live", 100, false, null,
                s1, s2, s3, s4);
        HlsResumePlan.Playlist newWindow = playlist("stream-live", 102, false, null,
                s3, s4, s5, s6);
        HlsResumePlan.Plan windowPlan = HlsResumePlan.decideReuse(oldWindow, newWindow,
                windowStore.locals, windowStore::inspect);
        check(windowPlan.kind() == HlsResumePlan.Kind.EXTEND_SAME_STREAM, "窗口前移为同流延续");
        check(windowPlan.countReuse() == 2 && windowPlan.countFetch() == 2, "窗口前移复用重叠段");
        checkOrder(windowPlan, newWindow.segments(), "窗口前移");
        check(windowPlan.toDownload().equals(List.of(s5, s6)), "窗口前移只取新段");
        check(windowPlan.expiredLocalKeys().contains(s1.segmentKey())
                && windowPlan.expiredLocalKeys().contains(s2.segmentKey()),
                "窗口淘汰旧段列入 expiredLocalKeys");
        check(!windowPlan.expiredLocalKeys().contains(s3.segmentKey())
                && !windowPlan.expiredLocalKeys().contains(s4.segmentKey())
                && !windowPlan.expiredLocalKeys().contains("foreign-task-seg"),
                "过期清理不碰重叠段或无关文件");
        check(windowPlan.discardedLocalKeys().isEmpty(), "窗口前移无废弃段");

        // 7. Middle insertion shifts sequence positions -> RESET_NEW_PLAYLIST, no mixing.
        Store midStore = new Store();
        midStore.addStrong(s1);
        midStore.addStrong(s2);
        midStore.addStrong(s3);
        midStore.addStrong(s4);
        midStore.addForeign();
        HlsResumePlan.Playlist oldMid = playlist("stream-live", 100, true, null,
                s1, s2, s3, s4);
        HlsResumePlan.SegmentSpec inserted = seg(102, "inserted-102.ts");
        HlsResumePlan.SegmentSpec shiftedC = seg(103, "seg-102.ts");
        HlsResumePlan.SegmentSpec shiftedD = seg(104, "seg-103.ts");
        HlsResumePlan.Playlist newMid = playlist("stream-live", 100, true, null,
                s1, s2, inserted, shiftedC, shiftedD);
        HlsResumePlan.Plan midPlan = HlsResumePlan.decideReuse(oldMid, newMid,
                midStore.locals, midStore::inspect);
        check(midPlan.kind() == HlsResumePlan.Kind.RESET_NEW_PLAYLIST, "中间插入触发安全重置");
        check(midPlan.countReuse() == 0 && midPlan.countFetch() == 5, "中间插入全部重新抓取");
        checkOrder(midPlan, newMid.segments(), "中间插入重置");
        check(midPlan.toDownload().equals(newMid.segments()), "中间插入下载顺序按新清单");
        for (HlsResumePlan.Action action : midPlan.orderedActions())
            check(action.action() == HlsResumePlan.ActionKind.FETCH && !action.discardStale(),
                    "插入后旧段绝不进入复用列表");
        check(midPlan.discardedLocalKeys().contains(s1.segmentKey())
                && midPlan.discardedLocalKeys().contains(s2.segmentKey())
                && midPlan.discardedLocalKeys().contains(s3.segmentKey())
                && midPlan.discardedLocalKeys().contains(s4.segmentKey()),
                "插入重置列出旧清单暂存段");
        check(!midPlan.discardedLocalKeys().contains("foreign-task-seg"),
                "重置清理不碰无关文件");
        check(midPlan.expiredLocalKeys().isEmpty(), "重置不混用过期列表");
        check(midPlan.reason().contains("清单初始化映射或分片序列已变化")
                && midPlan.reason().contains("不混用旧清单片段"), "重置中文原因明确");
        check(!midPlan.allFinishedAfterApplying(Map.of(
                s1.segmentKey(), Boolean.TRUE, s2.segmentKey(), Boolean.TRUE)),
                "仅旧前缀成功时重置计划不得假完成");
        Map<String, Boolean> midAll = new LinkedHashMap<>();
        for (HlsResumePlan.SegmentSpec segment : newMid.segments())
            midAll.put(segment.segmentKey(), Boolean.TRUE);
        check(midPlan.allFinishedAfterApplying(midAll), "新清单全部重取成功才完成");

        // 8. Same sequence replaced URI -> safe forced fetch of that segment, no reuse of stale bytes.
        Store replaceStore = new Store();
        replaceStore.addStrong(s1);
        replaceStore.addStrong(s2);
        replaceStore.addStrong(s3);
        replaceStore.addStrong(s4);
        HlsResumePlan.SegmentSpec replaced = seg(101, "seg-101-replaced.ts");
        HlsResumePlan.Playlist oldReplace = playlist("stream-live", 100, true, null,
                s1, s2, s3, s4);
        HlsResumePlan.Playlist newReplace = playlist("stream-live", 100, true, null,
                s1, replaced, s3, s4);
        HlsResumePlan.Plan replacePlan = HlsResumePlan.decideReuse(oldReplace, newReplace,
                replaceStore.locals, replaceStore::inspect);
        check(replacePlan.kind() == HlsResumePlan.Kind.EXTEND_SAME_STREAM,
                "同序号换 URI 仍为同流但只强制重取变化段");
        check(replacePlan.countReuse() == 3 && replacePlan.countFetch() == 1,
                "同序号换 URI 不得复用旧段");
        checkOrder(replacePlan, newReplace.segments(), "同序号替换");
        HlsResumePlan.Action replacedAction = replacePlan.orderedActions().get(1);
        check(replacedAction.action() == HlsResumePlan.ActionKind.FETCH
                && replacedAction.discardStale()
                && replacedAction.reason().contains("身份已变化")
                && replacedAction.reason().contains("强制重取"),
                "替换段标记 discardStale 并说明原因");
        check(replacePlan.toDownload().equals(List.of(replaced)), "只重取被替换段");
        check(replacePlan.discardedLocalKeys().contains(s2.segmentKey())
                && !replacePlan.discardedLocalKeys().contains(s1.segmentKey()),
                "旧替换段进入待清理集合");
        check(!replacePlan.allFinishedAfterApplying(Map.of(s2.segmentKey(), Boolean.TRUE)),
                "旧 key 成功不能顶替被替换的新 key");
        check(replacePlan.allFinishedAfterApplying(
                Map.of(replaced.segmentKey(), Boolean.TRUE)), "新替换段成功后才完成");

        // 9. Playlist identity changes -> full RESET, old segments never reused.
        Store idStore = new Store();
        idStore.addStrong(s1);
        idStore.addStrong(s2);
        idStore.addStrong(s3);
        idStore.addForeign();
        HlsResumePlan.Playlist oldIdentity = playlist("stream-a", 100, true, null, s1, s2, s3);
        HlsResumePlan.Playlist newIdentity = playlist("stream-b", 100, true, null, s1, s2, s3);
        HlsResumePlan.Plan identityPlan = HlsResumePlan.decideReuse(oldIdentity, newIdentity,
                idStore.locals, idStore::inspect);
        check(identityPlan.kind() == HlsResumePlan.Kind.RESET_NEW_PLAYLIST, "身份变化触发重置");
        check(identityPlan.countReuse() == 0 && identityPlan.countFetch() == 3,
                "身份变化全部重取，不沿用同 key 旧字节");
        for (HlsResumePlan.Action action : identityPlan.orderedActions())
            check(action.action() == HlsResumePlan.ActionKind.FETCH, "身份变化旧段绝不进入复用");
        check(identityPlan.discardedLocalKeys().contains(s1.segmentKey())
                && !identityPlan.discardedLocalKeys().contains("foreign-task-seg"),
                "身份变化清理仅限本任务旧段");
        check(identityPlan.reason().contains("目标身份已变化")
                && identityPlan.reason().contains("清单初始化映射或分片序列已变化"),
                "身份变化中文原因");
        check(!identityPlan.allFinishedAfterApplying(Map.of()), "身份重置无成功不计完成");

        // 10. EXT-X-MAP changes -> full RESET even with identical segment keys.
        Store mapStore = new Store();
        mapStore.addStrong(s1);
        mapStore.addStrong(s2);
        mapStore.addStrong(s3);
        HlsResumePlan.Playlist oldMap = playlist("stream-a", 100, true,
                "https://media.example/hls/init-v1.mp4", s1, s2, s3);
        HlsResumePlan.Playlist newMap = playlist("stream-a", 100, true,
                "https://media.example/hls/init-v2.mp4", s1, s2, s3);
        HlsResumePlan.Plan mapPlan = HlsResumePlan.decideReuse(oldMap, newMap,
                mapStore.locals, mapStore::inspect);
        check(mapPlan.kind() == HlsResumePlan.Kind.RESET_NEW_PLAYLIST,
                "EXT-X-MAP 变化触发重置");
        check(mapPlan.countReuse() == 0 && mapPlan.countFetch() == 3,
                "初始化映射变化全部重新抓取");
        for (HlsResumePlan.Action action : mapPlan.orderedActions())
            check(action.action() == HlsResumePlan.ActionKind.FETCH,
                    "初始化映射变化旧段绝不复用");
        check(mapPlan.discardedLocalKeys().equals(
                List.of(s1.segmentKey(), s2.segmentKey(), s3.segmentKey())),
                "初始化映射变化列出旧暂存段");
        check(mapPlan.reason().contains("EXT-X-MAP")
                && mapPlan.reason().contains("不混用旧清单片段"), "初始化映射变化中文原因");

        // 11. Discontinuity flag changes identity and cannot silently reuse old bytes.
        Store discStore = new Store();
        discStore.addStrong(s1);
        HlsResumePlan.Playlist oldDisc = playlist("stream-disc", 100, true, null, s1);
        HlsResumePlan.Playlist newDisc = playlist("stream-disc", 100, true, null, discSame);
        HlsResumePlan.Plan discPlan = HlsResumePlan.decideReuse(oldDisc, newDisc,
                discStore.locals, discStore::inspect);
        check(!discPlan.orderedActions().get(0).target().segmentKey().equals(s1.segmentKey()),
                "不连续点段使用不同身份键");
        check(discPlan.kind() == HlsResumePlan.Kind.EXTEND_SAME_STREAM
                && discPlan.countReuse() == 0 && discPlan.countFetch() == 1,
                "不连续点变化不得复用普通段");
        check(discPlan.orderedActions().get(0).action() == HlsResumePlan.ActionKind.FETCH
                && discPlan.orderedActions().get(0).discardStale(),
                "不连续点变化强制重取并标记旧段作废");
        check(discPlan.discardedLocalKeys().contains(s1.segmentKey()),
                "不连续点变化清理旧段");

        System.out.println("PASS " + checks + " S04HlsResumeChecks");
    }
}
