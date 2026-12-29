package com.tuong.cdnmini

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import android.util.Base64
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.util.zip.ZipInputStream

class Picked(val name: String, val bytes: ByteArray)

private fun InputStream.readLimited(max: Int): ByteArray? {
    val out = ByteArrayOutputStream()
    val buffer = ByteArray(32 * 1024)
    while (true) {
        val n = read(buffer)
        if (n < 0) return out.toByteArray()
        if (out.size() + n > max) return null
        out.write(buffer, 0, n)
    }
}

suspend fun readFile(context: Context, uri: Uri, max: Int): Picked = withContext(Dispatchers.IO) {
    val name = context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
        if (it.moveToFirst()) it.getString(0) else null
    } ?: uri.lastPathSegment ?: "file"
    val bytes = context.contentResolver.openInputStream(uri)?.use { it.readLimited(max) }
    Picked(name, requireNotNull(bytes) { "$name quá lớn hoặc không đọc được" })
}

val isSubName = Regex("\\.(srt|vtt|ass|ssa)$", RegexOption.IGNORE_CASE)

/** Tùy chọn hiển thị của sub mới. */
class SubOptions {
    var lang by mutableStateOf("vi")
    var name by mutableStateOf("")
    var offset by mutableStateOf("")
    var default by mutableStateOf(false)

    suspend fun upload(state: AppState, file: Picked): JSONObject {
        require(isSubName.containsMatchIn(file.name)) { "Chỉ nhận file .srt, .vtt, .ass, .ssa" }
        val key = state.api.post("/api/subfile", obj("name" to file.name, "data" to Base64.encodeToString(file.bytes, Base64.NO_WRAP))).getString("key")
        return obj("key" to key, "lang" to lang, "name" to name.trim(), "offset" to (offset.toDoubleOrNull() ?: 0.0), "default" to default)
    }
}

@Composable
fun SubForm(o: SubOptions) {
    Choice("Ngôn ngữ", linkedMapOf("vi" to "Tiếng Việt", "en" to "English", "zh" to "中文", "ko" to "한국어", "ja" to "日本語", "th" to "ไทย", "fr" to "Français"), o.lang) { o.lang = it }
    Field(o.name, { o.name = it.take(60) }, "Tên hiện trong player (để trống: theo ngôn ngữ)")
    Field(o.offset, { o.offset = it }, "Lệch giờ, giây (dương: hiện muộn hơn)")
    Row(verticalAlignment = Alignment.CenterVertically) { Checkbox(o.default, { o.default = it }); Text("Bật mặc định") }
}

@Composable
fun SubsScreen(state: AppState, id: String) {
    val film = state.films.firstOrNull { it.id == id }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var subs by remember { mutableStateOf<List<JSONObject>?>(null) }
    var error by remember { mutableStateOf("") }
    val remove = remember { mutableStateListOf<String>() }
    var file by remember { mutableStateOf<Picked?>(null) }
    val options = remember { SubOptions() }
    var engine by remember { mutableStateOf("auto") }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        Lock.pickDone()
        if (uri != null) scope.launch {
            runCatching { readFile(context, uri, 5_000_000) }.onSuccess { file = it }.onFailure { state.message = it.message ?: "Không đọc được file" }
        }
    }
    LaunchedEffect(id) {
        runCatching { state.api.get("/api/subs/$id") }.onSuccess { subs = it.optJSONArray("subs").objects() }.onFailure { error = it.message ?: "Không đọc được sub" }
    }
    Page("Sub: ${film?.title ?: id}", state::back) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Block("Sub hiện có (tick để xóa)") {
                if (error.isNotEmpty()) Text(error, color = Bad)
                else if (subs == null) LinearProgressIndicator(Modifier.fillMaxWidth())
                else if (subs!!.isEmpty()) Muted("Phim này chưa có sub.")
                subs?.forEach { s ->
                    val dir = s.text("dir")
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(dir in remove, { if (it) remove.add(dir) else remove.remove(dir) })
                        Text("${s.text("name").ifEmpty { dir }} · ${s.text("lang").ifEmpty { "không rõ" }}${if (s.optBoolean("default")) " · mặc định" else ""}")
                    }
                    if (film != null) key(dir) { SubDownload(state, film.master, dir, "${film.title} - ${s.text("lang").ifEmpty { "sub" }}") }
                }
            }
            val canAuto = film != null && (film.category == "normal" || film.category == "sensitive") && film.group?.type != "series"
            if (canAuto && subs?.isEmpty() == true) {
                val working = state.pending[id]?.first == "autosub" || state.jobs.any { it.videoId == id && it.kind == "autosub" && it.active }
                Block("Phụ đề tự động") {
                    Muted("Nghe lời thoại, dịch sang tiếng Việt rồi gắn vào video. Dịch lỗi thì gắn sub tiếng gốc để bạn tải về.")
                    Choice("Model dịch (lỗi thì tự chuyển model khác)", linkedMapOf("auto" to "Tự động", "helium" to "Gemini Helium", "flash" to "Gemini 3.8 Flash", "groq" to "Groq"), engine) { engine = it }
                    Button({
                        state.act("Đã gửi lệnh tạo phụ đề. Xem Hàng đợi.") {
                            state.api.post("/api/autosub", obj("id" to id, "model" to engine))
                            state.sent(id, "autosub")
                            state.back()
                        }
                    }, Modifier.fillMaxWidth(), enabled = !state.busy && !working) { Text(if (working) "Đang tạo phụ đề..." else "Tạo phụ đề tự động") }
                }
            }
            Block("Thêm sub mới") {
                OutlinedButton({ Lock.pickStart(); pick.launch(arrayOf("*/*")) }) { Text(file?.name ?: "Chọn file .srt .vtt .ass .ssa") }
                if (file != null) SubForm(options)
            }
            Muted("Mỗi lần lưu, link master của phim đổi. Không mã hóa lại.")
            Button({
                val add = file
                val del = remove.toList()
                state.act("Đã gửi lệnh sửa sub. Xem Hàng đợi.") {
                    val body = obj("id" to id)
                    if (del.isNotEmpty()) body.put("remove", arr(del))
                    if (add != null) body.put("add", arr(listOf(options.upload(state, add))))
                    state.api.post("/api/subedit", body)
                    state.sent(id, "sub")
                    state.back()
                }
            }, Modifier.fillMaxWidth(), enabled = !state.busy && subs != null && (file != null || remove.isNotEmpty())) { Text("Lưu thay đổi") }
        }
    }
}

