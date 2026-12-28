package app.link.mobile

import android.content.Context
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import android.provider.MediaStore.MediaColumns
import android.webkit.MimeTypeMap
import androidx.core.content.edit
import androidx.core.net.toUri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileNotFoundException
import java.nio.charset.StandardCharsets
import java.util.Locale
import java.util.Properties
import java.util.UUID

/** Immutable UI model for one smart-library resource card. */
data class LibraryResourceUi(
    val id: String,
    val workId: String,
    val workKey: String,
    val title: String,
    val subtitle: String,
    val workTitle: String,
    val author: String,
    val sourceId: String,
    val contentType: String,
    val format: String,
    val qualityLabel: String,
    val sizeBytes: Long,
    val stateLabel: String,
    val stateCode: String,
    val favorite: Boolean,
    val tags: List<String>,
    val locator: String,
    val isUri: Boolean,
    val openable: Boolean,
    val lastOpenedAt: Long = 0L,
    val sourceUrl: String = "",
)

data class LibrarySnapshot(
    val items: List<LibraryResourceUi>,
    val totalCount: Int,
    val query: String = "",
    val category: String = "all",
)

/**
 * Android host bridge around pure-JVM [SmartLibraryIndex].
 * Reads existing download receipts/MediaStore strictly read-only and never
 * deletes files on disk. Index data lives in filesDir/smart-library/.
 */
class SmartLibraryAndroidBridge(private val context: Context) {
    private val appContext: Context = context.applicationContext
    private val libDir: File = File(appContext.filesDir, "smart-library").apply { mkdirs() }
    private val index: SmartLibraryIndex = SmartLibraryIndex(File(libDir, "smart-index.json"))
    private val sidecarFile: File = File(libDir, "bridge-sidecar.json")
    private val prefs = appContext.getSharedPreferences("linkSmartLibraryPrefs", Context.MODE_PRIVATE)
    private val lock = Any()

    // Sidecar state (relocatedPaths, sourceUrl extras, subscription metadata).
    private var relocatedPaths: MutableMap<String, String> = LinkedHashMap()
    private var sourceUrls: MutableMap<String, String> = LinkedHashMap()
    private val sourceHashes: MutableMap<String, String> = LinkedHashMap()
    var storageWarning: String = ""
        get() = if (index.storageFailed()) "资源库读写失败，请检查存储空间。已保留上次保存的记录。" else field
        private set
    private var sidecarWritable = true
    private var subMeta: MutableMap<String, MutableMap<String, Any?>> = LinkedHashMap()
    private var globalAutomationPaused: Boolean = prefs.getBoolean("automationPaused", false)
    private val importedComicTokens: MutableSet<String> =
        (prefs.getStringSet("importedComicTokens", emptySet()) ?: emptySet()).toMutableSet()

    init {
        loadSidecar()
        globalAutomationPaused = prefs.getBoolean("automationPaused", false)
    }

    // ------------------------------------------------------------------
    // Persistence helpers (sidecar JSON; never touches SmartLibraryIndex.java)
    // ------------------------------------------------------------------
    private fun loadSidecar() {
        val generations = listOf(sidecarFile, File(libDir, sidecarFile.name + ".bak"), File(libDir, sidecarFile.name + ".tmp"))
        val valid = generations.filter { it.isFile }.mapNotNull { file ->
            try {
                SmartLibraryIndex.migrateSidecar(file)
            } catch (_: Exception) {
                if (file == sidecarFile) sidecarWritable = false
                storageWarning = "部分旧记录无法安全迁移，请检查存储空间并重试。原记录已保留。"
                null
            }
        }
        val root = valid.firstOrNull()
        if (root == null) {
            sidecarWritable = generations.none { it.exists() }
            return
        }
        run {
            (root["relocated"] as? Map<*, *>)?.forEach { (k, v) ->
                if (k != null && v != null) relocatedPaths[k.toString()] = v.toString()
            }
            (root["sourceUrls"] as? Map<*, *>)?.forEach { (k, v) ->
                if (k != null && v != null) sourceUrls[k.toString()] = v.toString()
            }
            (root["sourceHashes"] as? Map<*, *>)?.forEach { (k, v) ->
                if (k != null && v != null) sourceHashes[k.toString()] = v.toString()
            }
            (root["subs"] as? Map<*, *>)?.forEach { (k, v) ->
                if (k != null && v is Map<*, *>) {
                    val m = LinkedHashMap<String, Any?>()
                    v.forEach { (mk, mv) -> if (mk != null) m[mk.toString()] = mv }
                    subMeta[k.toString()] = m
                }
            }
        }
    }

    private fun saveSidecarLocked(): Boolean {
        if (!sidecarWritable) return false
        return try {
            val root = LinkedHashMap<String, Any?>()
            root["schema"] = 1L
            root["relocated"] = relocatedPaths
            root["sourceUrls"] = sourceUrls
            root["sourceHashes"] = sourceHashes
            root["subs"] = subMeta
            val bytes = MiniJson.write(root).toByteArray(StandardCharsets.UTF_8)
            val bak = File(libDir, sidecarFile.name + ".bak")
            if (sidecarFile.isFile) {
                val previous = runCatching { SmartLibraryIndex.migrateSidecar(sidecarFile) }.getOrNull()
                if (previous != null) SmartLibraryIndex.replaceFile(bak, MiniJson.write(previous).toByteArray(StandardCharsets.UTF_8))
            }
            SmartLibraryIndex.replaceFile(sidecarFile, bytes)
            true
        } catch (_: Exception) {
            storageWarning = "资源库记录未能保存，请检查存储空间后重试。"
            false
        }
    }

