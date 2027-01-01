package com.tuong.cdnmini.pico

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.graphics.luminance
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.IntOffset
import kotlin.math.roundToInt
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.requiredWidth
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.sin

/**
 * Một thông báo trên island.
 * right: 0 không có, 1 dấu tích, 2 sóng âm theo [mode], 3 nút phát.
 * mode: 0 Natural, 1 Voice, 2 Cinema, 3 Extreme.
 */
data class IslandMsg(
    val icon: List<String>,
    val title: String,
    val sub: String,
    val inverted: Boolean = false,
    val ring: Float? = null,
    val rightText: String? = null,
    val right: Int = 0,
    val mode: Int = 0,
    val compact: Boolean = false,
    val shake: Boolean = false,
    val xt: Boolean = false,
    /** >= 0: hiện "chế độ cũ -> chế độ mới" (mode là chế độ mới). */
    val from: Int = -1,
    val id: Long = System.nanoTime(),
)

/** Điều phối thông báo island dùng chung toàn app. Thông báo mới luôn thay thông báo cũ. */
object Island {
    var msg by mutableStateOf<IslandMsg?>(null)
        private set

    /** Bảng Audio Enhancement đầy đủ đang mở: island không chen vào. */
    var fxPanel by mutableStateOf(false)

    private var token = 0L
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    /** Gọi được từ chỗ không phải suspend (ví dụ màn nhập PIN). */
    fun flashAsync(m: IslandMsg, ms: Long) {
        scope.launch { flash(m, ms) }
    }

    private val names = listOf("Natural", "Sát tai", "Cinema", "Extreme")
    private val icons = listOf(I.wave, I.mic, I.film, I.bolt)

    fun modeIndex(): Int = if (AudioFx.extreme) 3 else AudioFx.profile.coerceIn(0, 2)

    fun modeMsg(compact: Boolean = false, mode: Int = modeIndex()): IslandMsg {
        val x = mode == 3
        val lvl = if (mode == 1) "Gần" else if (x || AudioFx.level >= 2) "Cao" else "Bình thường"
        return IslandMsg(
            icon = icons[mode], title = "Audio Enhancement", sub = names[mode] + " · " + lvl,
            inverted = x, right = 2, mode = mode, compact = compact, xt = x,
        )
    }

    private fun switchMsg(from: Int, to: Int) = IslandMsg(
        icon = icons[to], title = "", sub = "", from = from, mode = to, xt = to == 3,
    )

    /** Hiện một chuỗi bước liên tiếp, xong thì tắt. Bị thay thế nếu có thông báo mới chen vào. */
    suspend fun sequence(steps: List<Pair<IslandMsg, Long>>) {
        val t = ++token
        for ((m, ms) in steps) {
            msg = m
            delay(ms)
            if (token != t) return
        }
        msg = null
    }

    /** Đặt thông báo và trả về mã để cập nhật tiếp (ví dụ phần trăm giải mã). */
    fun show(m: IslandMsg): Long {
        token++
        msg = m
        return token
    }

    fun update(t: Long, m: IslandMsg) {
        if (t == token) msg = m
    }

    /** Hiện m rồi tắt sau ms, trừ khi đã bị thay. */
    suspend fun flash(m: IslandMsg, ms: Long) {
        val t = show(m)
        delay(ms)
        if (token == t) msg = null
    }

    /**
     * Sóng âm khi mở video: hiện ngay, sau [playMs] tính từ lúc mở (kể cả khi tạm dừng) thì co lại
     * thành viên thuốc nhỏ rồi tắt.
     */
    suspend fun playWave(playMs: Long = 5000, compactMs: Long = 3000) {
        if (!AudioFx.available) return
        val t = show(modeMsg(false))
        // Đếm theo đồng hồ thật từ lúc mở video, không phụ thuộc đang phát hay tạm dừng
        delay(playMs)
        if (token != t) return
        msg = modeMsg(true)
        delay(compactMs)
        if (token == t) msg = null
    }

    /** AppIsland nhờ FxIsland mở bảng Audio Enhancement đầy đủ. */
    var panelReq by mutableStateOf(false)

    /** Tắt island hiện tại (vuốt lên). Tăng token để chuỗi/hiệu ứng đang chạy tự dừng. */
    fun dismiss() {
        token++
        msg = null
    }

    fun openPanel() {
        dismiss()
        panelReq = true
    }

