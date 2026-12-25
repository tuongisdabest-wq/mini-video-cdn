package com.tuong.cdnmini

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

@Composable
fun AppTheme(dark: Boolean, content: @Composable () -> Unit) {
    val base = Typography()
    MaterialTheme(
        colorScheme = if (!dark) lightColorScheme(
            primary = Color(0xFF08766A), secondaryContainer = Color(0xFFDCF0EC), onSecondaryContainer = Color(0xFF08766A),
            background = Color(0xFFEEF4F2), surface = Color(0xFFEEF4F2),
            surfaceContainer = Color.White, surfaceContainerHighest = Color.White,
        ) else darkColorScheme(
            primary = Color(0xFF2DD4BF), onPrimary = Color(0xFF042F2E),
            secondaryContainer = Color(0xFF134E48), onSecondaryContainer = Color(0xFFCCFBF1),
            background = Color(0xFF070C12), surface = Color(0xFF070C12),
            surfaceContainer = Color(0xFF0B1219), surfaceContainerHighest = Color(0xFF131C26),
        ),
        typography = base.copy(headlineLarge = base.headlineLarge.copy(fontWeight = FontWeight.ExtraBold)),
        content = content,
    )
}

/** Đường vẽ lấy từ biểu tượng SVG của dashboard web. */
object Icons {
    private fun icon(data: String) = ImageVector.Builder(defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f)
        .addPath(
            PathParser().parsePathString(data).toNodes(), stroke = SolidColor(Color.White),
            strokeLineWidth = 2f, strokeLineCap = StrokeCap.Round, strokeLineJoin = StrokeJoin.Round,
        ).build()

    val home = icon("M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z")
    val hdd = icon("M22 12H2M5.5 5h13l3.5 7v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-6zM6 16h.01M10 16h.01")
    val list = icon("M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01")
    val tv = icon("M4 7h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2zM17 2l-5 5-5-5")
    val more = icon("M5 12h.01M12 12h.01M19 12h.01")
    val film = icon("M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM7 3v18M17 3v18M3 8h4M3 12h18M3 16h4M17 8h4M17 16h4")
}

/** Thùng chứa, vẽ theo khung 100 x 110 như bản demo SVG. */
@Composable
fun Silo(fill: Float, color: Color, modifier: Modifier = Modifier) {
    val level by animateFloatAsState(fill.coerceIn(0f, 1f), tween(900), label = "level")
    val dark = MaterialTheme.colorScheme.background.luminance() < .5f
    Canvas(modifier) {
        scale(size.width / 100f, size.height / 110f, Offset.Zero) {
            val body = Path().apply {
                moveTo(10f, 14f); lineTo(10f, 92f)
                cubicTo(10f, 99f, 28f, 104f, 50f, 104f)
                cubicTo(72f, 104f, 90f, 99f, 90f, 92f)
                lineTo(90f, 14f); close()
            }
            val line = if (dark) Color(0xBFCFE9E6) else Color(0xBF35625D)
            drawPath(body, Color(0x0AFFFFFF))
            if (level > 0f) clipPath(body) {
                val y = 92f - 78f * level
                drawRect(color.copy(alpha = .8f), Offset(0f, y), Size(100f, 110f - y))
                drawOval(color, Offset(10f, y - 10f), Size(80f, 20f))
                drawOval(Color.White.copy(alpha = .25f), Offset(10f, y - 10f), Size(80f, 20f))
            }
            drawPath(body, line, style = Stroke(2f))
            drawOval(line, Offset(10f, 3f), Size(80f, 22f), style = Stroke(2f))
        }
    }
}
