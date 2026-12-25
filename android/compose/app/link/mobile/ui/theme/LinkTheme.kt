package app.link.mobile.ui.theme

import android.os.Build
import androidx.compose.animation.core.CubicBezierEasing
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
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/**
 * Semantic tokens aligning Android Compose with Luma's global ui-design-system:
 * Material 3 provides native accessibility, touch, IME and navigation semantics,
 * while palette, hierarchy, geometry and motion follow restrained Apple clarity.
 */
@Immutable
data class LumaPalette(
    val isDark: Boolean,
    val bg: Color,
    val surface: Color,
    val raised: Color,
    val grouped: Color,
    val separator: Color,
    val textPrimary: Color,
    val textSecondary: Color,
    val textMuted: Color,
    val accent: Color,
    val accentSoft: Color,
    val success: Color,
    val warning: Color,
    val danger: Color,
    val chromeSurface: Color,
    val chromeBorder: Color,
    val activePill: Color,
)

/** Restrained Apple-like deceleration timing tokens (no exaggerated bounce). */
object LumaMotion {
    const val TapMs = 100
    const val StateMs = 160
    const val TabMs = 200
    const val SheetMs = 220
    val EaseOut = CubicBezierEasing(0.22f, 1f, 0.36f, 1f)
    val EaseIn = CubicBezierEasing(0.4f, 0f, 1f, 1f)
}

/** Shared spacing ladder matching ui-design-system/references/composition.md. */
object LumaSpace {
    val Xs = 4.dp
    val Sm = 8.dp
    val Md = 12.dp
    val Lg = 16.dp
    val Xl = 24.dp
    val Section = 32.dp
}

private val LumaLightPalette = LumaPalette(
    isDark = false,
    bg = Color(0xFFF5F5F7),
    surface = Color(0xFFFFFFFF),
    raised = Color(0xFFFFFFFF),
    grouped = Color(0xFFFFFFFF),
    separator = Color(0x18000000),
    textPrimary = Color(0xFF141416),
    textSecondary = Color(0xFF52525B),
    textMuted = Color(0xFF71717A),
    accent = Color(0xFF1D64E8),
    accentSoft = Color(0x1A1D64E8),
    success = Color(0xFF10825A),
    warning = Color(0xFFA16207),
    danger = Color(0xFFC43232),
    chromeSurface = Color(0xE6FFFFFF),
    chromeBorder = Color(0x1F000000),
    activePill = Color(0x14000000),
)

private val LumaDarkPalette = LumaPalette(
    isDark = true,
    bg = Color(0xFF0A0A0C),
    surface = Color(0xFF141417),
    raised = Color(0xFF1C1C20),
    grouped = Color(0xFF141417),
    separator = Color(0x1AFFFFFF),
    textPrimary = Color(0xFFF4F4F6),
    textSecondary = Color(0xFFA1A1AA),
    textMuted = Color(0xFF71717A),
    accent = Color(0xFF6EA8FE),
    accentSoft = Color(0x266EA8FE),
    success = Color(0xFF34C38F),
    warning = Color(0xFFE5A93C),
    danger = Color(0xFFEE6A6A),
    chromeSurface = Color(0xE018181C),
    chromeBorder = Color(0x24FFFFFF),
    activePill = Color(0x1FFFFFFF),
)

val LocalLumaPalette = staticCompositionLocalOf { LumaDarkPalette }

object LumaTheme {
    val palette: LumaPalette
        @Composable get() = LocalLumaPalette.current
}

private val LumaLightScheme = lightColorScheme(
    primary = Color(0xFF141416),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFFE4E4E7),
    onPrimaryContainer = Color(0xFF141416),
    secondary = Color(0xFF1D64E8),
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFE4ECFC),
    onSecondaryContainer = Color(0xFF0E2C66),
    tertiary = Color(0xFF52525B),
    onTertiary = Color(0xFFFFFFFF),
    tertiaryContainer = Color(0xFFEFEFF1),
    onTertiaryContainer = Color(0xFF18181B),
    error = Color(0xFFC43232),
    onError = Color(0xFFFFFFFF),
    errorContainer = Color(0xFFFCE8E8),
    onErrorContainer = Color(0xFF5C1111),
    background = Color(0xFFF5F5F7),
    onBackground = Color(0xFF141416),
    surface = Color(0xFFF5F5F7),
    onSurface = Color(0xFF141416),
    surfaceVariant = Color(0xFFEAEAEF),
    onSurfaceVariant = Color(0xFF52525B),
    outline = Color(0xFF8A8A93),
    outlineVariant = Color(0x1F000000),
    surfaceContainerLowest = Color(0xFFFFFFFF),
    surfaceContainerLow = Color(0xFFFFFFFF),
    surfaceContainer = Color(0xFFF1F1F4),
    surfaceContainerHigh = Color(0xFFE9E9EE),
    surfaceContainerHighest = Color(0xFFE1E1E8),
)

