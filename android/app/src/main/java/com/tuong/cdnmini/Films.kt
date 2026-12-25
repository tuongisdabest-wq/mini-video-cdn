package com.tuong.cdnmini

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

/** Một đầu phim trên kệ: phim lẻ, hoặc cả bộ/album. */
private class Entry(val items: List<Film>) {
    val newest = items.maxBy { it.addedAt }
    val cover = items.firstOrNull { it.cover } ?: items.minWith(episodeOrder)
    val group get() = items[0].group
    val name get() = group?.name ?: items[0].title
    val key get() = group?.id ?: items[0].id
    val note get() = when {
        group == null -> items[0].year.ifEmpty { duration(items[0].duration) }
        group?.type == "series" -> "${items.size} tập"
        else -> "${items.size} video"
    }
}

private fun entries(films: List<Film>) = films.groupBy { it.group?.id ?: it.id }.values.map(::Entry).sortedByDescending { it.newest.addedAt }

private fun addedToday(f: Film) = runCatching { Instant.parse(f.addedAt).atZone(ZoneId.systemDefault()).toLocalDate() == LocalDate.now() }.getOrDefault(false)

/** Ảnh chụp từ video làm nền, có ảnh TMDB thì phủ lên (tải lỗi vẫn còn ảnh dưới). */
@Composable
fun Cover(state: AppState, film: Film, name: String, image: String, modifier: Modifier) {
    Box(modifier) {
        Thumb(state, film, name, Modifier.fillMaxSize())
        if (image.isNotEmpty()) AsyncImage(image, null, Modifier.fillMaxSize().clip(RoundedCornerShape(10.dp)), contentScale = ContentScale.Crop,
            onSuccess = { android.util.Log.w("ARTDBG", "anh ok $image") }, onError = { android.util.Log.w("ARTDBG", "anh loi $image ${it.result.throwable}") })
    }
}

