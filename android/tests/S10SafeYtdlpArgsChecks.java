package app.link.mobile;

import java.io.File;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/** Offline JVM checks for safe yt-dlp argument validation and immutable argument assembly. */
final class S10SafeYtdlpArgsChecks {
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

    private static void expectUnsupportedOperation(Runnable action, String msg) {
        try {
            action.run();
        } catch (UnsupportedOperationException expected) {
            checks++;
            return;
        }
        throw new AssertionError(msg + "：未抛出 UnsupportedOperationException");
    }

    private static void expectSafeRejection(Runnable action, String secretFragment, String msg) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            checks++;
            String message = expected.getMessage();
            if (message == null || message.contains(secretFragment))
                throw new AssertionError(msg + "：异常文案泄露原始输入或为空：" + message);
            return;
        }
        throw new AssertionError(msg + "：未抛出 IllegalArgumentException");
    }

    public static void main(String[] args) throws Exception {
        final String base = new File(System.getProperty("java.io.tmpdir"),
                "luma-s10-safe-args-base").getCanonicalPath();
        final String allowedDir = new File(base, "downloads").getCanonicalPath();
        final String childDir = new File(allowedDir, "part").getCanonicalPath();
        final String url1 = "https://example.com/watch?v=123";
        final String url2 = "https://example.org/shorts/abc";
        final String goodFormat = "bestvideo[height<=1080]+bestaudio/best[height<=1080]";
        final String goodTemplate = "%(title)s [%(id)s].%(ext)s";

        // 1. Valid URL/format/template/dir and normal argument assembly.
        check("https://example.com/watch?v=123".equals(SafeYtdlpArgs.validateTargetUrl(url1)),
                "合法 HTTPS URL 通过并返回规范化字符串");
        check(SafeYtdlpArgs.validateTargetUrl("  https://example.com/a#frag  ")
                .contains("https://example.com/a"), "URL 首尾空白 trim 且保留安全片段");
        check(SafeYtdlpArgs.validateTargetUrl("https://example.com/a", true).equals(
                "https://example.com/a"), "allowHttp 重载下 HTTPS 仍通过");

        for (String fmt : List.of("bv*+ba/best", "bestvideo[height<=1080]+bestaudio/best[height<=1080]",
                "worst", "18/22/best")) {
            check(SafeYtdlpArgs.validateFormatSelector(fmt).equals(fmt),
                    "合法格式选择器通过：" + fmt);
        }
        check(SafeYtdlpArgs.validateOutputTemplate(goodTemplate).equals(goodTemplate),
                "常规输出模板通过");
        check(SafeYtdlpArgs.validateOutputTemplate("sub/%(title)s.%(ext)s")
                .equals("sub/%(title)s.%(ext)s"), "允许子目录相对模板");
        check(SafeYtdlpArgs.validateOutputDir(allowedDir, base).equals(allowedDir),
                "允许根目录下子目录通过");
        check(SafeYtdlpArgs.validateOutputDir(base, base).equals(base),
                "规范化路径等于允许根目录本身时通过");
        check(SafeYtdlpArgs.validateOutputDir(childDir, allowedDir).equals(childDir),
                "允许目录子目录通过");

        Set<SafeYtdlpArgs.Flag> flags = EnumSet.of(
                SafeYtdlpArgs.Flag.QUIET,
                SafeYtdlpArgs.Flag.NO_PLAYLIST,
                SafeYtdlpArgs.Flag.CONTINUE);
        List<String> built = SafeYtdlpArgs.build(
                List.of(url1, url2), "bv*+ba/best", goodTemplate,
                allowedDir, flags, 30);
        check(!built.isEmpty(), "build 返回非空参数列表");
        check(built.get(0).equals("--format=bv*+ba/best"),
                "格式参数使用 --format=<value> 单 token");
        check(built.get(1).startsWith("--output=" + allowedDir + File.separator)
                && built.get(1).endsWith(goodTemplate),
                "输出参数使用 --output=<allowedDir 内规范化路径> 单 token");
        check(built.get(2).equals("--socket-timeout=30"),
                "socket 超时单 token 正确");
        check(built.contains("--no-playlist") && built.contains("--continue")
                && built.contains("--quiet"), "安全 flags 按白名单输出");
        check(built.indexOf("--no-playlist") < built.indexOf("--continue")
                && built.indexOf("--continue") < built.indexOf("--quiet"),
                "flags 按枚举声明固定顺序输出");
        check(built.get(built.size() - 2).equals(url1)
                && built.get(built.size() - 1).equals(url2),
                "所有选项在前，URL 依次位于参数末尾");
        check(built.size() == 3 + 3 + 2, "参数总数与白名单选项一致（无任意额外参数）");
        boolean immutable = false;
        try {
            built.add("--exec=evil");
        } catch (UnsupportedOperationException expected) {
            immutable = true;
        }
        check(immutable, "build 返回不可变 List，禁止调用方追加参数");
        expectUnsupportedOperation(() -> built.set(0, "--exec=evil"),
                "不可变列表禁止替换参数");

        List<String> noFormatNoTemplate = SafeYtdlpArgs.build(
                List.of(url1), null, null, allowedDir, null, 5);
        check(noFormatNoTemplate.equals(List.of("--socket-timeout=5", url1)),
                "format/template 为 null 时省略对应选项并保留超时与 URL");
        check(SafeYtdlpArgs.build(List.of(url1), "worst", null,
                allowedDir, Set.of(), 120).contains("--socket-timeout=120"),
                "socket 超时上界 120 合法");

        // 2. URL security rejections.
        expectSafeRejection(() -> SafeYtdlpArgs.validateTargetUrl("-o/tmp/x"),
                "-o/tmp/x", "以 - 开头的伪造 URL 拒绝且不回显危险串");
        expectSafeRejection(() -> SafeYtdlpArgs.validateTargetUrl("--exec touch /tmp/x"),
                "--exec", "以 --exec 开头的伪造 URL 拒绝");
        expectSafeRejection(() -> SafeYtdlpArgs.validateTargetUrl("https://example.com/a\nb"),
                "example.com", "URL 含换行 LF 拒绝");
        expectSafeRejection(() -> SafeYtdlpArgs.validateTargetUrl("https://example.com/a\rb"),
                "example.com", "URL 含换行 CR 拒绝");
        expectSafeRejection(() -> SafeYtdlpArgs.validateTargetUrl("https://example.com/a\u0000b"),
                "example.com", "URL 含 NUL 控制符拒绝");
        expectSafeRejection(() -> SafeYtdlpArgs.validateTargetUrl("https://example.com/\u001fb"),
                "example.com", "URL 含其他控制符拒绝");
        expectSafeRejection(() -> SafeYtdlpArgs.validateTargetUrl("http://example.com/a"),
                "example.com", "默认策略拒绝 http://");
        check(SafeYtdlpArgs.validateTargetUrl("http://example.com/a", true)
                .equals("http://example.com/a"), "allowHttp=true 显式放行 http://");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateTargetUrl("ftp://example.com/a"),
                "ftp 协议拒绝");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateTargetUrl("https:///missing-host"),
                "缺少主机拒绝");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateTargetUrl("https://.bad.example/a"),
                "host 以 . 开头拒绝");
        check(!SafeYtdlpArgs.validateTargetUrl(url1).contains("user:pass"),
                "正常 URL 不含凭据");
        expectSafeRejection(() -> SafeYtdlpArgs.validateTargetUrl(
                "https://leakuser:leakpass@example.com/private"),
                "leakpass", "URL 内嵌 user:pass 拒绝且不回显密码");
        try {
            SafeYtdlpArgs.validateTargetUrl("https://leakuser:leakpass@example.com/private");
            check(false, "内嵌凭据 URL 必须拒绝");
        } catch (IllegalArgumentException expected) {
            checks++;
            check(expected.getMessage().contains("Cookie") || expected.getMessage().contains("凭据"),
                    "内嵌凭据错误提示改用 Cookie/凭据文件");
            check(!expected.getMessage().contains("leakuser")
                    && !expected.getMessage().contains("leakpass"),
                    "内嵌凭据错误文案不回显用户名/密码");
        }
        expectIllegalArgument(() -> SafeYtdlpArgs.validateTargetUrl(""),
                "空 URL 拒绝");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateTargetUrl("   "),
                "空白 URL 拒绝");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateTargetUrl(null),
                "null URL 拒绝");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateTargetUrl(
                "https://example.com/" + "a".repeat(2049)),
                "URL 超过 2048 字符拒绝");

        // 3. Format selector whitelist rejections (pure string assertions, no shell execution).
        for (String bad : List.of(
                "best; touch /tmp/pwned",
                "best $(cat /etc/passwd)",
                "best | sh",
                "best && reboot",
                "-x --exec evil",
                "best`id`",
                "best\\evil",
                "best{foo}",
                "best name",
                "")) {
            expectIllegalArgument(() -> SafeYtdlpArgs.validateFormatSelector(bad),
                    "非法格式选择器拒绝：" + bad);
        }
        expectIllegalArgument(() -> SafeYtdlpArgs.validateFormatSelector(null),
                "null 格式选择器拒绝");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateFormatSelector("a".repeat(201)),
                "格式选择器超过 200 字符拒绝");
        expectSafeRejection(() -> SafeYtdlpArgs.validateFormatSelector("best; touch /tmp/pwned"),
                "touch", "格式选择器异常不回显注入片段");

        // 4. Output template/dir traversal and metacharacter rejections.
        for (String badTemplate : List.of(
                "-o/tmp/x",
                "--exec=evil",
                "../outside/%(title)s.%(ext)s",
                "sub/../../outside/%(title)s.%(ext)s",
                "..\\outside\\%(title)s.%(ext)s",
                "/abs/path/%(title)s.%(ext)s",
                "%(title)s; touch /tmp/pwned",
                "%(title)s $(cat /etc/passwd)",
                "%(title)s | sh",
                "%(title)s && reboot",
                "\"%(title)s\".%(ext)s",
                "%(title)s`id`.%(ext)s",
                "%(title)s<%(id)s>",
                "%(title)s\n.%(ext)s",
                " ")) {
            expectIllegalArgument(() -> SafeYtdlpArgs.validateOutputTemplate(badTemplate),
                    "非法输出模板拒绝：" + badTemplate);
        }
        expectIllegalArgument(() -> SafeYtdlpArgs.validateOutputTemplate(null),
                "null 输出模板拒绝");
        expectSafeRejection(() -> SafeYtdlpArgs.validateOutputTemplate(
                "../../evil/%(title)s.%(ext)s"),
                "evil", "输出模板异常不回显穿越路径片段");
        expectIllegalArgument(() -> SafeYtdlpArgs.build(List.of(url1), "best",
                "../../evil/%(title)s.%(ext)s", allowedDir, Set.of(), 30),
                "build 拒绝模板 ../ 穿越到 allowedOutputDir 外");
        expectIllegalArgument(() -> SafeYtdlpArgs.build(List.of(url1), "best",
                "..\\evil\\%(title)s.%(ext)s", allowedDir, Set.of(), 30),
                "build 拒绝 Windows 风格 ..\\ 穿越");
        String escapedDir = new File(allowedDir, "../escape-outside").getCanonicalPath();
        expectIllegalArgument(() -> SafeYtdlpArgs.validateOutputDir(escapedDir, allowedDir),
                "validateOutputDir 拒绝规范化后越出允许根目录");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateOutputDir(
                base + File.separator + ".." + File.separator + "escape", base),
                "validateOutputDir 拒绝 .. 越界到根目录外");
        check(SafeYtdlpArgs.validateOutputDir(allowedDir + File.separator + "sub" + File.separator + "..",
                base).equals(allowedDir), "根目录内 .. 规范化后仍合法");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateOutputDir("-bad-dir"),
                "输出目录以 - 开头拒绝");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateOutputDir("bad\ndir"),
                "输出目录含换行拒绝");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateOutputDir("bad\u0000dir"),
                "输出目录含 NUL 拒绝");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateOutputDir("  "),
                "空白输出目录拒绝");
        expectIllegalArgument(() -> SafeYtdlpArgs.validateOutputDir(null),
                "null 输出目录拒绝");

        // 5. Socket timeout bounds and flags null-element safety.
        for (int badTimeout : new int[]{-1, 0, 1, 4, 121, 9999}) {
            expectIllegalArgument(() -> SafeYtdlpArgs.build(List.of(url1), "best",
                    goodTemplate, allowedDir, Set.of(), badTimeout),
                    "非法 socket 超时拒绝：" + badTimeout);
        }
        expectIllegalArgument(() -> SafeYtdlpArgs.build(List.of(), "best",
                goodTemplate, allowedDir, Set.of(), 30), "空 URL 列表拒绝");
        expectIllegalArgument(() -> SafeYtdlpArgs.build(null, "best",
                goodTemplate, allowedDir, Set.of(), 30), "null URL 列表拒绝");
        expectIllegalArgument(() -> SafeYtdlpArgs.build(List.of("-o"), "best",
                goodTemplate, allowedDir, Set.of(), 30), "build 拒绝 -o 伪造 URL");
        Set<SafeYtdlpArgs.Flag> flagsWithNull = new HashSet<>();
        flagsWithNull.add(SafeYtdlpArgs.Flag.QUIET);
        flagsWithNull.add(null);
        expectIllegalArgument(() -> SafeYtdlpArgs.build(List.of(url1), "best",
                goodTemplate, allowedDir, flagsWithNull, 30),
                "flags 含 null 元素拒绝");
        List<String> allFlags = SafeYtdlpArgs.build(List.of(url1), "best",
                goodTemplate, allowedDir, EnumSet.allOf(SafeYtdlpArgs.Flag.class), 30);
        List<String> expectedFlagOrder = List.of("--no-playlist", "--yes-playlist",
                "--no-overwrites", "--continue", "--no-warnings", "--quiet", "--no-mtime");
        int flagStart = allFlags.indexOf("--no-playlist");
        check(flagStart >= 0 && allFlags.subList(flagStart, flagStart + expectedFlagOrder.size())
                .equals(expectedFlagOrder), "全部安全 Flag 严格按固定枚举顺序输出");
        check(allFlags.get(allFlags.size() - 1).equals(url1),
                "全部 Flag 输出后 URL 仍固定在末尾");

        // 6. Malicious strings are rejected as plain data with no side effects.
        String sideEffectProbe = "$(touch /tmp/luma_safe_probe_should_not_exist)";
        expectSafeRejection(() -> SafeYtdlpArgs.validateFormatSelector(sideEffectProbe),
                "probe_should_not_exist", "命令替换字符串只作为非法格式参数拒绝");
        expectSafeRejection(() -> SafeYtdlpArgs.validateOutputTemplate("x; rm -rf luma_safe_x"),
                "rm -rf", "分号删除字符串只作为非法模板拒绝");
        check(!new File("/tmp/luma_safe_probe_should_not_exist").exists()
                && !new File("/tmp/pwned").exists(),
                "纯字符串拒绝未产生任何文件副作用");

        System.out.println("PASS " + checks + " S10SafeYtdlpArgsChecks");
    }
}