private val LumaDarkScheme = darkColorScheme(
    primary = Color(0xFFF4F4F6),
    onPrimary = Color(0xFF0A0A0C),
    primaryContainer = Color(0xFF27272A),
    onPrimaryContainer = Color(0xFFF4F4F6),
    secondary = Color(0xFF6EA8FE),
    onSecondary = Color(0xFF06214D),
    secondaryContainer = Color(0xFF172C52),
    onSecondaryContainer = Color(0xFFD6E6FF),
    tertiary = Color(0xFFA1A1AA),
    onTertiary = Color(0xFF0A0A0C),
    tertiaryContainer = Color(0xFF202024),
    onTertiaryContainer = Color(0xFFE4E4E7),
    error = Color(0xFFEE6A6A),
    onError = Color(0xFF4C0D0D),
    errorContainer = Color(0xFF411616),
    onErrorContainer = Color(0xFFFFD6D6),
    background = Color(0xFF0A0A0C),
    onBackground = Color(0xFFF4F4F6),
    surface = Color(0xFF0A0A0C),
    onSurface = Color(0xFFF4F4F6),
    surfaceVariant = Color(0xFF1C1C20),
    onSurfaceVariant = Color(0xFFA1A1AA),
    outline = Color(0xFF63636B),
    outlineVariant = Color(0x20FFFFFF),
    surfaceContainerLowest = Color(0xFF0A0A0C),
    surfaceContainerLow = Color(0xFF141417),
    surfaceContainer = Color(0xFF1A1A1E),
    surfaceContainerHigh = Color(0xFF222227),
    surfaceContainerHighest = Color(0xFF2A2A30),
)

// Backwards-compatible exports used by TasksSurface.kt
val LinkSuccessGreenLight = Color(0xFF10825A)
val LinkSuccessGreenDark = Color(0xFF34C38F)

private val LinkShapes = Shapes(
    extraSmall = RoundedCornerShape(10.dp),
    small = RoundedCornerShape(12.dp),
    medium = RoundedCornerShape(16.dp),
    large = RoundedCornerShape(20.dp),
    extraLarge = RoundedCornerShape(28.dp),
)

private val LinkTypography = Typography(
    headlineSmall = TextStyle(
        fontSize = 24.sp,
        lineHeight = 31.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = (-0.4).sp,
    ),
    titleLarge = TextStyle(
        fontSize = 20.sp,
        lineHeight = 26.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = (-0.3).sp,
    ),
    titleMedium = TextStyle(
        fontSize = 16.sp,
        lineHeight = 22.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = (-0.15).sp,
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
    bodySmall = TextStyle(
        fontSize = 12.sp,
        lineHeight = 17.sp,
        fontWeight = FontWeight.Normal,
    ),
    labelLarge = TextStyle(
        fontSize = 14.sp,
        lineHeight = 19.sp,
        fontWeight = FontWeight.Medium,
    ),
    labelMedium = TextStyle(
        fontSize = 12.sp,
        lineHeight = 16.sp,
        fontWeight = FontWeight.Medium,
    ),
    labelSmall = TextStyle(
        fontSize = 11.sp,
        lineHeight = 14.sp,
        fontWeight = FontWeight.Medium,
    ),
)

/**
 * Main app theme. Defaults to Luma's curated Obsidian/Alabaster neutral palette
 * (matching desktop V4) with optional Android 12+ wallpaper dynamic colors.
 */
@OptIn(ExperimentalMaterial3ExpressiveApi::class)
@Composable
fun LinkExpressiveTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    useDynamicColor: Boolean = false,
    content: @Composable () -> Unit,
) {
    val ctx = LocalContext.current
    val basePalette = if (darkTheme) LumaDarkPalette else LumaLightPalette
    val colorScheme = when {
        useDynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> {
            if (darkTheme) dynamicDarkColorScheme(ctx) else dynamicLightColorScheme(ctx)
        }
        darkTheme -> LumaDarkScheme
        else -> LumaLightScheme
    }

    CompositionLocalProvider(LocalLumaPalette provides basePalette) {
        MaterialExpressiveTheme(
            colorScheme = colorScheme,
            // Use standard (restrained, non-bouncy) motion instead of expressive bounce.
            motionScheme = MotionScheme.standard(),
            shapes = LinkShapes,
            typography = LinkTypography,
            content = content,
        )
    }
}
