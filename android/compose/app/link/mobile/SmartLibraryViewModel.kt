package app.link.mobile

import android.app.Application
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.core.content.edit
import androidx.core.net.toUri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

enum class SmartLibraryViewMode { GRID, LIST }

/** Built-in or custom download preset summary for mobile UI display. */
data class DownloadPresetUi(
    val id: String,
    val name: String,
    val contentType: String,
    val summary: String,
    val custom: Boolean = false,
)

/** Comic bookshelf work card grouped by workId. */
data class BookshelfWorkUi(
    val workId: String,
    val title: String,
    val author: String,
    val sourceId: String,
    val downloadedCount: Int,
    val latestTitle: String,
    val favorite: Boolean,
    val following: Boolean,
    val isLocal: Boolean,
    val representativeId: String,
)

data class SmartLibraryUiState(
    val resources: List<LibraryResourceUi> = emptyList(),
    val totalCount: Int = 0,
    val query: String = "",
    val category: String = "all",
    val viewMode: SmartLibraryViewMode = SmartLibraryViewMode.GRID,
    val selectedIds: Set<String> = emptySet(),
    val selectionMode: Boolean = false,
    val selectedAllFavorite: Boolean = false,
    val selectedTagSummary: String = "",
    val detailResource: LibraryResourceUi? = null,
    val subscriptions: List<Map<String, Any?>> = emptyList(),
    val statusBanner: String? = null,
    val busy: Boolean = false,
    val pageTab: Int = 0, // 0=资源库, 1=漫画书架, 2=订阅与自动化
    val bookshelf: List<BookshelfWorkUi> = emptyList(),
    val bookshelfFilter: String = "all", // all / favorite / following / local
    val presets: List<DownloadPresetUi> = DEFAULT_PRESETS,
    val customPresetSummary: String = "自定义方案请在电脑端 Luma 工作台编辑后同步；移动端默认只展示内置方案摘要。",
    val automationEnabled: Boolean = false,
    val automationPaused: Boolean = false,
    val followingWorkIds: Set<String> = emptySet(),
    val sortDesc: Boolean = true,
) {
    val detail: LibraryResourceUi? get() = detailResource
    val visibleBookshelf: List<BookshelfWorkUi>
        get() = when (bookshelfFilter) {
            "favorite" -> bookshelf.filter { it.favorite }
            "following" -> bookshelf.filter { it.following }
            "local" -> bookshelf.filter { it.isLocal }
            else -> bookshelf
        }

    companion object {
        val DEFAULT_PRESETS: List<DownloadPresetUi> = listOf(
            DownloadPresetUi("preset.video_favorite", "视频收藏", "video", "最佳画质 MP4，附封面/字幕，按作者/作品归档，智能跳过已下载。"),
            DownloadPresetUi("preset.mobile_watch", "手机观看", "video", "1080p 上限 H.264 MP4，仅 Wi-Fi 下载，适合手机直接观看。"),
            DownloadPresetUi("preset.audio_extract", "音频提取", "audio", "保留原始音轨不转码，按作者/作品归档，跳过已下载。"),
            DownloadPresetUi("preset.gallery_keep", "图集收藏", "image", "最佳原图按作者/标题分目录保存，仅补缺，Wi-Fi 下下载。"),
            DownloadPresetUi("preset.comic_keep", "漫画收藏", "comic", "CBZ 按话打包、从左向右阅读，仅补缺，Wi-Fi 下下载。"),
            DownloadPresetUi("preset.ebook_epub", "电子书", "comic", "EPUB 选集合成、从右向左翻页，适合墨水屏与阅读器。"),
            DownloadPresetUi("preset.general_file", "通用文件", "file", "通用文件下载并校验校验和，按来源/日期/类型分类，冲突重命名。"),
            DownloadPresetUi("preset.batch_archive", "批量归档", "*", "多类型批量最佳画质归档，按作品与序号命名，仅补缺并通知。"),
        )
    }
}

sealed class SmartLibraryEvent {
    data class OpenUri(val uri: String, val mime: String = "*/*", val title: String = "") : SmartLibraryEvent()
    data class Toast(val message: String) : SmartLibraryEvent()
}

/**
 * Smart library state holder. Survives rotation via ViewModel lifecycle + MutableStateFlow.
 * All index mutations run on Dispatchers.IO and never delete user files.
 */
