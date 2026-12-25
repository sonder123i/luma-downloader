@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package app.link.mobile

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items as gridItems
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.List
import androidx.compose.material.icons.automirrored.rounded.MenuBook
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Favorite
import androidx.compose.material.icons.rounded.Menu
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TextFieldColors
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.link.mobile.ui.components.LumaEmptyState
import app.link.mobile.ui.components.LumaHairline
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.components.LumaSectionHeader
import app.link.mobile.ui.components.LumaStatusPill
import app.link.mobile.ui.theme.LinkExpressiveTheme
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme

private val CategoryChips = listOf(
    "all" to "全部",
    "recent" to "最近",
    "favorite" to "收藏",
    "video" to "视频",
    "audio" to "音乐",
    "image" to "图片",
    "comic" to "漫画",
    "pan" to "网盘",
    "file" to "文件",
    "issues" to "异常",
)

@Composable
internal fun SmartLibraryScreen(
    controller: SmartLibraryViewModel,
    modifier: Modifier = Modifier,
    onPickRelocate: ((String) -> Unit)? = null,
) {
    val uiState by controller.uiState.collectAsStateWithLifecycle()
    val relocateLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        val targetId = controller.uiState.value.detailResource?.id
        if (uri != null && targetId != null) controller.relocateResource(targetId, uri)
    }
    SmartLibraryScreenContent(
        uiState = uiState,
        modifier = modifier,
        actions = SmartLibraryActions(
            setPageTab = { controller.setPageTab(it) },
            setQuery = { controller.setQuery(it) },
            setCategory = { controller.setCategory(it) },
            setViewMode = { controller.setViewMode(it) },
            syncSources = { controller.syncSources() },
            refresh = { controller.refresh() },
            toggleSelect = { controller.toggleSelect(it) },
            selectAllVisible = { controller.selectAllVisible() },
            clearSelection = { controller.clearSelection() },
            toggleFavoriteForSelected = { controller.toggleFavoriteForSelected() },
            applyTagToSelected = { controller.applyTagToSelected(it) },
            removeSelectedFromLibrary = { controller.removeSelectedFromLibrary() },
            showDetail = { controller.showDetail(it) },
            closeDetail = { controller.closeDetail() },
            openResource = { controller.openResource(it) },
            toggleFavorite = { controller.toggleFavorite(it) },
            removeSingleFromLibrary = { controller.removeSingleFromLibrary(it) },
            openSourcePage = { controller.openSourcePage(it) },
            pickRelocate = { id -> onPickRelocate?.invoke(id) ?: relocateLauncher.launch(arrayOf("*/*")) },
            setBookshelfFilter = { controller.setBookshelfFilter(it) },
            toggleFollowWork = { controller.toggleFollowWork(it) },
            checkBookshelfUpdates = { controller.checkBookshelfUpdates(it) },
            toggleSubscriptionPaused = { controller.toggleSubscriptionPaused(it) },
            checkSubscription = { subId, confirmAuto -> controller.checkSubscription(subId, confirmAuto) },
            setAutomationEnabled = { enabled, paused -> controller.setAutomationEnabled(enabled, paused) },
            clearBanner = { controller.clearBanner() },
            saveSubscription = { title, url, mode -> controller.saveSubscription(title = title, url = url, workKey = url, mode = mode) },
        ),
    )
}

private class SmartLibraryActions(
    val setPageTab: (Int) -> Unit = {},
    val setQuery: (String) -> Unit = {},
    val setCategory: (String) -> Unit = {},
    val setViewMode: (SmartLibraryViewMode) -> Unit = {},
    val syncSources: () -> Unit = {},
    val refresh: () -> Unit = {},
    val toggleSelect: (String) -> Unit = {},
    val selectAllVisible: () -> Unit = {},
    val clearSelection: () -> Unit = {},
    val toggleFavoriteForSelected: () -> Unit = {},
    val applyTagToSelected: (String) -> Unit = {},
    val removeSelectedFromLibrary: () -> Unit = {},
    val showDetail: (String) -> Unit = {},
    val closeDetail: () -> Unit = {},
    val openResource: (String) -> Unit = {},
    val toggleFavorite: (String) -> Unit = {},
    val removeSingleFromLibrary: (String) -> Unit = {},
    val openSourcePage: (String) -> Unit = {},
    val pickRelocate: (String) -> Unit = {},
    val setBookshelfFilter: (String) -> Unit = {},
    val toggleFollowWork: (String) -> Unit = {},
    val checkBookshelfUpdates: (String) -> Unit = {},
    val toggleSubscriptionPaused: (String) -> Unit = {},
    val checkSubscription: (String, Boolean) -> Unit = { _, _ -> },
    val setAutomationEnabled: (Boolean, Boolean) -> Unit = { _, _ -> },
    val clearBanner: () -> Unit = {},
    val saveSubscription: (String, String, String) -> Unit = { _, _, _ -> },
)

