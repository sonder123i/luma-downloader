package app.link.mobile

import android.text.format.Formatter
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import app.link.mobile.BatchConfirmModal
import app.link.mobile.BiliPickerModal
import app.link.mobile.DirectBatch
import app.link.mobile.DocProposal

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
internal fun LinkDialogsAndSheets(
    batchModal: BatchConfirmModal?,
    docModal: List<DocProposal>?,
    discardTarget: Pair<String, String>?,
    forgetTarget: Pair<String, Boolean>?,
    showRemoveIdleConfirm: Boolean,
    biliPickerModal: BiliPickerModal?,
    onDismissBatchModal: (cancelled: Boolean) -> Unit,
    onConfirmBatchQueue: (List<DirectBatch.Item>) -> Unit,
    onDismissDocModal: () -> Unit,
    onConfirmDocModal: (List<DocProposal>) -> Unit,
    onConfirmDiscard: (Boolean) -> Unit,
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

    when (batchModal) {
        is BatchConfirmModal.Empty -> {
            AlertDialog(
                onDismissRequest = { onDismissBatchModal(false) },
                title = { Text("没有可新增的文件") },
                text = { Text("${batchModal.summary}\n\n不会改变任务。") },
                confirmButton = {
                    TextButton(onClick = { onDismissBatchModal(false) }) { Text("关闭") }
                },
            )
        }

        is BatchConfirmModal.Confirm -> {
            AlertDialog(
                onDismissRequest = { onDismissBatchModal(true) },
                title = { Text("加入下载队列？") },
                text = {
                    Text("${batchModal.summary}\n${batchModal.settings}\n\n确认后只新增有效且不重复的项。")
                },
                dismissButton = {
                    TextButton(onClick = { onDismissBatchModal(true) }) { Text("取消") }
                },
                confirmButton = {
                    TextButton(onClick = { onConfirmBatchQueue(batchModal.added) }) { Text("加入队列") }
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
        AlertDialog(
            onDismissRequest = onDismissDocModal,
            title = { Text("保存到 Download / Link") },
            text = { Text(listText) },
            dismissButton = {
                TextButton(onClick = onDismissDocModal) { Text("取消") }
            },
            confirmButton = {
                TextButton(onClick = { onConfirmDocModal(docModal) }) { Text("保存") }
            },
        )
    }

    if (discardTarget != null) {
        AlertDialog(
            onDismissRequest = { onConfirmDiscard(false) },
            title = { Text("移除未完成任务？") },
            text = { Text("${discardTarget.second}\n将清除此任务的临时文件和断点。原文件不受影响。") },
            dismissButton = {
                TextButton(onClick = { onConfirmDiscard(false) }) { Text("取消") }
            },
            confirmButton = {
                TextButton(onClick = { onConfirmDiscard(true) }) { Text("移除") }
            },
        )
    }

    if (forgetTarget != null) {
        AlertDialog(
            onDismissRequest = { onConfirmForget(false) },
            title = { Text("移除下载记录？") },
            text = { Text("已保存的文件会保留在 Download / Link。") },
            dismissButton = {
                TextButton(onClick = { onConfirmForget(false) }) { Text("取消") }
            },
            confirmButton = {
                TextButton(onClick = { onConfirmForget(true) }) { Text("移除记录") }
            },
        )
    }

    if (showRemoveIdleConfirm) {
        AlertDialog(
            onDismissRequest = { onConfirmRemoveIdle(false) },
            title = { Text("移除排队中与已暂停任务？") },
            text = { Text("只清除未开始或已暂停的任务及其临时文件。已完成的文件、传输中的任务和旧版系统下载不受影响。") },
            dismissButton = {
                TextButton(onClick = { onConfirmRemoveIdle(false) }) { Text("取消") }
            },
            confirmButton = {
                TextButton(onClick = { onConfirmRemoveIdle(true) }) { Text("移除") }
            },
        )
    }

    biliMultiConfirm?.let { dlg ->
        AlertDialog(
            onDismissRequest = { onConfirmBiliMultiDialog(false) },
            title = { Text("加入 ${dlg.labels.size} 集到下载队列？") },
            text = {
                Text(
                    "将下载：${dlg.labels.joinToString("、")}\n" +
                        "目标画质：${dlg.qualityLabel}\n\n" +
                        "每个分集作为独立任务排队下载；已在队列或已完成的会自动跳过。点取消不会发起解析或下载。",
                    modifier = Modifier.heightIn(max = 360.dp).verticalScroll(rememberScrollState()),
                )
            },
            dismissButton = {
                TextButton(onClick = { onConfirmBiliMultiDialog(false) }) { Text("取消") }
            },
            confirmButton = {
                Button(onClick = { onConfirmBiliMultiDialog(true) }) { Text("确认下载") }
            },
        )
    }

    if (biliPickerModal != null) {
        ModalBottomSheet(
            onDismissRequest = onDismissBiliPicker,
            sheetState = androidx.compose.material3.rememberModalBottomSheetState(skipPartiallyExpanded = true),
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

                        Text("多选分集", style = MaterialTheme.typography.titleLarge)
                        OutlinedTextField(
                            value = biliPickerModal.query,
                            onValueChange = { onBiliMultiQuery(biliPickerModal.rowKey, it) },
                            placeholder = { Text("筛选预览（如 8、完结）—不改勾选") },
                            singleLine = true,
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
                                placeholder = { Text("范围勾选 如 1-3,8") },
                                singleLine = true,
                                modifier = Modifier.weight(1f),
                            )
                            TextButton(
                                onClick = { onBiliMultiApplyRange(biliPickerModal.rowKey) },
                                modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                            ) { Text("加入勾选") }
                        }
                        biliPickerModal.rangeHint?.let {
                            Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary)
                        }
                        FlowRow(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            val tq = curCard?.multiTargetQuality ?: 0
                            Text("批量画质:", style = MaterialTheme.typography.bodySmall)
                            listOf(0 to "自动", 80 to "1080P", 64 to "720P", 32 to "480P").forEach { (q, label) ->
                                FilterChip(
                                    selected = tq == q,
                                    onClick = { onBiliMultiTargetQuality(biliPickerModal.rowKey, q) },
                                    label = { Text(label, style = MaterialTheme.typography.labelSmall) },
                                )
                            }
                        }
                        FlowRow(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalArrangement = Arrangement.spacedBy(0.dp),
                        ) {
                            TextButton(onClick = { onBiliMultiToggleVisible(biliPickerModal.rowKey, visCids, true) }) {
                                Text("勾选当前可见 ${visCids.size} 集")
                            }
                            TextButton(onClick = { onBiliMultiToggleVisible(biliPickerModal.rowKey, visCids, false) }) {
                                Text("取消可见")
                            }
                            TextButton(onClick = { onBiliMultiToggleVisible(biliPickerModal.rowKey, allCids, false) }) {
                                Text("清空全部")
                            }
                        }
                        LazyColumn(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            itemsIndexed(indices) { _, partIdx ->
                                val part = biliPickerModal.video.parts[partIdx]
                                val checked = part.cid in selected
                                Surface(
                                    color = if (checked) MaterialTheme.colorScheme.primaryContainer
                                    else MaterialTheme.colorScheme.surfaceContainerLow,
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
                                        )
                                        Spacer(Modifier.width(8.dp))
                                        Text(part.toString(), style = MaterialTheme.typography.bodyLarge)
                                    }
                                }
                            }
                            if (indices.isEmpty()) {
                                item { Text("没有符合筛选的分集。已勾选的分集仍会保留。") }
                            }
                        }
                        Text(sum.label(), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.primary)
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            TextButton(
                                onClick = onDismissBiliPicker,
                                modifier = Modifier.weight(1f),
                            ) { Text("取消") }
                            Button(
                                onClick = { onConfirmBiliMulti(biliPickerModal.rowKey) },
                                enabled = sum.selectedCount > 0,
                                modifier = Modifier.weight(2f).defaultMinSize(minHeight = 48.dp),
                            ) {
                                Text(if (sum.hiddenSelectedCount > 0)
                                    "下载全部已选 ${sum.selectedCount} 集（含隐藏 ${sum.hiddenSelectedCount} 集）"
                                    else "下载已选 ${sum.selectedCount} 集")
                            }
                        }
                    }

                    is BiliPickerModal.Parts -> {
                        Text("选择分集", style = MaterialTheme.typography.titleLarge)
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
                        Text("选择画质", style = MaterialTheme.typography.titleLarge)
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
private fun PickerChoiceRow(
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
) {
    Surface(
        onClick = onClick,
        color = if (selected) MaterialTheme.colorScheme.primaryContainer
        else MaterialTheme.colorScheme.surfaceContainerLow,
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
                color = if (selected) MaterialTheme.colorScheme.onPrimaryContainer
                else MaterialTheme.colorScheme.onSurface,
                modifier = Modifier.weight(1f),
            )
            if (selected) {
                Icon(
                    Icons.Rounded.Check,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.onPrimaryContainer,
                )
            }
        }
    }
}
