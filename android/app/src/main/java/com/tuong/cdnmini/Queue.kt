package com.tuong.cdnmini

import androidx.compose.animation.core.*
import androidx.compose.foundation.clickable
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.clip
import java.time.LocalDate
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import org.json.JSONObject
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin

/** Phần trăm và dòng mô tả của một job đang chạy, lấy từ tiến độ thật. */
private fun percent(job: Job, p: JSONObject?): Int {
    val total = p?.optDouble("total", 0.0) ?: 0.0
    val done = p?.optDouble("done", 0.0) ?: 0.0
    return when {
        p?.text("stage") == "download" && total > 0 && done <= total -> (100 * done / total).roundToInt()
        job.total > 0 -> (100.0 * job.done / job.total).roundToInt()
        else -> 0
    }.coerceIn(0, 100)
}

private fun detailLine(job: Job, p: JSONObject?): String {
    if (p?.text("stage") != "download") return job.step.ifEmpty { "Chuẩn bị" }
    val done = p.optLong("done")
    val total = p.optLong("total")
    val speed = p.optDouble("speed", 0.0)
    val eta = p.optDouble("eta", 0.0).takeIf { it > 0 } ?: if (speed > 0 && total > done) (total - done) / speed else 0.0
    return listOfNotNull(
        if (total > 0 && done <= total) "${size(done)} / ${size(total)}" else if (done > 0) "đã tải ${size(done)}" else null,
        if (speed > 0) String.format(vi, "%.1f MB/s", speed / 1e6) else null,
        if (eta > 0) "còn ${duration(eta)}" else null,
    ).joinToString(" · ")
}

private fun sourceKind(p: JSONObject?) = when {
    p == null -> ""
    p.text("src") != "fetch" -> "magnet"
    p.text("provider") == "m3u8" -> "hls"
    else -> p.text("provider")
}

private fun dayName(time: String): String {
    val day = runCatching { Instant.parse(time).atZone(ZoneId.systemDefault()).toLocalDate() }.getOrNull() ?: return "Trước đây"
    val today = LocalDate.now()
    return when (day) { today -> "Hôm nay"; today.minusDays(1) -> "Hôm qua"; else -> "${day.dayOfMonth}/${day.monthValue}" }
}

@Composable
fun QueueTab(state: AppState) = JobList(state, false)

/** Lịch sử riêng của 0001: không lẫn vào danh sách chung. */
@Composable
fun HiddenHistory(state: AppState) = JobList(state, true)

@Composable
private fun JobList(state: AppState, secret: Boolean) {
    var failed by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { while (true) { state.refreshProgress(); delay(3000) } }
    val jobs = state.jobs.filter { state.hidden(it) == secret }
    val active = jobs.filter { it.state == "run" || it.state == "ask" || it.state == "wait" }.sortedBy { listOf("run", "ask", "wait").indexOf(it.state) }
    val good = jobs.filter { it.state == "ok" }
    val bad = jobs.filter { it.state == "bad" || it.state == "cancel" }
    // tra phim của job bằng bảng dựng sẵn, không dò cả kho cho từng dòng
    val index = remember(state.films) { HashMap<String, Film>().apply { state.films.forEach { put(it.title, it); put(it.id, it) } } }
    fun filmOf(job: Job) = index[job.videoId] ?: index[job.title]
    Page(if (secret) "Lịch sử 0001" else "Tải", if (secret) state::back else null, {
        if (!secret && Lock.open) Pill("0001", false) { state.open(Screen.HiddenHistory) }
    }) {
        LazyColumn(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(10.dp), contentPadding = PaddingValues(bottom = 16.dp)) {
            items(active, key = { it.id }, contentType = { "job" }) { job -> JobCard(state, job, filmOf(job)) }
            item {
                Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainer).padding(4.dp)) {
                    Tab("✓ Thành công", good.size, !failed, MaterialTheme.colorScheme.tertiary, Modifier.weight(1f)) { failed = false }
                    Tab("✕ Thất bại", bad.size, failed, Bad, Modifier.weight(1f)) { failed = true }
                }
            }
            val past = if (failed) bad else good
            if (past.isEmpty()) item { Muted(if (failed) "Không có lần nào thất bại." else "Chưa có lần tải nào xong.") }
            past.groupBy { dayName(it.at) }.forEach { (day, list) ->
                item(key = day) { H2(day, Modifier.padding(top = 6.dp)) }
                items(list, key = { it.id }, contentType = { "past" }) { job -> PastRow(state, job, filmOf(job)) }
            }
        }
    }
}

