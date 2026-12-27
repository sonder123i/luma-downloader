package app.link.mobile;

import java.util.ArrayList;
import java.util.List;

/** Offline JVM checks for Bilibili auth boundary, cache isolation and redaction. */
final class S06AuthGuardChecks {
    private static int checks = 0;
    private static final String COOKIE = "SESS" + "DATA=FAKE_TEST_SECRET_12345";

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

    public static void main(String[] args) {
        // 1. Anonymous tier rules: public free only; login/VIP reasons clear.
        BiliAuthSessionGuard guard = new BiliAuthSessionGuard();
        check(guard.state() == BiliAuthSessionGuard.AuthState.ANONYMOUS
                && guard.sessionTag().equals("anon-g0")
                && guard.currentGeneration() == 0L
                && !guard.premiumAllowed() && !guard.hasCredential()
                && guard.credentialFingerprint().isEmpty(),
                "初始匿名态字段");
        BiliAuthSessionGuard.QualityAccess publicAnon =
                guard.checkQualityAllowed("32", false, false);
        check(publicAnon.allowed(), "匿名公开 480P 可下");
        BiliAuthSessionGuard.QualityAccess loginAnon =
                guard.checkQualityAllowed("80", true, false);
        check(!loginAnon.allowed() && loginAnon.reason().contains("该画质需要登录后使用"),
                "匿名登录专属 1080P 拒绝并说明需要登录");
        BiliAuthSessionGuard.QualityAccess vipAnon =
                guard.checkQualityAllowed("112", true, true);
        check(!vipAnon.allowed() && vipAnon.reason().contains("大会员")
                && vipAnon.reason().contains("登录"),
                "匿名会员档拒绝并说明大会员/登录");
        check(BiliAuthSessionGuard.checkQualityAllowed("80", true, false,
                BiliAuthSessionGuard.AuthState.AUTHENTICATED, false).allowed(),
                "静态判定：已认证非会员可下登录档");
        check(!BiliAuthSessionGuard.checkQualityAllowed("112", true, true,
                BiliAuthSessionGuard.AuthState.AUTHENTICATED, false).allowed(),
                "静态判定：已认证非会员不可下会员档");

        // 2. Authenticated non-premium: public + login allowed; VIP locked.
        long genBefore = guard.currentGeneration();
        guard.login(COOKIE, false);
        check(guard.state() == BiliAuthSessionGuard.AuthState.AUTHENTICATED
                && guard.currentGeneration() == genBefore + 1
                && guard.sessionTag().equals("auth-g" + guard.currentGeneration())
                && !guard.premiumAllowed() && guard.hasCredential(),
                "登录后进入 AUTHENTICATED 并递增代次/生成安全标签");
        check(guard.credentialFingerprint().matches("sha256:[0-9a-f]{12}")
                && !guard.credentialFingerprint().contains("FAKE_TEST_SECRET"),
                "凭据仅以不可逆指纹供日志关联");
        check(guard.checkQualityAllowed("32", false, false).allowed()
                && guard.checkQualityAllowed("80", true, false).allowed(),
                "登录非会员：公开档+登录档可下");
        BiliAuthSessionGuard.QualityAccess vipLocked =
                guard.checkQualityAllowed("112", true, true);
        check(!vipLocked.allowed()
                && "会员高画质未解锁（会员权限不足）".equals(vipLocked.reason()),
                "登录非会员：会员档拒绝原因准确");

        // 3. Login premium: VIP allowed.
        guard.login(COOKIE, true);
        check(guard.state() == BiliAuthSessionGuard.AuthState.AUTHENTICATED
                && guard.premiumAllowed() && guard.hasCredential(),
                "登录会员态 premiumAllowed=true");
        check(guard.checkQualityAllowed("32", false, false).allowed()
                && guard.checkQualityAllowed("80", true, false).allowed()
                && guard.checkQualityAllowed("112", true, true).allowed(),
                "登录会员：公开/登录/会员档全部可下");

        // 4. Login-state cache write/read and immutable copies.
        List<String> source = new ArrayList<>(List.of("32", "64"));
        guard.putTrackCache("public-key", source, false);
        source.add("999");
        BiliAuthSessionGuard.CachedTrackSet publicCache = guard.getTrackCache("public-key");
        check(publicCache != null && publicCache.qualities().equals(List.of("32", "64"))
                && !publicCache.loginRequired()
                && publicCache.sessionTag().equals(guard.sessionTag()),
                "登录态写入公开缓存并返回不可变副本");
        boolean immutable = false;
        try {
            publicCache.qualities().add("bad");
        } catch (UnsupportedOperationException expected) {
            immutable = true;
        }
        check(immutable, "缓存质量列表不可修改");
        guard.putTrackCache("login-key", List.of("80", "112"), true);
        BiliAuthSessionGuard.CachedTrackSet loginCache = guard.getTrackCache("login-key");
        check(loginCache != null && loginCache.loginRequired()
                && loginCache.qualities().equals(List.of("80", "112"))
                && loginCache.sessionTag().equals(guard.sessionTag()),
                "登录态写入并读取登录专属缓存");
        String tagA = guard.sessionTag();
        long tokenA = guard.currentGeneration();
        check(guard.applyTracksIfValid(tokenA, tagA, "async-current", List.of("80"), true),
                "当前代次异步结果可写入缓存");
        check(guard.getTrackCache("async-current") != null, "当前代次缓存可读");

        // 5. Logout clears caches/credential and invalidates generation/tag.
        guard.logout();
        check(guard.state() == BiliAuthSessionGuard.AuthState.ANONYMOUS
                && guard.currentGeneration() == tokenA + 1
                && guard.sessionTag().equals("anon-g" + guard.currentGeneration())
                && !guard.premiumAllowed() && !guard.hasCredential()
                && guard.credentialFingerprint().isEmpty(),
                "注销后匿名态、凭证清空、代次递增");
        check(guard.getTrackCache("public-key") == null
                && guard.getTrackCache("login-key") == null
                && guard.getTrackCache("async-current") == null,
                "注销后所有缓存读取返回 null");
        check(!guard.isCurrent(tokenA, tagA), "注销后旧 token/sessionTag 失效");
        check(guard.checkQualityAllowed("32", false, false).allowed()
                && !guard.checkQualityAllowed("80", true, false).allowed()
                && !guard.checkQualityAllowed("112", true, true).allowed(),
                "注销后回到匿名档位边界");

        // 6. Expired (auth rejected) clears caches/credential and explains expiry.
        guard.login(COOKIE, true);
        guard.putTrackCache("pub", List.of("32"), false);
        guard.putTrackCache("login", List.of("80", "112"), true);
        String expiredOldTag = guard.sessionTag();
        long expiredOldToken = guard.currentGeneration();
        guard.onAuthRejected();
        check(guard.state() == BiliAuthSessionGuard.AuthState.EXPIRED
                && !guard.premiumAllowed() && !guard.hasCredential()
                && guard.credentialFingerprint().isEmpty()
                && guard.currentGeneration() == expiredOldToken + 1
                && guard.sessionTag().equals("expired-g" + guard.currentGeneration()),
                "onAuthRejected 进入 EXPIRED 并清空凭证/递增代次");
        check(!guard.isCurrent(expiredOldToken, expiredOldTag),
                "过期后旧代次回调失效");
        check(guard.getTrackCache("pub") == null && guard.getTrackCache("login") == null,
                "过期状态缓存一律返回 null");
        check(guard.checkQualityAllowed("32", false, false).allowed(),
                "过期态公开免费档仍可下");
        BiliAuthSessionGuard.QualityAccess expiredLogin =
                guard.checkQualityAllowed("80", true, false);
        check(!expiredLogin.allowed()
                && expiredLogin.reason().contains("该画质需要登录后使用")
                && expiredLogin.reason().contains("过期")
                && expiredLogin.reason().contains("重新登录"),
                "过期态登录档拒绝并说明过期/重新登录");
        BiliAuthSessionGuard.QualityAccess expiredVip =
                guard.checkQualityAllowed("112", true, true);
        check(!expiredVip.allowed()
                && expiredVip.reason().contains("该画质需要大会员或授权后使用")
                && expiredVip.reason().contains("过期"),
                "过期态会员档拒绝并说明过期");

        // 7. Anonymous cannot read loginRequired cache even with matching tag.
        BiliAuthSessionGuard anonymousCache = new BiliAuthSessionGuard();
        anonymousCache.putTrackCache("login-only", List.of("80"), true);
        check(anonymousCache.getTrackCache("login-only") == null,
                "匿名态不能读取 loginRequired=true 缓存");
        anonymousCache.putTrackCache("public-only", List.of("32"), false);
        BiliAuthSessionGuard.CachedTrackSet anonPublic =
                anonymousCache.getTrackCache("public-only");
        check(anonPublic != null && !anonPublic.loginRequired()
                && anonPublic.qualities().equals(List.of("32")),
                "匿名态可读同会话公开缓存");

        // 8. Account A cache cannot bleed into account B (tag isolation).
        BiliAuthSessionGuard iso = new BiliAuthSessionGuard();
        iso.login("SESS" + "DATA=FAKE_TEST_SECRET_A", false);
        String isoTagA = iso.sessionTag();
        long isoGenA = iso.currentGeneration();
        iso.putTrackCache("same-key", List.of("80"), true);
        iso.putTrackCache("pub-key", List.of("32"), false);
        check(iso.getTrackCache("same-key") != null
                && iso.getTrackCache("pub-key") != null, "账号 A 登录态缓存可读");
        iso.logout();
        check(iso.getTrackCache("same-key") == null
                && iso.getTrackCache("pub-key") == null, "退出后清空账号 A 缓存");
        iso.login("SESS" + "DATA=FAKE_TEST_SECRET_B", true);
        String isoTagB = iso.sessionTag();
        check(!isoTagA.equals(isoTagB) && iso.currentGeneration() > isoGenA,
                "换账号 B 生成不同 sessionTag/新代次");
        check(iso.getTrackCache("same-key") == null
                && iso.getTrackCache("pub-key") == null,
                "账号 B 同 key 读不到账号 A 的缓存");
        check(!iso.isCurrent(isoGenA, isoTagA), "账号 A 旧代次标签对账号 B 失效");
        iso.putTrackCache("same-key", List.of("32", "80", "112"), true);
        check(iso.getTrackCache("same-key") != null
                && iso.getTrackCache("same-key").qualities().size() == 3,
                "账号 B 可在新代次写入并读取自己的缓存");

        // 9. Late login-state callback after logout/expiry is rejected.
        BiliAuthSessionGuard late = new BiliAuthSessionGuard();
        late.login(COOKIE, true);
        long lateToken = late.currentGeneration();
        String lateTag = late.sessionTag();
        late.logout();
        check(!late.applyTracksIfValid(lateToken, lateTag, "late-key",
                List.of("112"), true), "注销后迟到登录态高画质回调被拒绝");
        check(late.getTrackCache("late-key") == null, "迟到回调未写入缓存");
        late.login(COOKIE, false);
        long freshToken = late.currentGeneration();
        String freshTag = late.sessionTag();
        check(late.applyTracksIfValid(freshToken, freshTag, "fresh-key",
                List.of("80"), true), "当前代次回调可写入");
        check(late.getTrackCache("fresh-key") != null, "当前代次缓存可读");
        late.putTrackCache("public-keep", List.of("32"), false);
        long beforeInvalidate = late.currentGeneration();
        late.invalidateAllCache();
        check(late.currentGeneration() == beforeInvalidate + 1
                && late.state() == BiliAuthSessionGuard.AuthState.AUTHENTICATED
                && late.hasCredential(), "invalidateAllCache 递增代次并清缓存但保留认证态");
        check(late.getTrackCache("fresh-key") == null
                && late.getTrackCache("public-keep") == null,
                "invalidateAllCache 清空全部缓存");
        check(!late.applyTracksIfValid(freshToken, freshTag, "after-invalidate",
                List.of("80"), true), "清缓存后旧代次回调失效");

        // 10. Invalid login input never creates fake authenticated state.
        BiliAuthSessionGuard invalidLogin = new BiliAuthSessionGuard();
        long invalidGen = invalidLogin.currentGeneration();
        expectIllegalArgument(() -> invalidLogin.login(null, false), "null cookie 登录拒绝");
        expectIllegalArgument(() -> invalidLogin.login("   ", true), "空白 cookie 登录拒绝");
        check(invalidLogin.state() == BiliAuthSessionGuard.AuthState.ANONYMOUS
                && invalidLogin.currentGeneration() == invalidGen
                && !invalidLogin.hasCredential(), "非法登录不改状态/代次/凭证");

        // 11. Redaction and toString never expose cookie secrets.
        BiliAuthSessionGuard sec = new BiliAuthSessionGuard();
        sec.login(COOKIE, true);
        String ts = sec.toString();
        check(ts.contains("state=AUTHENTICATED") && ts.contains("sessionTag=auth-g")
                && ts.contains("generation=") && ts.contains("premiumAllowed=true")
                && ts.contains("hasCredential=true")
                && ts.contains("credentialFingerprint=sha256:"),
                "toString 只输出安全状态/标签/代次/指纹字段");
        check(!ts.contains("FAKE_TEST_SECRET_12345")
                && !ts.contains("FAKE_TEST_SECRET") && !ts.contains("SESSDATA"),
                "toString 不泄露 Cookie 原串或片段");

        String rawLog = "异常 SESS" + "DATA=FAKE_TEST_SECRET_12345; bili_jct=FAKE_JCT_67890; "
                + "DedeUserID=FAKE_DEDE_12345";
        String redacted = sec.redactForLog(rawLog);
        check(!redacted.contains("FAKE_TEST_SECRET_12345")
                && !redacted.contains("FAKE_JCT_67890")
                && !redacted.contains("FAKE_DEDE_12345"),
                "redactForLog 清除 SESSDATA/bili_jct/DedeUserID 值");
        check(redacted.contains("SESSDATA=<redacted>")
                && redacted.contains("bili_jct=<redacted>")
                && redacted.contains("DedeUserID=<redacted>"),
                "redactForLog 保留字段名并写 <redacted>");
        String rawLeak = "unexpected raw FAKE_TEST_SECRET_12345 and cookie " + COOKIE;
        String redactedLeak = sec.redactForLog(rawLeak);
        check(!redactedLeak.contains("FAKE_TEST_SECRET_12345")
                && redactedLeak.contains("redacted"),
                "redactForLog 防御性替换当前内存凭证值");

        String logged = sec.logSafeException("解析失败 SESS" + "DATA=FAKE_TEST_SECRET_12345",
                new IllegalStateException("cookie=" + COOKIE
                        + " raw=FAKE_TEST_SECRET_12345 leaked"));
        check(logged.equals(sec.lastSafeLogMessage()),
                "logSafeException 保存最后脱敏日志");
        check(!logged.contains("FAKE_TEST_SECRET_12345")
                && !logged.contains("FAKE_TEST_SECRET")
                && logged.contains("<redacted>"),
                "模拟异常日志不含秘密且包含 <redacted>");
        String safeMsg = sec.logSafeMessage(
                "msg DedeUserID=FAKE_DEDE_999 bili_jct=FAKE_JCT_999");
        check(safeMsg.equals(sec.lastSafeLogMessage())
                && !safeMsg.contains("FAKE_DEDE_999")
                && !safeMsg.contains("FAKE_JCT_999")
                && safeMsg.contains("<redacted>"),
                "logSafeMessage 同样脱敏并记录");
        String staticRedacted = BiliAuthSessionGuard.redactTextPatterns(
                "SESS" + "DATA=FAKE_TEST_SECRET_12345; bili_jct=FAKE_JCT_999");
        check(!staticRedacted.contains("FAKE_TEST_SECRET_12345")
                && !staticRedacted.contains("FAKE_JCT_999")
                && staticRedacted.contains("SESSDATA=<redacted>"),
                "静态 pattern 脱敏安全");

        sec.logout();
        String tsAfter = sec.toString();
        check(tsAfter.contains("state=ANONYMOUS")
                && tsAfter.contains("hasCredential=false")
                && tsAfter.contains("credentialFingerprint=}")
                && !tsAfter.contains("FAKE_TEST_SECRET_12345")
                && !tsAfter.contains("SESSDATA"),
                "注销后 toString 不含秘密且指纹为空");
        check(!sec.redactForLog("SESS" + "DATA=FAKE_TEST_SECRET_12345")
                .contains("FAKE_TEST_SECRET_12345"),
                "注销后 pattern 脱敏仍有效");

        System.out.println("PASS " + checks + " S06AuthGuardChecks");
    }
}
