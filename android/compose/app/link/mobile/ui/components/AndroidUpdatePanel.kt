package app.link.mobile.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.Verified
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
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

private sealed interface UpdatePanelState {
    data object Idle : UpdatePanelState
    data object Checking : UpdatePanelState
    data object Latest : UpdatePanelState
    data class Available(val manifest: AndroidUpdateManifest) : UpdatePanelState
    data class Message(val text: String) : UpdatePanelState
}

@Composable
internal fun AndroidUpdatePanel() {
    val context = LocalContext.current
    val p = LumaTheme.palette
    val scope = rememberCoroutineScope()
    val manager by AndroidUpdateManager.state.collectAsStateWithLifecycle()
    var state by remember { mutableStateOf<UpdatePanelState>(UpdatePanelState.Idle) }
    var browserBusy by remember { mutableStateOf(false) }
    var browserError by remember { mutableStateOf<String?>(null) }

    fun check() {
        if (state == UpdatePanelState.Checking) return
        state = UpdatePanelState.Checking
        browserError = null
        scope.launch {
            state = try {
                AndroidUpdater.check(context)?.let { UpdatePanelState.Available(it) }
                    ?: UpdatePanelState.Latest
            } catch (exc: Exception) {
                UpdatePanelState.Message(exc.message ?: "检查更新失败，请稍后重试。")
            }
        }
    }

    fun browserFallback(manifest: AndroidUpdateManifest) {
        if (browserBusy) return
        browserBusy = true
        browserError = null
        scope.launch {
            when (val result = AndroidUpdater.openInBrowser(context, manifest)) {
                AndroidUpdateOpenResult.Opened -> browserBusy = false
                else -> {
                    browserBusy = false
                    browserError = result.failureMessage()
                }
            }
        }
    }

    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        LumaSectionHeader("应用更新")
        LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
            Column(
                modifier = Modifier.fillMaxWidth().padding(LumaSpace.Lg),
                verticalArrangement = Arrangement.spacedBy(LumaSpace.Md),
            ) {
                Text(
                    "启动时会静默检查已签名的新版本。在微光内下载、核对完整性并交给系统安装器；切到后台或锁屏后仍会继续，下载中断可从已有进度恢复。",
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textSecondary,
                )
                when (val current = state) {
                    UpdatePanelState.Idle -> OutlinedButton(
                        onClick = { check() },
                        modifier = Modifier.fillMaxWidth(),
                    ) { Text("检查更新") }
                    UpdatePanelState.Checking -> {
                        LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                        Text("正在检查更新…", color = p.textSecondary)
                    }
                    UpdatePanelState.Latest -> {
                        Text("当前已是最新版本。", color = p.textPrimary)
                        OutlinedButton(
                            onClick = { check() },
                            modifier = Modifier.fillMaxWidth(),
                        ) { Text("再次检查") }
                    }
                    is UpdatePanelState.Available -> {
                        val manifest = current.manifest
                        val snapshot = if (manager.appliesTo(manifest)) {
                            manager
                        } else {
                            AndroidUpdateSnapshot(manifest = manifest, total = manifest.size)
                        }
                        AvailableUpdate(
                            manifest = manifest,
                            snapshot = snapshot,
                            browserBusy = browserBusy,
                            browserError = browserError,
                            onBrowserFallback = { browserFallback(manifest) },
                        )
                    }
                    is UpdatePanelState.Message -> {
                        Text(current.text, color = p.textPrimary)
                        OutlinedButton(
                            onClick = { check() },
                            modifier = Modifier.fillMaxWidth(),
                        ) { Text("重新检查") }
                    }
                }
            }
        }
    }
}

