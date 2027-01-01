package app.link.mobile

import android.content.Context
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Network
import android.os.StatFs
import android.provider.Settings
import androidx.core.content.FileProvider
import androidx.core.content.edit
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.coroutines.resume

// Loaded by the Java queue, whose standalone JVM harness has no Android HTTP stack.
@androidx.annotation.Keep
internal class GeneralPinnedTransport : GeneralDownloadManager.Transport {
    override fun open(url: java.net.URL, network: Network?): java.net.HttpURLConnection {
        val target = okhttp3.Request.Builder().url(url.toExternalForm()).build().url
        if (!target.isHttps) throw RangeFile.Invalid()
        val host = target.host
        val answer = if (network == null) java.net.InetAddress.getAllByName(host) else network.getAllByName(host)
        val pins = GeneralFileTransfer.PinnedAddresses(host, answer)
        // A fresh pool prevents reuse/coalescing across networks and DNS generations.
        val client = okhttp3.OkHttpClient.Builder()
            .proxy(java.net.Proxy.NO_PROXY)
            .connectionPool(okhttp3.ConnectionPool(0, 1, java.util.concurrent.TimeUnit.SECONDS))
            .followRedirects(false)
            .followSslRedirects(false)
            .dns(object : okhttp3.Dns {
                override fun lookup(hostname: String) = pins.lookup(hostname)
            })
            .apply { if (network != null) socketFactory(network.socketFactory) }
            .connectTimeout(15, java.util.concurrent.TimeUnit.SECONDS)
            .readTimeout(30, java.util.concurrent.TimeUnit.SECONDS)
            .build()
        return object : java.net.HttpURLConnection(url) {
            @Volatile private var call: okhttp3.Call? = null
            @Volatile private var response: okhttp3.Response? = null
            @Volatile private var closed = false

            override fun connect() {
                if (closed) throw IOException("closed")
                if (connected) return
                val request = okhttp3.Request.Builder().url(target)
                requestProperties.forEach { (key, values) ->
                    values.forEach { request.addHeader(key, it) }
                }
                val pending = client.newCall(request.build())
                call = pending
                if (closed) throw IOException("closed")
                val result = pending.execute()
                response = result
                if (closed) {
                    result.close()
                    throw IOException("closed")
                }
                connected = true
            }

            override fun getResponseCode(): Int {
                connect()
                return response!!.code
            }
            override fun getHeaderField(name: String?): String? = name?.let { response?.header(it) }
            override fun getContentLengthLong() = response?.body?.contentLength() ?: -1L
            override fun getInputStream(): java.io.InputStream {
                connect()
                return response!!.body.byteStream()
            }
            override fun usingProxy() = false
            override fun disconnect() {
                closed = true
                call?.cancel()
                response?.close()
            }
        }
    }
}

internal enum class AndroidUpdatePhase {
    IDLE,
    PREPARING,
    WAITING_FOR_NETWORK,
    DOWNLOADING,
    VERIFYING,
    READY,
    FAILED,
}

internal data class AndroidUpdateSnapshot(
    val phase: AndroidUpdatePhase = AndroidUpdatePhase.IDLE,
    val manifest: AndroidUpdateManifest? = null,
    val done: Long = 0,
    val total: Long = 0,
    val speedBps: Long = 0,
    val status: String = "",
    val error: String = "",
) {
    val fraction: Float
        get() = if (total > 0) (done.toDouble() / total).toFloat().coerceIn(0f, 1f) else 0f

    val supportsDelta: Boolean get() = manifest?.delta != null

    val eta: String? get() = AndroidUpdatePolicy.eta(total, done, speedBps)

    val active: Boolean
        get() = phase == AndroidUpdatePhase.PREPARING ||
            phase == AndroidUpdatePhase.WAITING_FOR_NETWORK ||
            phase == AndroidUpdatePhase.DOWNLOADING ||
            phase == AndroidUpdatePhase.VERIFYING

    fun appliesTo(release: AndroidUpdateManifest): Boolean =
        manifest?.versionCode == release.versionCode && manifest.sha256 == release.sha256
}

