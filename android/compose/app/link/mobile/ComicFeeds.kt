package app.link.mobile

data class FeedField(val key: String, val title: String, val choices: Map<String, String>)
data class FeedQuery(val source: String, val mode: String, val filters: Map<String, String> = emptyMap())
internal data class FeedPage(val items: List<ComicDiscoverItem>, val more: Boolean)

internal fun comicTabs(source: String): Map<String, String> = when (source) {
    "zaimanhua" -> linkedMapOf("update" to "更新", "category" to "分类", "ranking" to "排行")
    "baozimh" -> mapOf("update" to "首页")
    "weebcentral" -> mapOf("update" to "首页", "ranking" to "人气")
    "mangadex" -> mapOf("update" to "更新", "category" to "分类", "ranking" to "关注")
    "komiic" -> mapOf("update" to "更新", "category" to "分类", "ranking" to "排行")
    else -> mapOf("update" to "更新", "ranking" to "排行")
}

internal fun FeedQuery.fields(): List<FeedField> = when {
    source == "mangadex" && mode == "category" -> listOf(
        FeedField("sort", "排序", mapOf("rating" to "高分", "latestUploadedChapter" to "最新更新", "followedCount" to "最多关注")),
        FeedField("status", "进度", mapOf("" to "全部", "ongoing" to "连载中", "completed" to "已完结", "hiatus" to "休刊", "cancelled" to "已取消")),
    )
    source == "komiic" && mode == "ranking" -> listOf(
        FeedField("period", "榜单", mapOf("MONTH_VIEWS" to "月榜", "VIEWS" to "综合榜")),
    )
    source == "komiic" && mode == "category" -> listOf(
        FeedField("sort", "排序", mapOf("DATE_UPDATED" to "最新更新", "VIEWS" to "浏览量", "FAVORITE_COUNT" to "收藏数")),
        FeedField("status", "进度", mapOf("" to "全部", "ONGOING" to "连载中", "END" to "已完结")),
        FeedField("genre", "题材", mapOf("0" to "全部", "8" to "冒险", "17" to "科幻", "4" to "校园",
            "1" to "爱情", "5" to "搞笑", "6" to "生活", "7" to "悬疑", "9" to "恐怖",
            "10" to "职场", "11" to "魔幻", "12" to "魔法", "13" to "格斗", "15" to "励志", "19" to "治愈")),
    )
    mode == "ranking" && source == "copy4000" -> listOf(
        FeedField("date", "周期", linkedMapOf("week" to "周榜", "day" to "日榜", "month" to "月榜", "total" to "总榜")),
        FeedField("audience", "频道", mapOf("male" to "男频", "female" to "女频")),
    )
    mode == "ranking" && source == "zaimanhua" -> listOf(
        FeedField("time", "周期", linkedMapOf("2" to "周榜", "0" to "日榜", "4" to "月榜", "6" to "总榜")),
        FeedField("type", "榜单", mapOf("0" to "人气", "4" to "订阅", "2" to "吐槽")),
    )
    mode == "category" && source == "zaimanhua" -> listOf(
        FeedField("sort", "排序", mapOf("1" to "最近更新", "2" to "人气优先")),
    )
    else -> emptyList()
}

private fun Any?.obj() = this as? Map<*, *> ?: error("缺少列表对象")
private fun Any?.rows() = this as? List<*> ?: error("缺少作品列表")
private fun Map<*, *>.value(key: String) = get(key)?.toString().orEmpty().trim()

internal fun ComicMangaDex.genreFields(token: ComicSource.CancelToken): List<FeedField> {
    val names = mapOf("Action" to "动作", "Adventure" to "冒险", "Comedy" to "喜剧", "Crime" to "犯罪",
        "Drama" to "剧情", "Fantasy" to "奇幻", "Historical" to "历史", "Horror" to "恐怖",
        "Mystery" to "悬疑", "Romance" to "爱情", "Sci-Fi" to "科幻", "Slice of Life" to "日常",
        "Sports" to "运动", "Thriller" to "惊悚", "Tragedy" to "悲剧", "Psychological" to "心理",
        "Superhero" to "超级英雄", "Magical Girls" to "魔法少女", "Isekai" to "异世界",
        "Mecha" to "机甲", "Wuxia" to "武侠", "Philosophical" to "哲学")
    val choices = linkedMapOf("" to "全部")
    genres(token).forEach { (id, label) -> choices[id] = names[label] ?: label }
    return listOf(FeedField("genre", "题材", choices))
}

