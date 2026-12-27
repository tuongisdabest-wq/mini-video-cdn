package com.tuong.cdnmini.pico

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicText
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

fun wa(a: Float): Color = Color.White.copy(alpha = a)

// ---------- Biểu tượng SVG (lưới 24x24), vẽ bằng Canvas ----------

private fun rr(x: Float, y: Float, w: Float, h: Float, r: Float): String =
    "M${x + r},$y H${x + w - r} A$r,$r 0 0 1 ${x + w},${y + r} V${y + h - r} " +
        "A$r,$r 0 0 1 ${x + w - r},${y + h} H${x + r} A$r,$r 0 0 1 $x,${y + h - r} " +
        "V${y + r} A$r,$r 0 0 1 ${x + r},$y Z"

private fun circ(cx: Float, cy: Float, r: Float): String =
    "M${cx - r},$cy A$r,$r 0 1 0 ${cx + r},$cy A$r,$r 0 1 0 ${cx - r},$cy Z"

object I {
    val back = listOf("M15 5l-7 7 7 7")
    val chev = listOf("M9 5l7 7-7 7")
    val rw = listOf("M1 4v6h6", "M3.51 15a9 9 0 1 0 2.13-9.36L1 10")
    val ff = listOf("M23 4v6h-6", "M20.49 15a9 9 0 1 1-2.13-9.36L23 10")
    val speed = listOf("M4.9 19a9 9 0 1 1 14.2 0", "M12 14l4-4.5")
    val hp = listOf("M3.5 14v-2a8.5 8.5 0 0 1 17 0v2", "M3.5 14h3.5v6H5.5a2 2 0 0 1-2-2z", "M17 14h3.5v4a2 2 0 0 1-2 2H17z")
    val rotate = listOf("M21 12a9 9 0 1 1-2.64-6.36L21 8", "M21 3v5h-5")
    val aspect = listOf("M4 9V5h4M16 5h4v4M20 15v4h-4M8 19H4v-4")
    val sub = listOf(rr(3f, 5f, 18f, 14f, 3.5f), "M7 11h3M13 11h4M7 15h5M15 15h2")
    val gear = listOf(
        "M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z",
        circ(12f, 12f, 3f),
    )
    val clock = listOf(circ(12f, 12f, 9f), "M12 7v5l3 2")
    val link = listOf(
        "M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71",
        "M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71",
    )
    val dbl = listOf("M12 6l-6 6 6 6M19 6l-6 6 6 6")
    val hand = listOf("M9 11V5.5a1.5 1.5 0 0 1 3 0V10m0-1.5a1.5 1.5 0 0 1 3 0V11m0-.5a1.5 1.5 0 0 1 3 0V15a6 6 0 0 1-6 6h-1a6 6 0 0 1-5-2.7L3.6 15.5a1.5 1.5 0 0 1 2.5-1.6L9 17")
    val bold = listOf("M7 4.5h6a3.5 3.5 0 0 1 0 7H7zM7 11.5h7a3.5 3.5 0 0 1 0 7H7z")
    val vert = listOf("M12 4v16M8 8l4-4 4 4M8 16l4 4 4-4")
    val x = listOf("M6 6l12 12M18 6L6 18")
    val check = listOf("M5 12.5l4.5 4.5L19 7.5")
    val lock = listOf("M6.5 11h11A1.5 1.5 0 0 1 19 12.5v6a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 5 18.5v-6A1.5 1.5 0 0 1 6.5 11z", "M8 11V8a4 4 0 0 1 8 0v3", "M12 15v2")
    val unlock = listOf("M6.5 11h11A1.5 1.5 0 0 1 19 12.5v6a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 5 18.5v-6A1.5 1.5 0 0 1 6.5 11z", "M8 11V8a4 4 0 0 1 7.5-2", "M12 15v2")
    val backspace = listOf("M20 5H9l-6 7 6 7h11a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1z", "M13 9.5l5 5M18 9.5l-5 5")
    val shield = listOf("M12 3l8 3v6c0 4.5-3.3 7.8-8 9-4.7-1.2-8-4.5-8-9V6z", "M9 12l2.2 2.2L15.5 10")
    val user = listOf("M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8z", "M4.5 20a7.5 7.5 0 0 1 15 0")
    val key = listOf("M15 4a5 5 0 1 0 0 10 5 5 0 0 0 0-10z", "M11.5 12.5L4 20M7 17l2 2")
    val wave = listOf("M3 12c3-6 6-6 9 0s6 6 9 0")
    val mic = listOf("M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3z", "M5 11a7 7 0 0 0 14 0", "M12 18v3")
    val film = listOf("M5.5 5h13A2.5 2.5 0 0 1 21 7.5v9a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 16.5v-9A2.5 2.5 0 0 1 5.5 5z", "M10 9.5v5l4.5-2.5z")
    val bolt = listOf("M13 2L5 13.5h6L10 22l8-11.5h-6z")
    val bass = listOf("M4 9v6h3l4 3V6L7 9z", "M15 9a4 4 0 0 1 0 6", "M17.5 6.5a8 8 0 0 1 0 11")
    val voice = listOf("M3 12h3l2-6 3 12 3-9 2 3h5")
    val spark = listOf("M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z", "M19 16v4M17 18h4")
    val spatial = listOf("M4 12h4M16 12h4M8 9l-3 3 3 3M16 9l3 3-3 3", "M12 10.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3z")
    val sliders = listOf("M4 7h9M17 7h3M4 17h3M11 17h9", "M15 5a2 2 0 1 0 0 4 2 2 0 0 0 0-4z", "M9 15a2 2 0 1 0 0 4 2 2 0 0 0 0-4z")
    val warn = listOf("M12 4l9 16H3z", "M12 10v4M12 17v.5")
    val ear = listOf(
        "M13.5 3.2c3.6 0 6 2.6 6 6 0 2.5-1.4 3.8-2.5 5.1-.9 1.1-1.3 2-1.3 3.3a3.4 3.4 0 0 1-6.3 1.7",
        "M9.6 9.4a3.4 3.4 0 0 1 6.7-.9c.3 1.5-.4 2.5-1.4 3.4-.8.7-1.3 1.3-1.3 2.2",
        "M6.4 10.2a3 3 0 0 0 0 3.6",
        "M3.7 8.2a6.4 6.4 0 0 0 0 7.6",
    )
    val undo = listOf("M9 14L4 9l5-5", "M4 9h10a6 6 0 0 1 0 12h-3")
    val plus = listOf("M12 5v14M5 12h14")
    val calendar = listOf("M5.5 5h13A2.5 2.5 0 0 1 21 7.5v11a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 18.5v-11A2.5 2.5 0 0 1 5.5 5z", "M3 10h18M8 3v4M16 3v4")
    val image = listOf("M5.5 4h13A2.5 2.5 0 0 1 21 6.5v11a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5v-11A2.5 2.5 0 0 1 5.5 4z", "M3 16l5-5 4 4 3-3 6 6", "M9 7.5a1 1 0 1 0 0 2 1 1 0 0 0 0-2z")
    val edit = listOf("M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16z", "M13.5 6.5l4 4")
    val sort = listOf("M7 4v16M3.5 16.5L7 20l3.5-3.5M17 20V4M13.5 7.5L17 4l3.5 3.5")
    val camera = listOf("M4 8h3l1.5-2h7L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z", "M12 10.5a3 3 0 1 0 0 6 3 3 0 0 0 0-6z")
    val audio = listOf(
        "M6.5 5h11A3.5 3.5 0 0 1 21 8.5v7a3.5 3.5 0 0 1-3.5 3.5h-11A3.5 3.5 0 0 1 3 15.5v-7A3.5 3.5 0 0 1 6.5 5z",
        "M7.5 11v2M10.5 8.5v7M13.5 10v4M16.5 11.5v1",
    )
    val folder = listOf("M3 7.5A2.5 2.5 0 0 1 5.5 5H9l2 2.5h7.5A2.5 2.5 0 0 1 21 10v7.5a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z")
}

