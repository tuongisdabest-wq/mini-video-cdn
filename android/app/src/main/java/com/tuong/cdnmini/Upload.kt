package com.tuong.cdnmini

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.IBinder
import android.os.PowerManager
import android.provider.OpenableColumns
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.*
import org.json.JSONArray
import org.json.JSONObject
import java.io.FileInputStream
import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID

/** Mỗi phần phải dưới 100 MB (giới hạn một lần gửi của Cloudflare Free). */
private const val PART = 90_000_000L
private const val MAX_PARTS = 999
private const val CHANNEL = "upload"
private const val NOTE = 3

/** Video đã chọn trong máy, chưa gửi. */
class LocalVideo(val uri: Uri, val name: String, val size: Long)

fun localVideo(context: Context, uri: Uri): LocalVideo {
    // giữ quyền đọc để còn tải tiếp sau khi app bị đóng
    runCatching { context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
    var name = "video"
    var size = 0L
    context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use {
        if (it.moveToFirst()) { name = it.getString(0) ?: name; size = it.getLong(1) }
    }
    require(size > 0) { "$name: không đọc được dung lượng" }
    require(size <= PART * MAX_PARTS) { "$name quá lớn" }
    return LocalVideo(uri, name, size)
}

/** Một file trong hàng đợi tải lên. [request] là thân gửi cho /api/upload/done. */
class Upload(val id: String, val uri: Uri, val size: Long, val request: JSONObject) {
    var status by mutableStateOf("wait")   // wait, run, pause, error
    var sent by mutableLongStateOf(0L)
    var error by mutableStateOf("")
    var speed by mutableLongStateOf(0L)    // byte mỗi giây
    val title: String get() = request.optString("title")
    val parts get() = ((size + PART - 1) / PART).toInt()
    val secret get() = request.optString("category") == "sensitive"
}

object Uploads {
    val items = mutableStateListOf<Upload>()
    private var loaded = false
    private val cleanup = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    private fun prefs(c: Context) = c.getSharedPreferences("uploads", Context.MODE_PRIVATE)

    fun load(context: Context) {
        if (loaded) return
        loaded = true
        val list = runCatching { JSONArray(prefs(context).getString("items", "[]")) }.getOrDefault(JSONArray())
        list.objects().forEach { o ->
            val item = Upload(o.getString("id"), Uri.parse(o.getString("uri")), o.getLong("size"), o.getJSONObject("request"))
            item.sent = o.optLong("sent")
            // app bị tắt giữa chừng: chờ người dùng bấm Tải tiếp
            item.status = "pause"
            items.add(item)
        }
    }

    fun save(context: Context) {
        val list = arr(items.map { obj("id" to it.id, "uri" to it.uri.toString(), "size" to it.size, "sent" to it.sent, "request" to it.request) })
        prefs(context).edit().putString("items", list.toString()).apply()
    }

    /** [options]: kiểu, loại, chế độ... chung cho cả đợt; mỗi file thành một job. */
    fun add(context: Context, files: List<LocalVideo>, titles: List<String>, options: JSONObject) {
        load(context)
        files.forEachIndexed { i, f ->
            val base = slug(options.optString("name").ifBlank { titles[i] }).ifEmpty { "video" }
            // 0001: mã ngẫu nhiên hoàn toàn "x" + 20 hex, app dựa vào dạng này để không nhắc tới phim ở ngoài
            val id = if (options.optString("category") == "sensitive") "x" + UUID.randomUUID().toString().replace("-", "").take(20)
                else "$base-${UUID.randomUUID().toString().take(6)}"
            val request = JSONObject(options.toString()).put("title", titles[i]).put("id", id)
            items.add(Upload(id, f.uri, f.size, request))
        }
        save(context)
        start(context)
    }

    fun start(context: Context) = ContextCompat.startForegroundService(context, Intent(context, UploadService::class.java))

    fun resume(context: Context, item: Upload) {
        item.error = ""
        item.status = "wait"
        start(context)
    }

    fun cancel(context: Context, item: Upload) {
        items.remove(item)
        save(context)
        val api = Api(context.applicationContext)
        cleanup.launch { runCatching { api.post("/api/upload/cancel", obj("id" to item.id)) } }
    }
}

private class Stopped : Exception()

private fun InputStream.skipFully(count: Long) {
    var left = count
    while (left > 0) {
        val n = skip(left)
        if (n <= 0) throw IOException("Không đọc được file")
        left -= n
    }
}

/** Gửi lần lượt từng file, từng phần; chạy nền cả khi tắt màn hình. */
class UploadService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var loop: kotlinx.coroutines.Job? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        getSystemService(NotificationManager::class.java)
            .createNotificationChannel(NotificationChannel(CHANNEL, "Tải file lên", NotificationManager.IMPORTANCE_LOW))
        val started = runCatching {
            ServiceCompat.startForeground(this, NOTE, note("Đang tải file lên", 0), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        }.isSuccess
        if (!started) {
            Uploads.items.filter { it.status == "wait" }.forEach { it.status = "pause" }
            stopSelf(); return START_NOT_STICKY
        }
        Uploads.load(this)
        if (loop?.isActive != true) loop = scope.launch {
            val lock = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "cdnmini:upload")
            lock.acquire(6 * 60 * 60 * 1000L)
            try {
                while (true) send(Uploads.items.firstOrNull { it.status == "wait" } ?: break)
            } finally {
                if (lock.isHeld) lock.release()
                stopSelf()
            }
        }
        return START_NOT_STICKY
    }

    private fun note(text: String, percent: Int) = NotificationCompat.Builder(this, CHANNEL)
        .setSmallIcon(R.drawable.ic_notify).setContentTitle(text).setOngoing(true).setOnlyAlertOnce(true)
        .setProgress(100, percent, false).build()

    private fun running(item: Upload) = item.status == "run" && item in Uploads.items

    private suspend fun send(item: Upload) {
        item.status = "run"
        item.error = ""
        val api = Api(applicationContext)
        try {
            val have = api.get("/api/upload/status?id=${item.id}").optJSONArray("parts").objects()
                .associate { it.getInt("n") to it.getLong("size") }
            fun length(n: Int) = minOf(PART, item.size - (n - 1) * PART)
            var done = (1..item.parts).filter { have[it] == length(it) }.sumOf { length(it) }
            item.sent = done
            for (n in 1..item.parts) {
                if (have[n] == length(n)) continue
                if (!running(item)) throw Stopped()
                var attempt = 0
                while (true) {
                    try { part(api, item, n, length(n), done); break }
                    catch (e: IOException) {
                        if (++attempt >= 4) throw e
                        delay(attempt * 3000L)
                        if (!running(item)) throw Stopped()
                    }
                }
                done += length(n)
                item.sent = done
                Uploads.save(this)
            }
            if (!running(item)) throw Stopped()
            api.post("/api/upload/done", JSONObject(item.request.toString()).put("parts", item.parts).put("size", item.size))
            Uploads.items.remove(item)
        } catch (e: Stopped) {
            // người dùng tạm dừng hoặc hủy
        } catch (e: CancellationException) {
            if (item.status == "run") item.status = "pause"
            throw e
        } catch (e: Exception) {
            if (item.status == "run") {
                item.status = "error"
                item.error = when (e) {
                    is Unauthorized -> "Hết phiên, hãy đăng nhập lại"
                    is ApiError -> e.message ?: "Máy chủ báo lỗi"
                    is SecurityException, is java.io.FileNotFoundException -> "Không đọc được file, hãy chọn lại"
                    is IllegalStateException -> e.message ?: "Lỗi đọc file"
                    else -> "Mất mạng, đã lưu tiến độ"
                }
            }
        }
        Uploads.save(this)
    }

    private suspend fun part(api: Api, item: Upload, n: Int, length: Long, before: Long) = withContext(Dispatchers.IO) {
        val c = URL("${api.base}/api/upload/part?id=${item.id}&n=$n").openConnection() as HttpURLConnection
        try {
            c.connectTimeout = 15_000
            c.readTimeout = 300_000
            c.instanceFollowRedirects = false
            c.requestMethod = "POST"
            c.doOutput = true
            c.setRequestProperty("Cookie", api.cookie)
            c.setRequestProperty("Origin", api.base)
            c.setRequestProperty("Content-Type", "application/octet-stream")
            c.setFixedLengthStreamingMode(length)
            open(item.uri, (n - 1) * PART).use { input ->
                c.outputStream.use { out ->
                    val buffer = ByteArray(256 * 1024)
                    var left = length
                    var shown = System.currentTimeMillis()
                    var counted = 0L
                    while (left > 0) {
                        if (!running(item)) throw Stopped()
                        val read = input.read(buffer, 0, minOf(left, buffer.size.toLong()).toInt())
                        if (read < 0) throw IllegalStateException("File đã thay đổi, hãy chọn lại")
                        out.write(buffer, 0, read)
                        left -= read
                        counted += read
                        val now = System.currentTimeMillis()
                        if (now - shown >= 1000) {
                            item.speed = counted * 1000 / (now - shown)
                            item.sent = before + length - left
                            getSystemService(NotificationManager::class.java)
                                .notify(NOTE, note(if (item.secret) "Đang tải file lên" else item.title, (item.sent * 100 / item.size).toInt()))
                            shown = now
                            counted = 0
                        }
                    }
                }
            }
            val code = c.responseCode
            if (code !in 200..299) {
                val text = c.errorStream?.bufferedReader()?.use { it.readText() } ?: ""
                val message = runCatching { JSONObject(text).optString("error") }.getOrNull()?.ifEmpty { null } ?: "Lỗi $code"
                if (code == 401) throw Unauthorized(message)
                // lỗi phía máy chủ tạm thời thì thử lại
                if (code >= 500) throw IOException(message)
                throw ApiError(message)
            }
        } finally {
            c.disconnect()
        }
    }

    private fun open(uri: Uri, offset: Long): InputStream {
        val fd = contentResolver.openFileDescriptor(uri, "r") ?: throw IllegalStateException("Không mở được file")
        val seek = android.os.ParcelFileDescriptor.AutoCloseInputStream(fd)
        if (runCatching { seek.channel.position(offset) }.isSuccess) return seek
        seek.close()   // nguồn không tua được (đám mây): đọc bỏ tới đúng chỗ
        val stream = contentResolver.openInputStream(uri) ?: throw IllegalStateException("Không mở được file")
        stream.skipFully(offset)
        return stream
    }

    // Android 15 giới hạn thời gian dịch vụ dataSync: hết giờ thì tạm dừng, bấm Tải tiếp
    override fun onTimeout(startId: Int, fgsType: Int) {
        Uploads.items.filter { it.status == "run" || it.status == "wait" }.forEach { it.status = "pause" }
        stopSelf()
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }
}

