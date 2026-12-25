package app.link.mobile

import android.content.ActivityNotFoundException
import android.content.Context
import androidx.core.content.edit
import androidx.core.net.toUri
import android.content.Intent
import android.net.Uri
import androidx.core.net.toUri
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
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
    val priority: Int,
)

data class GeneralDownloadUiState(
    val enabled: Boolean = true,
    val wifiOnly: Boolean = false,
    val maxConcurrent: Int = 3,
    val globalLimitKib: Int = 0,
    val pageTab: Int = 0,   // 0 tasks, 1 batch, 2 settings
    val tasks: List<GeneralTaskRow> = emptyList(),
    val selectedIds: Set<String> = emptySet(),
    val batchInput: String = "",
    val noticeText: String = "",
    val errorText: String = "",
)

class GeneralDownloadController(context: Context) : ViewModel() {
    private val appContext = context.applicationContext
    private val prefs = appContext.getSharedPreferences(GeneralDownloadManager.PREFS, Context.MODE_PRIVATE)
    val manager = GeneralDownloadManager(appContext)

    private val _state = MutableStateFlow(GeneralDownloadUiState(
        enabled = prefs.getBoolean("enabled", true),
        wifiOnly = manager.wifiOnly(),
        maxConcurrent = manager.maxConcurrent(),
        globalLimitKib = (manager.globalRateBps() / 1024).toInt(),
    ))
    val state: StateFlow<GeneralDownloadUiState> = _state.asStateFlow()
    private var pollJob: Job? = null

    init {
        pollJob = viewModelScope.launch {
            while (true) {
                refreshTasks()
                delay(500)
            }
        }
    }

    fun refreshTasks() {
        val rows = manager.snapshot().map { t ->
            GeneralTaskRow(
                taskId = t.id, filename = t.filename,
                category = GeneralFilePlan.category(t.filename, ""),
                status = t.status, statusText = t.displayStatus(),
                done = t.done, size = t.size, speedBps = t.speedBps,
                message = t.message,
                canPause = t.status == "running" || t.status == "queued",
                canResume = t.status == "paused" || t.status == "failed" || t.status == "cancelled",
                canCancel = t.status != "completed" && t.status != "cancelled",
                canOpen = t.status == "completed" && t.productUri.isNotEmpty(),
                priority = t.priority,
            )
        }
        _state.update { it.copy(tasks = rows) }
    }

    fun setEnabled(v: Boolean) {
        prefs.edit { putBoolean("enabled", v) }
        if (!v) manager.pause(manager.snapshot().filter { it.status == "running" || it.status == "queued" }.map { it.id })
        _state.update { it.copy(enabled = v) }
        refreshTasks()
    }

    fun setPageTab(tab: Int) { _state.update { it.copy(pageTab = tab) } }

    fun setBatchInput(text: String) { _state.update { it.copy(batchInput = text, errorText = "") } }

    fun addSingle(url: String, filename: String = "") {
        if (!_state.value.enabled) { _state.update { it.copy(errorText = "通用文件下载已关闭，请先开启。") }; return }
        viewModelScope.launch {
            val err = withContext(Dispatchers.IO) {
                try { manager.create(url, filename, 1, ""); null } catch (e: Exception) { e.message ?: "创建任务失败" }
            }
            if (err != null) _state.update { it.copy(errorText = err) }
            else _state.update { it.copy(errorText = "", noticeText = "已加入下载队列") }
            refreshTasks()
        }
    }

    fun submitBatch() {
        if (!_state.value.enabled) return
        val text = _state.value.batchInput
        val rows = GeneralFilePlan.parseBatch(text, null)
        val valid = rows.count { it[0] == "valid" }
        viewModelScope.launch {
            val added = withContext(Dispatchers.IO) { manager.importBatch(text) }
            _state.update { it.copy(
                batchInput = "",
                noticeText = "已添加 $added 个任务（预览有效 $valid，其余已过滤）",
                errorText = if (added == 0) "没有可添加的 https 链接（Android 端禁止明文 http）" else "",
            ) }
            refreshTasks()
        }
    }

    fun pauseSelected() { manager.pause(targetIds()); refreshTasks() }
    fun resumeSelected() { manager.resume(targetIds()); refreshTasks() }
    fun cancelSelected() { manager.cancel(targetIds()); refreshTasks() }
    fun pause(id: String) { manager.pause(listOf(id)); refreshTasks() }
    fun resume(id: String) { manager.resume(listOf(id)); refreshTasks() }
    fun cancel(id: String) { manager.cancel(listOf(id)); refreshTasks() }
    fun remove(id: String, deleteFile: Boolean) { manager.remove(id, deleteFile); refreshTasks() }
    fun setPriority(id: String, p: Int) { manager.setPriority(id, p); refreshTasks() }

    fun toggleChecked(id: String) {
        _state.update { s ->
            val next = if (id in s.selectedIds) s.selectedIds - id else s.selectedIds + id
            s.copy(selectedIds = next)
        }
    }

    private fun targetIds(): List<String> {
        val sel = _state.value.selectedIds
        return if (sel.isNotEmpty()) sel.toList() else manager.snapshot().filter { it.status != "completed" && it.status != "cancelled" }.map { it.id }
    }

    fun setWifiOnly(v: Boolean) { manager.setWifiOnly(v); _state.update { it.copy(wifiOnly = v) } }
    fun setMaxConcurrent(v: Int) { manager.setMaxConcurrent(v); _state.update { it.copy(maxConcurrent = manager.maxConcurrent()) } }
    fun setGlobalLimitKib(kib: Int) { manager.setGlobalRateBps(kib.toLong() * 1024L); _state.update { it.copy(globalLimitKib = kib) } }

    fun openProduct(id: String) {
        val t = manager.snapshot().firstOrNull { it.id == id } ?: return
        if (t.productUri.isEmpty()) return
        try {
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(t.productUri.toUri(), "*/*")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            appContext.startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            _state.update { it.copy(noticeText = "未找到可打开该文件的应用") }
        }
    }

    fun dispose() {
        pollJob?.cancel()
        manager.shutdown()
    }

    override fun onCleared() {
        pollJob?.cancel()
        manager.shutdown()
        super.onCleared()
    }
}
