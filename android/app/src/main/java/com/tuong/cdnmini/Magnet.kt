package com.tuong.cdnmini

import android.content.Context
import android.util.Base64
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

/** Một torrent đã có danh sách file. */
class Torrent(val key: String, val src: String, val name: String, val files: List<TFile>, val error: String, val url: String) {
    val videos = files.filter { it.video }
    val episodes = mutableStateMapOf<Int, Ep>()
    val selected = mutableStateListOf<Int>()
    val sent = mutableStateListOf<Int>()
    var series by mutableStateOf(false)
    var title by mutableStateOf("")
    var seriesName by mutableStateOf("")
    var category by mutableStateOf("normal")

    init {
        videos.forEach { episodes[it.i] = pathEpisode(it.path) }
        series = videos.count { episodes.getValue(it.i).episode > 0 } > 1
        val biggest = videos.maxByOrNull { it.size }
        title = biggest?.let { fileName(it.path) } ?: ""
        seriesName = name.replace(Regex("\\[[^\\]]*]|\\([^)]*\\)"), " ").replace(Regex("[._]+"), " ")
            .replace(Regex("\\b(s\\d{1,2}|season ?\\d+|\\d{3,4}p)\\b.*$", RegexOption.IGNORE_CASE), "").trim()
        if (series) selected.addAll(videos.filter { episodes.getValue(it.i).episode > 0 }.take(30).map { it.i })
        else biggest?.let { selected.add(it.i) }
    }
}

class Scan(val req: String, val urls: List<String>) { val got = HashSet<Int>() }

/** Giữ lại khi rời màn Magnet; mã lần quét được lưu để mở lại app vẫn lấy được kết quả. */
class MagnetState(context: Context) {
    private val prefs = context.getSharedPreferences("magnet", Context.MODE_PRIVATE)
    var input by mutableStateOf("")
    var bitrate by mutableStateOf("")
    var codec by mutableStateOf("h264")
    var reencode by mutableStateOf("ask")
    val scans = mutableStateListOf<Scan>()
    val torrents = mutableStateListOf<Torrent>()

    init {
        runCatching {
            JSONArray(prefs.getString("scans", "[]")).objects().forEach { scans.add(Scan(it.text("req"), it.optJSONArray("urls").strings())) }
        }
    }

    fun save() = prefs.edit().putString("scans", arr(scans.map { obj("req" to it.req, "urls" to arr(it.urls)) }).toString()).apply()
    fun add(scan: Scan) { scans.add(scan); save() }
    fun clear() { scans.clear(); torrents.clear(); save() }

    suspend fun poll(state: AppState) {
        for (scan in scans.toList()) {
            if (scan.got.size >= scan.urls.size) continue
            val r = runCatching { state.api.get("/api/magnet/scan?req=${scan.req}&have=${scan.got.joinToString(",")}") }
            r.onFailure { if (it.message?.contains("hết hạn") == true) { scans.remove(scan); save() } }
            r.getOrNull()?.optJSONObject("items").entries().forEach { (k, it) ->
                val n = k.toIntOrNull() ?: return@forEach
                if (!scan.got.add(n)) return@forEach
                val files = it.optJSONArray("files").objects().map { f -> TFile(f.optInt("i"), f.text("path"), f.optLong("size"), f.optBoolean("video")) }
                val ok = it.optBoolean("ok")
                torrents.add(Torrent("${scan.req}:$n", it.text("src"), it.text("name"), files, if (ok) "" else it.text("error"), scan.urls.getOrElse(n) { "" }))
            }
        }
    }

    val pending get() = scans.sumOf { it.urls.size - it.got.size }
}

/* Đọc file .torrent (bencode) ngay trên máy. */
private class Bencode(val b: ByteArray) {
    var p = 0
    fun read(depth: Int = 0): Any {
        require(depth < 20 && p < b.size)
        return when (b[p].toInt().toChar()) {
            'i' -> { val e = find('e'); val v = String(b, p + 1, e - p - 1).toLong(); p = e + 1; v }
            'l' -> { p++; val l = ArrayList<Any>(); while (b[p].toInt().toChar() != 'e') l.add(read(depth + 1)); p++; l }
            'd' -> { p++; val m = HashMap<String, Any>(); while (b[p].toInt().toChar() != 'e') { val k = String(read(depth + 1) as ByteArray); m[k] = read(depth + 1) }; p++; m }
            else -> { val e = find(':'); val n = String(b, p, e - p).toInt(); require(n >= 0 && e + 1 + n <= b.size); p = e + 1 + n; b.copyOfRange(e + 1, p) }
        }
    }
    private fun find(c: Char): Int { var i = p; while (b[i].toInt().toChar() != c) i++; return i }
}