@Composable
private fun AvailableUpdate(
    manifest: AndroidUpdateManifest,
    snapshot: AndroidUpdateSnapshot,
    browserBusy: Boolean,
    browserError: String?,
    onBrowserFallback: () -> Unit,
) {
    val context = LocalContext.current
    val p = LumaTheme.palette
    val primaryContent = if (p.isDark) p.bg else Color.White
    val buttonColors = ButtonDefaults.buttonColors(
        containerColor = p.accent,
        contentColor = primaryContent,
        disabledContainerColor = p.accent.copy(alpha = 0.70f),
        disabledContentColor = primaryContent,
    )

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        color = p.activePill,
        border = BorderStroke(0.5.dp, p.accent.copy(alpha = 0.18f)),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Icon(
                imageVector = if (snapshot.phase == AndroidUpdatePhase.READY) {
                    Icons.Rounded.Verified
                } else {
                    Icons.Rounded.Download
                },
                contentDescription = null,
                tint = p.accent,
                modifier = Modifier.size(20.dp),
            )
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(2.dp),
            ) {
                Text(
                    text = "发现新版本 ${manifest.version}",
                    style = MaterialTheme.typography.titleMedium,
                    color = p.textPrimary,
                    fontWeight = FontWeight.SemiBold,
                )
                Text(
                    text = "更新清单已通过签名校验 · 安装包 ${formatBytes(manifest.size)}",
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textSecondary,
                )
            }
        }
    }

    when (snapshot.phase) {
        AndroidUpdatePhase.DOWNLOADING -> {
            LinearProgressIndicator(
                progress = { snapshot.fraction },
                modifier = Modifier.fillMaxWidth(),
                color = p.accent,
                trackColor = p.separator,
            )
            Text(
                text = "正在下载 ${(snapshot.fraction * 100).toInt()}% · " +
                    "${formatBytes(snapshot.done)} / ${formatBytes(snapshot.total)}" +
                    if (snapshot.speedBps > 0) " · ${formatBytes(snapshot.speedBps)}/s" else "",
                style = MaterialTheme.typography.bodySmall,
                color = p.textSecondary,
            )
        }
        AndroidUpdatePhase.PREPARING,
        AndroidUpdatePhase.VERIFYING -> {
            LinearProgressIndicator(modifier = Modifier.fillMaxWidth(), color = p.accent)
            Text(
                snapshot.status.ifBlank {
                    if (snapshot.phase == AndroidUpdatePhase.VERIFYING) "正在核对安装包…" else "正在准备下载…"
                },
                style = MaterialTheme.typography.bodySmall,
                color = p.textSecondary,
            )
        }
        AndroidUpdatePhase.WAITING_FOR_NETWORK -> Text(
            snapshot.status.ifBlank { "等待可用网络后自动继续…" },
            style = MaterialTheme.typography.bodySmall,
            color = p.textSecondary,
        )
        AndroidUpdatePhase.READY -> Text(
            "安装包已下载并通过校验，可以交给系统安装器覆盖升级。",
            style = MaterialTheme.typography.bodySmall,
            color = p.success,
        )
        AndroidUpdatePhase.FAILED -> Text(
            snapshot.error.ifBlank { "更新没有完成，请重试。" },
            style = MaterialTheme.typography.bodySmall,
            color = p.danger,
        )
        AndroidUpdatePhase.IDLE -> if (snapshot.done > 0) {
            LinearProgressIndicator(
                progress = { snapshot.fraction },
                modifier = Modifier.fillMaxWidth(),
                color = p.accent,
                trackColor = p.separator,
            )
            Text(
                "已保留 ${formatBytes(snapshot.done)} / ${formatBytes(snapshot.total)}，可继续下载。",
                style = MaterialTheme.typography.bodySmall,
                color = p.textSecondary,
            )
        }
    }

    when (snapshot.phase) {
        AndroidUpdatePhase.IDLE -> Button(
            onClick = { AndroidUpdateManager.start(context, manifest) },
            modifier = Modifier.fillMaxWidth().height(50.dp),
            shape = RoundedCornerShape(15.dp),
            colors = buttonColors,
        ) {
            Icon(Icons.Rounded.Download, null, modifier = Modifier.size(18.dp))
            Text(
                if (snapshot.done > 0) "  继续下载并安装" else "  下载并安装",
                fontWeight = FontWeight.SemiBold,
            )
        }
        AndroidUpdatePhase.PREPARING,
        AndroidUpdatePhase.DOWNLOADING,
        AndroidUpdatePhase.VERIFYING -> {
            TextButton(
                onClick = { AndroidUpdateManager.cancel(context) },
                modifier = Modifier.fillMaxWidth().height(46.dp),
            ) { Text("取消下载", color = p.danger) }
        }
        AndroidUpdatePhase.WAITING_FOR_NETWORK -> {
            if (NetGuard.get().mode() == "ask") {
                Button(
                    onClick = { AndroidUpdateManager.allowMetered() },
                    modifier = Modifier.fillMaxWidth().height(48.dp),
                    shape = RoundedCornerShape(15.dp),
                    colors = buttonColors,
                ) { Text("使用移动数据继续", fontWeight = FontWeight.SemiBold) }
            }
            TextButton(
                onClick = { AndroidUpdateManager.cancel(context) },
                modifier = Modifier.fillMaxWidth().height(46.dp),
            ) { Text("取消下载", color = p.danger) }
        }
        AndroidUpdatePhase.READY -> Button(
            onClick = { AndroidUpdateManager.install(context) },
            modifier = Modifier.fillMaxWidth().height(50.dp),
            shape = RoundedCornerShape(15.dp),
            colors = buttonColors,
        ) {
            Icon(Icons.Rounded.Verified, null, modifier = Modifier.size(18.dp))
            Text("  安装更新", fontWeight = FontWeight.SemiBold)
        }
        AndroidUpdatePhase.FAILED -> {
            Button(
                onClick = { AndroidUpdateManager.start(context, manifest) },
                modifier = Modifier.fillMaxWidth().height(48.dp),
                shape = RoundedCornerShape(15.dp),
                colors = buttonColors,
            ) { Text("重试", fontWeight = FontWeight.SemiBold) }
            TextButton(
                onClick = onBrowserFallback,
                enabled = !browserBusy,
                modifier = Modifier.fillMaxWidth().height(44.dp),
            ) { Text(if (browserBusy) "正在选择下载线路…" else "改用系统浏览器下载") }
        }
    }

    browserError?.let { message ->
        Text(message, style = MaterialTheme.typography.bodySmall, color = p.danger)
    }
}

private fun formatBytes(bytes: Long): String {
    if (bytes < 1024) return "$bytes B"
    val units = arrayOf("KB", "MB", "GB")
    var value = bytes.toDouble()
    var index = -1
    while (value >= 1024 && index < units.lastIndex) {
        value /= 1024
        index++
    }
    return java.util.Locale.ROOT.let { String.format(it, "%.1f %s", value, units[index]) }
}