internal class SmartLibraryViewModel(app: Application) : AndroidViewModel(app) {
    private val appContext: Application = app
    val bridge: SmartLibraryAndroidBridge by lazy { SmartLibraryAndroidBridge(appContext) }

    private val uiPrefs = appContext.getSharedPreferences("linkSmartLibraryPrefs", android.content.Context.MODE_PRIVATE)
    private val _uiState = MutableStateFlow(SmartLibraryUiState())
    val uiState: StateFlow<SmartLibraryUiState> = _uiState.asStateFlow()

    private val _events = MutableSharedFlow<SmartLibraryEvent>(extraBufferCapacity = 16)
    val events: SharedFlow<SmartLibraryEvent> = _events.asSharedFlow()

    private var searchJob: Job? = null
    private var refreshJob: Job? = null
    private val searchDebounceMs = 220L

    init {
        val following = uiPrefs.getStringSet("followingWorkIds", emptySet()) ?: emptySet()
        _uiState.update { it.copy(followingWorkIds = following.toSet()) }
        // Initial lightweight local read (no MediaStore sweep on cold start unless syncSources called).
        refresh()
    }

    // ------------------------------------------------------------------
    // Queries & filters
    // ------------------------------------------------------------------
    fun refresh() {
        refreshJob?.cancel()
        refreshJob = viewModelScope.launch {
            val snap = withContext(Dispatchers.IO) { bridge.snapshot(_uiState.value.query, _uiState.value.category, _uiState.value.sortDesc) }
            applySnapshot(snap)
        }
    }

    private fun applySnapshot(snap: LibrarySnapshot) {
        _uiState.update { prev ->
            val selectedStillThere = prev.selectedIds.filter { id -> snap.items.any { it.id == id } }.toSet()
            val selItems = snap.items.filter { selectedStillThere.contains(it.id) }
            val updatedDetail = prev.detailResource?.let { old ->
                snap.items.firstOrNull { it.id == old.id }?.let { bridge.withLiveState(it) } ?: old.copy(openable = false, stateLabel = "已移出")
            }
            prev.copy(
                resources = snap.items,
                totalCount = if (snap.query.isBlank() && (snap.category == "all" || snap.category == "recent")) snap.totalCount else maxOf(prev.totalCount, snap.totalCount),
                selectedIds = if (prev.selectionMode) selectedStillThere else emptySet(),
                selectionMode = prev.selectionMode && selectedStillThere.isNotEmpty(),
                selectedAllFavorite = selItems.isNotEmpty() && selItems.all { it.favorite },
                selectedTagSummary = if (selItems.isEmpty()) "" else selItems.flatMap { it.tags }.toSet().joinToString("、"),
                detailResource = updatedDetail,
                bookshelf = buildBookshelf(snap.items, prev.followingWorkIds),
                subscriptions = bridge.subscriptions(),
                automationEnabled = bridge.automationState().first,
                automationPaused = bridge.automationState().second,
            )
        }
    }

    private fun buildBookshelf(items: List<LibraryResourceUi>, following: Set<String>): List<BookshelfWorkUi> {
        val comics = items.filter { it.contentType == "comic" }
        val grouped = LinkedHashMap<String, MutableList<LibraryResourceUi>>()
        for (c in comics) grouped.getOrPut(c.workId) { ArrayList() }.add(c)
        return grouped.entries.map { (workId, list) ->
            val sorted = list.sortedByDescending { it.lastOpenedAt }
            val first = sorted.first()
            BookshelfWorkUi(
                workId = workId,
                title = first.workTitle.ifBlank { first.title },
                author = first.author,
                sourceId = first.sourceId,
                downloadedCount = list.size,
                latestTitle = first.title,
                favorite = list.any { it.favorite },
                following = following.contains(workId),
                isLocal = first.sourceId.contains("local", true),
                representativeId = first.id,
            )
        }
    }

    /** Full read-only resync from comic/general/video receipts and MediaStore, then refresh. */
    fun syncSources() {
        if (_uiState.value.busy) return
        viewModelScope.launch {
            _uiState.update { it.copy(busy = true) }
            val imported = withContext(Dispatchers.IO) { runCatching { bridge.importLocalReceipts() }.getOrDefault(-1) }
            val snap = withContext(Dispatchers.IO) { bridge.snapshot(_uiState.value.query, _uiState.value.category, _uiState.value.sortDesc) }
            applySnapshot(snap)
            _uiState.update {
                it.copy(
                    busy = false,
                    statusBanner = if (imported >= 0) {
                        "已同步本地下载记录（扫描新增 $imported 条记录；仅更新列表，绝不删除文件）"
                    } else {
                        "同步遇到异常，已保留现有资源列表与全部磁盘文件"
                    },
                )
            }
        }
    }

