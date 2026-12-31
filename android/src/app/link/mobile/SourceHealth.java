package app.link.mobile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

/**
 * Pure-JVM source health state machine and recovery hint classifier (v0.4 H01/H05).
 * Mirrors link_downloader/source_health.py and validates against
 * tests/fixtures/contracts/source-health-v1.json. Never stores URLs, cookies,
 * tokens, headers, or raw exception strings.
 */
public final class SourceHealth {
    public static final String UNKNOWN = "unknown";
    public static final String HEALTHY = "healthy";
    public static final String DEGRADED = "degraded";
    public static final String RATE_LIMITED = "rate_limited";
    public static final String AUTH_REQUIRED = "auth_required";
    public static final String UNREACHABLE = "unreachable";
    public static final String SCHEMA_CHANGED = "schema_changed";
    public static final String DISABLED = "disabled";

    private static final Set<String> NEUTRAL_CODES = Set.of(
            "cancelled", "paused", "no_results", "empty_selection", "source_disabled"
    );

    private static final Map<String, String> ALIASES;
    private static final Map<String, Recovery> RECOVERY;

    static {
        Map<String, String> a = new LinkedHashMap<>();
        a.put("rate_limit", "http_429");
        a.put("rate_limited", "http_429");
        a.put("too_many_requests", "http_429");
        a.put("429", "http_429");
        a.put("forbidden", "http_403");
        a.put("403", "http_403");
        a.put("login", "login_required");
        a.put("auth", "login_required");
        a.put("auth_expired", "login_required");
        a.put("session_expired", "login_required");
        a.put("401", "login_required");
        a.put("timeout", "search_timeout");
        a.put("timed_out", "search_timeout");
        a.put("network", "network_failed");
        a.put("connection_error", "network_failed");
        a.put("dns_error", "network_failed");
        a.put("unavailable", "source_unavailable");
        a.put("server_error", "source_unavailable");
        a.put("parse_error", "schema_changed");
        a.put("layout_changed", "schema_changed");
        a.put("empty_catalog", "schema_changed");
        a.put("disabled", "source_disabled");
        a.put("quota_exceeded", "download_forbidden");
        a.put("vip_required", "download_forbidden");
        ALIASES = Collections.unmodifiableMap(a);

        Map<String, Recovery> r = new LinkedHashMap<>();
        r.put("http_429", new Recovery("http_429", RATE_LIMITED, "wait_cooldown", "来源触发限流，已进入冷却期，请等待倒计时结束后再重试。", true));
        r.put("http_403", new Recovery("http_403", AUTH_REQUIRED, "check_access", "来源拒绝访问（HTTP 403），请确认网络与访问权限，或稍后手动重试。", false));
        r.put("copy_restricted", new Recovery("copy_restricted", DEGRADED, "check_access", "拷贝漫画部分请求受限（210），可换源搜索同名作品。", false));
        r.put("login_required", new Recovery("login_required", AUTH_REQUIRED, "relogin", "登录状态已失效或需要登录，请重新登录后再试。", false));
        r.put("download_forbidden", new Recovery("download_forbidden", AUTH_REQUIRED, "check_permission", "当前账号无权下载或配额不足，请确认权限后手动处理。", false));
        r.put("search_timeout", new Recovery("search_timeout", UNREACHABLE, "retry_later", "请求超时，请检查网络连接或稍后重试。", true));
        r.put("network_failed", new Recovery("network_failed", UNREACHABLE, "check_network", "网络连接失败，请检查网络、代理设置后重试。", true));
        r.put("source_unavailable", new Recovery("source_unavailable", UNREACHABLE, "retry_later", "来源服务暂时不可用，已保留当前任务，可稍后重试。", true));
        r.put("schema_changed", new Recovery("schema_changed", SCHEMA_CHANGED, "refresh_or_report", "来源返回结构可能已变更，请刷新目录或反馈排查。", false));
        r.put("catalog_incomplete", new Recovery("catalog_incomplete", DEGRADED, "recheck_catalog", "目录不完整，禁止全选全书；请仅选择已核实的单话或稍后刷新。", true));
        r.put("catalog_unavailable", new Recovery("catalog_unavailable", UNREACHABLE, "retry_later", "暂时无法获取目录，请稍后重新刷新。", true));
        r.put("missing_pages", new Recovery("missing_pages", DEGRADED, "retry_chapter", "页面清单不完整，已拒绝成书以防缺页；请重试该章节。", true));
        r.put("chapter_identity_mismatch", new Recovery("chapter_identity_mismatch", SCHEMA_CHANGED, "reselect_chapter", "章节身份与目录不一致，已停止下载；请刷新目录后重新选择。", false));
        r.put("chapter_missing", new Recovery("chapter_missing", DEGRADED, "reselect_chapter", "未找到指定章节，可能已被移除或移动；请刷新目录。", false));
        r.put("page_invalid", new Recovery("page_invalid", DEGRADED, "retry_chapter", "返回内容不是有效图片，已拒绝保存；请重试或检查来源。", true));
        r.put("page_stale", new Recovery("page_stale", DEGRADED, "refresh_catalog", "图片地址已过期，请刷新目录后重试。", true));
        r.put("no_results", new Recovery("no_results", HEALTHY, "adjust_query", "未找到匹配结果，请尝试更换关键词。", false));
        r.put("source_disabled", new Recovery("source_disabled", DISABLED, "enable_source", "该来源已停用，可在来源设置中重新开启。", false));
        r.put("unsupported_source", new Recovery("unsupported_source", UNKNOWN, "check_url", "暂不支持该来源或链接格式。", false));
        r.put("cancelled", new Recovery("cancelled", UNKNOWN, "none", "操作已取消。", false));
        r.put("paused", new Recovery("paused", UNKNOWN, "resume", "已暂停，可随时恢复。", true));
        RECOVERY = Collections.unmodifiableMap(r);
    }

