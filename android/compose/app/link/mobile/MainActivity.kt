package app.link.mobile

import androidx.core.content.edit
import androidx.core.net.toUri
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.MenuBook
import androidx.compose.material.icons.rounded.AddLink
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.FolderCopy
import androidx.compose.material.icons.rounded.Info
import androidx.compose.material.icons.rounded.Queue
import androidx.compose.material.icons.rounded.Wifi
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.VerticalDivider
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.link.mobile.ui.components.LumaToastController
import app.link.mobile.ui.components.LumaToastHost
import app.link.mobile.ui.components.LumaToastTone
import app.link.mobile.ui.components.AndroidUpdateDialog
import app.link.mobile.ui.components.LumaImageViewerDialog
import app.link.mobile.ui.components.LumaMediaPlayerDialog
import app.link.mobile.ui.components.lumaPressScale
import app.link.mobile.ui.components.rememberLumaToastController
import app.link.mobile.ui.theme.LinkExpressiveTheme
import app.link.mobile.ui.theme.LumaMotion
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme

class MainActivity : ComponentActivity() {
    private val viewModel: LinkViewModel by viewModels()

    override fun onPause() {
        AndroidUpdateManager.onActivityPause()
        super.onPause()
    }

    override fun onResume() {
        super.onResume()
        AndroidUpdateManager.onActivityResume(this)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        super.onCreate(savedInstanceState)
        AndroidUpdateManager.ensureRestored(this)
        if (savedInstanceState == null) {
            handleIncomingIntent(intent)
        }
        val preview = packageName == "app.link.mobile.prism"
        // Strict runtime isolation: API 31+ keeps full Glasmio Liquid Glass; API 29-30 uses pure Compose LinkAppShell
        // so glasmio classes and libglasmio_liquid_menu_sdf.so (API 31) are never initialized on Android 10/11.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && !preview) {
            enableEdgeToEdge()
            setContent {
                val lifecycleOwner = LocalLifecycleOwner.current
                DisposableEffect(lifecycleOwner) {
                    val observer = LifecycleEventObserver { _, event ->
                        when (event) {
                            Lifecycle.Event.ON_RESUME -> {
                                viewModel.startTicker()
                                viewModel.refreshTasks()
                            }
                            Lifecycle.Event.ON_PAUSE -> viewModel.stopTicker()
                            else -> Unit
                        }
                    }
                    lifecycleOwner.lifecycle.addObserver(observer)
                    onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
                }
                GlasmioPreviewApp(viewModel = viewModel)
                ShareReplacementDialog(viewModel)
            }
            return
        }
        if (preview) {
            enableEdgeToEdge(
                statusBarStyle = androidx.activity.SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.BLACK),
                navigationBarStyle = androidx.activity.SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.BLACK),
            )
        } else {
            enableEdgeToEdge()
        }

        setContent {
            val navPrefs = remember(this@MainActivity) {
                this@MainActivity.getSharedPreferences("luma_nav", Context.MODE_PRIVATE)
            }
            val systemDark = androidx.compose.foundation.isSystemInDarkTheme()
            var isDark by remember {
                mutableStateOf(
                    if (preview) false
                    else if (navPrefs.contains("isDark")) navPrefs.getBoolean("isDark", systemDark)
                    else systemDark
                )
            }
            val onToggleDark: ((Boolean) -> Unit)? = if (preview) null else { enabled ->
                isDark = enabled
                navPrefs.edit { putBoolean("isDark", enabled) }
            }
            LinkExpressiveTheme(darkTheme = isDark) {
                val toastController = rememberLumaToastController()
                val uiState by viewModel.uiState.collectAsStateWithLifecycle()
                val lifecycleOwner = LocalLifecycleOwner.current
                val inAppPreview by LumaPreferences.inAppPreview(this@MainActivity)
                    .collectAsStateWithLifecycle(initialValue = true)
                val currentInAppPreview by rememberUpdatedState(inAppPreview)
                var previewMedia by remember { mutableStateOf<UiEvent.OpenUri?>(null) }

                val openExternalUri: (android.net.Uri, String?) -> Unit = { uri, mimeType ->
                    try {
                        startActivity(
                            Intent(Intent.ACTION_VIEW)
                                .setDataAndType(uri, mimeType)
                                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        )
                    } catch (_: RuntimeException) {
                        toastController.show("请到 Download/Link 查看文件。", LumaToastTone.Info)
                    }
                }

                previewMedia?.let { media ->
                    val openExternal: () -> Unit = {
                        previewMedia = null
                        openExternalUri(media.uri, media.mimeType)
                    }
                    val title = remember(media.uri) {
                        runCatching {
                            this@MainActivity.contentResolver.query(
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

                val notifyLauncher = rememberLauncherForActivityResult(
                    ActivityResultContracts.RequestPermission()
                ) { /* User decision respected silently */ }

                val openDocsLauncher = rememberLauncherForActivityResult(
                    ActivityResultContracts.OpenMultipleDocuments()
                ) { uris ->
                    if (uris.isNotEmpty()) viewModel.inspectDocuments(uris)
                }

                DisposableEffect(lifecycleOwner) {
                    val observer = LifecycleEventObserver { _, event ->
                        when (event) {
                            Lifecycle.Event.ON_RESUME -> {
                                viewModel.startTicker()
                                viewModel.refreshTasks()
                            }
                            Lifecycle.Event.ON_PAUSE -> viewModel.stopTicker()
                            else -> Unit
                        }
                    }
                    lifecycleOwner.lifecycle.addObserver(observer)
                    onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
                }

                LaunchedEffect(Unit) {
                    viewModel.events.collect { ev ->
                        when (ev) {
                            is UiEvent.NavigateTo -> Unit
                            is UiEvent.Toast -> toastController.show(ev.message, tone = lumaToastTone(ev.message))
                            UiEvent.PickDocument -> try {
                                openDocsLauncher.launch(arrayOf("*/*"))
                            } catch (_: ActivityNotFoundException) {
                                toastController.show("未找到系统文件选择器。", LumaToastTone.Error)
                            }
                            UiEvent.RequestNotifyPermission -> {
                                if (Build.VERSION.SDK_INT >= 33 &&
                                    checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                                ) {
                                    notifyLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                                }
                            }
                            is UiEvent.OpenUri -> {
                                val mime = ev.mimeType?.lowercase().orEmpty()
                                if (currentInAppPreview && (mime.startsWith("video/") || mime.startsWith("audio/") || mime.startsWith("image/"))) {
                                    previewMedia = ev
                                } else {
                                    openExternalUri(ev.uri, ev.mimeType)
                                }
                            }
                            is UiEvent.OpenExternalUrl -> {
                                try {
                                    startActivity(Intent(Intent.ACTION_VIEW, ev.url.toUri()))
                                } catch (_: ActivityNotFoundException) {
                                    toastController.show("请安装浏览器或对应网盘应用。", LumaToastTone.Info)
                                }
                            }
                        }
                    }
                }

                ShareReplacementDialog(viewModel)
                LinkAppShell(
                    uiState = uiState,
                    viewModel = viewModel,
                    toastController = toastController,
                    darkTheme = if (preview) null else isDark,
                    onToggleDark = onToggleDark,
                    onPickDocuments = {
                        try {
                            openDocsLauncher.launch(arrayOf("*/*"))
                        } catch (_: ActivityNotFoundException) {
                            toastController.show("未找到系统文件选择器。", LumaToastTone.Error)
                        }
                    },
                )
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIncomingIntent(intent)
    }

    @Composable
    private fun ShareReplacementDialog(model: LinkViewModel) {
        val request by model.incomingShare.collectAsStateWithLifecycle()
        val pending = request ?: return
        androidx.compose.runtime.key(pending) {
            androidx.compose.material3.AlertDialog(
                onDismissRequest = { model.resolveShare(pending, false) },
                title = { Text("解析新分享？") },
                text = { Text("将替换首页输入和解析结果，已加入下载的任务不受影响。") },
                confirmButton = {
                    TextButton(onClick = { model.resolveShare(pending, true) }) { Text("替换并解析") }
                },
                dismissButton = {
                    TextButton(onClick = { model.resolveShare(pending, false) }) { Text("保留当前内容") }
                },
            )
        }
    }

    private fun handleIncomingIntent(intent: Intent?) {
        if (intent == null) return
        if (intent.action == "app.link.FILES") {
            viewModel.navigate(MainTab.FILES)
            return
        }
        if (intent.action == "app.link.TASKS") {
            viewModel.navigate(MainTab.TASKS)
            return
        }
        if (intent.action == AndroidUpdateService.ACTION_OPEN_UPDATE) {
            AndroidUpdateManager.openNotification(this, intent.getStringExtra("ready_token"))
            return
        }
        if (intent.action == Intent.ACTION_SEND && intent.type?.substringBefore(';')?.trim().equals("text/plain", ignoreCase = true)) {
            intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString()?.let { shared ->
                viewModel.handleIncomingShareText(shared)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
private fun LinkAppShell(
    uiState: LinkUiState,
    viewModel: LinkViewModel,
    toastController: LumaToastController,
    darkTheme: Boolean? = null,
    onToggleDark: ((Boolean) -> Unit)? = null,
    onPickDocuments: () -> Unit,
) {
    var showAbout by remember { mutableStateOf(false) }
    val updateBadge by AndroidUpdateManager.showBadge.collectAsStateWithLifecycle()
    val context = androidx.compose.ui.platform.LocalContext.current
    val comicController = androidx.lifecycle.viewmodel.compose.viewModel<ComicSession>().controller
    // Keep the reader dialogs and navigation state when crossing the 840 dp breakpoint.
    val comicContent = remember(comicController) {
        androidx.compose.runtime.movableContentOf { ComicScreen(controller = comicController) }
    }
    val comicUiState by comicController.state.collectAsStateWithLifecycle()
    val generalController: GeneralDownloadController = androidx.lifecycle.viewmodel.compose.viewModel()
    val p = LumaTheme.palette
    val shellView = androidx.compose.ui.platform.LocalView.current
    androidx.compose.runtime.DisposableEffect(shellView, p.isDark) {
        val window = (shellView.context as? android.app.Activity)?.window
            ?: (context as? android.app.Activity)?.window
        if (window != null) {
            val bars = androidx.core.view.WindowCompat.getInsetsController(window, shellView)
            bars.isAppearanceLightStatusBars = !p.isDark
            bars.isAppearanceLightNavigationBars = !p.isDark
        }
        onDispose { }
    }
    val imeVisible = WindowInsets.isImeVisible

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val isExpanded = maxWidth >= 840.dp

        BackHandler(enabled = showAbout) { showAbout = false }
        BackHandler(
            enabled = (
                uiState.tab == MainTab.TASKS ||
                    uiState.tab == MainTab.COMICS ||
                    uiState.tab == MainTab.FILES ||
                    uiState.tab == MainTab.SMART_LIBRARY ||
                    uiState.tab == MainTab.LAN_SYNC
                ) && !showAbout &&
                !(uiState.tab == MainTab.COMICS && comicUiState.pageTab == 0 && comicUiState.workTitle.isNotEmpty())
        ) {
            viewModel.navigate(MainTab.CREATE)
        }

        val illustrated = uiState.tab == MainTab.CREATE && uiState.plannedItems.isEmpty() && !isExpanded && !imeVisible && maxHeight > 540.dp
        if (illustrated) MorningBackdrop()
        val backdrop = if (illustrated) Color.Transparent else p.bg
        Scaffold(
            modifier = Modifier
                .fillMaxSize()
                .background(backdrop)
                .windowInsetsPadding(WindowInsets.displayCutout.only(WindowInsetsSides.Horizontal))
                .imePadding(),
            containerColor = backdrop,
            topBar = {
                TopAppBar(
                    title = {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(painterResource(R.drawable.ic_luma_mark), null,
                                modifier = Modifier.size(25.dp), tint = p.textPrimary)
                            Spacer(Modifier.width(LumaSpace.Sm))
                            Text(
                                text = "Luma",
                                style = MaterialTheme.typography.titleLarge,
                                fontWeight = FontWeight.SemiBold,
                                color = p.textPrimary,
                            )
                            if (isExpanded) {
                                Spacer(Modifier.width(8.dp))
                                Text(
                                    text = "微光下载器",
                                    style = MaterialTheme.typography.labelLarge,
                                    color = p.textMuted,
                                )
                            }
                        }
                    },
                    actions = {
                        if (isExpanded) {
                            TextButton(onClick = { viewModel.navigate(MainTab.CREATE) }) {
                                Text("下载与任务", color = if (uiState.tab == MainTab.CREATE || uiState.tab == MainTab.TASKS) p.textPrimary else p.textSecondary)
                            }
                            TextButton(onClick = { viewModel.navigate(MainTab.SMART_LIBRARY) }) {
                                Text(
                                    "资源库",
                                    color = if (uiState.tab == MainTab.SMART_LIBRARY) p.textPrimary else p.textSecondary,
                                )
                            }
                            TextButton(onClick = { viewModel.navigate(MainTab.LAN_SYNC) }) {
                                Text(
                                    "局域网",
                                    color = if (uiState.tab == MainTab.LAN_SYNC) p.textPrimary else p.textSecondary,
                                )
                            }
                            TextButton(onClick = { viewModel.navigate(MainTab.FILES) }) {
                                Text(
                                    "文件",
                                    color = if (uiState.tab == MainTab.FILES) p.textPrimary else p.textSecondary,
                                )
                            }
                            TextButton(onClick = { viewModel.navigate(MainTab.COMICS) }) {
                                Text("漫画", color = if (uiState.tab == MainTab.COMICS) p.textPrimary else p.textSecondary)
                            }
                        } else {
                            // Clean icon-only actions on phones (48dp touch targets, zero title clash)
                            IconButton(
                                onClick = { viewModel.navigate(MainTab.SMART_LIBRARY) },
                                modifier = Modifier.size(48.dp),
                            ) {
                                Icon(
                                    Icons.Rounded.FolderCopy,
                                    contentDescription = "资源库",
                                    tint = if (uiState.tab == MainTab.SMART_LIBRARY) p.accent else p.textSecondary,
                                    modifier = Modifier.size(20.dp),
                                )
                            }
                            IconButton(
                                onClick = { viewModel.navigate(MainTab.LAN_SYNC) },
                                modifier = Modifier.size(48.dp),
                            ) {
                                Icon(
                                    Icons.Rounded.Wifi,
                                    contentDescription = "局域网协作",
                                    tint = if (uiState.tab == MainTab.LAN_SYNC) p.accent else p.textSecondary,
                                    modifier = Modifier.size(20.dp),
                                )
                            }
                        }
                        IconButton(
                            onClick = { showAbout = true },
                            modifier = Modifier.size(48.dp),
                        ) {
                            Box(contentAlignment = Alignment.TopEnd) {
                                Icon(
                                    Icons.Rounded.Info,
                                    contentDescription = if (updateBadge) "关于、有新版本更新、权限与开源许可" else "关于、权限与开源许可",
                                    tint = p.textSecondary,
                                    modifier = Modifier.size(20.dp),
                                )
                                if (updateBadge) {
                                    Box(
                                        modifier = Modifier
                                            .offset(x = 3.dp, y = (-2).dp)
                                            .size(7.dp)
                                            .clip(CircleShape)
                                            .background(p.danger),
                                    )
                                }
                            }
                        }
                    },
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = backdrop,
                        scrolledContainerColor = p.chromeSurface,
                    ),
                )
            },
            bottomBar = {
                if (!isExpanded && !imeVisible) {
                    LumaFloatingBottomDock(
                        currentTab = uiState.tab,
                        activeBadgeCount = uiState.activeQueueBadgeCount,
                        onSelect = viewModel::navigate,
                    )
                }
            },
        ) { innerPadding ->
            if (isExpanded && uiState.tab == MainTab.COMICS) {
                Row(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(innerPadding),
                ) {
                    Column(
                        modifier = Modifier
                            .width(220.dp)
                            .fillMaxHeight()
                            .padding(LumaSpace.Lg),
                    ) {
                        Text(
                            "漫画工作台",
                            style = MaterialTheme.typography.titleMedium,
                            color = p.textPrimary,
                        )
                        Spacer(Modifier.height(LumaSpace.Md))
                        OutlinedButton(
                            onClick = { viewModel.navigate(MainTab.CREATE) },
                            modifier = Modifier.fillMaxWidth(),
                            shape = RoundedCornerShape(12.dp),
                        ) {
                            Text("返回新建下载")
                        }
                        Spacer(Modifier.height(LumaSpace.Md))
                        Text(
                            "任务 ${comicUiState.tasks.size} · 成品库 ${comicUiState.library.size}",
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textSecondary,
                        )
                    }
                    VerticalDivider(thickness = 0.5.dp, color = p.separator)
                    Box(modifier = Modifier.weight(1f).fillMaxHeight()) {
                        comicContent()
                    }
                }
            } else if (isExpanded && uiState.tab == MainTab.FILES) {
                Box(modifier = Modifier.fillMaxSize().padding(innerPadding)) {
                    GeneralDownloadScreen(controller = generalController)
                }
            } else if (isExpanded && uiState.tab == MainTab.SMART_LIBRARY) {
                val smartLibVm: SmartLibraryViewModel = androidx.lifecycle.viewmodel.compose.viewModel()
                Box(modifier = Modifier.fillMaxSize().padding(innerPadding)) {
                    SmartLibraryScreen(controller = smartLibVm)
                }
            } else if (isExpanded && uiState.tab == MainTab.LAN_SYNC) {
                val lanSyncVm: LanSyncViewModel = androidx.lifecycle.viewmodel.compose.viewModel()
                Box(modifier = Modifier.fillMaxSize().padding(innerPadding)) {
                    LanSyncScreen(vm = lanSyncVm, onBack = { viewModel.navigate(MainTab.CREATE) }, onAddLocalDownload = { url ->
                                generalController.submitDirectLink(url) { ok ->
                                    if (ok) viewModel.navigate(MainTab.FILES)
                                    else viewModel.handoffExternalUrlToPlanner(url)
                                }
                            })
                }
            } else if (isExpanded) {
                Row(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(innerPadding),
                ) {
                    Box(
                        modifier = Modifier
                            .weight(0.45f)
                            .fillMaxHeight(),
                    ) {
                        GeminiWorkspaceFor(
                            uiState = uiState,
                            viewModel = viewModel,
                            onPickDocuments = onPickDocuments,
                        )
                    }
                    VerticalDivider(
                        thickness = 0.5.dp,
                        color = p.separator,
                        modifier = Modifier.fillMaxHeight(),
                    )
                    Box(
                        modifier = Modifier
                            .weight(0.55f)
                            .fillMaxHeight(),
                    ) {
                        TasksSurface(
                            uiState = uiState,
                            showGoToCreate = false,
                            onSelectFilter = viewModel::setTaskFilter,
                            onLoadMore = viewModel::loadMoreTasks,
                            onPauseAll = viewModel::pauseAllTasks,
                            onResumeAll = viewModel::resumeAllTasks,
                            onRetryAttachments = viewModel::retryFailedAttachments,
                            onRetryFailed = viewModel::retryFailedTasks,
                            onRemoveIdle = viewModel::requestRemoveIdle,
                            onRestoreAllSealed = viewModel::restoreAllSealed,
                            onPauseTask = viewModel::pauseTask,
                            onResumeTask = viewModel::resumeTask,
                            onRestoreSealedTask = viewModel::restoreSealedTask,
                            onReconnectPan = viewModel::openPanSheet,
                            onDiscardTask = viewModel::requestDiscard,
                            onResetCheckTask = viewModel::requestResetCheck,
                            onOpenTask = viewModel::openCompletedTask,
                            onForgetTask = viewModel::requestForget,
                            onOpenLegacyTask = viewModel::openLegacyTask,
                            onGoToCreate = {},
                        )
                    }
                }
            } else {
                AnimatedContent(
                    targetState = uiState.tab,
                    transitionSpec = {
                        fadeIn(tween(LumaMotion.TabMs, easing = LumaMotion.EaseOut)) togetherWith
                            fadeOut(tween(110, easing = LumaMotion.EaseIn))
                    },
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(innerPadding),
                    label = "tabSwitch",
                ) { currentTab ->
                    when (currentTab) {
                        MainTab.CREATE -> {
                            GeminiWorkspaceFor(
                                uiState = uiState,
                                viewModel = viewModel,
                                onPickDocuments = onPickDocuments,
                            )
                        }

                        MainTab.COMICS -> {
                            comicContent()
                        }

                        MainTab.FILES -> {
                            GeneralDownloadScreen(controller = generalController)
                        }

                        MainTab.SMART_LIBRARY -> {
                            val smartLibVm: SmartLibraryViewModel = androidx.lifecycle.viewmodel.compose.viewModel()
                            SmartLibraryScreen(controller = smartLibVm)
                        }

                        MainTab.LAN_SYNC -> {
                            val lanSyncVm: LanSyncViewModel = androidx.lifecycle.viewmodel.compose.viewModel()
                            LanSyncScreen(vm = lanSyncVm, onBack = { viewModel.navigate(MainTab.CREATE) }, onAddLocalDownload = { url ->
                                generalController.submitDirectLink(url) { ok ->
                                    if (ok) viewModel.navigate(MainTab.FILES)
                                    else viewModel.handoffExternalUrlToPlanner(url)
                                }
                            })
                        }

                        MainTab.TASKS -> {
                            TasksSurface(
                                uiState = uiState,
                                showGoToCreate = true,
                                onSelectFilter = viewModel::setTaskFilter,
                                onLoadMore = viewModel::loadMoreTasks,
                                onPauseAll = viewModel::pauseAllTasks,
                                onResumeAll = viewModel::resumeAllTasks,
                                onRetryAttachments = viewModel::retryFailedAttachments,
                                onRetryFailed = viewModel::retryFailedTasks,
                                onRemoveIdle = viewModel::requestRemoveIdle,
                                onRestoreAllSealed = viewModel::restoreAllSealed,
                                onPauseTask = viewModel::pauseTask,
                                onResumeTask = viewModel::resumeTask,
                                onRestoreSealedTask = viewModel::restoreSealedTask,
                                onReconnectPan = viewModel::openPanSheet,
                                onDiscardTask = viewModel::requestDiscard,
                                onResetCheckTask = viewModel::requestResetCheck,
                                onOpenTask = viewModel::openCompletedTask,
                                onForgetTask = viewModel::requestForget,
                                onOpenLegacyTask = viewModel::openLegacyTask,
                                onGoToCreate = { viewModel.navigate(MainTab.CREATE) },
                            )
                        }
                    }
                }
            }
        }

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
            onPickSystemDocs = onPickDocuments,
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

        if (showAbout) {
            AboutSheet(
                onDismiss = { showAbout = false },
                darkTheme = darkTheme,
                onToggleDark = onToggleDark,
            )
        }

        AndroidUpdateHost(uiState, comicUiState, generalController, showAbout || imeVisible || uiState.tab == MainTab.COMICS)

        LumaToastHost(
            controller = toastController,
            modifier = Modifier.align(Alignment.TopCenter),
        )
    }
}

private fun lumaToastTone(message: String): LumaToastTone = when {
    "失败" in message || "错误" in message || "未找到" in message || "无法" in message -> LumaToastTone.Error
    "已保存" in message || "已复制" in message || "已加入" in message -> LumaToastTone.Success
    else -> LumaToastTone.Info
}

/**
 * Restrained floating capsule bottom dock inspired by Apple tab bars,
 * retaining native Android ripple, 48dp+ touch targets and TalkBack semantics.
 */
@Composable
private fun LumaFloatingBottomDock(
    currentTab: MainTab,
    activeBadgeCount: Int,
    onSelect: (MainTab) -> Unit,
) {
    val p = LumaTheme.palette
    val windowHeightPx = LocalWindowInfo.current.containerSize.height
    val compact = with(LocalDensity.current) { windowHeightPx.toDp() } < 520.dp
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .navigationBarsPadding()
            .padding(horizontal = LumaSpace.Lg, vertical = if (compact) 6.dp else 10.dp),
        contentAlignment = Alignment.Center,
    ) {
        Surface(
            modifier = Modifier
                .widthIn(max = 420.dp)
                .fillMaxWidth(),
            shape = CircleShape,
            color = p.chromeSurface,
            border = BorderStroke(0.5.dp, p.chromeBorder),
            shadowElevation = if (p.isDark) 6.dp else 10.dp,
            tonalElevation = 0.dp,
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 6.dp, vertical = if (compact) 4.dp else 6.dp),
                horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                LumaDockItem(
                    label = "下载",
                    icon = Icons.Rounded.AddLink,
                    selected = currentTab == MainTab.CREATE,
                    badgeCount = 0,
                    onClick = { onSelect(MainTab.CREATE) },
                    itemHeight = if (compact) 44.dp else 50.dp,
                    modifier = Modifier.weight(1f),
                )
                LumaDockItem(
                    label = "文件",
                    icon = Icons.Rounded.Download,
                    selected = currentTab == MainTab.FILES,
                    badgeCount = 0,
                    onClick = { onSelect(MainTab.FILES) },
                    itemHeight = if (compact) 44.dp else 50.dp,
                    modifier = Modifier.weight(1f),
                )
                LumaDockItem(
                    label = "漫画",
                    icon = Icons.AutoMirrored.Rounded.MenuBook,
                    selected = currentTab == MainTab.COMICS,
                    badgeCount = 0,
                    onClick = { onSelect(MainTab.COMICS) },
                    itemHeight = if (compact) 44.dp else 50.dp,
                    modifier = Modifier.weight(1f),
                )
                LumaDockItem(
                    label = "任务",
                    icon = Icons.Rounded.Queue,
                    selected = currentTab == MainTab.TASKS,
                    badgeCount = activeBadgeCount,
                    onClick = { onSelect(MainTab.TASKS) },
                    itemHeight = if (compact) 44.dp else 50.dp,
                    modifier = Modifier.weight(1f),
                )
            }
        }
    }
}

@Composable
private fun LumaDockItem(
    label: String,
    icon: ImageVector,
    selected: Boolean,
    badgeCount: Int,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    itemHeight: Dp = 50.dp,
) {
    val p = LumaTheme.palette
    val haptic = LocalHapticFeedback.current
    val pillColor by animateColorAsState(
        targetValue = if (selected) p.activePill else Color.Transparent,
        animationSpec = tween(LumaMotion.StateMs, easing = LumaMotion.EaseOut),
        label = "dockPill",
    )
    val tint by animateColorAsState(
        targetValue = if (selected) p.accent else p.textMuted,
        animationSpec = tween(LumaMotion.StateMs, easing = LumaMotion.EaseOut),
        label = "dockTint",
    )
    val interaction = remember { MutableInteractionSource() }

    Column(
        modifier = modifier
            .heightIn(min = itemHeight)
            .lumaPressScale()
            .clip(CircleShape)
            .background(pillColor)
            .semantics {
                this.selected = selected
                if (badgeCount > 0) contentDescription = "$label，$badgeCount 个进行中"
            }
            .clickable(
                interactionSource = interaction,
                indication = ripple(bounded = true, color = p.textPrimary),
                role = Role.Tab,
                onClick = {
                    if (!selected) {
                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    }
                    onClick()
                },
            )
            .padding(vertical = 4.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Box(contentAlignment = Alignment.TopEnd) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = tint,
                modifier = Modifier.size(20.dp),
            )
            if (badgeCount > 0) {
                Box(
                    modifier = Modifier
                        .offset(x = 8.dp, y = (-4).dp)
                        .height(15.dp)
                        .clip(CircleShape)
                        .background(p.accent)
                        .padding(horizontal = 4.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = if (badgeCount > 99) "99+" else "$badgeCount",
                        color = Color.White,
                        fontSize = 9.sp,
                        fontWeight = FontWeight.SemiBold,
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontFeatureSettings = "tnum",
                            lineHeight = 11.sp,
                        ),
                    )
                }
            }
        }
        Spacer(Modifier.height(2.dp))
        Text(
            text = label,
            color = tint,
            style = MaterialTheme.typography.labelSmall,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
            maxLines = 1,
        )
    }
}


