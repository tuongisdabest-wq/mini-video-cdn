package com.tuong.cdnmini

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.tuong.cdnmini.pico.AudioFx
import com.tuong.cdnmini.pico.Boost
import com.tuong.cdnmini.pico.DeepFxDialog
import com.tuong.cdnmini.pico.Div
import com.tuong.cdnmini.pico.Group
import com.tuong.cdnmini.pico.GroupLabel
import com.tuong.cdnmini.pico.I
import com.tuong.cdnmini.pico.Ico
import com.tuong.cdnmini.pico.PicoOpt
import com.tuong.cdnmini.pico.PicoOptionsDialog
import com.tuong.cdnmini.pico.PicoSettingsGroup
import com.tuong.cdnmini.pico.SRow
import com.tuong.cdnmini.pico.Seg
import com.tuong.cdnmini.pico.Store
import com.tuong.cdnmini.pico.SubRow
import com.tuong.cdnmini.pico.T
import com.tuong.cdnmini.pico.Tile
import com.tuong.cdnmini.pico.Toggle
import com.tuong.cdnmini.pico.wa

/** Mục Âm thanh và Phát giống Cài đặt của Pico (nền tối cố định để chữ trắng đọc được ở cả giao diện sáng). */
@Composable
fun PicoSettings() {
    val ctx = LocalContext.current
    val store = remember { Store(ctx) }
    var dbl by remember { mutableStateOf(store.doubleTap) }
    var deepOpen by remember { mutableStateOf(false) }
    var picoOpen by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { Boost.load(ctx) }
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp)).background(Color.Black).padding(12.dp)) {
        GroupLabel("Phát")
        Group {
            SRow("Chạm đôi để tua 10 giây", I.hand) { Toggle(dbl) { dbl = it; store.doubleTap = it } }
        }
        GroupLabel("Âm thanh")
        Group {
            SRow("Tăng âm lượng (dB)", I.bass) {
                Seg(listOf("Tắt", "+6", "+10"), Boost.levels.indexOf(Boost.db).coerceAtLeast(0), { Boost.set(ctx, Boost.levels[it]) })
            }
            Div(56.dp)
            SubRow(
                "Audio Enhancement", if (PicoOpt.master) "Tạm tắt vì Pico Options đang bật" else null,
                lead = { Tile(I.hp) },
            ) { Toggle(AudioFx.master) { AudioFx.setMaster(it) } }
            Div(56.dp)
            SRow("Tùy biến sâu", I.sliders, onClick = { deepOpen = true }) { Ico(I.chev, 14.dp, wa(0.45f), 2.2f) }
        }
        Spacer(Modifier.height(8.dp))
        T("Chỉ hoạt động khi cắm tai nghe.", 12, color = wa(0.45f), modifier = Modifier.padding(horizontal = 4.dp))
        Spacer(Modifier.height(12.dp))
        PicoSettingsGroup { picoOpen = true }
    }
    if (deepOpen) DeepFxDialog { deepOpen = false }
    if (picoOpen) PicoOptionsDialog { picoOpen = false }
}
