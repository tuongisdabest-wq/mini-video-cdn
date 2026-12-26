package com.tuong.cdnmini

import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@Composable
private fun Option(icon: ImageVector, title: String, note: String, onClick: () -> Unit) {
    Panel(Modifier.fillMaxWidth().padding(top = 9.dp), onClick, 13.dp) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(44.dp).clip(RoundedCornerShape(14.dp)).background(MaterialTheme.colorScheme.secondaryContainer), contentAlignment = Alignment.Center) {
                Icon(icon, null, Modifier.size(22.dp), MaterialTheme.colorScheme.primary)
            }
            Spacer(Modifier.width(13.dp))
            Column { Text(title, fontSize = 14.sp, fontWeight = FontWeight.SemiBold); Muted(note) }
        }
    }
}

/** Bảng thêm phim mở từ nút +. Dán link là tự nhận loại. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AddSheet(state: AppState, magnet: MagnetState, close: () -> Unit) {
    var text by remember { mutableStateOf("") }
    val context = LocalContext.current
    fun go() {
        val links = parseLinks(text).list
        close()
        if (links.any { it.startsWith("magnet:", true) }) {
            magnet.input = text
            state.open(Screen.Magnet)
        } else state.open(Screen.Add(text))
    }
    ModalBottomSheet(close, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        Column(Modifier.padding(start = 20.dp, end = 20.dp, bottom = 28.dp)) {
            Text("Thêm phim", fontSize = 20.sp, fontWeight = FontWeight.ExtraBold)
            Spacer(Modifier.height(10.dp))
            OutlinedTextField(
                text, { text = it }, Modifier.fillMaxWidth(), placeholder = { Text("Dán link vào đây") }, maxLines = 4, shape = RoundedCornerShape(16.dp),
                leadingIcon = { Icon(Icons.link, null, Modifier.size(20.dp)) },
                trailingIcon = {
                    TextButton({
                        val clip = (context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).primaryClip
                        clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(context)?.let { text = appendLinks(text, it.toString()).first }
                    }) { Text("Dán") }
                },
            )
            Muted("Drive, Yandex, PikPak, M3U8, magnet. App tự nhận loại link.", Modifier.padding(top = 8.dp))
            if (text.isNotBlank()) Button({ go() }, Modifier.fillMaxWidth().padding(top = 10.dp).height(48.dp)) { Text("Tiếp tục", fontWeight = FontWeight.Bold) }
            Option(Icons.magnet, "Magnet", "Quét rồi chọn từng file") { close(); state.open(Screen.Magnet) }
            Option(Icons.file, "File .torrent", "Chọn từ điện thoại") { close(); state.pickTorrent = true; state.open(Screen.Magnet) }
            Option(Icons.plus, "Nhập chi tiết", "Phim bộ, album, phụ đề, cách xử lý") { close(); state.open(Screen.Add()) }
        }
    }
}
