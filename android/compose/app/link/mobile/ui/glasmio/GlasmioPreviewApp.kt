package app.link.mobile

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.content.ContextCompat
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.material3.TextButton
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.animation.SizeTransform
import androidx.compose.foundation.LocalOverscrollFactory
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.isSystemInDarkTheme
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
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBackIos
import androidx.compose.material.icons.automirrored.rounded.ArrowForwardIos
import androidx.compose.material.icons.automirrored.rounded.MenuBook
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Cloud
import androidx.compose.material.icons.rounded.AccountCircle
import androidx.compose.material.icons.rounded.DeleteOutline
import androidx.compose.material.icons.rounded.DeleteSweep
import androidx.compose.material3.Surface
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.FolderCopy
import androidx.compose.material.icons.rounded.FolderOpen
import androidx.compose.material.icons.rounded.Info
import androidx.compose.material.icons.rounded.Link
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Schedule
import androidx.compose.material.icons.rounded.VideoFile
import androidx.compose.material.icons.rounded.VideoLibrary
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material.icons.rounded.Wifi
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.setValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import kotlinx.coroutines.launch
import androidx.core.net.toUri
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import app.link.mobile.ui.components.LumaImageViewerDialog
import app.link.mobile.ui.components.LumaMediaPlayerDialog
import app.link.mobile.ui.theme.LinkExpressiveTheme
import com.kyant.capsule.ContinuousRoundedRectangle
import io.github.neoruaa.glasmio.core.GlasmioShapes
import io.github.neoruaa.glasmio.core.GlasmioTheme
import io.github.neoruaa.glasmio.core.LocalGlassColors
import io.github.neoruaa.glasmio.core.defaultGlassColors
import io.github.neoruaa.glasmio.glass.render.backdrops.layerBackdrop
import io.github.neoruaa.glasmio.glass.render.backdrops.rememberLayerBackdrop
import io.github.neoruaa.glasmio.icons.SfSymbol
import io.github.neoruaa.glasmio.icons.GlasmioIconResolver
import io.github.neoruaa.glasmio.icons.LocalGlasmioIconResolver
import io.github.neoruaa.glasmio.icons.MaterialGlasmioIconResolver
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.foundation.BorderStroke
import androidx.core.content.edit
import io.github.neoruaa.glasmio.preference.GlasmioPreferenceEntry
import io.github.neoruaa.glasmio.scaffold.GlasmioNavigationBarWithTrailingItem
import io.github.neoruaa.glasmio.ui.GlasmioGroupedList
import io.github.neoruaa.glasmio.ui.GlasmioGroupedTableFooter
import io.github.neoruaa.glasmio.ui.GlasmioListRow
import io.github.neoruaa.glasmio.ui.GlasmioSectionTitle
import io.github.neoruaa.glasmio.ui.GlasmioTabItem
import kotlinx.coroutines.delay
import top.yukonga.miuix.kmp.utils.MiuixOverscrollFactory

private enum class SubPage { Files, Comics, SmartLibrary, LanSync }

private object LumaIcons : GlasmioIconResolver {
    override fun resolve(systemName: String): androidx.compose.ui.graphics.vector.ImageVector {
        val base = systemName.removeSuffix(".fill")
        return when {
            base == "house" -> Icons.Rounded.Home
            base in setOf("arrow.down", "arrow.down.circle", "arrow.down.to.line", "square.and.arrow.down", "tray.and.arrow.down") -> Icons.Rounded.Download
            base == "magnifyingglass" -> Icons.Rounded.Search
            base == "square.stack" -> Icons.Rounded.VideoLibrary
            base == "square.3.layers.3d" -> Icons.AutoMirrored.Rounded.MenuBook
            base == "cloud" -> Icons.Rounded.FolderCopy
            base.contains("radio") || base.contains("wifi") -> Icons.Rounded.Wifi
            base == "gear" || base == "gearshape" -> Icons.Rounded.Settings
            else -> MaterialGlasmioIconResolver.resolve(systemName)
        }
    }
}

private fun PinnedModule.symbol(): SfSymbol = when (this) {
    PinnedModule.Library -> SfSymbol.SquareStack
    PinnedModule.Comics -> SfSymbol.Layers
    PinnedModule.Files -> SfSymbol.Cloud
    PinnedModule.LanSync -> SfSymbol.RadioWaves
}

private fun PinnedModule.subPage(): SubPage = when (this) {
    PinnedModule.Library -> SubPage.SmartLibrary
    PinnedModule.Comics -> SubPage.Comics
    PinnedModule.Files -> SubPage.Files
    PinnedModule.LanSync -> SubPage.LanSync
}

private fun SubPage.pinnedModule(): PinnedModule = when (this) {
    SubPage.SmartLibrary -> PinnedModule.Library
    SubPage.Comics -> PinnedModule.Comics
    SubPage.Files -> PinnedModule.Files
    SubPage.LanSync -> PinnedModule.LanSync
}

private val PreviewShapes = GlasmioShapes(
    extraSmall = ContinuousRoundedRectangle(2.dp),
    small = ContinuousRoundedRectangle(4.dp),
    medium = ContinuousRoundedRectangle(8.dp),
    large = ContinuousRoundedRectangle(16.dp),
    extraLarge = ContinuousRoundedRectangle(32.dp),
)

/**
 * Luma Downloader frontend shell built on MeiloX's foundation:
 * Glasmio 0.1.7 (Apache 2.0) + Capsule 2.1.4 + MiuixOverscrollFactory + 64dp spring nav bar.
 * Phase 1–3: real input/parse/enqueue, queue & Mini Download Bar, Settings tools navigation,
 * AboutSheet, and Liquid Glass fallback toggle.
 */
