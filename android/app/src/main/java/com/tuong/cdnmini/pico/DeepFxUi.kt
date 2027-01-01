package com.tuong.cdnmini.pico

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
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
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.delay
import kotlin.math.roundToInt

private fun FxTune.copy2(
    bassDb: Double = this.bassDb,
    bassHz: Double = this.bassHz,
    mudCut: Boolean = this.mudCut,
    dlgDb: Double = this.dlgDb,
    trebleDb: Double = this.trebleDb,
    widthAdd: Double = this.widthAdd,
    gainDb: Double = this.gainDb,
) = FxTune(bassDb, bassHz, mudCut, dlgDb, trebleDb, widthAdd, gainDb)

private fun db(v: Double): String {
    val r = (v * 10).roundToInt() / 10.0
    return (if (r > 0) "+" else "") + (if (r == r.toInt().toDouble()) r.toInt().toString() else r.toString()) + " dB"
}

private fun pct(v: Double): String {
    val r = (v * 100).roundToInt()
    return (if (r > 0) "+" else "") + "$r%"
}

private fun bkTime(ms: Long): String =
    if (ms <= 0L) "" else java.text.SimpleDateFormat("dd/MM HH:mm", java.util.Locale.US).format(java.util.Date(ms))

@Composable
fun DeepFxDialog(onClose: () -> Unit) {
    Dialog(
        onDismissRequest = onClose,
        properties = DialogProperties(usePlatformDefaultWidth = false, dismissOnClickOutside = false),
    ) {
        Box(Modifier.fillMaxSize().background(Color.Black)) { DeepFxScreen(onClose) }
    }
}

