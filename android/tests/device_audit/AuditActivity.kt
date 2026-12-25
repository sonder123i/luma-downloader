package app.link.mobile

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.net.Uri
import android.os.Bundle
import androidx.lifecycle.SavedStateHandle
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.first
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest

/** Only compiled into the disposable fixture. One cold process per action. */
class AuditActivity : Activity() {
    companion object {
        lateinit var dir: File
        lateinit var action: String
        lateinit var key: String
        val payload = ByteArray(262144) { (it % 251).toByte() }
        @JvmStatic fun synthetic() = true
        fun report(text: String) { File(dir,"result").writeText("$key/$action $text") }
        @JvmStatic fun stopAt(point: String, uri: String) {
            if (action != point) return
            report("STOP $uri")
            Thread.sleep(90000)
            error("host did not interrupt")
        }
        @JvmStatic fun rejectCommit(p: SharedPreferences, id: String, uri: String): Boolean {
            if (action != "commit") return false
            // Simulate memory already changed, completion durability unknown.
            p.edit().putString("$id.file", uri).apply()
            report("STOP $uri")
            return true
        }
        fun open(context: Context, uri: Uri) = when (action) {
            "denied" -> throw SecurityException()
            "nullfd" -> null
            else -> context.contentResolver.openFileDescriptor(uri,"r")
        }
        @JvmStatic fun fetch(file: File, raw: String, ref: String?) {
            if (key == "bili") {
                if (action == "bili") {
                    check(ref!!.endsWith("p=2"))
                    report("STOP BILI")
                    Thread.sleep(90000)
                    error("host did not interrupt")
                }
                check(action == "resume" && raw.endsWith("/new.mp4") && ref!!.endsWith("p=1"))
            }
            File(dir,"$key.count").appendText("x")
            file.writeBytes(payload)
        }
        @JvmStatic fun response(path: String): JSONObject {
            if (path.startsWith("web-interface/")) {
                val pages = when (action) {
                    "bili" -> "{page:1,cid:81},{page:2,cid:93}"
                    "missing" -> "{page:1,cid:81}"
                    else -> "{page:1,cid:93},{page:2,cid:81}"
                }
                return JSONObject("{bvid:'BV1234567890',aid:23,title:'Audit',pages:[$pages]}")
            }
            check(path.contains("cid=93"))
            val quality = if (action == "lower") 32 else 64
            val file = if (action == "bili") "old" else "new"
            return JSONObject("{quality:$quality,format:'mp4',durl:[{url:'https://cdn.bilivideo.com/$file.mp4'}]}")
        }
    }

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        dir = filesDir
        key = intent.getStringExtra("key")!!
        action = intent.getStringExtra("action")!!
        require(key in setOf("before","after","commit","bili"))
        val prefs = getSharedPreferences(TransferService.STORE, MODE_PRIVATE)
        val id = DirectBatch.Item.id(if (key=="bili") "bili:BV1234567890:93:64" else key)
        val folder = File(dir,"transfers/$id")
        val vm = LinkViewModel(application,SavedStateHandle())
        MainScope().launch {
            try {
                withTimeout(35000) {
                    when (action) {
                        "before","after","commit" -> withContext(Dispatchers.IO) {
                            check(TransferService.start(application,Intent(application,TransferService::class.java)
                                .putExtra("id",id).putExtra("name","audit-$key.bin")
                                .putExtra("url","https://example.invalid/test")))
                        }
                        "bili" -> {
                            val video=PublicMedia.inspect("https://www.bilibili.com/video/BV1234567890/?p=2")
                            val part=video.parts[video.index]
                            vm.enqueueBili(video,part,PublicMedia.stream(video,part,64))
                        }
                        "missing","lower","resume" -> {
                            val card=vm.uiState.first { s -> s.taskCards.any { it.id==id } }.taskCards.first { it.id==id }
                            check(card.canResume && !TransferService.scheduled(id))
                            val event=async(start=CoroutineStart.UNDISPATCHED) { vm.events.first { it is UiEvent.Toast } as UiEvent.Toast }
                            vm.resumeTask(id)
                            val message=event.await().message
                            if(action=="resume") check(message.contains("已重新排队"))
                            else {
                                check(message.contains(if(action=="missing") "缺失" else "不可用"))
                                check(!TransferService.scheduled(id) && !prefs.contains("$id.file"))
                                report("BLOCKED")
                                return@withTimeout
                            }
                        }
                    }
                    while (action in listOf("before","after","commit","bili")) delay(250)
                    val card=vm.uiState.first { s -> s.taskCards.any { it.id==id && it.canOpen } }
                        .taskCards.first { it.id==id }
                    check(!card.canResume && !card.canRestoreSealed)
                    val uri=prefs.getString("$id.file",null)!!
                    check(!Publication.journal(folder).exists() && !File(folder,"primary").exists())
                    val event=async(start=CoroutineStart.UNDISPATCHED) { vm.events.first() }
                    vm.openCompletedTask(id)
                    val value=event.await()
                    if (action=="denied" || action=="nullfd") {
                        check(value is UiEvent.Toast && value.message.contains("已保留"))
                    } else check(value is UiEvent.OpenUri && value.uri.toString()==uri)
                    check(prefs.getString("$id.file",null)==uri)
                    val bytes=contentResolver.openInputStream(Uri.parse(uri))!!.use { it.readBytes() }
                    check(bytes.contentEquals(payload) && File(dir,"$key.count").readText()=="x")
                    val hash=MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
                    report("PASS $uri $hash")
                }
            } catch (e: Exception) {
                report("FAIL "+e.javaClass.simpleName+" "+e.stackTrace.take(3).joinToString { it.fileName+":"+it.lineNumber })
            }
        }
    }
}
