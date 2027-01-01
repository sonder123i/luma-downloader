package app.link.mobile;

import java.io.IOException;
import java.net.URI;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.function.BooleanSupplier;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import app.link.mobile.CnMediaGuard.Response;
import app.link.mobile.CnMediaGuard.Transport;
import app.link.mobile.CnMediaModels.CnMediaError;
import app.link.mobile.CnMediaModels.CnMediaError.Code;
import app.link.mobile.CnMediaModels.DownloadEntry;
import app.link.mobile.CnMediaModels.DownloadPlan;
import app.link.mobile.CnMediaModels.MediaItem;
import app.link.mobile.CnMediaModels.MediaKind;
import app.link.mobile.CnMediaModels.Post;
import app.link.mobile.CnMediaModels.PostRef;
import app.link.mobile.CnMediaModels.PostType;
import app.link.mobile.CnMediaModels.Site;

/**
 * Pure-Java parser & planner for Douyin, Xiaohongshu and Kuaishou.
 * Follows Windows rules closely:
 * - recognize(url) -> PostRef (pure local, zero network)
 * - resolve(ref, transport, cancel) -> Post (controlled HTTPS + bounded JSON)
 * - plan(post, selectedIds, hiddenSelectedCount) -> DownloadPlan
 */
public final class CnMediaParser {
    private CnMediaParser() {}

    private static final Pattern SHORT_PATH =
            Pattern.compile("/[A-Za-z0-9_-]{1,64}(?:/[A-Za-z0-9_-]{1,64})?/?");
    private static final Pattern DOUYIN_VIDEO_PATH =
            Pattern.compile("/(?:share/)?video/([1-9][0-9]{0,24})/?");
    private static final Pattern DOUYIN_GALLERY_PATH =
            Pattern.compile("/(?:share/)?(note|slides)/([1-9][0-9]{0,24})/?");
    private static final Pattern DIGITS_ID = Pattern.compile("[1-9][0-9]{0,24}");
    private static final Pattern XHS_NOTE_PATH =
            Pattern.compile("/(?:explore|discovery/item)/([0-9a-f]{24})/?");
    private static final Pattern KUAISHOU_VIDEO_PATH =
            Pattern.compile("/short-video/([A-Za-z0-9_-]{1,128})/?");
    private static final Pattern KUAISHOU_PHOTO_PATH =
            Pattern.compile("/fw/photo/([A-Za-z0-9_-]{1,128})/?");

    private static final Pattern XHS_TOKEN_RE = Pattern.compile("[A-Za-z0-9_.~=-]{1,200}");
    private static final Pattern XHS_SOURCE_RE = Pattern.compile("[A-Za-z0-9_.~-]{1,64}");

    private static final Pattern ROUTER_DATA_RE =
            Pattern.compile("window\\._ROUTER_DATA\\s*=\\s*");
    private static final Pattern INITIAL_STATE_RE =
            Pattern.compile("window\\.__INITIAL_STATE__\\s*=\\s*");
    private static final Pattern INIT_STATE_RE =
            Pattern.compile("window\\.INIT_STATE\\s*=\\s*");

    private static final Pattern CDN_HOST_RE =
            Pattern.compile("[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?");

    private static final String DEFAULT_KS_CDN = "p2.a.yximgs.com";
    private static final Set<String> XHS_CONTEXT_KEYS =
            Collections.unmodifiableSet(new HashSet<>(Arrays.asList("xsec_token", "xsec_source")));

    // -----------------------------------------------------------------------
    // 1. Local recognition (zero network)
    // -----------------------------------------------------------------------

    /** Returns the site key ("douyin"/"xiaohongshu"/"kuaishou") if recognized, else null. */
    public static String siteKey(URI uri) {
        if (uri == null) return null;
        PostRef ref = recognize(uri.toString());
        return ref == null ? null : ref.site.key;
    }

    /** Recognizes one URL locally without any network call. Returns null if not a supported CN post/short link. */
    public static PostRef recognize(String rawUrl) {
        URI uri = CnMediaGuard.parseSafeUri(rawUrl);
        if (uri == null) return null;
        String scheme = uri.getScheme().toLowerCase(Locale.ROOT);
        String host = uri.getHost().toLowerCase(Locale.ROOT);
        String path = uri.getRawPath() == null ? "/" : uri.getRawPath();
        if (!CnMediaGuard.isValidHostname(host) || CnMediaGuard.isBlockedHostLiteral(host)) {
            return null;
        }

        // Official short share links (allow http->https upgrade matching Windows short_ref)
        if (SHORT_PATH.matcher(path).matches()) {
            if (CnMediaGuard.DOUYIN_SHORT_HOSTS.contains(host)) {
                String norm = "https://" + host + path;
                return new PostRef(Site.DOUYIN, true, "", norm, norm, PostType.UNKNOWN, null);
            }
            if (CnMediaGuard.KUAISHOU_SHORT_HOSTS.contains(host)) {
                String norm = "https://" + host + path;
                return new PostRef(Site.KUAISHOU, true, "", norm, norm, PostType.UNKNOWN, null);
            }
            if (CnMediaGuard.XHS_SHORT_HOSTS.contains(host)) {
                String norm = "https://" + host + path;
                return new PostRef(Site.XIAOHONGSHU, true, "", norm, norm, PostType.UNKNOWN, null);
            }
        }

        // Direct post links require HTTPS
        if (!"https".equals(scheme)) return null;

        // Douyin
        if (CnMediaGuard.DOUYIN_WORK_HOSTS.contains(host)) {
            Matcher gm = DOUYIN_GALLERY_PATH.matcher(path);
            if (gm.matches()) {
                String kind = gm.group(1);
                String id = gm.group(2);
                String canonical = "https://www.douyin.com/" + kind + "/" + id;
                return new PostRef(Site.DOUYIN, false, id, canonical, canonical, PostType.GALLERY, null);
            }
            Matcher vm = DOUYIN_VIDEO_PATH.matcher(path);
            if (vm.matches() && !"iesdouyin.com".equals(host)) {
                String id = vm.group(1);
                String canonical = "https://www.douyin.com/video/" + id;
                return new PostRef(Site.DOUYIN, false, id, canonical, canonical, PostType.VIDEO, null);
            }
            if ("/discover".equals(stripTrailingSlash(path)) && !"iesdouyin.com".equals(host)) {
                List<String> modalIds = queryValues(uri.getRawQuery(), "modal_id");
                if (modalIds.size() == 1 && DIGITS_ID.matcher(modalIds.get(0)).matches()) {
                    String id = modalIds.get(0);
                    String canonical = "https://www.douyin.com/video/" + id;
                    return new PostRef(Site.DOUYIN, false, id, canonical, canonical, PostType.VIDEO, null);
                }
            }
            return null;
        }

        // Xiaohongshu
        if (CnMediaGuard.XHS_WORK_HOSTS.contains(host)) {
            Matcher xm = XHS_NOTE_PATH.matcher(path);
            if (xm.matches()) {
                String id = xm.group(1);
                String canonical = "https://www.xiaohongshu.com/explore/" + id;
                String context = extractXhsContext(canonical, uri.getRawQuery());
                return new PostRef(Site.XIAOHONGSHU, false, id, context != null ? context : canonical,
                        canonical, PostType.UNKNOWN, context);
            }
            return null;
        }

        // Kuaishou
        if (CnMediaGuard.KUAISHOU_VIDEO_HOSTS.contains(host)) {
            Matcher km = KUAISHOU_VIDEO_PATH.matcher(path);
            if (km.matches()) {
                String id = km.group(1);
                String canonical = "https://www.kuaishou.com/short-video/" + id;
                return new PostRef(Site.KUAISHOU, false, id, canonical, canonical, PostType.UNKNOWN, null);
            }
            return null;
        }
        if (CnMediaGuard.KUAISHOU_PHOTO_HOSTS.contains(host) || host.endsWith(".m.chenzhongtech.com")) {
            Matcher km = KUAISHOU_PHOTO_PATH.matcher(path);
            if (km.matches()) {
                String id = km.group(1);
                String canonical = "https://www.kuaishou.com/short-video/" + id;
                return new PostRef(Site.KUAISHOU, false, id, canonical, canonical, PostType.UNKNOWN, null);
            }
            return null;
        }

        return null;
    }

    /** Builds a bounded, memory-only Xiaohongshu share context URL keeping only xsec_token/xsec_source. */
    public static String extractXhsContext(String canonicalUrl, String rawQuery) {
        if (rawQuery == null || rawQuery.isEmpty() || rawQuery.length() > 1024) return null;
        String[] pairs = rawQuery.split("&", -1);
        if (pairs.length > 32) return null;
        Map<String, String> kept = new LinkedHashMap<>();
        for (String pair : pairs) {
            if (pair.isEmpty()) continue;
            int eq = pair.indexOf('=');
            if (eq <= 0 || eq == pair.length() - 1) continue;
            String k;
            String v;
            try {
                k = URLDecoder.decode(pair.substring(0, eq), "UTF-8");
                v = URLDecoder.decode(pair.substring(eq + 1), "UTF-8");
            } catch (Exception e) {
                return null;
            }
            if (!XHS_CONTEXT_KEYS.contains(k)) continue;
            if (kept.containsKey(k)) return null; // repeated key is ambiguous
            Pattern pat = "xsec_token".equals(k) ? XHS_TOKEN_RE : XHS_SOURCE_RE;
            if (!pat.matcher(v).matches()) continue;
            kept.put(k, v);
        }
        if (kept.isEmpty()) return null;
        StringBuilder q = new StringBuilder();
        for (String key : Arrays.asList("xsec_token", "xsec_source")) {
            String val = kept.get(key);
            if (val != null) {
                if (q.length() > 0) q.append('&');
                q.append(key).append('=').append(val);
            }
        }
        return canonicalUrl + "?" + q;
    }

    // -----------------------------------------------------------------------
    // 2. Resolve (short-link expansion + page fetch + parse)
    // -----------------------------------------------------------------------

    /** Resolves a PostRef (expanding short link if needed) into a full Post with ordered media items. */
    public static Post resolve(PostRef input, Transport transport, BooleanSupplier cancelled)
            throws CnMediaError {
        if (input == null) {
            throw new CnMediaError(Code.INVALID_URL, "不支持该链接。");
        }
        checkCancelled(cancelled);
        Transport tx = transport == null ? CnMediaGuard.HTTP : transport;
        PostRef ref = input.isShort ? expandShortLink(input, tx, cancelled) : input;
        switch (ref.site) {
            case DOUYIN: return resolveDouyin(ref, tx, cancelled);
            case XIAOHONGSHU: return resolveXiaohongshu(ref, tx, cancelled);
            case KUAISHOU: return resolveKuaishou(ref, tx, cancelled);
            default: throw new CnMediaError(Code.INVALID_URL, "不支持该平台。");
        }
    }

