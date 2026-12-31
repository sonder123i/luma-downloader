package app.link.mobile

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.rounded.CloudQueue
import androidx.compose.material.icons.rounded.ContentCopy
import androidx.compose.material.icons.rounded.FolderOpen
import androidx.compose.material.icons.rounded.PlayCircleOutline
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TextField
import androidx.compose.runtime.Composable
import androidx.compose.runtime.*
import kotlinx.coroutines.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.AsyncPanelState
import app.link.mobile.BiliCardState
import app.link.mobile.BiliListCardState
import app.link.mobile.BiliOpusCardState
import app.link.mobile.CnCardState
import app.link.mobile.CnMediaModels
import app.link.mobile.CnMediaParser
import app.link.mobile.CnSeriesCardState
import app.link.mobile.DirectPickOptions
import app.link.mobile.LinkPlanner
import app.link.mobile.LinkUiState
import app.link.mobile.ui.components.LumaCoverImage
import app.link.mobile.ui.components.LumaHairline
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.components.BiliListSection
import app.link.mobile.ui.components.BiliOpusSection
import app.link.mobile.ui.components.CnSeriesSection
import app.link.mobile.ui.components.LumaSectionHeader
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
    onBiliWifi: (Int, Boolean) -> Unit,
    onBiliPart: (Int, Int) -> Unit,
    onEnqueueBili: (app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, app.link.mobile.PublicMedia.Stream) -> Unit,
    onBiliAttachment: (PublicMedia.Video, PublicMedia.Part, RecoveryPlan.Kind?) -> Unit,
    onEnqueueBiliAudio: (app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, app.link.mobile.PublicMedia.Stream) -> Unit,
    onEnqueueWeb: (WebStreams.Choice, Boolean) -> Unit,
    onInspectCnMedia: (LinkPlanner.Item) -> Unit,
    onCancelCnMedia: (Int) -> Unit,
    onToggleCnItem: (Int, String) -> Unit,
    onCnMissing: (Int, CnMediaModels.Post) -> Unit,
    onCnGroup: (Int, CnMediaModels.Post, CnMediaModels.MediaKind?) -> Unit,
    onSelectAllCnItems: (Int) -> Unit,
    onClearAllCnItems: (Int) -> Unit,
    onPreviewCnItem: (Int, CnMediaModels.MediaItem?) -> Unit,
    onToggleCnWifiOnly: (Int, Boolean) -> Unit,
    onEnqueueCnMedia: (Int) -> Unit,
    onCopyCode: (String) -> Unit,
    onOpenShareUrl: (String) -> Unit,
    onOpenPanSheet: () -> Unit,
    onPickDocuments: () -> Unit,
    onCancelDocuments: () -> Unit,
    modifier: Modifier = Modifier,
    onInspectBiliList: (LinkPlanner.Item) -> Unit,
    onCancelBiliList: (Int) -> Unit,
    onToggleBiliListItem: (Int, String) -> Unit,
    onSelectBiliListVisible: (Int, List<String>, Boolean) -> Unit,
    onExpandArchive: (Int, String) -> Unit,
    onSetBiliListOutput: (Int, ListOutput) -> Unit,
    onSetBiliListQuality: (Int, Int) -> Unit,
    onSetBiliListWifi: (Int, Boolean) -> Unit,
    onEnqueueBiliList: (Int) -> Unit,
    onInspectBiliOpus: (LinkPlanner.Item) -> Unit,
    onCancelBiliOpus: (Int) -> Unit,
    onToggleBiliOpusItem: (Int, String) -> Unit,
    onSelectBiliOpusAll: (Int, Boolean) -> Unit,
    onBiliOpusIncludeLive: (Int, Boolean) -> Unit,
    onBiliOpusWifi: (Int, Boolean) -> Unit,
    onEnqueueBiliOpus: (Int) -> Unit,
    onToggleCnSeriesEpisode: (Int, String) -> Unit,
    onCancelCnSeries: (Int) -> Unit,
    onSelectAllCnSeries: (Int, Boolean) -> Unit,
    onResolveCnSeries: (Int) -> Unit,
    onMissingCnSeries: (Int) -> Unit,
    onClearCnSeriesResolved: (Int) -> Unit,
    onToggleCnSeriesResolvedItem: (Int, String, String) -> Unit,
    onCnSeriesWifi: (Int, Boolean) -> Unit,
    onEnqueueCnSeries: (Int) -> Unit,
) {
    var editing by remember(uiState.plannedItems) { mutableStateOf(false) }
    val showHome = editing || uiState.plannedItems.isEmpty()
    androidx.activity.compose.BackHandler(enabled = editing) { editing = false }
    val p = LumaTheme.palette
    var batchMode by remember(uiState.plannedItems) { mutableStateOf(uiState.batchCount > 1) }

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
            if (showHome) {
                PrismHome(
                    uiState, Modifier.widthIn(max = 640.dp).fillMaxSize(),
                    pan = onOpenPanSheet, pick = onPickDocuments, cancel = onCancelDocuments,
                ) {
                    PrismInput(uiState, compactHeight, onInputChange, onClearInput, onPasteAndIdentify,
                        { editing = false; onIdentify() }, focusOnEntry = editing)
                }
            } else {
                val reveal = remember { androidx.compose.animation.core.Animatable(0f) }
                LaunchedEffect(Unit) { reveal.animateTo(1f, tween(260, easing = LumaMotion.EaseOut)) }
                val list = androidx.compose.foundation.lazy.rememberLazyListState()
                LaunchedEffect(uiState.plannedItems) { list.scrollToItem(0) }
                LazyColumn(
                    state = list,
                    modifier = Modifier
                        .widthIn(max = 720.dp)
                        .fillMaxSize()
                        .graphicsLayer {
                            alpha = reveal.value
                            translationY = (1f - reveal.value) * 18.dp.toPx()
                        },
                    contentPadding = PaddingValues(horizontal = LumaSpace.Lg, vertical = 10.dp),
                    verticalArrangement = Arrangement.spacedBy(LumaSpace.Md),
                ) {
                    item(key = "summary_pill") {
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween) {
                            Text(if (uiState.plannedItems.all { it.kind == LinkPlanner.Kind.ISSUE }) "检查链接" else "确认下载",
                                style = MaterialTheme.typography.headlineSmall,
                                color = p.textPrimary, modifier = Modifier.padding(start = 4.dp))
                            if (uiState.batchCount == 1) {
                                TextButton(onClick = { batchMode = !batchMode }) {
                                    Text(if (batchMode) "退出批量" else "批量选择")
                                }
                            }
                        }
                        if (batchMode && compactHeight) {
                            Row {
                                TextButton(onClick = onToggleAllBatch) {
                                    Text(if (uiState.selectedBatchCount == uiState.batchCount) "取消全选" else "全选")
                                }
                                TextButton(onClick = onPrepareBatchSummary, enabled = uiState.selectedBatchCount > 0) {
                                    Text("查看汇总（${uiState.selectedBatchCount} 项）")
                                }
                            }
                        }
                        Text(
                            text = uiState.summaryText,
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textSecondary,
                            modifier = Modifier.padding(horizontal = 4.dp, vertical = 2.dp),
                        )
                    }

                    items(
                        items = uiState.plannedItems,
                        key = { it.cardId },
                    ) { item ->
                        ParsedResultCard(
                            item = item,
                            multipleDirect = batchMode,
                            importPlaylist = if (uiState.inputText.trim() == item.url) { links ->
                                onInputChange(links)
                                onIdentify()
                            } else null,
                            directOpts = uiState.directOptions[item.cardId],
                            biliState = uiState.biliStates[item.cardId],
                            cnState = uiState.cnStates[item.cardId],
                            cnSeriesState = uiState.cnSeriesStates[item.cardId],
                            biliListState = uiState.biliListStates[item.cardId],
                            biliOpusState = uiState.biliOpusStates[item.cardId],
                            dropboxState = uiState.dropboxStates[item.cardId],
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
                            onBiliAttachment = onBiliAttachment,
                            onEnqueueBiliAudio = onEnqueueBiliAudio,
                            onBiliWifi = onBiliWifi,
                            onBiliPart = onBiliPart,
                            onEnqueueWeb = onEnqueueWeb,
                            onInspectCnMedia = onInspectCnMedia,
                            onCancelCnMedia = onCancelCnMedia,
                            onToggleCnItem = onToggleCnItem,
                            onCnMissing = onCnMissing,
                            onCnGroup = onCnGroup,
                            onSelectAllCnItems = onSelectAllCnItems,
                            onClearAllCnItems = onClearAllCnItems,
                            onPreviewCnItem = onPreviewCnItem,
                            onToggleCnWifiOnly = onToggleCnWifiOnly,
                            onEnqueueCnMedia = onEnqueueCnMedia,
                            onInspectBiliList = onInspectBiliList,
                            onCancelBiliList = onCancelBiliList,
                            onToggleBiliListItem = onToggleBiliListItem,
                            onSelectBiliListVisible = onSelectBiliListVisible,
                            onExpandArchive = onExpandArchive,
                            onSetBiliListOutput = onSetBiliListOutput,
                            onSetBiliListQuality = onSetBiliListQuality,
                            onSetBiliListWifi = onSetBiliListWifi,
                            onEnqueueBiliList = onEnqueueBiliList,
                            onInspectBiliOpus = onInspectBiliOpus,
                            onCancelBiliOpus = onCancelBiliOpus,
                            onToggleBiliOpusItem = onToggleBiliOpusItem,
                            onSelectBiliOpusAll = onSelectBiliOpusAll,
                            onBiliOpusIncludeLive = onBiliOpusIncludeLive,
                            onBiliOpusWifi = onBiliOpusWifi,
                            onEnqueueBiliOpus = onEnqueueBiliOpus,
                            onToggleCnSeriesEpisode = onToggleCnSeriesEpisode,
                            onCancelCnSeries = onCancelCnSeries,
                            onSelectAllCnSeries = onSelectAllCnSeries,
                            onResolveCnSeries = onResolveCnSeries,
                            onMissingCnSeries = onMissingCnSeries,
                            onClearCnSeriesResolved = onClearCnSeriesResolved,
                            onToggleCnSeriesResolvedItem = onToggleCnSeriesResolvedItem,
                            onCnSeriesWifi = onCnSeriesWifi,
                            onEnqueueCnSeries = onEnqueueCnSeries,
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
            visible = batchMode && !compactHeight && !showHome,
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

        if (!showHome) {
            EditLinkBar(uiState.plannedItems.size, onClearInput) { editing = true }
        }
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
internal fun ParsedResultCard(
    item: LinkPlanner.Item,
    multipleDirect: Boolean,
    importPlaylist: ((String) -> Unit)?,
    directOpts: DirectPickOptions?,
    biliState: BiliCardState?,
    cnState: CnCardState?,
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
    onBiliWifi: (Int, Boolean) -> Unit,
    onBiliPart: (Int, Int) -> Unit,
    onEnqueueBili: (app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, app.link.mobile.PublicMedia.Stream) -> Unit,
    onBiliAttachment: (PublicMedia.Video, PublicMedia.Part, RecoveryPlan.Kind?) -> Unit,
    onEnqueueBiliAudio: (app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, app.link.mobile.PublicMedia.Stream) -> Unit,
    onEnqueueWeb: (WebStreams.Choice, Boolean) -> Unit,
    onInspectCnMedia: (LinkPlanner.Item) -> Unit,
    onCancelCnMedia: (Int) -> Unit,
    onToggleCnItem: (Int, String) -> Unit,
    onCnMissing: (Int, CnMediaModels.Post) -> Unit,
    onCnGroup: (Int, CnMediaModels.Post, CnMediaModels.MediaKind?) -> Unit,
    onSelectAllCnItems: (Int) -> Unit,
    onClearAllCnItems: (Int) -> Unit,
    onPreviewCnItem: (Int, CnMediaModels.MediaItem?) -> Unit,
    onToggleCnWifiOnly: (Int, Boolean) -> Unit,
    onEnqueueCnMedia: (Int) -> Unit,
    onCopyCode: (String) -> Unit,
    onOpenShareUrl: (String) -> Unit,
    cnSeriesState: CnSeriesCardState?,
    biliListState: BiliListCardState?,
    biliOpusState: BiliOpusCardState?,
    onInspectBiliList: (LinkPlanner.Item) -> Unit,
    onCancelBiliList: (Int) -> Unit,
    onToggleBiliListItem: (Int, String) -> Unit,
    onSelectBiliListVisible: (Int, List<String>, Boolean) -> Unit,
    onExpandArchive: (Int, String) -> Unit,
    onSetBiliListOutput: (Int, ListOutput) -> Unit,
    onSetBiliListQuality: (Int, Int) -> Unit,
    onSetBiliListWifi: (Int, Boolean) -> Unit,
    onEnqueueBiliList: (Int) -> Unit,
    onInspectBiliOpus: (LinkPlanner.Item) -> Unit,
    onCancelBiliOpus: (Int) -> Unit,
    onToggleBiliOpusItem: (Int, String) -> Unit,
    onSelectBiliOpusAll: (Int, Boolean) -> Unit,
    onBiliOpusIncludeLive: (Int, Boolean) -> Unit,
    onBiliOpusWifi: (Int, Boolean) -> Unit,
    onEnqueueBiliOpus: (Int) -> Unit,
    onToggleCnSeriesEpisode: (Int, String) -> Unit,
    onCancelCnSeries: (Int) -> Unit,
    onSelectAllCnSeries: (Int, Boolean) -> Unit,
    onResolveCnSeries: (Int) -> Unit,
    onMissingCnSeries: (Int) -> Unit,
    onClearCnSeriesResolved: (Int) -> Unit,
    onToggleCnSeriesResolvedItem: (Int, String, String) -> Unit,
    onCnSeriesWifi: (Int, Boolean) -> Unit,
    onEnqueueCnSeries: (Int) -> Unit,
) {
    val p = LumaTheme.palette
    LumaInsetGroup(cornerRadius = 25.dp, containerColor = p.surface) {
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

            if (item.kind != LinkPlanner.Kind.BILI && item.kind != LinkPlanner.Kind.CN_MEDIA &&
                item.kind != LinkPlanner.Kind.BILI_LIST && item.kind != LinkPlanner.Kind.BILI_OPUS &&
                (!item.batchable || multipleDirect)) Text(
                text = "第 ${item.line} 行   /   ${item.host}",
                style = MaterialTheme.typography.labelSmall,
                color = p.accent,
            )

            if (cnState?.error != null || cnSeriesState?.error != null || biliState?.error != null ||
                biliState?.streamState?.error != null || biliListState?.error != null || biliOpusState?.error != null) {
                val accountContext = androidx.compose.ui.platform.LocalContext.current
                TextButton(onClick = {
                    accountContext.startActivity(android.content.Intent(accountContext, AccountsActivity::class.java))
                }) { Text("需要登录？前往账号与授权") }
            }

            when (item.kind) {
                LinkPlanner.Kind.CN_MEDIA -> {
                    if (cnSeriesState != null) {
                        CnSeriesSection(
                            cardId = item.cardId, state = cnSeriesState,
                            onRetry = { onInspectCnMedia(item) },
                            onCancel = { onCancelCnSeries(item.cardId) },
                            onToggleEpisode = { ep -> onToggleCnSeriesEpisode(item.cardId, ep) },
                            onSelectAll = { all -> onSelectAllCnSeries(item.cardId, all) },
                            onResolve = { onResolveCnSeries(item.cardId) },
                            onMissing = { onMissingCnSeries(item.cardId) },
                            onClearResolved = { onClearCnSeriesResolved(item.cardId) },
                            onToggleResolvedItem = { vid, sel -> onToggleCnSeriesResolvedItem(item.cardId, vid, sel) },
                            onWifi = { w -> onCnSeriesWifi(item.cardId, w) },
                            onEnqueue = { onEnqueueCnSeries(item.cardId) },
                        )
                    } else {
                        val siteLabel = when (item.source) {
                            "douyin" -> "抖音"
                            "xiaohongshu" -> "小红书"
                            "kuaishou" -> "快手"
                            else -> "国内平台"
                        }
                        CnMediaSection(
                            line = item.cardId,
                            siteLabel = siteLabel,
                            state = cnState ?: CnCardState(),
                            onInspect = { onInspectCnMedia(item) },
                            onCancelInspect = { onCancelCnMedia(item.cardId) },
                            onToggleItem = { sel -> onToggleCnItem(item.cardId, sel) },
                            onMissing = { post -> onCnMissing(item.cardId, post) },
                            onGroup = { post, kind -> onCnGroup(item.cardId, post, kind) },
                            onSelectAll = { onSelectAllCnItems(item.cardId) },
                            onClearAll = { onClearAllCnItems(item.cardId) },
                            onPreviewItem = { media -> onPreviewCnItem(item.cardId, media) },
                            onToggleWifiOnly = { checked -> onToggleCnWifiOnly(item.cardId, checked) },
                            onEnqueue = { onEnqueueCnMedia(item.cardId) },
                        )
                    }
                }

                LinkPlanner.Kind.BILI, LinkPlanner.Kind.BILI_LIST -> {
                    if (biliOpusState != null) {
                        BiliOpusSection(
                            cardId = item.cardId, state = biliOpusState,
                            onRetry = { onInspectBiliList(item) },
                            onCancel = { onCancelBiliOpus(item.cardId) },
                            onToggleItem = { id -> onToggleBiliOpusItem(item.cardId, id) },
                            onSelectAll = { all -> onSelectBiliOpusAll(item.cardId, all) },
                            onIncludeLive = { v -> onBiliOpusIncludeLive(item.cardId, v) },
                            onWifi = { w -> onBiliOpusWifi(item.cardId, w) },
                            onEnqueue = { onEnqueueBiliOpus(item.cardId) },
                        )
                        return@Column
                    }
                    if (biliListState != null || item.kind == LinkPlanner.Kind.BILI_LIST && biliState == null) {
                        BiliListSection(
                            cardId = item.cardId,
                            state = biliListState ?: BiliListCardState(),
                            onRetry = { onInspectBiliList(item) },
                            onCancel = { onCancelBiliList(item.cardId) },
                            onToggle = { key -> onToggleBiliListItem(item.cardId, key) },
                            onSelectVisible = { keys, sel -> onSelectBiliListVisible(item.cardId, keys, sel) },
                            onExpand = { onExpandArchive(item.cardId, it) },
                            onOutput = { onSetBiliListOutput(item.cardId, it) },
                            onQuality = { q -> onSetBiliListQuality(item.cardId, q) },
                            onWifi = { w -> onSetBiliListWifi(item.cardId, w) },
                            onEnqueue = { onEnqueueBiliList(item.cardId) },
                        )
                        return@Column
                    }
                    BiliSection(
                        line = item.cardId,
                        state = biliState ?: BiliCardState(),
                        onInspect = { onInspectBili(item) },
                        onCancelInspect = { onCancelBili(item.cardId) },
                        onOpenPartPicker = { onOpenBiliPartPicker(item.cardId) },
                        onPart = { onBiliPart(item.cardId, it) },
                        onOpenMultiPicker = { onOpenBiliMultiPicker(item.cardId) },
                        onConfirmMulti = { onConfirmBiliMulti(item.cardId) },
                        onCancelMultiBatch = { onCancelBiliBatch(item.cardId) },
                        onOpenQualityPicker = { onOpenBiliQualityPicker(item.cardId) },
                        onRefreshStream = { v, pt, q -> onLoadBiliStream(item.cardId, v, pt, q) },
                        onCancelStream = { onCancelBiliStream(item.cardId) },
                        onEnqueue = onEnqueueBili,
                        onBiliAttachment = onBiliAttachment,
                        onEnqueueAudio = onEnqueueBiliAudio,
                        onWifi = { onBiliWifi(item.cardId, it) },
                    )
                }

                LinkPlanner.Kind.BILI_OPUS -> {
                    BiliOpusSection(
                        cardId = item.cardId,
                        state = biliOpusState ?: BiliOpusCardState(),
                        onRetry = { onInspectBiliOpus(item) },
                        onCancel = { onCancelBiliOpus(item.cardId) },
                        onToggleItem = { id -> onToggleBiliOpusItem(item.cardId, id) },
                        onSelectAll = { all -> onSelectBiliOpusAll(item.cardId, all) },
                        onIncludeLive = { v -> onBiliOpusIncludeLive(item.cardId, v) },
                        onWifi = { w -> onBiliOpusWifi(item.cardId, w) },
                        onEnqueue = { onEnqueueBiliOpus(item.cardId) },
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
                                TextButton(onClick = { onCancelDropbox(item.cardId) }) { Text("取消", color = p.textSecondary) }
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
                    FileIdentity(heading, if (multipleDirect) "直链文件" else item.host)
                    LumaHairline()
                    val opts = directOpts ?: DirectPickOptions()
                    TransferPreference("加密保存直链，重启后可继续", opts.rememberSealed) {
                        onToggleDirectOption(item.cardId, null, null, it)
                    }
                    AnimatedVisibility(visible = opts.rememberSealed) {
                        Text(
                            text = "仅保存在本机，完成或移除任务时清除。链接过期后仍需重新导入。",
                            style = MaterialTheme.typography.labelSmall,
                            color = p.textMuted,
                            modifier = Modifier.padding(start = 12.dp, bottom = 4.dp),
                        )
                    }
                    TransferPreference("仅使用 Wi-Fi", opts.wifiOnly) {
                        onToggleDirectOption(item.cardId, null, it, null)
                    }
                    if (multipleDirect) CheckOptionRow(
                        checked = opts.selected,
                        label = "加入批量选择",
                        onToggle = { onToggleDirectOption(item.cardId, it, null, null) },
                    )

                    if (opts.sealing) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            CircularProgressIndicator(strokeWidth = 2.dp, color = p.accent, modifier = Modifier.size(18.dp))
                            Text("正在加密直链…", style = MaterialTheme.typography.bodyMedium, color = p.textPrimary)
                            Spacer(Modifier.weight(1f))
                            TextButton(onClick = { onCancelDirectSeal(item.cardId) }) { Text("取消", color = p.textSecondary) }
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
                            Icon(Icons.Rounded.FolderOpen, null, Modifier.size(18.dp))
                            Spacer(Modifier.width(8.dp))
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
                    if (item.kind == LinkPlanner.Kind.UNSUPPORTED && item.source == "video" &&
                        item.url.startsWith("https://") && item.password.isEmpty()) {
                        key(item) {
                            if (DesktopExtractor.playlistId(item.url) != null) PlaylistPicker(item.url, importPlaylist)
                            else WebStreamPanel(item.url, onEnqueueWeb)
                        }
                    } else Text(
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
private fun PlaylistPicker(url: String, importLinks: ((String) -> Unit)?) {
    Text("YouTube 公开播放列表 · 最多读取前 20 项", style = MaterialTheme.typography.titleSmall)
    if (importLinks == null) {
        Text("请单独粘贴播放列表网址，以免覆盖其他输入。")
        return
    }
    val context = androidx.compose.ui.platform.LocalContext.current.applicationContext
    val scope = rememberCoroutineScope()
    var loading by remember { mutableStateOf<Job?>(null) }
    var entries by remember { mutableStateOf(emptyList<DesktopExtractor.Entry>()) }
    var picked by remember { mutableStateOf(emptySet<String>()) }
    var message by remember { mutableStateOf("") }
    val manager = remember { context.getSystemService(android.net.ConnectivityManager::class.java) }
    if (loading != null) {
        TextButton(onClick = { loading?.cancel() }) { Text("正在读取 · 取消") }
    } else if (entries.isEmpty()) {
        Button(onClick = {
            if (loading != null) return@Button
            message = ""
            val job = scope.launch(start = CoroutineStart.LAZY) {
                try {
                    entries = withContext(Dispatchers.IO) {
                        val active = coroutineContext
                        val network = requireNotNull(manager?.activeNetwork)
                        DesktopExtractor.playlist(context, url) {
                            active.ensureActive()
                            check(manager.activeNetwork == network && !NetGuard.get().blocks(false, null))
                        }
                    }
                    if (entries.isEmpty()) message = "前 20 项中没有可选的公开视频。"
                } catch (e: CancellationException) {
                    throw e
                } catch (_: Exception) {
                    message = "读取失败，请检查网络和列表公开状态后重试。"
                } finally {
                    loading = null
                }
            }
            loading = job
            job.start()
        }) { Text("读取列表") }
        if (message.isNotEmpty()) Text(message)
    } else {
        TextButton(onClick = { picked = if (picked.size == entries.size) emptySet() else entries.map { it.id }.toSet() }) {
            Text(if (picked.size == entries.size) "清空" else "全选可用项")
        }
        entries.forEach { entry ->
            CheckOptionRow(entry.id in picked, entry.title) { checked ->
                picked = if (checked) picked + entry.id else picked - entry.id
            }
        }
        Text("将替换当前输入，逐条确认画质后下载。", style = MaterialTheme.typography.bodySmall)
        Button(enabled = picked.isNotEmpty(), onClick = {
            importLinks(entries.filter { it.id in picked }.joinToString("\n") { "https://www.youtube.com/watch?v=${it.id}" })
        }) { Text("导入所选 ${picked.size} 项") }
    }
}

@Composable
private fun WebStreamPanel(url: String, enqueue: (WebStreams.Choice, Boolean) -> Unit) {
    val scope = rememberCoroutineScope()
    val context = androidx.compose.ui.platform.LocalContext.current.applicationContext
    var wifi by remember { mutableStateOf(false) }
    var choices by remember { mutableStateOf(emptyList<WebStreams.Choice>()) }
    var selected by remember(choices) { mutableStateOf(choices.firstOrNull { !it.inspectFirst }) }
    var error by remember { mutableStateOf<String?>(null) }
    var job by remember { mutableStateOf<Job?>(null) }
    val socket = remember { java.util.concurrent.atomic.AtomicReference<java.net.HttpURLConnection?>() }
    fun stopInspect() {
        job?.cancel()
        socket.getAndSet(null)?.let { connection ->
            java.util.concurrent.ForkJoinPool.commonPool().execute { connection.disconnect() }
        }
    }
    DisposableEffect(Unit) { onDispose { stopInspect() } }
    fun inspect(input: String, nested: Boolean, engine: Boolean = false) {
        error = null
        choices = emptyList()
        job = scope.launch {
            try {
                val found = withContext(Dispatchers.IO) {
                    val active = coroutineContext
                    val manager = context.getSystemService(android.net.ConnectivityManager::class.java)
                    val network = manager?.activeNetwork ?: throw java.io.IOException()
                    if (engine) return@withContext DesktopExtractor.resolve(context,input) {
                        active.ensureActive()
                        if (manager.activeNetwork != network || NetGuard.get().blocks(wifi, null))
                            throw java.io.IOException()
                    }
                    WebStreams.inspect(object : WebStreams.Session {
                        override fun check(remaining: Long) {
                            active.ensureActive()
                            if (manager.activeNetwork != network || NetGuard.get().blocks(wifi, null))
                                throw java.io.IOException()
                        }
                        override fun open(uri: java.net.URI): java.net.HttpURLConnection {
                            WebStreams.publicAddresses(network.getAllByName(uri.host))
                            check(0)
                            return PublicMedia.connect(network, uri, null).also {
                                socket.set(it)
                                active.ensureActive()
                            }
                        }
                        override fun close(connection: java.net.HttpURLConnection) {
                            socket.compareAndSet(connection, null)
                            connection.disconnect()
                        }
                        override fun progress(segment: Int, total: Int) = Unit
                    }, input)
                }
                if (found.isEmpty() || nested && found.any { !it.hls || it.inspectFirst }) {
                    error = if (engine) "未找到可用的 MP4 或兼容的分轨组合。" else "未发现可下载的公开 MP4 或 HLS 点播清单。"
                } else {
                    choices = found
                }
            } catch (e: CancellationException) { throw e }
            catch (_: HlsMini.UnsupportedException) { error = "暂不支持直播、加密、独立音轨、分段范围或非标准清单。" }
            catch (_: Exception) {
                ensureActive()
                error = if (engine) "多平台解析失败，请检查网络、流量设置或作品访问限制。" else "无法解析，请检查网络、流量设置和链接有效期。"
            }
            finally { job = null }
        }
    }
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        androidx.compose.foundation.Image(
            androidx.compose.ui.res.painterResource(app.link.mobile.R.drawable.ic_luma_mark),
            contentDescription = null, modifier = Modifier.size(20.dp)
        )
        Text(if (DesktopExtractor.supports(url)) "视频与分轨合并 · MP4" else "公开网页 / M3U8 · 保存为 MP4",
            style = MaterialTheme.typography.bodyMedium)
    }
    if (job != null) {
        WorkPoster("公开媒体", null, "解析中", null, true)
        TextButton(onClick = { stopInspect() }) { Text("解析中 · 取消") }
    } else {
        CheckOptionRow(wifi, "仅使用 Wi-Fi") { wifi = it }
        error?.let { Text(it, color = LumaTheme.palette.danger) }
        if (DesktopExtractor.supports(url)) {
            Text("此处仅解析当前视频。要选集，请单独粘贴 YouTube 公开播放列表链接。", style = MaterialTheme.typography.bodySmall)
            Button(onClick = { inspect(url, false, true) }) { Text("用 yt-dlp 解析公开视频") }
        }
        if (choices.isNotEmpty()) {
            Text("选择画质与来源", style = MaterialTheme.typography.titleSmall)
            choices.forEach { choice ->
                if (choice.inspectFirst) {
                    TextButton(onClick = { inspect(choice.url, true) }) { Text("查看清单 · ${choice.label}") }
                } else {
                    PickerChoiceRow(label = choice.label, selected = selected === choice, onClick = { selected = choice })
                }
            }
            selected?.let { choice ->
                val format = when {
                    choice.audio != null -> "音画合并 MP4"
                    choice.hls -> "HLS 转 MP4"
                    else -> "MP4"
                }
                Text("$format · 下载到 Download / Link", style = MaterialTheme.typography.bodySmall)
                Button(onClick = { enqueue(choice, wifi) }, modifier = Modifier.fillMaxWidth()) { Text("下载所选画质") }
            }
        }
        OutlinedButton(onClick = { inspect(url, false) }) {
            Text(if (choices.isEmpty()) "解析公开媒体" else "重新解析原链接")
        }
        Text("支持 MP4、兼容的分轨合并及 TS 点播。相同清单可从已校验的分片继续。", style = MaterialTheme.typography.bodySmall)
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
            .toggleable(checked, role = androidx.compose.ui.semantics.Role.Checkbox, onValueChange = onToggle),
    ) {
        Checkbox(checked = checked, onCheckedChange = null, modifier = Modifier.padding(12.dp))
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
    onPart: (Int) -> Unit,
    onOpenMultiPicker: () -> Unit,
    onConfirmMulti: () -> Unit,
    onCancelMultiBatch: () -> Unit,
    onOpenQualityPicker: () -> Unit,
    onWifi: (Boolean) -> Unit,
    onRefreshStream: (app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, Int) -> Unit,
    onCancelStream: () -> Unit,
    onEnqueue: (app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, app.link.mobile.PublicMedia.Stream) -> Unit,
    onBiliAttachment: (PublicMedia.Video, PublicMedia.Part, RecoveryPlan.Kind?) -> Unit,
    onEnqueueAudio: (app.link.mobile.PublicMedia.Video, app.link.mobile.PublicMedia.Part, app.link.mobile.PublicMedia.Stream) -> Unit = { _, _, _ -> },
) {
    val p = LumaTheme.palette
    val video = state.video
    val seconds = video?.durationSec ?: 0L
    val durationLabel = when {
        seconds >= 3600 -> String.format(Locale.ROOT, "%d:%02d:%02d", seconds/3600, seconds/60%60, seconds%60)
        seconds > 0 -> String.format(Locale.ROOT, "%02d:%02d", seconds/60, seconds%60)
        else -> ""
    }
    val previewCover = video?.let { v -> v.parts.getOrNull(state.selectedPartIndex)?.let { v.cover(it) } }
    WorkPoster("哔哩哔哩", previewCover, video?.title ?: "B 站视频", "https://www.bilibili.com/",
        state.loading, durationLabel)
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
    Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
        Text(video.title, style = MaterialTheme.typography.titleLarge, color = p.textPrimary, maxLines = 3, overflow = TextOverflow.Ellipsis)
        val metaParts = buildList {
            if (video.author.isNotEmpty()) add("UP 主：${video.author}")
            add("共 ${video.parts.size} 集")
            if (part.durationSec > 0) {
                val ds = part.durationSec
                val h = ds / 3600
                val m = (ds % 3600) / 60
                val s = ds % 60
                add("本集 " + if (h > 0) String.format(Locale.ROOT, "%d:%02d:%02d", h, m, s) else String.format(Locale.ROOT, "%02d:%02d", m, s))
            }
        }
        Text(metaParts.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
        var showAttachments by remember(video, part) { mutableStateOf(false) }
        TextButton(onClick = { showAttachments = !showAttachments }) {
            Text(if (showAttachments) "收起附件" else "下载附件 · 封面、字幕与弹幕", color = p.textPrimary)
        }
        if (showAttachments) {
            Text("第 ${part.number} 集 · ${part.bvid} · 各附件单独保存，字幕优先中文，公开轨道可能为空。",
                style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
            val formats = buildList<Pair<String, RecoveryPlan.Kind?>> {
                if (video.cover(part).isNotEmpty()) add("保存封面" to null)
                add("字幕 SRT" to RecoveryPlan.Kind.BILI_SRT)
                add("弹幕 ASS" to RecoveryPlan.Kind.BILI_ASS)
                add("原始 XML" to RecoveryPlan.Kind.BILI_XML)
            }
            formats.chunked(2).forEach { group ->
                Row(Modifier.fillMaxWidth()) {
                    group.forEach { (label, kind) ->
                        TextButton(onClick = { onBiliAttachment(video, part, kind) },
                            modifier = Modifier.weight(1f), enabled = !state.batchBusy) {
                            Text(label, color = p.textPrimary)
                        }
                    }
                }
            }
        }
        if (video.parts.size > 1) {
            val index = state.selectedPartIndex
            val partList = androidx.compose.foundation.lazy.rememberLazyListState()
            LaunchedEffect(index) { partList.animateScrollToItem(index.coerceAtLeast(0)) }
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text("选集", Modifier.weight(1f), color = p.textPrimary, style = MaterialTheme.typography.titleSmall)
                TextButton(onClick = onOpenPartPicker) { Text("全部分集") }
                TextButton(onClick = onOpenMultiPicker, enabled = !state.batchBusy) { Text("多选") }
            }
            androidx.compose.foundation.lazy.LazyRow(state = partList, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(video.parts.size) { i ->
                    val episode = video.parts[i]
                    androidx.compose.material3.FilterChip(
                        selected = i == index, enabled = !state.batchBusy,
                        onClick = { if (i != index) onPart(i) },
                        label = { Text(episode.toString(), Modifier.widthIn(max = 168.dp), maxLines = 1, overflow = TextOverflow.Ellipsis) },
                        shape = CircleShape,
                    )
                }
            }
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
        if (pickedSummary.selectedCount > 0 && !state.batchBusy) {
            TextButton(onClick = onOpenMultiPicker) { Text("核对选集 · ${pickedSummary.label()}") }
            TransferPreference("仅使用 Wi-Fi", state.wifiOnly, onWifi)
            Button(onClick = onConfirmMulti, modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = 48.dp)) {
                Text(pickedSummary.actionLabel(state.checkedPartCids, state.attemptedPartCids))
            }
        }
        if (state.batchBusy || pickedSummary.selectedCount > 0) return@Column
        val streamState = state.streamState
        val expansion = remember(video) { mutableStateOf(false) }
        // Retain the layout during a refresh, never the right to submit an old stream.
        var lastStream by remember(video, part) { mutableStateOf<PublicMedia.Stream?>(null) }
        val current = streamState.stream
        SideEffect { if (!streamState.loading) lastStream = current }
        val display = current ?: lastStream?.takeIf { streamState.loading }
        when {
            streamState.loading && display == null -> {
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
            display != null -> {
                val stream = display
                val quality = stream.choices[stream.quality] ?: "画质 ${stream.quality}"
                if (current != null && streamState.requestedQuality != 0 && stream.quality != streamState.requestedQuality) {
                    Text(
                        text = "所选画质不可用。站点实际返回 $quality，请确认后再下载。",
                        style = MaterialTheme.typography.bodySmall,
                        color = p.warning,
                    )
                }
                QualityStrip(stream, streamState.loading, onOpenQualityPicker) { onRefreshStream(video, part, it) }
                val ctx = androidx.compose.ui.platform.LocalContext.current
                val sizeLabel = when {
                    stream.size > 0 -> android.text.format.Formatter.formatFileSize(ctx, stream.size)
                    stream.estimatedBytes > 0 -> "约 " + android.text.format.Formatter.formatFileSize(ctx, stream.estimatedBytes)
                    else -> "大小待定"
                }
                val codecSuffix = if (stream.videoCodec.isNotEmpty()) " · ${stream.videoCodec}" else ""
                val format = (if (stream.audio != null) "音画合并 MP4" else "MP4") + codecSuffix
                val filename = DocumentCopy.biliPartFileName(video.title, part.bvid, part.number, stream.quality)
                OutputDetails(
                    if (current == null) "正在核对画质…" else "$format · $sizeLabel",
                    if (current == null) listOf("文件名待定") else listOf(filename),
                    state.wifiOnly, onWifi, expansion,
                )
                val availBytes by produceState<Long?>(initialValue = null, key1 = current) {
                    value = if (current == null || current.estimatedBytes <= 0L) null
                    else withContext(Dispatchers.IO) {
                        runCatching { android.os.StatFs(ctx.filesDir.absolutePath).availableBytes }.getOrNull()
                    }
                }
                val est = current?.estimatedBytes ?: -1L
                val avail = availBytes
                if (est > 0L && avail != null && avail / 2L < est) {
                    val need = if (est <= Long.MAX_VALUE / 2L) est * 2L else Long.MAX_VALUE
                    Text(
                        text = "本机可用空间约 ${android.text.format.Formatter.formatFileSize(ctx, avail)}，合并此画质预计需约 ${android.text.format.Formatter.formatFileSize(ctx, need)}，建议改选较低画质或清理空间。",
                        style = MaterialTheme.typography.bodySmall,
                        color = p.warning,
                    )
                }
                if (expansion.value && current != null) {
                    key(current) { BiliDiagnostics(current, video, part) }
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(enabled = current != null, onClick = { onEnqueue(video, part, stream) },
                        modifier = Modifier.weight(1f).defaultMinSize(minHeight = 48.dp)) {
                        Text(if (current == null) "正在读取画质…" else "下载 P${part.number} · $quality", maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                    if (current == null) {
                        TextButton(onClick = onCancelStream) { Text("取消") }
                    } else androidx.compose.material3.FilledTonalIconButton(
                        onClick = { onRefreshStream(video, part, stream.quality) }, modifier = Modifier.size(48.dp)) {
                        Icon(Icons.Rounded.Refresh, "刷新下载地址")
                    }
                }
                if (current != null && current.audio != null && !state.batchBusy) {
                    OutlinedButton(
                        onClick = { onEnqueueAudio(video, part, current) },
                        shape = CircleShape,
                        border = BorderStroke(0.5.dp, p.separator),
                        modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = 40.dp),
                    ) {
                        Text("仅下载原音轨 (.m4a，不转码)", color = p.textSecondary, style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
            else -> OutlinedButton(onClick = { onRefreshStream(video, part, 0) }, modifier = Modifier.fillMaxWidth()) {
                Text("重新读取画质")
            }
        }
    }
}


@Composable
private fun CnMediaSection(
    line: Int,
    siteLabel: String,
    state: CnCardState,
    onInspect: () -> Unit,
    onCancelInspect: () -> Unit,
    onToggleItem: (String) -> Unit,
    onMissing: (CnMediaModels.Post) -> Unit,
    onGroup: (CnMediaModels.Post, CnMediaModels.MediaKind?) -> Unit,
    onSelectAll: () -> Unit,
    onClearAll: () -> Unit,
    onPreviewItem: (CnMediaModels.MediaItem?) -> Unit,
    onToggleWifiOnly: (Boolean) -> Unit,
    onEnqueue: () -> Unit,
) {
    val p = LumaTheme.palette
    val post = state.post
    val firstImage = post?.items?.firstOrNull { it.previewImageUrl().isNotBlank() }
    val image = post?.coverUrl?.takeIf { it.isNotBlank() } ?: firstImage?.previewImageUrl()
    val badge = post?.durationLabel()?.takeIf { it.isNotBlank() }
        ?: if (post != null && post.items.size > 1) "${post.items.size} 项" else ""
    WorkPoster(siteLabel, image, post?.displayTitle() ?: siteLabel,
        post?.let { CnMediaParser.defaultReferer(it.ref.site) }, state.loading, badge,
        preview = firstImage?.let { media -> { onPreviewItem(media) } })
    if (state.loading) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            CircularProgressIndicator(strokeWidth = 2.dp, color = p.accent, modifier = Modifier.size(18.dp))
            Text("正在解析${siteLabel}作品…", style = MaterialTheme.typography.bodyMedium, color = p.textPrimary)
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
        ) { Text("重试解析", color = p.textPrimary) }
        return
    }
    if (post == null) {
        OutlinedButton(
            onClick = onInspect,
            shape = CircleShape,
            border = BorderStroke(0.5.dp, p.separator),
            modifier = Modifier
                .fillMaxWidth()
                .defaultMinSize(minHeight = 46.dp),
        ) {
            Text("解析作品信息", color = p.textPrimary)
        }
        return
    }

    val referer = CnMediaParser.defaultReferer(post.ref.site)
    Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
        Text(post.displayTitle(), style = MaterialTheme.typography.titleLarge, color = p.textPrimary, maxLines = 2, overflow = TextOverflow.Ellipsis)
        val meta = buildList {
            add(post.type.label)
            if (post.author.isNotEmpty()) add(post.author)
            post.items.singleOrNull()?.let { media ->
                if (media.qualityLabel.isNotBlank()) add(media.qualityLabel)
                if (media.width > 0 && media.height > 0 && !media.qualityLabel.contains(media.height.toString())) add("${media.width} × ${media.height}")
            }
        }
        Text(meta.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = p.textSecondary)

        if (post.type == CnMediaModels.PostType.GALLERY && post.items.size > 1) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                TextButton(onClick = onSelectAll) { Text("全选", color = p.textPrimary) }
                TextButton(onClick = onClearAll) { Text("清空", color = p.textSecondary) }
                Spacer(Modifier.weight(1f))
                Text(
                    "已选 ${state.selectedIds.size} / ${post.items.size}",
                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                    color = p.textSecondary,
                )
            }
        }

        if (post.type == CnMediaModels.PostType.GALLERY && post.items.size > 1) {
            Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState())) {
                TextButton(onClick = { onGroup(post, null) }) { Text("反选", color = p.textPrimary) }
                TextButton(onClick = { onMissing(post) }, enabled = !state.enqueueBusy) {
                    Text("仅选未入队原图", color = p.textPrimary)
                }
                val kinds = post.items.map { it.kind }.distinct()
                if (kinds.size > 1) {
                    kinds.forEach { kind ->
                        TextButton(onClick = { onGroup(post, kind) }) {
                            Text("仅选${kind.label}", color = p.textPrimary)
                        }
                    }
                }
            }
        }
        if (post.items.size > 1 || state.selectedIds.isEmpty()) {
            androidx.compose.foundation.lazy.LazyRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                items(post.items, key = { it.selection() }) { media ->
                    val checked = media.selection() in state.selectedIds
                    val thumb = media.previewImageUrl()
                    val shape = RoundedCornerShape(14.dp)
                    Column(Modifier.width(110.dp).clip(shape)
                        .background(if (checked) p.accentSoft else p.bg)) {
                        Box(Modifier.fillMaxWidth().aspectRatio(1f)) {
                            if (thumb.isNotEmpty()) {
                                LumaCoverImage(
                                    url = thumb, contentDescription = media.title,
                                    placeholderIcon = Icons.Rounded.PlayCircleOutline, referer = referer,
                                    modifier = Modifier.fillMaxSize().clickable { onPreviewItem(media) },
                                )
                            } else {
                                Text(media.kind.label, Modifier.align(Alignment.Center), color = p.textSecondary)
                            }
                            Checkbox(checked = checked, onCheckedChange = { onToggleItem(media.selection()) },
                                modifier = Modifier.align(Alignment.TopEnd).padding(3.dp)
                                    .background(p.surface.copy(alpha = .9f), CircleShape))
                        }
                        Text(media.title, Modifier.fillMaxWidth()
                            .clickable(enabled = thumb.isNotEmpty()) { onPreviewItem(media) }
                            .padding(8.dp), style = MaterialTheme.typography.labelMedium,
                            color = p.textPrimary, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
        }

        val output = remember(post, state.selectedIds) { CnMediaParser.plan(post, state.selectedIds, 0) }
        val summary = when (output.entries.size) {
            0 -> "尚未选择下载项"
            1 -> output.entries.first().filename.substringAfterLast('.', "文件").uppercase(Locale.ROOT) + " · 大小待定"
            else -> "${output.entries.size} 个文件 · 大小待定"
        }
        OutputDetails(summary, output.entries.map { it.filename }, state.wifiOnly, onToggleWifiOnly)

        Button(
            onClick = onEnqueue,
            enabled = !state.enqueueBusy && output.entries.isNotEmpty(),
            shape = CircleShape,
            modifier = Modifier
                .fillMaxWidth()
                .defaultMinSize(minHeight = 46.dp),
        ) {
            Text(
                when {
                    state.enqueueBusy -> "正在加入队列…"
                    state.selectedIds.isEmpty() -> "请至少勾选一项"
                    post.type == CnMediaModels.PostType.VIDEO -> "下载视频"
                    else -> "确认下载（${state.selectedIds.size} 项）"
                }
            )
        }
        if (state.enqueueBusy) TextButton(onClick = onCancelInspect) { Text("停止加入，保留已提交任务") }
    }

    val preview = state.previewItem
    if (preview != null && preview.previewImageUrl().isNotEmpty()) {
        androidx.compose.ui.window.Dialog(onDismissRequest = { onPreviewItem(null) }) {
            Surface(
                shape = RoundedCornerShape(16.dp),
                color = p.surface,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(
                    modifier = Modifier.padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(preview.title, style = MaterialTheme.typography.titleSmall, color = p.textPrimary)
                    LumaCoverImage(
                        url = preview.previewImageUrl(),
                        contentDescription = preview.title,
                        placeholderIcon = Icons.Rounded.PlayCircleOutline,
                        referer = referer,
                        modifier = Modifier
                            .fillMaxWidth()
                            .aspectRatio(3f / 4f)
                            .clip(RoundedCornerShape(10.dp)),
                    )
                    TextButton(
                        onClick = { onPreviewItem(null) },
                        modifier = Modifier.align(Alignment.End),
                    ) { Text("关闭预览（不改变勾选）", color = p.textPrimary) }
                }
            }
        }
    }
}

@Composable
private fun BiliDiagnostics(stream: PublicMedia.Stream, video: PublicMedia.Video, part: PublicMedia.Part) {
    val context = androidx.compose.ui.platform.LocalContext.current.applicationContext
    val palette = LumaTheme.palette
    var visible by remember { mutableStateOf(false) }
    TextButton(onClick = { visible = true }) { Text("线路诊断", color = palette.accent) }
    if (!visible) return
    var request by remember { mutableIntStateOf(0) }
    var result by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(request) {
        result = null
        val job = currentCoroutineContext().job
        result = withContext(Dispatchers.IO) {
            val plan = RecoveryPlan.bili(part.bvid, part.cid, stream.quality, stream.audio != null)
            BiliRouteCheck.run(context, stream, video.ref(part), plan, request > 0) { !job.isActive }
        }
    }
    androidx.compose.material3.AlertDialog(
        onDismissRequest = { visible = false },
        title = { Text("线路诊断") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(result ?: if (request == 0) "正在检查响应头…" else "正在测试视频轨速度…")
                if (stream.audio != null) {
                    Text("仅用非计费 Wi-Fi 测试约 64 MiB 视频数据，另含少量选线流量。测试后清理样本。", style = MaterialTheme.typography.bodySmall)
                } else {
                    Text("单文件模式。响应时间不代表下载速度。", style = MaterialTheme.typography.bodySmall)
                }
            }
        },
        confirmButton = {
            if (stream.audio != null) {
                TextButton(enabled = result != null, onClick = { request++ }) { Text("视频轨测速") }
            }
        },
        dismissButton = { TextButton(onClick = { visible = false }) { Text(if (result == null) "取消" else "关闭") } },
    )
}
