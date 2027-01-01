package com.tuong.cdnmini

import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.Dialog
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.Animatable
import androidx.compose.foundation.background
import androidx.compose.foundation.Canvas
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.foundation.clickable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.Dp
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage
import coil.request.ImageRequest

val Good = Color(0xFF16A34A)
val Warn = Color(0xFFD97706)
val Bad = Color(0xFFE5484D)

fun stateColor(state: String) = when (state) {
    "run" -> Orange; "wait", "ask" -> Warn; "ok" -> Good; "bad" -> Bad; else -> Color(0xFF8EA0B2)
}

@Composable
fun Muted(text: String, modifier: Modifier = Modifier) =
    Text(text, modifier, color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp)

/** Dải mờ sau thanh trạng thái để chữ cuộn lên không đè vào đồng hồ. */
@Composable
fun StatusScrim() = Box(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.background).statusBarsPadding())

@Composable
fun H2(text: String, modifier: Modifier = Modifier) = Text(text, modifier, fontSize = 17.sp, fontWeight = FontWeight.Bold)

@Composable
fun CircleButton(icon: ImageVector, label: String, size: Dp = 40.dp, back: Color = MaterialTheme.colorScheme.surfaceContainerHigh, tint: Color = MaterialTheme.colorScheme.onSurface, onClick: () -> Unit) {
    Box(Modifier.size(size).clip(CircleShape).background(back).clickable(onClickLabel = label, onClick = onClick), contentAlignment = Alignment.Center) {
        KeoIcon(icon, label, Modifier.size(size * .52f), tint, if (tint == MaterialTheme.colorScheme.onSurface) MaterialTheme.colorScheme.primary else tint)
    }
}

/** Chip bo tròn kiểu demo: chọn thì nền sáng chữ tối. */
@Composable
fun Pill(text: String, on: Boolean, onClick: () -> Unit) {
    Text(
        text,
        Modifier.clip(CircleShape).background(if (on) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceContainerHigh)
            .clickable(onClick = onClick).padding(horizontal = 15.dp, vertical = 8.dp),
        color = if (on) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurface,
        fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold,
    )
}

/** Thẻ nền tối bo tròn, không đổ bóng. */
@Composable
fun Panel(modifier: Modifier = Modifier, onClick: (() -> Unit)? = null, padding: Dp = 14.dp, content: @Composable ColumnScope.() -> Unit) {
    Column(
        modifier.clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainer)
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier).padding(padding),
        content = content,
    )
}

/** Khung trang: tiêu đề, nút quay lại (nếu có) và các nút bên phải. */
@Composable
fun Page(title: String, onBack: (() -> Unit)? = null, actions: @Composable RowScope.() -> Unit = {}, content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxSize().statusBarsPadding().padding(horizontal = 20.dp)) {
        Row(Modifier.fillMaxWidth().padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            if (onBack != null) { CircleButton(Icons.back, "Quay lại", onClick = onBack); Spacer(Modifier.width(12.dp)) }
            Text(title, Modifier.weight(1f), fontSize = if (onBack == null) 28.sp else 21.sp, fontWeight = FontWeight.ExtraBold, maxLines = 2, lineHeight = 32.sp)
            actions()
        }
        content()
    }
}

@Composable
fun Block(title: String = "", onClick: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit) {
    Panel(Modifier.fillMaxWidth(), onClick) {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (title.isNotEmpty()) H2(title)
            content()
        }
    }
}