    /** Expands an official short link hop-by-hop with strict per-site host validation. */
    public static PostRef expandShortLink(PostRef shortRef, Transport tx, BooleanSupplier cancelled)
            throws CnMediaError {
        if (shortRef == null || !shortRef.isShort) return shortRef;
        String current = shortRef.canonicalUrl;
        Set<String> seen = new HashSet<>();
        for (int hop = 0; hop < CnMediaModels.MAX_REDIRECTS; hop++) {
            checkCancelled(cancelled);
            if (!seen.add(current)) {
                throw new CnMediaError(Code.SHORT_RESOLVE_FAILED, "短链接跳转循环，请复制作品完整链接。");
            }
            URI u = CnMediaGuard.parseSafeUri(current);
            if (u == null || !"https".equalsIgnoreCase(u.getScheme())
                    || !CnMediaGuard.isAllowedPageHost(shortRef.site, u.getHost())) {
                throw new CnMediaError(Code.BLOCKED_HOST, "短链接跳转到了不受支持的地址，已停止识别。");
            }
            Map<String, String> headers = new LinkedHashMap<>();
            headers.put("User-Agent", CnMediaGuard.MOBILE_UA);
            headers.put("Accept", "text/html,application/xhtml+xml");
            try (Response resp = tx.open(current, headers, cancelled)) {
                int st = resp.status();
                checkRateLimit(resp);
                if (st >= 300 && st < 400) {
                    String loc = resp.header("Location");
                    if (loc == null || loc.trim().isEmpty()) {
                        throw new CnMediaError(Code.SHORT_RESOLVE_FAILED, "短链接没有跳转到可识别的作品页面。");
                    }
                    String next;
                    try {
                        next = u.resolve(loc.trim()).toString();
                    } catch (IllegalArgumentException e) {
                        throw new CnMediaError(Code.BLOCKED_HOST, "短链接跳转地址无效。");
                    }
                    URI nu = CnMediaGuard.parseSafeUri(next);
                    if (nu == null || !"https".equalsIgnoreCase(nu.getScheme())
                            || !CnMediaGuard.isAllowedPageHost(shortRef.site, nu.getHost())) {
                        throw new CnMediaError(Code.BLOCKED_HOST, "短链接跳转到了不受支持的地址，已停止识别。");
                    }
                    // For Xiaohongshu, stop immediately if redirected to login page
                    if (shortRef.site == Site.XIAOHONGSHU) {
                        String np = nu.getRawPath() == null ? "" : nu.getRawPath();
                        if (np.startsWith("/login") || np.startsWith("/website-login")) {
                            throw new CnMediaError(Code.LOGIN_REQUIRED, "该小红书笔记需要登录后才能查看。");
                        }
                    }
                    PostRef resolved = recognize(next);
                    if (resolved != null && !resolved.isShort && resolved.site == shortRef.site) {
                        return resolved;
                    }
                    current = next;
                    continue;
                }
                if (st == 401 || st == 403) {
                    throw new CnMediaError(Code.PAGE_ACCESS, shortRef.site.label + "分享链接访问受限。");
                }
                if (st == 404 || st == 410) {
                    throw new CnMediaError(Code.NOT_FOUND, shortRef.site.label + "作品不存在或已移除。");
                }
                throw new CnMediaError(Code.SHORT_RESOLVE_FAILED, "短链接没有跳转到可识别的作品页面，请复制完整链接。");
            } catch (IOException e) {
                checkCancelled(cancelled);
                throw new CnMediaError(Code.NETWORK_ERROR, "无法展开短链接，请检查网络后重试。");
            }
        }
        throw new CnMediaError(Code.SHORT_RESOLVE_FAILED, "短链接跳转次数过多，请复制完整链接。");
    }

    // -----------------------------------------------------------------------
    // 3. Plan (immutable snapshot shared between confirmation & submission)
    // -----------------------------------------------------------------------

    /** Keep selection keys scoped to each post, even when two posts reuse the same media. */
    public static List<Set<String>> missingSelections(List<Post> posts,
            java.util.function.Predicate<DownloadEntry> blocked) {
        List<Set<String>> result = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        for (Post post : posts) {
            Set<String> selected = new LinkedHashSet<>();
            for (DownloadEntry entry : plan(post, post.selectGallery(Collections.emptySet(), null), 0).entries) {
                if (seen.add(entry.taskId) && !blocked.test(entry)) selected.add(entry.selection);
            }
            result.add(selected);
        }
        return result;
    }

    public static DownloadPlan plan(Post post, Set<String> selectedIds, int hiddenSelectedCount) {
        if (post == null || selectedIds == null || selectedIds.isEmpty()) {
            return new DownloadPlan(
                    post != null ? post.ref : null,
                    post != null ? post.displayTitle() : "",
                    post != null ? post.type : PostType.UNKNOWN,
                    Collections.emptyList(), 0, hiddenSelectedCount);
        }
        String referer = defaultReferer(post.ref.site);
        List<DownloadEntry> entries = new ArrayList<>();
        for (MediaItem item : post.items) {
            if (!selectedIds.contains(item.selection())) continue;
            if (item.candidates.isEmpty()) continue;
            String taskId = CnMediaModels.taskIdentity(post.ref.site, post.ref.postId, item, "default");
            String extHint = CnMediaGuard.pathExtension(item.candidates.get(0));
            String mimeHint = !item.mimeHint.isEmpty() ? item.mimeHint
                    : (extHint.isEmpty() ? item.kind.mimeFamily + item.kind.defaultExt.substring(1)
                        : item.kind.mimeFamily + extHint);
            String filename = CnMediaGuard.safeFileName(post.displayTitle(), item.kind, item.ordinal, mimeHint);
            entries.add(new DownloadEntry(
                    taskId, post.ref.site, post.ref.postId, item.stableId,
                    item.selection(), item.ordinal, item.kind, filename,
                    item.kind.mimeFamily, referer, item.candidates));
        }
        return new DownloadPlan(post.ref, post.displayTitle(), post.type,
                entries, entries.size(), hiddenSelectedCount);
    }

    public static String defaultReferer(Site site) {
        switch (site) {
            case DOUYIN: return "https://www.douyin.com/";
            case XIAOHONGSHU: return "https://www.xiaohongshu.com/";
            case KUAISHOU: return "https://www.kuaishou.com/";
            default: return "";
        }
    }

    /** Reconstructs the canonical HTTPS work URL from persisted non-secret RecoveryPlan fields. */
    public static String canonicalUrl(String siteKey, String postId) {
        if (siteKey == null || postId == null || postId.isEmpty()) return null;
        switch (siteKey) {
            case "douyin": return "https://www.douyin.com/video/" + postId;
            case "xiaohongshu": return "https://www.xiaohongshu.com/explore/" + postId;
            case "kuaishou": return "https://www.kuaishou.com/short-video/" + postId;
            default: return null;
        }
    }

    // -----------------------------------------------------------------------
    // 4. Douyin Parser (C1)
    // -----------------------------------------------------------------------

    private static Post resolveDouyin(PostRef ref, Transport tx, BooleanSupplier cancelled)
            throws CnMediaError {
        if (SiteAuth.provider.read(SiteAuth.Site.DY) != null) {
            try {
                String page = fetchHtml(Site.DOUYIN, "https://www.douyin.com/video/" + ref.postId,
                        CnMediaGuard.DESKTOP_UA, tx, cancelled);
                return parseDouyinHtml(ref, page, tx, cancelled);
            } catch (CnMediaError absent) {
                if (absent.code != Code.NO_DATA) throw absent;
                checkCancelled(cancelled);
            }
        }
        String shareUrl = "https://www.iesdouyin.com/share/video/" + ref.postId + "/";
        String html = fetchHtml(Site.DOUYIN, shareUrl, CnMediaGuard.MOBILE_UA, tx, cancelled);
        return parseDouyinHtml(ref, html, tx, cancelled);
    }

    @SuppressWarnings("unchecked")
    public static Post parseDouyinHtml(PostRef ref, String html, Transport tx, BooleanSupplier cancelled)
            throws CnMediaError {
        Map<String, Object> router = extractJsonAfter(html, ROUTER_DATA_RE);
        if (router == null) {
            throw new CnMediaError(Code.NO_DATA, "抖音分享页没有返回作品数据，可能已删除或设为私密。");
        }
        Map<String, Object> videoInfoRes = null;
        Object loaderObj = router.get("loaderData");
        if (loaderObj instanceof Map) {
            for (Object val : ((Map<String, Object>) loaderObj).values()) {
                if (val instanceof Map) {
                    Object res = ((Map<String, Object>) val).get("videoInfoRes");
                    if (res instanceof Map) {
                        videoInfoRes = (Map<String, Object>) res;
                        break;
                    }
                }
            }
        }
        if (videoInfoRes == null) {
            throw new CnMediaError(Code.NO_DATA, "抖音分享页没有返回作品数据，可能已删除或设为私密。");
        }
        List<Object> itemList = asList(videoInfoRes.get("item_list"));
        Map<String, Object> item = (!itemList.isEmpty() && itemList.get(0) instanceof Map)
                ? (Map<String, Object>) itemList.get(0) : null;
        if (item == null) {
            List<Object> filters = asList(videoInfoRes.get("filter_list"));
            if (!filters.isEmpty()) {
                for (Object f : filters) {
                    if (f instanceof Map) {
                        String msg = asString(((Map<String, Object>) f).get("detail_msg"));
                        if ("作品已删除".equals(msg) || "作品已移除".equals(msg)) {
                            throw new CnMediaError(Code.NOT_FOUND, "抖音作品不存在或已移除，请核对分享链接。");
                        }
                    }
                }
                throw new CnMediaError(Code.PAGE_ACCESS, "该抖音作品访问受限，无法识别。");
            }
            throw new CnMediaError(Code.NO_DATA, "抖音分享页没有返回作品数据，可能已删除或设为私密。");
        }
        String awemeId = asString(item.get("aweme_id"));
        if (!ref.postId.equals(awemeId)) {
            throw new CnMediaError(Code.ID_MISMATCH, "作品信息与链接不一致，请重新识别。");
        }

        String title = CnMediaGuard.cleanTitle(asString(item.get("desc")));
        Map<String, Object> authorMap = asMap(item.get("author"));
        String author = CnMediaGuard.cleanTitle(authorMap == null ? "" : asString(authorMap.get("nickname")));

        List<Object> images = asList(item.get("images"));
        if (!images.isEmpty()) {
            List<Object> enriched = enrichDouyinSlides(ref, images, tx, cancelled);
            return buildDouyinGallery(ref, item, title, author, enriched);
        }
        return buildDouyinVideo(ref, item, title, author, tx, cancelled);
    }