@Composable
private fun RowScope.ModeCard(name: String, icon: List<String>, on: Boolean, onClick: () -> Unit) {
    val fg = if (on) Color.Black else Color.White
    Column(
        Modifier
            .weight(1f)
            .clip(RoundedCornerShape(14.dp))
            .background(if (on) Color.White else wa(0.08f))
            .clickable { onClick() }
            .padding(vertical = 12.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Ico(icon, 24.dp, fg)
        Spacer(Modifier.height(6.dp))
        T(name, 13, FontWeight.SemiBold, fg)
    }
}

@Composable
private fun Chip(text: String, onClick: () -> Unit) {
    Box(
        Modifier
            .clip(RoundedCornerShape(50))
            .background(wa(0.14f))
            .clickable { onClick() }
            .padding(horizontal = 12.dp, vertical = 7.dp),
    ) { T(text, 12, FontWeight.SemiBold) }
}

@Composable
private fun Module(
    id: String,
    title: String,
    icon: List<String>,
    summary: String,
    openId: String,
    onOpen: (String) -> Unit,
    body: @Composable ColumnScope.() -> Unit,
) {
    val on = openId == id
    Column {
        Row(
            Modifier
                .fillMaxWidth()
                .heightIn(min = 60.dp)
                .clickable { onOpen(if (on) "" else id) }
                .padding(horizontal = 14.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Tile(icon)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                T(title, 16)
                T(summary, 12, color = wa(0.45f), maxLines = 1)
            }
            Box(Modifier.rotate(if (on) 90f else 0f)) { Ico(I.chev, 14.dp, wa(0.45f), 2.2f) }
        }
        if (on) {
            Column(Modifier.fillMaxWidth().background(wa(0.04f)).padding(bottom = 8.dp), content = body)
        }
    }
}

/**
 * Thanh trượt hiển thị giá trị thực (= value + shift). Vạch mờ = mặc định, vạch sáng = giới hạn an toàn.
 * value, min, max, default, safe cùng đơn vị; shift chỉ để đổi sang số hiển thị.
 */
@Composable
private fun TuneSlider(
    label: String,
    value: Double,
    min: Double,
    max: Double,
    default: Double,
    safe: Double,
    shift: Double,
    fmt: (Double) -> String,
    step: Double,
    onChange: (Double) -> Unit,
) {
    val frac = ((value - min) / (max - min)).toFloat()
    val over = value > safe + 1e-6
    Column(Modifier.padding(horizontal = 14.dp, vertical = 6.dp)) {
        Row(verticalAlignment = Alignment.Bottom) {
            T(label, 15, modifier = Modifier.weight(1f))
            T(fmt(value + shift), 15, FontWeight.SemiBold)
        }
        T("Mặc định " + fmt(default + shift), 11, color = wa(0.4f))
        Box(Modifier.fillMaxWidth()) {
            PSlider(frac = frac, onChange = { f ->
                val raw = min + f * (max - min)
                onChange((raw / step).roundToInt() * step)
            })
            Canvas(Modifier.matchParentSize()) {
                val xd = size.width * ((default - min) / (max - min)).toFloat()
                drawLine(wa(0.3f), Offset(xd, size.height * 0.22f), Offset(xd, size.height * 0.78f), strokeWidth = 3f)
                if (safe < max) {
                    val xs = size.width * ((safe - min) / (max - min)).toFloat()
                    drawLine(wa(0.8f), Offset(xs, size.height * 0.28f), Offset(xs, size.height * 0.72f), strokeWidth = 3f)
                }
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
private fun SwitchRow(label: String, on: Boolean, onChange: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = 46.dp).padding(horizontal = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        T(label, 15, modifier = Modifier.weight(1f))
        Toggle(on, onChange)
    }
}

@Composable
private fun ConfirmBox(title: String, text: String, ok: String, onCancel: () -> Unit, onOk: () -> Unit) {
    Box(
        Modifier
            .fillMaxSize()
            .background(Color.Black.copy(alpha = 0.6f))
            .pointerInput(Unit) { detectTapGestures { } },
        contentAlignment = Alignment.Center,
    ) {
        Column(
            Modifier
                .padding(28.dp)
                .fillMaxWidth()
                .clip(RoundedCornerShape(22.dp))
                .background(Color(0xFF151515))
                .padding(22.dp),
        ) {
            T(title, 20, FontWeight.Bold)
            Spacer(Modifier.height(8.dp))
            T(text, 14, color = wa(0.6f))
            Spacer(Modifier.height(18.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Box(
                    Modifier.weight(1f).clip(RoundedCornerShape(12.dp)).background(wa(0.14f))
                        .clickable { onCancel() }.padding(vertical = 13.dp),
                    contentAlignment = Alignment.Center,
                ) { T("Hủy", 15, FontWeight.SemiBold) }
                Box(
                    Modifier.weight(1f).clip(RoundedCornerShape(12.dp)).background(Color.White)
                        .clickable { onOk() }.padding(vertical = 13.dp),
                    contentAlignment = Alignment.Center,
                ) { T(ok, 15, FontWeight.SemiBold, Color.Black) }
            }
        }
    }
}

@Composable
private fun DeepFxScreen(onClose: () -> Unit) {
    var openSec by remember { mutableStateOf("") }
    var asked by remember { mutableStateOf<String?>(null) }
    var undo by remember { mutableIntStateOf(0) }
    var savedAuto by remember { mutableStateOf(false) }
    var tick by remember { mutableIntStateOf(0) }
    val t = AudioFx.tune
    val base = FxLevels.of(AudioFx.level)

    /** Lưu cấu hình hiện tại vào "Tự động" ngay trước thay đổi đầu tiên trong phiên chỉnh này. */
    fun touch() {
        if (!savedAuto) {
            AudioFx.saveBackup("auto")
            savedAuto = true
            tick++
        }
    }

    LaunchedEffect(undo) {
        if (undo > 0) {
            val mine = undo
            delay(6000)
            if (undo == mine) undo = 0
        }
    }

    Box(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.systemBars)) {
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp)) {
            Row(Modifier.padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(
                    Modifier.size(40.dp).clip(CircleShape).background(wa(0.14f)).clickable { onClose() },
                    contentAlignment = Alignment.Center,
                ) { Ico(I.back, 22.dp) }
                Spacer(Modifier.width(12.dp))
                Column {
                    T("Audio Enhancement", 22, FontWeight.Bold)
                    T("Tùy biến sâu, chỉ khi cắm tai nghe", 13, color = wa(0.45f))
                }
            }
            Spacer(Modifier.height(6.dp))
            Group {
                SRow("Bật hiệu ứng", I.hp) { Toggle(AudioFx.master) { AudioFx.setMaster(it) } }
            }

            GroupLabel("Chế độ âm thanh")
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ModeCard("Natural", I.wave, AudioFx.modeSlot == 0) { touch(); AudioFx.setProfile(0) }
                ModeCard("Extreme", I.bolt, AudioFx.modeSlot == 1) { touch(); AudioFx.setExtreme(true) }
                ModeCard("Cinema", I.film, AudioFx.profile == 2) { touch(); AudioFx.setProfile(2) }
            }
            Spacer(Modifier.height(8.dp))
            Row {
                ModeCard("Sát tai", I.mic, AudioFx.profile == 1) { touch(); AudioFx.setProfile(1) }
            }
            if (AudioFx.profile == 1) CloseDeepSliders { touch() }
            GroupLabel("Mức tăng cường (Natural, Extreme, Cinema)")
            Seg(
                listOf("Bình thường", "Cao"), AudioFx.level - 1,
                { touch(); AudioFx.setLevel(it + 1) }, Modifier.fillMaxWidth(),
            )

            GroupLabel("Tùy biến từng phần")
            Group {
                Module(
                    "bass", "Bass", I.bass, db(base.bassMidDb + t.bassDb) + " · " + t.bassHz.roundToInt() + " Hz", openSec,
                    { openSec = it },
                ) {
                    TuneSlider("Độ dày bass (dưới 140 Hz)", t.bassDb, -4.0, 4.0, 0.0, FxTune.SAFE_BASS, base.bassMidDb, ::db, 0.5) {
                        touch(); AudioFx.setTune(t.copy2(bassDb = it))
                    }
                    TuneSlider("Tần số bass", t.bassHz, 100.0, 200.0, 140.0, 200.0, 0.0, { "${it.roundToInt()} Hz" }, 5.0) {
                        touch(); AudioFx.setTune(t.copy2(bassHz = it))
                    }
                    SwitchRow("Cắt ù vùng 300 Hz", t.mudCut) { touch(); AudioFx.setTune(t.copy2(mudCut = it)) }
                }
                Div(56.dp)
                Module(
                    "dlg", "Lời thoại", I.voice,
                    (if (AudioFx.dialogue) "Bật" else "Tắt") + " · " + db(base.dlgMid2Db + t.dlgDb), openSec, { openSec = it },
                ) {
                    SwitchRow("Làm rõ lời thoại", AudioFx.dialogue) { touch(); AudioFx.setDialogue(it) }
                    TuneSlider("Độ rõ giọng (3,2 kHz)", t.dlgDb, -3.0, 3.0, 0.0, FxTune.SAFE_DLG, base.dlgMid2Db, ::db, 0.5) {
                        touch(); AudioFx.setTune(t.copy2(dlgDb = it))
                    }
                }
                Div(56.dp)
                Module(
                    "tre", "Chi tiết", I.spark,
                    (if (AudioFx.ambient) "Bật" else "Tắt") + " · " + db(base.airMidDb + t.trebleDb), openSec, { openSec = it },
                ) {
                    SwitchRow("Thêm chi tiết treble", AudioFx.ambient) { touch(); AudioFx.setAmbient(it) }
                    TuneSlider("Độ sáng treble (8 kHz)", t.trebleDb, -3.0, 3.0, 0.0, FxTune.SAFE_TREBLE, base.airMidDb, ::db, 0.5) {
                        touch(); AudioFx.setTune(t.copy2(trebleDb = it))
                    }
                }
                Div(56.dp)
                Module(
                    "wid", "Không gian", I.spatial,
                    (if (AudioFx.spatial) "Bật" else "Tắt") + " · " + pct(base.widthAdd + t.widthAdd), openSec, { openSec = it },
                ) {
                    SwitchRow("Mở rộng không gian", AudioFx.spatial) { touch(); AudioFx.setSpatial(it) }
                    TuneSlider("Độ rộng thêm", t.widthAdd, -0.3, 0.3, 0.0, FxTune.SAFE_WIDTH, base.widthAdd, ::pct, 0.05) {
                        touch(); AudioFx.setTune(t.copy2(widthAdd = it))
                    }
                }
                Div(56.dp)
                Module("gain", "Âm lượng", I.sliders, db(base.gainDb + t.gainDb), openSec, { openSec = it }) {
                    TuneSlider("Bù âm lượng", t.gainDb, -3.0, 2.0, 0.0, FxTune.SAFE_GAIN, base.gainDb, ::db, 0.5) {
                        touch(); AudioFx.setTune(t.copy2(gainDb = it))
                    }
                }
            }

            Spacer(Modifier.height(6.dp))
            T(
                "Các số là giá trị thực ở mức đang chọn, không phải độ lệch. Voice và Cinema cộng thêm phần riêng ở trên. " +
                    "Vạch mờ là mặc định, vạch sáng là giới hạn an toàn.",
                12, color = wa(0.45f), modifier = Modifier.padding(horizontal = 4.dp),
            )
            GroupLabel("Bản lưu và an toàn")
            // tick chỉ để đọc lại thời gian bản lưu sau khi lưu
            val auto = remember(tick) { AudioFx.backupTime("auto") }
            val mine = remember(tick) { AudioFx.backupTime("user") }
            Group {
                BackupRow("Mặc định của Pico", "Không thể xóa") { asked = "default" }
                if (auto > 0L) {
                    Div(56.dp)
                    BackupRow("Tự động, trước khi chỉnh", bkTime(auto)) { asked = "auto" }
                }
                if (mine > 0L) {
                    Div(56.dp)
                    BackupRow("Bản của tôi", bkTime(mine)) { asked = "user" }
                }
            }
            Spacer(Modifier.height(10.dp))
            Row {
                Chip("Lưu cấu hình hiện tại") {
                    AudioFx.saveBackup("user")
                    tick++
                }
            }
            Spacer(Modifier.height(8.dp))
            T(
                "Limiter luôn bật để chặn đỉnh. Vạch trắng trên thanh trượt là giới hạn an toàn; kéo qua đó dễ bị vỡ tiếng.",
                12, color = wa(0.45f), modifier = Modifier.padding(horizontal = 4.dp),
            )
            Spacer(Modifier.height(40.dp))
        }

        if (undo > 0) {
            Row(
                Modifier
                    .align(Alignment.BottomCenter)
                    .padding(20.dp)
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(Color.White)
                    .padding(horizontal = 14.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                T("Đã khôi phục", 14, FontWeight.SemiBold, Color.Black, Modifier.weight(1f))
                Row(
                    Modifier.clickable {
                        AudioFx.restoreBackup("prev")
                        undo = 0
                        tick++
                    },
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Ico(I.undo, 18.dp, Color.Black, 2f)
                    Spacer(Modifier.width(6.dp))
                    T("Hoàn tác", 14, FontWeight.SemiBold, Color.Black)
                }
            }
        }

        asked?.let { k ->
            ConfirmBox(
                if (k == "default") "Khôi phục mặc định?" else "Khôi phục bản lưu?",
                if (k == "default") {
                    "Mọi tùy chỉnh sâu về giá trị gốc của Pico. Cấu hình hiện tại được lưu lại nên bạn hoàn tác được."
                } else {
                    "Thay cấu hình hiện tại bằng bản đã lưu. Cấu hình hiện tại được lưu lại nên bạn hoàn tác được."
                },
                "Khôi phục",
                onCancel = { asked = null },
            ) {
                touch()
                AudioFx.saveBackup("prev")
                if (k == "default") AudioFx.resetDefaults() else AudioFx.restoreBackup(k)
                asked = null
                undo++
                tick++
            }
        }
    }
}

@Composable
private fun BackupRow(title: String, sub: String, onRestore: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = 60.dp).padding(horizontal = 14.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Tile(I.rotate)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            T(title, 16)
            T(sub, 12, color = wa(0.45f))
        }
        Chip("Khôi phục", onRestore)
    }
}
