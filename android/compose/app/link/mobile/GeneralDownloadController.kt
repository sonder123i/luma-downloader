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
    val canPause: Boolean,
    val canResume: Boolean,
    val canCancel: Boolean,
    val canOpen: Boolean,
    val digest: String,
    val priority: Int,
)

data class GeneralDownloadUiState(
    val ready: Boolean = false,
    val enabled: Boolean = false,
    val wifiOnly: Boolean = false,
    val rememberLinks: Boolean = false,
    val maxConcurrent: Int = 3,
    val globalLimitKib: Int = 0,
    val pageTab: Int = 0,   // 0 tasks, 1 batch, 2 settings
    val tasks: List<GeneralTaskRow> = emptyList(),
    val selectedIds: Set<String> = emptySet(),
    val singleInput: String = "",
    val checksum: String = "",
    val submitting: Boolean = false,
    val batchInput: String = "",
    val noticeText: String = "",
    val errorText: String = "",
)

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
            GeneralTaskRow(
                taskId = t.id, filename = t.filename,
                category = GeneralFilePlan.category(t.filename, ""),
                status = status, statusText = t.displayStatus(status),
                done = t.displayDone(),
                size = if (status == "completed" && t.size <= 0) t.done else t.displaySize(),
                speedBps = if (status == "running") t.speedBps else 0,
                message = t.message,
                canPause = status == "running" || status == "queued" || status == "waiting",
                canResume = status == "paused" || status == "failed" || status == "cancelled",
                canCancel = status !in setOf("completed", "cancelled", "saving"),
                digest = if (status == "completed") t.actualSha256 else "",
                canOpen = status == "completed" && t.productUri.isNotEmpty(),
                priority = t.priority,
            )
        }
        val ids = rows.mapTo(mutableSetOf()) { it.taskId }
        _state.update {
            it.copy(
                ready = true, enabled = manager.enabled(), wifiOnly = manager.wifiOnly(), rememberLinks = manager.rememberLinks(),
                maxConcurrent = manager.maxConcurrent(), globalLimitKib = (manager.globalRateBps() / 1024).toInt(),
                tasks = rows, errorText = warning.ifEmpty { it.errorText },
                selectedIds = it.selectedIds.intersect(ids),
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
                val added = result?.added ?: 1
                val skipped = result?.skipped ?: 0
                val remaining = result?.remaining.orEmpty()
                _state.update { current ->
                    val complete = added > 0 && remaining.isBlank()
                    current.copy(
                        singleInput = if (!batch && complete && current.singleInput == text) "" else current.singleInput,
                        checksum = if (!batch && complete && current.singleInput == text && current.checksum == state.checksum) "" else current.checksum,
                        batchInput = if (batch && current.batchInput == text && added > 0) remaining else current.batchInput,
                        pageTab = if (batch && complete && current.pageTab == 1 && current.batchInput == text) 0 else current.pageTab,
                        noticeText = if (complete) "已加入 $added 项，跳过重复 $skipped 项" else "",
                        errorText = if (complete) "" else "已添加 $added 项，跳过重复 $skipped 项。未提交的内容已保留，请检查链接和存储空间。",
                    )
                }
                refreshTasks()
            } catch (e: java.io.IOException) {
                _state.update { it.copy(errorText = e.message ?: "创建任务失败，草稿已保留。") }
            } finally {
                _state.update { it.copy(submitting = false) }
            }
        }
    }

    fun pauseSelected() = targetIds().let { ids -> command { manager.pause(ids) } }
    fun resumeSelected() = targetIds().let { ids -> command { manager.resume(ids) } }
    fun cancelSelected() = targetIds().let { ids -> command { manager.cancel(ids) } }
    fun pause(id: String) = command { manager.pause(listOf(id)) }
    fun resume(id: String) = command { manager.resume(listOf(id)) }
    fun cancel(id: String) = command { manager.cancel(listOf(id)) }
    fun remove(id: String, deleteFile: Boolean) = command { manager.remove(id, deleteFile) }
    fun setPriority(id: String, p: Int) = command { manager.setPriority(id, p) }

    fun toggleChecked(id: String) {
        _state.update { s ->
            val next = if (id in s.selectedIds) s.selectedIds - id else s.selectedIds + id
            s.copy(selectedIds = next)
        }
    }

    private fun targetIds() = _state.value.selectedIds.toList()

    fun setWifiOnly(v: Boolean) = command { manager.setWifiOnly(v) }
    fun setMaxConcurrent(v: Int) = command { manager.setMaxConcurrent(v) }
    fun setGlobalLimitKib(kib: Int) = command { manager.setGlobalRateBps(kib.toLong() * 1024L) }

    fun openProduct(id: String) {
        if (!_state.value.ready) return
        viewModelScope.launch {
            try {
                val product = withContext(commands) {
                    manager.productForOpen(id)?.toUri()?.let { it to appContext.contentResolver.getType(it) }
                }
                if (product == null) {
                    _state.update { it.copy(errorText = "未能确认原成品，请在 Download/LumaFiles 中核对。") }
                    return@launch
                }
                val (uri, mime) = product
                val intent = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(uri, mime ?: "*/*")
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                appContext.startActivity(intent)
            } catch (_: ActivityNotFoundException) {
                _state.update { it.copy(errorText = "未找到可打开该文件的应用") }
            } catch (_: IllegalArgumentException) {
                _state.update { it.copy(errorText = "文件位置已失效，请在下载目录中核对。") }
            } catch (_: SecurityException) {
                _state.update { it.copy(errorText = "文件访问权限已变更，请在下载目录中核对。") }
            }
        }
    }

    override fun onCleared() {
        // viewModelScope is cancelled at this point. Queue cleanup behind any in-flight command.
        commands.asExecutor().execute { if (::manager.isInitialized) manager.shutdown() }
        super.onCleared()
    }
}
