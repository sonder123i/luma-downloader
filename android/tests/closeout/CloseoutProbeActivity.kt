package app.link.mobile

import android.app.Activity
import android.content.Intent
import android.content.ClipData
import android.media.MediaExtractor
import android.os.Bundle
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Mailbox probe Activity compiled ONLY into the disposable fixture APK (app.link.mobile.fixture).
 * Never present in production Release/Dev APKs.
 */
class CloseoutProbeActivity : Activity() {
    companion object {
        @JvmStatic val running = AtomicBoolean(false)
        val muxWorker = Executors.newSingleThreadExecutor()
    }

    private fun sha256Hex(s: String): String =
        MessageDigest.getInstance("SHA-256").digest(s.toByteArray()).joinToString("") { "%02x".format(it) }

    private fun trackDurations(file: File): Pair<Long, Long> {
        val ex = MediaExtractor()
        try {
            ex.setDataSource(file.path)
            var v = -1L
            var a = -1L
            for (i in 0 until ex.trackCount) {
                val fmt = ex.getTrackFormat(i)
                val mime = fmt.getString("mime") ?: ""
                val dur = if (fmt.containsKey("durationUs")) fmt.getLong("durationUs") else -1L
                if (mime.startsWith("video/")) v = dur
                if (mime.startsWith("audio/")) a = dur
            }
            return Pair(v, a)
        } finally {
            ex.release()
        }
    }

    private fun describe(file: File): JSONObject {
        val o = JSONObject().put("exists", file.isFile)
        if (file.isFile) {
            val (v, a) = trackDurations(file)
            o.put("size", file.length()).put("videoDurationUs", v).put("audioDurationUs", a)
        }
        return o
    }

    private fun handle(cmd: JSONObject): JSONObject {
        val action = cmd.optString("action", "ping")
        val out = JSONObject().put("cmdId", cmd.optString("cmdId", "")).put("action", action)
        val folder = File(filesDir, "mux").apply { mkdirs() }
        when (action) {
            "start_transfer" -> {
                val url = cmd.optString("url", "")
                val name = cmd.optString("name", "file.mp4")
                val sealed = if (cmd.isNull("sealed")) null else cmd.optString("sealed", null)
                val wifi = cmd.optBoolean("wifi", false)
                val ref = if (cmd.isNull("ref")) null else cmd.optString("ref", null)
                val audio = if (cmd.isNull("audio")) null else cmd.optString("audio", null)
                val id = cmd.optString("id", "").ifBlank { sha256Hex("fixture:" + url + ":" + name) }
                val planStr = if (cmd.isNull("plan")) RecoveryPlan.simple(RecoveryPlan.Kind.DIRECT).encode() else cmd.optString("plan")
                val req = Intent(applicationContext, TransferService::class.java)
                    .putExtra("id", id).putExtra("name", name).putExtra("url", url)
                    .putExtra("ref", ref).putExtra("audio", audio)
                    .putExtra("expected", -1L).putExtra("sealed", sealed)
                    .putExtra("wifi", wifi).putExtra("plan", planStr)
                out.put("started", TransferService.start(applicationContext, req)).put("id", id)
            }
            "mux_long", "mux_trunc" -> {
                val v = File(folder, "long_v.mp4")
                val a = File(folder, if (action == "mux_trunc") "trunc_a.m4a" else "long_a.m4a")
                val target = File(folder, if (action == "mux_trunc") "trunc_out.mp4" else "joined_long.mp4")
                target.delete()
                val t0 = System.currentTimeMillis()
                var threw = false
                var err = ""
                try {
                    JoinTracks.join(v, a, target)
                } catch (e: Throwable) {
                    threw = true
                    err = (e.message ?: e.javaClass.simpleName).take(240)
                }
                out.put("threw", threw).put("error", err)
                    .put("elapsedMs", System.currentTimeMillis() - t0)
                    .put("guard_sample_test", JoinTracks.durationsMatch(3661000000L, 3661000000L, 3661000000L, 3541043083L))
                    .put("output", describe(target))
            }
            "stop_mux" -> {
                val target = File(folder, "stopped.mp4")
                target.delete()
                var count = 0L
                var rejected = false
                try {
                    JoinTracks.join(File(folder, "long_v.mp4"), File(folder, "long_a.m4a"), target) {
                        count++
                        count > 120L
                    }
                } catch (_: IOException) {
                    rejected = true
                }
                out.put("rejected", rejected).put("partialDeleted", !target.exists()).put("samples", count)
            }
            "start_doc" -> {
                val docUri = cmd.optString("docUri")
                val uri = android.net.Uri.parse(docUri)
                val name = cmd.optString("name", "doc-file.txt")
                val size = cmd.optLong("size", -1L)
                val id = sha256Hex("doc:" + docUri)
                val req = Intent(applicationContext, TransferService::class.java)
                    .putExtra("doc", uri).putExtra("id", id).putExtra("name", name)
                    .putExtra("size", size).putExtra("wifi", false).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION).apply { clipData = ClipData.newRawUri("doc", uri) }
                out.put("started", TransferService.start(applicationContext, req)).put("id", id)
            }
            else -> out.put("ping", "ok")
        }
        return out.put("ok", true)
    }

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        startMailbox()
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        startMailbox()
    }

    private fun startMailbox() {
        if (running.compareAndSet(false, true)) {
            Thread {
                try {
                    val inbox = File(filesDir, "probe_inbox.json")
                    var lastStamp = -1L
                    while (true) {
                        Thread.sleep(300L)
                        try {
                            if (!inbox.isFile || inbox.length() == 0L) continue
                            val stamp = inbox.lastModified() * 1000 + inbox.length()
                            if (stamp == lastStamp) continue
                            val text = inbox.readText().trim()
                            if (!text.startsWith("{")) continue
                            lastStamp = stamp
                            val cmd = JSONObject(text)
                            val cmdId = cmd.optString("cmdId", "")
                            if (cmdId.isEmpty()) continue
                            val work = {
                                val resp = try {
                                    handle(cmd)
                                } catch (e: Throwable) {
                                    JSONObject().put("cmdId", cmdId).put("ok", false)
                                        .put("fatal", (e.message ?: e.javaClass.simpleName).take(200))
                                }
                                val tmp = File(filesDir, "probe_outbox_${cmdId}.tmp")
                                tmp.writeText(resp.toString())
                                tmp.renameTo(File(filesDir, "probe_outbox_${cmdId}.json"))
                                Unit
                            }
                            if (cmd.optString("action") in setOf("mux_long", "mux_trunc", "stop_mux")) {
                                muxWorker.execute(work)
                            } else {
                                work()
                            }
                        } catch (_: Throwable) {
                            Thread.sleep(300)
                        }
                    }
                } catch (_: Throwable) {
                    running.set(false)
                }
            }.apply { isDaemon = true; start() }
        }
    }
}
