package app.link.mobile

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.foundation.layout.Row
import androidx.compose.ui.Alignment
import android.widget.Toast
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import app.link.mobile.ui.components.LumaHairline
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.components.LumaSectionHeader
import app.link.mobile.ui.components.AndroidUpdatePanel
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.launch
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme
import com.mikepenz.markdown.m3.Markdown
import com.mikepenz.markdown.m3.markdownTypography
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun AboutSheet(
    onDismiss: () -> Unit,
    darkTheme: Boolean? = null,
    onToggleDark: ((Boolean) -> Unit)? = null,
) {
    val context = LocalContext.current
    val p = LumaTheme.palette
    val guard = remember(context) { app.link.mobile.NetGuard.get().apply { attach(context) } }
    var guardMode by remember { mutableIntStateOf(when (app.link.mobile.NetGuard.readMode(context)) { "continue" -> 0; "ask" -> 1; else -> 2 }) }
    var sessionTick by remember { mutableIntStateOf(0) }
    androidx.compose.runtime.DisposableEffect(guard) {
        val listener: Runnable = Runnable { sessionTick++ }
        guard.addListener(listener)
        onDispose { guard.removeListener(listener) }
    }
    val modeIndex = guardMode
    val sessionAllowed = remember(sessionTick) { guard.isSessionAllowed() }
    val versionText = runCatching {
        val info = context.packageManager.getPackageInfo(context.packageName, 0)
        val vc = info.longVersionCode
        "版本 ${info.versionName}（versionCode $vc）\n包名 ${context.packageName}"
    }.getOrDefault("版本读取失败")

    val licenseText by produceState<String?>(initialValue = null) {
        value = withContext(Dispatchers.IO) {
            runCatching {
                context.assets.open("third_party_licenses.txt").bufferedReader(Charsets.UTF_8).use { it.readText() }
            }.getOrNull()
        }
    }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        containerColor = p.bg,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .padding(bottom = 24.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(LumaSpace.Md),
        ) {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("关于微光下载器", style = MaterialTheme.typography.headlineSmall, color = p.textPrimary)
                Text(versionText, style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"), color = p.textSecondary)
            }

            AndroidUpdatePanel()

            LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                Text(
                    "Android 10+ 伴生端（minSdk 29，Android 12+ 使用液态玻璃界面，Android 10–11 自动使用兼容界面）。安装包仅支持签名一致的版本覆盖升级；签名不同的安装包会被系统拒绝。卸载应用不会删除已保存到 Download/Link 的文件，但会清除应用内任务记录与未完成的私有断点。",
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textSecondary,
                    modifier = Modifier.padding(LumaSpace.Lg),
                )
            }

            if (darkTheme != null && onToggleDark != null) {
                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = LumaSpace.Lg, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("深色外观", style = MaterialTheme.typography.titleMedium, color = p.textPrimary)
                            Text(
                                if (darkTheme) "当前为深色模式" else "当前为浅色模式",
                                style = MaterialTheme.typography.bodySmall,
                                color = p.textSecondary,
                            )
                        }
                        Switch(checked = darkTheme, onCheckedChange = onToggleDark)
                    }
                }
            }

            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                LumaSectionHeader("流量保护")
                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                    Column(modifier = Modifier.padding(LumaSpace.Lg), verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
                        Text(
                            "移动数据与按流量计费的热点默认按所选模式保护下载。仅 Wi-Fi 模式会忽略计费热点，流量保护暂停的任务连回免费网络自动继续，手动暂停的不受影响。",
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textSecondary,
                        )
                        val modes = listOf(0 to "照常下载（含移动数据）", 1 to "移动数据时询问", 2 to "仅免费 Wi-Fi")
                        for ((idx, label) in modes) {
                            OutlinedButton(
                                onClick = {
                                    val m = when (idx) { 0 -> "continue"; 1 -> "ask"; else -> "wifi" }
                                    guard.setMode(context, m)
                                    guardMode = idx
                                },
                                shape = androidx.compose.foundation.shape.CircleShape,
                                modifier = Modifier.fillMaxWidth(),
                            ) { Text(if (modeIndex == idx) "✓ $label" else label, color = p.textPrimary) }
                        }
                        Text(guard.summaryText(), style = MaterialTheme.typography.bodySmall, color = p.textPrimary)
                        if (guard.mode() == "ask" && guard.isMetered() && !sessionAllowed) {
                            Button(
                                onClick = {
                                    guard.allowMeteredForSession(true)
                                    sessionTick++
                                    Toast.makeText(context, "已允许本次使用移动数据下载", Toast.LENGTH_SHORT).show()
                                },
                                shape = androidx.compose.foundation.shape.CircleShape,
                                modifier = Modifier.fillMaxWidth(),
                            ) { Text("本次允许使用移动数据下载") }
                        } else if (sessionAllowed && guard.mode() == "ask") {
                            OutlinedButton(
                                onClick = { guard.allowMeteredForSession(false); sessionTick++ },
                                shape = androidx.compose.foundation.shape.CircleShape,
                                modifier = Modifier.fillMaxWidth(),
                            ) { Text("取消本次流量允许") }
                        }
                    }
                }
            }

            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                LumaSectionHeader("播放与预览")
                val inAppPreview by app.link.mobile.LumaPreferences.inAppPreview(context).collectAsStateWithLifecycle(initialValue = true)
                val prefScope = rememberCoroutineScope()
                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(horizontal = LumaSpace.Lg, vertical = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("应用内预览音视频与图片", style = MaterialTheme.typography.bodyMedium, color = p.textPrimary)
                            Text(
                                "开启后使用内置 ExoPlayer 播放及 Coil 3 缩放看图（DataStore 持久化）",
                                style = MaterialTheme.typography.bodySmall,
                                color = p.textSecondary,
                            )
                        }
                        Switch(
                            checked = inAppPreview,
                            onCheckedChange = { enabled ->
                                prefScope.launch { app.link.mobile.LumaPreferences.setInAppPreview(context, enabled) }
                            },
                        )
                    }
                }
            }

            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                LumaSectionHeader("权限与隐私")
                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                    Column(modifier = Modifier.padding(LumaSpace.Lg), verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
                        Markdown(
                            content = """
- **网络**（`INTERNET` / `ACCESS_NETWORK_STATE`）：连接输入或分享的下载地址、解析公开视频、连接授权的 123 云盘令牌接口。
- **前台服务**（`FOREGROUND_SERVICE_DATA_SYNC`）：切后台或熄屏后继续执行队列。
- **通知**（`POST_NOTIFICATIONS`，Android 13+）：展示下载进度与完成提醒。
- **存储**：通过 MediaStore 写入 `Download/Link`，无需「所有文件访问」权限。

---

- 剪贴板仅在你主动点击时读写，不后台监听。
- 媒体账号授权按站点加密保存在本机，可在「账号与授权」中移除。
- 123 云盘令牌仅驻留会话内存，加密直链采用 Android Keystore AES-GCM。
- 无统计埋点、无数据外传，已关闭系统 `allowBackup`。
                            """.trimIndent(),
                            typography = markdownTypography(
                                text = MaterialTheme.typography.bodySmall.copy(color = p.textSecondary),
                                paragraph = MaterialTheme.typography.bodySmall.copy(color = p.textSecondary),
                                code = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace, color = p.textPrimary),
                            ),
                        )
                    }
                }
            }

            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                LumaSectionHeader("第三方许可正文（Apache 2.0）")
                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                    val text = licenseText
                    if (text == null) {
                        Text(
                            "正在读取内置许可正文…",
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textMuted,
                            modifier = Modifier.padding(LumaSpace.Lg),
                        )
                    } else {
                        SelectionContainer {
                            Text(
                                text,
                                style = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace),
                                color = p.textSecondary,
                                modifier = Modifier
                                    .padding(LumaSpace.Lg)
                                    .heightIn(max = 320.dp)
                                    .verticalScroll(rememberScrollState()),
                            )
                        }
                    }
                }
            }

            Spacer(Modifier.height(2.dp))
            TextButton(onClick = {
                context.startActivity(android.content.Intent(context, app.link.mobile.AccountsActivity::class.java))
            }, modifier = Modifier.fillMaxWidth()) { Text("账号与授权") }
            TextButton(onClick = onDismiss, modifier = Modifier.fillMaxWidth()) {
                Text("关闭", color = p.textPrimary)
            }
        }
    }
}
