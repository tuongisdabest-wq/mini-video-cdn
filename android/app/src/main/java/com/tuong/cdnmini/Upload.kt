package com.tuong.cdnmini

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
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
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.ForegroundInfo
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject
import java.io.FileInputStream
import java.io.IOException
import java.io.InputStream
import java.net.ConnectException
import java.net.HttpURLConnection
import java.net.SocketException
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException
import java.util.UUID
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLException

/** Mỗi phần phải dưới 100 MB (giới hạn một lần gửi của Cloudflare Free). */
private const val PART_MAX = 90_000_000L
private const val PART_MIN = 10_000_000L
private const val MAX_PARTS = 999
private const val CHANNEL = "upload"
private const val NOTE = 3
private const val WORK = "upload"

/** Phần nhỏ để đứt mạng mất ít; file lớn thì phần to dần, tối đa khoảng 100 phần một file. */
private fun partSizeFor(size: Long) = ((size + 99) / 100).coerceIn(PART_MIN, PART_MAX)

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
    require(size <= PART_MAX * MAX_PARTS) { "$name quá lớn" }
    return LocalVideo(uri, name, size)
}

/** Một file trong hàng đợi tải lên. [request] là thân gửi cho /api/upload/done. */
class Upload(val id: String, var uri: Uri, val name: String, val size: Long, val partSize: Long, val request: JSONObject) {
    var status by mutableStateOf("wait")   // wait, run, pause, error, login
    var sent by mutableLongStateOf(0L)
    var error by mutableStateOf("")        // với status "wait": lỗi lần trước, sẽ tự thử lại
    var speed by mutableLongStateOf(0L)    // byte mỗi giây
    val title: String get() = request.optString("title")
    val parts get() = ((size + partSize - 1) / partSize).toInt()
    val secret get() = request.optString("category") == "sensitive"
}

/** Mọi hàm và mọi thay đổi trạng thái ở đây chạy trên luồng giao diện. */
object Uploads {
    val items = mutableStateListOf<Upload>()
    private var loaded = false
    private val cleanup = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** Chỉ một lượt gửi tại một thời điểm, kể cả khi lượt cũ chưa dừng hẳn. */
    internal val lock = Mutex()
    internal var active = false
    /** File vừa lỗi trong lượt này: để lượt sau, không chặn các file khác. */
    internal val skipped = HashSet<String>()

    private fun prefs(c: Context) = c.getSharedPreferences("uploads", Context.MODE_PRIVATE)

    fun wifiOnly(c: Context) = prefs(c).getBoolean("wifi", false)
    /** Byte mỗi giây, 0 là không giới hạn. */
    fun limit(c: Context) = prefs(c).getLong("limit", 0L)

    fun setWifiOnly(c: Context, value: Boolean) {
        prefs(c).edit().putBoolean("wifi", value).apply()
        if (items.any { it.status == "wait" || it.status == "run" }) kick(c, restart = true)
    }

    fun setLimit(c: Context, value: Long) = prefs(c).edit().putLong("limit", value).apply()

    fun load(context: Context) {
        if (loaded) return
        loaded = true
        val list = runCatching { JSONArray(prefs(context).getString("items", "[]")) }.getOrDefault(JSONArray())
        list.objects().forEach { o ->
            // bản 1.27 không lưu cỡ phần (90 MB) và trạng thái: giữ tạm dừng, người dùng tự bấm tiếp
            val item = Upload(o.getString("id"), Uri.parse(o.getString("uri")), o.optString("name"), o.getLong("size"),
                o.optLong("part", PART_MAX), o.getJSONObject("request"))
            item.sent = o.optLong("sent")
            item.status = o.optString("status", "pause").let { if (it == "run") "wait" else it }
            item.error = o.optString("error")
            items.add(item)
        }
    }

    fun save(context: Context) {
        val list = arr(items.map {
            obj("id" to it.id, "uri" to it.uri.toString(), "name" to it.name, "size" to it.size, "part" to it.partSize,
                "sent" to it.sent, "status" to it.status, "error" to it.error, "request" to it.request)
        })
        prefs(context).edit().putString("items", list.toString()).apply()
    }