@Composable
internal fun GlasmioPreviewApp(viewModel: LinkViewModel) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val navPrefs = remember(context) { context.getSharedPreferences("luma_glasmio_prefs", Context.MODE_PRIVATE) }
    val systemDark = isSystemInDarkTheme()
    var isDark by remember { mutableStateOf(if (navPrefs.contains("isDark")) navPrefs.getBoolean("isDark", systemDark) else systemDark) }
    var liquidGlassEnabled by remember { mutableStateOf(navPrefs.getBoolean("liquidGlass", true)) }
    var previewDock by remember { mutableStateOf(navPrefs.getBoolean("previewDock", true)) }
    var pinnedModules by remember { mutableStateOf(parsePinnedModules(navPrefs.getString("pinnedModules", null))) }
    var navPickerOpen by remember { mutableStateOf(false) }
    val homeListState = rememberLazyListState()
    val queueListState = rememberLazyListState()
    val settingsListState = rememberLazyListState()
    val scrollScope = rememberCoroutineScope()
    val comicSession: ComicSession = viewModel()
    val comicUiState by comicSession.controller.state.collectAsStateWithLifecycle()
    val smartLibVm: SmartLibraryViewModel = viewModel()
    val generalCtrl: GeneralDownloadController = viewModel()
    val lanSyncVm: LanSyncViewModel = viewModel()

    fun updatePreviewDock(on: Boolean) {
        previewDock = on
        navPrefs.edit { putBoolean("previewDock", on) }
    }
    fun updateDark(on: Boolean) {
        isDark = on
        navPrefs.edit { putBoolean("isDark", on) }
    }
    fun updateGlass(on: Boolean) {
        liquidGlassEnabled = on
        navPrefs.edit { putBoolean("liquidGlass", on) }
    }
    fun updatePinned(next: List<PinnedModule>) {
        val clean = next.distinct().take(PinnedModule.MAX_PINNED)
        pinnedModules = clean
        navPrefs.edit { putString("pinnedModules", serializePinnedModules(clean)) }
        if (!previewDock && clean.isNotEmpty()) updatePreviewDock(true)
    }

    var activeTab by rememberSaveable(
        stateSaver = androidx.compose.runtime.saveable.Saver(
            save = { it.name },
            restore = { saved -> PreviewTab.entries.firstOrNull { it.name == saved } ?: PreviewTab.Home },
        )
    ) {
        mutableStateOf(
            when (uiState.tab) {
                MainTab.TASKS -> PreviewTab.Queue
                MainTab.SMART_LIBRARY -> if (previewDock && PinnedModule.Library in pinnedModules) PreviewTab.Library else PreviewTab.Home
                MainTab.COMICS -> if (previewDock && PinnedModule.Comics in pinnedModules) PreviewTab.Comics else PreviewTab.Home
                MainTab.FILES -> if (previewDock && PinnedModule.Files in pinnedModules) PreviewTab.Files else PreviewTab.Home
                MainTab.LAN_SYNC -> if (previewDock && PinnedModule.LanSync in pinnedModules) PreviewTab.LanSync else PreviewTab.Home
                else -> PreviewTab.Home
            }
        )
    }
    var activeSubPage by rememberSaveable(
        stateSaver = androidx.compose.runtime.saveable.Saver<SubPage?, String>(
            save = { it?.name.orEmpty() },
            restore = { saved -> SubPage.entries.firstOrNull { it.name == saved } },
        )
    ) {
        mutableStateOf<SubPage?>(
            when (uiState.tab) {
                MainTab.FILES -> if (previewDock && PinnedModule.Files in pinnedModules) null else SubPage.Files
                MainTab.COMICS -> if (previewDock && PinnedModule.Comics in pinnedModules) null else SubPage.Comics
                MainTab.SMART_LIBRARY -> if (previewDock && PinnedModule.Library in pinnedModules) null else SubPage.SmartLibrary
                MainTab.LAN_SYNC -> if (previewDock && PinnedModule.LanSync in pinnedModules) null else SubPage.LanSync
                else -> null
            }
        )
    }
    var lastObservedMainTab by rememberSaveable { mutableStateOf(uiState.tab.name) }
    fun openModule(page: SubPage) {
        val mod = page.pinnedModule()
        if (previewDock && mod in pinnedModules) {
            activeSubPage = null
            activeTab = mod.previewTab()
        } else {
            activeSubPage = page
        }
    }
    LaunchedEffect(previewDock, pinnedModules) {
        val activeMod = activeTab.pinnedModuleOrNull()
        if (activeMod != null && (!previewDock || activeMod !in pinnedModules)) {
            activeTab = PreviewTab.Settings
        }
    }
    LaunchedEffect(uiState.tab) {
        // Avoid resetting restored Glasmio navigation back to Home on Activity recreation
        // when uiState.tab has not actually changed.
        if (uiState.tab.name == lastObservedMainTab) return@LaunchedEffect
        lastObservedMainTab = uiState.tab.name
        when (uiState.tab) {
            MainTab.CREATE -> { activeSubPage = null; activeTab = PreviewTab.Home }
            MainTab.TASKS -> { activeSubPage = null; activeTab = PreviewTab.Queue }
            MainTab.FILES -> openModule(SubPage.Files)
            MainTab.COMICS -> openModule(SubPage.Comics)
            MainTab.SMART_LIBRARY -> openModule(SubPage.SmartLibrary)
            MainTab.LAN_SYNC -> openModule(SubPage.LanSync)
        }
    }
    var showAbout by remember { mutableStateOf(false) }
    var toastMessage by remember { mutableStateOf<String?>(null) }

    val openDocsLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenMultipleDocuments(),
    ) { uris ->
        if (uris.isNotEmpty()) viewModel.inspectDocuments(uris)
    }
    val notifyLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { }

    BackHandler(enabled = activeSubPage != null) {
        activeSubPage = null
    }
    BackHandler(
        enabled = activeSubPage == null && activeTab != PreviewTab.Home &&
            !(activeTab == PreviewTab.Comics && comicUiState.pageTab == 0 && comicUiState.workTitle.isNotEmpty())
    ) {
        activeTab = PreviewTab.Home
    }

    var previewMedia by remember { mutableStateOf<UiEvent.OpenUri?>(null) }

    previewMedia?.let { media ->
        val openExternal: () -> Unit = {
            previewMedia = null
            try {
                context.startActivity(
                    Intent(Intent.ACTION_VIEW).setDataAndType(media.uri, media.mimeType)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                )
            } catch (_: RuntimeException) {
                toastMessage = "请到 Download/Link 查看文件。"
            }
        }
        val title = remember(media.uri) {
            runCatching {
                context.contentResolver.query(
                    media.uri,
                    arrayOf(android.provider.MediaStore.MediaColumns.DISPLAY_NAME),
                    null,
                    null,
                    null,
                )?.use { cursor ->
                    if (cursor.moveToFirst()) cursor.getString(0)?.takeIf { it.isNotBlank() } else null
                }
            }.getOrNull() ?: media.uri.lastPathSegment?.substringAfterLast('/') ?: "媒体预览"
        }
        if (media.mimeType?.lowercase()?.startsWith("image/") == true) {
            LumaImageViewerDialog(
                uri = media.uri,
                title = title,
                onDismiss = { previewMedia = null },
                onOpenExternal = openExternal,
            )
        } else {
            LumaMediaPlayerDialog(
                uri = media.uri,
                title = title,
                onDismiss = { previewMedia = null },
                onOpenExternal = openExternal,
            )
        }
    }

    val inAppPreview by app.link.mobile.LumaPreferences.inAppPreview(context).collectAsStateWithLifecycle(initialValue = true)

    LaunchedEffect(viewModel, inAppPreview) {
        viewModel.events.collect { event ->
            if (event is UiEvent.OpenUri) {
                val mime = event.mimeType?.lowercase().orEmpty()
                if (inAppPreview && (mime.startsWith("video/") || mime.startsWith("audio/") || mime.startsWith("image/"))) {
                    previewMedia = event
                } else {
                    try {
                        context.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(event.uri, event.mimeType)
                            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
                    } catch (_: RuntimeException) {
                        toastMessage = "请到 Download/Link 查看文件。"
                    }
                }
            } else if (event is UiEvent.OpenExternalUrl) {
                try {
                    context.startActivity(Intent(Intent.ACTION_VIEW, event.url.toUri()))
                } catch (_: android.content.ActivityNotFoundException) {
                    toastMessage = "请安装浏览器或对应网盘应用。"
                }
            } else if (event is UiEvent.PickDocument) {
                try {
                    openDocsLauncher.launch(arrayOf("*/*"))
                } catch (_: RuntimeException) {
                    toastMessage = "未找到系统文件选择器。"
                }
            } else if (event is UiEvent.RequestNotifyPermission) {
                if (Build.VERSION.SDK_INT >= 33 &&
                    ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                ) {
                    try { notifyLauncher.launch(Manifest.permission.POST_NOTIFICATIONS) } catch (_: RuntimeException) { }
                }
            } else if (event is UiEvent.NavigateTo) {
                lastObservedMainTab = event.tab.name
                when (event.tab) {
                    MainTab.CREATE -> {
                        activeSubPage = null
                        activeTab = PreviewTab.Home
                        homeListState.requestScrollToItem(0)
                    }
                    MainTab.TASKS -> { activeSubPage = null; activeTab = PreviewTab.Queue }
                    MainTab.FILES -> openModule(SubPage.Files)
                    MainTab.COMICS -> openModule(SubPage.Comics)
                    MainTab.SMART_LIBRARY -> openModule(SubPage.SmartLibrary)
                    MainTab.LAN_SYNC -> openModule(SubPage.LanSync)
                }
            } else if (event is UiEvent.Toast) {
                toastMessage = event.message
            }
        }
    }
    LaunchedEffect(toastMessage) {
        if (toastMessage != null) {
            delay(2400)
            toastMessage = null
        }
    }

    val colorScheme = remember(isDark) {
        if (isDark) {
            darkColorScheme(
                primary = Color(0xFF0A84FF),
                onPrimary = Color.White,
                background = Color.Black,
                onBackground = Color.White,
                surface = Color.Black,
                onSurface = Color.White,
                surfaceVariant = Color(0xFF1C1C1E),
                onSurfaceVariant = Color(0xB2EBEBF5),
                outlineVariant = Color(0x2BFFFFFF),
                error = Color(0xFFFF4245),
            )
        } else {
            val grouped = defaultGlassColors(isDark = false).groupedBackground
            lightColorScheme(
                primary = Color(0xFF007AFF),
                onPrimary = Color.White,
                background = grouped,
                onBackground = Color.Black,
                surface = Color.White,
                onSurface = Color.Black,
                surfaceVariant = grouped,
                onSurfaceVariant = Color(0x993C3C43),
                outlineVariant = Color(0xFFE6E6E6),
                error = Color(0xFFFF383C),
            )
        }
    }

    GlasmioTheme(
        isDark = isDark,
        colorScheme = colorScheme,
        shapes = PreviewShapes,
    ) {
        CompositionLocalProvider(LocalOverscrollFactory provides MiuixOverscrollFactory, LocalGlasmioIconResolver provides LumaIcons) {
            AnimatedContent(
                targetState = activeSubPage,
                transitionSpec = {
                    val push = initialState == null && targetState != null
                    val pop = initialState != null && targetState == null
                    val enterSpec = tween<androidx.compose.ui.unit.IntOffset>(280, easing = FastOutSlowInEasing)
                    val fadeSpec = tween<Float>(240, easing = FastOutSlowInEasing)
                    when {
                        push -> (slideInHorizontally(enterSpec) { it } togetherWith
                            (slideOutHorizontally(enterSpec) { -(it * 0.22f).toInt() } + fadeOut(fadeSpec, targetAlpha = 0.85f)))
                            .apply { targetContentZIndex = 1f }
                        pop -> ((slideInHorizontally(enterSpec) { -(it * 0.22f).toInt() } + fadeIn(fadeSpec, initialAlpha = 0.85f)) togetherWith
                            slideOutHorizontally(enterSpec) { it })
                            .apply { targetContentZIndex = -1f }
                        else -> fadeIn(tween(180)) togetherWith fadeOut(tween(140))
                    }.using(SizeTransform(clip = false))
                },
                label = "glasmio_subpage",
            ) { subPage ->
                if (subPage != null) {
                    GlasmioSubPageHost(
                        page = subPage,
                        isDark = isDark,
                        backLabel = if (previewDock) "我的" else "设置",
                        onBack = { activeSubPage = null },
                        onAddLocalDownload = { url ->
                            viewModel.onInputChange(url)
                            viewModel.identify(url)
                            activeSubPage = null
                            activeTab = PreviewTab.Home
                        },
                    )
                } else {
                val colors = LocalGlassColors.current
                val backdrop = key(isDark, liquidGlassEnabled) { rememberLayerBackdrop() }
                val density = LocalDensity.current
                val thresholdPx = remember(density) { with(density) { 64.dp.toPx() } }

                var compactTarget by remember { mutableStateOf(false) }
                val compactProgress = animateFloatAsState(
                    targetValue = if (compactTarget) 1f else 0f,
                    animationSpec = spring(
                        dampingRatio = 0.8f,
                        stiffness = Spring.StiffnessMediumLow,
                    ),
                    label = "nav_compact_spring",
                )

                val scrollConnection = remember(thresholdPx) {
                    var accumulated = 0f
                    object : NestedScrollConnection {
                        override fun onPostScroll(
                            consumed: Offset,
                            available: Offset,
                            source: NestedScrollSource,
                        ): Offset {
                            if (source == NestedScrollSource.UserInput && consumed.y != 0f) {
                                if ((accumulated > 0f && consumed.y < 0f) ||
                                    (accumulated < 0f && consumed.y > 0f)
                                ) {
                                    accumulated = 0f
                                }
                                accumulated += consumed.y
                                if (accumulated >= thresholdPx && compactTarget) {
                                    compactTarget = false
                                    accumulated = 0f
                                }
                            }
                            return Offset.Zero
                        }
                    }
                }

                val updateBadge by AndroidUpdateManager.showBadge.collectAsStateWithLifecycle()
                val dock = remember(previewDock, pinnedModules, updateBadge) {
                    val entries = if (previewDock) customWorkbenchDock(pinnedModules) else workbenchDock(false)
                    entries.map { entry ->
                        val symbol = when (entry.action) {
                            DockAction.Home -> SfSymbol.House
                            DockAction.Queue -> SfSymbol.Download
                            DockAction.Library -> PinnedModule.Library.symbol()
                            DockAction.Comics -> PinnedModule.Comics.symbol()
                            DockAction.Files -> PinnedModule.Files.symbol()
                            DockAction.LanSync -> PinnedModule.LanSync.symbol()
                            DockAction.Settings -> SfSymbol.Gearshape
                            DockAction.Paste -> SfSymbol.Search
                        }
                        val badge = if (updateBadge && entry.action == DockAction.Settings) {
                            io.github.neoruaa.glasmio.ui.GlasmioBarButtonItemBadge.indicatorBadge(
                                contentDescription = "有应用更新", backgroundColor = Color(0xFFDE3749),
                            )
                        } else null
                        GlasmioTabItem(entry.action, entry.label, symbol, badge = badge)
                    }
                }

                val featuredTask = uiState.featuredTask
                val handoff = remember { HomeHandoff() }
                val editingHome = activeTab == PreviewTab.Home && WindowInsets.isImeVisible
                val inPinnedComicDetail = activeTab == PreviewTab.Comics &&
                    comicUiState.pageTab == 0 && comicUiState.workTitle.isNotEmpty()
                val hideDock = editingHome || inPinnedComicDetail

                val pageModifier = if (liquidGlassEnabled) {
                    Modifier.fillMaxSize().layerBackdrop(backdrop).background(colorScheme.background)
                } else {
                    Modifier.fillMaxSize()
                }

                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .background(colorScheme.background)
                        .nestedScroll(scrollConnection),
                ) {
                    Box(modifier = pageModifier) {
                        // Top-level bottom-nav switch: clean pure crossfade (zero jarring slide).
                        AnimatedContent(
                            targetState = activeTab,
                            transitionSpec = {
                                (fadeIn(tween(160, easing = FastOutSlowInEasing)) togetherWith
                                    fadeOut(tween(110, easing = FastOutSlowInEasing)))
                                    .using(SizeTransform(clip = false))
                            },
                            label = "glasmio_tab",
                        ) { tab ->
                            when (tab) {
                                PreviewTab.Home -> GlasmioHomePage(
                                    handoff = handoff,
                                    listState = homeListState,
                                    uiState = uiState,
                                    isDark = isDark,
                                    glass = liquidGlassEnabled,
                                    editing = editingHome,
                                    onSettings = { compactTarget = false; activeTab = PreviewTab.Settings },
                                    onAccounts = { context.startActivity(Intent(context, AccountsActivity::class.java)) },
                                    onImport = { openDocsLauncher.launch(arrayOf("*/*")) },
                                    viewModel = viewModel,
                                )
                                PreviewTab.Queue -> GlasmioQueuePage(
                                    onFiles = { openModule(SubPage.Files) },
                                    onReconnectPan = viewModel::openPanSheet,
                                    listState = queueListState,
                                    uiState = uiState,
                                    isDark = isDark,
                                    onSelectFilter = {
                                        if (it != uiState.taskFilter) viewModel.setTaskFilter(it)
                                        queueListState.requestScrollToItem(0)
                                    },
                                    onPauseAll = { viewModel.pauseAllTasks() },
                                    onResumeAll = { viewModel.resumeAllTasks() },
                                    onRetryAttachments = viewModel::retryFailedAttachments,
                                    onRemoveIdle = { viewModel.requestRemoveIdle() },
                                    onPauseTask = { viewModel.pauseTask(it) },
                                    onResumeTask = { id ->
                                        val target = uiState.taskCards.firstOrNull { it.id == id }
                                        if (target?.canRestoreSealed == true) viewModel.restoreSealedTask(target.id, target.name)
                                        else viewModel.resumeTask(id)
                                    },
                                    onOpenTask = { viewModel.openCompletedTask(it) },
                                    onOpenLegacy = viewModel::openLegacyTask,
                                    onForgetLegacy = { viewModel.requestForget(it, true) },
                                    onLoadMore = { viewModel.loadMoreTasks() },
                                    onDiscardTask = { card -> viewModel.requestDiscard(card.id, card.name) },
                                    onForgetTask = { card -> viewModel.requestForget(card.id, false) },
                                    onResetCheckTask = { card -> viewModel.requestResetCheck(card.id, card.name) },
                                )
                                PreviewTab.Library -> TopLevelModuleShell(
                                    title = "资源库",
                                    isDark = isDark,
                                    showHeader = true,
                                    bottomInset = if (hideDock) 0.dp else 86.dp,
                                ) {
                                    SmartLibraryScreen(controller = smartLibVm)
                                }
                                PreviewTab.Comics -> TopLevelModuleShell(
                                    title = "漫画",
                                    isDark = isDark,
                                    showHeader = !inPinnedComicDetail,
                                    bottomInset = if (inPinnedComicDetail) 0.dp else 86.dp,
                                ) {
                                    ComicScreen(controller = comicSession.controller)
                                }
                                PreviewTab.Files -> TopLevelModuleShell(
                                    title = "通用文件下载",
                                    isDark = isDark,
                                    showHeader = true,
                                    bottomInset = if (hideDock) 0.dp else 86.dp,
                                ) {
                                    GeneralDownloadScreen(controller = generalCtrl)
                                }
                                PreviewTab.LanSync -> TopLevelModuleShell(
                                    title = "局域网同步",
                                    isDark = isDark,
                                    showHeader = true,
                                    bottomInset = if (hideDock) 0.dp else 86.dp,
                                ) {
                                    LanSyncScreen(
                                        vm = lanSyncVm,
                                        onBack = { activeTab = PreviewTab.Home },
                                        onAddLocalDownload = { url ->
                                            viewModel.onInputChange(url)
                                            viewModel.identify(url)
                                            activeTab = PreviewTab.Home
                                        },
                                    )
                                }
                                PreviewTab.Settings -> GlasmioSettingsPage(
                                    previewDock = previewDock,
                                    onPreviewDockChange = ::updatePreviewDock,
                                    pinnedModules = pinnedModules,
                                    onOpenNavPicker = { navPickerOpen = true },
                                    listState = settingsListState,
                                    isDark = isDark,
                                    onDarkChange = ::updateDark,
                                    liquidGlassEnabled = liquidGlassEnabled,
                                    onLiquidGlassChange = ::updateGlass,
                                    totalTasks = uiState.totalCount,
                                    finishedTasks = uiState.finishedCount,
                                    onOpenSubPage = ::openModule,
                                    onOpenPan = { viewModel.openPanSheet() },
                                    onOpenAbout = { showAbout = true },
                                )
                            }
                        }
                        // Fade scrolling text inside the sampled layer, before glass refraction.
                        if (!hideDock) {
                            val surface = colorScheme.background
                            Box(
                                Modifier.align(Alignment.BottomCenter).fillMaxWidth()
                                    .background(Brush.verticalGradient(
                                        0f to surface.copy(alpha = 0f),
                                        0.22f to surface,
                                        1f to surface,
                                    ))
                                    .navigationBarsPadding()
                                    .height((100 - 24 * compactProgress.value.coerceIn(0f, 1f)).dp)
                            )
                        }
                    }

                    // Floating feedback toast pill.
                    AnimatedVisibility(
                        visible = toastMessage != null,
                        enter = slideInVertically(tween(220, easing = FastOutSlowInEasing)) { -it } + fadeIn(tween(180)),
                        exit = slideOutVertically(tween(180, easing = FastOutSlowInEasing)) { -it } + fadeOut(tween(140)),
                        modifier = Modifier
                            .align(Alignment.TopCenter)
                            .statusBarsPadding()
                            .padding(top = 12.dp, start = 24.dp, end = 24.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .clip(ContinuousRoundedRectangle(22.dp))
                                .background(if (isDark) Color(0xEE2C2C2E) else Color(0xEE1C1C1E))
                                .padding(horizontal = 16.dp, vertical = 10.dp),
                        ) {
                            Text(
                                text = toastMessage.orEmpty(),
                                color = Color.White,
                                fontSize = 14.sp,
                                fontWeight = FontWeight.Medium,
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }

                    // Floating Mini Download Bar + Liquid Glass Navigation Bar.
                    if (!hideDock) Column(
                        modifier = Modifier
                            .align(Alignment.BottomCenter)
                            .fillMaxWidth()
                            .navigationBarsPadding()
                            .imePadding()
                            .padding(horizontal = 16.dp, vertical = 10.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        androidx.compose.animation.AnimatedVisibility(visible = featuredTask != null && activeTab != PreviewTab.Comics) {
                            MiniDownloadBar(
                                task = featuredTask,
                                runningCount = uiState.runningCount,
                                queuedCount = uiState.queuedCount,
                                isDark = isDark,
                                compactProgress = compactProgress,
                                secondaryColor = colors.secondaryContent,
                                onOpenQueue = {
                                    compactTarget = false
                                    viewModel.setTaskFilter(0)
                                    activeTab = PreviewTab.Queue
                                },
                                onToggleTask = { card ->
                                    if (card.canPause) viewModel.pauseTask(card.id)
                                    else if (card.canResume) viewModel.resumeTask(card.id)
                                    else if (card.canRestoreSealed) viewModel.restoreSealedTask(card.id, card.name)
                                    else if (card.canOpen) viewModel.openCompletedTask(card.id)
                                },
                            )
                        }

                        key(isDark, liquidGlassEnabled, previewDock, pinnedModules) {
                            val repeatTab: (DockAction) -> Unit = {
                                compactTarget = false
                                val list = when (activeTab) {
                                    PreviewTab.Home -> homeListState
                                    PreviewTab.Queue -> queueListState
                                    PreviewTab.Settings -> settingsListState
                                    else -> null
                                }
                                if (list != null) scrollScope.launch { list.scrollToItem(0) }
                            }
                            if (previewDock) AnimatedGlassDock(
                                dock, activeTab.dockAction(), compactProgress, backdrop,
                                onSelect = { compactTarget = false; activeTab = it.destination(activeTab) },
                                onRepeat = repeatTab, onExpand = { compactTarget = false },
                                onBounds = { action, bounds -> if (action == DockAction.Queue) handoff.queue = bounds },
                            ) else GlasmioNavigationBarWithTrailingItem(
                                items = dock.dropLast(1),
                                trailingItem = dock.last(),
                                detachTrailingItem = !previewDock,
                                selectedKey = activeTab.dockAction(),
                                onSelected = { selected ->
                                    compactTarget = false
                                    if (selected == DockAction.Paste) {
                                        viewModel.pasteFromHome()
                                        activeTab = PreviewTab.Home
                                    } else {
                                        activeTab = selected.destination(activeTab)
                                    }
                                },
                                onReselect = repeatTab,
                                onExpand = { compactTarget = false },
                                compactProgress = compactProgress,
                                backdrop = backdrop,
                                onItemBoundsChanged = { action, bounds ->
                                    if (action == DockAction.Queue) handoff.queue = bounds
                                },
                                modifier = Modifier.fillMaxWidth(),
                            )
                        }
                    }
                    HomeQueueFlight(handoff, uiState.homeSubmitted, activeTab, !hideDock, isDark)
                }
            }

            if (navPickerOpen) {
                LinkExpressiveTheme(darkTheme = isDark) {
                    CustomNavPickerSheet(
                        pinned = pinnedModules,
                        onToggle = { mod ->
                            val next = if (mod in pinnedModules) {
                                pinnedModules - mod
                            } else if (pinnedModules.size < PinnedModule.MAX_PINNED) {
                                pinnedModules + mod
                            } else {
                                toastMessage = "最多可固定 ${PinnedModule.MAX_PINNED} 个自定义入口"
                                pinnedModules
                            }
                            updatePinned(next)
                        },
                        onReset = { updatePinned(PinnedModule.DEFAULT) },
                        onDismiss = { navPickerOpen = false },
                    )
                }
            }

            if (showAbout) {
                LinkExpressiveTheme(darkTheme = isDark) {
                    AboutSheet(onDismiss = { showAbout = false })
                }
            }

            LinkExpressiveTheme(darkTheme = isDark) {
                AndroidUpdateHost(
                    uiState, comicUiState, generalCtrl,
                    showAbout || navPickerOpen || activeSubPage != null || WindowInsets.isImeVisible ||
                        activeTab == PreviewTab.Comics || activeTab == PreviewTab.Library,
                )
                PanBrowserSheet(
                    state = uiState.panSheet,
                    onDismiss = viewModel::dismissPanSheet,
                    onConnect = viewModel::connectPan,
                    onRetry = viewModel::panRetryCurrent,
                    onGoBack = viewModel::panGoBack,
                    onOpenFolder = viewModel::panOpenFolder,
                    onSelectFile = viewModel::panSelectFile,
                    onNextPage = viewModel::panNextPage,
                    onBackToList = viewModel::panBackToList,
                    onConfirmDownload = viewModel::panResolveAndEnqueue,
                    onPickSystemDocs = { openDocsLauncher.launch(arrayOf("*/*")) },
                )

                LinkDialogsAndSheets(
                    batchModal = uiState.batchModal,
                    docModal = uiState.docModal,
                    discardTarget = uiState.discardTarget,
                    resetCheckTarget = uiState.resetCheckTarget,
                    forgetTarget = uiState.forgetTarget,
                    removeIdleCount = uiState.pendingRemoval.size,
                    biliPickerModal = uiState.biliPickerModal,
                    onDismissBatchModal = viewModel::dismissBatchModal,
                    onConfirmBatchQueue = viewModel::confirmBatchQueue,
                    onDismissDocModal = viewModel::cancelDocuments,
                    onConfirmDocModal = viewModel::confirmDocuments,
                    onConfirmDiscard = viewModel::confirmDiscard,
                    onConfirmResetCheck = viewModel::confirmResetCheck,
                    onConfirmForget = viewModel::confirmForget,
                    onConfirmRemoveIdle = viewModel::confirmRemoveIdle,
                    onDismissBiliPicker = viewModel::dismissBiliPicker,
                    onSelectBiliPart = viewModel::selectBiliPart,
                    onSelectBiliQuality = viewModel::loadBiliStream,
                    biliMultiConfirm = uiState.biliMultiConfirm,
                    onConfirmBiliMultiDialog = viewModel::confirmBiliMultiDialog,
                    onBiliMultiRangeInput = viewModel::setBiliMultiRangeInput,
                    onBiliMultiApplyRange = viewModel::applyBiliMultiRange,
                    onBiliMultiTargetQuality = viewModel::setBiliMultiTargetQuality,
                    biliMultiCardState = { uiState.biliStates[it] },
                    onToggleBiliMultiPart = viewModel::toggleBiliMultiPart,
                    onBiliMultiToggleVisible = { rowKey, cids, checked -> viewModel.setBiliMultiVisible(rowKey, cids, checked) },
                    onBiliMultiQuery = viewModel::setBiliMultiQuery,
                    onConfirmBiliMulti = viewModel::confirmBiliMultiEnqueue,
                )
            }
            }
        }
    }
}

@Composable
private fun TopLevelModuleShell(
    title: String,
    isDark: Boolean,
    showHeader: Boolean,
    bottomInset: androidx.compose.ui.unit.Dp,
    content: @Composable () -> Unit,
) {
    LinkExpressiveTheme(darkTheme = isDark) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background)
                .statusBarsPadding()
                .navigationBarsPadding()
                .windowInsetsPadding(WindowInsets.displayCutout.only(WindowInsetsSides.Horizontal))
                .padding(bottom = bottomInset),
        ) {
            AnimatedVisibility(visible = showHeader) {
                Text(
                    text = title,
                    fontSize = 30.sp,
                    fontWeight = FontWeight.Bold,
                    color = MaterialTheme.colorScheme.onBackground,
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 10.dp),
                )
            }
            Box(modifier = Modifier.weight(1f).fillMaxWidth()) {
                content()
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun CustomNavPickerSheet(
    pinned: List<PinnedModule>,
    onToggle: (PinnedModule) -> Unit,
    onReset: () -> Unit,
    onDismiss: () -> Unit,
) {
    val preview = customWorkbenchDock(pinned).joinToString(" · ") { it.label }
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = MaterialTheme.colorScheme.background,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        "自定义导航入口",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.Bold,
                        color = MaterialTheme.colorScheme.onBackground,
                    )
                    Text(
                        "最多固定 ${PinnedModule.MAX_PINNED} 个常用模块到底栏（当前：$preview）",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                IconButton(onClick = onDismiss) {
                    Icon(Icons.Rounded.Close, contentDescription = "关闭")
                }
            }
            PinnedModule.entries.forEach { mod ->
                val selected = mod in pinned
                val icon = when (mod) {
                    PinnedModule.Library -> Icons.Rounded.VideoLibrary
                    PinnedModule.Comics -> Icons.AutoMirrored.Rounded.MenuBook
                    PinnedModule.Files -> Icons.Rounded.FolderCopy
                    PinnedModule.LanSync -> Icons.Rounded.Wifi
                }
                Surface(
                    onClick = { onToggle(mod) },
                    shape = ContinuousRoundedRectangle(16.dp),
                    color = if (selected) MaterialTheme.colorScheme.primary.copy(alpha = 0.12f)
                    else MaterialTheme.colorScheme.surface,
                    border = BorderStroke(
                        width = if (selected) 1.dp else 0.5.dp,
                        color = if (selected) MaterialTheme.colorScheme.primary.copy(alpha = 0.5f)
                        else MaterialTheme.colorScheme.outlineVariant,
                    ),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 13.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        Icon(icon, contentDescription = null, tint = MaterialTheme.colorScheme.primary)
                        Column(modifier = Modifier.weight(1f)) {
                            Text(mod.fullLabel, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                            Text("底栏显示为「${mod.shortLabel}」", fontSize = 12.sp,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        if (selected) {
                            Icon(Icons.Rounded.Check, contentDescription = "已固定", tint = MaterialTheme.colorScheme.primary)
                        }
                    }
                }
            }
            OutlinedButton(
                onClick = onReset,
                modifier = Modifier.fillMaxWidth(),
                shape = CircleShape,
            ) {
                Text("恢复默认（仅资源库）")
            }
        }
    }
}

