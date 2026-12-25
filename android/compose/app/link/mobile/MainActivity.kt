package app.link.mobile

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.animation.AnimatedContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AddLink
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.Info
import androidx.compose.material.icons.rounded.Queue
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.automirrored.rounded.MenuBook
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.CenterAlignedTopAppBar
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.foundation.layout.height
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.VerticalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.link.mobile.ui.theme.LinkExpressiveTheme
import app.link.mobile.AboutSheet

class MainActivity : ComponentActivity() {
    private val viewModel: LinkViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (savedInstanceState == null) {
            handleIncomingIntent(intent)
        }

        setContent {
            LinkExpressiveTheme {
                val uiState by viewModel.uiState.collectAsStateWithLifecycle()
                val lifecycleOwner = LocalLifecycleOwner.current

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
                            is UiEvent.Toast -> Toast.makeText(this@MainActivity, ev.message, Toast.LENGTH_SHORT).show()
                            UiEvent.PickDocument -> try {
                                openDocsLauncher.launch(arrayOf("*/*"))
                            } catch (_: ActivityNotFoundException) {
                                Toast.makeText(this@MainActivity, "未找到系统文件选择器。", Toast.LENGTH_SHORT).show()
                            }
                            UiEvent.RequestNotifyPermission -> {
                                if (Build.VERSION.SDK_INT >= 33 &&
                                    checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                                ) {
                                    notifyLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                                }
                            }
                            is UiEvent.OpenUri -> {
                                try {
                                    startActivity(
                                        Intent(Intent.ACTION_VIEW)
                                            .setDataAndType(ev.uri, ev.mimeType)
                                            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                    )
                                } catch (_: RuntimeException) {
                                    Toast.makeText(this@MainActivity, "请到 Download/Link 查看文件。", Toast.LENGTH_SHORT).show()
                                }
                            }
                            is UiEvent.OpenExternalUrl -> {
                                try {
                                    startActivity(Intent(Intent.ACTION_VIEW, android.net.Uri.parse(ev.url)))
                                } catch (_: ActivityNotFoundException) {
                                    Toast.makeText(this@MainActivity, "请安装浏览器或对应网盘应用。", Toast.LENGTH_SHORT).show()
                                }
                            }
                        }
                    }
                }

                LinkAppShell(
                    uiState = uiState,
                    viewModel = viewModel,
                    onPickDocuments = {
                        try {
                            openDocsLauncher.launch(arrayOf("*/*"))
                        } catch (_: ActivityNotFoundException) {
                            Toast.makeText(this@MainActivity, "未找到系统文件选择器。", Toast.LENGTH_SHORT).show()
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

    private fun handleIncomingIntent(intent: Intent?) {
        if (intent == null) return
        if (intent.action == "app.link.TASKS") {
            viewModel.navigate(MainTab.TASKS)
            return
        }
        if (intent.action == Intent.ACTION_SEND && intent.type == "text/plain") {
            intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString()?.let { shared ->
                viewModel.handleIncomingShareText(shared)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun LinkAppShell(
    uiState: LinkUiState,
    viewModel: LinkViewModel,
    onPickDocuments: () -> Unit,
) {
    var showAbout by remember { mutableStateOf(false) }
    val context = androidx.compose.ui.platform.LocalContext.current
    val comicController = remember {
        ComicController(context, context.getSharedPreferences("linkComicPrefs", Context.MODE_PRIVATE))
    }
    DisposableEffect(Unit) {
        onDispose { comicController.dispose() }
    }
    val comicUiState by comicController.state.collectAsStateWithLifecycle()
    val generalController = remember {
        GeneralDownloadController(context)
    }

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val isExpanded = maxWidth >= 840.dp

        BackHandler(enabled = showAbout) { showAbout = false }
        BackHandler(enabled = !isExpanded && (uiState.tab == MainTab.TASKS || uiState.tab == MainTab.COMICS || uiState.tab == MainTab.FILES || uiState.tab == MainTab.SMART_LIBRARY || uiState.tab == MainTab.LAN_SYNC) && !showAbout) {
            viewModel.navigate(MainTab.CREATE)
        }

        Scaffold(
            modifier = Modifier
                .fillMaxSize()
                .imePadding(),
            containerColor = MaterialTheme.colorScheme.background,
            topBar = {
                val titleContent: @Composable () -> Unit = {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            painter = painterResource(R.drawable.ic_luma_mark),
                            contentDescription = null,
                            tint = androidx.compose.ui.graphics.Color.Unspecified,
                            modifier = Modifier.size(28.dp),
                        )
                        Spacer(Modifier.width(8.dp))
                        Text(
                            text = "Luma",
                            style = MaterialTheme.typography.titleLarge,
                            fontWeight = FontWeight.Bold,
                            color = MaterialTheme.colorScheme.primary,
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            text = "微光下载器",
                            style = MaterialTheme.typography.labelLarge,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
                val actions: @Composable androidx.compose.foundation.layout.RowScope.() -> Unit = {
                    androidx.compose.material3.TextButton(onClick = { viewModel.navigate(MainTab.SMART_LIBRARY) }) {
                        Text("资源库", style = MaterialTheme.typography.labelLarge)
                    }
                    androidx.compose.material3.TextButton(onClick = { viewModel.navigate(MainTab.LAN_SYNC) }) {
                        Text("局域网", style = MaterialTheme.typography.labelLarge)
                    }
                    androidx.compose.material3.TextButton(onClick = { viewModel.navigate(MainTab.FILES) }) {
                        Text("文件", style = MaterialTheme.typography.labelLarge)
                    }
                    if (isExpanded && comicUiState.enabled) {
                        androidx.compose.material3.TextButton(onClick = { viewModel.navigate(MainTab.COMICS) }) {
                            Text("漫画", style = MaterialTheme.typography.labelLarge)
                        }
                    }
                    IconButton(onClick = { showAbout = true }) {
                        Icon(
                            Icons.Rounded.Info,
                            contentDescription = "关于、权限与开源许可",
                            modifier = Modifier.size(22.dp),
                        )
                    }
                }
                if (isExpanded) {
                    TopAppBar(
                        title = titleContent,
                        actions = actions,
                        colors = TopAppBarDefaults.topAppBarColors(
                            containerColor = MaterialTheme.colorScheme.background,
                        ),
                    )
                } else {
                    CenterAlignedTopAppBar(
                        title = titleContent,
                        actions = actions,
                        colors = TopAppBarDefaults.topAppBarColors(
                            containerColor = MaterialTheme.colorScheme.background,
                        ),
                    )
                }
            },
            bottomBar = {
                if (!isExpanded) {
                    NavigationBar {
                        NavigationBarItem(
                            selected = uiState.tab == MainTab.CREATE,
                            onClick = { viewModel.navigate(MainTab.CREATE) },
                            icon = { Icon(Icons.Rounded.AddLink, contentDescription = null) },
                            label = { Text("新建下载") },
                        )
                        NavigationBarItem(
                            selected = uiState.tab == MainTab.FILES,
                            onClick = { viewModel.navigate(MainTab.FILES) },
                            icon = { Icon(Icons.Rounded.Download, contentDescription = null) },
                            label = { Text("文件") },
                        )
                        NavigationBarItem(
                            selected = uiState.tab == MainTab.COMICS,
                            onClick = { viewModel.navigate(MainTab.COMICS) },
                            icon = { Icon(Icons.AutoMirrored.Rounded.MenuBook, contentDescription = null) },
                            label = { Text("漫画") },
                        )
                        NavigationBarItem(
                            selected = uiState.tab == MainTab.TASKS,
                            onClick = { viewModel.navigate(MainTab.TASKS) },
                            icon = {
                                BadgedBox(
                                    badge = {
                                        if (uiState.activeQueueBadgeCount > 0) {
                                            Badge { Text("${uiState.activeQueueBadgeCount}") }
                                        }
                                    }
                                ) {
                                    Icon(Icons.Rounded.Queue, contentDescription = null)
                                }
                            },
                            label = { Text("下载任务") },
                        )
                    }
                }
            },
        ) { innerPadding ->
            if (isExpanded && uiState.tab == MainTab.COMICS && comicUiState.enabled) {
                Row(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(innerPadding),
                ) {
                    Column(modifier = Modifier.width(220.dp).fillMaxHeight().padding(12.dp)) {
                        Text("漫画工作台", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                        Spacer(Modifier.height(12.dp))
                        OutlinedButton(onClick = { viewModel.navigate(MainTab.CREATE) }, modifier = Modifier.fillMaxWidth()) { Text("返回新建下载") }
                        Spacer(Modifier.height(12.dp))
                        Text("任务 ${comicUiState.tasks.size} · 成品库 ${comicUiState.library.size}", style = MaterialTheme.typography.bodySmall)
                    }
                    VerticalDivider()
                    Box(modifier = Modifier.weight(1f).fillMaxHeight()) {
                        ComicScreen(controller = comicController)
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
                    LanSyncScreen(vm = lanSyncVm, onBack = { viewModel.navigate(MainTab.CREATE) })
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
                        GeminiWorkspace(
                            uiState = uiState,
                            onInputChange = viewModel::onInputChange,
                            onClearInput = viewModel::clearInput,
                            onPasteAndIdentify = viewModel::pasteAndIdentify,
                            onIdentify = { viewModel.identify() },
                            onToggleDirectOption = viewModel::toggleDirectOption,
                            onToggleAllBatch = viewModel::toggleAllBatchPicks,
                            onPrepareBatchSummary = viewModel::prepareBatchSummary,
                            onDownloadDirectSingle = viewModel::downloadDirectSingle,
                            onCancelDirectSeal = viewModel::cancelDirectSeal,
                            onDownloadDropbox = viewModel::downloadDropbox,
                            onCancelDropbox = viewModel::cancelDropbox,
                            onInspectBili = viewModel::inspectBiliVideo,
                            onCancelBili = viewModel::cancelBiliInspect,
                            onOpenBiliPartPicker = viewModel::openBiliPartPicker,
                            onOpenBiliMultiPicker = viewModel::openBiliMultiPicker,
                                onConfirmBiliMulti = viewModel::confirmBiliMultiEnqueue,
                                onCancelBiliBatch = viewModel::cancelBiliBatchEnqueue,
                            onOpenBiliQualityPicker = viewModel::openBiliQualityPicker,
                            onLoadBiliStream = viewModel::loadBiliStream,
                            onCancelBiliStream = viewModel::cancelBiliStream,
                            onEnqueueBili = viewModel::enqueueBili,
                            onCopyCode = viewModel::copyExtractionCode,
                            onOpenShareUrl = viewModel::openExternalShare,
                            onOpenPanSheet = viewModel::openPanSheet,
                            onPickDocuments = onPickDocuments,
                            onCancelDocuments = viewModel::cancelDocuments,
                        )
                    }
                    VerticalDivider(
                        color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f),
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
                            onRemoveIdle = viewModel::requestRemoveIdle,
                            onRestoreAllSealed = viewModel::restoreAllSealed,
                            onPauseTask = viewModel::pauseTask,
                            onResumeTask = viewModel::resumeTask,
                            onRestoreSealedTask = viewModel::restoreSealedTask,
                            onReconnectPan = viewModel::openPanSheet,
                            onDiscardTask = viewModel::requestDiscard,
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
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(innerPadding),
                    label = "tabSwitch",
                ) { currentTab ->
                    when (currentTab) {
                        MainTab.CREATE -> {
                            GeminiWorkspace(
                                uiState = uiState,
                                onInputChange = viewModel::onInputChange,
                                onClearInput = viewModel::clearInput,
                                onPasteAndIdentify = viewModel::pasteAndIdentify,
                                onIdentify = { viewModel.identify() },
                                onToggleDirectOption = viewModel::toggleDirectOption,
                                onToggleAllBatch = viewModel::toggleAllBatchPicks,
                                onPrepareBatchSummary = viewModel::prepareBatchSummary,
                                onDownloadDirectSingle = viewModel::downloadDirectSingle,
                                onCancelDirectSeal = viewModel::cancelDirectSeal,
                                onDownloadDropbox = viewModel::downloadDropbox,
                                onCancelDropbox = viewModel::cancelDropbox,
                                onInspectBili = viewModel::inspectBiliVideo,
                                onCancelBili = viewModel::cancelBiliInspect,
                                onOpenBiliPartPicker = viewModel::openBiliPartPicker,
                                onOpenBiliMultiPicker = viewModel::openBiliMultiPicker,
                                onConfirmBiliMulti = viewModel::confirmBiliMultiEnqueue,
                                    onCancelBiliBatch = viewModel::cancelBiliBatchEnqueue,
                                onOpenBiliQualityPicker = viewModel::openBiliQualityPicker,
                                onLoadBiliStream = viewModel::loadBiliStream,
                                onCancelBiliStream = viewModel::cancelBiliStream,
                                onEnqueueBili = viewModel::enqueueBili,
                                onCopyCode = viewModel::copyExtractionCode,
                                onOpenShareUrl = viewModel::openExternalShare,
                                onOpenPanSheet = viewModel::openPanSheet,
                                onPickDocuments = onPickDocuments,
                                onCancelDocuments = viewModel::cancelDocuments,
                            )
                        }

                        MainTab.COMICS -> {
                            ComicScreen(controller = comicController)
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
                            LanSyncScreen(vm = lanSyncVm, onBack = { viewModel.navigate(MainTab.CREATE) })
                        }

                        MainTab.TASKS -> {
                            TasksSurface(
                                uiState = uiState,
                                showGoToCreate = true,
                                onSelectFilter = viewModel::setTaskFilter,
                                onLoadMore = viewModel::loadMoreTasks,
                                onPauseAll = viewModel::pauseAllTasks,
                                onResumeAll = viewModel::resumeAllTasks,
                                onRemoveIdle = viewModel::requestRemoveIdle,
                                onRestoreAllSealed = viewModel::restoreAllSealed,
                                onPauseTask = viewModel::pauseTask,
                                onResumeTask = viewModel::resumeTask,
                                onRestoreSealedTask = viewModel::restoreSealedTask,
                                onReconnectPan = viewModel::openPanSheet,
                                onDiscardTask = viewModel::requestDiscard,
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
            forgetTarget = uiState.forgetTarget,
            showRemoveIdleConfirm = uiState.showRemoveIdleConfirm,
            biliPickerModal = uiState.biliPickerModal,
            onDismissBatchModal = viewModel::dismissBatchModal,
            onConfirmBatchQueue = viewModel::confirmBatchQueue,
            onDismissDocModal = viewModel::cancelDocuments,
            onConfirmDocModal = viewModel::confirmDocuments,
            onConfirmDiscard = viewModel::confirmDiscard,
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
            AboutSheet(onDismiss = { showAbout = false })
        }
    }
}