    /**
     * Enriches Douyin gallery images with live-photo {@code video} entries from the
     * public {@code slidesinfo} endpoint when the share page omits them.
     * Rate-limit (429) and cancellation propagate; all other failures degrade silently
     * to the static images already parsed from the share page.
     */
    private static List<Object> enrichDouyinSlides(PostRef ref, List<Object> images,
                                                   Transport tx, BooleanSupplier cancelled)
            throws CnMediaError {
        if (tx == null || ref == null || images == null || images.isEmpty()) return images;
        if (!DIGITS_ID.matcher(ref.postId).matches()) return images;
        for (Object obj : images) {
            Map<String, Object> img = asMap(obj);
            if (img != null && asMap(img.get("video")) != null) return images;
        }
        checkCancelled(cancelled);
        List<Object> slidesImages = fetchDouyinSlidesImages(ref.postId, tx, cancelled);
        if (slidesImages == null || slidesImages.isEmpty()) return images;
        return mergeDouyinLiveVideos(images, slidesImages);
    }

    @SuppressWarnings("unchecked")
    private static List<Object> fetchDouyinSlidesImages(String postId, Transport tx,
                                                        BooleanSupplier cancelled)
            throws CnMediaError {
        String current = "https://www.iesdouyin.com/web/api/v2/aweme/slidesinfo/?aweme_ids=%5B"
                + postId + "%5D&request_source=200";
        for (int hop = 0; hop < CnMediaModels.MAX_REDIRECTS; hop++) {
            checkCancelled(cancelled);
            URI u = CnMediaGuard.parseSafeUri(current);
            if (u == null || !"https".equalsIgnoreCase(u.getScheme())
                    || !CnMediaGuard.isAllowedPageHost(Site.DOUYIN, u.getHost())) {
                return null;
            }
            Map<String, String> headers = new LinkedHashMap<>();
            headers.put("User-Agent", CnMediaGuard.MOBILE_UA);
            headers.put("Accept", "application/json");
            headers.put("Accept-Language", "zh-CN,zh;q=0.9,en;q=0.8");
            try (Response resp = tx.open(current, headers, cancelled)) {
                int st = resp.status();
                checkRateLimit(resp);
                if (st >= 300 && st < 400) {
                    String loc = resp.header("Location");
                    if (loc == null || loc.trim().isEmpty()) return null;
                    String next = u.resolve(loc.trim()).toString();
                    URI nu = CnMediaGuard.parseSafeUri(next);
                    if (nu == null || !"https".equalsIgnoreCase(nu.getScheme())
                            || !CnMediaGuard.isAllowedPageHost(Site.DOUYIN, nu.getHost())) {
                        return null;
                    }
                    current = next;
                    continue;
                }
                if (st != 200) return null;
                String mime = CnMediaGuard.declaredMime(resp.header("Content-Type"));
                if (!"application/json".equals(mime) && !"text/json".equals(mime)) return null;
                String text = CnMediaGuard.readBoundedText(resp, CnMediaModels.HTML_LIMIT_BYTES, cancelled);
                Object parsed = parseBoundedJson(text);
                Map<String, Object> root = asMap(parsed);
                if (root == null) return null;
                List<Object> details = asList(root.get("aweme_details"));
                Map<String, Object> first = (!details.isEmpty() && details.get(0) instanceof Map)
                        ? (Map<String, Object>) details.get(0) : null;
                if (first == null || !postId.equals(asString(first.get("aweme_id")))) return null;
                List<Object> slidesImages = asList(first.get("images"));
                return slidesImages.isEmpty() ? null : slidesImages;
            } catch (CnMediaError e) {
                if (e.code == Code.RATE_LIMITED || e.code == Code.CANCELLED) throw e;
                return null;
            } catch (IOException | IllegalArgumentException e) {
                checkCancelled(cancelled);
                return null;
            }
        }
        return null;
    }

    private static List<Object> mergeDouyinLiveVideos(List<Object> images, List<Object> slidesImages) {
        boolean changed = false;
        List<Object> merged = new ArrayList<>(images.size());
        if (slidesImages.size() == images.size()) {
            for (int i = 0; i < images.size(); i++) {
                Map<String, Object> orig = asMap(images.get(i));
                Map<String, Object> slide = asMap(slidesImages.get(i));
                Map<String, Object> video = slide == null ? null : asMap(slide.get("video"));
                if (orig != null && video != null) {
                    String origUri = asString(orig.get("uri"));
                    String slideUri = asString(slide.get("uri"));
                    if (origUri.isEmpty() || slideUri.isEmpty() || origUri.equals(slideUri)) {
                        Map<String, Object> copy = new LinkedHashMap<>(orig);
                        copy.put("video", video);
                        merged.add(copy);
                        changed = true;
                        continue;
                    }
                }
                merged.add(images.get(i));
            }
            return changed ? merged : images;
        }
        Map<String, List<Map<String, Object>>> byUri = new HashMap<>();
        for (Object obj : slidesImages) {
            Map<String, Object> slide = asMap(obj);
            if (slide == null) continue;
            Map<String, Object> video = asMap(slide.get("video"));
            String uri = asString(slide.get("uri"));
            if (video != null && !uri.isEmpty()) {
                byUri.computeIfAbsent(uri, k -> new ArrayList<>()).add(video);
            }
        }
        if (byUri.isEmpty()) return images;
        for (Object obj : images) {
            Map<String, Object> orig = asMap(obj);
            if (orig != null) {
                String uri = asString(orig.get("uri"));
                List<Map<String, Object>> bucket = uri.isEmpty() ? null : byUri.get(uri);
                if (bucket != null && !bucket.isEmpty()) {
                    Map<String, Object> copy = new LinkedHashMap<>(orig);
                    copy.put("video", bucket.remove(0));
                    merged.add(copy);
                    changed = true;
                    continue;
                }
            }
            merged.add(obj);
        }
        return changed ? merged : images;
    }

    private static Post buildDouyinGallery(PostRef ref, Map<String, Object> item,
                                           String title, String author, List<Object> images)
            throws CnMediaError {
        List<MediaItem> out = new ArrayList<>();
        String cover = "";
        int found = 0;
        for (int i = 0; i < images.size(); i++) {
            Map<String, Object> img = asMap(images.get(i));
            if (img == null) continue;
            int ordinal = i + 1;
            List<String> urls = douyinImageCandidates(img);
            if (urls.isEmpty()) continue;
            String stable = stableIdFrom(asString(img.get("uri")), urls.get(0));
            if (stable == null) continue;
            found++;
            if (cover.isEmpty()) cover = urls.get(0);
            int w = asInt(img.get("width"));
            int h = asInt(img.get("height"));
            out.add(new MediaItem(stable, ordinal, MediaKind.IMAGE, "图片 " + ordinal,
                    w, h, w > 0 && h > 0 ? w + "x" + h : "", "", urls));

            Map<String, Object> liveVideo = asMap(img.get("video"));
            if (liveVideo != null) {
                Map<String, Object> playAddr = null;
                List<String> liveUrls = Collections.emptyList();
                for (String key : Arrays.asList("play_addr", "play_addr_h264")) {
                    Map<String, Object> cand = asMap(liveVideo.get(key));
                    if (cand == null) continue;
                    List<String> candUrls = filterDouyinMediaUrls(asList(cand.get("url_list")));
                    if (!candUrls.isEmpty()) {
                        playAddr = cand;
                        liveUrls = candUrls;
                        break;
                    }
                }
                if (!liveUrls.isEmpty()) {
                    String liveStable = stableIdFrom(asString(playAddr.get("uri")), liveUrls.get(0));
                    if (liveStable != null) {
                        out.add(new MediaItem(liveStable, ordinal, MediaKind.LIVE, "实况 " + ordinal,
                                0, 0, "实况视频", "video/mp4", liveUrls));
                    }
                }
            }
            if (out.size() > CnMediaModels.MAX_ITEMS) {
                throw new CnMediaError(Code.TOO_MANY, "作品媒体超过 50 项，无法识别。");
            }
        }
        if (found == 0) {
            throw new CnMediaError(Code.NO_MEDIA, "图文作品中没有找到可下载的图片。");
        }
        Map<String, Object> music = asMap(item.get("music"));
        if (music != null && !isExplicitSilentMusic(music)) {
            Map<String, Object> playUrl = asMap(music.get("play_url"));
            List<String> musicUrls = filterDouyinMediaUrls(asList(playUrl == null ? null : playUrl.get("url_list")));
            if (!musicUrls.isEmpty()) {
                String musicStable = stableIdFrom(asString(music.get("uri")), musicUrls.get(0));
                if (musicStable != null) {
                    out.add(new MediaItem(musicStable, 0, MediaKind.AUDIO, "背景音乐",
                            0, 0, "背景音乐", "audio/mpeg", musicUrls));
                }
            }
        }
        if (out.size() > CnMediaModels.MAX_ITEMS) {
            throw new CnMediaError(Code.TOO_MANY, "作品媒体超过 50 项，无法识别。");
        }
        PostRef finalRef = new PostRef(Site.DOUYIN, false, ref.postId, ref.requestUrl,
                "https://www.douyin.com/note/" + ref.postId, PostType.GALLERY, null);
        return new Post(finalRef, title, author, cover, 0L, PostType.GALLERY, out, "");
    }

    // Keep variant selection separate from failover. URLs in another representation
    // may describe different bytes even when the dimensions and codec are equal.
    private static final class VideoChoice {
        int width, height;
        long duration;
        String codec = "", variant = "";
        List<String> urls = Collections.emptyList();
        boolean sawPlaylist;

