package app.link.mobile

import android.os.SystemClock
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import okhttp3.Call
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.RandomAccessFile
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong
import kotlin.math.min

internal data class AndroidUpdateTransferSnapshot(
    val done: Long,
    val total: Long,
)

internal class AndroidUpdateTransferException(
    message: String,
    val retryable: Boolean,
    val needsFullStream: Boolean = false,
) : IOException(message)

/**
 * Update-only range transfer. It is deliberately independent from Luma's
 * media download engine: four bounded range workers share one checkpointed
 * APK, switch mirrors after a stall/failure, and resume from the bytes that
 * are already on disk. Final SHA-256 verification remains the authority.
 */
internal class AndroidUpdateTransfer {
    private data class Segment(
        val start: Long,
        var end: Long,
        var done: Long,
    )

    private val calls = ConcurrentHashMap.newKeySet<Call>()
    @Volatile private var cancelled = false

    private var wifiClient: OkHttpClient? = null
    private val client get() = wifiClient ?: defaultClient

    fun bindWifi(network: android.net.Network?) {
        wifiClient = network?.let {
            defaultClient.newBuilder()
                .socketFactory(it.socketFactory)
                .dns(object : okhttp3.Dns {
                    override fun lookup(hostname: String) = it.getAllByName(hostname).toList()
                })
                .connectionPool(okhttp3.ConnectionPool())
                .build()
        }
    }

    private val defaultClient by lazy {
        OkHttpClient.Builder()
            .followRedirects(true)
            .followSslRedirects(true)
            .retryOnConnectionFailure(true)
            .connectTimeout(8, TimeUnit.SECONDS)
            .readTimeout(25, TimeUnit.SECONDS)
            .writeTimeout(12, TimeUnit.SECONDS)
            .addNetworkInterceptor { chain ->
                if (!chain.request().url.isHttps) {
                    throw IOException("更新下载地址被降级为不安全的 HTTP")
                }
                chain.proceed(chain.request())
            }
            .build()
    }

    private val probeClient get() = client.newBuilder()
        .callTimeout(5, TimeUnit.SECONDS)
        .connectTimeout(3, TimeUnit.SECONDS)
        .readTimeout(4, TimeUnit.SECONDS)
        .build()

    fun resetCancellation() {
        cancelled = false
    }

    fun cancelAll() {
        cancelled = true
        calls.toList().forEach { it.cancel() }
    }

    fun fullStream(part: File, meta: File, manifest: AndroidUpdateManifest) {
        RandomAccessFile(part, "rw").use { it.setLength(manifest.size) }
        saveSegments(meta, manifest.size, manifest.sha256, listOf(Segment(0, manifest.size, 0)))
    }

    fun seed(base: File, part: File, meta: File, manifest: AndroidUpdateManifest): Long {
        val rows = manifest.delta.seed(base, part, manifest.size) { cancelled }
        val segments = rows.map { Segment(it[0], it[1], it[2]) }
        saveSegments(meta, manifest.size, manifest.sha256, segments)
        return segments.sumOf { it.done }
    }

    fun inspect(
        part: File,
        meta: File,
        expectedSize: Long,
        expectedSha256: String,
    ): AndroidUpdateTransferSnapshot {
        val segments = loadSegments(meta, expectedSize, expectedSha256)
            ?: return AndroidUpdateTransferSnapshot(0, expectedSize)
        if (!part.isFile || part.length() != expectedSize) return AndroidUpdateTransferSnapshot(0, expectedSize)
        return AndroidUpdateTransferSnapshot(segments.sumOf { it.done }, expectedSize)
    }

    suspend fun rankMirrors(
        mirrors: List<AndroidUpdateManifest.Mirror>,
        total: Long,
    ): List<AndroidUpdateManifest.Mirror> {
        if (mirrors.size <= 1) return mirrors
        val samples = coroutineScope {
            mirrors.mapIndexed { index, mirror ->
                async(Dispatchers.IO) { index to probe(mirror.url, total) }
            }.awaitAll()
        }
        return samples
            .sortedWith(compareByDescending<Pair<Int, Long>> { it.second }.thenBy { it.first })
            .map { mirrors[it.first] }
    }