/**
 * Owns the update lifecycle independently from Luma's download queue:
 * persistent partial APK, foreground service transfer, SHA-256 and package
 * identity checks, permission flow, and the Android package installer handoff.
 */
internal object AndroidUpdateManager {
    private const val PREFS = "lumaAndroidUpdate"
    private const val KEY_MANIFEST = "active_manifest"
    private const val KEY_INSTALL_ASKED_AT = "install_permission_asked_at"
    private const val RETRY_PROGRESS_BYTES = 256L * 1024L

    private val _state = MutableStateFlow(AndroidUpdateSnapshot())
    val state: StateFlow<AndroidUpdateSnapshot> = _state.asStateFlow()
    private val _dialog = MutableStateFlow<AndroidUpdateManifest?>(null)
    val dialog = _dialog.asStateFlow()
    private val _available = MutableStateFlow<AndroidUpdateManifest?>(null)
    val available = _available.asStateFlow()
    val pending = MutableStateFlow<AndroidUpdateManifest?>(null)
    val showBadge = MutableStateFlow(false)
    val tasksBusy = MutableStateFlow(true)
    val wifiEnabled = MutableStateFlow(false)
    val welcome = MutableStateFlow<UpdateNote?>(null)
    val history = MutableStateFlow<List<UpdateNote>>(emptyList())
    val notificationInstall = MutableStateFlow(false)
    private var automaticNetwork: Network? = null
    private var checkedOnStartup = false
    private var interacted = false

    suspend fun checkOnStartup(context: Context) {
        if (checkedOnStartup || interacted) return
        val checked = runCatching { AndroidUpdater.check(context) }.getOrNull()
        kotlinx.coroutines.currentCoroutineContext().ensureActive()
        checkedOnStartup = true
        if (interacted) return
        _available.value = checked
        val current = _state.value
        val candidate = candidate(current, checked) ?: return
        val settings = prefs(context)
        val remindAt = settings.getLong("later_" + candidate.versionCode, 0L)
        val paused = current.appliesTo(candidate) && current.phase == AndroidUpdatePhase.IDLE && current.done > 0
        if (AndroidUpdatePolicy.shouldPrompt(
                candidate.versionCode, candidate.forceUpdate,
                current.active || (paused && remindAt == 0L),
                settings.getInt("ignored_version", -1),
                remindAt,
                System.currentTimeMillis(),
            )
        ) {
            showBadge.value = true
            pending.value = candidate
        }
    }

    fun present(context: Context, release: AndroidUpdateManifest) {
        if (pending.value !== release || interacted) return
        pending.value = null
        if (!release.forceUpdate && wifiEnabled.value && !_state.value.appliesTo(release) &&
            wifiNetwork(context) != null && context.packageName == "app.link.mobile"
        ) {
            start(context, release, prefetch = true)
        } else {
            _dialog.value = release
        }
    }