        void consider(Site site, Map<String, Object> row, String encoding, String track,
                      long ms, List<String> raw) {
            if (protectedTrack(row)) return;
            int w = dimension(row.get("width")), h = dimension(row.get("height"));
            if (w == 0 || h == 0) w = h = 0;
            // Equal ranks retain site order (including H.264 preference on XHS).
            if (!urls.isEmpty() && (long) w * h <= (long) width * height) return;
            List<String> mirrors = new ArrayList<>();
            for (int i = 0; i < Math.min(16, raw.size()) && mirrors.size() < 4; i++) {
                String url = CnMediaGuard.normalizeMediaUrl(site, raw.get(i), site == Site.XIAOHONGSHU);
                if (url == null) continue;
                String ext = CnMediaGuard.pathExtension(url);
                if ("m3u8".equals(ext) || "mpd".equals(ext)) { sawPlaylist = true; continue; }
                if (!mirrors.contains(url)) mirrors.add(url);
            }
            if (mirrors.isEmpty()) return;
            urls = mirrors;
            width = w;
            height = h;
            duration = ms;
            codec = encoding;
            variant = track;
        }

        String identity(String legacy) {
            // Ignore signed URLs and CDN order. A changed rendition must not resume
            // the previous download. Preserve old untagged single-stream identities.
            String suffix = width == 0 && variant.isEmpty() ? ""
                    : ":" + width + "x" + height + ":" + codec + ":" + variant;
            return CnMediaModels.digest16(legacy + suffix);
        }

        private static int dimension(Object raw) {
            String value = asString(raw);
            if (!value.matches("[1-9][0-9]{0,4}")) return 0;
            int n = Integer.parseInt(value);
            return n <= 16384 ? n : 0;
        }
    }

    private static boolean protectedTrack(Map<String, Object> row) {
        if (row == null) return false;
        for (String key : Arrays.asList("drm", "has_drm", "isDrm", "is_drm", "is_encrypt", "isEncrypted")) {
            Object flag = row.get(key);
            if (flag != null && !Boolean.FALSE.equals(flag) && !"0".equals(asString(flag))
                    && !"false".equalsIgnoreCase(asString(flag)) && !"".equals(flag)) return true;
        }
        return false;
    }

    private static Post buildDouyinVideo(PostRef ref, Map<String, Object> item,
                                         String title, String author,
                                         Transport tx, BooleanSupplier cancelled)
            throws CnMediaError {
        Map<String, Object> video = asMap(item.get("video"));
        if (video == null) {
            throw new CnMediaError(Code.NO_MEDIA, "抖音作品中没有找到可下载的视频。");
        }
        if (protectedTrack(video)) {
            throw new CnMediaError(Code.PAGE_ACCESS, "该视频受 DRM 保护，不支持下载。");
        }
        Map<String, Object> playAddr = asMap(video.get("play_addr"));
        VideoChoice choice = new VideoChoice();
        if (playAddr != null && !protectedTrack(playAddr)) {
            choice.consider(Site.DOUYIN, playAddr.containsKey("width") ? playAddr : video, "", "", 0,
                    stringList(asList(playAddr.get("url_list"))));
        }
        List<Object> rates = asList(video.get("bit_rate"));
        for (int i = 0; i < Math.min(32, rates.size()); i++) {
            Map<String, Object> rate = asMap(rates.get(i));
            if (rate == null || protectedTrack(rate)) continue;
            Map<String, Object> addr = asMap(rate.get("play_addr"));
            if (addr == null || protectedTrack(addr)) continue;
            String track = "rate:" + asString(rate.get("gear_name")) + ":" + asString(rate.get("bit_rate"));
            choice.consider(Site.DOUYIN, addr.containsKey("width") ? addr : rate,
                    "", track, 0, stringList(asList(addr.get("url_list"))));
        }
        List<String> candidates = new ArrayList<>();
        for (String norm : choice.urls) {
            if (norm.startsWith("https://aweme.snssdk.com/aweme/v1/playwm/?") && tx != null) {
                String resolved = resolveDouyinPlayRedirect(norm, tx, cancelled);
                if (resolved != null && !candidates.contains(resolved)) {
                    candidates.add(resolved);
                    break;
                }
            } else if (!candidates.contains(norm)) {
                candidates.add(norm);
            }
            if (candidates.size() >= 4) break;
        }
        if (candidates.isEmpty()) {
            throw new CnMediaError(Code.NO_MEDIA, "抖音分享视频暂时不可用，请重新读取。");
        }
        long durationMs = asLong(video.get("duration"));
        String cover = douyinCoverUrl(video);
        String stable = choice.identity("douyin:video:" + ref.postId);
        MediaItem entry = new MediaItem(stable, 1, MediaKind.VIDEO,
                title.isEmpty() ? "抖音视频 " + ref.postId : title,
                choice.width, choice.height,
                "公开 MP4", "video/mp4", candidates);
        PostRef finalRef = new PostRef(Site.DOUYIN, false, ref.postId, ref.requestUrl,
                "https://www.douyin.com/video/" + ref.postId, PostType.VIDEO, null);
        return new Post(finalRef, title, author, cover, durationMs, PostType.VIDEO,
                Collections.singletonList(entry), "");
    }

    private static String resolveDouyinPlayRedirect(String url, Transport tx, BooleanSupplier cancelled)
            throws CnMediaError {
        String current = url;
        for (int hop = 0; hop < CnMediaModels.MAX_REDIRECTS; hop++) {
            checkCancelled(cancelled);
            URI u = CnMediaGuard.parseSafeUri(current);
            if (u == null || !"https".equalsIgnoreCase(u.getScheme())
                    || !CnMediaGuard.isAllowedMediaHost(Site.DOUYIN, u.getHost())) {
                return null;
            }
            Map<String, String> headers = new LinkedHashMap<>();
            headers.put("User-Agent", CnMediaGuard.MOBILE_UA);
            try (Response resp = tx.open(current, headers, cancelled)) {
                int st = resp.status();
                if (st == 429) {
                    throw new CnMediaError(Code.RATE_LIMITED, "请求过于频繁，请稍后重试。",
                            CnMediaGuard.parseRetryAfterSec(resp.header("Retry-After")));
                }
                if (st >= 300 && st < 400) {
                    String loc = resp.header("Location");
                    if (loc == null || loc.trim().isEmpty()) return null;
                    String next = u.resolve(loc.trim()).toString();
                    String norm = CnMediaGuard.normalizeMediaUrl(Site.DOUYIN, next, false);
                    if (norm == null) return null;
                    current = norm;
                    continue;
                }
                if (st == 200) {
                    String mime = CnMediaGuard.declaredMime(resp.header("Content-Type"));
                    if (mime.isEmpty() || mime.startsWith("video/") || "application/octet-stream".equals(mime)) {
                        return current;
                    }
                    return null;
                }
                return null;
            } catch (IOException | IllegalArgumentException e) {
                return null;
            }
        }
        return null;
    }

    private static List<String> douyinImageCandidates(Map<String, Object> img) {
        List<String> out = new ArrayList<>();
        for (String key : Arrays.asList("origin_image", "original_image")) {
            Map<String, Object> orig = asMap(img.get(key));
            if (orig != null) {
                for (String u : filterDouyinMediaUrls(asList(orig.get("url_list")))) {
                    if (!out.contains(u)) out.add(u);
                }
            }
        }
        List<String> usable = filterDouyinMediaUrls(asList(img.get("url_list")));
        // Mirror Windows rule: prefer last JPEG variant, else last usable variant
        List<String> jpegs = new ArrayList<>();
        for (String u : usable) {
            String ext = CnMediaGuard.pathExtension(u);
            if ("jpg".equals(ext) || "jpeg".equals(ext)) jpegs.add(u);
        }
        List<String> preferred = jpegs.isEmpty() ? usable : jpegs;
        if (!preferred.isEmpty()) {
            String last = preferred.get(preferred.size() - 1);
            if (!out.contains(last)) out.add(last);
            for (int i = preferred.size() - 2; i >= 0; i--) {
                String u = preferred.get(i);
                if (!out.contains(u)) out.add(u);
            }
        }
        return out;
    }

    private static List<String> filterDouyinMediaUrls(List<Object> rawList) {
        List<String> out = new ArrayList<>();
        for (String raw : stringList(rawList)) {
            String norm = CnMediaGuard.normalizeMediaUrl(Site.DOUYIN, raw, false);
            if (norm != null && !out.contains(norm)) out.add(norm);
        }
        return out;
    }

    private static String douyinCoverUrl(Map<String, Object> video) {
        for (String field : Arrays.asList("origin_cover", "cover")) {
            Map<String, Object> obj = asMap(video.get(field));
            if (obj == null) continue;
            for (String u : filterDouyinMediaUrls(asList(obj.get("url_list")))) {
                if (u.contains("douyinpic.com") || u.contains("byteimg.com")) {
                    if (!"cover".equals(field) || !u.contains("300x400")) return u;
                }
            }
        }
        return "";
    }

    private static boolean isExplicitSilentMusic(Map<String, Object> music) {
        Object d = music.get("duration");
        if (d == null || d instanceof Boolean) return false;
        if (d instanceof Number) return ((Number) d).doubleValue() <= 0.0;
        if (d instanceof String) {
            try { return Double.parseDouble(((String) d).trim()) <= 0.0; }
            catch (NumberFormatException e) { return false; }
        }
        return false;
    }

    // -----------------------------------------------------------------------
    // 5. Xiaohongshu Parser (C2)
    // -----------------------------------------------------------------------

    private static Post resolveXiaohongshu(PostRef ref, Transport tx, BooleanSupplier cancelled)
            throws CnMediaError {
        String desktopUrl = ref.hasContext() ? ref.contextUrl : ref.canonicalUrl;
        try {
            String html = fetchHtml(Site.XIAOHONGSHU, desktopUrl, CnMediaGuard.DESKTOP_UA, tx, cancelled);
            return parseXiaohongshuHtml(ref, html);
        } catch (CnMediaError err) {
            if (err.code != Code.LOGIN_REQUIRED && err.code != Code.NO_DATA) {
                throw err;
            }
            // One bounded fallback to mobile /discovery/item/<id>
            String mobileUrl = "https://www.xiaohongshu.com/discovery/item/" + ref.postId;
            if (ref.hasContext()) {
                int q = ref.contextUrl.indexOf('?');
                if (q >= 0) mobileUrl += ref.contextUrl.substring(q);
            }
            try {
                String html = fetchHtml(Site.XIAOHONGSHU, mobileUrl, CnMediaGuard.MOBILE_UA, tx, cancelled);
                return parseXiaohongshuHtml(ref, html);
            } catch (CnMediaError fallbackErr) {
                throw err;
            }
        }
    }