@Composable
private fun lumaFieldColors(): TextFieldColors {
    val p = LumaTheme.palette
    return OutlinedTextFieldDefaults.colors(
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
}

@Composable
private fun LumaPillChip(
    selected: Boolean,
    label: String,
    onClick: () -> Unit,
) {
    val p = LumaTheme.palette
    Surface(
        onClick = onClick,
        shape = CircleShape,
        color = if (selected) MaterialTheme.colorScheme.primary else p.surface,
        border = if (selected) null else BorderStroke(0.5.dp, p.separator),
        modifier = Modifier.defaultMinSize(minHeight = 48.dp),
    ) {
        Box(
            modifier = Modifier.padding(horizontal = 14.dp, vertical = 8.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium,
                color = if (selected) MaterialTheme.colorScheme.onPrimary else p.textPrimary,
                maxLines = 1,
                softWrap = false,
            )
        }
    }
}

@Composable
private fun LumaDialogAction(
    text: String,
    onClick: () -> Unit,
    emphasized: Boolean = false,
    destructive: Boolean = false,
    modifier: Modifier = Modifier,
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
private fun LumaAlertDialog(
    onDismissRequest: () -> Unit,
    title: String,
    text: @Composable () -> Unit,
    confirmButton: @Composable () -> Unit,
    dismissButton: (@Composable () -> Unit)? = null,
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
        text = text,
        confirmButton = confirmButton,
        dismissButton = dismissButton,
    )
}

@Composable
private fun SmartLibraryScreenContent(
    uiState: SmartLibraryUiState,
    modifier: Modifier = Modifier,
    actions: SmartLibraryActions = SmartLibraryActions(),
) {
    BackHandler(enabled = uiState.detail != null || uiState.selectedIds.isNotEmpty() || uiState.query.isNotEmpty()) {
        when {
            uiState.detail != null -> actions.closeDetail()
            uiState.selectedIds.isNotEmpty() -> actions.clearSelection()
            uiState.query.isNotEmpty() -> actions.setQuery("")
        }
    }

    var showRemoveConfirm by remember { mutableStateOf(false) }
    var showAutoEnableConfirm by remember { mutableStateOf(false) }
    var tagDialogOpen by remember { mutableStateOf(false) }
    var addSubDialogOpen by remember { mutableStateOf(false) }
    val pendingAutoSubId = remember { mutableStateOf<String?>(null) }

    val p = LumaTheme.palette
    Column(modifier = modifier.fillMaxSize().background(p.bg)) {
        // Unified segmented tab bar matching TasksSurface / GeneralDownloadScreen / ComicScreen
        Surface(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = LumaSpace.Lg, vertical = 6.dp),
            shape = CircleShape,
            color = p.surface,
            border = BorderStroke(0.5.dp, p.separator),
        ) {
            Row(
                modifier = Modifier.padding(3.dp),
                horizontalArrangement = Arrangement.spacedBy(2.dp),
            ) {
                listOf(0 to "资源库", 1 to "书架", 2 to "订阅与规则").forEach { (idx, label) ->
                    val selected = uiState.pageTab == idx
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .height(38.dp)
                            .clip(CircleShape)
                            .background(if (selected) p.activePill else androidx.compose.ui.graphics.Color.Transparent)
                            .clickable { actions.setPageTab(idx) },
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            text = label,
                            style = MaterialTheme.typography.labelLarge,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                            color = if (selected) p.textPrimary else p.textSecondary,
                            maxLines = 1,
                            softWrap = false,
                        )
                    }
                }
            }
        }

        if (!uiState.statusBanner.isNullOrBlank()) {
            LumaInsetGroup(
                modifier = Modifier.padding(horizontal = LumaSpace.Lg, vertical = 4.dp),
                cornerRadius = 14.dp,
                containerColor = p.surface,
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 2.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        uiState.statusBanner,
                        modifier = Modifier.weight(1f),
                        style = MaterialTheme.typography.bodySmall,
                        color = p.textSecondary,
                    )
                    LumaDialogAction(text = "知道了", onClick = { actions.clearBanner() }, emphasized = true)
                }
            }
        }

        when (uiState.pageTab) {
            0 -> ResourceTab(uiState, actions, onRequestRemove = { showRemoveConfirm = true }, onRequestTag = { tagDialogOpen = true })
            1 -> BookshelfTab(uiState, actions)
            else -> SubscriptionAutomationTab(uiState, actions,
                onRequestAutoEnable = { showAutoEnableConfirm = true },
                onRequestAutoCheck = { id -> pendingAutoSubId.value = id },
                onAddSubscription = { addSubDialogOpen = true },
            )
        }
    }

    // Detail bottom sheet
    val detail = uiState.detail
    if (detail != null) {
        ModalBottomSheet(
            onDismissRequest = { actions.closeDetail() },
            containerColor = p.bg,
            shape = RoundedCornerShape(topStart = 24.dp, topEnd = 24.dp),
        ) {
            DetailSheetContent(detail, actions)
        }
    }

    // Confirm remove (index only, never disk files)
    if (showRemoveConfirm) {
        LumaAlertDialog(
            onDismissRequest = { showRemoveConfirm = false },
            title = "移出资源库？",
            text = { Text("仅从列表移除，不删除文件。设备上的 ${uiState.selectedIds.size} 个文件仍会保留在原目录中。") },
            confirmButton = {
                LumaDialogAction(
                    text = "仅从列表移除",
                    onClick = { showRemoveConfirm = false; actions.removeSelectedFromLibrary() },
                    destructive = true,
                )
            },
            dismissButton = { LumaDialogAction(text = "取消", onClick = { showRemoveConfirm = false }) },
        )
    }

    // Tag add dialog
    if (tagDialogOpen) {
        var tagInput by remember { mutableStateOf("") }
        LumaAlertDialog(
            onDismissRequest = { tagDialogOpen = false },
            title = "批量添加标签",
            text = {
                OutlinedTextField(
                    value = tagInput,
                    onValueChange = { tagInput = it },
                    singleLine = true,
                    shape = RoundedCornerShape(14.dp),
                    colors = lumaFieldColors(),
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("标签名称") },
                    placeholder = { Text("例如：待看、精选", color = p.textMuted) },
                )
            },
            confirmButton = {
                LumaDialogAction(
                    text = "添加",
                    emphasized = true,
                    onClick = {
                        if (tagInput.isNotBlank()) actions.applyTagToSelected(tagInput)
                        tagDialogOpen = false
                    },
                )
            },
            dismissButton = { LumaDialogAction(text = "取消", onClick = { tagDialogOpen = false }) },
        )
    }

    // Global automation enable explicit confirm
    if (showAutoEnableConfirm) {
        LumaAlertDialog(
            onDismissRequest = { showAutoEnableConfirm = false },
            title = "开启自动化规则？",
            text = { Text("开启后，已配置为自动动作的订阅仍需单独确认规则才会执行。规则绝不删除文件、绝不执行脚本或命令，也不会覆盖已有文件。") },
            confirmButton = {
                LumaDialogAction(
                    text = "我已了解，开启",
                    emphasized = true,
                    onClick = {
                        showAutoEnableConfirm = false
                        actions.setAutomationEnabled(true, false)
                    },
                )
            },
            dismissButton = { LumaDialogAction(text = "取消", onClick = { showAutoEnableConfirm = false }) },
        )
    }

    // Subscription auto-action confirmation before auto-download
    val autoSubId = pendingAutoSubId.value
    if (autoSubId != null) {
        LumaAlertDialog(
            onDismissRequest = { pendingAutoSubId.value = null },
            title = "确认本次自动下载？",
            text = { Text("仅当全局自动化已开启且该订阅设置为「自动」时，本次检查才会自动排队新内容。规则绝不删除文件。是否确认执行？") },
            confirmButton = {
                LumaDialogAction(
                    text = "确认并检查",
                    emphasized = true,
                    onClick = {
                        actions.checkSubscription(autoSubId, true)
                        pendingAutoSubId.value = null
                    },
                )
            },
            dismissButton = {
                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    LumaDialogAction(
                        text = "只看不下载",
                        onClick = {
                            actions.checkSubscription(autoSubId, false)
                            pendingAutoSubId.value = null
                        },
                    )
                    LumaDialogAction(text = "取消", onClick = { pendingAutoSubId.value = null })
                }
            },
        )
    }

    if (addSubDialogOpen) {
        var name by remember { mutableStateOf("") }
        var url by remember { mutableStateOf("") }
        var includeExisting by remember { mutableStateOf(false) }
        LumaAlertDialog(
            onDismissRequest = { addSubDialogOpen = false },
            title = "添加订阅",
            text = {
                Column {
                    OutlinedTextField(
                        value = name,
                        onValueChange = { name = it },
                        singleLine = true,
                        shape = RoundedCornerShape(14.dp),
                        colors = lumaFieldColors(),
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text("订阅名称") },
                    )
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(
                        value = url,
                        onValueChange = { url = it },
                        singleLine = true,
                        shape = RoundedCornerShape(14.dp),
                        colors = lumaFieldColors(),
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text("来源标识或 https 链接") },
                    )
                    Spacer(Modifier.height(8.dp))
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Switch(
                            checked = includeExisting,
                            onCheckedChange = { includeExisting = it },
                            colors = SwitchDefaults.colors(
                                checkedThumbColor = MaterialTheme.colorScheme.onPrimary,
                                checkedTrackColor = MaterialTheme.colorScheme.primary,
                            ),
                        )
                        Spacer(Modifier.width(8.dp))
                        Text(
                            "首次纳入已有内容（默认仅跟踪未来更新）",
                            modifier = Modifier.weight(1f),
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textPrimary,
                        )
                    }
                }
            },
            confirmButton = {
                LumaDialogAction(
                    text = "保存",
                    emphasized = true,
                    onClick = {
                        actions.saveSubscription(name, url, if (includeExisting) "include_existing" else "future_only")
                        addSubDialogOpen = false
                    },
                )
            },
            dismissButton = { LumaDialogAction(text = "取消", onClick = { addSubDialogOpen = false }) },
        )
    }
}

