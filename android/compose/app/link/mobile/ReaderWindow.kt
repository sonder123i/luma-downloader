package app.link.mobile

import kotlinx.coroutines.*
import java.io.Closeable

private val networkPages = Dispatchers.IO.limitedParallelism(2)
private val localPages = Dispatchers.IO.limitedParallelism(1)

// UI-thread-owned queue. A lazy item disappearing does not own the network request.
// Keep near pages alive through reversals, but cancel distant work after a jump.
internal class ReaderWindow(private val book: ReadingBook) : Closeable {
    private val chapters = mutableMapOf<Int, ChapterQueue>()
    private var closed = false

    private fun queue(at: Int): ChapterQueue {
        if (closed) throw CancellationException()
        return chapters.getOrPut(at) { ChapterQueue(book.chapters[at]) }
    }

    fun select(at: Int) {
        chapters.keys.filter { it != at }.forEach { chapters.remove(it)?.close() }
    }

    fun retain(center: Int) {
        chapters.keys.filter { kotlin.math.abs(it - center) > 1 }.forEach { chapters.remove(it)?.close() }
    }

    suspend fun pages(at: Int) = queue(at).pages()
    suspend fun image(at: Int, index: Int) = queue(at).visible(index)
    fun cached(at: Int, index: Int) = chapters[at]?.ready?.get(index)
    fun retry(at: Int, index: Int) { chapters[at]?.discard(index) }

    fun focus(at: Int, first: Int, last: Int) {
        chapters[at]?.focus(first, last)
    }

    suspend fun prefetch(at: Int, last: Int, count: Int) = plan(at, last, count, 2)

    suspend fun plan(at: Int, last: Int, count: Int, distance: Int) {
        try {
            // Do not compete with pages still being read.
            queue(at).image(last)
            for (i in last + 1..minOf(count - 1, last + distance)) queue(at).image(i)
            if (last >= count - distance && at < book.chapters.lastIndex) {
                val next = queue(at + 1)
                next.pages()
                next.image(0)
            }
        } catch (e: CancellationException) { throw e }
        catch (_: Exception) { /* A visible request retries failed speculation. */ }
    }

    override fun close() {
        closed = true
        chapters.values.forEach { it.close() }
        chapters.clear()
    }
}

private class ChapterQueue(private val chapter: ReadingChapter) : Closeable {
    private val workers = SupervisorJob()
    private val scope = CoroutineScope(workers + if (chapter.online) networkPages else localPages)
    private val token = ComicSource.CancelToken()
    private class Fetch(val cancel: ComicSource.CancelToken, val task: Deferred<Result<ReadingImage>>)
    private val requests = mutableMapOf<Int, Fetch>()
    val ready = mutableMapOf<Int, ReadingImage>()
    @Volatile private var opened: ReadingPages? = null
    private var opening: Deferred<Result<ReadingPages>>? = null

    suspend fun pages(): ReadingPages {
        opened?.let { return it }
        val task = opening ?: scope.async {
            runCatching { chapter.open(token).also { opened = it } }
        }.also { opening = it }
        val result = task.await()
        if (result.isFailure && opening === task) opening = null
        return result.getOrThrow()
    }

    private val waiting = mutableMapOf<Int, Int>()
    suspend fun visible(index: Int): ReadingImage {
        waiting[index] = (waiting[index] ?: 0) + 1
        try { return image(index) }
        finally {
            val left = waiting.getValue(index) - 1
            if (left == 0) waiting.remove(index) else waiting[index] = left
        }
    }

    suspend fun image(index: Int): ReadingImage {
        ready[index]?.let { return it }
        val data = pages()
        val job = requests.getOrPut(index) {
            val request = ComicSource.CancelToken()
            Fetch(request, scope.async { runCatching { data.load(index, request) } })
        }
        val result = job.task.await()
        if (requests[index] === job) {
            requests.remove(index)
            // Archive scratch files are managed by their own sliding window.
            if (chapter.online && result.isSuccess) ready[index] = result.getOrThrow()
        }
        return result.getOrThrow()
    }

    fun focus(first: Int, last: Int) {
        requests.keys.filter { it !in waiting && (it < first - 2 || it > last + 2) }.forEach(::discard)
        ready.keys.removeAll { it < first - 5 || it > last + 5 }
    }

    fun discard(index: Int) {
        val request = requests.remove(index) ?: return
        request.cancel.stop()
        request.task.cancel()
    }

    private fun ComicSource.CancelToken.stop() {
        beginCancel()?.let { Dispatchers.IO.dispatch(kotlin.coroutines.EmptyCoroutineContext, it) }
    }

    override fun close() {
        token.stop()
        requests.keys.toList().forEach(::discard)
        workers.cancel()
        // Join blocking I/O before closing its zip or releasing the download-cache lease.
        workers.invokeOnCompletion {
            opened?.let { data ->
                Dispatchers.IO.dispatch(kotlin.coroutines.EmptyCoroutineContext, Runnable { runCatching { data.close() } })
            }
        }
    }
}


// Based on page transitions only. Scroll start/stop on one page is not a speed sample.
internal class ReadingPace {
    private var previous = -1
    private var changedAt = 0L
    private var distance = 1

    fun observe(page: Int, now: Long, lean: Boolean): Int {
        if (page != previous) {
            val elapsed = now - changedAt
            distance = when {
                previous < 0 || page != previous + 1 || elapsed !in 1L..2800L -> 1
                elapsed < 750 -> minOf(4, distance + 1)
                else -> 2
            }
            previous = page
            changedAt = now
        }
        return distance.coerceAtMost(if (lean) 2 else 4)
    }
}