    private SourceHealth() {}

    public static final class Recovery {
        public final String code;
        public final String healthState;
        public final String action;
        public final String hint;
        public final boolean retryable;

        Recovery(String code, String healthState, String action, String hint, boolean retryable) {
            this.code = code;
            this.healthState = healthState;
            this.action = action;
            this.hint = hint;
            this.retryable = retryable;
        }
    }

    public static final class Snapshot {
        public final String sourceId;
        public final String state;
        public final boolean disabled;
        public final int okCount;
        public final int failCount;
        public final int consecutiveFailures;
        public final String lastErrorCode;
        public final double cooldownRemainingSec;
        public final String recoveryAction;
        public final String recoveryHint;

        Snapshot(String sourceId, String state, boolean disabled, int okCount, int failCount,
                 int consecutiveFailures, String lastErrorCode, double cooldownRemainingSec,
                 String recoveryAction, String recoveryHint) {
            this.sourceId = sourceId;
            this.state = state;
            this.disabled = disabled;
            this.okCount = okCount;
            this.failCount = failCount;
            this.consecutiveFailures = consecutiveFailures;
            this.lastErrorCode = lastErrorCode;
            this.cooldownRemainingSec = cooldownRemainingSec;
            this.recoveryAction = recoveryAction;
            this.recoveryHint = recoveryHint;
        }
    }

    public static String labelForState(String state) {
        if (HEALTHY.equals(state)) return "正常";
        if (DEGRADED.equals(state)) return "不稳定";
        if (RATE_LIMITED.equals(state)) return "限流冷却";
        if (AUTH_REQUIRED.equals(state)) return "需登录或授权";
        if (UNREACHABLE.equals(state)) return "暂时不可达";
        if (SCHEMA_CHANGED.equals(state)) return "解析待更新";
        if (DISABLED.equals(state)) return "已停用";
        return "未检测";
    }

    public static String normalizeErrorCode(String rawCode) {
        String raw = rawCode == null ? "" : rawCode.trim().toLowerCase(Locale.ROOT);
        if (RECOVERY.containsKey(raw)) return raw;
        String mapped = ALIASES.get(raw);
        if (mapped != null) return mapped;
        return raw.isEmpty() ? UNKNOWN : "source_unavailable";
    }

    public static Recovery recoveryForError(String rawCode) {
        String norm = normalizeErrorCode(rawCode);
        Recovery entry = RECOVERY.get(norm);
        if (entry != null) return entry;
        return new Recovery(norm, DEGRADED, "retry_later", "来源出现异常，请稍后重试。", true);
    }

    private static double computeCooldown(String code, int consecutiveFailures, Double retryAfter) {
        if (NEUTRAL_CODES.contains(code) || "source_disabled".equals(code) || "copy_restricted".equals(code)
                || "unsupported_source".equals(code) || "login_required".equals(code)
                || "download_forbidden".equals(code) || "schema_changed".equals(code)
                || "chapter_identity_mismatch".equals(code)) {
            return 0.0;
        }
        if ("http_429".equals(code)) {
            if (retryAfter != null && Double.isFinite(retryAfter) && retryAfter > 0.0) {
                return Math.max(1.0, Math.min(300.0, retryAfter));
            }
            return Math.min(300.0, 10.0 * Math.pow(2.0, Math.max(0, consecutiveFailures - 1)));
        }
        if ("http_403".equals(code)) {
            return Math.min(300.0, 30.0 * Math.pow(2.0, Math.max(0, consecutiveFailures - 1)));
        }
        if (consecutiveFailures >= 2) {
            return Math.min(180.0, 2.0 * Math.pow(2.0, Math.min(consecutiveFailures - 2, 6)));
        }
        return 0.0;
    }

