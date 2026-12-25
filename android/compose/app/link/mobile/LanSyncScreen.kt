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
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle

/**
 * Minimal Compose screen for zero-cloud LAN collaboration (v0.7).
 * State is hoisted to [LanSyncViewModel] so pairing survives rotation and tab switches.
 * Uses X25519 + HKDF key-confirmed pairing and pinned HTTPS/TLS when `fp` is provided.
 */
@Composable
internal fun LanSyncScreen(
    vm: LanSyncViewModel,
    onBack: () -> Unit,
) {
    val st by vm.state.collectAsStateWithLifecycle()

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
            Text("局域网协作（零云端 · TLS 钉扎）", style = MaterialTheme.typography.titleMedium)
            OutlinedButton(onClick = onBack) { Text("返回") }
        }

        Text(
            "采用一次性 X25519 + HKDF 密钥确认配对，并支持 SHA-256 证书指纹钉扎（HTTPS/TLS）；绝不上传 Cookie 或登录令牌。",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )

        Surface(tonalElevation = 1.dp, modifier = Modifier.fillMaxWidth()) {
            Text(
                st.statusText,
                modifier = Modifier.padding(12.dp),
                style = MaterialTheme.typography.bodyMedium,
            )
        }

        OutlinedTextField(
            value = st.pairingUri,
            onValueChange = vm::setPairingUri,
            label = { Text("配对 URI（可选：luma-lan://pair?...&fp=...）") },
            singleLine = true,
            enabled = !st.busy,
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedButton(
            enabled = !st.busy && st.pairingUri.isNotBlank(),
            onClick = vm::applyPairingUri,
            modifier = Modifier.fillMaxWidth(),
        ) { Text("解析配对 URI") }

        OutlinedTextField(
            value = st.host,
            onValueChange = vm::setHost,
            label = { Text("电脑内网 IP（如 192.168.1.10）") },
            singleLine = true,
            enabled = !st.busy,
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = st.portText,
            onValueChange = vm::setPortText,
            label = { Text("端口") },
            singleLine = true,
            enabled = !st.busy,
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = st.pairCode,
            onValueChange = vm::setPairCode,
            label = { Text("6 位一次性配对码") },
            singleLine = true,
            enabled = !st.busy,
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = st.tlsPin,
            onValueChange = vm::setTlsPin,
            label = { Text("TLS 证书指纹（64 位 SHA-256，真机必填）") },
            singleLine = true,
            enabled = !st.busy,
            modifier = Modifier.fillMaxWidth(),
        )

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Button(
                enabled = !st.busy && st.host.isNotEmpty() && st.portText.isNotEmpty() && st.pairCode.length == 6,
                onClick = vm::pair,
                modifier = Modifier.weight(1f),
            ) { Text("安全配对") }
            if (st.paired) {
                OutlinedButton(
                    enabled = !st.busy,
                    onClick = vm::disconnect,
                ) { Text("断开") }
            }
        }

        OutlinedTextField(
            value = st.handoffUrl,
            onValueChange = vm::setHandoffUrl,
            label = { Text("要发送到电脑的公开链接") },
            enabled = !st.busy && st.paired,
            modifier = Modifier.fillMaxWidth(),
        )

        Button(
            enabled = !st.busy && st.paired && st.handoffUrl.isNotBlank(),
            onClick = vm::sendHandoff,
            modifier = Modifier.fillMaxWidth(),
        ) { Text("发送到电脑预览") }
    }
}