@Composable
private fun ResourceTab(
    uiState: SmartLibraryUiState,
    actions: SmartLibraryActions,
    onRequestRemove: () -> Unit,
    onRequestTag: () -> Unit,
) {
    val p = LumaTheme.palette
    Column(modifier = Modifier.fillMaxSize()) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = LumaSpace.Lg, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            OutlinedTextField(
                value = uiState.query,
                onValueChange = { actions.setQuery(it) },
                singleLine = true,
                shape = RoundedCornerShape(14.dp),
                colors = lumaFieldColors(),
                modifier = Modifier.weight(1f),
                placeholder = { Text("搜索标题、作者、标签…", maxLines = 1, overflow = TextOverflow.Ellipsis, color = p.textMuted) },
                leadingIcon = { Icon(Icons.Rounded.Search, contentDescription = "搜索", tint = p.textMuted) },
                trailingIcon = {
                    if (uiState.query.isNotEmpty()) {
                        IconButton(onClick = { actions.setQuery("") }) { Icon(Icons.Rounded.Close, contentDescription = "清空搜索", tint = p.textMuted) }
                    }
                },
            )
            IconButton(
                onClick = { actions.setViewMode(if (uiState.viewMode == SmartLibraryViewMode.GRID) SmartLibraryViewMode.LIST else SmartLibraryViewMode.GRID) },
                modifier = Modifier.size(48.dp),
            ) {
                Icon(
                    if (uiState.viewMode == SmartLibraryViewMode.GRID) Icons.AutoMirrored.Rounded.List else Icons.Rounded.Menu,
                    contentDescription = if (uiState.viewMode == SmartLibraryViewMode.GRID) "切换为列表" else "切换为网格",
                    tint = p.textPrimary,
                )
            }
            IconButton(
                onClick = { if (uiState.totalCount == 0 && !uiState.busy) actions.syncSources() else actions.refresh() },
                modifier = Modifier.size(48.dp),
            ) {
                Icon(Icons.Rounded.Refresh, contentDescription = "刷新列表", tint = p.textPrimary)
            }
        }

        LazyRow(
            contentPadding = PaddingValues(horizontal = LumaSpace.Lg, vertical = 2.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            items(CategoryChips.size) { i ->
                val (key, label) = CategoryChips[i]
                LumaPillChip(
                    selected = uiState.category == key,
                    label = label,
                    onClick = { actions.setCategory(key) },
                )
            }
        }

        if (uiState.selectionMode) {
            LumaInsetGroup(
                modifier = Modifier.padding(horizontal = LumaSpace.Lg, vertical = 6.dp),
                cornerRadius = 14.dp,
                containerColor = p.surface,
            ) {
                Column(modifier = Modifier.padding(horizontal = 12.dp, vertical = 4.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                        Text(
                            "已选 ${uiState.selectedIds.size} 项",
                            style = MaterialTheme.typography.titleSmall,
                            color = p.textPrimary,
                            modifier = Modifier.weight(1f),
                            maxLines = 1,
                            softWrap = false,
                        )
                        LumaDialogAction(text = "全选当前", onClick = { actions.selectAllVisible() }, emphasized = true)
                        LumaDialogAction(text = "取消选择", onClick = { actions.clearSelection() })
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        LumaDialogAction(
                            text = if (uiState.selectedAllFavorite) "取消收藏" else "收藏",
                            onClick = { actions.toggleFavoriteForSelected() },
                            emphasized = true,
                        )
                        LumaDialogAction(text = "加标签", onClick = onRequestTag)
                        LumaDialogAction(text = "移出资源库", onClick = onRequestRemove, destructive = true)
                    }
                }
            }
        } else {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 2.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    "共 ${uiState.totalCount} 项 · 点击卡片看详情，长按多选",
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textSecondary,
                    modifier = Modifier.weight(1f),
                )
                TextButton(
                    onClick = { actions.syncSources() },
                    enabled = !uiState.busy,
                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                    colors = ButtonDefaults.textButtonColors(
                        contentColor = if (uiState.busy) p.textMuted else p.accent,
                    ),
                ) {
                    Text(if (uiState.busy) "同步中…" else "同步下载记录", maxLines = 1, softWrap = false)
                }
            }
        }

        if (uiState.resources.isEmpty()) {
            LumaEmptyState(
                icon = Icons.AutoMirrored.Rounded.List,
                title = "当前筛选下暂无资源",
                message = "可点击下方按钮读取本机已完成的下载记录，或将文件从其他应用分享导入。",
                actionLabel = if (uiState.busy) "正在同步…" else "同步本地下载记录",
                onAction = { if (!uiState.busy) actions.syncSources() },
                modifier = Modifier.weight(1f),
            )
            return@Column
        }

        if (uiState.viewMode == SmartLibraryViewMode.GRID) {
            LazyVerticalGrid(
                columns = GridCells.Adaptive(minSize = 160.dp),
                contentPadding = PaddingValues(start = LumaSpace.Lg, end = LumaSpace.Lg, top = LumaSpace.Sm, bottom = 32.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                gridItems(uiState.resources, key = { it.id }) { item ->
                    ResourceGridCard(
                        card = item,
                        selected = uiState.selectedIds.contains(item.id),
                        selectionMode = uiState.selectionMode,
                        onClick = { if (uiState.selectionMode) actions.toggleSelect(item.id) else actions.showDetail(item.id) },
                        onLongClick = { actions.toggleSelect(item.id) },
                    )
                }
            }
        } else {
            LazyColumn(
                contentPadding = PaddingValues(start = LumaSpace.Lg, end = LumaSpace.Lg, top = LumaSpace.Sm, bottom = 32.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                items(uiState.resources, key = { it.id }) { item ->
                    ResourceListRow(
                        card = item,
                        selected = uiState.selectedIds.contains(item.id),
                        selectionMode = uiState.selectionMode,
                        onClick = { if (uiState.selectionMode) actions.toggleSelect(item.id) else actions.showDetail(item.id) },
                        onLongClick = { actions.toggleSelect(item.id) },
                    )
                }
            }
        }
    }
}

