package app.link.mobile

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyGridState
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items as gridItems
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.MenuBook
import androidx.compose.material.icons.rounded.Bookmark
import androidx.compose.material.icons.rounded.BookmarkBorder
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.FolderOpen
import androidx.compose.material.icons.rounded.Public
import androidx.compose.material.icons.rounded.Queue
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.SwapVert
import androidx.compose.material.icons.rounded.UnfoldMore
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import me.saket.cascade.CascadeDropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.link.mobile.ui.components.LumaCoverImage
import app.link.mobile.ui.components.LumaEmptyState
import app.link.mobile.ui.components.LumaHairline
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.components.LumaSegmentedControl
import app.link.mobile.ui.components.LumaSkeleton
import app.link.mobile.ui.components.LumaStatusPill
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.launch
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.animation.animateContentSize

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
internal fun ComicScreen(
    controller: ComicController,
    modifier: Modifier = Modifier,
) {
    val st by controller.state.collectAsStateWithLifecycle()
    val gridPos = remember(st.browseMode) { controller.savedGridPosition(st.browseMode) }
    val gridState = remember(st.browseMode) {
        LazyGridState(
            firstVisibleItemIndex = gridPos[0],
            firstVisibleItemScrollOffset = gridPos[1],
        )
    }
    LaunchedEffect(gridState, st.browseMode) {
        snapshotFlow { gridState.isScrollInProgress }
            .distinctUntilChanged()
            .collect { scrolling ->
                if (!scrolling) {
                    controller.saveGridPosition(st.browseMode, gridState.firstVisibleItemIndex, gridState.firstVisibleItemScrollOffset)
                }
            }
    }
    var input by remember { mutableStateOf("") }
    var searchExpanded by remember { mutableStateOf(false) }
    var sourceMenuOpen by remember { mutableStateOf(false) }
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
        cursorColor = p.accent,
    )

    val chapterRows = st.chapterRows
    val checkedKeys = remember(st.selectedKeys) { st.selectedKeys.toHashSet() }
    val detailList = rememberLazyListState()
    val scope = rememberCoroutineScope()
    var more by remember(st.workTitle) { mutableStateOf(false) }
    var outputOpen by remember(st.workTitle) { mutableStateOf(false) }
    LaunchedEffect(st.workTitle) { if (st.workTitle.isNotEmpty()) detailList.scrollToItem(0) }

    val treeLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocumentTree(),
    ) { uri -> if (uri != null) controller.importLocalTree(uri) }

    LaunchedEffect(st.sourceCooldownSec > 0) {
        while (st.sourceCooldownSec > 0) {
            kotlinx.coroutines.delay(1000L)
            controller.refreshSourceHealth()
        }
    }

    // Auto-load discover grid when opening the Comic tab for the first time
    LaunchedEffect(st.pageTab, st.onlineEnabled, st.workTitle) {
        if (st.pageTab == 0 && st.onlineEnabled && st.workTitle.isEmpty() && st.discoverItems.isEmpty() && !st.discoverBusy && st.errorText.isEmpty()) {
            controller.loadDiscover("update")
        }
    }

    // Back press on detail view returns to the discover grid
    BackHandler(enabled = st.pageTab == 0 && st.workTitle.isNotEmpty()) {
        controller.clearActiveWork()
    }

    val activeTaskCount = st.tasks.count {
        it.status in listOf("downloading", "packaging", "queued", "paused", "resolving", "verifying")
    }

    Box(
        modifier = modifier
            .fillMaxSize()
            .background(p.bg),
    ) {

        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(horizontal = LumaSpace.Lg),
            verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
        ) {
            // Top segmented tab bar: 发现 / 任务 / 成品库 (sliding pill + haptics)
            LumaSegmentedControl(
                items = listOf(
                    if (st.workTitle.isNotEmpty()) "详情" else "发现",
                    if (activeTaskCount > 0) "任务 ($activeTaskCount)" else "任务",
                    "成品库",
                ),
                selectedIndex = st.pageTab,
                onSelect = { idx ->
                    controller.setPageTab(idx)
                    if (idx == 2) controller.refreshLibrary()
                },
                modifier = Modifier.padding(top = 6.dp),
            )

            // Transient notice / error banner (hide redundant "已加载…目录" banner on detail view)
            val showNotice = st.noticeText.isNotEmpty() && !(st.pageTab == 0 && st.workTitle.isNotEmpty() && st.noticeText.startsWith("已加载"))
            if (st.errorText.isNotEmpty() || showNotice) {
                val isErr = st.errorText.isNotEmpty()
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    color = if (isErr) p.danger.copy(alpha = 0.12f) else p.surface,
                    border = BorderStroke(0.5.dp, if (isErr) p.danger.copy(alpha = 0.4f) else p.separator),
                    shape = RoundedCornerShape(14.dp),
                ) {
                    Text(
                        text = if (isErr) st.errorText else st.noticeText,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                        style = MaterialTheme.typography.bodySmall,
                        color = if (isErr) p.danger else p.textSecondary,
                    )
                }
            }

            when (st.pageTab) {
                0 -> {
                    if (st.workTitle.isEmpty()) {
                        // ===== Discover Grid View (Reference Image 1) =====
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Row(
                                horizontalArrangement = Arrangement.spacedBy(18.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                modifier = Modifier.weight(1f),
                            ) {
                                listOf(
                                    "update" to "更新",
                                    "category" to "分类",
                                    "ranking" to "排行",
                                ).forEach { (mode, label) ->
                                    val active = st.browseMode == mode
                                    Column(
                                        horizontalAlignment = Alignment.CenterHorizontally,
                                        modifier = Modifier
                                            .clickable { controller.loadDiscover(mode) }
                                            .padding(vertical = 4.dp),
                                    ) {
                                        Text(
                                            text = label,
                                            style = MaterialTheme.typography.titleMedium,
                                            fontWeight = if (active) FontWeight.Bold else FontWeight.Medium,
                                            color = if (active) p.textPrimary else p.textSecondary,
                                        )
                                        Spacer(Modifier.height(3.dp))
                                        Box(
                                            modifier = Modifier
                                                .width(18.dp)
                                                .height(2.5.dp)
                                                .clip(CircleShape)
                                                .background(if (active) p.accent else Color.Transparent),
                                        )
                                    }
                                }
                            }
                            IconButton(onClick = { controller.openFavorites() }, modifier = Modifier.size(48.dp)) {
                                Icon(
                                    Icons.Rounded.Bookmark,
                                    contentDescription = "收藏列表（${st.favoriteCount}）",
                                    tint = if (st.favoriteCount > 0) p.accent else p.textPrimary,
                                    modifier = Modifier.size(20.dp),
                                )
                            }
                            IconButton(onClick = { treeLauncher.launch(null) }, modifier = Modifier.size(40.dp)) {
                                Icon(Icons.Rounded.FolderOpen, contentDescription = "本地图片目录", tint = p.textPrimary, modifier = Modifier.size(20.dp))
                            }
                            IconButton(onClick = { searchExpanded = !searchExpanded }, modifier = Modifier.size(40.dp)) {
                                Icon(Icons.Rounded.Search, contentDescription = "搜索", tint = if (searchExpanded) p.accent else p.textPrimary, modifier = Modifier.size(20.dp))
                            }
                            IconButton(onClick = { controller.loadDiscover(st.browseMode) }, modifier = Modifier.size(40.dp)) {
                                Icon(Icons.Rounded.Refresh, contentDescription = "刷新", tint = p.textPrimary, modifier = Modifier.size(20.dp))
                            }
                        }

                        AnimatedVisibility(visible = searchExpanded) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                OutlinedTextField(
                                    value = input,
                                    onValueChange = { input = it },
                                    modifier = Modifier.weight(1f),
                                    singleLine = true,
                                    enabled = st.onlineEnabled && !st.busy,
                                    shape = RoundedCornerShape(14.dp),
                                    colors = fieldColors,
                                    placeholder = { Text("关键词 / MangaDex 链接或 UUID", style = MaterialTheme.typography.bodySmall, color = p.textMuted) },
                                )
                                Button(
                                    onClick = { controller.searchOrOpen(input) },
                                    enabled = st.onlineEnabled && !st.busy && input.isNotBlank(),
                                    shape = CircleShape,
                                    colors = ButtonDefaults.buttonColors(
                                        containerColor = MaterialTheme.colorScheme.primary,
                                        contentColor = MaterialTheme.colorScheme.onPrimary,
                                    ),
                                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                                ) { Text(if (st.busy) "搜索中" else "搜索") }
                            }
                        }

                        // Three-column cover grid
                        Box(modifier = Modifier.weight(1f).fillMaxWidth()) {
                            when {
                                !st.enabled -> {
                                    LumaEmptyState(
                                        icon = Icons.AutoMirrored.Rounded.MenuBook,
                                        title = "漫画功能已关闭",
                                        message = "点击右下角来源胶囊可重新开启；旧成品仍保留在成品库。",
                                    )
                                }
                                !st.onlineEnabled -> {
                                    LumaEmptyState(
                                        icon = Icons.Rounded.FolderOpen,
                                        title = "在线源已关闭",
                                        message = "可点击右上角文件夹图标导入本地图片目录成书，或在右下角重新开启在线源。",
                                        actionLabel = "导入本地图片目录",
                                        onAction = { treeLauncher.launch(null) },
                                    )
                                }
                                st.discoverBusy && st.discoverItems.isEmpty() -> {
                                    LazyVerticalGrid(
                                        columns = GridCells.Fixed(3),
                                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                                        verticalArrangement = Arrangement.spacedBy(12.dp),
                                        contentPadding = PaddingValues(top = 4.dp, bottom = 72.dp),
                                        userScrollEnabled = false,
                                        modifier = Modifier.fillMaxSize(),
                                    ) {
                                        items(count = 9) { _ ->
                                            LumaSkeleton(
                                                modifier = Modifier.fillMaxWidth().aspectRatio(0.72f),
                                                cornerRadius = 12.dp,
                                            )
                                        }
                                    }
                                }
                                st.discoverItems.isEmpty() -> {
                                    LumaEmptyState(
                                        icon = Icons.AutoMirrored.Rounded.MenuBook,
                                        title = "暂无发现内容",
                                        message = "点击刷新加载最新更新，或点击右上角搜索作品与导入本地目录。",
                                        actionLabel = "刷新列表",
                                        onAction = { controller.loadDiscover(st.browseMode) },
                                    )
                                }
                                else -> {
                                    LazyVerticalGrid(
                                        state = gridState,
                                        columns = GridCells.Fixed(3),
                                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                                        verticalArrangement = Arrangement.spacedBy(12.dp),
                                        contentPadding = PaddingValues(top = 4.dp, bottom = 72.dp),
                                        modifier = Modifier.fillMaxSize(),
                                    ) {
                                        gridItems(st.discoverItems, key = { "${it.sourceId}:${it.workId}" }) { item ->
                                            Box(
                                                modifier = Modifier
                                                    .fillMaxWidth()
                                                    .aspectRatio(0.72f)
                                                    .clip(RoundedCornerShape(12.dp))
                                                    .clickable { controller.openDiscoverItem(item) },
                                            ) {
                                                LumaCoverImage(
                                                    url = item.coverUrl,
                                                    thumbnail = true,
                                                    contentDescription = item.title,
                                                    placeholderIcon = Icons.AutoMirrored.Rounded.MenuBook,
                                                    modifier = Modifier.fillMaxSize(),
                                                )
                                                Box(
                                                    modifier = Modifier
                                                        .fillMaxWidth()
                                                        .align(Alignment.BottomCenter)
                                                        .background(
                                                            Brush.verticalGradient(
                                                                listOf(Color.Transparent, Color(0xCC000000)),
                                                            ),
                                                        )
                                                        .padding(horizontal = 7.dp, vertical = 7.dp),
                                                ) {
                                                    Text(
                                                        text = item.title,
                                                        color = Color.White,
                                                        style = MaterialTheme.typography.labelSmall,
                                                        fontWeight = FontWeight.Medium,
                                                        maxLines = 2,
                                                        overflow = TextOverflow.Ellipsis,
                                                    )
                                                }
                                            }
                                        }
                                        item(span = { GridItemSpan(3) }) {
                                            Spacer(Modifier.height(8.dp))
                                        }
                                    }
                                }
                            }

                            // Floating source switcher pill (bottom-right, matching Reference Image 1)
                            Box(
                                modifier = Modifier
                                    .align(Alignment.BottomEnd)
                                    .padding(bottom = 12.dp),
                            ) {
                                Surface(
                                    onClick = { sourceMenuOpen = true },
                                    shape = CircleShape,
                                    color = p.chromeSurface,
                                    border = BorderStroke(0.5.dp, p.chromeBorder),
                                    shadowElevation = if (p.isDark) 4.dp else 6.dp,
                                ) {
                                    Row(
                                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                                    ) {
                                        Icon(Icons.Rounded.Public, contentDescription = null, tint = p.accent, modifier = Modifier.size(16.dp))
                                        Text(
                                            text = if (st.onlineEnabled) "MangaDex" else "仅本地",
                                            style = MaterialTheme.typography.labelMedium,
                                            fontWeight = FontWeight.SemiBold,
                                            color = p.textPrimary,
                                        )
                                        Icon(Icons.Rounded.UnfoldMore, contentDescription = "切换在线源", tint = p.textMuted, modifier = Modifier.size(15.dp))
                                    }
                                }
                                CascadeDropdownMenu(
                                    expanded = sourceMenuOpen,
                                    onDismissRequest = { sourceMenuOpen = false },
                                ) {
                                    st.availableSources.forEach { (sid, label) ->
                                        DropdownMenuItem(
                                            text = { Text(label, color = p.textPrimary) },
                                            onClick = {
                                                controller.selectSource(sid)
                                                sourceMenuOpen = false
                                            },
                                        )
                                    }
                                    LumaHairline()
                                    DropdownMenuItem(
                                        text = {
                                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                                                Text("启用在线源", color = p.textPrimary)
                                                Spacer(Modifier.width(12.dp))
                                                Switch(
                                                    checked = st.onlineEnabled,
                                                    onCheckedChange = { controller.setOnlineEnabled(it) },
                                                    colors = SwitchDefaults.colors(
                                                        checkedThumbColor = MaterialTheme.colorScheme.onPrimary,
                                                        checkedTrackColor = MaterialTheme.colorScheme.primary,
                                                    ),
                                                )
                                            }
                                        },
                                        onClick = { controller.setOnlineEnabled(!st.onlineEnabled) },
                                    )
                                    DropdownMenuItem(
                                        text = {
                                            Text(
                                                "来源：${st.sourceHealthLabel} · 成功 ${st.sourceOkCount} / 失败 ${st.sourceFailCount}" +
                                                    if (st.sourceCooldownSec > 0) " · 冷却 ${st.sourceCooldownSec}s" else "",
                                                style = MaterialTheme.typography.labelSmall,
                                                color = p.textSecondary,
                                            )
                                        },
                                        onClick = {
                                            if (st.sourceCooldownSec > 0) controller.resetSourceCooldown()
                                            sourceMenuOpen = false
                                        },
                                    )
                                }
                            }
                        }
                    } else {
                        // ===== Work Detail & Chapter View (Reference Image 2) =====
                        var detailAtTop by remember(detailList) { mutableStateOf(true) }
                        LaunchedEffect(detailList) {
                            snapshotFlow { detailList.firstVisibleItemIndex == 0 }.collect { detailAtTop = it }
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            IconButton(onClick = { controller.clearActiveWork() }, modifier = Modifier.size(40.dp)) {
                                Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = "返回发现", tint = p.textPrimary)
                            }
                            Text(
                                text = if (detailAtTop) "作品详情" else st.workTitle,
                                maxLines = 1, overflow = TextOverflow.Ellipsis,
                                style = MaterialTheme.typography.titleMedium,
                                color = p.textPrimary,
                                modifier = Modifier.weight(1f),
                            )
                            IconButton(onClick = { controller.toggleFavorite() }, modifier = Modifier.size(40.dp)) {
                                Icon(
                                    if (st.isFavorite) Icons.Rounded.Bookmark else Icons.Rounded.BookmarkBorder,
                                    contentDescription = if (st.isFavorite) "取消收藏" else "收藏",
                                    tint = if (st.isFavorite) p.accent else p.textSecondary,
                                )
                            }
                            if (!st.isLocal) {
                                IconButton(onClick = { controller.refreshCatalog() }, enabled = !st.busy, modifier = Modifier.size(40.dp)) {
                                    Icon(Icons.Rounded.Refresh, contentDescription = "刷新目录", tint = p.textSecondary)
                                }
                            }
                        }

                        LazyColumn(
                            state = detailList,
                            modifier = Modifier.weight(1f).fillMaxWidth(),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                            contentPadding = PaddingValues(bottom = 16.dp),
                        ) {
                            item(key = "detail_hero") {
                                Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp))
                                    .background(p.surface).padding(14.dp).animateContentSize(),
                                    verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                    Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                                        LumaCoverImage(
                                            url = st.workCoverUrl.takeIf { it.isNotBlank() },
                                            contentDescription = st.workTitle,
                                            placeholderIcon = Icons.AutoMirrored.Rounded.MenuBook,
                                            modifier = Modifier.width(102.dp).aspectRatio(.72f).clip(RoundedCornerShape(13.dp)),
                                            enableTapToRetry = true,
                                            posterPlaceholder = if (st.isLocal) null else { waiting -> PosterBackground(waiting, p.isDark) },
                                        )
                                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                            Text(st.workTitle, style = MaterialTheme.typography.titleMedium,
                                                fontWeight = FontWeight.Bold, color = p.textPrimary, maxLines = 3, overflow = TextOverflow.Ellipsis)
                                            Text(st.workAuthor, color = p.textSecondary, style = MaterialTheme.typography.bodySmall,
                                                maxLines = 2, overflow = TextOverflow.Ellipsis)
                                            Text(listOf(st.workStatus, st.workUpdatedAt.take(10)).filter { it.isNotBlank() }.joinToString(" · "),
                                                color = p.textSecondary, style = MaterialTheme.typography.labelSmall)
                                            Text(if (st.isLocal) "本地目录" else "MangaDex · ${st.groups.size} 种语言",
                                                color = p.accent, style = MaterialTheme.typography.labelMedium)
                                        }
                                    }
                                    if (st.workDescription.isNotBlank() || st.workTags.isNotEmpty()) {
                                        Column(Modifier.fillMaxWidth().clickable { more = !more }) {
                                            if (st.workDescription.isNotBlank()) Text(st.workDescription, color = p.textSecondary,
                                                style = MaterialTheme.typography.bodySmall, maxLines = if (more) Int.MAX_VALUE else 2,
                                                overflow = TextOverflow.Ellipsis)
                                            if (more) Text(st.workTags.joinToString(" · "), color = p.textMuted, style = MaterialTheme.typography.bodySmall)
                                            Text(if (more) "收起简介" else "展开简介与分类", Modifier.padding(vertical = 6.dp),
                                                style = MaterialTheme.typography.labelMedium, color = p.accent)
                                        }
                                    }
                                }
                            }
                            // Chapter header + sort + batch controls
                            item(key = "chapter_controls") {
                                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    Row(
                                        modifier = Modifier.fillMaxWidth(),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.SpaceBetween,
                                    ) {
                                        Text(
                                            "目录 · ${chapterRows.size} 话 · 已选 ${st.selectedKeys.size}" +
                                                if (st.hiddenSelectedCount > 0) "（隐藏 ${st.hiddenSelectedCount}）" else "",
                                            modifier = Modifier.weight(1f),
                                            style = MaterialTheme.typography.titleSmall.copy(fontFeatureSettings = "tnum"),
                                            color = p.textPrimary,
                                        )
                                        ComicPillChip(
                                            selected = false,
                                            label = if (st.sortDesc) "倒序" else "正序",
                                            onClick = { controller.setSortDesc(!st.sortDesc) },
                                        )
                                    }
                                    Row(
                                        modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                                    ) {
                                        if (st.isLocal) ComicPillChip(selected = st.selectedGroup == "all", label = "全部", onClick = { controller.setFilterGroup("all") })
                                        st.groups.forEach { (gid, label) ->
                                            ComicPillChip(selected = st.selectedGroup == gid, label = label, onClick = { controller.setFilterGroup(gid) })
                                        }
                                    }
                                    Row(
                                        modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                                        horizontalArrangement = Arrangement.spacedBy(2.dp),
                                    ) {
                                        TextButton(onClick = { controller.toggleAllVisible() }, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                                            Text(if (chapterRows.any { it.complete && it.key !in checkedKeys }) "全选" else "取消全选", color = p.textPrimary, maxLines = 1)
                                        }
                                        TextButton(onClick = { controller.invertVisible() }, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                                            Text("反选", color = p.textPrimary, maxLines = 1)
                                        }
                                        TextButton(onClick = { controller.clearSelection() }, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                                            Text("清空", color = p.textPrimary, maxLines = 1)
                                        }
                                        TextButton(onClick = { controller.undo() }, enabled = st.undoAvailable, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                                            Text("撤销", color = if (st.undoAvailable) p.accent else p.textMuted, maxLines = 1)
                                        }
                                        TextButton(onClick = { controller.selectOnlyNotDownloaded() }, enabled = st.canSelectUndownloaded, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                                            Text("未下载", color = if (st.canSelectUndownloaded) p.textPrimary else p.textMuted, maxLines = 1)
                                        }
                                    }
                                    OutlinedTextField(
                                        value = st.filterText,
                                        onValueChange = { controller.setFilterText(it) },
                                        modifier = Modifier.fillMaxWidth(),
                                        singleLine = true,
                                        shape = RoundedCornerShape(14.dp),
                                        colors = fieldColors,
                                        placeholder = { Text("筛选章节（不清除已勾选）", style = MaterialTheme.typography.bodySmall, color = p.textMuted) },
                                    )
                                }
                            }

                            item(key = "output") {
                                Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(p.surface)) {
                                    Row(Modifier.fillMaxWidth().clickable { outputOpen = !outputOpen }.padding(12.dp),
                                        verticalAlignment = Alignment.CenterVertically) {
                                        Text("输出选项", Modifier.weight(1f), style = MaterialTheme.typography.titleSmall, color = p.textPrimary)
                                        Text(st.format.uppercase() + if (st.unitMode == "selection") " · 合卷" else " · 每话独立",
                                            style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                                        Icon(Icons.Rounded.UnfoldMore, "展开输出选项", tint = p.textSecondary)
                                    }
                                    AnimatedVisibility(outputOpen) {
                                        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                            FlowRow(
                                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                                verticalArrangement = Arrangement.spacedBy(6.dp),
                                            ) {
                                                ComicPillChip(selected = st.format == "cbz", label = "CBZ", onClick = { controller.setFormat("cbz") })
                                                ComicPillChip(selected = st.format == "epub", label = "EPUB", onClick = { controller.setFormat("epub") })
                                                ComicPillChip(selected = st.unitMode == "chapter", label = "每话独立", onClick = { controller.setUnitMode("chapter") })
                                                ComicPillChip(selected = st.unitMode == "selection", label = "合卷", onClick = { controller.setUnitMode("selection") })
                                                ComicPillChip(
                                                    selected = st.direction == "rtl",
                                                    label = if (st.direction == "rtl") "右至左" else "左至右",
                                                    onClick = { controller.setDirection(if (st.direction == "rtl") "ltr" else "rtl") },
                                                )
                                            }
                                            Text(
                                                "成品 ${st.productCount} 个 · 预计大小 ${st.sizeText}\n示例：${st.sampleName} · 保存到 Download/LumaComics（不覆盖同名）",
                                                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                                color = p.textSecondary,
                                            )
                                            if (st.planProblems.isNotEmpty()) {
                                                Text(st.planProblems.first(), color = p.danger, style = MaterialTheme.typography.bodySmall)
                                            }
                                        }
                                    }
                                }
                            }
                            if (chapterRows.isEmpty()) {
                                item { Text("当前筛选下没有章节", Modifier.padding(14.dp), color = p.textSecondary) }
                            }
                            items(chapterRows, key = { it.key }, contentType = { "chapter" }) { row ->
                                ComicChapterItem(row, row.key in checkedKeys, row.key in st.downloadedKeys,
                                    st.previewKey == row.key, st.enabled, controller)
                            }
                        }
                        val empty = checkedKeys.isEmpty()
                        Button(
                            onClick = {
                                if (empty) scope.launch { detailList.animateScrollToItem(1) }
                                else controller.startSelected()
                            },
                            modifier = Modifier.fillMaxWidth().padding(bottom = 6.dp).defaultMinSize(minHeight = 48.dp),
                            shape = CircleShape,
                            enabled = st.enabled && (empty || st.planReady),
                        ) {
                            Text(when {
                                empty -> "选择章节"
                                !st.planReady -> if (st.planProblems.isEmpty()) "核对中…" else "请检查输出选项"
                                else -> (if (st.isLocal) "成书" else "下载") + " ${checkedKeys.size} 话" +
                                    if (st.hiddenSelectedCount > 0) "（含隐藏 ${st.hiddenSelectedCount} 话）" else " · ${st.format.uppercase()}"
                            })
                        }
                    }
                }
                1 -> {
                    if (st.tasks.isEmpty()) {
                        LumaEmptyState(
                            icon = Icons.Rounded.Queue,
                            title = "暂无漫画任务",
                            message = "在「发现」中选择在线章节或本地图片目录后开始成书。",
                            modifier = Modifier.weight(1f),
                        )
                    } else {
                        LazyColumn(
                            modifier = Modifier.fillMaxSize(),
                            verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                            contentPadding = PaddingValues(vertical = LumaSpace.Sm),
                        ) {
                            items(st.tasks, key = { it.taskId }) { t ->
                                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                                    Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                        Text(
                                            "${t.title} · ${t.subtitle}",
                                            style = MaterialTheme.typography.titleSmall,
                                            fontWeight = FontWeight.SemiBold,
                                            color = p.textPrimary,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                        Text(t.currentChapter.ifBlank { t.statusText }, style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                                        Text(
                                            "${t.statusText} · 页 ${t.completedPages}/${if (t.totalPages > 0) t.totalPages else "待定"}" + if (t.failedPages > 0) " · 失败 ${t.failedPages}" else "",
                                            style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                            color = p.textMuted,
                                        )
                                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                            if (t.canPause) TextButton(onClick = { controller.pauseTask(t.taskId) }) { Text("暂停", color = p.textPrimary) }
                                            if (t.canResume) TextButton(onClick = { controller.resumeTask(t.taskId) }) { Text("恢复", color = p.accent) }
                                            if (t.canCancel) TextButton(onClick = { controller.cancelTask(t.taskId) }) { Text("取消", color = p.danger) }
                                            if (t.canRetry) TextButton(onClick = { controller.retryPublish(t.taskId) }) { Text("重试导出", color = p.accent) }
                                            if (t.products.isNotEmpty()) {
                                                t.products.take(2).forEachIndexed { idx, u ->
                                                    TextButton(onClick = { controller.openProduct(u, t.productNames.getOrElse(idx) { "book.epub" }) }) {
                                                        Text("打开${idx + 1}", color = p.accent)
                                                    }
                                                }
                                            }
                                        }
                                        t.failures.take(2).forEach {
                                            Text(it, style = MaterialTheme.typography.labelSmall, color = p.danger)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                else -> {
                    if (st.library.isEmpty()) {
                        LumaEmptyState(
                            icon = Icons.AutoMirrored.Rounded.MenuBook,
                            title = "成品库为空",
                            message = "完成的 CBZ / EPUB 会保存在 Download/LumaComics。",
                            modifier = Modifier.weight(1f),
                        )
                    } else {
                        LazyColumn(
                            modifier = Modifier.fillMaxSize(),
                            verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                            contentPadding = PaddingValues(vertical = LumaSpace.Sm),
                        ) {
                            items(st.library, key = { it.first }) { (uri, name, _) ->
                                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable { controller.openProduct(uri, name) }
                                            .padding(horizontal = 14.dp, vertical = 12.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        Column(modifier = Modifier.weight(1f)) {
                                            Text(name, style = MaterialTheme.typography.bodyMedium, color = p.textPrimary, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                            Text("Download/LumaComics · 点击调用外部阅读器", style = MaterialTheme.typography.labelSmall, color = p.textMuted)
                                        }
                                        TextButton(onClick = { controller.openProduct(uri, name) }) { Text("打开", color = p.accent) }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    // Favorites dialog: lists cached metadata from SharedPreferences without searching.
    if (st.favoritesOpen) {
        AlertDialog(
            onDismissRequest = { controller.closeFavorites() },
            confirmButton = {
                TextButton(onClick = { controller.closeFavorites() }) { Text("关闭") }
            },
            title = { Text("我的收藏（${st.favoriteItems.size}）", color = p.textPrimary) },
            containerColor = p.bg,
            text = {
                if (st.favoriteItems.isEmpty()) {
                    Text("还没有收藏作品，可在详情页点击「收藏」添加。", color = p.textSecondary)
                } else {
                    LazyColumn(modifier = Modifier.fillMaxWidth().heightIn(max = 420.dp)) {
                        items(st.favoriteItems, key = { "${it.sourceId}:${it.workId}" }) { item ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(RoundedCornerShape(12.dp))
                                    .clickable { controller.openFavoriteItem(item) }
                                    .padding(vertical = 8.dp, horizontal = 4.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                LumaCoverImage(
                                    url = item.coverUrl,
                                    thumbnail = true,
                                    contentDescription = item.title,
                                    placeholderIcon = Icons.AutoMirrored.Rounded.MenuBook,
                                    modifier = Modifier.size(48.dp).clip(RoundedCornerShape(8.dp)),
                                )
                                Spacer(Modifier.width(12.dp))
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(item.title, style = MaterialTheme.typography.titleSmall, color = p.textPrimary)
                                    if (item.author.isNotBlank()) {
                                        Text(item.author, style = MaterialTheme.typography.bodySmall, color = p.textSecondary, maxLines = 1)
                                    }
                                }
                            }
                        }
                    }
                }
            },
        )
    }

}

@Composable
private fun DetailMetaPill(
    text: String,
    highlight: Boolean = false,
) {
    val p = LumaTheme.palette
    Surface(
        shape = RoundedCornerShape(12.dp),
        color = if (highlight) p.accentSoft else p.activePill,
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.labelSmall,
            color = if (highlight) p.accent else p.textSecondary,
            fontWeight = if (highlight) FontWeight.SemiBold else FontWeight.Medium,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
        )
    }
}

@Composable
private fun ComicPillChip(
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
        modifier = Modifier.defaultMinSize(minHeight = 36.dp),
    ) {
        Box(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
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
private fun ComicChapterItem(
    row: ComicChapterRow, checked: Boolean, downloaded: Boolean, expanded: Boolean,
    enabled: Boolean, controller: ComicController,
) {
    val p = LumaTheme.palette
    var versions by remember(row.key) { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(13.dp))
        .background(if (checked) p.accentSoft else p.surface).padding(end = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Checkbox(checked = checked, enabled = row.complete && enabled,
            onCheckedChange = { controller.setChecked(row.key, it) })
        Column(Modifier.weight(1f).clickable { controller.clickTitle(row.key) }.padding(vertical = 10.dp)) {
            Text(row.title + if (downloaded) " · 已下载" else "", color = p.textPrimary,
                style = MaterialTheme.typography.bodyMedium, maxLines = if (expanded) 5 else 1, overflow = TextOverflow.Ellipsis)
            Text("${row.groupTitle} · ${row.detail}", color = p.textSecondary,
                style = MaterialTheme.typography.labelSmall, maxLines = if (expanded) 5 else 1, overflow = TextOverflow.Ellipsis)
        }
        if (row.versions.size > 1) Box {
            TextButton(onClick = { versions = true }, contentPadding = PaddingValues(horizontal = 6.dp)) {
                Text("${row.versions.size} 版", color = p.accent, maxLines = 1)
            }
            CascadeDropdownMenu(expanded = versions, onDismissRequest = { versions = false }) {
                row.versions.forEachIndexed { index, edition ->
                    DropdownMenuItem(text = { Text((if (row.key == edition.key) "✓ " else "") + "${index+1} · " + edition.label) },
                        enabled = edition.available,
                        onClick = { versions = false; controller.chooseEdition(row.key, edition.key) })
                }
            }
        }
        if (row.complete) IconButton(onClick = { controller.downloadSingleChapter(row.key) }, enabled = enabled) {
            Icon(Icons.Rounded.Download, "下载本话", tint = p.textSecondary, modifier = Modifier.size(19.dp))
        }
    }
}
