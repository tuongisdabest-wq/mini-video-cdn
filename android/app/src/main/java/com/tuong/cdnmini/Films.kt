package com.tuong.cdnmini

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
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
import com.tuong.cdnmini.pico.NetCache
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

/** Một đầu phim trên kệ: phim lẻ, hoặc cả bộ/album. */
class Entry(val items: List<Film>) {
    val newest = items.maxBy { it.addedAt }
    val cover = items.firstOrNull { it.cover } ?: items.minWith(episodeOrder)
    val group get() = items[0].group
    val name = items[0].group?.name ?: displayName(items[0].title)
    val key get() = group?.id ?: items[0].id
    val note get() = when {
        group == null -> items[0].year.ifEmpty { duration(items[0].duration) }
        group?.type == "series" -> "${items.size} tập"
        else -> "${items.size} video"
    }
}

fun entries(films: List<Film>) = films.groupBy { it.group?.id ?: it.id }.values.map(::Entry).sortedByDescending { it.newest.addedAt }

private fun addedToday(f: Film) = runCatching { Instant.parse(f.addedAt).atZone(ZoneId.systemDefault()).toLocalDate() == LocalDate.now() }.getOrDefault(false)

/** Ảnh chụp từ video làm nền, có ảnh TMDB thì phủ lên (tải lỗi vẫn còn ảnh dưới). */
@Composable
fun Cover(state: AppState, film: Film, name: String, image: String, modifier: Modifier) {
    Box(modifier) {
        Thumb(state, film, name, Modifier.fillMaxSize())
        if (image.isNotEmpty()) AsyncImage(image, null, Modifier.fillMaxSize().clip(RoundedCornerShape(10.dp)), contentScale = ContentScale.Crop)
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun PosterCard(state: AppState, entry: Entry, width: Dp = 108.dp, checked: Boolean? = null, onHold: (() -> Unit)? = null, onTick: () -> Unit = {}) {
    val art = rememberArt(entry.cover)
    Column((if (width == Dp.Unspecified) Modifier.fillMaxWidth() else Modifier.width(width)).combinedClickable(
        onClick = { if (checked == null) state.open(Screen.Detail(entry.cover.id)) else onTick() }, onLongClick = onHold,
    )) {
        Box {
            Cover(state, entry.cover, entry.name, art?.poster ?: "", Modifier.fillMaxWidth().aspectRatio(.69f))
            if (checked != null) Checkbox(checked, { onTick() }, Modifier.align(Alignment.TopEnd).padding(4.dp).clip(RoundedCornerShape(8.dp)).background(Color(0xAA000000)))
        }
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

/** Thẻ phim mới nhất ở Trang chủ. */
@Composable
fun Hero(state: AppState, entry: Entry) {
    val film = entry.cover
    val art = rememberArt(film)
    val context = LocalContext.current
    Box(Modifier.fillMaxWidth().height(250.dp).clip(RoundedCornerShape(22.dp)).clickable { state.open(Screen.Detail(film.id)) }) {
        Cover(state, film, entry.name, art?.backdrop ?: "", Modifier.fillMaxSize())
        Box(Modifier.fillMaxSize().background(Brush.verticalGradient(.3f to Color.Transparent, 1f to Color(0xE60E1116))))
        Column(Modifier.align(Alignment.BottomStart).padding(18.dp)) {
            Text(entry.name, color = Color.White, fontSize = 27.sp, lineHeight = 33.sp, fontWeight = FontWeight.ExtraBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(
                listOf(if (addedToday(entry.newest)) "Mới thêm hôm nay" else "Mới thêm", film.year, if (entry.group == null) duration(film.duration) else entry.note)
                    .filter { it.isNotEmpty() }.joinToString(", "),
                color = Color(0xFFD5DEE6), fontSize = 12.5.sp,
            )
            Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Button({ state.open(Screen.Play(if (entry.group == null) film.id else Watch(context).next(entry.items.sortedWith(episodeOrder)).id)) }, shape = RoundedCornerShape(14.dp)) {
                    Icon(Icons.play, null, Modifier.size(18.dp)); Spacer(Modifier.width(6.dp)); Text("Xem ngay", fontWeight = FontWeight.Bold)
                }
                FilledTonalButton({ state.open(Screen.Detail(film.id)) }, shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.filledTonalButtonColors(containerColor = Color(0x33FFFFFF), contentColor = Color.White)) { Text("Chi tiết") }
            }
        }
    }
}

@Composable
fun Shelf(state: AppState, title: String, list: List<Entry>) {
    if (list.isEmpty()) return
    H2(title, Modifier.padding(start = 20.dp, top = 18.dp, bottom = 10.dp))
    LazyRow(contentPadding = PaddingValues(horizontal = 20.dp), horizontalArrangement = Arrangement.spacedBy(11.dp)) {
        items(list.take(20), key = { it.key }) { PosterCard(state, it) }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun FilmsTab(state: AppState) {
    val context = LocalContext.current
    val watch = remember { Watch(context) }
    val filter = state.filmFilter
    // chỉ lọc và gom lại khi thư viện hoặc bộ lọc đổi; 0001 không bao giờ có ở đây
    val films = remember(state.films, filter) {
        state.films.filter {
            it.category != "sensitive" && when (filter) {
                "series" -> it.group?.type == "series"
                "" -> true
                else -> it.category == filter
            }
        }
    }
    val all = remember(films) { entries(films) }
    val continuing = films.mapNotNull { f -> watch.get(f.id)?.takeIf { it.started }?.let { f to it } }.sortedByDescending { it.second.at }.take(10)

    var ticking by remember { mutableStateOf(false) }
    val ticked = remember { mutableStateListOf<String>() }
    var confirm by remember { mutableStateOf(false) }
    // chỉ xóa đúng những gì đang thấy: đổi bộ lọc thì bỏ tick
    LaunchedEffect(filter) { ticked.clear() }
    val chosen = all.filter { it.key in ticked }
    fun tick(key: String) { if (key in ticked) ticked.remove(key) else ticked.add(key) }

    Page("Phim", actions = {
        Pill(if (ticking) "Xong" else "Chọn", ticking) { ticking = !ticking; ticked.clear() }
        Spacer(Modifier.width(8.dp))
        CircleButton(Icons.search, "Tìm phim") { state.open(Screen.Manage()) }
        Spacer(Modifier.width(8.dp))
        CircleButton(Icons.list, "Quản lý phim") { state.open(Screen.Manage()) }
    }) {
        val tabs = linkedMapOf("" to "Tất cả", "long" to "Phim dài", "series" to "Phim bộ", "normal" to "Thường")
        Chips(tabs, filter) { state.filmFilter = it }
        LazyColumn(Modifier.weight(1f).fillMaxWidth(), contentPadding = PaddingValues(top = 8.dp, bottom = 16.dp)) {
            if (all.isEmpty()) item { Muted(if (state.loaded) "Chưa có phim nào ở mục này." else "Đang tải thư viện…", Modifier.padding(vertical = 20.dp)) }
        if (continuing.isNotEmpty()) item {
            H2("Xem tiếp", Modifier.padding(top = 6.dp, bottom = 10.dp))
            LazyRow(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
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
            items(all.chunked(3), key = { it.first().key }, contentType = { "row" }) { row ->
                Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    row.forEach { e ->
                        Box(Modifier.weight(1f)) {
                            PosterCard(state, e, Dp.Unspecified, if (ticking) e.key in ticked else null, { ticking = true; tick(e.key) }) { tick(e.key) }
                        }
                    }
                    repeat(3 - row.size) { Spacer(Modifier.weight(1f)) }
                }
            }
        }
        if (ticking) TickBar(chosen.size, { all.forEach { if (it.key !in ticked) ticked.add(it.key) } }, { ticked.clear() }) { confirm = true }
    }
    if (confirm) {
        val ids = chosen.flatMap { e -> e.items.map { it.id } }
        val names = chosen.take(5).joinToString("\n") { "• ${it.name}" } + if (chosen.size > 5) "\n… và ${chosen.size - 5} mục khác" else ""
        Confirm("Xóa ${chosen.size} mục (${ids.size} video) khỏi server? Không hoàn tác được.\n$names", { confirm = false }) {
            state.deleteFilms(ids); ticked.clear(); ticking = false
        }
    }
}

@Composable
private fun TickBar(count: Int, all: () -> Unit, none: () -> Unit, delete: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        TextButton(all) { Text("Chọn hết") }
        TextButton(none) { Text("Bỏ chọn") }
        Spacer(Modifier.weight(1f))
        Button(delete, enabled = count > 0, colors = ButtonDefaults.buttonColors(containerColor = Bad, contentColor = Color.White)) { Text("Xóa ($count)") }
    }
}

/** Trạng thái thật của các lệnh đang chạy hoặc vừa xong trên phim này. */
@Composable
private fun FilmStatus(state: AppState, films: List<Film>) {
    val names = films.associateBy { it.id }
    val jobs = state.jobs.filter { it.videoId in names }.distinctBy { it.videoId to it.kind }
        .filter { it.active || it.state == "ask" || (it.state == "bad" && recent(it.ended, 86400)) || (it.state == "ok" && it.kind != "add" && recent(it.ended, 900)) }
    val waiting = state.pending.filter { it.key in names }
    fun label(id: String) = names[id]?.takeIf { films.size > 1 }?.let { "Tập ${it.episode}: " } ?: ""
    waiting.entries.take(3).forEach { (id, p) ->
        Panel(Modifier.fillMaxWidth().padding(top = 10.dp)) {
            Text("${label(id)}Đã gửi lệnh ${action(p.first).lowercase()}, chờ server nhận", fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 8.dp))
        }
    }
    jobs.filter { it.videoId !in waiting }.take(3).forEach { job ->
        Panel(Modifier.fillMaxWidth().padding(top = 10.dp), { state.open(Screen.JobDetail(job.id)) }) {
            Text(label(job.videoId) + statusText(job), color = if (job.state == "bad") Bad else MaterialTheme.colorScheme.primary,
                fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            if (job.state == "run") LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 8.dp))
            else Muted("Chạm để xem chi tiết")
        }
    }
}

@Composable
private fun Action(icon: ImageVector, text: String, color: Color = Color.Unspecified, modifier: Modifier = Modifier, onClick: () -> Unit) {
    val tint = if (color == Color.Unspecified) MaterialTheme.colorScheme.onSurface else color
    Column(modifier.clip(RoundedCornerShape(12.dp)).clickable(onClick = onClick).padding(horizontal = 2.dp, vertical = 8.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        KeoIcon(icon, null, Modifier.size(26.dp), tint, if (tint == MaterialTheme.colorScheme.onSurface) MaterialTheme.colorScheme.primary else tint)
        Text(text, Modifier.padding(top = 4.dp), color = tint, fontSize = 11.sp)
    }
}

/** Trang riêng của một phim hoặc một bộ. */
@Composable
fun DetailScreen(state: AppState, id: String) {
    val film = state.films.firstOrNull { it.id == id }
    if (film == null) {
        val gone = state.jobs.firstOrNull { it.videoId == id && it.kind == "delete" }
        Page("Phim", state::back) { Muted(if (gone?.state == "ok") "Đã xóa phim này khỏi server" else "Phim không còn trong thư viện") }
        return
    }
    val context = LocalContext.current
    val watch = Watch(context)
    val episodes = film.group?.let { g -> state.films.filter { it.group?.id == g.id }.sortedWith(episodeOrder) } ?: emptyList()
    val target = if (episodes.isEmpty()) film else watch.next(episodes)
    // 0001: đang đứng ở trang phim thì tải sẵn vài giây đầu, bấm Phát là có hình
    if (state.secretFilm(target.id) && target.master.isNotEmpty()) LaunchedEffect(target.master) {
        val from = watch.get(target.id)?.takeIf { it.started }?.position ?: 0L
        NetCache.warm(context, target.master, NetCache.upstream(context), from)
    }
    val art = rememberArt(film)
    val name = film.group?.name ?: displayName(film.title)
    var tmdb by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf(false) }
    var ticking by remember { mutableStateOf(false) }
    val ticked = remember { mutableStateListOf<String>() }
    ticked.removeAll { t -> episodes.none { it.id == t } }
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
                // các nút chia đều bề ngang để đủ chỗ trên máy hẹp
                Row(Modifier.fillMaxWidth().padding(top = 10.dp)) {
                    val cell = Modifier.weight(1f)
                    Action(Icons.sub, "Phụ đề", modifier = cell) { state.open(Screen.Subs(target.id)) }
                    if (film.category != "sensitive") {
                        Action(Icons.tv, "Lên Server", modifier = cell) { state.serverFocus = film.group?.id ?: film.id; state.open(Screen.Server) }
                        Action(Icons.tag, "TMDB", modifier = cell) { tmdb = true }
                    }
                    Box(cell) {
                        var menu by remember { mutableStateOf(false) }
                        Action(Icons.list, "Đổi loại", modifier = Modifier.fillMaxWidth()) { menu = true }
                        DropdownMenu(menu, { menu = false }) {
                            // phim bộ, album: đổi cả bộ một lượt
                            val all = if (episodes.isEmpty()) listOf(film) else episodes
                            categories().filterKeys { key -> all.any { it.category != key } }.forEach { (key, label) ->
                                DropdownMenuItem({ Text(if (all.size > 1) "$label (cả ${all.size} video)" else label) }, {
                                    menu = false
                                    val ids = all.filter { it.category != key }.map { it.id }
                                    state.act("Đã gửi lệnh đổi loại. Vài phút nữa sẽ cập nhật.") {
                                        ids.forEach { state.api.post("/api/relabel", obj("id" to it, "category" to key)) }
                                    }
                                })
                            }
                        }
                    }
                    Action(Icons.link, "Chép link", modifier = cell) { copyText(context, target.master); state.message = "Đã chép link" }
                    Action(Icons.trash, "Xóa", Bad, cell) { if (episodes.isEmpty()) confirm = true else { ticking = !ticking; ticked.clear() } }
                }
                FilmStatus(state, if (episodes.isEmpty()) listOf(film) else episodes)
                if (art != null && art.overview.isNotEmpty()) {
                    var open by remember { mutableStateOf(false) }
                    Text(art.overview, Modifier.padding(top = 10.dp).clickable { open = !open }, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        fontSize = 13.sp, lineHeight = 21.sp, maxLines = if (open) 30 else 3, overflow = TextOverflow.Ellipsis)
                }
                if (episodes.isNotEmpty()) {
                    H2("Danh sách tập", Modifier.padding(top = 18.dp, bottom = 6.dp))
                    if (seasons.size > 1) Chips(seasons.associate { "$it" to "Mùa $it" }, "$season") { season = it.toInt() }
                    if (ticking) TickBar(ticked.size,
                        { episodes.filter { it.season == season }.forEach { if (it.id !in ticked) ticked.add(it.id) } },
                        { ticked.clear() }) { confirm = true }
                    else Pill("Chọn để xóa", false) { ticking = true }
                }
            }
        }
        items(episodes.filter { it.season == season }, key = { it.id }) { ep ->
            val seen = watch.get(ep.id)
            fun tick() { if (ep.id in ticked) ticked.remove(ep.id) else ticked.add(ep.id) }
            Row(Modifier.fillMaxWidth().clickable { if (ticking) tick() else state.open(Screen.Play(ep.id)) }.padding(horizontal = 20.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                if (ticking) Checkbox(ep.id in ticked, { tick() })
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
        val ids = if (episodes.isEmpty()) listOf(film.id) else ticked.toList()
        val what = if (episodes.isEmpty()) "Xóa phim \"${film.title}\" khỏi server?" else
            "Xóa ${ids.size} video của \"$name\" khỏi server?\nTập " + episodes.filter { it.id in ids }.joinToString(", ") { "${it.episode}" }
        // ở lại trang để thấy trạng thái xóa
        Confirm("$what\nKhông hoàn tác được.", { confirm = false }) { state.deleteFilms(ids); ticked.clear(); ticking = false }
    }
}