@Composable
fun Chips(options: Map<String, String>, selected: String, onSelect: (String) -> Unit) {
    Row(Modifier.horizontalScroll(rememberScrollState()).padding(vertical = 3.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        options.forEach { (key, name) -> Pill(name, selected == key) { onSelect(key) } }
    }
}

@Composable
fun Choice(label: String, options: Map<String, String>, selected: String, onSelect: (String) -> Unit) {
    Muted(label)
    Chips(options, selected, onSelect)
}

@Composable
fun Field(value: String, onChange: (String) -> Unit, label: String, modifier: Modifier = Modifier, lines: Int = 1) {
    OutlinedTextField(value, onChange, modifier.fillMaxWidth(), label = { Text(label) }, singleLine = lines == 1, minLines = lines, maxLines = if (lines == 1) 1 else 8)
}

@Composable
fun Confirm(text: String, onDismiss: () -> Unit, onConfirm: () -> Unit) {
    // hỏi xác nhận trên đảo: thẻ đen nảy ra từ đỉnh màn hình
    val grow = remember { Animatable(0.4f) }
    LaunchedEffect(Unit) { grow.animateTo(1f, spring(dampingRatio = 0.62f, stiffness = 380f)) }
    Dialog(onDismiss, DialogProperties(usePlatformDefaultWidth = false)) {
        Box(Modifier.fillMaxSize().clickable(remember { MutableInteractionSource() }, null, onClick = onDismiss)) {
            Column(
                Modifier.align(Alignment.TopCenter).statusBarsPadding().padding(12.dp).fillMaxWidth()
                    .graphicsLayer { scaleX = grow.value; scaleY = grow.value; transformOrigin = TransformOrigin(0.5f, 0f) }
                    .clip(RoundedCornerShape(30.dp)).background(Color.Black)
                    .clickable(remember { MutableInteractionSource() }, null) {}.padding(18.dp),
            ) {
                Text(text, color = Color.White, fontSize = 14.sp, maxLines = 12)
                Row(Modifier.padding(top = 14.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Button({ onDismiss() }, Modifier.weight(1f), colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF222A3B), contentColor = Color.White)) { Text("Thôi") }
                    Button({ onDismiss(); onConfirm() }, Modifier.weight(1f), colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFE5484D), contentColor = Color.White)) { Text("Đồng ý") }
                }
            }
        }
    }
}

@Composable
fun Info(label: String, value: String, color: Color = Color.Unspecified) {
    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp), horizontalArrangement = Arrangement.SpaceBetween) {
        Muted(label)
        Text(value, Modifier.padding(start = 16.dp), color = color, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
    }
}

@Composable
fun Picture(url: String, cookie: String, base: String, fallback: String, modifier: Modifier) {
    val context = LocalContext.current
    Box(
        modifier.clip(RoundedCornerShape(10.dp)).background(Color.hsv((fallback.hashCode() and 0xFFFF) % 360f, .6f, .4f)),
        contentAlignment = Alignment.Center,
    ) {
        Text(fallback.take(1).uppercase(), fontWeight = FontWeight.Bold)
        if (url.isNotEmpty()) {
            val request = remember(url, cookie) {
                ImageRequest.Builder(context).data(url).apply { if (url.startsWith("$base/")) addHeader("Cookie", cookie) }.build()
            }
            AsyncImage(request, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
        }
    }
}

@Composable
fun Thumb(state: AppState, film: Film?, name: String, modifier: Modifier = Modifier.size(96.dp, 58.dp)) =
    Picture(film?.thumb?.takeIf { it.isNotEmpty() }?.let(state.api::absolute) ?: "", state.api.cookie, state.api.base, name, modifier)

/** Tiến độ vẽ thành dải phim: khung xong màu ngọc, khung đang chạy màu cam. */
@Composable
fun FilmStrip(part: Float, modifier: Modifier = Modifier, frames: Int = 18, running: Boolean = true) {
    val idle = MaterialTheme.colorScheme.surfaceVariant
    val done = MaterialTheme.colorScheme.tertiary
    val now = MaterialTheme.colorScheme.primary
    Canvas(modifier.fillMaxWidth().height(22.dp).clip(RoundedCornerShape(5.dp)).background(Color(0xFF07090C))) {
        val gap = 3.dp.toPx()
        val w = (size.width - gap * (frames + 1)) / frames
        val full = (part.coerceIn(0f, 1f) * frames).toInt()
        for (i in 0 until frames) drawRoundRect(
            if (i < full) done else if (running && i == full) now else idle,
            Offset(gap + i * (w + gap), 4.dp.toPx()), Size(w, size.height - 8.dp.toPx()), CornerRadius(2.dp.toPx()),
        )
    }
}