    fun setQuery(text: String) {
        _uiState.update { it.copy(query = text) }
        scheduleSearch()
    }

    fun setCategory(category: String) {
        _uiState.update { it.copy(category = category) }
        scheduleSearch(immediate = true)
    }

    fun setSortDesc(desc: Boolean) {
        _uiState.update { it.copy(sortDesc = desc) }
        scheduleSearch(immediate = true)
    }

    private fun scheduleSearch(immediate: Boolean = false) {
        searchJob?.cancel()
        searchJob = viewModelScope.launch {
            if (!immediate) delay(searchDebounceMs)
            val s = _uiState.value
            val snap = withContext(Dispatchers.IO) { bridge.snapshot(s.query, s.category, s.sortDesc) }
            // Stale search results must never overwrite newer query state.
            val cur = _uiState.value
            if (cur.query != s.query || cur.category != s.category || cur.sortDesc != s.sortDesc) return@launch
            applySnapshot(snap)
        }
    }

    fun setViewMode(mode: SmartLibraryViewMode) {
        _uiState.update { it.copy(viewMode = mode) }
    }

    fun setPageTab(tab: Int) {
        _uiState.update { it.copy(pageTab = tab) }
    }

    fun setBookshelfFilter(filter: String) {
        _uiState.update { it.copy(bookshelfFilter = filter) }
    }

    fun clearBanner() {
        _uiState.update { it.copy(statusBanner = null) }
    }

    fun notifyBanner(message: String) {
        _uiState.update { it.copy(statusBanner = message) }
    }

    // ------------------------------------------------------------------
    // Selection & batch actions (never delete disk files)
    // ------------------------------------------------------------------
    fun toggleSelect(id: String) {
        _uiState.update { prev ->
            val next = prev.selectedIds.toMutableSet()
            if (!next.remove(id)) next.add(id)
            val selItems = prev.resources.filter { next.contains(it.id) }
            prev.copy(
                selectedIds = next,
                selectionMode = next.isNotEmpty(),
                selectedAllFavorite = selItems.isNotEmpty() && selItems.all { it.favorite },
                selectedTagSummary = if (selItems.isEmpty()) "" else selItems.flatMap { it.tags }.toSet().joinToString("、"),
            )
        }
    }

    fun enterSelection(id: String) {
        _uiState.update { it.copy(selectedIds = it.selectedIds + id, selectionMode = true) }
    }

    fun selectAllVisible() {
        _uiState.update { prev ->
            val ids = prev.resources.map { it.id }.toSet()
            val next = if (prev.selectedIds.containsAll(ids) && ids.isNotEmpty()) prev.selectedIds - ids else prev.selectedIds + ids
            val selItems = prev.resources.filter { next.contains(it.id) }
            prev.copy(
                selectedIds = next,
                selectionMode = next.isNotEmpty(),
                selectedAllFavorite = selItems.isNotEmpty() && selItems.all { it.favorite },
            )
        }
    }

    fun clearSelection() {
        _uiState.update { it.copy(selectedIds = emptySet(), selectionMode = false, selectedAllFavorite = false, selectedTagSummary = "") }
    }

    fun toggleFavoriteForSelected() {
        val s = _uiState.value
        if (s.selectedIds.isEmpty()) return
        val target = !s.selectedAllFavorite
        val ids = s.selectedIds.toList()
        viewModelScope.launch {
            withContext(Dispatchers.IO) { bridge.toggleFavorite(ids, target) }
            refresh()
            _uiState.update { it.copy(statusBanner = if (target) "已收藏所选 ${ids.size} 项" else "已取消所选 ${ids.size} 项收藏") }
        }
    }

    fun toggleFavorite(id: String) {
        val item = _uiState.value.resources.firstOrNull { it.id == id } ?: return
        viewModelScope.launch {
            withContext(Dispatchers.IO) { bridge.toggleFavorite(id, !item.favorite) }
            refresh()
        }
    }

