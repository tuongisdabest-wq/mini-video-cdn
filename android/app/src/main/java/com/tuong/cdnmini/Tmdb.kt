package com.tuong.cdnmini

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.mutableStateMapOf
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

data class Hit(val id: Long, val type: String, val title: String, val year: String) {
    val label get() = "$title (${year.ifEmpty { "?" }}) · ${if (type == "tv") "Bộ" else "Lẻ"} · $id"
}

suspend fun tmdbSearch(text: String): List<Hit> =
    tmdbGet("/search/multi?language=vi-VN&query=" + URLEncoder.encode(text, "UTF-8")).optJSONArray("results").objects()
        .filter { it.text("media_type") in listOf("movie", "tv") }.take(8).map {
            Hit(it.optLong("id"), it.text("media_type"), it.text("title").ifEmpty { it.text("name") }, it.text("release_date").ifEmpty { it.text("first_air_date") }.take(4))
        }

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

/** Ô tìm TMDB dùng chung. */
@Composable
fun TmdbSearch(start: String, onPick: (Hit) -> Unit) {
    var text by remember { mutableStateOf(start) }
    var hits by remember { mutableStateOf<List<Hit>>(emptyList()) }
    var note by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    Row(verticalAlignment = Alignment.CenterVertically) {
        Field(text, { text = it }, "Tìm trên TMDB", Modifier.weight(1f))
        TextButton({
            note = "Đang tìm…"
            scope.launch {
                runCatching { tmdbSearch(text.trim()) }
                    .onSuccess { hits = it; note = if (it.isEmpty()) "Không thấy kết quả" else "" }
                    .onFailure { note = it.message ?: "Không tìm được" }
            }
        }) { Text("Tìm") }
    }
    if (note.isNotEmpty()) Muted(note)
    hits.forEach { h -> TextButton({ onPick(h); hits = emptyList(); note = "Đã chọn: ${h.label}" }) { Text(h.label, fontSize = 13.sp) } }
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
    AlertDialog(
        onDismissRequest = close,
        title = { Text("Gắn TMDB (${picked.size} video)") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Field(id, { id = it.filter(Char::isDigit) }, "TMDB id")
                Chips(linkedMapOf("movie" to "Phim lẻ", "tv" to "Phim bộ"), type) { type = it }
                if (type == "tv") Field(season, { season = it.filter(Char::isDigit) }, "Season (không bắt buộc)")
                if (groups.isNotEmpty()) Row(verticalAlignment = Alignment.CenterVertically) { Checkbox(all, { all = it }); Text("Cả bộ/album") }
                TmdbSearch(first.group?.name ?: first.title) { id = it.id.toString(); type = it.type }
                TextButton({ send(null) }) { Text("Gỡ TMDB") }
            }
        },
        confirmButton = { TextButton({ send(id.toLong()) }, enabled = (id.toLongOrNull() ?: 0) > 0) { Text("Lưu") } },
        dismissButton = { TextButton(close) { Text("Đóng") } },
    )
}

/** Thông tin TMDB để trang trí trang phim. Phim 0001 không bao giờ gọi TMDB. */
data class Art(val poster: String, val backdrop: String, val overview: String, val genres: List<String>)

private const val IMAGES = "https://tmdb-proxy.tuongisdabest.workers.dev/tmdbimg/"
private val artCache = mutableStateMapOf<String, Art>()
private val episodeCache = mutableStateMapOf<String, Map<Int, String>>()

@Composable
fun rememberArt(film: Film?): Art? {
    if (film == null || film.tmdbId <= 0 || film.category == "sensitive") return null
    val type = film.tmdbType.ifEmpty { "movie" }
    val key = "$type/${film.tmdbId}"
    LaunchedEffect(key) {
        if (key !in artCache) runCatching { tmdbGet("/$key?language=vi-VN") }.onFailure { android.util.Log.w("ARTDBG", "loi $key $it") }.onSuccess { d ->
            android.util.Log.w("ARTDBG", "ok $key poster=" + d.text("poster_path") + " backdrop=" + d.text("backdrop_path"))
            fun image(size: String, path: String) = if (path.isEmpty()) "" else IMAGES + size + path
            artCache[key] = Art(
                image("w342", d.text("poster_path")), image("w780", d.text("backdrop_path")),
                d.text("overview"), d.optJSONArray("genres").objects().map { it.text("name") },
            )
        }
    }
    return artCache[key]
}

/** Tên từng tập của một season, theo TMDB. */
@Composable
fun rememberEpisodes(film: Film?, season: Int): Map<Int, String> {
    if (film == null || film.tmdbId <= 0 || film.tmdbType != "tv" || film.category == "sensitive") return emptyMap()
    val key = "${film.tmdbId}/$season"
    LaunchedEffect(key) {
        if (key !in episodeCache) runCatching { tmdbGet("/tv/${film.tmdbId}/season/$season?language=vi-VN") }.onSuccess { d ->
            episodeCache[key] = d.optJSONArray("episodes").objects().associate { it.optInt("episode_number") to it.text("name") }
        }
    }
    return episodeCache[key] ?: emptyMap()
}
