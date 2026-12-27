package com.tuong.cdnmini

import android.content.SharedPreferences
import android.graphics.Typeface
import android.text.SpannableStringBuilder
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.C
import androidx.media3.common.Tracks
import androidx.media3.common.text.Cue
import androidx.media3.ui.CaptionStyleCompat
import androidx.media3.ui.SubtitleView

private val TEXT_COLORS = listOf(0xFFFFFFFF.toInt(), 0xFFFFE14D.toInt(), 0xFF6FF3FF.toInt(), 0xFF9BFF8A.toInt())
private val COLOR_NAMES = listOf("Trắng", "Vàng", "Xanh lơ", "Xanh lá")

/** Kiểu chữ phụ đề, nhớ cho lần xem sau. */
data class SubLook(val size: Int = 100, val color: Int = 0, val back: Int = 0, val edge: Int = 1, val bottom: Int = 8, val bold: Boolean = false) {
    fun save(p: SharedPreferences) = p.edit().putInt("subSize", size).putInt("subColor", color).putInt("subBack", back)
        .putInt("subEdge", edge).putInt("subBottom", bottom).putBoolean("subBold", bold).apply()

    companion object {
        fun load(p: SharedPreferences) = SubLook(
            p.getInt("subSize", 100), p.getInt("subColor", 0).coerceIn(0, TEXT_COLORS.lastIndex), p.getInt("subBack", 0),
            p.getInt("subEdge", 1), p.getInt("subBottom", 8), p.getBoolean("subBold", false),
        )
    }
}

/** Gộp mọi dòng đang hiện thành một khối ở đáy (bỏ vị trí cố định) để thanh "Độ cao" có tác dụng. */
private fun lift(cues: List<Cue>): List<Cue> {
    val text = SpannableStringBuilder()
    cues.forEach { c -> c.text?.let { if (text.isNotEmpty()) text.append("\n"); text.append(it) } }
    return if (text.isEmpty()) cues.filter { it.bitmap != null } else listOf(Cue.Builder().setText(text).build())
}

/** Lớp phụ đề phủ toàn màn hình: luôn nằm trong khung nhìn dù video đang phóng "Lấp đầy". */
@Composable
fun SubLayer(cues: List<Cue>, look: SubLook, small: Boolean) {
    AndroidView(
        factory = { SubtitleView(it) },
        modifier = Modifier.fillMaxSize(),
        update = { v ->
            v.setApplyEmbeddedStyles(false)
            v.setApplyEmbeddedFontSizes(false)
            v.setFractionalTextSize(SubtitleView.DEFAULT_TEXT_SIZE_FRACTION * look.size / 100f)
            v.setBottomPaddingFraction(if (small) .04f else look.bottom / 100f)
            v.setStyle(
                CaptionStyleCompat(
                    TEXT_COLORS[look.color],
                    when (look.back) { 1 -> 0x99000000.toInt(); 2 -> 0xFF000000.toInt(); else -> 0 },
                    0,
                    when (look.edge) { 1 -> CaptionStyleCompat.EDGE_TYPE_OUTLINE; 2 -> CaptionStyleCompat.EDGE_TYPE_DROP_SHADOW; else -> CaptionStyleCompat.EDGE_TYPE_NONE },
                    0xFF000000.toInt(),
                    if (look.bold) Typeface.DEFAULT_BOLD else Typeface.DEFAULT,
                ),
            )
            v.setCues(lift(cues))
        },
    )
}

@Composable
private fun Label(text: String) = Text(text, color = Color(0xFF8B8B9C), fontSize = 12.sp)

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Options(names: List<String>, on: Int, pick: (Int) -> Unit) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        names.forEachIndexed { i, n -> Pill(n, i == on) { pick(i) } }
    }
}

/** Bảng phụ đề đè lên video ở mép phải, phim vẫn chạy để thấy ngay kết quả. */
@Composable
fun SubPanel(tracks: Tracks, look: SubLook, change: (SubLook) -> Unit, select: (Tracks.Group?) -> Unit, modifier: Modifier, open: () -> Unit, local: @Composable () -> Unit, close: () -> Unit) {
    val subs = tracks.groups.filter { it.type == C.TRACK_TYPE_TEXT }
    Column(
        modifier.width(320.dp).background(Color(0xE6121218), RoundedCornerShape(24.dp))
            .pointerInput(Unit) { detectTapGestures { } }.verticalScroll(rememberScrollState()).padding(18.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Phụ đề", Modifier.weight(1f), color = Color.White, fontWeight = FontWeight.ExtraBold)
            IconButton(open) { Icon(Icons.folder, "Mở file phụ đề trên máy", Modifier.size(22.dp), Color.White) }
            TextButton(close) { Text("✕", color = Color.White) }
        }
        local()
        if (subs.isEmpty()) Label("Phim này chưa có phụ đề.")
        Options(listOf("Tắt") + subs.mapIndexed { i, g -> g.getTrackFormat(0).let { it.label ?: it.language ?: "Phụ đề ${i + 1}" } },
            subs.indexOfFirst { it.isSelected } + 1) { select(if (it == 0) null else subs[it - 1]) }
        Label("Cỡ chữ ${look.size}%")
        Slider(look.size.toFloat(), { change(look.copy(size = (it / 10).toInt() * 10)) }, valueRange = 60f..200f)
        Label("Độ cao (cách đáy) ${look.bottom}%")
        Slider(look.bottom.toFloat(), { change(look.copy(bottom = it.toInt())) }, valueRange = 2f..30f)
        Label("Màu chữ")
        Options(COLOR_NAMES, look.color) { change(look.copy(color = it)) }
        Label("Nền")
        Options(listOf("Không", "Mờ", "Đặc"), look.back) { change(look.copy(back = it)) }
        Label("Viền chữ")
        Options(listOf("Không", "Viền", "Bóng"), look.edge) { change(look.copy(edge = it)) }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Chữ đậm", Modifier.weight(1f), color = Color.White, fontSize = 13.sp)
            Switch(look.bold, { change(look.copy(bold = it)) })
        }
    }
}