    fun applyTagToSelected(tag: String) {
        val clean = tag.trim()
        if (clean.isEmpty()) return
        val ids = _uiState.value.selectedIds.toList()
        if (ids.isEmpty()) return
        viewModelScope.launch {
            withContext(Dispatchers.IO) { bridge.updateTags(ids, listOf(clean), emptyList()) }
            refresh()
            _uiState.update { it.copy(statusBanner = "已为 ${ids.size} 项添加标签「$clean」") }
        }
    }

    fun removeTagFromSelected(tag: String) {
        val clean = tag.trim()
        if (clean.isEmpty()) return
        val ids = _uiState.value.selectedIds.toList()
        if (ids.isEmpty()) return
        viewModelScope.launch {
            withContext(Dispatchers.IO) { bridge.updateTags(ids, emptyList(), listOf(clean)) }
            refresh()
        }
    }

    /** Removes selected items from library list ONLY; disk files remain untouched. */
    fun removeSelectedFromLibrary() {
        val ids = _uiState.value.selectedIds.toList()
        if (ids.isEmpty()) return
        viewModelScope.launch {
            withContext(Dispatchers.IO) { bridge.removeFromLibrary(ids) }
            clearSelection()
            refresh()
            _uiState.update { it.copy(statusBanner = "已从列表移出 ${ids.size} 项；设备上的文件保持不变") }
        }
    }

    fun removeSingleFromLibrary(id: String) {
        viewModelScope.launch {
            withContext(Dispatchers.IO) { bridge.removeFromLibrary(listOf(id)) }
            if (_uiState.value.detailResource?.id == id) closeDetail()
            refresh()
            _uiState.update { it.copy(statusBanner = "已从列表移出；设备上的文件保持不变") }
        }
    }

    // ------------------------------------------------------------------
    // Detail & open / relocate (never re-downloads)
    // ------------------------------------------------------------------
    fun showDetail(id: String) {
        val found = _uiState.value.resources.firstOrNull { it.id == id } ?: return
        _uiState.update { it.copy(detailResource = found.copy(stateLabel = "检查中…")) }
        viewModelScope.launch {
            val live = withContext(Dispatchers.IO) {
                val fresh = bridge.findById(id) ?: found
                bridge.withLiveState(fresh)
            }
            if (_uiState.value.detailResource?.id == id) {
                _uiState.update { it.copy(detailResource = live) }
            }
        }
    }

    fun closeDetail() {
        _uiState.update { it.copy(detailResource = null) }
    }

    /** Open local file/URI via ACTION_VIEW. Never re-downloads on failure. */
    fun openResource(id: String) {
        val card = _uiState.value.detailResource?.takeIf { it.id == id }
            ?: _uiState.value.resources.firstOrNull { it.id == id }
            ?: return
        viewModelScope.launch {
            val live = withContext(Dispatchers.IO) {
                val probed = bridge.checkFileState(card.locator)
                bridge.withLiveState(card.copy(stateCode = probed)) to probed
            }
            val (checked, state) = live
            if (_uiState.value.detailResource?.id == id) _uiState.update { it.copy(detailResource = checked) }
            if (card.locator.isBlank() || state != "ok") {
                val msg = when (state) {
                    "uri_revoked" -> "文件读取授权已失效，文件仍在设备上。请点击「重新定位」重新选择文件，不会重新下载。"
                    "permission_denied" -> "当前没有读取该文件的权限，文件仍保留在设备上。"
                    else -> "未找到文件，可能已被移动或删除；记录仍保留在列表中，可尝试「重新定位」，不会重新下载。"
                }
                _uiState.update { it.copy(statusBanner = msg) }
                return@launch
            }
            withContext(Dispatchers.IO) { bridge.markOpened(id) }
            val uri = card.locator.toUri()
            val mime = guessMime(card)
            try {
                val intent = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(uri, mime)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                appContext.startActivity(intent)
                refresh()
            } catch (e: ActivityNotFoundException) {
                // Fallback to generic mime before giving up; NEVER re-download.
                try {
                    val fallback = Intent(Intent.ACTION_VIEW).apply {
                        setDataAndType(uri, "*/*")
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    }
                    appContext.startActivity(fallback)
                } catch (_: Exception) {
                    _uiState.update { it.copy(statusBanner = "未找到可用打开方式，文件仍保留在设备上") }
                    _events.tryEmit(SmartLibraryEvent.Toast("未找到可用打开方式，文件仍保留在设备上"))
                }
            } catch (e: SecurityException) {
                _uiState.update { it.copy(statusBanner = "文件读取授权已失效，文件仍保留在设备上，请使用「重新定位」") }
            } catch (e: Exception) {
                _uiState.update { it.copy(statusBanner = "未找到可用打开方式，文件仍保留在设备上") }
            }
        }
    }

