package app.link.mobile

import android.content.ActivityNotFoundException
import androidx.core.net.toUri
import android.content.Intent
import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.asExecutor
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.getAndUpdate
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

data class GeneralTaskRow(
    val taskId: String,
    val filename: String,
    val category: String,
    val status: String,
    val statusText: String,
    val done: Long,
    val size: Long,
    val speedBps: Long,
    val message: String,
    val needsOriginalLink: Boolean,
    val canOpen: Boolean,
    val digest: String,
    val priority: Int,
    val createdAt: Long = 0,
    val completedAt: Long = 0,
    val canResumeDirectly: Boolean? = null,
) {
    val canPause: Boolean get() = status == "running" || status == "queued" || status == "waiting"
    val canCancel: Boolean get() = canPause || status == "paused" || status == "failed"
    val selectable: Boolean get() = canPause || canResume || canCancel
    val canResume: Boolean
        get() = canResumeDirectly
            ?: (!needsOriginalLink && (status == "paused" || status == "failed" || status == "cancelled"))
}

private val productDigest = Regex("[a-fA-F0-9]{64}")
internal val GeneralTaskRow.canCopyVerified: Boolean
    get() = status == "completed" && productDigest.matches(digest)

/** Old downloads can have a generic provider type even for a known document. */
internal fun productMime(filename: String, provider: String?, lookup: (String) -> String?): String {
    val supplied = provider?.trim().orEmpty()
    if (supplied.isNotEmpty() && !supplied.equals("application/octet-stream", true) && supplied != "*/*") {
        return supplied
    }
    val ext = GeneralFilePlan.extension(filename)
    if (ext in GeneralFilePlan.DOCUMENT || ext in GeneralFilePlan.AUDIO ||
        ext in GeneralFilePlan.VIDEO || ext in GeneralFilePlan.IMAGE || ext in GeneralFilePlan.ARCHIVE) {
        lookup(ext)?.takeIf { it.isNotBlank() }?.let { return it }
    }
    return supplied.ifEmpty { "*/*" }
}

private val downloadRow = Regex("content://media/(external|external_primary)/downloads/[1-9][0-9]*")

internal data class ProductCheck(val location: String = "", val mime: String = "*/*", val issue: String = "")

/** The descriptor is opened read-only and closed by sizeOf. Unknown lengths are valid for pipes. */
internal fun inspectProduct(
    expected: Long,
    resolve: () -> String?,
    sizeOf: (String) -> Long?,
    typeOf: (String) -> String?,
): ProductCheck {
    try {
        val location = resolve()
        if (location == null || !downloadRow.matches(location)) {
            return ProductCheck(issue = "无法确认原文件，请在系统下载中查找 LumaFiles。")
        }
        val size = sizeOf(location) ?: return ProductCheck(issue = "存储服务暂时不可用，请稍后重试。")
        if (expected > 0 && size >= 0 && expected != size) {
            return ProductCheck(issue = "文件大小与下载记录不符，已停止打开。请核对文件或重新下载。")
        }
        return ProductCheck(location, typeOf(location)?.takeIf { it.isNotBlank() } ?: "*/*")
    } catch (cancelled: kotlinx.coroutines.CancellationException) {
        throw cancelled
    } catch (_: java.io.FileNotFoundException) {
        return ProductCheck(issue = "原位置找不到文件，可能已移动或删除。请查看系统下载或重新下载。")
    } catch (_: SecurityException) {
        return ProductCheck(issue = "没有读取权限，请在系统下载中核对文件。")
    } catch (_: IllegalArgumentException) {
        return ProductCheck(issue = "文件位置已失效，请在系统下载中核对。")
    } catch (_: java.io.IOException) {
        return ProductCheck(issue = "读取文件失败，请检查存储设备后重试。")
    } catch (_: RuntimeException) {
        return ProductCheck(issue = "存储服务暂时不可用，请稍后重试。")
    }
}

enum class GeneralTaskFilter(val label: String) {
    ALL("全部"), ACTIVE("进行中"), PAUSED("已暂停"), FAILED("失败"),
    MISSING("待补链接"), DONE("已完成"), CANCELLED("已取消");

    fun accepts(task: GeneralTaskRow): Boolean = when (this) {
        ALL -> true
        ACTIVE -> task.canPause || task.status == "saving"
        PAUSED -> task.status == "paused"
        FAILED -> task.status == "failed"
        MISSING -> task.needsOriginalLink
        DONE -> task.status == "completed"
        CANCELLED -> task.status == "cancelled"
    }
}

