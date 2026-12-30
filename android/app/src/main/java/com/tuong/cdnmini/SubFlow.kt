package com.tuong.cdnmini

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import java.util.Locale
import org.json.JSONObject

fun canTranslate(film: Film?) = film != null && (film.category == "normal" || film.category == "sensitive") && film.group?.type != "series"

private val LANGUAGES = mapOf("ja" to "tiếng Nhật", "en" to "tiếng Anh", "ko" to "tiếng Hàn", "zh" to "tiếng Trung", "th" to "tiếng Thái", "vi" to "tiếng Việt")

/** Sub do app tự tạo trước đây: được tick sẵn để xóa. Sub tự tải lên thì không. */
private fun isAuto(sub: JSONObject) = sub.text("name").let { it.startsWith("Tiếng Việt (") || it.startsWith("Gốc (") }

@Composable
private fun OldSubs(subs: List<JSONObject>, remove: MutableList<String>) {
    if (subs.isEmpty()) return
    Block("Sub cũ · tick để xóa") {
        subs.forEach { s ->
            val dir = s.text("dir")
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(dir in remove, { if (it) remove.add(dir) else remove.remove(dir) })
                Column {
                    Text(s.text("name").ifEmpty { dir }, fontWeight = FontWeight.SemiBold)
                    Muted(if (isAuto(s)) "Tự động" else "Bạn tải lên")
                }
            }
        }
    }
}

@Composable
fun TranslateScreen(state: AppState, id: String) {
    val film = state.films.firstOrNull { it.id == id }
    var subs by remember { mutableStateOf<List<JSONObject>?>(null) }
    var error by remember { mutableStateOf("") }
    val remove = remember { mutableStateListOf<String>() }
    var model by remember { mutableStateOf("auto") }
    var note by remember { mutableStateOf("") }
    var auto by remember { mutableStateOf(false) }
    var speakers by remember { mutableStateOf("0") }
    LaunchedEffect(id) {
        runCatching { state.api.get("/api/subs/$id").optJSONArray("subs").objects() }
            .onSuccess { list -> subs = list; remove.clear(); remove.addAll(list.filter(::isAuto).map { it.text("dir") }) }
            .onFailure { error = it.message ?: "Không đọc được sub" }
        // dịch lại: giữ ghi chú lần trước để chỉnh tiếp
        runCatching { state.api.get("/api/draftreq?id=$id") }.onSuccess { note = it.text("note") }
    }
    val working = state.pending[id]?.first == "autosub" || state.jobs.any { it.videoId == id && it.kind == "autosub" && it.active }
    Page(if (subs.isNullOrEmpty()) "Dịch phụ đề" else "Dịch lại phụ đề", state::back) {
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Muted(film?.title ?: id)
            if (error.isNotEmpty()) Text(error, color = Bad)
            else if (subs == null) LinearProgressIndicator(Modifier.fillMaxWidth())
            OldSubs(subs.orEmpty(), remove)
            Choice("Model dịch (lỗi thì tự chuyển model khác)", linkedMapOf("auto" to "Tự động", "helium" to "Helium", "flash" to "3.8 Flash", "lite" to "Flash-Lite", "groq" to "Groq"), model) { model = it }
            Muted(when (model) {
                "groq" -> "Groq chỉ đọc chữ, không nghe tiếng: dễ sai xưng hô hơn, video dài phải chờ."
                "auto" -> "Helium trước, rồi các Gemini khác, Groq cuối cùng."
                else -> "Model đã chọn được thử trước, lỗi thì chuyển model khác."
            })
            Field(note, { note = it.take(300) }, "Ghi chú cho người dịch (ví dụ: xưng mày tao)", lines = 3)
            Block {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Tự gắn luôn", fontWeight = FontWeight.Bold)
                        Muted("Tắt: chờ bạn duyệt rồi mới deploy")
                    }
                    Switch(auto, { auto = it })
                }
            }
            if (id !in state.drafts) {
                Choice("Số người (khi lấy sub gốc)", linkedMapOf("0" to "Tự đoán", "1" to "1", "2" to "2", "3" to "3", "4" to "4", "5" to "5", "6" to "6"), speakers) { speakers = it }
                Muted("Biết trước thì chọn để tách giọng đúng hơn. Muốn dịch có tách người: lấy sub gốc trước, rồi dịch.")
            }
        }
        Button({
            state.act("Đã gửi lệnh dịch. Xem Hàng đợi.") {
                state.api.post("/api/autosub", obj("id" to id, "model" to model, "note" to note.trim(), "auto" to auto, "remove" to arr(remove.toList())))
                state.sent(id, "autosub")
                state.back()
            }
        }, Modifier.fillMaxWidth().padding(top = 14.dp).height(52.dp), enabled = !state.busy && !working && subs != null) {
            Text(if (working) "Đang chạy..." else "Dịch phụ đề")
        }
        OutlinedButton({
            // đã có bản nháp thì lời gốc nằm sẵn trong đó, khỏi nghe lại
            if (id in state.drafts) state.open(Screen.Review(id))
            else state.act("Đã gửi lệnh lấy sub gốc. Xem Hàng đợi.") {
                state.api.post("/api/autosub", obj("id" to id, "raw" to true, "speakers" to speakers.toInt()))
                state.sent(id, "autosub")
                state.back()
            }
        }, Modifier.fillMaxWidth().padding(top = 8.dp, bottom = 14.dp).height(52.dp), enabled = !state.busy && !working) { Text("Chỉ lấy sub gốc (tự dịch)") }
    }
}

