package app.link.mobile

import android.content.ActivityNotFoundException
import android.content.Context
import androidx.core.content.edit
import androidx.core.net.toUri
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancel
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.ensureActive
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.util.concurrent.ConcurrentHashMap

data class ComicChapterRow(
    val chapterId: String,
    val groupId: String,
    val title: String,
    val groupTitle: String,
    val pageCount: Int,
    val declaredTotal: Int?,
    val checked: Boolean,
    val previewed: Boolean,
    val complete: Boolean,
)

data class ComicTaskItem(
    val taskId: String,
    val title: String,
    val subtitle: String,
    val status: String,          // queued/resolving/downloading/paused/packaging/verifying/completed/partial_failed/failed/cancelled
    val statusText: String,
    val currentChapter: String = "",
    val completedPages: Int = 0,
    val totalPages: Int = 0,
    val failedPages: Int = 0,
    val products: List<String> = emptyList(),  // content:// URIs
    val productNames: List<String> = emptyList(),
    val failures: List<String> = emptyList(),
    val canPause: Boolean = false,
    val canResume: Boolean = false,
    val canCancel: Boolean = false,
    val canRetry: Boolean = false,
)

data class ComicDiscoverItem(
    val workId: String,
    val title: String,
    val author: String,
    val statusText: String,
    val description: String,
    val coverUrl: String?,
    val sourceId: String,
)

data class ComicUiState(
    val enabled: Boolean = true,
    val onlineEnabled: Boolean = true,
    val busy: Boolean = false,
    val pageTab: Int = 0,        // 0=发现/选话, 1=漫画任务, 2=成品库
    val browseMode: String = "update", // update / category / ranking
    val discoverItems: List<ComicDiscoverItem> = emptyList(),
    val discoverBusy: Boolean = false,
    val favoritesOpen: Boolean = false,
    val favoriteItems: List<ComicDiscoverItem> = emptyList(),
    val favoriteCount: Int = 0,
    val activeSourceId: String = "mangadex",
    val availableSources: List<Pair<String, String>> = listOf("mangadex" to "MangaDex（公开 API）"),
    val workTitle: String = "",
    val workAuthor: String = "",
    val workDescription: String = "",
    val workStatus: String = "",
    val workCoverUrl: String = "",
    val workUpdatedAt: String = "",
    val workTags: List<String> = emptyList(),
    val workSourceLabel: String = "",
    val isFavorite: Boolean = false,
    val isLocal: Boolean = false,
    val chapterTotal: Int = 0,
    val groups: List<Pair<String, String>> = emptyList(),  // groupId -> label
    val selectedGroup: String = "all",
    val sortDesc: Boolean = false,
    val filterText: String = "",
    val selectedKeys: List<String> = emptyList(),
    val undoAvailable: Boolean = false,
    val downloadedKeys: Set<String> = emptySet(),
    val canSelectUndownloaded: Boolean = false,
    val hiddenSelectedCount: Int = 0,
    val previewKey: String? = null,
    val format: String = "cbz",  // cbz / epub
    val unitMode: String = "chapter",  // chapter / selection
    val direction: String = "ltr",     // ltr / rtl
    val productCount: Int = 0,
    val sampleName: String = "",
    val sizeText: String = "待定",
    val planReady: Boolean = false,
    val planProblems: List<String> = emptyList(),
    val errorText: String = "",
    val noticeText: String = "",
    val tasks: List<ComicTaskItem> = emptyList(),
    val library: List<Triple<String, String, String>> = emptyList(),  // uri, name, ts
    val sourceHealthState: String = SourceHealth.UNKNOWN,
    val sourceHealthLabel: String = "未检测",
    val sourceCooldownSec: Int = 0,
    val sourceRecoveryHint: String = "",
    val sourceOkCount: Int = 0,
    val sourceFailCount: Int = 0,
)

