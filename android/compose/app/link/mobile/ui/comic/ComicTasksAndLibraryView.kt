package app.link.mobile.ui.comic

import androidx.core.net.toUri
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
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.MenuBook
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.rounded.Queue
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.ComicController
import app.link.mobile.ComicTaskItem
import app.link.mobile.ComicUiState
import app.link.mobile.ui.components.LumaEmptyState
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme

private val ACTIVE_STATUSES = setOf("downloading", "packaging", "queued", "paused", "resolving", "verifying", "running")

@Composable
internal fun ComicTasksView(
    st: ComicUiState,
    controller: ComicController,
    modifier: Modifier = Modifier,
) {
    val p = LumaTheme.palette
    if (st.tasks.isEmpty()) {
        LumaEmptyState(
            icon = Icons.Rounded.Queue,
            title = "暂无漫画任务",
            message = "在「发现」中挑选作品章节或导入本地目录后即可开始成书。",
            modifier = modifier.fillMaxSize(),
        )
        return
    }
    val active = st.tasks.filter { it.status in ACTIVE_STATUSES }
    val history = st.tasks.filter { it.status !in ACTIVE_STATUSES }

    LazyColumn(
        modifier = modifier.fillMaxSize(),
        verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
        contentPadding = PaddingValues(vertical = LumaSpace.Sm),
    ) {
        if (active.isNotEmpty()) {
            item(key = "section_active") {
                SectionHeader(title = "进行中", count = active.size)
            }
            items(active, key = { it.taskId }) { task ->
                ComicTaskCard(task = task, isActive = true, missingProductUris = st.missingProductUris, controller = controller)
            }
        }
        if (history.isNotEmpty()) {
            item(key = "section_history") {
                SectionHeader(
                    title = "已完成与历史",
                    count = history.size,
                    modifier = Modifier.padding(top = if (active.isNotEmpty()) 6.dp else 0.dp),
                )
            }
            items(history, key = { it.taskId }) { task ->
                ComicTaskCard(task = task, isActive = false, missingProductUris = st.missingProductUris, controller = controller)
            }
        }
    }
}

@Composable
private fun SectionHeader(
    title: String,
    count: Int,
    modifier: Modifier = Modifier,
) {
    val p = LumaTheme.palette
    Row(
        modifier = modifier.fillMaxWidth().padding(horizontal = 2.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.labelLarge,
            fontWeight = FontWeight.SemiBold,
            color = p.textSecondary,
        )
        Surface(shape = CircleShape, color = p.activePill) {
            Text(
                text = count.toString(),
                style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                color = p.textSecondary,
                modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp),
            )
        }
    }
}

@Composable
private fun ComicTaskCard(
    task: ComicTaskItem,
    isActive: Boolean,
    missingProductUris: Set<String>,
    controller: ComicController,
) {
    val p = LumaTheme.palette
    val availableProducts = task.products.mapIndexedNotNull { idx, uri ->
        if (uri in missingProductUris) null else uri to task.productNames.getOrElse(idx) { "book.cbz" }
    }
    val hasMissingProducts = task.products.isNotEmpty() && availableProducts.size < task.products.size
    val statusColor = when (task.status) {
        "completed" -> Color(0xFF30D158)
        "failed", "cancelled" -> p.danger
        "paused" -> Color(0xFFFF9F0A)
        else -> p.accent
    }
    LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Box(
                    modifier = Modifier
                        .size(8.dp)
                        .clip(CircleShape)
                        .background(statusColor),
                )
                Text(
                    text = task.title,
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = p.textPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = statusColor.copy(alpha = 0.14f),
                ) {
                    Text(
                        text = task.statusText,
                        style = MaterialTheme.typography.labelSmall,
                        fontWeight = FontWeight.SemiBold,
                        color = statusColor,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                    )
                }
            }

            if (task.subtitle.isNotBlank() || task.currentChapter.isNotBlank()) {
                Text(
                    text = listOf(task.subtitle, task.currentChapter).filter { it.isNotBlank() }.joinToString(" · "),
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }

            if (isActive || task.totalPages > 0) {
                if (task.totalPages > 0) {
                    val progress = (task.completedPages.toFloat() / task.totalPages.toFloat()).coerceIn(0f, 1f)
                    LinearProgressIndicator(
                        progress = { progress },
                        modifier = Modifier.fillMaxWidth().height(4.dp).clip(CircleShape),
                        color = statusColor,
                        trackColor = p.separator,
                    )
                } else if (isActive && task.status != "paused") {
                    LinearProgressIndicator(
                        modifier = Modifier.fillMaxWidth().height(4.dp).clip(CircleShape),
                        color = statusColor,
                        trackColor = p.separator,
                    )
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = "页 ${task.completedPages}/${if (task.totalPages > 0) task.totalPages else "待定"}" +
                        if (task.failedPages > 0) " · 失败 ${task.failedPages}" else "",
                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                    color = p.textMuted,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                    if (task.canPause) {
                        TextButton(onClick = { controller.pauseTask(task.taskId) }, modifier = Modifier.defaultMinSize(minHeight = 40.dp)) {
                            Text("暂停", color = p.textPrimary)
                        }
                    }
                    if (task.canResume) {
                        TextButton(onClick = { controller.resumeTask(task.taskId) }, modifier = Modifier.defaultMinSize(minHeight = 40.dp)) {
                            Text("恢复", color = p.accent)
                        }
                    }
                    if (task.canCancel) {
                        TextButton(onClick = { controller.cancelTask(task.taskId) }, modifier = Modifier.defaultMinSize(minHeight = 40.dp)) {
                            Text("取消", color = p.danger)
                        }
                    }
                    if (task.canRetry) {
                        TextButton(onClick = { controller.retryPublish(task.taskId) }, modifier = Modifier.defaultMinSize(minHeight = 40.dp)) {
                            Text("重试导出", color = p.accent)
                        }
                    }
                    if (availableProducts.isNotEmpty()) {
                        availableProducts.take(2).forEachIndexed { idx, (u, name) ->
                            TextButton(
                                onClick = { controller.openProduct(u, name) },
                                modifier = Modifier.defaultMinSize(minHeight = 40.dp),
                            ) {
                                Text(if (availableProducts.size == 1) "打开成品" else "打开${idx + 1}", color = p.accent)
                            }
                        }
                    }
                }
            }

            if (hasMissingProducts) {
                Text(
                    text = if (availableProducts.isEmpty()) "文件已移动或删除" else "部分成品文件已移动或删除",
                    style = MaterialTheme.typography.labelSmall,
                    color = p.textMuted,
                )
            }

            task.failures.take(2).forEach { err ->
                Text(err, style = MaterialTheme.typography.labelSmall, color = p.danger)
            }
        }
    }
}