    @SuppressWarnings("unchecked")
    public static Post parseXiaohongshuHtml(PostRef ref, String html) throws CnMediaError {
        Map<String, Object> state = extractJsonAfter(html, INITIAL_STATE_RE);
        if (state == null) {
            throw xhsMissingError(html, ref.hasContext());
        }
        Map<String, Object> note = null;
        Map<String, Object> noteWrap = asMap(state.get("note"));
        if (noteWrap != null) {
            Map<String, Object> detailMap = asMap(noteWrap.get("noteDetailMap"));
            if (detailMap != null) {
                Map<String, Object> entry = asMap(detailMap.get(ref.postId));
                if (entry != null) {
                    note = asMap(entry.get("note"));
                }
            }
        }
        if (note == null) {
            // Mobile /discovery/item fallback path: noteData.data.noteData
            Map<String, Object> nd = asMap(state.get("noteData"));
            Map<String, Object> data = nd == null ? null : asMap(nd.get("data"));
            if (data != null) note = asMap(data.get("noteData"));
        }
        if (note == null) {
            throw xhsMissingError(html, ref.hasContext());
        }
        for (String idKey : Arrays.asList("noteId", "id")) {
            Object declared = note.get(idKey);
            if (declared != null) {
                String ds = String.valueOf(declared);
                if (!ds.isEmpty() && !ref.postId.equals(ds)) {
                    throw new CnMediaError(Code.ID_MISMATCH, "笔记信息与链接不一致，请重新识别。");
                }
            }
        }
        String title = CnMediaGuard.cleanTitle(firstNonEmpty(asString(note.get("title")), asString(note.get("desc"))));
        Map<String, Object> user = asMap(note.get("user"));
        String author = CnMediaGuard.cleanTitle(user == null ? "" : asString(user.get("nickname")));
        String noteType = asString(note.get("type"));

        if ("video".equalsIgnoreCase(noteType)) {
            return buildXhsVideo(ref, note, title, author);
        }
        return buildXhsGallery(ref, note, title, author);
    }

    private static Post buildXhsVideo(PostRef ref, Map<String, Object> note, String title, String author)
            throws CnMediaError {
        Map<String, Object> video = asMap(note.get("video"));
        if (video == null) {
            throw new CnMediaError(Code.NO_MEDIA, "该小红书视频笔记没有返回可下载的视频。");
        }
        if (protectedTrack(video)) {
            throw new CnMediaError(Code.PAGE_ACCESS, "该视频受 DRM 保护，不支持下载。");
        }
        Map<String, Object> media = asMap(video.get("media"));
        Map<String, Object> streams = media == null ? null : asMap(media.get("stream"));
        if (streams == null) {
            throw new CnMediaError(Code.NO_MEDIA, "该小红书视频笔记没有返回视频流。");
        }
        VideoChoice choice = new VideoChoice();
        for (String codec : Arrays.asList("h264", "h265", "av1")) {
            List<Object> rows = asList(streams.get(codec));
            for (int i = 0; i < Math.min(rows.size(), 10); i++) {
                Map<String, Object> row = asMap(rows.get(i));
                if (row == null) continue;
                long ms = asLong(row.get("duration"));
                if (ms <= 0 || ms > 86_400_000L) continue;
                List<String> rowUrls = new ArrayList<>();
                rowUrls.add(asString(row.get("masterUrl")));
                List<String> backups = stringList(asList(row.get("backupUrls")));
                rowUrls.addAll(backups.subList(0, Math.min(backups.size(), 3)));
                choice.consider(Site.XIAOHONGSHU, row, codec.toUpperCase(Locale.ROOT),
                        asString(row.get("streamType")), ms, rowUrls);
            }
        }
        if (choice.urls.isEmpty()) {
            throw new CnMediaError(Code.NO_MEDIA, "未找到可用的公开 MP4 视频流。");
        }
        String stable = choice.identity("xhs:video:" + ref.postId);
        MediaItem entry = new MediaItem(stable, 1, MediaKind.VIDEO,
                title.isEmpty() ? "小红书视频 " + ref.postId : title,
                choice.width, choice.height, choice.codec + " MP4", "video/mp4", choice.urls);
        PostRef finalRef = new PostRef(Site.XIAOHONGSHU, false, ref.postId, ref.requestUrl,
                ref.canonicalUrl, PostType.VIDEO, ref.contextUrl);
        return new Post(finalRef, title, author, "", choice.duration, PostType.VIDEO,
                Collections.singletonList(entry), "");
    }

    private static Post buildXhsGallery(PostRef ref, Map<String, Object> note, String title, String author)
            throws CnMediaError {
        List<Object> images = asList(note.get("imageList"));
        if (images.isEmpty()) {
            throw new CnMediaError(Code.NO_MEDIA, "图文笔记中没有找到可下载的图片。");
        }
        List<MediaItem> out = new ArrayList<>();
        String cover = "";
        int found = 0;
        for (int i = 0; i < images.size(); i++) {
            Map<String, Object> img = asMap(images.get(i));
            if (img == null) continue;
            int ordinal = i + 1;
            List<String> urls = xhsImageCandidates(img);
            if (urls.isEmpty()) continue;
            String stable = stableIdFrom(asString(img.get("fileId")), urls.get(0));
            if (stable == null) continue;
            found++;
            if (cover.isEmpty()) cover = urls.get(0);
            int w = asInt(img.get("width"));
            int h = asInt(img.get("height"));
            out.add(new MediaItem(stable, ordinal, MediaKind.IMAGE, "图片 " + ordinal,
                    w, h, w > 0 && h > 0 ? w + "x" + h : "", "", urls));

            if (asBoolean(img.get("livePhoto"))) {
                List<String> liveUrls = xhsLiveCandidates(img);
                if (!liveUrls.isEmpty()) {
                    String liveStable = stableIdFrom(null, liveUrls.get(0));
                    if (liveStable != null) {
                        out.add(new MediaItem(liveStable, ordinal, MediaKind.LIVE, "实况 " + ordinal,
                                0, 0, "实况视频", "video/mp4", liveUrls));
                    }
                }
            }
            if (out.size() > CnMediaModels.MAX_ITEMS) {
                throw new CnMediaError(Code.TOO_MANY, "笔记媒体超过 50 项，无法识别。");
            }
        }
        if (found == 0) {
            throw new CnMediaError(Code.NO_MEDIA, "图文笔记中没有找到可下载的图片。");
        }
        PostRef finalRef = new PostRef(Site.XIAOHONGSHU, false, ref.postId, ref.requestUrl,
                ref.canonicalUrl, PostType.GALLERY, ref.contextUrl);
        return new Post(finalRef, title, author, cover, 0L, PostType.GALLERY, out, "");
    }

    private static List<String> xhsImageCandidates(Map<String, Object> img) {
        List<String> out = new ArrayList<>();
        for (String key : Arrays.asList("urlOriginal", "urlOrigin")) {
            String u = CnMediaGuard.normalizeMediaUrl(Site.XIAOHONGSHU, asString(img.get(key)), true);
            if (u != null && !out.contains(u)) out.add(u);
        }
        List<Object> infoList = asList(img.get("infoList"));
        for (Object obj : infoList) {
            Map<String, Object> v = asMap(obj);
            if (v == null) continue;
            String scene = asString(v.get("imageScene"));
            if ("ORIGINAL".equals(scene) || "WB_ORIGINAL".equals(scene)) {
                String u = CnMediaGuard.normalizeMediaUrl(Site.XIAOHONGSHU, asString(v.get("url")), true);
                if (u != null && !out.contains(u)) out.add(u);
            }
        }
        for (String key : Arrays.asList("urlDefault", "url")) {
            String u = CnMediaGuard.normalizeMediaUrl(Site.XIAOHONGSHU, asString(img.get(key)), true);
            if (u != null && !out.contains(u)) out.add(u);
        }
        for (Object obj : infoList) {
            Map<String, Object> v = asMap(obj);
            if (v == null) continue;
            String u = CnMediaGuard.normalizeMediaUrl(Site.XIAOHONGSHU, asString(v.get("url")), true);
            if (u != null && !out.contains(u)) out.add(u);
        }
        return out;
    }

    private static List<String> xhsLiveCandidates(Map<String, Object> img) {
        Map<String, Object> stream = asMap(img.get("stream"));
        if (stream == null) return Collections.emptyList();
        List<String> out = new ArrayList<>();
        for (String codec : Arrays.asList("h264", "h265")) {
            for (Object obj : asList(stream.get(codec))) {
                Map<String, Object> row = asMap(obj);
                if (row == null) continue;
                String master = CnMediaGuard.normalizeMediaUrl(Site.XIAOHONGSHU, asString(row.get("masterUrl")), true);
                if (master != null && !out.contains(master)) out.add(master);
                for (String bu : stringList(asList(row.get("backupUrls")))) {
                    String norm = CnMediaGuard.normalizeMediaUrl(Site.XIAOHONGSHU, bu, true);
                    if (norm != null && !out.contains(norm)) out.add(norm);
                }
            }
        }
        return out;
    }

    private static CnMediaError xhsMissingError(String html, boolean hasContext) {
        String lower = html == null ? "" : html.toLowerCase(Locale.ROOT);
        if (lower.contains("登录") || lower.contains("login") || lower.contains("sign in")) {
            return new CnMediaError(Code.LOGIN_REQUIRED, "该小红书笔记需要登录后才能查看。");
        }
        if (!hasContext && (lower.contains("xsec_token") || lower.contains("xsec_source")
                || lower.contains("分享参数"))) {
            return new CnMediaError(Code.CONTEXT_REQUIRED, "该笔记需要分享参数，请重新粘贴完整链接后重试。");
        }
        return new CnMediaError(Code.NO_DATA, "小红书笔记没有返回内容，可能已删除或设为私密。");
    }

    // -----------------------------------------------------------------------
    // 6. Kuaishou Parser (C3)
    // -----------------------------------------------------------------------

