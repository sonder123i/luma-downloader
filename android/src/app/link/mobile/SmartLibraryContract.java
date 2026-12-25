package app.link.mobile;

import java.net.URLDecoder;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Date;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Pure-JVM smart-library shared contract implementation (S01/S02/S03/S07).
 * Mirrors link_downloader/smartlib identity, template and condition semantics so
 * the same tests/fixtures/contracts/smart-library-v1.json vectors pass on both.
 */
public final class SmartLibraryContract {
    private SmartLibraryContract() {}

    private static final String HASH_PREFIX = "luma-smartlib-v1";

    private static final Map<String, String> FIELD_ALIASES = new HashMap<>();
    static {
        String[][] pairs = {
            {"标题", "title"}, {"title", "title"}, {"作者", "author"}, {"author", "author"},
            {"作品名", "work_title"}, {"作品", "work_title"}, {"work", "work_title"}, {"work_title", "work_title"},
            {"合集", "collection"}, {"collection", "collection"}, {"分集", "episode"}, {"episode", "episode"},
            {"章节名", "chapter"}, {"chapter", "chapter"}, {"序号", "index"}, {"index", "index"}, {"num", "index"},
            {"来源", "source"}, {"source", "source"}, {"发布日期", "publish_date"}, {"publish_date", "publish_date"},
            {"下载日期", "download_date"}, {"download_date", "download_date"}, {"画质", "quality"}, {"quality", "quality"},
            {"分辨率", "resolution"}, {"resolution", "resolution"}, {"音质", "audio_quality"}, {"audio_quality", "audio_quality"},
            {"bitrate", "audio_quality"}, {"语言", "language"}, {"language", "language"}, {"格式", "format"}, {"format", "format"},
            {"资源ID", "resource_id"}, {"resource_id", "resource_id"}, {"扩展名", "ext_name"}, {"ext_name", "ext_name"},
        };
        for (String[] p : pairs) FIELD_ALIASES.put(p[0], p[1]);
    }

    private static final Set<String> INT_FIELDS = Set.of("episode", "index");
    private static final Set<String> DATE_FIELDS = Set.of("publish_date", "download_date");
    private static final Set<String> VOLATILE_Q = new HashSet<>(Arrays.asList(
        "token", "access_token", "auth_token", "refresh_token", "sign", "signature", "sig", "expires", "expire",
        "exp", "timestamp", "ts", "nonce", "session", "sessionid", "ssid", "authorization", "cookie", "pwd",
        "passcode", "password", "skey", "sec", "secret", "key", "api_key", "apikey", "auth", "spm_id_from",
        "vd_source", "from", "msclkid", "fbclid", "utm_source", "utm_medium", "utm_campaign", "utm_term",
        "utm_content", "_ga", "feature", "rand", "cachebust", "cachebuster", "t"
    ));
    private static final Set<String> LABEL_SET = Set.of(
        "标题", "作者", "作品名", "合集", "分集", "章节名", "序号", "来源", "发布日期", "下载日期",
        "画质", "分辨率", "音质", "语言", "格式", "资源ID", "扩展名");

    private static final Pattern TOKEN_RE = Pattern.compile("\\{([^{}:|/\\\\]+)(?::([^{}|]+))?(?:\\|([^{}]*))?\\}");
    private static final Pattern BAD_FILENAME = Pattern.compile("[<>:\"/\\\\|?*\\x00-\\x1f\\u202a-\\u202e\\u2066-\\u2069]");
    private static final Pattern DEVICE_RE = Pattern.compile("^(CON|PRN|AUX|NUL|CONIN\\$|CONOUT\\$|(?:COM|LPT)[0-9¹²³])($|\\.)", Pattern.CASE_INSENSITIVE);

