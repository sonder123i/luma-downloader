package app.link.mobile;

import static app.link.mobile.PanCatalogPlan.*;
import static app.link.mobile.PanCatalogPlan.EntryKind.*;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;
import java.util.stream.IntStream;

public final class PanCatalogChecks {
    private static int passed;
    private static final String SECRET = "PrivateTestValue";
    private static final String SHA = "ab".repeat(32);
    private static final Set<String> IDS = Set.of("b", "a", "c");
    private static final Capability DRIVE = classify("https://pan.baidu.com/drive/files");
    private static final List<NodeInput> TREE = List.of(
            new NodeInput("b", "B", "讲义.pdf", false, 22),
            new NodeInput("c", "B", "练习.pdf", false, 33),
            new NodeInput("A", "root", "课程A", true, 0),
            new NodeInput("B", "root", "课程B", true, 0),
            new NodeInput("root", null, "资料", true, 0),
            new NodeInput("a", "A", " 讲义.pdf ", false, 11, SHA.toUpperCase(java.util.Locale.ROOT)));

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        passed++;
    }

    private static void reject(Runnable action, String label) {
        try {
            action.run();
        } catch (IllegalArgumentException e) {
            check(e.getCause() == null && !e.toString().contains(SECRET), label);
            return;
        }
        throw new AssertionError(label);
    }

    private static void immutable(Runnable action) {
        try {
            action.run();
        } catch (UnsupportedOperationException expected) {
            passed++;
            return;
        }
        throw new AssertionError("mutable collection");
    }

    private static void entries() {
        Map<String, Provider> providers = Map.of("pan.baidu.com", Provider.BAIDU,
                "pan.quark.cn", Provider.QUARK, "www.123pan.com", Provider.PAN123,
                "www.alipan.com", Provider.ALIPAN);
        Map<String, EntryKind> paths = Map.of("/files/demo.PDF", DIRECT_LINK, "/s/id", PUBLIC_SHARE,
                "/s/id?pwd=" + SECRET, PASSWORD_SHARE, "/drive/file.zip", PERSONAL_FILE,
                "/client/download/app.zip", OFFICIAL_PAGE_JUMP);
        providers.forEach((host, provider) -> paths.forEach((path, kind) -> {
            Capability c = classify("https://" + host + path);
            String label = provider + " " + kind;
            check(c.kind() == kind, label);
            check(c.provider() == provider, label + " provider");
            check(c.downloadableNatively() == (kind != OFFICIAL_PAGE_JUMP), label + " native");
            check(c.requiresAuth() == (kind == PERSONAL_FILE), label + " login");
            check(c.requiresCode() == (kind == PASSWORD_SHARE), label + " code");
            check(!c.reason().isBlank() && !c.toString().contains(SECRET), label + " safe summary");
        }));
        check(classify("https://cdn.example.org/file.zip").provider() == Provider.GENERIC, "generic");
        check(classify("https://pan.baidu.com.example.org/s/x").provider() == Provider.UNKNOWN, "host boundary");
        check(!classify("https://example.org/s/x.pdf").downloadableNatively(), "unknown share");
        check(classify("https://pan.baidu.com/s/id?x=pwd=value").kind() == PUBLIC_SHARE, "query boundary");
        check(classify("https://pan.baidu.com/s/id?%70WD=").requiresCode(), "encoded field");
        check(classify("https://pan.quark.cn/s/x?password=value").requiresCode(), "password field");
        for (String segment : List.of("client", "download", "openapp")) {
            check(!classify("https://www.123pan.com/" + segment + "/a.zip").downloadableNatively(), segment);
        }
        for (String bad : List.of("http://example.org/x", "ftp://host/file", "https:///bad",
                "https://name:" + SECRET + "@example.org/", "https://example.org/?pwd=%zz" + SECRET,
                "//host/path", "https://@example.org/")) {
            reject(() -> classify(bad), "bad URL");
            reject(() -> safeUrlSummary(bad), "unsafe summary");
        }
        for (String key : List.of("pwd", "password", "token", "access_token", "custom")) {
            String url = "https://pan.baidu.com/s/" + SECRET + "?" + key + "=" + SECRET + "#" + SECRET;
            String summary = safeUrlSummary(url);
            check(summary.contains("<redacted>") && !summary.contains(SECRET), key);
            check(!classify(url).toString().contains(SECRET), "query omitted");
        }
    }

    private static Catalog catalog(List<NodeInput> nodes) { return new Catalog(DRIVE, "share", nodes); }
    private static NodeInput dir(String id, String parent) { return new NodeInput(id, parent, id, true, 0); }

    private static void trees() {
        List<NodeInput> input = new ArrayList<>(TREE);
        Catalog cat = catalog(input);
        Collections.reverse(input);
        check(cat.catalogToken().equals(catalog(input).catalogToken()), "canonical order");
        input.clear();
        check(cat.catalogToken().matches("[a-f0-9]{64}"), "sha256 catalog");
        check(cat.fullPath("root").equals("/资料"), "root");
        check(cat.fullPath("a").equals("/资料/课程A/讲义.pdf"), "first path");
        check(cat.fullPath("b").equals("/资料/课程B/讲义.pdf"), "second path");
        check(cat.breadcrumbs("b").equals(List.of("资料", "课程B", "讲义.pdf")), "breadcrumbs");
        immutable(() -> cat.breadcrumbs("a").clear());
        reject(() -> cat.fullPath(SECRET), "missing node");
        reject(() -> catalog(List.of(dir("A", "A"))), "self");
        reject(() -> catalog(List.of(dir("X", null), dir("A", "B"), dir("B", "A"))), "cycle");
        reject(() -> catalog(List.of(dir("A", "B"), dir("B", "C"), dir("C", "A"))), "long cycle");
        reject(() -> catalog(List.of(dir("A", "missing"))), "missing parent");
        reject(() -> catalog(List.of(new NodeInput("x", null, "f", false, 1), dir("A", "x"))), "file parent");
        reject(() -> catalog(List.of(dir("A", null), dir("A", null))), "duplicate id");
        reject(() -> catalog(List.of(dir("p", null), new NodeInput("1", "p", "f", false, 1),
                new NodeInput("2", "p", " f ", false, 2))), "duplicate sibling");
        for (String name : List.of(" ", ".", " .. ", "a/b", "a\\b", "a\nb", "\u007f")) {
            reject(() -> new NodeInput("x", null, name, false, 0), "path segment");
        }
        reject(() -> dir("", null), "blank id");
        reject(() -> dir("x|y", null), "ambiguous id");
        reject(() -> new NodeInput("x", null, "x", false, -1), "negative bytes");
        for (String digest : List.of("", "a".repeat(63), "g".repeat(64), "0".repeat(65))) {
            reject(() -> new NodeInput("x", null, "x", false, 1, digest), "bad digest");
        }
        NodeInput title = new NodeInput("x", null, "pwd=" + SECRET, false, 0);
        check(catalog(List.of(title)).fullPath("x").equals("/pwd=" + SECRET), "preserve literal title");
        check(!title.toString().contains(SECRET), "safe node");
        Selection selected = cat.select(IDS, "alice");
        check(selected.items().size() == 3, "three files");
        check(selected.items().stream().map(Item::fileId).toList().equals(List.of("a", "c", "b")), "path order");
        check(selected.selectedPathSummary().equals("/资料/课程A/讲义.pdf\n/资料/课程B/练习.pdf\n/资料/课程B/讲义.pdf"), "review");
        Item first = selected.items().get(0);
        check(first.name().equals("讲义.pdf") && first.sizeBytes() == 11, "metadata");
        check(first.expectedDigestOrNull().equals(SHA), "normalized digest");
        check(first.resourceKey().equals("BAIDU|alice|share|a"), "identity");
        immutable(() -> selected.items().clear());
        reject(() -> cat.select(Set.of(), "alice"), "empty");
        reject(() -> cat.select(Set.of("a", "A"), "alice"), "directory");
        reject(() -> cat.select(Set.of("a", "unknown"), "alice"), "unknown");
        reject(() -> cat.select(IDS, "a|b"), "invalid account");
        List<NodeInput> files = IntStream.rangeClosed(0, MAX_SELECTION)
                .mapToObj(i -> new NodeInput("f" + i, null, "n" + i, false, i)).toList();
        Catalog large = catalog(files);
        Set<String> all = files.stream().map(NodeInput::id).collect(Collectors.toSet());
        reject(() -> large.select(all, "alice"), "over limit");
        all.remove("f0");
        check(large.select(all, "alice").items().size() == MAX_SELECTION, "at limit");
    }

    private static SessionView changed(String parent, long bytes, String digest) {
        List<NodeInput> nodes = new ArrayList<>(TREE);
        nodes.set(5, new NodeInput("a", parent, "讲义.pdf", false, bytes, digest));
        return new SessionView("alice", 1, true, catalog(nodes));
    }

    private static void sessions() {
        Catalog cat = catalog(TREE);
        SessionView original = new SessionView("alice", 1, true, cat);
        SessionView renewed = new SessionView("alice", 2, true, catalog(TREE));
        SessionView switched = new SessionView("bob", 1, true, cat);
        SessionView revoked = new SessionView("alice", 1, false, cat);
        Ticket old = issueConfirmation(original, IDS);
        check(old.token().matches("[a-f0-9]{64}"), "ticket hash");
        check(old.token().equals(issueConfirmation(original, IDS).token()), "stable ticket");
        check(!old.token().equals(issueConfirmation(original, Set.of("a")).token()), "selection bound");
        check(verifySubmission(original, old).allowed(), "original");
        check(!verifySubmission(renewed, old).allowed(), "reauth");
        check(!verifySubmission(switched, old).allowed(), "switch");
        check(verifySubmission(switched, old).reason().equals("账号已切换"), "switch reason");
        check(!verifySubmission(revoked, old).allowed(), "revoked");
        reject(() -> issueConfirmation(revoked, IDS), "no login");
        reject(() -> old.relocateWithNewSession(switched), "cross account");
        reject(() -> old.relocateWithNewSession(revoked), "revoked draft");
        check(old.relocateWithNewSession(renewed).equals(old.selection()), "same files");
        Ticket fresh = issueConfirmation(renewed, IDS);
        check(fresh.resourceKeys().equals(old.resourceKeys()), "stable keys");
        check(!fresh.token().equals(old.token()), "new confirmation");
        check(verifySubmission(renewed, fresh).allowed(), "after review");
        immutable(() -> old.resourceKeys().clear());
        Ticket other = issueConfirmation(switched, IDS);
        check(Collections.disjoint(old.resourceKeys(), other.resourceKeys()), "account keys");
        check(!old.token().equals(other.token()), "account ticket");
        String request = requestScopeKey(original);
        check(isRequestCurrent(request, original), "live callback");
        check(!isRequestCurrent(cacheScopeKey(original), original), "cache domain");
        SessionView moved = changed("root", 11, SHA);
        check(old.relocateWithNewSession(moved).selectedPathSummary().contains("/资料/讲义.pdf"), "moved draft");
        for (SessionView next : List.of(renewed, switched, revoked, moved)) {
            check(!cacheScopeKey(original).equals(cacheScopeKey(next)), "cache invalidated");
            check(!request.equals(requestScopeKey(next)), "request changed");
            check(!isRequestCurrent(request, next), "stale callback");
        }
        for (SessionView next : List.of(changed("A", 12, SHA), changed("A", 11, "0".repeat(64)),
                changed("A", 11, null), new SessionView("alice", 1, true, new Catalog(DRIVE, "other", TREE)),
                new SessionView("alice", 1, true, new Catalog(classify("https://pan.quark.cn/drive"), "share", TREE)),
                new SessionView("alice", 1, true, catalog(TREE.subList(0, 5))))) {
            check(!next.catalogToken().equals(old.catalogToken()), "catalog changed");
            check(!verifySubmission(next, old).allowed(), "catalog confirmation invalidated");
            reject(() -> old.relocateWithNewSession(next), "changed resource");
        }
        check(!verifySubmission(moved, old).allowed(), "moved needs review");
        Catalog gated = new Catalog(classify("https://pan.baidu.com/s/x?pwd=" + SECRET), "x", TREE);
        Ticket privateTicket = issueConfirmation(new SessionView("alice", 1, true, gated), IDS);
        check(!verifySubmission(new SessionView("alice", 1, false, gated), privateTicket).allowed(), "private logout");
        Catalog open = new Catalog(classify("https://pan.baidu.com/s/x"), "x", TREE);
        SessionView guest = new SessionView("guest", 0, false, open);
        check(verifySubmission(guest, issueConfirmation(guest, IDS)).allowed(), "public guest");
        Catalog jump = new Catalog(classify("https://pan.baidu.com/openapp"), "x", TREE);
        reject(() -> issueConfirmation(new SessionView("alice", 1, true, jump), IDS), "jump blocked");
        check(!privateTicket.toString().contains(SECRET), "safe ticket");
        check(!original.toString().contains("alice"), "safe session");
    }

    public static void main(String[] args) {
        entries();
        trees();
        sessions();
        System.out.println("PASS " + passed + " PanCatalogChecks");
    }
}