private class Match(val film: Film, val file: Picked)

private fun readZip(context: Context, uri: Uri): List<Picked> {
    val out = ArrayList<Picked>()
    var total = 0
    context.contentResolver.openInputStream(uri)?.use { input ->
        ZipInputStream(input).use { zip ->
            while (true) {
                val e = zip.nextEntry ?: break
                if (e.isDirectory || !isSubName.containsMatchIn(e.name) || Regex("(^|/)(__MACOSX/|\\.)").containsMatchIn(e.name)) continue
                val bytes = zip.readLimited(5_000_000) ?: continue
                total += bytes.size
                require(total <= 60_000_000 && out.size < 500) { "Zip quá lớn" }
                out.add(Picked(e.name, bytes))
            }
        }
    }
    return out
}

private fun match(files: List<Picked>, episodes: List<Film>): Pair<List<Match>, List<String>> {
    val seasons = episodes.map { if (it.season == 0) 1 else it.season }.toSet()
    val by = episodes.associateBy { (if (it.season == 0) 1 else it.season) to it.episode }
    val ok = ArrayList<Match>()
    val skip = ArrayList<String>()
    val used = HashSet<String>()
    for (f in files) {
        val parts = f.name.split('/')
        val base = parts.last()
        val stem = base.substringBeforeLast('.')
        var n = episodeNumber(stem)
        for (d in parts.dropLast(1).reversed()) if (n.season == 0) n = n.copy(season = episodeNumber(d).season)
        if (n.episode == 0) Regex("(?<![a-z])e(\\d{1,4})(?!\\d)", RegexOption.IGNORE_CASE).find(stem)?.let { n = n.copy(episode = it.groupValues[1].toInt()) }
        val season = if (n.season != 0) n.season else seasons.singleOrNull() ?: 0
        val film = by[season to n.episode]
        when {
            n.episode == 0 -> skip.add("$base: không thấy số tập")
            season == 0 -> skip.add("$base: bộ có nhiều season mà tên file không ghi")
            film == null -> skip.add("$base: bộ chưa có S$season tập ${n.episode}")
            film.id in used -> skip.add("$base: trùng tập với file trước")
            ok.size >= 50 -> skip.add("$base: vượt 50 tập một lần")
            else -> { used.add(film.id); ok.add(Match(film, Picked(base, f.bytes))) }
        }
    }
    return ok.sortedWith(compareBy({ it.film.season }, { it.film.episode })) to skip
}

@Composable
fun ZipScreen(state: AppState, groupId: String) {
    val episodes = state.films.filter { it.group?.id == groupId }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var found by remember { mutableStateOf<Pair<List<Match>, List<String>>?>(null) }
    val options = remember { SubOptions() }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        Lock.pickDone()
        if (uri != null) scope.launch {
            runCatching { withContext(Dispatchers.IO) { readZip(context, uri) } }
                .onSuccess { found = match(it, episodes); if (it.isEmpty()) state.message = "Zip không có file sub" }
                .onFailure { state.message = it.message ?: "Không đọc được zip" }
        }
    }
    Page("Sub từ zip: ${episodes.firstOrNull()?.group?.name ?: ""}", state::back) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Button({ Lock.pickStart(); pick.launch(arrayOf("application/zip", "application/x-zip-compressed", "application/octet-stream")) }) { Text("Chọn file zip") }
            val (ok, skip) = found ?: (emptyList<Match>() to emptyList())
            if (found != null) Block("Ghép được ${ok.size} tập") {
                ok.forEach { Muted("S${it.film.season} · Tập ${it.film.episode} ← ${it.file.name}") }
                skip.forEach { Text(it, color = Warn, style = MaterialTheme.typography.bodySmall) }
            }
            if (ok.isNotEmpty()) {
                Block("Cách hiện trong player") { SubForm(options) }
                Button({
                    state.act("Đã gửi ${ok.size} tập. Xem Hàng đợi.") {
                        ok.forEachIndexed { i, m ->
                            try {
                                state.api.post("/api/subedit", obj("id" to m.film.id, "add" to arr(listOf(options.upload(state, m.file)))))
                                state.sent(m.film.id, "sub")
                            } catch (e: ApiError) {
                                throw ApiError("Mới gửi được $i/${ok.size} tập. ${e.message}")
                            }
                        }
                        state.back()
                    }
                }, Modifier.fillMaxWidth(), enabled = !state.busy) { Text("Gắn sub cho ${ok.size} tập") }
            }
        }
    }
}
