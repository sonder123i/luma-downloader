package app.link.mobile.ui.comic

import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.snapshotFlow
import kotlinx.coroutines.flow.first
import app.link.mobile.comicTabs
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.AnimatedVisibilityScope
import androidx.compose.animation.ExperimentalSharedTransitionApi
import androidx.compose.animation.SharedTransitionScope
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.ui.graphics.graphicsLayer
import app.link.mobile.BreezeFlightEasing
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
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
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyGridState
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items as gridItems
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.MenuBook
import androidx.compose.material.icons.rounded.Bookmark
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Extension
import androidx.compose.material.icons.rounded.FolderOpen
import androidx.compose.material.icons.rounded.Public
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.UnfoldMore
import androidx.compose.material3.Button
import androidx.compose.material3.TextButton
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.ComicController
import app.link.mobile.ComicDiscoverItem
import app.link.mobile.ComicUiState
import app.link.mobile.SourceHealth
import app.link.mobile.ui.components.LumaCoverImage
import app.link.mobile.ui.components.LumaEmptyState
import app.link.mobile.ui.components.LumaHairline
import app.link.mobile.ui.components.LumaSkeleton
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme

@OptIn(ExperimentalMaterial3Api::class, ExperimentalSharedTransitionApi::class)
@Composable
internal fun ComicDiscoverView(
    st: ComicUiState,
    gridState: LazyGridState,
    controller: ComicController,
    onImportLocal: () -> Unit,
    modifier: Modifier = Modifier,
    sharedTransitionScope: SharedTransitionScope? = null,
    animatedVisibilityScope: AnimatedVisibilityScope? = null,
) {
    val readerContext = androidx.compose.ui.platform.LocalContext.current
    var archive by remember { mutableStateOf<app.link.mobile.ReadingBook?>(null) }
    archive?.let { app.link.mobile.ComicReader(it) { archive = null } }
    val pickArchive = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.OpenDocument()
    ) { uri -> if (uri != null) archive = app.link.mobile.archiveBook(readerContext, uri, "本地漫画") }
    var localMenu by remember { mutableStateOf(false) }
    val p = LumaTheme.palette
    var input by remember { mutableStateOf(st.alternateTitle) }
    var searchExpanded by remember { mutableStateOf(st.alternateTitle.isNotBlank()) }
    var sourceSheetOpen by remember { mutableStateOf(false) }
    LaunchedEffect(st.alternateTitle) {
        if (st.alternateTitle.isNotBlank()) {
            input = st.alternateTitle
            searchExpanded = true
            if (st.feedQuery != null) sourceSheetOpen = true
        }
    }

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

    Column(
        modifier = modifier.fillMaxSize(),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        // Compact Breeze-style header: browse modes + circular soft action buttons
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.weight(1f).clip(CircleShape)
                    .background(p.textPrimary.copy(alpha = 0.055f)).padding(3.dp)
                    .horizontalScroll(rememberScrollState()),
            ) {
                comicTabs(st.activeSourceId).forEach { (mode, label) ->
                    val active = st.browseMode == mode
                    Text(
                        text = label,
                        modifier = Modifier.clip(CircleShape)
                            .background(if (active) p.surface else Color.Transparent)
                            .clickable { controller.loadDiscover(mode) }
                            .padding(horizontal = 10.dp, vertical = 8.dp),
                        maxLines = 1,
                        style = MaterialTheme.typography.labelLarge,
                        fontWeight = if (active) FontWeight.Bold else FontWeight.Medium,
                        color = if (active) p.textPrimary else p.textSecondary,
                    )
                }
            }
            Box(contentAlignment = Alignment.TopEnd) {
                HeaderIconButton(onClick = { controller.openFavorites() }) {
                    Icon(
                        Icons.Rounded.Bookmark,
                        contentDescription = "收藏书架（${st.favoriteCount}）",
                        tint = if (st.favoriteCount > 0) p.accent else p.textPrimary,
                        modifier = Modifier.size(19.dp),
                    )
                }
                if (st.favoriteCount > 0) {
                    Box(
                        modifier = Modifier
                            .padding(top = 6.dp, end = 6.dp)
                            .size(7.dp)
                            .clip(CircleShape)
                            .background(p.accent),
                    )
                }
            }
            Spacer(Modifier.width(4.dp))
            Box {
                HeaderIconButton(onClick = { localMenu = true }) {
                    Icon(Icons.Rounded.FolderOpen, contentDescription = "本地漫画", tint = p.textPrimary, modifier = Modifier.size(19.dp))
                }
                androidx.compose.material3.DropdownMenu(expanded = localMenu, onDismissRequest = { localMenu = false }) {
                    androidx.compose.material3.DropdownMenuItem(text = { Text("阅读 CBZ / ZIP / 微光 EPUB") }, onClick = {
                        localMenu = false
                        pickArchive.launch(arrayOf("application/epub+zip", "application/zip", "application/vnd.comicbook+zip", "application/x-cbz", "application/octet-stream"))
                    })
                    androidx.compose.material3.DropdownMenuItem(text = { Text("导入本地图片目录") }, onClick = {
                        localMenu = false
                        onImportLocal()
                    })
                }
            }
            Spacer(Modifier.width(4.dp))
            HeaderIconButton(onClick = {
                searchExpanded = !searchExpanded
                if (!searchExpanded) controller.clearAlternateTitle()
            }, highlighted = searchExpanded) {
                Icon(
                    if (searchExpanded) Icons.Rounded.Close else Icons.Rounded.Search,
                    contentDescription = "搜索漫画",
                    tint = if (searchExpanded) p.accent else p.textPrimary,
                    modifier = Modifier.size(19.dp),
                )
            }
            Spacer(Modifier.width(4.dp))
            HeaderIconButton(onClick = { controller.loadDiscover(st.browseMode, refresh = true) }) {
                Icon(Icons.Rounded.Refresh, contentDescription = "刷新列表", tint = p.textPrimary, modifier = Modifier.size(19.dp))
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
                    onValueChange = { input = it; controller.clearAlternateTitle() },
                    modifier = Modifier.weight(1f),
                    singleLine = true,
                    enabled = st.onlineEnabled && !st.busy,
                    shape = RoundedCornerShape(16.dp),
                    colors = fieldColors,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = KeyboardActions(
                        onSearch = { if (st.onlineEnabled && !st.busy && input.isNotBlank()) controller.searchOrOpen(input) },
                    ),
                    placeholder = {
                        val hint = when (st.activeSourceId) {
                            "komiic" -> "关键词 / Komiic 链接（komiic.com）"
                            "weebcentral" -> "英文关键词 / WeebCentral 链接"
                            "baozimh" -> "关键词 / 包子漫画链接"
                            "copy4000" -> "关键词 / 拷贝漫画链接"
                            "zaimanhua" -> "关键词 / 再漫画链接"
                            else -> "关键词 / MangaDex 链接或 UUID"
                        }
                        Text(hint, style = MaterialTheme.typography.bodySmall, color = p.textMuted)
                    },
                )
                Button(
                    onClick = { controller.searchOrOpen(input) },
                    enabled = st.onlineEnabled && !st.busy && input.isNotBlank(),
                    shape = CircleShape,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MaterialTheme.colorScheme.primary,
                        contentColor = MaterialTheme.colorScheme.onPrimary,
                    ),
                    modifier = Modifier.defaultMinSize(minHeight = 46.dp),
                ) { Text(if (st.busy) "搜索中" else "搜索") }
            }
        }

        val query = st.feedQuery
        val rows = query != null && (query.mode == "ranking" ||
            (query.mode == "update" && query.source in setOf("copy4000", "zaimanhua")))
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            val healthColor = when (st.sourceHealthState) {
                SourceHealth.HEALTHY -> Color(0xFF30D158)
                SourceHealth.DEGRADED, SourceHealth.RATE_LIMITED -> Color(0xFFFF9F0A)
                SourceHealth.UNREACHABLE, SourceHealth.AUTH_REQUIRED, SourceHealth.SCHEMA_CHANGED -> p.danger
                else -> p.accent
            }
            Surface(
                onClick = { sourceSheetOpen = true },
                shape = CircleShape,
                color = p.chromeSurface,
                border = BorderStroke(0.5.dp, p.chromeBorder),
                modifier = Modifier,
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 13.dp, vertical = 9.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(7.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .size(7.dp)
                            .clip(CircleShape)
                            .background(if (st.onlineEnabled) healthColor else p.textMuted),
                    )
                    Icon(Icons.Rounded.Public, contentDescription = null, tint = p.accent, modifier = Modifier.size(15.dp))
                    val sourcePillLabel = when {
                        !st.onlineEnabled -> "仅本地"
                        st.activeSourceId == "komiic" -> "Komiic"
                        st.activeSourceId == "weebcentral" -> "WeebCentral"
                        st.activeSourceId == "baozimh" -> "包子漫画"
                        st.activeSourceId == "copy4000" -> "Copy4000"
                        st.activeSourceId == "zaimanhua" -> "再漫画"
                        else -> "MangaDex"
                    }
                    Text(
                        text = sourcePillLabel,
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = FontWeight.SemiBold,
                        color = p.textPrimary,
                    )
                    Icon(Icons.Rounded.UnfoldMore, contentDescription = "切换在线源与健康状态", tint = p.textMuted, modifier = Modifier.size(15.dp))
                }
            }
            if (query != null && st.enabled && st.onlineEnabled && st.feedFields.isNotEmpty()) {
                var sheet by remember(query) { mutableStateOf(false) }
                val labels = st.feedFields.mapNotNull { field ->
                    val label = field.choices[query.filters[field.key] ?: field.choices.keys.firstOrNull() ?: return@mapNotNull null]
                    label?.takeUnless { it == "全部" }
                }
                Row(Modifier.weight(1f).clip(CircleShape).background(p.surface)
                    .clickable { sheet = true }.padding(horizontal = 12.dp, vertical = 9.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Text(labels.joinToString("  ·  "), Modifier.weight(1f), color = p.textPrimary,
                        style = MaterialTheme.typography.bodyMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text("筛选  ›", color = p.accent, fontWeight = FontWeight.SemiBold)
                }
                if (sheet) {
                    var draft by remember { mutableStateOf(query.filters) }
                    ModalBottomSheet(onDismissRequest = { sheet = false }, containerColor = p.surface) {
                        Column(Modifier.fillMaxWidth().padding(horizontal = 18.dp).padding(bottom = 20.dp)) {
                            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.SpaceBetween) {
                                Text("重置", Modifier.clickable { draft = emptyMap() }.padding(10.dp), color = p.accent)
                                Text("筛选", fontWeight = FontWeight.Bold, color = p.textPrimary)
                                Text("完成", Modifier.clickable {
                                    sheet = false
                                    if (draft != query.filters) controller.loadDiscover(query.mode, draft)
                                }.padding(10.dp), color = p.accent, fontWeight = FontWeight.Bold)
                            }
                            Column(Modifier.verticalScroll(rememberScrollState())) {
                                st.feedFields.forEach { field ->
                                    Text(field.title, Modifier.padding(vertical = 10.dp), color = p.textSecondary,
                                        style = MaterialTheme.typography.labelLarge)
                                    androidx.compose.foundation.layout.FlowRow(
                                        horizontalArrangement = Arrangement.spacedBy(7.dp),
                                        verticalArrangement = Arrangement.spacedBy(7.dp)) {
                                        field.choices.forEach { (id, name) ->
                                            val chosen = (draft[field.key] ?: field.choices.keys.firstOrNull()) == id
                                            Text(name, Modifier.clip(CircleShape)
                                                .background(if (chosen) p.accent else p.textPrimary.copy(alpha = 0.06f))
                                                .clickable { draft = draft + (field.key to id) }
                                                .padding(horizontal = 13.dp, vertical = 9.dp),
                                                color = if (chosen) p.bg else p.textPrimary,
                                                style = MaterialTheme.typography.bodyMedium)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        val nativeFeed = sharedTransitionScope == null && query != null
        if (!nativeFeed && st.enabled && st.feedMore && !st.feedFailed && !st.discoverBusy && !st.busy && st.onlineEnabled) {
            LaunchedEffect(query, st.discoverItems.size, gridState) {
                snapshotFlow { gridState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: -1 }
                    .first { it >= (st.discoverItems.size - 4).coerceAtLeast(0) }
                snapshotFlow { gridState.isScrollInProgress }.first { !it }
                controller.loadDiscover(append = true)
            }
        }
        if (st.discoverBusy && st.discoverItems.isEmpty()) {
            var slow by remember(query) { mutableStateOf(false) }
            LaunchedEffect(query) {
                kotlinx.coroutines.delay(2500)
                slow = true
            }
            if (slow) Text("来源响应较慢，可点上方来源切换", color = p.textSecondary,
                style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(vertical = 4.dp))
        }
        if (st.busy) {
            LinearProgressIndicator(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(2.5.dp)
                    .clip(CircleShape),
                color = p.accent,
                trackColor = p.separator,
            )
        }

        // Cover-first dense grid: strictly 3 columns on phones (fits 12 covers cleanly like Breeze), 4-5 on tablets
        BoxWithConstraints(modifier = Modifier.weight(1f).fillMaxWidth()) {
            val colCount = when {
                rows -> 1
                maxWidth >= 720.dp -> 5
                maxWidth >= 520.dp -> 4
                else -> 3
            }

            when {
                !st.enabled -> {
                    LumaEmptyState(
                        icon = Icons.AutoMirrored.Rounded.MenuBook,
                        title = "漫画功能已关闭",
                        message = "点击上方来源按钮可重新开启；已有成品仍保留在成品库。",
                    )
                }
                !st.onlineEnabled -> {
                    LumaEmptyState(
                        icon = Icons.Rounded.FolderOpen,
                        title = "在线源已关闭",
                        message = "可点击右上角文件夹图标导入本地图片目录成书，或在上方重新开启在线源。",
                        actionLabel = "导入本地图片目录",
                        onAction = onImportLocal,
                    )
                }
                st.discoverBusy && st.discoverItems.isEmpty() -> {
                    LazyVerticalGrid(
                        columns = GridCells.Fixed(colCount),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                        contentPadding = PaddingValues(top = 2.dp, bottom = 18.dp),
                        userScrollEnabled = false,
                        modifier = Modifier.fillMaxSize(),
                    ) {
                        items(count = if (rows) 5 else colCount * 4) { _ ->
                            LumaSkeleton(
                                modifier = if (rows) Modifier.fillMaxWidth().height(94.dp) else Modifier.fillMaxWidth().aspectRatio(0.72f),
                                cornerRadius = 11.dp,
                            )
                        }
                    }
                }
                st.discoverItems.isEmpty() -> {
                    val next = st.recommended.firstOrNull { it != st.activeSourceId && st.feedFailed }
                    LumaEmptyState(
                        icon = Icons.AutoMirrored.Rounded.MenuBook,
                        title = if (st.feedFailed) "列表加载失败" else "暂无发现内容",
                        message = if (st.feedFailed) "可点上方来源名称切换漫画源，或稍后重试。" else "暂时没有匹配的作品，可以调整筛选条件或重新加载。",
                        actionLabel = if (next != null) "切换到 " + st.availableSources.toMap()[next]
                            else if (st.feedFailed) "重新加载" else "刷新列表",
                        onAction = { if (next != null) controller.selectSource(next)
                            else controller.loadDiscover(st.browseMode, refresh = true) },
                    )
                }
                nativeFeed -> CompactFeed(st, controller, colCount, rows)
                else -> {
                    LazyVerticalGrid(
                        state = gridState,
                        columns = GridCells.Fixed(colCount),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                        contentPadding = PaddingValues(top = 2.dp, bottom = 18.dp),
                        modifier = Modifier.fillMaxSize(),
                    ) {
                        gridItems(st.discoverItems, key = { it.workId }, contentType = { if (rows) "row" else "cover" }) { item ->
                            val open = { controller.openDiscoverItem(item) }
                            if (rows) {
                                Row(Modifier.fillMaxWidth()
                                    .clickable(onClick = open).padding(vertical = 4.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(13.dp)) {
                                    if (item.rank > 0) Column(Modifier.width(40.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                                        Text(item.rank.toString(), style = MaterialTheme.typography.titleLarge,
                                            fontWeight = FontWeight.Bold, color = if (item.rank <= 3) p.accent else p.textSecondary)
                                        if (item.rankChange != 0) Text(
                                            if (item.rankChange > 0) "↑${item.rankChange}" else "↓${-item.rankChange}",
                                            style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                                    }
                                    LumaCoverImage(url = item.coverUrl, comicSourceId = item.sourceId, thumbnail = true, contentDescription = item.title,
                                        placeholderIcon = Icons.AutoMirrored.Rounded.MenuBook,
                                        modifier = Modifier.width(68.dp).aspectRatio(0.72f).clip(RoundedCornerShape(10.dp)))
                                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                        Text(item.title, maxLines = 2, overflow = TextOverflow.Ellipsis,
                                            fontWeight = FontWeight.SemiBold, color = p.textPrimary)
                                        if (item.chapter.isNotBlank()) Text(item.chapter, color = p.accent,
                                            style = MaterialTheme.typography.bodyMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                        Text(listOf(item.date, item.author).filter { it.isNotBlank() }.joinToString(" · "),
                                            maxLines = 1, overflow = TextOverflow.Ellipsis, color = p.textSecondary,
                                            style = MaterialTheme.typography.bodySmall)
                                    }
                                }
                            } else ComicCoverCard(item = item, onClick = open,
                                sharedTransitionScope = sharedTransitionScope, animatedVisibilityScope = animatedVisibilityScope)
                        }
                        item(contentType = "footer") {
                            if (st.discoverBusy) Text("正在加载…", color = p.textSecondary, style = MaterialTheme.typography.labelMedium)
                            else if (st.feedFailed && st.feedMore) Text("加载失败 · 点按重试",
                                Modifier.fillMaxWidth().clickable { controller.loadDiscover(append = true) }.padding(14.dp),
                                color = p.accent)
                            else Spacer(Modifier.height(6.dp))
                        }
                    }
                }
            }


        }
    }

    // Breeze-style Source Picker & Health BottomSheet
    if (sourceSheetOpen) {
        var managing by remember { mutableStateOf(false) }
        var expanded by remember { mutableStateOf(st.activeSourceId == "copy4000") }
        LaunchedEffect(Unit) {
            while (true) {
                controller.refreshSourceHealth()
                kotlinx.coroutines.delay(1000)
            }
        }
        ModalBottomSheet(
            onDismissRequest = { sourceSheetOpen = false },
            sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
            containerColor = p.bg,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 20.dp)
                    .padding(bottom = 26.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Surface(shape = RoundedCornerShape(10.dp), color = p.accentSoft, modifier = Modifier.size(34.dp)) {
                            Box(contentAlignment = Alignment.Center) {
                                Icon(Icons.Rounded.Extension, contentDescription = null, tint = p.accent, modifier = Modifier.size(18.dp))
                            }
                        }
                        Text(if (managing) "管理漫画源" else "选择漫画源", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, color = p.textPrimary)
                    }
                    TextButton(onClick = { managing = !managing }) {
                        Text(if (managing) "完成" else "管理")
                    }
                    Surface(
                        onClick = { sourceSheetOpen = false },
                        shape = CircleShape,
                        color = p.surface,
                        modifier = Modifier.size(34.dp),
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Icon(Icons.Rounded.Close, contentDescription = "关闭", tint = p.textSecondary, modifier = Modifier.size(18.dp))
                        }
                    }
                }

                Text(
                    if (managing) "调整同组优先级。停用后不再用于浏览或搜索，已有下载不受影响。"
                    else "近 24 小时最近 12 次列表、搜索和目录请求。连续失败或过慢的来源自动降级。",
                    style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                val labels = st.availableSources.toMap()
                val ids = if (managing) st.sourceOrder else st.sourceOrder
                    .filter { st.sourceTiers[it] != 3 }.sortedBy { st.sourceTiers[it] ?: 0 }
                ids.forEachIndexed { index, sid ->
                    val tier = st.sourceTiers[sid] ?: 0
                    if (!managing && tier == 2) {
                        TextButton(onClick = { expanded = !expanded }, modifier = Modifier.fillMaxWidth()) {
                            Text(if (expanded) "收起备用源" else "展开备用源 · 拷贝漫画")
                        }
                        if (!expanded) return@forEachIndexed
                    }
                    val label = labels[sid] ?: return@forEachIndexed
                    val status = when (tier) {
                        3 -> "已停用"
                        2 -> "备用 · 可能限制目录访问"
                        1 -> "已降级"
                        else -> if (st.recommended.firstOrNull() == sid) "首选" else ""
                    }
                    if (managing) {
                        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
                            Column(Modifier.weight(1f)) {
                                Text(label, style = MaterialTheme.typography.bodyMedium, color = p.textPrimary)
                                if (status.isNotEmpty()) Text(status, style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                            }
                            TextButton(enabled = index > 0, onClick = { controller.moveSource(sid, -1) }) { Text("上移") }
                            TextButton(enabled = index < ids.lastIndex, onClick = { controller.moveSource(sid, 1) }) { Text("下移") }
                            Switch(checked = tier != 3, enabled = tier == 3 || st.sourceTiers.values.count { it != 3 } > 1,
                                onCheckedChange = { controller.enableSource(sid, it) })
                        }
                        return@forEachIndexed
                    }
                    val selected = st.activeSourceId == sid
                    Surface(
                        onClick = {
                            controller.selectSource(sid)
                            sourceSheetOpen = false
                        },
                        shape = RoundedCornerShape(16.dp),
                        color = if (selected) p.accentSoft else p.surface,
                        border = BorderStroke(if (selected) 1.dp else 0.5.dp, if (selected) p.accent.copy(alpha = 0.45f) else p.separator),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 14.dp, vertical = 13.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            Surface(
                                shape = RoundedCornerShape(11.dp),
                                color = if (selected) p.bg else p.activePill,
                                modifier = Modifier.size(38.dp),
                            ) {
                                Box(contentAlignment = Alignment.Center) {
                                    Icon(Icons.Rounded.Public, contentDescription = null, tint = p.accent, modifier = Modifier.size(20.dp))
                                }
                            }
                            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text(label, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold, color = p.textPrimary)
                                val sub = listOf(status, st.sourceStats[sid].orEmpty()).filter { it.isNotBlank() }.joinToString(" · ")
                                Text(
                                    sub,
                                    style = MaterialTheme.typography.labelSmall,
                                    color = p.textSecondary,
                                )
                            }
                            if (selected) {
                                Icon(Icons.Rounded.Check, contentDescription = "当前使用", tint = p.accent, modifier = Modifier.size(20.dp))
                            }
                        }
                    }
                }

                LumaHairline()

                Surface(
                    shape = RoundedCornerShape(16.dp),
                    color = p.surface,
                    border = BorderStroke(0.5.dp, p.separator),
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 14.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("启用在线来源", style = MaterialTheme.typography.titleSmall, color = p.textPrimary)
                            Text("关闭后仅使用本地图片目录成书", style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                        }
                        Switch(
                            checked = st.onlineEnabled,
                            onCheckedChange = { controller.setOnlineEnabled(it) },
                            colors = SwitchDefaults.colors(
                                checkedThumbColor = MaterialTheme.colorScheme.onPrimary,
                                checkedTrackColor = MaterialTheme.colorScheme.primary,
                            ),
                        )
                    }
                }

                if (st.sourceCooldownSec > 0 || st.sourceRecoveryHint.isNotBlank()) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(
                            buildString {
                                if (st.sourceCooldownSec > 0) append("冷却剩余 ${st.sourceCooldownSec}s")
                                if (st.sourceRecoveryHint.isNotBlank()) {
                                    if (isNotEmpty()) append(" · ")
                                    append(st.sourceRecoveryHint)
                                }
                            },
                            style = MaterialTheme.typography.labelSmall,
                            color = p.textSecondary,
                            modifier = Modifier.weight(1f),
                        )
                        if (st.sourceCooldownSec > 0) {
                            OutlinedButton(
                                onClick = {
                                    controller.resetSourceCooldown()
                                    sourceSheetOpen = false
                                },
                                shape = CircleShape,
                            ) { Text("解除冷却") }
                        }
                    }
                }
            }
        }
    }

    // Favorites Cover-Grid BottomSheet (3 fixed columns on phone)
    if (st.favoritesOpen) {
        ModalBottomSheet(
            onDismissRequest = { controller.closeFavorites() },
            sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
            containerColor = p.bg,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 14.dp)
                    .padding(bottom = 24.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        "我的收藏书架（${st.favoriteItems.size}）",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.Bold,
                        color = p.textPrimary,
                    )
                    IconButton(onClick = { controller.closeFavorites() }) {
                        Icon(Icons.Rounded.Close, contentDescription = "关闭收藏", tint = p.textSecondary)
                    }
                }
                if (st.favoriteItems.isEmpty()) {
                    LumaEmptyState(
                        icon = Icons.Rounded.Bookmark,
                        title = "还没有收藏漫画",
                        message = "在任意作品详情页点击右上角书签即可加入收藏书架。",
                        modifier = Modifier.height(220.dp),
                    )
                } else {
                    LazyVerticalGrid(
                        columns = GridCells.Fixed(3),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(max = 460.dp),
                    ) {
                        gridItems(st.favoriteItems, key = { "${it.sourceId}:${it.workId}" }) { item ->
                            ComicCoverCard(
                                item = item,
                                badgeText = if (item.statusText == "local") "本地" else "",
                                onClick = { controller.openFavoriteItem(item) },
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun HeaderIconButton(
    onClick: () -> Unit,
    highlighted: Boolean = false,
    content: @Composable () -> Unit,
) {
    val p = LumaTheme.palette
    Surface(
        onClick = onClick,
        shape = CircleShape,
        color = if (highlighted) p.accentSoft else p.surface,
        modifier = Modifier.size(38.dp),
    ) {
        Box(contentAlignment = Alignment.Center) {
            content()
        }
    }
}

@OptIn(ExperimentalSharedTransitionApi::class)
@Composable
internal fun ComicCoverCard(
    item: ComicDiscoverItem,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    badgeText: String = "",
    sharedTransitionScope: SharedTransitionScope? = null,
    animatedVisibilityScope: AnimatedVisibilityScope? = null,
) {
    val p = LumaTheme.palette
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (pressed) 0.955f else 1f,
        animationSpec = spring(stiffness = Spring.StiffnessMediumLow, dampingRatio = 0.72f),
        label = "cover_press_scale",
    )
    val baseMod = modifier
        .fillMaxWidth()
        .aspectRatio(0.72f)
        .graphicsLayer {
            scaleX = scale
            scaleY = scale
        }
        .clip(RoundedCornerShape(11.dp))
        .background(p.surface)
        .clickable(interactionSource = interaction, indication = null, onClick = onClick)
    val imageMod = Modifier
        .fillMaxSize()
        .let { m ->
            if (sharedTransitionScope != null && animatedVisibilityScope != null) {
                with(sharedTransitionScope) {
                    m.sharedElement(
                        sharedContentState = rememberSharedContentState(key = "comic-cover-${item.workId.lowercase()}"),
                        animatedVisibilityScope = animatedVisibilityScope,
                        boundsTransform = { _, _ -> tween(320, easing = BreezeFlightEasing) },
                        clipInOverlayDuringTransition = OverlayClip(RoundedCornerShape(12.dp)),
                    )
                }
            } else {
                m
            }
        }
    Box(
        modifier = baseMod,
    ) {
        LumaCoverImage(
            url = item.coverUrl, comicSourceId = item.sourceId,
            thumbnail = true,
            contentDescription = item.title,
            placeholderIcon = Icons.AutoMirrored.Rounded.MenuBook,
            modifier = imageMod,
        )
        if (badgeText.isNotBlank()) {
            Surface(
                shape = RoundedCornerShape(7.dp),
                color = Color(0xAA111318),
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .padding(5.dp),
            ) {
                Text(
                    text = badgeText,
                    color = Color.White,
                    style = MaterialTheme.typography.labelSmall,
                    maxLines = 1,
                    modifier = Modifier.padding(horizontal = 5.dp, vertical = 1.dp),
                )
            }
        }
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .align(Alignment.BottomCenter)
                .background(
                    Brush.verticalGradient(
                        listOf(Color.Transparent, Color(0x55000000), Color(0xD9000000)),
                    ),
                )
                .padding(horizontal = 7.dp, vertical = 6.dp),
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
