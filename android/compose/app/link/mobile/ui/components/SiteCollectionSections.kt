package app.link.mobile.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Image
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.BiliListCardState
import app.link.mobile.ListOutput
import androidx.compose.runtime.remember
import app.link.mobile.BiliOpusCardState
import app.link.mobile.CnMediaModels
import app.link.mobile.CnSeriesCardState
import app.link.mobile.WorkPoster
import app.link.mobile.TransferPreference
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme
import java.util.Locale

private fun durationText(sec: Long): String = when {
    sec >= 3600 -> String.format(Locale.ROOT, "%d:%02d:%02d", sec / 3600, (sec % 3600) / 60, sec % 60)
    sec > 0 -> String.format(Locale.ROOT, "%02d:%02d", sec / 60, sec % 60)
    else -> ""
}

@Composable
internal fun CnSeriesSection(
    cardId: Int,
    state: CnSeriesCardState,
    onRetry: () -> Unit,
    onCancel: () -> Unit,
    onToggleEpisode: (String) -> Unit,
    onSelectAll: (Boolean) -> Unit,
    onResolve: () -> Unit,
    onMissing: () -> Unit,
    onClearResolved: () -> Unit,
    onToggleResolvedItem: (String, String) -> Unit,
    onWifi: (Boolean) -> Unit,
    onEnqueue: () -> Unit,
) {
    val canEditEpisodes = !state.resolving && !state.enqueueBusy && state.resolved.isEmpty()
    val p = LumaTheme.palette
    Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
        when {
            state.loading -> {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    CircularProgressIndicator(strokeWidth = 2.dp, color = p.accent, modifier = Modifier.size(18.dp))
                    Text("正在读取作品列表…", style = MaterialTheme.typography.bodyMedium, color = p.textPrimary)
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = onCancel) { Text("取消", color = p.textSecondary) }
                }
            }
            state.error != null && state.episodes.isEmpty() -> {
                Text(state.error, style = MaterialTheme.typography.bodySmall, color = p.danger)
                OutlinedButton(onClick = onRetry, shape = CircleShape) { Text("重试读取列表") }
            }
            else -> {
                Text(state.title.ifEmpty { "抖音合集" }, style = MaterialTheme.typography.titleLarge, color = p.textPrimary, maxLines = 2, overflow = TextOverflow.Ellipsis)
                Text(
                    "${state.pageNotice}共 ${state.episodes.size} 项。仅显示可核对的公开作品，每批最多解析 20 项。",
                    style = MaterialTheme.typography.labelSmall, color = p.textSecondary,
                )
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { onSelectAll(true) }, enabled = canEditEpisodes) { Text("勾选前 20 项", color = p.textPrimary) }
                    TextButton(onClick = { onSelectAll(false) }, enabled = canEditEpisodes) { Text("清空", color = p.textSecondary) }
                    Spacer(Modifier.weight(1f))
                    Text("已选 ${state.checkedIds.size} 项", style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                }
                LazyColumn(Modifier.fillMaxWidth().heightIn(max = 300.dp)) {
                    items(state.episodes, key = { it.id }) { ep ->
                        Row(
                            Modifier.fillMaxWidth().clickable(enabled = canEditEpisodes) { onToggleEpisode(ep.id) }.defaultMinSize(minHeight = 44.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Checkbox(checked = ep.id in state.checkedIds, onCheckedChange = { onToggleEpisode(ep.id) }, enabled = canEditEpisodes)
                            Text("第 ${ep.index} 项", style = MaterialTheme.typography.labelMedium, color = p.textSecondary, modifier = Modifier.padding(end = 8.dp))
                            Text(ep.title, style = MaterialTheme.typography.bodyMedium, color = p.textPrimary, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        }
                    }
                }
                if (!state.enqueueBusy) TransferPreference("仅使用 Wi-Fi", state.wifiOnly) { onWifi(it) }
                if (!state.resolving && state.resolved.isEmpty() && state.resolveProgress.isNotEmpty())
                    Text(state.resolveProgress, color = p.danger)
                if (state.resolved.isEmpty()) {
                    Button(
                        onClick = onResolve,
                        enabled = canEditEpisodes && state.checkedIds.isNotEmpty(),
                        shape = CircleShape,
                        modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = 46.dp),
                    ) { Text(if (state.resolving) state.resolveProgress else "解析已勾选作品（${state.checkedIds.size}）") }
                    if (state.resolving) {
                        TextButton(onClick = onCancel) { Text("取消解析", color = p.danger) }
                    }
                } else {
                    Text(state.resolveProgress, style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Text("已解析 ${state.resolved.size} 项", style = MaterialTheme.typography.titleSmall, color = p.textPrimary, modifier = Modifier.weight(1f))
                        TextButton(onClick = onMissing, enabled = !state.enqueueBusy) { Text("仅选缺项") }
                        TextButton(onClick = onClearResolved, enabled = !state.enqueueBusy) { Text("返回重选", color = p.textSecondary) }
                    }
                    Text("补选范围包括所有已解析作品的图片、视频、实况和音频。", style = MaterialTheme.typography.labelSmall)
                    LazyColumn(Modifier.fillMaxWidth().heightIn(max = 420.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        items(state.resolved, key = { it.videoId }) { item ->
                            val chosen = state.perPostSelections[item.videoId].orEmpty()
                            Surface(shape = RoundedCornerShape(14.dp), border = BorderStroke(0.5.dp, p.separator), color = p.bg) {
                                Column(Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                    Text("第 ${item.ordinal} 项 · ${item.epTitle}", style = MaterialTheme.typography.titleSmall, color = p.textPrimary, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                    item.post.items.forEach { media ->
                                        Row(
                                            Modifier.fillMaxWidth().clickable(enabled = !state.enqueueBusy) { onToggleResolvedItem(item.videoId, media.selection()) },
                                            verticalAlignment = Alignment.CenterVertically,
                                        ) {
                                            Checkbox(checked = media.selection() in chosen, onCheckedChange = { onToggleResolvedItem(item.videoId, media.selection()) }, enabled = !state.enqueueBusy)
                                            Text("${media.kind.label} · ${media.title}", style = MaterialTheme.typography.bodySmall, color = p.textPrimary, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Button(
                        onClick = onEnqueue,
                        enabled = !state.enqueueBusy && state.perPostSelections.values.any { it.isNotEmpty() },
                        shape = CircleShape,
                        modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = 46.dp),
                    ) { Text(if (state.enqueueBusy) "正在加入队列…" else "确认下载已勾选媒体") }
                    val picks = state.perPostSelections.values
                    Text("已选 ${picks.count { it.isNotEmpty() }} 部作品 · ${picks.sumOf { it.size }} 个媒体项 · 大小待定",
                        style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                    if (state.enqueueBusy) TextButton(onClick = onCancel) { Text("停止加入，保留已提交任务") }
                }
            }
        }
    }
}

@Composable
internal fun BiliListSection(
    cardId: Int,
    state: BiliListCardState,
    onRetry: () -> Unit,
    onCancel: () -> Unit,
    onToggle: (String) -> Unit,
    onSelectVisible: (List<String>, Boolean) -> Unit,
    onOutput: (ListOutput) -> Unit,
    onExpand: (String) -> Unit,
    onQuality: (Int) -> Unit,
    onWifi: (Boolean) -> Unit,
    onEnqueue: () -> Unit,
) {
    val p = LumaTheme.palette
    val target = state.target
    val isBangumi = target?.kind == app.link.mobile.BiliListParser.Kind.BANGUMI
    Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
        WorkPoster("哔哩哔哩", null, state.title.ifEmpty { "B 站合集 / 列表" }, "https://www.bilibili.com/", state.loading, "${state.checkedKeys.size} 项")
        when {
            state.loading -> {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    CircularProgressIndicator(strokeWidth = 2.dp, color = p.accent, modifier = Modifier.size(18.dp))
                    Text("正在读取列表…", style = MaterialTheme.typography.bodyMedium, color = p.textPrimary)
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = onCancel) { Text("取消", color = p.textSecondary) }
                }
            }
            state.error == null && state.target == null -> {
                OutlinedButton(onClick = onRetry) { Text("读取 B 站列表") }
            }
            state.error != null && state.archives.isEmpty() && state.bangumi.isEmpty() -> {
                Text(state.error, style = MaterialTheme.typography.bodySmall, color = p.danger)
                OutlinedButton(onClick = onRetry, shape = CircleShape) { Text("重试") }
            }
            else -> {
                Text(state.title, style = MaterialTheme.typography.titleLarge, color = p.textPrimary, maxLines = 2, overflow = TextOverflow.Ellipsis)
                val rows = remember(state.archives, state.expanded) { state.rows() }
                val totalCount = if (isBangumi) state.bangumi.size else rows.size
                val note = buildString {
                    append("列表共 $totalCount 项")
                    if (state.skippedCount > 0) append("，已过滤失效/预告/嵌套 ${state.skippedCount} 项")
                    if (state.truncatedNote.isNotEmpty()) append("（${state.truncatedNote}）")
                }
                Text(note, style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                val visibleKeys = if (isBangumi) state.bangumi.take(100).map { "ep:${it.epId}" } else rows.take(100).map { it.key }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { onSelectVisible(visibleKeys, true) }, enabled = !state.batchBusy) { Text("全选前 100", color = p.textPrimary) }
                    TextButton(onClick = { onSelectVisible(visibleKeys, false) }, enabled = !state.batchBusy) { Text("清空", color = p.textSecondary) }
                    Spacer(Modifier.weight(1f))
                    Text("已选 ${state.checkedKeys.size}", style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                }
                if (!isBangumi) Text("可同时选择多种格式，再点一次取消", style = MaterialTheme.typography.labelSmall)
                if (!isBangumi) Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState())) {
                    ListOutput.entries.forEach { mode ->
                        TextButton(onClick = { onOutput(mode) }, enabled = !state.batchBusy) {
                            Text((if (mode in state.outputs) "✓ " else "") + mode.label, color = if (mode in state.outputs) p.accent else p.textPrimary)
                        }
                    }
                }
                if (ListOutput.VIDEO in state.outputs) Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("目标画质", style = MaterialTheme.typography.labelMedium, color = p.textSecondary)
                    listOf(0 to "自动", 120 to "4K", 116 to "1080P60", 112 to "1080P+", 80 to "1080P", 64 to "720P", 32 to "480P").forEach { (q, label) ->
                        TextButton(onClick = { onQuality(q) }, enabled = !state.batchBusy) {
                            Text(label, color = if (state.targetQuality == q) p.accent else p.textPrimary, style = MaterialTheme.typography.labelMedium)
                        }
                    }
                }
                LazyColumn(Modifier.fillMaxWidth().heightIn(max = 320.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    if (isBangumi) {
                        items(state.bangumi, key = { "ep:${it.epId}" }) { ep ->
                            val key = "ep:${ep.epId}"
                            Row(
                                Modifier.fillMaxWidth().clickable(enabled = !state.batchBusy) { onToggle(key) }.defaultMinSize(minHeight = 44.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Checkbox(checked = key in state.checkedKeys, onCheckedChange = { onToggle(key) }, enabled = !state.batchBusy)
                                Column(Modifier.weight(1f)) {
                                    Text(ep.title, style = MaterialTheme.typography.bodyMedium, color = p.textPrimary, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                    Text("EP ${ep.epId} · 正片 · ${durationText(ep.durationSec)}", style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                                }
                            }
                        }
                    } else {
                        items(rows, key = { it.key }) { row ->
                            val entry = row.entry
                            val key = row.key
                            Row(
                                Modifier.fillMaxWidth().clickable(enabled = !state.batchBusy) { onToggle(key) }.defaultMinSize(minHeight = 44.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Checkbox(checked = key in state.checkedKeys, onCheckedChange = { onToggle(key) }, enabled = !state.batchBusy)
                                Column(Modifier.weight(1f)) {
                                    Text(entry.title, style = MaterialTheme.typography.bodyMedium, color = p.textPrimary, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                    Text("${row.subtitle} · ${durationText(row.seconds)}",
                                        style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                                }
                                if (key == entry.videoId()) {
                                    TextButton(onClick = { onExpand(key) }, enabled = !state.batchBusy && state.expanding == null) {
                                        Text(if (state.expanding == key) "读取中…" else "展开分 P")
                                    }
                                }
                            }
                        }
                    }
                }
                TransferPreference("仅使用 Wi-Fi", state.wifiOnly) { onWifi(it) }
                if (state.expanding != null) TextButton(onClick = onCancel) { Text("取消读取分 P") }
                if (!isBangumi && state.checkedKeys.isNotEmpty()) {
                    val selected = remember(rows, state.checkedKeys) { rows.filter { it.key in state.checkedKeys } }
                    val firstOnly = selected.count { it.part == null }
                    val posts = selected.map { it.entry.videoId() }.distinct().size
                    Text("$posts 个投稿 · ${selected.size} 个分 P · 计划 ${selected.size * state.outputs.size} 个文件 · 大小待定",
                        style = MaterialTheme.typography.bodySmall, color = p.textPrimary)
                    if (firstOnly > 0) Text("其中 $firstOnly 个投稿未展开，只下载 P1。需要其他分 P 请先展开。",
                        style = MaterialTheme.typography.bodySmall, color = p.accent)
                }
                if (state.batchBusy) TextButton(onClick = onCancel) { Text("停止加入，保留已提交任务") }
                if (ListOutput.VIDEO in state.outputs) Text("指定画质不可用时保留勾选，选择自动可使用可用画质。", style = MaterialTheme.typography.labelSmall)
                if (isBangumi) {
                    Text("番剧将请求播放接口并严格拒绝试看片段；大会员专享或地区限制会如实报失败原因，未登录账号不会读取付费全片。", style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                } else {
                    Text("展开后逐 P 勾选，每批最多 100 项。字幕和弹幕单独保存，能否获取以任务结果为准。", style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                }
                Button(
                    onClick = onEnqueue,
                    enabled = !state.batchBusy && state.expanding == null && state.outputs.isNotEmpty() && state.checkedKeys.isNotEmpty(),
                    shape = CircleShape,
                    modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = 46.dp),
                ) { Text(if (state.batchBusy) "正在解析并入队…" else "下载所选（${state.checkedKeys.size * state.outputs.size} 个任务）") }
            }
        }
    }
}

@Composable
internal fun BiliOpusSection(
    cardId: Int,
    state: BiliOpusCardState,
    onRetry: () -> Unit,
    onCancel: () -> Unit,
    onToggleItem: (String) -> Unit,
    onSelectAll: (Boolean) -> Unit,
    onIncludeLive: (Boolean) -> Unit,
    onWifi: (Boolean) -> Unit,
    onEnqueue: () -> Unit,
) {
    val p = LumaTheme.palette
    val gallery = state.gallery
    val referer = if (gallery?.postId?.startsWith("cv") == true) "https://www.bilibili.com/read/${gallery.postId}/" else gallery?.let { "https://www.bilibili.com/opus/${it.postId}" } ?: "https://www.bilibili.com/"
    Column(verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
        WorkPoster("哔哩哔哩图文", gallery?.items?.firstOrNull()?.url, gallery?.title ?: "B 站动态 / 专栏", referer, state.loading, gallery?.let { "${it.items.size} 张" } ?: "")
        when {
            state.loading -> {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    CircularProgressIndicator(strokeWidth = 2.dp, color = p.accent, modifier = Modifier.size(18.dp))
                    Text("正在解析 B 站图文…", style = MaterialTheme.typography.bodyMedium, color = p.textPrimary)
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = onCancel) { Text("取消", color = p.textSecondary) }
                }
            }
            state.error != null || gallery == null -> {
                state.error?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = p.danger) }
                OutlinedButton(onClick = onRetry, shape = CircleShape) { Text(if (state.error == null) "读取图片" else "重试解析") }
            }
            else -> {
                Text(gallery.title, style = MaterialTheme.typography.titleLarge, color = p.textPrimary, maxLines = 3, overflow = TextOverflow.Ellipsis)
                Text(
                    buildString {
                        append("UP 主：${gallery.author} · ${gallery.items.size} 张原图")
                        val liveCount = gallery.items.count { it.liveUrl.isNotEmpty() }
                        if (liveCount > 0) append("（含 $liveCount 张实况）")
                        if (gallery.skippedCount > 0) append("，过滤重复/异常 ${gallery.skippedCount} 项")
                    },
                    style = MaterialTheme.typography.bodySmall, color = p.textSecondary,
                )
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton(onClick = { onSelectAll(true) }) { Text("全选", color = p.textPrimary) }
                    TextButton(onClick = { onSelectAll(false) }) { Text("清空", color = p.textSecondary) }
                }
                val rows = gallery.items.chunked(3)
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    rows.forEach { rowItems ->
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            rowItems.forEach { item ->
                                val checked = item.identity in state.selectedIdentities
                                Surface(
                                    shape = RoundedCornerShape(12.dp),
                                    border = BorderStroke(if (checked) 1.5.dp else 0.5.dp, if (checked) p.accent else p.separator),
                                    modifier = Modifier.weight(1f).clickable { onToggleItem(item.identity) },
                                ) {
                                    Column {
                                        LumaCoverImage(
                                            url = item.url, contentDescription = "图文原图", placeholderIcon = Icons.Rounded.Image, referer = referer,
                                            modifier = Modifier.fillMaxWidth().heightIn(min = 80.dp, max = 96.dp),
                                        )
                                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                                            Checkbox(checked = checked, onCheckedChange = { onToggleItem(item.identity) }, modifier = Modifier.size(32.dp))
                                            Text(if (item.liveUrl.isNotEmpty()) "实况" else "原图", style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                                        }
                                    }
                                }
                            }
                            repeat(3 - rowItems.size) { Spacer(Modifier.weight(1f)) }
                        }
                    }
                }
                val liveCount = gallery.items.count { it.liveUrl.isNotEmpty() }
                if (liveCount > 0) {
                    TransferPreference("同时下载实况视频（MP4）", state.includeLive) { onIncludeLive(it) }
                }
                TransferPreference("仅使用 Wi-Fi", state.wifiOnly) { onWifi(it) }
                Button(
                    onClick = onEnqueue,
                    enabled = !state.enqueueBusy && state.selectedIdentities.isNotEmpty(),
                    shape = CircleShape,
                    modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = 46.dp),
                ) { Text(if (state.enqueueBusy) "正在加入队列…" else "下载已选图片（${state.selectedIdentities.size}）") }
            }
        }
    }
}