enum class GeneralTaskSort(val label: String) {
    QUEUE("队列顺序"), NEWEST("最新添加"), FINISHED("最近完成"), NAME("文件名"), SIZE("大文件优先")
}

internal fun GeneralDownloadUiState.searchRows(): List<GeneralTaskRow> {
    val needle = fileQuery.trim()
    return if (needle.isEmpty()) tasks else tasks.filter { it.filename.contains(needle, ignoreCase = true) }
}

internal fun GeneralDownloadUiState.visibleRows(matches: List<GeneralTaskRow> = searchRows()): List<GeneralTaskRow> {
    val rows = matches.filter(taskFilter::accepts)
    // Stable ties retain queue order. Sorting is presentation-only.
    return when (taskSort) {
        GeneralTaskSort.QUEUE -> rows
        GeneralTaskSort.NEWEST -> rows.sortedByDescending { it.createdAt }
        GeneralTaskSort.FINISHED -> rows.sortedByDescending { if (it.status == "completed") it.completedAt else -1L }
        GeneralTaskSort.NAME -> rows.sortedWith(compareBy(String.CASE_INSENSITIVE_ORDER) { it.filename })
        GeneralTaskSort.SIZE -> rows.sortedByDescending { it.size }
    }
}

internal fun GeneralDownloadUiState.searchingFor(query: String) =
    if (query == fileQuery) this else copy(fileQuery = query, selectedIds = emptySet())

internal fun GeneralDownloadUiState.selectableIds() =
    searchRows().filter { it.selectable && taskFilter.accepts(it) }.mapTo(linkedSetOf()) { it.taskId }

internal fun GeneralDownloadUiState.withRows(rows: List<GeneralTaskRow>): GeneralDownloadUiState {
    val next = copy(tasks = rows)
    return if (selectedIds.isEmpty()) next else next.copy(selectedIds = selectedIds.intersect(next.selectableIds()))
}

internal fun GeneralDownloadUiState.filteredBy(filter: GeneralTaskFilter) =
    if (filter == taskFilter) this else copy(taskFilter = filter, selectedIds = emptySet())

internal fun GeneralDownloadUiState.toggleAllVisible(): GeneralDownloadUiState {
    val ids = selectableIds()
    return copy(selectedIds = if (selectedIds.containsAll(ids)) emptySet() else ids)
}

internal fun GeneralDownloadUiState.selectedRows() =
    searchRows().filter { it.taskId in selectedIds && taskFilter.accepts(it) }

internal fun GeneralDownloadUiState.resumeTargets() = selectedRows().filter { it.canResume }.map { it.taskId }
internal fun GeneralDownloadUiState.pauseTargets() = selectedRows().filter { it.canPause }.map { it.taskId }
internal fun GeneralDownloadUiState.cancelTargets() =
    selectedRows().filter { it.canCancel }.associate { it.taskId to it.status }

data class GeneralDownloadUiState(
    val ready: Boolean = false,
    val openingId: String? = null,
    val productIssueId: String? = null,
    val productIssue: String = "",
    val enabled: Boolean = false,
    val wifiOnly: Boolean = false,
    val rememberLinks: Boolean = false,
    val maxConcurrent: Int = 3,
    val globalLimitKib: Int = 0,
    val pageTab: Int = 0,   // 0 tasks, 1 batch, 2 settings
    val tasks: List<GeneralTaskRow> = emptyList(),
    val taskFilter: GeneralTaskFilter = GeneralTaskFilter.ALL,
    val taskSort: GeneralTaskSort = GeneralTaskSort.QUEUE,
    val fileQuery: String = "",
    val selectedIds: Set<String> = emptySet(),
    val singleInput: String = "",
    val checksum: String = "",
    val submitting: Boolean = false,
    val batchInput: String = "",
    val noticeText: String = "",
    val errorText: String = "",
)

internal enum class FileAction { CANCEL, REMOVE }

internal val GeneralTaskRow.canRemoveRecord: Boolean
    get() = status in setOf("queued", "waiting", "paused", "failed", "cancelled", "completed")

internal data class FileConfirmation(val task: GeneralTaskRow, val action: FileAction) {
    val label: String get() = when {
        action == FileAction.CANCEL -> "取消任务"
        task.status == "completed" -> "仅移除记录"
        else -> "移除任务"
    }
    val explanation: String get() = when {
        action == FileAction.CANCEL -> "将清理未完成的下载，保留任务记录。想保留断点请用暂停。"
        task.status == "completed" -> "已保存的文件会保留。移除记录后，无法再从这里打开文件或按原校验值重新下载。"
        else -> "将移除任务记录并清理未完成的下载，之后无法从此断点继续。"
    }

