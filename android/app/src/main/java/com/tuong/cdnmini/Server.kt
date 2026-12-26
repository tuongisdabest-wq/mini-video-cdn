package com.tuong.cdnmini

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.json.JSONObject

private data class Title(val key: String, val name: String, val items: List<Film>) {
    val series get() = items[0].group?.type == "series"
    val picture get() = items.firstOrNull { it.cover } ?: items[0]
}

@Composable
fun ServerTab(state: AppState) {
    var server by remember { mutableStateOf<Map<String, JSONObject>?>(null) }
    var error by remember { mutableStateOf("") }
    var query by remember { mutableStateOf("") }
    var editing by remember { mutableStateOf<Title?>(null) }
    fun apply(o: JSONObject) { server = o.optJSONObject("items").entries().toMap(); error = "" }
    LaunchedEffect(Unit) { runCatching { state.api.get("/api/server") }.onSuccess(::apply).onFailure { error = it.message ?: "Không tải được" } }
    fun send(body: JSONObject) = state.act("Đã lưu") { apply(state.api.post("/api/server", body)) }

    val titles = state.films.filter { it.category != "sensitive" }.groupBy { it.group?.id ?: it.id }
        .map { (k, l) -> l.sortedWith(episodeOrder).let { Title(k, it[0].group?.name ?: displayName(it[0].title), it) } }
    val byKey = titles.associateBy { it.key }
    val shown = server?.entries?.sortedByDescending { it.value.optLong("at") }.orEmpty()
    val off = titles.filter { server?.containsKey(it.key) != true && it.name.contains(query.trim(), true) }
        .sortedByDescending { t -> t.items.maxOf { it.addedAt } }

    LaunchedEffect(server != null) {
        if (server != null && state.serverFocus.isNotEmpty()) { editing = byKey[state.serverFocus]; state.serverFocus = "" }
    }

    Page("Server app", state::back) {
        if (error.isNotEmpty()) Text(error, color = Bad)
        if (server == null || !state.loaded) {
            if (error.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth())
            return@Page
        }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp), contentPadding = PaddingValues(bottom = 12.dp)) {
            item { Muted("${shown.size} phim đang hiện trong app. Phim trên cùng lên banner.") }
            items(shown, key = { "on:" + it.key }) { (key, e) ->
                val t = byKey[key]
                val name = e.text("name").ifEmpty { e.text("vi") }.ifEmpty { t?.name ?: key }
                Block {
                    Row {
                        val poster = e.text("poster")
                        if (poster.isNotEmpty()) Picture(TMDB_IMAGES + poster, "", state.api.base, name, Modifier.size(56.dp, 84.dp))
                        else Thumb(state, t?.picture, name, Modifier.size(56.dp, 84.dp))
                        Spacer(Modifier.width(10.dp))
                        Column(Modifier.weight(1f)) {
                            Text(name, fontWeight = FontWeight.Bold)
                            if (t == null) Text("Không còn trong thư viện, app không hiện", color = Warn, style = MaterialTheme.typography.bodySmall)
                            else Muted(listOf(e.text("year"), e.optJSONArray("genres").strings().joinToString(", "), if (t.series) "${t.items.size} tập" else "").filter { it.isNotEmpty() }.joinToString(" · "))
                            Row {
                                if (t != null) TextButton({ editing = t }) { Text("Sửa") }
                                if (t != null && key != shown.first().key) TextButton({ send(obj("key" to key, "top" to true)) }) { Text("Lên đầu") }
                                TextButton({ send(obj("key" to key, "remove" to true)) }) { Text("Bỏ", color = Bad) }
                            }
                        }
                    }
                }
            }
            item { Text("Thêm từ thư viện", fontWeight = FontWeight.Bold); Field(query, { query = it }, "Tìm phim trong thư viện") }
            items(off.take(40), key = { "off:" + it.key }) { t ->
                Block {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Thumb(state, t.picture, t.name, Modifier.size(72.dp, 44.dp))
                        Spacer(Modifier.width(10.dp))
                        Text(t.name, Modifier.weight(1f))
                        TextButton({ editing = t }) { Text("Đưa lên") }
                    }
                }
            }
            if (off.size > 40) item { Muted("Còn ${off.size - 40} phim, gõ tên để tìm.") }
        }
    }
    editing?.let { t -> ServerDialog(state, t, server?.get(t.key), { editing = null }, ::apply) }
}

@Composable
private fun ServerDialog(state: AppState, t: Title, old: JSONObject?, close: () -> Unit, apply: (JSONObject) -> Unit) {
    var name by remember { mutableStateOf(old?.text("name") ?: "") }
    var hit by remember { mutableStateOf<Hit?>(null) }
    var keep by remember { mutableStateOf(true) }   // giữ thông tin TMDB đã có
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    AlertDialog(
        onDismissRequest = close,
        title = { Text(t.name) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Field(name, { name = it.take(150) }, "Tên hiện trong app (để trống: theo TMDB)")
                if (keep && old?.optJSONObject("tmdb") != null) {
                    Muted("TMDB: ${old.text("vi").ifEmpty { "id ${old.optJSONObject("tmdb")?.optLong("id")}" }}")
                    TextButton({ keep = false }) { Text("Gỡ TMDB") }
                }
                TmdbSearch(t.name, old?.optJSONObject("tmdb") == null && t.items.none { it.tmdbId > 0 }) { hit = it }
            }
        },
        confirmButton = {
            TextButton({
                busy = true
                scope.launch {
                    runCatching {
                        val picked = hit
                        val tmdb = picked?.let { tmdbDetail(it.type, it.id) }
                            ?: t.items.firstOrNull { it.tmdbId > 0 }?.takeIf { old == null }?.let { tmdbDetail(it.tmdbType, it.tmdbId) }
                            ?: if (keep) old else null
                        val body = tmdb?.let { JSONObject(it.toString()) } ?: JSONObject()
                        body.put("key", t.key).put("name", name.trim())
                        apply(state.api.post("/api/server", body))
                    }.onSuccess { state.message = "Đã lưu"; close() }.onFailure { state.message = it.message ?: "Không lưu được" }
                    busy = false
                }
            }, enabled = !busy) { Text(if (old == null) "Đưa lên Server" else "Lưu") }
        },
        dismissButton = { TextButton(close) { Text("Đóng") } },
    )
}
