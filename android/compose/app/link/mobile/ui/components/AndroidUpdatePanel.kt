package app.link.mobile.ui.components

import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.link.mobile.AndroidUpdateManager
import app.link.mobile.AndroidUpdatePhase
import app.link.mobile.AndroidUpdater
import app.link.mobile.ui.theme.LumaTheme
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun AndroidUpdatePanel() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val current by AndroidUpdateManager.state.collectAsStateWithLifecycle()
    val official = context.packageName == "app.link.mobile"
    val wifi by AndroidUpdateManager.wifiEnabled.collectAsStateWithLifecycle()
    val history by AndroidUpdateManager.history.collectAsStateWithLifecycle()
    var showHistory by remember { mutableStateOf(false) }
    val checked by AndroidUpdateManager.available.collectAsStateWithLifecycle()
    val release = AndroidUpdateManager.candidate(current, checked)
    val task = current.takeIf { release != null && it.appliesTo(release) }
    var checking by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    val version = remember { AndroidUpdater.currentVersionName(context) }
    val label = when (task?.phase) {
        AndroidUpdatePhase.READY -> "待安装"
        AndroidUpdatePhase.FAILED -> "更新未完成"
        AndroidUpdatePhase.DOWNLOADING -> listOfNotNull(
            "下载中 ${(task.fraction * 100).toInt()}%", task.eta,
        ).joinToString(" · ")
        AndroidUpdatePhase.WAITING_FOR_NETWORK, AndroidUpdatePhase.PREPARING,
        AndroidUpdatePhase.VERIFYING -> task.status
        else -> if (task != null && task.done > 0) "已暂停 · 已保留 ${formatUpdateBytes(task.done)}" else "发现新版本"
    }
    LumaInsetGroup(cornerRadius = 18.dp, containerColor = LumaTheme.palette.surface) {
        Column(Modifier.fillMaxWidth().animateContentSize(tween(160)).padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("应用更新 · $version", style = MaterialTheme.typography.titleMedium, color = LumaTheme.palette.textPrimary)
            if (release != null) {
                Text("${release.version} · $label", color = LumaTheme.palette.textSecondary)
                if (task != null && task.done > 0 && task.phase != AndroidUpdatePhase.READY) {
                    val progress by animateFloatAsState(task.fraction, tween(160), label = "更新进度")
                    LinearProgressIndicator(progress = { progress }, modifier = Modifier.fillMaxWidth())
                }
                OutlinedButton(onClick = { AndroidUpdateManager.requestOpenDialog() }, modifier = Modifier.fillMaxWidth()) {
                    Text(if (task?.phase == AndroidUpdatePhase.READY) "查看并安装" else "查看更新")
                }
            }
            Row(Modifier.fillMaxWidth(), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                Text("Wi-Fi 下预下载更新", Modifier.weight(1f), color = LumaTheme.palette.textPrimary)
                Switch(checked = official && wifi, enabled = official, onCheckedChange = { AndroidUpdateManager.setWifi(context, it) })
            }
            Text(if (official) "启动时在非计费 Wi-Fi 下准备新版，安装前由你确认。" else "预下载仅适用于可覆盖安装的正式包。",
                style = MaterialTheme.typography.bodySmall, color = LumaTheme.palette.textSecondary)
            if (history.isNotEmpty()) {
                TextButton(onClick = { showHistory = !showHistory }) {
                    Text(if (showHistory) "收起更新记录" else "更新记录")
                }
                if (showHistory) history.forEach { note ->
                    Text(note.version, style = MaterialTheme.typography.titleSmall, color = LumaTheme.palette.textPrimary)
                    Text(note.notes.ifBlank { "此版本没有本地更新说明。" },
                        style = MaterialTheme.typography.bodySmall, color = LumaTheme.palette.textSecondary)
                }
            }
            if (message.isNotBlank()) Text(message, color = LumaTheme.palette.textSecondary)
            if (!current.active) {
                TextButton(enabled = !checking, onClick = {
                    checking = true
                    message = ""
                    scope.launch {
                        try {
                            if (AndroidUpdateManager.checkManually(context) == null) message = "当前已是最新版本。"
                            else AndroidUpdateManager.requestOpenDialog()
                        } catch (cancel: CancellationException) {
                            throw cancel
                        } catch (error: Exception) {
                            message = error.message ?: "检查失败，请重试。"
                        } finally {
                            checking = false
                        }
                    }
                }) { Text(if (checking) "正在检查…" else "检查更新") }
            }
        }
    }
}

@Composable
internal fun UpdateWelcome(note: app.link.mobile.UpdateNote, onDone: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDone,
        title = { Text("已更新至 ${note.version}") },
        text = {
            Text(note.notes.ifBlank { "微光已升级。你可以在「应用更新」中查看本机更新记录。" },
                modifier = Modifier.verticalScroll(rememberScrollState()))
        },
        confirmButton = { Button(onClick = onDone) { Text("开始使用") } },
        containerColor = LumaTheme.palette.raised,
    )
}
