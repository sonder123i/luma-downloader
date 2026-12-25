package app.link.mobile

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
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
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.LegacyTaskItem
import app.link.mobile.LinkUiState
import app.link.mobile.TaskSnapshot
import app.link.mobile.ui.components.LumaEmptyState
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.components.LumaStatusPill
import app.link.mobile.ui.theme.LumaMotion
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme

@OptIn(ExperimentalLayoutApi::class)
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
    val p = LumaTheme.palette
    val filterNames = listOf("全部", "未完成", "已完成")

    Box(
        modifier = modifier.fillMaxSize(),
        contentAlignment = Alignment.TopCenter,
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .widthIn(max = 760.dp)
                .padding(horizontal = LumaSpace.Lg),
        ) {
            Spacer(Modifier.height(LumaSpace.Sm))
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = "任务队列",
                    style = MaterialTheme.typography.headlineSmall,
                    color = p.textPrimary,
                )
                Text(
                    text = "${uiState.totalCount} 项 · 已完成 ${uiState.finishedCount}",
                    style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                    color = p.textSecondary,
                )
            }
            Spacer(Modifier.height(LumaSpace.Md))

            LumaSegmentedFilter(
                items = filterNames,
                selectedIndex = uiState.taskFilter,
                onSelect = onSelectFilter,
            )

            val showQueueBar = (uiState.runningCount + uiState.queuedCount + uiState.pausedCount) > 0
            val showBulkRestore = uiState.restorableSealedCount > 1
            if (showQueueBar || showBulkRestore) {
                Spacer(Modifier.height(LumaSpace.Md))
                LumaInsetGroup(cornerRadius = 16.dp, containerColor = p.surface) {
                    Column(
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                        verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                    ) {
                        if (showQueueBar) {
                            Text(
                                text = "传输中 ${uiState.runningCount} · 排队 ${uiState.queuedCount} · 已暂停 ${uiState.pausedCount}",
                                style = MaterialTheme.typography.labelLarge.copy(fontFeatureSettings = "tnum"),
                                color = p.textPrimary,
                            )
                            FlowRow(
                                horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                                verticalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                if (uiState.runningCount + uiState.queuedCount > 0) {
                                    TextButton(
                                        onClick = onPauseAll,
                                        modifier = Modifier.defaultMinSize(minHeight = 44.dp),
                                    ) { Text("全部暂停", color = p.textPrimary) }
                                }
                                if (uiState.pausedCount > 0) {
                                    TextButton(
                                        onClick = onResumeAll,
                                        modifier = Modifier.defaultMinSize(minHeight = 44.dp),
                                    ) { Text("全部继续", color = p.accent) }
                                }
                                if (uiState.queuedCount > 0 || uiState.pausedCount > 0) {
                                    TextButton(
                                        onClick = onRemoveIdle,
                                        modifier = Modifier.defaultMinSize(minHeight = 44.dp),
                                    ) { Text("移除空闲任务", color = p.textSecondary) }
                                }
                            }
                        }
                        if (showBulkRestore) {
                            Button(
                                onClick = { if (!uiState.bulkRestoring) onRestoreAllSealed() },
                                enabled = !uiState.bulkRestoring,
                                shape = CircleShape,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .defaultMinSize(minHeight = 46.dp),
                            ) {
                                Text(
                                    if (uiState.bulkRestoring) "正在解密恢复…"
                                    else "恢复已加密链接（${uiState.restorableSealedCount} 项）"
                                )
                            }
                        }
                    }
                }
            }

            Spacer(Modifier.height(LumaSpace.Md))

            if (uiState.taskCards.isEmpty() && uiState.legacyCards.isEmpty() && !uiState.legacyError) {
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth(),
                    contentAlignment = Alignment.Center,
                ) {
                    LumaEmptyState(
                        icon = if (uiState.totalCount == 0) Icons.Rounded.AutoAwesomeMotion else Icons.Rounded.DoneAll,
                        title = if (uiState.totalCount == 0) "还没有下载任务" else "当前分类暂无任务",
                        message = if (uiState.totalCount == 0) {
                            "粘贴视频、网盘或文件直链后，任务会出现在这里。"
                        } else {
                            "切换上方分类即可查看其他任务。"
                        },
                        actionLabel = if (showGoToCreate && uiState.totalCount == 0) "去新建下载" else null,
                        onAction = if (showGoToCreate && uiState.totalCount == 0) onGoToCreate else null,
                    )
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
                    contentPadding = PaddingValues(bottom = 24.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    items(
                        items = uiState.taskCards,
                        key = { it.id },
                    ) { card ->
                        LumaTaskCard(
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
                                color = p.textSecondary,
                                modifier = Modifier.padding(vertical = LumaSpace.Sm),
                            )
                        }
                    }

                    if (uiState.hasMore) {
                        item(key = "load_more") {
                            OutlinedButton(
                                onClick = onLoadMore,
                                shape = CircleShape,
                                border = BorderStroke(0.5.dp, p.separator),
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .defaultMinSize(minHeight = 48.dp),
                            ) {
                                Text("显示更多 · 还有 ${uiState.shownCount - uiState.taskLimit} 项", color = p.textPrimary)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun LumaSegmentedFilter(
    items: List<String>,
    selectedIndex: Int,
    onSelect: (Int) -> Unit,
) {
    val p = LumaTheme.palette
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = CircleShape,
        color = p.surface,
        border = BorderStroke(0.5.dp, p.separator),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(3.dp),
            horizontalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            items.forEachIndexed { index, title ->
                val isSelected = selectedIndex == index
                val bg by animateColorAsState(
                    targetValue = if (isSelected) p.activePill else Color.Transparent,
                    animationSpec = tween(LumaMotion.StateMs, easing = LumaMotion.EaseOut),
                    label = "segBg",
                )
                val textColor by animateColorAsState(
                    targetValue = if (isSelected) p.textPrimary else p.textSecondary,
                    animationSpec = tween(LumaMotion.StateMs, easing = LumaMotion.EaseOut),
                    label = "segText",
                )
                val interaction = remember { MutableInteractionSource() }
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .height(40.dp)
                        .clip(CircleShape)
                        .background(bg)
                        .semantics { selected = isSelected }
                        .clickable(
                            interactionSource = interaction,
                            indication = ripple(bounded = true, color = p.textPrimary),
                            role = Role.Tab,
                            onClick = { onSelect(index) },
                        ),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = title,
                        style = MaterialTheme.typography.labelLarge,
                        fontWeight = if (isSelected) FontWeight.SemiBold else FontWeight.Medium,
                        color = textColor,
                        maxLines = 1,
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun LumaTaskCard(
    card: TaskSnapshot.Card,
    onPause: () -> Unit,
    onResume: () -> Unit,
    onRestoreSealed: () -> Unit,
    onReconnectPan: () -> Unit,
    onDiscard: () -> Unit,
    onOpen: () -> Unit,
    onForget: () -> Unit,
) {
    val p = LumaTheme.palette
    val (phaseLabel, phaseColor) = when (card.phase) {
        TaskSnapshot.Phase.RUNNING -> "传输中" to p.accent
        TaskSnapshot.Phase.QUEUED -> "排队中" to p.textSecondary
        TaskSnapshot.Phase.PAUSED -> "已暂停" to p.warning
        TaskSnapshot.Phase.DONE -> "已完成" to p.success
        TaskSnapshot.Phase.INTERRUPTED -> "已中断" to p.danger
    }

    Surface(
        color = p.surface,
        shape = RoundedCornerShape(18.dp),
        border = BorderStroke(
            width = 0.5.dp,
            color = if (card.phase == TaskSnapshot.Phase.RUNNING) p.accent.copy(alpha = 0.45f) else p.separator,
        ),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(LumaSpace.Lg),
            verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = card.sourceLabel,
                    style = MaterialTheme.typography.labelSmall,
                    color = p.textMuted,
                )
                LumaStatusPill(label = phaseLabel, tint = phaseColor)
            }

            Text(
                text = card.name,
                style = MaterialTheme.typography.titleMedium,
                color = p.textPrimary,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )

            Text(
                text = card.statusText,
                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                color = p.textSecondary,
            )

            if (card.phase == TaskSnapshot.Phase.RUNNING || card.phase == TaskSnapshot.Phase.QUEUED) {
                if (card.progressPercent >= 0) {
                    val animProgress by animateFloatAsState(
                        targetValue = (card.progressPercent / 100f).coerceIn(0f, 1f),
                        animationSpec = tween(LumaMotion.StateMs, easing = LumaMotion.EaseOut),
                        label = "taskProgress",
                    )
                    LinearProgressIndicator(
                        progress = { animProgress },
                        color = p.accent,
                        trackColor = p.separator,
                        strokeCap = StrokeCap.Round,
                        drawStopIndicator = {},
                        gapSize = 0.dp,
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(3.dp),
                    )
                } else {
                    LinearProgressIndicator(
                        color = p.accent,
                        trackColor = p.separator,
                        strokeCap = StrokeCap.Round,
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(3.dp),
                    )
                }
            }

            if (card.waitingWriterExit) {
                Text(
                    text = "上一个写入者正在退出，稍后可继续。",
                    style = MaterialTheme.typography.labelSmall,
                    color = p.textMuted,
                )
            }

            FlowRow(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                if (card.canOpen) {
                    Button(
                        onClick = onOpen,
                        shape = CircleShape,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = MaterialTheme.colorScheme.primary,
                            contentColor = MaterialTheme.colorScheme.onPrimary,
                        ),
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 8.dp),
                        modifier = Modifier.defaultMinSize(minHeight = 42.dp),
                    ) {
                        Icon(Icons.Rounded.DownloadDone, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("打开文件", style = MaterialTheme.typography.labelLarge)
                    }
                }
                if (card.canPause) {
                    OutlinedButton(
                        onClick = onPause,
                        shape = CircleShape,
                        border = BorderStroke(0.5.dp, p.separator),
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 8.dp),
                        modifier = Modifier.defaultMinSize(minHeight = 42.dp),
                    ) {
                        Icon(Icons.Rounded.Pause, contentDescription = null, modifier = Modifier.size(16.dp), tint = p.textPrimary)
                        Spacer(Modifier.width(5.dp))
                        Text("暂停", color = p.textPrimary)
                    }
                }
                if (card.canResume) {
                    if (card.phase == TaskSnapshot.Phase.PAUSED) {
                        Button(
                            onClick = onResume,
                            shape = CircleShape,
                            contentPadding = PaddingValues(horizontal = 14.dp, vertical = 8.dp),
                            modifier = Modifier.defaultMinSize(minHeight = 42.dp),
                        ) {
                            Icon(Icons.Rounded.PlayArrow, contentDescription = null, modifier = Modifier.size(16.dp))
                            Spacer(Modifier.width(5.dp))
                            Text("继续")
                        }
                    } else {
                        OutlinedButton(
                            onClick = onResume,
                            shape = CircleShape,
                            border = BorderStroke(0.5.dp, p.separator),
                            contentPadding = PaddingValues(horizontal = 14.dp, vertical = 8.dp),
                            modifier = Modifier.defaultMinSize(minHeight = 42.dp),
                        ) {
                            Text(if (card.document) "从头重新读取" else "继续下载", color = p.textPrimary)
                        }
                    }
                }
                if (card.canRestoreSealed) {
                    Button(
                        onClick = onRestoreSealed,
                        shape = CircleShape,
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 8.dp),
                        modifier = Modifier.defaultMinSize(minHeight = 42.dp),
                    ) {
                        Icon(Icons.Rounded.Restore, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(5.dp))
                        Text("恢复下载")
                    }
                }
                if (card.canReconnectPan) {
                    OutlinedButton(
                        onClick = onReconnectPan,
                        shape = CircleShape,
                        border = BorderStroke(0.5.dp, p.separator),
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 8.dp),
                        modifier = Modifier.defaultMinSize(minHeight = 42.dp),
                    ) { Text("重新连接 123 云盘", color = p.textPrimary) }
                }
                if (card.canDiscard) {
                    TextButton(
                        onClick = onDiscard,
                        modifier = Modifier.defaultMinSize(minHeight = 42.dp),
                    ) { Text("移除任务和临时文件", color = p.textMuted) }
                }
                if (card.canForget) {
                    TextButton(
                        onClick = onForget,
                        modifier = Modifier.defaultMinSize(minHeight = 42.dp),
                    ) { Text("移除记录", color = p.textMuted) }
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
    val p = LumaTheme.palette
    LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
        Column(
            modifier = Modifier.padding(LumaSpace.Lg),
            verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
        ) {
            Text("系统下载 · 旧版", style = MaterialTheme.typography.labelSmall, color = p.textMuted)
            Text(item.title, style = MaterialTheme.typography.titleMedium, color = p.textPrimary)
            Text(item.detail, style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
            Row(horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
                if (item.state == android.app.DownloadManager.STATUS_SUCCESSFUL) {
                    OutlinedButton(
                        onClick = onOpen,
                        shape = CircleShape,
                        border = BorderStroke(0.5.dp, p.separator),
                        modifier = Modifier.defaultMinSize(minHeight = 42.dp),
                    ) { Text("打开文件", color = p.textPrimary) }
                }
                if ((item.state == android.app.DownloadManager.STATUS_SUCCESSFUL || item.state == android.app.DownloadManager.STATUS_FAILED)
                    && item.prefKey != null
                ) {
                    TextButton(
                        onClick = onForget,
                        modifier = Modifier.defaultMinSize(minHeight = 42.dp),
                    ) { Text("移除记录", color = p.textMuted) }
                }
            }
        }
    }
}
