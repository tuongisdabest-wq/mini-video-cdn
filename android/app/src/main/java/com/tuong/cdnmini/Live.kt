package com.tuong.cdnmini

import androidx.compose.runtime.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.suspendCancellableCoroutine
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.time.Instant
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.math.roundToInt

private val socketClient by lazy { OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS).build() }

/** Nghe /api/ws của dashboard; đứt thì nối lại sau 3 giây. Hỏi định kỳ cũ vẫn chạy làm dự phòng. */
suspend fun listenProgress(state: AppState) {
    while (true) {
        val request = runCatching {
            Request.Builder().url(state.api.base + "/api/ws").header("Cookie", state.api.cookie).header("Origin", state.api.base).build()
        }.getOrNull() ?: return
        suspendCancellableCoroutine<Unit> { done ->
            val socket = socketClient.newWebSocket(request, object : WebSocketListener() {
                override fun onMessage(webSocket: WebSocket, text: String) {
                    val next = runCatching { JSONObject(text).entries().toMap() }.getOrNull() ?: return
                    state.scope.launchProgress(state, next)
                }
                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { webSocket.close(1000, null) }
                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { if (done.isActive) done.resume(Unit) }
                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) { if (done.isActive) done.resume(Unit) }
            })
            done.invokeOnCancellation { socket.cancel() }
        }
        delay(3000)
    }
}

/** Đồng hồ nhảy mỗi giây cho các số đếm. */
@Composable
fun rememberNow(): Long {
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { now = System.currentTimeMillis(); delay(1000) } }
    return now
}

class Live(val percent: Int, val line: String, val left: String, val stale: Boolean)

fun clockText(seconds: Long) = if (seconds >= 3600) String.format(vi, "%d:%02d:%02d", seconds / 3600, seconds % 3600 / 60, seconds % 60)
    else String.format(vi, "%d:%02d", seconds / 60, seconds % 60)

/**
 * Tiến độ tại thời điểm [now]. Chỉ bước tải có số thật (dung lượng, tốc độ) nên mới ước tính giữa hai lần nhận;
 * bước khác hiện số bước và thời gian đã chạy. Đang chạy thì không bao giờ báo 100%.
 */
fun live(state: AppState, job: Job, now: Long): Live {
    val p = state.progress[job.videoId]?.takeIf { job.kind == "add" }
    val download = p != null && p.text("stage") == "download" && (p.text("src") != "fetch" || job.step.isEmpty() || job.step.contains("Tải video", true))
    val step = job.step.ifEmpty { "Chuẩn bị" }
    val steps = if (job.total > 0) (100.0 * job.done / job.total).roundToInt().coerceIn(0, 99) else 0
    if (!download) {
        val ran = runCatching { (now - Instant.parse(job.started).toEpochMilli()) / 1000 }.getOrNull()
        return Live(steps, step, ran?.takeIf { it >= 0 }?.let { "đã chạy ${clockText(it)}" } ?: "", false)
    }
    val total = p!!.optDouble("total", 0.0)
    val base = p.optDouble("done", 0.0)
    val speed = p.optDouble("speed", 0.0)
    val age = ((now - (state.progressAt[job.videoId] ?: now)) / 1000.0).coerceAtLeast(0.0)
    val stale = age > 10
    val estimate = base + speed * age.coerceAtMost(10.0)
    val done = if (total > 0) estimate.coerceAtMost(total) else estimate
    val percent = if (total > 0 && base <= total) (100 * done / total).toInt().coerceIn(0, 99) else steps
    val eta = p.optDouble("eta", 0.0).let { if (it > 0) it - age else if (speed > 0 && total > done) (total - done) / speed else 0.0 }
    val line = listOfNotNull(
        if (total > 0 && base <= total) "${size(done.toLong())} / ${size(total.toLong())}" else if (done > 0) "đã tải ${size(done.toLong())}" else null,
        if (speed > 0 && !stale) String.format(vi, "%.1f MB/s", speed / 1e6) else null,
    ).joinToString(" · ").ifEmpty { step }
    return Live(percent, line, if (stale) "mất tín hiệu, đang chờ" else if (eta > 0) "còn ~${clockText(eta.toLong().coerceAtLeast(1))}" else "", stale)
}
