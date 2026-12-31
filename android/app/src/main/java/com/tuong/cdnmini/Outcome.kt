package com.tuong.cdnmini

import android.content.SharedPreferences
import java.time.Instant

/*
 * GitHub báo "success" chưa chắc việc đã xong: job tải phim có thể dừng chờ chọn cách mã hóa,
 * job sửa sub có thể bỏ qua và giữ bản cũ. Nhìn vào từng bước để biết kết quả thật.
 */
private const val DECIDE = "Cần quyết định"
private const val PUSHED = "Đóng gói và đẩy lên kho tạm"
private const val PROVED = "Chứng minh phát được từ URL công khai"

val Job.needsCheck get() = status == "completed" && conclusion == "success" && (kind == "add" || kind == "sub")
private val Job.key get() = "r2:$id:$ended"   // chạy lại thì giờ kết thúc đổi, phải kiểm lại

fun Job.cached(store: SharedPreferences) = if (needsCheck) copy(real = store.getString(key, "") ?: "") else this

suspend fun verify(api: Api, job: Job): Job {
    if (!job.needsCheck || job.real.isNotEmpty()) return job
    val steps = api.get("/api/jobs/${job.id}").optJSONArray("steps").objects()
    fun done(name: String) = steps.any { it.text("name") == name && it.text("conclusion") == "success" }
    val real = when {
        job.kind == "add" && done(DECIDE) -> "stopped"
        job.kind == "sub" && !done(PUSHED) -> "skip"
        job.kind == "sub" && !done(PROVED) -> "undeployed"
        else -> "ok"
    }
    api.store.edit().putString(job.key, real).apply()
    return job.copy(real = real)
}

/** Mã các video đang có bản dịch chờ duyệt. Máy chủ cũ chưa có đường dẫn này thì coi như không có. */
suspend fun draftIds(api: Api): Map<String, Boolean> =   // mã video -> là sub gốc chưa dịch
    api.get("/api/drafts").optJSONArray("drafts").objects().associate { it.text("id") to it.optBoolean("raw") }

/**
 * Job dịch xong mới là một nửa: nối nó với job "sub" (đóng gói + deploy) chạy sau.
 * Đã có job sub thì ẩn job dịch, để mỗi video chỉ còn một dòng và một thông báo.
 */
fun link(jobs: List<Job>, drafts: Map<String, Boolean>): List<Job> = jobs.mapNotNull { job ->
    val same = { other: Job -> other.videoId == job.videoId && other.id != job.id }
    when {
        job.kind == "sub" -> job.copy(auto = jobs.any { same(it) && it.kind == "autosub" && it.at <= job.at } && drafts[job.videoId] != true)
        job.kind != "autosub" || job.status != "completed" || job.conclusion != "success" -> job
        jobs.any { same(it) && ((it.kind == "sub" && it.at >= job.at) || (it.kind == "autosub" && it.at > job.at)) } -> null
        job.videoId in drafts -> job.copy(real = if (drafts[job.videoId] == true) "source" else "review")
        recent(job.ended, 180) -> job.copy(real = "attaching")
        else -> job.copy(real = "closed")
    }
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
    if (job.videoId.isNotEmpty() && job.title != job.videoId) return pretty(job.title)
    return store.getString("n:${job.videoId}", null) ?: if (job.secretId) "Video 0001" else pretty(job.title)
}

fun action(kind: String) = when (kind) {
    "add" -> "Tải phim"; "sub" -> "Sửa phụ đề"; "autosub" -> "Tạo phụ đề"; "delete" -> "Xóa phim"; else -> "Cập nhật"
}

fun running(kind: String) = when (kind) {
    "add" -> "Đang tải"; "sub" -> "Đang sửa phụ đề"; "autosub" -> "Đang tạo phụ đề"; "delete" -> "Đang xóa phim"; else -> "Đang cập nhật"
}

/** Một dòng trạng thái đúng với loại job và kết quả thật. */
fun statusText(job: Job) = when {
    job.real == "review" -> "Đợi bạn duyệt phụ đề"
    job.real == "source" -> "Đã có sub gốc để tải"
    job.real == "attaching" -> "Đang lấy kết quả"
    job.real == "closed" -> "Đã dịch, chưa gắn vào video"
    job.real == "undeployed" -> "Chưa deploy, video vẫn giữ bản cũ"
    job.state == "ask" -> "Cần bạn chọn cách xử lý"
    job.real == "skip" -> "Sửa phụ đề không thành công, giữ bản cũ"
    job.real == "stopped" -> "Chưa đăng: job dừng chờ chọn cách mã hóa"
    job.state == "run" -> running(job.kind)
    job.state == "wait" -> "${action(job.kind)}: đang chờ"
    job.state == "cancel" -> "${action(job.kind)}: đã hủy"
    job.state == "bad" -> "${action(job.kind)} không thành công"
    else -> when (job.kind) { "add" -> "Đã tải xong"; "sub" -> if (job.auto) "Đã có phụ đề" else "Đã sửa phụ đề"; "autosub" -> "Đã dịch xong"; "delete" -> "Đã xóa"; else -> "Đã cập nhật" }
}