internal class ComicController(
    private val context: Context,
    private val prefs: android.content.SharedPreferences,
) {
    private val mdSource = ComicMangaDex()
    private val healthTracker = SourceHealth.Tracker()
    private var book: ComicPlan.Work? = null
    private val selected = LinkedHashSet<String>()
    private var undoSnapshot: List<String>? = null
    private var previewKey: String? = null

    private val _state = MutableStateFlow(
        ComicUiState(
            enabled = prefs.getBoolean("enabled", true),
            onlineEnabled = prefs.getBoolean("onlineEnabled", true),
            browseMode = prefs.getString("comicBrowseMode", "update")
                ?.takeIf { it in setOf("update", "category", "ranking") } ?: "update",
            favoriteCount = prefs.getStringSet("favoriteWorks", emptySet())?.size ?: 0,
            format = prefs.getString("format", "cbz") ?: "cbz",
            unitMode = prefs.getString("unitMode", "chapter") ?: "chapter",
            direction = prefs.getString("direction", "ltr") ?: "ltr",
        )
    )
    val state: StateFlow<ComicUiState> = _state.asStateFlow()

    private val activeJobs = ConcurrentHashMap<String, ComicDownloadJob>()
    private val cancelFlags = ConcurrentHashMap.newKeySet<String>()
    private val jobHandles = ConcurrentHashMap<String, Job>()



    
    private val controllerScope = kotlinx.coroutines.CoroutineScope(Dispatchers.Main.immediate + kotlinx.coroutines.SupervisorJob())

    init {
        healthTracker.setDisabled(mdSource.id(), !_state.value.onlineEnabled)
        syncHealth()
        controllerScope.launch(Dispatchers.IO) {
            ComicPublishBridge.reconcilePending(context)
            refreshLibrary()
        }
    }

    private fun syncHealth() {
        val snap = healthTracker.snapshot(mdSource.id())
        val remSec = kotlin.math.ceil(snap.cooldownRemainingSec).toInt().coerceAtLeast(0)
        _state.update {
            it.copy(
                sourceHealthState = snap.state,
                sourceHealthLabel = SourceHealth.labelForState(snap.state),
                sourceCooldownSec = remSec,
                sourceRecoveryHint = snap.recoveryHint,
                sourceOkCount = snap.okCount,
                sourceFailCount = snap.failCount,
            )
        }
    }

    fun refreshSourceHealth() {
        syncHealth()
    }

    fun resetSourceCooldown() {
        healthTracker.resetCooldown(mdSource.id())
        syncHealth()
    }

    fun dispose() {
        // Mark every running local and online task in cancelFlags FIRST so IO packaging loops
        // and pre-publish checks see cancellation and abort before writing to MediaStore.
        jobHandles.keys.forEach { cancelFlags.add(it) }
        activeJobs.values.forEach { it.cancel() }
        controllerScope.cancel()
        jobHandles.clear()
    }

    // ---- settings / switches ----
    fun setEnabled(on: Boolean) {
        prefs.edit { putBoolean("enabled", on) }
        _state.update { it.copy(enabled = on, pageTab = if (!on) 2 else it.pageTab, noticeText = if (!on) "漫画新任务已关闭，已有任务与成品库保留，可随时重新开启。" else it.noticeText) }
    }
    fun setOnlineEnabled(on: Boolean) {
        prefs.edit { putBoolean("onlineEnabled", on) }
        healthTracker.setDisabled(mdSource.id(), !on)
        _state.update { it.copy(onlineEnabled = on) }
        syncHealth()
    }
    fun setPageTab(tab: Int) { _state.update { it.copy(pageTab = tab) } }
    fun setFormat(fmt: String) {
        prefs.edit { putString("format", fmt) }
        _state.update { it.copy(format = fmt) }
        recomputePlan()
    }
    fun setUnitMode(mode: String) {
        prefs.edit { putString("unitMode", mode) }
        _state.update { it.copy(unitMode = mode) }
        recomputePlan()
    }
    fun setDirection(dir: String) {
        prefs.edit { putString("direction", dir) }
        _state.update { it.copy(direction = dir) }
        recomputePlan()
    }

    // ---- local import ----
    fun importLocalTree(uri: Uri) {
        _state.update { it.copy(busy = true, errorText = "", noticeText = "") }
        controllerScope.launch {
            try {
                val imported = withContext(Dispatchers.IO) { ComicPublishBridge.importTree(context, uri, null) }
                applyBook(imported.work, isLocal = true,
                    notice = "已导入 ${imported.work.chapters.size} 个目录章节，忽略 ${imported.ignoredFiles} 个非图片文件。原图未改动。")
            } catch (e: Exception) {
                _state.update { it.copy(busy = false, errorText = "导入失败：${e.message ?: "未找到可用图片"}") }
            }
        }
    }

    // ---- discover grid (update / category / ranking) ----
    fun loadDiscover(mode: String = _state.value.browseMode) {
        prefs.edit { putString("comicBrowseMode", mode) }
        if (!_state.value.onlineEnabled) {
            _state.update { it.copy(browseMode = mode, discoverBusy = false) }
            return
        }
        val rem = healthTracker.cooldownRemaining(mdSource.id())
        if (rem > 0.0) {
            val secs = kotlin.math.ceil(rem).toInt().coerceAtLeast(1)
            syncHealth()
            _state.update { it.copy(browseMode = mode, discoverBusy = false, errorText = "来源冷却中，请等待约 ${secs} 秒后再试。") }
            return
        }
        _state.update { it.copy(browseMode = mode, discoverBusy = true, errorText = "") }
        controllerScope.launch {
            try {
                val list = withContext(Dispatchers.IO) {
                    mdSource.browse(mode, ComicSource.CancelToken())
                }
                healthTracker.recordSuccess(mdSource.id())
                syncHealth()
                _state.update {
                    it.copy(
                        discoverBusy = false,
                        discoverItems = list.map { s ->
                            ComicDiscoverItem(
                                workId = s.workId,
                                title = s.title,
                                author = s.author,
                                statusText = s.statusText,
                                description = s.description,
                                coverUrl = s.coverUrl,
                                sourceId = s.sourceId,
                            )
                        },
                    )
                }
            } catch (e: ComicSourceException) {
                healthTracker.recordFailure(mdSource.id(), e.code, null)
                syncHealth()
                _state.update { it.copy(discoverBusy = false, errorText = humanError(e.code, e.message)) }
            } catch (e: Exception) {
                healthTracker.recordFailure(mdSource.id(), "network_failed", null)
                syncHealth()
                _state.update { it.copy(discoverBusy = false, errorText = "加载发现列表失败：请检查网络连接后重试") }
            }
        }
    }

    fun selectSource(sourceId: String) {
        _state.update { it.copy(activeSourceId = sourceId) }
        if (sourceId == mdSource.id()) loadDiscover(_state.value.browseMode)
    }

    fun openDiscoverItem(item: ComicDiscoverItem) {
        searchOrOpen(item.workId)
    }

    fun clearActiveWork() {
        book = null
        selected.clear()
        undoSnapshot = null
        previewKey = null
        _state.update {
            it.copy(
                workTitle = "",
                workAuthor = "",
                workDescription = "",
                workStatus = "",
                workCoverUrl = "",
                workUpdatedAt = "",
                workTags = emptyList(),
                workSourceLabel = "",
                isFavorite = false,
                chapterTotal = 0,
                groups = emptyList(),
                selectedKeys = emptyList(),
                errorText = "",
                noticeText = "",
            )
        }
    }

    fun toggleFavorite() {
        val b = book ?: return
        val favs = prefs.getStringSet("favoriteWorks", emptySet())?.toMutableSet() ?: mutableSetOf()
        val key = "${b.sourceId}:${b.workId}"
        val nowFav = if (favs.contains(key)) {
            favs.remove(key); false
        } else {
            favs.add(key); true
        }
        prefs.edit { putStringSet("favoriteWorks", favs) }
        val metaKey = "favMeta_${key}"
        if (nowFav) {
            val meta = JSONObject()
                .put("t", b.title)
                .put("a", b.author ?: "")
                .put("c", b.coverUrl ?: "")
                .put("local", b.sourceId != mdSource.id())
            prefs.edit { putString(metaKey, meta.toString()) }
        } else {
            prefs.edit { remove(metaKey) }
        }
        _state.update {
            it.copy(
                isFavorite = nowFav,
                favoriteCount = favs.size,
                noticeText = if (nowFav) "已加入漫画收藏。" else "已取消漫画收藏。",
            )
        }
    }

    fun savedGridPosition(mode: String): IntArray {
        val idx = prefs.getInt("comicGridIdx_$mode", 0).coerceAtLeast(0)
        val off = prefs.getInt("comicGridOff_$mode", 0).coerceAtLeast(0)
        return intArrayOf(idx, off)
    }

    fun saveGridPosition(mode: String, index: Int, offset: Int) {
        if (index < 0 || offset < 0) return
        prefs.edit {
            putInt("comicGridIdx_$mode", index)
            putInt("comicGridOff_$mode", offset)
        }
    }

    /** Reads cached metadata from SharedPreferences only; never hits the network. */
    fun openFavorites() {
        val keys = prefs.getStringSet("favoriteWorks", emptySet())?.toList().orEmpty().sorted()
        val items = keys.map { key ->
            val raw = prefs.getString("favMeta_$key", null)
            val sep = key.indexOf(':')
            val sid = if (sep > 0) key.substring(0, sep) else "mangadex"
            val wid = if (sep > 0) key.substring(sep + 1) else key
            val meta = raw?.let { s -> runCatching { JSONObject(s) }.getOrNull() }
            val title = meta?.optString("t")?.takeIf { it.isNotBlank() }
                ?: if (sid == "local") "本地收藏（请从文件夹重新导入）" else "已收藏作品 · ${wid.takeLast(6)}"
            ComicDiscoverItem(
                workId = wid,
                title = title,
                author = meta?.optString("a").orEmpty(),
                statusText = if (sid == "local") "local" else "",
                description = "",
                coverUrl = meta?.optString("c")?.takeIf { it.isNotBlank() },
                sourceId = sid,
            )
        }
        _state.update { it.copy(favoritesOpen = true, favoriteItems = items) }
    }

    fun closeFavorites() {
        _state.update { it.copy(favoritesOpen = false) }
    }

    fun openFavoriteItem(item: ComicDiscoverItem) {
        if (item.sourceId != mdSource.id() || item.statusText == "local") {
            _state.update {
                it.copy(
                    favoritesOpen = false,
                    noticeText = "本地目录作品请点击右上角文件夹图标重新导入原目录。",
                )
            }
            return
        }
        closeFavorites()
        searchOrOpen(item.workId)
    }

    fun downloadSingleChapter(key: String) {
        val prev = selected.toList()
        selected.clear()
        selected.add(key)
        recomputePlan()
        startSelected()
        // Restore previous selection if still browsing detail
        selected.clear()
        selected.addAll(prev)
        recomputePlan()
    }

    // ---- online search / link ----
    fun searchOrOpen(input: String) {
        val text = input.trim()
        if (text.isEmpty()) return
        if (!_state.value.onlineEnabled) {
            _state.update { it.copy(errorText = "在线漫画来源已停用，可在上方开关重新开启。") }
            return
        }
        val rem = healthTracker.cooldownRemaining(mdSource.id())
        if (rem > 0.0) {
            val secs = kotlin.math.ceil(rem).toInt().coerceAtLeast(1)
            syncHealth()
            _state.update { it.copy(errorText = "来源冷却中，请等待约 ${secs} 秒后再试。") }
            return
        }
        val isDirectIdOrUrl = mdSource.canHandle(text) ||
            Regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$").matches(text)
        _state.update { it.copy(busy = true, errorText = "", noticeText = "") }
        controllerScope.launch {
            try {
                if (isDirectIdOrUrl) {
                    val result = withContext(Dispatchers.IO) {
                        mdSource.getCatalog(mdSourceWorkId(text), ComicSource.CancelToken())
                    }
                    healthTracker.recordSuccess(mdSource.id())
                    syncHealth()
                    applyBook(result, isLocal = false, notice = "已加载《${result.title}》目录，共 ${result.chapters.size} 话。")
                } else {
                    val list = withContext(Dispatchers.IO) {
                        mdSource.search(text, ComicSource.CancelToken())
                    }
                    healthTracker.recordSuccess(mdSource.id())
                    syncHealth()
                    clearActiveWork()
                    _state.update {
                        it.copy(
                            busy = false,
                            discoverItems = list.map { s ->
                                ComicDiscoverItem(s.workId, s.title, s.author, s.statusText, s.description, s.coverUrl, s.sourceId)
                            },
                            noticeText = "找到 ${list.size} 部作品，点击封面查看详情与章节。",
                        )
                    }
                }
            } catch (e: ComicSourceException) {
                healthTracker.recordFailure(mdSource.id(), e.code, null)
                syncHealth()
                _state.update { it.copy(busy = false, errorText = humanError(e.code, e.message)) }
            } catch (e: Exception) {
                healthTracker.recordFailure(mdSource.id(), "network_failed", null)
                syncHealth()
                _state.update { it.copy(busy = false, errorText = "网络请求失败：请检查网络连接后重试") }
            }
        }
    }

    private fun mdSourceWorkId(text: String): String {
        val m = Regex("[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}").find(text)
        return m?.value?.lowercase() ?: text.trim()
    }

    private fun humanError(code: String, raw: String?): String = when (code) {
        "no_results" -> "没有找到匹配的漫画，请更换关键词或直接粘贴作品链接。"
        "chapter_missing" -> "指定章节已不在当前目录中，请刷新目录后重新勾选。"
        "http_403" -> "来源拒绝了请求（HTTP 403），请稍后再试。"
        "http_429" -> "来源请求过于频繁（HTTP 429），请稍后重试。"
        "search_timeout", "network_failed" -> "网络连接超时或失败，请检查网络后重试。"
        "login_required" -> "该内容需要登录权限。"
        "download_forbidden" -> "该章节不支持直接下载（外部托管或无权限）。"
        else -> raw ?: "来源错误（$code）"
    }

    private fun applyBook(w: ComicPlan.Work, isLocal: Boolean, notice: String) {
        book = w
        selected.clear()
        undoSnapshot = null
        previewKey = null
        val favs = prefs.getStringSet("favoriteWorks", emptySet()) ?: emptySet()
        val isFav = favs.contains("${w.sourceId}:${w.workId}")
        _state.update {
            it.copy(
                busy = false,
                workTitle = w.title,
                workAuthor = if (w.author.isBlank()) "未知" else w.author,
                workDescription = w.description,
                workStatus = w.statusText,
                workCoverUrl = w.coverUrl ?: "",
                workUpdatedAt = w.updatedAt ?: "",
                workTags = w.tags.toList(),
                workSourceLabel = if (isLocal) "本地目录" else "MangaDex（公开 API）",
                isFavorite = isFav,
                favoriteCount = favs.size,
                isLocal = isLocal,
                chapterTotal = w.chapters.size,
                groups = w.groups.map { g -> g.groupId to g.title },
                selectedGroup = "all",
                sortDesc = false,
                filterText = "",
                selectedKeys = emptyList(),
                direction = w.direction,
                noticeText = notice,
            )
        }
        recomputePlan()
    }

    fun refreshCatalog() {
        val b = book ?: return
        if (b.sourceId != mdSource.id() || !_state.value.onlineEnabled) return
        val rem = healthTracker.cooldownRemaining(mdSource.id())
        if (rem > 0.0) {
            val secs = kotlin.math.ceil(rem).toInt().coerceAtLeast(1)
            syncHealth()
            _state.update { it.copy(errorText = "来源冷却中，请等待约 ${secs} 秒后再试。") }
            return
        }
        val oldSelected = selected.toList()
        _state.update { it.copy(busy = true) }
        controllerScope.launch {
            try {
                val fresh = withContext(Dispatchers.IO) { mdSource.getCatalog(b.workId, ComicSource.CancelToken()) }
                healthTracker.recordSuccess(mdSource.id())
                syncHealth()
                book = fresh
                val valid = fresh.chapters.map { it.key() }.toSet()
                selected.retainAll(valid)
                _state.update { it.copy(busy = false, chapterTotal = fresh.chapters.size,
                    groups = fresh.groups.map { g -> g.groupId to g.title }, noticeText = "目录已刷新，有效勾选已保留。") }
                recomputePlan()
            } catch (e: ComicSourceException) {
                healthTracker.recordFailure(mdSource.id(), e.code, null)
                syncHealth()
                _state.update { it.copy(busy = false, errorText = humanError(e.code, e.message)) }
            } catch (e: Exception) {
                healthTracker.recordFailure(mdSource.id(), "network_failed", null)
                syncHealth()
                _state.update { it.copy(busy = false, errorText = "刷新目录失败：请检查网络连接后重试") }
            }
        }
    }

    // ---- selection ----
    fun visibleChapterRows(): List<ComicChapterRow> {
        val b = book ?: return emptyList()
        val st = _state.value
        val groupTitles = b.groups.associate { it.groupId to it.title }
        var ordered = ComicPlan.defaultChapterOrder(b.chapters, b.groups)
        if (st.sortDesc) ordered = ordered.reversed()
        return ordered.filter { c ->
            (st.selectedGroup == "all" || c.groupId == st.selectedGroup) &&
                (st.filterText.isBlank() || c.title.contains(st.filterText, ignoreCase = true))
        }.map { c ->
            ComicChapterRow(c.chapterId, c.groupId, c.title, groupTitles[c.groupId] ?: c.groupId,
                c.pages.size, if (c.pages.isNotEmpty()) c.pages.size else null,
                selected.contains(c.key()), previewKey == c.key(), c.complete())
        }
    }

    fun setFilterGroup(gid: String) { _state.update { it.copy(selectedGroup = gid) }; recomputePlan() }
    fun setSortDesc(desc: Boolean) { _state.update { it.copy(sortDesc = desc) } }
    fun setFilterText(text: String) { _state.update { it.copy(filterText = text) }; recomputePlan() }

    private fun snapshot() { undoSnapshot = selected.toList() }

    fun clickTitle(key: String) {
        previewKey = key
        recomputePlan()
    }
    fun setChecked(key: String, checked: Boolean) {
        if (checked) selected.add(key) else selected.remove(key)
        _state.update { it.copy(undoAvailable = undoSnapshot != null) }
        recomputePlan()
    }
    fun toggleAllVisible() {
        val vis = visibleChapterRows().map { "${it.groupId}/${it.chapterId}" }
        if (vis.isEmpty()) return
        snapshot()
        if (selected.containsAll(vis)) selected.removeAll(vis.toSet()) else selected.addAll(vis)
        recomputePlan()
    }
    fun invertVisible() {
        val vis = visibleChapterRows().map { "${it.groupId}/${it.chapterId}" }
        snapshot()
        vis.forEach { if (!selected.remove(it)) selected.add(it) }
        recomputePlan()
    }
    fun clearSelection() {
        snapshot()
        selected.clear()
        recomputePlan()
    }
    fun undo() {
        val prev = undoSnapshot ?: return
        selected.clear()
        selected.addAll(prev)
        undoSnapshot = null
        recomputePlan()
    }
    private fun recordPublishedReceipt(b: ComicPlan.Work, chapterKey: String, uri: String, fileName: String, fmt: String) {
        val prefs = context.getSharedPreferences("linkComicPrefs", Context.MODE_PRIVATE)
        val all = prefs.getStringSet("receiptKeys", emptySet()) ?: emptySet()
        prefs.edit {
            putStringSet("receiptKeys", all + listOf(receiptToken(b, chapterKey)))
            putString("receipt:" + receiptToken(b, chapterKey), "$uri$fileName$fmt")
        }
    }

    private fun receiptToken(b: ComicPlan.Work, chapterKey: String) =
        b.sourceId + "|" + b.workId + "|" + chapterKey

    private fun downloadedKeysForBook(b: ComicPlan.Work): Set<String> {
        val prefs = context.getSharedPreferences("linkComicPrefs", Context.MODE_PRIVATE)
        val all = prefs.getStringSet("receiptKeys", emptySet()) ?: emptySet()
        val prefix = b.sourceId + "|" + b.workId + "|"
        val result = HashSet<String>()
        for (token in all) {
            if (token.startsWith(prefix)) {
                val rec = prefs.getString("receipt:$token", null) ?: continue
                val uri = rec.substringBefore('')
                val alive = try { context.contentResolver.openFileDescriptor(uri.toUri(), "r")?.use { true } == true } catch (_: Exception) { false }
                if (alive) result.add(token.removePrefix(prefix))
            }
        }
        return result
    }

    fun selectOnlyNotDownloaded() {
        val b = book ?: return
        snapshot()
        // Select all complete chapters that have no verified live publication receipt.
        val done = downloadedKeysForBook(b)
        selected.clear()
        b.chapters.filter { it.complete() && !done.contains(it.key()) }.forEach { selected.add(it.key()) }
        recomputePlan()
    }

    private fun recomputePlan() {
        val b = book
        val st = _state.value
        val rows = visibleChapterRows()
        val visKeys = rows.map { "${it.groupId}/${it.chapterId}" }.toSet()
        val hidden = selected.count { !visKeys.contains(it) }
        var planReady = false
        var productCount = 0
        var sampleName = "—"
        var sizeText = "待定"
        val problems = mutableListOf<String>()
        if (b != null && selected.isNotEmpty()) {
            try {
                val plan = ComicPlan.buildPlan(b, selected.toList(), st.format, st.unitMode,
                    null, st.direction, context.cacheDir, "rename")
                planReady = plan.units.all { it.ready } && plan.units.isNotEmpty()
                productCount = plan.units.size
                sampleName = plan.units.firstOrNull()?.filename ?: "—"
                val est = plan.units.sumOf { it.estimatedBytes }
                if (est > 0) sizeText = String.format(java.util.Locale.ROOT, "约 %.1f MB", est / 1048576.0)
                if (!planReady) problems.add("部分所选章节存在缺页、空章或损坏图片，已拦截成书。")
            } catch (e: Exception) {
                problems.add("输出计划无效：${e.message}")
            }
        }
        _state.update {
            it.copy(
                selectedKeys = selected.toList(),
                hiddenSelectedCount = hidden,
                undoAvailable = undoSnapshot != null,
                previewKey = previewKey,
                downloadedKeys = if (b != null) downloadedKeysForBook(b) else emptySet(),
                canSelectUndownloaded = b != null && b.chapters.isNotEmpty(),
                planReady = planReady,
                productCount = productCount,
                sampleName = sampleName,
                sizeText = sizeText,
                planProblems = problems,
            )
        }
    }

    // ---- task execution with Publication ----
    fun startSelected() {
        val b = book ?: return
        val st = _state.value
        if (selected.isEmpty()) {
            _state.update { it.copy(errorText = "尚未勾选任何章节。") }
            return
        }
        if (!st.isLocal && !st.onlineEnabled) {
            _state.update { it.copy(errorText = "在线来源已停用，无法开始新的下载任务。") }
            return
        }
        val taskId = java.util.UUID.randomUUID().toString().substring(0, 12)
        val isLocal = st.isLocal
        val fmt = st.format
        val unitMode = st.unitMode
        val direction = st.direction
        val keys = selected.toList()
        val stageRoot = File(context.filesDir, "comic-staging/$taskId").apply { mkdirs() }
        val item = ComicTaskItem(
            taskId = taskId, title = b.title,
            subtitle = "${keys.size} 话 · ${fmt.uppercase()}",
            status = "queued", statusText = "等待",
            canCancel = true, totalPages = 0,
        )
        _state.update { it.copy(tasks = listOf(item) + it.tasks, pageTab = 1, errorText = "") }

        val jobHandle = controllerScope.launch {
            try {
                if (isLocal) {
                    runLocalBook(taskId, b, keys, fmt, unitMode, direction, stageRoot)
                } else {
                    runOnlineBook(taskId, b, keys, fmt, unitMode, direction, stageRoot)
                }
            } finally {
                activeJobs.remove(taskId)
                cancelFlags.remove(taskId)
            }
        }
        jobHandles[taskId] = jobHandle
    }

    private suspend fun runLocalBook(taskId: String, b: ComicPlan.Work, keys: List<String>, fmt: String,
                                     unitMode: String, direction: String, stageRoot: File) {
        updateTask(taskId) { it.copy(status = "packaging", statusText = "成书中") }
        val plan = ComicPlan.buildPlan(b, keys, fmt, unitMode, null, direction, stageRoot, "rename")
        val doneUris = mutableListOf<String>()
        val doneNames = mutableListOf<String>()
        val failures = mutableListOf<String>()
        var donePages = 0
        val totalPages = plan.units.sumOf { it.pages }
        for ((idx, u) in plan.units.withIndex()) {
            if (cancelFlags.contains(taskId)) {
                updateTask(taskId) { it.copy(status = "cancelled", statusText = "已取消", canCancel = false) }
                return
            }
            updateTask(taskId) {
                it.copy(currentChapter = u.chapters.firstOrNull()?.title ?: "",
                    totalPages = totalPages, completedPages = donePages)
            }
            val stageFile = File(stageRoot, "unit-$idx.$fmt")
            try {
                if (!u.ready) throw java.io.IOException("章节缺页或损坏，已跳过")
                withContext(Dispatchers.IO) {
                    if (fmt == "cbz") ComicArchive.writeCbz(u.chapters, stageFile, { cancelFlags.contains(taskId) }, null)
                    else ComicArchive.writeEpub(u.chapters, b.title, b.author, b.language, direction, stageFile, { cancelFlags.contains(taskId) }, null)
                }
                updateTask(taskId) { it.copy(status = "verifying", statusText = "校验中") }
                kotlin.coroutines.coroutineContext.ensureActive()
                if (cancelFlags.contains(taskId)) throw CancellationException("cancelled")
                val pub = withContext(Dispatchers.IO) {
                    ComicPublishBridge.publishArchive(context, stageFile, u.filename)
                }
                doneUris.add(pub[0]); doneNames.add(pub[1])
                u.chapters.forEach { ch -> recordPublishedReceipt(b, ch.key(), pub[0], pub[1], fmt) }
                donePages += u.pages
                stageFile.delete()
            } catch (ce: CancellationException) {
                stageFile.delete()
                updateTask(taskId) { it.copy(status = "cancelled", statusText = "已取消", canCancel = false) }
                refreshLibrary()
                throw ce
            } catch (e: Exception) {
                stageFile.delete()
                if (cancelFlags.contains(taskId)) {
                    updateTask(taskId) { it.copy(status = "cancelled", statusText = "已取消", canCancel = false) }
                    refreshLibrary()
                    return
                }
                failures.add(e.message ?: "导出失败")
            }
        }
        refreshLibrary()
        val finalStatus = when {
            doneUris.isEmpty() && failures.isNotEmpty() -> "failed"
            failures.isNotEmpty() -> "partial_failed"
            else -> "completed"
        }
        val label = when (finalStatus) {
            "completed" -> "已完成"
            "partial_failed" -> "部分失败（成功章节已保留）"
            else -> "失败"
        }
        updateTask(taskId) {
            it.copy(status = finalStatus, statusText = label, completedPages = donePages, totalPages = totalPages,
                products = doneUris, productNames = doneNames, failures = failures,
                canPause = false, canResume = false, canCancel = false, canRetry = failures.isNotEmpty())
        }
    }

    private suspend fun runOnlineBook(taskId: String, b: ComicPlan.Work, keys: List<String>, fmt: String,
                                      unitMode: String, direction: String, stageRoot: File) {
        val appCache = context.cacheDir
        val outPrivate = File(stageRoot, "out").apply { mkdirs() }
        val cacheDir = File(context.filesDir, "comic-cache").apply { mkdirs() }
        val stateDir = File(stageRoot, "state").apply { mkdirs() }
        val canonicalKeys = ComicPlan.defaultChapterOrder(b.chapters, b.groups).map { it.key() }.filter { keys.contains(it) }
        val job = ComicDownloadJob(mdSource, b, canonicalKeys, fmt, unitMode, direction, outPrivate, cacheDir, stateDir) { snap ->
            val label = when (snap.status) {
                "queued" -> "等待"; "resolving" -> "解析中"; "downloading" -> "下载中"
                "paused" -> "暂停"; "packaging" -> "成书中"; "verifying" -> "校验中"
                "completed" -> "已完成"; "partial_failed" -> "部分失败"; "failed" -> "失败"
                "cancelled" -> "已取消"; else -> snap.status
            }
            updateTask(taskId) {
                it.copy(status = snap.status, statusText = label, currentChapter = snap.currentChapter,
                    completedPages = snap.completedPages, totalPages = snap.totalPages,
                    failedPages = snap.failedPages, canPause = snap.status == "downloading",
                    canResume = snap.status == "paused",
                    canCancel = snap.status !in listOf("completed", "partial_failed", "failed", "cancelled"))
            }
        }
        activeJobs[taskId] = job
        val snap = withContext(Dispatchers.IO) { job.run(); job.snapshot() }
        kotlin.coroutines.coroutineContext.ensureActive()
        if (cancelFlags.contains(taskId) || snap.status == "cancelled") {
            updateTask(taskId) { it.copy(status = "cancelled", statusText = "已取消（已保留已发布成品）", canCancel = false, canRetry = true) }
            refreshLibrary()
            return
        }
        // Publish verified job archives through Publication (IS_PENDING + rename avoidance).
        val publishedUris = mutableListOf<String>()
        val publishedNames = mutableListOf<String>()
        val recs = job.recoverRecords()
        for (p in snap.products) {
            if (cancelFlags.contains(taskId)) break
            try { kotlin.coroutines.coroutineContext.ensureActive() } catch (ce: CancellationException) { break }
            val f = File(p)
            if (!f.isFile) continue
            try {
                val pub = withContext(Dispatchers.IO) { ComicPublishBridge.publishArchive(context, f, f.name) }
                publishedUris.add(pub[0]); publishedNames.add(pub[1])
                // Strict match by receipt fileName (equals f.name) only; split comma-joined keys per chapter.
                recs.filter { it["fileName"] == f.name }.forEach { rc ->
                    val ck = rc["chapterKey"]
                    if (ck != null) ck.split(',').map { it.trim() }.filter { it.isNotEmpty() }.forEach { key ->
                        recordPublishedReceipt(b, key, pub[0], pub[1], fmt)
                    }
                }
                // Remove private staging archive after verified publication so no duplicate copies remain.
                f.delete()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                // Keep record with private path only if it still exists; user can still open from task
            }
        }
        try { stageRoot.listFiles()?.forEach { if (it.isDirectory && it.name in listOf("out", "state")) it.deleteRecursively() } } catch (_: Exception) {}
        refreshLibrary()
        val okPublish = publishedUris.isNotEmpty()
        val finalStatus = when {
            snap.status == "cancelled" -> "cancelled"
            snap.status == "completed" && okPublish -> "completed"
            (snap.status == "partial_failed" || snap.status == "completed") && okPublish -> "partial_failed"
            else -> if (snap.failures.isNotEmpty()) "failed" else snap.status
        }
        val label = when (finalStatus) {
            "completed" -> "已完成"; "partial_failed" -> "部分失败（成功章节已保存）"
            "cancelled" -> "已取消（保留已完成成品）"; else -> "失败"
        }
        updateTask(taskId) {
            it.copy(status = finalStatus, statusText = label,
                products = if (publishedUris.isNotEmpty()) publishedUris else snap.products,
                productNames = if (publishedNames.isNotEmpty()) publishedNames else emptyList(),
                failures = snap.failures, canPause = false, canResume = false, canCancel = false,
                canRetry = finalStatus in listOf("failed", "partial_failed", "cancelled"))
        }
    }

    private fun updateTask(taskId: String, transform: (ComicTaskItem) -> ComicTaskItem) {
        _state.update { st ->
            st.copy(tasks = st.tasks.map { if (it.taskId == taskId) transform(it) else it })
        }
    }

    fun pauseTask(taskId: String) { activeJobs[taskId]?.pause() }
    fun resumeTask(taskId: String) { activeJobs[taskId]?.resume() }
    fun cancelTask(taskId: String) {
        cancelFlags.add(taskId)
        activeJobs[taskId]?.cancel()
        updateTask(taskId) { it.copy(statusText = "取消中…") }
    }

    fun openProduct(uriStr: String, name: String) {
        val uri = uriStr.toUri()
        val mime = if (name.endsWith(".cbz")) "application/vnd.comicbook+zip" else "application/epub+zip"
        try {
            val intent = Intent(Intent.ACTION_VIEW)
                .setDataAndType(uri, mime)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            context.startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            try {
                // Fallback for readers that filter by generic octet-stream or zip
                context.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uri, "*/*").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
            } catch (_: RuntimeException) {
                Toast.makeText(context, "已保存到 Download/LumaComics，未找到可打开它的阅读器，可稍后再打开。", Toast.LENGTH_LONG).show()
            }
        } catch (_: RuntimeException) {
            Toast.makeText(context, "无法直接打开该成品（可能已移动或权限失效），请到 Download/LumaComics 查看。", Toast.LENGTH_LONG).show()
        }
    }

    fun refreshLibrary() {
        val items = ComicStore.allPublished(context)
        _state.update { it.copy(library = items.map { t -> Triple(t[0], t[1], t[2]) }) }
    }
}
