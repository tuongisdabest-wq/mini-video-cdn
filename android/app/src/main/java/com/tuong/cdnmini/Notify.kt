package com.tuong.cdnmini

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Mã video của phim 0001 do máy chủ sinh ngẫu nhiên: "x" + 20 ký tự hex. */
private val SECRET_ID = Regex("^x[0-9a-f]{20}$")
val Job.secretId get() = SECRET_ID.matches(videoId)
val Job.active get() = state == "run" || state == "wait"

private const val PROGRESS = "progress"
private const val RESULT = "result"
private const val ONGOING = 1

private fun channels(context: Context) {
    if (Build.VERSION.SDK_INT < 26) return
    val manager = context.getSystemService(NotificationManager::class.java)
    manager.createNotificationChannel(NotificationChannel(PROGRESS, "Đang xử lý", NotificationManager.IMPORTANCE_LOW))
    manager.createNotificationChannel(NotificationChannel(RESULT, "Phim đã xong hoặc lỗi", NotificationManager.IMPORTANCE_HIGH))
}

private fun allowed(context: Context) = Build.VERSION.SDK_INT < 33 ||
    context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

private fun openApp(context: Context, request: Int, job: Long): PendingIntent = PendingIntent.getActivity(
    context, request, Intent(context, MainActivity::class.java).putExtra("job", job)
        .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
)

/**
 * Theo dõi job phim thường khi app đã thoát và báo khi xong hoặc lỗi.
 * Phim 0001 không bao giờ được theo dõi, nên không có thông báo nào nhắc tới nó.
 */
class WatchService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var looping = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        channels(this)
        val started = runCatching {
            ServiceCompat.startForeground(
                this, ONGOING, ongoing("Đang xử lý phim"),
                if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC else 0,
            )
        }.isSuccess
        if (!started) { stopSelf(); return START_NOT_STICKY }
        if (!looping) { looping = true; scope.launch { follow(); stopSelf() } }
        return START_STICKY
    }

    private fun ongoing(text: String) = NotificationCompat.Builder(this, PROGRESS)
        .setSmallIcon(R.drawable.ic_notify).setContentTitle(text).setOngoing(true).setContentIntent(openApp(this, 0, 0)).build()

    private suspend fun follow() {
        val api = Api(applicationContext)
        val prefs = getSharedPreferences("notify", Context.MODE_PRIVATE)
        var failures = 0
        var empty = 0
        while (api.cookie.isNotEmpty() && failures < 30) {
            try {
                val drafts = runCatching { draftIds(api) }.getOrDefault(emptyMap())
                val jobs = link(api.getArray("/api/jobs").objects().map { parseJob(it).cached(api.store) }, drafts)
                val watched = prefs.getStringSet("ids", emptySet()).orEmpty().toMutableSet()
                jobs.filter { it.active && !it.secretId }.forEach { watched.add(it.id.toString()) }
                // job dịch đã được job deploy thay thế thì thôi theo dõi
                if (jobs.isNotEmpty()) watched.retainAll(jobs.mapTo(HashSet()) { it.id.toString() })
                val done = jobs.filter { !it.active && it.id.toString() in watched }
                if (done.isNotEmpty()) {
                    // phim chuyển sang 0001 sau này vẫn giữ mã cũ: phải hỏi thư viện; không hỏi được thì chưa báo
                    val library = api.get("/api/library").optJSONObject("videos").entries()
                    rememberNames(api.store, library.map { parseFilm(it.first, it.second) })
                    val secret = api.store.getStringSet("secret", emptySet()).orEmpty()
                    done.forEach { job ->
                        // kiểm kết quả thật trước khi báo; lỗi mạng thì giữ lại để hỏi lần sau
                        val checked = verify(api, job)
                        if (!job.secretId && job.videoId !in secret) announce(api, checked)
                        watched.remove(job.id.toString())
                    }
                }
                prefs.edit().putStringSet("ids", watched).apply()
                failures = 0
                // lệnh vừa gửi có thể chưa hiện trong danh sách: hỏi thêm vài lần rồi mới nghỉ
                if (watched.isEmpty()) { if (++empty > 4) return } else empty = 0
                val running = jobs.count { it.id.toString() in watched }
                if (allowed(this)) getSystemService(NotificationManager::class.java).notify(ONGOING, ongoing("Đang xử lý $running phim"))
            } catch (e: CancellationException) {
                throw e
            } catch (e: Unauthorized) {
                return
            } catch (e: Exception) {
                failures++
            }
            delay(20_000)
        }
    }

    private suspend fun announce(api: Api, job: Job) {
        if (job.state == "cancel" || !allowed(this)) return
        val name = jobName(api.store, job)
        val title = "${statusText(job)}: $name"
        val step = if (job.state == "bad" && job.real.isEmpty()) failedStep(api, job) else ""
        val text = if (step.isNotEmpty()) "Lỗi ở bước: $step" else if (job.state == "ok") "Chạm để xem" else "Chạm để mở"
        val note = NotificationCompat.Builder(this, RESULT).setSmallIcon(R.drawable.ic_notify).setContentTitle(title)
            .setContentText(text).setStyle(NotificationCompat.BigTextStyle().bigText("$title\n$text")).setAutoCancel(true)
            .setContentIntent(openApp(this, job.id.toInt(), job.id)).build()
        getSystemService(NotificationManager::class.java).notify(job.id.toString(), 2, note)
    }

    // Android 15 giới hạn thời gian dịch vụ kiểu dataSync: hết giờ thì dừng cho êm
    override fun onTimeout(startId: Int, fgsType: Int) = stopSelf()

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        /** Gọi khi app đang mở và thấy còn job phim thường đang chạy. */
        fun start(context: Context) {
            if (!allowed(context)) return
            runCatching { androidx.core.content.ContextCompat.startForegroundService(context, Intent(context, WatchService::class.java)) }
        }
    }
}