    fun stillApplies(state: GeneralDownloadUiState): Boolean =
        state.pageTab == 0 && state.openingId != task.taskId && state.searchRows().any {
            it.taskId == task.taskId && it.status == task.status && it.filename == task.filename &&
                state.taskFilter.accepts(it) && when (action) {
                    FileAction.CANCEL -> it.canCancel
                    FileAction.REMOVE -> it.canRemoveRecord
                }
        }
}

internal fun GeneralDownloadUiState.canFinishOpen(target: GeneralTaskRow): Boolean =
    openingId == target.taskId && pageTab == 0 && searchRows().any {
        it.taskId == target.taskId && it.canOpen && it.digest == target.digest && taskFilter.accepts(it)
    }

internal fun GeneralDownloadUiState.matchesDraft(sent: GeneralDownloadUiState, batch: Boolean): Boolean =
    if (batch) batchInput == sent.batchInput
    else singleInput == sent.singleInput && checksum == sent.checksum

/** Apply a reply only to the draft that was actually submitted. */
internal fun GeneralDownloadUiState.afterSubmission(
    sent: GeneralDownloadUiState,
    result: GeneralDownloadManager.ImportResult?,
): GeneralDownloadUiState {
    val batch = result != null
    if (!matchesDraft(sent, batch)) return this
    val added = result?.added ?: 1
    val skipped = result?.skipped ?: 0
    val remaining = result?.remaining.orEmpty()
    val recoveryDrafts = result?.recoveryDrafts ?: 0
    val complete = added > 0 && remaining.isBlank()
    val duplicatesOnly = added == 0 && skipped > 0 && remaining.isBlank()
    val sameTab = pageTab == sent.pageTab
    val destination = if (sameTab && complete && fileQuery == sent.fileQuery && taskFilter == sent.taskFilter)
        filteredBy(GeneralTaskFilter.ALL).searchingFor("") else this
    return destination.copy(
        singleInput = if (batch) singleInput else "",
        checksum = if (batch) checksum else "",
        batchInput = if (batch && added > 0) remaining else batchInput,
        pageTab = if (batch && complete && pageTab == 1 && sameTab) 0 else pageTab,
        noticeText = when {
            !sameTab -> noticeText
            complete -> "已加入 $added 项，跳过重复 $skipped 项"
            duplicatesOnly -> "这 $skipped 项已在任务列表中，未重复添加。"
            else -> ""
        },
        errorText = when {
            !sameTab -> errorText
            complete || duplicatesOnly -> ""
            recoveryDrafts > 0 -> "已加入 $added 项。另有 $recoveryDrafts 个旧任务需要原链接，请在「文件任务」点「补原链接」恢复。其他未提交内容请分行检查。"
            else -> "已添加 $added 项，跳过重复 $skipped 项。未提交的内容已保留，请检查链接和存储空间。"
        },
    )
}

class GeneralDownloadController(application: Application) : AndroidViewModel(application) {
    internal companion object {
        private val submittingLinks = MutableStateFlow<Set<java.net.URI>>(emptySet())
        val pendingLinks = submittingLinks.asStateFlow()
    }
    private val appContext = application.applicationContext
    // Preserve tap order without making the UI wait on fsync, recovery hashes or provider I/O.
    private val commands = Dispatchers.IO.limitedParallelism(1)
    private lateinit var manager: GeneralDownloadManager
    private val _state = MutableStateFlow(GeneralDownloadUiState())
    val state: StateFlow<GeneralDownloadUiState> = _state.asStateFlow()

    init {
        viewModelScope.launch(commands) {
            while (true) {
                val acquired = GeneralDownloadManager.tryAcquire(appContext)
                if (acquired != null) {
                    manager = acquired
                    break
                }
                delay(150)
            }
            manager.retryForeground()
            var ticks = 0
            while (true) {
                refreshTasks()
                // Safety net: retry queued work stuck after a denied FGS start once cooldown expires.
                if (++ticks % 4 == 0 && _state.value.tasks.any { it.status == "queued" }) {
                    manager.retryForegroundCooldown()
                }
                delay(500)
            }
        }
    }

