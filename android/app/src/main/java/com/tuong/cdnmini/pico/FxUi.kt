package com.tuong.cdnmini.pico

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.requiredWidth
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Sóng âm nhỏ: chạy khi Audio Enhancement đang xử lý. */
@Composable
private fun Bars(animated: Boolean) {
    val tr = rememberInfiniteTransition(label = "fxbars")
    val spec = listOf(0.55f to 520, 0.95f to 430, 0.7f to 610, 1f to 470)
    val hs = spec.mapIndexed { i, p ->
        tr.animateFloat(
            initialValue = 0.25f,
            targetValue = p.first,
            animationSpec = infiniteRepeatable(tween(p.second, easing = FastOutSlowInEasing), RepeatMode.Reverse),
            label = "fb$i",
        )
    }
    Row(
        Modifier.height(22.dp),
        horizontalArrangement = Arrangement.spacedBy(3.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        hs.forEachIndexed { i, v ->
            val f = if (animated) v.value else listOf(0.4f, 0.7f, 0.5f, 0.8f)[i]
            Box(
                Modifier
                    .width(3.dp)
                    .height(22.dp * f)
                    .clip(RoundedCornerShape(2.dp))
                    .background(Color.White),
            )
        }
    }
}

@Composable
private fun FxChip(text: String, on: Boolean, onClick: () -> Unit) {
    Box(
        Modifier
            .clip(RoundedCornerShape(50))
            .background(if (on) Color.White else wa(0.12f))
            .clickable { onClick() }
            .padding(horizontal = 10.dp, vertical = 7.dp),
    ) { T(text, 12, FontWeight.SemiBold, if (on) Color.Black else wa(0.75f)) }
}

private fun statusText(): String = when {
    !AudioFx.master -> "Đang tắt"
    !AudioFx.headphones -> "Chưa cắm tai nghe"
    AudioFx.bypass -> "Đang nghe bản gốc"
    else -> "Đang hoạt động trên tai nghe"
}

/**
 * Popup Audio Enhancement kiểu Dynamic Island. Chỉ hiện vài giây rồi tự ẩn, không nằm lại trên màn hình.
 * - Lần cắm tai nghe đầu tiên (chưa từng bật/hỏi): hỏi bật hay không, 6 giây, chỉ hỏi một lần.
 * - Các lần sau: nếu đang bật thì báo 3,5 giây; nếu đang tắt thì im lặng (bật trong Cài đặt).
 * - Chạm vào thông báo để mở bảng đầy đủ, bảng này tự đóng sau 8 giây không thao tác.
 * Trạng thái: 0 ẩn, 1 thông báo, 2 đầy đủ.
 */
@Composable
fun FxIsland(inPlayer: Boolean, inPip: Boolean) {
    val ev = AudioFx.connectEvent
    var open by remember { mutableIntStateOf(0) }
    val scope = rememberCoroutineScope()

    LaunchedEffect(ev) {
        if (ev > 0) {
            val first = !AudioFx.asked
            if (!AudioFx.master && !first) return@LaunchedEffect
            AudioFx.markAsked()
            open = 1
            delay(if (first && !AudioFx.master) 6000 else 3500)
            if (open == 1) open = 0
        }
    }

    // AppIsland (sóng âm) được chạm: mở thẳng bảng đầy đủ
    LaunchedEffect(Island.panelReq) {
        if (Island.panelReq) {
            Island.panelReq = false
            open = 2
        }
    }

    // Bảng đầy đủ tự đóng sau 8 giây không đổi gì (mỗi thao tác làm đồng hồ chạy lại)
    LaunchedEffect(
        open, AudioFx.master, AudioFx.profile, AudioFx.level, AudioFx.dialogue,
        AudioFx.ambient, AudioFx.spatial, AudioFx.extreme, AudioFx.bypass,
    ) {
        if (open == 2) {
            delay(8000)
            if (open == 2) open = 0
        }
    }

    val st = if (inPip || Island.msg != null) 0 else open
    SideEffect { Island.fxPanel = open == 2 }

    val sp = spring<androidx.compose.ui.unit.Dp>(dampingRatio = 0.62f, stiffness = 380f)
    val w by animateDpAsState(if (st == 1 || st == 2) 330.dp else 126.dp, sp, label = "w")
    val h by animateDpAsState(
        when (st) { 1 -> 88.dp; 2 -> 312.dp; else -> 37.dp }, sp, label = "h",
    )
    val r by animateDpAsState(
        when (st) { 1 -> 32.dp; 2 -> 38.dp; else -> 19.dp }, sp, label = "r",
    )
    val shown by animateFloatAsState(if (st == 0) 0f else 1f, tween(180), label = "shown")
    val aC by animateFloatAsState(if (st == 3 || st == 0) 1f else 0f, tween(140), label = "aC")
    val aN by animateFloatAsState(if (st == 1) 1f else 0f, tween(180), label = "aN")
    val aF by animateFloatAsState(if (st == 2) 1f else 0f, tween(200), label = "aF")

    Box(Modifier.fillMaxSize()) {
        if (st == 2) {
            Box(
                Modifier
                    .fillMaxSize()
                    .background(Color.Black.copy(alpha = 0.35f))
                    .pointerInput(Unit) { detectTapGestures { open = 0 } },
            )
        }
        if (shown > 0.01f) {
            Box(
                Modifier
                    .align(Alignment.TopCenter)
                    .windowInsetsPadding(WindowInsets.statusBars)
                    .padding(top = 8.dp)
                    .alpha(shown)
                    .size(w, h)
                    .clip(RoundedCornerShape(r))
                    .background(Color.Black)
                    .border(1.dp, wa(0.16f), RoundedCornerShape(r))
                    .pointerInput(st) {
                        detectTapGestures { if (st == 1 || st == 3) open = 2 }
                    },
            ) {
                // Thu gọn
                if (aC > 0.01f) {
                    Row(
                        Modifier
                            .align(Alignment.TopCenter)
                            .requiredWidth(126.dp)
                            .height(37.dp)
                            .alpha(aC)
                            .padding(horizontal = 15.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Ico(I.hp, 18.dp)
                        Bars(AudioFx.active)
                    }
                }
                // Thông báo vừa cắm tai nghe
                if (aN > 0.01f) {
                    Row(
                        Modifier
                            .align(Alignment.TopCenter)
                            .requiredWidth(330.dp)
                            .height(88.dp)
                            .alpha(aN)
                            .padding(horizontal = 16.dp),
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Box(
                            Modifier.size(44.dp).clip(CircleShape).background(wa(0.14f)),
                            contentAlignment = Alignment.Center,
                        ) { Ico(I.hp, 24.dp) }
                        Column(Modifier.weight(1f)) {
                            T("Audio Enhancement", 15, FontWeight.SemiBold, maxLines = 1)
                            T(
                                if (AudioFx.master) "Tai nghe đã kết nối, đang bật" else "Tai nghe đã kết nối. Bật hiệu ứng âm thanh?",
                                12, color = wa(0.55f), maxLines = 1,
                            )
                        }
                        if (!AudioFx.master) {
                            Box(
                                Modifier
                                    .clip(RoundedCornerShape(50))
                                    .background(Color.White)
                                    .clickable {
                                        AudioFx.setMaster(true)
                                        scope.launch {
                                            delay(1200)
                                            if (open == 1) open = 0
                                        }
                                    }
                                    .padding(horizontal = 18.dp, vertical = 8.dp),
                            ) { T("Bật", 14, FontWeight.Bold, Color.Black) }
                        } else {
                            T("Đang bật", 12, FontWeight.SemiBold, wa(0.7f))
                        }
                    }
                }
                // Đầy đủ
                if (aF > 0.01f) {
                    Column(
                        Modifier
                            .align(Alignment.TopCenter)
                            .requiredWidth(330.dp)
                            .alpha(aF)
                            .padding(horizontal = 16.dp, vertical = 14.dp),
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Box(
                                Modifier.size(40.dp).clip(CircleShape).background(wa(0.14f)),
                                contentAlignment = Alignment.Center,
                            ) { Ico(I.hp, 22.dp) }
                            Spacer(Modifier.width(12.dp))
                            Column(Modifier.weight(1f)) {
                                T("Audio Enhancement", 15, FontWeight.SemiBold, maxLines = 1)
                                T(statusText(), 12, color = wa(0.55f), maxLines = 1)
                            }
                            Toggle(AudioFx.master) { AudioFx.setMaster(it) }
                        }
                        Column(Modifier.alpha(if (AudioFx.master) 1f else 0.4f)) {
                            Spacer(Modifier.height(14.dp))
                            T("CHẾ ĐỘ ÂM THANH", 11, FontWeight.SemiBold, wa(0.45f))
                            Spacer(Modifier.height(6.dp))
                            Seg(listOf("Natural", "Extreme", "Cinema"), AudioFx.modeSlot, { AudioFx.chooseSlot(it) }, Modifier.fillMaxWidth())
                            Spacer(Modifier.height(6.dp))
                            Seg(listOf("Sát tai"), if (AudioFx.profile == 1) 0 else -1, { AudioFx.setProfile(1) }, Modifier.fillMaxWidth())
                            if (AudioFx.profile == 1) CloseSliders() else {
                                Spacer(Modifier.height(12.dp))
                                T("MỨC TĂNG CƯỜNG", 11, FontWeight.SemiBold, wa(0.45f))
                                Spacer(Modifier.height(6.dp))
                                Seg(listOf("Bình thường", "Cao"), AudioFx.level - 1, { AudioFx.setLevel(it + 1) }, Modifier.fillMaxWidth())
                                Spacer(Modifier.height(12.dp))
                                Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                                    FxChip("Lời thoại", AudioFx.dialogue) { AudioFx.setDialogue(!AudioFx.dialogue) }
                                    FxChip("Chi tiết", AudioFx.ambient) { AudioFx.setAmbient(!AudioFx.ambient) }
                                    FxChip("Không gian", AudioFx.spatial) { AudioFx.setSpatial(!AudioFx.spatial) }
                                }
                            }
                            Spacer(Modifier.height(12.dp))
                            Seg(
                                listOf("Bản gốc", "Đã xử lý"),
                                if (AudioFx.bypass) 0 else 1,
                                { AudioFx.changeBypass(it == 0) },
                                Modifier.fillMaxWidth(),
                            )
                        }
                    }
                }
            }
        }
    }
}

