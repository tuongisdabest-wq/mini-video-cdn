package com.tuong.cdnmini

import android.content.Context
import org.json.JSONObject
import java.io.File

/** Bản lưu thư viện và kho để mở app là có ngay. Phim 0001 không bao giờ được ghi xuống máy. */
object Cache {
    private var dir: File? = null
    fun init(context: Context) { dir = context.filesDir }
    private fun file(name: String) = dir?.let { File(it, "cache-$name.json") }
    fun read(name: String): JSONObject? = runCatching { JSONObject(file(name)!!.readText()) }.getOrNull()
    fun write(name: String, value: JSONObject) { runCatching { file(name)!!.writeText(value.toString()) } }
    fun library(o: JSONObject) {
        val videos = JSONObject()
        o.optJSONObject("videos").entries().filter { it.second.text("category") != "sensitive" }.forEach { videos.put(it.first, it.second) }
        write("library", obj("videos" to videos))
    }
    fun clear() { listOf("library", "sites").forEach { file(it)?.delete() } }
}
