package com.tuong.cdnmini

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.media3.common.text.Cue
import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.nio.charset.Charset
import java.text.Normalizer
import java.util.Locale
import kotlin.math.abs

private class Line(val from: Long, val to: Long, val text: String)

/** File phụ đề trên máy đang xem thử đè lên phim, trước khi đưa lên server. */
class LocalSub private constructor(val file: Picked, private val lines: List<Line>) {
    var shift by mutableLongStateOf(0)   // mili giây, dương = hiện muộn hơn (cùng chiều với "offset" của server)
    var lang by mutableStateOf("vi")
    var default by mutableStateOf(true)
    var sent by mutableStateOf<Long?>(null)   // độ lệch đã gửi

    val count get() = lines.size

    fun textAt(position: Long): String {
        val t = position - shift
        return lines.filter { t >= it.from && t < it.to }.joinToString("\n") { it.text }
    }

    fun move(by: Long) { shift = (shift + by).coerceIn(-600_000, 600_000) }

    companion object {
        private const val TIME = """(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{1,3})"""
        private val TIMING = Regex("^\\s*$TIME\\s*-->\\s*$TIME")
        private val CLOCK = Regex(TIME)
        private val TAG = Regex("<[^>]*>|\\{[^}]*\\}")

        private fun ms(g: List<String>, i: Int) =
            (g[i].toLongOrNull() ?: 0) * 3_600_000 + g[i + 1].toLong() * 60_000 + g[i + 2].toLong() * 1000 + g[i + 3].padEnd(3, '0').toLong()

        /** Đoán bảng mã giống server: BOM, UTF-8, rồi bảng mã cũ tiếng Việt. */
        private fun decode(b: ByteArray): String {
            val text = if (b.size > 1 && (b[0] == 0xFF.toByte() && b[1] == 0xFE.toByte() || b[0] == 0xFE.toByte() && b[1] == 0xFF.toByte()))
                String(b, Charsets.UTF_16)
            else try {
                Charsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(b)).toString()
            } catch (e: CharacterCodingException) {
                String(b, Charset.forName("windows-1258"))
            }
            return Normalizer.normalize(text.removePrefix("\uFEFF").replace("\u0000", ""), Normalizer.Form.NFC)
        }

        private fun timed(text: String): List<Line> {
            val out = ArrayList<Line>()
            var from = -1L
            var to = 0L
            val body = ArrayList<String>()
            fun flush() {
                val s = body.joinToString("\n") { it.replace(TAG, "") }.trim()
                if (from >= 0 && s.isNotEmpty()) out.add(Line(from, to, s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&nbsp;", " ")))
                from = -1; body.clear()
            }
            for (raw in text.lineSequence()) {
                val m = TIMING.find(raw)
                if (m != null) { flush(); from = ms(m.groupValues, 1); to = ms(m.groupValues, 5) }
                else if (raw.isBlank()) flush()
                else if (from >= 0) body.add(raw)
            }
            flush()
            return out
        }

        /** .ass/.ssa: chỉ lấy chữ và giờ, bỏ kiểu chữ và vị trí. */
        private fun ass(text: String): List<Line> {
            val out = ArrayList<Line>()
            var format = listOf("layer", "start", "end", "style", "name", "marginl", "marginr", "marginv", "effect", "text")
            var events = false
            for (raw in text.lineSequence()) {
                val line = raw.trim()
                if (line.startsWith("[")) events = line.equals("[Events]", true)
                if (!events) continue
                if (line.startsWith("Format:", true)) format = line.substringAfter(':').split(',').map { it.trim().lowercase() }
                if (!line.startsWith("Dialogue:", true)) continue
                val f = line.substringAfter(':').split(",", limit = format.size)
                fun get(name: String) = f.getOrNull(format.indexOf(name)).orEmpty()
                val a = CLOCK.find(get("start")) ?: continue
                val b = CLOCK.find(get("end")) ?: continue
                val words = get("text")
                if (Regex("\\\\p[1-9]").containsMatchIn(words)) continue   // hình vẽ, không phải chữ
                val s = words.replace(TAG, "").replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ").trim()
                if (s.isNotEmpty()) out.add(Line(ms(a.groupValues, 1), ms(b.groupValues, 1), s))
            }
            return out.sortedBy { it.from }
        }

        fun open(file: Picked): LocalSub {
            require(isSubName.containsMatchIn(file.name)) { "Chỉ nhận file .srt, .vtt, .ass, .ssa" }
            val text = decode(file.bytes)
            val ext = file.name.substringAfterLast('.').lowercase()
            val lines = if (ext == "ass" || ext == "ssa") ass(text) else timed(text)
            require(lines.isNotEmpty()) { "Không thấy dòng phụ đề nào trong file" }
            return LocalSub(file, lines)
        }
    }
}

fun localCues(text: String): List<Cue> = if (text.isEmpty()) emptyList() else listOf(Cue.Builder().setText(text).build())

private fun seconds(ms: Long) = (if (ms > 0) "+" else if (ms < 0) "−" else "") + String.format(Locale.US, "%.1f", abs(ms) / 1000.0)

/** Phần chỉnh giờ trong bảng phụ đề khi đang xem thử. */
@Composable
fun LocalSubBox(state: AppState, id: String, sub: LocalSub, remove: () -> Unit) {
    val gray = Color(0xFF8B8B9C)
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Đang thử: ${sub.file.name}", color = Color.White, fontSize = 13.sp, fontWeight = FontWeight.Bold)
        Text("${sub.count} dòng · lệch ${seconds(sub.shift)} giây", color = gray, fontSize = 12.sp)
        for ((label, sign) in listOf("Sớm hơn" to -1, "Muộn hơn" to 1)) Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(label, Modifier.width(72.dp), color = gray, fontSize = 12.sp)
            listOf(100L, 500L, 1000L).forEach { step -> Pill(seconds(step * sign), false) { sub.move(step * sign) } }
        }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Pill("Tiếng Việt", sub.lang == "vi") { sub.lang = "vi" }
            Pill("English", sub.lang == "en") { sub.lang = "en" }
            Pill("Mặc định", sub.default) { sub.default = !sub.default }
        }
        Button({
            val shift = sub.shift
            state.act("Đã gửi lệnh sửa sub. Xem Hàng đợi.") {
                val options = SubOptions()
                options.lang = sub.lang
                options.default = sub.default
                options.offset = (shift / 1000.0).toString()
                state.api.post("/api/subedit", obj("id" to id, "add" to arr(listOf(options.upload(state, sub.file)))))
                state.sent(id, "sub")
                sub.sent = shift
            }
        }, Modifier.fillMaxWidth(), enabled = !state.busy && sub.sent != sub.shift) { Text(if (sub.sent == sub.shift) "Đã gửi lên server" else "Đưa lên server") }
        TextButton(remove) { Text("Bỏ file này", color = Color.White) }
        HorizontalDivider(color = Color(0x33FFFFFF))
    }
}
