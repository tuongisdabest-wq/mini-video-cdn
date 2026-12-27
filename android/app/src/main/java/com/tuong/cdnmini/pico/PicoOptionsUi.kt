package com.tuong.cdnmini.pico

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlin.math.abs
import kotlin.math.roundToInt

/*
 * Giao diện Pico Options. Bám sát bản demo (Pico-Options-demo.jpg). Chỉ dùng thành phần có sẵn của UiKit:
 * T, Ico, Group, GroupLabel, Div, Tile, SRow, Toggle, Seg, PSlider, wa. Màu ngoài đen/trắng chỉ dùng cho biểu tượng Pico.
 * CHƯA BUILD: nếu lỗi biên dịch, sửa theo build.log, đừng đổi bố cục.
 */

private val plumA = Color(0xFF5A3374)
private val plumB = Color(0xFF1C0F29)
private val petal = Color(0xFFFFE6EE)
private val rose = Color(0xFFF2B9CB)

/** Biểu tượng riêng của Pico Options: ô tím mận + hình tai (I.ear). Dùng cho hàng Cài đặt và thẻ trạng thái. */
@Composable
fun PicoMark(box: Dp, radius: Dp) {
    Box(
        Modifier
            .size(box)
            .clip(RoundedCornerShape(radius))
            .background(Brush.linearGradient(listOf(plumA, plumB)))
            .border(1.dp, rose.copy(alpha = 0.25f), RoundedCornerShape(radius)),
        contentAlignment = Alignment.Center,
    ) { Ico(I.ear, box * 0.62f, petal, 1.7f) }
}

/** Hàng có tiêu đề phụ (SRow gốc không có dòng phụ). */
@Composable
fun SubRow(
    label: String,
    sub: String?,
    lead: @Composable () -> Unit,
    dim: Boolean = false,
    onClick: (() -> Unit)? = null,
    trailing: @Composable RowScope.() -> Unit = {},
) {
    val base = Modifier.fillMaxWidth().heightIn(min = 50.dp)
    val m = if (onClick != null) base.clickable { onClick() } else base
    Row(m.padding(horizontal = 14.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        lead()
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            T(label, 16, color = if (dim) wa(0.45f) else Color.White)
            if (sub != null) T(sub, 12, color = wa(0.45f), maxLines = 1)
        }
        trailing()
    }
}

/** Hai hàng trong màn Cài đặt, mục Âm thanh (đặt dưới nhóm Audio Enhancement). */
@Composable
fun PicoSettingsGroup(onOpen: () -> Unit) {
    Group {
        SubRow(
            "Pico Options", "Thì thầm, hơi thở, va chạm sát tai",
            lead = { PicoMark(30.dp, 8.dp) },
        ) { Toggle(PicoOpt.master) { PicoOpt.setMaster(it) } }
        Div(56.dp)
        SRow("Tùy chỉnh Pico Options", I.sliders, onClick = onOpen) { Ico(I.chev, 14.dp, wa(0.45f), 2.2f) }
    }
    Spacer(Modifier.height(8.dp))
    T(
        "Pico Options chạy riêng, không dùng chung với Audio Enhancement. Bật bên này thì bên kia tự tắt. " +
            "Chỉ hoạt động khi cắm tai nghe.",
        12, color = wa(0.45f), modifier = Modifier.padding(horizontal = 4.dp),
    )
}

@Composable
fun PicoOptionsDialog(onClose: () -> Unit) {
    Dialog(
        onDismissRequest = onClose,
        properties = DialogProperties(usePlatformDefaultWidth = false, dismissOnClickOutside = false),
    ) { Box(Modifier.fillMaxSize().background(Color.Black)) { PicoOptionsScreen(onClose) } }
}

private fun status(): String = when {
    !PicoOpt.master -> "Đang tắt"
    !AudioFx.headphones -> "Chưa cắm tai nghe"
    PicoOpt.bypass -> "Đang nghe bản gốc"
    else -> "Đang hoạt động trên tai nghe"
}