internal fun ComicDirectSource.taxonomy(token: ComicSource.CancelToken): List<FeedField> {
    val keys = mapOf("题材" to "theme", "读者群" to "cate", "进度" to "status", "地域" to "zone")
    return api("/comic/filter/classify", token).obj()["classifyList"].rows().mapNotNull {
        val group = it.obj()
        val title = group.value("title")
        val key = keys[title] ?: return@mapNotNull null
        val values = linkedMapOf("0" to "全部")
        for (option in group["list"].rows()) {
            val id = option.obj().value("tagId").toIntOrNull() ?: continue
            val label = option.obj().value("tagName")
            if (id > 0 && label.isNotBlank()) values[id.toString()] = label
        }
        FeedField(key, title, values)
    }
}

internal fun ComicSource.SearchItem.asDiscovery(chapter: String = "", rank: Int = 0, date: String = "") =
    ComicDiscoverItem(workId, title, author, statusText, description, coverUrl, sourceId, chapter, rank, date)

internal fun ComicSource.feed(q: FeedQuery, page: Int, token: ComicSource.CancelToken): FeedPage {
    if (this !is ComicDirectSource) {
        val list = when (this) {
            is ComicMangaDex -> browsePage(q.mode, page, q.filters, token)
            is ComicKomiic -> browsePage(q.mode, page, q.filters, token)
            else -> browse(q.mode, token)
        }
        val paged = this is ComicMangaDex || this is ComicKomiic
        return FeedPage(list.mapIndexed { index, book ->
            val position = if (paged && q.mode == "ranking") (page - 1) * 24 + index + 1 else 0
            book.asDiscovery(rank = position)
        }, paged && list.size == 24)
    }
    val copy = id() == "copy4000"
    val ranking = q.mode == "ranking"
    val category = q.mode == "category"
    val size = when {
        copy -> 12
        category -> 18
        ranking -> 10
        else -> 12
    }
    val offset = (page - 1) * size
    fun param(key: String, default: String = "0") = q.filters[key] ?: default
    val paging = "limit=$size&offset=$offset&platform=3"
    val path = when {
        copy && ranking -> "/ranks?type=1&date_type=${param("date","week")}&audience_type=${param("audience","male")}&$paging"
        copy -> "/update/newest?$paging"
        category -> "/comic/filter/list?page=$page&sortType=${param("sort","1")}&theme=${param("theme")}&cate=${param("cate")}&status=${param("status")}&zone=${param("zone")}"
        ranking -> "/comic/rank/list?tag_id=0&by_time=${param("time","2")}&rank_type=${param("type")}&page=$page"
        else -> "/comic/update/list/$size/$page"
    }
    val data = api(path, token)
    val rows = when {
        copy -> data.obj()["list"]
        category -> data.obj()["comicList"]
        else -> data
    }.rows()
    val total = (data as? Map<*, *>)?.value(if (copy) "total" else "totalNum")?.toIntOrNull()
    val items = rows.mapIndexedNotNull { index, raw ->
        val row = raw.obj()
        val info = if (copy) row["comic"].obj() else row
        if (info.keys.any { it !is String }) return@mapIndexedNotNull null
        @Suppress("UNCHECKED_CAST")
        val book = card(info as Map<String, Any>)
        if (book.title.isBlank() || book.workId.isBlank()) return@mapIndexedNotNull null
        val chapter = info.value(if (copy) "last_chapter_name" else "last_update_chapter_name")
        val rank = if (ranking) row.value("sort").toIntOrNull() ?: (offset + index + 1) else 0
        val seconds = info.value("last_updatetime").toLongOrNull()
        val date = if (seconds != null && seconds in 1..9999999999L) {
            java.time.Instant.ofEpochSecond(seconds).atZone(java.time.ZoneId.systemDefault()).toLocalDate().toString()
        } else info.value("datetime_updated").take(10)
        val prior = row.value("sort_last").toIntOrNull()
        val movement = if (copy && rank > 0 && prior != null && prior > 0) prior - rank else 0
        book.asDiscovery(chapter, rank, date).copy(rankChange = movement)
    }
    check(rows.isEmpty() || items.isNotEmpty())
    return FeedPage(items, rows.isNotEmpty() && (total?.let { offset + rows.size < it } ?: (rows.size >= size)))
}
