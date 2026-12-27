package com.tuong.cdnmini

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.net.HttpURLConnection
import java.net.URL

private fun fetchText(url: URL): String {
    val c = url.openConnection() as HttpURLConnection
    c.connectTimeout = 20_000
    c.readTimeout = 30_000
    try {
        require(c.responseCode == 200) { "Không tải được sub (HTTP ${c.responseCode})" }
        return c.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
    } finally {
        c.disconnect()
    }
}

/** Các khối cue (dòng giờ + chữ) của mọi đoạn VTT trong playlist, bỏ khối trùng. */
private fun fetchCues(master: String, dir: String): List<List<String>> {
    val playlist = URL(URL(master), "$dir/index.m3u8")
    val cues = LinkedHashSet<List<String>>()
    fetchText(playlist).lines().map { it.trim() }.filter { it.isNotEmpty() && !it.startsWith("#") }.forEach { segment ->
        val text = fetchText(URL(playlist, segment)).replace("\r\n", "\n")
        text.split(Regex("\n\\s*\n")).forEach { block ->
            val lines = block.lines().filter { it.isNotBlank() }
            val at = lines.indexOfFirst { "-->" in it }
            if (at >= 0 && lines.size > at + 1) cues.add(lines.drop(at))
        }
    }
    require(cues.isNotEmpty()) { "Sub này không có dòng chữ nào" }
    return cues.toList()
}

private val CUE_TIME = Regex("(?:(\\d+):)?(\\d{2}):(\\d{2})\\.(\\d{3})")

private fun srtTime(line: String) = CUE_TIME.findAll(line).take(2).joinToString(" --> ") {
    val (h, m, s, ms) = it.destructured
    "${h.ifEmpty { "0" }.padStart(2, '0')}:$m:$s,$ms"
}

private fun toSrt(cues: List<List<String>>) = cues.mapIndexed { i, c ->
    val text = c.drop(1).joinToString("\n").replace(Regex("</?[cvl][^>]*>"), "")
        .replace("&lt;", "<").replace("&gt;", ">").replace("&nbsp;", " ").replace("&amp;", "&")
    "${i + 1}\n${srtTime(c[0])}\n$text\n"
}.joinToString("\n")

private fun toVtt(cues: List<List<String>>) = "WEBVTT\n\n" + cues.joinToString("\n\n") { it.joinToString("\n") } + "\n"

/** Hai nút tải một sub của phim về máy. */
@Composable
fun SubDownload(state: AppState, master: String, dir: String, fileName: String) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var pending by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(false) }
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/octet-stream")) { uri ->
        Lock.pickDone()
        val text = pending
        pending = null
        if (uri != null && text != null) scope.launch {
            runCatching {
                withContext(Dispatchers.IO) {
                    requireNotNull(context.contentResolver.openOutputStream(uri)) { "Không ghi được file" }
                        .use { it.write(text.toByteArray(Charsets.UTF_8)) }
                }
            }.onSuccess { state.message = "Đã lưu sub" }.onFailure { state.message = it.message ?: "Không ghi được file" }
        }
    }
    fun download(ext: String) {
        loading = true
        scope.launch {
            runCatching {
                withContext(Dispatchers.IO) {
                    val cues = fetchCues(master, dir)
                    if (ext == "srt") toSrt(cues) else toVtt(cues)
                }
            }.onSuccess {
                pending = it
                Lock.pickStart()
                save.launch(fileName.replace(Regex("[\\\\/:*?\"<>|]"), " ").trim() + ".$ext")
            }.onFailure { state.message = it.message ?: "Không tải được sub" }
            loading = false
        }
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton({ download("srt") }, enabled = !loading) { Text("Tải .srt") }
        OutlinedButton({ download("vtt") }, enabled = !loading) { Text("Tải .vtt") }
    }
}
