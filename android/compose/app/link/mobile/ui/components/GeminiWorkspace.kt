package app.link.mobile

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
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
import androidx.compose.material.icons.automirrored.rounded.ArrowForward
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.CloudQueue
import androidx.compose.material.icons.rounded.ContentCopy
import androidx.compose.material.icons.rounded.ContentPasteGo
import androidx.compose.material.icons.rounded.FolderOpen
import androidx.compose.material.icons.rounded.PlayCircleOutline
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import app.link.mobile.AsyncPanelState
import app.link.mobile.BiliCardState
import app.link.mobile.DirectPickOptions
import app.link.mobile.LinkPlanner
import app.link.mobile.LinkUiState
import app.link.mobile.ui.components.LumaCoverImage
import app.link.mobile.ui.components.LumaHairline
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.components.LumaSectionHeader
import app.link.mobile.ui.components.lumaPressScale
import app.link.mobile.ui.theme.LumaMotion
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme
import java.util.Locale

@OptIn(ExperimentalLayoutApi::class)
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
    val p = LumaTheme.palette

    BoxWithConstraints(modifier = modifier.fillMaxSize()) {
        val compactHeight = maxHeight < 420.dp
        Column(modifier = Modifier.fillMaxSize()) {
        // Upper adaptive feed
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
                    compactHeight = compactHeight,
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
                    contentPadding = PaddingValues(horizontal = LumaSpace.Lg, vertical = 10.dp),
                    verticalArrangement = Arrangement.spacedBy(LumaSpace.Md),
                ) {
                    item(key = "summary_pill") {
                        Text(
                            text = uiState.summaryText,
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textSecondary,
                            modifier = Modifier.padding(horizontal = 4.dp, vertical = 2.dp),
                        )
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

        // Restrained docked batch bar
        AnimatedVisibility(
            visible = uiState.batchCount > 0,
            enter = fadeIn(tween(LumaMotion.StateMs, easing = LumaMotion.EaseOut)) + expandVertically(),
            exit = fadeOut(tween(110, easing = LumaMotion.EaseIn)) + shrinkVertically(),
        ) {
            Surface(
                color = p.surface,
                border = BorderStroke(0.5.dp, p.separator),
                shape = RoundedCornerShape(topStart = 20.dp, topEnd = 20.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(
                    modifier = Modifier.padding(horizontal = LumaSpace.Lg, vertical = 10.dp),
                    verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                ) {
                    val sel = uiState.selectedBatchCount
                    val total = uiState.batchCount
                    Text(
                        text = if (sel == 0) {
                            "已识别 $total 条可批量直链，勾选后可查看汇总。"
                        } else {
                            "已勾选 $sel / $total 条 · 确认前先汇总新增、重复与不可下载项。"
                        },
                        style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                        color = p.textSecondary,
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                    ) {
                        if (total > 1) {
                            OutlinedButton(
                                onClick = onToggleAllBatch,
                                shape = CircleShape,
                                border = BorderStroke(0.5.dp, p.separator),
                                modifier = Modifier
                                    .weight(1f)
                                    .defaultMinSize(minHeight = 46.dp),
                            ) {
                                Text(if (sel == total) "取消全选" else "全选", color = p.textPrimary)
                            }
                        }
                        Button(
                            onClick = onPrepareBatchSummary,
                            enabled = sel > 0,
                            shape = CircleShape,
                            modifier = Modifier
                                .weight(1.3f)
                                .defaultMinSize(minHeight = 46.dp),
                        ) {
                            Text(if (sel == 0) "查看汇总" else "查看汇总（$sel 项）")
                        }
                    }
                }
            }
        }

        // Clean Apple-restrained pill composer (matches desktop Luma V4 CommandDock)
        Surface(
            color = p.surface,
            shape = RoundedCornerShape(24.dp),
            border = BorderStroke(0.5.dp, p.chromeBorder),
            tonalElevation = 0.dp,
            shadowElevation = 0.dp,
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = LumaSpace.Lg, vertical = if (compactHeight) 2.dp else LumaSpace.Sm),
        ) {
            Column(
                modifier = Modifier.padding(
                    start = 12.dp,
                    end = 10.dp,
                    top = if (compactHeight) 0.dp else 4.dp,
                    bottom = if (compactHeight) 4.dp else 8.dp,
                ),
            ) {
                TextField(
                    value = uiState.inputText,
                    onValueChange = onInputChange,
                    placeholder = {
                        Text(
                            "粘贴分享文案或 HTTPS 直链",
                            style = MaterialTheme.typography.bodyLarge,
                            color = p.textMuted,
                        )
                    },
                    maxLines = if (compactHeight) 1 else if (uiState.plannedItems.isEmpty()) 4 else 2,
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
                        focusedTextColor = p.textPrimary,
                        unfocusedTextColor = p.textPrimary,
                        cursorColor = p.accent,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    TextButton(
                        onClick = {
                            keyboard?.hide()
                            focusManager.clearFocus()
                            onPasteAndIdentify()
                        },
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 8.dp),
                        modifier = Modifier.defaultMinSize(minHeight = 46.dp),
                    ) {
                        Icon(
                            Icons.Rounded.ContentPasteGo,
                            contentDescription = null,
                            tint = p.textSecondary,
                            modifier = Modifier.size(18.dp),
                        )
                        Spacer(Modifier.width(5.dp))
                        Text("粘贴识别", color = p.textPrimary)
                    }
                    if (uiState.inputText.isNotEmpty()) {
                        TextButton(
                            onClick = onClearInput,
                            contentPadding = PaddingValues(horizontal = 8.dp, vertical = 8.dp),
                            modifier = Modifier.defaultMinSize(minHeight = 46.dp),
                        ) {
                            Icon(
                                Icons.Rounded.Close,
                                contentDescription = null,
                                tint = p.textMuted,
                                modifier = Modifier.size(17.dp),
                            )
                            Spacer(Modifier.width(3.dp))
                            Text("清空", color = p.textMuted)
                        }
                    }
                    Spacer(Modifier.weight(1f))
                    Button(
                        onClick = {
                            keyboard?.hide()
                            focusManager.clearFocus()
                            onIdentify()
                        },
                        shape = CircleShape,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = MaterialTheme.colorScheme.primary,
                            contentColor = MaterialTheme.colorScheme.onPrimary,
                        ),
                        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 10.dp),
                        modifier = Modifier
                            .defaultMinSize(minHeight = 44.dp)
                            .lumaPressScale(),
                    ) {
                        Text("识别链接", fontWeight = FontWeight.Medium)
                        Spacer(Modifier.width(5.dp))
                        Icon(
                            Icons.AutoMirrored.Rounded.ArrowForward,
                            contentDescription = null,
                            modifier = Modifier.size(16.dp),
                        )
                    }
                }
            }
        }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun WorkspaceHeroEmpty(
    summaryText: String,
    docLoading: Boolean,
    docError: String?,
    compactHeight: Boolean = false,
    onPasteAndIdentify: () -> Unit,
    onOpenPanSheet: () -> Unit,
    onPickDocuments: () -> Unit,
    onCancelDocuments: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val p = LumaTheme.palette
    val fontScale = LocalDensity.current.fontScale
    LazyColumn(
        modifier = modifier,
        contentPadding = PaddingValues(
            horizontal = 20.dp,
            vertical = if (compactHeight) 8.dp else LumaSpace.Xl,
        ),
        verticalArrangement = Arrangement.spacedBy(LumaSpace.Lg),
    ) {
        item {
            Spacer(Modifier.height(LumaSpace.Sm))
            Text(
                text = "粘贴链接，开始下载",
                style = MaterialTheme.typography.headlineSmall,
                color = p.textPrimary,
            )
            Spacer(Modifier.height(LumaSpace.Sm))
            Text(
                text = summaryText,
                style = MaterialTheme.typography.bodyMedium,
                color = p.textSecondary,
            )
        }

        item {
            if (fontScale >= 1.2f) {
                FlowRow(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                    verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                ) {
                    HeroQuickChip("剪贴板", Icons.Rounded.ContentPasteGo, onPasteAndIdentify, horizontalPadding = 12.dp)
                    HeroQuickChip("123 云盘", Icons.Rounded.CloudQueue, onOpenPanSheet, horizontalPadding = 12.dp)
                    HeroQuickChip("文件", Icons.Rounded.FolderOpen, onPickDocuments, horizontalPadding = 12.dp)
                }
            } else {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                ) {
                    HeroQuickChip("剪贴板", Icons.Rounded.ContentPasteGo, onPasteAndIdentify, modifier = Modifier.weight(1f))
                    HeroQuickChip("123 云盘", Icons.Rounded.CloudQueue, onOpenPanSheet, modifier = Modifier.weight(1f))
                    HeroQuickChip("文件", Icons.Rounded.FolderOpen, onPickDocuments, modifier = Modifier.weight(1f))
                }
            }
        }

        item {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                LumaSectionHeader("隐私与默认策略")
                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                    Column(
                        modifier = Modifier.padding(LumaSpace.Lg),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Text(
                            text = "普通直链「仅 Wi-Fi」与「加密保存」默认关闭；123 开放平台令牌仅留存当前会话内存，关闭后即清除。",
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textSecondary,
                        )
                        if (docLoading) {
                            Spacer(Modifier.height(4.dp))
                            LumaHairline()
                            Spacer(Modifier.height(6.dp))
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                            ) {
                                CircularProgressIndicator(
                                    strokeWidth = 2.dp,
                                    color = p.accent,
                                    modifier = Modifier.size(18.dp),
                                )
                                Text("正在读取文件信息…", style = MaterialTheme.typography.bodySmall, color = p.textPrimary)
                                Spacer(Modifier.weight(1f))
                                TextButton(onClick = onCancelDocuments) { Text("取消", color = p.textSecondary) }
                            }
                        } else if (docError != null) {
                            Spacer(Modifier.height(4.dp))
                            Text(docError, color = p.danger, style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun HeroQuickChip(
    label: String,
    icon: ImageVector,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    horizontalPadding: Dp = 8.dp,
) {
    val p = LumaTheme.palette
    Surface(
        onClick = onClick,
        shape = CircleShape,
        color = p.surface,
        border = BorderStroke(0.5.dp, p.separator),
        modifier = modifier
            .defaultMinSize(minHeight = 46.dp)
            .lumaPressScale(),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = horizontalPadding, vertical = 12.dp),
            horizontalArrangement = Arrangement.Center,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(icon, contentDescription = null, tint = p.textPrimary, modifier = Modifier.size(16.dp))
            Spacer(Modifier.width(5.dp))
            Text(
                label,
                color = p.textPrimary,
                style = MaterialTheme.typography.labelLarge,
                maxLines = 1,
                softWrap = false,
            )
        }
    }
}

@Composable
private fun QuickSourcesStrip(
    docLoading: Boolean,
    docError: String?,
    onOpenPanSheet: () -> Unit,
    onPickDocuments: () -> Unit,
    onCancelDocuments: () -> Unit,
) {
    val p = LumaTheme.palette
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        LumaSectionHeader("其他入口")
        LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
            Column(
                modifier = Modifier.padding(LumaSpace.Md),
                verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                ) {
                    OutlinedButton(
                        onClick = onOpenPanSheet,
                        shape = CircleShape,
                        border = BorderStroke(0.5.dp, p.separator),
                        modifier = Modifier
                            .weight(1f)
                            .defaultMinSize(minHeight = 46.dp),
                    ) {
                        Icon(Icons.Rounded.CloudQueue, contentDescription = null, tint = p.textPrimary, modifier = Modifier.size(17.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("123 云盘", color = p.textPrimary)
                    }
                    OutlinedButton(
                        onClick = onPickDocuments,
                        shape = CircleShape,
                        border = BorderStroke(0.5.dp, p.separator),
                        modifier = Modifier
                            .weight(1f)
                            .defaultMinSize(minHeight = 46.dp),
                    ) {
                        Icon(Icons.Rounded.FolderOpen, contentDescription = null, tint = p.textPrimary, modifier = Modifier.size(17.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("选择文件", color = p.textPrimary)
                    }
                }
                if (docLoading) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        CircularProgressIndicator(strokeWidth = 2.dp, color = p.accent, modifier = Modifier.size(18.dp))
                        Text("正在读取文件信息…", style = MaterialTheme.typography.bodySmall, color = p.textPrimary)
                        Spacer(Modifier.weight(1f))
                        TextButton(onClick = onCancelDocuments) { Text("取消", color = p.textSecondary) }
                    }
                } else if (docError != null) {
                    Text(docError, color = p.danger, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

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
    val p = LumaTheme.palette
    LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
        Column(
            modifier = Modifier.padding(LumaSpace.Lg),
            verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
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
                    color = p.danger,
                )
                return@Column
            }

            Text(
                text = "第 ${item.line} 行 · ${item.host}",
                style = MaterialTheme.typography.labelSmall,
                color = p.textMuted,
            )

            when (item.kind) {
                LinkPlanner.Kind.BILI -> {
                    Text("B 站视频", style = MaterialTheme.typography.titleMedium, color = p.textPrimary)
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
                        onRefreshStream = { v, pt, q -> onLoadBiliStream(item.line, v, pt, q) },
                        onCancelStream = { onCancelBiliStream(item.line) },
                        onEnqueue = onEnqueueBili,
                    )
                }

                LinkPlanner.Kind.DROPBOX_INVALID -> {
                    Text(
                        text = "请使用 Dropbox 的公开单文件分享链接。",
                        style = MaterialTheme.typography.bodyMedium,
                        color = p.textSecondary,
                    )
                }

                LinkPlanner.Kind.DROPBOX_FILE -> {
                    Text(
                        item.filename,
                        style = MaterialTheme.typography.titleMedium,
                        color = p.textPrimary,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    when (val st = dropboxState ?: AsyncPanelState.Idle) {
                        AsyncPanelState.Idle -> {
                            Button(
                                onClick = { onDownloadDropbox(item) },
                                shape = CircleShape,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .defaultMinSize(minHeight = 46.dp),
                            ) {
                                Text("下载 Dropbox 公开文件")
                            }
                        }
                        is AsyncPanelState.Loading -> {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                CircularProgressIndicator(strokeWidth = 2.dp, color = p.accent, modifier = Modifier.size(18.dp))
                                Text(st.label, style = MaterialTheme.typography.bodyMedium, color = p.textPrimary)
                                Spacer(Modifier.weight(1f))
                                TextButton(onClick = { onCancelDropbox(item.line) }) { Text("取消", color = p.textSecondary) }
                            }
                        }
                        is AsyncPanelState.Error -> {
                            Text(st.message, style = MaterialTheme.typography.bodySmall, color = p.danger)
                            OutlinedButton(
                                onClick = { onDownloadDropbox(item) },
                                shape = CircleShape,
                                border = BorderStroke(0.5.dp, p.separator),
                                modifier = Modifier.defaultMinSize(minHeight = 46.dp),
                            ) { Text("重试", color = p.textPrimary) }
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
                        color = p.textPrimary,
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
                            color = p.textMuted,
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
                            CircularProgressIndicator(strokeWidth = 2.dp, color = p.accent, modifier = Modifier.size(18.dp))
                            Text("正在加密直链…", style = MaterialTheme.typography.bodyMedium, color = p.textPrimary)
                            Spacer(Modifier.weight(1f))
                            TextButton(onClick = { onCancelDirectSeal(item.line) }) { Text("取消", color = p.textSecondary) }
                        }
                    } else {
                        if (opts.error != null) {
                            Text(opts.error, color = p.danger, style = MaterialTheme.typography.bodySmall)
                        }
                        Button(
                            onClick = { onDownloadDirectSingle(item) },
                            shape = CircleShape,
                            modifier = Modifier
                                .fillMaxWidth()
                                .defaultMinSize(minHeight = 46.dp),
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
                    Text("$provider · 普通分享", style = MaterialTheme.typography.titleMedium, color = p.textPrimary)
                    Text(
                        text = "在官方页面选择文件。提取码需要时可单独复制。",
                        style = MaterialTheme.typography.bodySmall,
                        color = p.textSecondary,
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                    ) {
                        if (item.password.isNotEmpty()) {
                            OutlinedButton(
                                onClick = { onCopyCode(item.password) },
                                shape = CircleShape,
                                border = BorderStroke(0.5.dp, p.separator),
                                modifier = Modifier
                                    .weight(1f)
                                    .defaultMinSize(minHeight = 46.dp),
                            ) {
                                Icon(Icons.Rounded.ContentCopy, contentDescription = null, tint = p.textPrimary, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(6.dp))
                                Text("复制提取码", color = p.textPrimary)
                            }
                        }
                        Button(
                            onClick = { onOpenShareUrl(item.url) },
                            shape = CircleShape,
                            modifier = Modifier
                                .weight(1f)
                                .defaultMinSize(minHeight = 46.dp),
                        ) {
                            Icon(Icons.AutoMirrored.Rounded.OpenInNew, contentDescription = null, modifier = Modifier.size(16.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("打开${provider}")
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
                        color = p.textPrimary,
                    )
                    Text(
                        text = "此类链接暂未接入下载引擎。",
                        style = MaterialTheme.typography.bodySmall,
                        color = p.textSecondary,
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
    val p = LumaTheme.palette
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier
            .fillMaxWidth()
            .defaultMinSize(minHeight = 44.dp)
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
            color = p.textPrimary,
        )
    }
}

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
    val p = LumaTheme.palette
    if (state.loading) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            CircularProgressIndicator(strokeWidth = 2.dp, color = p.accent, modifier = Modifier.size(18.dp))
            Text("正在读取视频信息…", style = MaterialTheme.typography.bodyMedium, color = p.textPrimary)
            Spacer(Modifier.weight(1f))
            TextButton(onClick = onCancelInspect) { Text("取消", color = p.textSecondary) }
        }
        return
    }
    if (state.error != null) {
        Text(state.error, style = MaterialTheme.typography.bodySmall, color = p.danger)
        OutlinedButton(
            onClick = onInspect,
            shape = CircleShape,
            border = BorderStroke(0.5.dp, p.separator),
            modifier = Modifier.defaultMinSize(minHeight = 44.dp),
        ) { Text("重试", color = p.textPrimary) }
        return
    }
    val video = state.video
    if (video == null) {
        OutlinedButton(
            onClick = onInspect,
            shape = CircleShape,
            border = BorderStroke(0.5.dp, p.separator),
            modifier = Modifier
                .fillMaxWidth()
                .defaultMinSize(minHeight = 46.dp),
        ) {
            Text("读取分集与画质", color = p.textPrimary)
        }
        return
    }

    val part = video.parts[state.selectedPartIndex.coerceIn(video.parts.indices)]
    val durationLabel = if (video.durationSec > 0) {
        val total = video.durationSec
        val h = total / 3600
        val m = (total % 3600) / 60
        val s = total % 60
        if (h > 0) String.format(Locale.ROOT, "%d:%02d:%02d", h, m, s)
        else String.format(Locale.ROOT, "%02d:%02d", m, s)
    } else ""

    Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
        if (video.coverUrl.isNotEmpty()) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .aspectRatio(16f / 9f)
                    .clip(RoundedCornerShape(14.dp)),
            ) {
                LumaCoverImage(
                    url = video.coverUrl,
                    contentDescription = video.title,
                    placeholderIcon = Icons.Rounded.PlayCircleOutline,
                    referer = "https://www.bilibili.com/",
                    modifier = Modifier.fillMaxSize(),
                )
                if (durationLabel.isNotEmpty()) {
                    Surface(
                        color = Color(0xBF000000),
                        shape = RoundedCornerShape(6.dp),
                        modifier = Modifier
                            .align(Alignment.BottomEnd)
                            .padding(8.dp),
                    ) {
                        Text(
                            text = durationLabel,
                            color = Color.White,
                            style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                        )
                    }
                }
            }
        }
        Text(video.title, style = MaterialTheme.typography.titleMedium, color = p.textPrimary)
        val metaParts = buildList {
            if (video.author.isNotEmpty()) add("UP 主：${video.author}")
            add("共 ${video.parts.size} 集")
            if (durationLabel.isNotEmpty() && video.coverUrl.isEmpty()) add(durationLabel)
        }
        Text(metaParts.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
        OutlinedButton(
            onClick = onOpenPartPicker,
            shape = CircleShape,
            border = BorderStroke(0.5.dp, p.separator),
            modifier = Modifier
                .fillMaxWidth()
                .defaultMinSize(minHeight = 46.dp),
        ) {
            Text("选择分集 · $part", color = p.textPrimary, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        val allCids = video.parts.map { it.cid }
        val pickedSummary = BiliMultiSelect.summary(state.checkedPartCids, allCids, allCids)
        if (state.batchBusy) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                CircularProgressIndicator(strokeWidth = 2.dp, color = p.accent, modifier = Modifier.size(18.dp))
                Text("正在核对并加入已选分集…", style = MaterialTheme.typography.bodySmall, color = p.textPrimary)
                Spacer(Modifier.weight(1f))
                TextButton(onClick = onCancelMultiBatch) { Text("取消入队", color = p.textSecondary) }
            }
        }
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            OutlinedButton(
                enabled = !state.batchBusy,
                onClick = onOpenMultiPicker,
                shape = CircleShape,
                border = BorderStroke(0.5.dp, p.separator),
                modifier = Modifier
                    .weight(1f)
                    .defaultMinSize(minHeight = 46.dp),
            ) {
                Text(
                    if (pickedSummary.selectedCount > 0) "多选分集 · ${pickedSummary.label()}" else "多选分集",
                    color = p.textPrimary,
                )
            }
            if (pickedSummary.selectedCount > 0) {
                Button(
                    enabled = !state.batchBusy,
                    onClick = onConfirmMulti,
                    shape = CircleShape,
                    modifier = Modifier.defaultMinSize(minHeight = 46.dp),
                ) {
                    Text("下载 ${pickedSummary.selectedCount} 集")
                }
            }
        }
        val streamState = state.streamState
        when {
            streamState.loading -> {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    CircularProgressIndicator(strokeWidth = 2.dp, color = p.accent, modifier = Modifier.size(18.dp))
                    Text("正在读取 P${part.number} 的可用画质…", style = MaterialTheme.typography.bodySmall, color = p.textPrimary)
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = onCancelStream) { Text("取消", color = p.textSecondary) }
                }
            }
            streamState.error != null -> {
                Text(streamState.error, color = p.danger, style = MaterialTheme.typography.bodySmall)
                OutlinedButton(
                    onClick = { onRefreshStream(video, part, streamState.requestedQuality) },
                    shape = CircleShape,
                    border = BorderStroke(0.5.dp, p.separator),
                    modifier = Modifier.defaultMinSize(minHeight = 44.dp),
                ) { Text("重试", color = p.textPrimary) }
            }
            streamState.stream != null -> {
                val stream = streamState.stream
                val quality = stream.choices[stream.quality] ?: "画质 ${stream.quality}"
                if (streamState.requestedQuality != 0 && stream.quality != streamState.requestedQuality) {
                    Text(
                        text = "所选画质不可用。站点实际返回 $quality，请确认后再下载。",
                        style = MaterialTheme.typography.bodySmall,
                        color = p.warning,
                    )
                }
                if (stream.choices.size > 1) {
                    OutlinedButton(
                        onClick = onOpenQualityPicker,
                        shape = CircleShape,
                        border = BorderStroke(0.5.dp, p.separator),
                        modifier = Modifier
                            .fillMaxWidth()
                            .defaultMinSize(minHeight = 46.dp),
                    ) {
                        Text("选择画质 · $quality", color = p.textPrimary)
                    }
                } else {
                    Text("仅提供 $quality", style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                }
                if (stream.audio != null) {
                    Text(
                        text = "视频与音轨分别下载，完成后自动合并为 MP4。",
                        style = MaterialTheme.typography.labelSmall,
                        color = p.textMuted,
                    )
                }
                val sizeStr = if (stream.size > 0) String.format(Locale.ROOT, " · %.1f MB", stream.size / 1048576.0) else ""
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                ) {
                    Button(
                        onClick = { onEnqueue(video, part, stream) },
                        shape = CircleShape,
                        modifier = Modifier
                            .weight(1.4f)
                            .defaultMinSize(minHeight = 46.dp),
                    ) {
                        Text("下载 P${part.number} · $quality$sizeStr")
                    }
                    OutlinedButton(
                        onClick = { onRefreshStream(video, part, stream.quality) },
                        shape = CircleShape,
                        border = BorderStroke(0.5.dp, p.separator),
                        modifier = Modifier.defaultMinSize(minHeight = 46.dp),
                    ) {
                        Icon(Icons.Rounded.Refresh, contentDescription = "刷新下载地址", tint = p.textPrimary, modifier = Modifier.size(17.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("刷新", color = p.textPrimary)
                    }
                }
            }
        }
    }
}
