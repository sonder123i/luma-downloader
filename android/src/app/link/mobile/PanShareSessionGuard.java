package app.link.mobile;

import java.net.URI;
import java.net.URLDecoder;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Pure-JDK in-memory net-disk share session guard: provider/share-id scoped
 * extraction codes, generation-bound request/confirmation tickets, failure
 * classification and log redaction. No network, Android or persistence APIs are
 * used; extraction codes are intentionally never included in toString/errors/logs.
 */
public final class PanShareSessionGuard {
    private static final Set<String> BAIDU_HOSTS = new HashSet<>(Arrays.asList(
            "pan.baidu.com"));
    private static final Set<String> QUARK_HOSTS = new HashSet<>(Arrays.asList(
            "pan.quark.cn"));
    private static final Set<String> PAN123_HOSTS = new HashSet<>(Arrays.asList(
            "www.123pan.com", "123pan.com", "123pan.cn", "www.123pan.cn", "vip.123pan.cn"));
    private static final Pattern PWD_VALUE = Pattern.compile("(?i)(pwd=)[^&#\\s]*");

    public enum Provider { BAIDU, QUARK, PAN123, UNKNOWN }

    public enum CodeSource { NONE, URL_QUERY, MANUAL }

    public enum FailureKind {
        LINK_INVALID,
        CODE_WRONG,
        LOGIN_REQUIRED,
        RATE_LIMITED,
        NETWORK_RETRY,
        UNKNOWN
    }

    /** Immutable share-link recognition result; cleanShareUrl never carries pwd= or the code. */
    public static final class ShareTarget {
        public final Provider provider;
        public final String shareId;
        public final String urlPasswordOrNull;
        public final String cleanShareUrl;
        public final String parseErrorOrNull;

        ShareTarget(Provider provider, String shareId, String urlPasswordOrNull,
                    String cleanShareUrl, String parseErrorOrNull) {
            this.provider = provider;
            this.shareId = shareId;
            this.urlPasswordOrNull = urlPasswordOrNull;
            this.cleanShareUrl = cleanShareUrl;
            this.parseErrorOrNull = parseErrorOrNull;
        }

        public Provider provider() { return provider; }
        public String shareId() { return shareId; }
        public String urlPasswordOrNull() { return urlPasswordOrNull; }
        public String cleanShareUrl() { return cleanShareUrl; }
        public String parseErrorOrNull() { return parseErrorOrNull; }

        public boolean valid() {
            return parseErrorOrNull == null && provider != Provider.UNKNOWN
                    && shareId != null && !shareId.isEmpty();
        }

        @Override public String toString() {
            return "ShareTarget{provider=" + provider + ", shareId=" + shareId
                    + ", hasUrlPassword=" + (urlPasswordOrNull != null)
                    + ", parseError=" + parseErrorOrNull + "}";
        }
    }

    /**
     * Internal request credential context. toString never includes the extraction code;
     * same-package callers may read requestCode() to perform the provider request.
     */
    public static final class RequestTicket {
        public final boolean accepted;
        public final String error;
        public final long generation;
        public final String providerShareKey;
        public final String confirmToken;
        public final boolean hasCode;
        private final String requestCode;

        RequestTicket(boolean accepted, String error, long generation, String providerShareKey,
                      String confirmToken, boolean hasCode, String requestCode) {
            this.accepted = accepted;
            this.error = error;
            this.generation = generation;
            this.providerShareKey = providerShareKey;
            this.confirmToken = confirmToken;
            this.hasCode = hasCode;
            this.requestCode = requestCode;
        }

        public boolean accepted() { return accepted; }
        public String error() { return error; }
        public long generation() { return generation; }
        public String providerShareKey() { return providerShareKey; }
        public String confirmToken() { return confirmToken; }
        public boolean hasCode() { return hasCode; }

        String requestCode() {
            return requestCode;
        }

        @Override public String toString() {
            return "RequestTicket{accepted=" + accepted + ", error=" + error
                    + ", generation=" + generation + ", providerShareKey=" + providerShareKey
                    + ", hasCode=" + hasCode + "}";
        }
    }

    private Provider currentProvider = Provider.UNKNOWN;
    private String currentShareId;
    private ShareTarget currentTarget;
    private long generation;
    private String currentCode;
    private CodeSource codeSource = CodeSource.NONE;
    private String lastErrorMessage;
    private long tokenSequence;
    private String confirmToken;
    private long confirmTokenGeneration = -1L;
    private String confirmTokenScopeKey;
    private boolean directoryCacheMarked;
    private long directoryCacheGeneration = -1L;