private fun clock(seconds: Double) = seconds.toInt().let { "%02d:%02d".format(it / 60, it % 60) }

private fun srtClock(seconds: Double): String {
    val ms = Math.round(seconds.coerceAtLeast(0.0) * 1000)
    return String.format(Locale.US, "%02d:%02d:%02d,%03d", ms / 3_600_000, ms / 60_000 % 60, ms / 1000 % 60, ms % 1000)
}

/** Lời gốc máy nghe được thành .srt; câu nghi không ai nói có dấu [?], câu đã chọn bỏ thì không ghi. */
private fun sourceSrt(rows: JSONArray, drop: List<Int>) = (0 until rows.length()).filter { it !in drop }.mapIndexed { n, i ->
    val row = rows.getJSONArray(i)
    val mark = if (row.optInt(4) == 1) "[?] " else ""
    "${n + 1}\n${srtClock(row.getDouble(0))} --> ${srtClock(row.getDouble(1))}\n$mark${row.getString(2)}\n"
}.joinToString("\n")

@Composable
fun ReviewScreen(state: AppState, id: String) {
    var draft by remember { mutableStateOf<JSONObject?>(null) }
    var subs by remember { mutableStateOf<List<JSONObject>?>(null) }
    var error by remember { mutableStateOf("") }
    val remove = remember { mutableStateListOf<String>() }
    var both by remember { mutableStateOf("both") }
    var all by remember { mutableStateOf(false) }
    var ask by remember { mutableStateOf(false) }
    val drop = remember { mutableStateListOf<Int>() }   // câu chọn bỏ; mặc định giữ hết
    var onlyDoubt by remember { mutableStateOf(false) }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var pending by remember { mutableStateOf<String?>(null) }
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/octet-stream")) { uri ->
        Lock.pickDone()
        val text = pending
        pending = null
        if (uri != null && text != null) scope.launch {
            runCatching {
                withContext(Dispatchers.IO) {
                    requireNotNull(context.contentResolver.openOutputStream(uri)) { "Không ghi được file" }
                        .use { it.write(text.toByteArray(Charsets.UTF_8)) }
                }
            }.onSuccess { state.message = "Đã lưu sub gốc" }.onFailure { state.message = it.message ?: "Không ghi được file" }
        }
    }
    LaunchedEffect(id) {
        runCatching {
            // KV cần vài giây mới thấy bản nháp vừa ghi
            var found: JSONObject? = null
            for (i in 0 until 5) {
                found = state.api.get("/api/draft?id=$id").optJSONObject("draft")
                if (found != null) break
                delay(3000)
            }
            val list = state.api.get("/api/subs/$id").optJSONArray("subs").objects()
            val chosen = state.api.get("/api/draftreq?id=$id").optJSONArray("remove").strings()
            remove.clear(); remove.addAll(chosen)
            subs = list
            draft = requireNotNull(found) { "Bản dịch không còn (đã gắn, đã bỏ hoặc quá 7 ngày)" }
        }.onFailure { error = it.message ?: "Không đọc được bản dịch" }
    }
    val d = draft
    val raw = d?.optBoolean("raw") == true
    Page(if (raw) "Sub gốc" else "Duyệt bản dịch", state::back) {
        if (d == null) {
            if (error.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth()) else Text(error, color = Bad)
            return@Page
        }
        val rows = d.optJSONArray("rows")
        val count = rows?.length() ?: 0
        val doubt = (0 until count).filter { rows!!.getJSONArray(it).optInt(4) == 1 }
        val shown = if (onlyDoubt) doubt else (0 until if (all) count else minOf(count, 6)).toList()
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item {
                val language = LANGUAGES[d.text("language")] ?: d.text("language")
                Muted(listOf("$count câu", language).filter { it.isNotEmpty() }.joinToString(" · "))
                val used = d.text("used").ifEmpty { d.text("model") }
                if (used.isNotEmpty()) Muted("Model đã dịch: $used")
            }
            item {
                Text(if (raw) "Chưa dịch · chưa gắn gì vào video" else "Đang đợi bạn duyệt · chưa deploy gì", Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Warn.copy(alpha = .14f)).padding(14.dp),
                    color = Warn, fontWeight = FontWeight.Bold, fontSize = 13.sp)
            }
            val failed = d.optInt("failed")
            if (failed > 0) item { Text("$failed câu không dịch được, đang giữ tiếng gốc", color = Bad, fontSize = 13.sp) }
            if (!raw) item { Chips(linkedMapOf("both" to "Song ngữ", "vi" to "Chỉ tiếng Việt"), both) { both = it } }
            else item { Muted("Tải file về, chỉ sửa phần chữ (giữ số thứ tự và mốc giờ), xóa dấu [?], rồi gắn ở mục Thêm sub mới. Bản này giữ 7 ngày.") }
            if (doubt.isNotEmpty()) item {
                Block("${doubt.size} câu nghi không có ai nói") {
                    Muted("Máy nghe có thể đã bịa. Vẫn giữ lại, trừ câu bạn chọn bỏ.")
                    Chips(linkedMapOf("all" to "Tất cả câu", "doubt" to "Chỉ câu nghi"), if (onlyDoubt) "doubt" else "all") { onlyDoubt = it == "doubt" }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(drop.containsAll(doubt), { on -> drop.clear(); if (on) drop.addAll(doubt) })
                        Text("Bỏ hết câu nghi")
                    }
                }
            }
            items(shown) { i ->
                val row = rows!!.getJSONArray(i)
                Panel(Modifier.fillMaxWidth()) {
                    Row {
                        Text(clock(row.getDouble(0)), Modifier.width(52.dp), color = MaterialTheme.colorScheme.primary, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                        Column {
                            if (both == "both" && !raw) Muted(row.getString(2))
                            Text(row.getString(3), fontSize = 16.sp, fontWeight = FontWeight.Medium)
                            if (row.optInt(4) == 1) Row(verticalAlignment = Alignment.CenterVertically) {
                                Checkbox(i in drop, { if (it) drop.add(i) else drop.remove(i) })
                                Text("Nghi không ai nói · bỏ câu này", color = Warn, fontSize = 13.sp)
                            }
                        }
                    }
                }
            }
            if (!onlyDoubt && !all && count > shown.size) item { TextButton({ all = true }, Modifier.fillMaxWidth()) { Text("Xem hết $count câu") } }
            if (!raw) item { OldSubs(subs.orEmpty(), remove) }
        }
        val download = {
            pending = sourceSrt(rows!!, drop.toList())
            Lock.pickStart()
            val title = state.films.firstOrNull { it.id == id }?.title ?: id
            save.launch("$title - goc ${d.text("language")}".replace(Regex("[\\\\/:*?\"<>|]"), " ").trim() + ".srt")
        }
        if (raw) Button(download, Modifier.fillMaxWidth().padding(top = 10.dp).height(52.dp)) { Text("Tải sub gốc (.srt)") }
        else OutlinedButton(download, Modifier.fillMaxWidth().padding(top = 10.dp)) { Text("Tải sub gốc (.srt)") }
        if (!raw) Button({
            state.act("Đã duyệt, đang deploy. Xem Hàng đợi.") {
                state.api.post("/api/draft/apply", obj("id" to id, "remove" to arr(remove.toList()), "drop" to arr(drop.toList())))
                state.drafts = state.drafts - id
                state.sent(id, "sub")
                state.back()
            }
        }, Modifier.fillMaxWidth().padding(top = 10.dp).height(52.dp), enabled = !state.busy) { Text("✓ Gắn vào video") }
        Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            OutlinedButton({ state.back(); state.open(Screen.Translate(id)) }, Modifier.weight(1f)) { Text(if (raw) "Dịch tự động" else "Dịch lại") }
            TextButton({ ask = true }, Modifier.weight(1f), enabled = !state.busy) { Text("Bỏ", color = Bad) }
        }
    }
    if (ask) Confirm("Bỏ bản này? Video giữ nguyên như cũ.", { ask = false }) {
        state.act("Đã bỏ") {
            state.api.post("/api/draft/discard", obj("id" to id))
            state.drafts = state.drafts - id
            state.back()
        }
    }
}

