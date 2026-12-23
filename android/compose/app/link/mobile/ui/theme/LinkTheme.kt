package app.link.mobile.ui.theme

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ExperimentalMaterial3ExpressiveApi
import androidx.compose.material3.MaterialExpressiveTheme
import androidx.compose.material3.MotionScheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/**
 * Google Gemini & Material 3 Expressive inspired Sapphire-Violet tonal system.
 * Uses Android 12+ wallpaper dynamic colors when available, and falls back seamlessly
 * to our curated Gemini-style high-contrast light & dark schemes on Android 10/11.
 */
private val GeminiLightScheme = lightColorScheme(
    primary = Color(0xFF1A65D6),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFFD8E4FF),
    onPrimaryContainer = Color(0xFF001C3B),
    secondary = Color(0xFF475D82),
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFDDE7FA),
    onSecondaryContainer = Color(0xFF132238),
    tertiary = Color(0xFF5D59A8),
    onTertiary = Color(0xFFFFFFFF),
    tertiaryContainer = Color(0xFFE5E1FF),
    onTertiaryContainer = Color(0xFF191254),
    error = Color(0xFFBA1A1A),
    onError = Color(0xFFFFFFFF),
    errorContainer = Color(0xFFFFDAD6),
    onErrorContainer = Color(0xFF410002),
    background = Color(0xFFF3F6FC),
    onBackground = Color(0xFF101B2D),
    surface = Color(0xFFF3F6FC),
    onSurface = Color(0xFF101B2D),
    surfaceVariant = Color(0xFFE0E6F2),
    onSurfaceVariant = Color(0xFF445269),
    outline = Color(0xFF74829A),
    outlineVariant = Color(0xFFC5CFE0),
    surfaceContainerLowest = Color(0xFFFFFFFF),
    surfaceContainerLow = Color(0xFFF9FBFF),
    surfaceContainer = Color(0xFFEDF2FA),
    surfaceContainerHigh = Color(0xFFE4ECF7),
    surfaceContainerHighest = Color(0xFFDCE5F3),
)

private val GeminiDarkScheme = darkColorScheme(
    primary = Color(0xFFA8C7FA),
    onPrimary = Color(0xFF003063),
    primaryContainer = Color(0xFF174587),
    onPrimaryContainer = Color(0xFFD8E4FF),
    secondary = Color(0xFFB7C7E3),
    onSecondary = Color(0xFF21314A),
    secondaryContainer = Color(0xFF2D3F5B),
    onSecondaryContainer = Color(0xFFDDE7FA),
    tertiary = Color(0xFFC8C2FF),
    onTertiary = Color(0xFF2D2776),
    tertiaryContainer = Color(0xFF45408F),
    onTertiaryContainer = Color(0xFFE5E1FF),
    error = Color(0xFFFFB4AB),
    onError = Color(0xFF690005),
    errorContainer = Color(0xFF93000A),
    onErrorContainer = Color(0xFFFFDAD6),
    background = Color(0xFF0D121B),
    onBackground = Color(0xFFE2E8F4),
    surface = Color(0xFF0D121B),
    onSurface = Color(0xFFE2E8F4),
    surfaceVariant = Color(0xFF252E3E),
    onSurfaceVariant = Color(0xFFB6C2D6),
    outline = Color(0xFF8390A6),
    outlineVariant = Color(0xFF394356),
    surfaceContainerLowest = Color(0xFF090D15),
    surfaceContainerLow = Color(0xFF141B27),
    surfaceContainer = Color(0xFF1A2231),
    surfaceContainerHigh = Color(0xFF222B3C),
    surfaceContainerHighest = Color(0xFF2B3548),
)

val LinkSuccessGreenLight = Color(0xFF127453)
val LinkSuccessGreenDark = Color(0xFF7ADBA9)

private val LinkShapes = Shapes(
    extraSmall = RoundedCornerShape(10.dp),
    small = RoundedCornerShape(14.dp),
    medium = RoundedCornerShape(18.dp),
    large = RoundedCornerShape(24.dp),
    extraLarge = RoundedCornerShape(28.dp),
)

private val LinkTypography = Typography(
    headlineSmall = TextStyle(
        fontSize = 24.sp,
        lineHeight = 32.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = (-0.2).sp,
    ),
    titleLarge = TextStyle(
        fontSize = 20.sp,
        lineHeight = 28.sp,
        fontWeight = FontWeight.SemiBold,
    ),
    titleMedium = TextStyle(
        fontSize = 16.sp,
        lineHeight = 22.sp,
        fontWeight = FontWeight.SemiBold,
    ),
    bodyLarge = TextStyle(
        fontSize = 15.sp,
        lineHeight = 22.sp,
        fontWeight = FontWeight.Normal,
    ),
    bodyMedium = TextStyle(
        fontSize = 14.sp,
        lineHeight = 20.sp,
        fontWeight = FontWeight.Normal,
    ),
    labelLarge = TextStyle(
        fontSize = 14.sp,
        lineHeight = 20.sp,
        fontWeight = FontWeight.Medium,
    ),
    labelSmall = TextStyle(
        fontSize = 12.sp,
        lineHeight = 16.sp,
        fontWeight = FontWeight.Medium,
    ),
)

@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
fun LinkExpressiveTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit,
) {
    val colorScheme = when {
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> {
            val ctx = LocalContext.current
            if (darkTheme) dynamicDarkColorScheme(ctx) else dynamicLightColorScheme(ctx)
        }
        darkTheme -> GeminiDarkScheme
        else -> GeminiLightScheme
    }

    MaterialExpressiveTheme(
        colorScheme = colorScheme,
        motionScheme = MotionScheme.expressive(),
        shapes = LinkShapes,
        typography = LinkTypography,
        content = content,
    )
}