    public PanShareSessionGuard() {}

    public static Provider providerForHost(String host) {
        if (host == null) return Provider.UNKNOWN;
        String lower = host.trim().toLowerCase(Locale.ROOT);
        if (BAIDU_HOSTS.contains(lower)) return Provider.BAIDU;
        if (QUARK_HOSTS.contains(lower)) return Provider.QUARK;
        if (PAN123_HOSTS.contains(lower)) return Provider.PAN123;
        return Provider.UNKNOWN;
    }

    /** Parses a net-disk share URL; query pwd= is extracted then stripped from cleanShareUrl. */
    public static ShareTarget identifyShare(String url) {
        if (url == null) return invalidTarget("链接为空");
        String input = url.trim();
        if (input.isEmpty()) return invalidTarget("链接为空");
        URI uri;
        try {
            uri = URI.create(input);
        } catch (IllegalArgumentException bad) {
            return invalidTarget("链接格式无效");
        }
        String scheme = uri.getScheme();
        if (scheme == null || (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme))) {
            return invalidTarget("仅支持 http/https 网盘分享链接");
        }
        if (uri.getRawUserInfo() != null) return invalidTarget("链接不能包含用户信息");
        String host = uri.getHost();
        if (host == null || host.trim().isEmpty()) return invalidTarget("链接缺少有效主机名");
        host = host.toLowerCase(Locale.ROOT);
        Provider provider = providerForHost(host);
        if (provider == Provider.UNKNOWN) return invalidTarget("不是受支持的网盘分享域名");
        int port = uri.getPort();
        if (port == 0 || port > 65535 || port < -1) return invalidTarget("端口不合法");
        if (port != -1 && port != 443 && !(port == 80 && "http".equalsIgnoreCase(scheme))) {
            return invalidTarget("端口不合法");
        }
        String rawPath = uri.getRawPath();
        if (rawPath == null || rawPath.isEmpty()) return invalidTarget("无法识别分享 ID");
        String rawQuery = uri.getRawQuery();
        String queryPassword = null;
        String surl = null;
        List<String> keptQuery = new ArrayList<>();
        if (rawQuery != null && !rawQuery.isEmpty()) {
            for (String part : rawQuery.split("&", -1)) {
                if (part.isEmpty()) continue;
                int eq = part.indexOf('=');
                String rawKey = eq < 0 ? part : part.substring(0, eq);
                String rawValue = eq < 0 ? "" : part.substring(eq + 1);
                String key = decode(rawKey);
                String value = decode(rawValue);
                if (key != null && key.equalsIgnoreCase("pwd")) {
                    if (queryPassword == null && value != null) {
                        String normalized = normalizeCode(value);
                        if (normalized != null) queryPassword = normalized;
                    }
                    continue;
                }
                if (key != null && key.equalsIgnoreCase("surl") && surl == null
                        && value != null && !value.trim().isEmpty()) {
                    surl = value.trim();
                }
                keptQuery.add(part);
            }
        }
        String shareId = extractShareId(provider, rawPath, surl);
        if (shareId == null) return invalidTarget("无法识别分享 ID");
        String cleanScheme = scheme.toLowerCase(Locale.ROOT);
        StringBuilder clean = new StringBuilder(cleanScheme).append("://").append(host);
        if (port != -1) clean.append(':').append(port);
        clean.append(rawPath);
        if (!keptQuery.isEmpty()) clean.append('?').append(String.join("&", keptQuery));
        return new ShareTarget(provider, shareId, queryPassword, clean.toString(), null);
    }

    private static ShareTarget invalidTarget(String reason) {
        return new ShareTarget(Provider.UNKNOWN, null, null, null, reason);
    }

    private static String extractShareId(Provider provider, String rawPath, String surl) {
        List<String> segments = new ArrayList<>();
        for (String part : rawPath.split("/", -1)) {
            if (!part.isEmpty()) segments.add(part);
        }
        for (int i = 0; i + 1 < segments.size(); i++) {
            if ("s".equalsIgnoreCase(segments.get(i))) {
                String id = segments.get(i + 1);
                if (provider == Provider.PAN123 && id.toLowerCase(Locale.ROOT).endsWith(".html")) {
                    id = id.substring(0, id.length() - 5);
                }
                if (id.isEmpty() || ".".equals(id) || "..".equals(id)) return null;
                return id;
            }
        }
        if (provider == Provider.BAIDU && surl != null && !surl.trim().isEmpty()) {
            return surl.trim();
        }
        return null;
    }

    /** Opens a share URL; switching share/account clears any previous extraction code. */
    public synchronized boolean openShare(String url) {
        return openShare(identifyShare(url));
    }

    public synchronized boolean setTarget(ShareTarget target) {
        return openShare(target);
    }

    public synchronized boolean openShare(ShareTarget target) {
        generation++;
        directoryCacheMarked = false;
        directoryCacheGeneration = -1L;
        String oldScope = codeScopeKey();
        boolean valid = target != null && target.valid();
        if (!valid) {
            currentProvider = Provider.UNKNOWN;
            currentShareId = null;
            currentTarget = null;
            currentCode = null;
            codeSource = CodeSource.NONE;
            clearConfirmToken();
            lastErrorMessage = target == null || target.parseErrorOrNull == null
                    ? "无效的分享目标" : target.parseErrorOrNull;
            return false;
        }
        String newScope = target.provider.name() + ":" + target.shareId;
        boolean sameTarget = oldScope != null && oldScope.equals(newScope);
        if (!sameTarget) {
            currentCode = null;
            codeSource = CodeSource.NONE;
            clearConfirmToken();
        }
        currentTarget = target;
        currentProvider = target.provider;
        currentShareId = target.shareId;
        if (target.urlPasswordOrNull != null
                && (currentCode == null || codeSource != CodeSource.MANUAL)) {
            currentCode = target.urlPasswordOrNull;
            codeSource = CodeSource.URL_QUERY;
        }
        if (currentCode != null) issueConfirmToken();
        else clearConfirmToken();
        lastErrorMessage = null;
        return true;
    }

    public synchronized boolean submitCode(String code) {
        if (currentTarget == null || currentProvider == Provider.UNKNOWN || currentShareId == null) {
            lastErrorMessage = "请先打开网盘分享链接";
            return false;
        }
        String normalized = normalizeCode(code);
        if (normalized == null) {
            lastErrorMessage = "提取码格式无效（需 4–8 位字母数字）";
            return false;
        }
        currentCode = normalized;
        codeSource = CodeSource.MANUAL;
        lastErrorMessage = null;
        issueConfirmToken();
        return true;
    }

    /**
     * Validates a pre-request credential for a page/task. Stale generation or
     * mismatched provider:shareId is rejected without exposing any code.
     */
    public synchronized RequestTicket consumeRequest(int expectedGeneration,
                                                     String expectedProviderShareKey) {
        String scope = codeScopeKey();
        if (currentTarget == null || scope == null) {
            return rejectedTicket("当前没有有效的网盘分享目标");
        }
        if (expectedGeneration != generation) {
            return rejectedTicket("分享会话代次已变化，请刷新后重试");
        }
        String expected = expectedProviderShareKey == null
                ? null : expectedProviderShareKey.trim();
        if (expected == null || !expected.equals(scope)) {
            return rejectedTicket("分享目标不匹配，请重新打开当前分享链接");
        }
        return new RequestTicket(true, null, generation, scope, confirmToken,
                currentCode != null, currentCode);
    }

    /** Switches account, bumps generation, clears code/tokens/directory cache markers. */
    public synchronized void switchAccount(String newAccountSessionId) {
        // The raw account/session identifier is deliberately not stored or logged.
        generation++;
        currentCode = null;
        codeSource = CodeSource.NONE;
        clearConfirmToken();
        directoryCacheMarked = false;
        directoryCacheGeneration = -1L;
        lastErrorMessage = null;
    }

    public synchronized void markDirectoryCache() {
        directoryCacheMarked = currentTarget != null;
        directoryCacheGeneration = generation;
    }

    public synchronized boolean hasDirectoryCache() {
        return directoryCacheMarked && directoryCacheGeneration == generation
                && currentTarget != null;
    }

    public synchronized long generation() {
        return generation;
    }

    public synchronized Provider provider() {
        return currentProvider;
    }

    public synchronized String shareId() {
        return currentShareId;
    }

    public synchronized ShareTarget currentTarget() {
        return currentTarget;
    }

    public synchronized String codeScopeKey() {
        if (currentProvider == Provider.UNKNOWN || currentShareId == null) return null;
        return currentProvider.name() + ":" + currentShareId;
    }

    public synchronized String currentCode() {
        return currentCode;
    }

    public synchronized boolean hasCode() {
        return currentCode != null;
    }

    public synchronized CodeSource codeSource() {
        return codeSource;
    }

    public synchronized String codeConfirmToken() {
        return confirmToken;
    }

    public synchronized boolean isConfirmTokenValid(String token) {
        if (token == null || currentCode == null || confirmToken == null) return false;
        String scope = codeScopeKey();
        return token.equals(confirmToken) && confirmTokenGeneration == generation
                && scope != null && scope.equals(confirmTokenScopeKey);
    }

    public synchronized String lastErrorMessage() {
        return lastErrorMessage;
    }

    /** Redacts the current code and any pwd= query parameter values from log text. */
    public synchronized String redactForLog(String text) {
        if (text == null) return null;
        String redacted = text;
        if (currentCode != null && !currentCode.isEmpty()) {
            redacted = redacted.replace(currentCode, "<code-redacted>");
        }
        Matcher matcher = PWD_VALUE.matcher(redacted);
        return matcher.replaceAll("$1<redacted>");
    }

    /** Locally classifies failure without retaining or echoing raw provider error text. */
    public static FailureKind classifyFailure(Provider provider, Integer httpStatus,
                                              boolean authFailed, boolean shareGone,
                                              String errnoTagOrNull) {
        // Priority: auth -> link gone -> explicit code error -> rate limit -> unknown -> network.
        int status = httpStatus == null ? 0 : httpStatus;
        String tag = errnoTagOrNull == null ? null : errnoTagOrNull.trim();
        if (tag != null && tag.isEmpty()) tag = null;
        if (authFailed || status == 401) return FailureKind.LOGIN_REQUIRED;
        if (shareGone || status == 404) return FailureKind.LINK_INVALID;
        if (tag != null && "PWD_ERROR".equalsIgnoreCase(tag)) return FailureKind.CODE_WRONG;
        if (status == 429 || status == 503) return FailureKind.RATE_LIMITED;
        if ((provider == null || provider == Provider.UNKNOWN)
                && status == 0 && !authFailed && !shareGone && tag == null) {
            return FailureKind.UNKNOWN;
        }
        return FailureKind.NETWORK_RETRY;
    }

    public static String recoveryAdvice(FailureKind kind) {
        if (kind == null) kind = FailureKind.UNKNOWN;
        switch (kind) {
            case LINK_INVALID:
                return "分享链接已失效或已取消，请重新获取分享链接（重新输入提取码无法恢复）";
            case CODE_WRONG:
                return "提取码错误，请核对后重新输入（链接保留，可重试）";
            case LOGIN_REQUIRED:
                return "需要重新登录网盘账号，已有提取码不会写入日志";
            case RATE_LIMITED:
                return "网盘请求过于频繁，请稍后再试";
            case NETWORK_RETRY:
                return "网络暂时异常，请稍后重试";
            case UNKNOWN:
            default:
                return "暂时无法判断失败原因，请检查分享链接或稍后重试";
        }
    }

    @Override public synchronized String toString() {
        return "PanShareSessionGuard{provider=" + currentProvider
                + ", shareId=" + currentShareId
                + ", generation=" + generation
                + ", hasCode=" + (currentCode != null)
                + ", codeSource=" + codeSource + "}";
    }

    private RequestTicket rejectedTicket(String error) {
        return new RequestTicket(false, error, generation, null, null, false, null);
    }

    private void issueConfirmToken() {
        if (currentCode == null || currentTarget == null) {
            clearConfirmToken();
            return;
        }
        tokenSequence++;
        confirmToken = "ct-" + generation + "-" + tokenSequence;
        confirmTokenGeneration = generation;
        confirmTokenScopeKey = codeScopeKey();
    }

    private void clearConfirmToken() {
        confirmToken = null;
        confirmTokenGeneration = -1L;
        confirmTokenScopeKey = null;
    }

    private static String normalizeCode(String raw) {
        if (raw == null) return null;
        String text = raw.trim();
        if (text.length() < 4 || text.length() > 8) return null;
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            boolean ok = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z')
                    || (c >= 'A' && c <= 'Z');
            if (!ok) return null;
        }
        return text;
    }

    private static String decode(String value) {
        try {
            return URLDecoder.decode(value, "UTF-8");
        } catch (Exception invalid) {
            return null;
        }
    }
}