    // ------------------------------------------------------------------
    // Hashing & JSON canonical array (matches Python json.dumps separators=(',',':'))
    // ------------------------------------------------------------------
    static String sha256Hex(byte[] bytes) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] d = md.digest(bytes);
            StringBuilder sb = new StringBuilder(d.length * 2);
            for (byte b : d) sb.append(String.format(Locale.ROOT, "%02x", b));
            return sb.toString();
        } catch (Exception e) {
            throw new RuntimeException(e);
        }
    }

    static String hashParts(List<Object> parts) {
        String json = MiniJson.write(parts);
        return sha256Hex((HASH_PREFIX + "\0" + json).getBytes(StandardCharsets.UTF_8));
    }

    static String cleanId(Object v, int maxLen) {
        if (!(v instanceof String)) return "";
        String s = ((String) v).trim();
        if (s.isEmpty() || s.length() > maxLen) return "";
        for (int i = 0; i < s.length(); i++) if (s.charAt(i) < 32) return "";
        return s;
    }

    static String normalizeAccount(String account) {
        if (account == null) return "";
        String s = account.trim();
        if (s.isEmpty()) return "";
        if (s.length() > 64 || s.matches("(?is).*?(cookie|token|password|pwd=|提取码|密码).*")) {
            return "acct:" + hashParts(Arrays.asList("scope", s)).substring(0, 24);
        }
        return s.substring(0, Math.min(64, s.length()));
    }

    public static Map<String, Object> resourceIdentity(Map<String, Object> kw) {
        String sourceId = cleanId(kw.get("source_id"), 160);
        if (sourceId.isEmpty()) sourceId = "unknown";
        String ct = String.valueOf(kw.getOrDefault("content_type", "file"));
        if (!Set.of("video", "audio", "image", "gallery", "comic", "pan", "file").contains(ct)) ct = "file";
        String account = normalizeAccount(String.valueOf(kw.getOrDefault("account_scope", "") == null ? "" : kw.getOrDefault("account_scope", "")));
        String workKey = cleanId(kw.get("work_key"), 512);
        if (workKey.isEmpty()) workKey = "unkeyed:" + hashParts(Arrays.asList(sourceId, kw.get("title"), kw.getOrDefault("item_key", ""))).substring(0, 24);
        String itemKey = cleanId(kw.get("item_key"), 200);
        if (itemKey.isEmpty()) itemKey = "main";
        String workId = hashParts(Arrays.asList("work", sourceId, account, workKey));
        String resourceId = hashParts(Arrays.asList("res", sourceId, account, workKey, itemKey, ct));
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("resourceId", resourceId);
        out.put("workId", workId);
        out.put("sourceId", sourceId);
        out.put("workKey", workKey);
        out.put("itemKey", itemKey);
        out.put("accountScope", account);
        out.put("contentType", ct);
        return out;
    }

    // ------------------------------------------------------------------
    // URL identity (Bilibili BV + part, generic host/path without temp tokens)
    // ------------------------------------------------------------------
    public static Map<String, Object> identityFromUrl(String rawUrl) {
        String base = rawUrl == null ? "" : rawUrl.trim();
        int hashIdx = base.indexOf('#');
        if (hashIdx >= 0) base = base.substring(0, hashIdx);
        UriParts u = UriParts.parse(base);
        if (u == null) return null;
        if (u.host.equals("www.bilibili.com") || u.host.equals("bilibili.com")) {
            Matcher m = Pattern.compile("^/video/(BV[0-9A-Za-z]+)").matcher(u.path);
            if (m.find()) {
                String bv = m.group(1);
                int part = 1;
                for (String pair : u.query.split("&")) {
                    if (pair.startsWith("p=")) {
                        try { part = Integer.parseInt(pair.substring(2)); } catch (Exception ignored) {}
                    }
                }
                String canonicalUrl = "https://www.bilibili.com/video/" + bv + "/?p=" + part;
                String itemKey = "p:" + part;
                Map<String, Object> kw = new LinkedHashMap<>();
                kw.put("source_id", "bilibili");
                kw.put("work_key", bv);
                kw.put("item_key", itemKey);
                kw.put("content_type", "video");
                Map<String, Object> id = resourceIdentity(kw);
                id.put("workKey", bv);
                id.put("itemKey", itemKey);
                id.put("sourceUrl", "https://www.bilibili.com/video/" + bv + "/");
                id.put("canonicalUrl", canonicalUrl);
                return id;
            }
        }
        String locator = canonicalUrlLocator(base);
        String host = u.host;
        String sourceId = host.startsWith("www.") ? host.substring(4) : host;
        String lowerPath = u.path.toLowerCase(Locale.ROOT);
        String ct = "file";
        if (lowerPath.endsWith(".mp4") || lowerPath.endsWith(".mkv") || lowerPath.endsWith(".webm") || lowerPath.endsWith(".mov") || lowerPath.endsWith(".m4v")) ct = "video";
        else if (lowerPath.endsWith(".mp3") || lowerPath.endsWith(".flac") || lowerPath.endsWith(".m4a") || lowerPath.endsWith(".wav") || lowerPath.endsWith(".opus")) ct = "audio";
        else if (lowerPath.endsWith(".jpg") || lowerPath.endsWith(".jpeg") || lowerPath.endsWith(".png") || lowerPath.endsWith(".webp")) ct = "image";
        else if (lowerPath.contains("pan") || host.contains("pan")) ct = "pan";
        Map<String, Object> kw = new LinkedHashMap<>();
        kw.put("source_id", sourceId);
        kw.put("work_key", "url:" + hashParts(Arrays.asList("loc", locator)).substring(0, 40));
        kw.put("item_key", "main");
        kw.put("content_type", ct);
        Map<String, Object> id = resourceIdentity(kw);
        id.put("workKey", kw.get("work_key"));
        id.put("itemKey", "main");
        String path = u.path.isEmpty() ? "/" : u.path;
        id.put("sourceUrl", u.scheme + "://" + u.host + path);
        return id;
    }

    public static String canonicalUrlLocator(String rawUrl) {
        UriParts u = UriParts.parse(rawUrl);
        List<String> pairs = new ArrayList<>();
        if (!u.query.isEmpty()) {
            for (String seg : u.query.split("&")) {
                int eq = seg.indexOf('=');
                String k = eq >= 0 ? seg.substring(0, eq) : seg;
                String v = eq >= 0 ? seg.substring(eq + 1) : "";
                String lk = urlDecode(k).toLowerCase(Locale.ROOT);
                if (VOLATILE_Q.contains(lk) || lk.startsWith("x-amz-") || lk.startsWith("x-oss-")) continue;
                if (lk.matches(".*(password|secret|token).*")) continue;
                pairs.add(urlEncode(urlDecode(k)) + "=" + urlEncode(urlDecode(v)));
            }
        }
        Collections.sort(pairs);
        String path = u.path.isEmpty() ? "/" : u.path;
        return u.scheme + "://" + u.host + path + (pairs.isEmpty() ? "" : "?" + String.join("&", pairs));
    }

    private static final class UriParts {
        String scheme, host, path, query;
        static UriParts parse(String raw) {
            Matcher m = Pattern.compile("^(https?)://([^/?#]+)([^?#]*)(?:\\?([^#]*))?.*$", Pattern.CASE_INSENSITIVE).matcher(raw.trim());
            if (!m.matches()) return null;
            UriParts u = new UriParts();
            u.scheme = m.group(1).toLowerCase(Locale.ROOT);
            u.host = m.group(2).toLowerCase(Locale.ROOT).split("@").length > 1 ? m.group(2).toLowerCase(Locale.ROOT).split("@")[1] : m.group(2).toLowerCase(Locale.ROOT);
            if (u.host.endsWith(":443") && u.scheme.equals("https")) u.host = u.host.substring(0, u.host.length() - 4);
            if (u.host.endsWith(":80") && u.scheme.equals("http")) u.host = u.host.substring(0, u.host.length() - 3);
            u.path = m.group(3);
            u.query = m.group(4) == null ? "" : m.group(4);
            return u;
        }
    }

    private static String urlDecode(String s) {
        try { return URLDecoder.decode(s, StandardCharsets.UTF_8.name()); }
        catch (Exception e) { return s; }
    }

    private static String urlEncode(String s) {
        try { return URLEncoder.encode(s, StandardCharsets.UTF_8.name()).replace("+", "%20"); }
        catch (Exception e) { return s; }
    }

    // ------------------------------------------------------------------
    // Template validation and pure rendering
    // ------------------------------------------------------------------
    public static String validateTemplate(String template) {
        if (template == null || template.trim().isEmpty() || template.length() > 512) return "模板为空或超过长度限制";
        if (template.contains("\\")) return "模板目录分隔符请使用 /，不要包含反斜杠";
        if (template.startsWith("/") || template.matches("^[A-Za-z]:.*")) return "模板禁止以绝对路径开头";
        String rest = TOKEN_RE.matcher(template).replaceAll("");
        if (rest.contains("{") || rest.contains("}") || template.indexOf(0) >= 0) return "模板包含未闭合或不支持的花括号/控制字符";
        for (char c : template.toCharArray()) if (c < 32) return "模板包含控制字符";
        for (String seg : template.split("/", -1)) {
            String sub = TOKEN_RE.matcher(seg).replaceAll("X").trim();
            if (sub.equals(".") || sub.equals("..") || sub.matches("\\.{1,}")) return "模板禁止 . 或 .. 目录跳转";
        }
        Matcher m = TOKEN_RE.matcher(template);
        while (m.find()) {
            String rf = m.group(1).trim();
            String spec = m.group(2) == null ? "" : m.group(2).trim();
            String key = FIELD_ALIASES.get(rf);
            if (key == null) key = FIELD_ALIASES.get(rf.toLowerCase(Locale.ROOT));
            if (key == null) return "不支持的模板字段：" + rf;
            if (!spec.isEmpty()) {
                if (spec.matches("0[1-4]?")) {
                    if (!INT_FIELDS.contains(key) && !DATE_FIELDS.contains(key)) return "字段 " + rf + " 不支持数字补零格式";
                } else if (spec.matches("[YMDy/_\\-]{4,12}") && DATE_FIELDS.contains(key)) {
                    // valid date format
                } else {
                    return "字段 " + rf + " 不支持的格式说明 :" + spec;
                }
            }
        }
        return "";
    }

    static String cleanSegment(String value) {
        String text = BAD_FILENAME.matcher(value == null ? "" : value).replaceAll("_").trim();
        while (text.endsWith(".") || text.endsWith(" ")) text = text.substring(0, text.length() - 1);
        text = text.replaceAll("\\s+", " ");
        while (utf16Units(text) > 110 && !text.isEmpty()) text = text.substring(0, text.length() - 1);
        while (text.endsWith(".") || text.endsWith(" ")) text = text.substring(0, text.length() - 1);
        if (text.isEmpty()) return "";
        if (DEVICE_RE.matcher(text).find()) text = "_" + text;
        return text;
    }

    static int utf16Units(String s) {
        return s.getBytes(StandardCharsets.UTF_16LE).length / 2;
    }

    static long nowOverrideMillis = -1L; // test hook; default uses real local clock

    private static String formatDate(Object val, String spec) {
        String s = val == null ? "" : String.valueOf(val).trim();
        String yyyy = "1970", mm = "01", dd = "01";
        if (s.isEmpty()) {
            long ms = nowOverrideMillis > 0 ? nowOverrideMillis : System.currentTimeMillis();
            java.time.LocalDateTime ldt = java.time.LocalDateTime.ofInstant(
                java.time.Instant.ofEpochMilli(ms), java.time.ZoneId.systemDefault());
            yyyy = String.format(Locale.ROOT, "%04d", ldt.getYear());
            mm = String.format(Locale.ROOT, "%02d", ldt.getMonthValue());
            dd = String.format(Locale.ROOT, "%02d", ldt.getDayOfMonth());
            String pattern = spec == null || spec.isEmpty() ? "YYYY-MM-DD" : spec;
            return pattern.replace("YYYY", yyyy).replace("MM", mm).replace("DD", dd).replace("/", "-");
        }
        if (s.matches("^\\d{4}-\\d{2}-\\d{2}.*")) {
            yyyy = s.substring(0, 4); mm = s.substring(5, 7); dd = s.substring(8, 10);
        } else if (s.matches("^\\d{8}$")) {
            yyyy = s.substring(0, 4); mm = s.substring(4, 6); dd = s.substring(6, 8);
        }
        String pattern = spec == null || spec.isEmpty() ? "YYYY-MM-DD" : spec;
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < pattern.length();) {
            if (pattern.startsWith("YYYY", i)) { sb.append(yyyy); i += 4; }
            else if (pattern.startsWith("MM", i)) { sb.append(mm); i += 2; }
            else if (pattern.startsWith("DD", i)) { sb.append(dd); i += 2; }
            else if (pattern.charAt(i) == 'M') { sb.append(mm.charAt(1)); i += 1; }
            else { sb.append(pattern.charAt(i)); i += 1; }
        }
        return sb.toString();
    }

    private static String categoryPrefix(Map<String, Object> fields, String category) {
        if (category == null || category.equals("none") || category.isEmpty()) return "";
        String ctype = String.valueOf(fields.getOrDefault("content_type", ""));
        Map<String, String> labels = Map.of("video", "视频", "audio", "音乐", "image", "图片", "comic", "漫画", "pan", "网盘", "file", "文件");
        String catLabel = labels.getOrDefault(ctype, "其他");
        if (category.equals("type")) {
            Object w = firstNonEmpty(fields.get("work_title"), fields.get("作品名"), "散件");
            return catLabel + "/" + nonEmptyClean(w);
        }
        if (category.equals("source")) {
            String src = cleanSegment(String.valueOf(fields.getOrDefault("source", fields.getOrDefault("来源", "未命名"))));
            Object w = firstNonEmpty(fields.get("work_title"), fields.get("作品名"), "散件");
            return src + "/" + nonEmptyClean(w);
        }
        if (category.equals("author")) {
            Object a = firstNonEmpty(fields.get("author"), fields.get("作者"), "未知作者");
            return nonEmptyClean(a);
        }
        if (category.equals("work")) {
            Object wt = firstNonEmpty(fields.get("work_title"), fields.get("title"), fields.get("标题"), "未命名作品");
            return nonEmptyClean(wt);
        }
        if (category.equals("month")) {
            return cleanSegment(formatDate(firstNonEmpty(fields.get("download_date"), fields.get("下载日期"), ""), "YYYY-MM"));
        }
        return "";
    }

    private static Object firstNonEmpty(Object... vals) {
        for (Object v : vals) {
            if (v != null && !String.valueOf(v).trim().isEmpty()) return v;
        }
        return "";
    }

    private static String nonEmptyClean(Object v) {
        String s = cleanSegment(String.valueOf(v));
        return s.isEmpty() ? "散件" : s;
    }

    public static Map<String, Object> planRelative(String template, Map<String, Object> fields, String ext, String category) {
        String err = validateTemplate(template);
        if (err.isEmpty() && category != null && category.equals("custom")) err = "自定义目录模板需在宿主校验";
        Map<String, Object> res = new LinkedHashMap<>();
        if (!err.isEmpty()) {
            res.put("ok", false); res.put("error", err); res.put("relPath", ""); res.put("filename", ""); res.put("ext", "");
            return res;
        }
        Map<String, Object> f = new LinkedHashMap<>();
        for (Map.Entry<String, Object> e : fields.entrySet()) {
            String k = FIELD_ALIASES.getOrDefault(e.getKey(), FIELD_ALIASES.getOrDefault(e.getKey().toLowerCase(Locale.ROOT), e.getKey()));
            f.put(k, e.getValue());
        }
        String cleanExt = (ext == null || ext.isEmpty()) ? String.valueOf(f.getOrDefault("ext_name", f.getOrDefault("format", "bin"))) : ext;
        cleanExt = cleanExt.replaceFirst("^\\.+", "").toLowerCase(Locale.ROOT);
        if (!cleanExt.matches("[a-z0-9]{1,10}")) cleanExt = "bin";
        f.put("ext_name", cleanExt);
        if (!f.containsKey("format")) f.put("format", cleanExt);

        Matcher m = TOKEN_RE.matcher(template);
        StringBuffer sb = new StringBuffer();
        while (m.find()) {
            String rf = m.group(1).trim();
            String spec = m.group(2) == null ? "" : m.group(2).trim();
            String fallback = m.group(3) == null ? "" : m.group(3);
            String key = FIELD_ALIASES.getOrDefault(rf, FIELD_ALIASES.get(rf.toLowerCase(Locale.ROOT)));
            Object val = f.get(key);
            String rendered;
            if (DATE_FIELDS.contains(key)) {
                rendered = formatDate(val, spec);
            } else {
                if (val == null || String.valueOf(val).trim().isEmpty()) val = fallback.isEmpty() ? (key.equals("language") ? "" : "未命名") : fallback;
                if (!spec.isEmpty() && spec.startsWith("0") && INT_FIELDS.contains(key)) {
                    try {
                        long num = Long.parseLong(String.valueOf(val).trim());
                        rendered = String.format(Locale.ROOT, "%0" + Integer.parseInt(spec) + "d", num);
                    } catch (Exception ex) { rendered = nonEmptyClean(val); }
                } else rendered = String.valueOf(val);
            }
            rendered = rendered.replace("/", "_").replace("\\", "_").replace("／", "_").replace("＼", "_");
            m.appendReplacement(sb, Matcher.quoteReplacement(rendered));
        }
        m.appendTail(sb);
        String[] rawParts = sb.toString().split("/", -1);
        List<String> parts = new ArrayList<>();
        for (String p : rawParts) {
            String cp = cleanSegment(p);
            if (!cp.isEmpty()) parts.add(cp);
        }
        if (parts.isEmpty()) parts.add("未命名");
        String last = parts.get(parts.size() - 1);
        if (last.toLowerCase(Locale.ROOT).endsWith("." + cleanExt)) {
            parts.set(parts.size() - 1, last.substring(0, last.length() - cleanExt.length() - 1));
        }
        String stem = parts.get(parts.size() - 1);
        stem = stem.replaceAll("(?i)\\.(exe|bat|cmd|ps1|scr|msi|vbs|js|sh|com|pif)$", "_");
        while (stem.toLowerCase(Locale.ROOT).endsWith("." + cleanExt)) {
            stem = stem.substring(0, stem.length() - cleanExt.length() - 1);
        }
        if (stem.isEmpty()) stem = "未命名";
        List<String> relParts = new ArrayList<>(parts.subList(0, parts.size() - 1));
        if (category != null && !category.equals("none") && !category.equals("custom")) {
            String cp = categoryPrefix(f, category);
            if (!cp.isEmpty()) {
                List<String> cparts = new ArrayList<>(Arrays.asList(cp.split("/")));
                if (relParts.isEmpty() || !relParts.get(0).equalsIgnoreCase(cparts.get(0))) {
                    cparts.addAll(relParts);
                    relParts = cparts;
                }
            }
        }
        List<String> cleanRel = new ArrayList<>();
        for (String rp : relParts) if (!rp.isEmpty() && !rp.equals(".") && !rp.equals("..")) cleanRel.add(rp);
        String fileName = stem + "." + cleanExt;
        String relPath = cleanRel.isEmpty() ? fileName : String.join("/", cleanRel) + "/" + fileName;
        res.put("ok", true);
        res.put("relPath", relPath);
        res.put("filename", fileName);
        res.put("stem", stem);
        res.put("ext", cleanExt);
        res.put("error", "");
        return res;
    }

    // ------------------------------------------------------------------
    // Automation condition evaluation (shared semantics)
    // ------------------------------------------------------------------
    public static boolean evalCondition(Map<String, Object> cond, Map<String, Object> event) {
        String kind = String.valueOf(cond.getOrDefault("kind", ""));
        switch (kind) {
            case "network_is": {
                String net = String.valueOf(event.getOrDefault("network", ""));
                String want = String.valueOf(cond.get("value"));
                return net.equals(want) || (want.equals("wifi") && (net.equals("wifi") || net.equals("unmetered")));
            }
            case "title_contains": {
                String kw = String.valueOf(cond.getOrDefault("value", ""));
                return !kw.isEmpty() && String.valueOf(event.getOrDefault("title", "")).toLowerCase(Locale.ROOT).contains(kw.toLowerCase(Locale.ROOT));
            }
            case "title_excludes": {
                String kw = String.valueOf(cond.getOrDefault("value", ""));
                return kw.isEmpty() || !String.valueOf(event.getOrDefault("title", "")).toLowerCase(Locale.ROOT).contains(kw.toLowerCase(Locale.ROOT));
            }
            case "size_max": {
                if (event.get("size") == null) return false;
                long size = ((Number) event.get("size")).longValue();
                long mb = ((Number) cond.getOrDefault("mb", cond.get("value"))).longValue() * 1024L * 1024L;
                return size <= mb;
            }
            case "size_min": {
                if (event.get("size") == null) return false;
                long size = ((Number) event.get("size")).longValue();
                long mb = ((Number) cond.getOrDefault("mb", cond.get("value"))).longValue() * 1024L * 1024L;
                return size >= mb;
            }
            case "quality_min": {
                int rq = qualityRank(event.get("quality"));
                return rq > 0 && rq >= qualityRank(cond.get("value"));
            }
            case "quality_max": {
                int rq = qualityRank(event.get("quality"));
                return rq > 0 && rq <= qualityRank(cond.get("value"));
            }
            case "content_type_is":
                return cond.get("value").equals(event.getOrDefault("contentType", event.get("kind")));
            case "source_is":
                return cond.get("value") != null && !cond.get("value").equals("") && cond.get("value").equals(event.get("sourceId"));
            case "favorite_is":
                return event.get("favorite") != null && Boolean.valueOf(cond.get("value").toString()) == Boolean.valueOf(event.get("favorite").toString());
            case "download_state_is": {
                Object v = cond.get("value");
                if ("not_downloaded".equals(v)) return !Boolean.TRUE.equals(event.get("downloaded")) && (event.get("downloadState") == null || Set.of("not_downloaded", "missing").contains(event.get("downloadState")));
                return v != null && v.equals(event.get("downloadState"));
            }
            default:
                return false; // conservative: unknown conditions NEVER trigger
        }
    }

    public static int qualityRank(Object quality) {
        if (quality instanceof Number) return ((Number) quality).intValue() * 1000;
        String s = String.valueOf(quality == null ? "" : quality).trim().toLowerCase(Locale.ROOT);
        if (s.equals("4k")) return 2160000;
        s = s.replace("p", "");
        try { return Integer.parseInt(s) * 1000; } catch (Exception e) { return 0; }
    }
}
