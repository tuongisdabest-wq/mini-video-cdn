package com.tuong.cdnmini

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.fragment.app.FragmentActivity

fun copyText(context: Context, text: String) {
    (context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(ClipData.newPlainText("link", text))
}

fun episodeName(f: Film) = if (f.group?.type == "series") "S${f.season} · Tập ${f.episode}" else ""

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun Library(state: AppState, site: Int = 0) {
    var query by rememberSaveable { mutableStateOf("") }
    var category by rememberSaveable { mutableStateOf(state.filmFilter.takeIf { it in CATEGORIES } ?: "") }
    var section by rememberSaveable { mutableStateOf("") }
    var sort by rememberSaveable { mutableStateOf("new") }
    var group by rememberSaveable { mutableStateOf("") }
    val selected = remember { mutableStateListOf<String>() }
    selected.removeAll { id -> state.films.none { it.id == id } }

    // "Tất cả" không gồm 0001
    val activity = LocalContext.current as FragmentActivity
    val locked = category == "sensitive" && !Lock.open
    if (locked) selected.clear()
    val base = state.films.filter { !locked }.filter { site == 0 || it.site == site }.filter { if (category == "sensitive") it.category == "sensitive" else it.category != "sensitive" && (category.isEmpty() || it.category == category) }
    if (group.isNotEmpty() && base.none { it.group?.id == group }) group = ""
    val q = query.trim()
    val shown = base.filter { f ->
        val inSection = when (section) {
            "movie" -> f.movie
            "tv" -> f.group?.type == "series"
            "video" -> !f.movie && f.group?.type != "series"
            else -> true
        }
        inSection && (group.isEmpty() || f.group?.id == group) && (site > 0 || group.isNotEmpty() || q.isNotEmpty() || f.group == null) &&
            (q.isEmpty() || f.title.contains(q, true) || f.id.contains(q, true) || f.group?.name?.contains(q, true) == true)
    }.let { list ->
        if (group.isNotEmpty()) list.sortedWith(episodeOrder) else when (sort) {
            "old" -> list.sortedBy { it.addedAt }
            "name" -> list.sortedBy { it.title.lowercase() }
            "size" -> list.sortedByDescending { it.bytes }
            else -> list.sortedByDescending { it.addedAt }
        }
    }
    val groups = if (site == 0 && group.isEmpty() && q.isEmpty()) base.filter { it.group != null }.groupBy { it.group!!.id }.values
        .filter { section.isEmpty() || (section == "tv") == (it[0].group!!.type == "series") && section != "movie" }
        .sortedBy { it[0].group!!.name.lowercase() } else emptyList()
    val current = state.films.firstOrNull { it.group?.id == group }?.group

    Page(current?.name ?: if (site > 0) state.sites.firstOrNull { it.site == site }?.project ?: "Kho" else "Tất cả phim", onBack = { if (group.isNotEmpty()) group = "" else state.back() }) {
        Field(query, { query = it }, "Tìm theo tên hoặc mã")
        Chips(linkedMapOf("" to "Tất cả") + CATEGORIES, category) {
            selected.clear()
            if (it == "sensitive") Lock.ask(activity, { m -> state.message = m }) { category = it } else category = it
        }
        if (locked) Button({ Lock.ask(activity, { state.message = it }) }, Modifier.fillMaxWidth()) { Text("🔒 Mở khóa 0001") }
        Chips(linkedMapOf("" to "Mọi loại", "movie" to "Điện ảnh", "tv" to "TV series", "video" to "Video thường"), section) { section = it }
        Chips(linkedMapOf("new" to "Mới thêm", "old" to "Cũ nhất", "name" to "Tên A-Z", "size" to "Lớn nhất"), sort) { sort = it }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Muted("${base.size} phim, ${size(base.sumOf { it.bytes })}. Giữ một phim để chọn.", Modifier.weight(1f))
            if (current?.type == "series") TextButton({ state.open(Screen.ZipSubs(group)) }) { Text("Sub từ zip") }
        }
        if (selected.isNotEmpty()) SelectionBar(state, selected, shown)
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp), contentPadding = PaddingValues(vertical = 8.dp)) {
            if (groups.isNotEmpty()) item {
                LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    items(groups, key = { it[0].group!!.id }) { list ->
                        val g = list[0].group!!
                        Column(Modifier.width(140.dp).combinedClickable(onClick = { group = g.id })) {
                            Thumb(state, list.firstOrNull { it.cover } ?: list.minWith(episodeOrder), g.name, Modifier.size(140.dp, 80.dp))
                            Text(g.name, fontWeight = FontWeight.Bold, maxLines = 2, overflow = TextOverflow.Ellipsis, fontSize = 13.sp)
                            Muted("${list.size} ${if (g.type == "series") "tập" else "video"}")
                        }
                    }
                }
            }
            items(shown, key = { it.id }) { film ->
                val checked = film.id in selected
                Card(colors = if (checked) CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer) else CardDefaults.cardColors()) {
                    Row(
                        Modifier.fillMaxWidth().combinedClickable(
                            onClick = { if (selected.isEmpty()) state.open(Screen.Detail(film.id)) else if (checked) selected.remove(film.id) else selected.add(film.id) },
                            onLongClick = { if (!checked) selected.add(film.id) },
                        ).padding(10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Thumb(state, film, film.title)
                        Spacer(Modifier.width(12.dp))
                        Column(Modifier.weight(1f)) {
                            Text(displayName(film.title), fontWeight = FontWeight.Bold, maxLines = 2)
                            Text(listOf(episodeName(film), CATEGORIES[film.category] ?: film.category, duration(film.duration)).filter { it.isNotEmpty() }.joinToString(" · "), fontSize = 12.sp)
                            Muted("${film.renditions.firstOrNull() ?: "-"} · ${size(film.bytes)}${if (film.tmdbId > 0) " · TMDB ${film.tmdbId}" else ""}")
                        }
                        if (selected.isNotEmpty()) Checkbox(checked, null)
                    }
                }
            }
        }
    }
}

