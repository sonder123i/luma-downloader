@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package app.link.mobile

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.List
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Favorite
import androidx.compose.material.icons.rounded.Menu
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.PrimaryScrollableTabRow
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import app.link.mobile.ui.theme.LinkExpressiveTheme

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

    Column(modifier = modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
        PrimaryScrollableTabRow(selectedTabIndex = uiState.pageTab) {
            Tab(selected = uiState.pageTab == 0, onClick = { actions.setPageTab(0) }, text = { Text("资源库") })
            Tab(selected = uiState.pageTab == 1, onClick = { actions.setPageTab(1) }, text = { Text("书架") })
            Tab(selected = uiState.pageTab == 2, onClick = { actions.setPageTab(2) }, text = { Text("订阅与规则") })
        }

        if (!uiState.statusBanner.isNullOrBlank()) {
            Surface(color = MaterialTheme.colorScheme.secondaryContainer, modifier = Modifier.fillMaxWidth()) {
                Row(modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        uiState.statusBanner,
                        modifier = Modifier.weight(1f),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSecondaryContainer,
                    )
                    TextButton(onClick = { actions.clearBanner() }) { Text("知道了") }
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
        ModalBottomSheet(onDismissRequest = { actions.closeDetail() }) {
            DetailSheetContent(detail, actions)
        }
    }

    // Confirm remove (index only, never disk files)
    if (showRemoveConfirm) {
        AlertDialog(
            onDismissRequest = { showRemoveConfirm = false },
            title = { Text("移出资源库？") },
            text = { Text("仅从列表移除，不删除文件。设备上的 ${uiState.selectedIds.size} 个文件仍会保留在原目录中。") },
            confirmButton = {
                TextButton(onClick = { showRemoveConfirm = false; actions.removeSelectedFromLibrary() }) { Text("仅从列表移除") }
            },
            dismissButton = { TextButton(onClick = { showRemoveConfirm = false }) { Text("取消") } },
        )
    }

    // Tag add dialog
    if (tagDialogOpen) {
        var tagInput by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { tagDialogOpen = false },
            title = { Text("批量添加标签") },
            text = {
                OutlinedTextField(
                    value = tagInput,
                    onValueChange = { tagInput = it },
                    singleLine = true,
                    label = { Text("标签名称") },
                    placeholder = { Text("例如：待看、精选") },
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    if (tagInput.isNotBlank()) actions.applyTagToSelected(tagInput)
                    tagDialogOpen = false
                }) { Text("添加") }
            },
            dismissButton = { TextButton(onClick = { tagDialogOpen = false }) { Text("取消") } },
        )
    }

    // Global automation enable explicit confirm
    if (showAutoEnableConfirm) {
        AlertDialog(
            onDismissRequest = { showAutoEnableConfirm = false },
            title = { Text("开启自动化规则？") },
            text = { Text("开启后，已配置为自动动作的订阅仍需单独确认规则才会执行。规则绝不删除文件、绝不执行脚本或命令，也不会覆盖已有文件。") },
            confirmButton = {
                TextButton(onClick = {
                    showAutoEnableConfirm = false
                    actions.setAutomationEnabled(true, false)
                }) { Text("我已了解，开启") }
            },
            dismissButton = { TextButton(onClick = { showAutoEnableConfirm = false }) { Text("取消") } },
        )
    }

    // Subscription auto-action confirmation before auto-download
    val autoSubId = pendingAutoSubId.value
    if (autoSubId != null) {
        AlertDialog(
            onDismissRequest = { pendingAutoSubId.value = null },
            title = { Text("确认本次自动下载？") },
            text = { Text("仅当全局自动化已开启且该订阅设置为「自动」时，本次检查才会自动排队新内容。规则绝不删除文件。是否确认执行？") },
            confirmButton = {
                TextButton(onClick = {
                    actions.checkSubscription(autoSubId, true)
                    pendingAutoSubId.value = null
                }) { Text("确认并检查") }
            },
            dismissButton = {
                Row {
                    TextButton(onClick = {
                        actions.checkSubscription(autoSubId, false)
                        pendingAutoSubId.value = null
                    }) { Text("只看不下载") }
                    TextButton(onClick = { pendingAutoSubId.value = null }) { Text("取消") }
                }
            },
        )
    }

    if (addSubDialogOpen) {
        var name by remember { mutableStateOf("") }
        var url by remember { mutableStateOf("") }
        var includeExisting by remember { mutableStateOf(false) }
        AlertDialog(
            onDismissRequest = { addSubDialogOpen = false },
            title = { Text("添加订阅") },
            text = {
                Column {
                    OutlinedTextField(value = name, onValueChange = { name = it }, singleLine = true, label = { Text("订阅名称") })
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(value = url, onValueChange = { url = it }, singleLine = true, label = { Text("来源标识或 https 链接") })
                    Spacer(Modifier.height(8.dp))
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Switch(checked = includeExisting, onCheckedChange = { includeExisting = it })
                        Spacer(Modifier.width(8.dp))
                        Text("首次纳入已有内容（默认仅跟踪未来更新）", style = MaterialTheme.typography.bodySmall)
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    actions.saveSubscription(name, url, if (includeExisting) "include_existing" else "future_only")
                    addSubDialogOpen = false
                }) { Text("保存") }
            },
            dismissButton = { TextButton(onClick = { addSubDialogOpen = false }) { Text("取消") } },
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
    Column(modifier = Modifier.fillMaxSize()) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            OutlinedTextField(
                value = uiState.query,
                onValueChange = { actions.setQuery(it) },
                singleLine = true,
                modifier = Modifier.weight(1f),
                placeholder = { Text("搜索标题、作者、标签…", maxLines = 1, overflow = TextOverflow.Ellipsis) },
                leadingIcon = { Icon(Icons.Rounded.Search, contentDescription = "搜索") },
                trailingIcon = {
                    if (uiState.query.isNotEmpty()) {
                        IconButton(onClick = { actions.setQuery("") }) { Icon(Icons.Rounded.Close, contentDescription = "清空搜索") }
                    }
                },
            )
            IconButton(onClick = { actions.setViewMode(if (uiState.viewMode == SmartLibraryViewMode.GRID) SmartLibraryViewMode.LIST else SmartLibraryViewMode.GRID) }) {
                Icon(
                    if (uiState.viewMode == SmartLibraryViewMode.GRID) Icons.AutoMirrored.Rounded.List else Icons.Rounded.Menu,
                    contentDescription = if (uiState.viewMode == SmartLibraryViewMode.GRID) "切换为列表" else "切换为网格",
                )
            }
            IconButton(onClick = { if (uiState.totalCount == 0 && !uiState.busy) actions.syncSources() else actions.refresh() }) {
                Icon(Icons.Rounded.Refresh, contentDescription = "刷新列表")
            }
        }

        LazyRow(
            contentPadding = PaddingValues(horizontal = 16.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            items(CategoryChips.size) { i ->
                val (key, label) = CategoryChips[i]
                FilterChip(selected = uiState.category == key, onClick = { actions.setCategory(key) }, label = { Text(label) })
            }
        }

        if (uiState.selectionMode) {
            Surface(color = MaterialTheme.colorScheme.surfaceVariant, modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(horizontal = 12.dp, vertical = 4.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                        Text("已选 ${uiState.selectedIds.size} 项", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
                        TextButton(onClick = { actions.selectAllVisible() }) { Text("全选当前") }
                        TextButton(onClick = { actions.clearSelection() }) { Text("取消选择") }
                    }
                    LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        item {
                            TextButton(onClick = { actions.toggleFavoriteForSelected() }) {
                                Text(if (uiState.selectedAllFavorite) "取消收藏" else "收藏")
                            }
                        }
                        item { TextButton(onClick = onRequestTag) { Text("加标签") } }
                        item { TextButton(onClick = onRequestRemove) { Text("移出资源库") } }
                    }
                }
            }
        } else {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    "共 ${uiState.totalCount} 项 · 点击卡片看详情，长按多选",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.weight(1f),
                )
                TextButton(onClick = { actions.syncSources() }, enabled = !uiState.busy) {
                    Text(if (uiState.busy) "同步中…" else "同步下载记录")
                }
            }
        }

        if (uiState.resources.isEmpty()) {
            Column(
                modifier = Modifier.fillMaxSize().padding(32.dp),
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text("当前筛选下暂无资源", style = MaterialTheme.typography.titleMedium)
                Spacer(Modifier.height(8.dp))
                Text(
                    "可点击下方按钮读取本机已完成的下载记录，或将文件从其他应用分享导入。",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Spacer(Modifier.height(16.dp))
                Button(onClick = { actions.syncSources() }, enabled = !uiState.busy) {
                    Text(if (uiState.busy) "正在同步…" else "同步本地下载记录")
                }
            }
            return@Column
        }

        if (uiState.viewMode == SmartLibraryViewMode.GRID) {
            LazyVerticalGrid(
                columns = GridCells.Adaptive(minSize = 160.dp),
                contentPadding = PaddingValues(16.dp),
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
                contentPadding = PaddingValues(vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp),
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
    val glyph = when (contentType) {
        "video" -> "视"
        "audio" -> "音"
        "image" -> "图"
        "comic" -> "漫"
        "pan" -> "盘"
        else -> "件"
    }
    val bg = when (contentType) {
        "video" -> MaterialTheme.colorScheme.primaryContainer
        "audio" -> MaterialTheme.colorScheme.tertiaryContainer
        "image" -> MaterialTheme.colorScheme.secondaryContainer
        "comic" -> MaterialTheme.colorScheme.surfaceVariant
        else -> MaterialTheme.colorScheme.surfaceContainerHighest
    }
    Box(
        modifier = modifier.clip(RoundedCornerShape(12.dp)).background(bg),
        contentAlignment = Alignment.Center,
    ) {
        Text(glyph, style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun StateBadge(card: LibraryResourceUi) {
    val isOk = card.stateCode == "ok"
    val bg = if (isOk) MaterialTheme.colorScheme.secondaryContainer else MaterialTheme.colorScheme.errorContainer
    val fg = if (isOk) MaterialTheme.colorScheme.onSecondaryContainer else MaterialTheme.colorScheme.onErrorContainer
    Surface(color = bg, shape = RoundedCornerShape(6.dp)) {
        Text(
            card.stateLabel,
            style = MaterialTheme.typography.labelSmall,
            color = fg,
            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
        )
    }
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
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .border(
                width = if (selected) 2.dp else 1.dp,
                color = if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outlineVariant,
                shape = RoundedCornerShape(16.dp),
            )
            .combinedClickable(onClick = onClick, onLongClick = onLongClick),
        colors = CardDefaults.cardColors(
            containerColor = if (selected) MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.35f) else MaterialTheme.colorScheme.surface,
        ),
    ) {
        Column(modifier = Modifier.padding(10.dp)) {
            Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.TopEnd) {
                CoverGlyphBox(card.contentType, modifier = Modifier.fillMaxWidth().height(88.dp))
                if (card.favorite) {
                    Surface(color = MaterialTheme.colorScheme.surface.copy(alpha = 0.9f), shape = RoundedCornerShape(50), modifier = Modifier.padding(6.dp)) {
                        Icon(Icons.Rounded.Favorite, contentDescription = "已收藏", tint = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(4.dp).size(16.dp))
                    }
                }
            }
            Spacer(Modifier.height(8.dp))
            Text(card.title, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(card.subtitle, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Spacer(Modifier.height(6.dp))
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                Text(card.format, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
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
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 68.dp)
            .combinedClickable(onClick = onClick, onLongClick = onLongClick),
        color = if (selected) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surface,
    ) {
        Row(modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            CoverGlyphBox(card.contentType, modifier = Modifier.size(52.dp))
            Spacer(Modifier.width(12.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(card.title, style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.Medium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(
                    "${card.subtitle} · ${card.format}${if (card.favorite) " · 已收藏" else ""}${if (card.tags.isNotEmpty()) " · " + card.tags.joinToString("/") else ""}",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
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
    Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 8.dp).padding(bottom = 32.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            CoverGlyphBox(card.contentType, modifier = Modifier.size(64.dp))
            Spacer(Modifier.width(16.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(card.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                Text(card.workTitle, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            IconButton(onClick = { actions.toggleFavorite(card.id) }) {
                Icon(
                    Icons.Rounded.Favorite,
                    contentDescription = if (card.favorite) "取消收藏" else "收藏",
                    tint = if (card.favorite) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outline,
                )
            }
        }
        Spacer(Modifier.height(12.dp))
        HorizontalDivider()
        Spacer(Modifier.height(12.dp))
        DetailRow("来源", card.sourceId.ifBlank { "本机" })
        if (card.author.isNotBlank()) DetailRow("作者", card.author)
        DetailRow("格式 / 画质", "${card.format} · ${card.qualityLabel}")
        DetailRow("大小", formatSize(card.sizeBytes))
        Row(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("文件状态", modifier = Modifier.width(88.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
            StateBadge(card)
        }
        if (card.tags.isNotEmpty()) DetailRow("标签", card.tags.joinToString("、"))
        DetailRow("位置", card.locator)

        Spacer(Modifier.height(16.dp))
        Button(onClick = { actions.openResource(card.id) }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
            Text("打开")
        }
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
            OutlinedButton(onClick = { actions.pickRelocate(card.id) }, modifier = Modifier.weight(1f).heightIn(min = 48.dp)) {
                Text("重新定位")
            }
            OutlinedButton(onClick = { actions.toggleFavorite(card.id) }, modifier = Modifier.weight(1f).heightIn(min = 48.dp)) {
                Text(if (card.favorite) "取消收藏" else "收藏")
            }
        }
        if (card.sourceUrl.startsWith("https://") || card.sourceUrl.startsWith("http://")) {
            Spacer(Modifier.height(8.dp))
            TextButton(onClick = { actions.openSourcePage(card.id) }, modifier = Modifier.fillMaxWidth()) {
                Text("打开来源网页")
            }
        }
        TextButton(onClick = { actions.removeSingleFromLibrary(card.id) }, modifier = Modifier.fillMaxWidth()) {
            Text("仅从列表移出（不删除文件）")
        }
    }
}

@Composable
private fun DetailRow(label: String, value: String) {
    Row(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
        Text(label, modifier = Modifier.width(88.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(value, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
    }
}

@Composable
private fun BookshelfTab(uiState: SmartLibraryUiState, actions: SmartLibraryActions) {
    Column(modifier = Modifier.fillMaxSize()) {
        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("all" to "全部", "favorite" to "收藏", "following" to "追更", "local" to "本地").forEach { (k, label) ->
                item { FilterChip(selected = uiState.bookshelfFilter == k, onClick = { actions.setBookshelfFilter(k) }, label = { Text(label) }) }
            }
        }
        if (uiState.visibleBookshelf.isEmpty()) {
            Box(modifier = Modifier.fillMaxSize().padding(32.dp), contentAlignment = Alignment.Center) {
                Text("书架暂无漫画，下载漫画成品后会自动出现在这里。", color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            return@Column
        }
        LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            items(uiState.visibleBookshelf, key = { it.workId }) { work ->
                Card(modifier = Modifier.fillMaxWidth()) {
                    Row(modifier = Modifier.padding(12.dp), verticalAlignment = Alignment.Top) {
                        CoverGlyphBox("comic", modifier = Modifier.size(72.dp))
                        Spacer(Modifier.width(12.dp))
                        Column(modifier = Modifier.weight(1f)) {
                            Text(work.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                            Text(
                                "作者：${work.author.ifBlank { "未知" }} · 已下载 ${work.downloadedCount} 项",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                            Text("最新：${work.latestTitle}", style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Text(
                                when {
                                    work.following -> "追更状态：追更中"
                                    work.isLocal -> "追更状态：本地作品（不自动联网）"
                                    else -> "追更状态：未开启追更"
                                },
                                style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.primary,
                            )
                            Spacer(Modifier.height(6.dp))
                            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                item {
                                    OutlinedButton(onClick = { actions.toggleFollowWork(work.workId) }) {
                                        Text(if (work.following) "暂停追更" else "开启追更")
                                    }
                                }
                                item {
                                    OutlinedButton(onClick = { actions.checkBookshelfUpdates(work.workId) }) { Text("检查更新") }
                                }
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
    LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxSize()) {
        item {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                Text("订阅与追更", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                OutlinedButton(onClick = onAddSubscription) { Text("添加订阅") }
            }
        }
        if (uiState.subscriptions.isEmpty()) {
            item {
                Text("暂无订阅。订阅首次检查只建立基线，不会自动批量下载已有内容。", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        } else {
            items(uiState.subscriptions.size) { i ->
                val sub = uiState.subscriptions[i]
                val subId = sub["subId"]?.toString().orEmpty()
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(16.dp)) {
                        Text(sub["title"]?.toString() ?: "未命名订阅", style = MaterialTheme.typography.titleSmall)
                        Spacer(Modifier.height(4.dp))
                        Text("状态：${sub["statusText"]?.toString() ?: "未知"}", style = MaterialTheme.typography.bodySmall)
                        Text("模式：${sub["mode"]?.toString() ?: "future_only"} · 已记录 ${sub["seenCount"]?.toString() ?: "0"} 项", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Text("提示：移动端检查由系统调度或手动触发，非精确到点执行。", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Spacer(Modifier.height(8.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(onClick = { actions.toggleSubscriptionPaused(subId) }) {
                                Text(if (sub["paused"] == true) "恢复" else "暂停")
                            }
                            OutlinedButton(onClick = { onRequestAutoCheck(subId) }) { Text("手动检查") }
                        }
                    }
                }
            }
        }

        item {
            HorizontalDivider(modifier = Modifier.padding(vertical = 8.dp))
            Card(modifier = Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)) {
                Row(modifier = Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("全局自动化", style = MaterialTheme.typography.titleMedium)
                        Text(
                            if (uiState.automationEnabled) "已开启（${if (uiState.automationPaused) "已暂停动作" else "运行中"}）" else "已关闭。开启前需明确确认；规则绝不删除文件或运行脚本。",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Switch(
                        checked = uiState.automationEnabled,
                        onCheckedChange = { checked ->
                            if (checked) onRequestAutoEnable() else actions.setAutomationEnabled(false, false)
                        },
                    )
                }
            }
        }

        item {
            HorizontalDivider(modifier = Modifier.padding(vertical = 8.dp))
            Text("下载预设（内置方案摘要）", style = MaterialTheme.typography.titleMedium)
        }
        items(uiState.presets, key = { it.id }) { preset ->
            Card(modifier = Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text(preset.name, style = MaterialTheme.typography.titleSmall)
                    Spacer(Modifier.height(4.dp))
                    Text(preset.summary, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        item {
            Text(uiState.customPresetSummary, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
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
