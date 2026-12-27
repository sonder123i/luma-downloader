package app.link.mobile;

import java.io.File;
import java.io.IOException;
import java.net.URI;
import java.net.URISyntaxException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * Pure-JDK safe command-argument builder for external yt-dlp style downloads.
 *
 * <p>All returned argument lists are immutable and must be passed directly to
 * ProcessBuilder without a shell. User input is never treated as an option
 * (no leading '-'), format/output values use single-token --opt=value forms,
 * output paths are canonicalized under an allowed base directory, and URLs
 * reject embedded credentials/control characters.</p>
 */
public final class SafeYtdlpArgs {
    public static final int MAX_URL_LENGTH = 2048;
    public static final int MAX_FORMAT_LENGTH = 200;
    public static final int MIN_SOCKET_TIMEOUT_SECONDS = 5;
    public static final int MAX_SOCKET_TIMEOUT_SECONDS = 120;

    public enum Flag {
        NO_PLAYLIST("--no-playlist"),
        YES_PLAYLIST("--yes-playlist"),
        NO_OVERWRITES("--no-overwrites"),
        CONTINUE("--continue"),
        NO_WARNINGS("--no-warnings"),
        QUIET("--quiet"),
        NO_MTIME("--no-mtime");

        private final String value;

        Flag(String value) { this.value = value; }

        public String value() { return value; }
    }

    private SafeYtdlpArgs() {}

    public static String validateTargetUrl(String rawUrl) {
        return validateTargetUrl(rawUrl, false);
    }

    /**
     * Validate/normalize a target URL. Default policy allows only HTTPS;
     * allowHttp=true is an explicit caller opt-in (no silent downgrade).
     */
    public static String validateTargetUrl(String rawUrl, boolean allowHttp) {
        if (rawUrl == null) throw new IllegalArgumentException("目标 URL 不能为空");
        checkControlChars(rawUrl, "目标 URL 不能包含换行或控制字符");
        if (rawUrl.trim().isEmpty()) throw new IllegalArgumentException("目标 URL 不能为空");
        String trimmed = rawUrl.trim();
        if (trimmed.length() > MAX_URL_LENGTH)
            throw new IllegalArgumentException("目标 URL 过长（最多 " + MAX_URL_LENGTH + " 字符）");
        if (trimmed.startsWith("-"))
            throw new IllegalArgumentException("目标 URL 不能以 - 开头，防止被当作下载器选项注入");
        URI uri;
        try {
            uri = new URI(trimmed);
        } catch (URISyntaxException invalid) {
            throw new IllegalArgumentException("目标 URL 格式无效，请提供合法链接");
        }
        String scheme = uri.getScheme();
        if (scheme == null) throw new IllegalArgumentException("目标 URL 缺少协议，仅允许 HTTPS 链接");
        String normalizedScheme = scheme.toLowerCase(Locale.ROOT);
        if ("https".equals(normalizedScheme)) {
            // allowed
        } else if ("http".equals(normalizedScheme) && allowHttp) {
            // explicit caller opt-in only
        } else if ("http".equals(normalizedScheme)) {
            throw new IllegalArgumentException("仅允许 HTTPS 链接（默认拒绝 http://，除非调用方显式允许）");
        } else {
            throw new IllegalArgumentException("仅允许 HTTPS 链接，禁止其他协议");
        }
        if (uri.getRawUserInfo() != null)
            throw new IllegalArgumentException("目标 URL 不允许内嵌用户名或密码，请改用 Cookie 或凭据文件");
        String host = uri.getHost();
        if (host == null || host.trim().isEmpty() || host.startsWith(".") || host.trim().contains(" "))
            throw new IllegalArgumentException("目标 URL 主机名无效");
        return uri.toString();
    }

    /**
     * Validate yt-dlp format selector: ASCII letters/digits plus the explicit
     * format-expression punctuation whitelist; no spaces, shell meta characters,
     * control characters, or leading '-'. Length <= 200.
     */
    public static String validateFormatSelector(String fmt) {
        if (fmt == null || fmt.isEmpty())
            throw new IllegalArgumentException("格式选择器不能为空");
        if (fmt.length() > MAX_FORMAT_LENGTH)
            throw new IllegalArgumentException("格式选择器过长（最多 " + MAX_FORMAT_LENGTH + " 字符）");
        char first = fmt.charAt(0);
        if (!(isAsciiLetterOrDigit(first) || first == '['))
            throw new IllegalArgumentException("格式选择器必须以字母、数字或 [ 开头，禁止 - 等选项形态");
        for (int i = 0; i < fmt.length(); i++) {
            char c = fmt.charAt(i);
            if (!isAllowedFormatChar(c))
                throw new IllegalArgumentException(
                        "格式选择器包含非法字符（禁止空格、引号、$、反引号、;、|、&、\\ 等 shell 元字符）");
        }
        return fmt;
    }

    /**
     * Validate a relative yt-dlp output template. Rejects leading '-', control
     * chars, shell meta characters, backslashes, absolute paths and any ".."
     * path segment so templates cannot traverse outside the allowed directory.
     */
    public static String validateOutputTemplate(String template) {
        if (template == null) throw new IllegalArgumentException("输出模板不能为空");
        checkControlChars(template, "输出模板不能包含换行或控制字符");
        String trimmed = template.trim();
        if (trimmed.isEmpty()) throw new IllegalArgumentException("输出模板不能为空");
        if (trimmed.startsWith("-"))
            throw new IllegalArgumentException("输出模板不能以 - 开头，防止被当作下载器选项注入");
        if (trimmed.startsWith("/"))
            throw new IllegalArgumentException("输出模板必须是相对模板，禁止绝对路径");
        for (int i = 0; i < trimmed.length(); i++) {
            char c = trimmed.charAt(i);
            if (c == '"' || c == '`' || c == '$' || c == ';' || c == '|'
                    || c == '&' || c == '>' || c == '<') {
                throw new IllegalArgumentException("输出模板包含禁止的 shell 元字符");
            }
            if (c == '\\')
                throw new IllegalArgumentException("输出模板禁止反斜杠路径分隔符");
        }
        for (String segment : trimmed.split("/", -1)) {
            if ("..".equals(segment))
                throw new IllegalArgumentException("输出模板禁止包含 .. 路径穿越段");
        }
        return trimmed;
    }