    private fun probe(url: String, total: Long): Long {
        val sampleSize = min(total, 128L * 1024L).coerceAtLeast(1L)
        val request = Request.Builder()
            .url(url)
            .get()
            .header("Range", "bytes=0-${sampleSize - 1}")
            .header("Accept-Encoding", "identity")
            .header("Cache-Control", "no-cache")
            .header("User-Agent", "LumaDownloader-Android-Update")
            .build()
        val started = SystemClock.elapsedRealtimeNanos()
        val call = probeClient.newCall(request)
        calls += call
        return try {
            call.execute().use { response ->
                if (response.code != 206 && response.code != 200) return@use -1L
                val body = response.body
                val input = body.byteStream()
                val buffer = ByteArray(32 * 1024)
                var readTotal = 0L
                while (readTotal < sampleSize) {
                    val read = input.read(buffer, 0, min(buffer.size.toLong(), sampleSize - readTotal).toInt())
                    if (read < 0) break
                    readTotal += read
                }
                if (readTotal <= 0) return@use -1L
                val elapsed = (SystemClock.elapsedRealtimeNanos() - started).coerceAtLeast(1_000_000L)
                readTotal * 1_000_000_000L / elapsed
            }
        } catch (_: Exception) {
            -1L
        } finally {
            calls -= call
        }
    }

    suspend fun download(
        manifest: AndroidUpdateManifest,
        part: File,
        meta: File,
        mirrors: List<AndroidUpdateManifest.Mirror>,
        onProgress: (done: Long, total: Long, speedBps: Long) -> Unit,
        onStatus: (String) -> Unit,
    ) = withContext(Dispatchers.IO) {
        if (mirrors.isEmpty()) {
            throw AndroidUpdateTransferException("没有可用的下载线路。", retryable = false)
        }
        val total = manifest.size
        val segments = prepare(part, meta, total, manifest.sha256)
        val totalDone = AtomicLong(segments.sumOf { it.done })
        val stateLock = Any()
        val fileLock = Any()
        var lastPersist = SystemClock.elapsedRealtime()
        var lastReportedBytes = totalDone.get()
        var lastReportedAt = SystemClock.elapsedRealtime()
        var lastSpeed = 0L
        var sampleStarted = false
        var lastProgressEmitAt = 0L

        fun persist(forceFile: Boolean) {
            if (forceFile) {
                synchronized(fileLock) {
                    RandomAccessFile(part, "rw").use { it.fd.sync() }
                }
            }
            saveSegments(meta, total, manifest.sha256, segments)
        }

        RandomAccessFile(part, "rw").use { output ->
            output.setLength(total)
            try {
                coroutineScope {
                    segments.mapIndexed { index, segment ->
                        async(Dispatchers.IO) {
                            downloadSegment(
                                segment = segment,
                                mirrorOffset = index,
                                mirrors = mirrors,
                                manifest = manifest,
                                output = output,
                                fileLock = fileLock,
                                onSwitch = {
                                    synchronized(stateLock) {
                                        lastSpeed = 0L
                                        sampleStarted = false
                                        lastReportedAt = SystemClock.elapsedRealtime()
                                        lastReportedBytes = totalDone.get()
                                        onStatus("已切换下载线路")
                                    }
                                },
                                onChunk = { count ->
                                    synchronized(stateLock) {
                                        segment.done += count
                                        val done = totalDone.addAndGet(count.toLong())
                                        val now = SystemClock.elapsedRealtime()
                                        if (now - lastPersist >= 1500L) {
                                            lastPersist = now
                                            saveSegments(meta, total, manifest.sha256, segments)
                                        }
                                        // Start the speed clock on the first received byte so TLS/connect
                                        // latency does not produce absurdly low initial speeds and ETAs.
                                        if (!sampleStarted) {
                                            sampleStarted = true
                                            lastReportedAt = now
                                            lastReportedBytes = done
                                            lastProgressEmitAt = now
                                            onProgress(done, total, 0L)
                                            return@synchronized
                                        }
                                        val elapsed = now - lastReportedAt
                                        val delta = done - lastReportedBytes
                                        if ((lastSpeed == 0L && ((elapsed >= 800L && delta >= 8192L) || elapsed >= 1500L)) ||
                                            (lastSpeed > 0L && elapsed >= 500L)
                                        ) {
                                            val speed = if (elapsed > 0L) delta * 1000L / elapsed else 0L
                                            lastSpeed = if (lastSpeed == 0L) speed else (lastSpeed * 3 + speed) / 4
                                            lastReportedBytes = done
                                            lastReportedAt = now
                                            lastProgressEmitAt = now
                                            onProgress(done, total, lastSpeed)
                                        } else if (now - lastProgressEmitAt >= 500L) {
                                            lastProgressEmitAt = now
                                            onProgress(done, total, lastSpeed)
                                        }
                                    }
                                },
                            )
                        }
                    }.awaitAll()
                }
                persist(forceFile = true)
                onProgress(total, total, 0)
            } finally {
                try {
                    synchronized(fileLock) { output.fd.sync() }
                    synchronized(stateLock) { saveSegments(meta, total, manifest.sha256, segments) }
                } catch (_: Exception) {
                    // The final SHA check remains authoritative; preserve as much checkpoint state as possible.
                }
            }
        }
    }

