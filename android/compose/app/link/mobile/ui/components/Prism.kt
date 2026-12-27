package app.link.mobile

import androidx.compose.animation.*
import androidx.compose.animation.core.*
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.*
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowForward
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.draw.*
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.*
import androidx.compose.ui.graphics.*
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.*
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.layout.ContentScale
import androidx.compose.foundation.selection.toggleable
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.*
import app.link.mobile.ui.components.rememberLumaReducedMotion
import app.link.mobile.ui.components.lumaPressScale
import app.link.mobile.ui.theme.LumaTheme


private val mist: Color @Composable get() = LumaTheme.palette.textSecondary
private val panel = Color(0xFF191C22)

@Composable
internal fun FileIdentity(title: String, host: String) {
    val p = LumaTheme.palette
    val suffix = title.substringAfterLast('.', "").uppercase(java.util.Locale.ROOT)
        .takeIf { it.length in 2..5 && it.all(Char::isLetterOrDigit) }
    Row(Modifier.fillMaxWidth().padding(vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(17.dp)) {
        Box(Modifier.size(58.dp, 68.dp), contentAlignment = Alignment.Center) {
            Box(Modifier.size(46.dp, 57.dp).rotate(-11f).background(Color(0xFF728297), RoundedCornerShape(9.dp)))
            Box(Modifier.offset(x = 4.dp).size(47.dp, 58.dp).rotate(5f)
                .background(Brush.verticalGradient(listOf(Color(0xFFEDF2FA), Color(0xFFB3C5D9))), RoundedCornerShape(9.dp)),
                contentAlignment = Alignment.Center) {
                if (suffix == null) Icon(Icons.Rounded.InsertDriveFile, null, tint = panel)
                else Text(suffix, color = panel, fontWeight = FontWeight.Bold, fontSize = 11.sp, maxLines = 1)
            }
        }
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium, color = p.textPrimary,
                maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(host, color = mist, style = MaterialTheme.typography.bodySmall, maxLines = 1,
                overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
internal fun TransferPreference(label: String, checked: Boolean, change: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
        .toggleable(checked, role = Role.Switch, onValueChange = change)
        .defaultMinSize(minHeight = 48.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, color = LumaTheme.palette.textPrimary)
        Switch(checked, onCheckedChange = null)
    }
}


@Composable
internal fun MorningBackdrop() {
    val bg = LumaTheme.palette.bg
    val still = rememberLumaReducedMotion()
    val glow = remember { Animatable(0f) }
    LaunchedEffect(still) {
        if (!still) {
            glow.animateTo(1f, tween(3300, easing = FastOutSlowInEasing))
            glow.animateTo(0f, tween(4900, easing = FastOutSlowInEasing))
        }
    }
    Box(Modifier.fillMaxSize().background(bg)) {
        Box(Modifier.fillMaxWidth().fillMaxHeight(.40f)) {
            Image(painterResource(R.drawable.luma_swallow), contentDescription = null,
                contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
            Box(Modifier.fillMaxSize().background(Brush.verticalGradient(
                0f to bg.copy(alpha = if (bg.luminance() < .5f) .85f else 0f), .68f to Color.Transparent,
                .90f to bg.copy(alpha = .78f), 1f to bg)))
            Canvas(Modifier.fillMaxSize()) {
                val light = Offset(size.width * .53f, size.height * .43f)
                drawCircle(Brush.radialGradient(listOf(Color(0xFFFFE9BC).copy(alpha = .14f * glow.value),
                    Color.Transparent), light, size.minDimension * .42f), size.minDimension * .42f, light)
            }
        }
    }
}

@Composable
internal fun PrismHome(
    ui: LinkUiState, modifier: Modifier, pan: () -> Unit, pick: () -> Unit, cancel: () -> Unit,
    editor: @Composable () -> Unit,
) {
    val p = LumaTheme.palette
    var policy by remember { mutableStateOf(false) }
    val scroll = rememberScrollState()
    BoxWithConstraints(modifier) {
        val available = maxHeight
        Column(Modifier.fillMaxWidth().verticalScroll(scroll, reverseScrolling = true).heightIn(min = available)
            .padding(horizontal = 22.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.Bottom) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically) {
                Text("新建下载", color = p.textPrimary, fontSize = 28.sp, letterSpacing = .3.sp,
                    fontWeight = FontWeight.Bold, lineHeight = 38.sp)
                IconButton(onClick = { policy = !policy }) {
                    Icon(Icons.Rounded.Shield, "隐私与默认设置", Modifier.size(19.dp), tint = mist)
                }
            }
            Spacer(Modifier.height(7.dp))
            Text(when {
                ui.inputText.isNotBlank() && !ui.summaryText.startsWith("微光下载器支持") -> ui.summaryText
                else -> "支持分享文案、视频、图集和文件直链"
            }, color = mist, style = MaterialTheme.typography.bodyMedium)
            Spacer(Modifier.height(22.dp))
            editor()
            Spacer(Modifier.height(17.dp))
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                listOf(Triple("123 云盘", Icons.Rounded.CloudQueue, pan),
                    Triple("本地文件", Icons.Rounded.FolderOpen, pick)).forEachIndexed { i, (name, icon, action) ->
                    if (i > 0) Box(Modifier.width(1.dp).height(16.dp).background(p.separator))
                    TextButton(onClick = action, modifier = Modifier.weight(1f).defaultMinSize(minHeight = 50.dp)) {
                        Icon(icon, null, tint = mist, modifier = Modifier.size(19.dp))
                        Spacer(Modifier.width(7.dp))
                        Text(name, color = p.textPrimary, style = MaterialTheme.typography.labelLarge)
                    }
                }
            }
            if (ui.docLoading) {
                TextButton(onClick = cancel) { Text("正在读取文件信息 · 取消") }
            } else ui.docError?.let { Text(it, color = p.danger) }
            if (policy) {
                AlertDialog(onDismissRequest = { policy = false }, title = { Text("隐私与默认设置") },
                    text = { Text("仅在点击粘贴时读取剪贴板。直链默认不限 Wi-Fi、不加密保存，识别后可调整。123 云盘令牌仅在当前会话有效。") },
                    confirmButton = { TextButton(onClick = { policy = false }) { Text("知道了") } })
            }
            if (available > 390.dp) {
                Spacer(Modifier.height(10.dp))
                app.link.mobile.ui.components.LumaHairline()
                var expanded by remember { mutableStateOf(false) }
                Row(Modifier.fillMaxWidth().clickable { expanded = !expanded }.padding(vertical = 15.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Rounded.History, null, Modifier.size(20.dp), tint = mist)
                    Text("  下载动态", Modifier.weight(1f), style = MaterialTheme.typography.labelLarge, color = p.textPrimary)
                    Text(if (ui.totalCount == 0) "暂无任务" else "已完成 ${ui.finishedCount} / ${ui.totalCount}",
                        style = MaterialTheme.typography.bodySmall, color = mist)
                    Icon(if (expanded) Icons.Rounded.ExpandLess else Icons.Rounded.ExpandMore, null, tint = mist)
                }
                AnimatedVisibility(expanded) {
                    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        if (ui.totalCount == 0) Text("开始下载后，可以在这里查看任务进度。",
                            color = mist, style = MaterialTheme.typography.bodyMedium)
                        else {
                            LinearProgressIndicator(progress = { ui.finishedCount.toFloat() / ui.totalCount.coerceAtLeast(1) },
                                modifier = Modifier.fillMaxWidth(), color = p.accent, trackColor = p.accentSoft)
                            Text("传输中 ${ui.runningCount}   ·   排队 ${ui.queuedCount}   ·   暂停 ${ui.pausedCount}",
                                color = mist, style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                }
            }
            Spacer(Modifier.height(if (available > 500.dp) 20.dp else 2.dp))
        }
    }
}

@Composable
internal fun EditLinkBar(count: Int, clear: () -> Unit, edit: () -> Unit) {
    Surface(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp),
        color = LumaTheme.palette.surface, shape = RoundedCornerShape(22.dp),
        border = BorderStroke(1.dp, LumaTheme.palette.separator)) {
        Row(Modifier.padding(6.dp), verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = edit, modifier = Modifier.weight(1f)) {
                Icon(Icons.Rounded.Link, null, Modifier.size(19.dp))
                Spacer(Modifier.width(9.dp))
                Text("编辑链接 · $count 项")
            }
            IconButton(onClick = clear) { Icon(Icons.Rounded.Close, "清空", tint = mist) }
        }
    }
}

@Composable
internal fun PrismInput(ui: LinkUiState, compact: Boolean, change: (String) -> Unit,
    clear: () -> Unit, paste: () -> Unit, identify: () -> Unit,
    focusOnEntry: Boolean) {
    val p = LumaTheme.palette
    val focus = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    val haptic = LocalHapticFeedback.current
    val requester = remember { FocusRequester() }
    val draft = ui.inputText.isNotBlank()
    LaunchedEffect(Unit) { if (focusOnEntry) requester.requestFocus() }
    Surface(modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(24.dp),
        color = p.surface, shadowElevation = 2.dp, border = BorderStroke(1.dp, p.separator)) {
        Column(Modifier.animateContentSize().padding(10.dp)) {
            Row(Modifier.fillMaxWidth().padding(start = 7.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Rounded.Link, null, tint = mist, modifier = Modifier.size(21.dp))
                BasicTextField(ui.inputText, change, modifier = Modifier.weight(1f).focusRequester(requester)
                    .padding(horizontal = 9.dp), textStyle = MaterialTheme.typography.bodyMedium.copy(color = p.textPrimary),
                    maxLines = if (compact) 2 else 4, cursorBrush = SolidColor(mist),
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.None,autoCorrectEnabled = false),
                    decorationBox = { field ->
                        Box(Modifier.defaultMinSize(minHeight = 48.dp), contentAlignment = Alignment.CenterStart) {
                            if (ui.inputText.isEmpty()) Text("输入链接或分享文案", color = mist, fontSize = 14.sp)
                            field()
                        }
                    })
                if (ui.inputText.isNotEmpty()) IconButton(onClick = clear) {
                    Icon(Icons.Rounded.Close, "清空", tint = mist, modifier = Modifier.size(19.dp))
                }
            }
            Spacer(Modifier.height(6.dp))
            Button(onClick = {
                haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                focus.clearFocus()
                keyboard?.hide()
                if (draft) identify() else paste()
            }, shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth()
                .defaultMinSize(minHeight = 51.dp).lumaPressScale()) {
                Icon(if (draft) Icons.AutoMirrored.Rounded.ArrowForward else Icons.Rounded.ContentPasteGo,
                    null, modifier = Modifier.size(19.dp))
                Spacer(Modifier.width(9.dp))
                Text(if (draft) "识别链接" else "粘贴链接", fontSize = 16.sp, fontWeight = FontWeight.Medium)
            }
        }
    }
}
