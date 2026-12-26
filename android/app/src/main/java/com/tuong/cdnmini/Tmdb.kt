package com.tuong.cdnmini

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

private const val TMDB_API = "https://tmdb-proxy.tuongisdabest.workers.dev/tmdb"
const val TMDB_IMAGES = "https://tmdb-proxy.tuongisdabest.workers.dev/tmdbimg/w185"

/** Gọi ngoài dashboard (TMDB proxy): không gửi cookie. */
private suspend fun tmdbGet(path: String): JSONObject = withContext(Dispatchers.IO) {
    val c = URL(TMDB_API + path).openConnection() as HttpURLConnection
    try {
        c.connectTimeout = 15_000
        c.readTimeout = 20_000
        check(c.responseCode == 200) { "TMDB HTTP ${c.responseCode}" }
        JSONObject(c.inputStream.bufferedReader().use { it.readText() })
    } finally {
        c.disconnect()
    }
}

data class Hit(val id: Long, val type: String, val title: String, val year: String, val poster: String = "", val original: String = "") {
    val label get() = "$title (${year.ifEmpty { "?" }}) · ${if (type == "tv") "Bộ" else "Lẻ"} · $id"
}

suspend fun tmdbSearch(text: String, year: String = ""): List<Hit> =
    tmdbGet("/search/multi?language=vi-VN&query=" + URLEncoder.encode(text, "UTF-8")).optJSONArray("results").objects()
        .filter { it.text("media_type") in listOf("movie", "tv") }.map {
            Hit(
                it.optLong("id"), it.text("media_type"), it.text("title").ifEmpty { it.text("name") },
                it.text("release_date").ifEmpty { it.text("first_air_date") }.take(4), it.text("poster_path"),
                it.text("original_title").ifEmpty { it.text("original_name") },
            )
        }.sortedBy { if (year.isNotEmpty() && it.year == year) 0 else 1 }.take(8)

/** Thông tin để lưu vào danh sách Server app. */
suspend fun tmdbDetail(type: String, id: Long): JSONObject {
    val d = tmdbGet("/$type/$id?language=vi-VN&append_to_response=translations")
    val viData = d.optJSONObject("translations")?.optJSONArray("translations").objects().firstOrNull { it.text("iso_639_1") == "vi" }?.optJSONObject("data")
    val original = if (d.text("original_language") == "vi") d.text("original_title").ifEmpty { d.text("original_name") } else ""
    return obj(
        "tmdb" to obj("id" to id, "type" to type),
        "vi" to (viData?.let { it.text("title").ifEmpty { it.text("name") } }.orEmpty().ifEmpty { original }),
        "year" to d.text("release_date").ifEmpty { d.text("first_air_date") }.take(4),
        "genres" to arr(d.optJSONArray("genres").objects().map { it.text("name") }),
        "poster" to d.text("poster_path"),
    )
}

/** Ô tìm TMDB dùng chung: tự lọc tên rác và tìm ngay. [auto] = tự chọn kết quả đầu nếu đúng năm. */
@Composable
fun TmdbSearch(raw: String, auto: Boolean, onPick: (Hit) -> Unit) {
    val clean = remember(raw) { cleanName(raw) }
    var text by remember { mutableStateOf(clean.name) }
    var year by remember { mutableStateOf(clean.year) }
    var hits by remember { mutableStateOf<List<Hit>>(emptyList()) }
    var chosen by remember { mutableStateOf<Hit?>(null) }
    var note by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    fun choose(h: Hit) { chosen = h; onPick(h) }
    suspend fun search(pickFirst: Boolean) {
        note = "Đang tìm…"
        runCatching { tmdbSearch(text.trim(), year) }.onSuccess { list ->
            hits = list
            note = if (list.isEmpty()) "Không thấy kết quả, thử sửa tên" else ""
            if (pickFirst && year.isNotEmpty()) list.firstOrNull()?.takeIf { it.year == year }?.let(::choose)
        }.onFailure { note = it.message ?: "Không tìm được" }
    }
    LaunchedEffect(Unit) { if (text.isNotBlank()) search(auto) }
    Image(painterResource(R.drawable.tmdb_logo), "TMDB", Modifier.width(150.dp).height(20.dp), alignment = Alignment.CenterStart)
    Panel(Modifier.fillMaxWidth().padding(top = 12.dp)) {
        if (clean.name != raw) {
            Muted("Tên gốc")
            Text(raw, color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 12.sp, textDecoration = TextDecoration.LineThrough)
        }
        Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Field(text, { text = it }, "Tìm trên TMDB", Modifier.weight(1f))
            TextButton({ scope.launch { search(false) } }) { Text("Tìm") }
        }
        if (year.isNotEmpty()) Row(Modifier.padding(top = 8.dp)) { Pill("Năm $year  ✕", false) { year = ""; scope.launch { search(false) } } }
    }
    if (note.isNotEmpty()) Muted(note, Modifier.padding(top = 8.dp))
    hits.forEach { h ->
        val on = chosen == h
        Row(
            Modifier.fillMaxWidth().padding(top = 9.dp).clip(RoundedCornerShape(18.dp)).background(MaterialTheme.colorScheme.surfaceContainer)
                .border(1.5.dp, if (on) MaterialTheme.colorScheme.primary else Color.Transparent, RoundedCornerShape(18.dp))
                .clickable { choose(h) }.padding(10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Picture(if (h.poster.isEmpty()) "" else TMDB_IMAGES + h.poster, "", "-", h.title, Modifier.size(52.dp, 76.dp))
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(h.title, fontSize = 14.sp, fontWeight = FontWeight.Bold)
                Muted(listOf(h.original.takeIf { it != h.title }.orEmpty(), if (h.type == "tv") "Phim bộ" else "Phim lẻ", h.year).filter { it.isNotEmpty() }.joinToString(", "))
            }
            if (on) Text("✓", color = MaterialTheme.colorScheme.primary, fontSize = 22.sp, fontWeight = FontWeight.ExtraBold)
        }
    }
}

