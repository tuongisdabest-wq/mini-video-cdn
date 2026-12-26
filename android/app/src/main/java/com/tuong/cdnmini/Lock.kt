package com.tuong.cdnmini

import android.view.WindowManager
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_WEAK
import androidx.biometric.BiometricManager.Authenticators.DEVICE_CREDENTIAL
import androidx.biometric.BiometricPrompt
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity

/** Khóa mục 0001 bằng khóa màn hình của điện thoại (vân tay, khuôn mặt nếu máy cho phép, PIN, hình vẽ). */
object Lock {
    var open by mutableStateOf(false)
    private var asking = false
    private const val WAYS = BIOMETRIC_WEAK or DEVICE_CREDENTIAL

    fun ask(activity: FragmentActivity, fail: (String) -> Unit, done: () -> Unit = {}) {
        if (open) return done()
        if (asking) return
        if (android.os.Build.VERSION.SDK_INT < 28) return fail("Mở 0001 cần Android 9 trở lên")
        if (BiometricManager.from(activity).canAuthenticate(WAYS) != BiometricManager.BIOMETRIC_SUCCESS)
            return fail("Hãy đặt khóa màn hình cho điện thoại để mở 0001")
        asking = true
        val prompt = BiometricPrompt(activity, ContextCompat.getMainExecutor(activity), object : BiometricPrompt.AuthenticationCallback() {
            override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) { asking = false; open = true; done() }
            override fun onAuthenticationError(errorCode: Int, errString: CharSequence) { asking = false }
        })
        prompt.authenticate(BiometricPrompt.PromptInfo.Builder().setTitle("Mở khóa 0001").setAllowedAuthenticators(WAYS).build())
    }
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
 * Màn khóa phủ kín nội dung 0001. Nội dung đã mở một lần thì giữ nguyên bên dưới,
 * để đi chọn file rồi quay lại không mất việc đang làm.
 */
@Composable
fun Locked(state: AppState, secret: Boolean, content: @Composable () -> Unit) {
    if (!secret) return content()
    var opened by remember { mutableStateOf(false) }
    if (Lock.open) opened = true
    Box(Modifier.fillMaxSize()) {
        if (opened || Lock.open) content()
        if (!Lock.open) {
            val activity = LocalContext.current as FragmentActivity
            fun ask() = Lock.ask(activity, { state.message = it })
            LaunchedEffect(Unit) { ask() }
            Surface(Modifier.fillMaxSize()) {
                Column(Modifier.fillMaxSize(), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
                    Text("🔒 0001 đang khóa", fontSize = 21.sp, fontWeight = FontWeight.ExtraBold)
                    Button({ ask() }, Modifier.padding(top = 18.dp)) { Text("Mở khóa") }
                    TextButton({ state.back() }) { Text("Quay lại") }
                }
            }
        }
    }
}
