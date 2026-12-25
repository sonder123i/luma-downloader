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
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.produceState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun AboutSheet(onDismiss: () -> Unit) {
    val context = LocalContext.current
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

    ModalBottomSheet(onDismissRequest = onDismiss) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .padding(bottom = 24.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Text("关于微光下载器", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            Text(versionText, style = MaterialTheme.typography.bodyMedium)
            Text(
                "Android 10+ 实验性伴生端。安装包仅支持签名一致的版本覆盖升级；签名不同的安装包会被系统拒绝。卸载应用不会删除已保存到 Download/Link 的文件，但会清除应用内任务记录与未完成的私有断点。",
                style = MaterialTheme.typography.bodySmall,
            )

            HorizontalDivider()
            Text("权限用途", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
            Text(
                "• 网络（INTERNET）与网络状态（ACCESS_NETWORK_STATE）：连接你输入或分享的下载地址、解析公开视频、连接你授权的 123 云盘令牌接口；「仅 Wi-Fi」开关按网络类型限制下载。\n" +
                    "• 前台服务与数据同步（FOREGROUND_SERVICE / FOREGROUND_SERVICE_DATA_SYNC）：切到后台或熄屏后继续执行下载队列并清理临时状态。\n" +
                    "• 通知（POST_NOTIFICATIONS，Android 13+）：展示前台下载进度与完成提醒；拒绝后仍可下载，但后台进度提醒受限。\n" +
                    "• 存储/媒体：Android 10+ 通过 MediaStore 写入 Download/Link，无需「所有文件访问」权限；系统文件选择器（SAF）仅读取你手动选择的文件。",
                style = MaterialTheme.typography.bodySmall,
            )

            HorizontalDivider()
            Text("隐私说明", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
            Text(
                "• 剪贴板：仅在你主动点击「粘贴并识别」或点「复制提取码」时读写剪贴板，不后台监听。\n" +
                    "• 凭据：123 云盘 Access Token 仅驻留当前会话内存，关闭弹窗或结束会话即清除，不写入日志；加密直链链接用 Android Keystore AES-GCM 加密保存，任务记录只存密文。\n" +
                    "• 数据外传：不收集统计埋点、不上传个人文件或账号信息。网络请求仅发往你指定或解析出的下载/接口服务器。\n" +
                    "• 备份：应用已关闭 allowBackup，应用私有数据不会随系统云备份外发。",
                style = MaterialTheme.typography.bodySmall,
            )

            HorizontalDivider()
            Text("第三方许可正文（Apache License 2.0）", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
            val text = licenseText
            if (text == null) {
                Text("正在读取内置许可正文…", style = MaterialTheme.typography.bodySmall)
            } else {
                SelectionContainer {
                    Text(
                        text,
                        style = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace),
                        modifier = Modifier
                            .heightIn(max = 360.dp)
                            .verticalScroll(rememberScrollState()),
                    )
                }
            }
            Spacer(Modifier.height(4.dp))
            TextButton(onClick = onDismiss, modifier = Modifier.fillMaxWidth()) { Text("关闭") }
        }
    }
}
