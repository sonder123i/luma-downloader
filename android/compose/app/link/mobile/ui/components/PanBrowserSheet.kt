package app.link.mobile

import android.text.format.Formatter
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.InsertDriveFile
import androidx.compose.material.icons.rounded.Folder
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.ModalBottomSheetProperties
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.SheetValue
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.SecureFlagPolicy
import app.link.mobile.ui.components.LumaHairline
import app.link.mobile.ui.components.LumaInsetGroup
import app.link.mobile.ui.theme.LumaSpace
import app.link.mobile.ui.theme.LumaTheme

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun PanBrowserSheet(
    state: PanSheetState,
    onDismiss: () -> Unit,
    onConnect: (String) -> Unit,
    onRetry: () -> Unit,
    onGoBack: () -> Unit,
    onOpenFolder: (Pan123.Entry) -> Unit,
    onSelectFile: (Pan123.Entry) -> Unit,
    onNextPage: (Long) -> Unit,
    onBackToList: () -> Unit,
    onConfirmDownload: (Pan123.Entry) -> Unit,
    onPickSystemDocs: () -> Unit,
) {
    if (!state.visible) return
    val sheetState = rememberBottomSheetState(
        SheetValue.Hidden,
        setOf(SheetValue.Hidden, SheetValue.Expanded),
    )
    val context = LocalContext.current
    val p = LumaTheme.palette

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = p.bg,
        shape = RoundedCornerShape(topStart = 24.dp, topEnd = 24.dp),
        properties = ModalBottomSheetProperties(
            securePolicy = SecureFlagPolicy.SecureOn,
            shouldDismissOnBackPress = true,
        ),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .padding(bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(LumaSpace.Md),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("123 云盘", style = MaterialTheme.typography.titleLarge, color = p.textPrimary)
                Spacer(Modifier.weight(1f))
                TextButton(onClick = onDismiss) { Text("关闭", color = p.textSecondary) }
            }

            when (val stage = state.stage) {
                PanStage.Connect -> {
                    var tokenInput by remember { mutableStateOf("") }
                    LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                        Column(
                            modifier = Modifier.padding(LumaSpace.Lg),
                            verticalArrangement = Arrangement.spacedBy(LumaSpace.Sm),
                        ) {
                            Text(
                                text = "个人云盘 · 开放平台",
                                style = MaterialTheme.typography.titleMedium,
                                color = p.textPrimary,
                            )
                            Text(
                                text = "仅填写自己的 Access Token。请勿输入登录密码、提取码或 Client Secret。",
                                style = MaterialTheme.typography.bodySmall,
                                color = p.textSecondary,
                            )
                            OutlinedTextField(
                                value = tokenInput,
                                onValueChange = { if (it.length <= 8220) tokenInput = it },
                                label = { Text("访问令牌") },
                                singleLine = true,
                                isError = state.tokenError != null,
                                supportingText = state.tokenError?.let { msg -> { Text(msg) } },
                                shape = RoundedCornerShape(14.dp),
                                colors = OutlinedTextFieldDefaults.colors(
                                    focusedContainerColor = p.bg,
                                    unfocusedContainerColor = p.bg,
                                    focusedBorderColor = p.accent,
                                    unfocusedBorderColor = p.separator,
                                    focusedTextColor = p.textPrimary,
                                    unfocusedTextColor = p.textPrimary,
                                    cursorColor = p.accent,
                                ),
                                visualTransformation = PasswordVisualTransformation(),
                                keyboardOptions = KeyboardOptions(
                                    keyboardType = KeyboardType.Password,
                                    autoCorrectEnabled = false,
                                ),
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .semantics { contentDescription = "访问令牌" },
                            )
                            Text(
                                text = "令牌仅发给 123 开放平台。关闭窗口或开始下载后结束本次连接。",
                                style = MaterialTheme.typography.labelSmall,
                                color = p.textMuted,
                            )
                        }
                    }

                    Button(
                        onClick = {
                            val raw = tokenInput
                            tokenInput = ""
                            onConnect(raw)
                        },
                        shape = CircleShape,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = MaterialTheme.colorScheme.primary,
                            contentColor = MaterialTheme.colorScheme.onPrimary,
                        ),
                        modifier = Modifier
                            .fillMaxWidth()
                            .defaultMinSize(minHeight = 48.dp),
                    ) { Text("读取我的文件") }

                    Text(
                        text = "没有开放平台令牌？可尝试从系统文件选择器访问已接入的网盘。",
                        style = MaterialTheme.typography.bodySmall,
                        color = p.textSecondary,
                    )
                    OutlinedButton(
                        onClick = {
                            onDismiss()
                            onPickSystemDocs()
                        },
                        shape = CircleShape,
                        border = BorderStroke(0.5.dp, p.separator),
                        modifier = Modifier
                            .fillMaxWidth()
                            .defaultMinSize(minHeight = 48.dp),
                    ) { Text("从系统选择文件", color = p.textPrimary) }
                }

                is PanStage.Loading -> {
                    LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                            modifier = Modifier.padding(horizontal = 16.dp, vertical = 20.dp),
                        ) {
                            CircularProgressIndicator(
                                strokeWidth = 2.dp,
                                color = p.accent,
                                modifier = Modifier.size(20.dp),
                            )
                            Text(stage.message, style = MaterialTheme.typography.bodyMedium, color = p.textPrimary)
                        }
                    }
                }

                is PanStage.Error -> {
                    LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                        Text(
                            stage.message,
                            color = p.danger,
                            style = MaterialTheme.typography.bodyMedium,
                            modifier = Modifier.padding(LumaSpace.Lg),
                        )
                    }
                    Button(
                        onClick = onRetry,
                        shape = CircleShape,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = MaterialTheme.colorScheme.primary,
                            contentColor = MaterialTheme.colorScheme.onPrimary,
                        ),
                        modifier = Modifier
                            .fillMaxWidth()
                            .defaultMinSize(minHeight = 48.dp),
                    ) {
                        Text(if (stage.authExpired) "重新授权" else "重试")
                    }
                }

                is PanStage.Browse -> {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        if (stage.canGoBack) {
                            OutlinedButton(
                                onClick = onGoBack,
                                shape = CircleShape,
                                border = BorderStroke(0.5.dp, p.separator),
                                contentPadding = PaddingValues(horizontal = 12.dp),
                                modifier = Modifier.defaultMinSize(minHeight = 40.dp),
                            ) {
                                Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = null, tint = p.textPrimary, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("返回", color = p.textPrimary)
                            }
                        }
                        Text(
                            text = stage.title,
                            style = MaterialTheme.typography.titleMedium,
                            color = p.textPrimary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }

                    if (stage.files.isEmpty()) {
                        LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                            Text(
                                "此页没有可用文件",
                                style = MaterialTheme.typography.bodyMedium,
                                color = p.textSecondary,
                                modifier = Modifier.padding(LumaSpace.Lg),
                            )
                        }
                    } else {
                        LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                            LazyColumn(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(360.dp),
                            ) {
                                itemsIndexed(stage.files, key = { _, it -> it.id }) { idx, entry ->
                                    val sizeText = Formatter.formatFileSize(context, entry.size)
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .defaultMinSize(minHeight = 52.dp)
                                            .clickable {
                                                if (entry.directory) onOpenFolder(entry) else onSelectFile(entry)
                                            }
                                            .padding(horizontal = 14.dp, vertical = 12.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                                    ) {
                                        Icon(
                                            imageVector = if (entry.directory) Icons.Rounded.Folder else Icons.AutoMirrored.Rounded.InsertDriveFile,
                                            contentDescription = null,
                                            tint = if (entry.directory) p.accent else p.textSecondary,
                                            modifier = Modifier.size(20.dp),
                                        )
                                        Text(
                                            text = entry.name,
                                            style = MaterialTheme.typography.bodyMedium,
                                            color = p.textPrimary,
                                            fontWeight = if (entry.directory) FontWeight.Medium else FontWeight.Normal,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                            modifier = Modifier.weight(1f),
                                        )
                                        if (!entry.directory) {
                                            Text(
                                                text = sizeText,
                                                style = MaterialTheme.typography.labelMedium.copy(fontFeatureSettings = "tnum"),
                                                color = p.textMuted,
                                            )
                                        }
                                    }
                                    if (idx < stage.files.lastIndex) {
                                        LumaHairline(startIndent = 46.dp)
                                    }
                                }
                            }
                        }
                    }

                    if (stage.nextCursor > 0) {
                        Button(
                            onClick = { onNextPage(stage.nextCursor) },
                            shape = CircleShape,
                            colors = ButtonDefaults.buttonColors(
                                containerColor = MaterialTheme.colorScheme.primary,
                                contentColor = MaterialTheme.colorScheme.onPrimary,
                            ),
                            modifier = Modifier
                                .fillMaxWidth()
                                .defaultMinSize(minHeight = 48.dp),
                        ) { Text("下一页") }
                    }
                }

                is PanStage.Confirm -> {
                    val item = stage.item
                    val size = Formatter.formatFileSize(context, item.size)
                    LumaInsetGroup(cornerRadius = 18.dp, containerColor = p.surface) {
                        Column(modifier = Modifier.padding(LumaSpace.Lg), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(item.name, style = MaterialTheme.typography.titleMedium, color = p.textPrimary)
                            Text(
                                text = "$size · 保存至 Download / Link，可能使用流量和云盘下载额度。",
                                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                color = p.textSecondary,
                            )
                        }
                    }
                    if (item.size > 0) {
                        Button(
                            onClick = { onConfirmDownload(item) },
                            shape = CircleShape,
                            colors = ButtonDefaults.buttonColors(
                                containerColor = MaterialTheme.colorScheme.primary,
                                contentColor = MaterialTheme.colorScheme.onPrimary,
                            ),
                            modifier = Modifier
                                .fillMaxWidth()
                                .defaultMinSize(minHeight = 48.dp),
                        ) { Text("确认下载") }
                    } else {
                        Text("暂不支持空文件。", color = p.danger, style = MaterialTheme.typography.bodySmall)
                    }
                    OutlinedButton(
                        onClick = onBackToList,
                        shape = CircleShape,
                        border = BorderStroke(0.5.dp, p.separator),
                        modifier = Modifier
                            .fillMaxWidth()
                            .defaultMinSize(minHeight = 48.dp),
                    ) { Text("返回文件列表", color = p.textPrimary) }
                }
            }
        }
    }
}
