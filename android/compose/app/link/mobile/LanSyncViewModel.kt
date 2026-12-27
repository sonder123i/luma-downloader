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
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

internal data class LanFormatOption(
    val id: String = "",
    val label: String = "",
    val sizeBytes: Long = -1L,
    val url: String = "",
)

internal data class LanResolveResult(
    val sourceUrl: String = "",
    val title: String = "",
    val author: String = "",
    val durationSec: Int = 0,
    val coverUrl: String = "",
    val site: String = "",
    val formats: List<LanFormatOption> = emptyList(),
)

internal data class LanSyncUiState(
    val pairingUri: String = "",
    val host: String = "",
    val portText: String = "",
    val pairCode: String = "",
    val tlsPin: String = "",
    val handoffUrl: String = "",
    val resolveUrl: String = "",
    val resolveError: String = "",
    val resolving: Boolean = false,
    val resolveResult: LanResolveResult? = null,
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
    private val pairingClient = java.util.concurrent.atomic.AtomicReference<LanSync.Client?>()

    private val _state = MutableStateFlow(LanSyncUiState())
    val state: StateFlow<LanSyncUiState> = _state.asStateFlow()

    // Editing a destination revokes the previous route before the new address is displayed.
    // The old peer must never receive a request intended for another computer.
    private fun editDestination(change: (LanSyncUiState) -> LanSyncUiState) {
        val previous = _state.value
        if (previous.busy || change(previous) == previous) return
        if (previous.paired || activeClient != null) disconnect()
        _state.update(change)
    }

    fun setPairingUri(value: String) {
        editDestination { it.copy(pairingUri = value.trim(), pairCode = "") }
    }

    fun applyPairingUri() {
        if (_state.value.busy) return
        val raw = _state.value.pairingUri
        if (raw.isBlank()) {
            _state.update { it.copy(statusText = "请先粘贴 luma-lan://pair?... 配对 URI。") }
            return
        }
        try {
            val parsed = LanSync.parsePairingUri(raw)
            disconnect()
            _state.update {
                it.copy(
                    pairingUri = "",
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

    fun setHost(value: String) = editDestination { it.copy(host = value.trim(), pairingUri = "") }
    fun setPortText(value: String) = editDestination { it.copy(portText = value.filter(Char::isDigit).take(5), pairingUri = "") }
    fun setPairCode(value: String) = editDestination { it.copy(pairCode = value.filter(Char::isDigit).take(6), pairingUri = "") }
    fun setTlsPin(value: String) = editDestination { it.copy(tlsPin = value.trim().lowercase(), pairingUri = "") }
    fun setHandoffUrl(value: String) { _state.update { it.copy(handoffUrl = value) } }
    fun setResolveUrl(value: String) { _state.update { it.copy(resolveUrl = value, resolveResult = null, resolveError = "") } }

    private val resolveGeneration = java.util.concurrent.atomic.AtomicLong(0)

    override fun onCleared() {
        resolveGeneration.incrementAndGet()
        pairingClient.getAndSet(null)?.cancelActive()
        activeClient?.cancelActive()
        activeClient = null
        super.onCleared()
    }

    fun disconnect() {
        resolveGeneration.incrementAndGet()
        pairingClient.getAndSet(null)?.cancelActive()
        activeClient?.cancelActive()
        activeClient = null
        _state.update {
            it.copy(
                paired = false,
                pairingUri = "",
                handoffUrl = "",
                resolveUrl = "",
                tlsActive = false,
                pairCode = "",
                resolveResult = null,
                resolveError = "",
                resolving = false,
                busy = false,
                statusText = "已断开配对。",
            )
        }
    }

    fun discoverNearby() {
        if (_state.value.busy) return
        _state.update { it.copy(busy = true, statusText = "正在通过局域网组播发现微光桌面端…") }
        val generation = resolveGeneration.get()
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
            if (resolveGeneration.get() != generation) return@launch
            _state.update {
                val first = found.firstOrNull()?.takeIf { _ -> !it.paired && it.host.isBlank() && it.portText.isBlank() && it.tlsPin.isBlank() }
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
        if (_state.value.busy) return
        disconnect()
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
        if (snap.paired || activeClient != null) disconnect()
        val generation = resolveGeneration.incrementAndGet()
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
                    if (generation != resolveGeneration.get() || !pairingClient.compareAndSet(null, cli)) {
                        throw kotlinx.coroutines.CancellationException()
                    }
                    try {
                        if (generation != resolveGeneration.get() || !isActive) cli.cancelActive()
                        cli to cli.pairSecure(codeSnap)
                    } finally {
                        pairingClient.compareAndSet(cli, null)
                    }
                }
            }
            if (generation != resolveGeneration.get()) return@launch
            result.onSuccess { (cli, resp) ->
                if (resp.status == 200 && cli.sessionKeyHex.isNotEmpty()) {
                    activeClient = cli
                    val modeText = if (cli.isTlsEnabled) "HTTPS/TLS 指纹钉扎" else "本地回环 HTTP"
                    _state.update {
                        it.copy(
                            busy = false,
                            paired = true,
                            pairingUri = "",
                            resolveResult = null,
                            resolveError = "",
                            tlsActive = cli.isTlsEnabled,
                            pairCode = "",
                            statusText = "配对成功（X25519 + $modeText）。现在可以发送链接到电脑预览。",
                        )
                    }
                } else {
                    _state.update {
                        it.copy(
                            busy = false,
                            paired = false,
                            statusText = "配对未建立安全会话，请检查配对码及电脑端版本后重试。",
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
        if (snap.busy || !snap.paired) return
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
            if (activeClient !== cli) return@launch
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

    /** L07: ask the paired desktop engine to resolve a public link (sanitized metadata only). */
    fun resolve() {
        val snap = _state.value
        val cli = activeClient ?: return
        if (snap.busy || !snap.paired) return
        val clean = LanSync.sanitizeHandoffUrl(snap.resolveUrl)
        if (clean == null) {
            val reason = "仅支持公开 http/https 链接（拒绝内网地址、凭据与敏感参数）。"
            _state.update { it.copy(statusText = reason, resolveError = reason, resolveResult = null) }
            return
        }
        val myGen = resolveGeneration.incrementAndGet()
        val payload = JSONObject().put("url", clean).toString()
        _state.update {
            it.copy(
                busy = true,
                resolving = true,
                resolveResult = null,
                resolveError = "",
                statusText = "正在请电脑端解析链接…",
            )
        }
        viewModelScope.launch {
            fun stillCurrent(): Boolean = myGen == resolveGeneration.get() && activeClient === cli
            try {
                val result = withContext(Dispatchers.IO) {
                    runCatching { cli.sendResolveJson(payload) }
                }
                if (!stillCurrent() || !isActive) return@launch
                result.onSuccess { resp ->
                    val parsed = if (resp.status == 200) parseResolveResult(resp.body, clean) else null
                    if (resp.status == 200 && parsed != null) {
                        _state.update {
                            it.copy(
                                statusText = "电脑端解析完成：" + parsed.title.ifBlank { "未命名视频" },
                                resolveResult = parsed,
                            )
                        }
                    } else {
                        val code = runCatching { JSONObject(resp.body).optString("error") }.getOrDefault("")
                        _state.update {
                            it.copy(
                                statusText = "电脑端解析未完成，详情见下方错误提示",
                                resolveError = resolveErrorText(resp.status, code),
                                resolveResult = null,
                            )
                        }
                    }
                }.onFailure { err ->
                    if (!isActive || !stillCurrent()) return@launch
                    if (err is java.io.IOException && !stillCurrent()) return@onFailure
                    _state.update {
                        it.copy(
                            statusText = "电脑端解析未完成，详情见下方错误提示",
                            resolveError = LanSync.classifyResolveFailure(err),
                            resolveResult = null,
                        )
                    }
                }
            } finally {
                if (stillCurrent()) _state.update { it.copy(busy = false, resolving = false) }
            }
        }
    }

    /** Copy a validated public HTTPS direct link to the system clipboard. Never logs the URL. */
    fun copyDirectLink(rawUrl: String) {
        val result = _state.value.resolveResult ?: return
        viewModelScope.launch {
            val clean = withContext(Dispatchers.IO) { LanSync.safePublicHttpsDownloadUrl(rawUrl) }
            if (_state.value.resolveResult !== result) return@launch
            copyCheckedLink(clean)
        }
    }

    private fun copyCheckedLink(clean: String?) {
        if (clean == null) {
            _state.update { it.copy(statusText = "该直链未通过公开 HTTPS 安全校验，未复制。") }
            return
        }
        try {
            val cm = getApplication<android.app.Application>().getSystemService(android.content.ClipboardManager::class.java)
            cm?.setPrimaryClip(android.content.ClipData.newPlainText("Luma 直链", clean))
            _state.update { it.copy(statusText = "已复制直链到剪贴板。") }
        } catch (_: RuntimeException) {
            _state.update { it.copy(statusText = "复制失败，请重试或改用其他方式打开。") }
        }
    }

    /** L07: send the resolved public link to the desktop pending inbox for confirmation. */
    fun sendResolvedHandoff() {
        val snap = _state.value
        val cli = activeClient ?: return
        if (snap.busy || !snap.paired) return
        val clean = LanSync.sanitizeHandoffUrl(
            snap.resolveResult?.sourceUrl?.takeIf { it.isNotBlank() } ?: return
        )
        if (clean == null) {
            _state.update { it.copy(statusText = "仅支持公开 http/https 链接（拒绝内网地址、凭据与敏感参数）。") }
            return
        }
        val payload = JSONObject()
            .put("links", JSONArray().put(clean))
            .put("mode", "auto")
            .toString()
        _state.update { it.copy(busy = true, statusText = "正在把解析结果交给电脑下载…") }
        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) {
                runCatching { cli.sendHandoffJson(payload, null, null) }
            }
            if (activeClient !== cli) return@launch
            result.onSuccess { resp ->
                if (resp.status == 202) {
                    _state.update {
                        it.copy(busy = false, statusText = "已送达电脑待确认收件箱（不会自动下载）。")
                    }
                } else {
                    _state.update {
                        it.copy(busy = false, statusText = "发送失败（HTTP ${resp.status}），请检查配对是否已被撤销。")
                    }
                }
            }.onFailure { err ->
                _state.update {
                    it.copy(busy = false, statusText = "发送失败：${err.javaClass.simpleName}")
                }
            }
        }
    }

    private fun parseResolveResult(body: String, sourceUrl: String): LanResolveResult? {
        return try {
            val obj = JSONObject(body)
            if (!obj.optBoolean("ok", false)) return null
            val formats = ArrayList<LanFormatOption>()
            val arr = obj.optJSONArray("formats")
            if (arr != null) {
                for (i in 0 until arr.length()) {
                    val f = arr.optJSONObject(i) ?: continue
                    formats.add(
                        LanFormatOption(
                            id = f.optString("id"),
                            label = f.optString("label"),
                            sizeBytes = f.optLong("size_bytes", -1L),
                            url = f.optString("url"),
                        )
                    )
                }
            }
            LanResolveResult(
                sourceUrl = sourceUrl,
                title = obj.optString("title"),
                author = obj.optString("author"),
                durationSec = obj.optInt("duration_sec", 0),
                coverUrl = obj.optString("cover_url"),
                site = obj.optString("site"),
                formats = formats,
            )
        } catch (_: Exception) {
            null
        }
    }

    private fun resolveErrorText(status: Int, code: String): String {
        if (status == 401) return "配对可能已失效，请重新配对后再试。"
        return when (code) {
            "invalid_url" -> "链接无效：仅支持公开 http/https 地址（拒绝内网 IP、凭据与敏感参数）。"
            "unsupported_site" -> "电脑端暂不支持解析该站点。"
            "resolver_unavailable" -> "电脑端解析服务暂不可用，请确认电脑端已开启局域网协作。"
            "resolve_failed" -> "电脑端解析失败，请确认链接可公开访问后重试。"
            else -> "解析失败（HTTP $status），请检查配对状态或链接。"
        }
    }
}
