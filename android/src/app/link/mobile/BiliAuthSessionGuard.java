package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Pure-JDK Bilibili login/auth boundary and quality-cache guard for S06-3.
 *
 * <p>The credential is kept in memory only and never returned by any getter,
 * toString(), exception text or log helper. All state transitions are
 * synchronized and bump a monotonic generation so late callbacks are rejected.
 * No KeyStore, clipboard, file or network API is touched.</p>
 */
public final class BiliAuthSessionGuard {
    public enum AuthState { ANONYMOUS, AUTHENTICATED, EXPIRED }

    public record QualityAccess(boolean allowed, String reason) {
        public QualityAccess {
            reason = reason == null ? "" : reason;
        }
    }

    public record CachedTrackSet(List<String> qualities, String sessionTag,
                                 boolean loginRequired) {
        public CachedTrackSet {
            List<String> copy = new ArrayList<>();
            if (qualities != null) {
                for (String quality : qualities) {
                    if (quality != null) copy.add(quality);
                }
            }
            qualities = Collections.unmodifiableList(copy);
            sessionTag = sessionTag == null ? "" : sessionTag;
        }

        public CachedTrackSet(List<String> qualities, String sessionTag) {
            this(qualities, sessionTag, false);
        }
    }

    private static final char[] HEX = "0123456789abcdef".toCharArray();
    private static final Pattern SENSITIVE_COOKIE_FIELD = Pattern.compile(
            "(?i)\\b(SESSDATA|bili_jct|DedeUserID)=([^;\\s\"'\\r\\n]*)");

    private AuthState state = AuthState.ANONYMOUS;
    private String sessionTag = "anon-g0";
    private long generation = 0L;
    private boolean premiumFlag = false;
    private String cookieSecretOrNull;
    private final LinkedHashMap<String, CachedTrackSet> cache = new LinkedHashMap<>();
    private String lastSafeLogMessage = "";

    public synchronized AuthState state() { return state; }

    public synchronized String sessionTag() { return sessionTag; }

    public synchronized long currentGeneration() { return generation; }

    public synchronized boolean premiumAllowed() {
        return state == AuthState.AUTHENTICATED && premiumFlag;
    }

    public synchronized boolean hasCredential() {
        return state == AuthState.AUTHENTICATED
                && cookieSecretOrNull != null && !cookieSecretOrNull.isEmpty();
    }

    /** Non-reversible log correlation fingerprint; never returns the credential itself. */
    public synchronized String credentialFingerprint() {
        if (!hasCredential()) return "";
        return "sha256:" + sha256Hex(cookieSecretOrNull).substring(0, 12);
    }

    /**
     * Validate entry/login state. Any null/blank cookie is rejected before any
     * state or generation change; old cache/session context is cleared.
     */
    public synchronized void login(String cookieOrNull, boolean premium) {
        if (cookieOrNull == null || cookieOrNull.trim().isEmpty())
            throw new IllegalArgumentException("登录凭证不能为空");
        String secret = cookieOrNull.trim();
        generation++;
        sessionTag = "auth-g" + generation;
        state = AuthState.AUTHENTICATED;
        premiumFlag = premium;
        cookieSecretOrNull = secret;
        cache.clear();
    }

    /**
     * API returned -101/401 auth rejection: expire session, drop credential,
     * bump generation, switch tag, and clear ALL cache (including public entries)
     * so old account context can never be mixed with a later session.
     */
    public synchronized void onAuthRejected() {
        state = AuthState.EXPIRED;
        premiumFlag = false;
        cookieSecretOrNull = null;
        generation++;
        sessionTag = "expired-g" + generation;
        cache.clear();
    }

    /** Explicit logout: anonymous state, no credential, clear all cached tracks. */
    public synchronized void logout() {
        state = AuthState.ANONYMOUS;
        premiumFlag = false;
        cookieSecretOrNull = null;
        generation++;
        sessionTag = "anon-g" + generation;
        cache.clear();
    }

    /** Clear all cached tracks and bump generation to invalidate late callbacks. */
    public synchronized void invalidateAllCache() {
        cache.clear();
        generation++;
    }

    public synchronized boolean isCurrent(long token, String expectedSessionTag) {
        return token == generation && expectedSessionTag != null
                && expectedSessionTag.equals(sessionTag);
    }

    public static QualityAccess checkQualityAllowed(String qualityId,
                                                    boolean requiresLogin,
                                                    boolean requiresVip,
                                                    AuthState state,
                                                    boolean premiumAllowed) {
        String id = requireText(qualityId, "qualityId");
        AuthState effectiveState = state == null ? AuthState.ANONYMOUS : state;
        if (!requiresLogin && !requiresVip) {
            return new QualityAccess(true, "公开免费档可下载");
        }
        if (requiresVip) {
            if (effectiveState == AuthState.EXPIRED) {
                return new QualityAccess(false,
                        "该画质需要大会员或授权后使用（当前登录已过期）");
            }
            if (effectiveState != AuthState.AUTHENTICATED) {
                return new QualityAccess(false,
                        "该画质需要大会员或授权后使用（请先登录并开通会员）");
            }
            if (!premiumAllowed) {
                return new QualityAccess(false, "会员高画质未解锁（会员权限不足）");
            }
            return new QualityAccess(true, "会员高画质已授权");
        }
        // requiresLogin only
        if (effectiveState == AuthState.EXPIRED) {
            return new QualityAccess(false,
                    "该画质需要登录后使用（当前登录已过期，请重新登录）");
        }
        if (effectiveState != AuthState.AUTHENTICATED) {
            return new QualityAccess(false, "该画质需要登录后使用");
        }
        return new QualityAccess(true, "登录档已授权（" + id + "）");
    }

