package app.link.mobile

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun ComicScreen(
    controller: ComicController,
    modifier: Modifier = Modifier,
) {
    val st by controller.state.collectAsState()
    var input by remember { mutableStateOf("") }
    var rangeDraft by remember { mutableStateOf("") }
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

    Column(modifier = modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        // Top mode switcher
        Row(
            modifier = Modifier.fillMaxWidth().padding(top = 8.dp, bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            FilterChip(selected = st.pageTab == 0, onClick = { controller.setPageTab(0) }, label = { Text("选话") })
            FilterChip(selected = st.pageTab == 1, onClick = { controller.setPageTab(1) }, label = { Text("任务 (${st.tasks.count { it.status in listOf("downloading", "packaging", "queued", "paused", "resolving", "verifying") }})") })
            FilterChip(selected = st.pageTab == 2, onClick = { controller.setPageTab(2); controller.refreshLibrary() }, label = { Text("成品库") })
            Spacer(Modifier.weight(1f))
            TextButton(onClick = { controller.setEnabled(!st.enabled); controller.setPageTab(0) }) {
                Text(if (st.enabled) "功能开启" else "已关闭", style = MaterialTheme.typography.labelSmall)
            }
            Text("在线源", style = MaterialTheme.typography.labelSmall)
            Switch(checked = st.onlineEnabled, onCheckedChange = { controller.setOnlineEnabled(it) })
        }

        if (!st.enabled) {
            Surface(modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
                Text("漫画新任务已关闭。可在上方点击“已关闭”重新开启；旧成品与历史仍保留在下方成品库。",
                    modifier = Modifier.padding(10.dp), style = MaterialTheme.typography.bodySmall)
            }
        }
        Surface(
            modifier = Modifier.fillMaxWidth().padding(bottom = 6.dp),
            color = MaterialTheme.colorScheme.surfaceVariant,
            shape = MaterialTheme.shapes.small,
        ) {
            Column(modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = "来源状态：${st.sourceHealthLabel} · 成功 ${st.sourceOkCount} / 失败 ${st.sourceFailCount}" +
                            if (st.sourceCooldownSec > 0) " · 冷却 ${st.sourceCooldownSec}s" else "",
                        modifier = Modifier.weight(1f),
                        style = MaterialTheme.typography.labelSmall,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    if (st.sourceCooldownSec > 0) {
                        TextButton(onClick = { controller.resetSourceCooldown() }, contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp)) {
                            Text("解除冷却", style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }
                if (st.sourceRecoveryHint.isNotEmpty() && st.sourceHealthState != SourceHealth.HEALTHY && st.sourceHealthState != SourceHealth.UNKNOWN) {
                    Text(
                        text = st.sourceRecoveryHint,
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
        if (st.errorText.isNotEmpty() || st.noticeText.isNotEmpty()) {
            Surface(
                modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                color = if (st.errorText.isNotEmpty()) MaterialTheme.colorScheme.errorContainer else MaterialTheme.colorScheme.surfaceVariant,
                shape = MaterialTheme.shapes.small,
            ) {
                Text(
                    text = if (st.errorText.isNotEmpty()) st.errorText else st.noticeText,
                    modifier = Modifier.padding(10.dp),
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }

        when (st.pageTab) {
            0 -> Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedTextField(
                        value = input,
                        onValueChange = { input = it },
                        modifier = Modifier.weight(1f),
                        singleLine = true,
                        enabled = st.onlineEnabled && !st.busy,
                        placeholder = { Text("漫画关键词或链接", style = MaterialTheme.typography.bodySmall) },
                    )
                    Button(
                        onClick = { controller.searchOrOpen(input) },
                        enabled = st.onlineEnabled && !st.busy && input.isNotBlank(),
                    ) { Text(if (st.busy) "解析中" else "获取") }
                }
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedButton(onClick = { treeLauncher.launch(null) }, enabled = !st.busy) {
                        Text("选择本地图片目录", style = MaterialTheme.typography.bodySmall)
                    }
                    OutlinedButton(onClick = { controller.refreshCatalog() }, enabled = !st.busy && st.workTitle.isNotEmpty() && !st.isLocal) {
                        Text("刷新目录", style = MaterialTheme.typography.bodySmall)
                    }
                }

                if (st.workTitle.isNotEmpty()) {
                    Text(st.workTitle, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text("作者：${st.workAuthor} · ${st.workSourceLabel} · ${st.workStatus}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text("目录共 ${st.chapterTotal} 话 · 已选 ${st.selectedKeys.size}" + if (st.hiddenSelectedCount > 0) "（筛选隐藏 ${st.hiddenSelectedCount}）" else "", style = MaterialTheme.typography.bodySmall)
                }

                // Group filter & sort
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                    FilterChip(selected = st.selectedGroup == "all", onClick = { controller.setFilterGroup("all") }, label = { Text("全部") })
                    st.groups.take(4).forEach { (gid, label) ->
                        FilterChip(selected = st.selectedGroup == gid, onClick = { controller.setFilterGroup(gid) }, label = { Text(label, maxLines = 1) })
                    }
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = { controller.setSortDesc(!st.sortDesc) }) { Text(if (st.sortDesc) "倒序" else "正序") }
                }
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    TextButton(onClick = { controller.toggleAllVisible() }) { Text("全选/取消") }
                    TextButton(onClick = { controller.invertVisible() }) { Text("反选") }
                    TextButton(onClick = { controller.clearSelection() }) { Text("清空") }
                    TextButton(onClick = { controller.undo() }, enabled = st.undoAvailable) { Text("撤销") }
                    TextButton(onClick = { controller.selectOnlyNotDownloaded() }, enabled = st.canSelectUndownloaded) { Text("未下载") }
                }
                OutlinedTextField(
                    value = st.filterText,
                    onValueChange = { controller.setFilterText(it) },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    placeholder = { Text("筛选章节（不清除已勾选）", style = MaterialTheme.typography.bodySmall) },
                )

                LazyColumn(modifier = Modifier.weight(1f).fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    items(chapterRows, key = { "${it.groupId}/${it.chapterId}" }) { row ->
                        val key = "${row.groupId}/${row.chapterId}"
                        Row(
                            modifier = Modifier.fillMaxWidth().heightIn(min = 44.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Checkbox(checked = row.checked, onCheckedChange = { controller.setChecked(key, it) })
                            Text(
                                text = row.title + if (row.groupId + "/" + row.chapterId in st.downloadedKeys) " · 已下载" else "",
                                modifier = Modifier.weight(1f).clickable { controller.clickTitle(key) },
                                style = MaterialTheme.typography.bodyMedium,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text(if (row.pageCount > 0) "${row.pageCount}页" else row.groupTitle, style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }

                // Output summary + submit fixed at bottom
                HorizontalDivider()
                Row(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    FilterChip(selected = st.format == "cbz", onClick = { controller.setFormat("cbz") }, label = { Text("CBZ") })
                    FilterChip(selected = st.format == "epub", onClick = { controller.setFormat("epub") }, label = { Text("EPUB") })
                    FilterChip(selected = st.unitMode == "chapter", onClick = { controller.setUnitMode("chapter") }, label = { Text("每话独立") })
                    FilterChip(selected = st.unitMode == "selection", onClick = { controller.setUnitMode("selection") }, label = { Text("合卷") })
                    FilterChip(selected = st.direction == "rtl", onClick = { controller.setDirection(if (st.direction == "rtl") "ltr" else "rtl") }, label = { Text(if (st.direction == "rtl") "右至左" else "左至右") })
                }
                Text(
                    "成品 ${st.productCount} 个 · 预计大小 ${st.sizeText}\n示例：${st.sampleName} · 保存到 Download/LumaComics（不覆盖同名）",
                    style = MaterialTheme.typography.bodySmall,
                )
                if (st.planProblems.isNotEmpty()) {
                    Text(st.planProblems.first(), color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                }
                Button(
                    onClick = { controller.startSelected() },
                    modifier = Modifier.fillMaxWidth().padding(bottom = 10.dp),
                    enabled = st.enabled && st.planReady,
                ) { Text("确认并开始${if (st.isLocal) "成书" else "下载"}") }
            }

            1 -> {
                if (st.tasks.isEmpty()) {
                    Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                        Text("暂无漫画任务", color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                } else {
                    LazyColumn(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(8.dp), contentPadding = PaddingValues(vertical = 8.dp)) {
                        items(st.tasks, key = { it.taskId }) { t ->
                            Card(modifier = Modifier.fillMaxWidth()) {
                                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                    Text("${t.title} · ${t.subtitle}", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                    Text(t.currentChapter.ifBlank { t.statusText }, style = MaterialTheme.typography.bodySmall)
                                    Text("${t.statusText} · 页 ${t.completedPages}/${if (t.totalPages > 0) t.totalPages else "待定"}" + if (t.failedPages > 0) " · 失败 ${t.failedPages}" else "", style = MaterialTheme.typography.bodySmall)
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        if (t.canPause) TextButton(onClick = { controller.pauseTask(t.taskId) }) { Text("暂停") }
                                        if (t.canResume) TextButton(onClick = { controller.resumeTask(t.taskId) }) { Text("恢复") }
                                        if (t.canCancel) TextButton(onClick = { controller.cancelTask(t.taskId) }) { Text("取消") }
                                        if (t.products.isNotEmpty()) {
                                            t.products.take(2).forEachIndexed { idx, u ->
                                                TextButton(onClick = { controller.openProduct(u, t.productNames.getOrElse(idx) { "book.epub" }) }) { Text("打开${idx + 1}") }
                                            }
                                        }
                                    }
                                    t.failures.take(2).forEach { Text(it, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error) }
                                }
                            }
                        }
                    }
                }
            }

            else -> {
                if (st.library.isEmpty()) {
                    Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                        Text("成品库为空。完成的 CBZ/EPUB 会保存在 Download/LumaComics。", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                } else {
                    LazyColumn(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(6.dp), contentPadding = PaddingValues(vertical = 8.dp)) {
                        items(st.library, key = { it.first }) { (uri, name, _) ->
                            Card(modifier = Modifier.fillMaxWidth().clickable { controller.openProduct(uri, name) }) {
                                Row(modifier = Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(name, style = MaterialTheme.typography.bodyMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                        Text("Download/LumaComics · 点击调用外部阅读器", style = MaterialTheme.typography.labelSmall)
                                    }
                                    TextButton(onClick = { controller.openProduct(uri, name) }) { Text("打开") }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
