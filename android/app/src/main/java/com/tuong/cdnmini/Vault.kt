package com.tuong.cdnmini

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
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
import androidx.compose.ui.graphics.Brush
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
    val hero = films.mapNotNull { f -> watch.get(f.id)?.takeIf { it.started }?.let { f to it } }.maxByOrNull { it.second.at }
    var searching by rememberSaveable { mutableStateOf(false) }
    var sorting by remember { mutableStateOf(false) }
    val views = linkedMapOf("new" to "Mới thêm", "unseen" to "Chưa xem", "name" to "Tên A-Z", "size" to "Lớn nhất")

    Page("Tối nay", actions = { CircleButton(Icons.search, "Tìm phim", 46.dp) { searching = !searching; query = "" } }) {
        if (searching) Field(query, { query = it }, "Tìm phim")
        LazyColumn(Modifier.weight(1f).fillMaxWidth(), contentPadding = PaddingValues(bottom = 16.dp)) {
            if (hero != null && q.isEmpty()) item {
                val (f, seen) = hero
                Box(Modifier.fillMaxWidth().height(230.dp).clip(RoundedCornerShape(30.dp)).clickable { state.open(Screen.Play(f.id)) }) {
                    Thumb(state, f, f.title, Modifier.fillMaxSize())
                    Box(Modifier.fillMaxSize().background(Brush.verticalGradient(.4f to Color.Transparent, 1f to Color(0xCC000000))))
                    Column(Modifier.align(Alignment.BottomStart).padding(start = 18.dp, end = 88.dp, bottom = 24.dp)) {
                        Text("Xem tiếp · còn ${duration((seen.length - seen.position) / 1000.0)}", color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                        Text(f.title, color = Color.White, fontSize = 22.sp, fontWeight = FontWeight.ExtraBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                    Box(Modifier.align(Alignment.BottomEnd).padding(end = 16.dp, bottom = 24.dp).size(56.dp).clip(CircleShape).background(Orange), contentAlignment = Alignment.Center) {
                        Icon(Icons.play, "Xem tiếp", Modifier.size(28.dp), Color.White)
                    }
                    WatchBar(seen.part, Modifier.align(Alignment.BottomCenter).padding(horizontal = 18.dp, vertical = 11.dp))
                }
            }
            item {
                Row(Modifier.fillMaxWidth().padding(top = 16.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                    H2(if (view == "new") "Mới thêm" else "Phim", Modifier.weight(1f))
                    Box {
                        Pill(views[view] ?: "", false) { sorting = true }
                        DropdownMenu(sorting, { sorting = false }) {
                            views.forEach { (key, name) -> DropdownMenuItem({ Text(name) }, { view = key; sorting = false }) }
                            DropdownMenuItem({ Text("Quản lý / xoá") }, { sorting = false; state.open(Screen.Manage()) })
                        }
                    }
                }
            }
            if (shown.isEmpty()) item { Muted(if (state.loaded) "Chưa có phim nào." else "Đang tải thư viện…", Modifier.padding(vertical = 20.dp)) }
            items(shown.chunked(2), key = { it.first().key }) { row ->
                Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    row.forEach { e -> Box(Modifier.weight(1f)) { WideCard(state, e, watch.get(e.cover.id)?.takeIf { it.started }?.part) } }
                    repeat(2 - row.size) { Spacer(Modifier.weight(1f)) }
                }
            }
        }
    }
}

/** Thẻ ảnh ngang (đúng khung hình video). Chạm mở trang phim, giữ để quản lý. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun WideCard(state: AppState, entry: Entry, part: Float?) {
    Column(Modifier.fillMaxWidth().combinedClickable(onClick = { state.open(Screen.Detail(entry.cover.id)) }, onLongClick = { state.open(Screen.Manage()) })) {
        Box(Modifier.fillMaxWidth().aspectRatio(16f / 9f).clip(RoundedCornerShape(22.dp))) {
            Thumb(state, entry.cover, entry.name, Modifier.fillMaxSize())
            if (part != null) WatchBar(part, Modifier.align(Alignment.BottomCenter).padding(10.dp))
            else Text(
                if (entry.group == null) duration(entry.cover.duration) else entry.note,
                Modifier.align(Alignment.BottomEnd).padding(8.dp).clip(RoundedCornerShape(8.dp)).background(Color(0x99000000)).padding(horizontal = 7.dp, vertical = 1.dp),
                color = Color.White, fontSize = 11.sp, fontWeight = FontWeight.SemiBold,
            )
        }
        Text(entry.name, Modifier.padding(top = 7.dp), fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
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
                    KeoIcon(icon, name, Modifier.size(25.dp), if (on) colors.onPrimary else colors.onSurface, if (on) colors.onPrimary else colors.primary)
                    if (on) Text(name, Modifier.padding(start = 6.dp), color = colors.onPrimary, fontSize = 13.sp, fontWeight = FontWeight.Bold, maxLines = 1)
                }
            }
            item("Phim", Icons.play, tab != 2) { select(0) }
            item("Thêm", Icons.plus, false, add)
            item("Tải", Icons.down, tab == 2) { select(2) }
            item("Khoá", Icons.lock, false) { Lock.close() }
        }
    }
}