@Composable
internal fun ComicLibraryView(
    st: ComicUiState,
    controller: ComicController,
    modifier: Modifier = Modifier,
) {
    val context = androidx.compose.ui.platform.LocalContext.current
    val reader = androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf<app.link.mobile.ReadingBook?>(null) }
    reader.value?.let { app.link.mobile.ComicReader(it) { reader.value = null } }
    val p = LumaTheme.palette
    if (st.library.isEmpty()) {
        LumaEmptyState(
            icon = Icons.AutoMirrored.Rounded.MenuBook,
            title = "成品库为空",
            message = "下载完成的 CBZ / EPUB 会归档在 Download/LumaComics。",
            modifier = modifier.fillMaxSize(),
        )
        return
    }
    LazyColumn(
        modifier = modifier.fillMaxSize(),
        verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
        contentPadding = PaddingValues(vertical = LumaSpace.Sm),
    ) {
        item(key = "lib_header") {
            SectionHeader(title = "已归档成品", count = st.library.size)
        }
        items(st.library, key = { it.first }) { (uri, name, ts) ->
            val ext = name.substringAfterLast('.', "").uppercase().ifBlank { "BOOK" }
            val isEpub = ext == "EPUB"
            val formattedTs = app.link.mobile.formatComicTimestamp(ts)
            LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .defaultMinSize(minHeight = 64.dp)
                        .clickable {
                            if (ext == "CBZ" || isEpub) {
                                controller.openLibraryProduct(uri, name) {
                                    reader.value = app.link.mobile.archiveBook(context, uri.toUri(), name)
                                }
                            } else {
                                controller.openProduct(uri, name)
                            }
                        }
                        .padding(horizontal = 14.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Surface(
                        shape = RoundedCornerShape(12.dp),
                        color = if (isEpub) p.accentSoft else p.activePill,
                        border = BorderStroke(0.5.dp, p.separator),
                        modifier = Modifier.size(44.dp),
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Text(
                                text = ext.take(4),
                                style = MaterialTheme.typography.labelSmall,
                                fontWeight = FontWeight.Bold,
                                color = if (isEpub) p.accent else p.textPrimary,
                            )
                        }
                    }
                    Spacer(Modifier.width(12.dp))
                    Column(
                        modifier = Modifier.weight(1f),
                        verticalArrangement = Arrangement.spacedBy(3.dp),
                    ) {
                        Text(
                            text = name,
                            style = MaterialTheme.typography.bodyMedium,
                            fontWeight = FontWeight.Medium,
                            color = p.textPrimary,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Text(
                            text = if (formattedTs.isNotBlank()) {
                                "$formattedTs · Download/LumaComics"
                            } else {
                                "Download/LumaComics"
                            },
                            style = MaterialTheme.typography.labelSmall,
                            color = p.textMuted,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    Spacer(Modifier.width(6.dp))
                    Surface(
                        onClick = { controller.openProduct(uri, name) },
                        shape = CircleShape,
                        color = p.accentSoft,
                        modifier = Modifier.defaultMinSize(minHeight = 36.dp),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 11.dp, vertical = 7.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            Text(if (ext == "CBZ" || isEpub) "外部打开" else "打开", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold, color = p.accent)
                            Icon(Icons.AutoMirrored.Rounded.OpenInNew, contentDescription = null, tint = p.accent, modifier = Modifier.size(13.dp))
                        }
                    }
                }
            }
        }
    }
}