@Composable
private fun Tab(text: String, count: Int, on: Boolean, color: Color, modifier: Modifier, onClick: () -> Unit) {
    Box(
        modifier.clip(RoundedCornerShape(20.dp)).background(if (on) MaterialTheme.colorScheme.background else Color.Transparent)
            .clickable(onClick = onClick).padding(vertical = 11.dp),
        contentAlignment = Alignment.Center,
    ) { Text("$text  $count", color = if (on) color else MaterialTheme.colorScheme.onSurfaceVariant, fontWeight = FontWeight.Bold, fontSize = 13.5.sp) }
}

@Composable
private fun JobCard(state: AppState, job: Job, film: Film?) {
    val p = state.progress[job.videoId]?.takeIf { job.kind == "add" }
    Panel(Modifier.fillMaxWidth(), { state.open(if (job.real == "review") Screen.Review(job.videoId) else Screen.JobDetail(job.id)) }) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Thumb(state, film, state.name(job), Modifier.size(46.dp, 62.dp))
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(state.name(job), fontSize = 14.sp, fontWeight = FontWeight.Bold, maxLines = 2)
                Text(statusText(job), color = MaterialTheme.colorScheme.primary, fontSize = 12.5.sp)
                if (job.state == "run") Muted(detailLine(job, p)) else if (job.state == "wait") Muted(ago(job.at))
            }
            if (job.state == "run") Text("${percent(job, p)}%", Modifier.padding(start = 8.dp), color = MaterialTheme.colorScheme.tertiary, fontSize = 21.sp, fontWeight = FontWeight.ExtraBold)
            else Icon(Icons.right, null, Modifier.size(18.dp), MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (job.state == "run") FilmStrip(percent(job, p) / 100f, Modifier.padding(top = 12.dp))
        val decision = job.decision
        if (decision != null && decision.text("error").isEmpty() && decision.optBoolean("keep")) {
            Button({ state.act("Đã gửi chạy tiếp từ file đã lưu") { state.api.post("/api/jobs/${job.id}/keep") } }, Modifier.fillMaxWidth().padding(top = 10.dp)) { Text("Giữ nguyên") }
        }
    }
}

@Composable
private fun PastRow(state: AppState, job: Job, film: Film?) {
    Panel(Modifier.fillMaxWidth(), { state.open(Screen.JobDetail(job.id)) }, 12.dp) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Thumb(state, film, state.name(job), Modifier.size(70.dp, 46.dp))
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(state.name(job), fontSize = 14.sp, fontWeight = FontWeight.Bold, maxLines = 2)
                Muted("${statusText(job)} · ${ago(job.at)}")
            }
            if (job.state != "ok" && job.real.isEmpty()) CircleButton(Icons.retry, "Thử lại", 38.dp, Bad, Color.White) { state.act("Đã gửi chạy lại") { state.api.post("/api/jobs/${job.id}/retry") } }
            else if (job.state == "ok" && job.kind != "delete" && film != null) CircleButton(Icons.play, "Xem", 38.dp, MaterialTheme.colorScheme.primary, MaterialTheme.colorScheme.onPrimary) { state.open(Screen.Play(film.id)) }
        }
    }
}

private class Stage(val name: String, val icon: ImageVector, val match: Regex)

