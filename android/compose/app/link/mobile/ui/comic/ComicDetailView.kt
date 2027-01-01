package app.link.mobile.ui.comic

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.AnimatedVisibilityScope
import androidx.compose.animation.ExperimentalSharedTransitionApi
import androidx.compose.animation.SharedTransitionScope
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import app.link.mobile.BreezeFlightEasing
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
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
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.MenuBook
import androidx.compose.material.icons.automirrored.rounded.ViewList
import androidx.compose.material.icons.rounded.Bookmark
import androidx.compose.material.icons.rounded.BookmarkBorder
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.GridView
import androidx.compose.material.icons.rounded.HourglassTop
import androidx.compose.material.icons.rounded.Language
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.SelectAll
import androidx.compose.material.icons.rounded.StarOutline
import androidx.compose.material.icons.rounded.SwapVert
import androidx.compose.material.icons.rounded.UnfoldMore
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.ComicChapterRow
import app.link.mobile.ComicController
import app.link.mobile.ComicLanguage
import app.link.mobile.ComicUiState
import app.link.mobile.PosterBackground
import app.link.mobile.ui.components.LumaCoverImage
import app.link.mobile.ui.theme.LumaTheme
import me.saket.cascade.CascadeDropdownMenu

private val LIVE_PROGRESS_STATUSES = setOf("resolving", "downloading", "packaging", "verifying", "running")

