package app.link.mobile

import android.app.Application
import android.app.DownloadManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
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
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap

internal enum class MainTab { CREATE, TASKS, COMICS, FILES, SMART_LIBRARY, LAN_SYNC }

internal data class DirectPickOptions(
    val selected: Boolean = false,
    val wifiOnly: Boolean = false,
    val rememberSealed: Boolean = false,
    val sealing: Boolean = false,
    val error: String? = null,
)

internal sealed interface AsyncPanelState {
    data object Idle : AsyncPanelState
    data class Loading(val label: String) : AsyncPanelState
    data class Error(val message: String, val authRequired: Boolean = false) : AsyncPanelState
}

internal data class BiliStreamState(
    val loading: Boolean = false,
    val error: String? = null,
    val stream: PublicMedia.Stream? = null,
    val requestedQuality: Int = 0,
)

internal data class BiliCardState(
    val loading: Boolean = false,
    val error: String? = null,
    val video: PublicMedia.Video? = null,
    val selectedPartIndex: Int = 0,
    val streamState: BiliStreamState = BiliStreamState(),
    val checkedPartCids: Set<Long> = emptySet(),
    val multiTargetQuality: Int = 0,
    val batchBusy: Boolean = false,
)

internal data class BiliMultiConfirmDialog(
    val rowKey: Int,
    val labels: List<String>,
    val qualityLabel: String,
    val targetQuality: Int,
    val selectedCids: Set<Long>,
)

internal data class DocProposal(
    val uri: Uri,
    val id: String,
    val name: String,
    val size: Long,
)

internal data class LegacyTaskItem(
    val id: Long,
    val state: Int,
    val title: String,
    val detail: String,
    val prefKey: String?,
)

internal sealed interface BatchConfirmModal {
    data class Empty(val summary: String) : BatchConfirmModal
    data class Confirm(
        val summary: String,
        val settings: String,
        val added: List<DirectBatch.Item>,
    ) : BatchConfirmModal
}

internal sealed interface BiliPickerModal {
    data class Parts(
        val rowKey: Int,
        val video: PublicMedia.Video,
        val selectedIndex: Int,
    ) : BiliPickerModal

    data class MultiParts(
        val rowKey: Int,
        val video: PublicMedia.Video,
        val query: String = "",
        val rangeInput: String = "",
        val rangeHint: String? = null,
    ) : BiliPickerModal

    data class Qualities(
        val rowKey: Int,
        val video: PublicMedia.Video,
        val part: PublicMedia.Part,
        val stream: PublicMedia.Stream,
    ) : BiliPickerModal
}

internal sealed interface PanStage {
    data object Connect : PanStage
    data class Loading(val message: String) : PanStage
    data class Browse(
        val title: String,
        val files: List<Pan123.Entry>,
        val nextCursor: Long,
        val canGoBack: Boolean,
    ) : PanStage

    data class Confirm(
        val item: Pan123.Entry,
    ) : PanStage

    data class Error(
        val message: String,
        val authExpired: Boolean,
    ) : PanStage
}

internal data class PanSheetState(
    val visible: Boolean = false,
    val tokenError: String? = null,
    val stage: PanStage = PanStage.Connect,
)

internal data class LinkUiState(
    val tab: MainTab = MainTab.CREATE,
    val inputText: String = "",
    val summaryText: String = "微光下载器支持 B 站、123 云盘直链、Dropbox 和 HTTPS 媒体直链。",
    val plannedItems: List<LinkPlanner.Item> = emptyList(),
    val directOptions: Map<Int, DirectPickOptions> = emptyMap(),
    val biliStates: Map<Int, BiliCardState> = emptyMap(),
    val dropboxStates: Map<Int, AsyncPanelState> = emptyMap(),
    val unsupportedSeen: Int = 0,
    val docLoading: Boolean = false,
    val docError: String? = null,
    val taskFilter: Int = 0,
    val taskLimit: Int = 20,
    val taskCards: List<TaskSnapshot.Card> = emptyList(),
    val legacyCards: List<LegacyTaskItem> = emptyList(),
    val legacyError: Boolean = false,
    val totalCount: Int = 0,
    val finishedCount: Int = 0,
    val shownCount: Int = 0,
    val hasMore: Boolean = false,
    val runningCount: Int = 0,
    val queuedCount: Int = 0,
    val pausedCount: Int = 0,
    val restorableSealedCount: Int = 0,
    val bulkRestoring: Boolean = false,
    val batchModal: BatchConfirmModal? = null,
    val docModal: List<DocProposal>? = null,
    val discardTarget: Pair<String, String>? = null,
    val forgetTarget: Pair<String, Boolean>? = null,
    val showRemoveIdleConfirm: Boolean = false,
    val biliPickerModal: BiliPickerModal? = null,
    val biliMultiConfirm: BiliMultiConfirmDialog? = null,
    val panSheet: PanSheetState = PanSheetState(),
) {
    val batchCount: Int
        get() = plannedItems.count { it.batchable }
    val selectedBatchCount: Int
        get() = plannedItems.count { it.batchable && (directOptions[it.line]?.selected == true) }
    val activeQueueBadgeCount: Int
        get() = (totalCount - finishedCount).coerceAtLeast(0)
}

internal sealed interface UiEvent {
    data class Toast(val message: String) : UiEvent
    data object PickDocument : UiEvent
    data object RequestNotifyPermission : UiEvent
    data class OpenUri(val uri: Uri, val mimeType: String?) : UiEvent
    data class OpenExternalUrl(val url: String) : UiEvent
}

