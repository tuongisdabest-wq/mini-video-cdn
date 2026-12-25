package com.tuong.cdnmini

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

class Unauthorized(message: String) : Exception(message)

data class Film(
    val id: String, val title: String, val category: String, val duration: Double,
    val quality: String, val bytes: Long, val thumb: String?, val addedAt: String,
)

data class Site(
    val project: String, val status: String, val bytes: Long, val cap: Long, val movies: Int,
)

data class Data(val films: List<Film>, val sites: List<Site>, val running: Int, val waiting: Int)

/** Gọi API của Worker dashboard. Mật khẩu không được lưu, chỉ lưu cookie phiên. */
class Api(context: Context) {
    private val prefs = context.getSharedPreferences("session", Context.MODE_PRIVATE)
    var base: String = prefs.getString("base", "") ?: ""
        private set
    var cookie: String = prefs.getString("cookie", "") ?: ""
        private set

    suspend fun login(address: String, password: String) {
        var url = address.trim().trimEnd('/')
        if (!url.contains("://")) url = "https://$url"
        require(url.startsWith("https://")) { "Địa chỉ phải dùng https" }
        base = url
        cookie = ""
        request("/api/login", JSONObject().put("password", password))
        check(cookie.isNotEmpty()) { "Máy chủ không trả phiên đăng nhập" }
        prefs.edit().putString("base", base).putString("cookie", cookie).apply()
    }

    fun logout() {
        cookie = ""
        prefs.edit().remove("cookie").apply()
    }

    /** Địa chỉ ảnh đầy đủ; cookie chỉ gửi cho chính dashboard. */
    fun absolute(path: String) = if (path.startsWith("/")) base + path else path

    suspend fun load(): Data {
        val videos = JSONObject(request("/api/library")).optJSONObject("videos") ?: JSONObject()
        val films = videos.keys().asSequence().map { id ->
            val v = videos.getJSONObject(id)
            Film(
                id = id,
                title = v.text("title") ?: id,
                category = v.text("category") ?: "normal",
                duration = v.optDouble("duration", 0.0),
                quality = v.optJSONArray("renditions")?.optString(0) ?: "-",
                bytes = v.optLong("bytes"),
                thumb = v.text("thumb"),
                addedAt = v.text("added_at") ?: "",
            )
        }.sortedByDescending { it.addedAt }.toList()

        val sites = JSONObject(request("/api/sites")).optJSONArray("sites").objects().map {
            Site(it.optString("project"), it.optString("status"), it.optLong("bytes"), it.optLong("cap"), it.optInt("movies"))
        }.sortedByDescending { it.project.substringAfterLast("-s").toIntOrNull() ?: 0 }

        val jobs = JSONArray(request("/api/jobs")).objects()
        return Data(
            films, sites,
            running = jobs.count { it.optString("status") == "in_progress" },
            waiting = jobs.count { it.optString("status") !in listOf("in_progress", "completed") },
        )
    }

    private suspend fun request(path: String, body: JSONObject? = null): String = withContext(Dispatchers.IO) {
        val c = URL(base + path).openConnection() as HttpURLConnection
        try {
            c.connectTimeout = 15_000
            c.readTimeout = 30_000
            c.instanceFollowRedirects = false
            if (cookie.isNotEmpty()) c.setRequestProperty("Cookie", cookie)
            if (body != null) {
                c.requestMethod = "POST"
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.setRequestProperty("Origin", base)   // Worker chỉ nhận POST cùng nguồn
                c.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            val code = c.responseCode
            val text = (if (code < 400) c.inputStream else c.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
            if (code !in 200..299) {
                val message = runCatching { JSONObject(text).getString("error") }.getOrDefault("Lỗi $code")
                if (code == 401) throw Unauthorized(message)
                error(message)
            }
            c.headerFields.entries.firstOrNull { it.key.equals("set-cookie", ignoreCase = true) }
                ?.value?.firstOrNull()?.let { cookie = it.substringBefore(';') }
            text
        } finally {
            c.disconnect()
        }
    }

    private fun JSONObject.text(key: String) = if (isNull(key)) null else optString(key).ifEmpty { null }
    private fun JSONArray?.objects() = if (this == null) emptyList() else (0 until length()).map { getJSONObject(it) }
}
