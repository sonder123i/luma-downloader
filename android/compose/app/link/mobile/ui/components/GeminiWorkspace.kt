package app.link.mobile

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.CloudQueue
import androidx.compose.material.icons.rounded.ContentCopy
import androidx.compose.material.icons.rounded.ContentPasteGo
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.FolderOpen
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.ContainedLoadingIndicator
import androidx.compose.material3.ExperimentalMaterial3ExpressiveApi
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.LoadingIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.AsyncPanelState
import app.link.mobile.BiliCardState
import app.link.mobile.DirectPickOptions
import app.link.mobile.LinkPlanner
import app.link.mobile.LinkUiState
import java.util.Locale

@OptIn(ExperimentalMaterial3ExpressiveApi::class, ExperimentalLayoutApi::class)
@Composable
internal fun GeminiWorkspace(
    uiState: LinkUiState,
    onInputChange: (String) -> Unit,
    onClearInput: () -> Unit,
    onPasteAndIdentify: () -> Unit,
    onIdentify: () -> Unit,
    onToggleDirectOption: (Int, Boolean?, Boolean?, Boolean?) -> Unit,
    onToggleAllBatch: () -> Unit,
    onPrepareBatchSummary: () -> Unit,
    onDownloadDirectSingle: (LinkPlanner.Item) -> Unit,
    onCancelDirectSeal: (Int) -> Unit,
    onDownloadDropbox: (LinkPlanner.Item) -> Unit,
    onCancelDropbox: (Int) -> Unit,
    onInspectBili: (LinkPlanner.Item) -> Unit,
    onCancelBili: (Int) -> Unit,
    onOpenBiliPartPicker: (Int) -> Unit,
    onOpenBiliMultiPicker: (Int) -> Unit,
    onConfirmBiliMulti: (Int) -> Unit,
    onCancelBiliBatch: (Int) -> Unit,
    onOpenBiliQualityPicker: (Int) -> Unit,
    onLoadBiliStream: (Int, app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, Int) -> Unit,
    onCancelBiliStream: (Int) -> Unit,
    onEnqueueBili: (app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, app.link.mobile.PublicMedia.Stream) -> Unit,
    onCopyCode: (String) -> Unit,
    onOpenShareUrl: (String) -> Unit,
    onOpenPanSheet: () -> Unit,
    onPickDocuments: () -> Unit,
    onCancelDocuments: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val keyboard = LocalSoftwareKeyboardController.current
    val focusManager = LocalFocusManager.current

    Column(modifier = modifier.fillMaxSize()) {
        // Upper adaptive feed (Hero when empty, parsed Link cards when populated)
        Box(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
            contentAlignment = Alignment.TopCenter,
        ) {
            if (uiState.plannedItems.isEmpty()) {
                WorkspaceHeroEmpty(
                    summaryText = uiState.summaryText,
                    docLoading = uiState.docLoading,
                    docError = uiState.docError,
                    onPasteAndIdentify = onPasteAndIdentify,
                    onOpenPanSheet = onOpenPanSheet,
                    onPickDocuments = onPickDocuments,
                    onCancelDocuments = onCancelDocuments,
                    modifier = Modifier
                        .fillMaxSize()
                        .widthIn(max = 680.dp),
                )
            } else {
                LazyColumn(
                    modifier = Modifier
                        .fillMaxSize()
                        .widthIn(max = 720.dp),
                    contentPadding = PaddingValues(horizontal = 16.dp, vertical = 10.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    item(key = "summary_pill") {
                        Surface(
                            color = MaterialTheme.colorScheme.surfaceContainerHigh,
                            shape = RoundedCornerShape(16.dp),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text(
                                text = uiState.summaryText,
                                style = MaterialTheme.typography.bodyMedium,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.padding(horizontal = 16.dp, vertical = 12.dp),
                            )
                        }
                    }

                    items(
                        items = uiState.plannedItems,
                        key = { "${it.line}:${it.kind}:${it.url}" },
                    ) { item ->
                        ParsedResultCard(
                            item = item,
                            directOpts = uiState.directOptions[item.line],
                            biliState = uiState.biliStates[item.line],
                            dropboxState = uiState.dropboxStates[item.line],
                            onToggleDirectOption = onToggleDirectOption,
                            onDownloadDirectSingle = onDownloadDirectSingle,
                            onCancelDirectSeal = onCancelDirectSeal,
                            onDownloadDropbox = onDownloadDropbox,
                            onCancelDropbox = onCancelDropbox,
                            onInspectBili = onInspectBili,
                            onCancelBili = onCancelBili,
                            onOpenBiliPartPicker = onOpenBiliPartPicker,
                            onOpenBiliMultiPicker = onOpenBiliMultiPicker,
                            onConfirmBiliMulti = onConfirmBiliMulti,
                            onCancelBiliBatch = onCancelBiliBatch,
                            onOpenBiliQualityPicker = onOpenBiliQualityPicker,
                            onLoadBiliStream = onLoadBiliStream,
                            onCancelBiliStream = onCancelBiliStream,
                            onEnqueueBili = onEnqueueBili,
                            onCopyCode = onCopyCode,
                            onOpenShareUrl = onOpenShareUrl,
                        )
                    }

                    item(key = "secondary_sources") {
                        QuickSourcesStrip(
                            docLoading = uiState.docLoading,
                            docError = uiState.docError,
                            onOpenPanSheet = onOpenPanSheet,
                            onPickDocuments = onPickDocuments,
                            onCancelDocuments = onCancelDocuments,
                        )
                    }
                }
            }
        }

        // Expressive Docked Batch Summary Bar (shown above Gemini Composer when batchable items exist)
        AnimatedVisibility(
            visible = uiState.batchCount > 0,
            enter = fadeIn() + expandVertically(),
            exit = fadeOut() + shrinkVertically(),
        ) {
            Surface(
                color = MaterialTheme.colorScheme.surfaceContainerHigh,
                tonalElevation = 4.dp,
                shape = RoundedCornerShape(topStart = 22.dp, topEnd = 22.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(
                    modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    val sel = uiState.selectedBatchCount
                    val total = uiState.batchCount
                    Text(
                        text = if (sel == 0) {
                            "已识别 $total 条可批量直链，勾选后可查看汇总。"
                        } else {
                            "已勾选 $sel / $total 条。确认前会先汇总新增、重复和不可下载项。"
                        },
                        style = MaterialTheme.typography.labelLarge,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        if (total > 1) {
                            FilledTonalButton(
                                onClick = onToggleAllBatch,
                                modifier = Modifier
                                    .weight(1f)
                                    .defaultMinSize(minHeight = 48.dp),
                            ) {
                                Text(if (sel == total) "取消全选" else "全选")
                            }
                        }
                        Button(
                            onClick = onPrepareBatchSummary,
                            enabled = sel > 0,
                            modifier = Modifier
                                .weight(1.3f)
                                .defaultMinSize(minHeight = 48.dp),
                        ) {
                            Text(if (sel == 0) "查看汇总" else "查看汇总（已选 $sel 项）")
                        }
                    }
                }
            }
        }

        // Gemini-inspired Bottom Pill Composer (Thumb-zone input + paste/clear/identify)
        Surface(
            color = MaterialTheme.colorScheme.surfaceContainerLowest,
            tonalElevation = 3.dp,
            shadowElevation = 2.dp,
            shape = RoundedCornerShape(26.dp),
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.6f)),
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 8.dp),
        ) {
            Column(modifier = Modifier.padding(start = 12.dp, end = 12.dp, top = 4.dp, bottom = 8.dp)) {
                TextField(
                    value = uiState.inputText,
                    onValueChange = onInputChange,
                    placeholder = {
                        Text(
                            "粘贴分享文案或 HTTPS 媒体直链",
                            style = MaterialTheme.typography.bodyLarge,
                        )
                    },
                    maxLines = if (uiState.plannedItems.isEmpty()) 4 else 2,
                    keyboardOptions = KeyboardOptions(
                        capitalization = KeyboardCapitalization.None,
                        autoCorrectEnabled = false,
                        imeAction = ImeAction.Default,
                    ),
                    colors = TextFieldDefaults.colors(
                        focusedContainerColor = Color.Transparent,
                        unfocusedContainerColor = Color.Transparent,
                        disabledContainerColor = Color.Transparent,
                        focusedIndicatorColor = Color.Transparent,
                        unfocusedIndicatorColor = Color.Transparent,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    FilledTonalButton(
                        onClick = {
                            keyboard?.hide()
                            focusManager.clearFocus()
                            onPasteAndIdentify()
                        },
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp),
                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                    ) {
                        Icon(
                            Icons.Rounded.ContentPasteGo,
                            contentDescription = null,
                            modifier = Modifier.size(18.dp),
                        )
                        Spacer(Modifier.width(6.dp))
                        Text("粘贴并识别")
                    }
                    if (uiState.inputText.isNotEmpty()) {
                        TextButton(
                            onClick = onClearInput,
                            modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                        ) {
                            Icon(
                                Icons.Rounded.Close,
                                contentDescription = null,
                                modifier = Modifier.size(18.dp),
                            )
                            Spacer(Modifier.width(4.dp))
                            Text("清空")
                        }
                    }
                    Spacer(Modifier.weight(1f))
                    Button(
                        onClick = {
                            keyboard?.hide()
                            focusManager.clearFocus()
                            onIdentify()
                        },
                        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 10.dp),
                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                    ) {
                        Icon(
                            Icons.Rounded.AutoAwesome,
                            contentDescription = null,
                            modifier = Modifier.size(18.dp),
                        )
                        Spacer(Modifier.width(6.dp))
                        Text("识别链接")
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3ExpressiveApi::class, ExperimentalLayoutApi::class)
@Composable
private fun WorkspaceHeroEmpty(
    summaryText: String,
    docLoading: Boolean,
    docError: String?,
    onPasteAndIdentify: () -> Unit,
    onOpenPanSheet: () -> Unit,
    onPickDocuments: () -> Unit,
    onCancelDocuments: () -> Unit,
    modifier: Modifier = Modifier,
) {
    LazyColumn(
        modifier = modifier,
        contentPadding = PaddingValues(horizontal = 20.dp, vertical = 20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        item {
            Spacer(Modifier.height(12.dp))
            Surface(
                color = MaterialTheme.colorScheme.primaryContainer,
                shape = CircleShape,
                modifier = Modifier.size(52.dp),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        painter = painterResource(R.drawable.ic_luma_mark),
                        contentDescription = null,
                        tint = Color.Unspecified,
                        modifier = Modifier.size(32.dp),
                    )
                }
            }
            Spacer(Modifier.height(16.dp))
            Text(
                text = "粘贴或分享链接，即刻解析下载",
                style = MaterialTheme.typography.headlineSmall,
                color = MaterialTheme.colorScheme.onSurface,
            )
            Spacer(Modifier.height(8.dp))
            Text(
                text = summaryText,
                style = MaterialTheme.typography.bodyLarge,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }

        item {
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                FilledTonalButton(
                    onClick = onPasteAndIdentify,
                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                ) {
                    Icon(Icons.Rounded.ContentPasteGo, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(8.dp))
                    Text("从剪贴板识别")
                }
                FilledTonalButton(
                    onClick = onOpenPanSheet,
                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                ) {
                    Icon(Icons.Rounded.CloudQueue, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(8.dp))
                    Text("连接 123 云盘")
                }
                FilledTonalButton(
                    onClick = onPickDocuments,
                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                ) {
                    Icon(Icons.Rounded.FolderOpen, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(8.dp))
                    Text("选择文件")
                }
            }
        }

        item {
            Surface(
                color = MaterialTheme.colorScheme.surfaceContainerLow,
                shape = RoundedCornerShape(20.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(
                    modifier = Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        text = "网盘与设备文件 · 隐私边界",
                        style = MaterialTheme.typography.titleMedium,
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                    Text(
                        text = "普通直链「仅 Wi-Fi」与「加密保存」默认关闭；123 开放平台令牌仅留存当前会话内存，关闭后即清除。",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    if (docLoading) {
                        Spacer(Modifier.height(6.dp))
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            ContainedLoadingIndicator(modifier = Modifier.size(34.dp))
                            Text("正在读取文件信息…", style = MaterialTheme.typography.bodyMedium)
                            Spacer(Modifier.weight(1f))
                            TextButton(onClick = onCancelDocuments) { Text("取消") }
                        }
                    } else if (docError != null) {
                        Spacer(Modifier.height(4.dp))
                        Text(docError, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun QuickSourcesStrip(
    docLoading: Boolean,
    docError: String?,
    onOpenPanSheet: () -> Unit,
    onPickDocuments: () -> Unit,
    onCancelDocuments: () -> Unit,
) {
    Surface(
        color = MaterialTheme.colorScheme.surfaceContainerLow,
        shape = RoundedCornerShape(20.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text(
                text = "其他入口",
                style = MaterialTheme.typography.labelLarge,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                OutlinedButton(
                    onClick = onOpenPanSheet,
                    modifier = Modifier
                        .weight(1f)
                        .defaultMinSize(minHeight = 48.dp),
                ) {
                    Icon(Icons.Rounded.CloudQueue, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("连接 123 云盘")
                }
                OutlinedButton(
                    onClick = onPickDocuments,
                    modifier = Modifier
                        .weight(1f)
                        .defaultMinSize(minHeight = 48.dp),
                ) {
                    Icon(Icons.Rounded.FolderOpen, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("选择文件")
                }
            }
            if (docLoading) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    LoadingIndicator(modifier = Modifier.size(28.dp))
                    Text("正在读取文件信息…", style = MaterialTheme.typography.bodyMedium)
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = onCancelDocuments) { Text("取消") }
                }
            } else if (docError != null) {
                Text(docError, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun ParsedResultCard(
    item: LinkPlanner.Item,
    directOpts: DirectPickOptions?,
    biliState: BiliCardState?,
    dropboxState: AsyncPanelState?,
    onToggleDirectOption: (Int, Boolean?, Boolean?, Boolean?) -> Unit,
    onDownloadDirectSingle: (LinkPlanner.Item) -> Unit,
    onCancelDirectSeal: (Int) -> Unit,
    onDownloadDropbox: (LinkPlanner.Item) -> Unit,
    onCancelDropbox: (Int) -> Unit,
    onInspectBili: (LinkPlanner.Item) -> Unit,
    onCancelBili: (Int) -> Unit,
    onOpenBiliPartPicker: (Int) -> Unit,
    onOpenBiliMultiPicker: (Int) -> Unit,
    onConfirmBiliMulti: (Int) -> Unit,
    onCancelBiliBatch: (Int) -> Unit,
    onOpenBiliQualityPicker: (Int) -> Unit,
    onLoadBiliStream: (Int, app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, Int) -> Unit,
    onCancelBiliStream: (Int) -> Unit,
    onEnqueueBili: (app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, app.link.mobile.PublicMedia.Stream) -> Unit,
    onCopyCode: (String) -> Unit,
    onOpenShareUrl: (String) -> Unit,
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
            if (item.kind == LinkPlanner.Kind.ISSUE) {
                val err = if (item.code == "conflicting_password") {
                    "同一分享有多个提取码，请核对。"
                } else {
                    "未识别到有效链接。"
                }
                Text(
                    text = "第 ${item.line} 行 · $err",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.error,
                )
                return@Column
            }

            Text(
                text = "第 ${item.line} 行   ·   ${item.host}",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            when (item.kind) {
                LinkPlanner.Kind.BILI -> {
                    Text("B 站视频", style = MaterialTheme.typography.titleMedium)
                    BiliSection(
                        line = item.line,
                        state = biliState ?: BiliCardState(),
                        onInspect = { onInspectBili(item) },
                        onCancelInspect = { onCancelBili(item.line) },
                        onOpenPartPicker = { onOpenBiliPartPicker(item.line) },
                        onOpenMultiPicker = { onOpenBiliMultiPicker(item.line) },
                        onConfirmMulti = { onConfirmBiliMulti(item.line) },
                        onCancelMultiBatch = { onCancelBiliBatch(item.line) },
                        onOpenQualityPicker = { onOpenBiliQualityPicker(item.line) },
                        onRefreshStream = { v, p, q -> onLoadBiliStream(item.line, v, p, q) },
                        onCancelStream = { onCancelBiliStream(item.line) },
                        onEnqueue = onEnqueueBili,
                    )
                }

                LinkPlanner.Kind.DROPBOX_INVALID -> {
                    Text(
                        text = "请使用 Dropbox 的公开单文件分享链接。",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }

                LinkPlanner.Kind.DROPBOX_FILE -> {
                    Text(item.filename, style = MaterialTheme.typography.titleMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    when (val st = dropboxState ?: AsyncPanelState.Idle) {
                        AsyncPanelState.Idle -> {
                            FilledTonalButton(
                                onClick = { onDownloadDropbox(item) },
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .defaultMinSize(minHeight = 48.dp),
                            ) {
                                Text("下载 Dropbox 公开文件")
                            }
                        }
                        is AsyncPanelState.Loading -> {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                LoadingIndicator(modifier = Modifier.size(28.dp))
                                Text(st.label, style = MaterialTheme.typography.bodyMedium)
                                Spacer(Modifier.weight(1f))
                                TextButton(onClick = { onCancelDropbox(item.line) }) { Text("取消") }
                            }
                        }
                        is AsyncPanelState.Error -> {
                            Text(st.message, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.error)
                            OutlinedButton(
                                onClick = { onDownloadDropbox(item) },
                                modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                            ) { Text("重试") }
                        }
                    }
                }

                LinkPlanner.Kind.DIRECT_123, LinkPlanner.Kind.DIRECT_MEDIA -> {
                    val heading = if (item.kind == LinkPlanner.Kind.DIRECT_123) {
                        "123 云盘直链 · ${item.filename}"
                    } else {
                        item.filename
                    }
                    Text(
                        text = heading,
                        style = MaterialTheme.typography.titleMedium,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    val opts = directOpts ?: DirectPickOptions()
                    CheckOptionRow(
                        checked = opts.rememberSealed,
                        label = "加密保存此直链，重启后可继续",
                        onToggle = { onToggleDirectOption(item.line, null, null, it) },
                    )
                    AnimatedVisibility(visible = opts.rememberSealed) {
                        Text(
                            text = "仅保存在本机，完成或移除任务时清除。链接过期后仍需重新导入。",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(start = 12.dp, bottom = 4.dp),
                        )
                    }
                    CheckOptionRow(
                        checked = opts.wifiOnly,
                        label = "仅使用 Wi-Fi 下载此文件",
                        onToggle = { onToggleDirectOption(item.line, null, it, null) },
                    )
                    CheckOptionRow(
                        checked = opts.selected,
                        label = "加入批量选择",
                        onToggle = { onToggleDirectOption(item.line, it, null, null) },
                    )

                    if (opts.sealing) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            LoadingIndicator(modifier = Modifier.size(28.dp))
                            Text("正在加密直链…", style = MaterialTheme.typography.bodyMedium)
                            Spacer(Modifier.weight(1f))
                            TextButton(onClick = { onCancelDirectSeal(item.line) }) { Text("取消") }
                        }
                    } else {
                        if (opts.error != null) {
                            Text(opts.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
                        }
                        FilledTonalButton(
                            onClick = { onDownloadDirectSingle(item) },
                            modifier = Modifier
                                .fillMaxWidth()
                                .defaultMinSize(minHeight = 48.dp),
                        ) {
                            Text("下载到 Download / Link")
                        }
                    }
                }

                LinkPlanner.Kind.SHARE_HANDOFF -> {
                    val provider = when (item.source) {
                        "baidu" -> "百度网盘"
                        "quark" -> "夸克网盘"
                        else -> "123 云盘"
                    }
                    Text("$provider · 普通分享", style = MaterialTheme.typography.titleMedium)
                    Text(
                        text = "在官方页面选择文件。提取码需要时可单独复制。",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        if (item.password.isNotEmpty()) {
                            FilledTonalButton(
                                onClick = { onCopyCode(item.password) },
                                modifier = Modifier
                                    .weight(1f)
                                    .defaultMinSize(minHeight = 48.dp),
                            ) {
                                Icon(Icons.Rounded.ContentCopy, contentDescription = null, modifier = Modifier.size(18.dp))
                                Spacer(Modifier.width(6.dp))
                                Text("复制提取码")
                            }
                        }
                        Button(
                            onClick = { onOpenShareUrl(item.url) },
                            modifier = Modifier
                                .weight(1f)
                                .defaultMinSize(minHeight = 48.dp),
                        ) {
                            Icon(Icons.AutoMirrored.Rounded.OpenInNew, contentDescription = null, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("打开${provider}分享")
                        }
                    }
                }

                else -> {
                    val type = when (item.source) {
                        "baidu" -> "百度网盘"
                        "quark" -> "夸克网盘"
                        "pan123" -> "123 云盘"
                        "mega" -> "MEGA"
                        "pikpak" -> "PikPak"
                        else -> "网页或分享短链"
                    }
                    Text(
                        text = type + if (item.password.isEmpty()) "" else " · 含提取码",
                        style = MaterialTheme.typography.titleMedium,
                    )
                    Text(
                        text = "此类链接暂未接入下载引擎。",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
    }
}

@Composable
private fun CheckOptionRow(
    checked: Boolean,
    label: String,
    onToggle: (Boolean) -> Unit,
) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier
            .fillMaxWidth()
            .defaultMinSize(minHeight = 48.dp)
            .clickable { onToggle(!checked) },
    ) {
        Checkbox(
            checked = checked,
            onCheckedChange = onToggle,
        )
        Spacer(Modifier.width(4.dp))
        Text(
            text = label,
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurface,
        )
    }
}

@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
private fun BiliSection(
    line: Int,
    state: BiliCardState,
    onInspect: () -> Unit,
    onCancelInspect: () -> Unit,
    onOpenPartPicker: () -> Unit,
    onOpenMultiPicker: () -> Unit,
    onConfirmMulti: () -> Unit,
    onCancelMultiBatch: () -> Unit,
    onOpenQualityPicker: () -> Unit,
    onRefreshStream: (app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, Int) -> Unit,
    onCancelStream: () -> Unit,
    onEnqueue: (app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, app.link.mobile.PublicMedia.Stream) -> Unit,
) {
    if (state.loading) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            ContainedLoadingIndicator(modifier = Modifier.size(32.dp))
            Text("正在读取视频信息…", style = MaterialTheme.typography.bodyMedium)
            Spacer(Modifier.weight(1f))
            TextButton(onClick = onCancelInspect) { Text("取消") }
        }
        return
    }
    if (state.error != null) {
        Text(state.error, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.error)
        OutlinedButton(onClick = onInspect, modifier = Modifier.defaultMinSize(minHeight = 48.dp)) { Text("重试") }
        return
    }
    val video = state.video
    if (video == null) {
        FilledTonalButton(
            onClick = onInspect,
            modifier = Modifier
                .fillMaxWidth()
                .defaultMinSize(minHeight = 48.dp),
        ) {
            Text("读取分集与画质")
        }
        return
    }

    val part = video.parts[state.selectedPartIndex.coerceIn(video.parts.indices)]
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(video.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
        Text("共 ${video.parts.size} 集", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        OutlinedButton(
            onClick = onOpenPartPicker,
            modifier = Modifier
                .fillMaxWidth()
                .defaultMinSize(minHeight = 48.dp),
        ) {
            Text("选择分集  ·  $part", maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        val allCids = video.parts.map { it.cid }
        val pickedSummary = BiliMultiSelect.summary(state.checkedPartCids, allCids, allCids)
        if (state.batchBusy) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                LoadingIndicator(modifier = Modifier.size(24.dp))
                Text("正在核对并加入已选分集…", style = MaterialTheme.typography.bodyMedium)
                Spacer(Modifier.weight(1f))
                TextButton(onClick = onCancelMultiBatch) { Text("取消入队") }
            }
        }
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            OutlinedButton(
                enabled = !state.batchBusy,
                onClick = onOpenMultiPicker,
                modifier = Modifier
                    .weight(1f)
                    .defaultMinSize(minHeight = 48.dp),
            ) {
                Text(if (pickedSummary.selectedCount > 0) "多选分集 · ${pickedSummary.label()}" else "多选分集")
            }
            if (pickedSummary.selectedCount > 0) {
                Button(
                    enabled = !state.batchBusy,
                    onClick = onConfirmMulti,
                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                ) {
                    Text("下载已选 ${pickedSummary.selectedCount} 集")
                }
            }
        }
        val streamState = state.streamState
        when {
            streamState.loading -> {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    LoadingIndicator(modifier = Modifier.size(28.dp))
                    Text("正在读取 P${part.number} 的可用画质…", style = MaterialTheme.typography.bodyMedium)
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = onCancelStream) { Text("取消") }
                }
            }
            streamState.error != null -> {
                Text(streamState.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
                OutlinedButton(
                    onClick = { onRefreshStream(video, part, streamState.requestedQuality) },
                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                ) { Text("重试") }
            }
            streamState.stream != null -> {
                val stream = streamState.stream
                val quality = stream.choices[stream.quality] ?: "画质 ${stream.quality}"
                if (streamState.requestedQuality != 0 && stream.quality != streamState.requestedQuality) {
                    Text(
                        text = "所选画质不可用。站点实际返回 $quality，请确认后再下载。",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.error,
                    )
                }
                if (stream.choices.size > 1) {
                    OutlinedButton(
                        onClick = onOpenQualityPicker,
                        modifier = Modifier
                            .fillMaxWidth()
                            .defaultMinSize(minHeight = 48.dp),
                    ) {
                        Text("选择画质  ·  $quality")
                    }
                } else {
                    Text("仅提供 $quality", style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
                }
                if (stream.audio != null) {
                    Text(
                        text = "视频与音轨分别下载，完成后自动合并为 MP4。",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                val sizeStr = if (stream.size > 0) String.format(Locale.ROOT, " · %.1f MB", stream.size / 1048576.0) else ""
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Button(
                        onClick = { onEnqueue(video, part, stream) },
                        modifier = Modifier
                            .weight(1.4f)
                            .defaultMinSize(minHeight = 48.dp),
                    ) {
                        Text("下载 P${part.number} · $quality$sizeStr")
                    }
                    OutlinedButton(
                        onClick = { onRefreshStream(video, part, stream.quality) },
                        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                    ) {
                        Icon(Icons.Rounded.Refresh, contentDescription = "刷新下载地址", modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("刷新")
                    }
                }
            }
        }
    }
}