@OptIn(ExperimentalLayoutApi::class, ExperimentalFoundationApi::class, ExperimentalMaterial3Api::class, ExperimentalSharedTransitionApi::class)
@Composable
internal fun ComicDetailView(
    st: ComicUiState,
    detailList: LazyListState,
    controller: ComicController,
    onOpenDownloadSheet: () -> Unit,
    modifier: Modifier = Modifier,
    sharedTransitionScope: SharedTransitionScope? = null,
    animatedVisibilityScope: AnimatedVisibilityScope? = null,
) {
    val p = LumaTheme.palette
    val chapterRows = st.chapterRows
    val checkedKeys = remember(st.selectedKeys) { st.selectedKeys.toHashSet() }
    val workScopeKey = st.activeWorkId.ifEmpty { st.workTitle }
    var reading by remember(workScopeKey) { mutableStateOf<app.link.mobile.ReadingBook?>(null) }
    var choosing by remember(workScopeKey) { mutableStateOf(false) }
    reading?.let { app.link.mobile.ComicReader(it) { reading = null } }
    var more by remember(workScopeKey) { mutableStateOf(false) }
    var gridMode by remember(workScopeKey) { mutableStateOf(true) }
    var filterOpen by remember(workScopeKey) { mutableStateOf(false) }
    var rangeAnchor by remember(workScopeKey) { mutableStateOf<String?>(null) }
    var confirmUnfavOpen by remember(workScopeKey) { mutableStateOf(false) }
    var languageSheetOpen by remember(workScopeKey) { mutableStateOf(false) }
    var detailAtTop by remember(detailList) { mutableStateOf(true) }

    LaunchedEffect(detailList) {
        snapshotFlow { detailList.firstVisibleItemIndex == 0 }.collect { detailAtTop = it }
    }
    LaunchedEffect(workScopeKey) {
        if (workScopeKey.isNotEmpty()) detailList.scrollToItem(0)
    }

    val fieldColors = OutlinedTextFieldDefaults.colors(
        focusedContainerColor = p.surface,
        unfocusedContainerColor = p.surface,
        focusedBorderColor = p.accent,
        unfocusedBorderColor = p.separator,
        focusedTextColor = p.textPrimary,
        unfocusedTextColor = p.textPrimary,
        cursorColor = p.accent,
    )

    val activeGroupLabel = remember(st.groups, st.selectedGroup, st.originalLanguage, st.isLocal) {
        if (st.isLocal && st.selectedGroup == "all") {
            "全部"
        } else {
            val base = st.groups.firstOrNull { it.first == st.selectedGroup }?.second
                ?: st.groups.firstOrNull()?.second
                ?: "全部"
            val isOrig = !st.isLocal && ComicLanguage.isOriginalMatch(
                ComicLanguage.codeFromGroupId(st.selectedGroup),
                st.originalLanguage,
            )
            if (isOrig) "$base（原版）" else base
        }
    }

    val alternate = if (st.catalogLoginRequired && "baozimh" in st.recommended) "baozimh"
        else st.recommended.firstOrNull { it != st.workSourceId }
    val alternateName = st.availableSources.toMap()[alternate]?.substringBefore("（")
    Box(modifier = modifier.fillMaxSize()) {
        Column(modifier = Modifier.fillMaxSize()) {
            // Top bar with dynamic title reveal when scrolled past hero
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = { controller.clearActiveWork() }, modifier = Modifier.size(40.dp)) {
                    Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = "返回发现", tint = p.textPrimary)
                }
                AnimatedContent(
                    targetState = if (detailAtTop) "作品详情" else st.workTitle,
                    transitionSpec = { fadeIn(tween(180)) togetherWith fadeOut(tween(140)) },
                    label = "detail_topbar_title",
                    modifier = Modifier.weight(1f),
                ) { titleText ->
                    Text(
                        text = titleText,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                        color = p.textPrimary,
                    )
                }
                if (st.catalogLoaded && !st.isLocal && st.onlineEnabled && alternate != null && alternateName != null) {
                    TextButton(onClick = { controller.switchAndSearch(alternate) }, enabled = !st.busy && checkedKeys.isEmpty()) {
                        Text("搜$alternateName", maxLines = 1, style = MaterialTheme.typography.labelMedium)
                    }
                }
                IconButton(
                    onClick = {
                        if (st.isFavorite) confirmUnfavOpen = true else controller.toggleFavorite()
                    },
                    enabled = st.catalogLoaded,
                    modifier = Modifier.size(40.dp),
                ) {
                    Icon(
                        if (st.isFavorite) Icons.Rounded.Bookmark else Icons.Rounded.BookmarkBorder,
                        contentDescription = if (st.isFavorite) "取消收藏" else "收藏",
                        tint = if (st.isFavorite) p.accent else if (st.catalogLoaded) p.textSecondary else p.textMuted,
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
                contentPadding = PaddingValues(bottom = if (checkedKeys.isNotEmpty()) 84.dp else 16.dp),
            ) {
                // Compact Breeze-inspired hero with soft tinted cover backdrop
                item(key = "detail_hero") {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(20.dp))
                            .background(p.surface)
                            .animateContentSize(tween(240, easing = FastOutSlowInEasing)),
                    ) {
                        if (!st.isLocal && st.workCoverUrl.isNotBlank()) {
                            LumaCoverImage(
                                url = st.workCoverUrl,
                                thumbnail = true,
                                contentDescription = "",
                                placeholderIcon = Icons.AutoMirrored.Rounded.MenuBook,
                                modifier = Modifier
                                    .matchParentSize()
                                    .alpha(if (p.isDark) 0.16f else 0.10f),
                            )
                            Box(
                                modifier = Modifier
                                    .matchParentSize()
                                    .background(
                                        Brush.verticalGradient(
                                            listOf(
                                                p.surface.copy(alpha = 0.25f),
                                                p.surface.copy(alpha = 0.88f),
                                                p.surface,
                                            ),
                                        ),
                                    ),
                            )
                        }
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(12.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                                val coverMod = Modifier
                                    .width(92.dp)
                                    .aspectRatio(0.72f)
                                    .let { m ->
                                        if (sharedTransitionScope != null && animatedVisibilityScope != null && st.activeWorkId.isNotBlank()) {
                                            with(sharedTransitionScope) {
                                                m.sharedElement(
                                                    sharedContentState = rememberSharedContentState(key = "comic-cover-${st.activeWorkId.lowercase()}"),
                                                    animatedVisibilityScope = animatedVisibilityScope,
                                                    boundsTransform = { _, _ -> tween(320, easing = BreezeFlightEasing) },
                                                    clipInOverlayDuringTransition = OverlayClip(RoundedCornerShape(12.dp)),
                                                )
                                            }
                                        } else {
                                            m
                                        }
                                    }
                                    .clip(RoundedCornerShape(12.dp))
                                LumaCoverImage(
                                    url = st.workCoverUrl.takeIf { it.isNotBlank() },
                                    contentDescription = st.workTitle,
                                    placeholderIcon = Icons.AutoMirrored.Rounded.MenuBook,
                                    modifier = coverMod,
                                    enableTapToRetry = true,
                                    posterPlaceholder = if (st.isLocal) null else { waiting -> PosterBackground(waiting, p.isDark) },
                                )
                                Column(
                                    modifier = Modifier.weight(1f),
                                    verticalArrangement = Arrangement.spacedBy(5.dp),
                                ) {
                                    Text(
                                        text = st.workTitle,
                                        style = MaterialTheme.typography.titleMedium,
                                        fontWeight = FontWeight.Bold,
                                        color = p.textPrimary,
                                        maxLines = 2,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                    if (st.workAuthor.isNotBlank()) {
                                        Text(
                                            text = st.workAuthor,
                                            color = p.textSecondary,
                                            style = MaterialTheme.typography.bodySmall,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                    }
                                    FlowRow(
                                        horizontalArrangement = Arrangement.spacedBy(5.dp),
                                        verticalArrangement = Arrangement.spacedBy(5.dp),
                                    ) {
                                        val sourceShort = when {
                                            st.workSourceLabel.contains("Komiic", ignoreCase = true) -> "Komiic"
                                            st.workSourceLabel.contains("WeebCentral", ignoreCase = true) -> "WeebCentral"
                                            st.workSourceLabel.contains("包子") -> "包子漫画"
                                            st.workSourceLabel.isNotBlank() -> st.workSourceLabel
                                            else -> "MangaDex"
                                        }
                                        val sourceBadge = when {
                                            st.isLocal -> "本地目录"
                                            !st.catalogLoaded && st.busy -> "加载目录中…"
                                            !st.catalogLoaded -> "目录未加载"
                                            else -> "$sourceShort · ${st.chapterTotal} 话"
                                        }
                                        ComicMetaBadge(text = sourceBadge, highlight = true)
                                        if (st.workStatus.isNotBlank()) ComicMetaBadge(text = st.workStatus)
                                        if (st.downloadedKeys.isNotEmpty()) ComicMetaBadge(text = "已下 ${st.downloadedKeys.size}")
                                    }
                                    if (st.workUpdatedAt.isNotBlank()) {
                                        Text(
                                            text = "更新于 ${st.workUpdatedAt.take(10)}",
                                            color = p.textMuted,
                                            style = MaterialTheme.typography.labelSmall,
                                        )
                                    }
                                }
                            }

                            if (st.workDescription.isNotBlank() || st.workTags.isNotEmpty()) {
                                Column(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clip(RoundedCornerShape(10.dp))
                                        .clickable { more = !more },
                                    verticalArrangement = Arrangement.spacedBy(5.dp),
                                ) {
                                    if (st.workDescription.isNotBlank()) {
                                        Text(
                                            text = st.workDescription,
                                            color = p.textSecondary,
                                            style = MaterialTheme.typography.bodySmall,
                                            maxLines = if (more) Int.MAX_VALUE else 2,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                    }
                                    if (st.workTags.isNotEmpty() && more) {
                                        FlowRow(
                                            horizontalArrangement = Arrangement.spacedBy(5.dp),
                                            verticalArrangement = Arrangement.spacedBy(5.dp),
                                        ) {
                                            st.workTags.forEach { tag -> ComicMetaBadge(text = tag) }
                                        }
                                    }
                                    Text(
                                        text = if (more) "收起" else "展开全文与标签",
                                        style = MaterialTheme.typography.labelSmall,
                                        fontWeight = FontWeight.SemiBold,
                                        color = p.accent,
                                    )
                                }
                            }
                        }
                    }
                }

                // Smooth fade transition from loading card into loaded chapter list
                item(key = "chapter_section") {
                    // Use a tri-state key so exiting the loading card cannot briefly flip to
                    // "目录暂未加载" when busy turns false at the same moment catalogLoaded turns true.
                    val catalogViewState = when {
                        st.catalogLoaded -> 2
                        st.busy -> 0
                        else -> 1
                    }
                    AnimatedContent(
                        targetState = catalogViewState,
                        transitionSpec = {
                            (fadeIn(tween(220, easing = FastOutSlowInEasing)) +
                                scaleIn(initialScale = 0.985f, animationSpec = tween(220, easing = FastOutSlowInEasing))) togetherWith
                                fadeOut(tween(150))
                        },
                        label = "catalog_loaded_fade",
                    ) { viewState ->
                        if (viewState != 2) {
                            Surface(
                                modifier = Modifier.fillMaxWidth(),
                                shape = RoundedCornerShape(16.dp),
                                color = p.surface,
                                border = BorderStroke(0.5.dp, p.separator),
                            ) {
                                if (viewState == 0) {
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .padding(horizontal = 16.dp, vertical = 18.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                                    ) {
                                        CircularProgressIndicator(modifier = Modifier.size(20.dp), strokeWidth = 2.dp, color = p.accent)
                                        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                            Text("正在加载章节目录…", style = MaterialTheme.typography.titleSmall, color = p.textPrimary)
                                            Text("自动优先匹配系统语言，其次原版。", style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                                        }
                                    }
                                } else {
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .padding(horizontal = 16.dp, vertical = 14.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.SpaceBetween,
                                    ) {
                                        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                            Text(if (st.catalogLoginRequired) "此目录需要登录" else if (st.copyRestricted) "来源限制了目录访问" else "目录暂未加载",
                                                style = MaterialTheme.typography.titleSmall, color = p.textPrimary)
                                            Text(if (alternate != null) "可换源搜索同名作品，章节需重新确认。"
                                                else "可重试获取章节列表，或返回发现页浏览其他作品。",
                                                style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                                        }
                                        Spacer(Modifier.width(10.dp))
                                        OutlinedButton(
                                            onClick = {
                                                if (alternate != null) controller.switchAndSearch(alternate)
                                                else if (st.copyRestricted) controller.prepareAlternateSearch()
                                                else controller.refreshCatalog()
                                            },
                                            enabled = st.onlineEnabled,
                                            shape = CircleShape,
                                        ) { Text(if (alternateName != null) "搜$alternateName" else if (st.copyRestricted) "换源搜索" else "重试") }
                                    }
                                }
                            }
                        } else {
                            Column(verticalArrangement = Arrangement.spacedBy(7.dp)) {
                                if (chapterRows.any { it.complete } && (st.isLocal || st.onlineEnabled)) {
                                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                        val resume = remember(workScopeKey, reading, st.selectedGroup, chapterRows) {
                                            reading == null && controller.reader()?.resume == true
                                        }
                                        androidx.compose.material3.Button(
                                            onClick = { reading = controller.reader() },
                                            enabled = st.enabled && !st.busy,
                                            modifier = Modifier.weight(1f),
                                            colors = androidx.compose.material3.ButtonDefaults.buttonColors(containerColor = p.accent),
                                        ) { Text(if (resume) "继续阅读" else "开始阅读", color = p.bg) }
                                        TextButton(onClick = { choosing = !choosing; rangeAnchor = null }) {
                                            Text(if (choosing) "完成选择" else "多选下载", color = p.accent)
                                        }
                                    }
                                }
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                                ) {
                                    Box(
                                        modifier = Modifier
                                            .width(3.dp)
                                            .height(15.dp)
                                            .clip(CircleShape)
                                            .background(p.accent),
                                    )
                                    Text(
                                        text = "章节目录",
                                        style = MaterialTheme.typography.titleSmall,
                                        fontWeight = FontWeight.Bold,
                                        color = p.textPrimary,
                                    )
                                    Text(
                                        text = "${chapterRows.size} 话",
                                        style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                                        color = p.textMuted,
                                    )
                                    Spacer(Modifier.weight(1f))
                                    IconButton(onClick = { filterOpen = !filterOpen }, modifier = Modifier.size(34.dp)) {
                                        Icon(
                                            if (filterOpen) Icons.Rounded.Close else Icons.Rounded.Search,
                                            contentDescription = "筛选章节",
                                            tint = if (filterOpen || st.filterText.isNotBlank()) p.accent else p.textSecondary,
                                            modifier = Modifier.size(18.dp),
                                        )
                                    }
                                    IconButton(onClick = { gridMode = !gridMode }, modifier = Modifier.size(34.dp)) {
                                        Icon(
                                            if (gridMode) Icons.AutoMirrored.Rounded.ViewList else Icons.Rounded.GridView,
                                            contentDescription = if (gridMode) "切换为列表视图" else "切换为宫格视图",
                                            tint = p.textSecondary,
                                            modifier = Modifier.size(18.dp),
                                        )
                                    }
                                    Surface(
                                        onClick = { controller.setSortDesc(!st.sortDesc) },
                                        shape = CircleShape,
                                        color = p.surface,
                                        border = BorderStroke(0.5.dp, p.separator),
                                        modifier = Modifier.size(34.dp),
                                    ) {
                                        Box(contentAlignment = Alignment.Center) {
                                            Icon(
                                                Icons.Rounded.SwapVert,
                                                contentDescription = if (st.sortDesc) "倒序" else "正序",
                                                tint = if (st.sortDesc) p.accent else p.textSecondary,
                                                modifier = Modifier.size(17.dp),
                                            )
                                        }
                                    }
                                }

                                // Clean action row: [Language Picker Pill] | 仅未下 | 全选 | 反选 | 撤销
                                Row(
                                    modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    if (st.groups.isNotEmpty() || st.isLocal) {
                                        Surface(
                                            onClick = { if (st.groups.size > 1 || st.isLocal) languageSheetOpen = true },
                                            shape = CircleShape,
                                            color = p.accentSoft,
                                            border = BorderStroke(0.6.dp, p.accent.copy(alpha = 0.45f)),
                                            modifier = Modifier.defaultMinSize(minHeight = 32.dp),
                                        ) {
                                            Row(
                                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                                                verticalAlignment = Alignment.CenterVertically,
                                                horizontalArrangement = Arrangement.spacedBy(4.dp),
                                            ) {
                                                Icon(Icons.Rounded.Language, contentDescription = null, tint = p.accent, modifier = Modifier.size(14.dp))
                                                Text(
                                                    text = activeGroupLabel,
                                                    style = MaterialTheme.typography.labelSmall,
                                                    fontWeight = FontWeight.SemiBold,
                                                    color = p.accent,
                                                    maxLines = 1,
                                                )
                                                if (st.groups.size > 1) {
                                                    Text(
                                                        text = "${st.groups.size}",
                                                        style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                                                        color = p.accent.copy(alpha = 0.72f),
                                                    )
                                                    Icon(Icons.Rounded.UnfoldMore, contentDescription = "切换语言", tint = p.accent, modifier = Modifier.size(14.dp))
                                                }
                                            }
                                        }
                                    }
                                    QuickActionPill(
                                        label = "仅未下",
                                        enabled = st.canSelectUndownloaded,
                                        accent = st.canSelectUndownloaded,
                                        onClick = { controller.selectOnlyNotDownloaded() },
                                    )
                                    QuickActionPill(
                                        label = if (chapterRows.any { it.complete && it.key !in checkedKeys }) "全选" else "取消全选",
                                        onClick = { controller.toggleAllVisible() },
                                    )
                                    QuickActionPill(label = "反选", onClick = { controller.invertVisible() })
                                    if (st.undoAvailable) {
                                        QuickActionPill(label = "撤销", accent = true, onClick = { controller.undo() })
                                    }
                                }

                                AnimatedVisibility(visible = filterOpen || st.filterText.isNotBlank()) {
                                    OutlinedTextField(
                                        value = st.filterText,
                                        onValueChange = { controller.setFilterText(it) },
                                        modifier = Modifier.fillMaxWidth(),
                                        singleLine = true,
                                        shape = RoundedCornerShape(14.dp),
                                        colors = fieldColors,
                                        placeholder = { Text("筛选章节名（保留已勾选）", style = MaterialTheme.typography.bodySmall, color = p.textMuted) },
                                    )
                                }

                                AnimatedVisibility(visible = rangeAnchor != null) {
                                    val anchorTitle = chapterRows.firstOrNull { it.key == rangeAnchor }?.title ?: "已选起点"
                                    Surface(
                                        shape = RoundedCornerShape(12.dp),
                                        color = p.accentSoft,
                                        border = BorderStroke(0.8.dp, p.accent.copy(alpha = 0.5f)),
                                        modifier = Modifier.fillMaxWidth(),
                                    ) {
                                        Row(
                                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                                            verticalAlignment = Alignment.CenterVertically,
                                            horizontalArrangement = Arrangement.SpaceBetween,
                                        ) {
                                            Text(
                                                text = "区间起点：$anchorTitle · 点击终点一键连选",
                                                style = MaterialTheme.typography.labelSmall,
                                                color = p.accent,
                                                maxLines = 1,
                                                overflow = TextOverflow.Ellipsis,
                                                modifier = Modifier.weight(1f),
                                            )
                                            TextButton(
                                                onClick = { rangeAnchor = null },
                                                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp),
                                            ) { Text("取消", color = p.accent, style = MaterialTheme.typography.labelSmall) }
                                        }
                                    }
                                }

                                // Smooth crossfade when toggling Grid <-> List chapter view
                                AnimatedContent(
                                    targetState = gridMode,
                                    transitionSpec = {
                                        (fadeIn(tween(180, easing = FastOutSlowInEasing)) +
                                            scaleIn(initialScale = 0.985f, animationSpec = tween(180))) togetherWith
                                            fadeOut(tween(130))
                                    },
                                    label = "chapter_view_mode",
                                ) { isGrid ->
                                    if (chapterRows.isEmpty()) {
                                        Text("当前筛选下没有章节", modifier = Modifier.padding(14.dp), color = p.textSecondary)
                                    } else if (isGrid) {
                                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                            chapterRows.chunked(3).forEach { trio ->
                                                Row(
                                                    modifier = Modifier.fillMaxWidth(),
                                                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                                                ) {
                                                    trio.forEach { row ->
                                                        val isChecked = row.key in checkedKeys
                                                        val isDownloaded = row.key in st.downloadedKeys
                                                        val liveStatus = st.activeChapterStatuses[row.key]
                                                        val isAnchor = rangeAnchor == row.key
                                                        ComicChapterGridTile(
                                                            row = row,
                                                            checked = isChecked,
                                                            downloaded = isDownloaded,
                                                            liveStatus = liveStatus,
                                                            isAnchor = isAnchor,
                                                            enabled = st.enabled,
                                                            onTap = {
                                                                val anchor = rangeAnchor
                                                                if (anchor != null) {
                                                                    controller.selectRange(anchor, row.key)
                                                                    rangeAnchor = null
                                                                } else if (row.complete) {
                                                                    if (choosing || (!st.isLocal && !st.onlineEnabled)) controller.setChecked(row.key, !isChecked)
                                                                    else reading = controller.reader(row.key)
                                                                }
                                                            },
                                                            onLongPress = {
                                                                if (row.complete) {
                                                                    val anchor = rangeAnchor
                                                                    if (anchor == null) {
                                                                        choosing = true
                                                                        rangeAnchor = row.key
                                                                        if (!isChecked) controller.setChecked(row.key, true)
                                                                    } else {
                                                                        controller.selectRange(anchor, row.key)
                                                                        rangeAnchor = null
                                                                    }
                                                                }
                                                            },
                                                            modifier = Modifier.weight(1f),
                                                        )
                                                    }
                                                    repeat(3 - trio.size) {
                                                        Spacer(Modifier.weight(1f))
                                                    }
                                                }
                                            }
                                        }
                                    } else {
                                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                            chapterRows.forEachIndexed { idx, row ->
                                                val isChecked = row.key in checkedKeys
                                                val displayNum = if (st.sortDesc) chapterRows.size - idx else idx + 1
                                                ComicChapterListRow(
                                                    indexNum = displayNum,
                                                    row = row,
                                                    checked = isChecked,
                                                    downloaded = row.key in st.downloadedKeys,
                                                    liveStatus = st.activeChapterStatuses[row.key],
                                                    expanded = st.previewKey == row.key,
                                                    isAnchor = rangeAnchor == row.key,
                                                    enabled = st.enabled,
                                                    controller = controller,
                                                    onToggleOrRange = {
                                                        val anchor = rangeAnchor
                                                        if (anchor != null) {
                                                            controller.selectRange(anchor, row.key)
                                                            rangeAnchor = null
                                                        } else if (row.complete) {
                                                            if (choosing || (!st.isLocal && !st.onlineEnabled)) controller.setChecked(row.key, !isChecked)
                                                                    else reading = controller.reader(row.key)
                                                        }
                                                    },
                                                    onLongPress = {
                                                        if (row.complete) {
                                                            val anchor = rangeAnchor
                                                            if (anchor == null) {
                                                                choosing = true
                                                                        rangeAnchor = row.key
                                                                if (!isChecked) controller.setChecked(row.key, true)
                                                            } else {
                                                                controller.selectRange(anchor, row.key)
                                                                rangeAnchor = null
                                                            }
                                                        }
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
            }
        }

        // Sleek floating selection pill bar
        AnimatedVisibility(
            visible = st.catalogLoaded && checkedKeys.isNotEmpty(),
            enter = slideInVertically(tween(220, easing = FastOutSlowInEasing)) { it } + fadeIn(tween(180)),
            exit = slideOutVertically(tween(180, easing = FastOutSlowInEasing)) { it } + fadeOut(tween(140)),
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .fillMaxWidth()
                .padding(bottom = 8.dp),
        ) {
            Surface(
                shape = CircleShape,
                color = p.chromeSurface,
                border = BorderStroke(0.6.dp, p.chromeBorder),
                shadowElevation = if (p.isDark) 6.dp else 12.dp,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 16.dp, end = 8.dp, top = 7.dp, bottom = 7.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = "已选 ${checkedKeys.size} 项",
                        style = MaterialTheme.typography.labelLarge.copy(fontFeatureSettings = "tnum"),
                        fontWeight = FontWeight.Bold,
                        color = p.accent,
                        maxLines = 1,
                    )
                    TextButton(
                        onClick = { controller.toggleAllVisible() },
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 4.dp),
                        modifier = Modifier.defaultMinSize(minHeight = 36.dp),
                    ) {
                        Icon(Icons.Rounded.SelectAll, contentDescription = null, tint = p.textPrimary, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(3.dp))
                        Text(
                            if (chapterRows.any { it.complete && it.key !in checkedKeys }) "全选" else "取消全选",
                            style = MaterialTheme.typography.labelMedium,
                            color = p.textPrimary,
                            maxLines = 1,
                        )
                    }
                    Spacer(Modifier.weight(1f))
                    Button(
                        onClick = onOpenDownloadSheet,
                        enabled = st.enabled,
                        shape = CircleShape,
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 8.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = MaterialTheme.colorScheme.primary,
                            contentColor = MaterialTheme.colorScheme.onPrimary,
                        ),
                        modifier = Modifier.defaultMinSize(minHeight = 38.dp),
                    ) {
                        Icon(Icons.Rounded.Download, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(4.dp))
                        Text(if (st.isLocal) "成书" else "下载", style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.SemiBold)
                    }
                    IconButton(
                        onClick = {
                            rangeAnchor = null
                            controller.clearSelection()
                        },
                        modifier = Modifier.size(36.dp),
                    ) {
                        Icon(Icons.Rounded.Close, contentDescription = "清空选择", tint = p.textSecondary, modifier = Modifier.size(18.dp))
                    }
                }
            }
        }
    }

    // Breeze-style Language Picker BottomSheet (System Language -> Original -> Others)
    if (languageSheetOpen) {
        ModalBottomSheet(
            onDismissRequest = { languageSheetOpen = false },
            sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
            containerColor = p.bg,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp)
                    .padding(bottom = 26.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Surface(shape = RoundedCornerShape(10.dp), color = p.accentSoft, modifier = Modifier.size(34.dp)) {
                            Box(contentAlignment = Alignment.Center) {
                                Icon(Icons.Rounded.Language, contentDescription = null, tint = p.accent, modifier = Modifier.size(18.dp))
                            }
                        }
                        Column {
                            Text("选择语言版本", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, color = p.textPrimary)
                            Text("已按系统语言 → 原版 → 其他语言排序", style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                        }
                    }
                    IconButton(onClick = { languageSheetOpen = false }, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.Rounded.Close, contentDescription = "关闭", tint = p.textSecondary)
                    }
                }

                LazyColumn(
                    modifier = Modifier.fillMaxWidth().heightIn(max = 380.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (st.isLocal) {
                        item(key = "all_local") {
                            LanguageOptionRow(
                                label = "全部",
                                count = st.chapterTotal,
                                selected = st.selectedGroup == "all",
                                badges = emptyList(),
                                onClick = {
                                    controller.setFilterGroup("all")
                                    languageSheetOpen = false
                                },
                            )
                        }
                    }
                    items(st.groups, key = { it.first }) { (gid, label) ->
                        val code = ComicLanguage.codeFromGroupId(gid)
                        val badges = buildList {
                            if (!st.isLocal && ComicLanguage.isExactSystemMatch(code, st.systemLanguageTag)) {
                                add("系统语言")
                            } else if (!st.isLocal && ComicLanguage.isSystemFamilyMatch(code, st.systemLanguageTag)) {
                                add("同语系")
                            }
                            if (!st.isLocal && ComicLanguage.isOriginalMatch(code, st.originalLanguage)) {
                                add("原版")
                            }
                        }
                        LanguageOptionRow(
                            label = label,
                            count = st.groupCounts[gid] ?: 0,
                            selected = st.selectedGroup == gid,
                            badges = badges,
                            onClick = {
                                controller.setFilterGroup(gid)
                                languageSheetOpen = false
                            },
                        )
                    }
                }
            }
        }
    }

    // Breeze-style Unfavorite Confirmation BottomSheet
    if (confirmUnfavOpen) {
        ModalBottomSheet(
            onDismissRequest = { confirmUnfavOpen = false },
            sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
            containerColor = p.bg,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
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
                        Surface(shape = RoundedCornerShape(10.dp), color = Color(0x22FF9F0A), modifier = Modifier.size(34.dp)) {
                            Box(contentAlignment = Alignment.Center) {
                                Icon(Icons.Rounded.StarOutline, contentDescription = null, tint = Color(0xFFFF9F0A), modifier = Modifier.size(19.dp))
                            }
                        }
                        Text("确认取消收藏", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, color = p.textPrimary)
                    }
                    IconButton(onClick = { confirmUnfavOpen = false }, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.Rounded.Close, contentDescription = "关闭", tint = p.textSecondary)
                    }
                }
                Text(
                    "确定将《${st.workTitle}》从我的收藏书架中移除吗？已下载的本地成品不会被删除。",
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textSecondary,
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp, Alignment.End),
                ) {
                    OutlinedButton(onClick = { confirmUnfavOpen = false }, shape = CircleShape) {
                        Text("取消", color = p.textPrimary)
                    }
                    Button(
                        onClick = {
                            confirmUnfavOpen = false
                            controller.toggleFavorite()
                        },
                        shape = CircleShape,
                        colors = ButtonDefaults.buttonColors(containerColor = p.danger.copy(alpha = 0.14f), contentColor = p.danger),
                    ) {
                        Text("确认移除", fontWeight = FontWeight.SemiBold)
                    }
                }
            }
        }
    }
}

