package app.link.mobile

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.UUID

/**
 * Minimal Compose screen for zero-cloud LAN collaboration (v0.6).
 * Uses X25519 + HKDF key-confirmed pairing (never sends pairing code or
 * sessionKey on the wire) and strictly enforces RFC 1918 LAN / loopback IP.
 */
@Composable
internal fun LanSyncScreen(onBack: () -> Unit) {
    val scope = rememberCoroutineScope()
    var host by remember { mutableStateOf("") }
    var portText by remember { mutableStateOf("") }
    var pairCode by remember { mutableStateOf("") }
    var handoffUrl by remember { mutableStateOf("") }
    var statusText by remember { mutableStateOf("未配对。输入电脑端内网地址、端口和 6 位一次性配对码。") }
    var busy by remember { mutableStateOf(false) }
    var activeClient by remember { mutableStateOf<LanSync.Client?>(null) }
    val deviceId = remember { "and_" + UUID.randomUUID().toString().replace("-", "").take(12) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text("局域网协作（零云端）", style = MaterialTheme.typography.titleMedium)
            OutlinedButton(onClick = onBack) { Text("返回") }
        }

        Text(
            "采用一次性 X25519 + HKDF 密钥确认配对，会话密钥不会经网络明文发送；绝不上传 Cookie 或登录令牌。",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )

        Surface(tonalElevation = 1.dp, modifier = Modifier.fillMaxWidth()) {
            Text(
                statusText,
                modifier = Modifier.padding(12.dp),
                style = MaterialTheme.typography.bodyMedium,
            )
        }

        OutlinedTextField(
            value = host,
            onValueChange = { host = it.trim() },
            label = { Text("电脑内网 IP（如 192.168.1.10）") },
            singleLine = true,
            enabled = !busy,
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = portText,
            onValueChange = { portText = it.filter(Char::isDigit).take(5) },
            label = { Text("端口") },
            singleLine = true,
            enabled = !busy,
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = pairCode,
            onValueChange = { pairCode = it.filter(Char::isDigit).take(6) },
            label = { Text("6 位一次性配对码") },
            singleLine = true,
            enabled = !busy,
            modifier = Modifier.fillMaxWidth(),
        )

        Button(
            enabled = !busy && host.isNotEmpty() && portText.isNotEmpty() && pairCode.length == 6,
            onClick = {
                val port = portText.toIntOrNull()
                if (port == null || port !in 1..65535 || !LanSync.isLanIp(host)) {
                    statusText = "仅允许 RFC 1918 内网或回环 IP 及有效端口。"
                    return@Button
                }
                val hostSnap = host
                val codeSnap = pairCode
                busy = true
                statusText = "正在执行 X25519 安全配对…"
                scope.launch {
                    val result = withContext(Dispatchers.IO) {
                        runCatching {
                            val cli = LanSync.Client(hostSnap, port, deviceId, "Luma Android", "")
                            val r = cli.pairSecure(codeSnap)
                            cli to r
                        }
                    }
                    busy = false
                    result.onSuccess { (cli, resp) ->
                        if (resp.status == 200) {
                            activeClient = cli
                            pairCode = ""
                            statusText = "配对成功（X25519 密钥确认已完成）。现在可以发送链接到电脑预览。"
                        } else {
                            statusText = "配对未通过（HTTP ${resp.status}），请确认配对码未过期。"
                        }
                    }.onFailure { err ->
                        statusText = "连接失败：${err.javaClass.simpleName}"
                    }
                }
            },
            modifier = Modifier.fillMaxWidth(),
        ) { Text("安全配对") }

        OutlinedTextField(
            value = handoffUrl,
            onValueChange = { handoffUrl = it },
            label = { Text("要发送到电脑的公开链接") },
            enabled = !busy && activeClient != null,
            modifier = Modifier.fillMaxWidth(),
        )

        Button(
            enabled = !busy && activeClient != null && handoffUrl.isNotBlank(),
            onClick = {
                val clean = LanSync.sanitizeHandoffUrl(handoffUrl)
                if (clean == null) {
                    statusText = "仅支持公开 http/https 链接（拒绝内网地址、凭据与敏感参数）。"
                    return@Button
                }
                val cli = activeClient ?: return@Button
                busy = true
                statusText = "正在发送任务接力…"
                scope.launch {
                    val resp = withContext(Dispatchers.IO) {
                        runCatching {
                            val escaped = clean.replace("\\", "\\\\").replace("\"", "\\\"")
                            cli.sendHandoffJson("{\"links\":[\"$escaped\"],\"mode\":\"auto\"}", null, null)
                        }
                    }
                    busy = false
                    resp.onSuccess { r ->
                        if (r.status == 202) {
                            handoffUrl = ""
                            statusText = "已送达电脑待确认收件箱（不会自动下载）。"
                        } else {
                            statusText = "发送失败（HTTP ${r.status}），请检查配对是否已被撤销。"
                        }
                    }.onFailure { err ->
                        statusText = "发送失败：${err.javaClass.simpleName}"
                    }
                }
            },
            modifier = Modifier.fillMaxWidth(),
        ) { Text("发送到电脑预览") }
    }
}