    /** [options]: kiểu, loại, chế độ... chung cho cả đợt; mỗi file thành một job. */
    fun add(context: Context, files: List<LocalVideo>, titles: List<String>, options: JSONObject) {
        load(context)
        files.forEachIndexed { i, f ->
            // chọn lại đúng file đang dở: tải tiếp mục cũ, không gửi lại từ đầu
            val old = items.firstOrNull {
                it.size == f.size && (it.uri == f.uri || it.name == f.name) && it.request.optString("category") == options.optString("category")
            }
            if (old != null) {
                old.uri = f.uri
                reset(old)
                return@forEachIndexed
            }
            val base = slug(options.optString("name").ifBlank { titles[i] }).ifEmpty { "video" }
            // 0001: mã ngẫu nhiên hoàn toàn "x" + 20 hex, app dựa vào dạng này để không nhắc tới phim ở ngoài
            val id = if (options.optString("category") == "sensitive") "x" + UUID.randomUUID().toString().replace("-", "").take(20)
                else "$base-${UUID.randomUUID().toString().take(6)}"
            val request = JSONObject(options.toString()).put("title", titles[i]).put("id", id)
            items.add(Upload(id, f.uri, f.name, f.size, partSizeFor(f.size), request))
        }
        save(context)
        kick(context)
    }

    private fun reset(item: Upload) {
        skipped.remove(item.id)
        if (item.status != "run") {
            item.error = ""
            item.status = "wait"
        }
    }

    fun resume(context: Context, item: Upload) {
        reset(item)
        save(context)
        kick(context)
    }

    fun pause(context: Context, item: Upload) {
        item.status = "pause"
        save(context)
    }

    /** Mở app hoặc mở tab Tải: thử lại ngay, không đợi tới lịch hẹn. */
    fun wake(context: Context) {
        load(context)
        var changed = false
        // đã đăng nhập lại thì các file kẹt vì hết phiên tự chạy tiếp
        if (Api(context.applicationContext).cookie.isNotEmpty())
            items.filter { it.status == "login" }.forEach { reset(it); changed = true }
        if (changed) save(context)
        if (!active && items.any { it.status == "wait" }) kick(context)
    }

    /** Giao việc cho hệ thống: chạy khi có mạng, kể cả sau khi app bị đóng hoặc máy khởi động lại. */
    private fun kick(context: Context, restart: Boolean = false) {
        val request = OneTimeWorkRequestBuilder<UploadWorker>()
            .setConstraints(Constraints.Builder()
                .setRequiredNetworkType(if (wifiOnly(context)) NetworkType.UNMETERED else NetworkType.CONNECTED).build())
            .setBackoffCriteria(BackoffPolicy.LINEAR, 30, TimeUnit.SECONDS)
            .build()
        val policy = if (restart || !active) ExistingWorkPolicy.REPLACE else ExistingWorkPolicy.KEEP
        WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(WORK, policy, request)
    }

    fun cancel(context: Context, item: Upload) {
        items.remove(item)
        save(context)
        val api = Api(context.applicationContext)
        cleanup.launch { runCatching { api.post("/api/upload/cancel", obj("id" to item.id)) } }
    }
}

private class Stopped : Exception()

/** Máy chủ hoặc GitHub trả lỗi tạm thời: thử lại được, và hiện đúng lời báo lỗi. */
private class ServerBusy(message: String) : IOException(message)

private fun InputStream.skipFully(count: Long) {
    var left = count
    while (left > 0) {
        val n = skip(left)
        if (n <= 0) throw IOException("Không đọc được file")
        left -= n
    }
}

private fun transient(e: Exception) = when (e) {
    is java.io.FileNotFoundException -> false
    is IOException -> true
    is ApiError -> e.code >= 500 || e.code == 409 || e.code == 429
    else -> false
}

private fun describe(e: Exception) = when (e) {
    is Unauthorized -> "Hết phiên, hãy đăng nhập lại"
    is SecurityException, is java.io.FileNotFoundException -> "Không đọc được file, hãy chọn lại"
    is ServerBusy, is ApiError -> e.message ?: "Máy chủ báo lỗi"
    is UnknownHostException, is ConnectException -> "Không kết nối được máy chủ"
    is SocketTimeoutException -> "Máy chủ không trả lời kịp"
    is SocketException, is SSLException -> "Đứt kết nối khi đang gửi"
    else -> "Lỗi gửi: ${e.message ?: e.javaClass.simpleName}"
}