@Composable
private fun LanguageOptionRow(
    label: String,
    count: Int,
    selected: Boolean,
    badges: List<String>,
    onClick: () -> Unit,
) {
    val p = LumaTheme.palette
    Surface(
        onClick = onClick,
        shape = RoundedCornerShape(14.dp),
        color = if (selected) p.accentSoft else p.surface,
        border = BorderStroke(if (selected) 1.1.dp else 0.5.dp, if (selected) p.accent.copy(alpha = 0.5f) else p.separator),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.bodyMedium,
                fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium,
                color = if (selected) p.accent else p.textPrimary,
            )
            badges.forEach { badge ->
                ComicMetaBadge(text = badge, highlight = badge == "系统语言" || badge == "原版")
            }
            Spacer(Modifier.weight(1f))
            Text(
                text = "$count 话",
                style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                color = p.textMuted,
            )
            if (selected) {
                Icon(Icons.Rounded.Check, contentDescription = "当前选中", tint = p.accent, modifier = Modifier.size(18.dp))
            }
        }
    }
}

@Composable
private fun ChapterTrailingStatus(
    liveStatus: String?,
    downloaded: Boolean,
    complete: Boolean,
    onSingleDownload: () -> Unit,
    enabled: Boolean,
) {
    val p = LumaTheme.palette
    when {
        liveStatus in LIVE_PROGRESS_STATUSES -> {
            Box(modifier = Modifier.size(32.dp), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(modifier = Modifier.size(17.dp), strokeWidth = 2.dp, color = p.accent)
            }
        }
        liveStatus == "queued" -> {
            Box(modifier = Modifier.size(32.dp), contentAlignment = Alignment.Center) {
                Icon(Icons.Rounded.HourglassTop, contentDescription = "排队中", tint = p.accent, modifier = Modifier.size(17.dp))
            }
        }
        complete -> {
            IconButton(onClick = onSingleDownload, enabled = enabled, modifier = Modifier.size(34.dp)) {
                Icon(
                    if (downloaded) Icons.Rounded.CheckCircle else Icons.Rounded.Download,
                    contentDescription = if (downloaded) "已下载（再次下载）" else "下载本话",
                    tint = if (downloaded) p.accent else p.textMuted,
                    modifier = Modifier.size(18.dp),
                )
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ComicChapterGridTile(
    row: ComicChapterRow,
    checked: Boolean,
    downloaded: Boolean,
    liveStatus: String?,
    isAnchor: Boolean,
    enabled: Boolean,
    onTap: () -> Unit,
    onLongPress: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val p = LumaTheme.palette
    val container by animateColorAsState(
        targetValue = when {
            isAnchor -> p.accent.copy(alpha = 0.22f)
            checked -> p.accentSoft
            downloaded -> p.surface.copy(alpha = 0.62f)
            else -> p.surface
        },
        animationSpec = tween(160),
        label = "chapter_tile_bg",
    )
    val borderColor by animateColorAsState(
        targetValue = if (isAnchor || checked) p.accent else p.separator,
        animationSpec = tween(160),
        label = "chapter_tile_border",
    )
    Surface(
        shape = RoundedCornerShape(11.dp),
        color = container,
        border = BorderStroke(if (isAnchor) 1.5.dp else if (checked) 1.1.dp else 0.5.dp, borderColor),
        modifier = modifier
            .defaultMinSize(minHeight = 46.dp)
            .clip(RoundedCornerShape(11.dp))
            .combinedClickable(
                enabled = enabled && row.complete,
                onClick = onTap,
                onLongClick = onLongPress,
            ),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 6.dp),
            verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = row.title,
                    style = MaterialTheme.typography.labelMedium,
                    fontWeight = if (checked) FontWeight.Bold else FontWeight.Medium,
                    color = if (!row.complete) p.textMuted else if (checked) p.accent else if (downloaded) p.textSecondary else p.textPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                when {
                    liveStatus in LIVE_PROGRESS_STATUSES -> {
                        CircularProgressIndicator(modifier = Modifier.size(12.dp).padding(start = 2.dp), strokeWidth = 1.6.dp, color = p.accent)
                    }
                    liveStatus == "queued" -> {
                        Icon(Icons.Rounded.HourglassTop, contentDescription = null, tint = p.accent, modifier = Modifier.size(12.dp))
                    }
                    checked -> {
                        Icon(Icons.Rounded.CheckCircle, contentDescription = null, tint = p.accent, modifier = Modifier.size(13.dp))
                    }
                }
            }
            val sub = when {
                liveStatus in LIVE_PROGRESS_STATUSES -> "下载中"
                liveStatus == "queued" -> "排队中"
                downloaded -> "已下"
                row.versions.size > 1 -> "${row.versions.size}版"
                else -> row.detail
            }
            Text(
                text = sub,
                style = MaterialTheme.typography.labelSmall,
                color = if (liveStatus != null || downloaded) p.accent else p.textMuted,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ComicChapterListRow(
    indexNum: Int,
    row: ComicChapterRow,
    checked: Boolean,
    downloaded: Boolean,
    liveStatus: String?,
    expanded: Boolean,
    isAnchor: Boolean,
    enabled: Boolean,
    controller: ComicController,
    onToggleOrRange: () -> Unit,
    onLongPress: () -> Unit,
) {
    val p = LumaTheme.palette
    var versions by remember(row.key) { mutableStateOf(false) }
    val bgColor by animateColorAsState(
        targetValue = if (checked || isAnchor) p.accentSoft else p.surface,
        animationSpec = tween(160),
        label = "chapter_row_bg",
    )
    Surface(
        shape = RoundedCornerShape(14.dp),
        color = bgColor,
        border = if (isAnchor) BorderStroke(1.2.dp, p.accent) else if (checked) BorderStroke(1.dp, p.accent.copy(alpha = 0.5f)) else BorderStroke(0.5.dp, p.separator),
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .combinedClickable(
                enabled = enabled,
                onClick = { if (row.complete) onToggleOrRange() else controller.clickTitle(row.key) },
                onLongClick = onLongPress,
            ),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .defaultMinSize(minHeight = 48.dp)
                .padding(start = 12.dp, end = 6.dp, top = 6.dp, bottom = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (checked) {
                Icon(Icons.Rounded.CheckCircle, contentDescription = "已选", tint = p.accent, modifier = Modifier.size(20.dp))
            } else {
                Text(
                    text = indexNum.toString(),
                    style = MaterialTheme.typography.labelLarge.copy(fontFeatureSettings = "tnum"),
                    fontWeight = FontWeight.SemiBold,
                    color = if (downloaded) p.textMuted else p.accent,
                    modifier = Modifier.width(24.dp),
                )
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = row.title,
                    color = if (!row.complete || downloaded) p.textSecondary else p.textPrimary,
                    style = MaterialTheme.typography.bodyMedium,
                    fontWeight = if (checked) FontWeight.SemiBold else FontWeight.Medium,
                    maxLines = if (expanded) 4 else 1,
                    overflow = TextOverflow.Ellipsis,
                )
                if (expanded || row.versions.size > 1) {
                    Text(
                        text = "${row.groupTitle} · ${row.detail}",
                        color = p.textMuted,
                        style = MaterialTheme.typography.labelSmall,
                        maxLines = if (expanded) 4 else 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
            if (row.versions.size > 1) {
                Box {
                    TextButton(onClick = { versions = true }, contentPadding = PaddingValues(horizontal = 4.dp)) {
                        Text("${row.versions.size} 版", color = p.accent, style = MaterialTheme.typography.labelSmall, maxLines = 1)
                    }
                    CascadeDropdownMenu(expanded = versions, onDismissRequest = { versions = false }) {
                        row.versions.forEachIndexed { index, edition ->
                            DropdownMenuItem(
                                text = { Text((if (row.key == edition.key) "✓ " else "") + "${index + 1} · " + edition.label) },
                                enabled = edition.available,
                                onClick = {
                                    versions = false
                                    controller.chooseEdition(row.key, edition.key)
                                },
                            )
                        }
                    }
                }
            }
            ChapterTrailingStatus(
                liveStatus = liveStatus,
                downloaded = downloaded,
                complete = row.complete,
                enabled = enabled,
                onSingleDownload = { controller.downloadSingleChapter(row.key, stayOnDetail = true) },
            )
        }
    }
}

@Composable
internal fun ComicMetaBadge(
    text: String,
    highlight: Boolean = false,
) {
    val p = LumaTheme.palette
    Surface(
        shape = RoundedCornerShape(9.dp),
        color = if (highlight) p.accentSoft else p.activePill,
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.labelSmall,
            color = if (highlight) p.accent else p.textSecondary,
            fontWeight = if (highlight) FontWeight.SemiBold else FontWeight.Medium,
            maxLines = 1,
            modifier = Modifier.padding(horizontal = 7.dp, vertical = 3.dp),
        )
    }
}

@Composable
internal fun ComicPillChip(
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
        modifier = Modifier.defaultMinSize(minHeight = 32.dp),
    ) {
        Box(
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall,
                fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                color = if (selected) MaterialTheme.colorScheme.onPrimary else p.textPrimary,
                maxLines = 1,
                softWrap = false,
            )
        }
    }
}

@Composable
private fun QuickActionPill(
    label: String,
    enabled: Boolean = true,
    accent: Boolean = false,
    onClick: () -> Unit,
) {
    val p = LumaTheme.palette
    Surface(
        onClick = onClick,
        enabled = enabled,
        shape = CircleShape,
        color = if (accent && enabled) p.accentSoft else p.surface,
        border = BorderStroke(0.5.dp, if (accent && enabled) p.accent.copy(alpha = 0.5f) else p.separator),
        modifier = Modifier.defaultMinSize(minHeight = 32.dp),
    ) {
        Box(
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall,
                fontWeight = if (accent) FontWeight.SemiBold else FontWeight.Medium,
                color = when {
                    !enabled -> p.textMuted
                    accent -> p.accent
                    else -> p.textPrimary
                },
                maxLines = 1,
            )
        }
    }
}
