package app.link.mobile

import android.content.ContentProvider
import android.content.ContentValues
import android.database.Cursor
import android.net.Uri
import android.os.ParcelFileDescriptor
import java.io.File

/** Fixture-only provider that serves a slow blocking pipe and requires caller URI grant check. */
class SlowDocProvider : ContentProvider() {
    override fun onCreate(): Boolean = true
    override fun getType(uri: Uri): String = "application/octet-stream"
    override fun query(uri: Uri, p: Array<String>?, s: String?, a: Array<String>?, sort: String?): Cursor? = null
    override fun insert(uri: Uri, values: ContentValues?): Uri? = null
    override fun delete(uri: Uri, s: String?, a: Array<String>?): Int = 0
    override fun update(uri: Uri, values: ContentValues?, s: String?, a: Array<String>?): Int = 0

    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor? {
        val pipe = ParcelFileDescriptor.createPipe()
        Thread {
            try {
                java.io.FileOutputStream(pipe[1].fileDescriptor).use { w ->
                    // Write 64 KiB slowly for 60 seconds (never finishes quickly)
                    val chunk = ByteArray(65536) { (it % 251).toByte() }
                    repeat(1000) {
                        Thread.sleep(60)
                        w.write(chunk)
                        w.flush()
                    }
                }
            } catch (_: Throwable) {}
        }.start()
        return pipe[0]
    }
}
