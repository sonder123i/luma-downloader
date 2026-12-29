package app.link.mobile

import android.app.Application
import android.app.DownloadManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.net.Uri
import androidx.core.content.edit
import androidx.core.net.toUri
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
    val partBvid: String = "",
    val partCid: Long = 0L,
)

internal data class BiliCardState(
    val loading: Boolean = false,
    val error: String? = null,
    val video: PublicMedia.Video? = null,
    val selectedPartIndex: Int = 0,
    val streamState: BiliStreamState = BiliStreamState(),
    val checkedPartCids: Set<Long> = emptySet(),
    val attemptedPartCids: Set<Long> = emptySet(),
    val multiTargetQuality: Int = 0,
    val wifiOnly: Boolean = false,
    val batchBusy: Boolean = false,
    val authEpoch: Long = 0L,
)

/** One confirmed batch. Completion also runs when a lazy job is cancelled before its body starts. */
internal class BiliBatchAttempt(val preview: BiliMultiSelect.Preview, quality: Int) {
    val submission = BiliMultiSelect.Submission(preview.batch, quality)
    @Volatile var completed = false

    fun begin(card: BiliCardState) = card.copy(
        checkedPartCids = card.checkedPartCids - preview.batch,
        batchBusy = true,
    )

    fun finish(card: BiliCardState) = card.copy(
        checkedPartCids = submission.restored(card.checkedPartCids),
        attemptedPartCids = submission.triedAfter(preview, completed),
        batchBusy = false,
    )

    fun track(job: Job, restore: (BiliBatchAttempt) -> Unit) {
        job.invokeOnCompletion { restore(this) }
    }
}

internal data class CnCardState(
    val loading: Boolean = false,
    val error: String? = null,
    val post: CnMediaModels.Post? = null,
    val selectedIds: Set<String> = emptySet(),
    val previewItem: CnMediaModels.MediaItem? = null,
    val wifiOnly: Boolean = false,
    val enqueueBusy: Boolean = false,
    val authEpoch: Long = 0L,
)

internal data class ResolvedCnSeriesItem(
    val videoId: String,
    val ordinal: Int,
    val epTitle: String,
    val post: CnMediaModels.Post,
)

internal data class CnSeriesCardState(
    val pageNotice: String = "",
    val loading: Boolean = false,
    val error: String? = null,
    val ref: CnSeriesParser.Ref? = null,
    val title: String = "",
    val episodes: List<CnSeriesParser.Episode> = emptyList(),
    val checkedIds: Set<String> = emptySet(),
    val resolving: Boolean = false,
    val resolveProgress: String = "",
    val resolved: List<ResolvedCnSeriesItem> = emptyList(),
    val perPostSelections: Map<String, Set<String>> = emptyMap(),
    val enqueueBusy: Boolean = false,
    val wifiOnly: Boolean = false,
)

internal enum class ListOutput(val label: String, val side: RecoveryPlan.Kind? = null) {
    VIDEO("视频"), AUDIO("原音轨 M4A"), SRT("字幕 SRT", RecoveryPlan.Kind.BILI_SRT),
    ASS("弹幕 ASS", RecoveryPlan.Kind.BILI_ASS), XML("原始 XML", RecoveryPlan.Kind.BILI_XML)
}

internal data class ArchiveRow(val entry: BiliListParser.ArchiveEntry, val part: PublicMedia.Part?) {
    val subtitle = if (part == null) entry.videoId() else "P${part.pageInBvid} · ${part.title}"
    val seconds = part?.durationSec ?: entry.durationSec
    val key = if (part == null) entry.videoId() else "${entry.videoId()}:${part.cid}"
}

internal data class BiliListCardState(
    val loading: Boolean = false,
    val error: String? = null,
    val target: BiliListParser.Target? = null,
    val title: String = "",
    val archives: List<BiliListParser.ArchiveEntry> = emptyList(),
    val bangumi: List<BiliListParser.BangumiEp> = emptyList(),
    val skippedCount: Int = 0,
    val truncatedNote: String = "",
    val checkedKeys: Set<String> = emptySet(),
    val targetQuality: Int = 0,
    val outputs: Set<ListOutput> = setOf(ListOutput.VIDEO),
    val expanded: Map<String, List<PublicMedia.Part>> = emptyMap(),
    val expanding: String? = null,
    val wifiOnly: Boolean = false,
    val batchBusy: Boolean = false,
    val authEpoch: Long = 0L,
) {
    fun rows() = archives.flatMap { entry ->
        expanded[entry.videoId()]?.map { ArchiveRow(entry, it) } ?: listOf(ArchiveRow(entry, null))
    }
}

internal data class BiliOpusCardState(
    val loading: Boolean = false,
    val error: String? = null,
    val gallery: BiliOpusParser.Gallery? = null,
    val selectedIdentities: Set<String> = emptySet(),
    val includeLive: Boolean = false,
    val wifiOnly: Boolean = false,
    val enqueueBusy: Boolean = false,
)