@Composable
private fun GlasmioSubPageHost(
    page: SubPage,
    isDark: Boolean,
    backLabel: String = "设置",
    onBack: () -> Unit,
    onAddLocalDownload: (String) -> Unit,
) {
    val context = LocalContext.current
    val title = when (page) {
        SubPage.Files -> "通用文件下载"
        SubPage.Comics -> "漫画"
        SubPage.SmartLibrary -> "智能资源库"
        SubPage.LanSync -> "局域网同步"
    }
    val comicController = if (page == SubPage.Comics) {
        androidx.lifecycle.viewmodel.compose.viewModel<ComicSession>().controller
    } else null
    val comicUiState = comicController?.state?.collectAsStateWithLifecycle()?.value
    val hideOuterTopBar = page == SubPage.Comics && comicUiState != null &&
        comicUiState.pageTab == 0 && comicUiState.workTitle.isNotEmpty()
    LinkExpressiveTheme(darkTheme = isDark) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background)
                .statusBarsPadding()
                .navigationBarsPadding()
                .windowInsetsPadding(WindowInsets.displayCutout.only(WindowInsetsSides.Horizontal)),
        ) {
            AnimatedVisibility(visible = !hideOuterTopBar) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(52.dp)
                        .padding(horizontal = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Row(
                        modifier = Modifier
                            .clip(ContinuousRoundedRectangle(18.dp))
                            .clickable(onClick = onBack)
                            .padding(horizontal = 8.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Rounded.ArrowBackIos,
                            contentDescription = "返回",
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(18.dp),
                        )
                        Text(backLabel, color = MaterialTheme.colorScheme.primary, fontSize = 16.sp)
                    }
                    Text(
                        text = title,
                        fontSize = 17.sp,
                        fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onBackground,
                        modifier = Modifier.weight(1f),
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
            Box(modifier = Modifier.weight(1f).fillMaxWidth()) {
                when (page) {
                    SubPage.Files -> {
                        val controller: GeneralDownloadController = viewModel()
                        GeneralDownloadScreen(controller = controller)
                    }
                    SubPage.Comics -> {
                        ComicScreen(controller = comicController!!)
                    }
                    SubPage.SmartLibrary -> {
                        val smartLibVm: SmartLibraryViewModel = viewModel()
                        SmartLibraryScreen(controller = smartLibVm)
                    }
                    SubPage.LanSync -> {
                        val lanSyncVm: LanSyncViewModel = viewModel()
                        LanSyncScreen(
                            vm = lanSyncVm,
                            onBack = onBack,
                            onAddLocalDownload = onAddLocalDownload,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun MiniDownloadBar(
    task: TaskSnapshot.Card?,
    runningCount: Int,
    queuedCount: Int,
    isDark: Boolean,
    compactProgress: androidx.compose.runtime.State<Float>,
    secondaryColor: Color,
    onOpenQueue: () -> Unit,
    onToggleTask: (TaskSnapshot.Card) -> Unit,
) {
    val density = LocalDensity.current
    val primary = MaterialTheme.colorScheme.primary
    val title = task?.name ?: "暂无下载任务"
    val subtitle = when {
        task == null -> "在首页粘贴并识别链接"
        runningCount > 0 || queuedCount > 0 ->
            buildString {
                if (task.progressPercent >= 0) append("${task.progressPercent}% · ")
                append("传输中 $runningCount")
                if (queuedCount > 0) append(" / 排队 $queuedCount")
            }
        else -> task.statusText.ifBlank { task.sourceLabel }
    }

    Box(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 50.dp)
            .graphicsLayer {
                val p = compactProgress.value.coerceIn(0f, 1f)
                val scale = 1f - 0.05f * p
                scaleX = scale
                scaleY = scale
                translationY = with(density) { (6.dp * p).toPx() }
                alpha = 1f - 0.12f * p
            }
            .clip(ContinuousRoundedRectangle(25.dp))
            .background(if (isDark) Color(0xD82C2C2E) else Color(0xE6FFFFFF))
            .clickable(onClick = onOpenQueue)
            .padding(horizontal = 14.dp, vertical = 6.dp),
        contentAlignment = Alignment.CenterStart,
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(30.dp)
                    .clip(ContinuousRoundedRectangle(8.dp))
                    .background(
                        Brush.linearGradient(listOf(Color(0xFF007AFF), Color(0xFF5AC8FA))),
                    ),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = Icons.Rounded.VideoFile,
                    contentDescription = null,
                    tint = Color.White,
                    modifier = Modifier.size(17.dp),
                )
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = title,
                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold),
                    color = MaterialTheme.colorScheme.onSurface,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.bodySmall,
                    color = secondaryColor,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            if (task != null && (task.canPause || task.canResume || task.canRestoreSealed || task.canOpen)) {
                Box(
                    modifier = Modifier
                        .size(32.dp)
                        .clip(CircleShape)
                        .background(primary.copy(alpha = 0.14f))
                        .clickable { onToggleTask(task) },
                    contentAlignment = Alignment.Center,
                ) {
                    val icon = when {
                        task.canPause -> Icons.Rounded.Pause
                        task.canResume || task.canRestoreSealed -> Icons.Rounded.PlayArrow
                        else -> Icons.Rounded.FolderOpen
                    }
                    Icon(
                        imageVector = icon,
                        contentDescription = when {
                            task.canPause -> "暂停"
                            task.canResume || task.canRestoreSealed -> "继续"
                            else -> "打开"
                        },
                        tint = primary,
                        modifier = Modifier.size(18.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun GlasmioHomePage(
    handoff: HomeHandoff,
    listState: LazyListState,
    uiState: LinkUiState,
    isDark: Boolean,
    glass: Boolean,
    editing: Boolean,
    onSettings: () -> Unit,
    onAccounts: () -> Unit,
    onImport: () -> Unit,
    viewModel: LinkViewModel,
) {
    val planned = uiState.plannedItems.isNotEmpty() && !uiState.homeSubmitted
    LaunchedEffect(uiState.plannedItems, editing, planned) {
        if (editing || !planned || listState.firstVisibleItemIndex > uiState.plannedItems.size) {
            listState.scrollToItem(0)
        }
    }
    LazyColumn(
        state = listState,
        modifier = Modifier.fillMaxSize().background(if (isDark) Color.Black else Color(0xFFFAFBFD))
            .statusBarsPadding().imePadding(),
        contentPadding = PaddingValues(top = 8.dp, bottom = if (editing) 12.dp else 184.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item(key = "home_input") {
            HomeCommandDock(
                uiState, isDark, glass, editing, viewModel::onInputChange, viewModel::clearInput,
                viewModel::pasteFromHome, viewModel::identifyFromHome, onImport, onAccounts, onSettings,
            )
        }
        if (uiState.plannedItems.isEmpty() && uiState.summaryText.isNotBlank()) {
            item(key = "home_summary_notice") {
                Text(uiState.summaryText, modifier = Modifier.padding(horizontal = 22.dp),
                    fontSize = 13.sp, color = LocalGlassColors.current.secondaryContent)
            }
        }
        uiState.docError?.let { message ->
            item(key = "home_doc_error") {
                Text(message, modifier = Modifier.padding(horizontal = 22.dp),
                    fontSize = 13.sp, color = MaterialTheme.colorScheme.error)
            }
        }
        if (planned) {
            val batch = uiState.batchCount > 1
            val singlePoster = uiState.plannedItems.singleOrNull()?.kind in
                listOf(LinkPlanner.Kind.BILI, LinkPlanner.Kind.CN_MEDIA, LinkPlanner.Kind.BILI_LIST, LinkPlanner.Kind.BILI_OPUS)
            if (!singlePoster) item(key = "home_plan_summary") {
                Column(Modifier.padding(horizontal = 22.dp).animateItem()) {
                    Text(if (uiState.plannedItems.all { it.kind == LinkPlanner.Kind.ISSUE }) "检查链接" else "确认下载",
                        fontSize = 21.sp, fontWeight = FontWeight.Bold)
                    Text(uiState.summaryText, fontSize = 13.sp, color = LocalGlassColors.current.secondaryContent)
                    if (batch) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            TextButton(onClick = viewModel::toggleAllBatchPicks) {
                                Text(if (uiState.selectedBatchCount == uiState.batchCount) "取消全选" else "全选")
                            }
                            TextButton(onClick = viewModel::prepareBatchSummary, enabled = uiState.selectedBatchCount > 0) {
                                Text("核对下载（${uiState.selectedBatchCount} 项）")
                            }
                        }
                    }
                }
            }
            itemsIndexed(uiState.plannedItems, key = { index, it -> "plan_${index}_${it.cardId}_${it.kind}" }) { _, item ->
                Box(Modifier.fillMaxWidth().padding(horizontal = 16.dp)
                    .then(if (uiState.plannedItems.size == 1) Modifier.onGloballyPositioned {
                        handoff.source = it.boundsInWindow()
                        handoff.armed = !handoff.source.isEmpty
                    } else Modifier)
                    .resultEntrance(item).animateContentSize(androidx.compose.animation.core.tween(220))) {
                    LinkExpressiveTheme(darkTheme = isDark) {
                        ParsedResultCardFor(
                            item = item,
                            uiState = uiState,
                            multipleDirect = batch,
                            viewModel = viewModel,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun GlasmioQueuePage(
    onFiles: () -> Unit,
    onReconnectPan: () -> Unit,
    listState: LazyListState,
    uiState: LinkUiState,
    isDark: Boolean,
    onSelectFilter: (Int) -> Unit,
    onPauseAll: () -> Unit,
    onResumeAll: () -> Unit,
    onRetryAttachments: (Map<String, String>) -> Unit,
    onRemoveIdle: () -> Unit,
    onPauseTask: (String) -> Unit,
    onResumeTask: (String) -> Unit,
    onOpenTask: (String) -> Unit,
    onOpenLegacy: (Long) -> Unit,
    onForgetLegacy: (String) -> Unit,
    onLoadMore: () -> Unit,
    onDiscardTask: (TaskSnapshot.Card) -> Unit,
    onForgetTask: (TaskSnapshot.Card) -> Unit,
    onResetCheckTask: (TaskSnapshot.Card) -> Unit,
) {
    val colors = LocalGlassColors.current
    val ink = if (isDark) Color(0xFFF4F4F6) else Color(0xFF17181C)
    val muted = if (isDark) Color(0xFFA1A6B3) else Color(0xFF63666F)
    val cardBg = if (isDark) Color(0xFF1C1C1E) else Color.White
    val hairline = ink.copy(alpha = if (isDark) 0.12f else 0.08f)
    val hasActive = uiState.pauseCount > 0
    val hasPaused = uiState.resumeCount > 0
    val hasRemovable = uiState.removalCount > 0

    LazyColumn(
        state = listState,
        modifier = Modifier.fillMaxSize().statusBarsPadding(),
        contentPadding = PaddingValues(top = 12.dp, bottom = 164.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item(key = "queue_header") {
            Column(Modifier.padding(horizontal = 20.dp)) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text("下载队列", modifier = Modifier.weight(1f), fontSize = 32.sp,
                        fontWeight = FontWeight.Bold, letterSpacing = (-0.5).sp, color = ink,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                    TextButton(onClick = onFiles) { Text("普通文件", maxLines = 1, softWrap = false) }
                }
                Spacer(Modifier.height(4.dp))
                Text(
                    "传输中 ${uiState.runningCount} · 排队 ${uiState.queuedCount} · 已暂停 ${uiState.pausedCount} · 已完成 ${uiState.finishedCount}",
                    fontSize = 13.sp,
                    color = muted,
                )
            }
        }
        item(key = "queue_filters") {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState())
                    .padding(horizontal = 12.dp, vertical = 2.dp),
                horizontalArrangement = Arrangement.spacedBy(4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                taskFilters.forEachIndexed { filterVal, label ->
                    val selected = uiState.taskFilter == filterVal
                    Surface(
                        onClick = { onSelectFilter(filterVal) },
                        shape = CircleShape,
                        color = if (selected) ink else cardBg,
                        border = if (selected) null else androidx.compose.foundation.BorderStroke(0.75.dp, hairline),
                    ) {
                        Text(
                            text = label,
                            fontSize = 13.sp,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                            color = if (selected) cardBg else ink.copy(alpha = 0.85f),
                            maxLines = 1,
                            softWrap = false,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 12.dp),
                        )
                    }
                }
            }
        }
        if (hasActive || hasPaused || hasRemovable || uiState.failedAttachments.isNotEmpty()) {
            item(key = "queue_actions") {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState())
                        .padding(horizontal = 20.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (hasActive) {
                        Surface(
                            onClick = onPauseAll,
                            shape = CircleShape,
                            color = cardBg,
                            border = androidx.compose.foundation.BorderStroke(0.75.dp, hairline),
                        ) {
                            Row(
                                Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(5.dp),
                            ) {
                                Icon(Icons.Rounded.Pause, null, Modifier.size(15.dp), tint = ink)
                                Text("暂停 ${uiState.pauseCount} 项", fontSize = 12.sp, fontWeight = FontWeight.Medium, color = ink)
                            }
                        }
                    }
                    if (hasPaused) {
                        Surface(
                            onClick = onResumeAll,
                            shape = CircleShape,
                            color = cardBg,
                            border = androidx.compose.foundation.BorderStroke(0.75.dp, hairline),
                        ) {
                            Row(
                                Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(5.dp),
                            ) {
                                Icon(Icons.Rounded.PlayArrow, null, Modifier.size(15.dp), tint = ink)
                                Text("继续 ${uiState.resumeCount} 项", fontSize = 12.sp, fontWeight = FontWeight.Medium, color = ink)
                            }
                        }
                    }
                    if (uiState.failedAttachments.isNotEmpty()) {
                        Surface(
                            onClick = { if (!uiState.retryingFailures) onRetryAttachments(uiState.failedAttachments) },
                            shape = CircleShape,
                            color = cardBg,
                            border = androidx.compose.foundation.BorderStroke(0.75.dp, hairline),
                        ) {
                            Row(
                                Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(5.dp),
                            ) {
                                Icon(Icons.Rounded.PlayArrow, null, Modifier.size(15.dp), tint = ink)
                                Text(
                                    if (uiState.retryingFailures) "重新排队中…"
                                    else "重试失败附件 ${uiState.failedAttachments.size}",
                                    fontSize = 12.sp,
                                    fontWeight = FontWeight.Medium,
                                    color = ink,
                                )
                            }
                        }
                    }
                    if (hasRemovable) {
                        Surface(
                            onClick = onRemoveIdle,
                            shape = CircleShape,
                            color = cardBg,
                            border = androidx.compose.foundation.BorderStroke(0.75.dp, hairline),
                        ) {
                            Row(
                                Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(5.dp),
                            ) {
                                Icon(Icons.Rounded.DeleteSweep, null, Modifier.size(15.dp), tint = Color(0xFFEF4444))
                                Text("移除排队或暂停项 (${uiState.removalCount})", fontSize = 12.sp, fontWeight = FontWeight.Medium, color = ink.copy(alpha = 0.85f))
                            }
                        }
                    }
                }
            }
        }
        if (uiState.taskCards.isEmpty() && uiState.legacyCards.isEmpty() && !uiState.legacyError) {
            item(key = "queue_empty") {
                Surface(
                    shape = ContinuousRoundedRectangle(20.dp),
                    color = cardBg,
                    border = androidx.compose.foundation.BorderStroke(0.75.dp, hairline),
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 6.dp),
                ) {
                    Column(
                        modifier = Modifier.padding(horizontal = 20.dp, vertical = 28.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.Download,
                            contentDescription = null,
                            modifier = Modifier.size(28.dp),
                            tint = muted.copy(alpha = 0.55f),
                        )
                        Text(
                            text = when (uiState.taskFilter) {
                                1 -> "暂无未完成的任务"
                                3 -> "暂无需要处理的任务"
                                2 -> "暂无已完成的记录"
                                else -> "下载队列为空"
                            },
                            fontSize = 15.sp,
                            fontWeight = FontWeight.SemiBold,
                            color = ink,
                        )
                        Text(
                            text = if (uiState.taskFilter == 0) "在「首页」粘贴链接即可开始下载。" else "切换到「全部」查看其他任务。",
                            fontSize = 13.sp,
                            color = muted,
                        )
                    }
                }
            }
        } else {
            items(uiState.taskCards, key = { it.id }) { card ->
                QueueTaskCard(
                    card = card,
                    cardBg = cardBg,
                    ink = ink,
                    hairline = hairline,
                    secondaryColor = muted,
                    onPause = { onPauseTask(card.id) },
                    onResume = { onResumeTask(card.id) },
                    onOpen = { onOpenTask(card.id) },
                    onDiscard = { onDiscardTask(card) },
                    onForget = { onForgetTask(card) },
                    onResetCheck = { onResetCheckTask(card) },
                    onReconnectPan = onReconnectPan,
                )
            }
            items(uiState.legacyCards, key = { "legacy_${it.id}" }) { legacy ->
                val completed = legacy.state == android.app.DownloadManager.STATUS_SUCCESSFUL
                val key = legacy.prefKey
                Column(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp)
                        .clip(ContinuousRoundedRectangle(18.dp)).background(cardBg).padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Text("系统下载 · 旧版", fontSize = 13.sp, color = colors.secondaryContent)
                    Text(legacy.title, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                    Text(legacy.detail, fontSize = 13.sp, color = colors.secondaryContent)
                    if (completed || legacy.state == android.app.DownloadManager.STATUS_FAILED) {
                        Row {
                            if (completed) {
                                TextButton(onClick = { onOpenLegacy(legacy.id) }) { Text("打开文件") }
                            }
                            if (key != null) {
                                TextButton(onClick = { onForgetLegacy(key) }) { Text("移除记录") }
                            }
                        }
                    }
                }
            }
            if (uiState.legacyError) {
                item(key = "legacy_error") {
                    Text("暂时无法读取系统下载任务。", modifier = Modifier.padding(horizontal = 20.dp),
                        fontSize = 13.sp, color = colors.secondaryContent)
                }
            }
            if (uiState.hasMore) {
                item(key = "queue_load_more") {
                    GlasmioGroupedList(modifier = Modifier.padding(horizontal = 16.dp)) {
                        GlasmioListRow(
                            title = "加载更多（已显示 ${uiState.shownCount} / ${uiState.matchedCount}）",
                            onClick = onLoadMore,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun QueueTaskCard(
    card: TaskSnapshot.Card,
    cardBg: Color,
    ink: Color,
    hairline: Color,
    secondaryColor: Color,
    onPause: () -> Unit,
    onResume: () -> Unit,
    onOpen: () -> Unit,
    onDiscard: () -> Unit,
    onForget: () -> Unit,
    onResetCheck: () -> Unit,
    onReconnectPan: () -> Unit,
) {
    var details by rememberSaveable(card.id) { mutableStateOf(false) }
    val (icon, tint) = phaseIconAndTint(card.phase)
    val lowName = card.name.lowercase()
    val isPlayable = lowName.endsWith(".mp4") || lowName.endsWith(".mkv") || lowName.endsWith(".webm") ||
        lowName.endsWith(".mov") || lowName.endsWith(".m4a") || lowName.endsWith(".mp3")
    Surface(
        shape = ContinuousRoundedRectangle(18.dp),
        color = cardBg,
        border = androidx.compose.foundation.BorderStroke(0.75.dp, hairline),
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 20.dp)
            .clip(ContinuousRoundedRectangle(18.dp))
            .clickable(enabled = card.canOpen) { onOpen() },
    ) {
        Column(
            modifier = Modifier.padding(horizontal = 15.dp, vertical = 13.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(11.dp),
            ) {
                Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(20.dp))
                Column(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(2.dp),
                ) {
                    Text(
                        text = card.name,
                        fontSize = 15.sp,
                        fontWeight = FontWeight.SemiBold,
                        color = ink,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        text = if (card.phase == TaskSnapshot.Phase.INTERRUPTED) card.sourceLabel else "${card.sourceLabel} · ${card.statusText}",
                        fontSize = 12.sp,
                        color = secondaryColor,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                if (card.canPause || card.canOpen || (card.phase != TaskSnapshot.Phase.INTERRUPTED && (card.canResume || card.canRestoreSealed))) {
                    Box(
                        modifier = Modifier
                            .size(48.dp)
                            .clip(CircleShape)
                            .background(ink.copy(alpha = 0.08f))
                            .clickable {
                                when {
                                    card.canPause -> onPause()
                                    card.canResume || card.canRestoreSealed -> onResume()
                                    card.canOpen -> onOpen()
                                }
                            },
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = when {
                                card.canPause -> Icons.Rounded.Pause
                                card.canResume || card.canRestoreSealed -> Icons.Rounded.PlayArrow
                                isPlayable -> Icons.Rounded.PlayArrow
                                else -> Icons.Rounded.FolderOpen
                            },
                            contentDescription = when {
                                card.canPause -> "暂停"
                                card.canResume || card.canRestoreSealed -> "继续"
                                isPlayable -> "播放"
                                else -> "打开"
                            },
                            tint = ink,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                }
                if (card.canDiscard || card.canForget) {
                    Box(
                        modifier = Modifier
                            .size(48.dp)
                            .clip(CircleShape)
                            .clickable { if (card.canDiscard) onDiscard() else onForget() },
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.DeleteOutline,
                            contentDescription = if (card.canDiscard) "移除任务" else "移除记录",
                            tint = if (card.canDiscard) Color(0xFFEF4444) else secondaryColor.copy(alpha = 0.72f),
                            modifier = Modifier.size(18.dp),
                        )
                    }
                }
            }
            TextButton(onClick = { details = !details }) {
                Text(if (details) "收起详情" else "任务详情")
            }
            if (details) {
                Text(card.name, color = ink, fontSize = 14.sp)
                if (card.phase != TaskSnapshot.Phase.INTERRUPTED) {
                    Text(card.statusText, color = secondaryColor, fontSize = 13.sp)
                }
                if (card.phase != TaskSnapshot.Phase.DONE) {
                    val progress = if (card.progressPercent in 0..100) "${card.progressPercent}%" else "进度待定"
                    val policy = if (card.wifiOnly) "仅 Wi-Fi" else "允许移动网络"
                    Text("${card.sourceLabel} · $policy · $progress", color = secondaryColor, fontSize = 13.sp)
                    if (card.waitingWriterExit) Text("正在保存进度，请等待写入结束。", color = ink)
                }
            }
            if (card.progressPercent in 0..100 && card.phase != TaskSnapshot.Phase.DONE) {
                LinearProgressIndicator(
                    progress = { card.progressPercent / 100f },
                    color = ink,
                    trackColor = hairline,
                    modifier = Modifier.fillMaxWidth().height(4.dp).clip(CircleShape),
                )
            }
            if (card.phase == TaskSnapshot.Phase.INTERRUPTED) {
                Text(card.statusText, fontSize = 13.sp, color = ink, modifier = Modifier.fillMaxWidth())
                if (card.canReconnectPan) {
                    TextButton(onClick = onReconnectPan) { Text("重新连接网盘") }
                }
                if (card.canRestoreSealed || card.canResume) {
                    TextButton(onClick = onResume) {
                        Text(if (card.canRestoreSealed) "恢复加密直链" else "继续此任务")
                    }
                }
            }
            if (card.canResetCheck) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End,
                ) {
                    TextButton(
                        onClick = onResetCheck,
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp),
                    ) {
                        Text(if (card.canDiscard) "重置核对" else "核对完成回执", fontSize = 12.sp, color = secondaryColor)
                    }
                }
            }
        }
    }
}

@Composable
private fun phaseIconAndTint(phase: TaskSnapshot.Phase): Pair<androidx.compose.ui.graphics.vector.ImageVector, Color> =
    when (phase) {
        TaskSnapshot.Phase.DONE -> Icons.Rounded.CheckCircle to Color(0xFF34C759)
        TaskSnapshot.Phase.RUNNING -> Icons.Rounded.Download to MaterialTheme.colorScheme.primary
        TaskSnapshot.Phase.QUEUED -> Icons.Rounded.Schedule to Color(0xFF5856D6)
        TaskSnapshot.Phase.PAUSED -> Icons.Rounded.Pause to Color(0xFFFF9500)
        TaskSnapshot.Phase.INTERRUPTED -> Icons.Rounded.WarningAmber to Color(0xFFFF3B30)
    }

@Composable
private fun GlasmioSettingsPage(
    previewDock: Boolean,
    onPreviewDockChange: (Boolean) -> Unit,
    pinnedModules: List<PinnedModule>,
    onOpenNavPicker: () -> Unit,
    listState: LazyListState,
    isDark: Boolean,
    onDarkChange: (Boolean) -> Unit,
    liquidGlassEnabled: Boolean,
    onLiquidGlassChange: (Boolean) -> Unit,
    totalTasks: Int,
    finishedTasks: Int,
    onOpenSubPage: (SubPage) -> Unit,
    onOpenPan: () -> Unit,
    onOpenAbout: () -> Unit,
) {
    val accountContext = LocalContext.current
    LazyColumn(
        state = listState,
        modifier = Modifier.fillMaxSize().statusBarsPadding(),
        contentPadding = PaddingValues(top = 12.dp, bottom = 164.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "settings_header") {
            Text(
                text = if (previewDock) "我的" else "设置与工具",
                fontSize = 34.sp,
                fontWeight = FontWeight.Bold,
                modifier = Modifier.padding(horizontal = 20.dp, vertical = 4.dp),
            )
        }
        item(key = "tools_section") {
            GlasmioSectionTitle("模块入口", Modifier.padding(horizontal = 20.dp))
        }
        item(key = "tools_group") {
            GlasmioGroupedList(modifier = Modifier.padding(horizontal = 16.dp)) {
                GlasmioListRow(
                    title = "账号与授权",
                    leading = { Icon(Icons.Rounded.AccountCircle, contentDescription = null, tint = MaterialTheme.colorScheme.primary) },
                    onClick = { accountContext.startActivity(Intent(accountContext, AccountsActivity::class.java)) },
                )
                GlasmioListRow(
                    title = "通用文件下载",
                    leading = { Icon(Icons.Rounded.FolderCopy, contentDescription = null, tint = Color(0xFF007AFF)) },
                    onClick = { onOpenSubPage(SubPage.Files) },
                )
                GlasmioListRow(
                    title = "漫画",
                    leading = { Icon(Icons.AutoMirrored.Rounded.MenuBook, contentDescription = null, tint = Color(0xFF5856D6)) },
                    onClick = { onOpenSubPage(SubPage.Comics) },
                )
                GlasmioListRow(
                    title = "智能资源库",
                    leading = { Icon(Icons.Rounded.VideoLibrary, contentDescription = null, tint = Color(0xFF34C759)) },
                    onClick = { onOpenSubPage(SubPage.SmartLibrary) },
                )
                GlasmioListRow(
                    title = "局域网同步",
                    leading = { Icon(Icons.Rounded.Wifi, contentDescription = null, tint = Color(0xFFFF9500)) },
                    onClick = { onOpenSubPage(SubPage.LanSync) },
                )
                GlasmioListRow(
                    title = "123 云盘与系统文件",
                    leading = { Icon(Icons.Rounded.Cloud, contentDescription = null, tint = Color(0xFF30B0C7)) },
                    onClick = onOpenPan,
                )
            }
        }
        item(key = "settings_section") {
            GlasmioSectionTitle("外观与性能", Modifier.padding(horizontal = 20.dp))
        }
        item(key = "settings_group") {
            GlasmioGroupedList(modifier = Modifier.padding(horizontal = 16.dp)) {
                GlasmioPreferenceEntry(
                    title = { Text("自定义底栏") },
                    description = "将常用模块固定到底栏，关闭可恢复原底栏。",
                    trailingContent = { Switch(checked = previewDock, onCheckedChange = onPreviewDockChange) },
                )
                GlasmioListRow(
                    title = "导航栏固定入口",
                    leading = { Icon(Icons.Rounded.Tune, contentDescription = null, tint = MaterialTheme.colorScheme.primary) },
                    trailing = {
                        Text(
                            if (pinnedModules.isEmpty()) "未固定"
                            else pinnedModules.joinToString("、") { it.shortLabel },
                            fontSize = 13.sp,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    },
                    onClick = onOpenNavPicker,
                )
                GlasmioPreferenceEntry(
                    title = { Text("深色模式") },
                    description = "实时切换浅色 / 纯黑深色层阶",
                    trailingContent = { Switch(checked = isDark, onCheckedChange = onDarkChange) },
                )
                GlasmioPreferenceEntry(
                    title = { Text("液态玻璃效果") },
                    description = "为底栏与卡片启用模糊材质，省电时可关闭",
                    trailingContent = { Switch(checked = liquidGlassEnabled, onCheckedChange = onLiquidGlassChange) },
                )
            }
        }
        item(key = "application_update") {
            LinkExpressiveTheme(darkTheme = isDark) {
                androidx.compose.foundation.layout.Box(Modifier.padding(horizontal = 16.dp)) {
                    app.link.mobile.ui.components.AndroidUpdatePanel()
                }
            }
        }
        item(key = "about_group") {
            GlasmioGroupedList(modifier = Modifier.padding(horizontal = 16.dp)) {
                GlasmioListRow(
                    title = "关于微光与隐私策略",
                    leading = { Icon(Icons.Rounded.Info, contentDescription = null, tint = MaterialTheme.colorScheme.primary) },
                    onClick = onOpenAbout,
                )
            }
        }
        item(key = "settings_footer_spacer") {
            Spacer(Modifier.height(12.dp))
        }
    }
}
