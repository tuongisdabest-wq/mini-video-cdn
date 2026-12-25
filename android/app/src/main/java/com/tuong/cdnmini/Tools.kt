package com.tuong.cdnmini

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL

private class Fetched(val bytes: Long, val firstByteMs: Long, val totalMs: Long, val text: String) {
    val mbps get() = bytes * 8.0 / 1000 / (totalMs - firstByteMs).coerceAtLeast(1)
}

/** Tải từ site công khai (không gửi cookie), đo thời gian. */
private suspend fun measure(url: String, keep: Boolean = false): Fetched = withContext(Dispatchers.IO) {
    val start = System.nanoTime()
    val c = URL(url).openConnection() as HttpURLConnection
    try {
        c.connectTimeout = 15_000
        c.readTimeout = 20_000
        c.useCaches = false
        check(c.responseCode == 200) { "HTTP ${c.responseCode}" }
        val first = (System.nanoTime() - start) / 1_000_000
        val buffer = ByteArray(64 * 1024)
        val out = java.io.ByteArrayOutputStream()
        var bytes = 0L
        c.inputStream.use { input ->
            while (true) {
                val n = input.read(buffer)
                if (n < 0) break
                bytes += n
                if (keep) out.write(buffer, 0, n)
                check(bytes < 100_000_000) { "File quá lớn để đo" }
            }
        }
        Fetched(bytes, first, (System.nanoTime() - start) / 1_000_000, out.toString("UTF-8"))
    } finally {
        c.disconnect()
    }
}

private fun resolve(base: String, path: String) = URI(base).resolve(path.trim()).toString()
private fun lines(text: String) = text.lines().map { it.trim() }.filter { it.isNotEmpty() && !it.startsWith("#") }

@Composable
fun SpeedScreen(state: AppState) {
    val films = state.films.filter { it.category != "sensitive" && it.master.isNotEmpty() }
    var id by remember { mutableStateOf("") }
    var count by remember { mutableStateOf("6") }
    var running by remember { mutableStateOf(false) }
    val log = remember { mutableStateListOf<String>() }
    val scope = rememberCoroutineScope()
    val film = films.firstOrNull { it.id == id } ?: films.firstOrNull()

    fun run() {
        val f = film ?: return
        running = true
        log.clear()
        scope.launch {
            try {
                val pings = (1..5).map { measure(resolve(f.master, "/catalog/index.json")).firstByteMs }.sorted()
                log.add("Ping (byte đầu): giữa ${pings[2]} ms, chậm nhất ${pings[4]} ms")
                val master = measure(f.master, true)
                log.add("Master: ${master.totalMs} ms")
                val variants = lines(master.text)
                val declared = Regex("[:,]BANDWIDTH=(\\d+)").findAll(master.text).maxOfOrNull { it.groupValues[1].toLong() } ?: 0
                val mediaUrl = resolve(f.master, variants.firstOrNull() ?: error("Master không có rendition"))
                val media = measure(mediaUrl, true)
                val segments = lines(media.text).take(count.toInt())
                check(segments.isNotEmpty()) { "Playlist không có mảnh" }
                var bytes = 0L
                var ms = 0L
                segments.forEachIndexed { i, s ->
                    val r = measure(resolve(mediaUrl, s))
                    bytes += r.bytes
                    ms += r.totalMs - r.firstByteMs
                    log.add(String.format(vi, "Mảnh %d: %s, byte đầu %d ms, %.1f Mbps", i + 1, size(r.bytes), r.firstByteMs, r.mbps))
                }
                val mbps = bytes * 8.0 / 1000 / ms.coerceAtLeast(1)
                log.add(String.format(vi, "Trung bình: %.1f Mbps", mbps))
                if (declared > 0) log.add(String.format(vi, "Bitrate khai báo %.1f Mbps, dư địa %.1f lần%s", declared / 1e6, mbps * 1e6 / declared, if (mbps * 1e6 / declared < 1.5) " (dễ giật)" else ""))
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                log.add("Lỗi: ${e.message}")
            }
            running = false
        }
    }

    Page("Tốc độ CDN", state::back) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (film == null) Muted("Chưa có phim nào để đo.") else {
                Choice("Phim", films.take(30).associate { it.id to it.title.take(30) }, film.id) { id = it }
                Choice("Số mảnh", linkedMapOf("3" to "3", "6" to "6", "12" to "12"), count) { count = it }
                Button({ run() }, enabled = !running) { Text(if (running) "Đang đo…" else "Bắt đầu đo") }
                if (running) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (log.isNotEmpty()) Block("Kết quả") { log.forEach { Text(it, fontSize = 13.sp) } }
            }
        }
    }
}