private fun torrentFiles(bytes: ByteArray): Pair<String, List<TFile>> {
    val info = (Bencode(bytes).read() as Map<*, *>)["info"] as Map<*, *>
    val name = String((info["name.utf-8"] ?: info["name"]) as ByteArray)
    val video = Regex("\\.(mkv|mp4|m4v|mov|avi|webm|ts|m2ts|wmv|flv|mpg|mpeg)$", RegexOption.IGNORE_CASE)
    val list = info["files"] as? List<*> ?: listOf(mapOf("length" to info["length"]))
    val multi = info["files"] != null
    return name to list.mapIndexed { i, f ->
        val m = f as Map<*, *>
        val path = if (multi) (listOf(name) + ((m["path.utf-8"] ?: m["path"]) as List<*>).map { String(it as ByteArray) }).joinToString("/") else name
        TFile(i + 1, path, m["length"] as Long, video.containsMatchIn(path))
    }
}

@Composable
fun MagnetScreen(state: AppState, m: MagnetState) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        scope.launch {
            for (uri in uris) runCatching {
                val file = readFile(context, uri, 2_000_000)
                val (name, files) = torrentFiles(file.bytes)
                val src = state.api.post("/api/torrent", obj("data" to Base64.encodeToString(file.bytes, Base64.NO_WRAP))).getString("src")
                m.torrents.add(Torrent(src, src, name, files, "", ""))
            }.onFailure { state.message = "Không đọc được file .torrent: ${it.message}" }
        }
    }
    LaunchedEffect(Unit) { while (true) { m.poll(state); delay(4000) } }
    LaunchedEffect(state.pickTorrent) {
        if (state.pickTorrent) { state.pickTorrent = false; pick.launch(arrayOf("application/x-bittorrent", "application/octet-stream")) }
    }

    fun scan(urls: List<String>) = state.act("Đã gửi, thường mất 1 đến 6 phút") {
        val d = state.api.post("/api/magnet/scan", obj("urls" to arr(urls)))
        m.add(Scan(d.getString("req"), d.optJSONArray("urls").strings()))
        m.input = ""
    }

    Page("Magnet", state::back) {
        LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp), contentPadding = PaddingValues(bottom = 16.dp)) {
            item {
                Block {
                    Field(m.input, { m.input = it }, "Dán một hoặc nhiều magnet (tối đa 40)", lines = 2)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        val urls = parseLinks(m.input).list.filter { it.startsWith("magnet:", true) }
                        Button({ scan(urls) }, enabled = urls.isNotEmpty() && !state.busy) { Text("Lấy danh sách file") }
                        OutlinedButton({ pick.launch(arrayOf("application/x-bittorrent", "application/octet-stream")) }) { Text("File .torrent") }
                    }
                    if (m.scans.isNotEmpty() || m.torrents.isNotEmpty()) TextButton({ m.clear() }) { Text("Xóa danh sách") }
                }
            }
            if (m.pending > 0) item {
                MagnetAnimation()
                Muted("Đang lấy metadata, còn ${m.pending} magnet…")
            }
            items(m.torrents, key = { it.key }) { t -> TorrentCard(state, m, t) { scan(listOf(t.url)) } }
            if (m.torrents.any { it.selected.isNotEmpty() }) item { SendBlock(state, m) }
        }
    }
}

@Composable
private fun NumberBox(value: Int, onChange: (Int) -> Unit) {
    BasicTextField(
        if (value == 0) "" else value.toString(), { onChange(it.filter(Char::isDigit).take(4).toIntOrNull() ?: 0) },
        Modifier.width(34.dp), singleLine = true,
        textStyle = TextStyle(MaterialTheme.colorScheme.primary, 15.sp, FontWeight.Bold), cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
        decorationBox = { inner -> Column { inner(); HorizontalDivider() } },
    )
}

