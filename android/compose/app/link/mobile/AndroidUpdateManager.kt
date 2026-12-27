package app.link.mobile

import android.content.Context
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.StatFs
import android.provider.Settings
import androidx.core.content.FileProvider
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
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
    private val _openRequests = MutableStateFlow(0)
    val openRequests: StateFlow<Int> = _openRequests.asStateFlow()

    private val transfer = AndroidUpdateTransfer()
    private val installScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val installing = AtomicBoolean(false)
    private val restoreLock = Any()
    @Volatile private var restored = false

    fun ensureRestored(context: Context) {
        if (restored) return
        synchronized(restoreLock) {
            if (restored) return
            val app = context.applicationContext
            val manifest = storedManifest(app)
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
                            status = "安装包已下载并通过校验。",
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

    fun restorableManifest(context: Context): AndroidUpdateManifest? {
        ensureRestored(context)
        return _state.value.manifest
    }

    fun start(context: Context, manifest: AndroidUpdateManifest) {
        val app = context.applicationContext
        ensureRestored(app)
        val current = _state.value
        if (current.active && current.appliesTo(manifest)) return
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
        prefs(app).edit().putString(KEY_MANIFEST, manifest.rawJson).commit()
        transfer.resetCancellation()
        _state.value = AndroidUpdateSnapshot(
            phase = AndroidUpdatePhase.PREPARING,
            manifest = manifest,
            total = manifest.size,
            status = "正在准备更新下载…",
        )
        AndroidUpdateService.start(app)
    }

    fun cancel(context: Context) {
        requestCancel()
        AndroidUpdateService.cancel(context.applicationContext)
    }

    fun requestCancel() {
        transfer.cancelAll()
        val current = _state.value
        if (current.active) {
            _state.value = current.copy(
                phase = AndroidUpdatePhase.IDLE,
                speedBps = 0,
                status = "已暂停，已下载的内容会保留。",
                error = "",
            )
        }
    }

    fun allowMetered() {
        NetGuard.get().allowMeteredForSession(true)
    }

    fun requestOpenDialog() {
        _openRequests.value += 1
    }

    fun onServiceStartDenied(message: String) {
        val current = _state.value
        _state.value = current.copy(
            phase = AndroidUpdatePhase.FAILED,
            speedBps = 0,
            status = "",
            error = message,
        )
    }

    suspend fun downloadCurrent(context: Context): AndroidUpdateSnapshot {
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
            if (file.isFile && file.length() == manifest.size && sha256(file) == manifest.sha256) {
                return ready(manifest)
            }
            if (file.exists() && file.length() != manifest.size) runCatching { file.delete() }
            val available = runCatching {
                StatFs(updateDir(app).absolutePath).availableBytes
            }.getOrDefault(Long.MAX_VALUE)
            val reserve = 32L * 1024L * 1024L
            if (available < manifest.size + reserve) {
                return failed(
                    "手机存储空间不足，至少还需要 ${formatStorage(manifest.size + reserve - available)} 空间。",
                    manifest,
                )
            }
            _state.value = AndroidUpdateSnapshot(
                phase = AndroidUpdatePhase.PREPARING,
                manifest = manifest,
                total = manifest.size,
                status = "正在选择更快的下载线路…",
            )

            awaitAllowedNetwork(app)
            val ranked = transfer.rankMirrors(mirrors, manifest.size)
            _state.value = _state.value.copy(
                phase = AndroidUpdatePhase.PREPARING,
                status = "正在连接更新服务…",
            )

            var waits = ArrayDeque(listOf(3_000L, 6_000L, 12_000L, 20_000L))
            while (true) {
                awaitAllowedNetwork(app)
                val before = transfer.inspect(part, meta, manifest.size, manifest.sha256).done
                try {
                    transfer.download(
                        manifest = manifest,
                        part = part,
                        meta = meta,
                        mirrors = ranked,
                        onProgress = { done, total, speed ->
                            _state.value = _state.value.copy(
                                phase = AndroidUpdatePhase.DOWNLOADING,
                                manifest = manifest,
                                done = done,
                                total = total,
                                speedBps = speed,
                                status = "",
                                error = "",
                            )
                        },
                        onStatus = { text ->
                            _state.value = _state.value.copy(status = text)
                        },
                    )
                    break
                } catch (exc: AndroidUpdateTransferException) {
                    val after = transfer.inspect(part, meta, manifest.size, manifest.sha256).done
                    if (after - before >= RETRY_PROGRESS_BYTES) {
                        waits = ArrayDeque(listOf(3_000L, 6_000L, 12_000L, 20_000L))
                    }
                    if (!exc.retryable || waits.isEmpty()) throw exc
                    val wait = waits.removeFirst()
                    val guard = NetGuard.get()
                    _state.value = _state.value.copy(
                        phase = if (!guard.isOnline() || guard.blocked()) {
                            AndroidUpdatePhase.WAITING_FOR_NETWORK
                        } else {
                            AndroidUpdatePhase.DOWNLOADING
                        },
                        manifest = manifest,
                        done = after,
                        speedBps = 0,
                        status = "网络中断，${wait / 1000} 秒后自动重试…",
                    )
                    delay(wait)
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
            if (sha256(part) != manifest.sha256) {
                runCatching { part.delete() }
                runCatching { meta.delete() }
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
            val current = _state.value
            _state.value = current.copy(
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

    fun install(context: Context) {
        val app = context.applicationContext
        ensureRestored(app)
        val snapshot = _state.value
        val manifest = snapshot.manifest ?: return
        if (snapshot.phase != AndroidUpdatePhase.READY) return
        if (!installing.compareAndSet(false, true)) return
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
                    val pm = app.packageManager
                    if (!pm.canRequestPackageInstalls()) {
                        prefs(app).edit()
                            .putLong(KEY_INSTALL_ASKED_AT, System.currentTimeMillis())
                            .commit()
                        val settings = Intent(
                            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:${app.packageName}"),
                        ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        if (runCatching { context.startActivity(settings) }.isFailure) {
                            prefs(app).edit().remove(KEY_INSTALL_ASKED_AT).apply()
                            launchInstaller(context, file)
                        }
                    } else {
                        launchInstaller(context, file)
                    }
                }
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
        prefs(app).edit().remove(KEY_INSTALL_ASKED_AT).apply()
        val returnedSoon = System.currentTimeMillis() - askedAt in 0..10 * 60_000L
        if (returnedSoon && _state.value.phase == AndroidUpdatePhase.READY &&
            app.packageManager.canRequestPackageInstalls()
        ) {
            install(context)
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
            val manifest = _state.value.manifest
            _state.value = AndroidUpdateSnapshot(
                phase = AndroidUpdatePhase.FAILED,
                manifest = manifest,
                total = manifest?.size ?: 0,
                error = "无法把安装包交给系统安装器，请重试。",
            )
            return
        }
        val intent = Intent(Intent.ACTION_VIEW)
            .setDataAndType(uri, "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        if (runCatching { context.startActivity(intent) }.isFailure) {
            val manifest = _state.value.manifest
            _state.value = AndroidUpdateSnapshot(
                phase = AndroidUpdatePhase.FAILED,
                manifest = manifest,
                total = manifest?.size ?: 0,
                error = "打不开系统安装器，请重试或改用浏览器下载。",
            )
        }
    }

    private fun packageProblem(context: Context, file: File): String {
        val pm = context.packageManager
        val flags = PackageManager.GET_SIGNING_CERTIFICATES
        val incoming = runCatching { pm.getPackageArchiveInfo(file.path, flags) }.getOrNull()
            ?: return "系统读不出下载的安装包，请重新下载。"
        val current = runCatching {
            pm.getPackageInfo(context.packageName, PackageManager.GET_SIGNING_CERTIFICATES)
        }.getOrNull() ?: return "无法读取当前应用信息，请稍后重试。"
        if (incoming.packageName != context.packageName || incoming.longVersionCode <= current.longVersionCode) {
            return "下载的安装包不是更新的版本，没有交给安装器。请重新检查更新。"
        }
        val mine = certificates(current)
        val its = certificates(incoming)
        if (mine.isNotEmpty() && its.isNotEmpty() && mine.none { it in its }) {
            return "当前安装的是签名不同的版本，系统不能直接覆盖。请先确认来源，再决定是否卸载后安装官方版。"
        }
        return ""
    }

    private fun certificates(info: PackageInfo): Set<String> {
        val signing = info.signingInfo ?: return emptySet()
        val signers = if (signing.hasMultipleSigners()) {
            signing.apkContentsSigners
        } else {
            signing.signingCertificateHistory
        }
        return signers.orEmpty().map { it.toCharsString() }.toSet()
    }

    private fun ready(manifest: AndroidUpdateManifest): AndroidUpdateSnapshot {
        val value = AndroidUpdateSnapshot(
            phase = AndroidUpdatePhase.READY,
            manifest = manifest,
            done = manifest.size,
            total = manifest.size,
            status = "安装包已下载并通过校验。",
        )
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