/** Hai thanh kéo của chế độ Sát tai (bảng trong trình phát; chỉnh sâu ở [CloseDeepSliders]). */
@Composable
internal fun CloseSliders() {
    Column {
        @Composable
        fun line(name: String, value: Float, change: (Float) -> Unit) {
            Spacer(Modifier.height(12.dp))
            Row {
                T(name, 13, FontWeight.SemiBold, modifier = Modifier.weight(1f))
                T("${(value * 100).toInt()}%", 12, color = wa(0.55f))
            }
            PSlider(frac = value, modifier = Modifier.fillMaxWidth(), onChange = change)
        }
        line("Thở", AudioFx.breath) { AudioFx.changeBreath(it) }
        line("Va chạm", AudioFx.impact) { AudioFx.changeImpact(it) }
    }
}

/** Toàn bộ nút chỉnh sâu của Sát tai, dùng ở màn Audio Enhancement. */
@Composable
internal fun CloseDeepSliders(touch: () -> Unit) {
    val t = AudioFx.close
    Column {
        @Composable
        fun line(name: String, shown: String, value: Double, min: Double, max: Double, change: (Double) -> Unit) {
            Spacer(Modifier.height(12.dp))
            Row {
                T(name, 13, FontWeight.SemiBold, modifier = Modifier.weight(1f))
                T(shown, 12, color = wa(0.55f))
            }
            PSlider(
                frac = ((value - min) / (max - min)).toFloat(), modifier = Modifier.fillMaxWidth(),
                onChange = { touch(); change(Math.round((min + it * (max - min)) * 2) / 2.0) },
            )
        }
        line("Độ to", "${t.targetDb} dB", t.targetDb, -22.0, -12.0) { AudioFx.changeClose(AudioFx.close.copy(targetDb = it)) }
        line("Bù tối đa", "${t.maxBoostDb} dB", t.maxBoostDb, 0.0, 15.0) { AudioFx.changeClose(AudioFx.close.copy(maxBoostDb = it)) }
        CloseSliders()
        line("Độ ấm", "+${t.warmthDb} dB", t.warmthDb, 0.0, 6.0) { AudioFx.changeClose(AudioFx.close.copy(warmthDb = it)) }
        line("Độ rõ", "+${t.clarityDb} dB", t.clarityDb, 0.0, 6.0) { AudioFx.changeClose(AudioFx.close.copy(clarityDb = it)) }
        Spacer(Modifier.height(12.dp))
        Row {
            T("Độ sát", 13, FontWeight.SemiBold, modifier = Modifier.weight(1f))
            T("${(t.narrow * 100).toInt()}%", 12, color = wa(0.55f))
        }
        PSlider(
            frac = t.narrow.toFloat(), modifier = Modifier.fillMaxWidth(),
            onChange = { touch(); AudioFx.changeClose(AudioFx.close.copy(narrow = it.toDouble())) },
        )
        Spacer(Modifier.height(12.dp))
        T("Giảm chói chữ s", 13, FontWeight.SemiBold)
        Spacer(Modifier.height(6.dp))
        Seg(listOf("Nhẹ", "Vừa", "Mạnh"), t.deEss, { touch(); AudioFx.changeClose(AudioFx.close.copy(deEss = it)) }, Modifier.fillMaxWidth())
        Spacer(Modifier.height(12.dp))
        Seg(listOf("Về mặc định"), -1, { touch(); AudioFx.resetClose() }, Modifier.fillMaxWidth())
        Spacer(Modifier.height(12.dp))
    }
}