    private static Post resolveKuaishou(PostRef ref, Transport tx, BooleanSupplier cancelled)
            throws CnMediaError {
        if (SiteAuth.provider.read(SiteAuth.Site.KS) != null) {
            try {
                String page = fetchHtml(Site.KUAISHOU, "https://www.kuaishou.com/short-video/" + ref.postId,
                        CnMediaGuard.DESKTOP_UA, tx, cancelled);
                return parseKuaishouHtml(ref, page);
            } catch (CnMediaError absent) {
                if (absent.code != Code.NO_DATA) throw absent;
                checkCancelled(cancelled);
            }
        }
        String shareUrl = "https://m.gifshow.com/fw/photo/" + ref.postId;
        CnMediaError last = null;
        for (int attempt = 0; attempt < 2; attempt++) {
            try {
                String html = fetchHtml(Site.KUAISHOU, shareUrl, CnMediaGuard.MOBILE_UA, tx, cancelled);
                return parseKuaishouHtml(ref, html);
            } catch (CnMediaError err) {
                if (err.code != Code.NO_DATA || attempt >= 1) throw err;
                last = err;
                try { Thread.sleep(400L); } catch (InterruptedException ie) {
                    Thread.currentThread().interrupt();
                    throw new CnMediaError(Code.CANCELLED, "已取消。");
                }
            }
        }
        throw last != null ? last : new CnMediaError(Code.NO_DATA, "快手分享页没有返回作品数据。");
    }

    @SuppressWarnings("unchecked")
    public static Post parseKuaishouHtml(PostRef ref, String html) throws CnMediaError {
        Map<String, Object> state = extractJsonAfter(html, INIT_STATE_RE);
        if (state == null) state = extractJsonAfter(html, Pattern.compile("window\\.__APOLLO_STATE__\\s*=\\s*"));
        if (state == null) {
            throw isKuaishouChallenge(html)
                    ? new CnMediaError(Code.CAPTCHA_REQUIRED, "该快手页面要求登录或人机验证，无法识别。")
                    : new CnMediaError(Code.NO_DATA, "快手分享页没有返回作品数据，可能已删除或设为私密。");
        }
        List<Map<String, Object>> photos = new ArrayList<>();
        for (Object val : state.values()) {
            Map<String, Object> m = asMap(val);
            if (m == null) continue;
            Map<String, Object> photo = asMap(m.get("photo"));
            if (photo != null && ksPhotoId(photo) != null) {
                photos.add(photo);
            }
        }
        if (photos.isEmpty()) {
            throw isKuaishouChallenge(html)
                    ? new CnMediaError(Code.CAPTCHA_REQUIRED, "该快手页面要求登录或人机验证，无法识别。")
                    : new CnMediaError(Code.NO_DATA, "快手分享页没有返回作品数据，可能已删除或设为私密。");
        }
        Set<String> ids = new HashSet<>();
        for (Map<String, Object> p : photos) {
            ids.add(ksPhotoId(p));
        }
        if (ids.size() > 1) {
            throw new CnMediaError(Code.CONFLICT, "快手页面包含多个不一致的作品，无法识别。");
        }
        if (!ids.contains(ref.postId) && !ksShareInfoMatches(photos.get(0), ref.postId)) {
            throw new CnMediaError(Code.ID_MISMATCH, "作品信息与链接不一致，请重新识别。");
        }
        Map<String, Object> photo = photos.size() == 1 ? photos.get(0) : selectSameIdKsPhoto(photos);
        String title = CnMediaGuard.cleanTitle(asString(photo.get("caption")));
        String author = CnMediaGuard.cleanTitle(asString(photo.get("userName")));

        AtlasInfo atlasInfo = ksAtlas(photo);
        if (atlasInfo.declared) {
            return buildKuaishouGallery(ref, title, author, atlasInfo.atlas);
        }
        if (ksHasVideoEvidence(photo)) {
            return buildKuaishouVideo(ref, title, author, photo);
        }
        throw new CnMediaError(Code.NO_MEDIA, "图文作品中未找到可下载的图片，可能已删除或不是图文。");
    }

    private static final class AtlasInfo {
        final Map<String, Object> atlas;
        final boolean declared;
        AtlasInfo(Map<String, Object> atlas, boolean declared) {
            this.atlas = atlas;
            this.declared = declared;
        }
    }

    private static AtlasInfo ksAtlas(Map<String, Object> photo) {
        for (String key : Arrays.asList("ext_params", "extParams", null)) {
            Map<String, Object> src = key == null ? photo : asMap(photo.get(key));
            if (src != null && src.containsKey("atlas")) {
                Map<String, Object> atlas = asMap(src.get("atlas"));
                return new AtlasInfo(atlas != null ? atlas : Collections.emptyMap(), true);
            }
        }
        return new AtlasInfo(Collections.emptyMap(), false);
    }

    private static Map<String, Object> selectSameIdKsPhoto(List<Map<String, Object>> photos)
            throws CnMediaError {
        List<Map<String, Object>> galleries = new ArrayList<>();
        List<String> gallerySigs = new ArrayList<>();
        List<Map<String, Object>> videos = new ArrayList<>();
        List<Map<String, Object>> unknown = new ArrayList<>();
        for (Map<String, Object> p : photos) {
            AtlasInfo ai = ksAtlas(p);
            if (ai.declared) {
                galleries.add(p);
                gallerySigs.add(ksGallerySignature(ai.atlas));
            } else if (ksHasVideoEvidence(p)) {
                videos.add(p);
            } else {
                unknown.add(p);
            }
        }
        if (!galleries.isEmpty() && !videos.isEmpty()) {
            throw new CnMediaError(Code.CONFLICT, "快手页面包含多个不一致的作品，无法识别。");
        }
        if (!galleries.isEmpty()) {
            if (new HashSet<>(gallerySigs).size() > 1) {
                throw new CnMediaError(Code.CONFLICT, "快手页面包含多个不一致的作品，无法识别。");
            }
            return galleries.get(0);
        }
        if (!videos.isEmpty()) return videos.get(0);
        return unknown.get(0);
    }

    private static String ksGallerySignature(Map<String, Object> atlas) {
        List<String> cdns = ksCdnCandidates(atlas);
        StringBuilder sb = new StringBuilder();
        for (Object raw : asList(atlas.get("list"))) {
            String path = ksDeclaredPath(raw, cdns, true);
            if (path != null) sb.append("I:").append(stripQuery(path)).append(';');
        }
        String music = ksDeclaredPath(atlas.get("music"), cdns, false);
        if (music != null) sb.append("A:").append(stripQuery(music)).append(';');
        return sb.toString();
    }

    private static Post buildKuaishouGallery(PostRef ref, String title, String author,
                                             Map<String, Object> atlas) throws CnMediaError {
        List<String> cdns = ksCdnCandidates(atlas);
        List<Object> rawList = asList(atlas.get("list"));
        List<MediaItem> out = new ArrayList<>();
        String cover = "";
        int found = 0;
        for (int i = 0; i < rawList.size(); i++) {
            String declared = ksDeclaredPath(rawList.get(i), cdns, true);
            if (declared == null) continue;
            List<String> urls = ksResolveAtlasUrls(declared, cdns);
            if (urls.isEmpty()) continue;
            String stable = ksDigest(declared);
            if (stable == null) continue;
            int ordinal = i + 1;
            found++;
            if (cover.isEmpty()) cover = urls.get(0);
            out.add(new MediaItem(stable, ordinal, MediaKind.IMAGE, "图片 " + ordinal,
                    0, 0, "", "", urls));
            if (out.size() > CnMediaModels.MAX_ITEMS) {
                throw new CnMediaError(Code.TOO_MANY, "作品媒体超过 50 项，无法识别。");
            }
        }
        if (found == 0) {
            throw new CnMediaError(Code.NO_MEDIA, "图文作品中未找到可下载的图片，可能已删除或不是图文。");
        }
        String music = ksDeclaredPath(atlas.get("music"), cdns, false);
        if (music != null) {
            List<String> musicUrls = ksResolveAtlasUrls(music, cdns);
            String musicStable = ksDigest(music);
            if (!musicUrls.isEmpty() && musicStable != null) {
                out.add(new MediaItem(musicStable, 0, MediaKind.AUDIO, "背景音乐",
                        0, 0, "背景音乐", "audio/mpeg", musicUrls));
            }
        }
        if (out.size() > CnMediaModels.MAX_ITEMS) {
            throw new CnMediaError(Code.TOO_MANY, "作品媒体超过 50 项，无法识别。");
        }
        PostRef finalRef = new PostRef(Site.KUAISHOU, false, ref.postId, ref.requestUrl,
                "https://www.kuaishou.com/short-video/" + ref.postId, PostType.GALLERY, null);
        return new Post(finalRef, title, author, cover, 0L, PostType.GALLERY, out, "");
    }

    private static Post buildKuaishouVideo(PostRef ref, String title, String author,
                                           Map<String, Object> photo) throws CnMediaError {
        if (protectedTrack(photo)) {
            throw new CnMediaError(Code.PAGE_ACCESS, "该快手视频受 DRM 保护，不支持下载。");
        }
        VideoChoice choice = new VideoChoice();
        for (Object obj : asList(photo.get("mainMvUrls"))) {
            Map<String, Object> row = asMap(obj);
            if (row != null) considerKs(choice, row, "");
        }
        choice.consider(Site.KUAISHOU, photo, "", "", 0,
                Collections.singletonList(asString(photo.get("photoUrl"))));
        choice.consider(Site.KUAISHOU, photo, "H265", "h265", 0,
                Collections.singletonList(asString(photo.get("photoH265Url"))));
        Map<String, Object> manifest = asMap(photo.get("manifest"));
        if (manifest != null && !protectedTrack(manifest)) {
            for (Object a : asList(manifest.get("adaptationSet"))) {
                Map<String, Object> am = asMap(a);
                if (am == null || protectedTrack(am) || asString(am.get("mimeType")).startsWith("audio/")) continue;
                for (Object r : asList(am.get("representation"))) {
                    Map<String, Object> rm = asMap(r);
                    if (rm != null) considerKs(choice, rm, "manifest:");
                }
            }
        }
        if (choice.urls.isEmpty()) {
            if (choice.sawPlaylist) {
                throw new CnMediaError(Code.UNSUPPORTED_STREAM, "该作品仅提供流媒体清单（HLS），首版不支持将清单保存为视频。");
            }
            throw new CnMediaError(Code.NO_MEDIA, "该快手视频没有找到可用的公开 MP4 地址。");
        }
        String cover = CnMediaGuard.normalizeMediaUrl(Site.KUAISHOU, asString(photo.get("coverUrl")), false);
        long durationMs = asLong(photo.get("duration"));
        String stable = choice.identity("kuaishou:video:" + ref.postId);
        MediaItem entry = new MediaItem(stable, 1, MediaKind.VIDEO,
                title.isEmpty() ? "快手视频 " + ref.postId : title,
                choice.width, choice.height, "公开 MP4", "video/mp4", choice.urls);
        PostRef finalRef = new PostRef(Site.KUAISHOU, false, ref.postId, ref.requestUrl,
                "https://www.kuaishou.com/short-video/" + ref.postId, PostType.VIDEO, null);
        return new Post(finalRef, title, author, cover == null ? "" : cover,
                durationMs, PostType.VIDEO, Collections.singletonList(entry), "");
    }

