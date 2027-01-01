package com.tuong.cdnmini

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Trang gốc của "app" 0001: hai tab Phim và Tải. */
@Composable
fun VaultRoot(state: AppState) {
    if (state.tab == 2) HiddenHistory(state, root = true) else VaultHome(state)
}

@Composable
private fun VaultHome(state: AppState) {
    val context = LocalContext.current
    val watch = remember { Watch(context) }
    var query by rememberSaveable { mutableStateOf("") }
    var view by rememberSaveable { mutableStateOf("new") }
    val films = remember(state.films) { state.films.filter { it.category == "sensitive" } }
    val q = query.trim()
    val shown = entries(films.filter { q.isEmpty() || it.title.contains(q, true) || it.group?.name?.contains(q, true) == true })
        .filter { e -> view != "unseen" || e.items.none { watch.get(it.id)?.let { s -> s.started || s.finished } == true } }
        .let { list ->
            when (view) {
                "name" -> list.sortedBy { it.name.lowercase() }
                "size" -> list.sortedByDescending { e -> e.items.sumOf { it.bytes } }
                else -> list
            }
        }
    val continuing = films.mapNotNull { f -> watch.get(f.id)?.takeIf { it.started }?.let { f to it } }.sortedByDescending { it.second.at }.take(10)

    Page("0001", actions = { CircleButton(Icons.list, "Quản lý") { state.open(Screen.Manage()) } }) {
        Field(query, { query = it }, "Tìm phim")
        Chips(linkedMapOf("new" to "Mới thêm", "unseen" to "Chưa xem", "name" to "Tên A-Z", "size" to "Lớn nhất"), view) { view = it }
        LazyColumn(Modifier.weight(1f).fillMaxWidth(), contentPadding = PaddingValues(top = 8.dp, bottom = 16.dp)) {
            if (shown.isEmpty()) item { Muted(if (state.loaded) "Chưa có phim nào." else "Đang tải thư viện…", Modifier.padding(vertical = 20.dp)) }
            if (continuing.isNotEmpty() && q.isEmpty()) item {
                H2("Xem tiếp", Modifier.padding(top = 6.dp, bottom = 10.dp))
                LazyRow(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    items(continuing, key = { it.first.id }) { (f, seen) ->
                        Column(Modifier.width(200.dp).clickable { state.open(Screen.Play(f.id)) }) {
                            Box(Modifier.fillMaxWidth().aspectRatio(16f / 9f)) {
                                Thumb(state, f, f.title, Modifier.fillMaxSize())
                                WatchBar(seen.part, Modifier.align(Alignment.BottomCenter).padding(8.dp))
                            }
                            Text(f.title, Modifier.padding(top = 6.dp), fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Muted("Còn ${duration((seen.length - seen.position) / 1000.0)}")
                        }
                    }
                }
            }
            // hai cột: ảnh lớn hơn app chính
            items(shown.chunked(2), key = { it.first().key }) { row ->
                Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    row.forEach { e -> Box(Modifier.weight(1f)) { PosterCard(state, e, androidx.compose.ui.unit.Dp.Unspecified) } }
                    repeat(2 - row.size) { Spacer(Modifier.weight(1f)) }
                }
            }
        }
    }
}

/** Thanh dưới riêng của 0001, có nút khoá ngay. */
@Composable
fun VaultBar(tab: Int, select: (Int) -> Unit, add: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    Box(Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal = 14.dp, vertical = 8.dp)) {
        Row(
            Modifier.fillMaxWidth().height(64.dp).shadow(10.dp, RoundedCornerShape(32.dp)).clip(RoundedCornerShape(32.dp))
                .background(colors.surfaceContainer).padding(horizontal = 8.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceAround,
        ) {
            @Composable
            fun item(name: String, icon: ImageVector, on: Boolean, tap: () -> Unit) {
                Row(
                    Modifier.height(48.dp).clip(CircleShape).background(if (on) colors.primary else Color.Transparent)
                        .clickable(onClickLabel = name, onClick = tap).padding(horizontal = 14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(icon, name, Modifier.size(23.dp), if (on) colors.onPrimary else colors.onSurfaceVariant)
                    if (on) Text(name, Modifier.padding(start = 6.dp), color = colors.onPrimary, fontSize = 13.sp, fontWeight = FontWeight.Bold, maxLines = 1)
                }
            }
            item("Phim", Icons.film, tab != 2) { select(0) }
            item("Thêm", Icons.plus, false, add)
            item("Tải", Icons.down, tab == 2) { select(2) }
            item("Khoá", Icons.back, false) { Lock.close() }
        }
    }
}
