package com.tuong.cdnmini

import android.os.VibrationEffect
import android.os.Vibrator
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathFillType
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tuong.cdnmini.pico.I
import com.tuong.cdnmini.pico.Island
import com.tuong.cdnmini.pico.IslandMsg
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt

private const val END = 3.05f
private const val HIT = 1.35f
private const val GREEN = 1.95f

private fun seg(t: Float, a: Float, b: Float) = ((t - a) / (b - a)).coerceIn(0f, 1f)
private fun spring(k: Float) = if (k >= 1f) 1f else (1.0 - exp(-6.0 * k) * cos(10.0 * k)).toFloat()
private fun mix(a: Float, b: Float, k: Float) = a + (b - a) * k

/** "Mặt nạ phá khoá": đảo nở ra, mặt nạ lao vào ổ khoá, quai gãy, khoá xanh, đảo thu lại. Chạm để bỏ qua. */
@Composable
fun UnlockAnimation() {
    val context = LocalContext.current
    val time = remember { Animatable(0f) }
    fun finish() {
        if (!Lock.unlocking) return
        Lock.open = true
        Lock.unlocking = false
        Island.flashAsync(IslandMsg(I.unlock, "Đã mở 0001", "Đồng bộ", right = 1), 2200)
    }
    LaunchedEffect(Unit) {
        time.animateTo(END, tween((END * 1000).toInt(), easing = LinearEasing))
        finish()
    }
    val t = time.value
    val hit = t >= HIT
    LaunchedEffect(hit) {   // rung mạnh đúng lúc va chạm
        if (hit) context.getSystemService(Vibrator::class.java)
            ?.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 70, 40, 120), intArrayOf(0, 255, 0, 200), -1))
    }
    val g = spring(seg(t, 0.2f, 0.75f)) * (1f - seg(t, 2.8f, END))
    val d = if (hit && t < 1.75f) 1f - seg(t, HIT, 1.75f) else 0f
    val shake = 11f * d * sin((t - HIT) * 75f)
    val label = when {
        t >= GREEN -> "Đã mở 0001"
        hit -> "BÙM!"
        t >= 0.95f -> "Đang phá khoá…"
        else -> "Đang kết nối…"
    }
    Box(
        Modifier.fillMaxSize().background(Color(0xFF0B1A3A).copy(alpha = 0.34f * g.coerceIn(0f, 1f)))
            .clickable(remember { MutableInteractionSource() }, null) { finish() },
    ) {
        if (t in HIT..1.55f) Box(Modifier.fillMaxSize().background(Color(0xFFBFE3FF).copy(alpha = 0.7f * (1f - seg(t, HIT, 1.55f)))))
        val w = mix(150f, 340f, g).dp
        val h = mix(40f, 236f, g).dp
        val corner = RoundedCornerShape(mix(20f, 36f, g.coerceIn(0f, 1f)).dp)
        Column(
            Modifier.align(Alignment.TopCenter).statusBarsPadding().padding(top = 8.dp).offset(x = shake.dp).size(w, h)
                .shadow((10 + 30 * d).dp, corner, ambientColor = Color(0xFF3AA0FF), spotColor = Color(0xFF3AA0FF))
                .clip(corner).background(Color.Black),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            if (t in 0.4f..2.8f && g > 0.6f) {
                Canvas(Modifier.padding(top = 20.dp).size(300.dp, 155.dp).alpha(g.coerceIn(0f, 1f))) { art(t) }
                Text(label, Modifier.padding(top = 14.dp), color = if (t >= GREEN) Color(0xFF34D058) else Color.White, fontSize = 16.sp, fontWeight = FontWeight.ExtraBold, maxLines = 1)
            }
        }
    }
}

