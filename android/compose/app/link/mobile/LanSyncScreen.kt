package app.link.mobile

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Computer
import androidx.compose.material.icons.rounded.WifiFind
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.link.mobile.ui.components.LumaHairline
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.components.LumaSectionHeader
import app.link.mobile.ui.components.LumaStatusPill
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme

/**
 * Zero-cloud LAN collaboration screen (v0.7).
 * State is hoisted to [LanSyncViewModel] so pairing survives rotation and tab switches.
 * Uses X25519 + HKDF key-confirmed pairing and pinned HTTPS/TLS when `fp` is provided.
 */
@Composable
internal fun LanSyncScreen(
    vm: LanSyncViewModel,
    onBack: () -> Unit,
) {
    val st by vm.state.collectAsStateWithLifecycle()
    val p = LumaTheme.palette
    val fieldColors = OutlinedTextFieldDefaults.colors(
        focusedContainerColor = p.surface,
        unfocusedContainerColor = p.surface,
        disabledContainerColor = p.surface.copy(alpha = 0.6f),
        focusedBorderColor = p.accent,
        unfocusedBorderColor = p.separator,
        disabledBorderColor = p.separator,
        focusedTextColor = p.textPrimary,
        unfocusedTextColor = p.textPrimary,
        focusedLabelColor = p.accent,
        unfocusedLabelColor = p.textSecondary,
        cursorColor = p.accent,
    )

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(p.bg)
            .verticalScroll(rememberScrollState())
            .padding(horizontal = LumaSpace.Lg, vertical = LumaSpace.Sm),
        verticalArrangement = Arrangement.spacedBy(LumaSpace.Md),
    ) {
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    "局域网协作",
                    style = MaterialTheme.typography.titleLarge,
                    color = p.textPrimary,
                )
                LumaStatusPill(
                    label = if (st.paired) "已配对" else if (st.busy) "连接中" else "未配对",
                    tint = if (st.paired) p.success else if (st.busy) p.accent else p.textMuted,
                )
            }
            Text(
                "零云端 X25519 + HKDF 密钥确认配对，支持 SHA-256 证书指纹钉扎；绝不上传 Cookie 或登录令牌。",
                style = MaterialTheme.typography.bodySmall,
                color = p.textSecondary,
            )
        }

        // Status card
        LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
            Text(
                st.statusText,
                modifier = Modifier.padding(LumaSpace.Lg),
                style = MaterialTheme.typography.bodyMedium,
                color = p.textPrimary,
            )
        }

        // L07: One-tap multicast discovery for nearby Luma desktop instances.
        Button(
            enabled = !st.busy,
            onClick = vm::discoverNearby,
            shape = CircleShape,
            colors = ButtonDefaults.buttonColors(
                containerColor = MaterialTheme.colorScheme.primary,
                contentColor = MaterialTheme.colorScheme.onPrimary,
            ),
            modifier = Modifier
                .fillMaxWidth()
                .defaultMinSize(minHeight = 48.dp),
        ) {
            if (st.busy) {
                CircularProgressIndicator(
                    strokeWidth = 2.dp,
                    color = MaterialTheme.colorScheme.onPrimary,
                    modifier = Modifier.size(16.dp),
                )
                Spacer(Modifier.width(8.dp))
                Text("正在搜索…")
            } else {
                Icon(Icons.Rounded.WifiFind, contentDescription = null, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(6.dp))
                Text("发现附近电脑")
            }
        }

        if (st.discoveredPeers.isNotEmpty()) {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                LumaSectionHeader("附近的电脑（点击填入）")
                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                    st.discoveredPeers.forEachIndexed { idx, peer ->
                        val selected = st.host == peer.ip && st.portText == peer.port.toString()
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable(enabled = !st.busy) { vm.selectDiscoveredPeer(peer) }
                                .padding(horizontal = LumaSpace.Lg, vertical = 14.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            Icon(
                                Icons.Rounded.Computer,
                                contentDescription = null,
                                tint = if (selected) p.accent else p.textSecondary,
                                modifier = Modifier.size(20.dp),
                            )
                            Column(
                                modifier = Modifier.weight(1f),
                                verticalArrangement = Arrangement.spacedBy(2.dp),
                            ) {
                                Text(
                                    peer.alias,
                                    style = MaterialTheme.typography.titleSmall,
                                    fontWeight = FontWeight.Medium,
                                    color = p.textPrimary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                                Text(
                                    "${peer.ip}:${peer.port}" + if (peer.fingerprint.isNotEmpty()) " · 指纹 ${peer.fingerprint.take(8)}" else "",
                                    style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                    color = p.textSecondary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                            if (selected) {
                                Icon(
                                    Icons.Rounded.Check,
                                    contentDescription = "已选中",
                                    tint = p.accent,
                                    modifier = Modifier.size(18.dp),
                                )
                            }
                        }
                        if (idx < st.discoveredPeers.lastIndex) {
                            LumaHairline(startIndent = 48.dp)
                        }
                    }
                }
            }
        }

        // Pairing URI quick import
        Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
            LumaSectionHeader("配对 URI（可选）")
            OutlinedTextField(
                value = st.pairingUri,
                onValueChange = vm::setPairingUri,
                label = { Text("luma-lan://pair?...&fp=...") },
                singleLine = true,
                enabled = !st.busy,
                shape = RoundedCornerShape(14.dp),
                colors = fieldColors,
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedButton(
                enabled = !st.busy && st.pairingUri.isNotBlank(),
                onClick = vm::applyPairingUri,
                shape = CircleShape,
                border = BorderStroke(0.5.dp, p.separator),
                modifier = Modifier
                    .fillMaxWidth()
                    .defaultMinSize(minHeight = 46.dp),
            ) {
                Text("解析配对 URI", color = if (!st.busy && st.pairingUri.isNotBlank()) p.textPrimary else p.textMuted)
            }
        }

        // Manual connection parameters
        Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
            LumaSectionHeader("手动连接信息")
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
            ) {
                OutlinedTextField(
                    value = st.host,
                    onValueChange = vm::setHost,
                    label = { Text("电脑内网 IP") },
                    singleLine = true,
                    enabled = !st.busy,
                    shape = RoundedCornerShape(14.dp),
                    colors = fieldColors,
                    modifier = Modifier.weight(1.7f),
                )
                OutlinedTextField(
                    value = st.portText,
                    onValueChange = vm::setPortText,
                    label = { Text("端口") },
                    singleLine = true,
                    enabled = !st.busy,
                    shape = RoundedCornerShape(14.dp),
                    colors = fieldColors,
                    modifier = Modifier.weight(1f),
                )
            }
            OutlinedTextField(
                value = st.pairCode,
                onValueChange = vm::setPairCode,
                label = { Text("6 位一次性配对码") },
                singleLine = true,
                enabled = !st.busy,
                shape = RoundedCornerShape(14.dp),
                colors = fieldColors,
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = st.tlsPin,
                onValueChange = vm::setTlsPin,
                label = { Text("TLS 证书指纹（64 位 SHA-256，真机必填）") },
                singleLine = true,
                enabled = !st.busy,
                shape = RoundedCornerShape(14.dp),
                colors = fieldColors,
                modifier = Modifier.fillMaxWidth(),
            )
        }

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
        ) {
            Button(
                enabled = !st.busy && st.host.isNotEmpty() && st.portText.isNotEmpty() && st.pairCode.length == 6,
                onClick = vm::pair,
                shape = CircleShape,
                colors = ButtonDefaults.buttonColors(
                    containerColor = MaterialTheme.colorScheme.primary,
                    contentColor = MaterialTheme.colorScheme.onPrimary,
                ),
                modifier = Modifier
                    .weight(1f)
                    .defaultMinSize(minHeight = 48.dp),
            ) { Text("安全配对") }
            if (st.paired) {
                OutlinedButton(
                    enabled = !st.busy,
                    onClick = vm::disconnect,
                    shape = CircleShape,
                    border = BorderStroke(0.5.dp, p.separator),
                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                ) { Text("断开", color = p.danger) }
            }
        }

        // Handoff URL section
        Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
            LumaSectionHeader("发送链接到电脑")
            OutlinedTextField(
                value = st.handoffUrl,
                onValueChange = vm::setHandoffUrl,
                label = { Text("公开链接（HTTPS）") },
                enabled = !st.busy && st.paired,
                shape = RoundedCornerShape(14.dp),
                colors = fieldColors,
                modifier = Modifier.fillMaxWidth(),
            )
            Button(
                enabled = !st.busy && st.paired && st.handoffUrl.isNotBlank(),
                onClick = vm::sendHandoff,
                shape = CircleShape,
                colors = ButtonDefaults.buttonColors(
                    containerColor = MaterialTheme.colorScheme.primary,
                    contentColor = MaterialTheme.colorScheme.onPrimary,
                ),
                modifier = Modifier
                    .fillMaxWidth()
                    .defaultMinSize(minHeight = 48.dp),
            ) { Text("发送到电脑预览") }
        }

        // Bottom breathing room above floating dock
        Spacer(Modifier.height(LumaSpace.Md))
    }
}