    public static String validateOutputDir(String dirPath) {
        return canonicalDirectory(dirPath, "输出目录");
    }

    /**
     * Canonicalize dirPath and require it to equal allowedBaseDir or be strictly
     * contained under it (resolving .. traversal and rejecting escapes).
     */
    public static String validateOutputDir(String dirPath, String allowedBaseDir) {
        String base = canonicalDirectory(allowedBaseDir, "允许根目录");
        String dir = canonicalDirectory(dirPath, "输出目录");
        if (!isInsideBase(dir, base))
            throw new IllegalArgumentException("输出目录规范化后超出允许根目录，禁止路径穿越");
        return dir;
    }

    /**
     * Build a whitelisted, immutable yt-dlp argument list:
     * --format=<fmt>, --output=<canonical path under allowedOutputDir>,
     * --socket-timeout=<n>, fixed-order flags, then validated URLs at the end.
     * No arbitrary extra-string arguments are accepted. URLs are guaranteed not
     * to start with '-', so they cannot be parsed as options; no shell is used.
     */
    public static List<String> build(List<String> targetUrls,
                                     String formatSelectorOrNull,
                                     String outputTemplateOrNull,
                                     String allowedOutputDir,
                                     Set<Flag> flags,
                                     int socketTimeoutSeconds) {
        if (targetUrls == null || targetUrls.isEmpty())
            throw new IllegalArgumentException("目标 URL 列表不能为空");
        if (socketTimeoutSeconds < MIN_SOCKET_TIMEOUT_SECONDS
                || socketTimeoutSeconds > MAX_SOCKET_TIMEOUT_SECONDS)
            throw new IllegalArgumentException("socket 超时必须在 "
                    + MIN_SOCKET_TIMEOUT_SECONDS + "～" + MAX_SOCKET_TIMEOUT_SECONDS + " 秒之间");
        List<String> urls = new ArrayList<>();
        for (String raw : targetUrls) {
            if (raw == null) throw new IllegalArgumentException("目标 URL 不能为空");
            urls.add(validateTargetUrl(raw, false));
        }

        String allowedDir = canonicalDirectory(allowedOutputDir, "允许输出目录");
        List<String> args = new ArrayList<>();
        if (formatSelectorOrNull != null) {
            String safeFormat = validateFormatSelector(formatSelectorOrNull);
            args.add("--format=" + safeFormat);
        }
        if (outputTemplateOrNull != null) {
            String safeTemplate = validateOutputTemplate(outputTemplateOrNull);
            String combined;
            try {
                combined = new File(allowedDir, safeTemplate).getCanonicalPath();
            } catch (IOException invalid) {
                throw new IllegalArgumentException("输出模板路径无效");
            }
            if (!isInsideBase(combined, allowedDir))
                throw new IllegalArgumentException("输出模板规范化后超出允许输出目录，禁止路径穿越");
            args.add("--output=" + combined);
        }
        args.add("--socket-timeout=" + socketTimeoutSeconds);

        if (flags == null) flags = Collections.emptySet();
        for (Flag flag : Flag.values()) {
            if (flags.contains(flag)) args.add(flag.value());
        }
        for (Object item : flags.toArray()) {
            if (item == null)
                throw new IllegalArgumentException("flags 不能包含 null");
        }
        for (String url : urls) args.add(url);
        return Collections.unmodifiableList(args);
    }

    private static String canonicalDirectory(String rawPath, String label) {
        if (rawPath == null) throw new IllegalArgumentException(label + "不能为空");
        checkControlChars(rawPath, label + "不能包含换行或控制字符");
        String trimmed = rawPath.trim();
        if (trimmed.isEmpty()) throw new IllegalArgumentException(label + "不能为空");
        if (trimmed.startsWith("-"))
            throw new IllegalArgumentException(label + "不能以 - 开头");
        try {
            return new File(trimmed).getCanonicalPath();
        } catch (IOException invalid) {
            throw new IllegalArgumentException(label + "路径无效");
        }
    }

    private static boolean isInsideBase(String path, String base) {
        if (path.equals(base)) return true;
        String prefix = base.endsWith(File.separator) ? base : base + File.separator;
        return path.startsWith(prefix);
    }

    private static void checkControlChars(String value, String message) {
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            if (c <= 0x1f || c == 0x7f) throw new IllegalArgumentException(message);
        }
    }

    private static boolean isAsciiLetterOrDigit(char c) {
        return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')
                || (c >= '0' && c <= '9');
    }

    private static boolean isAllowedFormatChar(char c) {
        if (isAsciiLetterOrDigit(c)) return true;
        switch (c) {
            case '+':
            case '/':
            case ',':
            case '-':
            case '*':
            case '[':
            case ']':
            case ':':
            case '(':
            case ')':
            case '=':
            case '>':
            case '<':
            case '!':
            case '.':
            case '?':
                return true;
            default:
                return false;
        }
    }
}