@Composable
private fun CoverGlyphBox(contentType: String, modifier: Modifier = Modifier, labelSize: Int = 24) {
    val p = LumaTheme.palette
    val glyph = when (contentType) {
        "video" -> "视"
        "audio" -> "音"
        "image" -> "图"
        "comic" -> "漫"
        "pan" -> "盘"
        else -> "件"
    }
    val (bg, fg) = when (contentType) {
        "video" -> p.accentSoft to p.accent
        "audio" -> p.success.copy(alpha = 0.14f) to p.success
        "image" -> p.warning.copy(alpha = 0.14f) to p.warning
        "comic" -> p.activePill to p.textSecondary
        else -> p.activePill to p.textMuted
    }
    Box(
        modifier = modifier.clip(RoundedCornerShape(12.dp)).background(bg),
        contentAlignment = Alignment.Center,
    ) {
        Text(glyph, style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold, color = fg)
    }
}

@Composable
private fun StateBadge(card: LibraryResourceUi) {
    val p = LumaTheme.palette
    val isOk = card.stateCode == "ok"
    LumaStatusPill(
        label = card.stateLabel,
        tint = if (isOk) p.success else p.danger,
    )
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ResourceGridCard(
    card: LibraryResourceUi,
    selected: Boolean,
    selectionMode: Boolean,
    onClick: () -> Unit,
    onLongClick: () -> Unit,
) {
    val p = LumaTheme.palette
    val shape = RoundedCornerShape(18.dp)
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .clip(shape)
            .combinedClickable(onClick = onClick, onLongClick = onLongClick),
        shape = shape,
        color = if (selected) p.accentSoft else p.surface,
        border = BorderStroke(if (selected) 1.5.dp else 0.5.dp, if (selected) p.accent else p.separator),
        tonalElevation = 0.dp,
        shadowElevation = 0.dp,
    ) {
        Column(modifier = Modifier.padding(10.dp)) {
            Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.TopEnd) {
                CoverGlyphBox(card.contentType, modifier = Modifier.fillMaxWidth().height(88.dp))
                if (card.favorite) {
                    Surface(
                        color = p.surface.copy(alpha = 0.92f),
                        shape = CircleShape,
                        border = BorderStroke(0.5.dp, p.separator),
                        modifier = Modifier.padding(6.dp),
                    ) {
                        Icon(
                            Icons.Rounded.Favorite,
                            contentDescription = "已收藏",
                            tint = p.accent,
                            modifier = Modifier.padding(5.dp).size(16.dp),
                        )
                    }
                }
            }
            Spacer(Modifier.height(8.dp))
            Text(card.title, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold, color = p.textPrimary, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(card.subtitle, style = MaterialTheme.typography.bodySmall, color = p.textSecondary, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Spacer(Modifier.height(6.dp))
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                Text(card.format, style = MaterialTheme.typography.labelSmall, color = p.textMuted, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                StateBadge(card)
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ResourceListRow(
    card: LibraryResourceUi,
    selected: Boolean,
    selectionMode: Boolean,
    onClick: () -> Unit,
    onLongClick: () -> Unit,
) {
    val p = LumaTheme.palette
    val shape = RoundedCornerShape(16.dp)
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 68.dp)
            .clip(shape)
            .combinedClickable(onClick = onClick, onLongClick = onLongClick),
        shape = shape,
        color = if (selected) p.accentSoft else p.surface,
        border = BorderStroke(if (selected) 1.5.dp else 0.5.dp, if (selected) p.accent else p.separator),
        tonalElevation = 0.dp,
        shadowElevation = 0.dp,
    ) {
        Row(modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            CoverGlyphBox(card.contentType, modifier = Modifier.size(52.dp))
            Spacer(Modifier.width(12.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(card.title, style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.Medium, color = p.textPrimary, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(
                    "${card.subtitle} · ${card.format}${if (card.favorite) " · 已收藏" else ""}${if (card.tags.isNotEmpty()) " · " + card.tags.joinToString("/") else ""}",
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            Spacer(Modifier.width(8.dp))
            StateBadge(card)
        }
    }
}

@Composable
private fun DetailSheetContent(card: LibraryResourceUi, actions: SmartLibraryActions) {
    val p = LumaTheme.palette
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 24.dp, vertical = 8.dp)
            .padding(bottom = 32.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            CoverGlyphBox(card.contentType, modifier = Modifier.size(64.dp))
            Spacer(Modifier.width(16.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(card.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold, color = p.textPrimary)
                Text(card.workTitle, style = MaterialTheme.typography.bodyMedium, color = p.textSecondary)
            }
            IconButton(onClick = { actions.toggleFavorite(card.id) }, modifier = Modifier.size(48.dp)) {
                Icon(
                    Icons.Rounded.Favorite,
                    contentDescription = if (card.favorite) "取消收藏" else "收藏",
                    tint = if (card.favorite) p.accent else p.textMuted,
                )
            }
        }
        Spacer(Modifier.height(12.dp))
        LumaHairline()
        Spacer(Modifier.height(12.dp))
        DetailRow("来源", card.sourceId.ifBlank { "本机" })
        if (card.author.isNotBlank()) DetailRow("作者", card.author)
        DetailRow("格式 / 画质", "${card.format} · ${card.qualityLabel}")
        DetailRow("大小", formatSize(card.sizeBytes))
        Row(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("文件状态", modifier = Modifier.width(88.dp), style = MaterialTheme.typography.bodyMedium, color = p.textSecondary)
            StateBadge(card)
        }
        if (card.tags.isNotEmpty()) DetailRow("标签", card.tags.joinToString("、"))
        DetailRow("位置", card.locator)

        Spacer(Modifier.height(16.dp))
        Button(
            onClick = { actions.openResource(card.id) },
            modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = 48.dp),
            shape = CircleShape,
            colors = ButtonDefaults.buttonColors(
                containerColor = MaterialTheme.colorScheme.primary,
                contentColor = MaterialTheme.colorScheme.onPrimary,
            ),
        ) { Text("打开", maxLines = 1, softWrap = false) }
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
            OutlinedButton(
                onClick = { actions.pickRelocate(card.id) },
                modifier = Modifier.weight(1f).defaultMinSize(minHeight = 48.dp),
                shape = CircleShape,
                border = BorderStroke(0.5.dp, p.separator),
            ) { Text("重新定位", color = p.textPrimary, maxLines = 1, softWrap = false) }
            OutlinedButton(
                onClick = { actions.toggleFavorite(card.id) },
                modifier = Modifier.weight(1f).defaultMinSize(minHeight = 48.dp),
                shape = CircleShape,
                border = BorderStroke(0.5.dp, p.separator),
            ) { Text(if (card.favorite) "取消收藏" else "收藏", color = p.textPrimary, maxLines = 1, softWrap = false) }
        }
        if (card.sourceUrl.startsWith("https://") || card.sourceUrl.startsWith("http://")) {
            Spacer(Modifier.height(4.dp))
            TextButton(
                onClick = { actions.openSourcePage(card.id) },
                modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = 48.dp),
            ) { Text("打开来源网页", color = p.accent, maxLines = 1, softWrap = false) }
        }
        TextButton(
            onClick = { actions.removeSingleFromLibrary(card.id) },
            modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = 48.dp),
        ) { Text("仅从列表移出（不删除文件）", color = p.danger, maxLines = 1, softWrap = false) }
    }
}

@Composable
private fun DetailRow(label: String, value: String) {
    val p = LumaTheme.palette
    Row(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
        Text(label, modifier = Modifier.width(88.dp), style = MaterialTheme.typography.bodyMedium, color = p.textSecondary)
        Text(value, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, color = p.textPrimary)
    }
}

@Composable
private fun BookshelfTab(uiState: SmartLibraryUiState, actions: SmartLibraryActions) {
    val p = LumaTheme.palette
    Column(modifier = Modifier.fillMaxSize()) {
        LazyRow(
            contentPadding = PaddingValues(horizontal = LumaSpace.Lg, vertical = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            val filters = listOf("all" to "全部", "favorite" to "收藏", "following" to "追更", "local" to "本地")
            items(filters.size) { i ->
                val (k, label) = filters[i]
                LumaPillChip(
                    selected = uiState.bookshelfFilter == k,
                    label = label,
                    onClick = { actions.setBookshelfFilter(k) },
                )
            }
        }
        if (uiState.visibleBookshelf.isEmpty()) {
            LumaEmptyState(
                icon = Icons.AutoMirrored.Rounded.MenuBook,
                title = "书架暂无漫画",
                message = "下载漫画成品后会自动出现在这里。",
                modifier = Modifier.weight(1f),
            )
            return@Column
        }
        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(start = LumaSpace.Lg, end = LumaSpace.Lg, top = LumaSpace.Sm, bottom = 32.dp),
            verticalArrangement = Arrangement.spacedBy(LumaSpace.Md),
        ) {
            items(uiState.visibleBookshelf, key = { it.workId }) { work ->
                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                    Row(modifier = Modifier.padding(14.dp), verticalAlignment = Alignment.Top) {
                        CoverGlyphBox("comic", modifier = Modifier.size(72.dp))
                        Spacer(Modifier.width(12.dp))
                        Column(modifier = Modifier.weight(1f)) {
                            Text(work.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold, color = p.textPrimary, maxLines = 2, overflow = TextOverflow.Ellipsis)
                            Spacer(Modifier.height(2.dp))
                            Text(
                                "作者：${work.author.ifBlank { "未知" }} · 已下载 ${work.downloadedCount} 项",
                                style = MaterialTheme.typography.bodySmall,
                                color = p.textSecondary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text("最新：${work.latestTitle}", style = MaterialTheme.typography.bodySmall, color = p.textSecondary, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Spacer(Modifier.height(6.dp))
                            LumaStatusPill(
                                label = when {
                                    work.following -> "追更状态：追更中"
                                    work.isLocal -> "追更状态：本地作品（不自动联网）"
                                    else -> "追更状态：未开启追更"
                                },
                                tint = when {
                                    work.following -> p.accent
                                    work.isLocal -> p.textMuted
                                    else -> p.textSecondary
                                },
                            )
                            Spacer(Modifier.height(8.dp))
                            Row(
                                modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                OutlinedButton(
                                    onClick = { actions.toggleFollowWork(work.workId) },
                                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                                    shape = CircleShape,
                                    border = BorderStroke(0.5.dp, p.separator),
                                ) { Text(if (work.following) "暂停追更" else "开启追更", color = p.textPrimary, maxLines = 1, softWrap = false) }
                                OutlinedButton(
                                    onClick = { actions.checkBookshelfUpdates(work.workId) },
                                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                                    shape = CircleShape,
                                    border = BorderStroke(0.5.dp, p.separator),
                                ) { Text("检查更新", color = p.textPrimary, maxLines = 1, softWrap = false) }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun SubscriptionAutomationTab(
    uiState: SmartLibraryUiState,
    actions: SmartLibraryActions,
    onRequestAutoEnable: () -> Unit,
    onRequestAutoCheck: (String) -> Unit,
    onAddSubscription: () -> Unit,
) {
    val p = LumaTheme.palette
    LazyColumn(
        contentPadding = PaddingValues(start = LumaSpace.Lg, end = LumaSpace.Lg, top = LumaSpace.Sm, bottom = 32.dp),
        verticalArrangement = Arrangement.spacedBy(LumaSpace.Md),
        modifier = Modifier.fillMaxSize(),
    ) {
        item {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                Text("订阅与追更", style = MaterialTheme.typography.titleMedium, color = p.textPrimary, modifier = Modifier.weight(1f))
                OutlinedButton(
                    onClick = onAddSubscription,
                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                    shape = CircleShape,
                    border = BorderStroke(0.5.dp, p.separator),
                ) { Text("添加订阅", color = p.textPrimary, maxLines = 1, softWrap = false) }
            }
        }
        if (uiState.subscriptions.isEmpty()) {
            item {
                LumaEmptyState(
                    icon = Icons.AutoMirrored.Rounded.List,
                    title = "暂无订阅",
                    message = "订阅首次检查只建立基线，不会自动批量下载已有内容。",
                    actionLabel = "添加订阅",
                    onAction = onAddSubscription,
                )
            }
        } else {
            items(uiState.subscriptions.size) { i ->
                val sub = uiState.subscriptions[i]
                val subId = sub["subId"]?.toString().orEmpty()
                val paused = sub["paused"] == true
                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                    Column(modifier = Modifier.padding(14.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                            Text(
                                sub["title"]?.toString() ?: "未命名订阅",
                                style = MaterialTheme.typography.titleSmall,
                                fontWeight = FontWeight.SemiBold,
                                color = p.textPrimary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f),
                            )
                            Spacer(Modifier.width(8.dp))
                            LumaStatusPill(
                                label = "状态：${sub["statusText"]?.toString() ?: "未知"}",
                                tint = if (paused) p.warning else p.success,
                            )
                        }
                        Spacer(Modifier.height(4.dp))
                        Text(
                            "模式：${sub["mode"]?.toString() ?: "future_only"} · 已记录 ${sub["seenCount"]?.toString() ?: "0"} 项",
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textSecondary,
                        )
                        Text(
                            "提示：移动端检查由系统调度或手动触发，非精确到点执行。",
                            style = MaterialTheme.typography.labelSmall,
                            color = p.textMuted,
                        )
                        Spacer(Modifier.height(8.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            OutlinedButton(
                                onClick = { actions.toggleSubscriptionPaused(subId) },
                                modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                                shape = CircleShape,
                                border = BorderStroke(0.5.dp, p.separator),
                            ) { Text(if (paused) "恢复" else "暂停", color = p.textPrimary, maxLines = 1, softWrap = false) }
                            OutlinedButton(
                                onClick = { onRequestAutoCheck(subId) },
                                modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                                shape = CircleShape,
                                border = BorderStroke(0.5.dp, p.separator),
                            ) { Text("手动检查", color = p.textPrimary, maxLines = 1, softWrap = false) }
                        }
                    }
                }
            }
        }

        item {
            LumaHairline(modifier = Modifier.padding(vertical = 4.dp))
            LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                Row(modifier = Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("全局自动化", style = MaterialTheme.typography.titleMedium, color = p.textPrimary)
                        Spacer(Modifier.height(2.dp))
                        Text(
                            if (uiState.automationEnabled) "已开启（${if (uiState.automationPaused) "已暂停动作" else "运行中"}）" else "已关闭。开启前需明确确认；规则绝不删除文件或运行脚本。",
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textSecondary,
                        )
                    }
                    Spacer(Modifier.width(12.dp))
                    Switch(
                        checked = uiState.automationEnabled,
                        onCheckedChange = { checked ->
                            if (checked) onRequestAutoEnable() else actions.setAutomationEnabled(false, false)
                        },
                        colors = SwitchDefaults.colors(
                            checkedThumbColor = MaterialTheme.colorScheme.onPrimary,
                            checkedTrackColor = MaterialTheme.colorScheme.primary,
                        ),
                    )
                }
            }
        }

        item {
            LumaHairline(modifier = Modifier.padding(vertical = 4.dp))
            LumaSectionHeader("下载预设（内置方案摘要）")
        }
        items(uiState.presets, key = { it.id }) { preset ->
            LumaInsetGroup(cornerRadius = 16.dp, containerColor = p.surface) {
                Column(modifier = Modifier.padding(14.dp)) {
                    Text(preset.name, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, color = p.textPrimary)
                    Spacer(Modifier.height(4.dp))
                    Text(preset.summary, style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                }
            }
        }
        item {
            Text(uiState.customPresetSummary, style = MaterialTheme.typography.bodySmall, color = p.textMuted)
        }
    }
}

private fun formatSize(bytes: Long): String {
    if (bytes < 0) return "待定"
    if (bytes < 1024) return "$bytes B"
    if (bytes < 1024 * 1024) return String.format(java.util.Locale.ROOT, "%.1f KB", bytes / 1024.0)
    if (bytes < 1024 * 1024 * 1024) return String.format(java.util.Locale.ROOT, "%.1f MB", bytes / 1048576.0)
    return String.format(java.util.Locale.ROOT, "%.2f GB", bytes / 1073741824.0)
}

@Preview(showBackground = true, widthDp = 412, heightDp = 900)
@Composable
private fun SmartLibraryPreviewGrid() {
    val sample = listOf(
        LibraryResourceUi("1", "w1", "BV1", "示例视频：城市夜行记录", "示例作者", "城市夜行", "示例作者", "bilibili", "video", "MP4", "1080P", 268435456L, "可用", "ok", true, listOf("精选", "夜景"), "content://example/1", true, true),
        LibraryResourceUi("2", "w2", "WK2", "示例漫画 第01话", "示例作品", "示例漫画", "示例漫画家", "comic-local", "comic", "CBZ", "—", 7340032L, "可用", "ok", false, listOf("漫画"), "content://example/2", true, true),
        LibraryResourceUi("3", "w3", "WK3", "示例无损音乐曲目", "专辑名", "示例专辑", "音乐作者", "example.com", "audio", "FLAC", "原音质", 34500000L, "授权失效", "uri_revoked", false, emptyList(), "content://example/3", true, false),
        LibraryResourceUi("4", "w4", "WK4", "示例图片合集封面", "图片合集", "图片合集", "画师", "pan", "image", "PNG", "—", 2048576L, "缺失", "missing", true, listOf("图集"), "", false, false),
    )
    LinkExpressiveTheme {
        SmartLibraryScreenContent(
            uiState = SmartLibraryUiState(
                resources = sample,
                totalCount = 4,
                statusBanner = "预览模拟数据（非真实设备文件）",
            ),
        )
    }
}

@Preview(showBackground = true, widthDp = 412, heightDp = 900)
@Composable
private fun SmartLibraryPreviewShelf() {
    LinkExpressiveTheme {
        SmartLibraryScreenContent(
            uiState = SmartLibraryUiState(
                pageTab = 1,
                statusBanner = "预览模拟数据",
                bookshelf = listOf(
                    BookshelfWorkUi("w1", "预览作品：星海漫游", "示例作者", "mangadex", 12, "第12话 远航", favorite = true, following = true, isLocal = false, representativeId = "r1"),
                    BookshelfWorkUi("w2", "预览本地漫画集", "", "comic-local", 3, "卷三", favorite = false, following = false, isLocal = true, representativeId = "r2"),
                ),
            ),
        )
    }
}