/** Gửi lần lượt từng file, từng phần. Lỗi tạm thời thì hệ thống tự gọi lại sau. */
class UploadWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    private var foreground = false

    override suspend fun doWork(): Result = withContext(Dispatchers.Main) {
        Uploads.lock.withLock {
            Uploads.load(applicationContext)
            if (Uploads.items.none { it.status == "wait" }) return@withLock Result.success()
            Uploads.active = true
            Uploads.skipped.clear()
            // Không được phép chạy nổi (app đang ở nền) thì vẫn gửi được: phần nhỏ, bị ngắt thì lần sau gửi tiếp
            foreground = runCatching { setForeground(info("Đang tải file lên", 0)) }.isSuccess
            try {
                while (true) {
                    send(Uploads.items.firstOrNull { it.status == "wait" && it.id !in Uploads.skipped } ?: break)
                }
                if (Uploads.items.any { it.status == "wait" }) Result.retry() else Result.success()
            } finally {
                Uploads.active = false
            }
        }
    }

    private fun note(text: String, percent: Int): android.app.Notification {
        applicationContext.getSystemService(NotificationManager::class.java)
            .createNotificationChannel(NotificationChannel(CHANNEL, "Tải file lên", NotificationManager.IMPORTANCE_LOW))
        return NotificationCompat.Builder(applicationContext, CHANNEL)
            .setSmallIcon(R.drawable.ic_notify).setContentTitle(text).setOngoing(true).setOnlyAlertOnce(true)
            .setProgress(100, percent, false).build()
    }

    private fun info(text: String, percent: Int) = ForegroundInfo(NOTE, note(text, percent), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)

    private fun running(item: Upload) = item.status == "run" && item in Uploads.items

    /** Các phần máy chủ đã giữ; null nếu máy chủ đã nhận trọn file và tạo job rồi. */
    private suspend fun onServer(api: Api, item: Upload): Map<Int, Long>? {
        val status = api.get("/api/upload/status?id=${item.id}")
        if (status.optBoolean("done")) return null
        return status.optJSONArray("parts").objects().associate { it.getInt("n") to it.getLong("size") }
    }

    private suspend fun send(item: Upload) {
        item.status = "run"
        item.error = ""
        item.speed = 0
        val api = Api(applicationContext)
        fun length(n: Int) = minOf(item.partSize, item.size - (n - 1) * item.partSize)
        try {
            var have = onServer(api, item)
            if (have != null) {
                var done = (1..item.parts).filter { have?.get(it) == length(it) }.sumOf { length(it) }
                item.sent = done
                for (n in 1..item.parts) {
                    if (have?.get(n) == length(n)) continue
                    var attempt = 0
                    while (true) {
                        if (!running(item)) throw Stopped()
                        try { part(api, item, n, length(n), done); break }
                        catch (e: IOException) {
                            currentCoroutineContext().ensureActive()
                            if (++attempt >= 3 || e is java.io.FileNotFoundException) throw e
                            item.sent = done
                            delay(attempt * 5000L)
                            // máy chủ có thể đã nhận phần này, chỉ mất câu trả lời: hỏi lại trước khi gửi lại
                            have = runCatching { onServer(api, item) ?: emptyMap() }.getOrDefault(have ?: emptyMap())
                            if (have?.get(n) == length(n)) break
                        }
                    }
                    done += length(n)
                    item.sent = done
                    Uploads.save(applicationContext)
                }
                if (!running(item)) throw Stopped()
                api.post("/api/upload/done", JSONObject(item.request.toString()).put("parts", item.parts).put("size", item.size))
            }
            Uploads.items.remove(item)
        } catch (e: Stopped) {
            // người dùng tạm dừng hoặc hủy
        } catch (e: CancellationException) {
            // hệ thống ngắt (mất mạng, hết giờ): để "chờ", sẽ được gọi lại
            if (item.status == "run") item.status = "wait"
            Uploads.save(applicationContext)
            throw e
        } catch (e: Exception) {
            if (item.status == "run") {
                item.error = describe(e)
                item.status = when {
                    e is Unauthorized -> "login"
                    transient(e) -> "wait".also { Uploads.skipped.add(item.id) }
                    else -> "error"
                }
            }
        }
        Uploads.save(applicationContext)
    }

    private suspend fun part(api: Api, item: Upload, n: Int, length: Long, before: Long) = withContext(Dispatchers.IO) {
        val c = URL("${api.base}/api/upload/part?id=${item.id}&n=$n").openConnection() as HttpURLConnection
        // bị ngắt khi đang kẹt trong lệnh ghi mạng thì đóng kết nối để thoát ra
        val watcher = launch { try { awaitCancellation() } finally { c.disconnect() } }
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
            open(item.uri, (n - 1) * item.partSize).use { input ->
                c.outputStream.use { out ->
                    val buffer = ByteArray(64 * 1024)
                    var left = length
                    var shown = System.currentTimeMillis()
                    var counted = 0L
                    // giới hạn tốc độ tính theo từng đoạn, đổi trong Cài đặt là có tác dụng ngay
                    var mark = System.currentTimeMillis()
                    var since = 0L
                    var limit = Uploads.limit(applicationContext)
                    while (left > 0) {
                        ensureActive()
                        if (!running(item)) throw Stopped()
                        val read = input.read(buffer, 0, minOf(left, buffer.size.toLong()).toInt())
                        if (read < 0) throw IllegalStateException("File đã thay đổi, hãy chọn lại")
                        out.write(buffer, 0, read)
                        left -= read
                        counted += read
                        since += read
                        if (limit > 0) {
                            val wait = since * 1000 / limit - (System.currentTimeMillis() - mark)
                            if (wait > 0) delay(wait)
                        }
                        val now = System.currentTimeMillis()
                        if (now - shown >= 1000) {
                            item.speed = counted * 1000 / (now - shown)
                            item.sent = before + length - left
                            if (foreground) applicationContext.getSystemService(NotificationManager::class.java)
                                .notify(NOTE, note(if (item.secret) "Đang tải file lên" else item.title, (item.sent * 100 / item.size).toInt()))
                            shown = now
                            counted = 0
                            val next = Uploads.limit(applicationContext)
                            if (next != limit) { limit = next; mark = now; since = 0 }
                        }
                    }
                }
            }
            val code = c.responseCode
            if (code !in 200..299) {
                val text = c.errorStream?.bufferedReader()?.use { it.readText() } ?: ""
                val message = runCatching { JSONObject(text).optString("error") }.getOrNull()?.ifEmpty { null } ?: "Máy chủ báo lỗi $code"
                if (code == 401) throw Unauthorized(message)
                if (code >= 500 || code == 429) throw ServerBusy(message)
                throw ApiError(message, code = code)
            }
        } finally {
            watcher.cancel()
            c.disconnect()
        }
    }

    private fun open(uri: Uri, offset: Long): InputStream {
        val resolver = applicationContext.contentResolver
        val fd = resolver.openFileDescriptor(uri, "r") ?: throw IllegalStateException("Không mở được file")
        val seek = android.os.ParcelFileDescriptor.AutoCloseInputStream(fd)
        if (runCatching { seek.channel.position(offset) }.isSuccess) return seek
        seek.close()   // nguồn không tua được (đám mây): đọc bỏ tới đúng chỗ
        val stream = resolver.openInputStream(uri) ?: throw IllegalStateException("Không mở được file")
        stream.skipFully(offset)
        return stream
    }
}