@Composable
private fun PosterCard(state: AppState, entry: Entry, width: Dp = 108.dp) {
    val art = rememberArt(entry.cover)
    Column(Modifier.width(width).clickable { state.open(Screen.Detail(entry.cover.id)) }) {
        Cover(state, entry.cover, entry.name, art?.poster ?: "", Modifier.fillMaxWidth().aspectRatio(.69f))
        Text(entry.name, Modifier.padding(top = 6.dp), fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Muted(entry.note)
    }
}

/** Thanh tiến độ mảnh nằm trên ảnh. */
@Composable
fun WatchBar(part: Float, modifier: Modifier = Modifier) {
    Box(modifier.fillMaxWidth().height(4.dp).clip(CircleShape).background(Color(0x55FFFFFF))) {
        Box(Modifier.fillMaxWidth(part).fillMaxHeight().background(Orange))
    }
}

@Composable
private fun Shade(top: Boolean = true) {
    val back = MaterialTheme.colorScheme.background
    Box(Modifier.fillMaxSize().background(Brush.verticalGradient(0f to if (!top) Color.Transparent else if (back.luminance() > .5f) back.copy(alpha = .85f) else Color(0x99000000), .25f to Color.Transparent, .5f to Color.Transparent, 1f to back)))
}

@Composable
private fun Hero(state: AppState, entry: Entry) {
    val film = entry.cover
    val art = rememberArt(film)
    val watch = Watch(LocalContext.current)
    Box(Modifier.fillMaxWidth().height(390.dp)) {
        Cover(state, film, entry.name, art?.backdrop ?: "", Modifier.fillMaxSize())
        Shade()
        Column(Modifier.align(Alignment.BottomStart).padding(20.dp)) {
            Text(if (addedToday(entry.newest)) "MỚI THÊM HÔM NAY" else "MỚI THÊM", color = MaterialTheme.colorScheme.primary, fontSize = 11.sp, fontWeight = FontWeight.Bold)
            Text(entry.name, fontSize = 30.sp, lineHeight = 36.sp, fontWeight = FontWeight.ExtraBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Muted(listOf(film.year, if (entry.group == null) duration(film.duration) else entry.note, film.renditions.firstOrNull() ?: "").filter { it.isNotEmpty() }.joinToString(" · "))
            Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Button({ state.open(Screen.Play(if (entry.group == null) film.id else watch.next(entry.items.sortedWith(episodeOrder)).id)) }, shape = RoundedCornerShape(14.dp)) {
                    Icon(Icons.play, null, Modifier.size(18.dp)); Spacer(Modifier.width(6.dp)); Text("Xem ngay", fontWeight = FontWeight.Bold)
                }
                FilledTonalButton({ state.open(Screen.Detail(film.id)) }, shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.filledTonalButtonColors(containerColor = MaterialTheme.colorScheme.surfaceContainerHigh, contentColor = MaterialTheme.colorScheme.onSurface)) { Text("Chi tiết") }
            }
        }
    }
}

@Composable
private fun Shelf(state: AppState, title: String, list: List<Entry>) {
    if (list.isEmpty()) return
    H2(title, Modifier.padding(start = 20.dp, top = 18.dp, bottom = 10.dp))
    LazyRow(contentPadding = PaddingValues(horizontal = 20.dp), horizontalArrangement = Arrangement.spacedBy(11.dp)) {
        items(list.take(20), key = { it.key }) { PosterCard(state, it) }
    }
}

@Composable
fun FilmsTab(state: AppState) {
    val watch = Watch(LocalContext.current)
    val filter = state.filmFilter
    val films = state.films.filter {
        when (filter) {
            "sensitive" -> it.category == "sensitive"
            "series" -> it.category != "sensitive" && it.group?.type == "series"
            "" -> it.category != "sensitive"
            else -> it.category == filter
        }
    }
    val all = entries(films)
    val continuing = films.mapNotNull { f -> watch.get(f.id)?.takeIf { it.started }?.let { f to it } }.sortedByDescending { it.second.at }.take(10)

    val list = rememberLazyListState()
    val scrolled by remember { derivedStateOf { list.firstVisibleItemIndex > 0 || list.firstVisibleItemScrollOffset > 200 } }
    LazyColumn(Modifier.fillMaxSize(), state = list, contentPadding = PaddingValues(bottom = 16.dp)) {
        item {
            Box {
                if (all.isNotEmpty()) Hero(state, all.first()) else Spacer(Modifier.height(110.dp))
                Row(Modifier.fillMaxWidth().statusBarsPadding().padding(horizontal = 20.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                    Row(Modifier.weight(1f)) {
                        Text("mini", fontSize = 21.sp, fontWeight = FontWeight.ExtraBold)
                        Text("cdn", fontSize = 21.sp, fontWeight = FontWeight.ExtraBold, color = MaterialTheme.colorScheme.primary)
                    }
                    CircleButton(Icons.search, "Tìm phim") { state.open(Screen.Manage()) }
                    Spacer(Modifier.width(8.dp))
                    CircleButton(Icons.list, "Quản lý phim") { state.open(Screen.Manage()) }
                }
            }
        }
        item {
            Box(Modifier.padding(horizontal = 20.dp)) {
                Chips(linkedMapOf("" to "Tất cả", "long" to "Phim dài", "series" to "Phim bộ", "normal" to "Thường", "sensitive" to "0001"), filter) { state.filmFilter = it }
            }
        }
        if (all.isEmpty()) item { Muted(if (state.loaded) "Chưa có phim nào ở mục này." else "Đang tải thư viện…", Modifier.padding(20.dp)) }
        if (continuing.isNotEmpty()) item {
            H2("Xem tiếp", Modifier.padding(start = 20.dp, top = 18.dp, bottom = 10.dp))
            LazyRow(contentPadding = PaddingValues(horizontal = 20.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                items(continuing, key = { it.first.id }) { (f, seen) ->
                    Column(Modifier.width(200.dp).clickable { state.open(Screen.Play(f.id)) }) {
                        Box(Modifier.fillMaxWidth().aspectRatio(16f / 9f)) {
                            Thumb(state, f, f.title, Modifier.fillMaxSize())
                            Box(Modifier.align(Alignment.Center).size(40.dp).clip(CircleShape).background(Color(0xAA000000)), contentAlignment = Alignment.Center) {
                                Icon(Icons.play, "Xem tiếp", Modifier.size(20.dp), Color.White)
                            }
                            WatchBar(seen.part, Modifier.align(Alignment.BottomCenter).padding(8.dp))
                        }
                        Text(f.group?.let { "${it.name} · Tập ${f.episode}" } ?: f.title, Modifier.padding(top = 6.dp), fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Muted("Còn ${duration((seen.length - seen.position) / 1000.0)}")
                    }
                }
            }
        }
        if (filter.isEmpty()) {
            item { Shelf(state, "Mới thêm", all) }
            item { Shelf(state, "Phim bộ", all.filter { it.group?.type == "series" }) }
            item { Shelf(state, "Điện ảnh", all.filter { it.items[0].movie }) }
        } else {
            items(all.chunked(3), key = { it.first().key }) { row ->
                Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 7.dp), horizontalArrangement = Arrangement.spacedBy(11.dp)) {
                    row.forEach { Box(Modifier.weight(1f)) { PosterCard(state, it, 130.dp) } }
                    repeat(3 - row.size) { Spacer(Modifier.weight(1f)) }
                }
            }
        }
    }
    if (scrolled) StatusScrim()
}

@Composable
private fun Action(icon: ImageVector, text: String, color: Color = Color.Unspecified, onClick: () -> Unit) {
    val tint = if (color == Color.Unspecified) MaterialTheme.colorScheme.onSurface else color
    Column(Modifier.clip(RoundedCornerShape(12.dp)).clickable(onClick = onClick).padding(8.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Icon(icon, null, Modifier.size(23.dp), tint)
        Text(text, Modifier.padding(top = 4.dp), color = tint, fontSize = 11.sp)
    }
}

/** Trang riêng của một phim hoặc một bộ. */
@Composable
fun DetailScreen(state: AppState, id: String) {
    val film = state.films.firstOrNull { it.id == id }
    if (film == null) { Page("Phim", state::back) { Muted("Phim không còn trong thư viện") }; return }
    val context = LocalContext.current
    val watch = Watch(context)
    val episodes = film.group?.let { g -> state.films.filter { it.group?.id == g.id }.sortedWith(episodeOrder) } ?: emptyList()
    val target = if (episodes.isEmpty()) film else watch.next(episodes)
    val art = rememberArt(film)
    val name = film.group?.name ?: film.title
    var tmdb by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf(false) }
    val seasons = episodes.map { it.season }.distinct()
    var season by remember(film.group?.id) { mutableIntStateOf(target.season) }
    if (season !in seasons && seasons.isNotEmpty()) season = seasons.first()
    val titles = rememberEpisodes(film, season)

    val list = rememberLazyListState()
    val scrolled by remember { derivedStateOf { list.firstVisibleItemIndex > 0 || list.firstVisibleItemScrollOffset > 200 } }
    LazyColumn(Modifier.fillMaxSize(), state = list, contentPadding = PaddingValues(bottom = 24.dp)) {
        item {
            Box(Modifier.fillMaxWidth().height(340.dp)) {
                Cover(state, film, name, art?.backdrop ?: "", Modifier.fillMaxWidth().height(280.dp))
                Box(Modifier.fillMaxWidth().height(281.dp)) { Shade() }
                Box(Modifier.statusBarsPadding().padding(16.dp)) { CircleButton(Icons.back, "Quay lại", back = Color(0x99000000), tint = Color.White) { state.back() } }
                Row(Modifier.align(Alignment.BottomStart).padding(horizontal = 20.dp), verticalAlignment = Alignment.Bottom) {
                    Cover(state, film, name, art?.poster ?: "", Modifier.size(104.dp, 152.dp))
                    Spacer(Modifier.width(14.dp))
                    Column {
                        Text(name, fontSize = 23.sp, lineHeight = 29.sp, fontWeight = FontWeight.ExtraBold, maxLines = 3, overflow = TextOverflow.Ellipsis)
                        Muted(listOf(
                            film.year,
                            if (episodes.isEmpty()) duration(film.duration) else "${episodes.size} ${if (film.group?.type == "series") "tập" else "video"}",
                            film.renditions.firstOrNull() ?: "",
                        ).filter { it.isNotEmpty() }.joinToString(" · "))
                        if (art != null && art.genres.isNotEmpty()) Muted(art.genres.take(3).joinToString(" · "))
                    }
                }
            }
        }
        item {
            Column(Modifier.padding(horizontal = 20.dp, vertical = 14.dp)) {
                val seen = watch.get(target.id)
                Button({ state.open(Screen.Play(target.id)) }, Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(16.dp)) {
                    Icon(Icons.play, null, Modifier.size(20.dp)); Spacer(Modifier.width(8.dp))
                    val which = if (film.group?.type == "series") " tập ${target.episode}" else ""
                    Text(if (seen?.started == true) "Xem tiếp$which · còn ${duration((seen.length - seen.position) / 1000.0)}" else "Xem$which", fontWeight = FontWeight.Bold)
                }
                Row(Modifier.fillMaxWidth().padding(top = 10.dp), horizontalArrangement = Arrangement.SpaceAround) {
                    Action(Icons.sub, "Phụ đề") { state.open(Screen.Subs(target.id)) }
                    if (film.category != "sensitive") {
                        Action(Icons.tv, "Lên Server") { state.serverFocus = film.group?.id ?: film.id; state.open(Screen.Server) }
                        Action(Icons.tag, "TMDB") { tmdb = true }
                    }
                    Action(Icons.link, "Chép link") { copyText(context, target.master); state.message = "Đã chép link" }
                    Action(Icons.trash, "Xóa", Bad) { confirm = true }
                }
                if (art != null && art.overview.isNotEmpty()) {
                    var open by remember { mutableStateOf(false) }
                    Text(art.overview, Modifier.padding(top = 10.dp).clickable { open = !open }, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 13.sp, lineHeight = 21.sp, maxLines = if (open) 30 else 3, overflow = TextOverflow.Ellipsis)
                }
                if (episodes.isNotEmpty()) {
                    H2("Danh sách tập", Modifier.padding(top = 18.dp, bottom = 6.dp))
                    if (seasons.size > 1) Chips(seasons.associate { "$it" to "Mùa $it" }, "$season") { season = it.toInt() }
                }
            }
        }
        items(episodes.filter { it.season == season }, key = { it.id }) { ep ->
            val seen = watch.get(ep.id)
            Row(Modifier.fillMaxWidth().clickable { state.open(Screen.Play(ep.id)) }.padding(horizontal = 20.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(112.dp, 66.dp)) {
                    Thumb(state, ep, ep.title, Modifier.fillMaxSize())
                    if (seen != null && seen.position > 0) WatchBar(if (seen.finished) 1f else seen.part, Modifier.align(Alignment.BottomCenter).padding(6.dp))
                }
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    val title = titles[ep.episode]?.takeIf { it.isNotEmpty() } ?: ep.title
                    Text(if (film.group?.type == "series") "${ep.episode}. $title" else ep.title, fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 2)
                    Muted(duration(ep.duration) + when { seen?.finished == true -> " · đã xem"; seen?.started == true -> " · đang xem"; else -> "" })
                }
            }
        }
        item {
            Panel(Modifier.padding(20.dp).fillMaxWidth()) {
                Info("Loại", CATEGORIES[target.category] ?: target.category)
                Info("Dung lượng", size(if (episodes.isEmpty()) film.bytes else episodes.sumOf { it.bytes }))
                state.sites.firstOrNull { it.site == target.site }?.let { Info("Nằm ở kho", it.project) }
                Info("Mã", target.id)
            }
        }
    }
    if (scrolled) StatusScrim()
    if (tmdb) TmdbDialog(state, listOf(film), { tmdb = false }) {}
    if (confirm) {
        val what = if (episodes.isEmpty()) "Xóa phim \"${film.title}\"?" else "Xóa \"${target.title}\" (một video trong bộ)?"
        Confirm("$what Không hoàn tác được.", { confirm = false }) {
            val gone = if (episodes.isEmpty()) film.id else target.id
            state.act("Đã gửi lệnh xóa") { state.api.delete("/api/movies/$gone") }
            state.back()
        }
    }
}
