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
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun AboutSheet(onDismiss: () -> Unit) {
    val context = LocalContext.current
    val p = LumaTheme.palette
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

            LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                Text(
                    "Android 10+ 实验性伴生端。安装包仅支持签名一致的版本覆盖升级；签名不同的安装包会被系统拒绝。卸载应用不会删除已保存到 Download/Link 的文件，但会清除应用内任务记录与未完成的私有断点。",
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textSecondary,
                    modifier = Modifier.padding(LumaSpace.Lg),
                )
            }

            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                LumaSectionHeader("权限与隐私")
                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                    Column(modifier = Modifier.padding(LumaSpace.Lg), verticalArrangement = Arrangement.spacedBy(LumaSpace.Md)) {
                        Text(
                            "• 网络（INTERNET / ACCESS_NETWORK_STATE）：连接你输入或分享的下载地址、解析公开视频、连接授权的 123 云盘令牌接口。\n" +
                                "• 前台服务（FOREGROUND_SERVICE_DATA_SYNC）：切后台或熄屏后继续执行队列。\n" +
                                "• 通知（POST_NOTIFICATIONS，Android 13+）：展示下载进度与完成提醒。\n" +
                                "• 存储：通过 MediaStore 写入 Download/Link，无需「所有文件访问」权限。",
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textSecondary,
                        )
                        LumaHairline()
                        Text(
                            "• 剪贴板仅在你主动点击时读写，不后台监听。\n" +
                                "• 123 云盘令牌仅驻留会话内存；加密直链采用 Android Keystore AES-GCM。\n" +
                                "• 无统计埋点、无数据外传，已关闭系统 allowBackup。",
                            style = MaterialTheme.typography.bodySmall,
                            color = p.textSecondary,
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
            TextButton(onClick = onDismiss, modifier = Modifier.fillMaxWidth()) {
                Text("关闭", color = p.textPrimary)
            }
        }
    }
}
