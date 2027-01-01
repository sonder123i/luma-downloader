package app.link.mobile

/** Only timestamps, elapsed milliseconds and success flags are persisted. */
internal class ComicSourcePolicy(savedOrder: String, disabled: Set<String>, private val now: () -> Long = System::currentTimeMillis) {
    companion object {
        const val COPY = "copy4000"
        val defaults = listOf("zaimanhua", "mangadex", "baozimh", "komiic", "weebcentral", COPY)
    }
    private data class Sample(val at: Long, val ms: Int, val ok: Boolean)
    private val samples = mutableMapOf<String, List<Sample>>()
    val order = (savedOrder.split(',') + defaults).filter { it in defaults }.distinct().toMutableList()
    val hidden = disabled.intersect(defaults.toSet()).toMutableSet()
    init {
        if (order.all { it in hidden }) hidden.remove(defaults.first())
    }

    fun restore(id: String, value: String) {
        samples[id] = value.split(',').takeLast(12).mapNotNull { entry ->
            val fields = entry.split(':')
            if (fields.size != 3 || fields[2] !in listOf("0", "1")) return@mapNotNull null
            val at = fields[0].toLongOrNull() ?: return@mapNotNull null
            val ms = fields[1].toIntOrNull()?.takeIf { it in 0..300000 } ?: return@mapNotNull null
            Sample(at, ms, fields[2] == "1")
        }
    }
    private fun recent(id: String): List<Sample> {
        val time = now()
        return samples[id].orEmpty().filter { time - it.at in 0L until 86_400_000L }
    }
    fun record(id: String, ms: Long, error: String?): String? {
        if (id !in defaults || error in setOf("cancelled", "paused", "source_disabled", "no_results",
                "catalog_login_required", "no_chapters", "empty_selection", "invalid_input", "chapter_missing", "download_forbidden")) return null
        val list = recent(id).takeLast(11) + Sample(now(), ms.coerceIn(0, 300000).toInt(), error == null)
        samples[id] = list
        return list.joinToString(",") { "${it.at}:${it.ms}:${if (it.ok) 1 else 0}" }
    }
    fun tier(id: String, cooling: Boolean): Int {
        if (id in hidden) return 3
        if (id == COPY) return 2
        val list = recent(id)
        val streak = list.takeLast(2)
        val low = list.size >= 4 && list.count { it.ok } * 2 < list.size
        return if (cooling || (streak.size == 2 && (streak.all { !it.ok } ||
                streak.all { it.ms >= 6000 } || (low && !streak.all { it.ok })))) 1 else 0
    }
    fun summary(id: String): String {
        val list = recent(id)
        if (list.isEmpty()) return "暂无记录"
        val ok = list.filter { it.ok }
        val rate = "${ok.size * 100 / list.size}% 成功 · ${list.size} 次"
        return if (ok.isEmpty()) rate else "$rate · 均值 ${ok.map { it.ms }.average().toInt()} ms"
    }
}
