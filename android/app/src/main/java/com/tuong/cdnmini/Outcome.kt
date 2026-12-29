package com.tuong.cdnmini

import android.content.SharedPreferences
import java.time.Instant

/*
 * GitHub báo "success" chưa chắc việc đã xong: job tải phim có thể dừng chờ chọn cách mã hóa,
 * job sửa sub có thể bỏ qua và giữ bản cũ. Nhìn vào từng bước để biết kết quả thật.
 */
private const val DECIDE = "Cần quyết định"
private const val PUSHED = "Đóng gói và đẩy lên kho tạm"

val Job.needsCheck get() = status == "completed" && conclusion == "success" && (kind == "add" || kind == "sub")
private val Job.key get() = "r:$id:$ended"   // chạy lại thì giờ kết thúc đổi, phải kiểm lại

fun Job.cached(store: SharedPreferences) = if (needsCheck) copy(real = store.getString(key, "") ?: "") else this

suspend fun verify(api: Api, job: Job): Job {
    if (!job.needsCheck || job.real.isNotEmpty()) return job
    val steps = api.get("/api/jobs/${job.id}").optJSONArray("steps").objects()
    fun done(name: String) = steps.any { it.text("name") == name && it.text("conclusion") == "success" }
    val real = when {
        job.kind == "add" && done(DECIDE) -> "stopped"
        job.kind == "sub" && !done(PUSHED) -> "skip"
        else -> "ok"
    }
    api.store.edit().putString(job.key, real).apply()
    return job.copy(real = real)
}

suspend fun failedStep(api: Api, job: Job): String = runCatching {
    api.get("/api/jobs/${job.id}").optJSONArray("steps").objects().firstOrNull { it.text("conclusion") == "failure" }?.text("name") ?: ""
}.getOrDefault("")

fun recent(time: String, seconds: Long) = runCatching { Instant.now().epochSecond - Instant.parse(time).epochSecond < seconds }.getOrDefault(false)

/** Nhớ tên phim để job xóa (phim không còn trong thư viện) vẫn hiện đúng tên; nhớ mã 0001 để không bao giờ lộ. */
fun rememberNames(store: SharedPreferences, films: List<Film>) {
    val edit = store.edit()
    val secret = HashSet(store.getStringSet("secret", emptySet()).orEmpty())
    for (f in films) {
        if (f.category == "sensitive") { secret.add(f.id); edit.remove("n:${f.id}"); continue }
        secret.remove(f.id)
        val name = f.group?.takeIf { it.type == "series" }?.let { "${it.name} tập ${f.episode}" } ?: displayName(f.title)
        if (store.getString("n:${f.id}", null) != name) edit.putString("n:${f.id}", name)
    }
    edit.putStringSet("secret", secret).apply()
}

fun jobName(store: SharedPreferences, job: Job): String {
    if (job.videoId.isNotEmpty() && job.title != job.videoId) return job.title
    return store.getString("n:${job.videoId}", null) ?: if (job.secretId) "Video 0001" else job.title
}

fun action(kind: String) = when (kind) {
    "add" -> "Tải phim"; "sub" -> "Sửa phụ đề"; "autosub" -> "Tạo phụ đề"; "delete" -> "Xóa phim"; else -> "Cập nhật"
}

fun running(kind: String) = when (kind) {
    "add" -> "Đang tải"; "sub" -> "Đang sửa phụ đề"; "autosub" -> "Đang tạo phụ đề"; "delete" -> "Đang xóa phim"; else -> "Đang cập nhật"
}

/** Một dòng trạng thái đúng với loại job và kết quả thật. */
fun statusText(job: Job) = when {
    job.state == "ask" -> "Cần bạn chọn cách xử lý"
    job.real == "skip" -> "Sửa phụ đề không thành công, giữ bản cũ"
    job.real == "stopped" -> "Chưa đăng: job dừng chờ chọn cách mã hóa"
    job.state == "run" -> running(job.kind)
    job.state == "wait" -> "${action(job.kind)}: đang chờ"
    job.state == "cancel" -> "${action(job.kind)}: đã hủy"
    job.state == "bad" -> "${action(job.kind)} không thành công"
    else -> when (job.kind) { "add" -> "Đã tải xong"; "sub" -> "Đã sửa phụ đề"; "autosub" -> "Đã tạo phụ đề, đang gắn vào video"; "delete" -> "Đã xóa"; else -> "Đã cập nhật" }
}
