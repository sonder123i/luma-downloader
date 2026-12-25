package app.link.mobile

import android.app.Application
import android.content.Context
import android.net.wifi.WifiManager
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

internal data class LanSyncUiState(
    val pairingUri: String = "",
    val host: String = "",
    val portText: String = "",
    val pairCode: String = "",
    val tlsPin: String = "",
    val handoffUrl: String = "",
    val statusText: String = "未配对。可粘贴电脑端配对 URI（含 TLS 指纹），或手动填写内网地址、端口、配对码与指纹。",
    val busy: Boolean = false,
    val paired: Boolean = false,
    val tlsActive: Boolean = false,
    val discoveredPeers: List<LanSyncDiscovery.DiscoveredPeer> = emptyList(),
)

/**
 * Holds LAN collaboration pairing state across recompositions, tab switches, and
 * configuration changes (v0.7). Enforces pinned HTTPS/TLS when `fp` is provided
 * (required on Android with `usesCleartextTraffic="false"`).
 */
internal class LanSyncViewModel(app: Application) : AndroidViewModel(app) {
    private val deviceId: String = "and_" + UUID.randomUUID().toString().replace("-", "").take(12)
    private var activeClient: LanSync.Client? = null

    private val _state = MutableStateFlow(LanSyncUiState())
    val state: StateFlow<LanSyncUiState> = _state.asStateFlow()

    fun setPairingUri(value: String) {
        _state.update { it.copy(pairingUri = value.trim()) }
    }

    fun applyPairingUri() {
        val raw = _state.value.pairingUri
        if (raw.isBlank()) {
            _state.update { it.copy(statusText = "请先粘贴 luma-lan://pair?... 配对 URI。") }
            return
        }
        try {
            val parsed = LanSync.parsePairingUri(raw)
            _state.update {
                it.copy(
                    host = parsed.host,
                    portText = parsed.port.toString(),
                    pairCode = parsed.code,
                    tlsPin = parsed.tlsPinSha256,
                    statusText = if (parsed.tlsPinSha256.isNotEmpty()) {
                        "已解析配对信息（含 TLS 指纹钉扎），点击「安全配对」完成握手。"
                    } else {
                        "已解析配对信息（警告：不含 TLS 指纹，Android 默认禁止明文 HTTP）。"
                    },
                )
            }
        } catch (e: IllegalArgumentException) {
            _state.update { it.copy(statusText = "配对 URI 无效：${e.message ?: "格式错误"}") }
        }
    }

    fun setHost(value: String) { _state.update { it.copy(host = value.trim()) } }
    fun setPortText(value: String) { _state.update { it.copy(portText = value.filter(Char::isDigit).take(5)) } }
    fun setPairCode(value: String) { _state.update { it.copy(pairCode = value.filter(Char::isDigit).take(6)) } }
    fun setTlsPin(value: String) { _state.update { it.copy(tlsPin = value.trim().lowercase()) } }
    fun setHandoffUrl(value: String) { _state.update { it.copy(handoffUrl = value) } }

    fun disconnect() {
        activeClient = null
        _state.update {
            it.copy(
                paired = false,
                tlsActive = false,
                pairCode = "",
                statusText = "已断开配对。",
            )
        }
    }

    fun discoverNearby() {
        if (_state.value.busy) return
        _state.update { it.copy(busy = true, statusText = "正在通过局域网组播发现微光桌面端…") }
        val appCtx = getApplication<Application>().applicationContext
        val devIdSnap = deviceId
        viewModelScope.launch {
            val found = withContext(Dispatchers.IO) {
                val wifi = appCtx.getSystemService(Context.WIFI_SERVICE) as? WifiManager
                val lock = wifi?.createMulticastLock("luma-lan-discovery")?.apply {
                    setReferenceCounted(false)
                }
                try {
                    lock?.acquire()
                    LanSyncDiscovery.discoverOnce(
                        devIdSnap,
                        "Luma Android",
                        1500,
                        LanSyncDiscovery.DEFAULT_MULTICAST_GROUP,
                        LanSyncDiscovery.DEFAULT_DISCOVERY_PORT,
                    )
                } finally {
                    if (lock?.isHeld == true) {
                        runCatching { lock.release() }
                    }
                }
            }
            _state.update {
                val first = found.firstOrNull()
                it.copy(
                    busy = false,
                    discoveredPeers = found,
                    host = if (it.host.isBlank() && first != null) first.ip else it.host,
                    portText = if (it.portText.isBlank() && first != null) first.port.toString() else it.portText,
                    tlsPin = if (it.tlsPin.isBlank() && first != null) first.fingerprint else it.tlsPin,
                    statusText = if (found.isEmpty()) {
                        "未发现附近微光桌面端，可确认在同一 Wi-Fi 后重试或粘贴配对 URI。"
                    } else {
                        "已发现 ${found.size} 台微光桌面端，填入 6 位配对码后即可安全配对。"
                    },
                )
            }
        }
    }