internal class LinkViewModel(
    private val app: Application,
    private val savedState: SavedStateHandle,
) : AndroidViewModel(app) {

    private val downloadManager = app.getSystemService(DownloadManager::class.java)
    private val legacyPrefs: SharedPreferences = app.getSharedPreferences("tasks", Context.MODE_PRIVATE)
    private val transferIndex: SharedPreferences = app.getSharedPreferences(TransferService.STORE, Context.MODE_PRIVATE)

    private val _uiState = MutableStateFlow(
        LinkUiState(
            tab = savedState.get<String>("tabName")?.let { name -> MainTab.entries.firstOrNull { it.name == name } }
                ?: if (savedState.get<Boolean>("tasks") == true) MainTab.TASKS else MainTab.CREATE,
            inputText = savedState.get<String>("input") ?: "",
            taskFilter = (savedState.get<Int>("filter") ?: 0).coerceIn(0, 2),
            taskLimit = (savedState.get<Int>("limit") ?: 20).coerceAtLeast(20),
        )
    )
    val uiState: StateFlow<LinkUiState> = _uiState.asStateFlow()

    private val _events = MutableSharedFlow<UiEvent>(extraBufferCapacity = 32)
    val events: SharedFlow<UiEvent> = _events.asSharedFlow()

    private var revision = 0
    private var batch = DirectBatch()
    private val batchItems = LinkedHashMap<Int, DirectBatch.Item>()
    private var placeholdersAdded = 0

    private val parseJobs = ConcurrentHashMap<String, Job>()
    private var docJob: Job? = null
    private var tickerJob: Job? = null

    private val restoringIds = ConcurrentHashMap.newKeySet<String>()
    private val biliBatchRunning = ConcurrentHashMap.newKeySet<Int>()

    // 123 Pan session lives purely in memory for the sheet lifecycle
    private data class PanLoc(val title: String, val parent: Long, val cursor: Long)
    private var panSession: Pan123? = null
    private var panScope: String = ""
    private val panHistory = ArrayDeque<PanLoc>()
    private var panJob: Job? = null
    private var panCurrentLoc: PanLoc = PanLoc("我的文件", 0L, 0L)

    init {
        if (savedState.get<Boolean>("parsed") == true && _uiState.value.inputText.isNotBlank()) {
            identify()
        }
        startTicker()
        refreshTasks()
    }

    private fun emitToast(msg: String) {
        _events.tryEmit(UiEvent.Toast(msg))
    }

    fun startTicker() {
        if (tickerJob?.isActive == true) return
        tickerJob = viewModelScope.launch {
            while (isActive) {
                refreshTasks()
                delay(1200L)
            }
        }
    }

    fun stopTicker() {
        tickerJob?.cancel()
        tickerJob = null
    }

    fun navigate(tab: MainTab, resetFilter: Boolean = true) {
        if (tab == MainTab.TASKS && resetFilter) {
            savedState["filter"] = 0
            savedState["limit"] = 20
            _uiState.update { it.copy(tab = tab, taskFilter = 0, taskLimit = 20) }
        } else {
            _uiState.update { it.copy(tab = tab) }
        }
        savedState["tasks"] = (tab == MainTab.TASKS)
        savedState["tabName"] = tab.name
        if (tab == MainTab.TASKS) refreshTasks()
    }

    fun onInputChange(newText: String) {
        val capped = if (newText.length > 16384) newText.substring(0, 16384) else newText
        if (capped == _uiState.value.inputText) return
        resetParsedState()
        savedState["input"] = capped
        savedState["parsed"] = false
        _uiState.update {
            it.copy(
                inputText = capped,
                summaryText = "微光下载器支持 B 站、123 云盘直链、Dropbox 和 HTTPS 媒体直链。",
            )
        }
    }

    /** Receives a validated LAN resolve direct URL into the normal input/planner flow; never auto-downloads. */
    fun handoffExternalUrlToPlanner(rawUrl: String) {
        val clean = LanSync.safePublicHttpsDownloadUrl(rawUrl)
        if (clean == null) {
            emitToast("直链未通过公开 HTTPS 安全校验，未填入下载。")
            return
        }
        onInputChange(clean)
        navigate(MainTab.CREATE)
        identify(clean)
    }

    fun clearInput() {
        resetParsedState()
        savedState["input"] = ""
        savedState["parsed"] = false
        _uiState.update {
            it.copy(
                inputText = "",
                summaryText = "微光下载器支持 B 站、123 云盘直链、Dropbox 和 HTTPS 媒体直链。",
            )
        }
    }

    fun pasteAndIdentify() {
        val clipText = try {
            val cm = app.getSystemService(ClipboardManager::class.java)
            if (cm != null && cm.hasPrimaryClip()) {
                val clip = cm.primaryClip
                if (clip != null && clip.itemCount > 0) clip.getItemAt(0).coerceToText(app)?.toString() else null
            } else null
        } catch (_: RuntimeException) {
            null
        }
        if (clipText.isNullOrBlank()) {
            emitToast("剪贴板暂无可用文本")
            return
        }
        val capped = if (clipText.length > 16384) clipText.substring(0, 16384) else clipText
        savedState["input"] = capped
        _uiState.update { it.copy(inputText = capped) }
        identify(capped)
    }

    fun handleIncomingShareText(sharedText: String) {
        val capped = if (sharedText.length > 16384) sharedText.substring(0, 16384) else sharedText
        savedState["input"] = capped
        navigate(MainTab.CREATE, resetFilter = false)
        _uiState.update { it.copy(inputText = capped) }
        identify(capped)
    }

    private fun resetParsedState() {
        revision++
        parseJobs.values.forEach { it.cancel() }
        parseJobs.clear()
        docJob?.cancel()
        docJob = null
        batch = DirectBatch()
        batchItems.clear()
        placeholdersAdded = 0
        _uiState.update {
            it.copy(
                plannedItems = emptyList(),
                directOptions = emptyMap(),
                biliStates = emptyMap(),
                dropboxStates = emptyMap(),
                unsupportedSeen = 0,
                batchModal = null,
                biliPickerModal = null,
                biliMultiConfirm = null,
                docLoading = false,
                docError = null,
            )
        }
    }

    fun identify(overrideText: String? = null) {
        val source = overrideText ?: _uiState.value.inputText
        resetParsedState()
        val planned = LinkPlanner.plan(source)
        if (planned.tooMany) {
            savedState["parsed"] = false
            _uiState.update { it.copy(summaryText = planned.summaryText()) }
            return
        }
        val opts = LinkedHashMap<Int, DirectPickOptions>()
        val bili = LinkedHashMap<Int, BiliCardState>()
        val dropbox = LinkedHashMap<Int, AsyncPanelState>()
        for (item in planned.items) {
            if (item.batchable) {
                val id = sha256Key(item.resolvedUrl)
                opts[item.line] = DirectPickOptions(wifiOnly = !transferIndex.contains("$id.file") &&
                    transferIndex.getBoolean("$id.wifi", false))
            }
            if (item.kind == LinkPlanner.Kind.BILI) bili[item.line] = BiliCardState()
            if (item.kind == LinkPlanner.Kind.DROPBOX_FILE) dropbox[item.line] = AsyncPanelState.Idle
        }
        savedState["parsed"] = planned.items.isNotEmpty()
        _uiState.update {
            it.copy(
                plannedItems = planned.items,
                directOptions = opts,
                biliStates = bili,
                dropboxStates = dropbox,
                unsupportedSeen = planned.unsupportedSeen,
                summaryText = planned.summaryText(),
            )
        }
    }

    fun toggleDirectOption(
        line: Int,
        selected: Boolean? = null,
        wifiOnly: Boolean? = null,
        rememberSealed: Boolean? = null,
    ) {
        _uiState.update { state ->
            val current = state.directOptions[line] ?: DirectPickOptions()
            val updated = current.copy(
                selected = selected ?: current.selected,
                wifiOnly = wifiOnly ?: current.wifiOnly,
                rememberSealed = rememberSealed ?: current.rememberSealed,
                error = null,
            )
            state.copy(directOptions = state.directOptions + (line to updated))
        }
    }

    fun toggleAllBatchPicks() {
        _uiState.update { state ->
            val batchRows = state.plannedItems.filter { it.batchable }
            if (batchRows.isEmpty()) return@update state
            val allSelected = batchRows.all { state.directOptions[it.line]?.selected == true }
            val target = !allSelected
            val next = state.directOptions.toMutableMap()
            for (row in batchRows) {
                val cur = next[row.line] ?: DirectPickOptions()
                next[row.line] = cur.copy(selected = target)
            }
            state.copy(directOptions = next)
        }
    }

    fun downloadDirectSingle(item: LinkPlanner.Item) {
        val opts = _uiState.value.directOptions[item.line] ?: DirectPickOptions()
        if (!opts.rememberSealed) {
            enqueue(item.resolvedUrl, item.resolvedUrl, item.filename, null, null, -1L, null, opts.wifiOnly)
            return
        }
        val rev = revision
        val jobKey = "direct:${item.line}"
        parseJobs[jobKey]?.cancel()
        _uiState.update { state ->
            val cur = state.directOptions[item.line] ?: DirectPickOptions()
            state.copy(directOptions = state.directOptions + (item.line to cur.copy(sealing = true, error = null)))
        }
        parseJobs[jobKey] = viewModelScope.launch {
            try {
                val sealed = withContext(Dispatchers.IO) {
                    ResumeLink.seal(sha256Key(item.resolvedUrl), item.resolvedUrl)
                }
                if (revision != rev) return@launch
                _uiState.update { state ->
                    val cur = state.directOptions[item.line] ?: DirectPickOptions()
                    state.copy(directOptions = state.directOptions + (item.line to cur.copy(sealing = false, error = null)))
                }
                val stillChecked = _uiState.value.directOptions[item.line]?.rememberSealed == true
                if (stillChecked) {
                    enqueue(item.resolvedUrl, item.resolvedUrl, item.filename, null, null, -1L, sealed, opts.wifiOnly)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                if (revision != rev) return@launch
                _uiState.update { state ->
                    val cur = state.directOptions[item.line] ?: DirectPickOptions()
                    state.copy(
                        directOptions = state.directOptions + (
                            item.line to cur.copy(
                                sealing = false,
                                error = "本机无法加密。可取消勾选后重新下载。"
                            )
                        )
                    )
                }
            }
        }
    }

    fun cancelDirectSeal(line: Int) {
        parseJobs.remove("direct:$line")?.cancel()
        _uiState.update { state ->
            val cur = state.directOptions[line] ?: DirectPickOptions()
            state.copy(directOptions = state.directOptions + (line to cur.copy(sealing = false)))
        }
    }

    fun prepareBatchSummary() {
        val state = _uiState.value
        for (row in state.plannedItems) {
            if (!row.batchable) continue
            val opts = state.directOptions[row.line] ?: DirectPickOptions()
            var entry = batchItems[row.line]
            if (entry == null) {
                entry = DirectBatch.Item(
                    row.resolvedUrl,
                    row.filename,
                    true,
                    opts.selected,
                    opts.wifiOnly,
                    opts.rememberSealed,
                )
                batchItems[row.line] = entry
                batch.add(entry)
            } else {
                entry.selected = opts.selected
                entry.wifi = opts.wifiOnly
                entry.sealed = opts.rememberSealed
            }
        }
        while (placeholdersAdded < state.unsupportedSeen) {
            batch.add(DirectBatch.Item("", "不支持", false, true, false, false))
            placeholdersAdded++
        }
        viewModelScope.launch {
            val plan = withContext(Dispatchers.IO) {
                val index = DirectBatch.index(
                    { id -> TransferService.scheduled(id) },
                    { id -> alreadySavedBlocking(id) }
                )
                batch.plan(index)
            }
            val modal = if (plan.added.isEmpty()) {
                BatchConfirmModal.Empty(plan.summary())
            } else {
                BatchConfirmModal.Confirm(plan.summary(), plan.settings(), plan.added)
            }
            _uiState.update { it.copy(batchModal = modal) }
        }
    }

    fun dismissBatchModal(cancelled: Boolean) {
        _uiState.update { it.copy(batchModal = null) }
        if (cancelled) emitToast("未加入任何文件")
    }

    fun confirmBatchQueue(added: List<DirectBatch.Item>) {
        _uiState.update { it.copy(batchModal = null) }
        batch.commit(added)
        _events.tryEmit(UiEvent.RequestNotifyPermission)
        viewModelScope.launch {
            val sealedList = ArrayList<String?>(added.size)
            val accepted = ArrayList<DirectBatch.Item>(added.size)
            withContext(Dispatchers.IO) {
                for (item in added) {
                    if (!item.sealed) {
                        sealedList.add(null)
                        accepted.add(item)
                    } else {
                        try {
                            sealedList.add(ResumeLink.seal(item.id, item.url))
                            accepted.add(item)
                        } catch (_: Exception) {
                            // uncommit below
                        }
                    }
                }
            }
            var queued = 0
            val doneIds = HashSet<String>()
            withContext(Dispatchers.IO) {
                for (i in accepted.indices) {
                    val item = accepted[i]
                    if (enqueueQuietBlocking(item.url, item.url, item.name, null, null, -1L, sealedList[i], item.wifi)) {
                        queued++
                        doneIds.add(item.id)
                    }
                }
            }
            for (item in added) {
                if (!doneIds.contains(item.id)) batch.uncommit(item.id)
            }
            val skipped = added.size - queued
            emitToast(
                if (skipped == 0) "已加入 $queued 个文件"
                else "已加入 $queued 个，跳过 $skipped 个，可再次确认重试"
            )
            if (queued > 0) navigate(MainTab.TASKS) else refreshTasks()
        }
    }

    fun copyExtractionCode(code: String) {
        try {
            val cm = app.getSystemService(ClipboardManager::class.java)
            cm?.setPrimaryClip(ClipData.newPlainText("提取码", code))
            emitToast("提取码已复制")
        } catch (_: RuntimeException) {
            emitToast("无法写入剪贴板")
        }
    }

    fun openExternalShare(url: String) {
        _events.tryEmit(UiEvent.OpenExternalUrl(url))
    }

    // --- Dropbox ---

    fun downloadDropbox(item: LinkPlanner.Item) {
        val rev = revision
        val jobKey = "dropbox:${item.line}"
        parseJobs[jobKey]?.cancel()
        _uiState.update { state ->
            state.copy(dropboxStates = state.dropboxStates + (item.line to AsyncPanelState.Loading("正在检查公开文件…")))
        }
        parseJobs[jobKey] = viewModelScope.launch {
            try {
                val url = withContext(Dispatchers.IO) { PublicMedia.cloud(item.resolvedUrl) }
                if (revision != rev) return@launch
                _uiState.update { state ->
                    state.copy(dropboxStates = state.dropboxStates + (item.line to AsyncPanelState.Idle))
                }
                enqueue(url, item.resolvedUrl, item.filename, null, null, -1L, null, false,
                    RecoveryPlan.simple(RecoveryPlan.Kind.SHARE))
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (revision != rev) return@launch
                val msg = when (e) {
                    is PublicMedia.Problem -> e.message ?: "无法读取文件"
                    is IllegalArgumentException -> "链接参数无效，请核对。"
                    else -> "读取失败，请检查网络或稍后重试。"
                }
                _uiState.update { state ->
                    state.copy(dropboxStates = state.dropboxStates + (item.line to AsyncPanelState.Error(msg)))
                }
            }
        }
    }

    fun cancelDropbox(line: Int) {
        parseJobs.remove("dropbox:$line")?.cancel()
        _uiState.update { state ->
            state.copy(dropboxStates = state.dropboxStates + (line to AsyncPanelState.Idle))
        }
    }

    // --- Bilibili ---

    fun inspectBiliVideo(item: LinkPlanner.Item) {
        val rev = revision
        val key = "bili:${item.line}"
        parseJobs[key]?.cancel()
        _uiState.update { state ->
            state.copy(biliStates = state.biliStates + (item.line to BiliCardState(loading = true)))
        }
        parseJobs[key] = viewModelScope.launch {
            try {
                val video = withContext(Dispatchers.IO) { PublicMedia.inspect(item.url) }
                if (revision != rev) return@launch
                _uiState.update { state ->
                    state.copy(
                        biliStates = state.biliStates + (
                            item.line to BiliCardState(video = video, selectedPartIndex = video.index)
                        )
                    )
                }
                loadBiliStream(item.line, video, video.parts[video.index], 0)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (revision != rev) return@launch
                val msg = when (e) {
                    is PublicMedia.Problem -> e.message ?: "读取失败"
                    is IllegalArgumentException -> "链接或分集参数无效，请核对。"
                    else -> "读取失败，请检查网络或稍后重试。"
                }
                _uiState.update { state ->
                    state.copy(biliStates = state.biliStates + (item.line to BiliCardState(error = msg)))
                }
            }
        }
    }

    fun cancelBiliInspect(line: Int) {
        parseJobs.remove("bili:$line")?.cancel()
        parseJobs.remove("bili_stream:$line")?.cancel()
        _uiState.update { state ->
            state.copy(biliStates = state.biliStates + (line to BiliCardState()))
        }
    }

    fun selectBiliPart(line: Int, partIndex: Int) {
        val cur = _uiState.value.biliStates[line] ?: return
        val video = cur.video ?: return
        if (partIndex !in video.parts.indices) return
        _uiState.update { state ->
            state.copy(
                biliPickerModal = null,
                biliStates = state.biliStates + (line to cur.copy(selectedPartIndex = partIndex))
            )
        }
        loadBiliStream(line, video, video.parts[partIndex], 0)
    }

    fun loadBiliStream(line: Int, video: PublicMedia.Video, part: PublicMedia.Part, requestedQuality: Int) {
        val rev = revision
        val key = "bili_stream:$line"
        parseJobs[key]?.cancel()
        _uiState.update { state ->
            val cur = state.biliStates[line] ?: return@update state
            state.copy(
                biliPickerModal = null,
                biliStates = state.biliStates + (
                    line to cur.copy(
                        streamState = BiliStreamState(loading = true, requestedQuality = requestedQuality)
                    )
                )
            )
        }
        parseJobs[key] = viewModelScope.launch {
            try {
                val stream = withContext(Dispatchers.IO) { PublicMedia.stream(video, part, requestedQuality) }
                if (revision != rev) return@launch
                _uiState.update { state ->
                    val cur = state.biliStates[line] ?: return@update state
                    state.copy(
                        biliStates = state.biliStates + (
                            line to cur.copy(
                                streamState = BiliStreamState(
                                    loading = false,
                                    stream = stream,
                                    requestedQuality = requestedQuality,
                                )
                            )
                        )
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (revision != rev) return@launch
                val msg = when (e) {
                    is PublicMedia.Problem -> e.message ?: "读取失败"
                    is IllegalArgumentException -> "链接或分集参数无效，请核对。"
                    else -> "读取失败，请检查网络或稍后重试。"
                }
                _uiState.update { state ->
                    val cur = state.biliStates[line] ?: return@update state
                    state.copy(
                        biliStates = state.biliStates + (
                            line to cur.copy(streamState = BiliStreamState(error = msg, requestedQuality = requestedQuality))
                        )
                    )
                }
            }
        }
    }

    fun cancelBiliStream(line: Int) {
        parseJobs.remove("bili_stream:$line")?.cancel()
        _uiState.update { state ->
            val cur = state.biliStates[line] ?: return@update state
            state.copy(biliStates = state.biliStates + (line to cur.copy(streamState = BiliStreamState())))
        }
    }

    fun openBiliPartPicker(line: Int) {
        val cur = _uiState.value.biliStates[line] ?: return
        val video = cur.video ?: return
        _uiState.update {
            it.copy(biliPickerModal = BiliPickerModal.Parts(line, video, cur.selectedPartIndex))
        }
    }

    fun openBiliQualityPicker(line: Int) {
        val cur = _uiState.value.biliStates[line] ?: return
        val video = cur.video ?: return
        val stream = cur.streamState.stream ?: return
        val part = video.parts[cur.selectedPartIndex]
        _uiState.update {
            it.copy(biliPickerModal = BiliPickerModal.Qualities(line, video, part, stream))
        }
    }

    fun dismissBiliPicker() {
        _uiState.update { it.copy(biliPickerModal = null) }
    }

    fun openBiliMultiPicker(line: Int) {
        val cur = _uiState.value.biliStates[line] ?: return
        val video = cur.video ?: return
        _uiState.update { it.copy(biliPickerModal = BiliPickerModal.MultiParts(line, video, "")) }
    }

    fun setBiliMultiQuery(rowKey: Int, query: String) {
        val modal = _uiState.value.biliPickerModal as? BiliPickerModal.MultiParts ?: return
        if (modal.rowKey != rowKey) return
        _uiState.update { it.copy(biliPickerModal = modal.copy(query = query.take(64))) }
    }

    fun toggleBiliMultiPart(line: Int, cid: Long, checked: Boolean) {
        val cur = _uiState.value.biliStates[line] ?: return
        val video = cur.video ?: return
        if (video.parts.count { it.cid == cid } != 1) return
        val next = BiliMultiSelect.toggle(cur.checkedPartCids, cid, checked)
        _uiState.update { state ->
            state.copy(biliStates = state.biliStates + (line to cur.copy(checkedPartCids = next)))
        }
    }

    fun setBiliMultiVisible(line: Int, visibleCids: List<Long>, checked: Boolean) {
        val cur = _uiState.value.biliStates[line] ?: return
        val video = cur.video ?: return
        val allowed = video.parts.map { it.cid }.toSet()
        val safeVisible = visibleCids.filter { allowed.contains(it) }
        val next = BiliMultiSelect.toggleVisible(cur.checkedPartCids, safeVisible, checked)
        _uiState.update { state ->
            state.copy(biliStates = state.biliStates + (line to cur.copy(checkedPartCids = next)))
        }
    }

    fun setBiliMultiRangeInput(line: Int, text: String) {
        val modal = _uiState.value.biliPickerModal as? BiliPickerModal.MultiParts ?: return
        if (modal.rowKey != line) return
        _uiState.update { it.copy(biliPickerModal = modal.copy(rangeInput = text.take(120))) }
    }

    fun applyBiliMultiRange(line: Int) {
        val modal = _uiState.value.biliPickerModal as? BiliPickerModal.MultiParts ?: return
        if (modal.rowKey != line) return
        val res = setBiliMultiRange(line, modal.rangeInput)
        val hint = res?.second ?: "分集信息未加载"
        val updated = _uiState.value.biliPickerModal as? BiliPickerModal.MultiParts
        if (updated != null && updated.rowKey == line) {
            _uiState.update { it.copy(biliPickerModal = updated.copy(rangeHint = hint)) }
        }
    }

    fun setBiliMultiRange(line: Int, spec: String): Pair<Boolean, String>? {
        val cur = _uiState.value.biliStates[line] ?: return null
        val video = cur.video ?: return null
        val allCids = video.parts.map { it.cid }
        val numbers = video.parts.map { it.number }
        val parsed = BiliMultiSelect.parseRangeSpec(spec, cur.checkedPartCids, allCids, numbers)
        if (!parsed.ok) return false to "格式无效，请输入如 1-3,8 的集号"
        val next = BiliMultiSelect.selectionAfterRange(cur.checkedPartCids, parsed)
        val msg = parsed.summary(cur.checkedPartCids.size, next)
        _uiState.update { state ->
            state.copy(biliStates = state.biliStates + (line to cur.copy(checkedPartCids = next)))
        }
        return true to msg
    }

    fun setBiliMultiTargetQuality(line: Int, quality: Int) {
        val cur = _uiState.value.biliStates[line] ?: return
        val safe = maxOf(0, quality)
        _uiState.update { state ->
            state.copy(biliStates = state.biliStates + (line to cur.copy(multiTargetQuality = safe)))
        }
    }

    /** Open the local confirmation summary. Never resolves stream URLs or starts the service here. */
    fun confirmBiliMultiEnqueue(line: Int) {
        val cur = _uiState.value.biliStates[line] ?: return
        val video = cur.video ?: return
        val allCids = video.parts.map { it.cid }
        val numbers = video.parts.map { it.number }
        val labels = BiliMultiSelect.previewLabels(cur.checkedPartCids, allCids, numbers)
        if (labels.isEmpty()) return
        val tq = cur.multiTargetQuality
        _uiState.update { state ->
            state.copy(
                biliPickerModal = null,
                biliMultiConfirm = BiliMultiConfirmDialog(
                    rowKey = line, labels = labels,
                    qualityLabel = if (tq == 0) "自动（各集默认画质）" else "指定画质 ${tq}P（不可用集按实际可用画质）",
                    targetQuality = tq,
                    selectedCids = BiliMultiSelect.orderedSelectedCids(cur.checkedPartCids, allCids).toSet(),
                ),
            )
        }
    }

    fun confirmBiliMultiDialog(confirm: Boolean) {
        val dlg = _uiState.value.biliMultiConfirm ?: return
        _uiState.update { it.copy(biliMultiConfirm = null) }
        if (!confirm) return
        executeBiliMultiEnqueue(dlg.rowKey, dlg.targetQuality, dlg.selectedCids)
    }

    fun cancelBiliBatchEnqueue(line: Int) {
        parseJobs.remove("bili_batch:$line")?.cancel()
        biliBatchRunning.remove(line)
        _uiState.update { state ->
            val cur = state.biliStates[line] ?: return@update state
            state.copy(biliStates = state.biliStates + (line to cur.copy(batchBusy = false)))
        }
    }

    private fun executeBiliMultiEnqueue(line: Int, preferredQuality: Int, snapshotCids: Set<Long>) {
        val cur = _uiState.value.biliStates[line] ?: return
        val video = cur.video ?: return
        val rev = revision
        if (!biliBatchRunning.add(line)) {
            emitToast("该视频正在批量入队，请稍候。")
            return
        }
        val allCids = video.parts.map { it.cid }
        val chosenSet = BiliMultiSelect.orderedSelectedCids(snapshotCids, allCids).toSet()
        if (chosenSet.isEmpty()) {
            biliBatchRunning.remove(line)
            return
        }
        // Only consume the confirmed snapshot from current checks; later ticks never revive it.
        _uiState.update { state ->
            val latest = state.biliStates[line] ?: cur
            state.copy(
                biliStates = state.biliStates + (
                    line to latest.copy(
                        checkedPartCids = latest.checkedPartCids - chosenSet,
                        batchBusy = true,
                    )
                ),
            )
        }
        val jobKey = "bili_batch:$line"
        parseJobs.remove(jobKey)?.cancel()
        parseJobs[jobKey] = viewModelScope.launch {
            val submittedCids = java.util.Collections.synchronizedSet(mutableSetOf<Long>())
            var skippedExtra = 0
            try {
                _events.tryEmit(UiEvent.RequestNotifyPermission)
                val plan = withContext(Dispatchers.IO) {
                    BiliMultiSelect.planBatch(
                        chosenSet, allCids, preferredQuality,
                        { cid, q ->
                            val part = video.parts.firstOrNull { it.cid == cid } ?: return@planBatch null
                            val stream = PublicMedia.stream(video, part, q)
                            val rp = RecoveryPlan.bili(video.bv, part.cid, stream.quality, stream.audio != null)
                            val name = DocumentCopy.biliPartFileName(video.title, video.bv, part.number, stream.quality)
                            BiliMultiSelect.Resolved(stream.url, stream.audio, name, stream.quality,
                                stream.audio != null, part.cid, video.ref(part), rp.identity(),
                                stream.videoAlternates, stream.audioAlternates)
                        },
                        { key ->
                            val hash = if (key.startsWith("id:")) sha256Key(key.removePrefix("id:")) else ""
                            hash.isNotEmpty() && blockStateBlocking(hash) != null
                        },
                        object : BiliMultiSelect.Gate {
                            override fun stillValid(): Boolean =
                                isActive && revision == rev &&
                                    _uiState.value.biliStates[line]?.video?.bv == video.bv

                            override fun pauseBetweenParts() {
                                // Runs on Dispatchers.IO (never blocks main thread); poll isActive so cancellation is prompt.
                                var waited = 0L
                                while (waited < 350L) {
                                    if (!isActive || Thread.currentThread().isInterrupted()) throw CancellationException()
                                    val slice = minOf(50L, 350L - waited)
                                    Thread.sleep(slice)
                                    waited += slice
                                }
                            }
                        },
                    )
                }
                if (!isActive || revision != rev) return@launch
                var added = 0
                var legacyConflicts = 0
                for (r in plan.toEnqueue) {
                    if (!isActive || revision != rev) break
                    try {
                        val rp = RecoveryPlan.bili(video.bv, r.cid, r.quality, r.separateAudio)
                        val identity = rp.identity()
                        val hash = sha256Key(identity)
                        val part = video.parts.firstOrNull { it.cid == r.cid }
                        val legacyId = if (part != null) sha256Key("${video.ref(part)}#${r.quality}") else ""
                        if (legacyId.isNotEmpty() && (transferIndex.contains("$legacyId.name") || TransferService.scheduled(legacyId))) {
                            legacyConflicts++
                            continue
                        }
                        if (blockStateBlocking(hash) != null) {
                            skippedExtra++
                            continue
                        }
                        val req = Intent(app, TransferService::class.java)
                            .putExtra("id", hash).putExtra("name", r.name).putExtra("url", r.url)
                            .putExtra("ref", r.ref).putExtra("audio", r.audio)
                            .putExtra("urlBackups", r.videoAlternates.toTypedArray())
                            .putExtra("audioBackups", r.audioAlternates.toTypedArray())
                            .putExtra("expected", -1L).putExtra("wifi", false).putExtra("plan", rp.encode())
                        if (withContext(Dispatchers.IO) { TransferService.start(app, req) }) {
                            added++
                            submittedCids.add(r.cid)
                        } else {
                            skippedExtra++
                        }
                    } catch (e: CancellationException) {
                        throw e
                    } catch (_: Exception) { /* counted as skipped below */ }
                }
                if (!isActive || revision != rev) return@launch
                val skipped = (chosenSet.size - plan.toEnqueue.size) + legacyConflicts + skippedExtra
                val msg = if (plan.cancelled) "批量入队已取消，已提交 $added 集"
                    else if (skipped <= 0) "已加入 $added 集"
                    else "已加入 $added 集，跳过 $skipped 集（已存在或地址不可用）"
                emitToast(msg)
                refreshTasks()
                if (added > 0) navigate(MainTab.TASKS)
            } catch (e: CancellationException) {
                if (revision == rev && _uiState.value.biliStates[line]?.video?.bv == video.bv) {
                    val remaining = chosenSet - submittedCids
                    if (remaining.isNotEmpty()) {
                        _uiState.update { state ->
                            val latest = state.biliStates[line] ?: return@update state
                            state.copy(biliStates = state.biliStates + (line to latest.copy(
                                checkedPartCids = latest.checkedPartCids + remaining
                            )))
                        }
                    }
                    emitToast("批量入队已取消：已提交 ${submittedCids.size} 集，其余 ${remaining.size} 集保留勾选")
                }
                throw e
            } catch (_: Exception) {
                if (isActive && revision == rev) emitToast("批量入队未完成，请检查网络后重试未提交的集。")
            } finally {
                biliBatchRunning.remove(line)
                if (parseJobs[jobKey] === kotlin.coroutines.coroutineContext[Job]) {
                    parseJobs.remove(jobKey)
                }
                if (_uiState.value.biliStates[line]?.video?.bv == video.bv) {
                    _uiState.update { state ->
                        val latest = state.biliStates[line] ?: return@update state
                        state.copy(biliStates = state.biliStates + (line to latest.copy(batchBusy = false)))
                    }
                }
            }
        }
    }

    fun enqueueBili(video: PublicMedia.Video, part: PublicMedia.Part, stream: PublicMedia.Stream) {
        val ref = video.ref(part)
        val name = DocumentCopy.biliPartFileName(video.title, video.bv, part.number, stream.quality)
        if (stream.quality <= 0 || video.parts.count { it.cid == part.cid } != 1) {
            emitToast("分集或画质信息异常，请重新解析。")
            return
        }
        val plan = RecoveryPlan.bili(video.bv, part.cid, stream.quality, stream.audio != null)
        // Legacy IDs used page numbers. Never attach an old checkpoint to a new cid.
        val oldId = sha256Key("$ref#${stream.quality}")
        if (transferIndex.contains("$oldId.name") || TransferService.scheduled(oldId)) {
            emitToast("有同页码的旧版任务，请核对并处理旧记录后再添加。")
            navigate(MainTab.TASKS)
            return
        }
        enqueue(stream.url, plan.identity(), name, ref, stream.audio, -1L, null, false, plan, false,
            stream.videoAlternates.toTypedArray(), stream.audioAlternates.toTypedArray())
    }

    // --- System Documents (SAF) ---

    fun inspectDocuments(uris: List<Uri>) {
        if (uris.isEmpty()) return
        if (uris.size > 20) {
            emitToast("每次最多选择 20 个文件。")
            return
        }
        if (uris.any { it.scheme != "content" }) {
            emitToast("请选择可读取的文件。")
            return
        }
        docJob?.cancel()
        _uiState.update { it.copy(docLoading = true, docError = null) }
        docJob = viewModelScope.launch {
            try {
                val proposals = withContext(Dispatchers.IO) {
                    uris.map { uri ->
                        app.contentResolver.query(uri, arrayOf("_display_name", "_size"), null, null, null)?.use { c ->
                            if (!c.moveToFirst()) throw IOException()
                            val rawName = c.getString(c.getColumnIndexOrThrow("_display_name"))
                            val name = DocumentCopy.safeName(rawName)
                            val sizeIdx = c.getColumnIndex("_size")
                            val size = if (sizeIdx < 0 || c.isNull(sizeIdx)) -1L else c.getLong(sizeIdx)
                            DocProposal(uri, sha256Key("doc:$uri"), name, size)
                        } ?: throw IOException()
                    }
                }
                _uiState.update { it.copy(docLoading = false, docModal = proposals) }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                _uiState.update {
                    it.copy(docLoading = false, docError = "读取文件信息失败，请检查权限或重试。")
                }
            }
        }
    }

    fun cancelDocuments() {
        docJob?.cancel()
        _uiState.update { it.copy(docLoading = false, docError = null, docModal = null) }
    }

    fun confirmDocuments(proposals: List<DocProposal>) {
        _uiState.update { it.copy(docModal = null) }
        _events.tryEmit(UiEvent.RequestNotifyPermission)
        viewModelScope.launch {
            var added = 0
            withContext(Dispatchers.IO) {
                for (p in proposals) {
                    try {
                        if (TransferService.scheduled(p.id) || alreadySavedBlocking(p.id)) continue
                        val req = Intent(app, TransferService::class.java)
                            .putExtra("doc", p.uri)
                            .putExtra("id", p.id)
                            .putExtra("name", p.name)
                            .putExtra("size", p.size)
                        if (TransferService.start(app, req)) added++
                    } catch (_: Exception) {
                        // skipped count reported
                    }
                }
            }
            emitToast("已加入 $added 个，重复或不可用 ${proposals.size - added} 个")
            navigate(MainTab.TASKS)
        }
    }

    // --- 123 Cloud Sheet ---

    fun openPanSheet() {
        panHistory.clear()
        panCurrentLoc = PanLoc("我的文件", 0L, 0L)
        _uiState.update {
            it.copy(panSheet = PanSheetState(visible = true, tokenError = null, stage = PanStage.Connect))
        }
    }

    fun dismissPanSheet() {
        panJob?.cancel()
        panJob = null
        panSession?.close()
        panSession = null
        panScope = ""
        panHistory.clear()
        _uiState.update { it.copy(panSheet = PanSheetState(visible = false)) }
    }

    fun connectPan(rawToken: String) {
        val created = try {
            Pan123(rawToken)
        } catch (e: IOException) {
            _uiState.update {
                it.copy(panSheet = it.panSheet.copy(tokenError = e.message ?: "请填写有效的访问令牌"))
            }
            return
        }
        panSession?.close()
        panSession = created
        panScope = sha256Key(rawToken.trim().replaceFirst(Regex("(?i)^Bearer +"), ""))
        panHistory.clear()
        loadPanLocation(PanLoc("我的文件", 0L, 0L))
    }

    private fun loadPanLocation(loc: PanLoc) {
        panJob?.cancel()
        panCurrentLoc = loc
        _uiState.update {
            it.copy(panSheet = it.panSheet.copy(tokenError = null, stage = PanStage.Loading("正在读取文件…")))
        }
        val session = panSession ?: return
        panJob = viewModelScope.launch {
            try {
                val page = withContext(Dispatchers.IO) { session.list(loc.parent, loc.cursor) }
                _uiState.update {
                    it.copy(
                        panSheet = it.panSheet.copy(
                            stage = PanStage.Browse(loc.title, page.files, page.next, panHistory.isNotEmpty())
                        )
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (e is Pan123.Authorization) {
                    _uiState.update {
                        it.copy(
                            panSheet = it.panSheet.copy(
                                stage = PanStage.Error("授权失效或权限不足，请检查开放平台令牌。", authExpired = true)
                            )
                        )
                    }
                } else {
                    val msg = if (e is PublicMedia.Problem) (e.message ?: "读取失败")
                    else "读取失败，请检查网络或稍后重试。"
                    _uiState.update {
                        it.copy(panSheet = it.panSheet.copy(stage = PanStage.Error(msg, authExpired = false)))
                    }
                }
            }
        }
    }

    fun panRetryCurrent() {
        val st = _uiState.value.panSheet.stage
        if (st is PanStage.Error && st.authExpired) {
            panSession?.close()
            panSession = null
            _uiState.update {
                it.copy(panSheet = it.panSheet.copy(tokenError = null, stage = PanStage.Connect))
            }
        } else {
            loadPanLocation(panCurrentLoc)
        }
    }

    fun panGoBack() {
        if (panHistory.isEmpty()) return
        loadPanLocation(panHistory.removeFirst())
    }

    fun panOpenFolder(entry: Pan123.Entry) {
        panHistory.addFirst(panCurrentLoc)
        loadPanLocation(PanLoc(entry.name, entry.id, 0L))
    }

    fun panNextPage(nextCursor: Long) {
        panHistory.addFirst(panCurrentLoc)
        loadPanLocation(PanLoc(panCurrentLoc.title, panCurrentLoc.parent, nextCursor))
    }

    fun panSelectFile(entry: Pan123.Entry) {
        _uiState.update {
            it.copy(panSheet = it.panSheet.copy(stage = PanStage.Confirm(entry)))
        }
    }

    fun panBackToList() {
        loadPanLocation(panCurrentLoc)
    }

    fun panResolveAndEnqueue(item: Pan123.Entry) {
        val session = panSession ?: return
        panJob?.cancel()
        _uiState.update {
            it.copy(panSheet = it.panSheet.copy(stage = PanStage.Loading("正在获取下载地址…")))
        }
        panJob = viewModelScope.launch {
            try {
                val url = withContext(Dispatchers.IO) { session.link(item.id) }
                val identity = "pan123:$panScope:${item.id}:${item.etag}:${item.size}"
                dismissPanSheet()
                enqueue(url, identity, item.name, null, null, item.size, null, false)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                val msg = if (e is Pan123.Authorization) "授权失效或权限不足，请检查开放平台令牌。"
                else if (e is PublicMedia.Problem) (e.message ?: "获取地址失败")
                else "读取失败，请检查网络或稍后重试。"
                _uiState.update {
                    it.copy(
                        panSheet = it.panSheet.copy(
                            stage = PanStage.Error(msg, authExpired = e is Pan123.Authorization)
                        )
                    )
                }
            }
        }
    }

    // --- Task List Management ---

    fun setTaskFilter(filter: Int) {
        val next = filter.coerceIn(0, 2)
        savedState["filter"] = next
        savedState["limit"] = 20
        _uiState.update { it.copy(taskFilter = next, taskLimit = 20) }
        refreshTasks()
    }

    fun loadMoreTasks() {
        val nextLimit = _uiState.value.taskLimit + 20
        savedState["limit"] = nextLimit
        _uiState.update { it.copy(taskLimit = nextLimit) }
        refreshTasks()
    }

    fun refreshTasks() {
        viewModelScope.launch {
            val snapshot = withContext(Dispatchers.IO) { buildTaskSnapshot(_uiState.value.taskFilter, _uiState.value.taskLimit) }
            _uiState.update {
                it.copy(
                    taskCards = snapshot.cards,
                    legacyCards = snapshot.legacyRows,
                    legacyError = snapshot.legacyError,
                    totalCount = snapshot.total,
                    finishedCount = snapshot.finished,
                    shownCount = snapshot.shown,
                    hasMore = snapshot.shown > it.taskLimit,
                    runningCount = snapshot.running,
                    queuedCount = snapshot.queued,
                    pausedCount = snapshot.paused,
                    restorableSealedCount = snapshot.restorableSealed,
                )
            }
        }
    }

    private data class TasksSnapshot(
        val cards: List<TaskSnapshot.Card>,
        val legacyRows: List<LegacyTaskItem>,
        val legacyError: Boolean,
        val total: Int,
        val finished: Int,
        val shown: Int,
        val running: Int,
        val queued: Int,
        val paused: Int,
        val restorableSealed: Int,
    )

    private fun buildTaskSnapshot(filter: Int, limit: Int): TasksSnapshot {
        val allIds = indexedIds()
        var shown = 0
        var total = 0
        var finished = 0

        fun include(done: Boolean): Boolean {
            total++
            if (done) finished++
            if ((filter == 1 && done) || (filter == 2 && !done)) return false
            return ++shown <= limit
        }

        val cards = ArrayList<TaskSnapshot.Card>()
        var running = 0
        var queued = 0
        var paused = 0
        var restorableSealed = 0

        for (id in allIds) {
            val checking = TransferService.needsCheck(app, id)
            val file = if (checking) null else transferIndex.getString("$id.file", null)
            val sealed = if (checking) null else transferIndex.getString("$id.sealed", null)
            val phaseStr = TransferService.stateName(id)
            if (file == null) {
                when (phaseStr) {
                    "排队中" -> queued++
                    "传输中" -> running++
                    "已暂停" -> paused++
                    else -> if (!TransferService.pending.containsKey(id) && sealed != null) restorableSealed++
                }
            }
            if (!include(file != null)) continue

            if (checking) {
                cards.add(TaskSnapshot.checking(id, transferIndex.getString("$id.name", "文件")))
                continue
            }
            val doc = transferIndex.getBoolean("$id.doc", false)
            val pan = transferIndex.getBoolean("$id.pan", false)
            val wifi = transferIndex.getBoolean("$id.wifi", false)
            val name = transferIndex.getString("$id.name", "文件") ?: "文件"
            val storedStatus = transferIndex.getString(id, "等待下载") ?: "等待下载"
            val qState = TransferService.queue.state(id)
            val hasWriter = TransferService.queue.hasWriter(id)
            val hasPending = TransferService.pending.containsKey(id)
            var cpBytes = 0L
            var cpTotal = -1L
            if (file == null && qState == null && !hasPending && !doc) {
                val cp = RangeFile.checkpointProgress(File(app.filesDir, "transfers/$id/primary"))
                if (cp != null) {
                    cpBytes = cp[0]
                    cpTotal = cp[1]
                }
            }
            val card = TaskSnapshot.build(
                id, name, storedStatus, file, sealed, pan, doc, wifi,
                qState, hasWriter, hasPending, cpBytes, cpTotal
            )
            if (file == null && !hasPending && !hasWriter && qState == null) {
                val plan = RecoveryPlan.read(transferIndex.getString("$id.plan", null), doc, pan)
                val hint = if (sealed != null) "点击恢复下载，使用本机加密直链" else plan.hint(wifi)
                cards.add(TaskSnapshot.recovery(card, hint,
                    sealed == null && (plan.kind == RecoveryPlan.Kind.BILI || doc),
                    transferIndex.getBoolean("$id.paused", false) || storedStatus == "已暂停"))
            } else cards.add(card)
        }

        val legacyRows = ArrayList<LegacyTaskItem>()
        var legacyError = false
        val allLegacy = legacyPrefs.all
        if (allLegacy.isNotEmpty()) {
            val ids = allLegacy.values.filterIsInstance<Long>().toLongArray()
            if (ids.isNotEmpty()) {
                try {
                    downloadManager.query(DownloadManager.Query().setFilterById(*ids))?.use { c ->
                        while (c.moveToNext()) {
                            val id = c.getLong(c.getColumnIndexOrThrow(DownloadManager.COLUMN_ID))
                            val size = c.getLong(c.getColumnIndexOrThrow(DownloadManager.COLUMN_TOTAL_SIZE_BYTES))
                            val got = c.getLong(c.getColumnIndexOrThrow(DownloadManager.COLUMN_BYTES_DOWNLOADED_SO_FAR))
                            val state = c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS))
                            if (!include(state == DownloadManager.STATUS_SUCCESSFUL)) continue
                            val detail = when (state) {
                                DownloadManager.STATUS_SUCCESSFUL -> "已完成 · Download / Link"
                                DownloadManager.STATUS_RUNNING -> if (size > 0) "下载中 ${got * 100 / size}%" else "下载中"
                                DownloadManager.STATUS_FAILED -> "下载失败，请检查直链和网络后重试。"
                                DownloadManager.STATUS_PAUSED -> "已暂停，等待系统重试"
                                else -> "等待下载"
                            }
                            val prefKey = allLegacy.entries.firstOrNull { it.value == id }?.key
                            val title = c.getString(c.getColumnIndexOrThrow(DownloadManager.COLUMN_TITLE)) ?: "文件"
                            legacyRows.add(LegacyTaskItem(id, state, title, detail, prefKey))
                        }
                    }
                } catch (_: RuntimeException) {
                    legacyError = true
                }
            }
        }
        return TasksSnapshot(cards, legacyRows, legacyError, total, finished, shown, running, queued, paused, restorableSealed)
    }

    private fun indexedIds(): List<String> {
        val ids = ArrayList<String>()
        for (k in transferIndex.all.keys) {
            if (k.endsWith(".name")) ids.add(k.substring(0, k.length - 5))
        }
        ids.sortWith { a, b ->
            java.lang.Long.compare(transferIndex.getLong("$b.time", 0L), transferIndex.getLong("$a.time", 0L))
        }
        return ids
    }

    fun pauseTask(id: String) {
        if (!TransferService.pause(app, id)) emitToast("任务状态已改变。")
        refreshTasks()
    }

    fun resumeTask(id: String) {
        viewModelScope.launch {
            if (transferIndex.getBoolean("$id.doc", false) && !TransferService.pending.containsKey(id)) {
                if (withContext(Dispatchers.IO) { alreadySavedBlocking(id) }) {
                    emitToast("任务已存在或成品待核对。")
                    return@launch
                }
                navigate(MainTab.CREATE)
                _events.tryEmit(UiEvent.PickDocument)
                return@launch
            }
            val error = withContext(Dispatchers.IO) { resumeBlocking(id) }
            emitToast(error ?: "已重新排队")
            refreshTasks()
        }
    }

    /** Only user actions call this. A refresh never contacts a source or starts a transfer. */
    private fun resumeBlocking(id: String): String? {
        if (!restoringIds.add(id)) return "正在恢复该任务。"
        try {
            val pending = TransferService.pending[id]
            val raw = transferIndex.getString("$id.plan", null)
            val plan = RecoveryPlan.read(raw, transferIndex.getBoolean("$id.doc", false),
                transferIndex.getBoolean("$id.pan", false))
            if (plan.kind != RecoveryPlan.Kind.BILI) {
                if (pending == null) return "请重新导入链接或选择原文件。"
                return if (TransferService.start(app, pending)) null else "暂时无法继续，请检查任务状态或存储空间。"
            }
            val generation = transferIndex.getString("$id.generation", null) ?: return "任务信息不完整，请重新选择。"
            if (sha256Key(plan.identity()) != id) return "任务身份不匹配，请重新选择。"
            if (alreadySavedBlocking(id)) return "任务正在执行、已保存或成品待核对。"
            val video = PublicMedia.inspect("https://www.bilibili.com/video/${plan.bv}/")
            val position = plan.locate(video.bv, video.parts.map { it.cid })
            if (position < 0) return "原分集已缺失或重复，请重新选择分集。"
            val part = video.parts[position]
            val stream = PublicMedia.stream(video, part, plan.quality)
            if (!plan.accepts(stream.quality, stream.audio != null))
                return "原画质或音视频组合已不可用，请重新选择。"
            val name = transferIndex.getString("$id.name", null) ?: return "任务已移除。"
            val request = Intent(app, TransferService::class.java)
                .putExtra("id", id).putExtra("name", name).putExtra("plan", plan.encode())
                .putExtra("restoreGeneration", generation).putExtra("ref", video.ref(part))
                .putExtra("url", stream.url).putExtra("audio", stream.audio)
                .putExtra("urlBackups", stream.videoAlternates.toTypedArray())
                .putExtra("audioBackups", stream.audioAlternates.toTypedArray())
                .putExtra("wifi", transferIndex.getBoolean("$id.wifi", false))
            return if (TransferService.start(app, request)) null else "任务状态已变化或存储空间不足，请刷新。"
        } catch (_: Exception) {
            return "恢复失败，请检查网络和文件授权，或重新导入。"
        } finally {
            restoringIds.remove(id)
        }
    }

    fun restoreSealedTask(id: String, name: String) {
        val sealed = transferIndex.getString("$id.sealed", null) ?: return
        if (!restoringIds.add(id)) return
        viewModelScope.launch {
            try {
                val url = withContext(Dispatchers.IO) {
                    if (alreadySavedBlocking(id)) return@withContext null
                    val u = ResumeLink.open(id, sealed)
                    if (sha256Key(u) != id || !u.startsWith("https://")) throw IllegalArgumentException()
                    u
                }
                if (url == null) {
                    emitToast("任务已存在或成品待核对，请查看下载任务。")
                } else if (sealed == transferIndex.getString("$id.sealed", null) && !transferIndex.contains("$id.file")) {
                    enqueue(url, url, name, null, null, -1L, sealed, transferIndex.getBoolean("$id.wifi", false), restoreSealed = true)
                }
            } catch (_: Exception) {
                emitToast("本机无法解密，请重新导入原链接。")
            } finally {
                restoringIds.remove(id)
                refreshTasks()
            }
        }
    }

    fun restoreAllSealed() {
        if (_uiState.value.bulkRestoring) return
        val ids = indexedIds().sortedBy { transferIndex.getLong("$it.time", 0L) }
        val targets = ids.mapNotNull { id ->
            val sealed = transferIndex.getString("$id.sealed", null)
            if (sealed != null && !transferIndex.contains("$id.file")
                && !TransferService.scheduled(id) && !TransferService.pending.containsKey(id)
            ) {
                Triple(id, transferIndex.getString("$id.name", "文件") ?: "文件", sealed)
            } else null
        }
        if (targets.isEmpty()) {
            emitToast("没有可恢复的已加密链接。")
            return
        }
        _uiState.update { it.copy(bulkRestoring = true) }
        viewModelScope.launch {
            val opened = ArrayList<Array<String>>()
            var bad = 0
            withContext(Dispatchers.IO) {
                for ((id, name, sealed) in targets) {
                    if (alreadySavedBlocking(id)) continue
                    try {
                        val url = ResumeLink.open(id, sealed)
                        if (sha256Key(url) != id || !url.startsWith("https://")) throw IllegalArgumentException()
                        opened.add(arrayOf(id, name, sealed, url))
                    } catch (_: Exception) {
                        bad++
                    }
                }
            }
            var queued = 0
            withContext(Dispatchers.IO) {
                for (entry in opened) {
                    val id = entry[0]
                    val name = entry[1]
                    val sealed = entry[2]
                    val url = entry[3]
                    if (sealed == transferIndex.getString("$id.sealed", null) && !transferIndex.contains("$id.file")
                        && enqueueQuietBlocking(url, url, name, null, null, -1L, sealed, transferIndex.getBoolean("$id.wifi", false), restoreSealed = true)
                    ) {
                        queued++
                    }
                }
            }
            _uiState.update { it.copy(bulkRestoring = false) }
            emitToast(if (bad == 0) "已恢复 $queued 项" else "已恢复 $queued 项，$bad 项无法解密")
            refreshTasks()
        }
    }

    fun pauseAllTasks() {
        var count = 0
        for (id in indexedIds()) {
            if (!transferIndex.contains("$id.file") && TransferService.pause(app, id)) count++
        }
        emitToast(if (count == 0) "没有排队或传输中的任务。" else "已暂停 $count 项")
        refreshTasks()
    }

    fun resumeAllTasks() {
        viewModelScope.launch {
            val started = withContext(Dispatchers.IO) {
                indexedIds().sortedBy { transferIndex.getLong("$it.time", 0L) }.count { id ->
                    !transferIndex.contains("$id.file") && TransferService.paused(id) &&
                        !TransferService.queue.hasWriter(id) && resumeBlocking(id) == null
                }
            }
            emitToast(if (started == 0) "没有可继续的任务，请逐项检查。" else "已重新排队 $started 项")
            refreshTasks()
        }
    }

    fun requestDiscard(id: String, name: String) {
        _uiState.update { it.copy(discardTarget = id to name) }
    }

    fun confirmDiscard(confirm: Boolean) {
        val target = _uiState.value.discardTarget
        _uiState.update { it.copy(discardTarget = null) }
        if (!confirm || target == null) return
        viewModelScope.launch {
            val ok = withContext(Dispatchers.IO) { TransferService.discard(app, target.first) }
            if (!ok) emitToast("任务状态已改变或临时文件无法清理。")
            refreshTasks()
        }
    }

    fun requestForget(id: String, legacy: Boolean) {
        _uiState.update { it.copy(forgetTarget = id to legacy) }
    }

    fun confirmForget(confirm: Boolean) {
        val target = _uiState.value.forgetTarget
        _uiState.update { it.copy(forgetTarget = null) }
        if (!confirm || target == null) return
        val (id, legacy) = target
        if (legacy) {
            legacyPrefs.edit().remove(id).apply()
        } else if (transferIndex.contains("$id.file") && !TransferService.scheduled(id)) {
            viewModelScope.launch {
                if (!withContext(Dispatchers.IO) { TransferService.forget(app, id) })
                    emitToast("记录仍需核对，请检查文件和访问权限。")
                refreshTasks()
            }
            return
        }
        refreshTasks()
    }

    fun requestRemoveIdle() {
        _uiState.update { it.copy(showRemoveIdleConfirm = true) }
    }

    fun confirmRemoveIdle(confirm: Boolean) {
        _uiState.update { it.copy(showRemoveIdleConfirm = false) }
        if (!confirm) return
        viewModelScope.launch {
            val (removed, failed) = withContext(Dispatchers.IO) {
                var rem = 0
                var fail = 0
                for (id in indexedIds()) {
                    if (transferIndex.contains("$id.file")) continue
                    val phase = TransferService.stateName(id)
                    if (phase != "排队中" && phase != "已暂停") continue
                    if (TransferService.discard(app, id)) rem++ else fail++
                }
                rem to fail
            }
            emitToast(if (failed == 0) "已移除 $removed 项" else "已移除 $removed 项，$failed 项仍有写入者")
            refreshTasks()
        }
    }

    fun openCompletedTask(id: String) {
        val raw = transferIndex.getString("$id.file", null)
        if (raw == null) {
            emitToast("请到 Download/Link 查看文件。")
            return
        }
        val uri = Uri.parse(raw)
        val mime = try {
            app.contentResolver.getType(uri)
        } catch (_: RuntimeException) {
            null
        }
        viewModelScope.launch {
            val readable = withContext(Dispatchers.IO) {
                try {
                    !TransferService.hasJournal(app, id) &&
                        app.contentResolver.openFileDescriptor(uri, "r")?.use { true } == true
                } catch (_: IOException) { false }
                  catch (_: RuntimeException) { false }
            }
            if (readable) _events.tryEmit(UiEvent.OpenUri(uri, mime))
            else emitToast("无法读取成品，已保留记录。请检查 Download/Link 或重新授权。")
        }
    }

    fun openLegacyTask(legacyId: Long) {
        try {
            val uri = downloadManager.getUriForDownloadedFile(legacyId)
            if (uri == null) {
                emitToast("文件已移除")
                return
            }
            _events.tryEmit(UiEvent.OpenUri(uri, downloadManager.getMimeTypeForDownloadedFile(legacyId)))
        } catch (_: RuntimeException) {
            emitToast("请在系统文件管理器的 Download/Link 中查看。")
        }
    }

    // --- Core Enqueue & Indexing Helpers ---

    private fun enqueue(
        url: String,
        identity: String,
        name: String,
        referer: String?,
        audio: String?,
        expected: Long,
        sealed: String?,
        wifi: Boolean,
        plan: RecoveryPlan? = null,
        restoreSealed: Boolean = false,
        urlBackups: Array<String>? = null,
        audioBackups: Array<String>? = null,
    ) {
        val hash = sha256Key(identity)
        viewModelScope.launch {
            val blocked = withContext(Dispatchers.IO) { blockStateBlocking(hash) }
            if (blocked != null) {
                emitToast(
                    when (blocked) {
                        "saved" -> "已有成品记录，请查看下载任务。"
                        "checking" -> "成品待核对，请检查文件和访问权限。"
                        "paused" -> "该任务已暂停，请到下载任务继续。"
                        else -> "该任务已在队列或传输中。"
                    }
                )
                navigate(MainTab.TASKS)
                return@launch
            }
            try {
                _events.tryEmit(UiEvent.RequestNotifyPermission)
                val req = Intent(app, TransferService::class.java)
                    .putExtra("id", hash)
                    .putExtra("name", name)
                    .putExtra("url", url)
                    .putExtra("ref", referer)
                    .putExtra("audio", audio)
                    .putExtra("expected", expected)
                    .putExtra("sealed", sealed)
                    .putExtra("wifi", wifi)
                if (!urlBackups.isNullOrEmpty()) req.putExtra("urlBackups", urlBackups)
                if (!audioBackups.isNullOrEmpty()) req.putExtra("audioBackups", audioBackups)
                req.putExtra("restoreSealed", restoreSealed)
                if (plan != null) req.putExtra("plan", plan.encode())
                if (withContext(Dispatchers.IO) { TransferService.start(app, req) }) emitToast("已加入后台下载队列")
                else emitToast("未加入队列，请检查已有任务、成品状态与存储空间。")
                navigate(MainTab.TASKS)
            } catch (_: RuntimeException) {
                emitToast("添加失败，请检查下载服务和可用空间。")
            }
        }
    }

    private fun enqueueQuietBlocking(
        url: String,
        identity: String,
        name: String,
        referer: String?,
        audio: String?,
        expected: Long,
        sealed: String?,
        wifi: Boolean,
        restoreSealed: Boolean = false,
    ): Boolean {
        val hash = sha256Key(identity)
        if (blockStateBlocking(hash) != null) return false
        return try {
            val req = Intent(app, TransferService::class.java)
                .putExtra("id", hash)
                .putExtra("name", name)
                .putExtra("url", url)
                .putExtra("ref", referer)
                .putExtra("audio", audio)
                .putExtra("expected", expected)
                .putExtra("sealed", sealed)
                .putExtra("wifi", wifi)
            req.putExtra("restoreSealed", restoreSealed)
            TransferService.start(app, req)
        } catch (_: RuntimeException) {
            false
        }
    }

    private fun blockStateBlocking(hash: String): String? {
        val old = legacyPrefs.getLong(hash, -1L)
        if (old != -1L) {
            try {
                downloadManager.query(DownloadManager.Query().setFilterById(old))?.use { c ->
                    if (c.moveToFirst() && c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS)) != DownloadManager.STATUS_FAILED) {
                        return "queued"
                    }
                }
            } catch (_: RuntimeException) {
                // fall through
            }
        }
        if (!TransferService.scheduled(hash)) {
            return when (TransferService.reconcile(app, hash)) {
                Publication.State.FREE -> null
                Publication.State.SAVED -> "saved"
                else -> "checking"
            }
        }
        return if (TransferService.paused(hash)) "paused" else "queued"
    }

    private fun alreadySavedBlocking(hash: String): Boolean =
        TransferService.reconcile(app, hash) != Publication.State.FREE

    private fun sha256Key(text: String): String {
        val bytes = MessageDigest.getInstance("SHA-256").digest(text.toByteArray(StandardCharsets.UTF_8))
        val sb = StringBuilder(64)
        for (b in bytes) sb.append(String.format(Locale.ROOT, "%02x", b.toInt() and 255))
        return sb.toString()
    }

    override fun onCleared() {
        stopTicker()
        panJob?.cancel()
        panSession?.close()
        super.onCleared()
    }
}