    private fun allKnownLocatorsLocked(general: MutableMap<String, Map<String, Any?>>): MutableSet<String> {
        val res = index.query("all", "", index.resourceCount(), 0)
        @Suppress("UNCHECKED_CAST")
        val items = (res["items"] as? List<Map<String, Any?>>) ?: emptyList()
        val set = LinkedHashSet<String>()
        for (r in items) {
            @Suppress("UNCHECKED_CAST")
            val arts = (r["artifacts"] as? List<Map<String, Any?>>) ?: emptyList()
            for (a in arts) {
                val p = a["path"]?.toString()
                if (!p.isNullOrBlank()) set.add(p)
                if (!p.isNullOrBlank() && r["workKey"] == "general:$p") general[p] = r
            }
        }
        return set
    }

    // ------------------------------------------------------------------
    // Incremental local receipt import (read-only on existing stores)
    // ------------------------------------------------------------------
    suspend fun importLocalReceipts(): Int = withContext(Dispatchers.IO) {
        synchronized(lock) {
            var imported = 0
            val dirtyTokens = mutableSetOf<String>()
            val committed = index.importBatch { imported = collectReceipts(dirtyTokens) }
            if (!committed) return@synchronized -1
            if ((sourceUrls.isNotEmpty() || sourceHashes.isNotEmpty()) && !saveSidecarLocked()) return@synchronized -1
            if (dirtyTokens.isNotEmpty()) {
                val next = importedComicTokens + dirtyTokens
                if (!ComicStore.commitImported(prefs, next)) return@synchronized -1
                importedComicTokens.addAll(dirtyTokens)
            }
            imported
        }
    }

    private fun collectReceipts(dirtyTokens: MutableSet<String>): Int {
        var imported = 0
        val general = HashMap<String, Map<String, Any?>>()
        val knownLocators = allKnownLocatorsLocked(general)
        // An older scan may be the only surviving record. Resolve its aliases
        // before importing receipts, without rewriting existing user metadata.
        val primary = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY).toString()
        val merged = MediaStore.Downloads.EXTERNAL_CONTENT_URI
        val ids = knownLocators.mapNotNull { primaryAliasId(it, primary) }
            .filterNot { "$merged/$it" in knownLocators }
        for (batch in ids.chunked(300)) {
            val args = batch.map { it.toString() }.toTypedArray()
            val where = MediaColumns._ID + " IN (" + batch.joinToString(",") { "?" } + ") AND " +
                MediaColumns.IS_PENDING + "=0"
            checkNotNull(appContext.contentResolver.query(merged, arrayOf(MediaColumns._ID, MediaColumns.VOLUME_NAME),
                where, args, null)).use { cursor ->
                while (cursor.moveToNext()) {
                    val id = cursor.getLong(0)
                    if (cursor.getString(1) == MediaStore.VOLUME_EXTERNAL_PRIMARY && "$primary/$id" in knownLocators)
                        knownLocators.add("$merged/$id")
                }
            }
        }

        // a) Comic receipts in linkComicPrefs: receiptKeys + receipt:<token>
        try {
            val cprefs = appContext.getSharedPreferences("linkComicPrefs", Context.MODE_PRIVATE)
            val tokens = cprefs.getStringSet("receiptKeys", emptySet()) ?: emptySet()
            for (token in tokens.toList().sorted()) {
                val rec = cprefs.getString("receipt:$token", null) ?: continue
                val parts = rec.split(SEP_UNIT)
                val uri = (parts.getOrNull(0) ?: "").trim()
                val fileName = (parts.getOrNull(1) ?: "").trim().ifEmpty { uri.substringAfterLast('/') }
                val fmt = (parts.getOrNull(2) ?: "").trim().ifEmpty { extOf(fileName) }
                if (uri.isEmpty() || !isPublishedLocator(uri)) continue
                val stamp = token + "" + uri
                if (importedComicTokens.contains(stamp)) continue
                val tokenParts = token.split('|')
                val srcId = tokenParts.getOrNull(0)?.takeIf { it.isNotBlank() } ?: "comic-local"
                val workIdSrc = tokenParts.getOrNull(1)?.takeIf { it.isNotBlank() } ?: "unkeyed"
                val chapterKey = tokenParts.drop(2).joinToString("|").ifBlank { "main" }
                val groupId = chapterKey.substringBefore('/', "main")
                val chapterId = chapterKey.substringAfter('/', chapterKey)
                val stem = stripExt(fileName).ifBlank { chapterId }
                val workTitle = stem.substringBefore('_').trim().ifBlank { workIdSrc }
                val cand = linkedMapOf<String, Any>(
                    "sourceId" to srcId,
                    "workKey" to workIdSrc,
                    "itemKey" to "ch:$groupId/$chapterId",
                    "contentType" to "comic",
                    "title" to stem,
                    "workTitle" to workTitle,
                    "author" to "",
                )
                val artifact = linkedMapOf<String, Any>(
                    "path" to uri,
                    "format" to fmt.ifBlank { extOf(fileName).ifBlank { "cbz" } },
                    "published" to true,
                    "existsOnDisk" to true,
                    "fileState" to "ok",
                    "taskId" to token,
                )
                val rid = index.upsertResource(cand, artifact)
                knownLocators.add(uri)
                imported++
                dirtyTokens.add(stamp)
                if (sourceUrls[rid] == null) {
                    val web = lookupComicWebUrl(srcId, workIdSrc)
                    if (web.isNotEmpty()) sourceUrls[rid] = web
                }
            }
            // Local-import comic products indexed directly by ComicStore (<id>.file).
            val allPub = try { ComicStore.allPublished(appContext) } catch (_: Throwable) { emptyList<Array<String>>() }
            for (row in allPub) {
                val uri = row.getOrNull(0) ?: continue
                val name = row.getOrNull(1) ?: "未命名漫画"
                val ts = row.getOrNull(2)?.toLongOrNull() ?: 0L
                if (uri.isBlank() || !isPublishedLocator(uri) || knownLocators.contains(uri)) continue
                val stem = stripExt(name)
                val cand = linkedMapOf<String, Any>(
                    "sourceId" to "comic-local",
                    "workKey" to "local-file:$uri",
                    "itemKey" to "main",
                    "contentType" to "comic",
                    "title" to stem,
                    "workTitle" to stem,
                    "author" to "",
                )
                val artifact = linkedMapOf<String, Any>(
                    "path" to uri,
                    "format" to (extOf(name).ifBlank { "cbz" }),
                    "published" to true,
                    "existsOnDisk" to true,
                    "fileState" to "ok",
                )
                index.upsertResource(cand, artifact)
                knownLocators.add(uri)
                imported++
                @Suppress("UNUSED_VARIABLE") val unusedTs = ts
            }
        } catch (_: Exception) {
            // Never let one broken receipt block other imports.
        }