@Composable
private fun TorrentCard(state: AppState, m: MagnetState, t: Torrent, retry: () -> Unit) {
    var open by remember { mutableStateOf(t.videos.size <= 12) }
    Block(t.name.ifEmpty { "Magnet lỗi" }) {
        if (t.error.isNotEmpty()) {
            Text(t.error, color = Bad)
            Row {
                if (t.url.isNotEmpty()) TextButton({ m.torrents.remove(t); retry() }) { Text("Thử lại") }
                TextButton({ m.torrents.remove(t) }) { Text("Bỏ") }
            }
            return@Block
        }
        Muted("${t.videos.size} video, ${size(t.files.sumOf { it.size })} · đã chọn ${t.selected.size}")
        Chips(linkedMapOf("single" to "Phim lẻ", "series" to "Phim bộ"), if (t.series) "series" else "single") { t.series = it == "series" }
        if (t.series) Field(t.seriesName, { t.seriesName = it }, "Tên bộ phim")
        else if (t.selected.size == 1) Field(t.title, { t.title = it }, "Tên phim")
        Chips(CATEGORIES, t.category) { t.category = it }
        Row {
            TextButton({ open = !open }) { Text(if (open) "Ẩn file" else "Hiện file") }
            TextButton({ t.selected.clear(); t.selected.addAll(t.videos.filter { it.i !in t.sent }.take(30).map { it.i }) }) { Text("Chọn 30") }
            TextButton({ t.selected.clear() }) { Text("Bỏ chọn") }
            TextButton({ m.torrents.remove(t) }) { Text("Bỏ") }
        }
        if (open) {
            val subs = pairSubs(t.files, t.episodes)
            t.videos.forEach { f ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(f.i in t.selected, { if (it) t.selected.add(f.i) else t.selected.remove(f.i) }, enabled = f.i !in t.sent)
                    Column(Modifier.weight(1f)) {
                        Text(f.path.substringAfterLast('/'), fontSize = 13.sp)
                        Muted("${size(f.size)}${subs[f.i]?.size?.takeIf { it > 0 }?.let { " · $it sub" } ?: ""}${if (f.i in t.sent) " · đã thêm" else ""}")
                    }
                    if (t.series) {
                        val ep = t.episodes.getValue(f.i)
                        Muted("S ")
                        NumberBox(ep.season) { t.episodes[f.i] = ep.copy(season = it) }
                        Muted(" T ")
                        NumberBox(ep.episode) { t.episodes[f.i] = ep.copy(episode = it) }
                    }
                }
            }
        }
    }
}

private fun problem(t: Torrent): String {
    val ids = t.selected.toList()
    if (ids.size > 30) return "chọn tối đa 30 file mỗi magnet"
    if (!t.series) return ""
    if (t.seriesName.isBlank()) return "cần tên bộ phim"
    val eps = ids.map { t.episodes.getValue(it) }
    if (eps.any { it.season == 0 || it.episode == 0 }) return "còn file chưa có season hoặc số tập"
    if (eps.toSet().size < eps.size) return "có hai file trùng số tập"
    return ""
}

private fun body(m: MagnetState, t: Torrent): JSONObject {
    val subs = pairSubs(t.files, t.episodes)
    val ids = t.selected.sorted()
    return obj(
        "type" to if (t.series) "series" else "single", "links" to arr(listOf(t.src)),
        "name" to if (t.series) t.seriesName.trim() else "", "title" to if (!t.series && ids.size == 1) t.title.trim() else "",
        "episodes" to arr(ids.map { i ->
            val ep = t.episodes.getValue(i)
            obj("file" to i, "subs" to arr(subs[i].orEmpty().map { it.i }), "season" to ep.season, "episode" to ep.episode)
        }),
        "category" to t.category, "on_reencode" to if (m.bitrate.isNotEmpty() || t.series) "auto" else m.reencode,
        "mode" to "auto", "keep_bitrate" to m.bitrate.isNotEmpty(), "codec" to m.codec,
    )
}

@Composable
private fun SendBlock(state: AppState, m: MagnetState) {
    val chosen = m.torrents.filter { it.error.isEmpty() && it.selected.isNotEmpty() }
    Block("Gửi vào hàng đợi") {
        Choice("Bitrate", linkedMapOf("" to "Tối đa 16 Mbps", "1" to "Giữ bitrate gốc"), m.bitrate) { m.bitrate = it }
        Choice("Codec khi mã hóa lại", linkedMapOf("h264" to "H.264", "h265" to "H.265"), m.codec) { m.codec = it }
        Choice("Phim lẻ phải mã hóa lại", linkedMapOf("ask" to "Hỏi tôi", "auto" to "Tự mã hóa", "skip" to "Bỏ qua"), m.reencode) { m.reencode = it }
        val wrong = chosen.firstNotNullOfOrNull { t -> problem(t).takeIf { it.isNotEmpty() }?.let { "${t.name.take(40)}: $it" } }
        if (wrong != null) Text(wrong, color = Bad, fontSize = 13.sp)
        Button({
            val plan = chosen.map { it to body(m, it) }
            state.act("Đã thêm vào hàng đợi") {
                for ((t, b) in plan) {
                    val files = b.getJSONArray("episodes").objects().map { it.optInt("file") }
                    try {
                        state.api.post("/api/movies", b)
                    } catch (e: ApiError) {
                        files.take(e.sent).forEach { t.sent.add(it); t.selected.remove(it) }
                        throw e
                    }
                    files.forEach { t.sent.add(it); t.selected.remove(it) }
                }
            }
        }, Modifier.fillMaxWidth(), enabled = wrong == null && !state.busy) { Text("Thêm ${chosen.sumOf { it.selected.size }} video") }
    }
}
