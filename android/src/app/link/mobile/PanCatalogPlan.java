package app.link.mobile;

import java.net.URI;
import java.net.URISyntaxException;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.TreeMap;
import java.util.stream.Collectors;

/** Offline candidates and file confirmations. Never stores URLs, codes or credentials. */
public final class PanCatalogPlan {
    private PanCatalogPlan() {}

    public enum EntryKind { DIRECT_LINK, PUBLIC_SHARE, PASSWORD_SHARE, PERSONAL_FILE, OFFICIAL_PAGE_JUMP }
    public enum Provider { BAIDU, QUARK, PAN123, ALIPAN, GENERIC, UNKNOWN }
    public static final int MAX_SELECTION = 1000;

    public record Capability(Provider provider, EntryKind kind, String host) {
        public boolean downloadableNatively() { return kind != EntryKind.OFFICIAL_PAGE_JUMP; }
        public boolean requiresAuth() { return kind == EntryKind.PERSONAL_FILE; }
        public boolean requiresCode() { return kind == EntryKind.PASSWORD_SHARE; }
        public String reason() {
            return switch (kind) {
                case DIRECT_LINK -> "需核实直链文件响应";
                case PUBLIC_SHARE -> "需分享标识与文件标识";
                case PASSWORD_SHARE -> "需有效提取码会话与文件标识";
                case PERSONAL_FILE -> "需账号授权与文件标识";
                case OFFICIAL_PAGE_JUMP -> "仅打开页面，不能原生下载";
            };
        }
        @Override public String toString() { return provider + " " + kind; }
    }

    private static URI parse(String url) {
        try {
            URI uri = new URI(url == null ? "" : url);
            if ("https".equalsIgnoreCase(uri.getScheme()) && uri.getHost() != null
                    && uri.getRawUserInfo() == null) return uri;
        } catch (URISyntaxException ignored) {
            // Parser diagnostics contain the original URL.
        }
        throw new IllegalArgumentException("需要不含用户信息的有效 HTTPS 地址");
    }

    private static String urlDecodeUtf8(String value) {
        try {
            return URLDecoder.decode(value, "UTF-8");
        } catch (java.io.UnsupportedEncodingException impossible) {
            throw new IllegalArgumentException(impossible);
        }
    }

    private static boolean hasCodeField(URI uri) {
        if (uri.getRawQuery() == null) return false;
        for (String pair : uri.getRawQuery().split("&")) {
            int equals = pair.indexOf('=');
            if (equals < 0) continue;
            String key = urlDecodeUtf8(pair.substring(0, equals));
            if (key.equalsIgnoreCase("pwd") || key.equalsIgnoreCase("password")) return true;
        }
        return false;
    }

    /**
     * HTTPS candidates only, never evidence of a completed transfer. Client/download/openapp
     * segments win over suffixes. Known hosts use /s/{id} (pwd/password field implies code)
     * and /drive/, /disk/ or /personal/ for private files. Otherwise allow listed file
     * suffixes only. Unrecognized pages are external and cannot issue tickets.
     */
    public static Capability classify(String url) {
        URI uri = parse(url);
        String host = uri.getHost().toLowerCase(Locale.ROOT);
        Provider provider = switch (host) {
            case "pan.baidu.com" -> Provider.BAIDU;
            case "pan.quark.cn" -> Provider.QUARK;
            case "123pan.com", "www.123pan.com", "123pan.cn", "www.123pan.cn",
                    "vip.123pan.cn" -> Provider.PAN123;
            case "alipan.com", "www.alipan.com", "www.aliyundrive.com" -> Provider.ALIPAN;
            default -> Provider.UNKNOWN;
        };
        String path = uri.normalize().getPath().toLowerCase(Locale.ROOT);
        EntryKind kind = EntryKind.OFFICIAL_PAGE_JUMP;
        if (!path.matches("(?s).*/(client|download|openapp)([./].*)?")) {
            if (provider != Provider.UNKNOWN && path.matches("/s/[^/]+(/.*)?")) {
                kind = hasCodeField(uri) ? EntryKind.PASSWORD_SHARE : EntryKind.PUBLIC_SHARE;
            } else if (provider != Provider.UNKNOWN && path.matches("/(drive|disk|personal)(/.*)?")) {
                kind = EntryKind.PERSONAL_FILE;
            } else if (!path.startsWith("/s/") && path.matches(".+\\.(pdf|zip|7z|mp4|mp3|jpg|png|bin)")) {
                kind = EntryKind.DIRECT_LINK;
                if (provider == Provider.UNKNOWN) provider = Provider.GENERIC;
            }
        }
        return new Capability(provider, kind, host);
    }