    public synchronized QualityAccess checkQualityAllowed(String qualityId,
                                                          boolean requiresLogin,
                                                          boolean requiresVip) {
        return checkQualityAllowed(qualityId, requiresLogin, requiresVip,
                state, premiumAllowed());
    }

    public synchronized void putTrackCache(String key, List<String> qualities,
                                           boolean loginOnlyCache) {
        String cacheKey = requireText(key, "cache key");
        if (qualities == null) throw new IllegalArgumentException("qualities 不能为空");
        cache.put(cacheKey, new CachedTrackSet(qualities, sessionTag, loginOnlyCache));
    }

    /**
     * Read a cached track set only when the session tag matches the current
     * session, state is not EXPIRED, and login-only entries are never visible to
     * ANONYMOUS. Returns an immutable copy or null.
     */
    public synchronized CachedTrackSet getTrackCache(String key) {
        if (key == null || key.trim().isEmpty()) return null;
        if (state == AuthState.EXPIRED) return null;
        CachedTrackSet cached = cache.get(key.trim());
        if (cached == null) return null;
        if (!sessionTag.equals(cached.sessionTag())) return null;
        if (cached.loginRequired() && state != AuthState.AUTHENTICATED) return null;
        return new CachedTrackSet(cached.qualities(), cached.sessionTag(),
                cached.loginRequired());
    }

    /**
     * Accept an async track result only if generation and session tag still
     * match; late login-state results after logout/expiry are not cached.
     */
    public synchronized boolean applyTracksIfValid(long token, String expectedSessionTag,
                                                   String key, List<String> qualities,
                                                   boolean loginOnlyCache) {
        if (!isCurrent(token, expectedSessionTag)) return false;
        if (state == AuthState.EXPIRED) return false;
        if (loginOnlyCache && state != AuthState.AUTHENTICATED) return false;
        putTrackCache(key, qualities, loginOnlyCache);
        return true;
    }

    /**
     * Scrub cookie parameters (SESSDATA/bili_jct/DedeUserID) and any occurrence
     * of the current in-memory credential/values. Instance method because the
     * defensive replacement needs the current secret without exposing it.
     */
    public synchronized String redactForLog(String text) {
        String safe = text == null ? "" : text;
        Matcher matcher = SENSITIVE_COOKIE_FIELD.matcher(safe);
        StringBuffer out = new StringBuffer();
        while (matcher.find()) {
            matcher.appendReplacement(out,
                    Matcher.quoteReplacement(matcher.group(1) + "=<redacted>"));
        }
        matcher.appendTail(out);
        safe = out.toString();
        if (cookieSecretOrNull != null && !cookieSecretOrNull.isEmpty()) {
            LinkedHashSet<String> tokens = new LinkedHashSet<>();
            tokens.add(cookieSecretOrNull);
            Matcher secretMatcher = SENSITIVE_COOKIE_FIELD.matcher(cookieSecretOrNull);
            while (secretMatcher.find()) {
                String value = secretMatcher.group(2);
                if (value != null && !value.isEmpty()) tokens.add(value);
            }
            List<String> ordered = new ArrayList<>(tokens);
            ordered.sort(Comparator.comparingInt(String::length).reversed());
            for (String token : ordered) {
                if (!token.isEmpty()) safe = safe.replace(token, "<credential-redacted>");
            }
        }
        return safe;
    }

    /** Static pattern-only helper for callers that have no live guard instance. */
    public static String redactTextPatterns(String text) {
        String safe = text == null ? "" : text;
        Matcher matcher = SENSITIVE_COOKIE_FIELD.matcher(safe);
        StringBuffer out = new StringBuffer();
        while (matcher.find()) {
            matcher.appendReplacement(out,
                    Matcher.quoteReplacement(matcher.group(1) + "=<redacted>"));
        }
        matcher.appendTail(out);
        return out.toString();
    }

    public synchronized String logSafeException(String context, Throwable error) {
        String prefix = context == null ? "" : context;
        String failure = error == null ? "" : error.toString();
        String raw;
        if (prefix.isEmpty()) raw = failure;
        else if (failure.isEmpty()) raw = prefix;
        else raw = prefix + ": " + failure;
        lastSafeLogMessage = redactForLog(raw);
        return lastSafeLogMessage;
    }

    public synchronized String logSafeMessage(String rawMessage) {
        lastSafeLogMessage = redactForLog(rawMessage);
        return lastSafeLogMessage;
    }

    public synchronized String lastSafeLogMessage() {
        return lastSafeLogMessage;
    }

    @Override
    public synchronized String toString() {
        return "BiliAuthSessionGuard{state=" + state
                + ", sessionTag=" + sessionTag
                + ", generation=" + generation
                + ", premiumAllowed=" + premiumAllowed()
                + ", hasCredential=" + hasCredential()
                + ", credentialFingerprint=" + credentialFingerprint() + "}";
    }

    private static String sha256Hex(String text) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(text.getBytes(StandardCharsets.UTF_8));
            char[] out = new char[digest.length * 2];
            for (int i = 0; i < digest.length; i++) {
                int value = digest[i] & 255;
                out[i * 2] = HEX[value >>> 4];
                out[i * 2 + 1] = HEX[value & 15];
            }
            return new String(out);
        } catch (NoSuchAlgorithmException unavailable) {
            throw new AssertionError(unavailable);
        }
    }

    private static String requireText(String value, String label) {
        if (value == null || value.trim().isEmpty())
            throw new IllegalArgumentException(label + " 不能为空");
        return value.trim();
    }
}