        // Also link the same physical volume archive to every chapter receipt that shares it;
        // SmartLibraryIndex dedups by (workKey, itemKey) so chapters never collapse.
        imported += relinkSharedComicVolumeArchives(knownLocators)

        // b) General download completed records (linkGeneralPrefs pub.* + task.properties).
        try {
            val gprefs = appContext.getSharedPreferences(GeneralDownloadManager.PREFS, Context.MODE_PRIVATE)
            val ids = LinkedHashSet<String>()
            for (k in gprefs.all.keys) {
                if (k.startsWith("pub.") && k.endsWith(".uri")) {
                    ids.add(k.removePrefix("pub.").removeSuffix(".uri"))
                }
            }
            val baseDir = File(appContext.filesDir, "general-transfers")
            baseDir.listFiles()?.forEach { d -> if (d.isDirectory) ids.add(d.name) }
            for (id in ids) {
                val meta = readGeneralTaskMeta(File(File(appContext.filesDir, "general-transfers"), "$id/task.properties"))
                val status = meta["status"] ?: ""
                val uri = (meta["productUri"]?.takeIf { it.isNotBlank() }
                    ?: gprefs.getString("pub.$id.uri", null) ?: "").trim()
                if (uri.isBlank() || !isPublishedLocator(uri)) continue
                if (status.isNotEmpty() && status != GeneralDownloadManager.ST_DONE && !gprefs.contains("pub.$id.uri")) continue
                val url = meta["url"].orEmpty()
                val hash = meta["sourceHash"]?.takeIf { it.matches(Regex("[a-zA-Z0-9_-]{43}")) }
                    ?: SmartLibraryIndex.sourceHash(url)
                if (knownLocators.contains(uri)) {
                    SmartLibraryIndex.restoreSourceHash(sourceHashes, general[uri], uri, id, hash)
                    continue
                }
                val filename = (meta["filename"]?.takeIf { it.isNotBlank() }
                    ?: gprefs.getString("pub.$id.name", null)
                    ?: uri.substringAfterLast('/')).substringBefore('?')
                if (isTemporaryName(filename) || isTemporaryName(uri)) continue
                val ct = contentTypeFor(filename, gprefs.getString("pub.$id.mime", null))
                val size = meta["size"]?.toLongOrNull() ?: -1L
                val cand = linkedMapOf<String, Any>(
                    "sourceId" to sourceIdForGeneralUrl(url),
                    "workKey" to "general:$uri",
                    "itemKey" to "main",
                    "contentType" to ct,
                    "title" to stripExt(filename).ifBlank { filename },
                    "workTitle" to stripExt(filename).ifBlank { filename },
                    "author" to "",
                )
                val artifact = linkedMapOf<String, Any>(
                    "path" to uri,
                    "format" to extOf(filename),
                    "published" to true,
                    "existsOnDisk" to true,
                    "fileState" to "ok",
                    "taskId" to id,
                )
                if (size > 0) artifact["size"] = size
                val sha = meta["sha256"].orEmpty()
                if (sha.isNotEmpty()) artifact["sha256"] = sha
                val rid = index.upsertResource(cand, artifact)
                knownLocators.add(uri)
                imported++
                if (hash.isNotEmpty()) sourceHashes[rid] = hash
            }
        } catch (_: Exception) {
        }