@Composable
private fun Levels(animated: Boolean) {
    val tr = rememberInfiniteTransition(label = "pobars")
    val spec = listOf(0.45f to 520, 0.8f to 430, 0.55f to 610, 1f to 470, 0.6f to 500, 0.85f to 440, 0.4f to 560)
    val hs = spec.mapIndexed { i, p ->
        tr.animateFloat(
            initialValue = 0.25f, targetValue = p.first,
            animationSpec = infiniteRepeatable(tween(p.second, easing = FastOutSlowInEasing), RepeatMode.Reverse),
            label = "pb$i",
        )
    }
    Row(Modifier.height(22.dp), horizontalArrangement = Arrangement.spacedBy(3.dp), verticalAlignment = Alignment.Bottom) {
        hs.forEachIndexed { i, v ->
            val f = if (animated) v.value else listOf(0.4f, 0.7f, 0.5f, 0.8f, 0.5f, 0.7f, 0.4f)[i]
            Box(Modifier.width(3.dp).height(22.dp * f).clip(RoundedCornerShape(2.dp)).background(petal))
        }
    }
}

@Composable
private fun Hero() {
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(Brush.linearGradient(listOf(Color(0xFF2B1838), Color(0xFF0E0814))))
            .border(1.dp, rose.copy(alpha = 0.16f), RoundedCornerShape(20.dp))
            .padding(horizontal = 14.dp, vertical = 16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        PicoMark(56.dp, 14.dp)
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            T(if (PicoOpt.master) "Đang bật" else "Đang tắt", 18, FontWeight.Bold)
            T(status(), 12, color = rose)
            Spacer(Modifier.height(8.dp))
            Levels(PicoOpt.active)
        }
        Toggle(PicoOpt.master) { PicoOpt.setMaster(it) }
    }
}

private fun mixLabel(m: Double): String {
    val pct = (m * 100).roundToInt()
    return when {
        m >= 0.55 -> "$pct% ASMR"
        m <= 0.45 -> "${100 - pct}% Thoại rõ"
        else -> "Cân bằng"
    }
}

private fun mixNote(m: Double): String = when {
    m >= 0.55 -> "Đang nghiêng về ASMR: giọng gần tai, hơi thở nổi khi giọng nhỏ, chữ vẫn rõ và không chói."
    m <= 0.45 -> "Đang nghiêng về thoại rõ: giọng nổi, nền gọn, chữ sắc."
    else -> "Cân bằng: giọng rõ và vẫn nghe được hơi thở."
}

/** Thanh trượt trộn Thoại rõ <-> ASMR gần. Nam châm về 50% khi kéo gần giữa. */
@Composable
private fun MixCard() {
    val m = PicoOpt.mix
    Group {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 8.dp)) {
            Row(verticalAlignment = Alignment.Bottom) {
                T("Thoại rõ ↔ ASMR gần", 15, modifier = Modifier.weight(1f))
                T(mixLabel(m), 15, FontWeight.SemiBold)
            }
            T("Kéo để trộn hai kiểu, ở giữa là bản cân bằng", 11, color = wa(0.4f))
            Box(Modifier.fillMaxWidth()) {
                PSlider(frac = m.toFloat(), onChange = { f ->
                    var v = (f * 20).roundToInt() / 20.0
                    if (abs(v - 0.5) < 0.04) v = 0.5
                    PicoOpt.setMix(v)
                })
                Canvas(Modifier.matchParentSize()) {
                    val x = size.width * 0.5f
                    drawLine(wa(0.3f), Offset(x, size.height * 0.22f), Offset(x, size.height * 0.78f), strokeWidth = 3f)
                }
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                T("Thoại rõ", 12, color = if (m <= 0.45) Color.White else wa(0.45f))
                T("Cân bằng", 12, color = if (m > 0.45 && m < 0.55) Color.White else wa(0.45f))
                T("ASMR gần", 12, color = if (m >= 0.55) Color.White else wa(0.45f))
            }
        }
    }
    Spacer(Modifier.height(8.dp))
    T(mixNote(m), 12, color = wa(0.45f), modifier = Modifier.padding(horizontal = 4.dp))
}