    /** Optional handler for external callers that prefer consuming OpenUri events. */
    fun handleOpenUriEvent(event: SmartLibraryEvent.OpenUri) {
        try {
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(event.uri.toUri(), event.mime.ifBlank { "*/*" })
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            appContext.startActivity(intent)
        } catch (_: Exception) {
            _uiState.update { it.copy(statusBanner = "未找到可用打开方式，文件仍保留在设备上") }
        }
    }

    private fun guessMime(card: LibraryResourceUi): String {
        val ext = SmartLibraryAndroidBridge.extOf(card.locator).ifBlank { card.format.lowercase() }
        return when (ext) {
            "cbz" -> "application/vnd.comicbook+zip"
            "epub" -> "application/epub+zip"
            "mp4", "mkv", "webm", "mov" -> "video/*"
            "mp3", "flac", "m4a", "wav", "opus" -> "audio/*"
            "jpg", "jpeg", "png", "webp", "gif" -> "image/*"
            else -> "*/*"
        }
    }

    /** Open original web source page only if http/https. */
    fun openSourcePage(id: String) {
        val card = _uiState.value.resources.firstOrNull { it.id == id }
            ?: _uiState.value.detailResource?.takeIf { it.id == id }
            ?: return
        val url = card.sourceUrl
        val uri = runCatching { url.toUri() }.getOrNull()
        if (uri == null || (uri.scheme != "https" && uri.scheme != "http")) {
            _uiState.update { it.copy(statusBanner = "该资源没有可打开的 http/https 来源网页") }
            return
        }
        try {
            val intent = Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            appContext.startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            _uiState.update { it.copy(statusBanner = "未安装可用浏览器，无法打开来源网页") }
        } catch (_: Exception) {
            _uiState.update { it.copy(statusBanner = "无法打开来源网页") }
        }
    }

    /** Re-bind resource locator to user-picked SAF content:// URI after verifying readability. */
    fun relocateResource(resourceId: String, uri: Uri) {
        viewModelScope.launch {
            val state = withContext(Dispatchers.IO) { bridge.relocateResource(resourceId, uri) }
            refresh()
            if (state == "ok") {
                val updated = withContext(Dispatchers.IO) { bridge.findById(resourceId)?.let { bridge.withLiveState(it) } }
                _uiState.update {
                    it.copy(
                        detailResource = if (it.detailResource?.id == resourceId) updated else it.detailResource,
                        statusBanner = "已重新绑定文件位置，原列表记录与设备文件均已保留",
                    )
                }
            } else {
                _uiState.update { it.copy(statusBanner = "所选位置暂时无法读取（状态：$state），请换一个可读文件；原记录未删除") }
            }
        }
    }

    // ------------------------------------------------------------------
    // Bookshelf follow & subscriptions / automation
    // ------------------------------------------------------------------
    fun toggleFollowWork(workId: String) {
        val curFollowing = _uiState.value.followingWorkIds.toMutableSet()
        val added = !curFollowing.contains(workId)
        if (added) curFollowing.add(workId) else curFollowing.remove(workId)
        val next = curFollowing.toSet()
        uiPrefs.edit { putStringSet("followingWorkIds", next) }
        _uiState.update { prev ->
            prev.copy(
                followingWorkIds = next,
                bookshelf = buildBookshelf(prev.resources, next),
                statusBanner = if (added) "已开启追更标记。提示：后台定时检查受系统节电限制，非精确到点执行。" else "已暂停追更标记，已下载内容保留",
            )
        }
    }

    fun checkBookshelfUpdates(workId: String) {
        viewModelScope.launch {
            withContext(Dispatchers.IO) { bridge.importLocalReceipts() }
            refresh()
            _uiState.update {
                it.copy(statusBanner = "已完成本地记录刷新。后台定时检查受系统节电限制，非精确到点执行；在线目录检查请到漫画页手动进行。")
            }
        }
    }

