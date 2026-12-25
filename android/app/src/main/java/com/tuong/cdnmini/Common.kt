package com.tuong.cdnmini

import androidx.compose.foundation.background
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

val Good = Color(0xFF4ADE80)
val Warn = Color(0xFFFBBF24)
val Bad = Color(0xFFF87171)

fun stateColor(state: String) = when (state) {
    "run" -> Color(0xFF2DD4BF); "wait", "ask" -> Warn; "ok" -> Good; "bad" -> Bad; else -> Color(0xFF8EA0B2)
}

@Composable
fun Muted(text: String, modifier: Modifier = Modifier) =
    Text(text, modifier, color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp)

/** Dải mờ sau thanh trạng thái để chữ cuộn lên không đè vào đồng hồ. */
@Composable
fun StatusScrim() = Box(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.background.copy(alpha = .92f)).statusBarsPadding())

@Composable
fun H2(text: String, modifier: Modifier = Modifier) = Text(text, modifier, fontSize = 17.sp, fontWeight = FontWeight.Bold)

@Composable
fun CircleButton(icon: ImageVector, label: String, size: Dp = 40.dp, back: Color = MaterialTheme.colorScheme.surfaceContainerHigh, tint: Color = MaterialTheme.colorScheme.onSurface, onClick: () -> Unit) {
    Box(Modifier.size(size).clip(CircleShape).background(back).clickable(onClickLabel = label, onClick = onClick), contentAlignment = Alignment.Center) {
        Icon(icon, label, Modifier.size(size * .52f), tint)
    }
}

/** Chip bo tròn kiểu demo: chọn thì nền sáng chữ tối. */
@Composable
fun Pill(text: String, on: Boolean, onClick: () -> Unit) {
    Text(
        text,
        Modifier.clip(CircleShape).background(if (on) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.surfaceContainerHigh)
            .clickable(onClick = onClick).padding(horizontal = 15.dp, vertical = 8.dp),
        color = if (on) MaterialTheme.colorScheme.background else MaterialTheme.colorScheme.onSurface,
        fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold,
    )
}

/** Thẻ nền tối bo tròn, không đổ bóng. */
@Composable
fun Panel(modifier: Modifier = Modifier, onClick: (() -> Unit)? = null, padding: Dp = 14.dp, content: @Composable ColumnScope.() -> Unit) {
    Column(
        modifier.clip(RoundedCornerShape(18.dp)).background(MaterialTheme.colorScheme.surfaceContainer)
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
    AlertDialog(
        onDismissRequest = onDismiss, text = { Text(text) },
        confirmButton = { TextButton({ onDismiss(); onConfirm() }) { Text("Đồng ý") } },
        dismissButton = { TextButton(onDismiss) { Text("Thôi") } },
    )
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
            val request = ImageRequest.Builder(context).data(url)
            if (url.startsWith("$base/")) request.addHeader("Cookie", cookie)
            AsyncImage(request.build(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
        }
    }
}

@Composable
fun Thumb(state: AppState, film: Film?, name: String, modifier: Modifier = Modifier.size(96.dp, 58.dp)) =
    Picture(film?.thumb?.takeIf { it.isNotEmpty() }?.let(state.api::absolute) ?: "", state.api.cookie, state.api.base, name, modifier)
