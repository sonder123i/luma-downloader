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
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.util.concurrent.ConcurrentHashMap

data class ComicEdition(val key: String, val label: String, val available: Boolean)

data class ComicChapterRow(
    val key: String,
    val groupId: String,
    val title: String,
    val groupTitle: String,
    val detail: String,
    val complete: Boolean,
    val versions: List<ComicEdition>,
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
    val chapter: String = "",
    val rank: Int = 0,
    val date: String = "",
    val rankChange: Int = 0,
)

data class ComicUiState(
    val enabled: Boolean = true,
    val onlineEnabled: Boolean = true,
    val busy: Boolean = false,
    val pageTab: Int = 0,        // 0=发现/选话, 1=漫画任务, 2=成品库
    val feedQuery: FeedQuery? = null,
    val feedFields: List<FeedField> = emptyList(),
    val feedMore: Boolean = false,
    val feedFailed: Boolean = false,
    val browseMode: String = "update", // update / category / ranking
    val discoverItems: List<ComicDiscoverItem> = emptyList(),
    val discoverBusy: Boolean = false,
    val favoritesOpen: Boolean = false,
    val favoriteItems: List<ComicDiscoverItem> = emptyList(),
    val favoriteCount: Int = 0,
    val activeSourceId: String = "zaimanhua",
    val sourceOrder: List<String> = ComicSourcePolicy.defaults,
    val sourceTiers: Map<String, Int> = emptyMap(),
    val sourceStats: Map<String, String> = emptyMap(),
    val recommended: List<String> = emptyList(),
    val availableSources: List<Pair<String, String>> = listOf(
        "mangadex" to "MangaDex（公开 API）",
        "komiic" to "Komiic",
        "weebcentral" to "WeebCentral（英文）",
        "baozimh" to "包子漫画",
        "copy4000" to "拷贝漫画 Copy4000",
        "zaimanhua" to "再漫画",
    ),
    val activeWorkId: String = "",
    val workSourceId: String = "",
    val catalogLoaded: Boolean = false,
    val copyRestricted: Boolean = false,
    val catalogLoginRequired: Boolean = false,
    val alternateTitle: String = "",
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
    val chapterRows: List<ComicChapterRow> = emptyList(),
    val groups: List<Pair<String, String>> = emptyList(),  // groupId -> label
    val groupCounts: Map<String, Int> = emptyMap(),
    val originalLanguage: String = "",
    val systemLanguageTag: String = "",
    val selectedGroup: String = "all",
    val sortDesc: Boolean = false,
    val filterText: String = "",
    val selectedKeys: List<String> = emptyList(),
    val undoAvailable: Boolean = false,
    val downloadedKeys: Set<String> = emptySet(),
    val activeChapterStatuses: Map<String, String> = emptyMap(),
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
    val missingProductUris: Set<String> = emptySet(),
    val sourceHealthState: String = SourceHealth.UNKNOWN,
    val sourceHealthLabel: String = "未检测",
    val sourceCooldownSec: Int = 0,
    val sourceRecoveryHint: String = "",
    val sourceOkCount: Int = 0,
    val sourceFailCount: Int = 0,
)

/** Retained by the Activity's ViewModelStore across rotations and page switches. */
internal class ComicSession(app: android.app.Application) : androidx.lifecycle.AndroidViewModel(app) {
    val controller = ComicController(app, app.getSharedPreferences("linkComicPrefs", Context.MODE_PRIVATE))
    override fun onCleared() {
        controller.dispose()
        super.onCleared()
    }
}