    fun sequenceAsync(steps: List<Pair<IslandMsg, Long>>) {
        scope.launch { sequence(steps) }
    }

    /** Bật chặn chụp màn hình: bung ra rồi thu thành viên thuốc. */
    fun secureOn() = listOf(
        IslandMsg(I.shield, "Chặn chụp màn hình", "Đã bật · ảnh chụp sẽ bị đen", right = 1) to 1900L,
        IslandMsg(I.shield, "", "", compact = true) to 700L,
    )

    fun secureOff() = IslandMsg(I.shield, "Chặn chụp màn hình", "Đã tắt")

    suspend fun modeChanged(from: Int, to: Int) {
        sequence(
            listOf(
                switchMsg(from, to) to 1300L,
                modeMsg(false, to) to 1900L,
                modeMsg(true, to) to 1300L,
            ),
        )
    }

    suspend fun effectOff() {
        flash(
            IslandMsg(I.hp, "Audio Enhancement", "Đã tắt · nghe bản gốc"),
            1600,
        )
    }
}

/** Sóng âm chuyển động, mỗi chế độ một kiểu. */
@Composable
fun ModeWave(mode: Int, scale: Float = 1f) {
    val tr = rememberInfiniteTransition(label = "mw")
    val t by tr.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(tween(if (mode == 3) 900 else 1500, easing = LinearEasing)),
        label = "mwt",
    )
    val w: Dp = when (mode) { 0 -> 70.dp; 1 -> 38.dp; 2 -> 60.dp; else -> 46.dp } * scale
    val h: Dp = 26.dp * scale
    Canvas(Modifier.size(w, h)) {
        val ph = t * 2f * PI.toFloat()
        val cy = size.height / 2f
        val sw = 2.2.dp.toPx() * scale
        when (mode) {
            0 -> {
                val p = Path()
                val n = 36
                for (i in 0..n) {
                    val x = size.width * i / n
                    val k = 0.6f + 0.4f * sin(ph * 0.5f)
                    val y = cy + cy * 0.7f * k * sin(i / n.toFloat() * 2f * PI.toFloat() * 1.6f + ph)
                    if (i == 0) p.moveTo(x, y) else p.lineTo(x, y)
                }
                drawPath(p, Color.White, style = Stroke(width = sw, cap = StrokeCap.Round))
            }
            1 -> {
                val base = listOf(0.25f, 0.5f, 0.85f, 0.6f, 0.95f, 0.4f, 0.2f)
                val gap = size.width / base.size
                base.forEachIndexed { k, b ->
                    val a = b * (0.35f + 0.65f * abs(sin(ph * (1f + k * 0.35f) + k)))
                    val x = gap * (k + 0.5f)
                    drawLine(
                        Color.White, Offset(x, cy - cy * a), Offset(x, cy + cy * a),
                        strokeWidth = 2.dp.toPx() * scale, cap = StrokeCap.Round,
                    )
                }
            }
            2 -> {
                val cx = size.width / 2f
                drawCircle(Color.White, 2.6.dp.toPx() * scale, Offset(cx, cy))
                val radii = listOf(6.dp.toPx(), 11.dp.toPx(), 15.dp.toPx())
                radii.forEachIndexed { k, r0 ->
                    val r = r0 * scale
                    val a = 0.2f + 0.8f * max(0f, sin(ph - k * 1.0f))
                    val c = Color.White.copy(alpha = a)
                    val tl = Offset(cx - r, cy - r)
                    val sz = Size(r * 2f, r * 2f)
                    drawArc(c, 135f, 90f, false, tl, sz, style = Stroke(width = sw, cap = StrokeCap.Round))
                    drawArc(c, -45f, 90f, false, tl, sz, style = Stroke(width = sw, cap = StrokeCap.Round))
                }
            }
            else -> {
                val n = 9
                val gap = size.width / n
                for (k in 0 until n) {
                    val a = 0.2f + 0.8f * abs(sin(ph * 3f + k * 1.7f) * kotlin.math.cos(ph * 2f + k))
                    val x = gap * (k + 0.5f)
                    // quầng sáng rồi thân thanh
                    drawLine(
                        Color.White.copy(alpha = 0.25f), Offset(x, cy - cy * a), Offset(x, cy + cy * a),
                        strokeWidth = 6.dp.toPx() * scale, cap = StrokeCap.Round,
                    )
                    drawLine(
                        Color.White, Offset(x, cy - cy * a), Offset(x, cy + cy * a),
                        strokeWidth = 3.dp.toPx() * scale, cap = StrokeCap.Round,
                    )
                }
            }
        }
    }
}