// xét từ bước cuối về đầu: "Kiểm tra" và "Tải" xuất hiện trong tên của nhiều bước
private val stages = listOf(
    Stage("Tải", Icons.down, Regex("Tải video|Kiểm tra đầu vào|Ghép nguồn|aria2|Kiểm tra file gốc|Smart route|Tách mã")),
    Stage("Cắt", Icons.cut, Regex("Chụp thumbnail|Chia |Chuyển mã|Gắn sub|Gom danh sách|Mã hóa|Nối đoạn|Cắt lát|Ghép lát|đóng gói|Đóng gói|Tải các|Cần quyết định|Lưu nguồn")),
    Stage("Đăng", Icons.upload, Regex("Nhận lô|Giành khóa|Tải gói|quá tải|Dựng site|Deploy|Cập nhật kho gói|Lưu tên|trang chính")),
    Stage("Kiểm tra", Icons.play, Regex("Chứng minh")),
)
private val publish = Stage("Đăng", Icons.upload, stages[2].match)
private val subStages = listOf(Stage("Đóng gói sub", Icons.sub, Regex("Liệt kê phim|Đóng gói lại|Kiểm tra bản mới|đẩy lên kho tạm|Cài FFmpeg")), publish, stages[3])
private val deleteStages = listOf(Stage("Xóa", Icons.trash, Regex("Nhận lô|Giành khóa|Dọn đĩa|quá tải|Dựng site")), Stage("Đăng", Icons.upload, Regex("Deploy|Cập nhật kho|Lưu tên|trang chính")), stages[3])
private val otherStages = listOf(Stage("Cập nhật", Icons.tag, Regex("Liệt kê|Đóng gói|Nhận lô|Giành khóa|quá tải|Dựng site|Lưu tên|Chụp bù")), Stage("Đăng", Icons.upload, Regex("Deploy|Cập nhật kho|trang chính")), stages[3])
private val autosubStages = listOf(Stage("Chuẩn bị", Icons.down, Regex("Cài công cụ|checkout|setup-python|cache")), Stage("Nghe và dịch", Icons.sub, Regex("Nghe, dịch")))
private fun stagesOf(kind: String) = when (kind) { "add", "" -> stages; "sub" -> subStages; "autosub" -> autosubStages; "delete" -> deleteStages; else -> otherStages }
private fun stageOf(list: List<Stage>, name: String) = list.indices.reversed().firstOrNull { list[it].match.containsMatchIn(name) } ?: -1

private class Step(val name: String, val status: String, val conclusion: String, val seconds: Long?) {
    val state get() = if (status == "in_progress") "run" else if (status != "completed") "wait" else if (conclusion == "failure") "bad" else "ok"
}

private fun parseStep(o: JSONObject): Step {
    val from = runCatching { Instant.parse(o.text("started")) }.getOrNull()
    val to = runCatching { Instant.parse(o.text("completed")) }.getOrNull()
    return Step(o.text("name"), o.text("status"), o.text("conclusion"), if (from != null && to != null) to.epochSecond - from.epochSecond else null)
}

private fun stageState(steps: List<Step>) = when {
    steps.any { it.state == "bad" } -> "bad"
    steps.any { it.state == "run" } -> "run"
    steps.isNotEmpty() && steps.all { it.state == "ok" } -> "ok"
    else -> "wait"
}

