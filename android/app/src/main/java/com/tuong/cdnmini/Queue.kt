package com.tuong.cdnmini

import androidx.compose.animation.core.*
import androidx.compose.foundation.clickable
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

@Composable
fun QueueTab(state: AppState) {
    var filter by remember { mutableStateOf("all") }
    LaunchedEffect(Unit) { while (true) { state.refreshProgress(); delay(3000) } }
    val list = state.jobs.filter { filter == "all" || it.state == filter || (filter == "bad" && it.state == "cancel") }
    val active = list.filter { it.state == "run" || it.state == "ask" || it.state == "wait" }.sortedBy { listOf("run", "ask", "wait").indexOf(it.state) }
    val past = list - active.toSet()
    Page("Đang tải") {
        Muted("${state.jobs.count { it.state == "run" }} đang chạy · ${state.jobs.count { it.state == "wait" }} đang chờ")
        Spacer(Modifier.height(8.dp))
        Chips(linkedMapOf("all" to "Tất cả", "run" to "Đang chạy", "wait" to "Đang chờ", "ask" to "Cần chọn", "bad" to "Lỗi", "ok" to "Xong"), filter) { filter = it }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp), contentPadding = PaddingValues(vertical = 12.dp)) {
            if (list.isEmpty()) item { Muted("Chưa có job nào.") }
            items(active, key = { it.id }) { job -> JobCard(state, job) }
            if (past.isNotEmpty()) item { H2("Đã xong", Modifier.padding(top = 10.dp)) }
            items(past, key = { it.id }) { job -> PastRow(state, job) }
        }
    }
}

@Composable
private fun Ring(part: Float, icon: ImageVector, color: Color) {
    val shown by animateFloatAsState(part, tween(800), label = "ring")
    Box(Modifier.size(50.dp), contentAlignment = Alignment.Center) {
        CircularProgressIndicator({ shown }, Modifier.fillMaxSize(), color = color, strokeWidth = 4.dp, trackColor = MaterialTheme.colorScheme.surfaceVariant, gapSize = 0.dp)
        Icon(icon, null, Modifier.size(20.dp), color)
    }
}

@Composable
private fun JobCard(state: AppState, job: Job) {
    val p = state.progress[job.videoId]
    val magnet = sourceKind(p) == "magnet"
    Panel(Modifier.fillMaxWidth(), { state.open(Screen.JobDetail(job.id)) }) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Ring(
                if (job.state == "run") percent(job, p) / 100f else 0f, if (magnet) Icons.magnet else Icons.down,
                if (job.state == "ask") Warn else if (magnet) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.tertiary,
            )
            Spacer(Modifier.width(13.dp))
            Column(Modifier.weight(1f)) {
                Text(job.title, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, maxLines = 2)
                Muted(when (job.state) {
                    "run" -> "${percent(job, p)}% · ${detailLine(job, p)}"
                    "ask" -> "Cần bạn chọn"
                    else -> "Đang chờ · ${ago(job.at)}"
                })
            }
            Icon(Icons.right, null, Modifier.size(18.dp), MaterialTheme.colorScheme.onSurfaceVariant)
        }
        val decision = job.decision
        if (decision != null && decision.text("error").isEmpty() && decision.optBoolean("keep")) {
            Button({ state.act("Đã gửi chạy tiếp từ file đã lưu") { state.api.post("/api/jobs/${job.id}/keep") } }, Modifier.fillMaxWidth().padding(top = 10.dp)) { Text("Giữ nguyên") }
        }
    }
}

@Composable
private fun PastRow(state: AppState, job: Job) {
    val film = state.film(job)
    Row(Modifier.fillMaxWidth().clickable { state.open(Screen.JobDetail(job.id)) }, verticalAlignment = Alignment.CenterVertically) {
        Thumb(state, film, job.title, Modifier.size(64.dp, 44.dp))
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(job.title, fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 2)
            Text("${STATE_NAMES[job.state]} · ${ago(job.at)}", color = if (job.state == "ok") MaterialTheme.colorScheme.onSurfaceVariant else stateColor(job.state), fontSize = 12.sp)
        }
        if (job.state == "bad" || job.state == "cancel") TextButton({ state.act("Đã gửi chạy lại") { state.api.post("/api/jobs/${job.id}/retry") } }) { Text("Thử lại") }
        else if (film != null) CircleButton(Icons.play, "Xem", 38.dp) { state.open(Screen.Play(film.id)) }
    }
}

private val stages = listOf(
    "Tải nguồn" to Regex("Tải video|Kiểm tra đầu vào|Ghép nguồn"),
    "Kiểm tra đĩa" to Regex("Dọn đĩa|quá tải"),
    "Cắt HLS" to Regex("Chuyển mã"),
    "Dựng và deploy" to Regex("Dựng site|Deploy|kho gói|Lưu tên|trang chính"),
    "Kiểm tra phát" to Regex("Chứng minh"),
    "Cần quyết định" to Regex("Cần quyết định|Lưu nguồn"),
)
private val clock = DateTimeFormatter.ofPattern("HH:mm:ss").withZone(ZoneId.systemDefault())