    private static void considerKs(VideoChoice choice, Map<String, Object> row, String prefix) {
        if (asString(row.get("mimeType")).startsWith("audio/")) return;
        List<String> mirrors = new ArrayList<>();
        mirrors.add(asString(row.get("url")));
        for (String field : Arrays.asList("backupUrl", "backupUrls")) {
            Object backup = row.get(field);
            if (backup instanceof String) mirrors.add((String) backup);
            else mirrors.addAll(stringList(asList(backup)));
        }
        choice.consider(Site.KUAISHOU, row, asString(row.get("codecs")),
                prefix + asString(row.get("id")), 0, mirrors);
    }

    private static boolean ksHasVideoEvidence(Map<String, Object> photo) {
        if (!"VIDEO".equals(asString(photo.get("photoType")))) return false;
        if (!asList(photo.get("mainMvUrls")).isEmpty()) return true;
        if (!asString(photo.get("photoUrl")).isEmpty()) return true;
        if (!asString(photo.get("photoH265Url")).isEmpty()) return true;
        Map<String, Object> manifest = asMap(photo.get("manifest"));
        if (manifest != null) {
            for (Object a : asList(manifest.get("adaptationSet"))) {
                Map<String, Object> am = asMap(a);
                if (am != null && !asList(am.get("representation")).isEmpty()) return true;
            }
        }
        return false;
    }

    private static List<String> ksCdnCandidates(Map<String, Object> atlas) {
        List<String> declared = new ArrayList<>();
        Object cdnVal = atlas.get("cdn");
        if (cdnVal instanceof String) declared.add((String) cdnVal);
        else if (cdnVal instanceof List) declared.addAll(stringList((List<Object>) cdnVal));
        for (Object obj : asList(atlas.get("cdnList"))) {
            Map<String, Object> m = asMap(obj);
            if (m != null) {
                String c = asString(m.get("cdn"));
                if (!c.isEmpty()) declared.add(c);
            }
        }
        List<String> trusted = new ArrayList<>();
        for (String raw : declared) {
            String host = raw.trim().replaceAll("^/+|/+$", "").toLowerCase(Locale.ROOT);
            if (!host.isEmpty() && CDN_HOST_RE.matcher(host).matches()
                    && CnMediaGuard.hostMatchesDomain(host, CnMediaGuard.KUAISHOU_MEDIA_DOMAINS)
                    && !trusted.contains(host)) {
                trusted.add(host);
            }
        }
        if (declared.isEmpty()) return Collections.singletonList(DEFAULT_KS_CDN);
        return trusted;
    }

    private static String ksDeclaredPath(Object value, List<String> cdns, boolean image) {
        if (value instanceof String) {
            String s = ((String) value).trim();
            return s.isEmpty() ? null : s;
        }
        Map<String, Object> m = asMap(value);
        if (m == null) return null;
        List<String> keys = image
                ? Arrays.asList("originalUrl", "originUrl", "url", "path")
                : Arrays.asList("url", "path");
        for (String k : keys) {
            String c = asString(m.get(k));
            if (!c.isEmpty() && !ksResolveAtlasUrls(c, cdns).isEmpty()) return c;
        }
        return null;
    }

    private static List<String> ksResolveAtlasUrls(String declared, List<String> cdns) {
        if (declared == null) return Collections.emptyList();
        String text = declared.trim();
        if (text.isEmpty() || text.contains("#") || text.matches(".*[\\r\\n\\t ].*")) {
            return Collections.emptyList();
        }
        String lower = text.toLowerCase(Locale.ROOT);
        if (lower.startsWith("http://") || lower.startsWith("https://")) {
            String norm = CnMediaGuard.normalizeMediaUrl(Site.KUAISHOU, text, false);
            return norm == null ? Collections.emptyList() : Collections.singletonList(norm);
        }
        if (text.startsWith("//")) return Collections.emptyList();
        int q = text.indexOf('?');
        String rawPath = q >= 0 ? text.substring(0, q) : text;
        String query = q >= 0 ? text.substring(q + 1) : "";
        String normPath = ksRelativePath(rawPath);
        if (normPath == null) return Collections.emptyList();
        if (q >= 0 && !normPath.contains(".")) return Collections.emptyList();
        List<String> out = new ArrayList<>();
        for (String cdn : cdns) {
            String url = "https://" + cdn + "/" + normPath + (q >= 0 ? "?" + query : "");
            if (CnMediaGuard.normalizeMediaUrl(Site.KUAISHOU, url, false) != null) {
                out.add(url);
            }
        }
        return out;
    }