/** Thẻ một file đang tải lên, nằm đầu tab Tải. */
@Composable
fun UploadCard(item: Upload) {
    val context = androidx.compose.ui.platform.LocalContext.current
    val part = (item.sent.toFloat() / item.size).coerceIn(0f, 1f)
    val stopped = item.status == "pause" || item.status == "error"
    Panel(Modifier.fillMaxWidth()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Picture("", "", "", item.title, Modifier.size(46.dp, 62.dp))
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(item.title, fontSize = 14.sp, fontWeight = FontWeight.Bold, maxLines = 2)
                Text(
                    when (item.status) { "run" -> "Đang tải từ máy"; "wait" -> "Đang chờ tải lên"; "pause" -> "Tạm dừng"; else -> item.error },
                    color = MaterialTheme.colorScheme.primary, fontSize = 12.5.sp,
                )
                val left = if (item.status == "run" && item.speed > 0) " · còn ${((item.size - item.sent) / item.speed / 60) + 1} phút" else ""
                Muted("${size(item.sent)} / ${size(item.size)}$left")
            }
            if (item.status == "run") Text("${(part * 100).toInt()}%", color = MaterialTheme.colorScheme.tertiary, fontSize = 21.sp, fontWeight = FontWeight.ExtraBold)
        }
        if (item.sent > 0 || item.status == "run") FilmStrip(part, Modifier.padding(top = 12.dp), running = item.status == "run")
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
            TextButton({ Uploads.cancel(context, item) }) { Text("Hủy", color = MaterialTheme.colorScheme.onSurfaceVariant) }
            if (stopped) Button({ Uploads.resume(context, item) }) { Text("Tải tiếp") }
            else TextButton({ item.status = "pause" }) { Text("Tạm dừng") }
        }
    }
}
