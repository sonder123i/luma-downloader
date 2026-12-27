package app.link.mobile;

import java.io.*;
import java.net.*;
import java.util.*;

/** Pure-JVM checks for CDN node representation identity, range reuse and node switching. */
public final class S03FailoverIdentityChecks {
    private S03FailoverIdentityChecks() {}

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
    }

    private static MediaFailover.Representation rep(String etag, String resourceTag, long length) {
        return new MediaFailover.Representation(etag, resourceTag, length);
    }

    private static void representation() {
        MediaFailover.Representation strong = rep("  \"etag-v1\"  ", "  bvid:BV1:cid:2:qn:80:video  ", 12_000L);
        check("\"etag-v1\"".equals(strong.etag), "raw etag trimmed");
        check("\"etag-v1\"".equals(strong.strongEtag), "strong etag recognized");
        check("bvid:BV1:cid:2:qn:80:video".equals(strong.resourceTag), "resource tag trimmed");
        check(strong.contentLength == 12_000L && strong.hasStrongEtag() && !strong.hasWeakEtag()
                && strong.hasResourceTag(), "strong representation fields");

        MediaFailover.Representation weak = rep("W/\"etag-v1\"", null, 12_000L);
        check("W/\"etag-v1\"".equals(weak.etag) && weak.strongEtag == null
                && !weak.hasStrongEtag() && weak.hasWeakEtag(), "weak etag kept raw but not strong");

        MediaFailover.Representation unquoted = rep("etag-v1", null, 12_000L);
        check(unquoted.etag != null && unquoted.strongEtag == null
                && !unquoted.hasStrongEtag() && !unquoted.hasWeakEtag(), "unquoted validator not strong");

        MediaFailover.Representation lowerWeak = rep("w/\"etag-v1\"", null, 1L);
        check(lowerWeak.hasWeakEtag() && !lowerWeak.hasStrongEtag(), "lowercase weak marker not strong");

        MediaFailover.Representation blank = rep("   ", "   ", -1L);
        check(blank.etag == null && blank.strongEtag == null && blank.resourceTag == null
                && blank.contentLength == -1L, "blank optional fields normalized");

        boolean rejected = false;
        try {
            rep(null, null, -2L);
        } catch (IllegalArgumentException expected) {
            rejected = true;
        }
        check(rejected, "contentLength below -1 rejected");
    }

    private static void reuseMatrix() {
        MediaFailover.Representation local = rep("\"etag-v1\"", null, 1000L);
        MediaFailover.ReuseDecision same = MediaFailover.canReuseRanges(
                local, rep("  \"etag-v1\" ", null, 1000L));
        check(same.reuse && "强 ETag 一致，复用已校验区间".equals(same.reason),
                "same strong etag reuses ranges with reason");

        MediaFailover.ReuseDecision changed = MediaFailover.canReuseRanges(
                local, rep("\"etag-v2\"", null, 1000L));
        check(!changed.reuse && changed.reason.contains("强 ETag 不一致")
                && changed.reason.contains("重新下载"), "different strong etag refused with reason");

        MediaFailover.ReuseDecision veto = MediaFailover.canReuseRanges(
                rep("\"etag-v1\"", "bvid:BV1:cid:2:qn:80:video", 1000L),
                rep("\"etag-v2\"", "bvid:BV1:cid:2:qn:80:video", 1000L));
        check(!veto.reuse && veto.reason.contains("强 ETag 不一致"),
                "strong etag mismatch vetoes resourceTag proof");

        check(MediaFailover.canReuseRanges(local, rep("\"etag-v1\"", null, -1L)).reuse,
                "unknown candidate length is compatible");
        check(MediaFailover.canReuseRanges(rep("\"etag-v1\"", null, -1L), local).reuse,
                "unknown local length is compatible");
        MediaFailover.ReuseDecision lengthConflict = MediaFailover.canReuseRanges(
                local, rep("\"etag-v1\"", null, 999L));
        check(!lengthConflict.reuse && lengthConflict.reason.contains("无法证明")
                && lengthConflict.reason.contains("防错拼"), "strong etag length conflict refused");

        MediaFailover.Representation weakA = rep("W/\"etag-v1\"", null, 1000L);
        MediaFailover.ReuseDecision weakAlone = MediaFailover.canReuseRanges(
                weakA, rep("W/\"etag-v1\"", null, 1000L));
        check(!weakAlone.reuse && weakAlone.reason.contains("无法证明")
                && weakAlone.reason.contains("防错拼"), "weak etag alone cannot prove identity");

        MediaFailover.ReuseDecision weakVsStrong = MediaFailover.canReuseRanges(
                weakA, rep("\"etag-v1\"", null, 1000L));
        check(!weakVsStrong.reuse && weakVsStrong.reason.contains("无法证明"),
                "weak vs strong validator refused");

        String tag = "bvid:BV1:cid:2:qn:80:video";
        MediaFailover.ReuseDecision tagReuse = MediaFailover.canReuseRanges(
                rep(null, tag, 2048L), rep("W/\"cdn-local\"", " " + tag + " ", 2048L));
        check(tagReuse.reuse && "内容版本标识与长度一致".equals(tagReuse.reason),
                "resourceTag and known equal positive length reuse");

        MediaFailover.ReuseDecision weakEqualWithTag = MediaFailover.canReuseRanges(
                rep("W/\"v1\"", tag, 2048L), rep("W/\"v1\"", tag, 2048L));
        check(weakEqualWithTag.reuse && weakEqualWithTag.reason.contains("内容版本标识与长度一致"),
                "equal weak validators may reuse via resourceTag proof");

        MediaFailover.ReuseDecision weakMismatch = MediaFailover.canReuseRanges(
                rep("W/\"v1\"", tag, 2048L), rep("W/\"v2\"", tag, 2048L));
        check(!weakMismatch.reuse && weakMismatch.reason.contains("无法证明"),
                "unequal weak etags refused even with matching resourceTag");

        check(!MediaFailover.canReuseRanges(rep(null, tag, -1L), rep(null, tag, 2048L)).reuse,
                "resourceTag unknown length refused");
        check(!MediaFailover.canReuseRanges(rep(null, tag, 2048L), rep(null, tag, 2049L)).reuse,
                "resourceTag length mismatch refused");
        check(!MediaFailover.canReuseRanges(rep(null, tag, 0L), rep(null, tag, 0L)).reuse,
                "resourceTag zero length refused");
        check(!MediaFailover.canReuseRanges(rep(null, tag, 2048L), rep(null, null, 2048L)).reuse,
                "one missing resourceTag refused");

        MediaFailover.ReuseDecision none = MediaFailover.canReuseRanges(
                rep(null, null, 1000L), rep(null, null, 1000L));
        check(!none.reuse && none.reason.contains("无法证明") && none.reason.contains("防错拼")
                && none.reason.contains("从头下载"), "no credential refused with clear explanation");
        check(!MediaFailover.canReuseRanges(null, local).reuse
                && !MediaFailover.canReuseRanges(local, null).reuse, "null representation refused");

        check(MediaFailover.canReuseRanges("\"etag-v1\"", null, 1000L,
                "\"etag-v1\"", null, 1000L), "boolean overload strong reuse");
        check(!MediaFailover.canReuseRanges("\"etag-v1\"", null, 1000L,
                "\"etag-v2\"", null, 1000L), "boolean overload strong changed");
        check(MediaFailover.canReuseRanges(null, tag, 2048L, null, tag, 2048L),
                "boolean overload resourceTag reuse");
        check(!MediaFailover.canReuseRanges(null, null, 2048L, null, null, 2048L),
                "boolean overload no identity");
    }

    private static void candidatesAndSwitch() {
        List<String> cands = MediaFailover.candidates("https://cdn1.example/a.m4s", new String[]{
                "https://cdn1.example/a.m4s",
                "http://insecure.example/x",
                "https://user:pass@cdn2.example/secret",
                "https://user@cdn3.example/x",
                "https://cdn4.example/b.m4s",
                "https://cdn5.example/c.m4s",
                "https://cdn6.example/d.m4s",
                "https://",
                "not-a-url",
                null
        }, MediaFailover.DEFAULT_MAX_CANDIDATES);
        check(cands.equals(Arrays.asList(
                "https://cdn1.example/a.m4s",
                "https://cdn4.example/b.m4s",
                "https://cdn5.example/c.m4s")),
                "candidates filter http/userinfo/invalid, dedup order and cap");
        check(cands.stream().noneMatch(u -> u.contains("@") || !u.startsWith("https://")),
                "filtered candidates contain no userinfo or http");

        List<String> dedup = MediaFailover.candidates("https://cdn1.example/a", new String[]{
                "https://cdn1.example/a", "https://cdn2.example/b",
                "https://cdn2.example/b", "https://cdn3.example/c"
        }, 10);
        check(dedup.equals(Arrays.asList(
                "https://cdn1.example/a", "https://cdn2.example/b", "https://cdn3.example/c")),
                "dedup preserves candidate order");

        List<String> capOne = MediaFailover.candidates("https://cdn1.example/a",
                new String[]{"https://cdn2.example/b"}, 0);
        check(capOne.equals(Collections.singletonList("https://cdn1.example/a")),
                "maxCandidates clamps to one");
        List<String> skipBadPrimary = MediaFailover.candidates("https://user:pass@cdn1.example/a",
                new String[]{"https://cdn2.example/b"}, 3);
        check(skipBadPrimary.equals(Collections.singletonList("https://cdn2.example/b")),
                "userinfo primary skipped");
        List<String> skipHttpPrimary = MediaFailover.candidates("http://cdn1.example/a",
                new String[]{"https://cdn2.example/b"}, 1);
        check(skipHttpPrimary.equals(Collections.singletonList("https://cdn2.example/b")),
                "http primary skipped");

        for (int code : new int[]{401, 403, 408, 410, 412, 429, 500, 503, 599}) {
            check(MediaFailover.shouldSwitchNodeOnStatus(code, false), "switch on HTTP " + code);
        }
        for (int code : new int[]{0, 200, 304, 400, 404}) {
            check(!MediaFailover.shouldSwitchNodeOnStatus(code, false), "keep on HTTP " + code);
        }
        check(MediaFailover.shouldSwitchNodeOnStatus(0, true), "timeout switches candidate");
        check(!MediaFailover.shouldSwitchNodeOnStatus(400, false), "bad request does not switch");

        check(MediaFailover.shouldSwitchNodeOnStatus(new SocketTimeoutException()),
                "socket timeout switchable");
        check(MediaFailover.shouldSwitchNodeOnStatus(new ConnectException()),
                "connect failure switchable");
        check(MediaFailover.shouldSwitchNodeOnStatus(new EOFException()),
                "connection reset/EOF switchable");
        check(!MediaFailover.shouldSwitchNodeOnStatus(new RangeFile.LowSpaceException(100, 10)),
                "local low space not switchable");
        check(!MediaFailover.shouldSwitchNodeOnStatus(new RangeFile.Invalid()),
                "policy Invalid not switchable");
        check(!MediaFailover.shouldSwitchNodeOnStatus(new InterruptedIOException("pause")),
                "user pause not switchable");
        check(!MediaFailover.shouldSwitchNodeOnStatus(new RangeFile.HttpStatusException(404)),
                "404 global missing not blindly switchable");
        check(MediaFailover.shouldSwitchNodeOnStatus(new RangeFile.HttpStatusException(401)),
                "401 expired signature switchable");
        check(MediaFailover.shouldSwitchNodeOnStatus(new RangeFile.HttpStatusException(429)),
                "429 rate-limit switchable");
        check(MediaFailover.shouldSwitchNodeOnStatus(new RangeFile.HttpStatusException(503)),
                "503 server error switchable");
        check(!MediaFailover.shouldSwitchNodeOnStatus(new RangeFile.HttpStatusException(400)),
                "400 not switchable in IOException overload");

        check(MediaFailover.retryableNodeError(new RangeFile.HttpStatusException(404)),
                "legacy retryableNodeError 404 semantics preserved");
        check(!MediaFailover.retryableNodeError(new RangeFile.HttpStatusException(401)),
                "legacy retryableNodeError 401 semantics preserved");
    }

    public static void main(String[] args) {
        representation();
        reuseMatrix();
        candidatesAndSwitch();
        System.out.println("PASS S03FailoverIdentityChecks");
    }
}