@Composable
internal fun AndroidUpdateHost(
    ui: LinkUiState,
    comic: ComicUiState,
    general: GeneralDownloadController,
    interacting: Boolean,
) {
    val files by general.state.collectAsStateWithLifecycle()
    val busy = !files.ready || ui.runningCount > 0 || ui.queuedCount > 0 || files.submitting ||
        files.tasks.any { it.canPause || it.status == "saving" } ||
        comic.tasks.any { it.canPause || it.status in setOf("queued", "running", "packaging", "verifying", "saving") }
    androidx.compose.runtime.SideEffect { AndroidUpdateManager.tasksBusy.value = busy }
    val quiet = !busy && !interacting && !comic.busy && !ui.docLoading &&
        !ui.panSheet.visible && ui.batchModal == null && ui.docModal == null &&
        ui.biliPickerModal == null && ui.biliMultiConfirm == null &&
        (ui.homeSubmitted || (ui.plannedItems.isEmpty() && ui.inputText.isBlank())) &&
        ui.biliStates.values.none { it.loading || it.batchBusy } &&
        ui.cnStates.values.none { it.loading || it.enqueueBusy } &&
        ui.cnSeriesStates.values.none { it.loading || it.resolving } &&
        ui.biliListStates.values.none { it.loading || it.batchBusy } &&
        ui.biliOpusStates.values.none { it.loading || it.enqueueBusy }
    val view = androidx.compose.ui.platform.LocalView.current
    LaunchedEffect(view) {
        var downloading = false
        AndroidUpdateManager.state.collect { snapshot ->
            if (downloading && snapshot.phase == AndroidUpdatePhase.READY && view.hasWindowFocus() &&
                AndroidUpdateManager.dialog.value == null
            ) {
                val feedback = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    android.view.HapticFeedbackConstants.CONFIRM
                } else {
                    android.view.HapticFeedbackConstants.VIRTUAL_KEY
                }
                view.performHapticFeedback(feedback)
            }
            downloading = snapshot.active
        }
    }
    val pending by AndroidUpdateManager.pending.collectAsStateWithLifecycle()
    val welcome by AndroidUpdateManager.welcome.collectAsStateWithLifecycle()
    val owner = LocalLifecycleOwner.current
    val lifecycleState by owner.lifecycle.currentStateFlow.collectAsStateWithLifecycle(
        minActiveState = Lifecycle.State.CREATED,
    )
    val foreground = lifecycleState == Lifecycle.State.RESUMED
    val context = androidx.compose.ui.platform.LocalContext.current
    val dialog by AndroidUpdateManager.dialog.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) {
        kotlinx.coroutines.delay(1_000)
        AndroidUpdateManager.checkOnStartup(context)
    }
    LaunchedEffect(pending, quiet, foreground, welcome) {
        val release = pending ?: return@LaunchedEffect
        if (foreground && (release.forceUpdate || (quiet && welcome == null))) {
            kotlinx.coroutines.delay(if (release.forceUpdate) 0L else 1500L)
            AndroidUpdateManager.present(context, release)
        }
    }
    if (dialog == null && quiet && foreground) welcome?.let { note ->
        app.link.mobile.ui.components.UpdateWelcome(note) { AndroidUpdateManager.acknowledgeWelcome(context) }
    }
    dialog?.let { manifest ->
        androidx.compose.runtime.key(manifest.versionCode, manifest.sha256) {
            AndroidUpdateDialog(
                manifest = manifest,
                currentVersion = AndroidUpdater.currentVersionName(context),
                onDismiss = { AndroidUpdateManager.dismiss(context, manifest) },
            )
        }
    }
}
