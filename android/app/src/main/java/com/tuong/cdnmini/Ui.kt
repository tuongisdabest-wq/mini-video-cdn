package com.tuong.cdnmini

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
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

val Orange = Color(0xFFFF6B6B)   // màu nhấn hồng cam "Sữa dâu"
val OnOrange = Color(0xFFFFFFFF)
val Teal = Color(0xFF14B8A6)

@Composable
fun AppTheme(dark: Boolean, content: @Composable () -> Unit) {
    val t = Typography()
    fun TextStyle.f() = copy(fontFamily = AppFont)
    MaterialTheme(
        colorScheme = if (dark) darkColorScheme(
            primary = Orange, onPrimary = OnOrange, tertiary = Teal,
            secondaryContainer = Color(0xFF4A2A36), onSecondaryContainer = Color(0xFFFFD9D9),
            background = Color(0xFF17111A), onBackground = Color(0xFFFFF1EC),
            surface = Color(0xFF17111A), onSurface = Color(0xFFFFF1EC), onSurfaceVariant = Color(0xFFB7A3B1),
            surfaceVariant = Color(0xFF3A2C39), surfaceContainerLowest = Color(0xFF17111A),
            surfaceContainerLow = Color(0xFF231B27), surfaceContainer = Color(0xFF231B27),
            surfaceContainerHigh = Color(0xFF2D2332), surfaceContainerHighest = Color(0xFF2D2332),
            outline = Color(0xFF6B5566), outlineVariant = Color(0xFF3A2C39),
        ) else lightColorScheme(
            primary = Orange, onPrimary = OnOrange, tertiary = Teal,
            secondaryContainer = Color(0xFFFFE1DE), onSecondaryContainer = Color(0xFF8A2436),
            background = Color(0xFFFFF6F1), onBackground = Color(0xFF2B1C2C),
            surface = Color(0xFFFFF6F1), onSurface = Color(0xFF2B1C2C), onSurfaceVariant = Color(0xFF8C7887),
            surfaceVariant = Color(0xFFF8E3DE), surfaceContainerLowest = Color.White,
            surfaceContainerLow = Color.White, surfaceContainer = Color.White,
            surfaceContainerHigh = Color.White, surfaceContainerHighest = Color.White,
            outline = Color(0xFFD9BCBD), outlineVariant = Color(0xFFF3DDD9),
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

/** Bộ biểu tượng "Kẹo": mảng nền mờ, nét bo tròn và một chi tiết nhấn. Tô một màu thì mảng nền vẫn mờ. */
object Icons {
    private val layers = HashMap<ImageVector, Pair<ImageVector, ImageVector>>()

    private fun build(fill: String?, line: String?, accent: String?): ImageVector {
        val b = ImageVector.Builder(defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f)
        if (fill != null) b.addPath(PathParser().parsePathString(fill).toNodes(), fill = SolidColor(Color.White), fillAlpha = 0.26f)
        listOfNotNull(line, accent).forEach {
            b.addPath(
                PathParser().parsePathString(it).toNodes(), stroke = SolidColor(Color.White),
                strokeLineWidth = 1.9f, strokeLineCap = StrokeCap.Round, strokeLineJoin = StrokeJoin.Round,
            )
        }
        return b.build()
    }

    private fun keo(fill: String?, line: String, accent: String?): ImageVector {
        val all = build(fill, line, accent)
        if (accent != null) layers[all] = build(fill, line, null) to build(null, null, accent)
        return all
    }

    /** Tách thành phần chính và chi tiết nhấn để tô hai màu. */
    fun split(icon: ImageVector) = layers[icon]

    val home = keo("M4 11.5l6.5-6.8a2 2 0 0 1 3 0L20 11.5V18a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 18z", "M4 11.5l6.5-6.8a2 2 0 0 1 3 0L20 11.5V18a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 18z", "M10 16.5h4")
    val film = keo("M8 4h8a5 5 0 0 1 5 5v6a5 5 0 0 1 -5 5h-8a5 5 0 0 1 -5 -5v-6a5 5 0 0 1 5 -5z", "M8 4h8a5 5 0 0 1 5 5v6a5 5 0 0 1 -5 5h-8a5 5 0 0 1 -5 -5v-6a5 5 0 0 1 5 -5zM8 4v16M16 4v16", "M3.5 9.5H7M17 9.5h3.5M3.5 14.5H7M17 14.5h3.5")
    val down = keo("M4 15h4l1.5 2h5l1.5-2h4v2a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4z", "M4 15h4l1.5 2h5l1.5-2h4v2a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4z", "M12 3v9M8.5 8.8l3.5 3.5 3.5-3.5")
    val box = keo("M4 10l8-6 8 6v7a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3z", "M4 10l8-6 8 6v7a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3z", "M8.5 13h7M8.5 16.5h7")
    val plus = keo("M10 3h4a7 7 0 0 1 7 7v4a7 7 0 0 1 -7 7h-4a7 7 0 0 1 -7 -7v-4a7 7 0 0 1 7 -7z", "M10 3h4a7 7 0 0 1 7 7v4a7 7 0 0 1 -7 7h-4a7 7 0 0 1 -7 -7v-4a7 7 0 0 1 7 -7z", "M12 8v8M8 12h8")
    val search = keo("M3.5 10.5a7 7 0 1 0 14 0a7 7 0 1 0 -14 0z", "M3.5 10.5a7 7 0 1 0 14 0a7 7 0 1 0 -14 0zM15.8 15.8L20 20", "M7.6 10.2a3 3 0 0 1 2.6-2.6")
    val back = keo(null, "M14.5 5L8 11.2a1.1 1.1 0 0 0 0 1.6l6.5 6.2", null)
    val right = keo(null, "M9.5 5l6.5 6.2a1.1 1.1 0 0 1 0 1.6L9.5 19", null)
    val play = keo("M7 6.2c0-2 2.1-3.2 3.8-2.2l8.6 5.8c1.5 1 1.5 3.4 0 4.4L10.8 20c-1.7 1-3.8-.2-3.8-2.2z", "M7 6.2c0-2 2.1-3.2 3.8-2.2l8.6 5.8c1.5 1 1.5 3.4 0 4.4L10.8 20c-1.7 1-3.8-.2-3.8-2.2z", "M10 9v3.5")
    val pause = keo("M7 4h1a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-1a2 2 0 0 1 -2 -2v-12a2 2 0 0 1 2 -2zM16 4h1a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-1a2 2 0 0 1 -2 -2v-12a2 2 0 0 1 2 -2z", "M7 4h1a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-1a2 2 0 0 1 -2 -2v-12a2 2 0 0 1 2 -2zM16 4h1a2 2 0 0 1 2 2v12a2 2 0 0 1 -2 2h-1a2 2 0 0 1 -2 -2v-12a2 2 0 0 1 2 -2z", null)
    val rewind = keo(null, "M7 7a8 8 0 1 1-2 6", "M11 7H7V3")
    val forward = keo(null, "M17 7a8 8 0 1 0 2 6", "M13 7h4V3")
    val sub = keo("M7.5 5h9.0a4.5 4.5 0 0 1 4.5 4.5v5.0a4.5 4.5 0 0 1 -4.5 4.5h-9.0a4.5 4.5 0 0 1 -4.5 -4.5v-5.0a4.5 4.5 0 0 1 4.5 -4.5z", "M7.5 5h9.0a4.5 4.5 0 0 1 4.5 4.5v5.0a4.5 4.5 0 0 1 -4.5 4.5h-9.0a4.5 4.5 0 0 1 -4.5 -4.5v-5.0a4.5 4.5 0 0 1 4.5 -4.5zM7 15h5M15 15h2", "M7 11.5h2M12 11.5h5")
    val tv = keo("M7 7h10a4 4 0 0 1 4 4v4a4 4 0 0 1 -4 4h-10a4 4 0 0 1 -4 -4v-4a4 4 0 0 1 4 -4z", "M7 7h10a4 4 0 0 1 4 4v4a4 4 0 0 1 -4 4h-10a4 4 0 0 1 -4 -4v-4a4 4 0 0 1 4 -4z", "M8 3l4 4 4-4")
    val link = keo("M12 8h5a4 4 0 0 1 4 4v5a4 4 0 0 1 -4 4h-5a4 4 0 0 1 -4 -4v-5a4 4 0 0 1 4 -4z", "M12 8h5a4 4 0 0 1 4 4v5a4 4 0 0 1 -4 4h-5a4 4 0 0 1 -4 -4v-5a4 4 0 0 1 4 -4zM5 16a3 3 0 0 1-2-2.8V7a4 4 0 0 1 4-4h6.2A3 3 0 0 1 16 5", "M12 14.5h5")
    val magnet = keo("M5 4h4v8a3 3 0 0 0 6 0V4h4v8a7 7 0 0 1-14 0z", "M5 4h4v8a3 3 0 0 0 6 0V4h4v8a7 7 0 0 1-14 0z", "M5 8h4M15 8h4")
    val folder = keo("M3 8a3 3 0 0 1 3-3h3l2 2h7a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3z", "M3 8a3 3 0 0 1 3-3h3l2 2h7a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3z", "M7 15h4")
    val file = keo("M8 3h6l5 5v10a3 3 0 0 1-3 3H8a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3z", "M8 3h6l5 5v10a3 3 0 0 1-3 3H8a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3z", "M14 3.5V8h4.5M9 14h6")
    val more = keo(null, "M4 12a1 1 0 1 0 2 0a1 1 0 1 0 -2 0zM18 12a1 1 0 1 0 2 0a1 1 0 1 0 -2 0z", "M11 12a1 1 0 1 0 2 0a1 1 0 1 0 -2 0z")
    val list = keo(null, "M9 6h11M9 12h11M9 18h11", "M3.3 6a0.7 0.7 0 1 0 1.4 0a0.7 0.7 0 1 0 -1.4 0zM3.3 12a0.7 0.7 0 1 0 1.4 0a0.7 0.7 0 1 0 -1.4 0zM3.3 18a0.7 0.7 0 1 0 1.4 0a0.7 0.7 0 1 0 -1.4 0z")
    val pip = keo("M7 5h10a4 4 0 0 1 4 4v6a4 4 0 0 1 -4 4h-10a4 4 0 0 1 -4 -4v-6a4 4 0 0 1 4 -4z", "M7 5h10a4 4 0 0 1 4 4v6a4 4 0 0 1 -4 4h-10a4 4 0 0 1 -4 -4v-6a4 4 0 0 1 4 -4z", "M13.5 11.5h3.0a1.5 1.5 0 0 1 1.5 1.5v1.5a1.5 1.5 0 0 1 -1.5 1.5h-3.0a1.5 1.5 0 0 1 -1.5 -1.5v-1.5a1.5 1.5 0 0 1 1.5 -1.5z")
    val sun = keo("M8 12a4 4 0 1 0 8 0a4 4 0 1 0 -8 0z", "M8 12a4 4 0 1 0 8 0a4 4 0 1 0 -8 0z", "M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5")
    val volume = keo("M4 9h4l5-4v14l-5-4H4z", "M4 9h4l5-4v14l-5-4H4z", "M16.5 9a4 4 0 0 1 0 6M19 6.5a8 8 0 0 1 0 11")
    val trash = keo("M6 7h12l-.9 11a3 3 0 0 1-3 2.8H9.9a3 3 0 0 1-3-2.8z", "M6 7l.9 11a3 3 0 0 0 3 2.8h4.2a3 3 0 0 0 3-2.8L18 7M4 7h16M9 7V5.5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2V7", "M10 11.5v5M14 11.5v5")
    val bolt = keo("M13 3L5 14h6l-1 7 8-11h-6z", "M13 3L5 14h6l-1 7 8-11h-6z", null)
    val parallel = keo(null, "M3 6h15M3 12h15M3 18h15", "M15 3l3 3-3 3M15 9l3 3-3 3M15 15l3 3-3 3")
    val chip = keo("M10 7h4a3 3 0 0 1 3 3v4a3 3 0 0 1 -3 3h-4a3 3 0 0 1 -3 -3v-4a3 3 0 0 1 3 -3z", "M10 7h4a3 3 0 0 1 3 3v4a3 3 0 0 1 -3 3h-4a3 3 0 0 1 -3 -3v-4a3 3 0 0 1 3 -3zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4", "M11 10h2a1 1 0 0 1 1 1v2a1 1 0 0 1 -1 1h-2a1 1 0 0 1 -1 -1v-2a1 1 0 0 1 1 -1z")
    val cut = keo("M2.5 8a3 3 0 1 0 6 0a3 3 0 1 0 -6 0zM2.5 16a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z", "M2.5 8a3 3 0 1 0 6 0a3 3 0 1 0 -6 0zM2.5 16a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z", "M8 10l13 9M8 14l13-9")
    val upload = keo("M7 18h10a4 4 0 0 0 .5-8A6 6 0 0 0 6 9a4.5 4.5 0 0 0 1 9z", "M7 18h10a4 4 0 0 0 .5-8A6 6 0 0 0 6 9a4.5 4.5 0 0 0 1 9z", "M12 16v-6M9 13l3-3 3 3")
    val retry = keo(null, "M4 12a8 8 0 1 0 3-6", "M4 4v4h4")
    val tag = keo("M3 12V6a2 2 0 0 1 2-2h7l9 9-8 8z", "M3 12V6a2 2 0 0 1 2-2h7l9 9-8 8z", "M6.8 8.5a0.7 0.7 0 1 0 1.4 0a0.7 0.7 0 1 0 -1.4 0z")
    val lock = keo("M8.5 10h7.0a4.5 4.5 0 0 1 4.5 4.5v2.0a4.5 4.5 0 0 1 -4.5 4.5h-7.0a4.5 4.5 0 0 1 -4.5 -4.5v-2.0a4.5 4.5 0 0 1 4.5 -4.5z", "M8.5 10h7.0a4.5 4.5 0 0 1 4.5 4.5v2.0a4.5 4.5 0 0 1 -4.5 4.5h-7.0a4.5 4.5 0 0 1 -4.5 -4.5v-2.0a4.5 4.5 0 0 1 4.5 -4.5zM8 10V7.5a4 4 0 0 1 8 0V10", "M12 14.5v2")
    val sort = keo(null, "M4 7h16M7 12h10", "M10 17h4")
}

/** Icon hai màu; [modifier] phải có kích thước. */
@Composable
fun KeoIcon(icon: ImageVector, label: String?, modifier: Modifier, tint: Color, accent: Color = MaterialTheme.colorScheme.primary) {
    val two = Icons.split(icon)
    if (two == null) Icon(icon, label, modifier, tint) else Box(modifier) {
        Icon(two.first, label, Modifier.fillMaxSize(), tint)
        Icon(two.second, null, Modifier.fillMaxSize(), accent)
    }
}
