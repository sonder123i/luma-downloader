package app.link.mobile

import android.annotation.SuppressLint
import android.graphics.Bitmap
import android.os.Bundle
import android.view.WindowManager
import android.webkit.*
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.QrCode2
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.VerifiedUser
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import app.link.mobile.SiteAuth.Site
import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter
import java.net.URI
import kotlinx.coroutines.*

class AccountsActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        setContent {
            val dark = isSystemInDarkTheme()
            MaterialTheme(
                colorScheme = if (dark) {
                    darkColorScheme(
                        primary = Color(0xFFF6F7FA),
                        onPrimary = Color(0xFF151923),
                        background = Color.Black,
                        surface = Color(0xFF1A1C20),
                        onSurface = Color(0xFFF6F7FA),
                    )
                } else {
                    lightColorScheme(
                        primary = Color(0xFF151923),
                        onPrimary = Color.White,
                        background = Color(0xFFFAFBFD),
                        surface = Color.White,
                        onSurface = Color(0xFF151923),
                    )
                },
            ) {
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    AccountCenter(dark = dark) { finish() }
                }
            }
        }
    }
}

private data class SiteVisual(val iconRes: Int, val tint: Color, val hint: String)

private fun siteVisual(site: Site, dark: Boolean): SiteVisual = when (site) {
    Site.BILI -> SiteVisual(R.drawable.ic_channel_bilibili, Color(0xFFED689A), "视频、分集与合集")
    Site.DY -> SiteVisual(R.drawable.ic_channel_tiktok, if (dark) Color(0xFFF6F7FA) else Color(0xFF151923), "作品与分享短链")
    Site.XHS -> SiteVisual(R.drawable.ic_channel_xiaohongshu, Color(0xFFFF3656), "公开笔记与图集")
    Site.KS -> SiteVisual(R.drawable.ic_channel_kuaishou, Color(0xFFFF6825), "作品与分享短链")
}

private fun statusColor(status: String?, muted: Color): Color = when (status) {
    "已验证登录" -> Color(0xFF12B76A)
    "已保存，可检查登录状态", "已保存，待验证" -> Color(0xFFF59E0B)
    "检查中…" -> Color(0xFF3B82F6)
    "会话已失效，请重新登录", "登录已失效", "无法确认，请稍后重试" -> Color(0xFFEF4444)
    else -> muted
}

