package com.tuong.cdnmini.pico

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import java.io.File
import java.util.Locale

object SubShift {
    private val ts = Regex("""(?:(\d{1,2}):)?(\d{2}):(\d{2})([.,])(\d{3})""")
    private val assTs = Regex("""(\d+):(\d{2}):(\d{2})\.(\d{2})""")

    private fun fmt(t: Long, sep: String): String {
        val ms = t % 1000
        val s = t / 1000 % 60
        val m = t / 60000 % 60
        val h = t / 3600000
        return String.format(Locale.US, "%02d:%02d:%02d%s%03d", h, m, s, sep, ms)
    }

    private fun shiftAss(line: String, delta: Long): String {
        val p = line.split(",", limit = 10)
        if (p.size < 10) return line
        fun sh(s: String): String = assTs.replace(s) { m ->
            val t = ((m.groupValues[1].toLong() * 60 + m.groupValues[2].toLong()) * 60 +
                m.groupValues[3].toLong()) * 1000 + m.groupValues[4].toLong() * 10 + delta
            val c = t.coerceAtLeast(0L)
            String.format(Locale.US, "%d:%02d:%02d.%02d", c / 3600000, c / 60000 % 60, c / 1000 % 60, c % 1000 / 10)
        }
        return (listOf(p[0], sh(p[1]), sh(p[2])) + p.drop(3)).joinToString(",")
    }

    fun shift(text: String, ext: String, delta: Long): String {
        val clean = text.removePrefix("\uFEFF")
        val isAss = ext == "ass" || ext == "ssa"
        return clean.lines().joinToString("\n") { line ->
            if (isAss) {
                if (line.startsWith("Dialogue:")) shiftAss(line, delta) else line
            } else if (line.contains("-->")) {
                ts.replace(line) { m ->
                    val h = m.groupValues[1].ifEmpty { "0" }.toLong()
                    val mi = m.groupValues[2].toLong()
                    val s = m.groupValues[3].toLong()
                    val ms = m.groupValues[5].toLong()
                    val total = (((h * 60 + mi) * 60 + s) * 1000 + ms + delta).coerceAtLeast(0L)
                    fmt(total, m.groupValues[4])
                }
            } else line
        }
    }

    /** Đọc file sub, dịch thời gian, ghi ra cache và trả về Uri của file mới. */
    fun shiftedUri(ctx: Context, src: Uri, ext: String, delta: Long): Uri? {
        return try {
            val raw = ctx.contentResolver.openInputStream(src)?.use { it.readBytes() } ?: return null
            val out = shift(String(raw, Charsets.UTF_8), ext, delta)
            ctx.cacheDir.listFiles()?.filter { it.name.startsWith("sub_") }?.forEach { it.delete() }
            val f = File(ctx.cacheDir, "sub_${System.nanoTime()}.$ext")
            f.writeText(out, Charsets.UTF_8)
            Uri.fromFile(f)
        } catch (e: Exception) {
            null
        }
    }

    fun nameOf(ctx: Context, uri: Uri): String {
        ctx.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
            if (it.moveToFirst()) {
                val n = it.getString(0)
                if (!n.isNullOrBlank()) return n
            }
        }
        return uri.lastPathSegment ?: "sub.srt"
    }
}
