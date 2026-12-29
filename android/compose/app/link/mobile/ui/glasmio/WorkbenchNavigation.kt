package app.link.mobile

internal enum class PreviewTab { Home, Queue, Library, Comics, Files, LanSync, Settings }
internal enum class DockAction { Home, Queue, Library, Comics, Files, LanSync, Settings, Paste }

internal enum class PinnedModule(val key: String, val shortLabel: String, val fullLabel: String) {
    Library("library", "资源库", "智能资源库"),
    Comics("comics", "漫画", "漫画"),
    Files("files", "文件", "通用文件下载"),
    LanSync("lan_sync", "局域网", "局域网同步"),
    ;

    fun dockAction(): DockAction = when (this) {
        Library -> DockAction.Library
        Comics -> DockAction.Comics
        Files -> DockAction.Files
        LanSync -> DockAction.LanSync
    }

    fun previewTab(): PreviewTab = when (this) {
        Library -> PreviewTab.Library
        Comics -> PreviewTab.Comics
        Files -> PreviewTab.Files
        LanSync -> PreviewTab.LanSync
    }

    companion object {
        val DEFAULT: List<PinnedModule> = listOf(Library)
        const val MAX_PINNED = 2

        fun fromKey(key: String?): PinnedModule? = entries.firstOrNull { it.key == key }
    }
}

internal fun parsePinnedModules(raw: String?): List<PinnedModule> {
    if (raw == null) return PinnedModule.DEFAULT
    if (raw.isBlank()) return emptyList()
    return raw.split(',')
        .mapNotNull { PinnedModule.fromKey(it.trim()) }
        .distinct()
        .take(PinnedModule.MAX_PINNED)
}

internal fun serializePinnedModules(modules: List<PinnedModule>): String =
    modules.distinct().take(PinnedModule.MAX_PINNED).joinToString(",") { it.key }

internal data class DockEntry(val action: DockAction, val label: String)

internal fun customWorkbenchDock(pinned: List<PinnedModule>): List<DockEntry> {
    val clean = pinned.distinct().take(PinnedModule.MAX_PINNED)
    return buildList {
        add(DockEntry(DockAction.Home, "首页"))
        add(DockEntry(DockAction.Queue, "下载"))
        clean.forEach { add(DockEntry(it.dockAction(), it.shortLabel)) }
        add(DockEntry(DockAction.Settings, "我的"))
    }
}

internal fun workbenchDock(preview: Boolean) = if (preview) customWorkbenchDock(PinnedModule.DEFAULT)
else listOf(
    DockEntry(DockAction.Home, "首页"),
    DockEntry(DockAction.Queue, "队列"),
    DockEntry(DockAction.Settings, "设置"),
    DockEntry(DockAction.Paste, "解析"),
)

internal fun PreviewTab.dockAction() = when (this) {
    PreviewTab.Home -> DockAction.Home
    PreviewTab.Queue -> DockAction.Queue
    PreviewTab.Library -> DockAction.Library
    PreviewTab.Comics -> DockAction.Comics
    PreviewTab.Files -> DockAction.Files
    PreviewTab.LanSync -> DockAction.LanSync
    PreviewTab.Settings -> DockAction.Settings
}

internal fun PreviewTab.pinnedModuleOrNull(): PinnedModule? = when (this) {
    PreviewTab.Library -> PinnedModule.Library
    PreviewTab.Comics -> PinnedModule.Comics
    PreviewTab.Files -> PinnedModule.Files
    PreviewTab.LanSync -> PinnedModule.LanSync
    else -> null
}

internal fun DockAction.destination(current: PreviewTab) = when (this) {
    DockAction.Home, DockAction.Paste -> PreviewTab.Home
    DockAction.Queue -> PreviewTab.Queue
    DockAction.Library -> PreviewTab.Library
    DockAction.Comics -> PreviewTab.Comics
    DockAction.Files -> PreviewTab.Files
    DockAction.LanSync -> PreviewTab.LanSync
    DockAction.Settings -> PreviewTab.Settings
}

internal val taskFilters = listOf("全部", "未完成", "已完成", "需处理")

internal fun matchesTask(filter: Int, done: Boolean, attention: Boolean) = when (filter) {
    1 -> !done
    2 -> done
    3 -> !done && attention
    else -> true
}

internal class IncomingShare(val text: String)

internal fun shareNeedsConfirmation(draft: String, incoming: String, hasResults: Boolean) =
    hasResults || (draft.isNotBlank() && draft != incoming)

internal data class QueueTarget(val phase: String, val generation: String?, val revision: Int = 0) {
    val removable get() = phase == "排队中" || phase == "已暂停"
    val pausable get() = phase == "排队中" || phase == "传输中"
    val resumable get() = phase == "已暂停"

    fun unchanged(current: String, token: String?, finished: Boolean) =
        !finished && current == phase && generation == token
}

internal fun visibleSelection(selected: Set<String>, visible: Collection<String>) =
    selected.intersect(visible.toSet())

internal fun confirmedSelection(expected: Set<String>, current: Set<String>) =
    expected.isNotEmpty() && expected == current

internal data class DiscardGuard(val target: QueueTarget, val journal: Boolean) {
    fun permits(current: QueueTarget, hasJournal: Boolean, completed: Boolean, writing: Boolean) =
        !completed && !writing && journal == hasJournal && target == current &&
            (current.removable || current.phase.isEmpty())
}