        // b2) Existing video/completed TransferService publications (unsealed plain keys only).
        // Never touches .sealed or .plan encrypted blobs.
        try {
            val tprefs = appContext.getSharedPreferences("linkTransfers", Context.MODE_PRIVATE)
            for (k in tprefs.all.keys) {
                if (!k.endsWith(".file")) continue
                val id = k.removeSuffix(".file")
                val uri = tprefs.getString("$id.file", null)?.trim() ?: continue
                if (!isPublishedLocator(uri) || knownLocators.contains(uri)) continue
                val name = tprefs.getString("$id.name", null) ?: uri.substringAfterLast('/')
                if (isTemporaryName(name) || isTemporaryName(uri)) continue
                val ct = contentTypeFor(name, null)
                val cand = linkedMapOf<String, Any>(
                    "sourceId" to "video-transfer",
                    "workKey" to "transfer:$uri",
                    "itemKey" to "main",
                    "contentType" to ct,
                    "title" to stripExt(name).ifBlank { name },
                    "workTitle" to stripExt(name).ifBlank { name },
                    "author" to "",
                )
                val artifact = linkedMapOf<String, Any>(
                    "path" to uri,
                    "format" to extOf(name),
                    "published" to true,
                    "existsOnDisk" to true,
                    "fileState" to "ok",
                    "taskId" to id,
                )
                index.upsertResource(cand, artifact)
                knownLocators.add(uri)
                imported++
            }
        } catch (_: Exception) {
        }