@Composable
private fun IconDisc(m: IslandMsg) {
    val fg = if (m.inverted) Color.Black else Color.White
    Box(Modifier.size(42.dp), contentAlignment = Alignment.Center) {
        Box(
            Modifier
                .size(42.dp)
                .clip(CircleShape)
                .background(if (m.inverted) Color.White else wa(0.14f)),
        )
        val ring = m.ring
        if (ring != null) {
            Canvas(Modifier.size(42.dp)) {
                val s = 3.dp.toPx()
                val inset = s / 2f
                val sz = Size(size.width - s, size.height - s)
                drawArc(wa(0.18f), 0f, 360f, false, Offset(inset, inset), sz, style = Stroke(width = s))
                drawArc(
                    Color.White, -90f, 360f * ring.coerceIn(0f, 1f), false, Offset(inset, inset), sz,
                    style = Stroke(width = s, cap = StrokeCap.Round),
                )
            }
        }
        Ico(m.icon, 22.dp, fg, 2f)
    }
}

/** Island dùng chung: chào, giải mã, sóng âm theo chế độ. Vẽ ở trên cùng. */
@Composable
fun AppIsland(inPip: Boolean) {
    val m = Island.msg
    val keep = remember { arrayOfNulls<IslandMsg>(1) }
    if (m != null) keep[0] = m
    val shownMsg = m ?: keep[0]

    // Đổi chế độ Audio Enhancement
    var first by remember { mutableStateOf(true) }
    var prev by remember { mutableIntStateOf(Island.modeIndex()) }
    var prevMaster by remember { mutableStateOf(AudioFx.master) }
    LaunchedEffect(AudioFx.profile, AudioFx.extreme, AudioFx.master) {
        val cur = Island.modeIndex()
        val was = prev
        val wasMaster = prevMaster
        prev = cur
        prevMaster = AudioFx.master
        if (first) {
            first = false
            return@LaunchedEffect
        }
        if (Island.fxPanel) return@LaunchedEffect
        when {
            !AudioFx.master && wasMaster -> Island.effectOff()
            AudioFx.master && !wasMaster -> Island.sequence(
                listOf(Island.modeMsg(false) to 2200L, Island.modeMsg(true) to 1300L),
            )
            AudioFx.master && was != cur -> Island.modeChanged(was, cur)
        }
    }

    val st = if (inPip || m == null) 0 else if (m.compact) 2 else 1
    val sp = spring<Dp>(dampingRatio = 0.62f, stiffness = 380f)
    val w by animateDpAsState(if (st == 1) 310.dp else 126.dp, sp, label = "iw")
    val h by animateDpAsState(if (st == 1) 64.dp else 37.dp, sp, label = "ih")
    val r by animateDpAsState(if (st == 1) 32.dp else 19.dp, sp, label = "ir")
    val shown by animateFloatAsState(if (st == 0) 0f else 1f, tween(250), label = "ish")
    val aBig by animateFloatAsState(if (st == 1) 1f else 0f, tween(180), label = "iab")
    val aSmall by animateFloatAsState(if (st == 2) 1f else 0f, tween(140), label = "ias")

    val shake = remember { Animatable(0f) }
    var drag by remember { mutableFloatStateOf(0f) }
    val dismissPx = with(LocalDensity.current) { 36.dp.toPx() }
    LaunchedEffect(m?.id) {
        if (m != null && m.shake) {
            repeat(3) {
                shake.animateTo(-9f, tween(45))
                shake.animateTo(9f, tween(45))
            }
            shake.animateTo(0f, tween(45))
        }
    }

    val dark = MaterialTheme.colorScheme.background.luminance() < 0.5f
    val neon = when {
        shownMsg?.shake == true -> Color(0xFFFF4A40)
        shownMsg?.right == 1 -> Color(0xFF34D058)
        else -> Color(0xFF2F9BFF)
    }
    // bùng sáng khi có sự kiện mới rồi dịu xuống
    val pulse = remember { Animatable(0.35f) }
    LaunchedEffect(m?.id) { if (m != null) { pulse.snapTo(1f); pulse.animateTo(0.35f, tween(1400)) } }
    val glow = pulse.value

    Box(Modifier.fillMaxSize()) {
        val s = shownMsg
        if (s != null && shown > 0.01f) {
            Box(
                Modifier
                    .align(Alignment.TopCenter)
                    .windowInsetsPadding(WindowInsets.statusBars)
                    .padding(top = 8.dp)
                    .offset(x = shake.value.dp)
                    .offset { IntOffset(0, drag.roundToInt()) }
                    .alpha(shown)
                    .size(w, h)
                    .drawBehind {   // quầng neon: xanh dương thường, đỏ khi lỗi (rung), xanh lá khi xong
                        if (dark) for (i in 6 downTo 1) {
                            val o = i * 2.dp.toPx()
                            drawRoundRect(
                                neon.copy(alpha = 0.05f * (7 - i) * glow), Offset(-o, -o), Size(size.width + o * 2, size.height + o * 2),
                                CornerRadius(r.toPx() + o),
                            )
                        }
                    }
                    .clip(RoundedCornerShape(r))
                    .background(Color.Black)
                    .border(if (dark) 1.5.dp else 1.dp, if (dark) neon else wa(if (s.xt) 0.55f else 0.16f), RoundedCornerShape(r))
                    // Chạm: island sóng âm mở bảng chỉnh đầy đủ
                    .pointerInput(s.id) {
                        detectTapGestures { if (s.right == 2) Island.openPanel() }
                    }
                    // Vuốt lên để tắt (trừ lúc đang giải mã)
                    .pointerInput(s.id) {
                        var dy = 0f
                        detectVerticalDragGestures(
                            onDragStart = { dy = 0f },
                            onDragEnd = {
                                if (dy < -dismissPx && s.ring == null) Island.dismiss()
                                drag = 0f
                            },
                            onDragCancel = { drag = 0f },
                        ) { _, d ->
                            dy += d
                            drag = if (s.ring == null) dy.coerceAtMost(0f) else 0f
                        }
                    },
            ) {
                if (aSmall > 0.01f) {
                    Row(
                        Modifier
                            .align(Alignment.TopCenter)
                            .requiredWidth(126.dp)
                            .height(37.dp)
                            .alpha(aSmall)
                            .padding(horizontal = 14.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Ico(s.icon, 18.dp)
                        if (s.right == 2) ModeWave(s.mode, 0.62f)
                    }
                }
                if (aBig > 0.01f) {
                    Row(
                        Modifier
                            .align(Alignment.TopCenter)
                            .requiredWidth(310.dp)
                            .height(64.dp)
                            .alpha(aBig)
                            .padding(horizontal = 16.dp),
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        if (s.from >= 0) {
                            SwitchLine(s.from, s.mode)
                        } else {
                            IconDisc(s)
                            Column(Modifier.weight(1f)) {
                                T(s.title, 15, FontWeight.SemiBold, maxLines = 1)
                                T(s.sub, 12, color = wa(0.55f), maxLines = 1)
                            }
                            s.rightText?.let { T(it, 15, FontWeight.Bold) }
                            when (s.right) {
                                1 -> Box(
                                    Modifier.size(30.dp).clip(CircleShape).background(Color.White),
                                    contentAlignment = Alignment.Center,
                                ) { Ico(I.check, 18.dp, Color.Black, 2.6f) }
                                2 -> ModeWave(s.mode)
                                3 -> PlayGlyph(26.dp)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun androidx.compose.foundation.layout.RowScope.SwitchLine(from: Int, to: Int) {
    val names = listOf("Natural", "Sát tai", "Cinema", "Extreme")
    val icons = listOf(I.wave, I.mic, I.film, I.bolt)
    Row(
        Modifier.weight(1f),
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Ico(icons[from.coerceIn(0, 3)], 20.dp)
        Spacer(Modifier.width(6.dp))
        T(names[from.coerceIn(0, 3)], 15, FontWeight.SemiBold)
        Spacer(Modifier.width(12.dp))
        Ico(I.chev, 16.dp, wa(0.6f), 2f)
        Spacer(Modifier.width(12.dp))
        Ico(icons[to.coerceIn(0, 3)], 20.dp)
        Spacer(Modifier.width(6.dp))
        T(names[to.coerceIn(0, 3)], 15, FontWeight.SemiBold)
    }
}