    private fun refreshTasks() {
        val warning = manager.takePersistenceError()
        val rows = manager.snapshot().map { t ->
            val status = t.status
            val missing = t.requiresOriginalLink()
            GeneralTaskRow(
                taskId = t.id, filename = t.filename,
                category = GeneralFilePlan.category(t.filename, ""),
                status = status, statusText = t.displayStatus(status),
                done = t.displayDone(),
                size = if (status == "completed" && t.size <= 0) t.done else t.displaySize(),
                speedBps = if (status == "running") t.speedBps else 0,
                message = t.message,
                needsOriginalLink = missing,
                digest = if (status == "completed") t.actualSha256 else "",
                canOpen = status == "completed" && t.productUri.isNotEmpty(),
                priority = t.priority,
                createdAt = t.createdAt,
                completedAt = t.completedAt,
                canResumeDirectly = t.canResumeDirectly(),
            )
        }
        _state.update {
            it.withRows(rows).copy(
                ready = true, enabled = manager.enabled(), wifiOnly = manager.wifiOnly(), rememberLinks = manager.rememberLinks(),
                maxConcurrent = manager.maxConcurrent(), globalLimitKib = (manager.globalRateBps() / 1024).toInt(),
                errorText = warning.ifEmpty { it.errorText },
            )
        }
    }

    private fun command(action: () -> Unit) {
        if (!_state.value.ready) return
        viewModelScope.launch(commands) {
            action()
            refreshTasks()
        }
    }

    fun onPageVisible() = command { manager.retryForeground() }

    /** Enqueue a trusted, already-validated LAN direct URL into the general file queue. */
    fun submitDirectLink(url: String, onResult: (Boolean) -> Unit) {
        val key = LanSync.directKey(url)
        if (key in submittingLinks.getAndUpdate { it + key }) return
        viewModelScope.launch {
            val ok = withContext(commands) {
                if (!::manager.isInitialized) return@withContext false
                try {
                    manager.create(url, "", 1, "")
                } catch (_: Exception) {
                    return@withContext false
                }
                refreshTasks()
                true
            }
            onResult(ok)
        }.invokeOnCompletion {
            submittingLinks.update { it - key }
        }
    }


    fun setRememberLinks(v: Boolean) = command { manager.setRememberLinks(v) }

    fun setEnabled(v: Boolean) = command { manager.setEnabled(v) }

    fun setPageTab(tab: Int) { _state.update { it.copy(pageTab = tab, errorText = "", noticeText = "") } }

    fun setSingleInput(text: String) { _state.update { it.copy(singleInput = text, errorText = "", noticeText = "") } }

    fun setChecksum(text: String) {
        _state.update { it.copy(checksum = text.trim(), errorText = "", noticeText = "") }
    }

    fun setBatchInput(text: String) { _state.update { it.copy(batchInput = text, errorText = "", noticeText = "") } }

    fun submit(batch: Boolean) {
        val state = _state.value
        if (!state.enabled || state.submitting) return
        val text = if (batch) state.batchInput else state.singleInput
        if (text.isBlank()) return
        _state.update { it.copy(submitting = true, errorText = "", noticeText = "") }
        viewModelScope.launch(commands) {
            try {
                val result = if (batch) manager.importBatch(text) else null
                if (!batch) manager.create(text.trim(), "", 1, state.checksum)
                _state.update { it.afterSubmission(state, result) }
                refreshTasks()
            } catch (e: java.io.IOException) {
                _state.update {
                    if (it.pageTab == state.pageTab && it.matchesDraft(state, batch))
                        it.copy(errorText = e.message ?: "创建任务失败，草稿已保留。")
                    else it
                }
            } finally {
                _state.update { it.copy(submitting = false) }
            }
        }
    }

    fun setFileQuery(query: String) = _state.update { it.searchingFor(query) }
    fun setTaskSort(sort: GeneralTaskSort) = _state.update { it.copy(taskSort = sort) }
    fun setTaskFilter(filter: GeneralTaskFilter) = _state.update { it.filteredBy(filter) }
    fun toggleAllVisible() = _state.update { it.toggleAllVisible() }
    fun pauseSelected() {
        val ids = _state.value.pauseTargets()
        if (ids.isNotEmpty()) command { manager.pause(ids) }
    }
    fun resumeSelected() {
        val ids = _state.value.resumeTargets()
        if (ids.isNotEmpty()) command { manager.resume(ids) }
    }

