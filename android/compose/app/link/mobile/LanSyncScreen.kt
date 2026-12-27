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
import androidx.compose.material.icons.rounded.Movie
import androidx.compose.material.icons.rounded.WifiFind
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.link.mobile.ui.components.LumaCoverImage
import app.link.mobile.ui.components.LumaHairline
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.components.LumaSectionHeader
import app.link.mobile.ui.components.LumaStatusPill
import app.link.mobile.ui.components.LumaTextField
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme
import java.util.Locale

/**
 * Zero-cloud LAN collaboration screen (v0.7).
 * State is hoisted to [LanSyncViewModel] so pairing survives rotation and tab switches.
 * Uses X25519 + HKDF key-confirmed pairing and pinned HTTPS/TLS when `fp` is provided.
 */
@Composable
internal fun LanSyncScreen(
    vm: LanSyncViewModel,
    onBack: () -> Unit,
    onAddLocalDownload: (String) -> Unit = {},
) {
    val st by vm.state.collectAsStateWithLifecycle()
    val pendingLinks by GeneralDownloadController.pendingLinks.collectAsStateWithLifecycle()
    val p = LumaTheme.palette

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(p.bg)
            .verticalScroll(rememberScrollState())
            .padding(start = LumaSpace.Lg, top = LumaSpace.Sm, end = LumaSpace.Lg, bottom = 148.dp),
        verticalArrangement = Arrangement.spacedBy(LumaSpace.Md),
    ) {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    "与电脑端安全配对，互传任务与记录",
                    style = MaterialTheme.typography.bodyMedium,
                    color = p.textPrimary,
                )
                LumaStatusPill(
                    label = if (st.paired) "已配对" else if (st.busy) "连接中" else "未配对",
                    tint = if (st.paired) p.success else if (st.busy) p.accent else p.textMuted,
                )
            }
            Text(
                "仅走局域网加密连接，不经云端、不上传 Cookie 或登录令牌。",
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
            LumaTextField(
                value = st.pairingUri,
                onValueChange = vm::setPairingUri,
                label = { Text("luma-lan://pair?...&fp=...") },
                singleLine = true,
                enabled = !st.busy,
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
                LumaTextField(
                    value = st.host,
                    onValueChange = vm::setHost,
                    label = { Text("电脑内网 IP") },
                    singleLine = true,
                    enabled = !st.busy,
                    modifier = Modifier.weight(1.7f),
                )
                LumaTextField(
                    value = st.portText,
                    onValueChange = vm::setPortText,
                    label = { Text("端口") },
                    singleLine = true,
                    enabled = !st.busy,
                    modifier = Modifier.weight(1f),
                )
            }
            LumaTextField(
                value = st.pairCode,
                onValueChange = vm::setPairCode,
                label = { Text("6 位一次性配对码") },
                singleLine = true,
                enabled = !st.busy,
                modifier = Modifier.fillMaxWidth(),
            )
            LumaTextField(
                value = st.tlsPin,
                onValueChange = vm::setTlsPin,
                label = { Text("TLS 证书指纹（64 位 SHA-256，真机必填）") },
                singleLine = true,
                enabled = !st.busy,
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
            LumaTextField(
                value = st.handoffUrl,
                onValueChange = vm::setHandoffUrl,
                label = { Text("公开链接（HTTPS）") },
                enabled = !st.busy && st.paired,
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

        // L07: Resolve any public link with the paired desktop Python engine.
        Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
            LumaSectionHeader("电脑辅助解析")
            Text(
                "将公开链接发送至已配对的电脑。支持的站点可预览画质，部分公开文件可加入本机下载。",
                style = MaterialTheme.typography.bodySmall,
                color = p.textSecondary,
            )
            LumaTextField(
                value = st.resolveUrl,
                onValueChange = vm::setResolveUrl,
                label = { Text("公开链接（抖音 / 快手 / 小红书 / YouTube / B站等）") },
                enabled = !st.busy && st.paired,
                modifier = Modifier.fillMaxWidth(),
            )
            Button(
                enabled = !st.busy && st.paired && st.resolveUrl.isNotBlank(),
                onClick = vm::resolve,
                shape = CircleShape,
                colors = ButtonDefaults.buttonColors(
                    containerColor = MaterialTheme.colorScheme.primary,
                    contentColor = MaterialTheme.colorScheme.onPrimary,
                ),
                modifier = Modifier
                    .fillMaxWidth()
                    .defaultMinSize(minHeight = 48.dp),
            ) {
                if (st.resolving) {
                    CircularProgressIndicator(
                        strokeWidth = 2.dp,
                        color = MaterialTheme.colorScheme.onPrimary,
                        modifier = Modifier.size(16.dp),
                    )
                    Spacer(Modifier.width(8.dp))
                    Text("电脑解析中…")
                } else {
                    Text("让电脑解析并预览")
                }
            }

            if (st.resolveError.isNotEmpty()) {
                Text(st.resolveError, color = p.danger, style = MaterialTheme.typography.bodySmall)
            }
            val result = st.resolveResult
            if (result != null) {
                LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(LumaSpace.Lg),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            LumaCoverImage(
                                url = result.coverUrl.takeIf { it.isNotBlank() },
                                contentDescription = "视频封面",
                                placeholderIcon = Icons.Rounded.Movie,
                                modifier = Modifier
                                    .width(112.dp)
                                    .height(63.dp)
                                    .clip(RoundedCornerShape(10.dp)),
                            )
                            Column(
                                modifier = Modifier.weight(1f),
                                verticalArrangement = Arrangement.spacedBy(3.dp),
                            ) {
                                Text(
                                    result.title.ifBlank { "未命名视频" },
                                    style = MaterialTheme.typography.titleSmall,
                                    fontWeight = FontWeight.SemiBold,
                                    color = p.textPrimary,
                                    maxLines = 2,
                                    overflow = TextOverflow.Ellipsis,
                                )
                                val metaBits = buildList {
                                    if (result.author.isNotBlank()) add(result.author)
                                    if (result.site.isNotBlank()) add(result.site)
                                    add(formatDuration(result.durationSec))
                                }
                                Text(
                                    metaBits.joinToString(" · "),
                                    style = MaterialTheme.typography.bodySmall,
                                    color = p.textSecondary,
                                    maxLines = 2,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                        }
                        if (result.formats.isNotEmpty()) {
                            LumaHairline()
                            result.formats.forEachIndexed { idx, fmt ->
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text(
                                        fmt.label.ifBlank { fmt.id },
                                        style = MaterialTheme.typography.bodyMedium,
                                        color = p.textPrimary,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                        modifier = Modifier.weight(1f),
                                    )
                                    Spacer(Modifier.width(8.dp))
                                    Text(
                                        formatSize(fmt.sizeBytes),
                                        style = MaterialTheme.typography.bodySmall.copy(
                                            fontFeatureSettings = "tnum",
                                        ),
                                        color = p.textSecondary,
                                    )
                                }
                                // DNS checks must not run during composition or reuse a previous format's URL.
                                val checked by produceState<Pair<String, String?>?>(null, fmt.url) {
                                    value = fmt.url to withContext(Dispatchers.IO) {
                                        LanSync.safePublicHttpsDownloadUrl(fmt.url)
                                    }
                                }
                                val safeUrl = checked?.takeIf { it.first == fmt.url }?.second
                                if (safeUrl != null) {
                                    val submitting = LanSync.directKey(safeUrl) in pendingLinks
                                    Row(
                                        modifier = Modifier.fillMaxWidth().padding(top = 4.dp, bottom = 4.dp),
                                        horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End),
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        OutlinedButton(
                                            enabled = !st.busy,
                                            onClick = { vm.copyDirectLink(safeUrl) },
                                            shape = CircleShape,
                                            border = BorderStroke(0.5.dp, p.separator),
                                            modifier = Modifier.defaultMinSize(minHeight = 46.dp),
                                        ) { Text("复制直链", style = MaterialTheme.typography.labelLarge) }
                                        Button(
                                            enabled = !st.busy && !submitting,
                                            onClick = { onAddLocalDownload(safeUrl) },
                                            shape = CircleShape,
                                            modifier = Modifier.defaultMinSize(minHeight = 46.dp),
                                        ) { Text(if (submitting) "提交中…" else "加入本机下载", style = MaterialTheme.typography.labelLarge) }
                                    }
                                }
                                if (idx < result.formats.lastIndex) {
                                    LumaHairline()
                                }
                            }
                        }
                    }
                }
                OutlinedButton(
                    enabled = !st.busy && st.paired,
                    onClick = vm::sendResolvedHandoff,
                    shape = CircleShape,
                    border = BorderStroke(0.5.dp, p.separator),
                    modifier = Modifier
                        .fillMaxWidth()
                        .defaultMinSize(minHeight = 46.dp),
                ) {
                    Text(
                        "交给电脑下载（进入待确认收件箱）",
                        color = if (!st.busy && st.paired) p.textPrimary else p.textMuted,
                    )
                }
            }
        }

        // Bottom breathing room above floating dock
        Spacer(Modifier.height(LumaSpace.Md))
    }
}

private fun formatDuration(sec: Int): String {
    if (sec <= 0) return "时长未知"
    val h = sec / 3600
    val m = (sec % 3600) / 60
    val s = sec % 60
    return if (h > 0) {
        String.format(Locale.US, "%d:%02d:%02d", h, m, s)
    } else {
        String.format(Locale.US, "%d:%02d", m, s)
    }
}

private fun formatSize(bytes: Long): String {
    if (bytes < 0) return "大小待定"
    if (bytes < 1024) return "$bytes B"
    val kb = bytes / 1024.0
    if (kb < 1024) return String.format(Locale.US, "%.1f KB", kb)
    val mb = kb / 1024.0
    if (mb < 1024) return String.format(Locale.US, "%.1f MB", mb)
    return String.format(Locale.US, "%.2f GB", mb / 1024.0)
}