        // c) MediaStore Downloads query (own package, non-pending, non-temp, published).
        imported += ingestMediaStore(knownLocators)
        return imported
    }

    /**
     * For comic chapter receipts that point to the same CBZ/EPUB archive URI as an already-indexed
     * comic artifact, ensure their resourceIds carry that artifact too (archive-level grouping on shelf).
     */
    private fun relinkSharedComicVolumeArchives(knownLocators: Set<String>): Int {
        try {
            val cprefs = appContext.getSharedPreferences("linkComicPrefs", Context.MODE_PRIVATE)
            val tokens = cprefs.getStringSet("receiptKeys", emptySet()) ?: emptySet()
            val snap = index.query("comic", "", index.resourceCount(), 0)
            @Suppress("UNCHECKED_CAST")
            val existing = (snap["items"] as? List<Map<String, Any?>>) ?: emptyList()
            val existingKeys = existing.map { Triple(it["sourceId"]?.toString(), it["workKey"]?.toString(), it["itemKey"]?.toString()) }.toHashSet()
            val byUri = existing.associateBy { r ->
                @Suppress("UNCHECKED_CAST")
                val arts = (r["artifacts"] as? List<Map<String, Any?>>) ?: emptyList()
                arts.firstOrNull()?.get("path")?.toString()
            }
            var linked = 0
            for (token in tokens) {
                val rec = cprefs.getString("receipt:$token", null) ?: continue
                val parts = rec.split(SEP_UNIT)
                val uri = parts.getOrNull(0)?.trim().orEmpty()
                if (uri.isBlank() || !knownLocators.contains(uri)) continue
                val tp = token.split('|')
                if (tp.size < 3) continue
                val chapterKey = tp.drop(2).joinToString("|")
                val groupId = chapterKey.substringBefore('/', "main")
                val chapterId = chapterKey.substringAfter('/', chapterKey)
                val itemKey = "ch:$groupId/$chapterId"
                if (Triple(tp[0], tp[1], itemKey) in existingKeys) continue
                val sibling = byUri[uri] ?: continue
                val fileName = parts.getOrNull(1) ?: "comic.cbz"
                val stem = stripExt(fileName).ifBlank { chapterId }
                val cand = linkedMapOf<String, Any>(
                    "sourceId" to tp[0],
                    "workKey" to tp[1],
                    "itemKey" to itemKey,
                    "contentType" to "comic",
                    "title" to stem,
                    "workTitle" to (sibling["workTitle"]?.toString() ?: stem),
                    "author" to (sibling["author"]?.toString() ?: ""),
                )
                val artifact = linkedMapOf<String, Any>(
                    "path" to uri,
                    "format" to extOf(fileName).ifBlank { "cbz" },
                    "published" to true,
                    "existsOnDisk" to true,
                    "fileState" to "ok",
                )
                index.upsertResource(cand, artifact)
                linked++
            }
            return linked
        } catch (_: Exception) {
            return 0
        }
    }

    private fun ingestMediaStore(knownLocators: MutableSet<String>): Int {
        val collection = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        val merged = MediaStore.Downloads.EXTERNAL_CONTENT_URI
        val proj = arrayOf(MediaColumns._ID, MediaColumns.DISPLAY_NAME, MediaColumns.RELATIVE_PATH, MediaColumns.SIZE, MediaColumns.MIME_TYPE, MediaColumns.VOLUME_NAME)
        val paths = listOf(GeneralDownloadManager.DIR, "Download/LumaComics/", "Download/Link/")
        var count = 0
        for (dir in paths) {
            val sel = MediaColumns.RELATIVE_PATH + "=? AND " + MediaColumns.IS_PENDING + "=0 AND " + MediaColumns.VOLUME_NAME + "=?"
            val args = arrayOf(dir, MediaStore.VOLUME_EXTERNAL_PRIMARY)
            try {
                appContext.contentResolver.query(merged, proj, sel, args, MediaColumns.DATE_ADDED + " DESC")?.use { c ->
                    val volumeIdx = c.getColumnIndexOrThrow(MediaColumns.VOLUME_NAME)
                    val idIdx = c.getColumnIndex(MediaColumns._ID)
                    val nameIdx = c.getColumnIndex(MediaColumns.DISPLAY_NAME)
                    val sizeIdx = c.getColumnIndex(MediaColumns.SIZE)
                    val mimeIdx = c.getColumnIndex(MediaColumns.MIME_TYPE)
                    while (c.moveToNext()) {
                        val rowId = if (idIdx >= 0) c.getLong(idIdx) else continue
                        val name = if (nameIdx >= 0) c.getString(nameIdx) ?: "" else ""
                        if (name.isBlank() || name.startsWith("link-") && name.contains(".link")) continue
                        if (isTemporaryName(name) || name.startsWith(".")) continue
                        val uri = newPrimaryDownload(knownLocators, c.getString(volumeIdx), rowId,
                            collection.toString(), merged.toString()) ?: continue
                        val size = if (sizeIdx >= 0 && !c.isNull(sizeIdx)) c.getLong(sizeIdx) else -1L
                        val mime = if (mimeIdx >= 0) c.getString(mimeIdx) else null
                        val isComicDir = dir.contains("Comics")
                        val ct = if (isComicDir) "comic" else contentTypeFor(name, mime)
                        val stem = stripExt(name)
                        val cand = linkedMapOf<String, Any>(
                            "sourceId" to "local-media",
                            "workKey" to "ms:$uri",
                            "itemKey" to "main",
                            "contentType" to ct,
                            "title" to stem,
                            "workTitle" to stem,
                            "author" to "",
                        )
                        val artifact = linkedMapOf<String, Any>(
                            "path" to uri,
                            "format" to extOf(name),
                            "published" to true,
                            "existsOnDisk" to true,
                            "fileState" to "ok",
                        )
                        if (size > 0) artifact["size"] = size
                        index.upsertResource(cand, artifact)
                        knownLocators.add(uri)
                        count++
                    }
                }
            } catch (_: Exception) {
                // SecurityException or unsupported projection: skip MediaStore source safely.
            }
        }
        return count
    }

    private fun lookupComicWebUrl(sourceId: String, workId: String): String {
        if (sourceId.equals("mangadex", ignoreCase = true) || sourceId.contains("mangadex", ignoreCase = true)) {
            if (workId.matches(Regex("[0-9a-fA-F-]{32,36}"))) return "https://mangadex.org/title/$workId"
        }
        return ""
    }

    private fun readGeneralTaskMeta(file: File): Map<String, String> {
        if (!file.isFile) return emptyMap()
        return try {
            val p = Properties()
            file.inputStream().use { p.load(it) }
            val out = HashMap<String, String>()
            for (k in p.stringPropertyNames()) out[k] = p.getProperty(k, "")
            out
        } catch (_: Exception) {
            emptyMap()
        }
    }

    // ------------------------------------------------------------------
    // Snapshot & queries
    // ------------------------------------------------------------------
    fun snapshot(query: String = "", category: String = "all", sortDesc: Boolean = true): LibrarySnapshot {
        synchronized(lock) {
            // A resource can have a healthy older artifact and a missing selected
            // version. Apply the issues filter after resolving the displayed URI.
            val idxCategory = if (category == "issues") "all" else category
            val res = index.query(idxCategory, query, index.resourceCount(), 0)
            val total = (res["total"] as? Number)?.toInt() ?: 0
            @Suppress("UNCHECKED_CAST")
            val rawItems = (res["items"] as? List<Map<String, Any?>>) ?: emptyList()
            var cards = rawItems.map { itemToUi(it) }
            if (category == "issues") cards = cards.filter { it.stateCode !in setOf("ok", "incomplete") }
            if (!sortDesc || category == "recent") {
                if (!sortDesc) cards = cards.reversed()
            }
            return LibrarySnapshot(cards, if (category == "issues") cards.size else total, query, category)
        }
    }

    private fun itemToUi(r: Map<String, Any?>): LibraryResourceUi {
        val id = r["resourceId"]?.toString() ?: ""
        val ct = r["contentType"]?.toString() ?: "file"
        val summary = r["summaryState"]?.toString() ?: "none"
        @Suppress("UNCHECKED_CAST")
        val arts = (r["artifacts"] as? List<Map<String, Any?>>) ?: emptyList()
        val published = arts.filter { it["published"] != false }
        val best = published.asReversed().maxByOrNull { (it["qualityRank"] as? Number)?.toInt() ?: 0 }
        val overrideUri = relocatedPaths[id]
        val locator = when {
            !overrideUri.isNullOrBlank() -> overrideUri
            else -> best?.get("path")?.toString().orEmpty()
        }
        val fmtRaw = best?.get("format")?.toString()?.takeIf { it.isNotBlank() }
            ?: extOf(locator)
        val qRaw = best?.get("quality")?.toString().orEmpty()
        val qualityLabel = when {
            qRaw.isNotBlank() -> qRaw
            ct == "audio" -> "原音质"
            else -> "—"
        }
        val sizeBytes = (best?.get("size") as? Number)?.toLong() ?: -1L
        val artState = best?.get("fileState")?.toString().orEmpty()
        val observed = SmartLibraryIndex.observedState(r, locator)
        // Do not open thousands of streams on every snapshot; live probing is via checkFileState / refreshCardState.
        val stateCode = when {
            locator.isBlank() -> "missing"
            observed.isNotEmpty() && observed != "ok" -> observed
            !overrideUri.isNullOrBlank() -> "ok"
            observed == "ok" && artState in setOf("missing", "uri_revoked", "permission_denied") -> "ok"
            artState == "missing" -> "missing"
            artState == "uri_revoked" || artState == "permission_denied" -> artState
            summary == "ok" || summary == "none" -> "ok"
            summary == "incomplete" -> "incomplete"
            else -> "issue"
        }
        val stateLabel = when (stateCode) {
            "ok" -> "可用"
            "missing" -> "缺失"
            "uri_revoked" -> "授权失效"
            "permission_denied" -> "无权限"
            "incomplete" -> "未完成"
            else -> "异常"
        }
        val tags = ((r["tags"] as? List<*>) ?: emptyList<Any?>()).mapNotNull { it?.toString() }
        val author = r["author"]?.toString().orEmpty()
        val workTitle = r["workTitle"]?.toString().orEmpty()
        val title = r["title"]?.toString().orEmpty().ifBlank { workTitle }
        val subtitle = when {
            workTitle.isNotBlank() && workTitle != title -> workTitle
            author.isNotBlank() -> author
            else -> fmtRaw.uppercase(Locale.ROOT)
        }
        return LibraryResourceUi(
            id = id,
            workId = r["workId"]?.toString().orEmpty(),
            workKey = r["workKey"]?.toString().orEmpty(),
            title = title,
            subtitle = subtitle,
            workTitle = workTitle.ifBlank { title },
            author = author,
            sourceId = r["sourceId"]?.toString().orEmpty(),
            contentType = ct,
            format = fmtRaw.uppercase(Locale.ROOT),
            qualityLabel = qualityLabel,
            sizeBytes = sizeBytes,
            stateLabel = stateLabel,
            stateCode = stateCode,
            favorite = r["favorite"] == true,
            tags = tags,
            locator = locator,
            isUri = locator.startsWith("content://", ignoreCase = true),
            openable = locator.isNotBlank() && stateCode == "ok",
            lastOpenedAt = (r["lastOpenedAt"] as? Number)?.toLong() ?: 0L,
            sourceUrl = sourceUrls[id].orEmpty(),
        )
    }

    fun toggleFavorite(id: String, fav: Boolean) {
        synchronized(lock) { index.setFavorite(listOf(id), fav) }
    }

    fun toggleFavorite(ids: List<String>, fav: Boolean) {
        synchronized(lock) { index.setFavorite(ids, fav) }
    }

    fun updateTags(ids: List<String>, add: List<String>, remove: List<String>) {
        synchronized(lock) { index.setTags(ids, add, remove) }
    }

    fun removeFromLibrary(ids: List<String>): Boolean {
        synchronized(lock) {
            if (!index.removeFromLibrary(ids)) return false
            // Clean sidecar overrides only; NEVER deletes files on disk.
            ids.forEach { relocatedPaths.remove(it); sourceUrls.remove(it); sourceHashes.remove(it) }
            saveSidecarLocked()
            return true
        }
    }

    fun markOpened(id: String) {
        synchronized(lock) { index.markOpened(id) }
    }

    fun findById(id: String): LibraryResourceUi? {
        synchronized(lock) {
            return index.findResource(id)?.let { itemToUi(it) }
        }
    }

    /** Live-probe a card's locator and return an updated copy (never mutates or deletes files). */
    fun withLiveState(card: LibraryResourceUi): LibraryResourceUi? {
        val state = checkFileState(card.locator)
        synchronized(lock) {
            val current = findById(card.id) ?: return null
            if (current.locator != card.locator) return null
            if (state == current.stateCode || card.locator.isBlank()) return current
            if (state == "ok" && current.stateCode in setOf("incomplete", "issue")) return current
            if (!index.recordProbe(card.id, card.locator, current.locator, state)) {
                return current.copy(stateCode = state, stateLabel = "检查结果未保存", openable = false)
            }
            return findById(card.id)
        }
    }

    // ------------------------------------------------------------------
    // File state probe & relocation
    // ------------------------------------------------------------------
    fun checkFileState(locator: String): String {
        if (locator.isBlank()) return "missing"
        return try {
            if (locator.startsWith("content://", ignoreCase = true)) {
                val uri = locator.toUri()
                val stream = try {
                    appContext.contentResolver.openInputStream(uri)
                } catch (e: SecurityException) {
                    return "uri_revoked"
                } catch (e: FileNotFoundException) {
                    return "missing"
                } catch (e: Exception) {
                    // Providers occasionally throw IllegalStateException/IOException for revoked URIs.
                    val msg = e.message.orEmpty()
                    return if (msg.contains("permission", true) || msg.contains("denied", true) || msg.contains("revoke", true)) {
                        "uri_revoked"
                    } else "missing"
                }
                if (stream == null) return "missing"
                stream.use { /* close immediately */ }
                "ok"
            } else {
                val f = File(locator)
                if (!f.isFile) "missing" else if (!f.canRead()) "permission_denied" else "ok"
            }
        } catch (e: SecurityException) {
            "permission_denied"
        } catch (_: Exception) {
            "missing"
        }
    }

    /** Persist SAF-granted URI permission and override locator for resourceId. */
    fun relocateResource(resourceId: String, uri: Uri): String {
        val uriStr = uri.toString()
        // Best-effort persistable permission for SAF (never throws when unsupported).
        try {
            appContext.contentResolver.takePersistableUriPermission(
                uri,
                android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION,
            )
        } catch (_: Exception) {
            // MediaStore or non-persistable providers may not support persistable flags.
        }
        val state = checkFileState(uriStr)
        synchronized(lock) {
            if (state != "ok") return state
            val previous = relocatedPaths[resourceId]
            relocatedPaths[resourceId] = uriStr
            if (!saveSidecarLocked()) {
                if (previous == null) relocatedPaths.remove(resourceId) else relocatedPaths[resourceId] = previous
                return "save_failed"
            }
        }
        return state
    }

    // ------------------------------------------------------------------
    // Subscriptions & automation (backed by SmartLibraryIndex state machine)
    // ------------------------------------------------------------------
    fun subscriptions(): List<Map<String, Any?>> {
        synchronized(lock) {
            return subMeta.entries
                .sortedByDescending { (it.value["createdAt"] as? Number)?.toLong() ?: 0L }
                .map { (subId, meta) ->
                    val out = LinkedHashMap<String, Any?>()
                    out.putAll(meta)
                    out["subId"] = subId
                    val paused = meta["paused"] == true || meta["paused"]?.toString() == "true"
                    out["paused"] = paused
                    out["statusText"] = when {
                        paused -> "已暂停"
                        meta["lastOutcome"]?.toString() == "needs_confirm" || meta["lastOutcome"]?.toString() == "empty_suspect" -> "结果异常，待确认"
                        meta["lastOutcome"]?.toString() == "deferred" -> "上次获取未完成，已保留基线"
                        meta["baselineDone"] == true || meta["lastOutcome"]?.toString() == "baseline" -> "正常跟踪中"
                        else -> "未建立基线（首次检查仅记录已有内容）"
                    }
                    out
                }
        }
    }

    fun checkIndexedSubscription(id: String): Map<String, Any?> = synchronized(lock) {
        val sub = subMeta[id] ?: return@synchronized mapOf("outcome" to "deferred")
        if (index.storageFailed() || !sidecarWritable || sub["sourceHash"]?.toString().isNullOrBlank())
            return@synchronized mapOf("outcome" to "deferred")
        val local = snapshot()
        val keys = local.items.filter { matchesSubscription(sub, it) }.map { it.id }
        checkSubscriptionLocal(id, keys, pageComplete = local.items.size == local.totalCount)
    }

    private fun matchesSubscription(sub: Map<String, Any?>, item: LibraryResourceUi): Boolean {
        val source = sub["sourceId"]?.toString().orEmpty()
        val hash = sub["sourceHash"]?.toString().orEmpty()
        return (source.isBlank() || source == "web" || source == item.sourceId) && hash.isNotEmpty() &&
            (hash == sourceHashes[item.id] || hash == SmartLibraryIndex.sourceHash(item.workKey) ||
                hash == SmartLibraryIndex.sourceHash(item.sourceUrl))
    }

    fun saveSubscription(
        title: String,
        sourceId: String = "web",
        workKey: String = "",
        url: String = "",
        author: String = "",
        mode: String = "future_only",
        actionMode: String = "notify_only",
        subId: String? = null,
        contentType: String = "video",
    ): String {
        synchronized(lock) {
            val safeMode = if (mode in setOf("future_only", "include_existing", "import_choose")) mode else "future_only"
            val safeAction = if (actionMode in setOf("notify_only", "auto", "manual")) actionMode else "notify_only"
            val id = subId?.takeIf { it.isNotBlank() } ?: UUID.randomUUID().toString().replace("-", "").take(16)
            val old = subMeta[id]
            val m = LinkedHashMap<String, Any?>()
            m["title"] = title.ifBlank { "未命名订阅" }
            m["sourceId"] = sourceId.ifBlank { "web" }
            m["workKey"] = workKey
            m["url"] = url
            SmartLibraryIndex.protectSubscription(m)
            m["author"] = author
            m["mode"] = old?.get("mode")?.toString() ?: safeMode
            m["actionMode"] = old?.get("actionMode")?.toString() ?: safeAction
            m["paused"] = old?.get("paused") ?: false
            m["contentType"] = contentType
            m["createdAt"] = old?.get("createdAt") ?: System.currentTimeMillis()
            subMeta[id] = m
            if (!saveSidecarLocked()) {
                if (old == null) subMeta.remove(id) else subMeta[id] = old
                return ""
            }
            return id
        }
    }

    fun setSubscriptionPaused(subId: String, paused: Boolean) {
        synchronized(lock) {
            val sub = subMeta[subId] ?: return
            val old = sub["paused"]
            sub["paused"] = paused
            if (!saveSidecarLocked()) sub["paused"] = old
        }
    }

    fun removeSubscription(subId: String) {
        synchronized(lock) {
            val old = subMeta.remove(subId) ?: return
            if (!saveSidecarLocked()) subMeta[subId] = old
        }
    }

    fun checkSubscriptionLocal(
        subId: String,
        stableKeys: List<String>,
        fetchOk: Boolean = true,
        pageComplete: Boolean = true,
        confirmAuto: Boolean = false,
    ): Map<String, Any?> {
        synchronized(lock) {
            val m = subMeta[subId] ?: return mapOf("outcome" to "deferred")
            if (m["title"] == null) m["title"] = "未命名订阅"
            val mode = m["mode"]?.toString() ?: "future_only"
            val wantAction = m["actionMode"]?.toString() ?: "notify_only"
            val paused = m["paused"] == true || m["paused"]?.toString() == "true"
            if (paused) return mapOf("outcome" to "paused")
            // Auto-download requires BOTH global automation enabled AND explicit user confirmation
            // for this check; otherwise actions are downgraded to notify-only (queuedCount=0).
            val effectiveAction = if (wantAction == "auto" && confirmAuto && !paused) "auto" else "notify_only"
            val res = index.applySubscriptionFetch(subId, mode, effectiveAction, stableKeys, fetchOk, pageComplete, confirmAuto)
            val out = LinkedHashMap<String, Any?>()
            res.forEach { (k, v) -> out[k] = v }
            m["lastOutcome"] = out["outcome"]
            m["lastCheckedAt"] = System.currentTimeMillis()
            m["seenCount"] = out["seenCount"] ?: 0L
            m["newCount"] = out["newCount"] ?: 0L
            if (out["outcome"] !in setOf("deferred", "empty_suspect")) m["baselineDone"] = true
            if (out.containsKey("pendingCount")) m["pendingCount"] = out["pendingCount"]
            saveSidecarLocked()
            return out
        }
    }

    fun setAutomationEnabled(enabled: Boolean, paused: Boolean): Boolean = synchronized(lock) {
        // The batch returns the actual save result even though the index setter returns void.
        val saved = index.importBatch { index.setGlobalAutomation(enabled, paused) }
        if (saved) {
            globalAutomationPaused = paused
            prefs.edit {
                putBoolean("automationEnabled", enabled)
                putBoolean("automationPaused", paused)
            }
        }
        saved
    }

    fun automationState(): Pair<Boolean, Boolean> = synchronized(lock) {
        Pair(prefs.getBoolean("automationEnabled", false), globalAutomationPaused)
    }

    companion object {
        private val SEP_UNIT: Char = 31.toChar()

        fun isPublishedLocator(locator: String): Boolean =
            locator.startsWith("content://", ignoreCase = true) || locator.startsWith("/") || locator.matches(Regex("^[A-Za-z]:[\\\\/].*"))

        fun extOf(nameOrPath: String): String {
            val clean = nameOrPath.substringBefore('?').substringAfterLast('/')
            val dot = clean.lastIndexOf('.')
            return if (dot >= 0 && dot > clean.length - 12) clean.substring(dot + 1).lowercase(Locale.ROOT) else ""
        }

        fun stripExt(name: String): String {
            val clean = name.substringAfterLast('/')
            val dot = clean.lastIndexOf('.')
            return if (dot > 0) clean.substring(0, dot) else clean
        }

        fun isTemporaryName(name: String): Boolean =
            SmartLibraryIndex.isTemporaryName(name)

        fun contentTypeFor(filename: String, mime: String?): String {
            val m = mime.orEmpty().lowercase(Locale.ROOT)
            if (filename.endsWith(".cbz", true) || filename.endsWith(".epub", true) || m.contains("comicbook")) return "comic"
            if (m.startsWith("video/")) return "video"
            if (m.startsWith("audio/")) return "audio"
            if (m.startsWith("image/")) return "image"
            val ext = extOf(filename)
            return when (ext) {
                "mp4", "mkv", "webm", "mov", "m4v", "avi", "flv", "ts" -> "video"
                "mp3", "flac", "m4a", "wav", "opus", "ogg", "aac" -> "audio"
                "jpg", "jpeg", "png", "webp", "gif", "bmp", "avif" -> "image"
                "zip", "rar", "7z", "cbz" -> if (ext == "cbz") "comic" else "file"
                "apk" -> "file"
                else -> {
                    val resolved = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext) ?: ""
                    when {
                        resolved.startsWith("video/") -> "video"
                        resolved.startsWith("audio/") -> "audio"
                        resolved.startsWith("image/") -> "image"
                        else -> "file"
                    }
                }
            }
        }

        private fun sourceIdForGeneralUrl(url: String): String {
            if (url.isBlank()) return "general-file"
            return try {
                val host = url.toUri().host.orEmpty().lowercase(Locale.ROOT)
                if (host.isBlank()) "general-file" else host.removePrefix("www.")
            } catch (_: Exception) {
                "general-file"
            }
        }

    }
}

// GeneralStore publishes through the merged Downloads collection. Only a primary
// row from that query establishes both addresses for the same published file.
internal fun primaryAliasId(locator: String, primary: String): Long? {
    val id = locator.substringAfterLast('/').toLongOrNull() ?: return null
    return id.takeIf { it > 0 && locator == "$primary/$it" }
}

internal fun newPrimaryDownload(known: Set<String>, volume: String?, id: Long,
                                primary: String, merged: String): String? {
    if (volume != MediaStore.VOLUME_EXTERNAL_PRIMARY || id <= 0) return null
    val uri = "$primary/$id"
    return uri.takeUnless { it in known || "$merged/$id" in known }
}
