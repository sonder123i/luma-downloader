package app.link.mobile

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.Request
import java.util.concurrent.TimeUnit

/**
 * Signed update discovery and the browser fallback used only after an
 * in-app update cannot continue. The normal path downloads, verifies and
 * hands the APK to Android's package installer through AndroidUpdateManager.
 */
internal object AndroidUpdater {
    private val manifestUrls = listOf(
        "https://pub-cc8d4c57db1e4b2b9e5ba601a1f96f1c.r2.dev/android/stable.json",
        "https://raw.githubusercontent.com/sonder123i/luma-downloader/main/android/update/stable.json",
        "https://cdn.jsdelivr.net/gh/sonder123i/luma-downloader@main/android/update/stable.json",
    )

    private val probeClient by lazy {
        LumaHttp.client.newBuilder()
            .callTimeout(3, TimeUnit.SECONDS)
            .connectTimeout(1500, TimeUnit.MILLISECONDS)
            .readTimeout(2500, TimeUnit.MILLISECONDS)
            .build()
    }

    suspend fun check(context: Context): AndroidUpdateManifest? = withContext(Dispatchers.IO) {
        var lastError: Exception? = null
        for (url in manifestUrls) {
            try {
                val response = LumaHttp.get(
                    url,
                    mapOf(
                        "Accept" to "application/json",
                        "User-Agent" to "LumaDownloader-Android/${currentVersionName(context)}",
                        "Cache-Control" to "no-cache",
                    ),
                    maxBytes = 256 * 1024,
                )
                if (response.code != 200) {
                    lastError = IllegalStateException("更新服务返回 ${response.code}")
                    continue
                }
                val manifest = AndroidUpdateManifest.parseVerified(
                    response.body.toString(Charsets.UTF_8),
                )
                return@withContext manifest.takeIf {
                    it.versionCode > currentVersionCode(context)
                }
            } catch (exc: Exception) {
                if (exc is kotlinx.coroutines.CancellationException) throw exc
                lastError = exc
            }
        }
        throw IllegalStateException(
            lastError?.message?.takeIf { it.startsWith("更新") }
                ?: "暂时无法连接更新服务，请检查网络后重试。",
            lastError,
        )
    }

    fun downloadFileName(manifest: AndroidUpdateManifest): String? {
        if (!manifest.version.matches(Regex("[0-9A-Za-z][0-9A-Za-z._-]{0,63}"))) return null
        val expected = "Luma-${manifest.version}.apk"
        val matches = manifest.mirrors.any { mirror ->
            runCatching {
                Uri.decode(Uri.parse(mirror.url).lastPathSegment.orEmpty()) == expected
            }.getOrDefault(false)
        }
        return expected.takeIf { matches }
    }

    fun preferredMirrors(manifest: AndroidUpdateManifest): List<AndroidUpdateManifest.Mirror> {
        val r2 = manifest.mirrors.filter { it.id == "r2" }
        val github = manifest.mirrors.filter { it.id == "github" }
        val others = manifest.mirrors.filter { it.id != "r2" && it.id != "github" }
        return r2 + github + others
    }

    suspend fun openInBrowser(
        context: Context,
        manifest: AndroidUpdateManifest,
    ): AndroidUpdateOpenResult {
        var reachable = false
        for (mirror in preferredMirrors(manifest)) {
            val available = withContext(Dispatchers.IO) { isReachable(mirror.url) }
            if (!available) continue
            reachable = true
            val opened = withContext(Dispatchers.Main.immediate) {
                openUri(context, mirror.url)
            }
            if (opened) return AndroidUpdateOpenResult.Opened
        }
        return if (reachable) {
            AndroidUpdateOpenResult.BrowserUnavailable
        } else {
            AndroidUpdateOpenResult.NetworkUnavailable
        }
    }

    private fun isReachable(url: String): Boolean {
        val uri = Uri.parse(url)
        if (uri.scheme != "https" || uri.host.isNullOrBlank()) return false
        return try {
            val request = Request.Builder()
                .url(url)
                .head()
                .header("Accept", "*/*")
                .header("Cache-Control", "no-cache")
                .build()
            probeClient.newCall(request).execute().use { response ->
                response.code in 200..399
            }
        } catch (_: Exception) {
            false
        }
    }

    private fun openUri(context: Context, url: String): Boolean {
        val uri = Uri.parse(url)
        if (uri.scheme != "https" || uri.host.isNullOrBlank()) return false
        return try {
            context.startActivity(
                Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            )
            true
        } catch (_: ActivityNotFoundException) {
            false
        } catch (_: SecurityException) {
            false
        }
    }

    fun currentVersionCode(context: Context): Int = runCatching {
        context.packageManager.getPackageInfo(context.packageName, 0).longVersionCode.toInt()
    }.getOrDefault(0)

    fun currentVersionName(context: Context): String = runCatching {
        context.packageManager.getPackageInfo(context.packageName, 0).versionName.orEmpty()
    }.getOrDefault("unknown")
}

internal enum class AndroidUpdateOpenResult {
    Opened,
    NetworkUnavailable,
    BrowserUnavailable,
}

internal fun AndroidUpdateOpenResult.failureMessage(): String = when (this) {
    AndroidUpdateOpenResult.Opened -> ""
    AndroidUpdateOpenResult.NetworkUnavailable ->
        "下载线路暂时不可用，请检查网络后重试。"
    AndroidUpdateOpenResult.BrowserUnavailable ->
        "未找到可用的系统浏览器，请安装或启用浏览器后重试。"
}
