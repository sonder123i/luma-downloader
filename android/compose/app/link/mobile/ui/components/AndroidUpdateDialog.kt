package app.link.mobile.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowForward
import androidx.compose.material.icons.rounded.AutoAwesome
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
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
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
                Column {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .background(
                                Brush.linearGradient(
                                    listOf(
                                        p.accentSoft,
                                        p.accent.copy(alpha = if (p.isDark) 0.10f else 0.06f),
                                        p.warning.copy(alpha = if (p.isDark) 0.08f else 0.05f),
                                    ),
                                ),
                            )
                            .padding(horizontal = 24.dp, vertical = 22.dp),
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(14.dp),
                        ) {
                            Surface(
                                shape = RoundedCornerShape(17.dp),
                                color = p.raised.copy(alpha = 0.82f),
                                border = BorderStroke(0.75.dp, p.accent.copy(alpha = 0.22f)),
                            ) {
                                Box(
                                    modifier = Modifier.size(52.dp),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Icon(
                                        imageVector = Icons.Rounded.AutoAwesome,
                                        contentDescription = null,
                                        tint = p.accent,
                                        modifier = Modifier.size(24.dp),
                                    )
                                }
                            }
                            Column(
                                modifier = Modifier.weight(1f),
                                verticalArrangement = Arrangement.spacedBy(3.dp),
                            ) {
                                Text(
                                    text = "微光下载器 · 应用内更新",
                                    style = MaterialTheme.typography.labelMedium,
                                    color = p.accent,
                                    fontWeight = FontWeight.SemiBold,
                                )
                                Text(
                                    text = "发现新版本",
                                    style = MaterialTheme.typography.titleLarge,
                                    color = p.textPrimary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                        }
                    }

                    Column(
                        modifier = Modifier.padding(
                            start = 24.dp,
                            end = 24.dp,
                            top = 20.dp,
                            bottom = 14.dp,
                        ),
                        verticalArrangement = Arrangement.spacedBy(16.dp),
                    ) {
                        Surface(
                            shape = RoundedCornerShape(16.dp),
                            color = p.grouped,
                            border = BorderStroke(0.5.dp, p.separator),
                        ) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(horizontal = 16.dp, vertical = 13.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                VersionColumn(
                                    label = "当前版本",
                                    version = currentVersion,
                                    emphasized = false,
                                    modifier = Modifier.weight(1f),
                                )
                                Icon(
                                    imageVector = Icons.AutoMirrored.Rounded.ArrowForward,
                                    contentDescription = "升级到",
                                    tint = p.accent,
                                    modifier = Modifier.padding(horizontal = 12.dp).size(18.dp),
                                )
                                VersionColumn(
                                    label = "新版本",
                                    version = manifest.version,
                                    emphasized = true,
                                    modifier = Modifier.weight(1f),
                                )
                            }
                        }

                        UpdateStatusCard(snapshot)

                        if (manifest.releaseNotes.isNotBlank()) {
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
                                        text = manifest.releaseNotes,
                                        style = MaterialTheme.typography.bodyMedium,
                                        color = p.textPrimary,
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .heightIn(max = 170.dp)
                                            .verticalScroll(rememberScrollState())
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

                        UpdateActions(
                            manifest = manifest,
                            snapshot = snapshot,
                            browserBusy = browserBusy,
                            onDismiss = onDismiss,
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
                            text = "安装包已下载并通过校验",
                            style = MaterialTheme.typography.titleMedium,
                            color = p.textPrimary,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                    Text(
                        text = "将交给系统安装器覆盖升级，设置、账号和下载记录会保留。",
                        style = MaterialTheme.typography.bodySmall,
                        color = p.textSecondary,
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
                    if (snapshot.total > 0) {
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
                        progress = { snapshot.fraction },
                        modifier = Modifier.fillMaxWidth(),
                        color = p.accent,
                        trackColor = p.separator,
                    )
                    Text(
                        text = listOfNotNull(
                            "${formatUpdateBytes(snapshot.done)} / ${formatUpdateBytes(snapshot.total)}",
                            snapshot.status.takeIf { it.isNotBlank() },
                        ).joinToString(" · "),
                        style = MaterialTheme.typography.bodySmall,
                        color = p.textSecondary,
                    )
                }
                AndroidUpdatePhase.IDLE -> {
                    Text(
                        text = "在微光内下载并校验安装包，再交给系统安装器。自动选择可用下载线路，断线后会从已下载的位置继续。",
                        style = MaterialTheme.typography.bodySmall,
                        color = p.textSecondary,
                    )
                    if (snapshot.done > 0) {
                        LinearProgressIndicator(
                            progress = { snapshot.fraction },
                            modifier = Modifier.fillMaxWidth(),
                            color = p.accent,
                            trackColor = p.separator,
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
    onDismiss: () -> Unit,
    onBrowserFallback: () -> Unit,
) {
    val p = LumaTheme.palette
    val context = LocalContext.current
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
                onClick = { AndroidUpdateManager.start(context, manifest) },
                modifier = Modifier.fillMaxWidth().height(52.dp),
                shape = RoundedCornerShape(16.dp),
                contentPadding = PaddingValues(horizontal = 20.dp),
                colors = buttonColors,
            ) {
                Icon(Icons.Rounded.Download, null, modifier = Modifier.size(19.dp))
                Box(Modifier.width(8.dp))
                Text(
                    if (snapshot.done > 0) "继续下载并安装" else "下载并安装",
                    fontWeight = FontWeight.SemiBold,
                )
            }
            if (!manifest.forceUpdate) LaterButton(onDismiss)
        }
        AndroidUpdatePhase.PREPARING,
        AndroidUpdatePhase.DOWNLOADING,
        AndroidUpdatePhase.VERIFYING -> {
            if (!manifest.forceUpdate) {
                Button(
                    onClick = onDismiss,
                    modifier = Modifier.fillMaxWidth().height(50.dp),
                    shape = RoundedCornerShape(15.dp),
                    colors = buttonColors,
                ) {
                    Text("后台下载", fontWeight = FontWeight.SemiBold)
                }
                TextButton(
                    onClick = { AndroidUpdateManager.cancel(context) },
                    modifier = Modifier.fillMaxWidth().height(48.dp),
                ) { Text("取消下载", color = p.danger) }
            } else {
                Text(
                    text = "这是必须安装的更新，下载完成后会继续提示安装。",
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textSecondary,
                )
            }
        }
        AndroidUpdatePhase.WAITING_FOR_NETWORK -> {
            if (NetGuard.get().mode() == "ask") {
                Button(
                    onClick = { AndroidUpdateManager.allowMetered() },
                    modifier = Modifier.fillMaxWidth().height(50.dp),
                    shape = RoundedCornerShape(15.dp),
                    colors = buttonColors,
                ) { Text("使用移动数据继续", fontWeight = FontWeight.SemiBold) }
            }
            if (!manifest.forceUpdate) {
                TextButton(
                    onClick = onDismiss,
                    modifier = Modifier.fillMaxWidth().height(46.dp),
                ) { Text("转到后台等待", color = p.textSecondary) }
                TextButton(
                    onClick = { AndroidUpdateManager.cancel(context) },
                    modifier = Modifier.fillMaxWidth().height(46.dp),
                ) { Text("取消下载", color = p.danger) }
            }
        }
        AndroidUpdatePhase.READY -> {
            Button(
                onClick = { AndroidUpdateManager.install(context) },
                modifier = Modifier.fillMaxWidth().height(52.dp),
                shape = RoundedCornerShape(16.dp),
                colors = buttonColors,
            ) {
                Icon(Icons.Rounded.Verified, null, modifier = Modifier.size(19.dp))
                Box(Modifier.width(8.dp))
                Text("安装更新", fontWeight = FontWeight.SemiBold)
            }
            if (!manifest.forceUpdate) LaterButton(onDismiss)
        }
        AndroidUpdatePhase.FAILED -> {
            Button(
                onClick = { AndroidUpdateManager.start(context, manifest) },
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
            if (!manifest.forceUpdate) LaterButton(onDismiss)
        }
    }
}

@Composable
private fun LaterButton(onDismiss: () -> Unit) {
    val p = LumaTheme.palette
    TextButton(
        onClick = onDismiss,
        modifier = Modifier.fillMaxWidth().height(46.dp),
    ) {
        Text("稍后", color = p.textSecondary, fontWeight = FontWeight.Medium)
    }
}

@Composable
private fun VersionColumn(
    label: String,
    version: String,
    emphasized: Boolean,
    modifier: Modifier = Modifier,
) {
    val p = LumaTheme.palette
    Column(
        modifier = modifier,
        verticalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall,
            color = p.textMuted,
        )
        Text(
            text = version,
            style = MaterialTheme.typography.titleMedium,
            color = if (emphasized) p.accent else p.textPrimary,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

private fun formatUpdateBytes(bytes: Long): String {
    if (bytes < 1024) return "$bytes B"
    val units = arrayOf("KB", "MB", "GB")
    var value = bytes.toDouble()
    var index = -1
    while (value >= 1024 && index < units.lastIndex) {
        value /= 1024
        index++
    }
    return String.format(Locale.ROOT, "%.1f %s", value, units[index])
}