    fun submitRecovery(task: GeneralTaskRow, url: String, onResult: (String?) -> Unit) {
        viewModelScope.launch {
            val error = withContext(commands) {
                try {
                    if (task.status == "completed") {
                        manager.createVerifiedCopy(task.taskId, task.digest, url)
                        _state.update { it.copy(noticeText = "已加入新任务，将按原 SHA-256 校验。可在「全部」中查看。", errorText = "") }
                    } else {
                        manager.resumeWithOriginalLink(task.taskId, url)
                    }
                    null
                } catch (e: java.io.IOException) {
                    e.message ?: "未能恢复，请核对原链接。"
                } finally {
                    refreshTasks()
                }
            }
            onResult(error)
        }
    }
    fun cancelSelected(confirmed: Map<String, String>) = command {
        if (confirmed.isEmpty() || confirmed != _state.value.cancelTargets() || !manager.cancelIfUnchanged(confirmed)) {
            _state.update { it.copy(errorText = "任务状态或选择已变化，请重新确认取消范围。") }
        }
    }
    fun pause(id: String) = command { manager.pause(listOf(id)) }
    fun resume(id: String) = command { manager.resume(listOf(id)) }
    internal fun confirmFileAction(confirmation: FileConfirmation) = command {
        val task = confirmation.task
        val applied = confirmation.stillApplies(_state.value) && when (confirmation.action) {
            FileAction.CANCEL -> manager.cancelOneIfUnchanged(task.taskId, task.status, task.filename)
            FileAction.REMOVE -> manager.removeRecordIfUnchanged(task.taskId, task.status, task.filename)
        }
        if (!applied) _state.update { it.copy(errorText = "任务已变化，请重新核对后再操作。") }
    }
    fun setPriority(id: String, p: Int) = command { manager.setPriority(id, p) }

    fun toggleChecked(id: String) {
        _state.update { s ->
            if (id !in s.selectableIds()) return@update s
            val next = if (id in s.selectedIds) s.selectedIds - id else s.selectedIds + id
            s.copy(selectedIds = next)
        }
    }


    fun setWifiOnly(v: Boolean) = command { manager.setWifiOnly(v) }
    fun setMaxConcurrent(v: Int) = command { manager.setMaxConcurrent(v) }
    fun setGlobalLimitKib(kib: Int) = command { manager.setGlobalRateBps(kib.toLong() * 1024L) }

    private var opening: kotlinx.coroutines.Job? = null

    fun stopOpening() {
        opening?.cancel()
    }

    fun openProduct(id: String) {
        val target = _state.value.tasks.firstOrNull { it.taskId == id && it.canOpen } ?: return
        if (!_state.value.ready || _state.value.openingId != null) return
        _state.update { it.copy(openingId = id, productIssueId = null, productIssue = "") }
        opening = viewModelScope.launch {
            try {
                val product = withContext(commands) {
                    val resolver = appContext.contentResolver
                    inspectProduct(
                        target.size,
                        resolve = { manager.productForOpen(id) },
                        sizeOf = { resolver.openFileDescriptor(it.toUri(), "r")?.use { fd -> fd.statSize } },
                        typeOf = { location ->
                            productMime(target.filename, resolver.getType(location.toUri())) { ext ->
                                android.webkit.MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext)
                            }
                        },
                    )
                }
                if (!_state.value.canFinishOpen(target)) return@launch
                if (product.issue.isNotEmpty()) {
                    _state.update { it.copy(productIssueId = id, productIssue = product.issue) }
                    return@launch
                }
                val intent = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(product.location.toUri(), product.mime)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                appContext.startActivity(intent)
            } catch (_: ActivityNotFoundException) {
                _state.update { it.copy(productIssueId = id, productIssue = "未找到可打开该文件的应用，请从系统下载选择应用。") }
            } catch (_: IllegalArgumentException) {
                _state.update { it.copy(productIssueId = id, productIssue = "文件位置已失效，请在系统下载中核对。") }
            } catch (_: SecurityException) {
                _state.update { it.copy(productIssueId = id, productIssue = "无法授予读取权限，请从系统下载打开。") }
            } finally {
                _state.update { it.copy(openingId = null) }
            }
        }
    }

    fun showDownloads() {
        try {
            appContext.startActivity(Intent(android.app.DownloadManager.ACTION_VIEW_DOWNLOADS)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (_: ActivityNotFoundException) {
            downloadsUnavailable()
        } catch (_: SecurityException) {
            downloadsUnavailable()
        }
    }

    private fun downloadsUnavailable() {
        _state.update { it.copy(errorText = "无法启动系统下载，请用文件管理器查看 Download/LumaFiles。") }
    }

    override fun onCleared() {
        // viewModelScope is cancelled at this point. Queue cleanup behind any in-flight command.
        commands.asExecutor().execute { if (::manager.isInitialized) manager.shutdown() }
        super.onCleared()
    }
}
