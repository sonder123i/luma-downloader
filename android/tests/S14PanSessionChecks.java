package app.link.mobile;

/** Pure-JVM assertions for net-disk share session / extraction-code isolation guard. */
public final class S14PanSessionChecks {
    private static int passed;

    private S14PanSessionChecks() {}

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        passed++;
    }

    private static void identifyAndCleanUrls() {
        PanShareSessionGuard.ShareTarget baidu = PanShareSessionGuard.identifyShare(
                "https://pan.baidu.com/s/1abcXYZ?pwd=fakePwd1&extra=1#frag");
        check(baidu.provider == PanShareSessionGuard.Provider.BAIDU
                && "1abcXYZ".equals(baidu.shareId)
                && "fakePwd1".equals(baidu.urlPasswordOrNull)
                && "https://pan.baidu.com/s/1abcXYZ?extra=1".equals(baidu.cleanShareUrl)
                && baidu.parseErrorOrNull == null && baidu.valid(), "baidu share pwd parsed and stripped");
        check(!baidu.cleanShareUrl.contains("pwd=")
                && !baidu.cleanShareUrl.contains("fakePwd1")
                && !baidu.cleanShareUrl.contains("#"), "cleanShareUrl has no pwd/code/fragment");
        check(!baidu.toString().contains("fakePwd1"), "ShareTarget toString omits code");

        PanShareSessionGuard.ShareTarget quark = PanShareSessionGuard.identifyShare(
                "https://pan.quark.cn/s/quarkKey?PWD=fakePwd2");
        check(quark.provider == PanShareSessionGuard.Provider.QUARK
                && "quarkKey".equals(quark.shareId)
                && "fakePwd2".equals(quark.urlPasswordOrNull)
                && "https://pan.quark.cn/s/quarkKey".equals(quark.cleanShareUrl)
                && !quark.cleanShareUrl.contains("fakePwd2"), "quark uppercase PWD stripped");

        PanShareSessionGuard.ShareTarget pan123 = PanShareSessionGuard.identifyShare(
                "https://www.123pan.com/s/abc123.html?pwd=fakePwd1");
        check(pan123.provider == PanShareSessionGuard.Provider.PAN123
                && "abc123".equals(pan123.shareId)
                && "fakePwd1".equals(pan123.urlPasswordOrNull)
                && "https://www.123pan.com/s/abc123.html".equals(pan123.cleanShareUrl)
                && !pan123.cleanShareUrl.contains("fakePwd1"), "123pan html share id normalized");
        PanShareSessionGuard.ShareTarget pan123Bare = PanShareSessionGuard.identifyShare(
                "https://123pan.com/s/bareKey");
        check(pan123Bare.provider == PanShareSessionGuard.Provider.PAN123
                && "bareKey".equals(pan123Bare.shareId)
                && pan123Bare.urlPasswordOrNull == null, "123pan bare domain accepted");
        PanShareSessionGuard.ShareTarget pan123Vip = PanShareSessionGuard.identifyShare(
                "https://vip.123pan.cn/s/vipKey.html?pwd=fakePwd2");
        check(pan123Vip.provider == PanShareSessionGuard.Provider.PAN123
                && "vipKey".equals(pan123Vip.shareId)
                && "fakePwd2".equals(pan123Vip.urlPasswordOrNull), "vip.123pan.cn accepted");

        PanShareSessionGuard.ShareTarget baiduSurl = PanShareSessionGuard.identifyShare(
                "https://pan.baidu.com/share/init?surl=shareKey&pwd=fakePwd1");
        check(baiduSurl.provider == PanShareSessionGuard.Provider.BAIDU
                && "shareKey".equals(baiduSurl.shareId)
                && "fakePwd1".equals(baiduSurl.urlPasswordOrNull)
                && "https://pan.baidu.com/share/init?surl=shareKey".equals(baiduSurl.cleanShareUrl),
                "baidu surl query fallback and clean url");

        PanShareSessionGuard.ShareTarget invalidPwd = PanShareSessionGuard.identifyShare(
                "https://pan.quark.cn/s/key?pwd=bad!&x=1");
        check(invalidPwd.provider == PanShareSessionGuard.Provider.QUARK
                && "key".equals(invalidPwd.shareId)
                && invalidPwd.urlPasswordOrNull == null
                && "https://pan.quark.cn/s/key?x=1".equals(invalidPwd.cleanShareUrl)
                && !invalidPwd.cleanShareUrl.contains("bad!") && !invalidPwd.cleanShareUrl.contains("pwd="),
                "invalid query pwd is ignored and stripped");

        String[] badUrls = {
                null,
                "",
                "not a url",
                "https://example.com/s/x",
                "https://pan.baidu.com.evil.org/s/x",
                "https://evilpan.baidu.com/s/x",
                "https://user@pan.baidu.com/s/x?pwd=fakePwd1",
                "https://user:pass@pan.quark.cn/s/x",
                "ftp://pan.baidu.com/s/x",
                "javascript:alert(1)",
                "https://pan.baidu.com/",
                "https://pan.baidu.com/s/",
                "https://pan.baidu.com:444/s/x"
        };
        for (int i = 0; i < badUrls.length; i++) {
            PanShareSessionGuard.ShareTarget bad = PanShareSessionGuard.identifyShare(badUrls[i]);
            check(bad.provider == PanShareSessionGuard.Provider.UNKNOWN
                    && bad.parseErrorOrNull != null && !bad.parseErrorOrNull.trim().isEmpty()
                    && bad.shareId == null && bad.urlPasswordOrNull == null
                    && bad.cleanShareUrl == null && !bad.valid(),
                    "invalid share url rejected " + i);
            check(!bad.parseErrorOrNull.contains("fakePwd1"),
                    "invalid parse error does not echo pwd " + i);
        }
    }

    private static void codeBindingAndAntiCrossShare() {
        PanShareSessionGuard guard = new PanShareSessionGuard();
        check(!guard.hasCode() && guard.currentCode() == null
                && guard.codeScopeKey() == null && guard.generation() == 0,
                "fresh guard has no target/code");

        check(guard.openShare("https://pan.baidu.com/s/shareA?pwd=fakePwd1"),
                "open share A with query code");
        long genA = guard.generation();
        String tokenA = guard.codeConfirmToken();
        check(guard.provider() == PanShareSessionGuard.Provider.BAIDU
                && "shareA".equals(guard.shareId())
                && "BAIDU:shareA".equals(guard.codeScopeKey())
                && guard.hasCode() && "fakePwd1".equals(guard.currentCode())
                && guard.codeSource() == PanShareSessionGuard.CodeSource.URL_QUERY
                && tokenA != null && guard.isConfirmTokenValid(tokenA),
                "share A initial code source and token");
        check(!guard.toString().contains("fakePwd1")
                && guard.toString().contains("hasCode=true")
                && guard.toString().contains("URL_QUERY"), "guard toString never contains code");

        check(guard.openShare("https://pan.baidu.com/s/shareA"), "reopen same share A without pwd");
        String tokenReopen = guard.codeConfirmToken();
        check(guard.generation() > genA && guard.hasCode()
                && "fakePwd1".equals(guard.currentCode())
                && "BAIDU:shareA".equals(guard.codeScopeKey())
                && tokenReopen != null && !tokenReopen.equals(tokenA)
                && !guard.isConfirmTokenValid(tokenA),
                "reopen same share keeps code but bumps generation/token");

        check(guard.submitCode("fakePwd2"), "manual code replaces query code on same share");
        String tokenManual = guard.codeConfirmToken();
        check("fakePwd2".equals(guard.currentCode())
                && guard.codeSource() == PanShareSessionGuard.CodeSource.MANUAL
                && tokenManual != null && !tokenManual.equals(tokenReopen)
                && guard.isConfirmTokenValid(tokenManual), "manual submit sets code and new token");

        check(guard.openShare("https://pan.baidu.com/s/shareA?pwd=fakePwd1"),
                "reopen same share with URL pwd");
        check("fakePwd2".equals(guard.currentCode())
                && guard.codeSource() == PanShareSessionGuard.CodeSource.MANUAL,
                "same-share reopen preserves manual code input");

        long genBeforeB = guard.generation();
        String tokenBeforeB = guard.codeConfirmToken();
        check(guard.openShare("https://pan.baidu.com/s/shareB"), "switch to different share B");
        check(guard.generation() > genBeforeB && !guard.hasCode()
                && guard.currentCode() == null
                && guard.codeSource() == PanShareSessionGuard.CodeSource.NONE
                && guard.codeConfirmToken() == null
                && "BAIDU:shareB".equals(guard.codeScopeKey())
                && !guard.isConfirmTokenValid(tokenBeforeB),
                "switching share clears previous code/scope/token");
        PanShareSessionGuard.RequestTicket oldB = guard.consumeRequest((int) genBeforeB, "BAIDU:shareA");
        check(!oldB.accepted && oldB.error != null && oldB.requestCode() == null
                && !oldB.error.contains("fakePwd1") && !oldB.toString().contains("fakePwd1"),
                "old generation/scope request rejected");
        PanShareSessionGuard.RequestTicket newB = guard.consumeRequest(
                (int) guard.generation(), "BAIDU:shareB");
        check(newB.accepted && !newB.hasCode && newB.requestCode() == null
                && "BAIDU:shareB".equals(newB.providerShareKey), "new share B request accepted");

        check(guard.openShare("https://pan.baidu.com/s/shareC?pwd=fakePwd1"),
                "switch to share C carrying URL pwd");
        check(guard.hasCode() && "fakePwd1".equals(guard.currentCode())
                && guard.codeSource() == PanShareSessionGuard.CodeSource.URL_QUERY
                && "BAIDU:shareC".equals(guard.codeScopeKey()),
                "URL pwd attaches to new target C");
        long genC = guard.generation();
        String tokenC = guard.codeConfirmToken();
        check(!guard.openShare("https://example.com/s/bad"), "invalid target rejected");
        check(guard.generation() > genC && !guard.hasCode()
                && guard.currentCode() == null && guard.currentTarget() == null
                && guard.provider() == PanShareSessionGuard.Provider.UNKNOWN
                && guard.codeScopeKey() == null && guard.codeConfirmToken() == null
                && !guard.isConfirmTokenValid(tokenC)
                && guard.lastErrorMessage() != null && !guard.lastErrorMessage().isEmpty(),
                "invalid target invalidates old code/target/token");
        check(!guard.toString().contains("fakePwd1") && !guard.toString().contains("fakePwd2"),
                "guard toString safe after transitions");
    }

    private static void submitValidationAndRequestTicket() {
        PanShareSessionGuard guard = new PanShareSessionGuard();
        check(!guard.submitCode("fakePwd1") && !guard.hasCode()
                && guard.lastErrorMessage() != null
                && !guard.lastErrorMessage().contains("fakePwd1"),
                "submit without target rejected without code leak");

        check(guard.openShare("https://pan.quark.cn/s/quarkA"), "open quark share without code");
        long gen = guard.generation();
        String scope = guard.codeScopeKey();
        for (String bad : new String[]{"abc", "bad;code", "fakePwd1!", "123456789", "    "}) {
            check(!guard.submitCode(bad), "invalid code rejected: " + bad);
            check(guard.lastErrorMessage() != null
                    && !guard.lastErrorMessage().contains(bad)
                    && !guard.lastErrorMessage().contains("fakePwd1")
                    && !guard.hasCode(), "invalid code error never echoes input");
        }
        check(!guard.submitCode(null), "null code rejected");

        check(guard.submitCode(" fakePwd1 "), "valid code trim accepted");
        String token1 = guard.codeConfirmToken();
        check("fakePwd1".equals(guard.currentCode())
                && guard.codeSource() == PanShareSessionGuard.CodeSource.MANUAL
                && guard.lastErrorMessage() == null
                && token1 != null && guard.isConfirmTokenValid(token1), "valid code stored with token");

        PanShareSessionGuard.RequestTicket ticket = guard.consumeRequest((int) gen, scope);
        check(ticket.accepted && ticket.generation == gen
                && scope.equals(ticket.providerShareKey)
                && ticket.hasCode && "fakePwd1".equals(ticket.requestCode())
                && token1.equals(ticket.confirmToken)
                && !ticket.toString().contains("fakePwd1"),
                "matching generation/key returns context with redacted toString");
        PanShareSessionGuard.RequestTicket wrongKey = guard.consumeRequest((int) gen, "QUARK:other");
        check(!wrongKey.accepted && wrongKey.error != null && wrongKey.requestCode() == null
                && !wrongKey.error.contains("fakePwd1"), "wrong share key rejected");
        check(!guard.consumeRequest((int) gen + 1, scope).accepted,
                "wrong generation rejected");
        check(!guard.consumeRequest((int) gen, null).accepted, "null key rejected");

        check(guard.submitCode("fakePwd2"), "replace manual code");
        String token2 = guard.codeConfirmToken();
        check(token2 != null && !token2.equals(token1) && !guard.isConfirmTokenValid(token1)
                && guard.isConfirmTokenValid(token2) && "fakePwd2".equals(guard.currentCode()),
                "new code submits a new confirmation token");
        check(!guard.toString().contains("fakePwd1")
                && !guard.toString().contains("fakePwd2"), "session toString omits codes");

        PanShareSessionGuard noTarget = new PanShareSessionGuard();
        PanShareSessionGuard.RequestTicket none = noTarget.consumeRequest(0, null);
        check(!none.accepted && none.error != null && none.requestCode() == null,
                "no target request rejected");
    }

    private static void failureClassificationAndAdvice() {
        check(PanShareSessionGuard.classifyFailure(
                PanShareSessionGuard.Provider.BAIDU, 401, false, false, null)
                == PanShareSessionGuard.FailureKind.LOGIN_REQUIRED, "HTTP 401 login required");
        check(PanShareSessionGuard.classifyFailure(
                PanShareSessionGuard.Provider.BAIDU, 500, true, false, "PWD_ERROR")
                == PanShareSessionGuard.FailureKind.LOGIN_REQUIRED, "authFailed has top priority");
        check(PanShareSessionGuard.classifyFailure(
                PanShareSessionGuard.Provider.QUARK, 404, false, false, "PWD_ERROR")
                == PanShareSessionGuard.FailureKind.LINK_INVALID, "HTTP 404 link invalid after auth");
        check(PanShareSessionGuard.classifyFailure(
                PanShareSessionGuard.Provider.PAN123, null, false, true, "PWD_ERROR")
                == PanShareSessionGuard.FailureKind.LINK_INVALID, "shareGone precedes code wrong");
        check(PanShareSessionGuard.classifyFailure(
                PanShareSessionGuard.Provider.BAIDU, 429, false, false, "PWD_ERROR")
                == PanShareSessionGuard.FailureKind.CODE_WRONG, "PWD_ERROR precedes rate limit");
        check(PanShareSessionGuard.classifyFailure(
                PanShareSessionGuard.Provider.PAN123, null, false, false, " pwd_error ")
                == PanShareSessionGuard.FailureKind.CODE_WRONG, "PWD_ERROR tag case-insensitive");
        check(PanShareSessionGuard.classifyFailure(
                PanShareSessionGuard.Provider.BAIDU, 429, false, false, null)
                == PanShareSessionGuard.FailureKind.RATE_LIMITED, "HTTP 429 rate limited");
        check(PanShareSessionGuard.classifyFailure(
                PanShareSessionGuard.Provider.QUARK, 503, false, false, null)
                == PanShareSessionGuard.FailureKind.RATE_LIMITED, "HTTP 503 rate limited");
        check(PanShareSessionGuard.classifyFailure(
                PanShareSessionGuard.Provider.BAIDU, 500, false, false, null)
                == PanShareSessionGuard.FailureKind.NETWORK_RETRY, "500 network retry");
        check(PanShareSessionGuard.classifyFailure(
                PanShareSessionGuard.Provider.BAIDU, null, false, false, null)
                == PanShareSessionGuard.FailureKind.NETWORK_RETRY, "plain provider failure network retry");
        check(PanShareSessionGuard.classifyFailure(
                PanShareSessionGuard.Provider.UNKNOWN, null, false, false, null)
                == PanShareSessionGuard.FailureKind.UNKNOWN, "unknown baseline");
        check(PanShareSessionGuard.classifyFailure(
                PanShareSessionGuard.Provider.UNKNOWN, 429, false, false, null)
                == PanShareSessionGuard.FailureKind.RATE_LIMITED, "rate limit before unknown");

        for (PanShareSessionGuard.FailureKind kind : PanShareSessionGuard.FailureKind.values()) {
            String advice = PanShareSessionGuard.recoveryAdvice(kind);
            check(advice != null && !advice.trim().isEmpty()
                    && !advice.contains("fakePwd1") && !advice.contains("fakePwd2"),
                    "recovery advice nonempty/no code: " + kind);
        }
        check(PanShareSessionGuard.recoveryAdvice(PanShareSessionGuard.FailureKind.CODE_WRONG)
                .contains("链接保留"), "code wrong advice keeps link");
        check(PanShareSessionGuard.recoveryAdvice(PanShareSessionGuard.FailureKind.LINK_INVALID)
                .contains("重新获取"), "link invalid advice asks new link");
        check(PanShareSessionGuard.recoveryAdvice(PanShareSessionGuard.FailureKind.LOGIN_REQUIRED)
                .contains("登录"), "login advice mentions login");
        check(PanShareSessionGuard.recoveryAdvice(null) != null, "null failure advice safe");
    }

    private static void accountSwitchCacheAndRedaction() {
        PanShareSessionGuard guard = new PanShareSessionGuard();
        check(guard.openShare("https://pan.baidu.com/s/shareR?pwd=fakePwd1"),
                "open share for account switch test");
        long gen = guard.generation();
        String token = guard.codeConfirmToken();
        guard.markDirectoryCache();
        check(guard.hasDirectoryCache(), "directory cache marker set while current");
        String log = "GET https://pan.baidu.com/s/shareR?pwd=fakeSecret123&x=fakePwd1 code=fakePwd1";
        String redacted = guard.redactForLog(log);
        check(!redacted.contains("fakeSecret123") && !redacted.contains("fakePwd1")
                && redacted.contains("pwd=<redacted>") && redacted.contains("<code-redacted>"),
                "redactForLog masks current code and pwd query value");
        check("PWD=<redacted>".equals(guard.redactForLog("PWD=anotherValue")),
                "uppercase PWD target keeps key while masking value");
        check("plain".equals(guard.redactForLog("plain")), "log without secrets unchanged");
        check(guard.redactForLog(null) == null, "null log safe");

        guard.switchAccount("fakeAccountTwo");
        check(guard.generation() > gen && !guard.hasCode()
                && guard.currentCode() == null
                && guard.codeSource() == PanShareSessionGuard.CodeSource.NONE
                && guard.codeConfirmToken() == null
                && !guard.isConfirmTokenValid(token) && !guard.hasDirectoryCache(),
                "switchAccount bumps generation and clears code/token/cache");
        check(!guard.consumeRequest((int) gen, "BAIDU:shareR").accepted,
                "old generation request rejected after account switch");
        check(!guard.toString().contains("fakeAccountTwo")
                && !guard.toString().contains("fakePwd1"),
                "account id and code absent from toString");
        PanShareSessionGuard.RequestTicket afterSwitch = guard.consumeRequest(
                (int) guard.generation(), "BAIDU:shareR");
        check(afterSwitch.accepted && !afterSwitch.hasCode && afterSwitch.requestCode() == null,
                "new generation request allowed without old code");

        PanShareSessionGuard badGuard = new PanShareSessionGuard();
        badGuard.openShare("https://pan.baidu.com/s/shareX");
        check(!badGuard.submitCode("bad;code")
                && badGuard.lastErrorMessage() != null
                && !badGuard.lastErrorMessage().contains("bad;code")
                && !badGuard.toString().contains("bad;code"),
                "invalid manual code neither stored nor echoed");
    }

    public static void main(String[] args) {
        identifyAndCleanUrls();
        codeBindingAndAntiCrossShare();
        submitValidationAndRequestTicket();
        failureClassificationAndAdvice();
        accountSwitchCacheAndRedaction();
        System.out.println("PASS " + passed + " S14PanSessionChecks");
    }
}
