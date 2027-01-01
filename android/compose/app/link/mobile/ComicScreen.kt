package app.link.mobile

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.ExperimentalSharedTransitionApi
import androidx.compose.animation.SharedTransitionLayout
import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.LazyGridState
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Info
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.link.mobile.ui.comic.ComicDetailView
import app.link.mobile.ui.comic.ComicDiscoverView
import app.link.mobile.ui.comic.ComicDownloadSheet
import app.link.mobile.ui.comic.ComicLibraryView
import app.link.mobile.ui.comic.ComicTasksView
import app.link.mobile.ui.components.LumaSegmentedControl
import app.link.mobile.ui.theme.LumaTheme
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.distinctUntilChanged

// Signature motion curve matching Breeze's comic cover flight feel.
internal val BreezeFlightEasing = CubicBezierEasing(0.24f, 0.16f, 0.28f, 1.0f)

@OptIn(ExperimentalSharedTransitionApi::class)
@Composable
internal fun ComicScreen(
    controller: ComicController,
    modifier: Modifier = Modifier,
) {
    val st by controller.state.collectAsStateWithLifecycle()
    val p = LumaTheme.palette
    val gridKey = st.activeSourceId + "_" + st.browseMode
    val gridPos = remember(st.feedQuery) {
        if (st.feedQuery == null || st.discoverItems.isEmpty()) intArrayOf(0, 0)
        else controller.savedGridPosition(gridKey)
    }
    val gridState = remember(st.feedQuery) {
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
                    if (st.feedQuery != null && gridState.layoutInfo.totalItemsCount > 0) controller.saveGridPosition(
                        gridKey,
                        gridState.firstVisibleItemIndex,
                        gridState.firstVisibleItemScrollOffset,
                    )
                }
            }
    }

    val detailList = rememberLazyListState()
    val workScopeKey = st.activeWorkId.ifEmpty { st.workTitle }
    var downloadSheetOpen by remember(workScopeKey) { mutableStateOf(false) }

    val treeLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocumentTree(),
    ) { uri -> if (uri != null) controller.importLocalTree(uri) }

    LaunchedEffect(st.sourceCooldownSec > 0) {
        while (st.sourceCooldownSec > 0) {
            delay(1000L)
            controller.refreshSourceHealth()
        }
    }

    val lifecycleOwner = LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner, controller) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                controller.refreshLibrary()
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    val inComicDetail = st.pageTab == 0 && st.workTitle.isNotEmpty()
    LaunchedEffect(st.pageTab, inComicDetail, st.activeWorkId) {
        if (st.pageTab == 1 || st.pageTab == 2 || inComicDetail) {
            controller.refreshLibrary()
        }
    }

    LaunchedEffect(st.pageTab, st.onlineEnabled, st.workTitle) {
        if (st.pageTab == 0 && st.onlineEnabled && st.workTitle.isEmpty() && st.discoverItems.isEmpty() && !st.busy && !st.discoverBusy && st.errorText.isEmpty()) {
            controller.loadDiscover(st.browseMode)
        }
    }

    val showNotice = st.noticeText.isNotEmpty() &&
        !(st.pageTab == 0 && st.workTitle.isNotEmpty() && st.noticeText.startsWith("已加载"))
    LaunchedEffect(st.noticeText, showNotice) {
        if (showNotice) {
            delay(2600L)
            controller.clearNotice()
        }
    }

    BackHandler(enabled = st.pageTab == 0 && st.workTitle.isNotEmpty()) {
        controller.clearActiveWork()
    }

    val activeTaskCount = st.tasks.count {
        it.status in listOf("downloading", "packaging", "queued", "paused", "resolving", "verifying", "running")
    }

    Box(
        modifier = modifier
            .fillMaxSize()
            .background(p.bg),
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(horizontal = 12.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            val inDetail = st.pageTab == 0 && st.workTitle.isNotEmpty()
            AnimatedVisibility(
                visible = !inDetail,
                enter = fadeIn(tween(180)) + slideInVertically(tween(200)) { -it / 2 },
                exit = fadeOut(tween(140)) + slideOutVertically(tween(160)) { -it / 2 },
            ) {
                LumaSegmentedControl(
                    items = listOf(
                        "发现",
                        if (activeTaskCount > 0) "任务 ($activeTaskCount)" else "任务",
                        "成品库",
                    ),
                    selectedIndex = st.pageTab,
                    onSelect = { idx ->
                        controller.setPageTab(idx)
                        if (idx == 1 || idx == 2) controller.refreshLibrary()
                    },
                    modifier = Modifier.padding(top = 4.dp),
                )
            }

            AnimatedVisibility(
                visible = st.errorText.isNotEmpty(),
                enter = fadeIn(tween(180)) + slideInVertically(tween(200)) { -it / 2 },
                exit = fadeOut(tween(150)) + slideOutVertically(tween(160)) { -it / 2 },
            ) {
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    color = p.danger.copy(alpha = 0.12f),
                    border = BorderStroke(0.5.dp, p.danger.copy(alpha = 0.4f)),
                    shape = RoundedCornerShape(12.dp),
                ) {
                    Text(
                        text = st.errorText,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                        style = MaterialTheme.typography.bodySmall,
                        color = p.danger,
                    )
                }
            }

            // Smooth directional transitions between Discover / Task / Library tabs
            AnimatedContent(
                targetState = st.pageTab,
                transitionSpec = {
                    val forward = targetState > initialState
                    val enter = slideInHorizontally(
                        animationSpec = tween(250, easing = BreezeFlightEasing),
                        initialOffsetX = { w -> if (forward) w / 6 else -w / 6 },
                    ) + fadeIn(tween(210, easing = BreezeFlightEasing))
                    val exit = slideOutHorizontally(
                        animationSpec = tween(200, easing = BreezeFlightEasing),
                        targetOffsetX = { w -> if (forward) -w / 8 else w / 8 },
                    ) + fadeOut(tween(160))
                    enter togetherWith exit
                },
                label = "comic_tab_transition",
                modifier = Modifier.weight(1f).fillMaxWidth(),
            ) { tab ->
                when (tab) {
                    0 -> {
                        // Breeze-matched shared-element cover flight between Discover grid and Work Detail
                        val rowFeed = st.feedQuery?.let {
                            it.mode == "ranking" || (it.mode == "update" && it.source in setOf("copy4000", "zaimanhua"))
                        } == true
                        val leanGrid = remember { Runtime.getRuntime().maxMemory() <= (384L shl 20) }
                        ComicTransitionHost(!rowFeed && !leanGrid) { transitions ->
                            val showingDetail = st.workTitle.isNotEmpty()
                            AnimatedContent(
                                targetState = showingDetail,
                                transitionSpec = {
                                    if (targetState) {
                                        val enter = slideInHorizontally(
                                            animationSpec = tween(320, easing = BreezeFlightEasing),
                                            initialOffsetX = { w -> w / 8 },
                                        ) + fadeIn(tween(240, easing = BreezeFlightEasing))
                                        val exit = fadeOut(tween(200, easing = FastOutSlowInEasing)) +
                                            scaleOut(targetScale = 0.96f, animationSpec = tween(260, easing = BreezeFlightEasing))
                                        enter togetherWith exit
                                    } else {
                                        val enter = fadeIn(tween(240, easing = BreezeFlightEasing)) +
                                            scaleIn(initialScale = 0.96f, animationSpec = tween(280, easing = BreezeFlightEasing))
                                        val exit = slideOutHorizontally(
                                            animationSpec = tween(280, easing = BreezeFlightEasing),
                                            targetOffsetX = { w -> w / 8 },
                                        ) + fadeOut(tween(200, easing = FastOutSlowInEasing))
                                        enter togetherWith exit
                                    }
                                },
                                label = "comic_detail_push_pop",
                                modifier = Modifier.fillMaxSize(),
                            ) { isDetail ->
                                val innerAnimScope = this
                                if (!isDetail) {
                                    ComicDiscoverView(
                                        st = st,
                                        gridState = gridState,
                                        controller = controller,
                                        onImportLocal = { treeLauncher.launch(null) },
                                        sharedTransitionScope = transitions,
                                        animatedVisibilityScope = innerAnimScope,
                                        modifier = Modifier.fillMaxSize(),
                                    )
                                } else {
                                    ComicDetailView(
                                        st = st,
                                        detailList = detailList,
                                        controller = controller,
                                        onOpenDownloadSheet = { downloadSheetOpen = true },
                                        sharedTransitionScope = transitions,
                                        animatedVisibilityScope = innerAnimScope,
                                        modifier = Modifier.fillMaxSize(),
                                    )
                                }
                            }
                        }
                    }
                    1 -> ComicTasksView(st = st, controller = controller, modifier = Modifier.fillMaxSize())
                    else -> ComicLibraryView(st = st, controller = controller, modifier = Modifier.fillMaxSize())
                }
            }
        }

        // Breeze-style floating top toast notification (non-shifting overlay)
        AnimatedVisibility(
            visible = showNotice && st.errorText.isEmpty(),
            enter = slideInVertically(tween(240, easing = FastOutSlowInEasing)) { -it } + fadeIn(tween(180)),
            exit = slideOutVertically(tween(200, easing = FastOutSlowInEasing)) { -it } + fadeOut(tween(150)),
            modifier = Modifier
                .align(Alignment.TopCenter)
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 8.dp),
        ) {
            val isSuccess = st.noticeText.contains("已添加") || st.noticeText.contains("已加入") || st.noticeText.contains("已取消")
            val barColor = if (isSuccess) Color(0xFF30D158) else p.accent
            val isDownloadToast = st.noticeText.contains("下载任务")
            Surface(
                shape = RoundedCornerShape(16.dp),
                color = p.chromeSurface,
                border = BorderStroke(0.6.dp, p.chromeBorder),
                shadowElevation = if (p.isDark) 6.dp else 10.dp,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 10.dp, end = 6.dp, top = 8.dp, bottom = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .size(width = 3.dp, height = 22.dp)
                            .clip(CircleShape)
                            .background(barColor),
                    )
                    Icon(
                        if (isSuccess) Icons.Rounded.CheckCircle else Icons.Rounded.Info,
                        contentDescription = null,
                        tint = barColor,
                        modifier = Modifier.size(18.dp),
                    )
                    Text(
                        text = st.noticeText,
                        style = MaterialTheme.typography.bodySmall,
                        fontWeight = FontWeight.Medium,
                        color = p.textPrimary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    if (isDownloadToast && st.pageTab != 1) {
                        TextButton(
                            onClick = {
                                controller.clearNotice()
                                controller.setPageTab(1)
                            },
                            contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp),
                        ) {
                            Text("查看任务", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold, color = p.accent)
                        }
                    }
                    IconButton(onClick = { controller.clearNotice() }, modifier = Modifier.size(28.dp)) {
                        Icon(Icons.Rounded.Close, contentDescription = "关闭提示", tint = p.textMuted, modifier = Modifier.size(15.dp))
                    }
                }
            }
        }
    }

    if (downloadSheetOpen && st.selectedKeys.isNotEmpty()) {
        ComicDownloadSheet(
            st = st,
            selectedCount = st.selectedKeys.size,
            controller = controller,
            onDismiss = { downloadSheetOpen = false },
            onConfirmStart = {
                downloadSheetOpen = false
                controller.startSelected(stayOnDetail = true)
            },
        )
    }
}

@OptIn(ExperimentalSharedTransitionApi::class)
@Composable
private fun ComicTransitionHost(
    enabled: Boolean,
    content: @Composable (androidx.compose.animation.SharedTransitionScope?) -> Unit,
) {
    // Row feeds have no shared cover; avoid lookahead measurement on every scroll.
    if (enabled) SharedTransitionLayout(modifier = Modifier.fillMaxSize()) { content(this) }
    else content(null)
}