@Composable
private fun AccountCenter(dark: Boolean, close: () -> Unit) {
    var web by remember { mutableStateOf<Site?>(null) }
    var qr by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf<Site?>(null) }
    var refresh by remember { mutableIntStateOf(0) }
    var notice by remember { mutableStateOf("") }
    val webAvailable = remember { runCatching { WebView.getCurrentWebViewPackage() != null }.getOrDefault(false) }
    val vault = AccountVault.instance
    val scope = rememberCoroutineScope()
    val states = remember { mutableStateMapOf<Site, String>() }

    val ink = if (dark) Color(0xFFF6F7FA) else Color(0xFF151923)
    val muted = if (dark) Color(0xFFA1A6B3) else Color(0xFF666C7A)
    val cardColor = if (dark) Color(0xFF16181D) else Color.White
    val hairline = ink.copy(alpha = if (dark) 0.12f else 0.08f)
    val bg = if (dark) Color.Black else Color(0xFFFAFBFD)

    val back: () -> Unit = {
        if (web != null || qr) { web = null; qr = false } else close()
    }
    BackHandler(onBack = back)
    LaunchedEffect(refresh) {
        for (site in Site.values()) {
            states[site] = withContext(Dispatchers.IO) {
                when {
                    !vault.hasRecord(site) -> "未登录"
                    vault.read(site) == null -> "会话已失效，请重新登录"
                    site == Site.BILI -> "已保存，可检查登录状态"
                    else -> "已保存，待验证"
                }
            }
        }
    }
    val saved: (String) -> Unit = {
        notice = it
        web = null
        qr = false
        refresh++
    }

    Column(Modifier.fillMaxSize().background(bg).safeDrawingPadding()) {
        // Clean Luma Top Bar
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Surface(
                onClick = back,
                shape = CircleShape,
                color = cardColor,
                border = BorderStroke(1.dp, hairline),
                modifier = Modifier.size(40.dp),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        Icons.AutoMirrored.Rounded.ArrowBack,
                        contentDescription = "返回",
                        tint = ink,
                        modifier = Modifier.size(20.dp),
                    )
                }
            }
            Column(Modifier.weight(1f)) {
                Text(
                    text = web?.let { it.label + "网页登录" }
                        ?: if (qr) "哔哩哔哩扫码登录" else "账号与授权",
                    fontSize = 22.sp,
                    fontWeight = FontWeight.Bold,
                    color = ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                if (web == null && !qr) {
                    Text(
                        text = "本机加密保存 · 最长 30 天",
                        fontSize = 12.sp,
                        color = muted,
                    )
                }
            }
        }

        val site = web
        when {
            site != null -> WebLogin(site, dark, ink, muted, cardColor, hairline, saved)
            qr -> QrLogin(dark, ink, muted, cardColor, hairline, saved)
            else -> Column(
                Modifier.fillMaxSize()
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 18.dp, vertical = 6.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                if (notice.isNotBlank()) {
                    Surface(
                        shape = RoundedCornerShape(16.dp),
                        color = Color(0xFF12B76A).copy(alpha = if (dark) 0.18f else 0.10f),
                        border = BorderStroke(1.dp, Color(0xFF12B76A).copy(alpha = 0.28f)),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Row(
                            Modifier.padding(horizontal = 14.dp, vertical = 11.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Icon(Icons.Rounded.CheckCircle, null, Modifier.size(18.dp), tint = Color(0xFF12B76A))
                            Text(notice, fontSize = 13.sp, color = ink, modifier = Modifier.weight(1f))
                        }
                    }
                }
                if (!webAvailable) {
                    Surface(
                        shape = RoundedCornerShape(16.dp),
                        color = Color(0xFFEF4444).copy(alpha = if (dark) 0.18f else 0.09f),
                        border = BorderStroke(1.dp, Color(0xFFEF4444).copy(alpha = 0.26f)),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text(
                            "系统 WebView 不可用，请安装或启用系统网页组件后再登录。",
                            modifier = Modifier.padding(horizontal = 14.dp, vertical = 11.dp),
                            fontSize = 13.sp,
                            color = ink,
                        )
                    }
                }

                // Site cards
                for (s in Site.values()) {
                    val vis = siteVisual(s, dark)
                    val st = states[s] ?: "读取中…"
                    val stColor = statusColor(states[s], muted)
                    val loggedIn = states[s] != null && states[s] != "未登录"

                    Surface(
                        shape = RoundedCornerShape(22.dp),
                        color = cardColor,
                        border = BorderStroke(1.dp, hairline),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Column(
                            Modifier.padding(16.dp),
                            verticalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(12.dp),
                            ) {
                                Box(
                                    modifier = Modifier.size(44.dp)
                                        .clip(CircleShape)
                                        .background(vis.tint.copy(alpha = if (dark) 0.18f else 0.10f)),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Icon(
                                        painter = painterResource(vis.iconRes),
                                        contentDescription = s.label,
                                        modifier = Modifier.size(22.dp),
                                        tint = vis.tint,
                                    )
                                }
                                Column(Modifier.weight(1f)) {
                                    Text(
                                        text = s.label,
                                        fontSize = 16.sp,
                                        fontWeight = FontWeight.SemiBold,
                                        color = ink,
                                    )
                                    Text(
                                        text = vis.hint,
                                        fontSize = 12.sp,
                                        color = muted,
                                    )
                                }
                                Surface(
                                    shape = CircleShape,
                                    color = stColor.copy(alpha = if (dark) 0.18f else 0.11f),
                                ) {
                                    Row(
                                        Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(5.dp),
                                    ) {
                                        Box(Modifier.size(6.dp).clip(CircleShape).background(stColor))
                                        Text(
                                            text = when (st) {
                                                "已保存，可检查登录状态" -> "已保存"
                                                "已保存，待验证" -> "待验证"
                                                "会话已失效，请重新登录" -> "已失效"
                                                "无法确认，请稍后重试" -> "待重试"
                                                else -> st
                                            },
                                            fontSize = 12.sp,
                                            fontWeight = FontWeight.Medium,
                                            color = stColor,
                                        )
                                    }
                                }
                            }

                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                if (s == Site.BILI) {
                                    Button(
                                        onClick = { qr = true },
                                        shape = CircleShape,
                                        colors = ButtonDefaults.buttonColors(
                                            containerColor = ink,
                                            contentColor = cardColor,
                                        ),
                                        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 0.dp),
                                        modifier = Modifier.height(38.dp),
                                    ) {
                                        Icon(Icons.Rounded.QrCode2, null, Modifier.size(16.dp))
                                        Spacer(Modifier.width(6.dp))
                                        Text(
                                            "扫码登录",
                                            fontSize = 13.sp,
                                            fontWeight = FontWeight.SemiBold,
                                            maxLines = 1,
                                            softWrap = false,
                                        )
                                    }
                                }
                                OutlinedButton(
                                    enabled = webAvailable,
                                    onClick = { web = s },
                                    shape = CircleShape,
                                    border = BorderStroke(1.dp, hairline),
                                    colors = ButtonDefaults.outlinedButtonColors(contentColor = ink),
                                    contentPadding = PaddingValues(horizontal = 16.dp, vertical = 0.dp),
                                    modifier = Modifier.height(38.dp),
                                ) {
                                    Text(
                                        "网页登录",
                                        fontSize = 13.sp,
                                        fontWeight = FontWeight.Medium,
                                        maxLines = 1,
                                        softWrap = false,
                                    )
                                }
                                if (loggedIn && s != Site.BILI) {
                                    Spacer(Modifier.weight(1f))
                                    TextButton(
                                        onClick = { confirm = s },
                                        contentPadding = PaddingValues(horizontal = 10.dp),
                                        modifier = Modifier.height(36.dp),
                                    ) {
                                        Text(
                                            "退出",
                                            fontSize = 13.sp,
                                            color = Color(0xFFEF4444),
                                            maxLines = 1,
                                            softWrap = false,
                                        )
                                    }
                                }
                            }
                            if (loggedIn && s == Site.BILI) {
                                HorizontalDivider(color = hairline)
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    TextButton(
                                        enabled = st != "检查中…",
                                        onClick = {
                                            val version = refresh
                                            states[s] = "检查中…"
                                            scope.launch {
                                                val status = withContext(Dispatchers.IO) {
                                                    try {
                                                        if (BiliLoginApi.verify(vault.read(s))) "已验证登录" else "登录已失效"
                                                    } catch (_: Exception) { "无法确认，请稍后重试" }
                                                }
                                                if (version == refresh) states[s] = status
                                            }
                                        },
                                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 0.dp),
                                        modifier = Modifier.height(34.dp),
                                    ) {
                                        Text(
                                            "检查状态",
                                            fontSize = 13.sp,
                                            color = ink,
                                            maxLines = 1,
                                            softWrap = false,
                                        )
                                    }
                                    TextButton(
                                        onClick = { confirm = s },
                                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 0.dp),
                                        modifier = Modifier.height(34.dp),
                                    ) {
                                        Text(
                                            "退出登录",
                                            fontSize = 13.sp,
                                            color = Color(0xFFEF4444),
                                            maxLines = 1,
                                            softWrap = false,
                                        )
                                    }
                                }
                            }
                        }
                    }
                }

                // Subtle privacy card
                Surface(
                    shape = RoundedCornerShape(18.dp),
                    color = ink.copy(alpha = if (dark) 0.06f else 0.035f),
                    modifier = Modifier.fillMaxWidth().padding(top = 4.dp),
                ) {
                    Row(
                        Modifier.padding(14.dp),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                        verticalAlignment = Alignment.Top,
                    ) {
                        Icon(Icons.Rounded.Lock, null, Modifier.size(16.dp).padding(top = 2.dp), tint = muted)
                        Text(
                            "登录授权仅在本机加密保存，不上传任何云端服务器。切换账号将清除旧解析结果；已开始的下载可能继续传输。",
                            fontSize = 12.sp,
                            lineHeight = 18.sp,
                            color = muted,
                        )
                    }
                }
                Spacer(Modifier.height(24.dp))
            }
        }
    }

    confirm?.let { target ->
        AlertDialog(
            onDismissRequest = { confirm = null },
            shape = RoundedCornerShape(24.dp),
            containerColor = cardColor,
            title = { Text("退出 ${target.label}？", fontWeight = FontWeight.Bold, color = ink) },
            text = { Text("移除本机保存的授权。不会注销网站账号或删除已下载的文件。", color = muted, fontSize = 14.sp) },
            confirmButton = {
                TextButton(onClick = {
                    confirm = null
                    scope.launch {
                        val ok = withContext(Dispatchers.IO) { vault.clear(target) }
                        notice = if (ok) "已移除 ${target.label} 本机授权" else "移除失败，请重试"
                        refresh++
                    }
                }) { Text("移除", color = Color(0xFFEF4444), fontWeight = FontWeight.SemiBold) }
            },
            dismissButton = {
                TextButton(onClick = { confirm = null }) { Text("取消", color = muted) }
            },
        )
    }
}