    private static String ksRelativePath(String path) {
        String text = path.replaceAll("^/+", "");
        if (text.isEmpty() || text.contains("\\")) return null;
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (c <= 0x20 || c >= 0x7F) return null;
        }
        for (String seg : text.split("/", -1)) {
            if (seg.isEmpty() || ".".equals(seg) || "..".equals(seg)) return null;
            String dec;
            try {
                dec = URLDecoder.decode(seg, "UTF-8");
            } catch (Exception e) {
                return null;
            }
            if (dec.isEmpty() || ".".equals(dec) || "..".equals(dec)
                    || dec.contains("/") || dec.contains("\\")) {
                return null;
            }
        }
        return text;
    }

    private static String ksDigest(String declared) {
        String text = declared.trim();
        String lower = text.toLowerCase(Locale.ROOT);
        if (lower.startsWith("http://") || lower.startsWith("https://")) {
            URI u = CnMediaGuard.parseSafeUri(text);
            if (u == null) return null;
            return CnMediaModels.digest16(u.getHost().toLowerCase(Locale.ROOT) + u.getRawPath());
        }
        return CnMediaModels.digest16("atlas:" + stripQuery(text).replaceAll("^/+", ""));
    }

    private static String ksPhotoId(Map<String, Object> photo) {
        Object v = photo.get("photoId");
        if (v == null || v instanceof Boolean) return null;
        String s = String.valueOf(v);
        if (s.isEmpty() || s.length() > 128) return null;
        return s;
    }

    /** Matches alphanumeric share photoId inside photo.share_info ("userId=...&photoId=<id>"). */
    private static boolean ksShareInfoMatches(Map<String, Object> photo, String wantedId) {
        if (photo == null || wantedId == null || wantedId.isEmpty()) return false;
        String info = asString(photo.get("share_info"));
        if (info.isEmpty()) return false;
        List<String> vals = queryValues(info, "photoId");
        return vals.size() == 1 && wantedId.equals(vals.get(0));
    }

    private static boolean isKuaishouChallenge(String html) {
        if (html == null) return false;
        String lower = html.toLowerCase(Locale.ROOT);
        return lower.contains("captcha") || html.contains("人机验证") || html.contains("验证码");
    }

    // -----------------------------------------------------------------------
    // 7. Shared HTML & Bounded JSON Helpers
    // -----------------------------------------------------------------------

    private static String fetchHtml(Site site, String url, String userAgent,
                                    Transport tx, BooleanSupplier cancelled) throws CnMediaError {
        String current = url;
        for (int hop = 0; hop < CnMediaModels.MAX_REDIRECTS; hop++) {
            checkCancelled(cancelled);
            URI u = CnMediaGuard.parseSafeUri(current);
            if (u == null || !"https".equalsIgnoreCase(u.getScheme())
                    || !CnMediaGuard.isAllowedPageHost(site, u.getHost())) {
                throw new CnMediaError(Code.BLOCKED_HOST, "目标页面域名不受支持，已停止请求。");
            }
            Map<String, String> headers = new LinkedHashMap<>();
            headers.put("User-Agent", userAgent);
            headers.put("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8");
            headers.put("Accept-Language", "zh-CN,zh;q=0.9,en;q=0.8");
            try (Response resp = tx.open(current, headers, cancelled)) {
                int st = resp.status();
                checkRateLimit(resp);
                if (st >= 300 && st < 400) {
                    String loc = resp.header("Location");
                    if (loc == null || loc.trim().isEmpty()) {
                        throw new CnMediaError(Code.NO_DATA, site.label + "页面未返回有效跳转。");
                    }
                    String next = u.resolve(loc.trim()).toString();
                    URI nu = CnMediaGuard.parseSafeUri(next);
                    if (nu == null || !"https".equalsIgnoreCase(nu.getScheme())
                            || !CnMediaGuard.isAllowedPageHost(site, nu.getHost())) {
                        throw new CnMediaError(Code.BLOCKED_HOST, "页面跳转到了不受支持的域名。");
                    }
                    if (site == Site.XIAOHONGSHU) {
                        String np = nu.getRawPath() == null ? "" : nu.getRawPath();
                        if (np.startsWith("/login") || np.startsWith("/website-login")) {
                            throw new CnMediaError(Code.LOGIN_REQUIRED, "该小红书笔记需要登录后才能查看。");
                        }
                    }
                    current = next;
                    continue;
                }
                if (st == 401 || st == 403) {
                    throw new CnMediaError(Code.PAGE_ACCESS, "该" + site.label + "作品访问受限，无法识别。");
                }
                if (st == 404 || st == 410) {
                    throw new CnMediaError(Code.NOT_FOUND, site.label + "作品不存在或已移除。");
                }
                if (st != 200) {
                    throw new CnMediaError(Code.NETWORK_ERROR, "无法读取" + site.label + "页面（HTTP " + st + "）。");
                }
                if (!CnMediaGuard.isHtmlType(resp.header("Content-Type"))) {
                    throw new CnMediaError(Code.NO_DATA, site.label + "页面返回了非 HTML 内容。");
                }
                return CnMediaGuard.readBoundedText(resp, CnMediaModels.HTML_LIMIT_BYTES, cancelled);
            } catch (IOException | IllegalArgumentException e) {
                checkCancelled(cancelled);
                throw new CnMediaError(Code.NETWORK_ERROR, "无法读取" + site.label + "页面，请检查网络后重试。");
            }
        }
        throw new CnMediaError(Code.NETWORK_ERROR, site.label + "页面跳转次数过多。");
    }

    /** Extracts and parses the first balanced JSON object following marker regex. */
    @SuppressWarnings("unchecked")
    static Map<String, Object> extractJsonAfter(String text, Pattern marker) {
        if (text == null) return null;
        Matcher m = marker.matcher(text);
        if (!m.find()) return null;
        String snippet = extractBalancedObject(text, m.end());
        if (snippet == null) return null;
        Object parsed = parseBoundedJson(snippet);
        if (parsed == null) {
            // Safe token-level JS-literal fallback (outside quoted strings only)
            String sanitized = sanitizeJsLiterals(snippet);
            parsed = parseBoundedJson(sanitized);
        }
        return parsed instanceof Map ? (Map<String, Object>) parsed : null;
    }

    static String extractBalancedObject(String text, int fromIndex) {
        int start = -1;
        for (int i = fromIndex; i < text.length(); i++) {
            char c = text.charAt(i);
            if (Character.isWhitespace(c)) continue;
            if (c == '{') { start = i; break; }
            return null;
        }
        if (start < 0) return null;
        int depth = 0;
        boolean quoted = false;
        boolean escaped = false;
        for (int i = start; i < text.length(); i++) {
            char c = text.charAt(i);
            if (quoted) {
                if (escaped) escaped = false;
                else if (c == '\\') escaped = true;
                else if (c == '"') quoted = false;
                continue;
            }
            if (c == '"') quoted = true;
            else if (c == '{') {
                depth++;
                if (depth > CnMediaModels.MAX_JSON_DEPTH) return null;
            } else if (c == '}') {
                depth--;
                if (depth == 0) return text.substring(start, i + 1);
            }
        }
        return null;
    }

    /**
     * Replaces JS-only bare identifiers (undefined, NaN, Infinity, -Infinity) with null
     * ONLY outside quoted JSON strings. Never mutates text inside quotes!
     */
    static String sanitizeJsLiterals(String raw) {
        StringBuilder out = new StringBuilder(raw.length());
        boolean quoted = false;
        boolean escaped = false;
        int i = 0;
        while (i < raw.length()) {
            char c = raw.charAt(i);
            if (quoted) {
                out.append(c);
                if (escaped) escaped = false;
                else if (c == '\\') escaped = true;
                else if (c == '"') quoted = false;
                i++;
                continue;
            }
            if (c == '"') {
                quoted = true;
                out.append(c);
                i++;
                continue;
            }
            if (matchBareToken(raw, i, "undefined")) {
                out.append("null");
                i += "undefined".length();
            } else if (matchBareToken(raw, i, "NaN")) {
                out.append("null");
                i += "NaN".length();
            } else if (matchBareToken(raw, i, "-Infinity")) {
                out.append("null");
                i += "-Infinity".length();
            } else if (matchBareToken(raw, i, "Infinity")) {
                out.append("null");
                i += "Infinity".length();
            } else {
                out.append(c);
                i++;
            }
        }
        return out.toString();
    }

    private static boolean matchBareToken(String s, int pos, String token) {
        if (!s.startsWith(token, pos)) return false;
        int end = pos + token.length();
        if (pos > 0 && isIdentChar(s.charAt(pos - 1))) return false;
        if (end < s.length() && isIdentChar(s.charAt(end))) return false;
        return true;
    }

    private static boolean isIdentChar(char c) {
        return Character.isLetterOrDigit(c) || c == '_' || c == '$';
    }

    private static Object parseBoundedJson(String json) {
        try {
            return new BoundedJsonReader(json, CnMediaModels.MAX_JSON_DEPTH).parse();
        } catch (IllegalArgumentException e) {
            return null;
        }
    }

    /** Minimal bounded-depth JSON parser matching MiniJson semantics without blowing the stack. */
    private static final class BoundedJsonReader {
        private final String s;
        private final int maxDepth;
        private int i;

        BoundedJsonReader(String s, int maxDepth) {
            this.s = s;
            this.maxDepth = maxDepth;
        }

        Object parse() {
            Object v = readValue(0);
            skipWs();
            if (i != s.length()) throw new IllegalArgumentException("trailing");
            return v;
        }

        private void skipWs() {
            while (i < s.length() && Character.isWhitespace(s.charAt(i))) i++;
        }

        private Object readValue(int depth) {
            if (depth > maxDepth) throw new IllegalArgumentException("too deep");
            skipWs();
            if (i >= s.length()) throw new IllegalArgumentException("eof");
            char c = s.charAt(i);
            if (c == '{') {
                i++;
                Map<String, Object> m = new LinkedHashMap<>();
                skipWs();
                if (i < s.length() && s.charAt(i) == '}') { i++; return m; }
                while (true) {
                    skipWs();
                    String k = readString();
                    skipWs();
                    if (i >= s.length() || s.charAt(i) != ':') throw new IllegalArgumentException(":");
                    i++;
                    m.put(k, readValue(depth + 1));
                    skipWs();
                    if (i >= s.length()) throw new IllegalArgumentException("eof");
                    char sep = s.charAt(i++);
                    if (sep == '}') return m;
                    if (sep != ',') throw new IllegalArgumentException(",");
                }
            }
            if (c == '[') {
                i++;
                List<Object> list = new ArrayList<>();
                skipWs();
                if (i < s.length() && s.charAt(i) == ']') { i++; return list; }
                while (true) {
                    list.add(readValue(depth + 1));
                    skipWs();
                    if (i >= s.length()) throw new IllegalArgumentException("eof");
                    char sep = s.charAt(i++);
                    if (sep == ']') return list;
                    if (sep != ',') throw new IllegalArgumentException(",");
                }
            }
            if (c == '"') return readString();
            if (s.startsWith("true", i)) { i += 4; return Boolean.TRUE; }
            if (s.startsWith("false", i)) { i += 5; return Boolean.FALSE; }
            if (s.startsWith("null", i)) { i += 4; return null; }
            int start = i;
            if (c == '-') i++;
            while (i < s.length() && Character.isDigit(s.charAt(i))) i++;
            boolean isFloat = false;
            if (i < s.length() && s.charAt(i) == '.') {
                isFloat = true; i++;
                while (i < s.length() && Character.isDigit(s.charAt(i))) i++;
            }
            if (i < s.length() && (s.charAt(i) == 'e' || s.charAt(i) == 'E')) {
                isFloat = true; i++;
                if (i < s.length() && (s.charAt(i) == '+' || s.charAt(i) == '-')) i++;
                while (i < s.length() && Character.isDigit(s.charAt(i))) i++;
            }
            String num = s.substring(start, i);
            if (num.isEmpty() || "-".equals(num)) throw new IllegalArgumentException("num");
            return isFloat ? (Object) Double.valueOf(num) : (Object) Long.valueOf(num);
        }

        private String readString() {
            if (i >= s.length() || s.charAt(i) != '"') throw new IllegalArgumentException("str");
            i++;
            StringBuilder sb = new StringBuilder();
            while (i < s.length()) {
                char c = s.charAt(i++);
                if (c == '"') return sb.toString();
                if (c == '\\') {
                    if (i >= s.length()) throw new IllegalArgumentException("esc");
                    char e = s.charAt(i++);
                    switch (e) {
                        case '"': sb.append('"'); break;
                        case '\\': sb.append('\\'); break;
                        case '/': sb.append('/'); break;
                        case 'b': sb.append('\b'); break;
                        case 'f': sb.append('\f'); break;
                        case 'n': sb.append('\n'); break;
                        case 'r': sb.append('\r'); break;
                        case 't': sb.append('\t'); break;
                        case 'u':
                            if (i + 4 > s.length()) throw new IllegalArgumentException("u");
                            sb.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
                            i += 4;
                            break;
                        default: throw new IllegalArgumentException("bad esc");
                    }
                } else {
                    sb.append(c);
                }
            }
            throw new IllegalArgumentException("unterminated");
        }
    }

    private static void checkCancelled(BooleanSupplier cancelled) throws CnMediaError {
        if (cancelled != null && cancelled.getAsBoolean()) {
            throw new CnMediaError(Code.CANCELLED, "已取消。");
        }
    }

    private static void checkRateLimit(Response resp) throws CnMediaError {
        if (resp.status() == 429) {
            throw new CnMediaError(Code.RATE_LIMITED, "请求过于频繁，请稍后重试。",
                    CnMediaGuard.parseRetryAfterSec(resp.header("Retry-After")));
        }
    }

    private static String stableIdFrom(String declaredId, String fallbackUrl) {
        if (declaredId != null && !declaredId.isEmpty() && declaredId.length() <= 512) {
            return CnMediaModels.digest16(declaredId);
        }
        URI u = CnMediaGuard.parseSafeUri(fallbackUrl);
        if (u == null) return null;
        return CnMediaModels.digest16(u.getHost().toLowerCase(Locale.ROOT) + u.getRawPath());
    }

    private static String stripTrailingSlash(String path) {
        return (path.length() > 1 && path.endsWith("/")) ? path.substring(0, path.length() - 1) : path;
    }

    private static String stripQuery(String s) {
        int q = s.indexOf('?');
        return q >= 0 ? s.substring(0, q) : s;
    }

    private static List<String> queryValues(String rawQuery, String key) {
        if (rawQuery == null || rawQuery.isEmpty()) return Collections.emptyList();
        List<String> out = new ArrayList<>();
        for (String part : rawQuery.split("&", -1)) {
            int eq = part.indexOf('=');
            if (eq <= 0) continue;
            if (key.equals(part.substring(0, eq))) {
                out.add(part.substring(eq + 1));
            }
        }
        return out;
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> asMap(Object o) {
        return o instanceof Map ? (Map<String, Object>) o : null;
    }

    @SuppressWarnings("unchecked")
    private static List<Object> asList(Object o) {
        return o instanceof List ? (List<Object>) o : Collections.emptyList();
    }

    private static List<String> stringList(List<Object> raw) {
        if (raw == null || raw.isEmpty()) return Collections.emptyList();
        List<String> out = new ArrayList<>();
        for (Object item : raw) {
            if (item instanceof String) out.add((String) item);
        }
        return out;
    }

    private static String asString(Object o) {
        return o instanceof String ? (String) o : (o instanceof Number ? String.valueOf(o) : "");
    }

    private static int asInt(Object o) {
        return o instanceof Number ? ((Number) o).intValue() : 0;
    }

    private static long asLong(Object o) {
        return o instanceof Number ? ((Number) o).longValue() : 0L;
    }

    private static boolean asBoolean(Object o) {
        return Boolean.TRUE.equals(o);
    }

    private static String firstNonEmpty(String a, String b) {
        return (a != null && !a.isEmpty()) ? a : (b == null ? "" : b);
    }
}