/** Màn chi tiết: đang chạy thì bước hiện tại tự mở, xong thì xem lại từng bước. */
@Composable
fun JobScreen(state: AppState, id: Long) {
    var detail by remember { mutableStateOf<JSONObject?>(null) }
    var error by remember { mutableStateOf("") }
    var ask by remember { mutableStateOf(false) }
    var log by remember { mutableStateOf(false) }
    val opened = remember { mutableStateMapOf<Int, Boolean>() }
    val job = state.jobs.firstOrNull { it.id == id }
    LaunchedEffect(id, job?.state) {
        while (true) {
            runCatching { state.api.get("/api/jobs/$id") }.onSuccess { detail = it; error = "" }.onFailure { error = it.message ?: "" }
            if (detail?.text("status") == "completed") break
            state.refreshProgress()
            delay(5000)
        }
    }
    val film = job?.let { state.film(it) }
    val title = job?.let { state.name(it) } ?: "Job #$id"
    val kind = job?.kind ?: ""
    val stages = stagesOf(kind)
    Page(if (job?.state == "run") running(kind) else if (job == null) "Nhật ký" else action(kind), state::back) {
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            val d = detail
            val running = job?.state == "run"
            val steps = d?.optJSONArray("steps").objects().filter { it.text("conclusion") != "skipped" }.map(::parseStep)
            val groups = stages.indices.map { i -> steps.filter { stageOf(stages, it.name) == i } }
            val current = groups.indices.lastOrNull { i -> groups[i].any { it.state == "run" } }
                ?: groups.indices.lastOrNull { i -> groups[i].any { it.state == "ok" || it.state == "bad" } } ?: 0
            Row(verticalAlignment = Alignment.CenterVertically) {
                Thumb(state, film, title, Modifier.size(52.dp, 70.dp))
                Spacer(Modifier.width(14.dp))
                Column {
                    Text(title, fontWeight = FontWeight.Bold, maxLines = 2)
                    val failedAt = groups.indices.firstOrNull { stageState(groups[it]) == "bad" }
                    when {
                        job != null && job.real != "" && job.real != "ok" -> Text(statusText(job), color = Bad, fontSize = 13.sp)
                        job?.state == "ok" -> Text(statusText(job) + (d?.let { " · " + elapsed(it.text("started"), it.text("ended")) } ?: ""), color = MaterialTheme.colorScheme.tertiary, fontSize = 13.sp)
                        job?.state == "bad" -> Text(statusText(job) + if (failedAt != null) " ở bước ${stages[failedAt].name}" else "", color = Bad, fontSize = 13.sp)
                        job != null -> Muted(statusText(job))
                    }
                }
            }
            if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
            job?.decision?.let { Decision(state, job, it) }
            if (job != null && running && kind != "autosub" && !job.auto) {
                val p = state.progress[job.videoId]?.takeIf { kind == "add" }
                val pc = percent(job, p)
                if (sourceKind(p) == "magnet" && p?.text("stage") != "done") {
                    MagnetAnimation()
                    Text("$pc%", Modifier.align(Alignment.CenterHorizontally), style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.ExtraBold)
                } else if (kind == "add") RingAnimation(pc, Modifier.align(Alignment.CenterHorizontally))
                else CircularProgressIndicator(Modifier.align(Alignment.CenterHorizontally).padding(vertical = 30.dp).size(110.dp), strokeWidth = 8.dp)
                Muted(detailLine(job, p), Modifier.align(Alignment.CenterHorizontally))
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    stages.forEachIndexed { i, s -> Dot(s, if (i < current) "ok" else if (i == current) "run" else "wait") }
                }
            }
            if (job != null && (job.real == "review" || job.real == "source")) Button({ state.open(Screen.Review(job.videoId)) }, Modifier.fillMaxWidth().height(52.dp)) { Text(if (job.real == "source") "Tải sub gốc" else "Xem bản dịch") }
            if (job?.real == "source") Muted("Chỉ nghe lấy sub gốc, chưa gắn gì vào video.")
            else if (job != null && (kind == "autosub" || (kind == "sub" && job.auto))) SubTimeline(job, d?.optJSONArray("steps").objects())
            else if (d == null) { if (error.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth()) }
            else {
                // đang chạy: chỉ hiện đúng phần đang làm, trừ khi mở nhật ký
                val shown = if (running && !log) listOf(current) else stages.indices.toList()
                shown.forEach { i ->
                    val st = stageState(groups[i]).let { if (running && i == current && it != "bad") "run" else it }
                    StageCard(stages[i], st, groups[i], opened[i] ?: (st == "run" || st == "bad")) { opened[i] = !(opened[i] ?: (st == "run" || st == "bad")) }
                }
                if (running) TextButton({ log = !log }, Modifier.fillMaxWidth()) { Text(if (log) "Thu gọn" else "Nhật ký chi tiết") }
                val other = steps.filter { stageOf(stages, it.name) < 0 }
                if (!running && other.isNotEmpty()) StageCard(Stage("Bước kỹ thuật", Icons.list, Regex("")), stageState(other), other, opened[9] == true) { opened[9] = opened[9] != true }
            }
        }
        if ((job?.state == "run" || job?.state == "wait") && job?.status != "completed") OutlinedButton({ ask = true }, Modifier.fillMaxWidth().padding(bottom = 14.dp).height(52.dp)) { Text("Hủy", color = Bad) }
        if ((job?.state == "bad" && job.real.isEmpty()) || job?.state == "cancel") Button({ state.act("Đã gửi chạy lại") { state.api.post("/api/jobs/$id/retry") } }, Modifier.fillMaxWidth().padding(bottom = 14.dp).height(52.dp)) { Text("Thử lại") }
        if (job?.state == "ok" && job.kind != "delete" && film != null) Button({ state.open(Screen.Play(film.id)) }, Modifier.fillMaxWidth().padding(bottom = 14.dp).height(52.dp)) { Text("Xem phim") }
    }
    if (ask) Confirm("Hủy job này?", { ask = false }) { state.act("Đã gửi lệnh hủy") { state.api.post("/api/jobs/$id/cancel") } }
}

