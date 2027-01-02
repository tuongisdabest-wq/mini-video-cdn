package com.tuong.cdnmini

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

class Unauthorized(message: String) : Exception(message)

/** Lỗi từ máy chủ; `sent` là số job đã gửi được trước khi lỗi. */
class ApiError(message: String, val sent: Int = 0, val code: Int = 0) : Exception(message)

fun JSONObject.text(key: String): String = if (isNull(key)) "" else optString(key)
fun JSONArray?.objects(): List<JSONObject> = if (this == null) emptyList() else (0 until length()).mapNotNull { optJSONObject(it) }
fun JSONArray?.strings(): List<String> = if (this == null) emptyList() else (0 until length()).map { optString(it) }
fun JSONObject?.entries(): List<Pair<String, JSONObject>> =
    if (this == null) emptyList() else keys().asSequence().mapNotNull { k -> optJSONObject(k)?.let { k to it } }.toList()
fun arr(items: Iterable<Any?>) = JSONArray().also { a -> items.forEach { a.put(it) } }
fun obj(vararg pairs: Pair<String, Any?>) = JSONObject().also { o -> pairs.forEach { (k, v) -> o.put(k, v ?: JSONObject.NULL) } }

/** Gọi API của Worker dashboard. Mật khẩu không được lưu, chỉ lưu cookie phiên. */
class Api(context: Context) {
    private val prefs = context.getSharedPreferences("session", Context.MODE_PRIVATE)
    val store = context.getSharedPreferences("jobs", Context.MODE_PRIVATE)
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
        post("/api/login", obj("password" to password))
        check(cookie.isNotEmpty()) { "Máy chủ không trả phiên đăng nhập" }
        prefs.edit().putString("base", base).putString("cookie", cookie).apply()
    }

    fun logout() {
        cookie = ""
        prefs.edit().remove("cookie").apply()
    }

    /** Địa chỉ ảnh đầy đủ; cookie chỉ gửi cho chính dashboard. */
    fun absolute(path: String) = if (path.startsWith("/")) base + path else path

    // Phân tích JSON ngoài luồng giao diện: thư viện lớn mà parse trên Main thì vuốt bị khựng.
    suspend fun get(path: String): JSONObject = request("GET", path, null).let { withContext(Dispatchers.Default) { JSONObject(it) } }
    suspend fun getArray(path: String): JSONArray = request("GET", path, null).let { withContext(Dispatchers.Default) { JSONArray(it) } }
    suspend fun post(path: String, body: JSONObject = JSONObject()) = JSONObject(request("POST", path, body))
    suspend fun delete(path: String) = JSONObject(request("DELETE", path, null))

    private suspend fun request(method: String, path: String, body: JSONObject?): String = withContext(Dispatchers.IO) {
        val c = URL(base + path).openConnection() as HttpURLConnection
        try {
            c.connectTimeout = 15_000
            c.readTimeout = 60_000
            c.instanceFollowRedirects = false
            c.requestMethod = method
            if (cookie.isNotEmpty()) c.setRequestProperty("Cookie", cookie)
            if (method != "GET") c.setRequestProperty("Origin", base)   // Worker chỉ nhận ghi từ cùng nguồn
            if (body != null) {
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            val code = c.responseCode
            val text = (if (code < 400) c.inputStream else c.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
            if (code !in 200..299) {
                val error = runCatching { JSONObject(text) }.getOrNull()
                val message = error?.optString("error")?.ifEmpty { null } ?: "Lỗi $code"
                if (code == 401 && path != "/api/login") throw Unauthorized(message)
                throw ApiError(message, error?.optInt("sent") ?: 0, code)
            }
            c.headerFields.entries.firstOrNull { it.key.equals("set-cookie", ignoreCase = true) }
                ?.value?.firstOrNull()?.let { cookie = it.substringBefore(';') }
            text
        } finally {
            c.disconnect()
        }
    }
}