    /** Hide paths, fragments and all query values, including nonstandard credential fields. */
    public static String safeUrlSummary(String url) {
        URI uri = parse(url);
        return "https://" + uri.getHost() + "/…" + (uri.getRawQuery() == null ? "" : "?<redacted>");
    }

    private static String checkedId(String value) {
        if (value == null || value.isBlank() || value.contains("|")
                || value.chars().anyMatch(Character::isISOControl))
            throw new IllegalArgumentException("无效身份标识");
        return value;
    }

    public record NodeInput(String id, String parentId, String name, boolean isDir,
                            long sizeBytes, String expectedDigestOrNull) {
        public NodeInput(String id, String parentId, String name, boolean isDir, long sizeBytes) {
            this(id, parentId, name, isDir, sizeBytes, null);
        }

        public NodeInput {
            checkedId(id);
            if (parentId != null) checkedId(parentId);
            if (name == null || name.isBlank() || name.contains("/") || name.contains("\\")
                    || name.chars().anyMatch(Character::isISOControl))
                throw new IllegalArgumentException("无效路径段");
            name = name.strip();
            if (name.equals(".") || name.equals("..") || sizeBytes < 0)
                throw new IllegalArgumentException("无效节点");
            if (expectedDigestOrNull != null) {
                if (isDir || !expectedDigestOrNull.matches("[a-fA-F0-9]{64}"))
                    throw new IllegalArgumentException("无效文件摘要");
                expectedDigestOrNull = expectedDigestOrNull.toLowerCase(Locale.ROOT);
            }
        }
        @Override public String toString() { return isDir ? "Directory" : "File"; }
    }

    public record Item(String fileId, String fullPath, String name, long sizeBytes,
                       String expectedDigestOrNull, String resourceKey) {
        @Override public String toString() { return "Item(" + sizeBytes + ")"; }
    }

    public record Selection(List<Item> items) {
        public Selection { items = List.copyOf(items); }
        /** For user review only. Never log names or paths. */
        public String selectedPathSummary() {
            return items.stream().map(Item::fullPath).collect(Collectors.joining("\n"));
        }
        @Override public String toString() { return "Selection(" + items.size() + ")"; }
    }

    private record Sibling(String parent, String name) {}

    public static final class Catalog {
        private final Capability entry;
        private final String root;
        private final Map<String, NodeInput> nodes;
        private final String token;