class LabState {
    var url by mutableStateOf("")
    var clip by mutableStateOf("5")
    var cap by mutableStateOf("8")
    var modes by mutableStateOf("A,B")
    var req by mutableStateOf("")
    var result by mutableStateOf<JSONObject?>(null)
}

private val labRows = listOf(
    "id" to "Mã video", "segments" to "Số mảnh", "dur_min" to "Ngắn nhất (s)", "dur_max" to "Dài nhất (s)", "dur_avg" to "Trung bình (s)",
    "within_target_pct" to "% mảnh ~2s", "seg_kb_avg" to "KB/mảnh TB", "seg_kb_max" to "KB/mảnh max", "avg_mbps" to "Mbps TB",
    "p95_mbps" to "Mbps p95", "peak_mbps" to "Mbps đỉnh", "segs_over_cap_pct" to "% vượt trần", "total_mb" to "Tổng MB",
    "process_s" to "Xử lý (s)", "seek_ms_p50" to "Tua p50 (ms)", "no_keyframe_start" to "Mảnh thiếu keyframe", "decode_errors" to "Lỗi giải mã",
)

@Composable
fun LabScreen(state: AppState, lab: LabState) {
    LaunchedEffect(lab.req) {
        while (lab.req.isNotEmpty() && lab.result?.text("status") != "completed") {
            runCatching { state.api.get("/api/seglab?req=${lab.req}") }.onSuccess { lab.result = it }
            delay(8000)
        }
    }
    Page("HLS Lab", state::back) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Muted("Thử cắt mảnh 2 giây ở chỗ riêng, không đụng thư viện thật.")
            Field(lab.url, { lab.url = it }, "Link phim")
            Field(lab.clip, { lab.clip = it.filter(Char::isDigit) }, "Số phút đầu (0 = cả phim, tối đa 30)")
            Field(lab.cap, { lab.cap = it }, "Trần bitrate mỗi mảnh (Mbps)")
            Choice("Cách cắt", linkedMapOf("A,B" to "A và B", "A" to "A: copy", "B" to "B: encode"), lab.modes) { lab.modes = it }
            Button({
                state.act("Đã gửi. Lab đang chạy trên GitHub.") {
                    val d = state.api.post("/api/seglab", obj("url" to lab.url.trim(), "clip" to (lab.clip.toIntOrNull() ?: 5), "cap" to (lab.cap.toDoubleOrNull() ?: 8.0), "modes" to lab.modes))
                    lab.result = null
                    lab.req = d.getString("req")
                }
            }, enabled = lab.url.startsWith("http") && !state.busy) { Text("Chạy thử") }
            val res = lab.result
            if (lab.req.isNotEmpty() && res?.text("status") != "completed") { LinearProgressIndicator(Modifier.fillMaxWidth()); Muted("Đang chạy, thường mất vài phút.") }
            if (res != null && res.text("error").isNotEmpty()) Text(res.text("error"), color = Bad)
            res?.optJSONObject("report")?.let { report -> LabReport(report) }
        }
    }
}

@Composable
private fun LabReport(report: JSONObject) {
    report.optJSONObject("source")?.let { s ->
        Block("Nguồn") { s.keys().forEach { Info(it, s.opt(it).toString()) } }
    }
    val results = report.optJSONArray("results").objects()
    Block("So sánh") {
        Column(Modifier.horizontalScroll(rememberScrollState())) {
            val ok = results.filter { it.text("error").isEmpty() }
            Row { Text("Chỉ số", Modifier.width(150.dp)); ok.forEach { Text("Cách ${it.text("mode")}", Modifier.width(110.dp)) } }
            labRows.forEach { (key, name) -> Row { Text(name, Modifier.width(150.dp), fontSize = 12.sp); ok.forEach { Text(it.text(key), Modifier.width(110.dp), fontSize = 12.sp) } } }
        }
        results.filter { it.text("error").isNotEmpty() }.forEach { Text("Cách ${it.text("mode")} lỗi: ${it.text("error")}", color = Bad) }
    }
    Block("Kết luận sơ bộ") { report.optJSONArray("verdict").strings().forEach { Muted(it) } }
}
