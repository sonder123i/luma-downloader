package app.link.mobile.ui.comic

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.link.mobile.ComicController
import app.link.mobile.ComicUiState
import app.link.mobile.ui.theme.LumaTheme

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
internal fun ComicDownloadSheet(
    st: ComicUiState,
    selectedCount: Int,
    controller: ComicController,
    onDismiss: () -> Unit,
    onConfirmStart: () -> Unit,
) {
    val p = LumaTheme.palette
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = p.bg,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        if (st.isLocal) "成书与输出设置" else "下载与输出设置",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.Bold,
                        color = p.textPrimary,
                    )
                    Text(
                        "已选 $selectedCount 话" + if (st.hiddenSelectedCount > 0) "（含当前筛选外 ${st.hiddenSelectedCount} 话）" else "",
                        style = MaterialTheme.typography.bodySmall,
                        color = p.textSecondary,
                    )
                }
                Surface(
                    shape = CircleShape,
                    color = p.accentSoft,
                ) {
                    Text(
                        "${st.format.uppercase()} · ${st.sizeText}",
                        style = MaterialTheme.typography.labelMedium.copy(fontFeatureSettings = "tnum"),
                        color = p.accent,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                    )
                }
            }

            OptionSection(title = "归档格式") {
                SheetChoiceChip(selected = st.format == "cbz", label = "CBZ（推荐 · 通用漫看）", onClick = { controller.setFormat("cbz") })
                SheetChoiceChip(selected = st.format == "epub", label = "EPUB（电子书阅读器）", onClick = { controller.setFormat("epub") })
            }

            OptionSection(title = "打包方式") {
                SheetChoiceChip(selected = st.unitMode == "chapter", label = "每话独立文件", onClick = { controller.setUnitMode("chapter") })
                SheetChoiceChip(selected = st.unitMode == "selection", label = "合并为单卷", onClick = { controller.setUnitMode("selection") })
            }

            OptionSection(title = "翻页方向") {
                SheetChoiceChip(selected = st.direction == "ltr", label = "左至右（条漫/国漫）", onClick = { controller.setDirection("ltr") })
                SheetChoiceChip(selected = st.direction == "rtl", label = "右至左（日漫）", onClick = { controller.setDirection("rtl") })
            }

            Surface(
                shape = RoundedCornerShape(16.dp),
                color = p.surface,
                border = BorderStroke(0.5.dp, p.separator),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(
                    modifier = Modifier.padding(14.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Text(
                        "预计产出 ${st.productCount} 个文件 · 约 ${st.sizeText}",
                        style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                        fontWeight = FontWeight.SemiBold,
                        color = p.textPrimary,
                    )
                    if (st.sampleName.isNotBlank()) {
                        Text(
                            "示例文件名：${st.sampleName}",
                            style = MaterialTheme.typography.labelSmall,
                            color = p.textSecondary,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    Text(
                        "保存路径：Download/LumaComics（同名自动顺延，绝不覆盖旧文件）",
                        style = MaterialTheme.typography.labelSmall,
                        color = p.textMuted,
                    )
                }
            }

            if (st.planProblems.isNotEmpty()) {
                Surface(
                    shape = RoundedCornerShape(14.dp),
                    color = p.danger.copy(alpha = 0.12f),
                    border = BorderStroke(0.5.dp, p.danger.copy(alpha = 0.4f)),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text(
                        text = st.planProblems.first(),
                        color = p.danger,
                        style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.padding(12.dp),
                    )
                }
            }

            Button(
                onClick = onConfirmStart,
                enabled = st.enabled && selectedCount > 0 && st.planReady,
                shape = CircleShape,
                colors = ButtonDefaults.buttonColors(
                    containerColor = MaterialTheme.colorScheme.primary,
                    contentColor = MaterialTheme.colorScheme.onPrimary,
                ),
                modifier = Modifier
                    .fillMaxWidth()
                    .defaultMinSize(minHeight = 50.dp),
            ) {
                Text(
                    when {
                        !st.planReady && st.planProblems.isEmpty() -> "正在核对输出计划…"
                        !st.planReady -> "请先处理上方提示"
                        st.isLocal -> "开始成书 $selectedCount 话 · ${st.format.uppercase()}"
                        else -> "开始下载 $selectedCount 话 · ${st.format.uppercase()}"
                    },
                    fontWeight = FontWeight.SemiBold,
                )
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun OptionSection(
    title: String,
    content: @Composable () -> Unit,
) {
    val p = LumaTheme.palette
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(title, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.SemiBold, color = p.textSecondary)
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            content()
        }
    }
}

@Composable
private fun SheetChoiceChip(
    selected: Boolean,
    label: String,
    onClick: () -> Unit,
) {
    val p = LumaTheme.palette
    Surface(
        onClick = onClick,
        shape = RoundedCornerShape(14.dp),
        color = if (selected) p.accentSoft else p.surface,
        border = BorderStroke(if (selected) 1.2.dp else 0.5.dp, if (selected) p.accent else p.separator),
        modifier = Modifier.defaultMinSize(minHeight = 40.dp),
    ) {
        Box(
            modifier = Modifier.padding(horizontal = 13.dp, vertical = 9.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium,
                fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                color = if (selected) p.accent else p.textPrimary,
                maxLines = 1,
            )
        }
    }
}