/** Vẽ trên lưới 330 x 170, giống ảnh demo. */
private fun DrawScope.art(t: Float) {
    val k0 = size.width / 330f
    scale(k0, k0, Offset.Zero) {
        val green = t >= GREEN
        val col = if (green) Color(0xFF34D058) else Color.White
        val blue = Color(0xFF3AA0FF)
        val bar = Stroke(13f, cap = StrokeCap.Round)
        fun path(data: String) = PathParser().parsePathString(data).toPath()
        when {
            t < HIT -> drawPath(path("M137 82V58a26 26 0 0 1 52 0v24"), col, style = bar)
            !green -> {   // quai gãy đôi văng ra
                val k = seg(t, HIT, GREEN)
                val x = 70f * k
                val y = -40f * sin((PI * k * 0.8).toFloat()) + 30f * k * k
                val a = 1f - seg(t, 1.7f, GREEN)
                translate(-x, y) { rotate(-150f * k, Offset(140f, 55f)) { drawPath(path("M137 76V58a26 26 0 0 1 25 -26"), col, a, style = bar) } }
                translate(x, y) { rotate(150f * k, Offset(186f, 55f)) { drawPath(path("M164 32a26 26 0 0 1 25 26v18"), col, a, style = bar) } }
            }
            else -> {
                val k = spring(seg(t, GREEN, 2.4f))
                drawPath(path("M137 ${82 - 20 * k}V${58 - 14 * k}a26 26 0 0 1 52 0v${24 + 14 * k}"), col, style = bar)
            }
        }
        drawRoundRect(col, Offset(120f, 82f), Size(86f, 68f), CornerRadius(15f))
        drawCircle(Color.Black, 9f, Offset(163f, 112f))
        drawRoundRect(Color.Black, Offset(159f, 115f), Size(8f, 18f), CornerRadius(3f))
        if (t >= 0.55f && t < HIT) {
            val k = seg(t, 0.55f, HIT)
            val bx = mix(-30f, 118f, k.pow(2.6f))
            for (y in listOf(96f, 112f, 128f)) drawLine(blue.copy(alpha = 0.2f + 0.6f * k), Offset(bx - 44 - 30 * k, y), Offset(bx - 50, y), 5f, StrokeCap.Round)
            drawCircle(Color(0xFF4A6CFF), 34f, Offset(bx - 12, 112f))
            translate(bx - 38.4f, 85.6f) { scale(2.2f, 2.2f, Offset.Zero) { drawPath(path("M12,1L21.2,4.8 20,15.5 12,23 4,15.5 2.8,4.8ZM11.4,3h1.2v5.4l-0.6,1.3 -0.6,-1.3ZM5.1,9.4L10.7,11.3 9.6,14 5.6,12.5ZM18.9,9.4L13.3,11.3 14.4,14 18.4,12.5ZM9.4,17.3h5.2L12,20Z").apply { fillType = PathFillType.EvenOdd }, Color.White) } }
        }
        if (t >= HIT && t < 1.85f) {
            val k = seg(t, HIT, 1.85f)
            val o = 1f - k
            val big = 40f + 55f * sqrt(k)
            val star = Path()
            for (i in 0 until 18) {
                val r = if (i % 2 == 0) big else big * 0.4f
                val a = i * PI.toFloat() / 9 + k
                if (i == 0) star.moveTo(130f + r * cos(a), 112f + r * sin(a)) else star.lineTo(130f + r * cos(a), 112f + r * sin(a))
            }
            star.close()
            drawPath(star, Color(0xFF7CC8FF), o)
            drawCircle(Color.White, 26f * o, Offset(130f, 112f))
            drawCircle(Color(0xFF7CC8FF), 40f + 150f * k, Offset(150f, 105f), o, Stroke(8f * o + 0.1f))
            for (a in listOf(0.3f, 1.2f, 2.3f, 3.0f, 3.6f, 4.4f, 5.0f, 5.6f)) {
                val r = 40f + 150f * k
                drawCircle(Color(0xFFFFD34A), 6f * o + 1f, Offset(163f + r * cos(a), 100f + r * sin(a) + 50f * k * k), o)
            }
        }
    }
}