internal data class BiliMultiConfirmDialog(
    val rowKey: Int,
    val video: PublicMedia.Video,
    val preview: BiliMultiSelect.Preview,
    val qualityLabel: String,
    val targetQuality: Int,
    val wifiOnly: Boolean,
    val authEpoch: Long = 0L,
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
        val itemNotes: String = "",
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

internal data class ResetTarget(val id: String, val name: String, val receipt: String?, val token: String)

internal data class LinkUiState(
    val tab: MainTab = MainTab.CREATE,
    val inputText: String = "",
    val summaryText: String = "",
    val plannedItems: List<LinkPlanner.Item> = emptyList(),
    val directOptions: Map<Int, DirectPickOptions> = emptyMap(),
    val biliStates: Map<Int, BiliCardState> = emptyMap(),
    val cnStates: Map<Int, CnCardState> = emptyMap(),
    val cnSeriesStates: Map<Int, CnSeriesCardState> = emptyMap(),
    val biliListStates: Map<Int, BiliListCardState> = emptyMap(),
    val biliOpusStates: Map<Int, BiliOpusCardState> = emptyMap(),
    val dropboxStates: Map<Int, AsyncPanelState> = emptyMap(),
    val unsupportedSeen: Int = 0,
    val docLoading: Boolean = false,
    val docError: String? = null,
    val taskFilter: Int = 0,
    val taskLimit: Int = 20,
    val featuredTask: TaskSnapshot.Card? = null,
    val homeSubmitted: Boolean = false,
    val taskCards: List<TaskSnapshot.Card> = emptyList(),
    val legacyCards: List<LegacyTaskItem> = emptyList(),
    val legacyError: Boolean = false,
    val totalCount: Int = 0,
    val finishedCount: Int = 0,
    val shownCount: Int = 0,
    val matchedCount: Int = 0,
    val hasMore: Boolean = false,
    val runningCount: Int = 0,
    val queuedCount: Int = 0,
    val pausedCount: Int = 0,
    val failedTargets: Map<String, String?> = emptyMap(),
    val failedAttachments: Map<String, String> = emptyMap(),
    val retryingFailures: Boolean = false,
    val sealedTargets: Map<String, String?> = emptyMap(),
    val bulkRestoring: Boolean = false,
    val batchModal: BatchConfirmModal? = null,
    val docModal: List<DocProposal>? = null,
    val discardTarget: Pair<String, String>? = null,
    val discardGuard: DiscardGuard? = null,
    val resetCheckTarget: ResetTarget? = null,
    val forgetTarget: Pair<String, Boolean>? = null,
    val batchTargets: Map<String, QueueTarget> = emptyMap(),
    val pendingRemoval: Map<String, QueueTarget> = emptyMap(),
    val biliPickerModal: BiliPickerModal? = null,
    val biliMultiConfirm: BiliMultiConfirmDialog? = null,
    val panSheet: PanSheetState = PanSheetState(),
) {
    val pauseCount get() = batchTargets.values.count { it.pausable }
    val resumeCount get() = batchTargets.values.count { it.resumable }
    val removalCount get() = batchTargets.values.count { it.removable }
    val failedResumableCount: Int get() = failedTargets.size
    val restorableSealedCount: Int get() = sealedTargets.size
    val batchCount: Int
        get() = plannedItems.count { it.batchable }
    val selectedBatchCount: Int
        get() = plannedItems.count { it.batchable && (directOptions[it.cardId]?.selected == true) }
    val activeQueueBadgeCount: Int
        get() = (totalCount - finishedCount).coerceAtLeast(0)
}

internal sealed interface UiEvent {
    data class Toast(val message: String) : UiEvent
    data object PickDocument : UiEvent
    data object RequestNotifyPermission : UiEvent
    data class OpenUri(val uri: Uri, val mimeType: String?) : UiEvent
    data class OpenExternalUrl(val url: String) : UiEvent
    data class NavigateTo(val tab: MainTab) : UiEvent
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
            taskFilter = (savedState.get<Int>("filter") ?: 0).coerceIn(0, taskFilters.lastIndex),
            taskLimit = (savedState.get<Int>("limit") ?: 20).coerceAtLeast(20),
        )
    )
    val uiState: StateFlow<LinkUiState> = _uiState.asStateFlow()

    private val _events = MutableSharedFlow<UiEvent>(extraBufferCapacity = 32)
    val events: SharedFlow<UiEvent> = _events.asSharedFlow()

    @Volatile private var revision = 0
    private var batch = DirectBatch()
    private val confirmation = DirectBatch.Confirmation()
    private var summaryJob: Job? = null

    private val parseJobs = ConcurrentHashMap<String, Job>()
    private var docJob: Job? = null
    private var tickerJob: Job? = null
    private var refreshJob: Job? = null
    private var refreshRequested = false

    private val restoringIds = ConcurrentHashMap.newKeySet<String>()

    // 123 Pan session lives purely in memory for the sheet lifecycle
    private data class PanLoc(val title: String, val parent: Long, val cursor: Long)
    private var panSession: Pan123? = null
    private var panScope: String = ""
    private val panHistory = ArrayDeque<PanLoc>()
    private var panJob: Job? = null
    private var panCurrentLoc: PanLoc = PanLoc("我的文件", 0L, 0L)

    init {
        TransferService.reconcileOnStart(app)
        // Drop keys persisted by earlier releases. The raw input lives only in this ViewModel.
        savedState.remove<String>("input")
        savedState.remove<Boolean>("parsed")
        startTicker()
        refreshTasks()
    }

    private fun emitToast(msg: String) {
        _events.tryEmit(UiEvent.Toast(msg))
    }

    private fun invalidateChangedAccounts() {
        val changed = AccountVault.instance.takeChanges()
        val state = _uiState.value
        if (changed.isEmpty() || state.plannedItems.isEmpty()) return
        val affected = state.plannedItems.filter { item ->
            when (item.kind) {
                LinkPlanner.Kind.BILI, LinkPlanner.Kind.BILI_LIST, LinkPlanner.Kind.BILI_OPUS -> SiteAuth.Site.BILI in changed
                LinkPlanner.Kind.CN_MEDIA -> when (item.source) {
                    "douyin" -> SiteAuth.Site.DY in changed
                    "xiaohongshu" -> SiteAuth.Site.XHS in changed
                    "kuaishou" -> SiteAuth.Site.KS in changed
                    else -> false
                }
                else -> false
            }
        }
        if (affected.isEmpty()) return
        val id = affected.first().cardId
        val failed = state.cnStates[id]?.error != null || state.cnSeriesStates[id]?.error != null ||
            state.biliStates[id]?.error != null || state.biliStates[id]?.streamState?.error != null ||
            state.biliListStates[id]?.error != null || state.biliOpusStates[id]?.error != null
        // Never submit, retry an unrelated URL or reuse stream choices from a previous account.
        if (state.plannedItems.size == 1 && failed && changed.size == 1 &&
            AccountVault.instance.hasRecord(changed.first()) &&
            LinkPlanner.plan(state.inputText).items.singleOrNull()?.url == affected.first().url) {
            identifyFromHome()
        } else {
            identify()
            emitToast("授权已变化，已清除原解析结果，请重新核对选择。")
        }
    }

    fun startTicker() {
        invalidateChangedAccounts()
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
        _events.tryEmit(UiEvent.NavigateTo(tab))
        if (tab == MainTab.TASKS) refreshTasks()
    }

    fun onInputChange(newText: String) {
        val capped = if (newText.length > 16384) newText.substring(0, 16384) else newText
        if (capped == _uiState.value.inputText) return
        resetParsedState()
        _uiState.update {
            it.copy(
                inputText = capped,
                summaryText = "",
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
        _uiState.update {
            it.copy(
                inputText = "",
                summaryText = "",
            )
        }
    }

    fun pasteAndIdentify() = pasteText(false)

    fun pasteFromHome() = pasteText(true)

    fun identifyFromHome() {
        identify()
        // One explicit paste/parse may resolve a public post. Never submit it automatically.
        val item = _uiState.value.plannedItems.singleOrNull() ?: return
        when (item.kind) {
            LinkPlanner.Kind.CN_MEDIA -> inspectCnMedia(item)
            LinkPlanner.Kind.BILI -> inspectBiliVideo(item)
            LinkPlanner.Kind.BILI_LIST -> inspectBiliList(item)
            LinkPlanner.Kind.BILI_OPUS -> inspectBiliOpus(item)
            else -> Unit
        }
    }

    private fun pasteText(fromHome: Boolean) {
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
        _uiState.update { it.copy(inputText = capped) }
        if (fromHome) identifyFromHome() else identify(capped)
    }

    private val pendingShare = MutableStateFlow<IncomingShare?>(null)
    val incomingShare = pendingShare.asStateFlow()

    fun resolveShare(request: IncomingShare, replace: Boolean) {
        if (pendingShare.compareAndSet(request, null) && replace) acceptShare(request.text)
    }

    fun handleIncomingShareText(sharedText: String) {
        if (sharedText.isBlank()) return
        val current = _uiState.value
        if (shareNeedsConfirmation(current.inputText, sharedText, current.plannedItems.isNotEmpty())) {
            pendingShare.value = IncomingShare(sharedText)
            return
        }
        pendingShare.value = null
        acceptShare(sharedText)
    }

    private fun acceptShare(sharedText: String) {
        val capped = if (sharedText.length > 16384) sharedText.substring(0, 16384) else sharedText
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
        invalidateBatchSummary()
        _uiState.update {
            it.copy(
                homeSubmitted = false,
                plannedItems = emptyList(),
                directOptions = emptyMap(),
                biliStates = emptyMap(),
                cnStates = emptyMap(),
                cnSeriesStates = emptyMap(),
                biliListStates = emptyMap(),
                biliOpusStates = emptyMap(),
                dropboxStates = emptyMap(),
                unsupportedSeen = 0,
                batchModal = null,
                docModal = null,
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
            _uiState.update { it.copy(summaryText = planned.summaryText()) }
            return
        }
        val opts = LinkedHashMap<Int, DirectPickOptions>()
        val bili = LinkedHashMap<Int, BiliCardState>()
        val cn = LinkedHashMap<Int, CnCardState>()
        val cnSeries = LinkedHashMap<Int, CnSeriesCardState>()
        val biliList = LinkedHashMap<Int, BiliListCardState>()
        val biliOpus = LinkedHashMap<Int, BiliOpusCardState>()
        val dropbox = LinkedHashMap<Int, AsyncPanelState>()
        for (item in planned.items) {
            if (item.batchable) {
                val id = sha256Key(item.resolvedUrl)
                opts[item.cardId] = DirectPickOptions(wifiOnly = !transferIndex.contains("$id.file") &&
                    transferIndex.getBoolean("$id.wifi", false))
            }
            if (item.kind == LinkPlanner.Kind.BILI) bili[item.cardId] = BiliCardState()
            if (item.kind == LinkPlanner.Kind.CN_MEDIA) cn[item.cardId] = CnCardState()
            if (item.kind == LinkPlanner.Kind.BILI_LIST) biliList[item.cardId] = BiliListCardState()
            if (item.kind == LinkPlanner.Kind.BILI_OPUS) biliOpus[item.cardId] = BiliOpusCardState()
            if (item.kind == LinkPlanner.Kind.DROPBOX_FILE) dropbox[item.cardId] = AsyncPanelState.Idle
        }
        _uiState.update {
            it.copy(
                plannedItems = planned.items,
                directOptions = opts,
                biliStates = bili,
                cnStates = cn,
                cnSeriesStates = cnSeries,
                biliListStates = biliList,
                biliOpusStates = biliOpus,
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
        invalidateBatchSummary()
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
        invalidateBatchSummary()
        _uiState.update { state ->
            val batchRows = state.plannedItems.filter { it.batchable }
            if (batchRows.isEmpty()) return@update state
            val allSelected = batchRows.all { state.directOptions[it.cardId]?.selected == true }
            val target = !allSelected
            val next = state.directOptions.toMutableMap()
            for (row in batchRows) {
                val cur = next[row.cardId] ?: DirectPickOptions()
                next[row.cardId] = cur.copy(selected = target)
            }
            state.copy(directOptions = next)
        }
    }

    fun downloadDirectSingle(item: LinkPlanner.Item) {
        val opts = _uiState.value.directOptions[item.cardId] ?: DirectPickOptions()
        if (!opts.rememberSealed) {
            enqueue(item.resolvedUrl, item.resolvedUrl, item.filename, null, null, -1L, null, opts.wifiOnly, fromHome = true)
            return
        }
        val rev = revision
        val jobKey = "direct:${item.cardId}"
        parseJobs[jobKey]?.cancel()
        _uiState.update { state ->
            val cur = state.directOptions[item.cardId] ?: DirectPickOptions()
            state.copy(directOptions = state.directOptions + (item.cardId to cur.copy(sealing = true, error = null)))
        }
        parseJobs[jobKey] = viewModelScope.launch {
            try {
                val sealed = withContext(Dispatchers.IO) {
                    ResumeLink.seal(sha256Key(item.resolvedUrl), item.resolvedUrl)
                }
                if (revision != rev) return@launch
                _uiState.update { state ->
                    val cur = state.directOptions[item.cardId] ?: DirectPickOptions()
                    state.copy(directOptions = state.directOptions + (item.cardId to cur.copy(sealing = false, error = null)))
                }
                val latestOpts = _uiState.value.directOptions[item.cardId]
                if (latestOpts?.rememberSealed == true) {
                    enqueue(item.resolvedUrl, item.resolvedUrl, item.filename, null, null, -1L, sealed, latestOpts.wifiOnly, fromHome = true)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                if (revision != rev) return@launch
                _uiState.update { state ->
                    val cur = state.directOptions[item.cardId] ?: DirectPickOptions()
                    state.copy(
                        directOptions = state.directOptions + (
                            item.cardId to cur.copy(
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

    private fun invalidateBatchSummary(): Long {
        val ticket = confirmation.invalidate()
        summaryJob?.cancel()
        summaryJob = null
        _uiState.update { it.copy(batchModal = null) }
        return ticket
    }

    fun prepareBatchSummary() {
        val ticket = invalidateBatchSummary()
        val state = _uiState.value
        val snapshot = batch.newSelection()
        for (row in state.plannedItems) {
            if (!row.batchable) {
                // Keep one decision per planned card, including separate download flows.
                snapshot.add(DirectBatch.Item("", "", false, true, false, false))
                continue
            }
            val opts = state.directOptions[row.cardId] ?: DirectPickOptions()
            snapshot.add(DirectBatch.Item(
                row.resolvedUrl, row.filename, true, opts.selected, opts.wifiOnly, opts.rememberSealed,
            ))
        }
        summaryJob = viewModelScope.launch {
            val plan = withContext(Dispatchers.IO) {
                val index = DirectBatch.index(
                    { id -> legacyBlocksDownload(id) || TransferService.scheduled(id) },
                    { id -> alreadySavedBlocking(id) }
                )
                val decisions = snapshot.plan(index)
                val notes = decisions.itemNotes.mapIndexed { i, note ->
                    val reason = when (state.plannedItems[i].kind) {
                        LinkPlanner.Kind.BILI -> "请在 B 站卡片中确认选集和画质"
                        LinkPlanner.Kind.BILI_LIST -> "请在 B 站列表卡片中确认选集"
                        LinkPlanner.Kind.BILI_OPUS -> "请在 B 站图文卡片中确认图片"
                        LinkPlanner.Kind.CN_MEDIA -> "请在作品卡片中单独确认"
                        LinkPlanner.Kind.DROPBOX_FILE -> "请在 Dropbox 卡片中单独下载"
                        LinkPlanner.Kind.DROPBOX_INVALID -> "Dropbox 链接无效"
                        LinkPlanner.Kind.ISSUE -> "请核对链接或提取码"
                        LinkPlanner.Kind.SHARE_HANDOFF -> "分享链接不支持批量直链下载"
                        LinkPlanner.Kind.UNSUPPORTED -> "不支持批量直链下载"
                        else -> return@mapIndexed note
                    }
                    "第${i + 1}项：本次跳过，$reason"
                }
                // Independently downloadable cards are skipped, not unsupported.
                DirectBatch.Plan(decisions.added, decisions.duplicates, state.unsupportedSeen, decisions.selected, notes)
            }
            if (!confirmation.present(ticket, plan)) return@launch
            val modal = if (plan.added.isEmpty()) {
                BatchConfirmModal.Empty(plan.summary() + "\n\n逐项说明：\n" + plan.itemNotesText(12))
            } else {
                BatchConfirmModal.Confirm(plan.summary(), plan.settings(), plan.added, plan.itemNotesText(12))
            }
            _uiState.update { it.copy(batchModal = modal) }
        }
    }

    fun dismissBatchModal(cancelled: Boolean) {
        invalidateBatchSummary()
        if (cancelled) emitToast("未加入任何文件")
    }

    fun confirmBatchQueue(added: List<DirectBatch.Item>) {
        if (!confirmation.consume(added)) return
        _uiState.update { it.copy(batchModal = null) }
        val owner = batch
        owner.commit(added)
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
                if (!doneIds.contains(item.id)) owner.uncommit(item.id)
            }
            if (owner !== batch) return@launch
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

    // --- Domestic Platforms (Douyin / Xiaohongshu / Kuaishou) ---

    fun inspectCnMedia(item: LinkPlanner.Item) {
        val localSeries = CnSeriesParser.reference(item.url)
        if (localSeries != null || item.host.equals("v.douyin.com", ignoreCase = true)) {
            inspectCnSeriesIfNeeded(item, localSeries)
            return
        }
        runSingleCnInspect(item)
    }

    fun cancelCnMedia(line: Int) {
        parseJobs.remove("cn_missing:$line")?.cancel()
        parseJobs["cn_enqueue:$line"]?.let {
            it.cancel()
            return
        }
        parseJobs.remove("cn:$line")?.cancel()
        _uiState.update { state ->
            val cur = state.cnStates[line] ?: CnCardState()
            state.copy(cnStates = state.cnStates + (line to cur.copy(loading = false)))
        }
    }

    fun toggleCnItem(line: Int, selection: String) {
        _uiState.update { state ->
            val cur = state.cnStates[line] ?: return@update state
            if (cur.enqueueBusy) return@update state
            val next = if (selection in cur.selectedIds) cur.selectedIds - selection else cur.selectedIds + selection
            state.copy(cnStates = state.cnStates + (line to cur.copy(selectedIds = next)))
        }
    }

    fun selectAllCnItems(line: Int) {
        _uiState.update { state ->
            val cur = state.cnStates[line] ?: return@update state
            if (cur.enqueueBusy) return@update state
            val post = cur.post ?: return@update state
            state.copy(cnStates = state.cnStates + (line to cur.copy(selectedIds = post.items.map { it.selection() }.toSet())))
        }
    }

    fun selectCnMissing(line: Int, post: CnMediaModels.Post) {
        val before = _uiState.value.cnStates[line] ?: return
        if (before.post !== post || before.enqueueBusy) return
        val key = "cn_missing:$line"
        parseJobs[key]?.cancel()
        parseJobs[key] = viewModelScope.launch {
            val available = try {
                withContext(Dispatchers.IO) {
                    post.missingImages { item ->
                        val plan = RecoveryPlan.cn(post.ref.site.key, post.ref.postId, item.kind.key, item.ordinal, item.stableId)
                        blockStateBlocking(sha256Key(plan.identity())) != null
                    }
                }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                emitToast("无法核对任务记录，保留原勾选")
                return@launch
            }
            _uiState.update { st ->
                if (st.cnStates[line] !== before) return@update st
                st.copy(cnStates = st.cnStates + (line to before.copy(selectedIds = available)))
            }
        }
    }

    fun selectCnGroup(line: Int, post: CnMediaModels.Post, kind: CnMediaModels.MediaKind?) {
        _uiState.update { state ->
            val cur = state.cnStates[line] ?: return@update state
            if (cur.enqueueBusy) return@update state
            if (cur.post !== post) return@update state
            val ids = post.selectGallery(cur.selectedIds, kind)
            state.copy(cnStates = state.cnStates + (line to cur.copy(selectedIds = ids)))
        }
    }

    fun clearAllCnItems(line: Int) {
        _uiState.update { state ->
            val cur = state.cnStates[line] ?: return@update state
            if (cur.enqueueBusy) return@update state
            // Explicit clear never auto-reselects the first item.
            state.copy(cnStates = state.cnStates + (line to cur.copy(selectedIds = emptySet())))
        }
    }

    fun previewCnItem(line: Int, media: CnMediaModels.MediaItem?) {
        _uiState.update { state ->
            val cur = state.cnStates[line] ?: return@update state
            // Previewing never modifies selectedIds.
            state.copy(cnStates = state.cnStates + (line to cur.copy(previewItem = media)))
        }
    }

    fun toggleCnWifiOnly(line: Int, wifiOnly: Boolean) {
        _uiState.update { state ->
            val cur = state.cnStates[line] ?: return@update state
            if (cur.enqueueBusy) return@update state
            state.copy(cnStates = state.cnStates + (line to cur.copy(wifiOnly = wifiOnly)))
        }
    }

    private val pendingWeb = ConcurrentHashMap.newKeySet<String>()

    fun enqueueWeb(choice: WebStreams.Choice, wifiOnly: Boolean) {
        val rev = revision
        val id = sha256Key((if (choice.hls) "hls:" else "web:") + choice.url +
            (choice.audio?.let { "\n$it" } ?: ""))
        val name = (if (choice.hls) "HLS-" else "Video-") + id.take(10) + ".mp4"
        if (!pendingWeb.add(id)) return
        _events.tryEmit(UiEvent.RequestNotifyPermission)
        val job = viewModelScope.launch {
            val result = withContext(Dispatchers.IO) {
                try {
                    if (blockStateBlocking(id) != null) return@withContext "该视频已保存或已在队列中"
                    val req = Intent(app, TransferService::class.java)
                        .putExtra("id", id).putExtra("name", name).putExtra("url", choice.url)
                        .putExtra("wifi", wifiOnly).putExtra("hls", choice.hls)
                        .putExtra("webMp4", !choice.hls)
                    choice.audio?.let { req.putExtra("webAudio", it) }
                    if (!isActive || revision != rev) return@withContext "解析结果已失效"
                    if (TransferService.start(app, req)) null else "未加入队列，请检查已有任务"
                } catch (_: RuntimeException) { "无法启动下载，请稍后重试" }
            }
            if (revision != rev) return@launch
            if (result == null) {
                markHomeSubmitted(rev)
                refreshTasks()
            }
            emitToast(result ?: "已加入下载队列")
        }
        job.invokeOnCompletion { pendingWeb.remove(id) }
    }

    fun enqueueCnMedia(line: Int) {
        val state = _uiState.value.cnStates[line] ?: return
        val post = state.post ?: return
        if (state.enqueueBusy || state.selectedIds.isEmpty()) return
        val authSite = SiteAuth.siteForCnKey(post.ref.site.key)
        if (authSite != null && SiteAuth.epoch(authSite) != state.authEpoch) {
            emitToast("账号授权已变化，请重新解析后确认。")
            return
        }
        val plan = CnMediaParser.plan(post, state.selectedIds, 0)
        if (plan.entries.isEmpty()) {
            emitToast("未选择可下载的媒体项。")
            return
        }
        val rev = revision
        val wifiOnly = state.wifiOnly
        _uiState.update { st ->
            val cur = st.cnStates[line] ?: return@update st
            st.copy(cnStates = st.cnStates + (line to cur.copy(enqueueBusy = true)))
        }
        _events.tryEmit(UiEvent.RequestNotifyPermission)
        parseJobs.remove("cn_missing:$line")?.cancel()
        submitCnEntries("cn_enqueue:$line", rev, wifiOnly, plan.entries, authSite, state.authEpoch) {
            _uiState.update { st ->
                val cur = st.cnStates[line] ?: return@update st
                st.copy(cnStates = st.cnStates + (line to cur.copy(enqueueBusy = false)))
            }
        }
    }

    // --- Douyin series / mix collections ---

    private fun inspectCnSeriesIfNeeded(item: LinkPlanner.Item, localRef: CnSeriesParser.Ref?) {
        val rev = revision
        val jobKey = "cn_series:${item.cardId}"
        parseJobs[jobKey]?.cancel()
        val prevWifi = _uiState.value.cnSeriesStates[item.cardId]?.wifiOnly ?: _uiState.value.cnStates[item.cardId]?.wifiOnly ?: false
        _uiState.update { st ->
            st.copy(cnSeriesStates = st.cnSeriesStates + (item.cardId to CnSeriesCardState(
                loading = true, wifiOnly = prevWifi,
            )))
        }
        val cancelFlag = java.util.concurrent.atomic.AtomicBoolean(false)
        val job = viewModelScope.launch {
            try {
                val parsed = withContext(Dispatchers.IO) {
                    val owner = kotlinx.coroutines.currentCoroutineContext()[Job]
                    val cancelled = { cancelFlag.get() || owner?.isActive == false }
                    var seriesRef = localRef
                    if (seriesRef == null) {
                        val shortRef = CnMediaParser.recognize(item.url)
                        if (shortRef == null || !shortRef.isShort || shortRef.site != CnMediaModels.Site.DOUYIN) {
                            return@withContext null
                        }
                        val current = shortRef.canonicalUrl
                        var cursor: java.net.URI = java.net.URI(current)
                        var foundHtmlUrl: String? = null
                        var hops = 0
                        val tx = CnMediaGuard.HTTP
                        val headers = mapOf("User-Agent" to CnMediaGuard.MOBILE_UA, "Accept" to "text/html")
                        while (hops < CnMediaModels.MAX_REDIRECTS && !cancelled()) {
                            val u = CnMediaGuard.parseSafeUri(cursor.toString()) ?: break
                            if (u.scheme != "https" || !CnMediaGuard.isAllowedPageHost(CnMediaModels.Site.DOUYIN, u.host)) break
                            seriesRef = CnSeriesParser.reference(u.toString())
                            if (seriesRef != null) break
                            tx.open(u.toString(), headers, cancelled).use { resp ->
                                val st = resp.status()
                                if (st in 300..399) {
                                    val loc = resp.header("Location") ?: break
                                    cursor = u.resolve(loc.trim())
                                    hops++
                                    return@use
                                }
                                if (st == 200) {
                                    foundHtmlUrl = u.toString()
                                    return@use
                                }
                                break
                            }
                            if (foundHtmlUrl != null) break
                        }
                        if (seriesRef == null) return@withContext null
                    }
                    val site = CnMediaModels.Site.fromKey(seriesRef.authorSite) ?: CnMediaModels.Site.DOUYIN
                    val result = CnSeriesParser.load(seriesRef) { address ->
                        try {
                            fetchCnPageText(address, site, cancelled)
                        } catch (e: CnMediaModels.CnMediaError) {
                            if (address == seriesRef.canonicalUrl) throw e
                            throw java.io.IOException(e)
                        }
                    }
                    result to seriesRef
                }
                if (revision != rev) return@launch
                if (parsed == null) {
                    // Not a series short link. Keep normal CN card state for caller to retry via single-post flow.
                    _uiState.update { st ->
                        st.copy(
                            cnSeriesStates = st.cnSeriesStates - item.cardId,
                            cnStates = st.cnStates + (item.cardId to CnCardState(wifiOnly = prevWifi)),
                        )
                    }
                    runSingleCnInspect(item)
                    return@launch
                }
                val (result, seriesRef) = parsed
                val initialChecked = result.episodes.take(CN_SERIES_BATCH_LIMIT).map { it.id }.toSet()
                _uiState.update { st ->
                    val wifi = st.cnSeriesStates[item.cardId]?.wifiOnly ?: prevWifi
                    st.copy(
                        cnStates = st.cnStates - item.cardId,
                        cnSeriesStates = st.cnSeriesStates + (item.cardId to CnSeriesCardState(
                            ref = seriesRef, title = result.title, episodes = result.episodes,
                            pageNotice = if (seriesRef.authorSite == null) "" else
                                "已读取 ${result.pagesRead} 页，${result.stop.label}。",
                            checkedIds = initialChecked, wifiOnly = wifi,
                        )),
                    )
                }
            } catch (e: CancellationException) {
                cancelFlag.set(true)
                throw e
            } catch (e: Exception) {
                if (revision != rev) return@launch
                val msg = when (e) {
                    is CnSeriesParser.CnSeriesError, is CnMediaModels.CnMediaError -> e.message
                    else -> null
                } ?: "作品列表读取失败，请稍后重试。"
                _uiState.update { st ->
                    val cur = st.cnSeriesStates[item.cardId] ?: CnSeriesCardState()
                    st.copy(cnSeriesStates = st.cnSeriesStates + (item.cardId to cur.copy(
                        loading = false, error = msg,
                    )))
                }
            }
        }
        job.invokeOnCompletion { cancelFlag.set(true) }
        parseJobs[jobKey] = job
    }

    private fun runSingleCnInspect(item: LinkPlanner.Item) {
        val rev = revision
        val jobKey = "cn:${item.cardId}"
        parseJobs[jobKey]?.cancel()
        val prevWifiOnly = _uiState.value.cnStates[item.cardId]?.wifiOnly ?: false
        val ref = CnMediaParser.recognize(item.url)
        if (ref == null) {
            _uiState.update { state ->
                state.copy(cnStates = state.cnStates + (item.cardId to CnCardState(
                    error = "无法识别该作品链接，请核对后重试。",
                    wifiOnly = prevWifiOnly,
                )))
            }
            return
        }
        _uiState.update { state ->
            state.copy(cnStates = state.cnStates + (item.cardId to CnCardState(
                loading = true, wifiOnly = prevWifiOnly,
            )))
        }
        val authSite = SiteAuth.siteForCnKey(ref.site.key)
        val authEpoch = SiteAuth.epoch(authSite)
        val cancelledFlag = java.util.concurrent.atomic.AtomicBoolean(false)
        val job = viewModelScope.launch {
            try {
                val post = withContext(Dispatchers.IO) {
                    val activeJob = kotlinx.coroutines.currentCoroutineContext()[Job]
                    CnMediaParser.resolve(ref, CnMediaGuard.HTTP) {
                        cancelledFlag.get() || activeJob?.isActive == false
                            || (authSite != null && SiteAuth.epoch(authSite) != authEpoch)
                    }
                }
                if (revision != rev || (authSite != null && SiteAuth.epoch(authSite) != authEpoch)) return@launch
                val defaultSelected = if (post.type == CnMediaModels.PostType.VIDEO) {
                    post.items.map { it.selection() }.toSet()
                } else {
                    post.items.filter { it.kind == CnMediaModels.MediaKind.IMAGE }.map { it.selection() }.toSet()
                }
                _uiState.update { state ->
                    val currentWifi = state.cnStates[item.cardId]?.wifiOnly ?: prevWifiOnly
                    state.copy(
                        cnStates = state.cnStates + (
                            item.cardId to CnCardState(
                                post = post, selectedIds = defaultSelected, wifiOnly = currentWifi,
                                authEpoch = authEpoch,
                            )
                        )
                    )
                }
            } catch (e: CancellationException) {
                cancelledFlag.set(true)
                throw e
            } catch (e: Exception) {
                if (revision != rev || (authSite != null && SiteAuth.epoch(authSite) != authEpoch)) return@launch
                val msg = if (e is CnMediaModels.CnMediaError) e.message else "网络或页面结构异常，请稍后重试。"
                _uiState.update { state ->
                    val currentWifi = state.cnStates[item.cardId]?.wifiOnly ?: prevWifiOnly
                    state.copy(cnStates = state.cnStates + (item.cardId to CnCardState(
                        error = msg ?: "解析失败，请稍后重试。", wifiOnly = currentWifi,
                    )))
                }
            }
        }
        job.invokeOnCompletion { cancelledFlag.set(true) }
        parseJobs[jobKey] = job
    }

    private fun fetchCnPageText(rawUrl: String, site: CnMediaModels.Site, cancelled: () -> Boolean): String {
        var current = rawUrl
        val headers = mapOf("User-Agent" to CnMediaGuard.DESKTOP_UA, "Accept" to "text/html",
            "Accept-Encoding" to "identity", "Accept-Language" to "zh-CN,zh;q=0.9")
        for (hop in 0..CnMediaModels.MAX_REDIRECTS) {
            if (cancelled()) throw CancellationException()
            val uri = CnMediaGuard.parseSafeUri(current) ?: throw java.io.IOException()
            if (uri.scheme != "https" || !CnMediaGuard.isAllowedPageHost(site, uri.host)) throw java.io.IOException()
            CnMediaGuard.HTTP.open(current, headers, cancelled).use { response ->
                if (response.status() in 300..399) {
                    current = uri.resolve(response.header("Location") ?: throw java.io.IOException()).toString()
                } else {
                    if (response.status() != 200) throw java.io.IOException()
                    return CnMediaGuard.readBoundedText(response, CnMediaModels.HTML_LIMIT_BYTES, cancelled)
                }
            }
        }
        throw java.io.IOException()
    }

    fun cancelCnSeries(cardId: Int) {
        parseJobs.remove("cn_series_missing:$cardId")?.cancel()
        parseJobs["cn_series_enqueue:$cardId"]?.let {
            it.cancel()
            return // The owner releases the busy flag when the pending IO has stopped.
        }
        parseJobs.remove("cn_series:$cardId")?.cancel()
        parseJobs.remove("cn_series_resolve:$cardId")?.cancel()
        _uiState.update { st ->
            val cur = st.cnSeriesStates[cardId] ?: return@update st
            st.copy(cnSeriesStates = st.cnSeriesStates + (cardId to cur.copy(
                error = if (cur.episodes.isEmpty()) "已取消解析" else null,
                loading = false, resolving = false, resolveProgress = "", enqueueBusy = false,
            )))
        }
    }

    fun toggleCnSeriesEpisode(cardId: Int, episodeId: String) {
        _uiState.update { st ->
            val cur = st.cnSeriesStates[cardId] ?: return@update st
            if (cur.resolving || cur.enqueueBusy || cur.resolved.isNotEmpty()) return@update st
            if (episodeId !in cur.checkedIds && cur.checkedIds.size >= CN_SERIES_BATCH_LIMIT) {
                emitToast("每批最多选择 $CN_SERIES_BATCH_LIMIT 项")
                return@update st
            }
            if (cur.episodes.none { it.id == episodeId }) return@update st
            val next = if (episodeId in cur.checkedIds) cur.checkedIds - episodeId else cur.checkedIds + episodeId
            st.copy(cnSeriesStates = st.cnSeriesStates + (cardId to cur.copy(checkedIds = next)))
        }
    }

    fun selectAllCnSeries(cardId: Int, selectAll: Boolean) {
        _uiState.update { st ->
            val cur = st.cnSeriesStates[cardId] ?: return@update st
            if (cur.resolving || cur.enqueueBusy || cur.resolved.isNotEmpty()) return@update st
            val next = if (selectAll) {
                if (cur.episodes.size > CN_SERIES_BATCH_LIMIT) {
                    emitToast("每批最多解析 $CN_SERIES_BATCH_LIMIT 项，已勾选前 $CN_SERIES_BATCH_LIMIT 项。")
                }
                cur.episodes.take(CN_SERIES_BATCH_LIMIT).map { it.id }.toSet()
            } else emptySet()
            st.copy(cnSeriesStates = st.cnSeriesStates + (cardId to cur.copy(checkedIds = next)))
        }
    }

    fun toggleCnSeriesResolvedItem(cardId: Int, videoId: String, selection: String) {
        _uiState.update { st ->
            val cur = st.cnSeriesStates[cardId] ?: return@update st
            if (cur.resolved.none { it.videoId == videoId }) return@update st
            val prev = cur.perPostSelections[videoId].orEmpty()
            val next = if (selection in prev) prev - selection else prev + selection
            st.copy(cnSeriesStates = st.cnSeriesStates + (cardId to cur.copy(
                perPostSelections = cur.perPostSelections + (videoId to next),
            )))
        }
    }

    fun toggleCnSeriesWifi(cardId: Int, wifiOnly: Boolean) {
        _uiState.update { st ->
            val cur = st.cnSeriesStates[cardId] ?: return@update st
            if (cur.enqueueBusy) return@update st
            st.copy(cnSeriesStates = st.cnSeriesStates + (cardId to cur.copy(wifiOnly = wifiOnly)))
        }
    }

    fun resolveCnSeriesSelection(cardId: Int) {
        val cur = _uiState.value.cnSeriesStates[cardId] ?: return
        if (cur.resolving || cur.loading || cur.enqueueBusy || cur.resolved.isNotEmpty()) return
        val chosen = cur.episodes.filter { it.id in cur.checkedIds }
        if (chosen.isEmpty()) {
            emitToast("请至少勾选一项。")
            return
        }
        if (chosen.size > CN_SERIES_BATCH_LIMIT) {
            emitToast("每批最多解析 $CN_SERIES_BATCH_LIMIT 项，请减少勾选后重试。")
            return
        }
        val rev = revision
        val jobKey = "cn_series_resolve:$cardId"
        parseJobs[jobKey]?.cancel()
        _uiState.update { st ->
            val s = st.cnSeriesStates[cardId] ?: return@update st
            st.copy(cnSeriesStates = st.cnSeriesStates + (cardId to s.copy(
                resolving = true, error = null, resolveProgress = "正在读取 0 / ${chosen.size} 项…",
            )))
        }
        val cancelFlag = java.util.concurrent.atomic.AtomicBoolean(false)
        val job = viewModelScope.launch {
            val resolvedList = ArrayList<ResolvedCnSeriesItem>()
            val failures = ArrayList<String>()
            var processed = 0
            for (ep in chosen) {
                if (processed > 0) kotlinx.coroutines.delay(350L)
                if (!isActive || cancelFlag.get()) break
                val activeJob = kotlinx.coroutines.currentCoroutineContext()[Job]
                val post = withContext(Dispatchers.IO) {
                    val ref = CnMediaParser.recognize(ep.url)
                    if (ref == null || ref.postId != ep.id || ref.site.key != (cur.ref?.authorSite ?: "douyin")) null else runCatching {
                        CnMediaParser.resolve(ref, CnMediaGuard.HTTP) { cancelFlag.get() || activeJob?.isActive == false }
                    }.getOrNull()
                }
                processed++
                if (revision != rev || !isActive) return@launch
                if (post != null && post.ref.site.key == (cur.ref?.authorSite ?: "douyin") && post.ref.postId == ep.id && post.items.isNotEmpty()) {
                    resolvedList.add(ResolvedCnSeriesItem(ep.id, ep.index, ep.title, post))
                } else {
                    failures.add("第 ${ep.index} 项")
                }
                _uiState.update { st ->
                    val s = st.cnSeriesStates[cardId] ?: return@update st
                    st.copy(cnSeriesStates = st.cnSeriesStates + (cardId to s.copy(
                        resolveProgress = "正在读取 $processed / ${chosen.size} 项（成功 ${resolvedList.size}）",
                    )))
                }
            }
            if (revision != rev) return@launch
            val selections = HashMap<String, Set<String>>()
            for (item in resolvedList) {
                val defaults = if (item.post.type == CnMediaModels.PostType.VIDEO) {
                    item.post.items.map { it.selection() }.toSet()
                } else {
                    item.post.items.filter { it.kind == CnMediaModels.MediaKind.IMAGE }.map { it.selection() }.toSet()
                }
                selections[item.videoId] = defaults
            }
            _uiState.update { st ->
                val s = st.cnSeriesStates[cardId] ?: return@update st
                st.copy(cnSeriesStates = st.cnSeriesStates + (cardId to s.copy(
                    resolving = false, resolved = resolvedList, perPostSelections = selections,
                    resolveProgress = if (failures.isEmpty()) "已读取全部 ${resolvedList.size} 项"
                        else "已读取 ${resolvedList.size} 项，${failures.size} 项未读取成功（${failures.take(4).joinToString("、")}）",
                )))
            }
        }
        job.invokeOnCompletion { cancelFlag.set(true) }
        parseJobs[jobKey] = job
    }

    private fun cnEntryPlan(entry: CnMediaModels.DownloadEntry) =
        RecoveryPlan.cn(entry.site.key, entry.postId, entry.kind.key, entry.ordinal, entry.mediaId)

    fun selectMissingCnSeries(cardId: Int) {
        val before = _uiState.value.cnSeriesStates[cardId] ?: return
        if (before.enqueueBusy || before.resolved.isEmpty()) return
        val key = "cn_series_missing:$cardId"
        parseJobs[key]?.cancel()
        val job = viewModelScope.launch(start = kotlinx.coroutines.CoroutineStart.LAZY) {
            val owner = coroutineContext[Job]!!
            try {
                val picks = withContext(Dispatchers.IO) {
                    CnMediaParser.missingSelections(before.resolved.map { it.post }) { entry ->
                        if (!isActive) throw CancellationException()
                        blockStateBlocking(sha256Key(cnEntryPlan(entry).identity())) != null
                    }
                }
                val selections = before.resolved.mapIndexed { index, item -> item.videoId to picks[index] }.toMap()
                val count = selections.values.sumOf { it.size }
                _uiState.update { st ->
                    if (st.cnSeriesStates[cardId] !== before) return@update st
                    st.copy(cnSeriesStates = st.cnSeriesStates + (cardId to before.copy(
                        perPostSelections = selections,
                        resolveProgress = before.resolveProgress.substringBefore("\n") +
                            "\n已选 ${selections.values.count { it.isNotEmpty() }} 部作品的 $count 个缺项，已跳过已有任务和待核对项。",
                    )))
                }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                emitToast("无法核对任务记录，保留原勾选")
            } finally {
                parseJobs.remove(key, owner)
            }
        }
        parseJobs[key] = job
        job.start()
    }

    fun clearCnSeriesResolved(cardId: Int) {
        if (_uiState.value.cnSeriesStates[cardId]?.enqueueBusy == true) return
        parseJobs.remove("cn_series_missing:$cardId")?.cancel()
        parseJobs.remove("cn_series_resolve:$cardId")?.cancel()
        _uiState.update { st ->
            val s = st.cnSeriesStates[cardId] ?: return@update st
            st.copy(cnSeriesStates = st.cnSeriesStates + (cardId to s.copy(
                resolving = false, resolved = emptyList(), perPostSelections = emptyMap(), resolveProgress = "",
            )))
        }
    }

    fun enqueueCnSeries(cardId: Int) {
        val s = _uiState.value.cnSeriesStates[cardId] ?: return
        if (s.enqueueBusy || s.resolved.isEmpty()) return
        val rev = revision
        val plans = ArrayList<CnMediaModels.DownloadEntry>()
        for (item in s.resolved) {
            val plan = CnMediaParser.plan(item.post, s.perPostSelections[item.videoId].orEmpty(), 0)
            for (entry in plan.entries) {
                val safeTitle = s.title.replace(Regex("[^\\p{L}\\p{N} ._()-]"), "_").take(24)
                val rawName = ("C${item.ordinal.toString().padStart(3, '0')}-${safeTitle}-${entry.filename}")
                    .replace(Regex("_+"), "_").replace(Regex("\\s+"), "_")
                val dot = rawName.lastIndexOf('.')
                val ext = if (dot > 0 && dot >= rawName.length - 6) rawName.substring(dot) else ".mp4"
                val base = rawName.substring(0, if (ext.isNotEmpty() && dot > 0) dot else rawName.length).take(100)
                val wrapped = CnMediaModels.DownloadEntry(
                    entry.taskId, entry.site, entry.postId, entry.mediaId, entry.selection,
                    entry.ordinal, entry.kind, base + ext, entry.mimeFamily, entry.referer, entry.candidates,
                )
                plans.add(wrapped)
            }
        }
        if (plans.isEmpty()) {
            emitToast("未选择可下载的媒体项。")
            return
        }
        _uiState.update { st ->
            val cur = st.cnSeriesStates[cardId] ?: return@update st
            st.copy(cnSeriesStates = st.cnSeriesStates + (cardId to cur.copy(enqueueBusy = true)))
        }
        _events.tryEmit(UiEvent.RequestNotifyPermission)
        parseJobs.remove("cn_series_missing:$cardId")?.cancel()
        submitCnEntries("cn_series_enqueue:$cardId", rev, s.wifiOnly, plans) {
            _uiState.update { st ->
                val cur = st.cnSeriesStates[cardId] ?: return@update st
                st.copy(cnSeriesStates = st.cnSeriesStates + (cardId to cur.copy(enqueueBusy = false)))
            }
        }
    }

    private fun submitCnEntries(
        jobKey: String, rev: Int, wifiOnly: Boolean,
        plans: List<CnMediaModels.DownloadEntry>,
        authSite: SiteAuth.Site? = null,
        authEpoch: Long = 0L,
        releaseBusy: () -> Unit,
    ) {
        val job = viewModelScope.launch(start = kotlinx.coroutines.CoroutineStart.LAZY) {
            val owner = coroutineContext[Job]!!
            var queued = 0
            var skipped = 0
            var failed = 0
            var authChanged = false
            fun authValid() = authSite == null || SiteAuth.epoch(authSite) == authEpoch
            try {
                withContext(Dispatchers.IO) {
                    for (entry in plans) {
                        if (!isActive || revision != rev) break
                        if (!authValid()) { authChanged = true; break }
                        try {
                            val primary = entry.candidates.firstOrNull() ?: run { failed++; continue }
                            val backups = if (entry.candidates.size > 1) entry.candidates.drop(1).toTypedArray() else null
                            val rp = cnEntryPlan(entry)
                            val hash = sha256Key(rp.identity())
                            if (blockStateBlocking(hash) != null) { skipped++; continue }
                            val req = Intent(app, TransferService::class.java)
                                .putExtra("id", hash).putExtra("name", entry.filename).putExtra("url", primary)
                                .putExtra("ref", entry.referer).putExtra("expected", -1L)
                                .putExtra("wifi", wifiOnly).putExtra("restoreSealed", false)
                                .putExtra("plan", rp.encode())
                            if (!backups.isNullOrEmpty()) req.putExtra("urlBackups", backups)
                            if (!isActive || revision != rev) break
                            if (!authValid()) { authChanged = true; break }
                            if (TransferService.start(app, req)) queued++ else failed++
                        } catch (e: CancellationException) {
                            throw e
                        } catch (_: Exception) {
                            failed++
                        }
                    }
                }
            } finally {
                if (parseJobs.remove(jobKey, owner) && revision == rev) {
                    releaseBusy()
                    val pending = plans.size - queued - skipped - failed
                    if (authChanged) {
                        emitToast("账号授权已变化，已保留已提交的 $queued 项并停止其余提交，请重新核对。")
                        refreshTasks()
                    } else {
                        val hint = if (failed > 0 || pending > 0) "，可用「仅选缺项」重新核对" else ""
                        emitToast("已加入 $queued 项，已有记录 $skipped 项，失败 $failed 项，未提交 $pending 项$hint")
                        if (isActive && queued > 0 && failed == 0 && pending == 0) {
                            if (skipped == 0) markHomeSubmitted(rev)
                            navigate(MainTab.TASKS)
                        } else refreshTasks()
                    }
                }
            }
        }
        parseJobs[jobKey] = job
        job.start()
    }

    // --- Bilibili list (collection / series / favorites / space uploads / bangumi) ---

    fun inspectBiliList(item: LinkPlanner.Item) {
        val rev = revision
        val authEpoch = SiteAuth.epoch(SiteAuth.Site.BILI)
        val jobKey = "bili_list:${item.cardId}"
        parseJobs[jobKey]?.cancel()
        val prevWifi = _uiState.value.biliListStates[item.cardId]?.wifiOnly ?: false
        val prevQ = _uiState.value.biliListStates[item.cardId]?.targetQuality ?: 0
        _uiState.update { st ->
            st.copy(biliOpusStates = st.biliOpusStates - item.cardId,
                biliListStates = st.biliListStates + (item.cardId to BiliListCardState(
                loading = true, wifiOnly = prevWifi, targetQuality = prevQ, authEpoch = authEpoch,
            )))
        }
        val cancelFlag = java.util.concurrent.atomic.AtomicBoolean(false)
        val job = viewModelScope.launch {
            try {
                val payload = withContext(Dispatchers.IO) {
                    val owner = kotlinx.coroutines.currentCoroutineContext()[Job]
                    val cancelled = {
                        cancelFlag.get() || owner?.isActive == false
                            || SiteAuth.epoch(SiteAuth.Site.BILI) != authEpoch
                    }
                    var url = item.url
                    var target = BiliListParser.parseTarget(url)
                    if (target?.kind == BiliListParser.Kind.SHORT_LINK) {
                        url = BiliListParser.expandShortUrl(url, BiliListParser.linkTransport())
                        target = BiliListParser.parseTarget(url)
                    }
                    if (target == null) {
                        // A b23 short link may land on a single video.
                        return@withContext Triple<BiliListParser.Target?, Any?, String>(null, null, url)
                    }
                    val http = BiliListParser.httpTransport()
                    val tx = BiliListParser.Transport { address, ref ->
                        if (cancelled()) throw CancellationException()
                        http.get(address, ref)
                    }
                    when (target.kind) {
                        BiliListParser.Kind.COLLECTION, BiliListParser.Kind.SERIES ->
                            Triple(target, BiliListParser.fetchCollection(target, tx), url)
                        BiliListParser.Kind.FAVORITES ->
                            Triple(target, BiliListParser.fetchFavorites(target, tx), url)
                        BiliListParser.Kind.SPACE_UPLOADS ->
                            Triple(target, BiliListParser.fetchSpaceUploads(target, BILI_SPACE_DEFAULT_LIMIT, null, tx), url)
                        BiliListParser.Kind.BANGUMI ->
                            Triple(target, BiliListParser.fetchBangumi(target, tx), url)
                        BiliListParser.Kind.SHORT_LINK -> Triple(target, null, url)
                        null -> Triple(null, null, url)
                    }
                }
                if (revision != rev || SiteAuth.epoch(SiteAuth.Site.BILI) != authEpoch) return@launch
                val (target, data, resolvedUrl) = payload
                if (target == null) {
                    val finalUrl = resolvedUrl.ifBlank { item.url }
                    val resolvedUri = runCatching { java.net.URI(finalUrl) }.getOrNull()
                    if (resolvedUri != null && Sources.biliOpus(resolvedUri)) {
                        _uiState.update { st ->
                            st.copy(biliListStates = st.biliListStates - item.cardId)
                        }
                        inspectBiliOpusUrl(item.cardId, finalUrl)
                        return@launch
                    }
                    _uiState.update { st ->
                        st.copy(biliListStates = st.biliListStates - item.cardId, biliStates = st.biliStates + (item.cardId to BiliCardState()))
                    }
                    inspectBiliVideoUrl(item.cardId, finalUrl)
                    return@launch
                }
                val next = BiliListCardState(
                    target = target,
                    wifiOnly = prevWifi,
                    targetQuality = prevQ,
                )
                val populated = when (data) {
                    is BiliListParser.ArchiveList -> next.copy(
                        title = data.title, archives = data.entries, skippedCount = data.skippedCount,
                        truncatedNote = if (data.truncated || data.totalRemote > data.entries.size) {
                            data.truncatedReason.ifEmpty { "远端共 ${data.totalRemote} 条，本次读取 ${data.entries.size} 条" }
                        } else "",
                        checkedKeys = data.entries.take(BILI_LIST_DEFAULT_PICK).map { it.videoId() }.toSet(),
                    )
                    is BiliListParser.BangumiList -> next.copy(
                        title = data.title, bangumi = data.entries, skippedCount = data.skippedCount,
                        checkedKeys = data.entries.take(BILI_LIST_DEFAULT_PICK).map { "ep:${it.epId}" }.toSet(),
                    )
                    else -> next.copy(error = "未能读取列表内容，请稍后重试。")
                }
                _uiState.update { st ->
                    st.copy(biliListStates = st.biliListStates + (item.cardId to populated))
                }
            } catch (e: CancellationException) {
                cancelFlag.set(true)
                throw e
            } catch (e: Exception) {
                if (revision != rev) return@launch
                val msg = (e as? BiliListParser.Problem)?.message ?: "B 站列表读取失败，请检查网络后重试。"
                _uiState.update { st ->
                    val cur = st.biliListStates[item.cardId] ?: BiliListCardState()
                    st.copy(biliListStates = st.biliListStates + (item.cardId to cur.copy(loading = false, error = msg)))
                }
            }
        }
        job.invokeOnCompletion { cancelFlag.set(true) }
        parseJobs[jobKey] = job
    }

    fun cancelBiliList(cardId: Int) {
        parseJobs.remove("archive_parts:$cardId")?.cancel()
        parseJobs.remove("bili_list:$cardId")?.cancel()
        parseJobs["bili_list_batch:$cardId"]?.let {
            it.cancel()
            return
        }
        _uiState.update { st ->
            val cur = st.biliListStates[cardId] ?: return@update st
            st.copy(biliListStates = st.biliListStates + (cardId to cur.copy(loading = false, batchBusy = false, expanding = null)))
        }
    }

    fun toggleBiliListItem(cardId: Int, key: String) {
        _uiState.update { st ->
            val cur = st.biliListStates[cardId] ?: return@update st
            if (cur.batchBusy) return@update st
            if (key !in cur.checkedKeys && cur.checkedKeys.size >= BILI_LIST_MAX_BATCH) {
                emitToast("单批最多选择 $BILI_LIST_MAX_BATCH 个条目。")
                return@update st
            }
            val next = if (key in cur.checkedKeys) cur.checkedKeys - key else cur.checkedKeys + key
            st.copy(biliListStates = st.biliListStates + (cardId to cur.copy(checkedKeys = next)))
        }
    }

    fun setBiliListVisible(cardId: Int, visibleKeys: List<String>, checked: Boolean) {
        _uiState.update { st ->
            val cur = st.biliListStates[cardId] ?: return@update st
            if (cur.batchBusy) return@update st
            val next = cur.checkedKeys.toMutableSet()
            if (checked) next.addAll(visibleKeys.take(BILI_LIST_MAX_BATCH)) else next.clear()
            if (checked && next.size > BILI_LIST_MAX_BATCH) {
                emitToast("单批最多选择 $BILI_LIST_MAX_BATCH 个条目。")
            }
            val capped = if (next.size > BILI_LIST_MAX_BATCH) LinkedHashSet(next.toList().take(BILI_LIST_MAX_BATCH)) else next
            st.copy(biliListStates = st.biliListStates + (cardId to cur.copy(checkedKeys = capped)))
        }
    }

    fun setBiliListQuality(cardId: Int, quality: Int) {
        _uiState.update { st ->
            val cur = st.biliListStates[cardId] ?: return@update st
            if (cur.batchBusy) return@update st
            st.copy(biliListStates = st.biliListStates + (cardId to cur.copy(targetQuality = quality.coerceAtLeast(0))))
        }
    }

    fun setBiliListWifi(cardId: Int, wifiOnly: Boolean) {
        _uiState.update { st ->
            val cur = st.biliListStates[cardId] ?: return@update st
            if (cur.batchBusy) return@update st
            st.copy(biliListStates = st.biliListStates + (cardId to cur.copy(wifiOnly = wifiOnly)))
        }
    }

    fun setBiliListOutput(cardId: Int, output: ListOutput) {
        _uiState.update { st ->
            val cur = st.biliListStates[cardId] ?: return@update st
            if (cur.batchBusy || cur.archives.isEmpty()) return@update st
            st.copy(biliListStates = st.biliListStates + (cardId to cur.copy(
                outputs = if (output in cur.outputs) cur.outputs - output else cur.outputs + output,
            )))
        }
    }

    fun expandArchive(cardId: Int, id: String) {
        val s = _uiState.value.biliListStates[cardId] ?: return
        if (s.batchBusy || s.expanding != null || id in s.expanded) return
        val entry = s.archives.singleOrNull { it.videoId() == id } ?: return
        val rev = revision
        val key = "archive_parts:$cardId"
        _uiState.update { it.copy(biliListStates = it.biliListStates + (cardId to s.copy(expanding = id))) }
        parseJobs[key] = viewModelScope.launch {
            try {
                val video = withContext(Dispatchers.IO) {
                    PublicMedia.inspectForRecovery(entry.canonicalUrl(), null) { !isActive || revision != rev }
                        .also { it.checkedPages() }
                }
                if (revision != rev) return@launch
                _uiState.update { st ->
                    val cur = st.biliListStates[cardId] ?: return@update st
                    if (cur.expanding != id) return@update st
                    val keys = if (id in cur.checkedKeys)
                        cur.checkedKeys - id + ArchiveRow(entry, video.parts.single { it.pageInBvid == 1 }).key
                        else cur.checkedKeys
                    st.copy(biliListStates = st.biliListStates + (cardId to cur.copy(
                        expanded = cur.expanded + (id to video.parts), checkedKeys = keys, expanding = null,
                    )))
                }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                if (revision != rev || !isActive) return@launch
                _uiState.update { st ->
                    val cur = st.biliListStates[cardId] ?: return@update st
                    st.copy(biliListStates = st.biliListStates + (cardId to cur.copy(expanding = null)))
                }
                emitToast("分 P 读取失败，已保留勾选，请重试")
            }
        }
    }

    fun enqueueBiliList(cardId: Int) {
        val s = _uiState.value.biliListStates[cardId] ?: return
        if (s.batchBusy || s.expanding != null || s.target == null || s.outputs.isEmpty() || s.checkedKeys.size !in 1..BILI_LIST_MAX_BATCH) return
        val authEpoch = s.authEpoch
        if (SiteAuth.epoch(SiteAuth.Site.BILI) != authEpoch) {
            emitToast("账号授权已变化，请重新解析后确认。")
            return
        }
        val archives = s.rows().associateBy { it.key }
        val episodes = s.bangumi.associateBy { "ep:${it.epId}" }
        val keys = (archives.keys + episodes.keys).filter { it in s.checkedKeys }
        if (keys.size != s.checkedKeys.size) return
        val rev = revision
        val jobKey = "bili_list_batch:$cardId"
        val job = viewModelScope.launch(start = kotlinx.coroutines.CoroutineStart.LAZY) {
            val owner = coroutineContext[Job]!!
            val accepted = mutableSetOf<String>()
            var submitted = 0
            var unavailable = 0
            var failed = 0
            var reason = ""
            try {
                withContext(Dispatchers.IO) {
                    val videos = mutableMapOf<String, Result<PublicMedia.Video>>()
                    val cancelled = java.util.function.BooleanSupplier {
                        !isActive || revision != rev || SiteAuth.epoch(SiteAuth.Site.BILI) != authEpoch
                    }
                    for ((index, key) in keys.withIndex()) {
                        if (index > 0) kotlinx.coroutines.delay(if (episodes.isEmpty()) 350L else 250L)
                        if (cancelled.getAsBoolean()) break
                        val progress = BiliOutputPlan.RowProgress(s.outputs.size)
                        for (mode in s.outputs) {
                            if (cancelled.getAsBoolean()) break
                            val audioOnly = mode == ListOutput.AUDIO
                            try {
                                val ep = episodes[key]
                                val stream: PublicMedia.Stream
                                val plan: RecoveryPlan
                                val ref: String
                                val name: String
                                if (ep != null) {
                                    stream = PublicMedia.pgcStream(ep.epId, ep.cid, ep.bvid, s.targetQuality, null, cancelled)
                                    plan = RecoveryPlan.pgc(ep.epId, stream.quality, stream.audio != null)
                                    ref = PublicMedia.pgcReferer(ep.epId)
                                    name = DocumentCopy.biliPartFileName("${s.title}-${ep.title}", "EP${ep.epId}", 1, stream.quality)
                                } else {
                                    val row = archives.getValue(key)
                                    val entry = row.entry
                                    val video = videos.getOrPut(entry.videoId()) {
                                        runCatching {
                                            PublicMedia.inspectForRecovery(entry.canonicalUrl(), null, cancelled).also { it.checkedPages() }
                                        }
                                    }.getOrThrow()
                                    val part = video.confirmedPart(row.part)
                                    val side = mode.side
                                    if (side != null) {
                                        val attachment = RecoveryPlan.attachment(side, part.bvid, part.cid)
                                        val hash = sha256Key(attachment.identity())
                                        if (progress.blocked(blockStateBlocking(hash))) { unavailable++; continue }
                                        val filename = "${part.bvid}-P${part.pageInBvid}-${part.cid}.${mode.name.lowercase(Locale.ROOT)}"
                                        val req = Intent(app, TransferService::class.java)
                                            .putExtra("id", hash).putExtra("name", filename)
                                            .putExtra("url", video.ref(part)).putExtra("ref", video.ref(part))
                                            .putExtra("expected", -1L).putExtra("wifi", s.wifiOnly).putExtra("plan", attachment.encode())
                                        if (cancelled.getAsBoolean()) break
                                        if (TransferService.start(app, req)) { submitted++; progress.submitted() } else failed++
                                        continue
                                    }
                                    stream = if (audioOnly) PublicMedia.audioStream(video, part, null, cancelled)
                                        else PublicMedia.stream(video, part, s.targetQuality, null, cancelled)
                                    plan = if (audioOnly) RecoveryPlan.biliAudio(part.bvid, part.cid)
                                        else RecoveryPlan.bili(part.bvid, part.cid, stream.quality, stream.audio != null)
                                    ref = video.ref(part)
                                    val base = DocumentCopy.biliPartFileName(video.title, part.bvid, part.number, stream.quality)
                                    name = if (audioOnly) base.removeSuffix(".mp4") + ".m4a" else base
                                    val legacy = sha256Key("$ref#${stream.quality}")
                                    if (!audioOnly && (transferIndex.contains("$legacy.name") || TransferService.scheduled(legacy))) {
                                        unavailable++
                                        continue
                                    }
                                }
                                if (!audioOnly && s.targetQuality > 0 && stream.quality != s.targetQuality)
                                    throw PublicMedia.Problem("指定画质不可用，可改选自动")
                                val hash = sha256Key(plan.identity())
                                if (progress.blocked(blockStateBlocking(hash))) { unavailable++; continue }
                                val url = if (audioOnly) requireNotNull(stream.audio) else stream.url
                                val backups = if (audioOnly) stream.audioAlternates else stream.videoAlternates
                                val req = Intent(app, TransferService::class.java)
                                    .putExtra("id", hash).putExtra("name", name).putExtra("url", url)
                                    .putExtra("ref", ref).putExtra("urlBackups", backups.toTypedArray())
                                    .putExtra("expected", -1L).putExtra("wifi", s.wifiOnly).putExtra("plan", plan.encode())
                                if (!audioOnly && stream.audio != null) {
                                    req.putExtra("audio", stream.audio).putExtra("audioBackups", stream.audioAlternates.toTypedArray())
                                } else if (!audioOnly) {
                                    val exactSize = SingleFileIntegrity.exactMediaSize(stream)
                                    if (exactSize > 0L) req.putExtra("mediaExactSize", exactSize)
                                }
                                if (cancelled.getAsBoolean()) break
                                if (TransferService.start(app, req)) { submitted++; progress.submitted() } else failed++
                            } catch (e: CancellationException) {
                                throw e
                            } catch (e: Exception) {
                                if (cancelled.getAsBoolean()) break
                                if (reason.isEmpty() && e is PublicMedia.Problem) reason = e.message.orEmpty()
                                failed++
                            }
                        }
                        if (progress.complete()) accepted.add(key)
                    }
                }
            } finally {
                if (parseJobs.remove(jobKey, owner) && revision == rev) {
                    _uiState.update { st ->
                        val cur = st.biliListStates[cardId] ?: return@update st
                        st.copy(biliListStates = st.biliListStates + (cardId to cur.copy(
                            batchBusy = false, checkedKeys = cur.checkedKeys - accepted,
                        )))
                    }
                    val status = if (!isActive) "已停止，" else ""
                    emitToast("${status}已加入 $submitted 项，已有记录 $unavailable 项，失败 $failed 项。$reason")
                    if (isActive && submitted > 0 && accepted.size == keys.size) {
                        markHomeSubmitted(rev)
                        navigate(MainTab.TASKS)
                    } else refreshTasks()
                }
            }
        }
        parseJobs[jobKey] = job
        _uiState.update { it.copy(biliListStates = it.biliListStates + (cardId to s.copy(batchBusy = true))) }
        _events.tryEmit(UiEvent.RequestNotifyPermission)
        job.start()
    }

    // --- Bilibili opus / dynamic / article galleries ---

    fun inspectBiliOpus(item: LinkPlanner.Item) {
        inspectBiliOpusUrl(item.cardId, item.url)
    }

    private fun inspectBiliOpusUrl(cardId: Int, url: String) {
        val rev = revision
        val jobKey = "bili_opus:$cardId"
        parseJobs[jobKey]?.cancel()
        val prevWifi = _uiState.value.biliOpusStates[cardId]?.wifiOnly ?: false
        val prevLive = _uiState.value.biliOpusStates[cardId]?.includeLive ?: false
        _uiState.update { st ->
            st.copy(biliOpusStates = st.biliOpusStates + (cardId to BiliOpusCardState(loading = true, wifiOnly = prevWifi, includeLive = prevLive)))
        }
        parseJobs[jobKey] = viewModelScope.launch {
            try {
                val gallery = withContext(Dispatchers.IO) { BiliOpusParser.resolve(url, BiliOpusParser.httpTransport()) }
                if (revision != rev) return@launch
                _uiState.update { st ->
                    val wifi = st.biliOpusStates[cardId]?.wifiOnly ?: prevWifi
                    val live = st.biliOpusStates[cardId]?.includeLive ?: prevLive
                    st.copy(biliOpusStates = st.biliOpusStates + (cardId to BiliOpusCardState(
                        gallery = gallery, selectedIdentities = gallery.items.map { it.identity }.toSet(),
                        wifiOnly = wifi, includeLive = live,
                    )))
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (revision != rev) return@launch
                val msg = (e as? BiliOpusParser.Problem)?.message ?: "B 站图文解析失败，请稍后重试。"
                _uiState.update { st ->
                    val cur = st.biliOpusStates[cardId] ?: BiliOpusCardState()
                    st.copy(biliOpusStates = st.biliOpusStates + (cardId to cur.copy(loading = false, error = msg)))
                }
            }
        }
    }

    fun cancelBiliOpus(cardId: Int) {
        parseJobs.remove("bili_opus:$cardId")?.cancel()
        _uiState.update { st ->
            val cur = st.biliOpusStates[cardId] ?: return@update st
            st.copy(biliOpusStates = st.biliOpusStates + (cardId to cur.copy(loading = false)))
        }
    }

    fun toggleBiliOpusItem(cardId: Int, identity: String) {
        _uiState.update { st ->
            val cur = st.biliOpusStates[cardId] ?: return@update st
            val next = if (identity in cur.selectedIdentities) cur.selectedIdentities - identity else cur.selectedIdentities + identity
            st.copy(biliOpusStates = st.biliOpusStates + (cardId to cur.copy(selectedIdentities = next)))
        }
    }

    fun setBiliOpusAll(cardId: Int, selectAll: Boolean) {
        _uiState.update { st ->
            val cur = st.biliOpusStates[cardId] ?: return@update st
            val next = if (selectAll) cur.gallery?.items?.map { it.identity }?.toSet() ?: emptySet() else emptySet()
            st.copy(biliOpusStates = st.biliOpusStates + (cardId to cur.copy(selectedIdentities = next)))
        }
    }

    fun setBiliOpusIncludeLive(cardId: Int, includeLive: Boolean) {
        _uiState.update { st ->
            val cur = st.biliOpusStates[cardId] ?: return@update st
            st.copy(biliOpusStates = st.biliOpusStates + (cardId to cur.copy(includeLive = includeLive)))
        }
    }

    fun setBiliOpusWifi(cardId: Int, wifiOnly: Boolean) {
        _uiState.update { st ->
            val cur = st.biliOpusStates[cardId] ?: return@update st
            st.copy(biliOpusStates = st.biliOpusStates + (cardId to cur.copy(wifiOnly = wifiOnly)))
        }
    }

    fun enqueueBiliOpus(cardId: Int) {
        val s = _uiState.value.biliOpusStates[cardId] ?: return
        val gallery = s.gallery ?: return
        if (s.enqueueBusy) return
        val selected = gallery.items.filter { it.identity in s.selectedIdentities }
        if (selected.isEmpty()) {
            emitToast("请至少勾选一张图片。")
            return
        }
        val rev = revision
        val baseName = BiliImageListPlan.fileNames(
            selected.mapIndexed { idx, item ->
                BiliImageListPlan.GalleryItem(idx, item.url, item.candidates, item.identity, 0)
            },
            gallery.title.ifBlank { "BiliOpus-${gallery.postId}" },
        )
        data class DownloadTask(
            val url: String, val identity: String, val name: String,
            val referer: String?, val backups: Array<String>?, val verifyImage: Boolean,
        )
        val tasks = ArrayList<DownloadTask>()
        selected.forEachIndexed { index, item ->
            val imgName = baseName.getOrElse(index) { "image_${index + 1}.jpg" }
            tasks.add(DownloadTask(item.url, item.identity, imgName, galleryRef(gallery.postId), item.candidates.drop(1).toTypedArray(), true))
            if (s.includeLive && item.liveUrl.isNotBlank() && item.liveUrl.lowercase(Locale.ROOT).let { u -> u.substringBefore('?').endsWith(".mp4") }) {
                val liveBase = imgName.substringBeforeLast('.') + "_live.mp4"
                tasks.add(DownloadTask(item.liveUrl, "${item.liveUrl}#live", liveBase, null, null, false))
            }
        }
        _uiState.update { st ->
            val cur = st.biliOpusStates[cardId] ?: return@update st
            st.copy(biliOpusStates = st.biliOpusStates + (cardId to cur.copy(enqueueBusy = true)))
        }
        _events.tryEmit(UiEvent.RequestNotifyPermission)
        viewModelScope.launch {
            var queued = 0
            var skipped = 0
            withContext(Dispatchers.IO) {
                for (t in tasks) {
                    if (!isActive || revision != rev) break
                    val hash = sha256Key(t.identity)
                    if (blockStateBlocking(hash) != null) { skipped++; continue }
                    val req = Intent(app, TransferService::class.java)
                        .putExtra("id", hash).putExtra("name", t.name).putExtra("url", t.url)
                        .putExtra("ref", t.referer).putExtra("expected", -1L).putExtra("wifi", s.wifiOnly)
                    if (t.backups != null && t.backups.isNotEmpty()) req.putExtra("urlBackups", t.backups)
                    if (t.verifyImage) req.putExtra("biliCover", true) else req.putExtra("webMp4", true)
                    if (runCatching { TransferService.start(app, req) }.getOrDefault(false)) queued++ else skipped++
                }
            }
            if (revision != rev) return@launch
            _uiState.update { st ->
                val cur = st.biliOpusStates[cardId] ?: return@update st
                st.copy(biliOpusStates = st.biliOpusStates + (cardId to cur.copy(enqueueBusy = false)))
            }
            emitToast(if (skipped == 0) "已加入 $queued 个文件到下载队列" else "已加入 $queued 个，跳过 $skipped 个（可能已在队列或已完成）")
            if (queued > 0 && skipped == 0) markHomeSubmitted(rev)
            if (queued > 0) navigate(MainTab.TASKS) else refreshTasks()
        }
    }

    private fun galleryRef(postId: String): String {
        return if (postId.startsWith("cv")) "https://www.bilibili.com/read/$postId/" else "https://www.bilibili.com/opus/$postId"
    }

    // --- Dropbox ---

    fun downloadDropbox(item: LinkPlanner.Item) {
        val rev = revision
        val jobKey = "dropbox:${item.cardId}"
        parseJobs[jobKey]?.cancel()
        _uiState.update { state ->
            state.copy(dropboxStates = state.dropboxStates + (item.cardId to AsyncPanelState.Loading("正在检查公开文件…")))
        }
        parseJobs[jobKey] = viewModelScope.launch {
            try {
                val url = withContext(Dispatchers.IO) { PublicMedia.cloud(item.resolvedUrl) }
                if (revision != rev) return@launch
                _uiState.update { state ->
                    state.copy(dropboxStates = state.dropboxStates + (item.cardId to AsyncPanelState.Idle))
                }
                enqueue(url, item.resolvedUrl, item.filename, null, null, -1L, null, false,
                    RecoveryPlan.simple(RecoveryPlan.Kind.SHARE), fromHome = true)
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
                    state.copy(dropboxStates = state.dropboxStates + (item.cardId to AsyncPanelState.Error(msg)))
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
        if (BiliListParser.parseTarget(item.url)?.kind == BiliListParser.Kind.SHORT_LINK) {
            inspectBiliList(item)
        } else inspectBiliVideoUrl(item.cardId, item.url)
    }

    private fun inspectBiliVideoUrl(cardId: Int, rawUrl: String) {
        parseJobs.remove("bili_batch:$cardId")?.cancel()
        val rev = revision
        val authEpoch = SiteAuth.epoch(SiteAuth.Site.BILI)
        val key = "bili:$cardId"
        parseJobs[key]?.cancel()
        _uiState.update { state ->
            state.copy(biliStates = state.biliStates + (cardId to BiliCardState(loading = true, authEpoch = authEpoch)))
        }
        parseJobs[key] = viewModelScope.launch {
            try {
                val video = withContext(Dispatchers.IO) { PublicMedia.inspect(rawUrl) }
                if (revision != rev || SiteAuth.epoch(SiteAuth.Site.BILI) != authEpoch) return@launch
                _uiState.update { state ->
                    state.copy(
                        biliListStates = state.biliListStates - cardId,
                        biliStates = state.biliStates + (
                            cardId to BiliCardState(
                                video = video, selectedPartIndex = video.index, authEpoch = authEpoch,
                            )
                        )
                    )
                }
                loadBiliStream(cardId, video, video.parts[video.index], 0)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (revision != rev || SiteAuth.epoch(SiteAuth.Site.BILI) != authEpoch) return@launch
                val msg = when (e) {
                    is PublicMedia.Problem -> e.message ?: "读取失败"
                    is IllegalArgumentException -> "链接或分集参数无效，请核对。"
                    else -> "读取失败，请检查网络或稍后重试。"
                }
                _uiState.update { state ->
                    state.copy(biliStates = state.biliStates + (cardId to BiliCardState(error = msg)))
                }
            }
        }
    }

    fun cancelBiliInspect(line: Int) {
        parseJobs.remove("bili_batch:$line")?.cancel()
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
        val nextStreamState = if (partIndex != cur.selectedPartIndex) {
            BiliStreamState(requestedQuality = cur.streamState.requestedQuality)
        } else {
            cur.streamState
        }
        _uiState.update { state ->
            state.copy(
                biliPickerModal = null,
                biliStates = state.biliStates + (
                    line to cur.copy(
                        selectedPartIndex = partIndex,
                        streamState = nextStreamState,
                    )
                )
            )
        }
        loadBiliStream(line, video, video.parts[partIndex], cur.streamState.requestedQuality)
    }

    fun loadBiliStream(line: Int, video: PublicMedia.Video, part: PublicMedia.Part, requestedQuality: Int) {
        val rev = revision
        val active = _uiState.value.biliStates[line] ?: return
        val authEpoch = active.authEpoch
        if (SiteAuth.epoch(SiteAuth.Site.BILI) != authEpoch) {
            emitToast("账号授权已变化，请重新解析后确认。")
            return
        }
        if (active.video !== video || video.parts.getOrNull(active.selectedPartIndex)?.cid != part.cid) return
        val key = "bili_stream:$line"
        val curStream = active.streamState.stream
        val samePart = active.streamState.partBvid == part.bvid && active.streamState.partCid == part.cid
        if (samePart && requestedQuality > 0 && curStream != null && curStream.quality != requestedQuality) {
            val switched = curStream.switchQuality(requestedQuality)
            if (switched != null) {
                parseJobs.remove(key)?.cancel()
                _uiState.update { state ->
                    val cur = state.biliStates[line] ?: return@update state
                    if (cur.video !== video || video.parts.getOrNull(cur.selectedPartIndex)?.cid != part.cid) return@update state
                    state.copy(
                        biliPickerModal = null,
                        biliStates = state.biliStates + (
                            line to cur.copy(
                                streamState = BiliStreamState(
                                    loading = false,
                                    stream = switched,
                                    requestedQuality = requestedQuality,
                                    partBvid = part.bvid,
                                    partCid = part.cid,
                                )
                            )
                        )
                    )
                }
                return
            }
        }
        parseJobs[key]?.cancel()
        _uiState.update { state ->
            val cur = state.biliStates[line] ?: return@update state
            state.copy(
                biliPickerModal = null,
                biliStates = state.biliStates + (
                    line to cur.copy(
                        streamState = BiliStreamState(
                            loading = true,
                            requestedQuality = requestedQuality,
                            partBvid = part.bvid,
                            partCid = part.cid,
                        )
                    )
                )
            )
        }
        parseJobs[key] = viewModelScope.launch {
            try {
                val stream = withContext(Dispatchers.IO) {
                    val activeJob = kotlinx.coroutines.currentCoroutineContext()[Job]
                    PublicMedia.stream(video, part, requestedQuality, null) {
                        activeJob?.isActive == false || SiteAuth.epoch(SiteAuth.Site.BILI) != authEpoch
                    }
                }
                if (revision != rev || !kotlinx.coroutines.currentCoroutineContext().isActive
                    || SiteAuth.epoch(SiteAuth.Site.BILI) != authEpoch) return@launch
                _uiState.update { state ->
                    val cur = state.biliStates[line] ?: return@update state
                    if (cur.video !== video || video.parts.getOrNull(cur.selectedPartIndex)?.cid != part.cid) return@update state
                    state.copy(
                        biliStates = state.biliStates + (
                            line to cur.copy(
                                streamState = BiliStreamState(
                                    loading = false,
                                    stream = stream,
                                    requestedQuality = requestedQuality,
                                    partBvid = part.bvid,
                                    partCid = part.cid,
                                )
                            )
                        )
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (revision != rev || !kotlinx.coroutines.currentCoroutineContext().isActive
                    || SiteAuth.epoch(SiteAuth.Site.BILI) != authEpoch) return@launch
                val msg = when (e) {
                    is PublicMedia.Problem -> e.message ?: "读取失败"
                    is IllegalArgumentException -> "链接或分集参数无效，请核对。"
                    else -> "读取失败，请检查网络或稍后重试。"
                }
                _uiState.update { state ->
                    val cur = state.biliStates[line] ?: return@update state
                    if (cur.video !== video || video.parts.getOrNull(cur.selectedPartIndex)?.cid != part.cid) return@update state
                    state.copy(
                        biliStates = state.biliStates + (
                            line to cur.copy(
                                streamState = BiliStreamState(
                                    error = msg,
                                    requestedQuality = requestedQuality,
                                    partBvid = part.bvid,
                                    partCid = part.cid,
                                )
                            )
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

    fun setBiliWifiOnly(line: Int, enabled: Boolean) {
        _uiState.update { state ->
            val card = state.biliStates[line] ?: return@update state
            if (card.batchBusy) return@update state
            state.copy(biliStates = state.biliStates + (line to card.copy(wifiOnly = enabled)),
                biliMultiConfirm = null)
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

    private fun editMultiPicker(line: Int, change: (BiliPickerModal.MultiParts, BiliCardState) ->
        Pair<BiliPickerModal.MultiParts, BiliCardState>) {
        _uiState.update { state ->
            val modal = state.biliPickerModal as? BiliPickerModal.MultiParts ?: return@update state
            val card = state.biliStates[line] ?: return@update state
            if (modal.rowKey != line || modal.video !== card.video || card.batchBusy) return@update state
            val (updated, edited) = change(modal, card)
            val next = if (edited.checkedPartCids == card.checkedPartCids) edited else
                edited.copy(attemptedPartCids = edited.attemptedPartCids.intersect(edited.checkedPartCids))
            state.copy(biliPickerModal = updated, biliStates = if (next === card) state.biliStates
                else state.biliStates + (line to next))
        }
    }

    fun setBiliMultiQuery(rowKey: Int, query: String) = editMultiPicker(rowKey) { modal, card ->
        modal.copy(query = query.take(64)) to card
    }

    fun toggleBiliMultiPart(line: Int, cid: Long, checked: Boolean) = editMultiPicker(line) { modal, card ->
        if (modal.video.parts.count { it.cid == cid } != 1) return@editMultiPicker modal to card
        modal.copy(rangeHint = null) to card.copy(
            checkedPartCids = BiliMultiSelect.toggle(card.checkedPartCids, cid, checked))
    }

    fun setBiliMultiVisible(line: Int, visibleCids: List<Long>, checked: Boolean) = editMultiPicker(line) { modal, card ->
        val allowed = modal.video.parts.map { it.cid }.toSet()
        val next = BiliMultiSelect.toggleVisible(card.checkedPartCids, visibleCids.filter { it in allowed }, checked)
        modal.copy(rangeHint = null) to card.copy(checkedPartCids = next)
    }

    fun setBiliMultiRangeInput(line: Int, text: String) = editMultiPicker(line) { modal, card ->
        modal.copy(rangeInput = text, rangeHint = null) to card
    }

    fun applyBiliMultiRange(line: Int) = editMultiPicker(line) { modal, card ->
        val parts = modal.video.parts
        val parsed = BiliMultiSelect.parseRangeSpec(modal.rangeInput, card.checkedPartCids,
            parts.map { it.cid }, parts.map { it.number })
        if (!parsed.ok) {
            val hint = if (modal.rangeInput.length > BiliMultiSelect.MAX_RANGE_INPUT)
                "每次最多输入 ${BiliMultiSelect.MAX_RANGE_INPUT} 个字符，请分次勾选。"
            else "范围无效或集号重复，请核对后按 1-3,8 的格式输入。"
            return@editMultiPicker modal.copy(rangeHint = hint) to card
        }
        val next = BiliMultiSelect.selectionAfterRange(card.checkedPartCids, parsed)
        modal.copy(rangeHint = parsed.summary(card.checkedPartCids.size, next)) to card.copy(checkedPartCids = next)
    }

    fun setBiliMultiTargetQuality(line: Int, quality: Int) = editMultiPicker(line) { modal, card ->
        modal to card.copy(multiTargetQuality = maxOf(0, quality))
    }

    /** Open the local confirmation summary. Never resolves stream URLs or starts the service here. */
    fun confirmBiliMultiEnqueue(line: Int) {
        val cur = _uiState.value.biliStates[line] ?: return
        val video = cur.video ?: return
        val allCids = video.parts.map { it.cid }
        val numbers = video.parts.map { it.number }
        val picker = _uiState.value.biliPickerModal as? BiliPickerModal.MultiParts
        if (cur.batchBusy || (picker != null && (picker.rowKey != line || picker.video !== video))) {
            emitToast("分集已变化，请重新打开选集。")
            return
        }
        val preview = BiliMultiSelect.preview(cur.checkedPartCids, allCids, numbers, cur.attemptedPartCids)
        if (preview == null) {
            emitToast("所选分集已失效或集号重复，请重新核对。")
            return
        }
        val tq = cur.multiTargetQuality
        if (SiteAuth.epoch(SiteAuth.Site.BILI) != cur.authEpoch) {
            emitToast("账号授权已变化，请重新解析后确认。")
            return
        }
        _uiState.update { state ->
            state.copy(
                biliPickerModal = null,
                biliMultiConfirm = BiliMultiConfirmDialog(
                    rowKey = line, video = video, preview = preview,
                    qualityLabel = BiliMultiSelect.TargetQuality(tq).label(),
                    targetQuality = tq, wifiOnly = cur.wifiOnly,
                    authEpoch = cur.authEpoch,
                ),
            )
        }
    }

    fun confirmBiliMultiDialog(confirm: Boolean) {
        val dlg = _uiState.value.biliMultiConfirm ?: return
        _uiState.update { it.copy(biliMultiConfirm = null) }
        if (!confirm) return
        val card = _uiState.value.biliStates[dlg.rowKey] ?: return
        val current = card.video ?: return
        if (SiteAuth.epoch(SiteAuth.Site.BILI) != dlg.authEpoch || card.authEpoch != dlg.authEpoch) {
            emitToast("账号授权已变化，旧确认已失效，请重新解析并确认。")
            return
        }
        if (card.batchBusy || current !== dlg.video || card.multiTargetQuality != dlg.targetQuality ||
            card.wifiOnly != dlg.wifiOnly || !dlg.preview.matches(BiliMultiSelect.preview(
                card.checkedPartCids, current.parts.map { it.cid }, current.parts.map { it.number }, card.attemptedPartCids))
        ) {
            emitToast("选集或画质已变化，请重新确认。")
            return
        }
        executeBiliMultiEnqueue(dlg.rowKey, dlg.targetQuality, dlg.preview)
    }

    fun cancelBiliBatchEnqueue(line: Int) {
        // Keep the row owned until the in-flight service submission has reported its result.
        parseJobs["bili_batch:$line"]?.cancel()
    }

    private fun executeBiliMultiEnqueue(line: Int, preferredQuality: Int, preview: BiliMultiSelect.Preview) {
        val cur = _uiState.value.biliStates[line] ?: return
        val video = cur.video ?: return
        val authEpoch = cur.authEpoch
        if (SiteAuth.epoch(SiteAuth.Site.BILI) != authEpoch) {
            emitToast("账号授权已变化，旧确认已失效，请重新解析并确认。")
            return
        }
        val rev = revision
        val jobKey = "bili_batch:$line"
        if (parseJobs.containsKey(jobKey)) {
            emitToast("该视频正在批量入队，请稍候。")
            return
        }
        val allCids = video.parts.map { it.cid }
        val chosenSet = preview.batch
        if (chosenSet.isEmpty()) return
        val attempt = BiliBatchAttempt(preview, preferredQuality)
        _uiState.update { state ->
            val latest = state.biliStates[line] ?: return@update state
            if (latest.video !== video) return@update state
            state.copy(biliStates = state.biliStates + (line to attempt.begin(latest)))
        }
        val job = viewModelScope.launch(start = kotlinx.coroutines.CoroutineStart.LAZY) {
            val owner = coroutineContext[Job]!!
            fun authCurrent() = SiteAuth.epoch(SiteAuth.Site.BILI) == authEpoch
            fun current() = revision == rev && parseJobs[jobKey] === owner &&
                _uiState.value.biliStates[line]?.video === video && authCurrent()
            val submission = attempt.submission
            try {
                _events.tryEmit(UiEvent.RequestNotifyPermission)
                val plan = withContext(Dispatchers.IO) {
                    BiliMultiSelect.planBatch(
                        chosenSet, allCids, preferredQuality,
                        { cid, q ->
                            if (!current()) throw CancellationException()
                            val part = video.parts.firstOrNull { it.cid == cid } ?: return@planBatch null
                            val stream = PublicMedia.stream(video, part, q, null) { !isActive || !current() }
                            if (!current()) throw CancellationException()
                            val rp = RecoveryPlan.bili(part.bvid, part.cid, stream.quality, stream.audio != null)
                            val name = DocumentCopy.biliPartFileName(video.title, part.bvid, part.number, stream.quality)
                            BiliMultiSelect.Resolved(stream.url, stream.audio, name, stream.quality,
                                stream.audio != null, part.cid, video.ref(part), rp.identity(),
                                stream.videoAlternates, stream.audioAlternates,
                                SingleFileIntegrity.exactMediaSize(stream))
                        },
                        { key ->
                            val hash = if (key.startsWith("id:")) sha256Key(key.removePrefix("id:")) else ""
                            hash.isNotEmpty() && blockStateBlocking(hash) != null
                        },
                        object : BiliMultiSelect.Gate {
                            override fun stillValid(): Boolean =
                                isActive && current()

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
                if (plan.cancelled || !current()) throw CancellationException()
                withContext(Dispatchers.IO) {
                    submission.dispatch(plan, { isActive && current() }) { r ->
                        val part = video.parts.firstOrNull { it.cid == r.cid } ?: return@dispatch false
                        val rp = RecoveryPlan.bili(part.bvid, r.cid, r.quality, r.separateAudio)
                        val hash = sha256Key(rp.identity())
                        val legacyId = sha256Key("${video.ref(part)}#${r.quality}")
                        if (transferIndex.contains("$legacyId.name") || TransferService.scheduled(legacyId) ||
                            blockStateBlocking(hash) != null
                        ) return@dispatch false
                        val req = Intent(app, TransferService::class.java)
                            .putExtra("id", hash).putExtra("name", r.name).putExtra("url", r.url)
                            .putExtra("ref", r.ref).putExtra("audio", r.audio)
                            .putExtra("urlBackups", r.videoAlternates.toTypedArray())
                            .putExtra("audioBackups", r.audioAlternates.toTypedArray())
                            .putExtra("expected", -1L).putExtra("wifi", cur.wifiOnly).putExtra("plan", rp.encode())
                        if (!r.separateAudio && r.exactSize > 0L) req.putExtra("mediaExactSize", r.exactSize)
                        if (!isActive || !current()) throw CancellationException()
                        TransferService.start(app, req)
                    }
                }
                attempt.completed = true
                if (!current()) return@launch
                emitToast(submission.summary())
                if (submission.added() > 0) navigate(MainTab.TASKS) else refreshTasks()
            } catch (e: CancellationException) {
                if (revision == rev && !authCurrent()) {
                    emitToast("账号授权已变化，已保留已提交的 ${submission.added()} 集并停止其余提交，请重新核对。")
                } else if (current()) {
                    emitToast("批量入队已取消，已提交 ${submission.added()} 集，其余保留勾选")
                }
                throw e
            } catch (_: Exception) {
                if (current()) emitToast("批量入队未完成，请检查网络后重试未提交的集。")
            }
        }
        parseJobs[jobKey] = job
        attempt.track(job) { finished ->
            if (parseJobs.remove(jobKey, job) && revision == rev) {
                _uiState.update { state ->
                    val latest = state.biliStates[line] ?: return@update state
                    if (latest.video !== video || revision != rev) return@update state
                    state.copy(biliStates = state.biliStates + (line to finished.finish(latest)))
                }
            }
        }
        job.start()
    }

    fun enqueueBili(video: PublicMedia.Video, part: PublicMedia.Part, stream: PublicMedia.Stream) {
        val card = _uiState.value.biliStates.values.firstOrNull { it.video === video }
        if (card == null || card.streamState.stream !== stream ||
            video.parts.getOrNull(card.selectedPartIndex)?.cid != part.cid || card.batchBusy) {
            emitToast("分集或画质已变化，请重新核对。")
            return
        }
        if (SiteAuth.epoch(SiteAuth.Site.BILI) != card.authEpoch) {
            emitToast("账号授权已变化，旧确认已失效，请重新解析并确认。")
            return
        }
        val ref = video.ref(part)
        val name = DocumentCopy.biliPartFileName(video.title, part.bvid, part.number, stream.quality)
        if (stream.quality <= 0 || video.parts.count { it.cid == part.cid } != 1) {
            emitToast("分集或画质信息异常，请重新解析。")
            return
        }
        val plan = RecoveryPlan.bili(part.bvid, part.cid, stream.quality, stream.audio != null)
        // Legacy IDs used page numbers. Never attach an old checkpoint to a new cid.
        val oldId = sha256Key("$ref#${stream.quality}")
        if (transferIndex.contains("$oldId.name") || TransferService.scheduled(oldId)) {
            emitToast("有同页码的旧版任务，请核对并处理旧记录后再添加。")
            navigate(MainTab.TASKS)
            return
        }
        enqueue(stream.url, plan.identity(), name, ref, stream.audio, -1L, null, card.wifiOnly, plan, false,
            stream.videoAlternates.toTypedArray(), stream.audioAlternates.toTypedArray(), fromHome = true,
            mediaExactSize = SingleFileIntegrity.exactMediaSize(stream))
    }

    fun enqueueBiliAttachment(video: PublicMedia.Video, part: PublicMedia.Part, kind: RecoveryPlan.Kind?) {
        val card = _uiState.value.biliStates.values.firstOrNull { it.video === video } ?: return
        if (video.parts.getOrNull(card.selectedPartIndex) !== part || card.batchBusy) return
        if (kind != null) {
            val plan = RecoveryPlan.attachment(kind, part.bvid, part.cid)
            val suffix = kind.name.removePrefix("BILI_").lowercase()
            val name = "${part.bvid}-P${part.pageInBvid}-${part.cid}.$suffix"
            enqueue(video.ref(part), plan.identity(), name, video.ref(part), null, -1L, null,
                card.wifiOnly, plan, fromHome = true)
            return
        }
        val url = video.cover(part)
        if (url.isEmpty()) return
        val ext = java.net.URI.create(url).path.substringAfterLast('.').lowercase()
        enqueue(url, url, "Bili-cover-${part.bvid}.$ext", null, null, -1L, null,
            card.wifiOnly, fromHome = true, biliCover = true)
    }

    fun enqueueBiliAudio(video: PublicMedia.Video, part: PublicMedia.Part, stream: PublicMedia.Stream) {
        val card = _uiState.value.biliStates.values.firstOrNull { it.video === video }
        if (card == null || card.streamState.stream !== stream ||
            video.parts.getOrNull(card.selectedPartIndex)?.cid != part.cid || card.batchBusy || stream.audio == null
        ) {
            emitToast("音轨信息未就绪，请重新核对画质。")
            return
        }
        val audioUrl = stream.audio ?: return
        val plan = RecoveryPlan.biliAudio(part.bvid, part.cid)
        val name = DocumentCopy.biliPartFileName(video.title, part.bvid, part.number, stream.quality).removeSuffix(".mp4") + ".m4a"
        enqueue(audioUrl, plan.identity(), name, video.ref(part), null, -1L, null, card.wifiOnly, plan, false,
            stream.audioAlternates.toTypedArray(), null, fromHome = true)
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
        if (_uiState.value.docModal != proposals) return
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
        val next = filter.coerceIn(0, taskFilters.lastIndex)
        savedState["filter"] = next
        savedState["limit"] = 20
        _uiState.update { it.copy(taskFilter = next, taskLimit = 20, batchTargets = emptyMap(),
            failedTargets = emptyMap(), failedAttachments = emptyMap(), sealedTargets = emptyMap()) }
        refreshTasks()
    }

    fun loadMoreTasks() {
        val nextLimit = _uiState.value.taskLimit + 20
        savedState["limit"] = nextLimit
        _uiState.update { it.copy(taskLimit = nextLimit) }
        refreshTasks()
    }

    // Main-thread callers coalesce ticks and commands into one pending refresh.
    fun refreshTasks() {
        refreshRequested = true
        if (refreshJob?.isActive == true) return
        refreshJob = viewModelScope.launch {
            while (isActive && refreshRequested) {
                refreshRequested = false
                val request = _uiState.value
                val snapshot = withContext(Dispatchers.IO) {
                    buildTaskSnapshot(request.taskFilter, request.taskLimit)
                }
                _uiState.update {
                    if (request.taskFilter != it.taskFilter || request.taskLimit != it.taskLimit) return@update it
                    it.copy(
                        featuredTask = snapshot.featured,
                        taskCards = snapshot.cards,
                        batchTargets = snapshot.targets,
                        legacyCards = snapshot.legacyRows,
                        legacyError = snapshot.legacyError,
                        totalCount = snapshot.total,
                        finishedCount = snapshot.finished,
                        shownCount = snapshot.shown,
                        matchedCount = snapshot.matched,
                        hasMore = snapshot.matched > snapshot.shown,
                        runningCount = snapshot.running,
                        queuedCount = snapshot.queued,
                        pausedCount = snapshot.paused,
                        failedTargets = snapshot.failedTargets,
                        failedAttachments = snapshot.failedAttachments,
                        sealedTargets = snapshot.sealedTargets,
                    )
                }
            }
        }
    }

    private data class TasksSnapshot(
        val featured: TaskSnapshot.Card?,
        val cards: List<TaskSnapshot.Card>,
        val targets: Map<String, QueueTarget>,
        val legacyRows: List<LegacyTaskItem>,
        val legacyError: Boolean,
        val total: Int,
        val finished: Int,
        val matched: Int,
        val running: Int,
        val queued: Int,
        val paused: Int,
        val failedTargets: Map<String, String?>,
        val failedAttachments: Map<String, String>,
        val sealedTargets: Map<String, String?>,
    ) {
        val shown: Int get() = cards.size + legacyRows.size
    }

    private enum class BulkAction { RETRY_FAILED, RESTORE_SEALED }

    // Both the badge and the button use these criteria. A click may only shrink the snapshot.
    private fun bulkAction(id: String): BulkAction? {
        if (TransferService.scheduled(id) || TransferService.queue.hasWriter(id) ||
            transferIndex.contains("$id.file") || !transferIndex.contains("$id.name") ||
            Publication.journal(File(app.filesDir, "transfers/$id")).exists()
        ) return null
        if (transferIndex.contains("$id.sealed")) {
            return if (TransferService.pending.containsKey(id)) null else BulkAction.RESTORE_SEALED
        }
        val status = transferIndex.getString(id, null) ?: return null
        if (status == "等待下载" || status == "已暂停" || status == "排队中" ||
            status.startsWith("流量保护") || status.startsWith("等待网络") || status.startsWith("等待 Wi-Fi") ||
            transferIndex.getBoolean("$id.paused", false) || transferIndex.getBoolean("$id.doc", false) ||
            transferIndex.getBoolean("$id.pan", false)
        ) return null
        val plan = RecoveryPlan.read(transferIndex.getString("$id.plan", null), false, false)
        return if (plan.kind == RecoveryPlan.Kind.BILI || plan.kind == RecoveryPlan.Kind.BILI_AUDIO || RecoveryPlan.attachment(plan.kind) || plan.kind == RecoveryPlan.Kind.CN || plan.kind == RecoveryPlan.Kind.PGC) {
            BulkAction.RETRY_FAILED
        } else null
    }

    private fun buildTaskSnapshot(filter: Int, limit: Int): TasksSnapshot {
        val allIds = indexedIds()
        var matched = 0
        var total = 0
        var finished = 0

        fun include(done: Boolean, attention: Boolean): Boolean {
            total++
            if (done) finished++
            if (!matchesTask(filter, done, attention)) return false
            return ++matched <= limit
        }

        val cards = ArrayList<TaskSnapshot.Card>()
        val targets = linkedMapOf<String, QueueTarget>()
        var featured: TaskSnapshot.Card? = null
        fun rank(phase: TaskSnapshot.Phase?) = when (phase) {
            TaskSnapshot.Phase.RUNNING -> 3
            TaskSnapshot.Phase.QUEUED -> 2
            TaskSnapshot.Phase.PAUSED -> 1
            else -> 0
        }
        var running = 0
        var queued = 0
        var paused = 0
        val failed = linkedMapOf<String, String?>()
        val attachments = linkedMapOf<String, String>()
        val encrypted = linkedMapOf<String, String?>()

        for (id in allIds) {
            val checking = TransferService.needsCheck(app, id)
            val file = if (checking) null else transferIndex.getString("$id.file", null)
            val sealed = if (checking) null else transferIndex.getString("$id.sealed", null)
            val snapshotTarget = currentTarget(id)
            val phaseStr = snapshotTarget.phase
            if (file == null) {
                when (phaseStr) {
                    "排队中" -> queued++
                    "传输中" -> running++
                    "已暂停" -> paused++
                    else -> if (!checking) {
                        val generation = transferIndex.getString("$id.generation", null)
                        when (bulkAction(id)) {
                            BulkAction.RETRY_FAILED -> {
                                failed[id] = generation
                                if (generation != null && transferIndex.contains("$id.attachmentFailure")) {
                                    val plan = RecoveryPlan.read(transferIndex.getString("$id.plan", null), false, false)
                                    if (plan.retryableAttachment(id, generation, generation,
                                            transferIndex.getString("$id.attachmentFailure", null))) attachments[id] = generation
                                }
                            }
                            BulkAction.RESTORE_SEALED -> encrypted[id] = generation
                            null -> Unit
                        }
                    }
                }
            }
            // Keep home independent of queue filters without another index scan.
            val visible = include(file != null, checking || (phaseStr != "传输中" && phaseStr != "排队中"))
            val candidate = when (phaseStr) {
                "传输中" -> 3
                "排队中" -> 2
                "已暂停" -> 1
                else -> 0
            }
            if (!visible && (file != null || candidate <= rank(featured?.phase))) continue
            fun collectCard(row: TaskSnapshot.Card) {
                if (visible) {
                    cards.add(row)
                    if (!checking && file == null && phaseStr.isNotEmpty()) {
                        val target = snapshotTarget
                        if ((target.pausable && row.canPause) || (target.resumable && row.canResume)) {
                            targets[id] = target
                        }
                    }
                }
                if (rank(row.phase) > rank(featured?.phase)) featured = row
            }

            if (checking) {
                val label = transferIndex.getString("$id.name", "文件")
                collectCard(if (transferIndex.contains("$id.file")) TaskSnapshot.indexedCheck(id, label)
                    else TaskSnapshot.checking(id, label))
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
                collectCard(TaskSnapshot.recovery(card, hint,
                    sealed == null && (plan.kind == RecoveryPlan.Kind.BILI || plan.kind == RecoveryPlan.Kind.BILI_AUDIO || RecoveryPlan.attachment(plan.kind) || plan.kind == RecoveryPlan.Kind.CN || plan.kind == RecoveryPlan.Kind.PGC || doc),
                    transferIndex.getBoolean("$id.paused", false) || storedStatus == "已暂停"))
            } else collectCard(card)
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
                            val title = c.getString(c.getColumnIndexOrThrow(DownloadManager.COLUMN_TITLE)) ?: "文件"
                            if (!include(state == DownloadManager.STATUS_SUCCESSFUL, state == DownloadManager.STATUS_FAILED)) continue
                            val detail = when (state) {
                                DownloadManager.STATUS_SUCCESSFUL -> "已完成 · Download / Link"
                                DownloadManager.STATUS_RUNNING -> if (size > 0) "下载中 ${got * 100 / size}%" else "下载中"
                                DownloadManager.STATUS_FAILED -> "下载失败，请检查直链和网络后重试。"
                                DownloadManager.STATUS_PAUSED -> "已暂停，等待系统重试"
                                else -> "等待下载"
                            }
                            val prefKey = allLegacy.entries.firstOrNull { it.value == id }?.key
                            legacyRows.add(LegacyTaskItem(id, state, title, detail, prefKey))
                        }
                    }
                } catch (_: RuntimeException) {
                    legacyError = true
                }
            }
        }
        val displayed = cards.mapTo(hashSetOf()) { it.id }
        return TasksSnapshot(
            targets = targets,
            featured = featured,
            cards = cards, legacyRows = legacyRows, legacyError = legacyError,
            total = total, finished = finished, matched = matched,
            running = running, queued = queued, paused = paused,
            failedTargets = failed.filterKeys { it in displayed },
            failedAttachments = attachments.filterKeys { it in displayed },
            sealedTargets = encrypted.filterKeys { it in displayed },
        )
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
    private fun resumeBlocking(id: String, attachmentGeneration: String? = null): String? {
        if (!restoringIds.add(id)) return "正在恢复该任务。"
        try {
            if (attachmentGeneration != null && bulkAction(id) != BulkAction.RETRY_FAILED) return "任务状态已变化。"
            // A queue action is not metered-data consent. Keep any existing hold intact until allowed.
            if (!transferIndex.getBoolean("$id.doc", false) &&
                NetGuard.get().blocksOnline(transferIndex.getBoolean("$id.wifi", false), id)
            ) return "流量保护已开启，请连接免费网络或在流量保护设置中确认。"
            // Already queued or waiting inside a live writer (e.g. metered hold): the 750ms network poll picks it up.
            if (TransferService.scheduled(id) && TransferService.queue.state(id) != TransferQueue.State.PAUSED)
                return if (attachmentGeneration == null) null else "已在队列中。"
            val pending = TransferService.pending[id]
            val raw = transferIndex.getString("$id.plan", null)
            val plan = RecoveryPlan.read(raw, transferIndex.getBoolean("$id.doc", false),
                transferIndex.getBoolean("$id.pan", false))
            if (attachmentGeneration != null && !plan.retryableAttachment(id, attachmentGeneration,
                    transferIndex.getString("$id.generation", null), transferIndex.getString("$id.attachmentFailure", null)))
                return "附件任务已变化。"
            if (plan.kind == RecoveryPlan.Kind.CN) {
                val generation = transferIndex.getString("$id.generation", null) ?: return "任务信息不完整，请重新分享。"
                if (sha256Key(plan.identity()) != id) return "任务身份不匹配，请重新选择。"
                if (alreadySavedBlocking(id)) return "任务正在执行、已保存或成品待核对。"
                val canonical = CnMediaParser.canonicalUrl(plan.cnSite, plan.cnPostId)
                    ?: return "无法还原原作品地址，请重新分享。"
                val cnRef = CnMediaParser.recognize(canonical) ?: return "无法识别原作品地址，请重新分享。"
                val updated = try {
                    CnMediaParser.resolve(cnRef, CnMediaGuard.HTTP) { false }
                } catch (e: CnMediaModels.CnMediaError) {
                    return e.message ?: "重新解析失败，请重新分享链接。"
                }
                if (cnRef.site != updated.ref.site || cnRef.postId != updated.ref.postId) {
                    return "解析结果与原作品不一致，已拒绝下载。"
                }
                val wantSel = plan.cnSelection()
                val matched = updated.items.firstOrNull { it.selection() == wantSel }
                    ?: return "原媒体已变更或顺序已调整，请重新分享后预览选择。"
                val primary = matched.candidates.firstOrNull() ?: return "原媒体无可用地址，请重新分享。"
                val backups = if (matched.candidates.size > 1) matched.candidates.drop(1).toTypedArray() else emptyArray()
                val name = transferIndex.getString("$id.name", null) ?: return "任务已移除。"
                val request = Intent(app, TransferService::class.java)
                    .putExtra("id", id).putExtra("name", name).putExtra("plan", plan.encode())
                    .putExtra("restoreGeneration", generation)
                    .putExtra("ref", CnMediaParser.defaultReferer(updated.ref.site))
                    .putExtra("url", primary)
                    .putExtra("urlBackups", backups)
                    .putExtra("wifi", transferIndex.getBoolean("$id.wifi", false))
                return if (TransferService.start(app, request)) null else "任务状态已变化或存储空间不足，请刷新。"
            }
            if (RecoveryPlan.attachment(plan.kind)) {
                val generation = attachmentGeneration ?: transferIndex.getString("$id.generation", null) ?: return "请重新选择分集。"
                val name = transferIndex.getString("$id.name", null) ?: return "任务已移除。"
                val req = Intent(app, TransferService::class.java)
                    .putExtra("id", id).putExtra("name", name).putExtra("plan", plan.encode())
                    .putExtra("retryFailedAttachment", attachmentGeneration != null)
                    .putExtra("restoreGeneration", generation)
                    .putExtra("wifi", transferIndex.getBoolean("$id.wifi", false))
                return if (TransferService.start(app, req)) null else "附件已变更，请重新选择。"
            }
            if (plan.kind == RecoveryPlan.Kind.PGC) {
                val generation = transferIndex.getString("$id.generation", null) ?: return "任务信息不完整，请重新选择。"
                if (sha256Key(plan.identity()) != id) return "任务身份不匹配，请重新选择。"
                if (alreadySavedBlocking(id)) return "任务正在执行、已保存或成品待核对。"
                val p = runCatching { PublicMedia.pgcEpisodePart(plan.epId, null) { false } }.getOrNull()
                val stream = PublicMedia.pgcStreamForRecovery(plan.epId, p?.cid ?: 0L, p?.bvid, plan, null) { false }
                if (!plan.accepts(stream.quality, stream.audio != null))
                    return "原画质或音视频组合已不可用，请重新选择。"
                val name = transferIndex.getString("$id.name", null) ?: return "任务已移除。"
                val request = Intent(app, TransferService::class.java)
                    .putExtra("id", id).putExtra("name", name).putExtra("plan", plan.encode())
                    .putExtra("restoreGeneration", generation).putExtra("ref", PublicMedia.pgcReferer(plan.epId))
                    .putExtra("url", stream.url).putExtra("wifi", transferIndex.getBoolean("$id.wifi", false))
                    .putExtra("urlBackups", stream.videoAlternates.toTypedArray())
                    .putExtra("audioBackups", stream.audioAlternates.toTypedArray())
                if (stream.audio != null) {
                    request.putExtra("audio", stream.audio)
                } else {
                    val exactSize = SingleFileIntegrity.exactMediaSize(stream)
                    if (exactSize > 0L) request.putExtra("mediaExactSize", exactSize)
                }
                return if (TransferService.start(app, request)) null else "任务状态已变化或存储空间不足，请刷新。"
            }
            if (plan.kind != RecoveryPlan.Kind.BILI && plan.kind != RecoveryPlan.Kind.BILI_AUDIO) {
                if (pending == null) return "请重新导入链接或选择原文件。"
                return if (TransferService.start(app, pending)) null else "暂时无法继续，请检查任务状态或存储空间。"
            }
            val generation = transferIndex.getString("$id.generation", null) ?: return "任务信息不完整，请重新选择。"
            if (sha256Key(plan.identity()) != id) return "任务身份不匹配，请重新选择。"
            if (alreadySavedBlocking(id)) return "任务正在执行、已保存或成品待核对。"
            val video = PublicMedia.inspectForRecovery("https://www.bilibili.com/video/${plan.bv}/")
            val position = plan.locate(video.bv, video.parts.map { it.cid })
            if (position < 0) return "原分集已缺失或重复，请重新选择分集。"
            val part = video.parts[position]
            val name = transferIndex.getString("$id.name", null) ?: return "任务已移除。"
            val request = Intent(app, TransferService::class.java)
                .putExtra("id", id).putExtra("name", name).putExtra("plan", plan.encode())
                .putExtra("restoreGeneration", generation).putExtra("ref", video.ref(part))
                .putExtra("wifi", transferIndex.getBoolean("$id.wifi", false))
            if (plan.kind == RecoveryPlan.Kind.BILI_AUDIO) {
                val audioStream = PublicMedia.audioStream(video, part)
                if (audioStream.audio == null) return "原音轨已不可用，请重新选择。"
                request.putExtra("url", audioStream.audio)
                request.putExtra("urlBackups", audioStream.audioAlternates.toTypedArray())
            } else {
                val stream = PublicMedia.streamForRecovery(video, part, plan)
                if (!plan.accepts(stream.quality, stream.audio != null))
                    return "原画质或音视频组合已不可用，请重新选择。"
                request.putExtra("url", stream.url).putExtra("audio", stream.audio)
                request.putExtra("urlBackups", stream.videoAlternates.toTypedArray())
                request.putExtra("audioBackups", stream.audioAlternates.toTypedArray())
                val exactSize = SingleFileIntegrity.exactMediaSize(stream)
                if (exactSize > 0L) request.putExtra("mediaExactSize", exactSize)
            }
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
        val targets = _uiState.value.sealedTargets
        if (targets.isEmpty()) {
            emitToast("没有可恢复的已加密链接。")
            return
        }
        _uiState.update { it.copy(bulkRestoring = true) }
        viewModelScope.launch {
            var bad = 0
            var queued = 0
            try {
                withContext(Dispatchers.IO) {
                    for ((id, generation) in targets.entries.toList().asReversed()) {
                        if (!isActive || !restoringIds.add(id)) continue
                        try {
                            if (bulkAction(id) != BulkAction.RESTORE_SEALED ||
                                generation != transferIndex.getString("$id.generation", null)
                            ) continue
                            val sealed = transferIndex.getString("$id.sealed", null) ?: continue
                            val name = transferIndex.getString("$id.name", null) ?: continue
                            val url = ResumeLink.open(id, sealed)
                            if (sha256Key(url) != id || !url.startsWith("https://")) throw IllegalArgumentException()
                            if (isActive && sealed == transferIndex.getString("$id.sealed", null) &&
                                generation == transferIndex.getString("$id.generation", null) &&
                                bulkAction(id) == BulkAction.RESTORE_SEALED &&
                                enqueueQuietBlocking(url, url, name, null, null, -1L, sealed, transferIndex.getBoolean("$id.wifi", false), restoreSealed = true)
                            ) queued++
                        } catch (e: CancellationException) {
                            throw e
                        } catch (_: Exception) {
                            bad++
                        } finally {
                            restoringIds.remove(id)
                        }
                    }
                }
                emitToast(if (bad == 0) "已恢复 $queued 项" else "已恢复 $queued 项，$bad 项恢复失败")
            } finally {
                _uiState.update { it.copy(bulkRestoring = false) }
                refreshTasks()
            }
        }
    }

    private fun stillMatches(id: String, target: QueueTarget) = target.revision == TransferService.queue.revision(id) && target.unchanged(
        TransferService.stateName(id), transferIndex.getString("$id.generation", null),
        transferIndex.contains("$id.file") || TransferService.needsCheck(app, id),
    )

    fun pauseAllTasks() {
        val targets = _uiState.value.batchTargets.filterValues { it.pausable }
        viewModelScope.launch {
            val count = withContext(Dispatchers.IO) {
                targets.count { (id, target) -> stillMatches(id, target) && TransferService.pause(app, id) }
            }
            emitToast(when {
                count == 0 -> "没有可暂停的任务，请刷新队列。"
                count < targets.size -> "已暂停 $count 项，其余任务状态已变化。"
                else -> "已暂停 $count 项"
            })
            refreshTasks()
        }
    }

    fun retryFailedTasks() = retryFailures(_uiState.value.failedTargets, false)

    fun retryFailedAttachments(targets: Map<String, String>) = retryFailures(targets, true)

    private fun retryFailures(targets: Map<String, String?>, attachmentsOnly: Boolean) {
        if (targets.isEmpty() || _uiState.value.retryingFailures) return
        _uiState.update { it.copy(retryingFailures = true) }
        viewModelScope.launch {
            try {
                val started = withContext(Dispatchers.IO) {
                    targets.entries.toList().asReversed().count { (id, generation) ->
                        isActive && (!attachmentsOnly || generation != null) &&
                            bulkAction(id) == BulkAction.RETRY_FAILED &&
                            transferIndex.getString("$id.generation", null) == generation &&
                            resumeBlocking(id, if (attachmentsOnly) generation else null) == null
                    }
                }
                val label = if (attachmentsOnly) "B 站附件" else "失败任务"
                emitToast("$label 已重新排队 $started 项，跳过 ${targets.size - started} 项。" +
                    if (started < targets.size) "请检查网络策略或任务状态。" else "")
            } finally {
                _uiState.update { it.copy(retryingFailures = false) }
                refreshTasks()
            }
        }
    }

    fun resumeAllTasks() {
        val targets = _uiState.value.batchTargets.filterValues { it.resumable }
        viewModelScope.launch {
            val started = withContext(Dispatchers.IO) {
                targets.keys.sortedBy { transferIndex.getLong("$it.time", 0L) }.count { id ->
                    stillMatches(id, targets.getValue(id)) && !TransferService.queue.hasWriter(id) &&
                        TransferService.paused(id) && resumeBlocking(id) == null
                }
            }
            emitToast(if (started == 0) "没有可继续的任务，请逐项检查。" else "已重新排队 $started 项")
            refreshTasks()
        }
    }

    private fun currentTarget(id: String) =
        synchronized(TransferService.queue) {
            QueueTarget(TransferService.stateName(id), transferIndex.getString("$id.generation", null),
                TransferService.queue.revision(id))
        }

    fun requestDiscard(id: String, name: String) {
        val row = _uiState.value.taskCards.firstOrNull { it.id == id && it.canDiscard }
        if (row == null || row.name != name) {
            emitToast("任务已变化，请重新核对。")
            return
        }
        val guard = DiscardGuard(currentTarget(id), row.canResetCheck)
        _uiState.update { it.copy(discardTarget = id to name, discardGuard = guard) }
    }

    fun confirmDiscard(confirm: Boolean) {
        val state = _uiState.value
        val target = state.discardTarget
        val guard = state.discardGuard
        _uiState.update { it.copy(discardTarget = null, discardGuard = null) }
        if (!confirm || target == null || guard == null) return
        val id = target.first
        viewModelScope.launch {
            val ok = withContext(Dispatchers.IO) {
                guard.permits(currentTarget(id), TransferService.hasJournal(app, id),
                    transferIndex.contains("$id.file"), TransferService.queue.hasWriter(id)) &&
                    TransferService.discard(app, id, guard.target.phase, guard.target.generation, guard.target.revision, guard.journal)
            }
            if (!ok) emitToast("任务状态已改变或临时文件无法清理，请重新核对。")
            refreshTasks()
        }
    }

    fun requestResetCheck(id: String, name: String) {
        val receipt = transferIndex.getString("$id.file", null)
        if (receipt == null) {
            _uiState.update { it.copy(resetCheckTarget = ResetTarget(id, name, null, "")) }
            return
        }
        viewModelScope.launch {
            val revision = withContext(Dispatchers.IO) {
                if (TransferService.reconcile(app, id) != Publication.State.CHECK) return@withContext null
                runCatching { Publication.journalRevision(MediaPublication(app, id).folder) }.getOrNull()
            }
            if (revision == null) {
                refreshTasks()
                return@launch
            }
            _uiState.update { it.copy(resetCheckTarget = ResetTarget(id, name, receipt, revision)) }
        }
    }

    fun confirmResetCheck(confirm: Boolean) {
        val target = _uiState.value.resetCheckTarget
        _uiState.update { it.copy(resetCheckTarget = null) }
        if (target == null || !confirm) return
        viewModelScope.launch {
            if (target.receipt != null) {
                val kept = withContext(Dispatchers.IO) {
                    TransferService.isolateConflict(app, target.id, target.receipt, target.token)
                }
                emitToast(if (kept) "已保留原回执并隔离暂存记录。" else "无法确认归属或状态已变化，所有文件均保留。")
                refreshTasks()
                return@launch
            }
            val ok = withContext(Dispatchers.IO) { TransferService.resetPublicationForRetry(app, target.id) }
            emitToast(if (ok) "已重置发布核对，已下载断点已保留，可点击继续" else "未能重置：任务正在执行或记录仍在核对中，请稍后再试")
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
            legacyPrefs.edit { remove(id) }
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
        _uiState.update { state -> state.copy(pendingRemoval = state.batchTargets.filterValues { it.removable }) }
    }

    fun confirmRemoveIdle(confirm: Boolean) {
        val state = _uiState.value
        val pending = state.pendingRemoval
        _uiState.update { it.copy(pendingRemoval = emptyMap()) }
        if (!confirm || pending.isEmpty()) return
        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) {
                if (pending.any { (id, target) ->
                        state.batchTargets[id] != target || !stillMatches(id, target) ||
                            TransferService.hasJournal(app, id) || TransferService.queue.hasWriter(id)
                    }) return@withContext null
                var rem = 0
                var fail = 0
                for ((id, target) in pending) {
                    if (stillMatches(id, target) && !TransferService.hasJournal(app, id) &&
                        !TransferService.queue.hasWriter(id) && TransferService.discard(app, id, target.phase, target.generation, target.revision, false)) rem++ else fail++
                }
                rem to fail
            }
            if (result == null) {
                emitToast("任务已变化或仍在写入，未移除任何任务。请重新核对。")
                refreshTasks()
                return@launch
            }
            val (removed, failed) = result
            emitToast(if (failed == 0) "已移除 $removed 项" else "已移除 $removed 项，$failed 项状态变化或暂不可移除")
            refreshTasks()
        }
    }

    fun openCompletedTask(id: String) {
        val raw = transferIndex.getString("$id.file", null)
        if (raw == null) {
            emitToast("请到 Download/Link 查看文件。")
            return
        }
        val uri = raw.toUri()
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

    private fun markHomeSubmitted(rev: Int) {
        if (revision == rev && _uiState.value.plannedItems.size == 1) {
            _uiState.update { it.copy(homeSubmitted = true) }
        }
    }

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
        fromHome: Boolean = false,
        biliCover: Boolean = false,
        mediaExactSize: Long = -1L,
    ) {
        val rev = revision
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
                if (!fromHome || revision == rev) navigate(MainTab.TASKS)
                return@launch
            }
            try {
                _events.tryEmit(UiEvent.RequestNotifyPermission)
                val req = Intent(app, TransferService::class.java)
                    .putExtra("id", hash)
                    .putExtra("name", name)
                    .putExtra("url", url)
                    .putExtra("biliCover", biliCover)
                    .putExtra("ref", referer)
                    .putExtra("audio", audio)
                    .putExtra("expected", expected)
                    .putExtra("sealed", sealed)
                    .putExtra("wifi", wifi)
                if (!urlBackups.isNullOrEmpty()) req.putExtra("urlBackups", urlBackups)
                if (!audioBackups.isNullOrEmpty()) req.putExtra("audioBackups", audioBackups)
                if (audio == null && mediaExactSize > 0L) req.putExtra("mediaExactSize", mediaExactSize)
                req.putExtra("restoreSealed", restoreSealed)
                if (plan != null) req.putExtra("plan", plan.encode())
                if (withContext(Dispatchers.IO) { TransferService.start(app, req) }) {
                    if (fromHome) markHomeSubmitted(rev)
                    emitToast("已加入后台下载队列")
                }
                else emitToast("未加入队列，请检查已有任务、成品状态与存储空间。")
                if (!fromHome || revision == rev) navigate(MainTab.TASKS)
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

    private fun legacyBlocksDownload(hash: String): Boolean {
        val old = legacyPrefs.getLong(hash, -1L)
        if (old != -1L) {
            try {
                downloadManager.query(DownloadManager.Query().setFilterById(old))?.use { c ->
                    if (c.moveToFirst() && c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS)) != DownloadManager.STATUS_FAILED) {
                        return true
                    }
                }
            } catch (_: RuntimeException) {
                // fall through
            }
        }
        return false
    }

    private fun blockStateBlocking(hash: String): String? {
        if (legacyBlocksDownload(hash)) return "queued"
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

    companion object {
        private const val CN_SERIES_BATCH_LIMIT = 20
        private const val BILI_LIST_DEFAULT_PICK = 50
        private const val BILI_LIST_MAX_BATCH = 100
        private const val BILI_SPACE_DEFAULT_LIMIT = 300L
    }
}
