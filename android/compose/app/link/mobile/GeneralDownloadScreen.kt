package app.link.mobile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.AlertDialog
import androidx.compose.runtime.remember
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.foundation.layout.size
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalFocusManager
import androidx.activity.compose.BackHandler
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.ui.components.LumaEmptyState
import app.link.mobile.ui.components.LumaHairline
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.components.LumaSectionHeader
import app.link.mobile.ui.components.LumaSegmentedControl
import app.link.mobile.ui.components.LumaStatusPill
import app.link.mobile.ui.components.LumaTextField
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme
import java.util.Locale

private fun fmtSize(n: Long): String = when {
    n < 0 -> "待定"
    n < 1024 -> "$n B"
    n < 1024 * 1024 -> String.format(Locale.ROOT, "%.1f KB", n / 1024.0)
    n < 1024L * 1024 * 1024 -> String.format(Locale.ROOT, "%.1f MB", n / (1024.0 * 1024))
    else -> String.format(Locale.ROOT, "%.2f GB", n / (1024.0 * 1024 * 1024))
}

@Composable
private fun RecoveryLinkDialog(task: GeneralTaskRow, controller: GeneralDownloadController, onClose: () -> Unit) {
    val copy = task.canCopyVerified
    // Never put a temporary URL in saved instance state or the new-task draft.
    var input by remember(task.taskId) { mutableStateOf("") }
    var error by remember(task.taskId) { mutableStateOf<String?>(null) }
    var busy by remember(task.taskId) { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = { if (!busy) onClose() },
        title = { Text(if (copy) "重新下载副本" else "补交原链接") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
                Text(task.filename, maxLines = 2, overflow = TextOverflow.Ellipsis)
                Text(if (copy) "粘贴同一文件的 HTTPS 链接。新任务将按原 SHA-256 校验，内容不符不会保存。原记录和文件保留。"
                    else "请粘贴原始完整链接。匹配后将核对断点并继续，不会新建任务。")
                LumaTextField(
                    value = input,
                    onValueChange = { input = it; error = null },
                    enabled = !busy,
                    isError = error != null,
                    placeholder = { Text(if (copy) "同一文件的 HTTPS 链接" else "原 HTTPS 文件链接") },
                )
                error?.let { Text(it, color = LumaTheme.palette.danger) }
            }
        },
        confirmButton = {
            TextButton(enabled = !busy && input.isNotBlank(), onClick = {
                busy = true
                controller.submitRecovery(task, input) { reason ->
                    busy = false
                    if (reason == null) onClose() else error = reason
                }
            }) { Text(if (busy) "核对中…" else if (copy) "新建下载" else "核对并继续") }
        },
        dismissButton = { TextButton(enabled = !busy, onClick = onClose) { Text("取消") } },
    )
}