@Composable
private fun SelectionBar(state: AppState, selected: MutableList<String>, shown: List<Film>) {
    val context = LocalContext.current
    var menu by remember { mutableStateOf("") }
    var confirm by remember { mutableStateOf<Pair<String, () -> Unit>?>(null) }
    val films = state.films.filter { it.id in selected }
    val one = films.singleOrNull()
    fun done() = selected.clear()

    fun sendGroup(extra: Array<Pair<String, Any?>>, text: String) {
        val ids = films.sortedBy { it.title.lowercase() }.map { it.id }
        done()
        state.act("$text Vài phút nữa sẽ cập nhật.") { state.api.post("/api/group", obj("ids" to arr(ids), *extra)) }
    }

    Row(verticalAlignment = Alignment.CenterVertically) {
        Text("${selected.size} phim", Modifier.weight(1f), fontWeight = FontWeight.Bold, maxLines = 1)
        TextButton({ shown.forEach { if (it.id !in selected) selected.add(it.id) } }) { Text("Chọn hết") }
        TextButton({ done() }) { Text("Bỏ chọn") }
        Box {
            Button({ menu = "main" }) { Text("Thao tác") }
            DropdownMenu(menu == "main", { menu = "" }) {
                @Composable fun item(name: String, onClick: () -> Unit) = DropdownMenuItem({ Text(name) }, onClick)
                if (one != null) item("Phát") { menu = ""; done(); state.open(Screen.Play(one.id)) }
                item("Chép link") { menu = ""; copyText(context, films.joinToString("\n") { it.master }); state.message = "Đã chép ${films.size} link" }
                item("Đổi loại") { menu = "cat" }
                item("Nhóm") { menu = "group" }
                item("TMDB") { menu = "tmdb" }
                if (one != null) item("Sửa sub") { menu = ""; done(); state.open(Screen.Subs(one.id)) }
                item("Xóa sub") {
                    menu = ""
                    val ids = films.map { it.id }
                    confirm = "Xóa toàn bộ sub của ${ids.size} phim? Link master sẽ đổi." to {
                        done()
                        state.act("") {
                            val r = state.api.post("/api/nosub", obj("ids" to arr(ids)))
                            state.message = "Đã gửi ${r.optJSONArray("started")?.length() ?: 0} phim, ${r.optJSONArray("none")?.length() ?: 0} phim không có sub"
                        }
                    }
                }
                item("Xóa phim") {
                    menu = ""
                    val ids = films.map { it.id }
                    confirm = "Xóa ${ids.size} phim? Không hoàn tác được." to {
                        done()
                        state.deleteFilms(ids)
                    }
                }
            }
            DropdownMenu(menu == "cat", { menu = "" }) {
                CATEGORIES.forEach { (key, name) ->
                    DropdownMenuItem({ Text(name) }, {
                        menu = ""
                        val ids = films.map { it.id }
                        done()
                        state.act("Đã gửi lệnh đổi loại") { ids.forEach { state.api.post("/api/relabel", obj("id" to it, "category" to key)) } }
                    })
                }
            }
            DropdownMenu(menu == "group", { menu = "" }) {
                @Composable fun item(name: String, onClick: () -> Unit) = DropdownMenuItem({ Text(name) }, onClick)
                item("Gắn vào phim bộ") { menu = "series" }
                item("Gắn vào album") { menu = "album" }
                item("Đặt là Điện ảnh") { menu = ""; sendGroup(arrayOf("type" to "movie"), "Đã gửi.") }
                item("Gỡ nhóm, đặt là video thường") { menu = ""; sendGroup(arrayOf("type" to "none"), "Đã gửi.") }
                if (one?.group?.type == "series") item("Sửa số tập") { menu = "episode" }
                if (one?.group != null) item("Đặt làm ảnh bìa") { menu = ""; sendGroup(arrayOf("cover" to true), "Đã gửi.") }
            }
        }
    }
    if (menu == "series" || menu == "album") {
        val type = menu
        var name by remember { mutableStateOf(films.firstNotNullOfOrNull { it.group?.name } ?: "") }
        var season by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { menu = "" },
            title = { Text(if (type == "series") "Phim bộ" else "Album") },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState())) {
                    Field(name, { name = it }, "Tên")
                    if (type == "series") Field(season, { season = it.filter(Char::isDigit) }, "Season (để trống: tự đọc)")
                    state.films.mapNotNull { it.group }.filter { it.type == type }.distinct().forEach { g -> TextButton({ name = g.name }) { Text(g.name) } }
                }
            },
            confirmButton = {
                TextButton({
                    menu = ""
                    val extra = mutableListOf<Pair<String, Any?>>("type" to type, "name" to name.trim())
                    season.toIntOrNull()?.let { extra.add("season" to it) }
                    sendGroup(extra.toTypedArray(), "Đã gửi.")
                }, enabled = slug(name).isNotEmpty()) { Text("Lưu") }
            },
            dismissButton = { TextButton({ menu = "" }) { Text("Thôi") } },
        )
    }
    if (menu == "episode" && one != null) {
        var season by remember { mutableStateOf(one.season.toString()) }
        var episode by remember { mutableStateOf(one.episode.toString()) }
        AlertDialog(
            onDismissRequest = { menu = "" },
            text = { Column { Field(season, { season = it.filter(Char::isDigit) }, "Season"); Field(episode, { episode = it.filter(Char::isDigit) }, "Tập") } },
            confirmButton = { TextButton({ menu = ""; sendGroup(arrayOf("season" to (season.toIntOrNull() ?: 0), "episode" to (episode.toIntOrNull() ?: 0)), "Đã gửi.") }) { Text("Lưu") } },
            dismissButton = { TextButton({ menu = "" }) { Text("Thôi") } },
        )
    }
    if (menu == "tmdb") TmdbDialog(state, films, { menu = "" }) { done() }
    confirm?.let { (text, action) -> Confirm(text, { confirm = null }, action) }
}
