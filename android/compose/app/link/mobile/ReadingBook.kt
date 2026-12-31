package app.link.mobile

import android.content.Context
import android.graphics.BitmapFactory
import android.net.Uri
import java.io.Closeable
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.util.Locale
import java.util.zip.ZipFile

internal fun readingId(value: String) = MessageDigest.getInstance("SHA-256")
    .digest(value.toByteArray()).take(16).joinToString("") { "%02x".format(it) }

internal data class ReadingBook(
    val id: String, val title: String, val chapters: List<ReadingChapter>,
    val initial: Int = 0, val resume: Boolean = true,
)

internal class ReadingChapter(
    val key: String, val title: String, val online: Boolean = false, val open: (ComicSource.CancelToken) -> ReadingPages,
)

internal data class ReadingImage(val file: File, val width: Int, val height: Int)

internal class ReadingPages(
    val count: Int, val release: () -> Unit = {},
    val load: (Int, ComicSource.CancelToken) -> ReadingImage,
) : Closeable {
    init { require(count > 0) }
    override fun close() = release()
}

private fun image(file: File): ReadingImage {
    require(file.length() in 1..(40L shl 20))
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeFile(file.path, bounds)
    val w = bounds.outWidth
    val h = bounds.outHeight
    require(w > 0 && h > 0 && w.toLong() * h <= 50_000_000L)
    require(bounds.outMimeType in setOf("image/jpeg", "image/png", "image/webp"))
    return ReadingImage(file, w, h)
}

// File verification reads the compressed image into memory. Do not overlap these allocations.
private val verificationLock = Any()

internal fun openReadingChapter(
    context: Context, book: ComicPlan.Work, chapter: ComicPlan.Chapter,
    source: ComicSource?, token: ComicSource.CancelToken,
): ReadingPages {
    if (source == null) return ReadingPages(chapter.pages.size) { i, _ -> image(File(chapter.pages[i].filePath)) }
    val specs = source.getPages(book.workId, chapter.groupId, chapter.chapterId, token)
    val key = ComicDownloadJob.chapterFingerprint(source, book, chapter.groupId, chapter.chapterId, specs)
    val dir = ComicDownloadJob.openReadingCache(File(context.filesDir, "comic-cache"), key)
    return ReadingPages(specs.size, { ComicDownloadJob.closeReadingCache(dir) }) { i, cancel ->
        val spec = specs[i]
        val stem = String.format(Locale.ROOT, "%04d", spec.ordinal)
        val cached = listOf(".jpg", ".webp", ".png").map { File(dir, stem + it) }
            .firstNotNullOfOrNull { file ->
                if (!file.isFile) return@firstNotNullOfOrNull null
                runCatching {
                    if (file.extension == "webp") synchronized(verificationLock) {
                        require(ComicImage.inspectWithWebp(file, 50_000_000L).ext == ".webp")
                    }
                    image(file)
                }.getOrNull()
            }
        if (cached != null) return@ReadingPages cached
        check(ComicResourceBudget.acquirePagePermit(cancel::isCancelled))
        try {
            val tmp = File.createTempFile(".read-", ".part", dir)
            try {
                source.fetchPageToFile(spec, tmp, cancel)
                cancel.check()
                val page = image(tmp)
                val ext = synchronized(verificationLock) {
                    cancel.check()
                    ComicImage.inspectWithWebp(tmp, 50_000_000L).ext
                }
                val target = File(dir, stem + ext)
                Files.move(tmp.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING)
                page.copy(file = target)
            } finally { tmp.delete() }
        } finally { ComicResourceBudget.releasePagePermit() }
    }
}

internal fun archiveBook(context: Context, uri: Uri, title: String): ReadingBook {
    val chapter = ReadingChapter("cbz", title) { cancel ->
        val fd = requireNotNull(context.contentResolver.openFileDescriptor(uri, "r"))
        val zip = try { ZipFile("/proc/self/fd/${fd.fd}") } finally { fd.close() }
        try {
            val entries = ReaderArchive(zip)
            cancel.check()
            val dir = Files.createTempDirectory(context.cacheDir.toPath(), "cbz-read-").toFile()
            ReadingPages(entries.size(), { try { zip.close() } finally { dir.deleteRecursively() } }) { index, token ->
                val file = File(dir, "$index.img")
                if (!file.exists()) {
                    val entry = entries.page(index)
                    require(entry.size in 1..(40L shl 20))
                    val tmp = File(dir, "$index.tmp")
                    try {
                        zip.getInputStream(entry).use { input ->
                            tmp.outputStream().use { out ->
                                val buffer = ByteArray(32768)
                                var total = 0L
                                while (true) {
                                    token.check()
                                    val n = input.read(buffer)
                                    if (n < 0) break
                                    total += n
                                    require(total <= entry.size)
                                    out.write(buffer, 0, n)
                                }
                                require(total == entry.size)
                            }
                        }
                        Files.move(tmp.toPath(), file.toPath())
                    } finally { tmp.delete() }
                }
                dir.listFiles()?.filter { it.extension == "img" }?.forEach {
                    if (kotlin.math.abs(it.nameWithoutExtension.toInt() - index) > 4) it.delete()
                }
                image(file)
            }
        } catch (e: Exception) { zip.close(); throw e }
    }
    return ReadingBook(readingId(uri.toString()), title, listOf(chapter))
}
