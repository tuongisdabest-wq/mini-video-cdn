package com.tuong.cdnmini

import android.os.VibrationEffect
import android.os.Vibrator
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private const val END = 1.35f
private const val EQUALS = 0.9f
private val TYPED = listOf("0", "+", "0", "+", "0", "+", "1")

/** "Máy tính": hiện một chiếc máy tính tự bấm 0+0+0+1, bấm "=" thì vào. Nhìn như máy tính thật; chạm để bỏ qua. */
@Composable
fun UnlockAnimation() {
    val context = LocalContext.current
    val time = remember { Animatable(0f) }
    fun finish() {
        if (!Lock.unlocking) return
        Lock.open = true
        Lock.unlocking = false
    }
    LaunchedEffect(Unit) {
        time.animateTo(END, tween((END * 1000).toInt(), easing = LinearEasing))
        finish()
    }
    val t = time.value
    val typed = ((t - 0.1f) / 0.1f).toInt().coerceIn(0, TYPED.size)
    val equals = t >= EQUALS
    LaunchedEffect(typed, equals) {   // mỗi phím một nhịp rung nhẹ
        if (typed > 0) context.getSystemService(Vibrator::class.java)
            ?.vibrate(VibrationEffect.createOneShot(if (equals) 60 else 12, if (equals) 220 else 90))
    }
    val pressed = if (equals) "=" else TYPED.getOrNull(typed - 1)
    Box(
        Modifier.fillMaxSize().background(Color(0xCC000000))
            .clickable(remember { MutableInteractionSource() }, null) { finish() },
        contentAlignment = Alignment.Center,
    ) {
        Column(
            Modifier.width(260.dp).clip(RoundedCornerShape(28.dp)).background(Color(0xFF17181C)).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Text(
                if (equals) "1" else TYPED.take(typed).joinToString("").ifEmpty { "0" },
                Modifier.fillMaxWidth().padding(vertical = 10.dp),
                color = if (equals) Color(0xFF34D058) else Color.White, fontSize = 34.sp, fontWeight = FontWeight.Light,
                textAlign = androidx.compose.ui.text.style.TextAlign.End, maxLines = 1,
            )
            listOf("789÷", "456×", "123−", "0.=+").forEach { row ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    row.forEach { c ->
                        val key = c.toString()
                        val op = key in listOf("÷", "×", "−", "+", "=")
                        Box(
                            Modifier.size(50.dp).clip(RoundedCornerShape(25.dp))
                                .background(if (key == pressed) Color.White else if (op) Orange else Color(0xFF2C2E35)),
                            contentAlignment = Alignment.Center,
                        ) { Text(key, color = if (key == pressed) Color.Black else Color.White, fontSize = 20.sp) }
                    }
                }
            }
        }
    }
}
