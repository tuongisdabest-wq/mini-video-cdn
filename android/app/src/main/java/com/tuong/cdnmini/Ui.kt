package com.tuong.cdnmini

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

val AppFont = FontFamily(
    Font(R.font.bvp_regular, FontWeight.Normal), Font(R.font.bvp_medium, FontWeight.Medium),
    Font(R.font.bvp_semibold, FontWeight.SemiBold), Font(R.font.bvp_bold, FontWeight.Bold),
    Font(R.font.bvp_extrabold, FontWeight.ExtraBold),
)

val Orange = Color(0xFF1877F8)   // màu nhấn (xanh) của giao diện mới
val OnOrange = Color(0xFFFFFFFF)
val Teal = Color(0xFF2EE6C5)

@Composable
fun AppTheme(dark: Boolean, content: @Composable () -> Unit) {
    val t = Typography()
    fun TextStyle.f() = copy(fontFamily = AppFont)
    MaterialTheme(
        colorScheme = if (dark) darkColorScheme(
            primary = Orange, onPrimary = OnOrange, tertiary = Teal,
            secondaryContainer = Color(0xFF1C2A45), onSecondaryContainer = Color(0xFFBBD8FF),
            background = Color(0xFF0C111C), onBackground = Color(0xFFEEF3FF),
            surface = Color(0xFF0C111C), onSurface = Color(0xFFEEF3FF), onSurfaceVariant = Color(0xFF8D9AB5),
            surfaceVariant = Color(0xFF26324A), surfaceContainerLowest = Color(0xFF0C111C),
            surfaceContainerLow = Color(0xFF161D2C), surfaceContainer = Color(0xFF161D2C),
            surfaceContainerHigh = Color(0xFF1D2638), surfaceContainerHighest = Color(0xFF1D2638),
            outline = Color(0xFF45536F), outlineVariant = Color(0xFF263149),
        ) else lightColorScheme(
            primary = Color(0xFF0A62E8), onPrimary = Color.White, tertiary = Color(0xFF087F6F),
            secondaryContainer = Color(0xFFE2EEFD), onSecondaryContainer = Color(0xFF0A3D8F),
            background = Color(0xFFF0F5FE), onBackground = Color(0xFF0D1B3D),
            surface = Color(0xFFF0F5FE), onSurface = Color(0xFF0D1B3D), onSurfaceVariant = Color(0xFF66728C),
            surfaceVariant = Color(0xFFE0E8F7), surfaceContainerLowest = Color.White,
            surfaceContainerLow = Color.White, surfaceContainer = Color.White,
            surfaceContainerHigh = Color.White, surfaceContainerHighest = Color.White,
            outline = Color(0xFFB4C2DC), outlineVariant = Color(0xFFD5E2F7),
        ),
        typography = Typography(
            t.displayLarge.f(), t.displayMedium.f(), t.displaySmall.f(),
            t.headlineLarge.f().copy(fontWeight = FontWeight.ExtraBold), t.headlineMedium.f(), t.headlineSmall.f(),
            t.titleLarge.f(), t.titleMedium.f(), t.titleSmall.f(),
            t.bodyLarge.f(), t.bodyMedium.f(), t.bodySmall.f(),
            t.labelLarge.f(), t.labelMedium.f(), t.labelSmall.f(),
        ),
        content = content,
    )
}

/** Bộ biểu tượng nét mảnh, giống bản demo. */
object Icons {
    private fun icon(data: String, width: Float = 1.8f, filled: Boolean = false) =
        ImageVector.Builder(defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f)
            .addPath(
                PathParser().parsePathString(data).toNodes(), fill = if (filled) SolidColor(Color.White) else null,
                stroke = if (filled) null else SolidColor(Color.White),
                strokeLineWidth = width, strokeLineCap = StrokeCap.Round, strokeLineJoin = StrokeJoin.Round,
            ).build()

    val home = icon("M4 11l8-7 8 7v9h-5v-6H9v6H4z")
    val film = icon("M6 4h12a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3zM8 4v16M16 4v16M3 9h5M16 9h5M3 15h5M16 15h5")
    val down = icon("M12 4v11M7 11l5 5 5-5M5 20h14")
    val box = icon("M3 10l9-6 9 6v10H3zM7 20v-7h10v7M7 16h10")
    val plus = icon("M12 5v14M5 12h14", 2.4f)
    val search = icon("M11 4.5a6.5 6.5 0 1 1 0 13a6.5 6.5 0 1 1 0-13zM16 16l4 4")
    val back = icon("M15 5l-7 7 7 7", 2.2f)
    val right = icon("M9 6l6 6-6 6")
    val play = icon("M8 5.5v13l11-6.5z", filled = true)
    val pause = icon("M7 5h3.5v14H7zM13.5 5H17v14h-3.5z", filled = true)
    val rewind = icon("M11 7H7V3M7 7a8 8 0 1 1-2 6")
    val forward = icon("M13 7h4V3M17 7a8 8 0 1 0 2 6")
    val sub = icon("M6 5h12a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V8a3 3 0 0 1 3-3zM7 14h4M13 14h4M7 11h2M11 11h6")
    val tv = icon("M6 7h12a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3v-6a3 3 0 0 1 3-3zM8 3l4 4 4-4")
    val link = icon("M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1")
    val magnet = icon("M5 4h4v8a3 3 0 0 0 6 0V4h4v8a7 7 0 0 1-14 0zM5 8h4M15 8h4")
    val folder = icon("M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z")
    val file = icon("M7 3h7l5 5v13H7zM14 3v5h5")
    val more = icon("M5 12h.01M12 12h.01M19 12h.01", 3f)
    val list = icon("M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01", 2f)
    val pip = icon("M5 5h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM12 11h6v5h-6z")
    val sun = icon("M12 8a4 4 0 1 1 0 8a4 4 0 1 1 0-8zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5")
    val volume = icon("M4 9h4l5-4v14l-5-4H4zM16.500 9a4 4 0 0 1 0 6M19 6.500a8 8 0 0 1 0 11")
    val trash = icon("M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13")
    val bolt = icon("M13 2L4 14h7l-1 8 9-12h-7z")
    val parallel = icon("M3 6h15M15 3l3 3-3 3M3 12h15M15 9l3 3-3 3M3 18h15M15 15l3 3-3 3")
    val chip = icon("M7 7h10v10H7zM10 10h4v4h-4zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4")
    val cut = icon("M5 5a3 3 0 1 1 0 6a3 3 0 1 1 0-6zM5 13a3 3 0 1 1 0 6a3 3 0 1 1 0-6zM7.500 10L21 19M7.500 14L21 5")
    val upload = icon("M7 18h10a4 4 0 0 0 .5-8A6 6 0 0 0 6 9a4.500 4.500 0 0 0 1 9zM12 16v-6M9 13l3-3 3 3")
    val retry = icon("M4 12a8 8 0 1 0 3-6M4 4v4h4")
    val tag = icon("M3 12V4h8l10 10-8 8zM7.500 8.500h.01")
}
