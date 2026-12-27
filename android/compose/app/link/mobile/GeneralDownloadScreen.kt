package app.link.mobile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.text.selection.SelectionContainer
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
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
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
internal fun GeneralDownloadScreen(controller: GeneralDownloadController, modifier: Modifier = Modifier) {
    val st by controller.state.collectAsStateWithLifecycle()
    var showChecksum by rememberSaveable { mutableStateOf(false) }
    val p = LumaTheme.palette
    LaunchedEffect(st.ready) { if (st.ready) controller.onPageVisible() }
    val lifecycleOwner = androidx.compose.ui.platform.LocalLifecycleOwner.current
    androidx.compose.runtime.DisposableEffect(lifecycleOwner, controller) {
        val observer = androidx.lifecycle.LifecycleEventObserver { _, event ->
            if (event == androidx.lifecycle.Lifecycle.Event.ON_RESUME) controller.onPageVisible()
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }
    if (!st.ready) {
        Text("正在核对文件任务与保存记录…", modifier = modifier.padding(LumaSpace.Lg), color = p.textSecondary)
        return
    }
    val tabNames = listOf("文件任务", "批量导入", "设置")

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
                Row(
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
                        onClick = { controller.submit(batch = false) },
                        modifier = Modifier.defaultMinSize(minHeight = 50.dp),
                    ) { Text("下载") }
                }
                Row(
                    modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 2.dp),
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (st.tasks.isNotEmpty()) {
                        TextButton(enabled = st.tasks.any { it.taskId in st.selectedIds && it.canPause }, onClick = { controller.pauseSelected() }) { Text("批量暂停", color = p.textSecondary) }
                        TextButton(enabled = st.enabled && st.tasks.any { it.taskId in st.selectedIds && it.canResume }, onClick = { controller.resumeSelected() }) { Text("批量继续", color = p.textSecondary) }
                        TextButton(enabled = st.tasks.any { it.taskId in st.selectedIds && it.canCancel }, onClick = { controller.cancelSelected() }) { Text("批量取消", color = p.textMuted) }
                    }
                    TextButton(onClick = { showChecksum = !showChecksum }) {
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
                if (showChecksum) {
                    LumaTextField(
                        value = st.checksum,
                        onValueChange = controller::setChecksum,
                        label = { Text("单文件 SHA-256（可选，64 位）") },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true,
                    )
                }
                if (st.tasks.isEmpty()) {
                    Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                        LumaEmptyState(
                            icon = Icons.Rounded.Download,
                            title = "还没有通用文件下载",
                            message = "支持 HTTPS 直链、批量导入与断点续传。",
                        )
                    }
                } else {
                    LazyColumn(
                        modifier = Modifier.weight(1f),
                        contentPadding = PaddingValues(bottom = 24.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        items(st.tasks, key = { it.taskId }) { task ->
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
                                        Checkbox(
                                            checked = task.taskId in st.selectedIds,
                                            onCheckedChange = { controller.toggleChecked(task.taskId) },
                                        )
                                        Text(
                                            task.filename,
                                            modifier = Modifier.weight(1f),
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                            style = MaterialTheme.typography.titleMedium,
                                            color = p.textPrimary,
                                        )
                                        LumaStatusPill(label = task.statusText, tint = statusTint)
                                    }
                                    if (task.size > 0) {
                                        LinearProgressIndicator(
                                            progress = { (task.done.toFloat() / task.size.toFloat()).coerceIn(0f, 1f) },
                                            color = p.accent,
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
                                    if (task.message.isNotEmpty()) {
                                        Text(
                                            task.message,
                                            style = MaterialTheme.typography.bodySmall,
                                            color = p.textMuted,
                                            maxLines = 2,
                                            overflow = TextOverflow.Ellipsis,
                                        )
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
                                        if (task.canResume) TextButton(enabled = st.enabled, onClick = { controller.resume(task.taskId) }) { Text("继续", color = p.accent) }
                                        if (task.canCancel) TextButton(onClick = { controller.cancel(task.taskId) }) { Text("取消", color = p.textSecondary) }
                                        if (task.canOpen) TextButton(onClick = { controller.openProduct(task.taskId) }) { Text("打开", color = p.textPrimary) }
                                        TextButton(enabled = task.status !in setOf("running", "saving"), onClick = { controller.remove(task.taskId, false) }) { Text("移除", color = p.textMuted) }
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
                Text(
                    "每行一个 HTTPS 文件链接。自动去重（保留参数差异），不支持明文 HTTP。",
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textSecondary,
                )
                LumaTextField(
                    value = st.batchInput,
                    onValueChange = { controller.setBatchInput(it) },
                    modifier = Modifier.fillMaxWidth().height(200.dp),
                    placeholder = { Text("https://example.com/file.zip", color = p.textMuted) },
                )
                Button(
                    enabled = st.enabled && !st.submitting && st.batchInput.isNotBlank(),
                    shape = CircleShape,
                    onClick = { controller.submit(batch = true) },
                    modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = 48.dp),
                ) { Text("解析并批量下载") }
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