    private suspend fun downloadSegment(
        segment: Segment,
        mirrorOffset: Int,
        mirrors: List<AndroidUpdateManifest.Mirror>,
        manifest: AndroidUpdateManifest,
        output: RandomAccessFile,
        fileLock: Any,
        onSwitch: () -> Unit,
        onChunk: (Int) -> Unit,
    ) {
        var cursor = mirrorOffset % mirrors.size
        var failures = 0
        var lastFailure: AndroidUpdateTransferException? = null
        while (segment.done < segment.end - segment.start) {
            currentCoroutineContext().ensureActive()
            if (cancelled) throw CancellationException("更新下载已取消")
            val before = segment.done
            val mirror = mirrors[cursor % mirrors.size]
            try {
                transferRange(segment, mirror.url, manifest, output, fileLock, onChunk)
                if (segment.done >= segment.end - segment.start) return
                throw AndroidUpdateTransferException("下载连接提前断开。", retryable = true)
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (exc: AndroidUpdateTransferException) {
                lastFailure = exc
            } catch (exc: IOException) {
                lastFailure = AndroidUpdateTransferException(
                    if (cancelled) "下载已取消。" else "网络连接中断。",
                    retryable = true,
                )
            }
            if (cancelled) throw CancellationException("更新下载已取消")
            if (segment.done > before) {
                failures = 0
            } else {
                failures++
            }
            if (failures >= mirrors.size * 2) {
                throw lastFailure
            }
            cursor++
            if (mirrors.size > 1) onSwitch()
        }
    }

    private suspend fun transferRange(
        segment: Segment,
        url: String,
        manifest: AndroidUpdateManifest,
        output: RandomAccessFile,
        fileLock: Any,
        onChunk: (Int) -> Unit,
    ) {
        val remaining = segment.end - segment.start - segment.done
        if (remaining <= 0) return
        val absoluteStart = segment.start + segment.done
        val absoluteEnd = segment.end - 1
        val request = Request.Builder()
            .url(url)
            .get()
            .header("Range", "bytes=$absoluteStart-$absoluteEnd")
            .header("Accept-Encoding", "identity")
            .header("Cache-Control", "no-cache")
            .header("User-Agent", "LumaDownloader-Android-Update")
            .build()
        val call = client.newCall(request)
        calls += call
        try {
            call.execute().use { response ->
                if (response.code == 206) {
                    val range = parseContentRange(response.header("Content-Range"))
                        ?: throw AndroidUpdateTransferException("下载服务返回了无效的断点信息。", false)
                    if (range[0] != absoluteStart || range[1] > absoluteEnd || range[2] != manifest.size) {
                        throw AndroidUpdateTransferException("下载服务返回的断点范围不一致。", false)
                    }
                } else if (response.code == 200 && absoluteStart == 0L && segment.end == manifest.size) {
                    // A single-stream fallback is safe only when this is the complete APK from byte zero.
                } else {
                    if (response.code == 200) throw AndroidUpdateTransferException("线路不支持分段下载。", false, needsFullStream = true)
                    val retryable = response.code == 408 || response.code == 429 || response.code in 500..599
                    throw AndroidUpdateTransferException(
                        when (response.code) {
                            401, 403 -> "下载线路拒绝访问（HTTP ${response.code}）。"
                            404, 410 -> "安装包暂时不存在（HTTP ${response.code}）。"
                            429 -> "下载线路繁忙（HTTP 429）。"
                            else -> "下载线路返回错误（HTTP ${response.code}）。"
                        },
                        retryable,
                    )
                }
                val encoding = response.header("Content-Encoding")
                if (!encoding.isNullOrBlank() && !encoding.equals("identity", ignoreCase = true)) {
                    throw AndroidUpdateTransferException("下载内容被压缩，无法安全续传。", false)
                }
                val input = response.body.byteStream()
                val buffer = ByteArray(64 * 1024)
                var left = remaining
                while (left > 0) {
                    currentCoroutineContext().ensureActive()
                    if (cancelled) throw CancellationException("更新下载已取消")
                    val read = input.read(buffer, 0, min(buffer.size.toLong(), left).toInt())
                    if (read < 0) break
                    if (read == 0) continue
                    synchronized(fileLock) {
                        output.seek(segment.start + segment.done)
                        output.write(buffer, 0, read)
                    }
                    onChunk(read)
                    left -= read
                }
            }
        } finally {
            calls -= call
        }
    }

    private fun prepare(
        part: File,
        meta: File,
        total: Long,
        sha256: String,
    ): List<Segment> {
        part.parentFile?.mkdirs()
        val restored = loadSegments(meta, total, sha256)
        if (restored != null && part.isFile && part.length() == total) return restored
        meta.delete()
        val count = if (total >= 8L * 1024L * 1024L) 4 else 1
        val segments = (0 until count).map { index ->
            val start = total * index / count
            val end = total * (index + 1) / count
            Segment(start, end, 0)
        }
        RandomAccessFile(part, "rw").use { it.setLength(total) }
        saveSegments(meta, total, sha256, segments)
        return segments
    }

    private fun loadSegments(
        meta: File,
        expectedTotal: Long,
        expectedSha256: String? = null,
    ): List<Segment>? {
        if (!meta.isFile || meta.length() > 64 * 1024) return null
        return try {
            val root = JSONObject(meta.readText(Charsets.UTF_8))
            if (root.optLong("total") != expectedTotal) return null
            if (expectedSha256 != null && root.optString("sha256") != expectedSha256) return null
            val array = root.getJSONArray("segments")
            if (array.length() !in 1..8) return null
            val result = ArrayList<Segment>(array.length())
            var cursor = 0L
            for (index in 0 until array.length()) {
                val row = array.getJSONArray(index)
                val start = row.getLong(0)
                val end = row.getLong(1)
                val done = row.getLong(2)
                if (start != cursor || end <= start || end > expectedTotal || done < 0 || done > end - start) {
                    return null
                }
                result += Segment(start, end, done)
                cursor = end
            }
            if (cursor != expectedTotal) null else result
        } catch (_: Exception) {
            null
        }
    }

    private fun saveSegments(
        meta: File,
        total: Long,
        sha256: String,
        segments: List<Segment>,
    ) {
        val root = JSONObject()
            .put("sha256", sha256)
            .put("total", total)
            .put(
                "segments",
                JSONArray().apply {
                    segments.forEach { segment ->
                        put(JSONArray().put(segment.start).put(segment.end).put(segment.done))
                    }
                },
            )
        val temp = File(meta.parentFile, meta.name + ".tmp")
        FileOutputStream(temp).use { stream ->
            stream.write(root.toString().toByteArray(Charsets.UTF_8))
            stream.fd.sync()
        }
        try {
            Files.move(
                temp.toPath(),
                meta.toPath(),
                StandardCopyOption.REPLACE_EXISTING,
                StandardCopyOption.ATOMIC_MOVE,
            )
        } catch (_: Exception) {
            Files.move(temp.toPath(), meta.toPath(), StandardCopyOption.REPLACE_EXISTING)
        } finally {
            try {
                Files.deleteIfExists(temp.toPath())
            } catch (_: IOException) {
                // A stale temp file is ignored and overwritten by the next checkpoint.
            }
        }
    }

    private fun parseContentRange(value: String?): LongArray? {
        val match = Regex("""bytes (\d+)-(\d+)/(\d+)""").matchEntire(value?.trim().orEmpty()) ?: return null
        return runCatching {
            val start = match.groupValues[1].toLong()
            val end = match.groupValues[2].toLong()
            val total = match.groupValues[3].toLong()
            if (start < 0 || end < start || total <= end) null else longArrayOf(start, end, total)
        }.getOrNull()
    }
}
