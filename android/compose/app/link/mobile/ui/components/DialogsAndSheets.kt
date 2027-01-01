package app.link.mobile

import android.text.format.Formatter
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.SheetValue
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.ui.theme.LumaTheme

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
internal fun LinkDialogsAndSheets(
    batchModal: BatchConfirmModal?,
    docModal: List<DocProposal>?,
    discardTarget: Pair<String, String>?,
    resetCheckTarget: ResetTarget?,
    forgetTarget: Pair<String, Boolean>?,
    removeIdleCount: Int,
    biliPickerModal: BiliPickerModal?,
    onDismissBatchModal: (cancelled: Boolean) -> Unit,
    onConfirmBatchQueue: (List<DirectBatch.Item>) -> Unit,
    onDismissDocModal: () -> Unit,
    onConfirmDocModal: (List<DocProposal>) -> Unit,
    onConfirmDiscard: (Boolean) -> Unit,
    onConfirmResetCheck: (Boolean) -> Unit,
    onConfirmForget: (Boolean) -> Unit,
    onConfirmRemoveIdle: (Boolean) -> Unit,
    onDismissBiliPicker: () -> Unit,
    onSelectBiliPart: (rowKey: Int, index: Int) -> Unit,
    onSelectBiliQuality: (rowKey: Int, app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, Int) -> Unit,
    biliMultiConfirm: BiliMultiConfirmDialog?,
    onConfirmBiliMultiDialog: (Boolean) -> Unit,
    onBiliMultiRangeInput: (rowKey: Int, text: String) -> Unit,
    onBiliMultiApplyRange: (rowKey: Int) -> Unit,
    onBiliMultiTargetQuality: (rowKey: Int, quality: Int) -> Unit,
    biliMultiCardState: (Int) -> BiliCardState?,
    onToggleBiliMultiPart: (rowKey: Int, cid: Long, checked: Boolean) -> Unit,
    onBiliMultiToggleVisible: (rowKey: Int, visibleCids: List<Long>, checked: Boolean) -> Unit,
    onBiliMultiQuery: (rowKey: Int, query: String) -> Unit,
    onConfirmBiliMulti: (rowKey: Int) -> Unit,
) {
    val context = LocalContext.current
    val p = LumaTheme.palette
    val fieldColors = OutlinedTextFieldDefaults.colors(
        focusedContainerColor = p.surface,
        unfocusedContainerColor = p.surface,
        disabledContainerColor = p.surface.copy(alpha = 0.6f),
        focusedBorderColor = p.accent,
        unfocusedBorderColor = p.separator,
        disabledBorderColor = p.separator,
        focusedTextColor = p.textPrimary,
        unfocusedTextColor = p.textPrimary,
        disabledTextColor = p.textMuted,
        focusedLabelColor = p.accent,
        unfocusedLabelColor = p.textSecondary,
        cursorColor = p.accent,
    )

    when (batchModal) {
        is BatchConfirmModal.Empty -> {
            LumaAlertDialog(
                onDismissRequest = { onDismissBatchModal(false) },
                title = "没有可新增的文件",
                text = "${batchModal.summary}\n\n不会改变任务。",
                scrollableText = true,
                confirmButton = {
                    LumaDialogAction(text = "关闭", onClick = { onDismissBatchModal(false) }, emphasized = true)
                },
            )
        }

        is BatchConfirmModal.Confirm -> {
            LumaAlertDialog(
                onDismissRequest = { onDismissBatchModal(true) },
                title = "加入下载队列？",
                text = buildString {
                    append(batchModal.summary)
                    append("\n").append(batchModal.settings)
                    append("\n\n确认后只新增有效且不重复的项。")
                    if (batchModal.itemNotes.isNotBlank()) {
                        append("\n\n逐项说明：\n").append(batchModal.itemNotes)
                    }
                },
                scrollableText = true,
                dismissButton = {
                    LumaDialogAction(text = "取消", onClick = { onDismissBatchModal(true) })
                },
                confirmButton = {
                    LumaDialogAction(text = "加入队列", onClick = { onConfirmBatchQueue(batchModal.added) }, emphasized = true)
                },
            )
        }

        null -> {}
    }

    if (docModal != null) {
        val listText = buildString {
            for (item in docModal) {
                append(item.name).append("  ·  ")
                append(if (item.size < 0) "大小未知" else Formatter.formatFileSize(context, item.size))
                append('\n')
            }
            append("\n共 ").append(docModal.size).append(" 个文件，网盘读取可能使用流量。暂停后需从头读取。")
        }
        LumaAlertDialog(
            onDismissRequest = onDismissDocModal,
            title = "保存到 Download / Link",
            text = listText,
            scrollableText = true,
            dismissButton = {
                LumaDialogAction(text = "取消", onClick = onDismissDocModal)
            },
            confirmButton = {
                LumaDialogAction(text = "保存", onClick = { onConfirmDocModal(docModal) }, emphasized = true)
            },
        )
    }

    if (discardTarget != null) {
        LumaAlertDialog(
            onDismissRequest = { onConfirmDiscard(false) },
            title = "移除未完成任务？",
            text = "${discardTarget.second}\n将清除此任务的临时文件和断点。原文件不受影响。",
            dismissButton = {
                LumaDialogAction(text = "取消", onClick = { onConfirmDiscard(false) })
            },
            confirmButton = {
                LumaDialogAction(text = "移除", onClick = { onConfirmDiscard(true) }, destructive = true)
            },
        )
    }

    if (resetCheckTarget != null) {
        LumaAlertDialog(
            onDismissRequest = { onConfirmResetCheck(false) },
            title = if (resetCheckTarget.receipt != null) "保留原回执并隔离冲突？" else "重置本次发布核对？",
            text = if (resetCheckTarget.receipt != null) "无法核对暂存记录。保留原完成记录，隔离本次暂存数据，不删除任何成品。暂存数据仍占空间，不能直接续传。" else "${resetCheckTarget.name}\n只清理本次未发布的半成品记录（不会删除已保存到 Download/Link 的文件），已下载断点与任务信息将保留，重置后可点击继续。",
            dismissButton = {
                LumaDialogAction(text = "取消", onClick = { onConfirmResetCheck(false) })
            },
            confirmButton = {
                LumaDialogAction(text = if (resetCheckTarget.receipt != null) "保留并隔离" else "重置并保留断点", onClick = { onConfirmResetCheck(true) })
            },
        )
    }

    if (forgetTarget != null) {
        LumaAlertDialog(
            onDismissRequest = { onConfirmForget(false) },
            title = "移除下载记录？",
            text = "已保存的文件会保留在 Download / Link。",
            dismissButton = {
                LumaDialogAction(text = "取消", onClick = { onConfirmForget(false) })
            },
            confirmButton = {
                LumaDialogAction(text = "移除记录", onClick = { onConfirmForget(true) }, destructive = true)
            },
        )
    }

    if (removeIdleCount > 0) {
        LumaAlertDialog(
            onDismissRequest = { onConfirmRemoveIdle(false) },
            title = "移除当前列表的 $removeIdleCount 项任务？",
            text = "将清除选定的排队或暂停任务及临时文件，已下载进度无法恢复。已完成的文件、传输中的任务和旧版系统下载不受影响。",
            dismissButton = {
                LumaDialogAction(text = "取消", onClick = { onConfirmRemoveIdle(false) })
            },
            confirmButton = {
                LumaDialogAction(text = "移除", onClick = { onConfirmRemoveIdle(true) }, destructive = true)
            },
        )
    }

    biliMultiConfirm?.let { dlg ->
        LumaAlertDialog(
            onDismissRequest = { onConfirmBiliMultiDialog(false) },
            title = "本批加入 ${dlg.preview.labels.size} 集？",
            text = (if (dlg.preview.triedBefore.isNotEmpty()) "先提交尚未尝试的分集，前批未加入的仍保留勾选。\n" else "") +
                "本批分集 ${dlg.preview.labels.joinToString("、")}\n" +
                (if (dlg.preview.deferred() > 0) "另有 ${dlg.preview.deferred()} 集保留勾选，可在下一批提交。\n" else "") +
                "目标画质：${dlg.qualityLabel}\n" +
                (if (dlg.wifiOnly) "仅使用 Wi-Fi\n\n" else "\n") +
                "每集独立排队，已有任务会跳过。未加入的分集保留勾选。取消不会发起解析或下载。",
            scrollableText = true,
            dismissButton = {
                LumaDialogAction(text = "取消", onClick = { onConfirmBiliMultiDialog(false) })
            },
            confirmButton = {
                Button(
                    onClick = { onConfirmBiliMultiDialog(true) },
                    shape = CircleShape,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MaterialTheme.colorScheme.primary,
                        contentColor = MaterialTheme.colorScheme.onPrimary,
                    ),
                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                ) {
                    Text("确认下载", maxLines = 1, softWrap = false)
                }
            },
        )
    }

    if (biliPickerModal != null) {
        val pickerSheetState = rememberBottomSheetState(
            SheetValue.Hidden,
            setOf(SheetValue.Hidden, SheetValue.Expanded),
        )
        ModalBottomSheet(
            onDismissRequest = onDismissBiliPicker,
            sheetState = pickerSheetState,
            containerColor = p.bg,
            shape = RoundedCornerShape(topStart = 24.dp, topEnd = 24.dp),
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .fillMaxHeight(0.88f)
                    .imePadding()
                    .padding(horizontal = 20.dp)
                    .padding(bottom = 16.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                when (biliPickerModal) {
                    is BiliPickerModal.MultiParts -> {
                        val allCids = biliPickerModal.video.parts.map { it.cid }
                        val numbers = biliPickerModal.video.parts.map { it.number }
                        val titles = biliPickerModal.video.parts.map { it.title }
                        val indices = BiliMultiSelect.filterIndices(allCids, numbers, titles, biliPickerModal.query)
                        val visCids = indices.map { allCids[it] }
                        val curCard = biliMultiCardState(biliPickerModal.rowKey)
                        val selected = curCard?.checkedPartCids ?: emptySet()
                        val sum = BiliMultiSelect.summary(selected, allCids, visCids)

                        Text("多选分集", style = MaterialTheme.typography.titleLarge, color = p.textPrimary)
                        OutlinedTextField(
                            value = biliPickerModal.query,
                            onValueChange = { onBiliMultiQuery(biliPickerModal.rowKey, it) },
                            placeholder = { Text("筛选预览（如 8、完结）—不改勾选", color = p.textMuted) },
                            singleLine = true,
                            shape = RoundedCornerShape(14.dp),
                            colors = fieldColors,
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            OutlinedTextField(
                                value = biliPickerModal.rangeInput,
                                onValueChange = { onBiliMultiRangeInput(biliPickerModal.rowKey, it) },
                                placeholder = { Text("范围勾选 如 1-3,8", color = p.textMuted) },
                                singleLine = true,
                                shape = RoundedCornerShape(14.dp),
                                colors = fieldColors,
                                modifier = Modifier.weight(1f),
                            )
                            LumaDialogAction(
                                text = "加入勾选",
                                onClick = { onBiliMultiApplyRange(biliPickerModal.rowKey) },
                                emphasized = true,
                            )
                        }
                        biliPickerModal.rangeHint?.let {
                            Text(it, style = MaterialTheme.typography.bodySmall, color = p.accent)
                        }
                        FlowRow(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            val tq = curCard?.multiTargetQuality ?: 0
                            Text("批量画质:", style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                            listOf(0, 120, 116, 112, 80, 64, 32).forEach { q ->
                                val label = BiliMultiSelect.TargetQuality(q).shortLabel()
                                LumaPickerChip(
                                    selected = tq == q,
                                    label = label,
                                    onClick = { onBiliMultiTargetQuality(biliPickerModal.rowKey, q) },
                                )
                            }
                        }
                        FlowRow(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalArrangement = Arrangement.spacedBy(0.dp),
                        ) {
                            LumaDialogAction(
                                text = "勾选当前可见 ${visCids.size} 集",
                                onClick = { onBiliMultiToggleVisible(biliPickerModal.rowKey, visCids, true) },
                                emphasized = true,
                            )
                            LumaDialogAction(
                                text = "取消可见",
                                onClick = { onBiliMultiToggleVisible(biliPickerModal.rowKey, visCids, false) },
                            )
                            LumaDialogAction(
                                text = "清空全部",
                                onClick = { onBiliMultiToggleVisible(biliPickerModal.rowKey, allCids, false) },
                                destructive = true,
                            )
                        }
                        LazyColumn(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            itemsIndexed(indices) { _, partIdx ->
                                val part = biliPickerModal.video.parts[partIdx]
                                val checked = part.cid in selected
                                Surface(
                                    color = if (checked) p.accentSoft else p.surface,
                                    border = BorderStroke(0.5.dp, if (checked) p.accent.copy(alpha = 0.45f) else p.separator),
                                    shape = RoundedCornerShape(14.dp),
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .defaultMinSize(minHeight = 52.dp),
                                ) {
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .toggleable(
                                                value = checked,
                                                onValueChange = { c -> onToggleBiliMultiPart(biliPickerModal.rowKey, part.cid, c) },
                                            )
                                            .padding(horizontal = 12.dp, vertical = 8.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        Checkbox(
                                            checked = checked,
                                            onCheckedChange = null,
                                            colors = CheckboxDefaults.colors(
                                                checkedColor = MaterialTheme.colorScheme.primary,
                                                checkmarkColor = MaterialTheme.colorScheme.onPrimary,
                                                uncheckedColor = p.textMuted,
                                            ),
                                        )
                                        Spacer(Modifier.width(8.dp))
                                        Text(
                                            part.toString(),
                                            style = MaterialTheme.typography.bodyLarge,
                                            color = p.textPrimary,
                                            maxLines = 2,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                    }
                                }
                            }
                            if (indices.isEmpty()) {
                                item {
                                    Text(
                                        "没有符合筛选的分集。已勾选的分集仍会保留。",
                                        style = MaterialTheme.typography.bodyMedium,
                                        color = p.textMuted,
                                    )
                                }
                            }
                        }
                        Text(
                            sum.label(),
                            style = MaterialTheme.typography.bodyMedium,
                            fontWeight = FontWeight.SemiBold,
                            color = p.accent,
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            LumaDialogAction(
                                text = "取消",
                                onClick = onDismissBiliPicker,
                            )
                            Button(
                                onClick = { onConfirmBiliMulti(biliPickerModal.rowKey) },
                                enabled = sum.selectedCount > 0 && curCard?.video === biliPickerModal.video && !curCard.batchBusy,
                                shape = CircleShape,
                                colors = ButtonDefaults.buttonColors(
                                    containerColor = MaterialTheme.colorScheme.primary,
                                    contentColor = MaterialTheme.colorScheme.onPrimary,
                                ),
                                contentPadding = PaddingValues(horizontal = 14.dp, vertical = 10.dp),
                                modifier = Modifier.weight(1f).defaultMinSize(minHeight = 48.dp),
                            ) {
                                Text(
                                    sum.actionLabel(selected, curCard?.attemptedPartCids.orEmpty()),
                                    maxLines = 2,
                                    overflow = TextOverflow.Ellipsis,
                                    textAlign = TextAlign.Center,
                                )
                            }
                        }
                    }

                    is BiliPickerModal.Parts -> {
                        Text("选择分集", style = MaterialTheme.typography.titleLarge, color = p.textPrimary)
                        LazyColumn(
                            modifier = Modifier.heightIn(max = 360.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            itemsIndexed(biliPickerModal.video.parts) { idx, part ->
                                val selected = idx == biliPickerModal.selectedIndex
                                PickerChoiceRow(
                                    label = part.toString(),
                                    selected = selected,
                                    onClick = { onSelectBiliPart(biliPickerModal.rowKey, idx) },
                                )
                            }
                        }
                    }

                    is BiliPickerModal.Qualities -> {
                        Text("选择画质", style = MaterialTheme.typography.titleLarge, color = p.textPrimary)
                        val entries = biliPickerModal.stream.choices.entries.toList()
                        LazyColumn(
                            modifier = Modifier.heightIn(max = 320.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            itemsIndexed(entries) { _, entry ->
                                val selected = entry.key == biliPickerModal.stream.quality
                                PickerChoiceRow(
                                    label = entry.value,
                                    selected = selected,
                                    onClick = {
                                        onSelectBiliQuality(
                                            biliPickerModal.rowKey,
                                            biliPickerModal.video,
                                            biliPickerModal.part,
                                            entry.key,
                                        )
                                    },
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun LumaAlertDialog(
    onDismissRequest: () -> Unit,
    title: String,
    text: String,
    confirmButton: @Composable () -> Unit,
    dismissButton: (@Composable () -> Unit)? = null,
    scrollableText: Boolean = false,
) {
    val p = LumaTheme.palette
    AlertDialog(
        onDismissRequest = onDismissRequest,
        containerColor = p.surface,
        titleContentColor = p.textPrimary,
        textContentColor = p.textSecondary,
        shape = RoundedCornerShape(20.dp),
        tonalElevation = 0.dp,
        title = {
            Text(
                text = title,
                style = MaterialTheme.typography.titleLarge,
                color = p.textPrimary,
            )
        },
        text = {
            if (scrollableText) {
                Text(text, modifier = Modifier.heightIn(max = 360.dp).verticalScroll(rememberScrollState()))
            } else {
                Text(text)
            }
        },
        confirmButton = confirmButton,
        dismissButton = dismissButton,
    )
}

@Composable
private fun LumaDialogAction(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    emphasized: Boolean = false,
    destructive: Boolean = false,
) {
    val p = LumaTheme.palette
    TextButton(
        onClick = onClick,
        modifier = modifier.defaultMinSize(minHeight = 48.dp),
        colors = ButtonDefaults.textButtonColors(
            contentColor = when {
                destructive -> p.danger
                emphasized -> p.accent
                else -> p.textSecondary
            },
        ),
    ) {
        Text(
            text = text,
            maxLines = 1,
            softWrap = false,
            fontWeight = if (emphasized || destructive) FontWeight.SemiBold else FontWeight.Medium,
        )
    }
}

@Composable
private fun LumaPickerChip(
    selected: Boolean,
    label: String,
    onClick: () -> Unit,
) {
    val p = LumaTheme.palette
    Surface(
        onClick = onClick,
        shape = CircleShape,
        color = if (selected) p.activePill else p.surface,
        border = BorderStroke(0.5.dp, if (selected) p.accent.copy(alpha = 0.55f) else p.separator),
        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
    ) {
        Box(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium,
                color = if (selected) p.textPrimary else p.textSecondary,
                maxLines = 1,
                softWrap = false,
            )
        }
    }
}

@Composable
internal fun PickerChoiceRow(
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
) {
    val p = LumaTheme.palette
    Surface(
        onClick = onClick,
        color = if (selected) p.activePill else p.surface,
        border = BorderStroke(0.5.dp, if (selected) p.accent.copy(alpha = 0.5f) else p.separator),
        shape = RoundedCornerShape(16.dp),
        modifier = Modifier
            .fillMaxWidth()
            .defaultMinSize(minHeight = 52.dp),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 16.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.bodyLarge,
                color = p.textPrimary,
                modifier = Modifier.weight(1f),
            )
            if (selected) {
                Icon(
                    Icons.Rounded.Check,
                    contentDescription = null,
                    tint = p.accent,
                )
            }
        }
    }
}