@Composable
fun Ico(
    paths: List<String>,
    box: Dp = 24.dp,
    color: Color = Color.White,
    stroke: Float = 1.8f,
    modifier: Modifier = Modifier,
) {
    val parsed = remember(paths) { paths.map { PathParser().parsePathString(it).toPath() } }
    Canvas(modifier.size(box)) {
        val k = this.size.minDimension / 24f
        scale(k, k, pivot = Offset.Zero) {
            for (p in parsed) {
                drawPath(p, color, style = Stroke(width = stroke, cap = StrokeCap.Round, join = StrokeJoin.Round))
            }
        }
    }
}

@Composable
fun PlayGlyph(box: Dp, color: Color = Color.White) {
    Canvas(Modifier.size(box)) {
        val s = this.size.minDimension
        val p = Path().apply {
            moveTo(0.33f * s, 0.2f * s)
            lineTo(0.33f * s, 0.8f * s)
            lineTo(0.8f * s, 0.5f * s)
            close()
        }
        drawPath(p, color)
        drawPath(p, color, style = Stroke(width = s * 0.08f, join = StrokeJoin.Round))
    }
}

@Composable
fun PauseGlyph(box: Dp, color: Color = Color.White) {
    Canvas(Modifier.size(box)) {
        val s = this.size.minDimension
        drawRoundRect(color, Offset(0.25f * s, 0.18f * s), Size(0.17f * s, 0.64f * s), CornerRadius(0.05f * s))
        drawRoundRect(color, Offset(0.58f * s, 0.18f * s), Size(0.17f * s, 0.64f * s), CornerRadius(0.05f * s))
    }
}

