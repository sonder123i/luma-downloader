package app.link.mobile.ui.components

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.ui.platform.LocalView
import android.view.HapticFeedbackConstants
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.OpenInBrowser
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Verified
import androidx.compose.material.icons.rounded.Wifi
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.link.mobile.AndroidUpdateManager
import app.link.mobile.AndroidUpdateManifest
import app.link.mobile.AndroidUpdateOpenResult
import app.link.mobile.AndroidUpdatePhase
import app.link.mobile.AndroidUpdateSnapshot
import app.link.mobile.AndroidUpdater
import app.link.mobile.NetGuard
import app.link.mobile.failureMessage
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme
import kotlinx.coroutines.launch
import java.util.Locale

@Composable
internal fun AndroidUpdateDialog(
    manifest: AndroidUpdateManifest,
    currentVersion: String,
    onDismiss: () -> Unit,
) {
    val p = LumaTheme.palette
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val manager by AndroidUpdateManager.state.collectAsStateWithLifecycle()
    val snapshot = if (manager.appliesTo(manifest)) {
        manager
    } else {
        AndroidUpdateSnapshot(manifest = manifest, total = manifest.size)
    }
    var browserBusy by remember(manifest.versionCode) { mutableStateOf(false) }
    var browserError by remember(manifest.versionCode) { mutableStateOf<String?>(null) }

    // Only the initiating, continuously foreground dialog may open the installer.
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    var autoInstall by remember { mutableStateOf(false) }
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_PAUSE) autoInstall = false
        }
        lifecycle.addObserver(observer)
        onDispose {
            autoInstall = false
            lifecycle.removeObserver(observer)
        }
    }
    fun visible() = lifecycle.currentState == Lifecycle.State.RESUMED &&
        AndroidUpdateManager.dialog.value === manifest

    val tasksBusy by AndroidUpdateManager.tasksBusy.collectAsStateWithLifecycle()
    val requested by AndroidUpdateManager.notificationInstall.collectAsStateWithLifecycle()
    val resumed by lifecycle.currentStateFlow.collectAsStateWithLifecycle(minActiveState = Lifecycle.State.CREATED)
    val view = LocalView.current
    var wasActive by remember { mutableStateOf(false) }
    LaunchedEffect(snapshot.phase) {
        if (wasActive && snapshot.phase == AndroidUpdatePhase.READY && visible()) {
            val feedback = if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R) {
                HapticFeedbackConstants.CONFIRM
            } else {
                HapticFeedbackConstants.VIRTUAL_KEY
            }
            view.performHapticFeedback(feedback)
        }
        wasActive = snapshot.active
    }
    LaunchedEffect(snapshot.phase, requested, resumed) {
        if (snapshot.phase == AndroidUpdatePhase.READY && visible() && (autoInstall || requested)) {
            val fromNotification = requested
            if (fromNotification) {
                kotlinx.coroutines.delay(650)
                AndroidUpdateManager.notificationInstall.value = false
            }
            if (visible() && !AndroidUpdateManager.tasksBusy.value) {
                AndroidUpdateManager.install(context) { (fromNotification || autoInstall) && visible() }
            }
        } else if (!snapshot.active && snapshot.phase != AndroidUpdatePhase.READY) {
            autoInstall = false
        }
    }

    fun browserFallback() {
        if (browserBusy) return
        browserBusy = true
        browserError = null
        scope.launch {
            when (val result = AndroidUpdater.openInBrowser(context, manifest)) {
                AndroidUpdateOpenResult.Opened -> onDismiss()
                else -> {
                    browserBusy = false
                    browserError = result.failureMessage()
                }
            }
        }
    }

    Dialog(
        onDismissRequest = { if (!manifest.forceUpdate) onDismiss() },
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 24.dp),
            contentAlignment = Alignment.Center,
        ) {
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(28.dp),
                color = p.raised,
                contentColor = p.textPrimary,
                border = BorderStroke(0.75.dp, p.chromeBorder),
                tonalElevation = 0.dp,
                shadowElevation = 18.dp,
            ) {
                // Avoid animateContentSize inside a wrap_content Dialog window: every animated
                // frame forces WindowManager relayout/re-centering and clips bottom actions.
                Column {
                    Column(
                        modifier = Modifier.weight(1f, fill = false)
                            .verticalScroll(rememberScrollState()).padding(22.dp),
                        verticalArrangement = Arrangement.spacedBy(14.dp),
                    ) {
                        Text(
                            text = when (snapshot.phase) {
                                AndroidUpdatePhase.READY -> if (tasksBusy) "安装包已就绪" else "可以安装了"
                                AndroidUpdatePhase.FAILED -> "更新未完成"
                                AndroidUpdatePhase.IDLE -> if (snapshot.done > 0) "更新已暂停" else if (manifest.forceUpdate) "需要更新" else "发现新版本"
                                else -> "正在更新"
                            },
                            style = MaterialTheme.typography.titleLarge,
                            color = p.textPrimary,
                        )
                        Text(
                            "$currentVersion → ${manifest.version} · ${formatUpdateBytes(manifest.size)}",
                            style = MaterialTheme.typography.titleMedium, color = p.accent,
                        )
                        UpdateStatusCard(snapshot)
                        if (tasksBusy && snapshot.phase == AndroidUpdatePhase.READY) {
                            Text("正在检查或处理下载任务。安装包已保留，请等任务结束或暂停后再安装。",
                                style = MaterialTheme.typography.bodyMedium, color = p.warning)
                        }

                        if (manifest.releaseNotes.isNotBlank() && !snapshot.active) {
                            Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
                                Text(
                                    text = "本次更新",
                                    style = MaterialTheme.typography.labelMedium,
                                    color = p.textSecondary,
                                    fontWeight = FontWeight.SemiBold,
                                )
                                Surface(
                                    modifier = Modifier.fillMaxWidth(),
                                    shape = RoundedCornerShape(16.dp),
                                    color = p.grouped,
                                    border = BorderStroke(0.5.dp, p.separator),
                                ) {
                                    Text(
                                        text = manifest.releaseNotes.trim(),
                                        style = MaterialTheme.typography.bodyMedium,
                                        color = p.textPrimary,
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .padding(16.dp),
                                    )
                                }
                            }
                        }

                        browserError?.let { message ->
                            Surface(
                                shape = RoundedCornerShape(14.dp),
                                color = p.danger.copy(alpha = 0.09f),
                                border = BorderStroke(0.5.dp, p.danger.copy(alpha = 0.20f)),
                            ) {
                                Text(
                                    text = message,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = p.danger,
                                    modifier = Modifier.fillMaxWidth().padding(12.dp),
                                )
                            }
                        }

                    }
                    Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 8.dp)) {
                        UpdateActions(
                            manifest = manifest,
                            snapshot = snapshot,
                            browserBusy = browserBusy,
                            onStart = {
                                view.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                                autoInstall = visible()
                                AndroidUpdateManager.start(context, manifest)
                            },
                            onDismiss = { autoInstall = false; onDismiss() },
                            onBrowserFallback = { browserFallback() },
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun UpdateStatusCard(snapshot: AndroidUpdateSnapshot) {
    val p = LumaTheme.palette
    val phase = snapshot.phase
    val progress by animateFloatAsState(snapshot.fraction, tween(160), label = "更新进度")
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        color = when (phase) {
            AndroidUpdatePhase.READY -> p.success.copy(alpha = 0.10f)
            AndroidUpdatePhase.FAILED -> p.danger.copy(alpha = 0.09f)
            else -> p.activePill.copy(alpha = if (p.isDark) 0.72f else 1f)
        },
        border = BorderStroke(
            0.5.dp,
            when (phase) {
                AndroidUpdatePhase.READY -> p.success.copy(alpha = 0.22f)
                AndroidUpdatePhase.FAILED -> p.danger.copy(alpha = 0.20f)
                else -> p.accent.copy(alpha = 0.16f)
            },
        ),
    ) {
        Column(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 15.dp, vertical = 13.dp),
            verticalArrangement = Arrangement.spacedBy(9.dp),
        ) {
            when (phase) {
                AndroidUpdatePhase.READY -> {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.Verified,
                            contentDescription = null,
                            tint = p.success,
                            modifier = Modifier.size(19.dp),
                        )
                        Text(
                            text = snapshot.status.ifBlank { "安装包已下载" },
                            style = MaterialTheme.typography.titleMedium,
                            color = p.textPrimary,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                    Text(
                        text = snapshot.error.ifBlank { "交给系统安装器确认，保留设置和下载记录。" },
                        style = MaterialTheme.typography.bodySmall,
                        color = if (snapshot.error.isBlank()) p.textSecondary else p.danger,
                    )
                }
                AndroidUpdatePhase.FAILED -> {
                    Text(
                        text = snapshot.error.ifBlank { "更新没有完成，请重试。" },
                        style = MaterialTheme.typography.bodySmall,
                        color = p.danger,
                    )
                }
                AndroidUpdatePhase.WAITING_FOR_NETWORK -> {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.Wifi,
                            contentDescription = null,
                            tint = p.accent,
                            modifier = Modifier.size(18.dp),
                        )
                        Text(
                            text = snapshot.status.ifBlank { "等待可用网络后自动继续…" },
                            style = MaterialTheme.typography.bodyMedium,
                            color = p.textPrimary,
                        )
                    }
                    if (snapshot.done > 0 && snapshot.total > 0) {
                        LinearProgressIndicator(
                            progress = { progress },
                            modifier = Modifier.fillMaxWidth(),
                            color = p.accent.copy(alpha = 0.45f),
                            trackColor = p.separator,
                            gapSize = 0.dp,
                            drawStopIndicator = {},
                        )
                        Text(
                            text = "${formatUpdateBytes(snapshot.done)} / ${formatUpdateBytes(snapshot.total)} 已保留",
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textSecondary,
                        )
                    }
                }
                AndroidUpdatePhase.PREPARING,
                AndroidUpdatePhase.VERIFYING -> {
                    Text(
                        text = snapshot.status.ifBlank {
                            if (phase == AndroidUpdatePhase.VERIFYING) "正在核对安装包…" else "正在准备更新下载…"
                        },
                        style = MaterialTheme.typography.bodyMedium,
                        color = p.textPrimary,
                    )
                    LinearProgressIndicator(
                        modifier = Modifier.fillMaxWidth(),
                        color = p.accent,
                        trackColor = p.separator,
                        gapSize = 0.dp,
                    )
                }
                AndroidUpdatePhase.DOWNLOADING -> {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "正在下载 ${(snapshot.fraction * 100).toInt()}%",
                            style = MaterialTheme.typography.bodyMedium,
                            color = p.textPrimary,
                            fontWeight = FontWeight.Medium,
                        )
                        if (snapshot.speedBps > 0) {
                            Text(
                                text = "${formatUpdateBytes(snapshot.speedBps)}/s",
                                style = MaterialTheme.typography.bodySmall,
                                color = p.textSecondary,
                            )
                        }
                    }
                    LinearProgressIndicator(
                        progress = { progress },
                        modifier = Modifier.fillMaxWidth(),
                        color = p.accent,
                        trackColor = p.separator,
                        gapSize = 0.dp,
                        drawStopIndicator = {},
                    )
                    Text(
                        text = listOfNotNull(
                            "${formatUpdateBytes(snapshot.done)} / ${formatUpdateBytes(snapshot.total)}",
                            snapshot.eta,
                            snapshot.status.takeIf { it.isNotBlank() },
                        ).joinToString(" · "),
                        style = MaterialTheme.typography.bodySmall,
                        color = p.textSecondary,
                    )
                }
                AndroidUpdatePhase.IDLE -> {
                    Text(
                        text = if (snapshot.supportsDelta) {
                            "优先复用旧版内容，必要时下载完整安装包。保持窗口打开，校验后进入系统安装确认。"
                        } else "保持窗口打开，校验后将自动进入系统安装确认。转到后台可稍后安装。",
                        style = MaterialTheme.typography.bodySmall,
                        color = p.textSecondary,
                    )
                    if (snapshot.done > 0) {
                        LinearProgressIndicator(
                            progress = { progress },
                            modifier = Modifier.fillMaxWidth(),
                            color = p.accent,
                            trackColor = p.separator,
                            gapSize = 0.dp,
                            drawStopIndicator = {},
                        )
                        Text(
                            text = "已保留 ${formatUpdateBytes(snapshot.done)} / ${formatUpdateBytes(snapshot.total)}",
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textSecondary,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun UpdateActions(
    manifest: AndroidUpdateManifest,
    snapshot: AndroidUpdateSnapshot,
    browserBusy: Boolean,
    onStart: () -> Unit,
    onDismiss: () -> Unit,
    onBrowserFallback: () -> Unit,
) {
    val p = LumaTheme.palette
    val context = LocalContext.current
    val busy by AndroidUpdateManager.tasksBusy.collectAsStateWithLifecycle()
    val view = LocalView.current
    fun pauseDownload() {
        view.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
        AndroidUpdateManager.pause(context)
    }
    val primaryContent = if (p.isDark) p.bg else Color.White
    val buttonColors = ButtonDefaults.buttonColors(
        containerColor = p.accent,
        contentColor = primaryContent,
        disabledContainerColor = p.accent.copy(alpha = 0.70f),
        disabledContentColor = primaryContent,
    )

    when (snapshot.phase) {
        AndroidUpdatePhase.IDLE -> {
            Button(
                onClick = onStart,
                modifier = Modifier.fillMaxWidth().height(52.dp),
                shape = RoundedCornerShape(16.dp),
                contentPadding = PaddingValues(horizontal = 20.dp),
                colors = buttonColors,
            ) {
                Icon(Icons.Rounded.Download, null, modifier = Modifier.size(19.dp))
                Box(Modifier.width(8.dp))
                Text(
                    if (snapshot.done > 0) "继续更新" else "立即更新",
                    fontWeight = FontWeight.SemiBold,
                )
            }
            if (!manifest.forceUpdate) ReminderChoices(manifest, onDismiss)
        }
        AndroidUpdatePhase.VERIFYING -> {
            if (!manifest.forceUpdate) TextButton(onClick = onDismiss) { Text("转到后台") }
        }
        AndroidUpdatePhase.PREPARING,
        AndroidUpdatePhase.DOWNLOADING -> {
            if (!manifest.forceUpdate) {
                Button(
                    onClick = onDismiss,
                    modifier = Modifier.fillMaxWidth().height(50.dp),
                    shape = RoundedCornerShape(15.dp),
                    colors = buttonColors,
                ) {
                    Text("转到后台", fontWeight = FontWeight.SemiBold)
                }
                TextButton(
                    onClick = { pauseDownload() },
                    modifier = Modifier.fillMaxWidth().height(48.dp),
                ) { Text("暂停下载", color = p.danger) }
            } else {
                Text(
                    text = "这是必须安装的更新，下载完成后会继续提示安装。",
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textSecondary,
                )
            }
        }
        AndroidUpdatePhase.WAITING_FOR_NETWORK -> {
            val askMetered = NetGuard.get().mode() == "ask"
            if (askMetered) {
                Button(
                    onClick = { AndroidUpdateManager.allowMetered() },
                    modifier = Modifier.fillMaxWidth().height(50.dp),
                    shape = RoundedCornerShape(15.dp),
                    colors = buttonColors,
                ) { Text("使用移动数据继续", fontWeight = FontWeight.SemiBold) }
            }
            if (!manifest.forceUpdate) {
                if (askMetered) {
                    TextButton(
                        onClick = onDismiss,
                        modifier = Modifier.fillMaxWidth().height(48.dp),
                    ) { Text("转到后台等待", color = p.textSecondary) }
                } else {
                    Button(
                        onClick = onDismiss,
                        modifier = Modifier.fillMaxWidth().height(50.dp),
                        shape = RoundedCornerShape(15.dp),
                        colors = buttonColors,
                    ) { Text("转到后台", fontWeight = FontWeight.SemiBold) }
                }
                TextButton(
                    onClick = { pauseDownload() },
                    modifier = Modifier.fillMaxWidth().height(48.dp),
                ) { Text("暂停下载", color = p.danger) }
            }
        }
        AndroidUpdatePhase.READY -> {
            Button(
                enabled = !busy,
                onClick = { AndroidUpdateManager.install(context) { AndroidUpdateManager.dialog.value === manifest } },
                modifier = Modifier.fillMaxWidth().height(52.dp),
                shape = RoundedCornerShape(16.dp),
                colors = buttonColors,
            ) {
                Icon(Icons.Rounded.Verified, null, modifier = Modifier.size(19.dp))
                Box(Modifier.width(8.dp))
                Text(if (busy) "等待任务结束" else if (snapshot.error.isNotBlank()) "重试安装" else "安装更新", fontWeight = FontWeight.SemiBold)
            }
            if (!manifest.forceUpdate) ReminderChoices(manifest, onDismiss)
        }
        AndroidUpdatePhase.FAILED -> {
            Button(
                onClick = onStart,
                modifier = Modifier.fillMaxWidth().height(50.dp),
                shape = RoundedCornerShape(15.dp),
                colors = buttonColors,
            ) {
                Icon(Icons.Rounded.Refresh, null, modifier = Modifier.size(18.dp))
                Box(Modifier.width(8.dp))
                Text("重试", fontWeight = FontWeight.SemiBold)
            }
            TextButton(
                onClick = onBrowserFallback,
                enabled = !browserBusy,
                modifier = Modifier.fillMaxWidth().height(46.dp),
            ) {
                if (browserBusy) {
                    CircularProgressIndicator(modifier = Modifier.size(16.dp), strokeWidth = 2.dp)
                    Box(Modifier.width(8.dp))
                    Text("正在选择下载线路…")
                } else {
                    Icon(Icons.Rounded.OpenInBrowser, null, modifier = Modifier.size(17.dp))
                    Box(Modifier.width(7.dp))
                    Text("改用系统浏览器下载")
                }
            }
            if (!manifest.forceUpdate) ReminderChoices(manifest, onDismiss)
        }
    }
}

@Composable
private fun ReminderChoices(manifest: AndroidUpdateManifest, onDismiss: () -> Unit) {
    val context = LocalContext.current
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
        TextButton(onClick = onDismiss) { Text("24 小时后提醒") }
        TextButton(onClick = { AndroidUpdateManager.dismiss(context, manifest, ignore = true) }) {
            Text("忽略此版本", color = LumaTheme.palette.textSecondary)
        }
    }
}

internal fun formatUpdateBytes(bytes: Long): String {
    if (bytes < 1024) return "$bytes\u00A0B"
    val units = arrayOf("KB", "MB", "GB")
    var value = bytes.toDouble()
    var index = -1
    while (value >= 1024 && index < units.lastIndex) {
        value /= 1024
        index++
    }
    return String.format(Locale.ROOT, "%.1f\u00A0%s", value, units[index])
}