@Composable
private fun stageTint(state: String) = when (state) {
    "ok" -> MaterialTheme.colorScheme.tertiary; "run" -> MaterialTheme.colorScheme.primary; "bad" -> Bad
    else -> MaterialTheme.colorScheme.surfaceContainerHigh
}

@Composable
private fun Dot(stage: Stage, state: String) {
    Column(Modifier.width(72.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Box(Modifier.size(46.dp).clip(CircleShape).background(stageTint(state)), contentAlignment = Alignment.Center) {
            Icon(stage.icon, null, Modifier.size(20.dp), if (state == "wait") MaterialTheme.colorScheme.onSurfaceVariant else if (state == "ok") Color.Black else Color.White)
        }
        Text(stage.name, Modifier.padding(top = 6.dp), fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
private fun StageCard(stage: Stage, state: String, steps: List<Step>, open: Boolean, toggle: () -> Unit) {
    val frame = if (state == "bad") Modifier.border(1.5.dp, Bad, RoundedCornerShape(24.dp)) else Modifier
    Panel(Modifier.fillMaxWidth().then(frame), toggle) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(34.dp).clip(CircleShape).background(stageTint(state)), contentAlignment = Alignment.Center) {
                Icon(stage.icon, null, Modifier.size(17.dp), if (state == "wait") MaterialTheme.colorScheme.onSurfaceVariant else if (state == "ok") Color.Black else Color.White)
            }
            Spacer(Modifier.width(12.dp))
            Text(stage.name, Modifier.weight(1f), fontWeight = FontWeight.Bold)
            Muted(when (state) { "bad" -> "lỗi"; "run" -> "đang chạy"; "ok" -> duration(steps.sumOf { it.seconds ?: 0 }.toDouble()); else -> "chưa chạy" })
        }
        if (open) steps.filter { it.state != "wait" }.forEach {
            Row(Modifier.fillMaxWidth().padding(start = 12.dp, top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(7.dp).clip(CircleShape).background(stageTint(it.state)))
                Spacer(Modifier.width(12.dp))
                Text(it.name, Modifier.weight(1f), fontSize = 13.sp, color = if (it.state == "bad") Bad else Color.Unspecified)
                Muted(when (it.state) { "run" -> "…"; "bad" -> "không xong"; else -> it.seconds?.let { s -> "${s} giây" } ?: "" })
            }
        }
    }
}

@Composable
private fun Decision(state: AppState, job: Job, d: JSONObject) {
    Block("Cần quyết định") {
        if (d.text("error").isNotEmpty()) Text(d.text("error"), color = Bad) else {
            Muted("Không cắt nhanh được. Job đã dừng trước bước mã hóa và chưa deploy. File gốc được giữ 3 ngày.")
            d.optJSONArray("reasons").objects().forEach { Text("• ${it.text("detail").ifEmpty { it.text("code") }}", fontSize = 13.sp) }
            val est = d.optDouble("est_min", 0.0)
            if (est > 0) Muted("Mã hóa lại ước tính khoảng ${duration(est * 60)}")
            if (d.optBoolean("keep")) Button({ state.act("Đã gửi chạy tiếp từ file đã lưu") { state.api.post("/api/jobs/${job.id}/keep") } }) { Text("Giữ nguyên") }
            else Text("Không giữ nguyên được. Muốn mã hóa thì gửi lại link với \"Tự mã hóa\".", color = Warn, fontSize = 13.sp)
        }
    }
}

@Composable
private fun loop(millis: Int): Float {
    val t = rememberInfiniteTransition(label = "loop")
    val v by t.animateFloat(0f, 1f, infiniteRepeatable(tween(millis, easing = LinearEasing)), label = "v")
    return v
}

/** Nam châm (đường SVG của dashboard) hút các mảnh file. */
@Composable
fun MagnetAnimation() {
    val t = loop(2600)
    val body = remember { PathParser().parsePathString("M6 3v9a6 6 0 0 0 12 0V3h-4v9a2 2 0 0 1-4 0V3z").toPath() }
    val tips = remember { PathParser().parsePathString("M6 3h4v4H6zM14 3h4v4h-4z").toPath() }
    val colors = listOf(Color(0xFF5EEAD4), Color(0xFF60A5FA), Color(0xFFFBBF24), Color(0xFFC084FC), Color(0xFFF472B6))
    Canvas(Modifier.fillMaxWidth().height(240.dp)) {
        val c = center
        val max = size.minDimension / 2
        repeat(3) { k ->
            val q = (t + k / 3f) % 1f
            drawCircle(Color(0xFF2DD4BF).copy(alpha = q * .4f), max * (1f - .65f * q), c, style = Stroke(2f))
        }
        repeat(14) { i ->
            val q = (t + i * .137f) % 1f
            val angle = i * 2.399f + q
            val r = (1f - q * q) * (size.width / 2 - 20f) + 20f
            val at = Offset(c.x + cos(angle) * r, c.y + sin(angle) * r.coerceAtMost(max))
            val w = 26.dp.toPx() * (1f - .7f * q * q)
            rotate(q * 220f * (if (i % 2 == 0) 1 else -1), at) {
                drawRoundRect(colors[i % colors.size].copy(alpha = (q * 4).coerceAtMost(1f)), Offset(at.x - w / 2, at.y - w * .6f), Size(w, w * 1.2f), CornerRadius(w / 4))
            }
        }
        val unit = 90.dp.toPx() / 24f
        translate(c.x - 12 * unit + sin(t * 62f) * 3f, c.y - 12 * unit) {
            scale(unit, unit, Offset.Zero) {
                drawPath(body, Color(0xFFEF4444))
                drawPath(tips, Color(0xFFE5EDF5))
            }
        }
    }
}

/** Vòng mảnh: mỗi phần tải xong là một mảnh ghép vào, mảnh kế tiếp bay từ ngoài vào chỗ. */
@Composable
fun RingAnimation(percent: Int, modifier: Modifier = Modifier) {
    val t = loop(900)
    val n = 36
    val got = n * percent / 100
    val first = MaterialTheme.colorScheme.tertiary
    val second = MaterialTheme.colorScheme.primary
    val idle = MaterialTheme.colorScheme.surfaceVariant
    Box(modifier.size(250.dp), contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) {
            val piece = Size(12.dp.toPx(), 26.dp.toPx())
            val top = 20.dp.toPx()
            fun draw(i: Int, color: Color, out: Float) = rotate(i * 360f / n, center) {
                drawRoundRect(color, Offset(center.x - piece.width / 2, top - out), piece, CornerRadius(piece.width / 3))
            }
            for (i in 0 until n) draw(i, if (i >= got) idle else if (i < n / 3) first else second, 0f)
            if (got < n) repeat(3) { k ->
                val q = (t + k / 3f) % 1f
                draw((got + k).coerceAtMost(n - 1), second.copy(alpha = q), (1f - q) * top)
            }
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text("$percent%", fontSize = 48.sp, fontWeight = FontWeight.ExtraBold)
            Muted("ghép mảnh")
        }
    }
}
