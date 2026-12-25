package app.link.mobile

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.FilterChip
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.ui.components.LumaEmptyState
import app.link.mobile.ui.components.LumaHairline
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.components.LumaSectionHeader
import app.link.mobile.ui.components.LumaStatusPill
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
    val st by controller.state.collectAsState()
    var urlInput by remember { mutableStateOf("") }
    val p = LumaTheme.palette
    val tabNames = listOf("文件任务", "批量导入", "设置")

    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(horizontal = LumaSpace.Lg),
    ) {
        Spacer(Modifier.height(LumaSpace.Sm))
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = "通用文件",
                style = MaterialTheme.typography.headlineSmall,
                color = p.textPrimary,
            )
            LumaStatusPill(
                label = if (st.enabled) "已开启" else "已暂停",
                tint = if (st.enabled) p.success else p.warning,
                modifier = Modifier
                    .clip(CircleShape)
                    .clickable { controller.setEnabled(!st.enabled) },
            )
        }
        Spacer(Modifier.height(LumaSpace.Md))

        // Clean Apple-style segmented tab track
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = CircleShape,
            color = p.surface,
            border = BorderStroke(0.5.dp, p.separator),
        ) {
            Row(modifier = Modifier.padding(3.dp), horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                tabNames.forEachIndexed { idx, label ->
                    val sel = st.pageTab == idx
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .height(38.dp)
                            .clip(CircleShape)
                            .background(if (sel) p.activePill else Color.Transparent)
                            .clickable { controller.setPageTab(idx) },
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            text = label,
                            style = MaterialTheme.typography.labelLarge,
                            fontWeight = if (sel) FontWeight.SemiBold else FontWeight.Medium,
                            color = if (sel) p.textPrimary else p.textSecondary,
                        )
                    }
                }
            }
        }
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
                    OutlinedTextField(
                        value = urlInput,
                        onValueChange = { urlInput = it },
                        modifier = Modifier.weight(1f),
                        placeholder = { Text("粘贴 HTTPS 文件直链", color = p.textMuted) },
                        singleLine = true,
                        shape = RoundedCornerShape(14.dp),
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedBorderColor = p.accent,
                            unfocusedBorderColor = p.separator,
                            focusedContainerColor = p.surface,
                            unfocusedContainerColor = p.surface,
                            focusedTextColor = p.textPrimary,
                            unfocusedTextColor = p.textPrimary,
                        ),
                    )
                    Button(
                        enabled = st.enabled,
                        shape = CircleShape,
                        onClick = { controller.addSingle(urlInput.trim()); urlInput = "" },
                        modifier = Modifier.defaultMinSize(minHeight = 50.dp),
                    ) { Text("下载") }
                }
                Row(
                    modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp),
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    TextButton(onClick = { controller.pauseSelected() }) { Text("批量暂停", color = p.textSecondary) }
                    TextButton(onClick = { controller.resumeSelected() }) { Text("批量继续", color = p.textSecondary) }
                    TextButton(onClick = { controller.cancelSelected() }) { Text("批量取消", color = p.textMuted) }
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
                                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        if (task.canPause) TextButton(onClick = { controller.pause(task.taskId) }) { Text("暂停", color = p.textPrimary) }
                                        if (task.canResume) TextButton(onClick = { controller.resume(task.taskId) }) { Text("继续", color = p.accent) }
                                        if (task.canCancel) TextButton(onClick = { controller.cancel(task.taskId) }) { Text("取消", color = p.textSecondary) }
                                        if (task.canOpen) TextButton(onClick = { controller.openProduct(task.taskId) }) { Text("打开", color = p.textPrimary) }
                                        TextButton(onClick = { controller.remove(task.taskId, false) }) { Text("移除", color = p.textMuted) }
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
                OutlinedTextField(
                    value = st.batchInput,
                    onValueChange = { controller.setBatchInput(it) },
                    modifier = Modifier.fillMaxWidth().height(200.dp),
                    placeholder = { Text("https://example.com/file.zip", color = p.textMuted) },
                    shape = RoundedCornerShape(16.dp),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = p.accent,
                        unfocusedBorderColor = p.separator,
                        focusedContainerColor = p.surface,
                        unfocusedContainerColor = p.surface,
                        focusedTextColor = p.textPrimary,
                        unfocusedTextColor = p.textPrimary,
                    ),
                )
                Button(
                    enabled = st.enabled,
                    shape = CircleShape,
                    onClick = { controller.submitBatch(); controller.setPageTab(0) },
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
                                Text("移动网络下暂停派发新文件任务", style = MaterialTheme.typography.bodySmall, color = p.textMuted)
                            }
                            Spacer(Modifier.width(LumaSpace.Sm))
                            Switch(checked = st.wifiOnly, onCheckedChange = { controller.setWifiOnly(it) })
                        }
                        LumaHairline()
                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(
                                "同时下载任务数：${st.maxConcurrent}",
                                style = MaterialTheme.typography.bodyMedium.copy(fontFeatureSettings = "tnum"),
                                color = p.textPrimary,
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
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
                                "全局限速（0 为不限）：${st.globalLimitKib} KB/s",
                                style = MaterialTheme.typography.bodyMedium.copy(fontFeatureSettings = "tnum"),
                                color = p.textPrimary,
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                for (k in listOf(0, 512, 2048, 10240)) {
                                    FilterChip(
                                        selected = st.globalLimitKib == k,
                                        onClick = { controller.setGlobalLimitKib(k) },
                                        label = { Text(if (k == 0) "不限" else "${k / 1024}M") },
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