// ---------- Thành phần giao diện chung ----------

@Composable
fun T(
    s: String,
    size: Int = 16,
    weight: FontWeight = FontWeight.Normal,
    color: Color = Color.White,
    modifier: Modifier = Modifier,
    center: Boolean = false,
    maxLines: Int = Int.MAX_VALUE,
) {
    BasicText(
        text = s,
        modifier = modifier,
        style = TextStyle(
            color = color,
            fontSize = size.sp,
            fontWeight = weight,
            textAlign = if (center) TextAlign.Center else TextAlign.Start,
        ),
        maxLines = maxLines,
        overflow = TextOverflow.Ellipsis,
    )
}

@Composable
fun Toggle(on: Boolean, onChange: (Boolean) -> Unit) {
    Box(
        Modifier
            .width(51.dp)
            .height(31.dp)
            .clip(RoundedCornerShape(16.dp))
            .background(if (on) Color.White else wa(0.2f))
            .clickable { onChange(!on) },
    ) {
        Box(
            Modifier
                .align(if (on) Alignment.CenterEnd else Alignment.CenterStart)
                .padding(2.dp)
                .size(27.dp)
                .clip(CircleShape)
                .background(if (on) Color.Black else wa(0.7f)),
        )
    }
}

@Composable
fun Group(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Column(
        modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(wa(0.08f)),
        content = content,
    )
}

@Composable
fun GroupLabel(s: String) {
    T(s, 12, FontWeight.SemiBold, wa(0.45f), Modifier.padding(start = 4.dp, top = 14.dp, bottom = 6.dp))
}

@Composable
fun Div(start: Dp = 14.dp) {
    Box(
        Modifier
            .fillMaxWidth()
            .padding(start = start)
            .height(1.dp)
            .background(wa(0.08f)),
    )
}

