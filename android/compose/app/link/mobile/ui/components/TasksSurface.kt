package app.link.mobile

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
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
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AutoAwesomeMotion
import androidx.compose.material.icons.rounded.DoneAll
import androidx.compose.material.icons.rounded.DownloadDone
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Restore
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3ExpressiveApi
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearWavyProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.LegacyTaskItem
import app.link.mobile.LinkUiState
import app.link.mobile.TaskSnapshot
import app.link.mobile.ui.theme.LinkSuccessGreenDark
import app.link.mobile.ui.theme.LinkSuccessGreenLight

@OptIn(ExperimentalMaterial3ExpressiveApi::class, ExperimentalLayoutApi::class)
@Composable
internal fun TasksSurface(
    uiState: LinkUiState,
    showGoToCreate: Boolean,
    onSelectFilter: (Int) -> Unit,
    onLoadMore: () -> Unit,
    onPauseAll: () -> Unit,
    onResumeAll: () -> Unit,
    onRemoveIdle: () -> Unit,
    onRestoreAllSealed: () -> Unit,
    onPauseTask: (String) -> Unit,
    onResumeTask: (String) -> Unit,
    onRestoreSealedTask: (String, String) -> Unit,
    onReconnectPan: () -> Unit,
    onDiscardTask: (String, String) -> Unit,
    onOpenTask: (String) -> Unit,
    onForgetTask: (String, Boolean) -> Unit,
    onOpenLegacyTask: (Long) -> Unit,
    onGoToCreate: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val filterNames = listOf("全部", "未完成", "已完成")

    Box(
        modifier = modifier.fillMaxSize(),
        contentAlignment = Alignment.TopCenter,
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .widthIn(max = 760.dp)
                .padding(horizontal = 16.dp),
        ) {
            Spacer(Modifier.height(8.dp))
            Text(
                text = "共 ${uiState.totalCount} 项     未完成 ${uiState.totalCount - uiState.finishedCount}     已完成 ${uiState.finishedCount}",
                style = MaterialTheme.typography.titleMedium.copy(fontFeatureSettings = "tnum"),
                color = MaterialTheme.colorScheme.onSurface,
            )
            Spacer(Modifier.height(10.dp))

            SingleChoiceSegmentedButtonRow(modifier = Modifier.fillMaxWidth()) {
                filterNames.forEachIndexed { index, title ->
                    SegmentedButton(
                        selected = uiState.taskFilter == index,
                        onClick = { onSelectFilter(index) },
                        shape = SegmentedButtonDefaults.itemShape(index = index, count = filterNames.size),
                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                    ) {
                        Text(title)
                    }
                }
            }

            val showQueueBar = (uiState.runningCount + uiState.queuedCount + uiState.pausedCount) > 0
            val showBulkRestore = uiState.restorableSealedCount > 1
            if (showQueueBar || showBulkRestore) {
                Spacer(Modifier.height(10.dp))
                Surface(
                    color = MaterialTheme.colorScheme.surfaceContainerHigh,
                    shape = RoundedCornerShape(18.dp),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        if (showQueueBar) {
                            Text(
                                text = "队列 · 传输中 ${uiState.runningCount}   排队 ${uiState.queuedCount}   已暂停 ${uiState.pausedCount}",
                                style = MaterialTheme.typography.labelLarge.copy(fontFeatureSettings = "tnum"),
                                color = MaterialTheme.colorScheme.onSurface,
                            )
                            FlowRow(
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                verticalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                if (uiState.runningCount + uiState.queuedCount > 0) {
                                    FilledTonalButton(
                                        onClick = onPauseAll,
                                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                                    ) { Text("全部暂停") }
                                }
                                if (uiState.pausedCount > 0) {
                                    FilledTonalButton(
                                        onClick = onResumeAll,
                                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                                    ) { Text("全部继续") }
                                }
                                if (uiState.queuedCount > 0 || uiState.pausedCount > 0) {
                                    OutlinedButton(
                                        onClick = onRemoveIdle,
                                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                                    ) { Text("移除空闲任务") }
                                }
                            }
                        }
                        if (showBulkRestore) {
                            Button(
                                onClick = { if (!uiState.bulkRestoring) onRestoreAllSealed() },
                                enabled = !uiState.bulkRestoring,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .defaultMinSize(minHeight = 48.dp),
                            ) {
                                Text(
                                    if (uiState.bulkRestoring) "正在解密恢复…"
                                    else "全部恢复已加密链接（${uiState.restorableSealedCount} 项）"
                                )
                            }
                        }
                    }
                }
            }

            Spacer(Modifier.height(10.dp))

            if (uiState.taskCards.isEmpty() && uiState.legacyCards.isEmpty() && !uiState.legacyError) {
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth(),
                    contentAlignment = Alignment.Center,
                ) {
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        Surface(
                            color = MaterialTheme.colorScheme.secondaryContainer,
                            shape = CircleShape,
                            modifier = Modifier.size(56.dp),
                        ) {
                            Box(contentAlignment = Alignment.Center) {
                                Icon(
                                    imageVector = if (uiState.totalCount == 0) Icons.Rounded.AutoAwesomeMotion else Icons.Rounded.DoneAll,
                                    contentDescription = null,
                                    tint = MaterialTheme.colorScheme.onSecondaryContainer,
                                    modifier = Modifier.size(28.dp),
                                )
                            }
                        }
                        Text(
                            text = if (uiState.totalCount == 0) "还没有下载任务" else "当前分类暂无任务",
                            style = MaterialTheme.typography.titleMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        if (showGoToCreate && uiState.totalCount == 0) {
                            FilledTonalButton(
                                onClick = onGoToCreate,
                                modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                            ) {
                                Text("去新建下载")
                            }
                        }
                    }
                }
            } else {
                LazyColumn(
                    state = rememberLazyListState().also { listState ->
                        val topId = uiState.taskCards.firstOrNull()?.id
                        LaunchedEffect(topId) {
                            if (topId != null && listState.firstVisibleItemIndex <= 1) {
                                listState.scrollToItem(0)
                            }
                        }
                    },
                    modifier = Modifier.weight(1f),
                    contentPadding = PaddingValues(bottom = 20.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    items(
                        items = uiState.taskCards,
                        key = { it.id },
                    ) { card ->
                        ExpressiveTaskCard(
                            card = card,
                            onPause = { onPauseTask(card.id) },
                            onResume = { onResumeTask(card.id) },
                            onRestoreSealed = { onRestoreSealedTask(card.id, card.name) },
                            onReconnectPan = onReconnectPan,
                            onDiscard = { onDiscardTask(card.id, card.name) },
                            onOpen = { onOpenTask(card.id) },
                            onForget = { onForgetTask(card.id, false) },
                        )
                    }

                    items(
                        items = uiState.legacyCards,
                        key = { "legacy:${it.id}" },
                    ) { legacy ->
                        LegacyTaskCard(
                            item = legacy,
                            onOpen = { onOpenLegacyTask(legacy.id) },
                            onForget = { if (legacy.prefKey != null) onForgetTask(legacy.prefKey, true) },
                        )
                    }

                    if (uiState.legacyError) {
                        item(key = "legacy_error") {
                            Text(
                                text = "暂时无法读取系统下载任务。",
                                style = MaterialTheme.typography.bodyMedium,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.padding(vertical = 8.dp),
                            )
                        }
                    }

                    if (uiState.hasMore) {
                        item(key = "load_more") {
                            OutlinedButton(
                                onClick = onLoadMore,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .defaultMinSize(minHeight = 48.dp),
                            ) {
                                Text("显示更多 · 还有 ${uiState.shownCount - uiState.taskLimit} 项")
                            }
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3ExpressiveApi::class, ExperimentalLayoutApi::class)
@Composable
private fun ExpressiveTaskCard(
    card: TaskSnapshot.Card,
    onPause: () -> Unit,
    onResume: () -> Unit,
    onRestoreSealed: () -> Unit,
    onReconnectPan: () -> Unit,
    onDiscard: () -> Unit,
    onOpen: () -> Unit,
    onForget: () -> Unit,
) {
    val isDark = isSystemInDarkTheme()
    val successColor = if (isDark) LinkSuccessGreenDark else LinkSuccessGreenLight
    val active = card.phase == TaskSnapshot.Phase.RUNNING
    val containerColor = when (card.phase) {
        TaskSnapshot.Phase.RUNNING -> MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.42f)
        TaskSnapshot.Phase.DONE -> MaterialTheme.colorScheme.surfaceContainerLow
        else -> MaterialTheme.colorScheme.surfaceContainerLowest
    }
    val statusColor = when (card.phase) {
        TaskSnapshot.Phase.DONE -> successColor
        TaskSnapshot.Phase.RUNNING, TaskSnapshot.Phase.QUEUED, TaskSnapshot.Phase.PAUSED -> MaterialTheme.colorScheme.primary
        TaskSnapshot.Phase.INTERRUPTED -> MaterialTheme.colorScheme.onSurfaceVariant
    }

    Surface(
        color = containerColor,
        shape = RoundedCornerShape(22.dp),
        border = BorderStroke(
            width = 1.dp,
            color = if (active) MaterialTheme.colorScheme.primary.copy(alpha = 0.45f)
            else MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.55f),
        ),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Surface(
                    color = MaterialTheme.colorScheme.secondaryContainer,
                    shape = RoundedCornerShape(8.dp),
                ) {
                    Text(
                        text = card.sourceLabel,
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSecondaryContainer,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                    )
                }
            }

            Text(
                text = card.name,
                style = MaterialTheme.typography.titleMedium,
                color = MaterialTheme.colorScheme.onSurface,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )

            Text(
                text = card.statusText,
                style = MaterialTheme.typography.bodyMedium.copy(fontFeatureSettings = "tnum"),
                color = statusColor,
            )

            if (card.phase == TaskSnapshot.Phase.RUNNING || card.phase == TaskSnapshot.Phase.QUEUED) {
                if (card.progressPercent >= 0) {
                    val animProgress by animateFloatAsState(
                        targetValue = (card.progressPercent / 100f).coerceIn(0f, 1f),
                        label = "taskProgress",
                    )
                    LinearWavyProgressIndicator(
                        progress = { animProgress },
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(vertical = 2.dp),
                    )
                } else {
                    LinearWavyProgressIndicator(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(vertical = 2.dp),
                    )
                }
            }

            if (card.waitingWriterExit) {
                Text(
                    text = "上一个写入者正在退出，稍后可继续。",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            FlowRow(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (card.canOpen) {
                    FilledTonalButton(
                        onClick = onOpen,
                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                    ) {
                        Icon(Icons.Rounded.DownloadDone, contentDescription = null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("打开文件")
                    }
                }
                if (card.canPause) {
                    FilledTonalButton(
                        onClick = onPause,
                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                    ) {
                        Icon(Icons.Rounded.Pause, contentDescription = null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("暂停")
                    }
                }
                if (card.canResume) {
                    if (card.phase == TaskSnapshot.Phase.PAUSED) {
                        Button(
                            onClick = onResume,
                            modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                        ) {
                            Icon(Icons.Rounded.PlayArrow, contentDescription = null, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("继续")
                        }
                    } else {
                        FilledTonalButton(
                            onClick = onResume,
                            modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                        ) {
                            Text(if (card.document) "从头重新读取" else "继续下载")
                        }
                    }
                }
                if (card.canRestoreSealed) {
                    Button(
                        onClick = onRestoreSealed,
                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                    ) {
                        Icon(Icons.Rounded.Restore, contentDescription = null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("恢复下载")
                    }
                }
                if (card.canReconnectPan) {
                    FilledTonalButton(
                        onClick = onReconnectPan,
                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                    ) { Text("重新连接 123 云盘") }
                }
                if (card.canDiscard) {
                    OutlinedButton(
                        onClick = onDiscard,
                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                    ) { Text("移除任务和临时文件") }
                }
                if (card.canForget) {
                    OutlinedButton(
                        onClick = onForget,
                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                    ) { Text("移除记录") }
                }
            }
        }
    }
}

@Composable
private fun LegacyTaskCard(
    item: LegacyTaskItem,
    onOpen: () -> Unit,
    onForget: () -> Unit,
) {
    Surface(
        color = MaterialTheme.colorScheme.surfaceContainerLowest,
        shape = RoundedCornerShape(22.dp),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f)),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text("系统下载 · 旧版", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
            Text(item.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            Text(item.detail, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (item.state == android.app.DownloadManager.STATUS_SUCCESSFUL) {
                    FilledTonalButton(onClick = onOpen, modifier = Modifier.defaultMinSize(minHeight = 48.dp)) {
                        Text("打开文件")
                    }
                }
                if ((item.state == android.app.DownloadManager.STATUS_SUCCESSFUL || item.state == android.app.DownloadManager.STATUS_FAILED)
                    && item.prefKey != null
                ) {
                    OutlinedButton(onClick = onForget, modifier = Modifier.defaultMinSize(minHeight = 48.dp)) {
                        Text("移除记录")
                    }
                }
            }
        }
    }
}