/** Một dòng tiến trình: ok | run | wait | bad. */
@Composable
private fun TimelineRow(name: String, note: String, status: String) {
    val tint = when (status) { "ok", "run" -> MaterialTheme.colorScheme.primary; "bad" -> Bad; else -> MaterialTheme.colorScheme.outlineVariant }
    Row(Modifier.padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(
            Modifier.size(24.dp).clip(CircleShape).then(if (status == "ok" || status == "bad") Modifier.background(tint) else Modifier.border(if (status == "run") 6.dp else 2.dp, tint, CircleShape)),
            contentAlignment = Alignment.Center,
        ) { if (status == "ok") Text("✓", color = Color.White, fontSize = 13.sp, textAlign = TextAlign.Center) else if (status == "bad") Text("!", color = Color.White, fontSize = 13.sp) }
        Spacer(Modifier.width(12.dp))
        Column {
            Text(name, fontWeight = FontWeight.Bold)
            Muted(note)
        }
    }
}

/** Nghe và dịch → bạn duyệt → đóng gói → deploy → kiểm tra phát được. */
@Composable
fun SubTimeline(job: Job, steps: List<JSONObject>) {
    fun state(match: String): String {
        val group = steps.filter { Regex(match).containsMatchIn(it.text("name")) && it.text("conclusion") != "skipped" }
        return when {
            group.any { it.text("conclusion") == "failure" } -> "bad"
            group.any { it.text("status") == "in_progress" } -> "run"
            group.isNotEmpty() && group.all { it.text("conclusion") == "success" } -> "ok"
            else -> "wait"
        }
    }
    val publishing = job.kind == "sub"
    val listen = if (publishing || job.real == "review" || job.real == "attaching" || job.real == "closed") "ok" else state("Nghe, dịch").let { if (it == "wait" && job.status != "completed") "run" else it }
    val rows = listOf(
        "Nghe và dịch" to listen,
        "Bạn duyệt" to if (publishing || job.real == "attaching") "ok" else if (job.real == "review") "run" else "wait",
        "Đóng gói sub" to if (publishing) state("Đóng gói lại|Kiểm tra bản mới|đẩy lên kho tạm") else "wait",
        "Deploy" to if (publishing) state("Deploy Cloudflare") else "wait",
        "Kiểm tra phát được" to if (publishing) state("Chứng minh") else "wait",
    )
    Panel(Modifier.fillMaxWidth()) {
        rows.forEach { (name, status) ->
            TimelineRow(name, when (status) { "ok" -> "Xong"; "run" -> if (name == "Bạn duyệt") "Đang đợi bạn" else "Đang chạy"; "bad" -> "Lỗi"; else -> "Đang chờ" }, status)
        }
    }
    if (job.state != "ok") Muted("Chỉ báo “Đã có phụ đề” sau khi kiểm tra phát được.")
}