    fun selectDiscoveredPeer(peer: LanSyncDiscovery.DiscoveredPeer) {
        _state.update {
            it.copy(
                host = peer.ip,
                portText = peer.port.toString(),
                tlsPin = peer.fingerprint,
                statusText = "已选择 ${peer.alias}（${peer.ip}:${peer.port}），请输入 6 位配对码。",
            )
        }
    }

    fun pair() {
        val snap = _state.value
        if (snap.busy) return
        val port = snap.portText.toIntOrNull()
        if (port == null || port !in 1..65535 || !LanSync.isLanIp(snap.host)) {
            _state.update { it.copy(statusText = "仅允许 RFC 1918 内网或回环 IP 及有效端口。") }
            return
        }
        if (snap.pairCode.length != 6) {
            _state.update { it.copy(statusText = "请输入 6 位一次性配对码。") }
            return
        }
        if (snap.tlsPin.isNotEmpty() && !LanSync.isValidTlsPin(snap.tlsPin)) {
            _state.update { it.copy(statusText = "TLS 指纹须为 64 位十六进制 SHA-256。") }
            return
        }
        val hostSnap = snap.host
        val codeSnap = snap.pairCode
        val pinSnap = snap.tlsPin
        _state.update { it.copy(busy = true, statusText = "正在执行 X25519 安全配对…") }

        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) {
                runCatching {
                    val cli = LanSync.Client(hostSnap, port, deviceId, "Luma Android", "", pinSnap)
                    val r = cli.pairSecure(codeSnap)
                    cli to r
                }
            }
            result.onSuccess { (cli, resp) ->
                if (resp.status == 200) {
                    activeClient = cli
                    val modeText = if (cli.isTlsEnabled) "HTTPS/TLS 指纹钉扎" else "本地回环 HTTP"
                    _state.update {
                        it.copy(
                            busy = false,
                            paired = true,
                            tlsActive = cli.isTlsEnabled,
                            pairCode = "",
                            statusText = "配对成功（X25519 + $modeText）。现在可以发送链接到电脑预览。",
                        )
                    }
                } else {
                    _state.update {
                        it.copy(
                            busy = false,
                            statusText = "配对未通过（HTTP ${resp.status}），请确认配对码未过期。",
                        )
                    }
                }
            }.onFailure { err ->
                _state.update {
                    it.copy(
                        busy = false,
                        statusText = "连接失败：${err.javaClass.simpleName}（请检查内网 IP、端口及 TLS 指纹）",
                    )
                }
            }
        }
    }

    fun sendHandoff() {
        val snap = _state.value
        val cli = activeClient ?: return
        if (snap.busy) return
        val clean = LanSync.sanitizeHandoffUrl(snap.handoffUrl)
        if (clean == null) {
            _state.update { it.copy(statusText = "仅支持公开 http/https 链接（拒绝内网地址、凭据与敏感参数）。") }
            return
        }
        val payload = JSONObject()
            .put("links", JSONArray().put(clean))
            .put("mode", "auto")
            .toString()

        _state.update { it.copy(busy = true, statusText = "正在发送任务接力…") }
        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) {
                runCatching { cli.sendHandoffJson(payload, null, null) }
            }
            result.onSuccess { resp ->
                if (resp.status == 202) {
                    _state.update {
                        it.copy(
                            busy = false,
                            handoffUrl = "",
                            statusText = "已送达电脑待确认收件箱（不会自动下载）。",
                        )
                    }
                } else {
                    _state.update {
                        it.copy(
                            busy = false,
                            statusText = "发送失败（HTTP ${resp.status}），请检查配对是否已被撤销。",
                        )
                    }
                }
            }.onFailure { err ->
                _state.update {
                    it.copy(
                        busy = false,
                        statusText = "发送失败：${err.javaClass.simpleName}",
                    )
                }
            }
        }
    }
}
