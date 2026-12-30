package app.link.mobile

internal enum class ListOutput(val label: String, val side: RecoveryPlan.Kind? = null) {
    VIDEO("视频"), AUDIO("原音轨 M4A"), SRT("字幕 SRT", RecoveryPlan.Kind.BILI_SRT),
    ASS("弹幕 ASS", RecoveryPlan.Kind.BILI_ASS), XML("原始 XML", RecoveryPlan.Kind.BILI_XML)
}

internal data class ArchiveRow(val entry: BiliListParser.ArchiveEntry, val part: PublicMedia.Part?) {
    val subtitle = if (part == null) entry.videoId() else "P${part.pageInBvid} · ${part.title}"
    val seconds = part?.durationSec ?: entry.durationSec
    val key = if (part == null) entry.videoId() else "${entry.videoId()}:${part.cid}"
}

internal data class BiliListCardState(
    val loading: Boolean = false,
    val error: String? = null,
    val target: BiliListParser.Target? = null,
    val title: String = "",
    val archives: List<BiliListParser.ArchiveEntry> = emptyList(),
    val bangumi: List<BiliListParser.BangumiEp> = emptyList(),
    val skippedCount: Int = 0,
    val truncatedNote: String = "",
    val checkedKeys: Set<String> = emptySet(),
    val targetQuality: Int = 0,
    val outputs: Set<ListOutput> = setOf(ListOutput.VIDEO),
    val expanded: Map<String, List<PublicMedia.Part>> = emptyMap(),
    val expanding: String? = null,
    val wifiOnly: Boolean = false,
    val batchBusy: Boolean = false,
    val authEpoch: Long = 0L,
) {
    fun rows() = archives.flatMap { entry ->
        expanded[entry.videoId()]?.map { ArchiveRow(entry, it) } ?: listOf(ArchiveRow(entry, null))
    }
}

internal data class BiliOpusCardState(
    val loading: Boolean = false,
    val error: String? = null,
    val gallery: BiliOpusParser.Gallery? = null,
    val selectedIdentities: Set<String> = emptySet(),
    val includeLive: Boolean = false,
    val wifiOnly: Boolean = false,
    val enqueueBusy: Boolean = false,
)
