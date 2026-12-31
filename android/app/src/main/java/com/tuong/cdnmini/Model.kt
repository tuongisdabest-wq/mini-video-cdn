package com.tuong.cdnmini

import org.json.JSONObject
import java.text.Normalizer
import java.time.Instant
import java.util.Locale

data class Group(val id: String, val name: String, val type: String)

data class Film(
    val id: String, val title: String, val category: String, val duration: Double,
    val renditions: List<String>, val bytes: Long, val thumb: String, val master: String,
    val site: Int, val group: Group?, val season: Int, val episode: Int, val cover: Boolean,
    val movie: Boolean, val year: String, val tmdbId: Long, val tmdbType: String, val tmdbSeason: Int,
    val muxed: Boolean?, val addedAt: String,
)

data class Site(val project: String, val status: String, val bytes: Long, val cap: Long, val movies: Int, val url: String, val site: Int)

data class Job(
    val id: Long, val name: String, val status: String, val conclusion: String, val step: String,
    val done: Int, val total: Int, val at: String, val started: String, val ended: String, val url: String,
    val decision: JSONObject?,
    val auto: Boolean = false,   // job sub sinh ra từ phụ đề tự động
    val real: String = "",   // kết quả thật khi GitHub báo xanh: "" | ok | skip | stopped
) {
    /** run | wait | ask | ok | bad | cancel, giống dashboard web. */
    val state: String get() = when {
        decision != null || real == "review" -> "ask"
        real == "attaching" -> "run"
        real == "closed" -> "cancel"
        status == "in_progress" -> "run"
        status == "completed" -> if (conclusion == "success") (if (real == "skip" || real == "stopped" || real == "undeployed") "bad" else "ok") else if (conclusion == "cancelled") "cancel" else "bad"
        else -> "wait"
    }
    val kind: String get() = Regex("^(\\w+):").find(name)?.groupValues?.get(1) ?: ""
    val videoId: String get() = Regex("\\s\\[([a-z0-9][a-z0-9-]*)]$").find(name)?.groupValues?.get(1) ?: ""
    val title: String get() = name.replace(Regex("^\\w+:\\s*"), "").replace(Regex("\\s\\[[a-z0-9][a-z0-9-]*]$"), "")
}

data class PikPak(val id: String, val label: String, val hint: String, val exp: String)

fun parseFilm(id: String, v: JSONObject): Film {
    val g = v.optJSONObject("group")
    val t = v.optJSONObject("tmdb")
    return Film(
        id = id, title = pretty(v.text("title").ifEmpty { id }), category = v.text("category").ifEmpty { "normal" },
        duration = v.optDouble("duration", 0.0), renditions = v.optJSONArray("renditions").strings(),
        bytes = v.optLong("bytes"), thumb = v.text("thumb"), master = v.text("master"), site = v.optInt("site"),
        group = g?.let { Group(it.text("id"), it.text("name"), it.text("type")) },
        season = v.optInt("season"), episode = v.optInt("episode"), cover = v.optBoolean("cover"),
        movie = v.optBoolean("movie"), year = v.text("year"),
        tmdbId = t?.optLong("id") ?: 0, tmdbType = t?.text("type") ?: "", tmdbSeason = t?.optInt("season", -1) ?: -1,
        muxed = if (v.isNull("muxed")) null else v.optBoolean("muxed"), addedAt = v.text("added_at"),
    )
}

fun parseSite(o: JSONObject) = Site(
    o.text("project"), o.text("status"), o.optLong("bytes"), o.optLong("cap"), o.optInt("movies"), o.text("url"), o.optInt("site"),
)

fun parseJob(o: JSONObject) = Job(
    o.optLong("id"), o.text("name"), o.text("status"), o.text("conclusion"), o.text("step"),
    o.optInt("done"), o.optInt("total"), o.text("at"), o.text("started"), o.text("ended"), o.text("url"),
    o.optJSONObject("decision"),
)

val vi: Locale = Locale.forLanguageTag("vi-VN")
const val TOTAL = 2_000_000_000_000L   // giống hằng TOTAL của dashboard web
val CATEGORIES = linkedMapOf("long" to "Phim dài", "normal" to "Thường", "sensitive" to "0001")

/** Các loại được phép hiện: 0001 chỉ có khi đang mở. */
fun categories(): Map<String, String> = if (Lock.open) CATEGORIES else CATEGORIES.filterKeys { it != "sensitive" }
val STATE_NAMES = mapOf("run" to "Đang chạy", "wait" to "Đang chờ", "ask" to "Cần quyết định", "ok" to "Hoàn tất", "bad" to "Lỗi", "cancel" to "Đã hủy")

fun size(bytes: Long) =
    if (bytes >= 1_000_000_000L) String.format(vi, "%.1f GB", bytes / 1e9) else String.format(vi, "%.0f MB", bytes / 1e6)

fun duration(seconds: Double): String {
    val s = seconds.toLong().coerceAtLeast(0)
    return when {
        s >= 3600 -> "${s / 3600} giờ ${s % 3600 / 60} phút"
        s >= 60 -> "${s / 60} phút"
        else -> "$s giây"
    }
}

fun ago(time: String): String {
    val then = runCatching { Instant.parse(time).epochSecond }.getOrNull() ?: return ""
    val s = Instant.now().epochSecond - then
    return when {
        s < 60 -> "vừa xong"
        s < 3600 -> "${s / 60} phút trước"
        s < 86400 -> "${s / 3600} giờ trước"
        else -> "${s / 86400} ngày trước"
    }
}

fun elapsed(from: String, to: String): String {
    val a = runCatching { Instant.parse(from) }.getOrNull() ?: return ""
    val b = runCatching { Instant.parse(to) }.getOrNull() ?: Instant.now()
    return duration((b.epochSecond - a.epochSecond).toDouble())
}

fun slug(s: String) = Normalizer.normalize(s.lowercase().replace('đ', 'd'), Normalizer.Form.NFD)
    .replace(Regex("[\\u0300-\\u036f]"), "").replace(Regex("[^a-z0-9]+"), "-").trim('-').take(55).trimEnd('-')

val episodeOrder: Comparator<Film> = compareBy<Film>({ it.season }, { it.episode }).thenBy { it.title }

/** Link Drive không có tên file thì đừng hiện nguyên "uc?id=…". */
fun pretty(title: String) = if (title.startsWith("uc?")) "Video Drive chưa đặt tên" else title