/** Thanh trượt 0-100%. Vạch mờ = mặc định (50%), vạch sáng = vùng an toàn (80%). Bước 5%. */
@Composable
private fun PicoTune(label: String, hint: String, v: Double, onChange: (Double) -> Unit) {
    val over = v > PicoMap.SAFE + 1e-6
    Column(Modifier.padding(horizontal = 14.dp, vertical = 6.dp)) {
        Row(verticalAlignment = Alignment.Bottom) {
            T(label, 15, modifier = Modifier.weight(1f))
            T("${(v * 100).roundToInt()}%", 15, FontWeight.SemiBold)
        }
        T("Mặc định 50%" + (if (hint.isEmpty()) "" else " · $hint"), 11, color = wa(0.4f))
        Box(Modifier.fillMaxWidth()) {
            PSlider(frac = v.toFloat(), onChange = { f -> onChange((f * 20).roundToInt() / 20.0) })
            Canvas(Modifier.matchParentSize()) {
                val xd = size.width * 0.5f
                drawLine(wa(0.3f), Offset(xd, size.height * 0.22f), Offset(xd, size.height * 0.78f), strokeWidth = 3f)
                val xs = size.width * PicoMap.SAFE.toFloat()
                drawLine(wa(0.8f), Offset(xs, size.height * 0.28f), Offset(xs, size.height * 0.72f), strokeWidth = 3f)
            }
        }
        if (over) {
            Row(Modifier.padding(top = 2.dp), verticalAlignment = Alignment.CenterVertically) {
                Ico(I.warn, 16.dp, wa(0.85f))
                Spacer(Modifier.width(6.dp))
                T("Vượt vùng an toàn, dễ vỡ tiếng. Limiter sẽ ép bớt đỉnh.", 12, color = wa(0.8f))
            }
        }
    }
}

@Composable
private fun CompareButton() {
    Column(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(if (PicoOpt.bypass) wa(0.2f) else wa(0.08f))
            .pointerInput(Unit) {
                detectTapGestures(onPress = {
                    PicoOpt.hold(true)
                    tryAwaitRelease()
                    PicoOpt.hold(false)
                })
            }
            .padding(14.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        T("Giữ để nghe bản gốc", 15, FontWeight.SemiBold)
        T("So sánh nhanh, thả ra là về lại Pico Options", 12, color = wa(0.45f))
    }
}

@Composable
private fun PicoOptionsScreen(onClose: () -> Unit) {
    Box(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.systemBars)) {
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp)) {
            Row(Modifier.padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(
                    Modifier.size(40.dp).clip(CircleShape).background(wa(0.14f)).clickable { onClose() },
                    contentAlignment = Alignment.Center,
                ) { Ico(I.back, 22.dp) }
                Spacer(Modifier.width(12.dp))
                Column {
                    T("Pico Options", 22, FontWeight.Bold)
                    T("Nghe sát tai như ASMR, chỉ khi cắm tai nghe", 13, color = wa(0.45f))
                }
            }
            Hero()
            GroupLabel("Kiểu nghe")
            MixCard()
            GroupLabel("Tùy chỉnh từng phần")
            Group {
                PicoTune("Giọng nói", "", PicoOpt.voice) { PicoOpt.setVoice(it) }
                Div()
                PicoTune("Thì thầm và hơi thở", "nâng âm nhỏ, lọc tiếng xì nền", PicoOpt.whisper) { PicoOpt.setWhisper(it) }
                Div()
                PicoTune("Va chạm và da thịt", "", PicoOpt.impact) { PicoOpt.setImpact(it) }
                Div()
                PicoTune("Độ sát tai", "bớt vang phòng, giọng đứng giữa", PicoOpt.near) { PicoOpt.setNear(it) }
            }
            GroupLabel("Chống vỡ tiếng")
            Seg(listOf("Mềm", "Cân bằng", "Chặt"), PicoOpt.safety, { PicoOpt.setSafety(it) }, Modifier.fillMaxWidth())
            Spacer(Modifier.height(8.dp))
            T(
                "Limiter nhìn trước 3 ms và tự hạ gain trước khi tăng EQ, nên tiếng nổ không bị cắt gắt.",
                12, color = wa(0.45f), modifier = Modifier.padding(horizontal = 4.dp),
            )
            Spacer(Modifier.height(14.dp))
            CompareButton()
            Spacer(Modifier.height(24.dp))
        }
    }
}
