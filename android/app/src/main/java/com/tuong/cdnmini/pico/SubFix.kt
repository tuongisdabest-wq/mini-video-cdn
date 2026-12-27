package com.tuong.cdnmini.pico

import android.text.SpannableStringBuilder
import androidx.media3.common.text.Cue
import kotlin.math.abs

/**
 * Phụ đề ASS/SSA trong MKV (và vài loại SRT/ảnh) được Media3 gán sẵn vị trí cố định nên thanh
 * "Độ cao từ đáy" không có tác dụng. Hàm này gỡ vị trí mặc định đó; chữ đặt riêng (\pos, sub phía
 * trên) giữ nguyên chỗ.
 */
fun liftCues(cues: List<Cue>, bottom: Float, loose: Boolean = false): List<Cue> {
    val out = ArrayList<Cue>(cues.size)
    val lines = LinkedHashMap<Any, MutableList<Cue>>()
    for (c in cues) {
        when {
            c.bitmap != null -> out.add(liftBitmap(c, bottom))
            // loose = phụ đề WebVTT của HLS/CDN: ffmpeg không ghi vị trí riêng nên mọi dòng chữ đều là "mặc định ở đáy",
            // nhưng Media3 gán cho nó line/anchor riêng của WebVTT (không phải 0.95/0.92 của ASS) nên isDefaultBottom không nhận ra.
            isDefaultBottom(c) || loose ->
                lines.getOrPut(listOf(c.position, c.positionAnchor, c.textAlignment)) { ArrayList() }.add(c)
            else -> out.add(c)
        }
    }
    // Nhiều dòng cùng lúc: gộp lại để không vẽ đè lên nhau
    for (group in lines.values) {
        val text = SpannableStringBuilder()
        for (c in group) {
            if (text.isNotEmpty()) text.append("\n")
            text.append(c.text ?: "")
        }
        out.add(
            group.first().buildUpon()
                .setText(text)
                .setLine(Cue.DIMEN_UNSET, Cue.TYPE_UNSET)
                .setLineAnchor(Cue.TYPE_UNSET)
                .build(),
        )
    }
    return out
}

/** Vị trí đáy mặc định: ASS để line = 0.95, SRT có thẻ căn đáy để line = 0.92. */
private fun isDefaultBottom(c: Cue): Boolean =
    c.lineType == Cue.LINE_TYPE_FRACTION && c.lineAnchor == Cue.ANCHOR_TYPE_END &&
        (abs(c.line - 0.95f) < 0.001f || abs(c.line - 0.92f) < 0.001f)

/** Sub dạng ảnh (PGS, VobSub): dời ảnh ở nửa dưới theo thanh độ cao. */
private fun liftBitmap(c: Cue, bottom: Float): Cue {
    if (c.lineType != Cue.LINE_TYPE_FRACTION || c.line == Cue.DIMEN_UNSET) return c
    if (c.lineAnchor == Cue.ANCHOR_TYPE_END || c.lineAnchor == Cue.ANCHOR_TYPE_MIDDLE) return c
    val h = if (c.bitmapHeight == Cue.DIMEN_UNSET) 0f else c.bitmapHeight
    if (c.line + h <= 0.5f) return c
    val top = if (h > 0f) 1f - bottom - h else c.line - bottom
    return c.buildUpon().setLine(top.coerceIn(0f, 1f), Cue.LINE_TYPE_FRACTION).build()
}