/** Thẻ một file đang tải lên, nằm đầu tab Tải. */
@Composable
fun UploadCard(item: Upload) {
    val context = androidx.compose.ui.platform.LocalContext.current
    val part = (item.sent.toFloat() / item.size).coerceIn(0f, 1f)
    val stopped = item.status == "pause" || item.status == "error" || item.status == "login"
    Panel(Modifier.fillMaxWidth()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Picture("", "", "", item.title, Modifier.size(46.dp, 62.dp))
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(item.title, fontSize = 14.sp, fontWeight = FontWeight.Bold, maxLines = 2)
                Text(
                    when (item.status) {
                        "run" -> "Đang tải từ máy"
                        "wait" -> if (item.error.isNotEmpty()) "${item.error}. Sẽ tự thử lại"
                            else if (Uploads.wifiOnly(context)) "Đang chờ (chỉ gửi qua Wi-Fi)" else "Đang chờ tải lên"
                        "pause" -> "Tạm dừng"
                        else -> item.error
                    },
                    color = MaterialTheme.colorScheme.primary, fontSize = 12.5.sp,
                )
                val left = if (item.status == "run" && item.speed > 0) " · ${size(item.speed)}/s · còn ${((item.size - item.sent) / item.speed / 60) + 1} phút" else ""
                Muted("${size(item.sent)} / ${size(item.size)}$left")
            }
            if (item.status == "run") Text("${(part * 100).toInt()}%", color = MaterialTheme.colorScheme.tertiary, fontSize = 21.sp, fontWeight = FontWeight.ExtraBold)
        }
        if (item.sent > 0 || item.status == "run") FilmStrip(part, Modifier.padding(top = 12.dp), running = item.status == "run")
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
            TextButton({ Uploads.cancel(context, item) }) { Text("Hủy", color = MaterialTheme.colorScheme.onSurfaceVariant) }
            if (stopped) Button({ Uploads.resume(context, item) }) { Text("Tải tiếp") }
            else {
                if (item.status == "wait" && item.error.isNotEmpty()) TextButton({ Uploads.resume(context, item) }) { Text("Thử ngay") }
                TextButton({ Uploads.pause(context, item) }) { Text("Tạm dừng") }
            }
        }
    }
}