    public interface Clock {
        double nowSeconds();
    }

    public static final class Tracker {
        private static final class Record {
            final String sourceId;
            boolean disabled = false;
            String state = UNKNOWN;
            int okCount = 0;
            int failCount = 0;
            int consecutiveFailures = 0;
            String lastErrorCode = "";
            double cooldownUntil = 0.0;

            Record(String sourceId) { this.sourceId = sourceId; }
        }

        private final Clock clock;
        private final Map<String, Record> records = new TreeMap<>();

        public Tracker() {
            this(() -> System.nanoTime() / 1_000_000_000.0);
        }

        public Tracker(Clock clock) {
            this.clock = clock;
        }

        private static String sanitizeSourceId(String sourceId) {
            String sid = sourceId == null ? "" : sourceId.trim().toLowerCase(Locale.ROOT);
            if (sid.isEmpty() || sid.length() > 40) return UNKNOWN;
            for (int i = 0; i < sid.length(); i++) {
                char c = sid.charAt(i);
                boolean ok = (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-';
                if (!ok) return UNKNOWN;
            }
            return sid;
        }

        private Record ensure(String sourceId) {
            String sid = sanitizeSourceId(sourceId);
            return records.computeIfAbsent(sid, Record::new);
        }

        public synchronized void setDisabled(String sourceId, boolean disabled) {
            Record rec = ensure(sourceId);
            rec.disabled = disabled;
            // Preserve underlying rec.state so re-enabling keeps prior fault/cooldown.
        }

        public synchronized Snapshot recordSuccess(String sourceId) {
            Record rec = ensure(sourceId);
            rec.okCount += 1;
            rec.consecutiveFailures = 0;
            rec.lastErrorCode = "";
            rec.cooldownUntil = 0.0;
            rec.state = HEALTHY;
            return toSnapshot(rec);
        }

        public synchronized Snapshot recordFailure(String sourceId, String code, Double retryAfter) {
            String norm = normalizeErrorCode(code);
            Recovery info = recoveryForError(norm);
            Record rec = ensure(sourceId);
            if (NEUTRAL_CODES.contains(norm)) return toSnapshot(rec);
            rec.failCount += 1;
            rec.consecutiveFailures += 1;
            rec.lastErrorCode = norm;
            double cd = computeCooldown(norm, rec.consecutiveFailures, retryAfter);
            if (cd > 0.0) {
                rec.cooldownUntil = Math.max(rec.cooldownUntil, clock.nowSeconds() + cd);
            }
            rec.state = info.healthState;
            return toSnapshot(rec);
        }

        public synchronized double cooldownRemaining(String sourceId) {
            Record rec = records.get(sanitizeSourceId(sourceId));
            if (rec == null) return 0.0;
            return Math.max(0.0, rec.cooldownUntil - clock.nowSeconds());
        }

        public synchronized void resetCooldown(String sourceId) {
            Record rec = records.get(sanitizeSourceId(sourceId));
            if (rec != null) rec.cooldownUntil = 0.0;
        }

        public synchronized Snapshot snapshot(String sourceId) {
            String sid = sanitizeSourceId(sourceId);
            Record rec = records.get(sid);
            if (rec == null) {
                return new Snapshot(sid, UNKNOWN, false, 0, 0, 0, "", 0.0, "none", "");
            }
            return toSnapshot(rec);
        }

        public synchronized List<Snapshot> exportSummary() {
            List<Snapshot> out = new ArrayList<>(records.size());
            for (Record rec : records.values()) out.add(toSnapshot(rec));
            return out;
        }

        private Snapshot toSnapshot(Record rec) {
            double rem = Math.max(0.0, rec.cooldownUntil - clock.nowSeconds());
            String state;
            if (rec.disabled) {
                state = DISABLED;
            } else {
                state = rec.state;
                if (RATE_LIMITED.equals(state) && rem <= 0.0) {
                    state = DEGRADED;
                }
            }
            Recovery r = rec.lastErrorCode.isEmpty() ? null : recoveryForError(rec.lastErrorCode);
            return new Snapshot(
                    rec.sourceId,
                    state,
                    rec.disabled,
                    rec.okCount,
                    rec.failCount,
                    rec.consecutiveFailures,
                    rec.lastErrorCode,
                    Math.round(rem * 100.0) / 100.0,
                    r != null ? r.action : "none",
                    r != null ? r.hint : (HEALTHY.equals(state) ? "运行正常" : "")
            );
        }
    }
}
