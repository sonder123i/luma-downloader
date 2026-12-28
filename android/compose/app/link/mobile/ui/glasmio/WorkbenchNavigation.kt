package app.link.mobile

internal enum class PreviewTab { Home, Queue, Settings }
internal enum class DockAction { Home, Queue, Library, Settings, Paste }

internal data class DockEntry(val action: DockAction, val label: String)

internal fun workbenchDock(preview: Boolean) = if (preview) listOf(
    DockEntry(DockAction.Home, "首页"),
    DockEntry(DockAction.Queue, "下载"),
    DockEntry(DockAction.Library, "资源库"),
    DockEntry(DockAction.Settings, "我的"),
) else listOf(
    DockEntry(DockAction.Home, "首页"),
    DockEntry(DockAction.Queue, "队列"),
    DockEntry(DockAction.Settings, "设置"),
    DockEntry(DockAction.Paste, "解析"),
)

internal fun PreviewTab.dockAction() = when (this) {
    PreviewTab.Home -> DockAction.Home
    PreviewTab.Queue -> DockAction.Queue
    PreviewTab.Settings -> DockAction.Settings
}

internal fun DockAction.destination(current: PreviewTab) = when (this) {
    DockAction.Home, DockAction.Paste -> PreviewTab.Home
    DockAction.Queue -> PreviewTab.Queue
    DockAction.Settings -> PreviewTab.Settings
    DockAction.Library -> current // The library is pushed above the current tab.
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