        public Catalog(Capability entry, String shareOrRootId, List<NodeInput> inputs) {
            this.entry = Objects.requireNonNull(entry);
            root = checkedId(shareOrRootId);
            Map<String, NodeInput> ordered = new TreeMap<>();
            Set<Sibling> siblings = new HashSet<>();
            for (NodeInput n : inputs) {
                if (ordered.put(n.id(), n) != null) throw new IllegalArgumentException("节点标识重复");
                if (!siblings.add(new Sibling(n.parentId(), n.name())))
                    throw new IllegalArgumentException("同目录重名");
            }
            nodes = Map.copyOf(ordered);
            Set<String> done = new HashSet<>();
            Fingerprint hash = new Fingerprint();
            hash.add(entry.provider().name(), entry.kind().name(), entry.host(), root);
            for (NodeInput n : ordered.values()) {
                // Iterative parent walk also checks disconnected cycles and deeply nested trees.
                Set<String> chain = new HashSet<>();
                NodeInput cursor = n;
                while (!done.contains(cursor.id())) {
                    if (!chain.add(cursor.id())) throw new IllegalArgumentException("目录循环引用");
                    if (cursor.parentId() == null) break;
                    cursor = node(cursor.parentId());
                    if (!cursor.isDir()) throw new IllegalArgumentException("父节点必须是目录");
                }
                done.addAll(chain);
                hash.add(n.id(), Objects.toString(n.parentId(), ""), n.name(),
                        Boolean.toString(n.isDir()), Long.toString(n.sizeBytes()),
                        Objects.toString(n.expectedDigestOrNull(), ""));
            }
            token = hash.finish();
        }

        public String catalogToken() { return token; }

        private NodeInput node(String id) {
            NodeInput n = id == null ? null : nodes.get(id);
            if (n == null) throw new IllegalArgumentException("节点不存在");
            return n;
        }

        public List<String> breadcrumbs(String id) {
            ArrayDeque<String> names = new ArrayDeque<>();
            NodeInput current = node(id);
            while (true) {
                names.addFirst(current.name());
                if (current.parentId() == null) break;
                current = node(current.parentId());
            }
            return List.copyOf(names);
        }

        public String fullPath(String id) { return "/" + String.join("/", breadcrumbs(id)); }

        /** Reject the entire batch on unknown IDs, directories or counts outside 1..1000. */
        public Selection select(Set<String> selectedIds, String accountProfileId) {
            if (selectedIds == null || selectedIds.isEmpty() || selectedIds.size() > MAX_SELECTION)
                throw new IllegalArgumentException("请选择 1 至 " + MAX_SELECTION + " 个文件");
            String prefix = entry.provider() + "|" + checkedId(accountProfileId) + "|" + root + "|";
            List<Item> items = new ArrayList<>();
            for (String id : selectedIds) {
                NodeInput n = node(id);
                if (n.isDir()) throw new IllegalArgumentException("请选择文件");
                items.add(new Item(id, fullPath(id), n.name(), n.sizeBytes(),
                        n.expectedDigestOrNull(), prefix + id));
            }
            items.sort(Comparator.comparing(Item::fullPath));
            return new Selection(items);
        }
    }

    /**
     * The owner supplies a monotonically increasing generation on login, reauth and logout.
     * For a password share, presence means the guard reports a valid private session, not
     * that the catalog requires an account login. No extraction code is accepted here.
     */
    public record SessionView(String accountProfileId, long authGeneration,
                              boolean authTokenPresent, Catalog catalog) {
        public SessionView {
            checkedId(accountProfileId);
            if (authGeneration < 0 || catalog == null) throw new IllegalArgumentException("无效会话");
        }
        public String catalogToken() { return catalog.catalogToken(); }
        private boolean authorized() {
            Capability entry = catalog.entry;
            return entry.downloadableNatively()
                    && (authTokenPresent || !(entry.requiresAuth() || entry.requiresCode()));
        }
        @Override public String toString() { return "Session(" + authGeneration + ")"; }
    }

    public static final class Ticket {
        private final String accountProfileId;
        private final long authGeneration;
        private final String catalogToken;
        private final Selection selection;
        private final Set<String> resourceKeys;
        private final String token;

        private Ticket(SessionView session, Selection selected) {
            accountProfileId = session.accountProfileId();
            authGeneration = session.authGeneration();
            catalogToken = session.catalogToken();
            selection = selected;
            resourceKeys = selected.items().stream().map(Item::resourceKey).collect(Collectors.collectingAndThen(Collectors.toSet(), java.util.Collections::unmodifiableSet));
            Fingerprint hash = new Fingerprint();
            hash.add(accountProfileId, Long.toString(authGeneration), catalogToken);
            for (Item item : selected.items()) hash.add(item.resourceKey());
            token = hash.finish();
        }