    fun saveSubscription(title: String, sourceId: String = "web", workKey: String = "", url: String = "", mode: String = "future_only", actionMode: String = "notify_only", contentType: String = "video") {
        viewModelScope.launch {
            withContext(Dispatchers.IO) {
                bridge.saveSubscription(title = title, sourceId = sourceId, workKey = workKey, url = url, mode = mode, actionMode = actionMode, contentType = contentType)
            }
            refresh()
            _uiState.update { it.copy(statusBanner = "已保存订阅「$title」，首次检查将仅记录基线，不批量下载已有内容") }
        }
    }

    fun toggleSubscriptionPaused(subId: String) {
        val sub = _uiState.value.subscriptions.firstOrNull { it["subId"]?.toString() == subId } ?: return
        val paused = sub["paused"] == true
        viewModelScope.launch {
            withContext(Dispatchers.IO) { bridge.setSubscriptionPaused(subId, !paused) }
            refresh()
        }
    }

    /**
     * Local subscription check against pure-Java SmartLibraryIndex baseline state machine.
     * [confirmAuto] must be explicitly true from a user-confirmed dialog before any auto-queue.
     */
    fun checkSubscription(subId: String, confirmAuto: Boolean = false) {
        viewModelScope.launch {
            val outcome = withContext(Dispatchers.IO) {
                val sub = bridge.subscriptions().firstOrNull { it["subId"]?.toString() == subId }
                val sourceId = sub?.get("sourceId")?.toString().orEmpty()
                val workKey = sub?.get("workKey")?.toString().orEmpty()
                // Offline local check uses locally indexed item keys for this work/source as current snapshot.
                val all = bridge.snapshot("", "all", true).items.filter {
                    (sourceId.isBlank() || it.sourceId == sourceId) && (workKey.isBlank() || it.workKey == workKey)
                }
                val keys = all.map { it.id }
                bridge.checkSubscriptionLocal(subId, keys, fetchOk = true, pageComplete = true, confirmAuto = confirmAuto)
            }
            refresh()
            val outcomeCode = outcome["outcome"]?.toString().orEmpty()
            val newCount = (outcome["newCount"] as? Number)?.toInt() ?: 0
            val queued = (outcome["queuedCount"] as? Number)?.toInt() ?: 0
            val text = when (outcomeCode) {
                "baseline" -> "已建立首次基线（记录 ${outcome["seenCount"] ?: 0} 项），未自动下载已有内容"
                "done_auto" -> "检查完成：新增 $newCount 项，已按确认规则排队 $queued 项（自动动作不会删除文件或执行脚本）"
                "needs_pick" -> "发现 $newCount 项待选择内容；自动下载未开启或未确认，请在下载确认页手动选择"
                "notified" -> "发现 $newCount 项新内容，已记入待确认列表（未自动下载）"
                "done" -> "本地检查完成，暂无新内容"
                "deferred" -> "获取不完整，已保留原基线未做改动"
                else -> "检查结果：$outcomeCode（移动端检查由系统调度或手动触发）"
            }
            _uiState.update { it.copy(statusBanner = text) }
        }
    }

    /** For future workers supplying real fetched stable keys. */
    fun checkSubscriptionWithKeys(subId: String, stableKeys: List<String>, fetchOk: Boolean, pageComplete: Boolean, confirmAuto: Boolean = false) {
        viewModelScope.launch {
            val res = withContext(Dispatchers.IO) { bridge.checkSubscriptionLocal(subId, stableKeys, fetchOk, pageComplete, confirmAuto) }
            refresh()
            _uiState.update { it.copy(statusBanner = "订阅检查完成：结果 ${res["outcome"]}，新增 ${res["newCount"] ?: 0}，排队 ${res["queuedCount"] ?: 0}。移动端检查由系统调度或手动触发") }
        }
    }

    fun setAutomationEnabled(enabled: Boolean, paused: Boolean = false) {
        viewModelScope.launch {
            withContext(Dispatchers.IO) { bridge.setAutomationEnabled(enabled, paused) }
            _uiState.update {
                it.copy(
                    automationEnabled = enabled,
                    automationPaused = paused,
                    statusBanner = if (enabled) "已开启自动化开关（仍需在订阅中确认具体规则；规则绝不删除文件或执行脚本）" else "已关闭全局自动化",
                )
            }
        }
    }

    fun toast(message: String) {
        viewModelScope.launch(Dispatchers.Main) {
            Toast.makeText(appContext, message, Toast.LENGTH_SHORT).show()
        }
    }

    override fun onCleared() {
        searchJob?.cancel()
        refreshJob?.cancel()
        super.onCleared()
    }
}