@Composable
fun Tile(icon: List<String>) {
    Box(
        Modifier
            .size(30.dp)
            .clip(RoundedCornerShape(8.dp))
            .background(wa(0.14f)),
        contentAlignment = Alignment.Center,
    ) { Ico(icon, 18.dp) }
}

@Composable
fun SRow(
    label: String,
    icon: List<String>? = null,
    onClick: (() -> Unit)? = null,
    sub: String? = null,
    trailing: @Composable RowScope.() -> Unit = {},
) {
    val base = Modifier.fillMaxWidth().heightIn(min = if (sub != null) 58.dp else 50.dp)
    val m = if (onClick != null) base.clickable { onClick() } else base
    Row(m.padding(horizontal = 14.dp), verticalAlignment = Alignment.CenterVertically) {
        if (icon != null) {
            Tile(icon)
            androidx.compose.foundation.layout.Spacer(Modifier.width(12.dp))
        }
        if (sub != null) {
            Column(Modifier.weight(1f).padding(vertical = 8.dp)) {
                T(label, 16)
                T(sub, 12, color = wa(0.45f))
            }
        } else {
            T(label, 16, modifier = Modifier.weight(1f))
        }
        trailing()
    }
}

@Composable
fun Seg(options: List<String>, sel: Int, onSel: (Int) -> Unit, modifier: Modifier = Modifier.width(190.dp)) {
    Row(
        modifier
            .clip(RoundedCornerShape(9.dp))
            .background(wa(0.14f))
            .padding(2.dp),
    ) {
        options.forEachIndexed { i, s ->
            Box(
                Modifier
                    .weight(1f)
                    .clip(RoundedCornerShape(7.dp))
                    .background(if (i == sel) Color.White else Color.Transparent)
                    .clickable { onSel(i) }
                    .padding(vertical = 6.dp),
                contentAlignment = Alignment.Center,
            ) {
                T(s, 13, FontWeight.SemiBold, if (i == sel) Color.Black else wa(0.7f))
            }
        }
    }
}

@Composable
fun PSlider(
    frac: Float,
    modifier: Modifier = Modifier,
    knob: Dp = 22.dp,
    onChange: (Float) -> Unit,
    onFinish: (Float) -> Unit = {},
) {
    var w by remember { mutableFloatStateOf(1f) }
    val f = frac.coerceIn(0f, 1f)
    val density = LocalDensity.current
    val change by rememberUpdatedState(onChange)
    val finish by rememberUpdatedState(onFinish)
    Box(
        modifier
            .fillMaxWidth()
            .height(knob + 12.dp)
            .onSizeChanged { w = it.width.toFloat().coerceAtLeast(1f) }
            .pointerInput(Unit) {
                detectTapGestures { o ->
                    val v = (o.x / w).coerceIn(0f, 1f)
                    change(v)
                    finish(v)
                }
            }
            .pointerInput(Unit) {
                var last = 0f
                detectHorizontalDragGestures(
                    onDragStart = { o ->
                        last = (o.x / w).coerceIn(0f, 1f)
                        change(last)
                    },
                    onDragEnd = { finish(last) },
                    onDragCancel = { finish(last) },
                ) { ch, _ ->
                    last = (ch.position.x / w).coerceIn(0f, 1f)
                    change(last)
                    ch.consume()
                }
            },
    ) {
        Box(
            Modifier
                .align(Alignment.CenterStart)
                .fillMaxWidth()
                .height(4.dp)
                .clip(RoundedCornerShape(2.dp))
                .background(wa(0.2f)),
        )
        Box(
            Modifier
                .align(Alignment.CenterStart)
                .fillMaxWidth(f)
                .height(4.dp)
                .clip(RoundedCornerShape(2.dp))
                .background(Color.White),
        )
        val kx = with(density) { (w * f).toDp() }
        Box(
            Modifier
                .align(Alignment.CenterStart)
                .offset(x = kx - knob / 2)
                .size(knob)
                .clip(CircleShape)
                .background(Color.White),
        )
    }
}
