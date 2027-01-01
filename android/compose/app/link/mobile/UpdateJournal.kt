package app.link.mobile

import android.content.SharedPreferences
import androidx.core.content.edit
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

internal data class UpdateNote(val code: Int, val version: String, val notes: String)

internal class UpdateJournal(private val prefs: SharedPreferences) {
    fun record(installed: Int, version: String, saved: AndroidUpdateManifest?): List<UpdateNote> {
        val old = prefs.getInt("seen_version", 0)
        val notes = runCatching {
            val array = JSONArray(prefs.getString("notes", "[]"))
            List(array.length()) { index ->
                val row = array.getJSONObject(index)
                UpdateNote(row.getInt("code"), row.getString("version"), row.getString("notes"))
            }
        }.getOrDefault(emptyList())
        if (installed <= 0 || installed == old) return notes
        val matched = saved?.takeIf { it.versionCode == installed && it.version == version }
        val current = UpdateNote(installed, version, matched?.releaseNotes.orEmpty())
        val result = listOf(current) + notes.filter { it.code != installed }.take(9)
        val array = JSONArray()
        result.forEach { array.put(JSONObject().put("code", it.code).put("version", it.version).put("notes", it.notes)) }
        prefs.edit {
            putInt("seen_version", installed).putString("notes", array.toString())
            if (matched != null || old in 1 until installed) putInt("welcome", installed)
            else remove("welcome")
        }
        return result
    }

    fun track(manifest: AndroidUpdateManifest) {
        val name = AndroidUpdater.downloadFileName(manifest) ?: return
        prefs.edit { putInt("owned:$name", manifest.versionCode) }
    }

    fun cleanup(directory: File, installed: Int, saved: AndroidUpdateManifest?) {
        saved?.let { track(it) }
        if (installed <= 0) return
        prefs.edit {
            for ((key, code) in prefs.all) {
                if (!key.startsWith("owned:") || code !is Int || code !in 1..installed) continue
                if (AndroidUpdateFiles.removeInstalled(directory, key.removePrefix("owned:"), code, installed)) {
                    remove(key).remove("later_$code")
                }
            }
        }
    }
}
