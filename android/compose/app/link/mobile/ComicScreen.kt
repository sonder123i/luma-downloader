package app.link.mobile

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.MenuBook
import androidx.compose.material.icons.rounded.FolderOpen
import androidx.compose.material.icons.rounded.Queue
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.ui.components.LumaEmptyState
import app.link.mobile.ui.components.LumaHairline
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.components.LumaStatusPill
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
internal fun ComicScreen(
    controller: ComicController,
    modifier: Modifier = Modifier,
) {
    val st by controller.state.collectAsState()
    var input by remember { mutableStateOf("") }
    val p = LumaTheme.palette
    val fieldColors = OutlinedTextFieldDefaults.colors(
        focusedContainerColor = p.surface,
        unfocusedContainerColor = p.surface,
        disabledContainerColor = p.surface.copy(alpha = 0.6f),
        focusedBorderColor = p.accent,
        unfocusedBorderColor = p.separator,
        disabledBorderColor = p.separator,
        focusedTextColor = p.textPrimary,
        unfocusedTextColor = p.textPrimary,
        cursorColor = p.accent,
    )

    val chapterRows = remember(
        st.selectedKeys, st.previewKey, st.selectedGroup, st.sortDesc, st.filterText,
        st.workTitle, st.chapterTotal,
    ) { controller.visibleChapterRows() }

    val treeLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocumentTree(),
    ) { uri -> if (uri != null) controller.importLocalTree(uri) }

    LaunchedEffect(st.sourceCooldownSec > 0) {
        while (st.sourceCooldownSec > 0) {
            kotlinx.coroutines.delay(1000L)
            controller.refreshSourceHealth()
        }
    }

    val activeTaskCount = st.tasks.count {
        it.status in listOf("downloading", "packaging", "queued", "paused", "resolving", "verifying")
    }
    val compactHeight = LocalConfiguration.current.screenHeightDp < 520

    Column(
        modifier = modifier
            .fillMaxSize()
            .background(p.bg)
            .padding(horizontal = LumaSpace.Lg),
        verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
    ) {
        // Unified segmented tab bar matching TasksSurface / GeneralDownloadScreen
        Surface(
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 6.dp),
            shape = CircleShape,
            color = p.surface,
            border = BorderStroke(0.5.dp, p.separator),
        ) {
            Row(
                modifier = Modifier.padding(3.dp),
                horizontalArrangement = Arrangement.spacedBy(2.dp),
            ) {
                listOf(
                    0 to "选话",
                    1 to if (activeTaskCount > 0) "任务 ($activeTaskCount)" else "任务",
                    2 to "成品库",
                ).forEach { (idx, label) ->
                    val selected = st.pageTab == idx
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .height(38.dp)
                            .clip(CircleShape)
                            .background(if (selected) p.activePill else androidx.compose.ui.graphics.Color.Transparent)
                            .clickable {
                                controller.setPageTab(idx)
                                if (idx == 2) controller.refreshLibrary()
                            },
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            text = label,
                            style = MaterialTheme.typography.labelLarge,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                            color = if (selected) p.textPrimary else p.textSecondary,
                            maxLines = 1,
                        )
                    }
                }
            }
        }

        if (st.pageTab != 0) {
            ComicStatusSection(st = st, controller = controller)
        }

        when (st.pageTab) {
            0 -> Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                LazyColumn(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(0.dp),
                ) {
                    item(key = "status") {
                        ComicStatusSection(
                            st = st,
                            controller = controller,
                            modifier = Modifier.padding(bottom = 6.dp),
                        )
                    }

                    item(key = "controls") {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(bottom = 6.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                OutlinedTextField(
                                    value = input,
                                    onValueChange = { input = it },
                                    modifier = Modifier.weight(1f),
                                    singleLine = true,
                                    enabled = st.onlineEnabled && !st.busy,
                                    shape = RoundedCornerShape(14.dp),
                                    colors = fieldColors,
                                    placeholder = { Text("漫画关键词或链接", style = MaterialTheme.typography.bodySmall, color = p.textMuted) },
                                )
                                Button(
                                    onClick = { controller.searchOrOpen(input) },
                                    enabled = st.onlineEnabled && !st.busy && input.isNotBlank(),
                                    shape = CircleShape,
                                    colors = ButtonDefaults.buttonColors(
                                        containerColor = MaterialTheme.colorScheme.primary,
                                        contentColor = MaterialTheme.colorScheme.onPrimary,
                                    ),
                                    modifier = Modifier.defaultMinSize(minHeight = 48.dp),
                                ) { Text(if (st.busy) "解析中" else "获取", maxLines = 1) }
                            }

                            FlowRow(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                                verticalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                OutlinedButton(
                                    onClick = { treeLauncher.launch(null) },
                                    enabled = !st.busy,
                                    shape = CircleShape,
                                    border = BorderStroke(0.5.dp, p.separator),
                                    modifier = Modifier.defaultMinSize(minHeight = 44.dp),
                                ) {
                                    Icon(Icons.Rounded.FolderOpen, contentDescription = null, tint = p.textPrimary, modifier = Modifier.size(16.dp))
                                    Spacer(Modifier.width(5.dp))
                                    Text("本地图片目录", style = MaterialTheme.typography.labelMedium, color = p.textPrimary, maxLines = 1)
                                }
                                OutlinedButton(
                                    onClick = { controller.refreshCatalog() },
                                    enabled = !st.busy && st.workTitle.isNotEmpty() && !st.isLocal,
                                    shape = CircleShape,
                                    border = BorderStroke(0.5.dp, p.separator),
                                    modifier = Modifier.defaultMinSize(minHeight = 44.dp),
                                ) {
                                    Icon(Icons.Rounded.Refresh, contentDescription = null, tint = p.textPrimary, modifier = Modifier.size(16.dp))
                                    Spacer(Modifier.width(5.dp))
                                    Text("刷新目录", style = MaterialTheme.typography.labelMedium, color = p.textPrimary, maxLines = 1)
                                }
                            }

                            if (st.workTitle.isNotEmpty()) {
                                LumaInsetGroup(cornerRadius = 16.dp, containerColor = p.surface) {
                                    Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                        Text(st.workTitle, style = MaterialTheme.typography.titleMedium, color = p.textPrimary, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                        Text("作者：${st.workAuthor} · ${st.workSourceLabel} · ${st.workStatus}", style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                                        Text(
                                            "目录共 ${st.chapterTotal} 话 · 已选 ${st.selectedKeys.size}" + if (st.hiddenSelectedCount > 0) "（筛选隐藏 ${st.hiddenSelectedCount}）" else "",
                                            style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                            color = p.textMuted,
                                        )
                                    }
                                }
                            }

                            // Group filter & sort (scrollable horizontally to avoid wrapping/clipping)
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .horizontalScroll(rememberScrollState()),
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                ComicPillChip(selected = st.selectedGroup == "all", label = "全部", onClick = { controller.setFilterGroup("all") })
                                st.groups.take(4).forEach { (gid, label) ->
                                    ComicPillChip(selected = st.selectedGroup == gid, label = label, onClick = { controller.setFilterGroup(gid) })
                                }
                                ComicPillChip(
                                    selected = false,
                                    label = if (st.sortDesc) "倒序" else "正序",
                                    onClick = { controller.setSortDesc(!st.sortDesc) },
                                )
                            }

                            // Batch actions (horizontally scrollable, zero vertical char wrapping)
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .horizontalScroll(rememberScrollState()),
                                horizontalArrangement = Arrangement.spacedBy(2.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                TextButton(onClick = { controller.toggleAllVisible() }, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                                    Text("全选/取消", color = p.textPrimary, maxLines = 1)
                                }
                                TextButton(onClick = { controller.invertVisible() }, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                                    Text("反选", color = p.textPrimary, maxLines = 1)
                                }
                                TextButton(onClick = { controller.clearSelection() }, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                                    Text("清空", color = p.textPrimary, maxLines = 1)
                                }
                                TextButton(
                                    onClick = { controller.undo() },
                                    enabled = st.undoAvailable,
                                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                                ) {
                                    Text("撤销", color = if (st.undoAvailable) p.accent else p.textMuted, maxLines = 1)
                                }
                                TextButton(
                                    onClick = { controller.selectOnlyNotDownloaded() },
                                    enabled = st.canSelectUndownloaded,
                                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                                ) {
                                    Text("未下载", color = if (st.canSelectUndownloaded) p.textPrimary else p.textMuted, maxLines = 1)
                                }
                            }

                            OutlinedTextField(
                                value = st.filterText,
                                onValueChange = { controller.setFilterText(it) },
                                modifier = Modifier.fillMaxWidth(),
                                singleLine = true,
                                shape = RoundedCornerShape(14.dp),
                                colors = fieldColors,
                                placeholder = { Text("筛选章节（不清除已勾选）", style = MaterialTheme.typography.bodySmall, color = p.textMuted) },
                            )
                        }
                    }

                    if (chapterRows.isEmpty()) {
                        item(key = "empty_chapters") {
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(vertical = 28.dp),
                                contentAlignment = Alignment.Center,
                            ) {
                                Text(
                                    if (st.workTitle.isEmpty()) "搜索作品或选择本地图片目录后可在这里选话。" else "当前筛选下没有章节。",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = p.textMuted,
                                )
                            }
                        }
                    } else {
                        itemsIndexed(chapterRows, key = { _, it -> "${it.groupId}/${it.chapterId}" }) { idx, row ->
                            val key = "${row.groupId}/${row.chapterId}"
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .heightIn(min = 48.dp)
                                    .background(p.surface)
                                    .padding(horizontal = 4.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Checkbox(
                                    checked = row.checked,
                                    onCheckedChange = { controller.setChecked(key, it) },
                                    colors = CheckboxDefaults.colors(
                                        checkedColor = MaterialTheme.colorScheme.primary,
                                        checkmarkColor = MaterialTheme.colorScheme.onPrimary,
                                    ),
                                )
                                Text(
                                    text = row.title + if (key in st.downloadedKeys) " · 已下载" else "",
                                    modifier = Modifier
                                        .weight(1f)
                                        .clickable { controller.clickTitle(key) }
                                        .padding(vertical = 10.dp),
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = p.textPrimary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                                Text(
                                    if (row.pageCount > 0) "${row.pageCount}页" else row.groupTitle,
                                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                                    color = p.textMuted,
                                    modifier = Modifier.padding(end = 10.dp),
                                    maxLines = 1,
                                )
                            }
                            if (idx < chapterRows.lastIndex) {
                                LumaHairline(startIndent = 48.dp)
                            }
                        }
                    }

                    item(key = "output") {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(top = 6.dp, bottom = 8.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            LumaHairline()
                            FlowRow(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(vertical = 2.dp),
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                verticalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                ComicPillChip(selected = st.format == "cbz", label = "CBZ", onClick = { controller.setFormat("cbz") })
                                ComicPillChip(selected = st.format == "epub", label = "EPUB", onClick = { controller.setFormat("epub") })
                                ComicPillChip(selected = st.unitMode == "chapter", label = "每话独立", onClick = { controller.setUnitMode("chapter") })
                                ComicPillChip(selected = st.unitMode == "selection", label = "合卷", onClick = { controller.setUnitMode("selection") })
                                ComicPillChip(
                                    selected = st.direction == "rtl",
                                    label = if (st.direction == "rtl") "右至左" else "左至右",
                                    onClick = { controller.setDirection(if (st.direction == "rtl") "ltr" else "rtl") },
                                )
                            }
                            Text(
                                "成品 ${st.productCount} 个 · 预计大小 ${st.sizeText}\n示例：${st.sampleName} · 保存到 Download/LumaComics（不覆盖同名）",
                                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                color = p.textSecondary,
                            )
                            if (st.planProblems.isNotEmpty()) {
                                Text(st.planProblems.first(), color = p.danger, style = MaterialTheme.typography.bodySmall)
                            }
                            if (compactHeight) {
                                Button(
                                    onClick = { controller.startSelected() },
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .defaultMinSize(minHeight = 48.dp),
                                    shape = CircleShape,
                                    colors = ButtonDefaults.buttonColors(
                                        containerColor = MaterialTheme.colorScheme.primary,
                                        contentColor = MaterialTheme.colorScheme.onPrimary,
                                    ),
                                    enabled = st.enabled && st.planReady,
                                ) { Text("确认并开始${if (st.isLocal) "成书" else "下载"}") }
                            }
                        }
                    }
                }

                // Minimal primary action pinned at the bottom in tall viewports;
                // in compact landscape it scrolls with the list instead of eating the viewport.
                if (!compactHeight) {
                    Button(
                        onClick = { controller.startSelected() },
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(bottom = 8.dp)
                            .defaultMinSize(minHeight = 48.dp),
                        shape = CircleShape,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = MaterialTheme.colorScheme.primary,
                            contentColor = MaterialTheme.colorScheme.onPrimary,
                        ),
                        enabled = st.enabled && st.planReady,
                    ) { Text("确认并开始${if (st.isLocal) "成书" else "下载"}") }
                }
            }

            1 -> {
                if (st.tasks.isEmpty()) {
                    LumaEmptyState(
                        icon = Icons.Rounded.Queue,
                        title = "暂无漫画任务",
                        message = "在「选话」中选择在线章节或本地图片目录后开始成书。",
                        modifier = Modifier.weight(1f),
                    )
                } else {
                    LazyColumn(
                        modifier = Modifier.fillMaxSize(),
                        verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                        contentPadding = PaddingValues(vertical = LumaSpace.Sm),
                    ) {
                        items(st.tasks, key = { it.taskId }) { t ->
                            LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                    Text(
                                        "${t.title} · ${t.subtitle}",
                                        style = MaterialTheme.typography.titleSmall,
                                        fontWeight = FontWeight.SemiBold,
                                        color = p.textPrimary,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                    Text(t.currentChapter.ifBlank { t.statusText }, style = MaterialTheme.typography.bodySmall, color = p.textSecondary)
                                    Text(
                                        "${t.statusText} · 页 ${t.completedPages}/${if (t.totalPages > 0) t.totalPages else "待定"}" + if (t.failedPages > 0) " · 失败 ${t.failedPages}" else "",
                                        style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                        color = p.textMuted,
                                    )
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        if (t.canPause) TextButton(onClick = { controller.pauseTask(t.taskId) }) { Text("暂停", color = p.textPrimary) }
                                        if (t.canResume) TextButton(onClick = { controller.resumeTask(t.taskId) }) { Text("恢复", color = p.accent) }
                                        if (t.canCancel) TextButton(onClick = { controller.cancelTask(t.taskId) }) { Text("取消", color = p.danger) }
                                        if (t.products.isNotEmpty()) {
                                            t.products.take(2).forEachIndexed { idx, u ->
                                                TextButton(onClick = { controller.openProduct(u, t.productNames.getOrElse(idx) { "book.epub" }) }) {
                                                    Text("打开${idx + 1}", color = p.accent)
                                                }
                                            }
                                        }
                                    }
                                    t.failures.take(2).forEach {
                                        Text(it, style = MaterialTheme.typography.labelSmall, color = p.danger)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            else -> {
                if (st.library.isEmpty()) {
                    LumaEmptyState(
                        icon = Icons.AutoMirrored.Rounded.MenuBook,
                        title = "成品库为空",
                        message = "完成的 CBZ / EPUB 会保存在 Download/LumaComics。",
                        modifier = Modifier.weight(1f),
                    )
                } else {
                    LazyColumn(
                        modifier = Modifier.fillMaxSize(),
                        verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                        contentPadding = PaddingValues(vertical = LumaSpace.Sm),
                    ) {
                        items(st.library, key = { it.first }) { (uri, name, _) ->
                            LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clickable { controller.openProduct(uri, name) }
                                        .padding(horizontal = 14.dp, vertical = 12.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(name, style = MaterialTheme.typography.bodyMedium, color = p.textPrimary, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                        Text("Download/LumaComics · 点击调用外部阅读器", style = MaterialTheme.typography.labelSmall, color = p.textMuted)
                                    }
                                    TextButton(onClick = { controller.openProduct(uri, name) }) { Text("打开", color = p.accent) }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun ComicStatusSection(
    st: ComicUiState,
    controller: ComicController,
    modifier: Modifier = Modifier,
) {
    val p = LumaTheme.palette
    Column(modifier = modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm)) {
        // Compact status + toggles card
        LumaInsetGroup(cornerRadius = 16.dp, containerColor = p.surface) {
            Column(modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    LumaStatusPill(
                        label = st.sourceHealthLabel + if (st.sourceCooldownSec > 0) " · ${st.sourceCooldownSec}s" else "",
                        tint = when (st.sourceHealthState) {
                            SourceHealth.HEALTHY -> p.success
                            SourceHealth.DEGRADED, SourceHealth.RATE_LIMITED -> p.warning
                            SourceHealth.AUTH_REQUIRED, SourceHealth.UNREACHABLE, SourceHealth.SCHEMA_CHANGED -> p.danger
                            else -> p.textMuted
                        },
                    )
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        TextButton(
                            onClick = { controller.setEnabled(!st.enabled); controller.setPageTab(0) },
                            contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                        ) {
                            Text(
                                if (st.enabled) "已开启" else "已关闭",
                                style = MaterialTheme.typography.labelMedium,
                                color = if (st.enabled) p.textPrimary else p.textMuted,
                            )
                        }
                        Text("在线源", style = MaterialTheme.typography.labelSmall, color = p.textSecondary)
                        Switch(
                            checked = st.onlineEnabled,
                            onCheckedChange = { controller.setOnlineEnabled(it) },
                            colors = SwitchDefaults.colors(
                                checkedThumbColor = MaterialTheme.colorScheme.onPrimary,
                                checkedTrackColor = MaterialTheme.colorScheme.primary,
                            ),
                        )
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "成功 ${st.sourceOkCount} / 失败 ${st.sourceFailCount}",
                        style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                        color = p.textMuted,
                    )
                    if (st.sourceCooldownSec > 0) {
                        TextButton(
                            onClick = { controller.resetSourceCooldown() },
                            contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                        ) {
                            Text("解除冷却", style = MaterialTheme.typography.labelSmall, color = p.accent)
                        }
                    }
                }
                if (st.sourceRecoveryHint.isNotEmpty() && st.sourceHealthState != SourceHealth.HEALTHY && st.sourceHealthState != SourceHealth.UNKNOWN) {
                    Text(
                        text = st.sourceRecoveryHint,
                        style = MaterialTheme.typography.labelSmall,
                        color = p.textSecondary,
                    )
                }
            }
        }

        if (!st.enabled) {
            LumaInsetGroup(cornerRadius = 14.dp, containerColor = p.surface) {
                Text(
                    "漫画新任务已关闭。可在上方点击「已关闭」重新开启；旧成品与历史仍保留在成品库。",
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                    style = MaterialTheme.typography.bodySmall,
                    color = p.textSecondary,
                )
            }
        }

        if (st.errorText.isNotEmpty() || st.noticeText.isNotEmpty()) {
            val isErr = st.errorText.isNotEmpty()
            Surface(
                modifier = Modifier.fillMaxWidth(),
                color = if (isErr) p.danger.copy(alpha = 0.12f) else p.surface,
                border = BorderStroke(0.5.dp, if (isErr) p.danger.copy(alpha = 0.4f) else p.separator),
                shape = RoundedCornerShape(14.dp),
            ) {
                Text(
                    text = if (isErr) st.errorText else st.noticeText,
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                    style = MaterialTheme.typography.bodySmall,
                    color = if (isErr) p.danger else p.textSecondary,
                )
            }
        }
    }
}

@Composable
private fun ComicPillChip(
    selected: Boolean,
    label: String,
    onClick: () -> Unit,
) {
    val p = LumaTheme.palette
    Surface(
        onClick = onClick,
        shape = CircleShape,
        color = if (selected) MaterialTheme.colorScheme.primary else p.surface,
        border = if (selected) null else BorderStroke(0.5.dp, p.separator),
        modifier = Modifier.defaultMinSize(minHeight = 36.dp),
    ) {
        Box(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium,
                color = if (selected) MaterialTheme.colorScheme.onPrimary else p.textPrimary,
                maxLines = 1,
                softWrap = false,
            )
        }
    }
}
