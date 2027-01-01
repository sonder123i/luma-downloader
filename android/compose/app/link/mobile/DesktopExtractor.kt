package app.link.mobile

import android.content.Context
import android.system.Os
import java.io.File
import java.net.URI
import java.util.zip.ZipFile
import kotlinx.coroutines.*

/** The bundled desktop resolver only returns candidates. Network transfers stay in TransferService. */
internal object DesktopExtractor {
    // Eight video/audio pairs of up to 8192 UTF-16 units each, plus JSON escaping and metadata.
    private const val MAX_OUTPUT_CHARS = 1024 * 1024
    private val routes = listOf(
        Regex("""https://(?:(?:www|m)\.)?youtube\.com/(?:watch\?v=|shorts/)[\w-]{11}(?:[?&].*)?"""),
        Regex("""https://youtu\.be/[\w-]{11}(?:\?.*)?"""),
        Regex("""https://(?:www\.|player\.)?vimeo\.com/(?:video/)?[0-9]{1,15}(?:\?.*)?"""),
        Regex("""https://(?:www\.)?dailymotion\.com/video/[a-zA-Z0-9]+(?:[?_].*)?""")
    )
    fun supports(url: String) = BuildConfig.WEB_ENGINE && url.length <= 2048 && routes.any { it.matches(url) }

    @Synchronized private fun prepare(context: Context): File {
        val native = File(context.applicationInfo.nativeLibraryDir)
        val archive = File(native, "libpython.zip.so")
        val abi = when (native.name) {
            "arm64" -> "arm64-v8a"
            "arm" -> "armeabi-v7a"
            else -> native.name
        }
        check(abi in android.os.Build.SUPPORTED_ABIS)
        val root = File(context.noBackupFilesDir, "webRuntime-0181-ndk3-$abi")
        if (root.isDirectory) return root
        val staging = File(context.noBackupFilesDir, "webRuntime-0181-ndk3-$abi.part")
        if (staging.exists()) check(staging.deleteRecursively())
        check(staging.mkdir())
        val links = context.assets.open("$abi.links").bufferedReader().use { it.readLines().toSet() }
        ZipFile(archive).use { zip ->
            for (entry in zip.entries().asSequence()) {
                if (entry.isDirectory) continue
                val output = File(staging, entry.name)
                require(output.canonicalPath.startsWith(staging.canonicalPath + "/usr/"))
                output.parentFile?.mkdirs()
                zip.getInputStream(entry).use { input ->
                    if (entry.name in links) {
                        val target = input.bufferedReader().readText()
                        require(target.matches(Regex("""lib[\w.+-]+""")))
                        Os.symlink(target, output.path)
                    } else output.outputStream().use { input.copyTo(it) }
                }
            }
        }
        check(staging.renameTo(root))
        runCatching {
            val legacy = File(context.noBackupFilesDir, "webRuntime-0181-ndk2-$abi")
            if (legacy.exists()) legacy.deleteRecursively()
        }
        return root
    }

    private val lock = kotlinx.coroutines.sync.Mutex()
    suspend fun resolve(context: Context, url: String, policy: () -> Unit): List<WebStreams.Choice> {
        require(supports(url))
        return runExtractor(context, url, policy).map { row ->
            val item = row as Map<*, *>
            val height = (item["height"] as Number).toInt()
            val label = if (height > 0) "MP4 · " + height + "p" else "MP4"
            val audio = (item["audio"] as? String)?.let { WebStreams.safe(URI.create(it)) }
            WebStreams.Choice(WebStreams.safe(URI.create(item["url"] as String)),
                if (audio == null) label else "$label · 分轨合并", false, false, audio)
        }
    }

    private val playlistRoute = Regex("""https://(?:(?:www|m)\.)?youtube\.com/playlist\?list=(PL[A-Za-z0-9_-]{10,62})(?:&(?:si|feature)=[A-Za-z0-9_-]+)*""")
    fun playlistId(url: String) = if (BuildConfig.WEB_ENGINE && url.length <= 2048) playlistRoute.matchEntire(url)?.groupValues?.get(1) else null
    data class Entry(val id: String, val title: String)

    suspend fun playlist(context: Context, url: String, policy: () -> Unit): List<Entry> {
        val id = requireNotNull(playlistId(url))
        return runExtractor(context, "https://www.youtube.com/playlist?list=$id", policy).take(20).map { row ->
            val item = row as Map<*, *>
            val video = item["id"] as String
            require(video.matches(Regex("[A-Za-z0-9_-]{11}")))
            Entry(video, (item["title"] as String).take(120))
        }.distinctBy { it.id }
    }

    private suspend fun runExtractor(context: Context, url: String, policy: () -> Unit): List<*> {
        check(lock.tryLock())
        try {
            policy()
            val root = prepare(context)
            val native = File(context.applicationInfo.nativeLibraryDir)
            val script = File(root,"extractor.pyz")
            context.assets.open("extractor.pyz").use { src -> script.outputStream().use { src.copyTo(it) } }
            policy()
            val builder = ProcessBuilder(File(native,"libpython.so").path, "-B", "-s", script.path,
                File(native,"libqjs.so").path).directory(root).redirectError(File("/dev/null"))
            builder.environment().apply {
                put("LD_LIBRARY_PATH","$root/usr/lib")
                put("PYTHONHOME","$root/usr")
                put("SSL_CERT_FILE","$root/usr/etc/tls/cert.pem")
                put("HOME", root.path)
                put("TMPDIR", context.cacheDir.path)
            }
            val process = builder.start()
            val raw = try {
                process.outputStream.bufferedWriter().use { it.write(url + "\n") }
                withTimeoutOrNull(45000L) {
                    coroutineScope {
                        val data = async(Dispatchers.IO) {
                            process.inputStream.bufferedReader().use { reader ->
                                val buffer = CharArray(8192)
                                val output = StringBuilder()
                                while (true) {
                                    val count = reader.read(buffer)
                                    if (count < 0) break
                                    require(output.length + count <= MAX_OUTPUT_CHARS) { "解析器输出超出安全上限" }
                                    output.append(buffer, 0, count)
                                }
                                output.toString()
                            }
                        }
                        try {
                            while (process.isAlive) {
                                policy()
                                delay(200)
                            }
                            check(process.exitValue() == 0)
                            data.await()
                        } finally {
                            if (process.isAlive) process.destroyForcibly()
                        }
                    }
                } ?: error("timeout")
            } finally {
                if (process.isAlive) process.destroyForcibly()
            }
            policy()
            return MiniJson.parse(raw) as List<*>
        } finally { lock.unlock() }
    }
}
