package app.link.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import java.util.Locale

private fun fmtSize(n: Long): String = when {
    n < 0 -> "待定"
    n < 1024 -> "$n B"
    n < 1024 * 1024 -> String.format(Locale.ROOT, "%.1f KB", n / 1024.0)
    n < 1024L * 1024 * 1024 -> String.format(Locale.ROOT, "%.1f MB", n / (1024.0 * 1024))
    else -> String.format(Locale.ROOT, "%.2f GB", n / (1024.0 * 1024 * 1024))
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun GeneralDownloadScreen(controller: GeneralDownloadController, modifier: Modifier = Modifier) {
    val st by controller.state.collectAsState()
    var urlInput by remember { mutableStateOf("") }

    Column(modifier = modifier.fillMaxSize().padding(horizontal = 14.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            FilterChip(selected = st.pageTab == 0, onClick = { controller.setPageTab(0) }, label = { Text("文件任务") })
            FilterChip(selected = st.pageTab == 1, onClick = { controller.setPageTab(1) }, label = { Text("批量导入") })
            FilterChip(selected = st.pageTab == 2, onClick = { controller.setPageTab(2) }, label = { Text("设置") })
            Spacer(Modifier.weight(1f))
            TextButton(onClick = { controller.setEnabled(!st.enabled) }) {
                Text(if (st.enabled) "已开启" else "已关闭", style = MaterialTheme.typography.labelMedium)
            }
        }

        if (!st.enabled) {
            Surface(color = MaterialTheme.colorScheme.surfaceVariant, modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp)) {
                Text("通用下载已暂停派发新任务；历史记录与已下载文件保留。", modifier = Modifier.padding(10.dp), style = MaterialTheme.typography.bodySmall)
            }
        }
        if (st.errorText.isNotEmpty() || st.noticeText.isNotEmpty()) {
            Surface(
                color = if (st.errorText.isNotEmpty()) MaterialTheme.colorScheme.errorContainer else MaterialTheme.colorScheme.surfaceVariant,
                modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                shape = MaterialTheme.shapes.small,
            ) {
                Text(if (st.errorText.isNotEmpty()) st.errorText else st.noticeText, modifier = Modifier.padding(10.dp), style = MaterialTheme.typography.bodySmall)
            }
        }

        when (st.pageTab) {
            0 -> Column(modifier = Modifier.fillMaxSize()) {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(
                        value = urlInput, onValueChange = { urlInput = it },
                        modifier = Modifier.weight(1f),
                        label = { Text("粘贴 https 文件链接") }, singleLine = true,
                    )
                    Button(enabled = st.enabled, onClick = { controller.addSingle(urlInput.trim()); urlInput = "" }) { Text("下载") }
                }
                Row(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    TextButton(onClick = { controller.pauseSelected() }) { Text("批量暂停") }
                    TextButton(onClick = { controller.resumeSelected() }) { Text("批量继续") }
                    TextButton(onClick = { controller.cancelSelected() }) { Text("批量取消") }
                }
                if (st.tasks.isEmpty()) {
                    Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                        Text("还没有通用文件下载任务\n支持 HTTPS 直链、批量导入与断点续传", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                } else {
                    LazyColumn(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        items(st.tasks, key = { it.taskId }) { task ->
                            Card(modifier = Modifier.fillMaxWidth()) {
                                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        Checkbox(checked = task.taskId in st.selectedIds, onCheckedChange = { controller.toggleChecked(task.taskId) })
                                        Text(task.filename, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.Medium)
                                        Text(task.statusText, style = MaterialTheme.typography.labelSmall)
                                    }
                                    if (task.size > 0) {
                                        LinearProgressIndicator(
                                            progress = { (task.done.toFloat() / task.size.toFloat()).coerceIn(0f, 1f) },
                                            modifier = Modifier.fillMaxWidth(),
                                        )
                                    }
                                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                        Text("${fmtSize(task.done)} / ${fmtSize(task.size)}", style = MaterialTheme.typography.bodySmall)
                                        if (task.status == "running") Text(fmtSize(task.speedBps) + "/s", style = MaterialTheme.typography.bodySmall)
                                    }
                                    if (task.message.isNotEmpty()) Text(task.message, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                        if (task.canPause) TextButton(onClick = { controller.pause(task.taskId) }) { Text("暂停") }
                                        if (task.canResume) TextButton(onClick = { controller.resume(task.taskId) }) { Text("继续") }
                                        if (task.canCancel) TextButton(onClick = { controller.cancel(task.taskId) }) { Text("取消") }
                                        if (task.canOpen) TextButton(onClick = { controller.openProduct(task.taskId) }) { Text("打开") }
                                        TextButton(onClick = { controller.remove(task.taskId, false) }) { Text("移除") }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            1 -> Column(modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("每行一个 https 文件链接。自动去重（保留参数差异），不支持明文 HTTP。", style = MaterialTheme.typography.bodyMedium)
                OutlinedTextField(
                    value = st.batchInput, onValueChange = { controller.setBatchInput(it) },
                    modifier = Modifier.fillMaxWidth().height(180.dp),
                    label = { Text("批量链接") },
                )
                Button(enabled = st.enabled, onClick = { controller.submitBatch(); controller.setPageTab(0) }) { Text("解析并批量下载") }
            }
            else -> Column(modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                    Text("仅 Wi-Fi 下载", modifier = Modifier.weight(1f))
                    Switch(checked = st.wifiOnly, onCheckedChange = { controller.setWifiOnly(it) })
                }
                Text("同时下载任务数：${st.maxConcurrent}")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    for (n in listOf(1, 2, 3, 4, 6)) {
                        FilterChip(selected = st.maxConcurrent == n, onClick = { controller.setMaxConcurrent(n) }, label = { Text("$n") })
                    }
                }
                Text("全局限速（KB/s，0 表示不限速）：${st.globalLimitKib}")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    for (k in listOf(0, 512, 2048, 10240)) {
                        FilterChip(selected = st.globalLimitKib == k, onClick = { controller.setGlobalLimitKib(k) }, label = { Text(if (k == 0) "不限" else "${k/1024}M") })
                    }
                }
                Text("说明：Android 端默认禁止明文 HTTP 传输，不引入外部引擎。文件通过 MediaStore 发布到 Download/LumaFiles/ 并自动避让同名文件。", style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}
