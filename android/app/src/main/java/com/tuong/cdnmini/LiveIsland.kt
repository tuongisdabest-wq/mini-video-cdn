package com.tuong.cdnmini

import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.spring
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Đảo sống: thu nhỏ hiện % và thời gian, chạm thì nở ra. */
@Composable
fun LiveIsland(state: AppState, job: Job, modifier: Modifier = Modifier) {
    var open by remember { mutableStateOf(false) }
    val now = rememberNow()
    val l = live(state, job, now)
    val accent = if (l.stale) Color(0xFFE0A23B) else Color(0xFF4D9BFF)
    Box(
        modifier.clip(RoundedCornerShape(if (open) 30.dp else 16.dp)).background(Color.Black)
            .clickable { open = !open }
            .animateContentSize(spring(dampingRatio = 0.62f, stiffness = 380f)),
    ) {
        if (!open) Row(Modifier.width(190.dp).height(32.dp).padding(horizontal = 14.dp), Arrangement.SpaceBetween, Alignment.CenterVertically) {
            Text("↓ ${l.percent}%", color = accent, fontSize = 12.sp, fontWeight = FontWeight.Bold)
            Text(if (l.stale) "đang chờ" else l.left.removePrefix("đã chạy "), color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.Bold, maxLines = 1)
        } else Column(Modifier.fillMaxWidth().padding(18.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(state.name(job), color = Color.White, fontWeight = FontWeight.Bold, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(l.line, color = Color(0xFF8D9AB5), fontSize = 12.sp, maxLines = 1)
                }
                Text("${l.percent}%", color = Color.White, fontWeight = FontWeight.ExtraBold, fontSize = 22.sp)
            }
            LinearProgressIndicator({ l.percent / 100f }, Modifier.fillMaxWidth().padding(vertical = 10.dp).height(6.dp), color = accent, gapSize = 0.dp, drawStopIndicator = {})
            Text(l.left, color = Color(0xFF8D9AB5), fontSize = 12.sp)
            Row(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                FilledTonalButton({ open = false }, Modifier.weight(1f)) { Text("Thu lại") }
                Button({ open = false; state.open(Screen.JobDetail(job.id)) }, Modifier.weight(1f)) { Text("Xem chi tiết") }
            }
        }
    }
}
