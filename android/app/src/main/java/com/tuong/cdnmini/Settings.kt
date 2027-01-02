package com.tuong.cdnmini

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import java.time.Instant

private fun left(exp: String): String {
    val t = runCatching { Instant.parse(exp) }.getOrNull() ?: return "không rõ hạn"
    val days = Math.ceil((t.epochSecond - Instant.now().epochSecond) / 86400.0).toLong()
    return if (days < 0) "đã hết hạn" else "còn $days ngày"
}

@Composable
fun SettingsScreen(state: AppState, theme: String, setTheme: (String) -> Unit) {
    var label by remember { mutableStateOf("") }
    var token by remember { mutableStateOf("") }
    var days by remember { mutableStateOf("365") }
    var confirm by remember { mutableStateOf<Pair<String, () -> Unit>?>(null) }
    Page("Cài đặt", state::back) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Block("Giao diện") { Chips(linkedMapOf("auto" to "Tự động", "light" to "Sáng", "dark" to "Tối"), theme, setTheme) }
            PicoSettings()
            Block("Tải file từ máy") {
                val context = androidx.compose.ui.platform.LocalContext.current
                var wifi by remember { mutableStateOf(Uploads.wifiOnly(context)) }
                var limit by remember { mutableStateOf(Uploads.limit(context).toString()) }
                Choice("Mạng", linkedMapOf("" to "Mọi mạng", "1" to "Chỉ Wi-Fi"), if (wifi) "1" else "") {
                    wifi = it == "1"
                    Uploads.setWifiOnly(context, wifi)
                }
                Choice("Tốc độ gửi", linkedMapOf("0" to "Tối đa", "1000000" to "1 MB/s", "300000" to "300 KB/s"), limit) {
                    limit = it
                    Uploads.setLimit(context, it.toLong())
                }
            }
            Block("Tài khoản PikPak") {
                if (state.accounts.isEmpty()) Muted("Chưa có tài khoản.")
                state.accounts.forEach { a ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) { Text(a.label); Muted("${a.hint}, ${left(a.exp)}") }
                        TextButton({ label = a.label }) { Text("Đổi token") }
                        TextButton({ confirm = "Xóa tài khoản ${a.label}?" to { state.act("Đã xóa tài khoản") { state.api.delete("/api/pikpak/${a.id}") } } }) { Text("Xóa", color = Bad) }
                    }
                }
                Field(label, { label = it.take(40) }, "Tên tài khoản")
                OutlinedTextField(token, { token = it }, Modifier.fillMaxWidth(), label = { Text("Token") }, singleLine = true, visualTransformation = PasswordVisualTransformation())
                Choice("Hạn token", linkedMapOf("365" to "1 năm", "180" to "6 tháng", "90" to "3 tháng", "30" to "1 tháng", "0" to "Không rõ"), days) { days = it }
                Button({
                    state.act("Đã lưu tài khoản PikPak") {
                        state.api.post("/api/pikpak", obj("label" to label.trim(), "token" to token.trim(), "days" to days.toInt()))
                        token = ""; label = ""
                    }
                }, enabled = label.isNotBlank() && token.isNotBlank() && !state.busy) { Text("Lưu tài khoản") }
            }
            Block("Ảnh bìa") {
                val missing = state.films.count { it.thumb.isEmpty() }
                Muted("$missing phim chưa có ảnh.")
                OutlinedButton({ state.act("Đã gửi lệnh chụp ảnh") { state.api.post("/api/backfill") } }, enabled = missing > 0) { Text("Chụp ảnh còn thiếu") }
            }
            Block("Phim cũ") {
                Muted("${state.films.count { it.muxed == false }} phim kiểu cũ (hình và tiếng tách riêng). Đóng gói lại không mã hóa lại.")
                OutlinedButton({
                    confirm = "Đóng gói lại mọi phim kiểu cũ? Link master cũ đã chép sẽ không còn dùng được." to
                        { state.act("Đã gửi lệnh đóng gói lại") { state.api.post("/api/repack") } }
                }) { Text("Đóng gói lại") }
            }
            Block("Ứng dụng") {
                Info("Dashboard", state.api.base.removePrefix("https://"))
                OutlinedButton({ state.logout() }) { Text("Đăng xuất") }
            }
        }
    }
    confirm?.let { (text, action) -> Confirm(text, { confirm = null }, action) }
}
