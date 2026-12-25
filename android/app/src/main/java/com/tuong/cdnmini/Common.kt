package com.tuong.cdnmini

import androidx.compose.foundation.background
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

/** Khung trang: tiêu đề, nút quay lại (nếu có) và các nút bên phải. */
@Composable
fun Page(title: String, onBack: (() -> Unit)? = null, actions: @Composable RowScope.() -> Unit = {}, content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        Row(Modifier.fillMaxWidth().padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            if (onBack != null) TextButton(onBack, contentPadding = PaddingValues(0.dp), modifier = Modifier.width(36.dp)) { Text("‹", fontSize = 32.sp) }
            Text(title, Modifier.weight(1f), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.ExtraBold, maxLines = 2)
            actions()
        }
        content()
    }
}

@Composable
fun Block(title: String = "", onClick: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit) {
    val inner: @Composable ColumnScope.() -> Unit = {
        Column(Modifier.fillMaxWidth().padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (title.isNotEmpty()) Text(title, fontWeight = FontWeight.Bold, fontSize = 17.sp)
            content()
        }
    }
    if (onClick != null) Card(onClick, Modifier.fillMaxWidth(), content = inner) else Card(Modifier.fillMaxWidth(), content = inner)
}

@Composable
fun Chips(options: Map<String, String>, selected: String, onSelect: (String) -> Unit) {
    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        options.forEach { (key, name) -> FilterChip(selected == key, { onSelect(key) }, { Text(name) }) }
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