@Composable
internal fun GeneralDownloadScreen(controller: GeneralDownloadController, modifier: Modifier = Modifier) {
    val st by controller.state.collectAsStateWithLifecycle()
    var showChecksum by rememberSaveable { mutableStateOf(false) }
    val p = LumaTheme.palette
    LaunchedEffect(st.ready) { if (st.ready) controller.onPageVisible() }
    val lifecycleOwner = androidx.lifecycle.compose.LocalLifecycleOwner.current
    androidx.compose.runtime.DisposableEffect(lifecycleOwner, controller) {
        val observer = androidx.lifecycle.LifecycleEventObserver { _, event ->
            if (event == androidx.lifecycle.Lifecycle.Event.ON_RESUME) controller.onPageVisible()
            if (event == androidx.lifecycle.Lifecycle.Event.ON_PAUSE) controller.stopOpening()
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose {
            controller.stopOpening()
            lifecycleOwner.lifecycle.removeObserver(observer)
        }
    }
    if (!st.ready) {
        Text("正在核对文件任务与保存记录…", modifier = modifier.padding(LumaSpace.Lg), color = p.textSecondary)
        return
    }
    val tabNames = listOf("文件任务", "批量导入", "设置")
    var searchOpen by rememberSaveable { mutableStateOf(false) }
    var sortOpen by remember { mutableStateOf(false) }
    val matches = remember(st.tasks, st.fileQuery) { st.searchRows() }
    val visible = remember(matches, st.taskFilter, st.taskSort) { st.visibleRows(matches) }
    val searching = searchOpen || st.fileQuery.isNotEmpty()
    val focus = LocalFocusManager.current
    val searchFocus = remember { FocusRequester() }
    var focusOnOpen by remember { mutableStateOf(false) }
    fun exitSearch() {
        focus.clearFocus()
        controller.setFileQuery("")
        searchOpen = false
    }
    BackHandler(enabled = st.pageTab == 0 && searching) { exitSearch() }
    var pendingAction by remember { mutableStateOf<FileConfirmation?>(null) }
    pendingAction?.let { confirmation ->
        val current = confirmation.stillApplies(st)
        AlertDialog(
            onDismissRequest = { pendingAction = null },
            title = { Text(confirmation.label + "？") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
                    Text(confirmation.task.filename, maxLines = 3, overflow = TextOverflow.Ellipsis)
                    Text(if (current) confirmation.explanation else "任务已变化，请返回列表重新核对。")
                }
            },
            confirmButton = {
                TextButton(enabled = current, onClick = {
                    pendingAction = null
                    controller.confirmFileAction(confirmation)
                }) { Text(confirmation.label) }
            },
            dismissButton = { TextButton(onClick = { pendingAction = null }) { Text("返回") } },
        )
    }
    var cancelBatch by remember { mutableStateOf<Map<String, String>?>(null) }
    cancelBatch?.let { targets ->
        AlertDialog(
            onDismissRequest = { cancelBatch = null },
            title = { Text("取消 ${targets.size} 个文件任务？") },
            text = { Text("这些任务的未完成下载将被清理，继续时可能需要重新下载。已保存的成品不受影响。") },
            confirmButton = {
                TextButton(onClick = {
                    cancelBatch = null
                    controller.cancelSelected(targets)
                }) { Text("确认取消", color = p.danger) }
            },
            dismissButton = { TextButton(onClick = { cancelBatch = null }) { Text("保留任务") } },
        )
    }
    var recoveryId by remember { mutableStateOf<String?>(null) }
    val recovery = st.tasks.firstOrNull { it.taskId == recoveryId && (it.needsOriginalLink || it.canCopyVerified) }
    if (recovery != null) {
        RecoveryLinkDialog(recovery, controller, onClose = { recoveryId = null })
    } else if (recoveryId != null) {
        LaunchedEffect(recoveryId) { recoveryId = null }
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(horizontal = LumaSpace.Lg),
    ) {
        Spacer(Modifier.height(LumaSpace.Sm))
        LumaSegmentedControl(
            items = tabNames,
            selectedIndex = st.pageTab,
            onSelect = controller::setPageTab,
        )
        Spacer(Modifier.height(LumaSpace.Md))

        if (!st.enabled) {
            LumaInsetGroup(cornerRadius = 14.dp, containerColor = p.surface, modifier = Modifier.padding(bottom = LumaSpace.Sm)) {
                Text(
                    "通用下载已暂停派发新任务；历史记录与已下载文件保留。",
                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                    style = MaterialTheme.typography.bodySmall,
                    color = p.warning,
                )
            }
        }
        if (st.errorText.isNotEmpty() || st.noticeText.isNotEmpty()) {
            val isErr = st.errorText.isNotEmpty()
            LumaInsetGroup(cornerRadius = 14.dp, containerColor = p.surface, modifier = Modifier.padding(bottom = LumaSpace.Sm)) {
                Text(
                    if (isErr) st.errorText else st.noticeText,
                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                    style = MaterialTheme.typography.bodySmall,
                    color = if (isErr) p.danger else p.textSecondary,
                )
            }
        }

        when (st.pageTab) {
            0 -> Column(modifier = Modifier.fillMaxSize()) {
                if (searching) {
                    LaunchedEffect(focusOnOpen) {
                        if (focusOnOpen) {
                            searchFocus.requestFocus()
                            focusOnOpen = false
                        }
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        LumaTextField(
                            value = st.fileQuery,
                            onValueChange = controller::setFileQuery,
                            modifier = Modifier.weight(1f).focusRequester(searchFocus),
                            leadingIcon = { Icon(Icons.Rounded.Search, null) },
                            placeholder = { Text("搜索文件名或扩展名", color = p.textMuted) },
                        )
                        TextButton(onClick = { exitSearch() }) { Text("退出搜索") }
                    }
                } else Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    LumaTextField(
                        value = st.singleInput,
                        onValueChange = controller::setSingleInput,
                        modifier = Modifier.weight(1f),
                        placeholder = { Text("粘贴 HTTPS 文件直链", color = p.textMuted) },
                        singleLine = true,
                    )
                    Button(
                        enabled = st.enabled && !st.submitting && st.singleInput.isNotBlank(),
                        shape = CircleShape,
                        onClick = { focus.clearFocus(); controller.submit(batch = false) },
                        modifier = Modifier.defaultMinSize(minHeight = 50.dp),
                    ) {
                        if (st.submitting) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                        else Text("下载")
                    }
                }
                if (st.tasks.isNotEmpty()) {
                    Row(
                        modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                    ) {
                        if (!searching) TextButton(onClick = {
                            focusOnOpen = true
                            searchOpen = true
                        }) { Text("搜索") }
                        Box {
                            TextButton(onClick = { sortOpen = true }) { Text("${st.taskSort.label} ▾") }
                            DropdownMenu(expanded = sortOpen, onDismissRequest = { sortOpen = false }) {
                                GeneralTaskSort.entries.forEach { sort ->
                                    DropdownMenuItem(
                                        text = { Text(sort.label) },
                                        onClick = {
                                            controller.setTaskSort(sort)
                                            sortOpen = false
                                        },
                                    )
                                }
                            }
                        }
                        GeneralTaskFilter.entries.forEach { filter ->
                            val count = matches.count(filter::accepts)
                            FilterChip(
                                selected = st.taskFilter == filter,
                                onClick = { controller.setTaskFilter(filter) },
                                label = { Text("${filter.label} $count") },
                            )
                        }
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 2.dp),
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    val selectable = visible.count { it.selectable }
                    if (selectable > 0) {
                        TextButton(onClick = controller::toggleAllVisible) {
                            Text(if (st.selectedIds.size == selectable) "取消全选 ($selectable)" else "全选 ${st.selectedIds.size}/$selectable")
                        }
                    }
                    if (st.selectedIds.isNotEmpty()) {
                        val pause = st.pauseTargets().size
                        val resume = st.resumeTargets().size
                        val cancel = st.cancelTargets()
                        TextButton(enabled = pause > 0, onClick = controller::pauseSelected) { Text("暂停 $pause") }
                        TextButton(enabled = st.enabled && resume > 0, onClick = controller::resumeSelected) { Text("继续 $resume") }
                        TextButton(enabled = cancel.isNotEmpty(), onClick = { cancelBatch = cancel }) { Text("取消任务 ${cancel.size}") }
                    }
                    if (!searching) TextButton(onClick = { showChecksum = !showChecksum }) {
                        Text(if (showChecksum) "收起校验" else if (st.checksum.isEmpty()) "添加 SHA-256 校验" else "已填校验值")
                    }
                    if (!st.enabled) {
                        LumaStatusPill(
                            label = "下载已暂停 · 点此恢复",
                            tint = p.warning,
                            modifier = Modifier.clip(CircleShape).clickable { controller.setEnabled(true) },
                        )
                    }
                }
                if (!searching && showChecksum) {
                    LumaTextField(
                        value = st.checksum,
                        onValueChange = controller::setChecksum,
                        label = { Text("单文件 SHA-256（可选，64 位）") },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true,
                    )
                }
                if (visible.isEmpty()) {
                    val firstUse = st.tasks.isEmpty()
                    val noMatch = !firstUse && matches.isEmpty()
                    Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                        LumaEmptyState(
                            modifier = Modifier.verticalScroll(rememberScrollState()),
                            icon = if (firstUse) Icons.Rounded.Download else Icons.Rounded.Search,
                            title = when {
                                firstUse -> "还没有文件任务"
                                noMatch -> "没有匹配的文件"
                                else -> "没有「${st.taskFilter.label}」任务"
                            },
                            message = when {
                                firstUse -> "在上方粘贴 HTTPS 文件直链，或一次导入多个链接。"
                                noMatch -> "试试更短的文件名或扩展名。"
                                else -> "其他分类中有 ${matches.size} 个文件任务。"
                            },
                            actionLabel = when {
                                firstUse -> "批量导入"
                                noMatch -> "清空搜索"
                                else -> "查看全部分类"
                            },
                            onAction = {
                                when {
                                    firstUse -> controller.setPageTab(1)
                                    noMatch -> { controller.setFileQuery(""); searchFocus.requestFocus() }
                                    else -> controller.setTaskFilter(GeneralTaskFilter.ALL)
                                }
                            },
                        )
                    }
                } else {
                    LazyColumn(
                        modifier = Modifier.weight(1f),
                        contentPadding = PaddingValues(bottom = 24.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        items(visible, key = { it.taskId }) { task ->
                            val statusTint = when (task.status) {
                                "running" -> p.accent
                                "done", "completed" -> p.success
                                "failed", "error" -> p.danger
                                "paused" -> p.warning
                                else -> p.textSecondary
                            }
                            LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                                Column(
                                    modifier = Modifier.padding(14.dp),
                                    verticalArrangement = Arrangement.spacedBy(6.dp),
                                ) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                                    ) {
                                        if (task.selectable) Checkbox(
                                            checked = task.taskId in st.selectedIds,
                                            onCheckedChange = { controller.toggleChecked(task.taskId) },
                                        )
                                        Text(
                                            task.filename,
                                            modifier = Modifier.weight(1f),
                                            maxLines = 2,
                                            overflow = TextOverflow.Ellipsis,
                                            style = MaterialTheme.typography.titleMedium,
                                            color = p.textPrimary,
                                        )
                                        LumaStatusPill(label = task.statusText, tint = statusTint)
                                    }
                                    if (task.size > 0) {
                                        LinearProgressIndicator(
                                            progress = { (task.done.toFloat() / task.size.toFloat()).coerceIn(0f, 1f) },
                                            color = statusTint,
                                            trackColor = p.separator,
                                            strokeCap = StrokeCap.Round,
                                            drawStopIndicator = {},
                                            gapSize = 0.dp,
                                            modifier = Modifier.fillMaxWidth().height(3.dp),
                                        )
                                    }
                                    Row(
                                        modifier = Modifier.fillMaxWidth(),
                                        horizontalArrangement = Arrangement.SpaceBetween,
                                    ) {
                                        Text(
                                            "${fmtSize(task.done)} / ${fmtSize(task.size)}",
                                            style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                            color = p.textSecondary,
                                        )
                                        if (task.status == "running") {
                                            Text(
                                                fmtSize(task.speedBps) + "/s",
                                                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                                color = p.accent,
                                            )
                                        }
                                    }
                                    if (task.digest.isNotEmpty()) {
                                        SelectionContainer {
                                            Text("SHA-256  ${task.digest}", style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                                        }
                                    }
                                    if (task.taskId == st.productIssueId) {
                                        Text(st.productIssue, style = MaterialTheme.typography.bodySmall, color = p.warning)
                                    }
                                    if (task.status == "completed" && task.message.isNotEmpty()) {
                                        SelectionContainer {
                                            Text(task.message, style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                                        }
                                    } else if (task.message.isNotEmpty()) {
                                        var expanded by remember(task.message) { mutableStateOf(false) }
                                        var clipped by remember(task.message) { mutableStateOf(false) }
                                        Text(
                                            task.message,
                                            style = MaterialTheme.typography.bodySmall,
                                            color = if (task.status == "failed") p.danger else p.textSecondary,
                                            maxLines = if (expanded) Int.MAX_VALUE else 2,
                                            overflow = TextOverflow.Ellipsis,
                                            onTextLayout = { if (!expanded) clipped = it.hasVisualOverflow },
                                        )
                                        if (clipped) TextButton(onClick = { expanded = !expanded }) {
                                            Text(if (expanded) "收起说明" else "展开说明")
                                        }
                                    }
                                    Row(
                                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        if (task.status == "queued" || task.status == "waiting") {
                                            val preferred = task.priority > 1
                                            TextButton(onClick = { controller.setPriority(task.taskId, if (preferred) 1 else 2) }) {
                                                Text(if (preferred) "取消优先" else "优先下载", color = if (preferred) p.accent else p.textPrimary)
                                            }
                                        }
                                        if (task.canPause) TextButton(onClick = { controller.pause(task.taskId) }) { Text("暂停", color = p.textPrimary) }
                                        if (task.needsOriginalLink) {
                                            TextButton(enabled = st.enabled, onClick = { recoveryId = task.taskId }) {
                                                Text("补原链接", color = p.accent)
                                            }
                                        }
                                        if (task.canResume) TextButton(enabled = st.enabled, onClick = { controller.resume(task.taskId) }) { Text("继续", color = p.accent) }
                                        if (task.canCancel) TextButton(onClick = { pendingAction = FileConfirmation(task, FileAction.CANCEL) }) { Text("取消", color = p.textSecondary) }
                                        if (task.canOpen) TextButton(
                                            enabled = st.openingId == null,
                                            onClick = { controller.openProduct(task.taskId) },
                                        ) { Text(if (st.openingId == task.taskId) "检查中…" else "打开") }
                                        if (task.status == "completed") {
                                            TextButton(onClick = controller::showDownloads) { Text("系统下载") }
                                            if (task.canCopyVerified) {
                                                TextButton(enabled = st.enabled, onClick = { recoveryId = task.taskId }) {
                                                    Text("重新下载")
                                                }
                                            }
                                        }
                                        TextButton(
                                            enabled = task.canRemoveRecord && st.openingId != task.taskId,
                                            onClick = { pendingAction = FileConfirmation(task, FileAction.REMOVE) },
                                        ) { Text(if (task.status == "completed") "移除记录" else "移除", color = p.textMuted) }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            1 -> Column(
                modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(LumaSpace.Md),
            ) {
                val lineCount = remember(st.batchInput) { st.batchInput.lineSequence().count { it.isNotBlank() } }
                LumaTextField(
                    value = st.batchInput,
                    onValueChange = { controller.setBatchInput(it) },
                    singleLine = false,
                    label = { Text("HTTPS 文件直链 · 每行一个") },
                    modifier = Modifier.fillMaxWidth().height(200.dp),
                    placeholder = { Text("https://example.com/file.zip\nhttps://example.com/photo.jpg", color = p.textMuted) },
                )
                Text(
                    if (lineCount == 0) "仅支持 HTTPS。相同链接自动去重，参数不同的链接会保留。"
                    else "已输入 $lineCount 行 · 空行不计入，提交时自动去重",
                    style = MaterialTheme.typography.bodyMedium,
                    color = p.textSecondary,
                )
                Button(
                    enabled = st.enabled && !st.submitting && st.batchInput.isNotBlank(),
                    shape = CircleShape,
                    onClick = { focus.clearFocus(); controller.submit(batch = true) },
                    modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = 48.dp),
                ) { Text(if (st.submitting) "正在提交…" else "解析并批量下载") }
            }
            else -> Column(
                modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(LumaSpace.Md),
            ) {
                LumaSectionHeader("传输策略")
                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                    Column(modifier = Modifier.padding(LumaSpace.Lg), verticalArrangement = Arrangement.spacedBy(LumaSpace.Md)) {
                        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text("仅 Wi-Fi 下载", style = MaterialTheme.typography.bodyLarge, color = p.textPrimary)
                                Text("开启后仅通过 Wi-Fi 连接。断网等待最多 15 分钟，超时自动暂停。", style = MaterialTheme.typography.bodySmall, color = p.textMuted)
                            }
                            Spacer(Modifier.width(LumaSpace.Sm))
                            Switch(checked = st.wifiOnly, onCheckedChange = { controller.setWifiOnly(it) })
                        }
                        LumaHairline()
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text("加密保存新任务链接", color = p.textPrimary)
                                Text("包含局域网转入的文件。关闭会清除已保存链接，应用重启后需重新提交原链接。", style = MaterialTheme.typography.bodySmall, color = p.textMuted)
                            }
                            Switch(checked = st.rememberLinks, onCheckedChange = { controller.setRememberLinks(it) })
                        }
                        LumaHairline()
                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(
                                "同时下载任务数（另可保存 1 项）：${st.maxConcurrent}",
                                style = MaterialTheme.typography.bodyMedium.copy(fontFeatureSettings = "tnum"),
                                color = p.textPrimary,
                            )
                            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                for (n in listOf(1, 2, 3, 4, 6)) {
                                    FilterChip(
                                        selected = st.maxConcurrent == n,
                                        onClick = { controller.setMaxConcurrent(n) },
                                        label = { Text("$n") },
                                    )
                                }
                            }
                        }
                        LumaHairline()
                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(
                                "每个任务限速（0 为不限）：${st.globalLimitKib} KB/s",
                                style = MaterialTheme.typography.bodyMedium.copy(fontFeatureSettings = "tnum"),
                                color = p.textPrimary,
                            )
                            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                for (k in listOf(0, 32, 128, 512, 2048, 10240)) {
                                    FilterChip(
                                        selected = st.globalLimitKib == k,
                                        onClick = { controller.setGlobalLimitKib(k) },
                                        label = { Text(when (k) { 0 -> "不限"; 32, 128, 512 -> "${k}K"; else -> "${k / 1024}M" }) },
                                    )
                                }
                            }
                        }
                    }
                }
                Text(
                    "Android 端默认禁止明文 HTTP 传输，不引入外部引擎。文件通过 MediaStore 发布到 Download/LumaFiles/ 并自动避让同名文件。",
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textMuted,
                    modifier = Modifier.padding(horizontal = 4.dp),
                )
            }
        }
    }
}