/** Màn chi tiết: hiệu ứng chỉ chạy khi đang mở màn này. */
@Composable
fun JobScreen(state: AppState, id: Long) {
    var detail by remember { mutableStateOf<JSONObject?>(null) }
    var error by remember { mutableStateOf("") }
    var ask by remember { mutableStateOf(false) }
    val job = state.jobs.firstOrNull { it.id == id }
    LaunchedEffect(id) {
        var tick = 0
        while (true) {
            if (tick % 4 == 0 && detail?.text("status") != "completed") {
                runCatching { state.api.get("/api/jobs/$id") }.onSuccess { detail = it; error = "" }.onFailure { error = it.message ?: "" }
            }
            state.refreshProgress()
            tick++
            delay(3000)
        }
    }
    Page(job?.title ?: "Job #$id", state::back) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
            val p = job?.let { state.progress[it.videoId] }
            if (job != null && job.state == "run") {
                val pc = percent(job, p)
                when (sourceKind(p).takeIf { p?.text("stage") != "done" }) {
                    "magnet" -> MagnetAnimation()
                    "hls" -> PiecesAnimation(pc)
                }
                Text("$pc%", Modifier.align(Alignment.CenterHorizontally), style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.ExtraBold)
                LinearProgressIndicator({ pc / 100f }, Modifier.fillMaxWidth())
                Muted(detailLine(job, p), Modifier.align(Alignment.CenterHorizontally))
            }
            job?.decision?.let { d -> Decision(state, job, d) }
            val d = detail
            if (d == null) { if (error.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth()) } else {
                val steps = d.optJSONArray("steps").objects().filter { it.text("conclusion") != "skipped" }
                Block("Các bước") {
                    stages.forEach { (name, re) ->
                        val ss = steps.filter { re.containsMatchIn(it.text("name")) }
                        if (ss.isNotEmpty()) {
                            val (text, st) = when {
                                ss.any { it.text("status") == "in_progress" } -> "đang chạy" to "run"
                                ss.any { it.text("conclusion") == "failure" } -> "lỗi" to "bad"
                                ss.all { it.text("status") == "completed" } -> "✓" to "ok"
                                else -> "chờ" to "cancel"
                            }
                            Info(name, text, stateColor(st))
                        }
                    }
                }
                Block("Nhật ký") {
                    steps.filter { it.text("started").isNotEmpty() && !Regex("^(Set up|Complete|Post )").containsMatchIn(it.text("name")) }.forEach {
                        val time = runCatching { clock.format(Instant.parse(it.text("started"))) }.getOrDefault("")
                        val mark = if (it.text("status") != "completed") "▸" else if (it.text("conclusion") == "success") "✓" else "✗"
                        Text("$time $mark ${it.text("name")}", fontFamily = FontFamily.Monospace, fontSize = 11.sp)
                    }
                }
                Block("Thông tin") {
                    Info("GitHub run", "#${d.optInt("run_number")}")
                    Info("Thời gian chạy", elapsed(d.text("started"), if (d.text("status") == "completed") d.text("ended") else ""))
                }
            }
            if (job?.state == "run" || job?.state == "wait") OutlinedButton({ ask = true }, Modifier.fillMaxWidth()) { Text("Hủy job") }
            if (job?.state == "bad" || job?.state == "cancel") Button({ state.act("Đã gửi chạy lại") { state.api.post("/api/jobs/$id/retry") } }, Modifier.fillMaxWidth()) { Text("Thử lại") }
        }
    }
    if (ask) Confirm("Hủy job này?", { ask = false }) { state.act("Đã gửi lệnh hủy") { state.api.post("/api/jobs/$id/cancel") } }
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

/** 48 ô tượng trưng cho tiến độ tải HLS: mảnh bay từ máy chủ xuống, đủ thì ghép thành một dải. */
@Composable
fun PiecesAnimation(percent: Int) {
    val t = loop(900)
    val merge by animateFloatAsState(if (percent >= 100) 1f else 0f, tween(1200), label = "merge")
    val n = 48
    val columns = 8
    val got = n * percent / 100
    Canvas(Modifier.fillMaxWidth().height(260.dp)) {
        val cell = size.width / columns
        val box = cell * .82f
        val top = 40.dp.toPx()
        val rowH = (size.height - top) / (n / columns)
        for (i in 0 until n) {
            val gx = i % columns * cell + (cell - box) / 2
            val gy = top + i / columns * rowH
            val w = box + (size.width / n + 1f - box) * merge
            val h = minOf(box, rowH * .85f)
            val x = gx + (i * size.width / n - gx) * merge
            val y = gy + (size.height / 2 - gy) * merge
            val color = Color.hsv(172f - i * .5f, .7f, .8f)
            if (i < got) drawRoundRect(color, Offset(x, y), Size(w, h), CornerRadius(12f * (1 - merge)))
            else drawRoundRect(Color(0x14FFFFFF), Offset(gx, gy), Size(box, h), CornerRadius(12f))
        }
        if (got < n) repeat(3) { k ->
            val i = (got + k).coerceAtMost(n - 1)
            val q = (t + k / 3f) % 1f
            val tx = i % columns * cell + (cell - box) / 2
            val ty = top + i / columns * rowH
            val sx = size.width / 2 - box / 2
            drawRoundRect(Color(0xFF60A5FA).copy(alpha = q), Offset(sx + (tx - sx) * q, ty * q), Size(box, minOf(box, rowH * .85f)), CornerRadius(12f))
        }
    }
}
