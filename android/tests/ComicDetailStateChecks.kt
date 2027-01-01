package app.link.mobile

/** Pure-JVM state regression checks for ComicController discover-to-detail loading flow. */
fun main() {
    val item = ComicDiscoverItem(
        workId = "A1B2C3D4-E5F6-7890-ABCD-EF1234567890",
        title = "Onii-chan wa Oshimai!",
        author = "Nekotoufu",
        statusText = "连载中",
        description = "Comedy slice of life",
        coverUrl = "https://uploads.mangadex.org/covers/a1b2/cover.jpg.512.jpg",
        sourceId = "mangadex",
    )
    val normId = item.workId.lowercase()

    // 1. Tapping a discover card transitions immediately into detail preview with busy=true and catalogLoaded=false.
    val stale = ComicUiState(
        activeWorkId = "old-id",
        catalogLoaded = true,
        workTitle = "Old Work",
        workUpdatedAt = "2026-01-01",
        workTags = listOf("Action"),
        chapterTotal = 12,
        selectedKeys = listOf("lang:zh/ch1"),
        undoAvailable = true,
        planReady = true,
        errorText = "old error",
        noticeText = "old notice",
    )
    val preview = stale.withDiscoverPreview(item, normId, isFavorite = true, favoriteCount = 3)
    check(preview.busy) { "preview must show busy state immediately" }
    check(!preview.catalogLoaded) { "preview must keep catalogLoaded=false until getCatalog finishes" }
    check(preview.activeWorkId == normId) { "activeWorkId must be normalized" }
    check(preview.workTitle == item.title) { "workTitle must be populated immediately to switch to detail view" }
    check(preview.workAuthor == item.author) { "workAuthor must carry over from discover item" }
    check(preview.workCoverUrl == item.coverUrl) { "cover must carry over so it loads in parallel" }
    check(preview.isFavorite && preview.favoriteCount == 3) { "favorite metadata must carry over" }
    check(preview.chapterTotal == 0 && preview.chapterRows.isEmpty() && preview.selectedKeys.isEmpty()) {
        "stale chapter/selection state must be cleared"
    }
    check(!preview.planReady && !preview.undoAvailable && preview.workTags.isEmpty() && preview.workUpdatedAt.isEmpty()) {
        "stale plan and tags must be cleared"
    }
    check(preview.errorText.isEmpty() && preview.noticeText.isEmpty()) { "stale banners must be cleared" }

    // Blank title/author fallbacks prevent staying stuck on the discover view.
    val blankItem = item.copy(title = "   ", author = "")
    val blankPreview = ComicUiState().withDiscoverPreview(blankItem, normId, isFavorite = false, favoriteCount = 0)
    check(blankPreview.workTitle == "作品详情") { "blank title must fall back to non-empty label" }
    check(blankPreview.workAuthor == "未知") { "blank author must fall back to 未知" }

    // 2. Repeated taps on the same in-flight work are deduplicated; other works or post-failure retries proceed.
    check(shouldSkipDuplicateDetailLoad(normId, busy = true, targetWorkId = normId)) {
        "same in-flight work must be skipped instead of cancelled"
    }
    check(shouldSkipDuplicateDetailLoad(normId, busy = true, targetWorkId = item.workId)) {
        "UUID case differences must still deduplicate"
    }
    check(!shouldSkipDuplicateDetailLoad(normId, busy = true, targetWorkId = "other-work-id")) {
        "tapping a different work must be allowed"
    }
    check(!shouldSkipDuplicateDetailLoad(normId, busy = false, targetWorkId = normId)) {
        "retrying after busy=false (e.g. error) must be allowed"
    }
    check(!shouldSkipDuplicateDetailLoad(null, busy = true, targetWorkId = normId)) {
        "no in-flight detail work must allow opening"
    }

    // 3. Clearing active work (Back press) resets back to discover cleanly.
    val cleared = preview.copy(errorText = "network error").clearedWork()
    check(cleared.workTitle.isEmpty() && cleared.activeWorkId.isEmpty()) { "cleared work must return to discover" }
    check(!cleared.busy && !cleared.catalogLoaded) { "cleared work must reset busy and catalogLoaded" }
    check(cleared.errorText.isEmpty() && cleared.selectedKeys.isEmpty()) { "cleared work must clear errors and selection" }

    // 4. Library timestamp formatting stays API 29-safe and omits invalid/non-positive values.
    val utc = java.util.TimeZone.getTimeZone("UTC")
    val formatted = formatComicTimestamp("1798647483220", timeZone = utc, locale = java.util.Locale.ROOT)
    check(formatted == "2026-12-30 16:18") { "unexpected formatted timestamp: $formatted" }
    check(formatComicTimestamp("0", timeZone = utc).isEmpty()) { "0 timestamp must be omitted" }
    check(formatComicTimestamp("-100", timeZone = utc).isEmpty()) { "negative timestamp must be omitted" }
    check(formatComicTimestamp("", timeZone = utc).isEmpty()) { "blank timestamp must be omitted" }
    check(formatComicTimestamp("not-a-number", timeZone = utc).isEmpty()) { "invalid timestamp must be omitted" }
    check(formatComicTimestamp(null, timeZone = utc).isEmpty()) { "null timestamp must be omitted" }

    // 5. Product existence probe respects single-flight, debounce, and force refresh.
    check(shouldRunProductProbe(inFlight = false, lastProbeMs = 0L, nowMs = 100L, debounceMs = 800L, force = false)) {
        "initial probe must run"
    }
    check(!shouldRunProductProbe(inFlight = true, lastProbeMs = 0L, nowMs = 5000L, debounceMs = 800L, force = false)) {
        "non-forced probe must skip while in flight"
    }
    check(!shouldRunProductProbe(inFlight = false, lastProbeMs = 1000L, nowMs = 1500L, debounceMs = 800L, force = false)) {
        "non-forced probe must debounce within window"
    }
    check(shouldRunProductProbe(inFlight = false, lastProbeMs = 1000L, nowMs = 1800L, debounceMs = 800L, force = false)) {
        "non-forced probe must run after debounce window"
    }
    check(shouldRunProductProbe(inFlight = true, lastProbeMs = 1000L, nowMs = 1100L, debounceMs = 800L, force = true)) {
        "forced probe must bypass in-flight and debounce guards"
    }

    println("PASS ComicDetailStateChecks")
}
