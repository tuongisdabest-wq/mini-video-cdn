package com.tuong.cdnmini

import android.view.WindowManager
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.fragment.app.FragmentActivity

/** Mục 0001 ẩn hoàn toàn. Chỉ vào được bằng ô cài đặt nhanh "Máy tính". */
object Lock {
    var open by mutableStateOf(false)
    var unlocking by mutableStateOf(false)   // đang chạy hoạt ảnh phá khoá
    var picking = false        // đang mở hộp chọn file của chính app: chưa khóa lại
        private set
    private var pickedAt = 0L

    fun pickStart() { picking = true; pickedAt = android.os.SystemClock.elapsedRealtime() }
    fun pickDone() {
        if (picking && android.os.SystemClock.elapsedRealtime() - pickedAt > 180_000) close()   // bỏ đó quá 3 phút
        picking = false
    }
    fun close() { open = false; unlocking = false }

    /** App đang hiện trên màn hình (không tính cửa sổ nhỏ PiP); ô cài đặt nhanh chỉ có tác dụng khi đó. */
    var visible = false
}

/** Đang mở khóa thì chặn chụp màn hình và che ở đa nhiệm. */
@Composable
fun SecureWindow() {
    val activity = LocalContext.current as FragmentActivity
    DisposableEffect(Lock.open) {
        if (Lock.open) activity.window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        else activity.window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
        onDispose { }
    }
}

/**
 * Che nội dung 0001 khi đang khóa, không gợi ý cách mở. Nội dung đã mở một lần thì giữ nguyên bên dưới,
 * để đi chọn file rồi quay lại không mất việc đang làm.
 */
@Composable
fun Locked(state: AppState, secret: Boolean, content: @Composable () -> Unit) {
    if (!secret) return content()
    var opened by remember { mutableStateOf(false) }
    if (Lock.open) opened = true
    Box(Modifier.fillMaxSize()) {
        if (opened || Lock.open) content()
        if (!Lock.open) Surface(Modifier.fillMaxSize()) {
            Column(Modifier.fillMaxSize(), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
                Text("Nội dung đang ẩn", fontSize = 19.sp, fontWeight = FontWeight.ExtraBold)
                TextButton({ state.back() }) { Text("Quay lại") }
            }
        }
    }
}