private suspend fun storeLogin(site: Site, value: String): String {
    if (site == Site.BILI && !withContext(Dispatchers.IO) { BiliLoginApi.verify(value) })
        return "网站未确认登录，请完成验证后重试。"
    withContext(Dispatchers.IO) {
        ensureActive()
        check(AccountVault.instance.save(site, value))
    }
    return ""
}

@Composable
private fun QrLogin(
    dark: Boolean,
    ink: Color,
    muted: Color,
    cardColor: Color,
    hairline: Color,
    saved: (String) -> Unit,
) {
    var attempt by remember { mutableIntStateOf(0) }
    var bitmap by remember { mutableStateOf<Bitmap?>(null) }
    var status by remember { mutableStateOf("") }
    var loading by remember { mutableStateOf(true) }
    LaunchedEffect(attempt) {
        bitmap = null
        loading = true
        status = "正在申请二维码…"
        try {
            val challenge = withContext(Dispatchers.IO) { BiliLoginApi.generate() }
            bitmap = withContext(Dispatchers.Default) {
                val bits = QRCodeWriter().encode(challenge.url, BarcodeFormat.QR_CODE, 640, 640)
                val pixels = IntArray(bits.width * bits.height) {
                    if (bits[it % bits.width, it / bits.width]) android.graphics.Color.BLACK else android.graphics.Color.WHITE
                }
                Bitmap.createBitmap(pixels, bits.width, bits.height, Bitmap.Config.ARGB_8888)
            }
            loading = false
            status = "等待扫码"
            repeat(60) {
                delay(2500)
                val answer = withContext(Dispatchers.IO) { BiliLoginApi.poll(challenge) }
                when (answer.state) {
                    "waiting" -> Unit
                    "scanned" -> status = "已扫码，请在哔哩哔哩 App 中确认"
                    "expired" -> { bitmap = null; status = "二维码已过期，请刷新"; return@LaunchedEffect }
                    "confirmed" -> {
                        bitmap = null
                        loading = true
                        status = "正在确认账号…"
                        val error = storeLogin(Site.BILI, requireNotNull(answer.session))
                        loading = false
                        if (error.isEmpty()) saved("哔哩哔哩登录已验证并保存") else status = error
                        return@LaunchedEffect
                    }
                    else -> error("login")
                }
            }
            bitmap = null
            status = "等待超时，请刷新二维码"
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            bitmap = null
            loading = false
            status = "无法完成扫码登录，请刷新或返回使用网页登录。"
        }
    }

    Column(
        Modifier.fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 24.dp, vertical = 16.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(18.dp),
    ) {
        Surface(
            shape = RoundedCornerShape(28.dp),
            color = cardColor,
            border = BorderStroke(1.dp, hairline),
            modifier = Modifier.fillMaxWidth().widthIn(max = 360.dp),
        ) {
            Column(
                Modifier.padding(24.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(16.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Icon(
                        painterResource(R.drawable.ic_channel_bilibili),
                        contentDescription = null,
                        modifier = Modifier.size(22.dp),
                        tint = Color(0xFFED689A),
                    )
                    Text("哔哩哔哩 App 扫码", fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = ink)
                }
                Box(
                    modifier = Modifier.size(240.dp)
                        .clip(RoundedCornerShape(20.dp))
                        .background(Color.White)
                        .border(1.dp, Color.Black.copy(alpha = 0.06f), RoundedCornerShape(20.dp)),
                    contentAlignment = Alignment.Center,
                ) {
                    when {
                        bitmap != null -> Image(
                            bitmap!!.asImageBitmap(),
                            contentDescription = "登录二维码",
                            modifier = Modifier.fillMaxSize().padding(14.dp),
                        )
                        loading -> CircularProgressIndicator(
                            modifier = Modifier.size(32.dp),
                            strokeWidth = 3.dp,
                            color = Color(0xFF151923),
                        )
                        else -> Icon(
                            Icons.Rounded.QrCode2,
                            contentDescription = null,
                            modifier = Modifier.size(64.dp),
                            tint = Color(0xFFCCCCCC),
                        )
                    }
                }
                Surface(
                    shape = CircleShape,
                    color = ink.copy(alpha = if (dark) 0.10f else 0.05f),
                ) {
                    Text(
                        text = status,
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 7.dp),
                        fontSize = 13.sp,
                        color = ink,
                        textAlign = TextAlign.Center,
                    )
                }
                OutlinedButton(
                    onClick = { attempt++ },
                    shape = CircleShape,
                    border = BorderStroke(1.dp, hairline),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = ink),
                    modifier = Modifier.height(40.dp),
                ) {
                    Icon(Icons.Rounded.Refresh, null, Modifier.size(16.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("刷新二维码", fontSize = 13.sp, fontWeight = FontWeight.Medium)
                }
            }
        }
        Text(
            "使用另一台设备上的哔哩哔哩 App 扫码。\n只有一台手机时，请返回选择「网页登录」。请勿分享二维码。",
            fontSize = 12.sp,
            lineHeight = 19.sp,
            color = muted,
            textAlign = TextAlign.Center,
        )
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun WebLogin(
    site: Site,
    dark: Boolean,
    ink: Color,
    muted: Color,
    cardColor: Color,
    hairline: Color,
    saved: (String) -> Unit,
) {
    var status by remember { mutableStateOf("请在官方网站完成登录，再点右上角保存。") }
    var busy by remember { mutableStateOf(false) }
    var ready by remember { mutableStateOf(false) }
    var destroyed by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    DisposableEffect(Unit) {
        onDispose {
            CookieManager.getInstance().removeAllCookies(null)
            WebStorage.getInstance().deleteAllData()
        }
    }
    Column(Modifier.fillMaxSize()) {
        Surface(
            color = cardColor,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column {
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Icon(Icons.Rounded.VerifiedUser, null, Modifier.size(16.dp), tint = muted)
                    Text(
                        status,
                        Modifier.weight(1f),
                        fontSize = 12.sp,
                        color = muted,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Button(
                        enabled = ready && !busy && !destroyed,
                        shape = CircleShape,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = ink,
                            contentColor = cardColor,
                        ),
                        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 0.dp),
                        modifier = Modifier.height(34.dp),
                        onClick = {
                            val value = site.filter(CookieManager.getInstance().getCookie("https://" + site.host + "/"))
                            if (value == null) status = "尚未检测到本站登录，请先完成网页验证。"
                            else {
                                busy = true
                                scope.launch {
                                    try {
                                        val error = storeLogin(site, value)
                                        if (error.isEmpty()) saved(
                                            if (site == Site.BILI) "哔哩哔哩登录已验证并保存"
                                            else site.label + "授权已保存，请重新解析作品验证。"
                                        )
                                        else status = error
                                    } catch (e: CancellationException) {
                                        throw e
                                    } catch (_: Exception) {
                                        status = "无法验证或保存登录，请检查网络和设备后重试。"
                                    } finally {
                                        busy = false
                                    }
                                }
                            }
                        },
                    ) {
                        Text(if (busy) "验证中…" else "保存授权", fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    }
                }
                if (!ready && !destroyed) {
                    LinearProgressIndicator(
                        modifier = Modifier.fillMaxWidth().height(2.dp),
                        color = ink,
                        trackColor = hairline,
                    )
                } else {
                    HorizontalDivider(thickness = 1.dp, color = hairline)
                }
            }
        }
        if (!destroyed) AndroidView(
            modifier = Modifier.fillMaxWidth().weight(1f),
            factory = { ctx ->
                WebView(ctx).apply {
                    isSaveEnabled = false
                    settings.apply {
                        javaScriptEnabled = true
                        domStorageEnabled = true
                        allowFileAccess = false
                        allowContentAccess = false
                        mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                        cacheMode = WebSettings.LOAD_NO_CACHE
                        if (site == Site.DY || site == Site.KS) userAgentString = CnMediaGuard.DESKTOP_UA
                    }
                    webViewClient = object : WebViewClient() {
                        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                            if (!request.isForMainFrame) return request.url.scheme != "https"
                            val allowed = runCatching { site.permitsPage(URI.create(request.url.toString())) }.getOrDefault(false)
                            if (!allowed) status = "已拦截站外跳转，请在本站登录。"
                            return !allowed
                        }
                        override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) {
                            ready = false
                            if (!runCatching { site.permitsPage(URI.create(url)) }.getOrDefault(false)) {
                                view.stopLoading()
                                status = "页面地址不受支持，请返回后重试。"
                            }
                        }
                        override fun onPageFinished(view: WebView, url: String) {
                            ready = runCatching { site.permitsPage(URI.create(url)) }.getOrDefault(false)
                        }
                        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                            destroyed = true
                            status = "登录页已关闭，请返回后重试。"
                            return true
                        }
                    }
                    val cookies = CookieManager.getInstance()
                    cookies.setAcceptThirdPartyCookies(this, false)
                    WebStorage.getInstance().deleteAllData()
                    cookies.removeAllCookies { if (!destroyed && scope.isActive) loadUrl(site.login) }
                }
            },
            onRelease = { view ->
                if (!destroyed) {
                    view.stopLoading()
                    view.clearCache(true)
                }
                view.destroy()
            },
        )
    }
}