        public String accountProfileId() { return accountProfileId; }
        public long authGeneration() { return authGeneration; }
        public String catalogToken() { return catalogToken; }
        public Selection selection() { return selection; }
        public Set<String> resourceKeys() { return resourceKeys; }
        public String token() { return token; }
        @Override public String toString() { return "Ticket(" + resourceKeys.size() + ")"; }

        /** Returns a draft only. Renames require fresh review. Missing or changed content fails closed. */
        public Selection relocateWithNewSession(SessionView next) {
            if (!accountProfileId.equals(next.accountProfileId())) throw new IllegalArgumentException("账号已切换");
            if (!next.authorized() || next.authGeneration() < authGeneration)
                throw new IllegalArgumentException("授权不可用");
            Set<String> ids = new HashSet<>();
            for (Item old : selection.items()) {
                NodeInput current = next.catalog().node(old.fileId());
                if (old.sizeBytes() != current.sizeBytes()
                        || !Objects.equals(old.expectedDigestOrNull(), current.expectedDigestOrNull()))
                    throw new IllegalArgumentException("文件内容信息已变化");
                ids.add(old.fileId());
            }
            Selection draft = next.catalog().select(ids, accountProfileId);
            for (Item item : draft.items()) {
                if (!resourceKeys.contains(item.resourceKey())) throw new IllegalArgumentException("资源归属变化");
            }
            return draft;
        }
    }

    public static Ticket issueConfirmation(SessionView session, Set<String> selectedIds) {
        if (!session.authorized()) throw new IllegalArgumentException("入口不可下载或授权不可用");
        return new Ticket(session, session.catalog().select(selectedIds, session.accountProfileId()));
    }

    public record Evaluation(boolean allowed, String reason) {}

    /** Only the immutable ticket selection may be submitted. Any edited selection needs a new ticket. */
    public static Evaluation verifySubmission(SessionView now, Ticket ticket) {
        if (!ticket.accountProfileId().equals(now.accountProfileId())) return new Evaluation(false, "账号已切换");
        if (!now.authorized()) return new Evaluation(false, "授权不可用");
        if (ticket.authGeneration() != now.authGeneration()) return new Evaluation(false, "授权已变化，请重新确认");
        if (!ticket.catalogToken().equals(now.catalogToken())) return new Evaluation(false, "目录已变化，请重新确认");
        return new Evaluation(true, "允许提交");
    }

    private static String scope(SessionView session) {
        return session.accountProfileId() + "|" + session.authGeneration() + "|"
                + session.authTokenPresent() + "|" + session.catalogToken();
    }
    public static String cacheScopeKey(SessionView session) { return "cache|" + scope(session); }
    public static String requestScopeKey(SessionView session) { return "request|" + scope(session); }
    public static boolean isRequestCurrent(String key, SessionView now) {
        return now.authorized() && requestScopeKey(now).equals(key);
    }

    /** Length-prefixed UTF-8 fields avoid separator ambiguity in arbitrary titles. */
    private static final class Fingerprint {
        private final MessageDigest digest;
        Fingerprint() {
            try {
                digest = MessageDigest.getInstance("SHA-256");
            } catch (NoSuchAlgorithmException impossible) {
                throw new AssertionError(impossible);
            }
        }
        void add(String... fields) {
            for (String field : fields) {
                byte[] bytes = field.getBytes(StandardCharsets.UTF_8);
                for (int shift = 24; shift >= 0; shift -= 8) digest.update((byte) (bytes.length >>> shift));
                digest.update(bytes);
            }
        }
        String finish() {
            StringBuilder hex = new StringBuilder(64);
            for (byte b : digest.digest()) {
                hex.append(Character.forDigit((b & 255) >>> 4, 16)).append(Character.forDigit(b & 15, 16));
            }
            return hex.toString();
        }
    }
}