@Composable
fun TmdbDialog(state: AppState, films: List<Film>, close: () -> Unit, done: () -> Unit) {
    val picked = films.filter { it.category != "sensitive" }
    if (picked.isEmpty()) {
        LaunchedEffect(Unit) { state.message = "Phim 0001 không gắn TMDB"; close() }
        return
    }
    val first = picked[0]
    var id by remember { mutableStateOf(if (first.tmdbId > 0) first.tmdbId.toString() else "") }
    var type by remember { mutableStateOf(first.tmdbType.ifEmpty { if (first.group?.type == "series") "tv" else "movie" }) }
    var season by remember { mutableStateOf(if (first.tmdbSeason >= 0) first.tmdbSeason.toString() else "") }
    val groups = picked.mapNotNull { it.group?.id }.toSet()
    var all by remember { mutableStateOf(groups.isNotEmpty()) }
    fun send(tmdb: Long?) {
        val ids = if (all) state.films.filter { f -> f.category != "sensitive" && (picked.any { it.id == f.id } || f.group?.id in groups) }.map { it.id } else picked.map { it.id }
        val body = obj("ids" to arr(ids), "tmdb_id" to tmdb, "type" to type)
        season.toIntOrNull()?.let { body.put("season", it) }
        close(); done()
        state.act("Đã gửi. Vài phút nữa sẽ cập nhật.") { state.api.post("/api/tmdb", body) }
    }
    Dialog(close, DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize()) {
            Column(Modifier.fillMaxSize().safeDrawingPadding().padding(horizontal = 20.dp, vertical = 12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    CircleButton(Icons.back, "Đóng", onClick = close)
                    Spacer(Modifier.width(12.dp))
                    Text(if (picked.size > 1) "Gắn TMDB (${picked.size} video)" else "Gắn TMDB", fontSize = 21.sp, fontWeight = FontWeight.ExtraBold)
                }
                Column(Modifier.weight(1f).padding(top = 14.dp).verticalScroll(rememberScrollState())) {
                    TmdbSearch(first.group?.name ?: first.title, id.isEmpty()) { id = it.id.toString(); type = it.type }
                    Spacer(Modifier.height(14.dp))
                    Field(id, { id = it.filter(Char::isDigit) }, "TMDB id (nhập tay nếu cần)")
                    Chips(linkedMapOf("movie" to "Phim lẻ", "tv" to "Phim bộ"), type) { type = it }
                    if (type == "tv") Field(season, { season = it.filter(Char::isDigit) }, "Season (không bắt buộc)")
                    if (groups.isNotEmpty()) Row(verticalAlignment = Alignment.CenterVertically) { Checkbox(all, { all = it }); Text("Cả bộ/album") }
                }
                Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    FilledTonalButton({ send(null) }, Modifier.height(50.dp), shape = RoundedCornerShape(16.dp)) { Text("Gỡ TMDB") }
                    Button({ send(id.toLong()) }, Modifier.weight(1f).height(50.dp), enabled = (id.toLongOrNull() ?: 0) > 0, shape = RoundedCornerShape(16.dp)) { Text("Lưu", fontWeight = FontWeight.Bold) }
                }
            }
        }
    }
}

/** Thông tin TMDB để trang trí trang phim. Phim 0001 không bao giờ gọi TMDB. */
data class Art(val poster: String, val backdrop: String, val overview: String, val genres: List<String>)

private const val IMAGES = "https://tmdb-proxy.tuongisdabest.workers.dev/tmdbimg/"
private val artCache = java.util.concurrent.ConcurrentHashMap<String, MutableState<Art?>>()
private val episodeCache = java.util.concurrent.ConcurrentHashMap<String, MutableState<Map<Int, String>?>>()

@Composable
fun rememberArt(film: Film?): Art? {
    if (film == null || film.tmdbId <= 0 || film.category == "sensitive") return null
    val type = film.tmdbType.ifEmpty { "movie" }
    val key = "$type/${film.tmdbId}"
    val slot = remember(key) { artCache.getOrPut(key) { mutableStateOf(null) } }
    LaunchedEffect(key) {
        if (slot.value == null) runCatching { tmdbGet("/$key?language=vi-VN") }.onSuccess { d ->
            fun image(size: String, path: String) = if (path.isEmpty()) "" else IMAGES + size + path
            slot.value = Art(
                image("w342", d.text("poster_path")), image("w780", d.text("backdrop_path")),
                d.text("overview"), d.optJSONArray("genres").objects().map { it.text("name") },
            )
        }
    }
    return slot.value
}

/** Tên từng tập của một season, theo TMDB. */
@Composable
fun rememberEpisodes(film: Film?, season: Int): Map<Int, String> {
    if (film == null || film.tmdbId <= 0 || film.tmdbType != "tv" || film.category == "sensitive") return emptyMap()
    val key = "${film.tmdbId}/$season"
    val slot = remember(key) { episodeCache.getOrPut(key) { mutableStateOf(null) } }
    LaunchedEffect(key) {
        if (slot.value == null) runCatching { tmdbGet("/tv/${film.tmdbId}/season/$season?language=vi-VN") }.onSuccess { d ->
            slot.value = d.optJSONArray("episodes").objects().associate { it.optInt("episode_number") to it.text("name") }
        }
    }
    return slot.value ?: emptyMap()
}