    private fun wifiNetwork(context: Context): Network? {
        val cm = context.getSystemService(ConnectivityManager::class.java)
        val network = cm.activeNetwork ?: return null
        val caps = cm.getNetworkCapabilities(network) ?: return null
        return network.takeIf {
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) &&
                !caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) &&
                caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED) &&
                caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        }
    }

    fun setWifi(context: Context, enabled: Boolean) {
        wifiEnabled.value = enabled
        prefs(context).edit().putBoolean("wifi", enabled).apply()
        if (!enabled && automaticNetwork != null && _state.value.active) pause(context)
    }

    fun acknowledgeWelcome(context: Context) {
        prefs(context).edit().remove("welcome").apply()
        welcome.value = null
    }

    fun readyToken(context: Context): String {
        val token = java.util.UUID.randomUUID().toString()
        prefs(context).edit().putString("ready_token", token).apply()
        return token
    }

    fun openNotification(context: Context, token: String?) {
        val release = _state.value.manifest ?: return
        requestOpenDialog()
        if (_dialog.value?.sha256 != release.sha256) return
        if (token != null && token == prefs(context).getString("ready_token", null) &&
            _state.value.phase == AndroidUpdatePhase.READY
        ) {
            prefs(context).edit { remove("ready_token") }
            notificationInstall.value = true
        }
    }

    fun candidate(current: AndroidUpdateSnapshot, checked: AndroidUpdateManifest?): AndroidUpdateManifest? {
        val saved = current.manifest ?: return checked
        if (current.active || checked == null || saved.versionCode > checked.versionCode) return saved
        return checked
    }

    suspend fun checkManually(context: Context): AndroidUpdateManifest? {
        interacted = true
        pending.value = null
        val checked = AndroidUpdater.check(context)
        if (_dialog.value != null) return candidate(_state.value, _available.value)
        _available.value = checked
        return candidate(_state.value, checked)
    }

    fun requestOpenDialog() {
        interacted = true
        pending.value = null
        if (_dialog.value == null) _dialog.value = candidate(_state.value, _available.value)
    }

    fun dismiss(context: Context, manifest: AndroidUpdateManifest, ignore: Boolean = false) {
        interacted = true
        pending.value = null
        if (!manifest.forceUpdate && !_state.value.active) {
            prefs(context).edit {
                if (ignore) {
                    putInt("ignored_version", manifest.versionCode)
                } else {
                    if (prefs(context).getInt("ignored_version", -1) == manifest.versionCode) remove("ignored_version")
                    putLong("later_" + manifest.versionCode, System.currentTimeMillis() + 86_400_000L)
                }
            }
        }
        showBadge.value = !ignore && _state.value.active
        notificationInstall.value = false
        _dialog.value = null
    }

    private val transfer = AndroidUpdateTransfer()
    private val installScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val installing = AtomicBoolean(false)
    // Main-thread generation also covers a pause during package verification.
    private var foregroundSession = 0L

    fun onActivityPause() {
        notificationInstall.value = false
        foregroundSession++
    }
    private val restoreLock = Any()
    @Volatile private var restored = false

    fun ensureRestored(context: Context) {
        if (restored) return
        synchronized(restoreLock) {
            if (restored) return
            val app = context.applicationContext
            val settings = prefs(app)
            wifiEnabled.value = settings.getBoolean("wifi", false)
            val installed = AndroidUpdater.currentVersionCode(app)
            val savedRelease = storedManifest(app)
            val manifest = savedRelease?.takeIf { it.versionCode > installed }
            val journal = UpdateJournal(settings)
            history.value = journal.record(installed, AndroidUpdater.currentVersionName(app), savedRelease)
            welcome.value = history.value.firstOrNull { it.code == settings.getInt("welcome", -1) }
            if (savedRelease != null && manifest == null) {
                settings.edit { remove(KEY_MANIFEST).remove(KEY_INSTALL_ASKED_AT).remove("ready_token") }
            }
            journal.cleanup(updateDir(app), installed, savedRelease)
            showBadge.value = manifest != null && settings.getInt("ignored_version", -1) != manifest.versionCode &&
                settings.getLong("later_" + manifest.versionCode, 0L) <= System.currentTimeMillis()
            if (manifest != null) {
                val name = AndroidUpdater.downloadFileName(manifest)
                if (name == null) {
                    _state.value = AndroidUpdateSnapshot(
                        phase = AndroidUpdatePhase.FAILED,
                        manifest = manifest,
                        total = manifest.size,
                        error = "更新清单中的安装包名称无效，请稍后重新检查更新。",
                    )
                } else {
                    val file = updateFile(app, name)
                    val part = partFile(file)
                    val meta = metaFile(part)
                    val snapshot = when {
                        file.isFile && file.length() == manifest.size -> AndroidUpdateSnapshot(
                            phase = AndroidUpdatePhase.READY,
                            manifest = manifest,
                            done = manifest.size,
                            total = manifest.size,
                            status = "安装包已下载，安装前将重新校验。",
                        )
                        else -> {
                            val saved = transfer.inspect(part, meta, manifest.size, manifest.sha256)
                            AndroidUpdateSnapshot(
                                phase = AndroidUpdatePhase.IDLE,
                                manifest = manifest,
                                done = saved.done,
                                total = manifest.size,
                                status = if (saved.done > 0) "已保留上次的下载进度，可继续更新。" else "",
                            )
                        }
                    }
                    _state.value = snapshot
                }
            }
            restored = true
        }
    }

    fun start(context: Context, manifest: AndroidUpdateManifest, prefetch: Boolean = false) {
        val app = context.applicationContext
        ensureRestored(app)
        val current = _state.value
        if (installing.get()) return
        if (current.active) return
        if (AndroidUpdater.downloadFileName(manifest) == null) {
            _state.value = AndroidUpdateSnapshot(
                phase = AndroidUpdatePhase.FAILED,
                manifest = manifest,
                total = manifest.size,
                error = "更新清单中的安装包名称无效，请稍后重新检查更新。",
            )
            return
        }
        val network = if (prefetch) wifiNetwork(app) else null
        if (prefetch && network == null) {
            _dialog.value = manifest
            return
        }
        automaticNetwork = network
        transfer.bindWifi(network)
        UpdateJournal(prefs(app)).track(manifest)
        showBadge.value = true
        prefs(app).edit(commit = true) {
            remove("ready_token")
            putString(KEY_MANIFEST, manifest.rawJson)
            remove("later_" + manifest.versionCode)
        }
        transfer.resetCancellation()
        _state.value = AndroidUpdateSnapshot(
            phase = AndroidUpdatePhase.PREPARING,
            done = if (current.appliesTo(manifest)) current.done else 0L,
            manifest = manifest,
            total = manifest.size,
            status = "正在准备更新下载…",
        )
        try {
            AndroidUpdateService.start(app)
        } catch (_: RuntimeException) {
            onServiceStartDenied("无法启动更新服务，请回到前台重试。")
        }
    }

    fun pause(context: Context) {
        AndroidUpdateService.pause(context.applicationContext)
    }

    fun requestCancel() {
        transfer.cancelAll()
    }

    fun allowMetered() {
        NetGuard.get().allowMeteredForSession(true)
    }

    fun onServiceStartDenied(message: String) {
        automaticNetwork = null
        transfer.bindWifi(null)
        val current = _state.value
        _state.value = current.copy(
            phase = AndroidUpdatePhase.FAILED,
            speedBps = 0,
            status = "",
            error = message,
        )
    }

    suspend fun downloadCurrent(context: Context): AndroidUpdateSnapshot {
        val network = automaticNetwork
        val watcher = if (network == null) null else CoroutineScope(kotlinx.coroutines.currentCoroutineContext()).launch {
            while (true) {
                delay(750)
                if (network != wifiNetwork(context) || !wifiEnabled.value) {
                    if (_state.value.phase != AndroidUpdatePhase.VERIFYING) pause(context)
                    break
                }
            }
        }
        try {
            return downloadAttempt(context, false)
        } finally {
            watcher?.cancel()
            automaticNetwork = null
            transfer.bindWifi(null)
        }
    }

    private suspend fun downloadAttempt(context: Context, full: Boolean): AndroidUpdateSnapshot {
        val app = context.applicationContext
        ensureRestored(app)
        val manifest = _state.value.manifest ?: storedManifest(app)
            ?: return failed("更新信息已失效，请重新检查更新。")
        val name = AndroidUpdater.downloadFileName(manifest)
            ?: return failed("更新清单中的安装包名称无效，请重新检查更新。", manifest)
        val file = updateFile(app, name)
        val part = partFile(file)
        val meta = metaFile(part)
        val mirrors = AndroidUpdater.preferredMirrors(manifest)

        try {
            if (file.isFile && file.length() == manifest.size && withContext(Dispatchers.IO) { sha256(file) } == manifest.sha256) {
                return ready(manifest)
            }
            if (file.exists()) runCatching { file.delete() }.getOrNull()
            val available = runCatching {
                StatFs(updateDir(app).absolutePath).availableBytes
            }.getOrDefault(Long.MAX_VALUE)
            val reserve = 32L * 1024L * 1024L
            val retained = transfer.inspect(part, meta, manifest.size, manifest.sha256).done
            val required = manifest.size - retained + reserve
            if (available < required) {
                return failed(
                    "手机存储空间不足，至少还需要 ${formatStorage(required - available)} 空间。",
                    manifest,
                )
            }
            _state.value = AndroidUpdateSnapshot(
                phase = AndroidUpdatePhase.PREPARING,
                manifest = manifest,
                total = manifest.size,
                done = retained,
                status = "正在选择更快的下载线路…",
            )

            if (full) withContext(Dispatchers.IO) { transfer.fullStream(part, meta, manifest) }
            val delta = manifest.delta
            var reused = 0L
            if (!full && delta != null && retained == 0L) {
                _state.value = _state.value.copy(status = "正在检查可复用的安装包内容…")
                reused = withContext(Dispatchers.IO) {
                    val base = File(app.applicationInfo.sourceDir)
                    try {
                        if (sha256(base) == delta.baseSha) transfer.seed(base, part, meta, manifest) else 0L
                    } catch (_: IOException) { 0L }
                }
            }
            awaitAllowedNetwork(app)
            val ranked = transfer.rankMirrors(mirrors, manifest.size)
            _state.value = _state.value.copy(
                phase = AndroidUpdatePhase.PREPARING,
                done = if (full) 0L else maxOf(reused, retained),
                status = if (full) "正在改用完整安装包…" else "正在连接更新服务…",
            )

            var waits = ArrayDeque(listOf(3_000L, 6_000L, 12_000L, 20_000L))
            while (true) {
                awaitAllowedNetwork(app)
                val before = transfer.inspect(part, meta, manifest.size, manifest.sha256).done
                var routeStatus = if (reused > 0) "已复用 ${formatStorage(reused)}" else ""
                try {
                    transfer.download(
                        manifest = manifest,
                        part = part,
                        meta = meta,
                        mirrors = ranked,
                        onProgress = { done, total, speed ->
                            _state.update { previous ->
                                previous.copy(
                                    phase = AndroidUpdatePhase.DOWNLOADING,
                                    manifest = manifest,
                                    done = done,
                                    total = total,
                                    speedBps = speed,
                                    status = routeStatus,
                                    error = "",
                                )
                            }
                        },
                        onStatus = { text ->
                            routeStatus = text
                            _state.update { it.copy(status = text, speedBps = 0) }
                        },
                    )
                    break
                } catch (exc: AndroidUpdateTransferException) {
                    val after = transfer.inspect(part, meta, manifest.size, manifest.sha256).done
                    if (after - before >= RETRY_PROGRESS_BYTES) {
                        waits = ArrayDeque(listOf(3_000L, 6_000L, 12_000L, 20_000L))
                    }
                    if (!full && exc.needsFullStream) {
                        return downloadAttempt(app, true)
                    }
                    if (!exc.retryable || waits.isEmpty()) throw exc
                    val wait = waits.removeFirst()
                    val guard = NetGuard.get()
                    val startedOffline = !guard.isOnline() || guard.blocked()
                    var remainingMs = wait
                    while (remainingMs > 0L) {
                        val offline = !guard.isOnline() || guard.blocked()
                        if (startedOffline && !offline) break
                        val seconds = ((remainingMs + 999L) / 1000L).coerceAtLeast(1L)
                        _state.value = _state.value.copy(
                            phase = if (offline) {
                                AndroidUpdatePhase.WAITING_FOR_NETWORK
                            } else {
                                AndroidUpdatePhase.DOWNLOADING
                            },
                            manifest = manifest,
                            done = after,
                            speedBps = 0,
                            status = if (offline) "等待网络恢复…" else "网络中断，${seconds} 秒后自动重试…",
                        )
                        val step = minOf(1_000L, remainingMs)
                        delay(step)
                        remainingMs -= step
                    }
                }
            }

            _state.value = _state.value.copy(
                phase = AndroidUpdatePhase.VERIFYING,
                manifest = manifest,
                done = manifest.size,
                total = manifest.size,
                speedBps = 0,
                status = "正在核对安装包…",
            )
            if (withContext(Dispatchers.IO) { sha256(part) } != manifest.sha256) {
                runCatching { part.delete() }
                runCatching { meta.delete() }
                if (!full && delta != null) return downloadAttempt(app, true)
                throw AndroidUpdateTransferException(
                    "下载的安装包校验不通过，已删除。请重试，会从头下载。",
                    retryable = false,
                )
            }
            try {
                Files.move(
                    part.toPath(),
                    file.toPath(),
                    StandardCopyOption.REPLACE_EXISTING,
                    StandardCopyOption.ATOMIC_MOVE,
                )
            } catch (_: Exception) {
                Files.move(part.toPath(), file.toPath(), StandardCopyOption.REPLACE_EXISTING)
            }
            runCatching { meta.delete() }
            return ready(manifest)
        } catch (_: CancellationException) {
            val saved = transfer.inspect(part, meta, manifest.size, manifest.sha256)
            _state.value = _state.value.copy(
                done = saved.done,
                phase = AndroidUpdatePhase.IDLE,
                manifest = manifest,
                speedBps = 0,
                status = "已暂停，已下载的内容会保留。",
                error = "",
            )
            return _state.value
        } catch (exc: Exception) {
            return failed(
                exc.message?.takeIf { it.isNotBlank() }
                    ?: "更新下载未完成，请检查网络与存储后重试。",
                manifest,
            )
        }
    }

    fun install(context: Context, canOpen: () -> Boolean = { true }) {
        val app = context.applicationContext
        ensureRestored(app)
        val snapshot = _state.value
        val manifest = snapshot.manifest ?: return
        if (snapshot.phase != AndroidUpdatePhase.READY || tasksBusy.value) return
        if (!installing.compareAndSet(false, true)) return
        val session = foregroundSession
        installScope.launch {
            try {
                val name = AndroidUpdater.downloadFileName(manifest) ?: error("安装包名称无效。")
                val file = updateFile(app, name)
                if (!file.isFile || file.length() != manifest.size || sha256(file) != manifest.sha256) {
                    runCatching { file.delete() }
                    _state.value = AndroidUpdateSnapshot(
                        phase = AndroidUpdatePhase.FAILED,
                        manifest = manifest,
                        total = manifest.size,
                        error = "安装包不见了或者已经损坏，请重新下载。",
                    )
                    return@launch
                }
                val problem = packageProblem(app, file)
                if (problem.isNotEmpty()) {
                    _state.value = snapshot.copy(
                        phase = AndroidUpdatePhase.FAILED,
                        error = problem,
                        status = "",
                    )
                    return@launch
                }
                withContext(Dispatchers.Main.immediate) {
                    if (tasksBusy.value || session != foregroundSession || !canOpen() || _state.value !== snapshot) return@withContext
                    val pm = app.packageManager
                    if (!pm.canRequestPackageInstalls()) {
                        prefs(app).edit(commit = true) {
                            putLong(KEY_INSTALL_ASKED_AT, System.currentTimeMillis())
                        }
                        val settings = Intent(
                            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:${app.packageName}"),
                        ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        if (runCatching { context.startActivity(settings) }.isFailure) {
                            prefs(app).edit { remove(KEY_INSTALL_ASKED_AT) }
                            launchInstaller(context, file)
                        }
                    } else {
                        launchInstaller(context, file)
                    }
                }
            } catch (_: Exception) {
                failed("无法核对安装包，请重试。", manifest)
            } finally {
                installing.set(false)
            }
        }
    }

    fun onActivityResume(context: Context) {
        val app = context.applicationContext
        ensureRestored(app)
        val askedAt = prefs(app).getLong(KEY_INSTALL_ASKED_AT, 0L)
        if (askedAt <= 0L) return
        prefs(app).edit { remove(KEY_INSTALL_ASKED_AT) }
        if (_state.value.phase != AndroidUpdatePhase.READY) return
        val message = AndroidUpdatePolicy.permissionMessage(
            app.packageManager.canRequestPackageInstalls(), System.currentTimeMillis() - askedAt,
        )
        if (message == null) {
            requestOpenDialog()
            notificationInstall.value = true
        } else {
            _state.value = _state.value.copy(error = message)
        }
    }

    private suspend fun awaitAllowedNetwork(context: Context) {
        val guard = NetGuard.get().apply { attach(context) }
        while (!guard.isOnline() || guard.blocked()) {
            val current = _state.value
            val waitingText = when {
                !guard.isOnline() -> "等待网络恢复…"
                guard.mode() == "wifi" -> "已暂停，等连上 Wi-Fi 后自动继续…"
                else -> "移动数据已暂停，确认后继续下载…"
            }
            _state.value = current.copy(
                phase = AndroidUpdatePhase.WAITING_FOR_NETWORK,
                speedBps = 0,
                status = waitingText,
            )
            suspendCancellableCoroutine<Unit> { continuation ->
                lateinit var listener: Runnable
                fun ready(): Boolean = guard.isOnline() && !guard.blocked()
                listener = Runnable {
                    if (continuation.isActive && ready()) {
                        guard.removeListener(listener)
                        continuation.resume(Unit)
                    }
                }
                guard.addListener(listener)
                continuation.invokeOnCancellation { guard.removeListener(listener) }
                if (continuation.isActive && ready()) {
                    guard.removeListener(listener)
                    continuation.resume(Unit)
                }
            }
        }
    }

    private fun launchInstaller(context: Context, file: File) {
        val uri = try {
            FileProvider.getUriForFile(context, "${context.packageName}.update", file)
        } catch (exc: Exception) {
            _state.value = _state.value.copy(error = "安装包已保留，暂时无法打开。请重新启动微光后重试。")
            return
        }
        val intent = Intent(Intent.ACTION_VIEW)
            .setDataAndType(uri, "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        if (runCatching { context.startActivity(intent) }.isFailure) {
            _state.value = _state.value.copy(error = "安装包已保留。请确认系统安装器可用后重试。")
        }
    }

    private fun packageProblem(context: Context, file: File): String {
        val pm = context.packageManager
        var incomingLegacy: PackageInfo? = null
        val incoming = runCatching {
            pm.getPackageArchiveInfo(file.path, PackageManager.GET_SIGNING_CERTIFICATES)
        }.getOrNull() ?: runCatching {
            @Suppress("DEPRECATION")
            pm.getPackageArchiveInfo(file.path, PackageManager.GET_SIGNATURES)
        }.getOrNull()?.also { incomingLegacy = it }
            ?: return "系统读不出下载的安装包，请重新下载。"
        var currentLegacy: PackageInfo? = null
        val current = runCatching {
            pm.getPackageInfo(context.packageName, PackageManager.GET_SIGNING_CERTIFICATES)
        }.getOrNull() ?: runCatching {
            @Suppress("DEPRECATION")
            pm.getPackageInfo(context.packageName, PackageManager.GET_SIGNATURES)
        }.getOrNull()?.also { currentLegacy = it }
            ?: return "无法读取当前应用信息，请稍后重试。"
        if (incoming.packageName != context.packageName || incoming.longVersionCode <= current.longVersionCode ||
            incoming.longVersionCode != _state.value.manifest?.versionCode?.toLong()) {
            return "下载的安装包不是更新的版本，没有交给安装器。请重新检查更新。"
        }
        val installedSigners = readSignerInfo(current) {
            currentLegacy ?: runCatching {
                @Suppress("DEPRECATION")
                pm.getPackageInfo(context.packageName, PackageManager.GET_SIGNATURES)
            }.getOrNull()
        }
        val incomingSigners = readSignerInfo(incoming) {
            incomingLegacy ?: runCatching {
                @Suppress("DEPRECATION")
                pm.getPackageArchiveInfo(file.path, PackageManager.GET_SIGNATURES)
            }.getOrNull()
        }
        return when (AndroidUpdatePolicy.compareSigners(installedSigners, incomingSigners)) {
            AndroidUpdatePolicy.SignatureResult.MATCH -> ""
            AndroidUpdatePolicy.SignatureResult.MISMATCH ->
                "下载的安装包与当前应用签名不一致，已停止安装。请从当前版本的原渠道获取更新。"
            AndroidUpdatePolicy.SignatureResult.UNREADABLE ->
                "当前系统无法读取安装包签名信息，请改用系统浏览器下载并交由系统安装器校验安装。"
        }
    }

    // Separate GET_SIGNATURES fallback avoids API 29 ROMs failing or dropping fields when flags are OR'd.
    private fun readSignerInfo(
        primary: PackageInfo,
        loadLegacy: () -> PackageInfo?,
    ): AndroidUpdatePolicy.SignerInfo {
        val signing = primary.signingInfo
        val signers = signerDigests(signing?.apkContentsSigners)
        val history = signerDigests(signing?.signingCertificateHistory)
        val multiple = signing?.hasMultipleSigners() == true
        val legacy = if (signers.isEmpty()) {
            val fallback = loadLegacy()
            if (fallback != null &&
                fallback.packageName == primary.packageName &&
                fallback.longVersionCode == primary.longVersionCode
            ) {
                @Suppress("DEPRECATION")
                signerDigests(fallback.signatures)
            } else {
                emptyList()
            }
        } else {
            emptyList()
        }
        return AndroidUpdatePolicy.SignerInfo(signers, history, multiple, legacy)
    }

    private fun signerDigests(signatures: Array<android.content.pm.Signature>?): List<String> {
        if (signatures.isNullOrEmpty()) return emptyList()
        return signatures.mapNotNull { signature ->
            val bytes = signature?.toByteArray()
            if (bytes == null || bytes.isEmpty()) null else sha256Hex(bytes)
        }
    }

    private fun sha256Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") {
            String.format(java.util.Locale.ROOT, "%02x", it)
        }

    private fun ready(manifest: AndroidUpdateManifest): AndroidUpdateSnapshot {
        val value = AndroidUpdateSnapshot(
            phase = AndroidUpdatePhase.READY,
            manifest = manifest,
            done = manifest.size,
            total = manifest.size,
            status = "安装包已下载并通过校验。",
        )
        showBadge.value = true
        _state.value = value
        return value
    }

    private fun failed(
        message: String,
        manifest: AndroidUpdateManifest? = _state.value.manifest,
    ): AndroidUpdateSnapshot {
        val current = _state.value
        val value = AndroidUpdateSnapshot(
            phase = AndroidUpdatePhase.FAILED,
            manifest = manifest ?: current.manifest,
            done = current.done.coerceAtMost(current.total),
            total = manifest?.size ?: current.total,
            error = message,
        )
        _state.value = value
        return value
    }

    private fun storedManifest(context: Context): AndroidUpdateManifest? = runCatching {
        val raw = prefs(context).getString(KEY_MANIFEST, null) ?: return null
        AndroidUpdateManifest.parseVerified(raw)
    }.getOrNull()

    private fun prefs(context: Context) =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun updateDir(context: Context) = File(context.filesDir, "update")

    private fun updateFile(context: Context, name: String): File {
        val directory = updateDir(context)
        directory.mkdirs()
        return File(directory, name)
    }

    private fun partFile(file: File) = File(file.parentFile, file.name + ".part")

    private fun metaFile(part: File) = File(part.parentFile, part.name + ".json")

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(256 * 1024)
            while (true) {
                val read = input.read(buffer)
                if (read < 0) break
                digest.update(buffer, 0, read)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    private fun formatStorage(bytes: Long): String {
        val mb = (bytes + 1024 * 1024 - 1) / (1024 * 1024)
        return if (mb >= 1024) {
            String.format(java.util.Locale.ROOT, "%.1f GB", mb / 1024.0)
        } else {
            "$mb MB"
        }
    }
}