internal class ComicController(
    private val context: Context,
    private val prefs: android.content.SharedPreferences,
) {
    private val mdSource = ComicMangaDex()
    private val komiicSource = ComicKomiic()
    private val weebCentralSource = ComicWeebCentral()
    private val baozimhSource = ComicBaozimh()
    private val sources: Map<String, ComicSource> = linkedMapOf(
        mdSource.id() to mdSource,
        komiicSource.id() to komiicSource,
        weebCentralSource.id() to weebCentralSource,
        baozimhSource.id() to baozimhSource,
        "copy4000" to ComicDirectSource.copy4000(),
        "zaimanhua" to ComicDirectSource.zaimanhua(),
    )
    private fun activeSource(): ComicSource = sources[_state.value.activeSourceId] ?: mdSource
    private fun sourceFor(id: String): ComicSource? = sources[id]
    private fun detectSource(input: String): ComicSource? = sources.values.firstOrNull { it.canHandle(input) }
    private fun onlineToken() = ComicSource.CancelToken().apply {
        requirePermission { !disposed && _state.value.onlineEnabled }
    }

    private val policy = ComicSourcePolicy(prefs.getString("sourceOrder", "").orEmpty(),
        prefs.getStringSet("hiddenSources", emptySet()).orEmpty()).apply {
        order.forEach { restore(it, prefs.getString("health.$it", "").orEmpty()) }
    }
    private val healthTracker = SourceHealth.Tracker()
    private var book: ComicPlan.Work? = null
    private var activePreview: ComicDiscoverItem? = null
    private var inFlightDetailWorkId: String? = null
    private var detailRequestGen = 0L
    private var discoverRequestGen = 0L
    private var detailToken: ComicSource.CancelToken? = null
    private var discoverToken: ComicSource.CancelToken? = null
    private var discoverDeadline: Job? = null
    private val activeTaskSignatures = java.util.concurrent.ConcurrentHashMap<String, String>()
    private val taskChapterBindings = java.util.concurrent.ConcurrentHashMap<String, Pair<String, Set<String>>>()

    private fun cancelAsync(token: ComicSource.CancelToken?) {
        val close = token?.beginCancel() ?: return
        Dispatchers.IO.dispatch(kotlin.coroutines.EmptyCoroutineContext, close)
    }

    private var detailDeadline: Job? = null
    private fun guardDetail(src: ComicSource, token: ComicSource.CancelToken, gen: Long, started: Long) {
        detailDeadline = controllerScope.launch {
            kotlinx.coroutines.delay(15_000)
            if (gen != detailRequestGen || detailToken !== token || !_state.value.busy) return@launch
            detailRequestGen++
            cancelAsync(token)
            detailToken = null
            inFlightDetailWorkId = null
            observe(src.id(), started, "network_failed")
            syncHealth()
            _state.update { it.copy(busy = false, errorText = "${src.displayName()} 响应超时，可重试或换源。") }
        }
    }

    private fun replaceDetail(token: ComicSource.CancelToken?): Long {
        detailDeadline?.cancel()
        detailRequestGen++
        cancelAsync(detailToken)
        detailToken = token
        return detailRequestGen
    }

    private fun replaceDiscover(token: ComicSource.CancelToken): Long {
        discoverDeadline?.cancel()
        discoverRequestGen++
        // A keyword search owns both the list and the foreground busy flag.
        if (discoverToken != null && discoverToken === detailToken) {
            replaceDetail(null)
            inFlightDetailWorkId = null
            _state.update { it.copy(busy = false) }
        } else {
            cancelAsync(discoverToken)
        }
        discoverToken = token
        return discoverRequestGen
    }
    private val selected = LinkedHashSet<String>()
    private var undoSnapshot: List<String>? = null
    private var previewKey: String? = null
    private var receiptProbe: Job? = null
    private var productProbeJob: Job? = null
    private var lastProductProbeMs: Long = 0L
    private var selectionRevision = 0L
    private var planJob: Job? = null
    private var rows = emptyList<List<ComicPlan.Chapter>>()
    private val choices = mutableMapOf<String, String>()
    private var catalog = emptyList<ComicChapterRow>()

    private val _state = MutableStateFlow(
        ComicUiState(
            enabled = prefs.getBoolean("enabled", true),
            onlineEnabled = prefs.getBoolean("onlineEnabled", true),
            activeSourceId = prefs.getString("activeSourceId", null)
                ?.takeIf { it in sources && policy.tier(it, false) == 0 }
                ?: policy.order.minBy { policy.tier(it, false) },
            browseMode = prefs.getString("comicBrowseMode", "update")
                ?.takeIf { it in setOf("update", "category", "ranking") } ?: "update",
            favoriteCount = prefs.getStringSet("favoriteWorks", emptySet())?.count(::visibleFavorite) ?: 0,
            format = prefs.getString("format", "cbz") ?: "cbz",
            unitMode = prefs.getString("unitMode", "chapter") ?: "chapter",
            direction = prefs.getString("direction", "ltr") ?: "ltr",
        )
    )
    val state: StateFlow<ComicUiState> = _state.asStateFlow()

    private val activeJobs = ConcurrentHashMap<String, ComicDownloadJob>()
    @Volatile private var disposed = false
    private val cancelFlags = ConcurrentHashMap.newKeySet<String>()
    private val jobHandles = ConcurrentHashMap<String, Job>()
    private val pendingRecords = ConcurrentHashMap<String, List<Map<String, String>>>()



    
    private val controllerScope = kotlinx.coroutines.CoroutineScope(Dispatchers.Main.immediate + kotlinx.coroutines.SupervisorJob())

    init {
        ComicCovers.setEnabled(_state.value.onlineEnabled)
        sources.keys.forEach { healthTracker.setDisabled(it, !_state.value.onlineEnabled) }
        syncHealth()
        controllerScope.launch {
            withContext(Dispatchers.IO) {
                ComicPublishBridge.reconcilePending(context)
                restoreStagedTasks()
            }
            refreshLibrary(force = true)
        }
    }

    private fun observe(id: String, start: Long, error: String?) {
        val elapsed = android.os.SystemClock.elapsedRealtime() - start
        policy.record(id, elapsed, error)?.let { data ->
            prefs.edit { putString("health.$id", data) }
            if (error == null) healthTracker.recordSuccess(id)
            else healthTracker.recordFailure(id, error, null)
        }
    }

    fun moveSource(id: String, delta: Int) {
        val i = policy.order.indexOf(id)
        if (i < 0 || i + delta !in policy.order.indices) return
        java.util.Collections.swap(policy.order, i, i + delta)
        prefs.edit { putString("sourceOrder", policy.order.joinToString(",")) }
        syncHealth()
    }

    fun enableSource(id: String, enabled: Boolean) {
        if (id !in sources || (!enabled && policy.hidden.size >= sources.size - 1)) return
        if (enabled) policy.hidden.remove(id) else policy.hidden.add(id)
        prefs.edit { putStringSet("hiddenSources", policy.hidden.toSet()) }
        if (!enabled && id == _state.value.activeSourceId) {
            selectSource(policy.order.minBy { policy.tier(it, healthTracker.cooldownRemaining(it) > 0) })
        } else syncHealth()
    }

    private fun syncHealth() {
        val tiers = policy.order.associateWith { policy.tier(it, healthTracker.cooldownRemaining(it) > 0) }
        val recommended = policy.order.filter { tiers[it] == 0 }
        val stats = policy.order.associateWith {
            val seconds = kotlin.math.ceil(healthTracker.cooldownRemaining(it)).toInt()
            if (seconds > 0) "冷却 ${seconds}s · " + policy.summary(it) else policy.summary(it)
        }
        val snap = healthTracker.snapshot(activeSource().id())
        val remSec = kotlin.math.ceil(snap.cooldownRemainingSec).toInt().coerceAtLeast(0)
        _state.update {
            it.copy(
                sourceOrder = policy.order.toList(), sourceTiers = tiers, sourceStats = stats,
                recommended = recommended,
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
        healthTracker.resetCooldown(activeSource().id())
        syncHealth()
    }

    fun dispose() {
        disposed = true
        // Mark every running local and online task in cancelFlags FIRST so IO packaging loops
        // and pre-publish checks see cancellation and abort before writing to MediaStore.
        jobHandles.keys.forEach { cancelFlags.add(it) }
        activeJobs.values.forEach { it.cancel() }
        replaceDetail(null)
        inFlightDetailWorkId = null
        activePreview = null
        discoverRequestGen++
        cancelAsync(discoverToken)
        controllerScope.cancel()
        jobHandles.clear()
    }

    // ---- settings / switches ----
    fun setEnabled(on: Boolean) {
        prefs.edit { putBoolean("enabled", on) }
        _state.update { it.copy(enabled = on, pageTab = if (!on) 2 else it.pageTab, noticeText = if (!on) "漫画新任务已关闭，已有任务与成品库保留，可随时重新开启。" else it.noticeText) }
    }
    fun setOnlineEnabled(on: Boolean) {
        val onlineDetail = detailToken != null
        _state.update { it.copy(onlineEnabled = on,
            discoverBusy = on && it.discoverBusy, busy = it.busy && (on || !onlineDetail)) }
        ComicCovers.setEnabled(on)
        if (!on) {
            discoverDeadline?.cancel()
            discoverRequestGen++
            cancelAsync(discoverToken)
            discoverToken = null
            if (onlineDetail) {
                replaceDetail(null)
                inFlightDetailWorkId = null
            }
        }
        activeJobs.values.forEach { applyNetworkPolicy(it) }
        prefs.edit { putBoolean("onlineEnabled", on) }
        sources.keys.forEach { healthTracker.setDisabled(it, !on) }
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
        val gen = replaceDetail(null)
        inFlightDetailWorkId = null
        activePreview = null
        _state.update { it.copy(busy = true, errorText = "", noticeText = "") }
        controllerScope.launch {
            try {
                val imported = withContext(Dispatchers.IO) { ComicPublishBridge.importTree(context, uri, null) }
                if (gen != detailRequestGen) return@launch
                applyBook(imported.work, isLocal = true,
                    notice = "已导入 ${imported.work.chapters.size} 个目录章节，忽略 ${imported.ignoredFiles} 个非图片文件。原图未改动。")
            } catch (e: Exception) {
                if (gen != detailRequestGen) return@launch
                _state.update { it.copy(busy = false, errorText = "导入失败：${e.message ?: "未找到可用图片"}") }
            }
        }
    }

    // ---- discover grid (update / category / ranking) ----
    private data class Window(val items: List<ComicDiscoverItem>, val page: Int, val more: Boolean)
    private val windows = LinkedHashMap<FeedQuery, Window>()
    private val taxonomies = mutableMapOf<String, List<FeedField>>()

    fun loadDiscover(
        mode: String = _state.value.browseMode,
        filters: Map<String, String>? = null,
        append: Boolean = false,
        refresh: Boolean = false,
    ) {
        val src = activeSource()
        val old = _state.value
        if (append && (old.feedQuery?.source != src.id() || old.discoverBusy || !old.feedMore || old.feedQuery == null || old.busy)) return
        val tab = mode.takeIf { it in comicTabs(src.id()) } ?: "update"
        val current = old.feedQuery?.takeIf { it.source == src.id() && it.mode == tab }
        val query = FeedQuery(src.id(), tab, filters ?: current?.filters ?: windows.keys.lastOrNull {
            it.source == src.id() && it.mode == tab
        }?.filters.orEmpty())
        val cached = windows[query]
        val page = if (append && cached != null) cached.page + 1 else 1
        val started = android.os.SystemClock.elapsedRealtime()
        val token = onlineToken()
        val gen = replaceDiscover(token)
        prefs.edit { putString("comicBrowseMode", tab) }
        val category = tab == "category" && query.source in setOf("zaimanhua", "mangadex")
        val taxonomy = taxonomies[query.source].orEmpty()
        val fields = query.fields() + if (category) taxonomy else emptyList()
        _state.update { it.copy(browseMode = tab, feedQuery = query, feedFields = fields,
            discoverItems = cached?.items.orEmpty(), feedMore = cached?.more == true,
            feedFailed = false, discoverBusy = false, errorText = "", noticeText = "") }
        if (!old.onlineEnabled || (!refresh && !append && cached != null)) return
        val rem = healthTracker.cooldownRemaining(src.id())
        if (rem > 0.0) {
            val secs = kotlin.math.ceil(rem).toInt().coerceAtLeast(1)
            syncHealth()
            _state.update { it.copy(feedFailed = true, discoverBusy = false, errorText = "来源冷却中，请等待约 ${secs} 秒后再试。") }
            return
        }
        _state.update { it.copy(discoverBusy = true, errorText = "") }
        // Blocking DNS and platform sockets may outlive coroutine cancellation. Retire this
        // generation on Main so the UI can retry without waiting for the old IO call to return.
        val deadline = controllerScope.launch {
            kotlinx.coroutines.delay(10_000)
            if (gen != discoverRequestGen || !_state.value.discoverBusy) return@launch
            discoverRequestGen++
            cancelAsync(token)
            discoverToken = null
            observe(src.id(), started, "network_failed")
            syncHealth()
            _state.update { it.copy(discoverBusy = false, feedFailed = true,
                errorText = "${src.displayName()} 列表加载超时，请重试或切换漫画源。") }
        }
        discoverDeadline = deadline
        controllerScope.launch {
            try {
                val (result, tags) = withContext(Dispatchers.IO) {
                    val tags = when {
                        !category || taxonomy.isNotEmpty() -> taxonomy
                        src is ComicDirectSource -> src.taxonomy(token)
                        src is ComicMangaDex -> src.genreFields(token)
                        else -> emptyList()
                    }
                    val feed = try {
                        src.feed(query, page, token)
                    } catch (e: ComicSourceException) {
                        if (!e.retryable || e.code != "network_failed") throw e
                        // Retry a transient connection failure once, inside the same
                        // deadline. A source switch or disabled online mode wins.
                        token.check()
                        kotlinx.coroutines.delay(700)
                        token.check()
                        src.feed(query, page, token)
                    }
                    feed to tags
                }
                if (gen != discoverRequestGen) return@launch
                if (category) taxonomies[query.source] = tags
                val previous = if (append) cached?.items.orEmpty() else emptyList()
                val merged = (previous + result.items).distinctBy { it.workId }
                val more = result.more && merged.size > previous.size && merged.size < 500
                windows.keys.removeAll { it.source == query.source && it.mode == tab }
                if (merged.isNotEmpty()) windows[query] = Window(merged, page, more)
                if (windows.size > 5) windows.remove(windows.keys.first())
                observe(src.id(), started, null)
                syncHealth()
                _state.update { it.copy(discoverBusy = false, discoverItems = merged,
                    feedFields = query.fields() + if (category) tags else emptyList(), feedMore = more) }
            } catch (e: ComicSourceException) {
                if (gen != discoverRequestGen) return@launch
                observe(src.id(), started, e.code)
                syncHealth()
                _state.update { it.copy(feedFailed = true, discoverBusy = false, errorText = humanError(e)) }
            } catch (e: Exception) {
                if (gen != discoverRequestGen) return@launch
                observe(src.id(), started, "network_failed")
                syncHealth()
                _state.update { it.copy(feedFailed = true, discoverBusy = false, errorText = "加载发现列表失败：请检查网络连接后重试") }
            } finally {
                deadline.cancel()
            }
        }
    }

    fun selectSource(sourceId: String) {
        if (sourceId !in sources.keys || sourceId in policy.hidden) return
        // Direct URL lookup has a different token from its discovery list.
        // Retire both before a late response can open the previous source's book.
        if (detailToken != null && _state.value.workTitle.isBlank()) {
            replaceDetail(null)
            inFlightDetailWorkId = null
            _state.update { it.copy(busy = false) }
        }
        prefs.edit { putString("activeSourceId", sourceId) }
        _state.update { it.copy(activeSourceId = sourceId, discoverItems = emptyList(), errorText = "") }
        syncHealth()
        loadDiscover(_state.value.browseMode)
    }

    fun openDiscoverItem(item: ComicDiscoverItem) {
        if (item.sourceId in policy.hidden) {
            _state.update { it.copy(errorText = "该漫画源已停用，请在漫画源管理中启用。") }
            return
        }
        val src = sourceFor(item.sourceId) ?: return
        val normId = if (src.id() == mdSource.id()) mdSourceWorkId(item.workId) else item.workId.trim()
        if (normId.isEmpty()) return
        if (!_state.value.onlineEnabled) {
            _state.update { it.copy(errorText = "在线漫画来源已停用，可在上方开关重新开启。") }
            return
        }
        val rem = healthTracker.cooldownRemaining(src.id())
        if (rem > 0.0) {
            val secs = kotlin.math.ceil(rem).toInt().coerceAtLeast(1)
            syncHealth()
            _state.update { it.copy(errorText = "来源冷却中，请等待约 ${secs} 秒后再试。") }
            return
        }
        val favs = prefs.getStringSet("favoriteWorks", emptySet()) ?: emptySet()
        val isFav = favs.contains("${item.sourceId}:${item.workId}") || favs.contains("${src.id()}:$normId")
        // Ignore repeated taps on the same in-flight work instead of cancelling and restarting it.
        if (shouldSkipDuplicateDetailLoad(inFlightDetailWorkId, _state.value.busy, "${src.id()}:$normId")) {
            if (_state.value.workTitle.isEmpty()) {
                activePreview = item
                _state.update { it.withDiscoverPreview(item, normId, isFav, favs.count(::visibleFavorite), src.displayName()) }
            }
            return
        }
        receiptProbe?.cancel()
        planJob?.cancel()
        selectionRevision++
        rows = emptyList()
        catalog = emptyList()
        choices.clear()
        book = null
        selected.clear()
        undoSnapshot = null
        previewKey = null
        activePreview = item
        inFlightDetailWorkId = "${src.id()}:$normId"
        val started = android.os.SystemClock.elapsedRealtime()
        val token = onlineToken()
        val gen = replaceDetail(token)
        guardDetail(src, token, gen, started)
        _state.update { it.withDiscoverPreview(item, normId, isFav, favs.count(::visibleFavorite), src.displayName()) }
        controllerScope.launch {
            try {
                val result = withContext(Dispatchers.IO) {
                    src.getCatalog(normId, token).requireReadableCatalog()
                }
                if (gen != detailRequestGen) return@launch
                inFlightDetailWorkId = null
                observe(src.id(), started, null)
                syncHealth()
                applyBook(result, isLocal = false, notice = "已加载《${result.title}》目录，共 ${result.chapters.size} 话。")
            } catch (e: ComicSourceException) {
                if (gen != detailRequestGen) return@launch
                inFlightDetailWorkId = null
                observe(src.id(), started, e.code)
                syncHealth()
                _state.update { it.copy(busy = false, errorText = humanError(e), copyRestricted = e.code == "copy_restricted",
                    catalogLoginRequired = e.code == "catalog_login_required") }
            } catch (e: Exception) {
                if (gen != detailRequestGen) return@launch
                inFlightDetailWorkId = null
                observe(src.id(), started, "network_failed")
                syncHealth()
                _state.update { it.copy(busy = false, errorText = "网络请求失败：请检查网络连接后重试") }
            }
        }
    }

    fun switchAndSearch(target: String) {
        val state = _state.value
        if (state.busy || state.isLocal || !state.onlineEnabled || target !in state.recommended ||
            target == state.workSourceId || state.selectedKeys.isNotEmpty()) return
        val title = (activePreview?.title ?: book?.title).orEmpty().trim()
        if (title.isBlank() || ComicSource.looksLikeLink(title) || detectSource(title) != null) {
            prepareAlternateSearch()
            return
        }
        clearActiveWork()
        prefs.edit { putString("activeSourceId", target) }
        _state.update { it.copy(activeSourceId = target, feedQuery = null, feedFields = emptyList(),
            discoverItems = emptyList(), feedMore = false, feedFailed = false, alternateTitle = title) }
        syncHealth()
        searchOrOpen(title, retainTitle = true)
    }

    fun prepareAlternateSearch() {
        val state = _state.value
        if (state.isLocal || state.busy || state.selectedKeys.isNotEmpty()) return
        val title = (activePreview?.title ?: book?.title).orEmpty().trim()
        clearActiveWork()
        _state.update { it.copy(alternateTitle = title) }
    }

    fun clearAlternateTitle() {
        _state.update { it.copy(alternateTitle = "") }
    }

    fun clearActiveWork() {
        replaceDetail(null)
        inFlightDetailWorkId = null
        activePreview = null
        receiptProbe?.cancel()
        planJob?.cancel()
        selectionRevision++
        rows = emptyList()
        catalog = emptyList()
        choices.clear()
        book = null
        selected.clear()
        undoSnapshot = null
        previewKey = null
        _state.update { it.clearedWork() }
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
                .put("local", b.sourceId == "local")
            prefs.edit { putString(metaKey, meta.toString()) }
        } else {
            prefs.edit { remove(metaKey) }
        }
        _state.update {
            it.copy(
                isFavorite = nowFav,
                favoriteCount = favs.count(::visibleFavorite),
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
    private fun visibleFavorite(key: String) = !key.startsWith("jjmhw:")

    fun openFavorites() {
        val keys = prefs.getStringSet("favoriteWorks", emptySet())?.filter(::visibleFavorite).orEmpty().sorted()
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
        if (sourceFor(item.sourceId) == null || item.statusText == "local") {
            _state.update {
                it.copy(
                    favoritesOpen = false,
                    noticeText = "本地目录作品请点击右上角文件夹图标重新导入原目录。",
                )
            }
            return
        }
        closeFavorites()
        openDiscoverItem(item)
    }

    fun downloadSingleChapter(key: String, stayOnDetail: Boolean = false) {
        if (catalog.none { it.key == key && it.complete }) return
        startKeys(listOf(key), stayOnDetail = stayOnDetail)
    }

    // ---- online search / link ----
    fun searchOrOpen(input: String, retainTitle: Boolean = false) {
        if (!retainTitle) clearAlternateTitle()
        val text = input.trim()
        if (text.isEmpty()) return
        if (!_state.value.onlineEnabled) {
            _state.update { it.copy(errorText = "在线漫画来源已停用，可在上方开关重新开启。") }
            return
        }
        val linkInput = ComicSource.looksLikeLink(text)
        val invalidAuthority = if (text.contains("://") || text.startsWith("//")) runCatching {
            val uri = java.net.URI.create(text)
            val standardPort = if (uri.scheme.equals("http", ignoreCase = true)) 80 else 443
            uri.host == null || uri.rawUserInfo != null || (uri.port != -1 && uri.port != standardPort)
        }.getOrDefault(true) else false
        val detected = if (invalidAuthority) null else detectSource(text)
        if (linkInput && detected == null) {
            _state.update { it.copy(errorText = "无法识别该漫画链接，请粘贴受支持的作品链接。") }
            return
        }
        val src = detected ?: activeSource()
        if (src.id() in policy.hidden) {
            _state.update { it.copy(errorText = "该漫画源已停用，请在漫画源管理中启用。") }
            return
        }
        val rem = healthTracker.cooldownRemaining(src.id())
        if (rem > 0.0) {
            val secs = kotlin.math.ceil(rem).toInt().coerceAtLeast(1)
            syncHealth()
            _state.update { it.copy(errorText = "来源冷却中，请等待约 ${secs} 秒后再试。") }
            return
        }
        val isDirectIdOrUrl = detected != null
        val normId = if (isDirectIdOrUrl) {
            if (src.id() == mdSource.id()) mdSourceWorkId(text) else text.trim()
        } else ""
        if (isDirectIdOrUrl) {
            if (shouldSkipDuplicateDetailLoad(inFlightDetailWorkId, _state.value.busy, "${src.id()}:$normId")) return
            val existing = _state.value.discoverItems.firstOrNull {
                it.sourceId == src.id() && (if (src.id() == mdSource.id()) mdSourceWorkId(it.workId) else it.workId.trim()) == normId
            }
            if (existing != null) {
                openDiscoverItem(existing)
                return
            }
            inFlightDetailWorkId = "${src.id()}:$normId"
            activePreview = null
        } else {
            inFlightDetailWorkId = null
            activePreview = null
        }
        val started = android.os.SystemClock.elapsedRealtime()
        val token = onlineToken()
        val listGen = if (isDirectIdOrUrl) null else replaceDiscover(token)
        val gen = replaceDetail(token)
        guardDetail(src, token, gen, started)
        fun stale() = gen != detailRequestGen || (listGen != null && listGen != discoverRequestGen)
        _state.update { it.copy(busy = true, discoverBusy = isDirectIdOrUrl && it.discoverBusy,
            activeSourceId = if (detected != null) detected.id() else it.activeSourceId,
            errorText = "", noticeText = "") }
        controllerScope.launch {
            try {
                if (isDirectIdOrUrl) {
                    val result = withContext(Dispatchers.IO) {
                        src.getCatalog(normId, token).requireReadableCatalog()
                    }
                    if (stale()) return@launch
                    inFlightDetailWorkId = null
                    observe(src.id(), started, null)
                    syncHealth()
                    applyBook(result, isLocal = false, notice = "已加载《${result.title}》目录，共 ${result.chapters.size} 话。")
                } else {
                    val (query, list) = withContext(Dispatchers.IO) {
                        // Copy titles often use traditional characters. Convert on IO, never on the UI thread.
                        val query = if (retainTitle && src.id() == "zaimanhua") {
                            try {
                                android.icu.text.Transliterator.getInstance("Traditional-Simplified")
                                    .transliterate(text)
                            } catch (_: RuntimeException) { text }
                        } else text
                        val hits = src.search(query, token)
                        query to if (retainTitle) hits.sortedByDescending {
                            it.title.trim().equals(query, ignoreCase = true)
                        } else hits
                    }
                    if (stale()) return@launch
                    observe(src.id(), started, null)
                    syncHealth()
                    clearActiveWork()
                    _state.update {
                        it.copy(
                            busy = false,
                            feedQuery = null, feedFields = emptyList(), feedMore = false, feedFailed = false,
                            discoverItems = list.distinctBy { s -> s.workId }.map { s ->
                                ComicDiscoverItem(s.workId, s.title, s.author, s.statusText, s.description, s.coverUrl, s.sourceId)
                            },
                            alternateTitle = if (retainTitle) query else it.alternateTitle,
                            noticeText = if (retainTitle && list.none { hit -> hit.title.trim().equals(query, true) })
                                "未找到完全同名作品，请核对书名和作者。"
                            else "找到 ${list.size} 部作品，点击封面查看详情与章节。",
                        )
                    }
                }
            } catch (e: ComicSourceException) {
                if (stale()) return@launch
                if (isDirectIdOrUrl) inFlightDetailWorkId = null
                observe(src.id(), started, e.code)
                syncHealth()
                _state.update { it.copy(busy = false, errorText = humanError(e)) }
            } catch (e: Exception) {
                if (stale()) return@launch
                if (isDirectIdOrUrl) inFlightDetailWorkId = null
                observe(src.id(), started, "network_failed")
                syncHealth()
                _state.update { it.copy(busy = false, errorText = "网络请求失败：请检查网络连接后重试") }
            }
        }
    }

    private fun mdSourceWorkId(text: String): String {
        val m = Regex("[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}").find(text)
        return m?.value?.lowercase() ?: text.trim()
    }

    private fun ComicPlan.Work.requireReadableCatalog(): ComicPlan.Work {
        if (chapters.isEmpty()) throw ComicSourceException(
            "no_chapters", "该源未返回可读章节，可换源搜索同名作品。", false)
        return this
    }

    private fun humanError(error: ComicSourceException): String = when (error.code) {
        "no_results" -> "没有找到匹配的漫画，请更换关键词或直接粘贴作品链接。"
        "chapter_missing" -> "指定章节已不在当前目录中，请刷新目录后重新勾选。"
        "http_403" -> "来源拒绝访问（HTTP 403），请检查访问权限或切换漫画源。"
        "http_429" -> "来源请求过于频繁（HTTP 429），请稍后重试。"
        "search_timeout", "network_failed" -> error.networkHint()
        "login_required" -> "该内容需要登录权限。"
        "download_forbidden" -> "该章节不支持直接下载（外部托管或无权限）。"
        else -> error.message ?: "来源错误（${error.code}）"
    }

    private fun systemLocaleTag(): String = try {
        val loc = context.resources.configuration.locales
        if (!loc.isEmpty) loc[0].toLanguageTag() else java.util.Locale.getDefault().toLanguageTag()
    } catch (_: Throwable) {
        java.util.Locale.getDefault().toLanguageTag()
    }

    private fun orderedGroupsFor(w: ComicPlan.Work, isLocal: Boolean): Pair<List<ComicPlan.Group>, String> {
        val sysTag = if (isLocal) "" else systemLocaleTag()
        val ordered = if (isLocal) w.groups else ComicLanguage.orderGroups(w.groups, sysTag, w.originalLanguage)
        return ordered to sysTag
    }

    private fun applyBook(w: ComicPlan.Work, isLocal: Boolean, notice: String) {
        val fallbackCover = activePreview?.coverUrl
        val fallbackAuthor = activePreview?.author
        val (orderedGroups, sysTag) = orderedGroupsFor(w, isLocal)
        book = w
        activePreview = null
        inFlightDetailWorkId = null
        selected.clear()
        choices.clear()
        rows = ComicMangaDex.editionRows(w)
        indexCatalog(w)
        val counts = catalog.groupingBy { it.groupId }.eachCount()
        val firstGroup = if (isLocal) "all" else {
            orderedGroups.firstOrNull { g -> catalog.any { it.groupId == g.groupId && it.complete } }?.groupId
                ?: orderedGroups.firstOrNull()?.groupId ?: "all"
        }
        undoSnapshot = null
        previewKey = null
        val favs = prefs.getStringSet("favoriteWorks", emptySet()) ?: emptySet()
        val isFav = favs.contains("${w.sourceId}:${w.workId}")
        _state.update {
            it.copy(
                busy = false,
                activeWorkId = w.workId,
                workSourceId = w.sourceId,
                catalogLoaded = true,
                downloadedKeys = emptySet(),
                activeChapterStatuses = chapterStatusesFor(w.sourceId, w.workId, it.tasks),
                workTitle = w.title,
                workAuthor = when {
                    w.author.isNotBlank() -> w.author
                    !fallbackAuthor.isNullOrBlank() -> fallbackAuthor
                    else -> "未知"
                },
                workDescription = w.description,
                workStatus = w.statusText,
                workCoverUrl = w.coverUrl?.takeIf { it.isNotBlank() } ?: fallbackCover.orEmpty(),
                workUpdatedAt = w.updatedAt ?: "",
                workTags = w.tags.toList(),
                workSourceLabel = if (isLocal) "本地目录" else (sourceFor(w.sourceId)?.displayName() ?: w.sourceId),
                isFavorite = isFav,
                favoriteCount = favs.count(::visibleFavorite),
                isLocal = isLocal,
                chapterTotal = catalog.size,
                groups = orderedGroups.map { g -> g.groupId to g.title },
                groupCounts = counts,
                originalLanguage = w.originalLanguage ?: "",
                systemLanguageTag = sysTag,
                selectedGroup = firstGroup,
                sortDesc = false,
                filterText = "",
                selectedKeys = emptyList(),
                direction = w.direction,
                noticeText = notice,
            )
        }
        recomputePlan()
        refreshDownloadedKeys()
    }

    fun refreshCatalog() {
        val b = book
        if (b == null) {
            val preview = activePreview ?: return
            openDiscoverItem(preview)
            return
        }
        val src = sourceFor(b.sourceId) ?: return
        if (!_state.value.onlineEnabled || _state.value.busy) return
        val rem = healthTracker.cooldownRemaining(src.id())
        if (rem > 0.0) {
            val secs = kotlin.math.ceil(rem).toInt().coerceAtLeast(1)
            syncHealth()
            _state.update { it.copy(errorText = "来源冷却中，请等待约 ${secs} 秒后再试。") }
            return
        }
        val started = android.os.SystemClock.elapsedRealtime()
        val token = onlineToken()
        inFlightDetailWorkId = "${b.sourceId}:${b.workId}"
        val gen = replaceDetail(token)
        guardDetail(src, token, gen, started)
        _state.update { it.copy(busy = true, errorText = "") }
        controllerScope.launch {
            try {
                val fresh = withContext(Dispatchers.IO) { src.getCatalog(b.workId, token).requireReadableCatalog() }
                if (gen != detailRequestGen || book !== b) return@launch
                inFlightDetailWorkId = null
                observe(src.id(), started, null)
                syncHealth()
                book = fresh
                rows = ComicMangaDex.editionRows(fresh)
                val valid = fresh.chapters.filter { it.selectable(true) }.map { it.key() }.toSet()
                selected.retainAll(valid)
                undoSnapshot = null
                indexCatalog(fresh)
                val (orderedGroups, sysTag) = orderedGroupsFor(fresh, isLocal = false)
                val counts = catalog.groupingBy { it.groupId }.eachCount()
                _state.update { it.copy(busy = false, catalogLoaded = true, chapterTotal = catalog.size,
                    selectedGroup = it.selectedGroup.takeIf { id -> orderedGroups.any { g -> g.groupId == id } }
                        ?: orderedGroups.firstOrNull { g -> catalog.any { row -> row.groupId == g.groupId && row.complete } }?.groupId
                        ?: orderedGroups.firstOrNull()?.groupId ?: "all",
                    groups = orderedGroups.map { g -> g.groupId to g.title },
                    groupCounts = counts,
                    originalLanguage = fresh.originalLanguage ?: "",
                    systemLanguageTag = sysTag,
                    noticeText = "目录已刷新，有效勾选已保留。") }
                recomputePlan()
                refreshDownloadedKeys()
            } catch (e: ComicSourceException) {
                if (gen != detailRequestGen || book !== b) return@launch
                inFlightDetailWorkId = null
                observe(src.id(), started, e.code)
                syncHealth()
                _state.update { it.copy(busy = false, errorText = humanError(e)) }
            } catch (e: Exception) {
                if (gen != detailRequestGen || book !== b) return@launch
                inFlightDetailWorkId = null
                observe(src.id(), started, "network_failed")
                syncHealth()
                _state.update { it.copy(busy = false, errorText = "刷新目录失败：请检查网络连接后重试") }
            }
        }
    }

    // ---- selection ----
    private fun indexCatalog(b: ComicPlan.Work) {
        val titles = b.groups.associate { it.groupId to it.title }
        catalog = rows.map { versions ->
            val group = b.editionKeys[versions.first().key()] ?: versions.first().key()
            val c = versions.firstOrNull { it.key() in selected }
                ?: versions.firstOrNull { it.key() == choices[group] && it.selectable(true) }
                ?: versions.first()
            val detail = b.editionLabels[c.key()]
                ?: if (b.sourceId == "local" || c.pages.isNotEmpty()) "${c.pages.size} 页" else "待定"
            ComicChapterRow(c.key(), c.groupId, c.title, titles[c.groupId] ?: c.groupId,
                detail, c.selectable(b.sourceId != "local"),
                versions.map { ComicEdition(it.key(), b.editionLabels[it.key()] ?: it.title, it.selectable(b.sourceId != "local")) })
        }
    }

    fun chooseEdition(old: String, key: String) {
        val b = book ?: return
        val row = catalog.firstOrNull { it.key == old } ?: return
        if (old == key || row.versions.none { it.key == key && it.available }) return
        choices[b.editionKeys[old] ?: return] = key
        if (selected.remove(old)) selected.add(key)
        undoSnapshot = null
        indexCatalog(b)
        recomputePlan()
    }

    fun reader(start: String? = null): ReadingBook? {
        val work = book ?: return null
        val state = _state.value
        if (!state.enabled || (!state.isLocal && !state.onlineEnabled)) return null
        val visible = state.chapterRows.filter { it.complete }.map { it.key }.toSet()
        val ordered = ComicPlan.defaultChapterOrder(work.chapters, work.groups).filter { it.key() in visible }
        val id = readingId(work.sourceId + "/" + work.workId)
        val last = context.getSharedPreferences("comicReader", Context.MODE_PRIVATE).getString(id, null)
        val first = ordered.firstOrNull { it.key() == (start ?: last) }
            ?: ordered.firstOrNull { state.selectedGroup == "all" || it.groupId == state.selectedGroup }
            ?: ordered.firstOrNull() ?: return null
        val chapters = ordered.filter { it.groupId == first.groupId }
        val source = if (state.isLocal) null else sourceFor(work.sourceId)?.let { delegate ->
            object : ComicSource by delegate {
                override fun getPages(workId: String, groupId: String, chapterId: String, token: ComicSource.CancelToken): List<ComicSource.PageSpec> {
                    token.requirePermission { !disposed && _state.value.onlineEnabled }
                    token.check()
                    return delegate.getPages(workId, groupId, chapterId, token)
                }

                override fun fetchPageToFile(spec: ComicSource.PageSpec, dest: File, token: ComicSource.CancelToken) {
                    token.requirePermission { !disposed && _state.value.onlineEnabled }
                    token.check()
                    delegate.fetchPageToFile(spec, dest, token)
                }
            }
        } ?: return null
        return ReadingBook(id, work.title, chapters.map { chapter ->
            ReadingChapter(chapter.key(), chapter.title, online = source != null) { token ->
                openReadingChapter(context, work, chapter, source, token)
            }
        }, chapters.indexOf(first), last == first.key())
    }

    private fun visibleChapterRows(): List<ComicChapterRow> {
        val st = _state.value
        val visible = catalog.filter { c ->
            (st.selectedGroup == "all" || c.groupId == st.selectedGroup) &&
                (st.filterText.isBlank() || c.title.contains(st.filterText, ignoreCase = true))
        }
        return if (st.sortDesc) visible.asReversed() else visible
    }

    private fun updateFilter() {
        selectionRevision++
        val visible = visibleChapterRows()
        val keys = visible.mapTo(hashSetOf()) { it.key }
        _state.update { it.copy(chapterRows = visible, hiddenSelectedCount = selected.count { key -> key !in keys }) }
    }

    fun setFilterGroup(gid: String) { _state.update { it.copy(selectedGroup = gid) }; updateFilter() }
    fun setSortDesc(desc: Boolean) { _state.update { it.copy(sortDesc = desc) }; updateFilter() }
    fun setFilterText(text: String) { _state.update { it.copy(filterText = text) }; updateFilter() }

    private fun snapshot() { undoSnapshot = selected.toList() }

    fun clickTitle(key: String) {
        previewKey = if (previewKey == key) null else key
        _state.update { it.copy(previewKey = previewKey) }
    }
    fun setChecked(key: String, checked: Boolean) {
        if (checked && catalog.none { it.key == key && it.complete }) return
        if (checked) selected.add(key) else selected.remove(key)
        _state.update { it.copy(undoAvailable = undoSnapshot != null) }
        recomputePlan()
    }
    fun selectRange(fromKey: String, toKey: String): Int {
        val visible = _state.value.chapterRows
        val start = visible.indexOfFirst { it.key == fromKey }
        val end = visible.indexOfFirst { it.key == toKey }
        if (start < 0 || end < 0) return 0
        val lo = minOf(start, end)
        val hi = maxOf(start, end)
        val targets = visible.subList(lo, hi + 1).filter { it.complete }.map { it.key }
        if (targets.isEmpty()) return 0
        snapshot()
        selected.addAll(targets)
        recomputePlan()
        return targets.size
    }
    fun toggleAllVisible() {
        val vis = _state.value.chapterRows.filter { it.complete }.map { it.key }
        if (vis.isEmpty()) return
        snapshot()
        if (selected.containsAll(vis)) selected.removeAll(vis.toSet()) else selected.addAll(vis)
        recomputePlan()
    }
    fun invertVisible() {
        val vis = _state.value.chapterRows.filter { it.complete }.map { it.key }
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
    private fun commitReceipts(rows: List<Map<String, String>>, uri: String, fileName: String) {
        val store = context.getSharedPreferences("linkComicPrefs", Context.MODE_PRIVATE)
        val receipts = rows.associate { row ->
            val token = row.getValue("sourceId") + "|" + row.getValue("workId") + "|" + row.getValue("chapterKey")
            token to "$uri\u001f$fileName\u001f${row.getValue("format")}"
        }
        check(ComicStore.commitReceipts(store, receipts)) { "漫画回执保存失败" }
    }

    private suspend fun downloadedKeysForBook(
        b: ComicPlan.Work,
        statusCache: MutableMap<String, PublicationStoreSupport.ReceiptStatus> = HashMap(),
    ): Set<String> {
        val prefs = context.getSharedPreferences("linkComicPrefs", Context.MODE_PRIVATE)
        val all = prefs.getStringSet("receiptKeys", emptySet()) ?: emptySet()
        val prefix = b.sourceId + "|" + b.workId + "|"
        val result = HashSet<String>()
        for (token in all) {
            kotlin.coroutines.coroutineContext.ensureActive()
            if (token.startsWith(prefix)) {
                val rec = prefs.getString("receipt:$token", null) ?: continue
                val uri = rec.substringBefore('')
                val status = statusCache.getOrPut(uri) { ComicStore.publishedStatus(context, uri) }
                if (status == PublicationStoreSupport.ReceiptStatus.PRESENT ||
                    status == PublicationStoreSupport.ReceiptStatus.UNAVAILABLE) {
                    result.add(token.removePrefix(prefix))
                }
            }
        }
        return result
    }

    fun selectOnlyNotDownloaded() = refreshDownloadedKeys(selectMissing = true)

    private fun refreshDownloadedKeys(selectMissing: Boolean = false) {
        val current = book ?: return
        val revision = selectionRevision
        receiptProbe?.cancel()
        receiptProbe = controllerScope.launch {
            val done = withContext(Dispatchers.IO) { downloadedKeysForBook(current) }
            if (book !== current) return@launch
            _state.update { it.copy(downloadedKeys = done) }
            // Only the explicit action may change selection. A late reply must not undo user edits.
            if (!selectMissing || revision != selectionRevision) return@launch
            snapshot()
            for (row in _state.value.chapterRows) {
                selected.remove(row.key)
                if (row.complete && row.versions.none { it.key in done }) selected.add(row.key)
            }
            recomputePlan()
        }
    }

    private fun recomputePlan() {
        planJob?.cancel()
        updateFilter()
        val b = book ?: return
        val st = _state.value
        val keys = selected.toList()
        _state.update { it.copy(selectedKeys = keys, undoAvailable = undoSnapshot != null,
            previewKey = previewKey, canSelectUndownloaded = catalog.isNotEmpty(),
            planReady = false, productCount = 0, sampleName = "—", sizeText = "待定", planProblems = emptyList()) }
        if (keys.isEmpty()) return
        planJob = controllerScope.launch {
            try {
                val plan = withContext(Dispatchers.IO) {
                    val previewMode = if (!st.isLocal && st.unitMode == "selection" && keys.size == 1) "chapter" else st.unitMode
                    ComicPlan.buildPlan(b, keys, st.format, previewMode, null, st.direction, context.cacheDir, "rename")
                }
                if (book !== b || keys != _state.value.selectedKeys) return@launch
                val ready = plan.units.isNotEmpty() && plan.units.all { it.ready }
                val bytes = plan.units.sumOf { it.estimatedBytes }
                _state.update { it.copy(planReady = ready, productCount = plan.units.size,
                    sampleName = plan.units.firstOrNull()?.filename ?: "—",
                    sizeText = if (bytes > 0) "约 ${android.text.format.Formatter.formatFileSize(context, bytes)}" else "待定",
                    planProblems = if (ready) emptyList() else listOf("已选章节存在缺页或损坏图片，请重新选择。")) }
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (e: Exception) {
                _state.update { it.copy(planProblems = listOf("输出计划无效：${e.message}")) }
            }
        }
    }

    // ---- task execution with Publication ----
    fun startSelected(stayOnDetail: Boolean = false) {
        if (_state.value.planReady) startKeys(selected.toList(), stayOnDetail = stayOnDetail)
    }

    private fun chapterStatusesFor(sourceId: String, workId: String, tasks: List<ComicTaskItem>): Map<String, String> {
        if (workId.isEmpty()) return emptyMap()
        val map = LinkedHashMap<String, String>()
        for (t in tasks) {
            if (t.status !in setOf("queued", "resolving", "downloading", "paused", "packaging", "verifying", "running")) continue
            val binding = taskChapterBindings[t.taskId] ?: continue
            if (binding.first != "$sourceId:$workId") continue
            for (ck in binding.second) {
                map.putIfAbsent(ck, t.status)
            }
        }
        return map
    }

    private fun startKeys(keys: List<String>, stayOnDetail: Boolean = false) {
        val b = book ?: return
        val st = _state.value
        if (keys.isEmpty()) {
            _state.update { it.copy(errorText = "尚未勾选任何章节。") }
            return
        }
        if (!st.isLocal && !st.onlineEnabled) {
            _state.update { it.copy(errorText = "在线来源已停用，无法开始新的下载任务。") }
            return
        }
        val signature = "${b.sourceId}|${b.workId}|${keys.sorted().joinToString(",")}|${st.format}|${st.unitMode}|${st.direction}|${st.isLocal}"
        val duplicateActive = st.tasks.any { existing ->
            existing.status in setOf("queued", "running", "downloading", "packaging", "verifying")
                && activeTaskSignatures[existing.taskId] == signature
        }
        if (duplicateActive) {
            _state.update {
                it.copy(
                    pageTab = if (stayOnDetail) it.pageTab else 1,
                    noticeText = if (stayOnDetail) "该章节已在下载队列中。" else "相同章节任务已在进行中，已切换到任务列表。",
                )
            }
            return
        }
        val taskId = java.util.UUID.randomUUID().toString().substring(0, 12)
        activeTaskSignatures[taskId] = signature
        taskChapterBindings[taskId] = "${b.sourceId}:${b.workId}" to keys.toSet()
        val isLocal = st.isLocal
        val fmt = st.format
        val unitMode = st.unitMode
        val direction = st.direction
        val item = ComicTaskItem(
            taskId = taskId, title = b.title,
            subtitle = "${keys.size} 话 · ${fmt.uppercase()}",
            status = "queued", statusText = "等待",
            canCancel = true, totalPages = 0,
        )
        _state.update { cur ->
            val nextTasks = listOf(item) + cur.tasks
            cur.copy(
                tasks = nextTasks,
                pageTab = if (stayOnDetail) cur.pageTab else 1,
                activeChapterStatuses = chapterStatusesFor(cur.workSourceId, cur.activeWorkId, nextTasks),
                noticeText = if (stayOnDetail) "下载任务已启动" else "",
                errorText = "",
            )
        }

        launchTask(taskId) {
            val stageRoot = File(context.filesDir, "comic-staging/$taskId").apply { mkdirs() }
            File(stageRoot, "expected").writeText(keys.size.toString())
            if (isLocal) {
                runLocalBook(taskId, b, keys, fmt, unitMode, direction, stageRoot)
            } else {
                ComicDownloadJob.Resume(b, keys, fmt, unitMode, direction).save(stageRoot)
                runOnlineBook(taskId, b, keys, fmt, unitMode, direction, stageRoot)
            }
        }
    }

    private fun launchTask(taskId: String, action: suspend () -> Unit) {
        val handle = controllerScope.launch(Dispatchers.IO, start = kotlinx.coroutines.CoroutineStart.LAZY) {
            try {
                action()
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                val hasRecords = pendingRecords.containsKey(taskId) ||
                    File(context.filesDir, "comic-staging/$taskId/state/move/comic-receipts.json").isFile ||
                    File(context.filesDir, "comic-staging/$taskId/state/comic-receipts.json").isFile
                updateTask(taskId) { it.copy(status = "failed", statusText = "未完成，请检查存储空间及文件权限",
                    canPause = false, canResume = false, canCancel = false, canRetry = hasRecords) }
            } finally {
                activeJobs.remove(taskId)
                cancelFlags.remove(taskId)
                jobHandles.remove(taskId)
                activeTaskSignatures.remove(taskId)
                taskChapterBindings.remove(taskId)
                _state.update { cur -> cur.copy(activeChapterStatuses = chapterStatusesFor(cur.workSourceId, cur.activeWorkId, cur.tasks)) }
            }
        }
        if (jobHandles.putIfAbsent(taskId, handle) != null) {
            handle.cancel()
            return
        }
        handle.start()
    }

    private fun runLocalBook(taskId: String, b: ComicPlan.Work, keys: List<String>, fmt: String,
                             unitMode: String, direction: String, stageRoot: File) {
        val out = File(stageRoot, "out").apply { mkdirs() }
        val stateDir = File(stageRoot, "state")
        val plan = ComicPlan.buildPlan(b, keys, fmt, unitMode, null, direction, out, "rename")
        val records = mutableListOf<Map<String, String>>()
        val failures = mutableListOf<String>()
        var donePages = 0
        val totalPages = plan.units.sumOf { it.pages }
        for ((idx, unit) in plan.units.withIndex()) {
            if (taskId in cancelFlags) break
            updateTask(taskId) {
                it.copy(status = "packaging", statusText = "成书中", currentChapter = unit.chapters.firstOrNull()?.title ?: "",
                    totalPages = totalPages, completedPages = donePages)
            }
            val archive = File(out, "unit-$idx.$fmt")
            try {
                if (!unit.ready) throw java.io.IOException("章节缺页或损坏")
                if (fmt == "cbz") ComicArchive.writeCbz(unit.chapters, archive, { taskId in cancelFlags }, null)
                else ComicArchive.writeEpub(unit.chapters, b.title, b.author, b.language, direction, archive, { taskId in cancelFlags }, null)
                val digest = ComicPlan.sha256File(archive)
                records += unit.chapters.map { ch ->
                    mapOf("chapterKey" to ch.key(), "sourceId" to b.sourceId, "workId" to b.workId,
                        "format" to fmt, "fileName" to unit.filename, "path" to archive.absolutePath, "sha256" to digest)
                }
                donePages += unit.pages
                updateTask(taskId) { it.copy(completedPages = donePages) }
            } catch (e: Exception) {
                archive.delete() // This unit never completed archive verification.
                if (taskId in cancelFlags) break
                failures.add("${unit.filename} 成书失败，请核对原图和剩余空间")
                continue
            }
            pendingRecords[taskId] = records.toList()
            ComicDownloadJob.writeReceipts(stateDir, records)
            pendingRecords.remove(taskId)
        }
        publishStaged(taskId, failures)
    }

    @Synchronized
    private fun applyNetworkPolicy(job: ComicDownloadJob) {
        job.setNetworkHeld(!_state.value.onlineEnabled || NetGuard.get().blocks(false))
    }

    private fun runOnlineBook(taskId: String, b: ComicPlan.Work, keys: List<String>, fmt: String,
                              unitMode: String, direction: String, stageRoot: File) {
        val outPrivate = File(stageRoot, "out").apply { mkdirs() }
        val cacheDir = File(context.filesDir, "comic-cache").apply { mkdirs() }
        val stateDir = File(stageRoot, "state").apply { mkdirs() }
        val requested = keys.toHashSet()
        val canonicalKeys = ComicPlan.defaultChapterOrder(b.chapters, b.groups).map { it.key() }.filter { it in requested }
        val jobSource = checkNotNull(sourceFor(b.sourceId))
        val job = ComicDownloadJob(jobSource, b, canonicalKeys, fmt, unitMode, direction, outPrivate, cacheDir, stateDir) { snap ->
            val stage = when (snap.status) {
                "completed", "partial_failed", "failed", "cancelled" -> "saving"
                else -> snap.status
            }
            val label = when (stage) {
                "queued" -> "等待"; "resolving" -> "解析中"; "downloading" -> "下载中"
                "net_held" -> if (_state.value.onlineEnabled) "流量保护暂停中，网络允许后自动继续" else "在线来源已停用，开启后继续"
                "paused" -> "暂停"; "packaging" -> "成书中"; "verifying" -> "校验中"
                else -> "核对导出清单"
            }
            updateTask(taskId) {
                it.copy(status = stage,
                    statusText = label, currentChapter = snap.currentChapter,
                    completedPages = snap.completedPages, totalPages = snap.totalPages,
                    failedPages = snap.failedPages, canPause = snap.status == "downloading" || snap.status == "net_held",
                    canResume = snap.status == "paused", canCancel = true)
            }
        }
        activeJobs[taskId] = job
        if (taskId in cancelFlags) job.cancel()
        val guard = NetGuard.get()
        val listener = Runnable { applyNetworkPolicy(job) }
        guard.addListener(listener)
        try {
            listener.run()
            job.run()
        } finally {
            guard.removeListener(listener)
        }
        val snap = job.snapshot()
        if (snap.status == "cancelled") cancelFlags.add(taskId)
        val staged = job.stagedRecords()
        if (disposed && staged.isEmpty()) return
        if (job.recoverRecords() != staged) pendingRecords[taskId] = staged
        publishStaged(taskId, snap.failures)
    }

    private fun restoreStagedTasks() {
        val restored = File(context.filesDir, "comic-staging").listFiles().orEmpty().mapNotNull { root ->
            if (!File(root, "expected").isFile) return@mapNotNull null
            val records = runCatching { ComicDownloadJob.recoverMoved(root) }.getOrElse {
                return@mapNotNull ComicTaskItem(root.name, "漫画导出", "已保留暂存文件",
                    "failed", "归档与回执待核对，请检查存储后重试", canRetry = true)
            }
            if (records.isEmpty()) {
                val plan = ComicDownloadJob.Resume.load(root)
                if (plan == null) {
                    if (File(root, "out").listFiles().isNullOrEmpty()) return@mapNotNull null
                    return@mapNotNull ComicTaskItem(root.name, "漫画导出", "已保留暂存文件",
                        "failed", "缺少匹配回执，未自动导出，请核对后重新选话")
                }
                return@mapNotNull ComicTaskItem(root.name, plan.book.title,
                    "${plan.keys.size} 话 · ${plan.format.uppercase()}", "paused",
                    "下载中断，可手动恢复", canResume = true)
            }
            ComicTaskItem(root.name, records.firstOrNull()?.get("fileName") ?: "漫画导出",
                "已保留暂存文件", "paused", "导出尚未核对", canRetry = records.isNotEmpty())
        }
        _state.update { st -> st.copy(tasks = (st.tasks + restored).distinctBy { it.taskId }) }
    }

    fun retryPublish(taskId: String) {
        if (_state.value.tasks.none { it.taskId == taskId && it.canRetry }) return
        launchTask(taskId) { publishStaged(taskId, emptyList()) }
    }

    // All archive and provider operations run on IO. The receipt manifest survives process death.
    private fun publishStaged(taskId: String, previousFailures: List<String>) {
        updateTask(taskId) { it.copy(status = "saving", statusText = "正在保存", canRetry = false,
            canCancel = true, canPause = false, canResume = false) }
        val root = File(context.filesDir, "comic-staging/$taskId")
        val expected = File(root, "expected").readText().trim().toInt()
        pendingRecords[taskId]?.let { pending ->
            ComicDownloadJob.writeReceipts(File(root, "state"), pending)
            pendingRecords.remove(taskId)
        }
        val records = ComicDownloadJob.recoverMoved(root)
        val units = records.groupBy { it.getValue("path") }
        val failures = previousFailures.toMutableList()
        val saved = linkedMapOf<String, String>()
        if (records.map { it["chapterKey"] }.distinct().size != expected) {
            failures.add("部分章节未能成书，请核对章节并补下缺少的内容。")
        }
        for ((path, chapters) in units) {
            if (taskId in cancelFlags) break
            val archive = File(path)
            val row = chapters.first()
            try {
                check(archive.canonicalFile.parentFile == File(root, "out").canonicalFile)
                val digest = row.getValue("sha256")
                check(digest.length == 64 && chapters.all { it["sha256"] == digest })
                val pub = ComicPublishBridge.publishArchive(context, taskId, archive, row.getValue("fileName"), digest)
                commitReceipts(chapters, pub[0], pub[1])
                saved[pub[0]] = pub[1]
                archive.delete()
                updateTask(taskId) { it.copy(products = saved.keys.toList(), productNames = saved.values.toList()) }
            } catch (_: Exception) {
                failures.add("${row["fileName"] ?: archive.name} 尚未确认保存，已保留记录，请重试导出。")
            }
        }
        val status = ComicPlan.publicationStatus(units.size, saved.size, failures.isNotEmpty(), taskId in cancelFlags)
        val label = when (status) {
            "completed" -> "已完成"
            "partial_failed" -> "部分失败（成功章节已保留）"
            "cancelled" -> "已取消（已保留已完成成品）"
            else -> "未能确认保存"
        }
        val pending = saved.size < units.size
        // A failed download can still have every staged archive fully published.
        // Retain only unresolved archives for export retry, not already-indexed chapters.
        if (!pending && File(root, "out").listFiles()?.isEmpty() == true) {
            File(root, "resume.v1").delete()
            File(root, "expected").delete()
            File(root, "state/comic-receipts.json").delete()
            File(root, "state").delete()
            File(root, "out").delete()
            root.delete()
        }
        updateTask(taskId) { it.copy(status = status, statusText = label, products = saved.keys.toList(),
            productNames = saved.values.toList(), failures = failures, canPause = false, canResume = false,
            canCancel = false, canRetry = pending) }
        refreshLibrary(force = true)
    }

    private fun updateTask(taskId: String, transform: (ComicTaskItem) -> ComicTaskItem) {
        _state.update { st ->
            val nextTasks = st.tasks.map { if (it.taskId == taskId) transform(it) else it }
            st.copy(
                tasks = nextTasks,
                activeChapterStatuses = chapterStatusesFor(st.workSourceId, st.activeWorkId, nextTasks),
            )
        }
    }

    fun clearNotice() {
        _state.update { if (it.noticeText.isEmpty()) it else it.copy(noticeText = "") }
    }

    fun pauseTask(taskId: String) { activeJobs[taskId]?.pause() }
    fun resumeTask(taskId: String) {
        val current = _state.value
        if (current.tasks.none { it.taskId == taskId && it.canResume }) return
        if (!current.enabled || !current.onlineEnabled) {
            _state.update { it.copy(errorText = "请先开启漫画和在线来源，再恢复下载。") }
            return
        }
        activeJobs[taskId]?.let { applyNetworkPolicy(it); it.resume(); return }
        launchTask(taskId) {
            val root = File(context.filesDir, "comic-staging/$taskId")
            val plan = checkNotNull(ComicDownloadJob.Resume.load(root))
            check(File(root, "expected").readText().trim().toInt() == plan.keys.size)
            updateTask(taskId) { it.copy(status = "queued", statusText = "等待恢复", canResume = false, canCancel = true) }
            runOnlineBook(taskId, plan.book, plan.keys, plan.format, plan.mode, plan.direction, root)
        }
    }
    fun cancelTask(taskId: String) {
        cancelFlags.add(taskId)
        activeJobs[taskId]?.cancel()
        updateTask(taskId) { it.copy(statusText = "取消中…") }
    }

    fun openLibraryProduct(uriStr: String, name: String, onReady: () -> Unit) {
        if (uriStr.isBlank()) return
        controllerScope.launch {
            val status = withContext(Dispatchers.IO) { ComicStore.publishedStatus(context, uriStr) }
            if (disposed) return@launch
            if (status == PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH) {
                _state.update { it.copy(noticeText = "该成品文件已移动或删除，已刷新列表。") }
                refreshLibrary(force = true)
                return@launch
            }
            onReady()
        }
    }

    fun openProduct(uriStr: String, name: String) {
        if (uriStr.isBlank()) return
        controllerScope.launch {
            val status = withContext(Dispatchers.IO) { ComicStore.publishedStatus(context, uriStr) }
            if (disposed) return@launch
            if (status == PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH) {
                _state.update { it.copy(noticeText = "该成品文件已移动或删除，已刷新列表。") }
                refreshLibrary(force = true)
                return@launch
            }
            launchExternalProduct(uriStr, name)
        }
    }

    private fun launchExternalProduct(uriStr: String, name: String) {
        val uri = uriStr.toUri()
        val mime = if (name.endsWith(".cbz")) "application/vnd.comicbook+zip" else "application/epub+zip"
        try {
            val intent = Intent(Intent.ACTION_VIEW)
                .setDataAndType(uri, mime)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            try {
                // Fallback for readers that filter by generic octet-stream or zip
                context.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uri, "*/*")
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK))
            } catch (_: RuntimeException) {
                Toast.makeText(context, "已保存到 Download/LumaComics，未找到可打开它的阅读器，可稍后再打开。", Toast.LENGTH_LONG).show()
            }
        } catch (_: RuntimeException) {
            Toast.makeText(context, "无法直接打开该成品（可能已移动或权限失效），请到 Download/LumaComics 查看。", Toast.LENGTH_LONG).show()
        }
    }

    /**
     * Asynchronously verifies library rows, task product URIs, and active-work chapter receipts
     * on Dispatchers.IO. Uses single-flight and debounce guards to avoid repeated concurrent scans.
     */
    fun refreshLibrary(force: Boolean = false) {
        if (disposed) return
        if (android.os.Looper.myLooper() != android.os.Looper.getMainLooper()) {
            controllerScope.launch(Dispatchers.Main) { refreshLibrary(force) }
            return
        }
        val now = android.os.SystemClock.elapsedRealtime()
        if (!shouldRunProductProbe(productProbeJob?.isActive == true, lastProductProbeMs, now, PRODUCT_PROBE_DEBOUNCE_MS, force)) {
            return
        }
        val activeBook = book
        val taskUris = _state.value.tasks.flatMap { it.products }.distinct()
        productProbeJob?.cancel()
        productProbeJob = controllerScope.launch {
            val (visible, missing, doneKeys) = withContext(Dispatchers.IO) {
                val allItems = ComicStore.allPublished(context)
                val statusCache = HashMap<String, PublicationStoreSupport.ReceiptStatus>()
                val missingSet = HashSet<String>()
                val visibleList = ArrayList<Triple<String, String, String>>(allItems.size)
                for (row in allItems) {
                    kotlin.coroutines.coroutineContext.ensureActive()
                    val uri = row[0]
                    val status = statusCache.getOrPut(uri) { ComicStore.publishedStatus(context, uri) }
                    if (status == PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH) {
                        missingSet.add(uri)
                    } else if (status != PublicationStoreSupport.ReceiptStatus.UNPUBLISHED) {
                        visibleList.add(Triple(uri, row[1], row[2]))
                    }
                }
                for (uri in taskUris) {
                    kotlin.coroutines.coroutineContext.ensureActive()
                    val status = statusCache.getOrPut(uri) { ComicStore.publishedStatus(context, uri) }
                    if (status == PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH) {
                        missingSet.add(uri)
                    }
                }
                val keys = activeBook?.let { downloadedKeysForBook(it, statusCache) }
                Triple(visibleList, missingSet, keys)
            }
            if (disposed) return@launch
            lastProductProbeMs = android.os.SystemClock.elapsedRealtime()
            _state.update { st ->
                st.copy(
                    library = visible,
                    missingProductUris = missing,
                    downloadedKeys = if (doneKeys != null && book === activeBook) doneKeys else st.downloadedKeys,
                )
            }
        }
    }

    private companion object {
        const val PRODUCT_PROBE_DEBOUNCE_MS = 800L
    }
}

internal fun shouldRunProductProbe(
    inFlight: Boolean,
    lastProbeMs: Long,
    nowMs: Long,
    debounceMs: Long,
    force: Boolean,
): Boolean {
    if (force) return true
    if (inFlight) return false
    if (lastProbeMs > 0L && nowMs >= lastProbeMs && nowMs - lastProbeMs < debounceMs) return false
    return true
}

/** Formats a Unix millisecond timestamp as yyyy-MM-dd HH:mm using API 29-safe SimpleDateFormat. */
internal fun formatComicTimestamp(
    raw: String?,
    timeZone: java.util.TimeZone = java.util.TimeZone.getDefault(),
    locale: java.util.Locale = java.util.Locale.getDefault(),
): String {
    val ms = raw?.trim()?.toLongOrNull() ?: return ""
    if (ms <= 0L) return ""
    return try {
        java.text.SimpleDateFormat("yyyy-MM-dd HH:mm", locale).apply {
            this.timeZone = timeZone
        }.format(java.util.Date(ms))
    } catch (_: RuntimeException) {
        ""
    }
}

internal fun shouldSkipDuplicateDetailLoad(
    inFlightWorkId: String?,
    busy: Boolean,
    targetWorkId: String,
): Boolean = busy && !inFlightWorkId.isNullOrBlank() && inFlightWorkId.equals(targetWorkId, ignoreCase = ':' !in targetWorkId || targetWorkId.startsWith("mangadex:"))

internal fun ComicUiState.withDiscoverPreview(
    item: ComicDiscoverItem,
    normalizedWorkId: String,
    isFavorite: Boolean,
    favoriteCount: Int,
    sourceLabel: String = "MangaDex（公开 API）",
): ComicUiState = copy(
    busy = true,
    activeWorkId = normalizedWorkId,
    workSourceId = item.sourceId,
    copyRestricted = false,
    catalogLoginRequired = false,
    alternateTitle = "",
    catalogLoaded = false,
    downloadedKeys = emptySet(),
    activeChapterStatuses = emptyMap(),
    canSelectUndownloaded = false,
    workTitle = item.title.ifBlank { "作品详情" },
    workAuthor = item.author.ifBlank { "未知" },
    workDescription = item.description,
    workStatus = item.statusText,
    workCoverUrl = item.coverUrl.orEmpty(),
    workUpdatedAt = "",
    workTags = emptyList(),
    workSourceLabel = sourceLabel,
    isFavorite = isFavorite,
    favoriteCount = favoriteCount,
    isLocal = false,
    chapterTotal = 0,
    chapterRows = emptyList(),
    groups = emptyList(),
    groupCounts = emptyMap(),
    originalLanguage = "",
    systemLanguageTag = "",
    selectedGroup = "all",
    sortDesc = false,
    filterText = "",
    selectedKeys = emptyList(),
    undoAvailable = false,
    hiddenSelectedCount = 0,
    previewKey = null,
    productCount = 0,
    sampleName = "",
    sizeText = "待定",
    planReady = false,
    planProblems = emptyList(),
    errorText = "",
    noticeText = "",
)

internal fun ComicUiState.clearedWork(): ComicUiState = copy(
    copyRestricted = false,
    activeWorkId = "",
    workSourceId = "",
    catalogLoaded = false,
    downloadedKeys = emptySet(),
    activeChapterStatuses = emptyMap(),
    canSelectUndownloaded = false,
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
    chapterRows = emptyList(),
    planReady = false,
    busy = false,
    groups = emptyList(),
    selectedKeys = emptyList(),
    undoAvailable = false,
    hiddenSelectedCount = 0,
    previewKey = null,
    planProblems = emptyList(),
    errorText = "",
    noticeText = "",
)

private val coverSource = ComicMangaDex()

private object ComicCovers {
    @Volatile private var permitted = false
    private val pending = ConcurrentHashMap.newKeySet<ComicSource.CancelToken>()

    fun setEnabled(on: Boolean) {
        permitted = on
        if (!on) pending.forEach { token ->
            token.beginCancel()?.let { Dispatchers.IO.dispatch(kotlin.coroutines.EmptyCoroutineContext, it) }
        }
    }

    suspend fun load(block: (ComicSource.CancelToken) -> ByteArray?): ByteArray? =
        kotlinx.coroutines.suspendCancellableCoroutine { continuation ->
            val token = ComicSource.CancelToken().apply { requirePermission { permitted } }
            continuation.invokeOnCancellation {
                ComicResourceBudget.runAsyncCleanup(token.beginCancel())
            }
            pending.add(token)
            try {
                continuation.resumeWith(runCatching {
                    if (token.isCancelled) null else block(token)?.takeUnless { token.isCancelled }
                })
            } finally {
                pending.remove(token)
            }
        }
}


internal suspend fun loadMangaCover(url: String, thumbnail: Boolean, sourceId: String? = null): ByteArray? {
    suspend fun fetch() = ComicCovers.load { token -> loadMangaCover(url, thumbnail, sourceId, token) }
    return try {
        fetch()
    } catch (e: java.io.IOException) {
        // Only transient socket failures get a second attempt. Never retry access denials.
        if (!thumbnail || (e !is java.net.SocketTimeoutException && e !is java.net.SocketException)) throw e
        kotlinx.coroutines.delay(650)
        fetch()
    }
}

private fun loadMangaCover(url: String, thumbnail: Boolean, sourceId: String?, token: ComicSource.CancelToken): ByteArray? {
    val trimmed = url.trim()
    if (trimmed.isEmpty()) return null
    val uri = runCatching { java.net.URI.create(trimmed) }.getOrNull() ?: return null
    val host = uri.host?.lowercase(java.util.Locale.ROOT) ?: return null
    if (host == "uploads.mangadex.org" || host.endsWith(".mangadex.network")) {
        return coverSource.fetchCover(trimmed, thumbnail, token)
    }
    val referer = when {
        host == "komiic.com" || host.endsWith(".komiic.com") -> "https://komiic.com/"
        host == "baozimh.org" || host.endsWith(".6wm.top") -> "https://baozimh.org/"
        host.endsWith(".mangafunb.fun") -> "https://mangacopy.com/"
        host == "images.zaimanhua.com" -> "https://www.zaimanhua.com/"
        host == "weebcentral.com" || host.endsWith(".compsci88.com") || host.endsWith(".planeptune.us") -> "https://weebcentral.com/"
        else -> return null
    }
    val r = ComicHttpUtil.cover(
        token, token.awaitRequest(), trimmed, referer,
        "komiic.com", "*.komiic.com", "baozimh.org", "*.6wm.top", "weebcentral.com", "*.compsci88.com", "*.planeptune.us",
        "*.mangafunb.fun", "images.zaimanhua.com",
    )
    return r.body.takeIf { r.status == 200 && it.isNotEmpty() }
}
