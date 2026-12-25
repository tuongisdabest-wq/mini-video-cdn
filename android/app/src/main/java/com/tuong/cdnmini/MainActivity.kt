package com.tuong.cdnmini

import android.content.Context
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val api = Api(applicationContext)
        val prefs = getSharedPreferences("ui", Context.MODE_PRIVATE)
        setContent {
            var theme by remember { mutableStateOf(prefs.getString("theme", "dark") ?: "dark") }
            val dark = theme == "dark" || (theme == "auto" && isSystemInDarkTheme())
            LaunchedEffect(dark) {
                val bars = androidx.core.view.WindowCompat.getInsetsController(window, window.decorView)
                bars.isAppearanceLightStatusBars = !dark
                bars.isAppearanceLightNavigationBars = !dark
            }
            AppTheme(dark) {
                Surface(Modifier.fillMaxSize()) {
                    var loggedIn by remember { mutableStateOf(api.cookie.isNotEmpty()) }
                    if (loggedIn) Shell(api, theme, { theme = it; prefs.edit().putString("theme", it).apply() }) { loggedIn = false }
                    else Login(api) { loggedIn = true }
                }
            }
        }
    }
}

@Composable
private fun Login(api: Api, done: () -> Unit) {
    var address by remember { mutableStateOf(api.base) }
    var password by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    Column(
        Modifier.fillMaxSize().safeDrawingPadding().padding(28.dp),
        verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text("CDN Mini", fontSize = 36.sp, style = MaterialTheme.typography.headlineLarge)
        Spacer(Modifier.height(28.dp))
        OutlinedTextField(
            address, { address = it }, Modifier.fillMaxWidth(), singleLine = true,
            label = { Text("Địa chỉ dashboard") }, placeholder = { Text("vcdn-dash.ten.workers.dev") },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
        )
        Spacer(Modifier.height(10.dp))
        OutlinedTextField(
            password, { password = it }, Modifier.fillMaxWidth(), singleLine = true,
            label = { Text("Mật khẩu") }, visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
        )
        if (error.isNotEmpty()) Text(error, Modifier.padding(top = 10.dp), color = MaterialTheme.colorScheme.error)
        Spacer(Modifier.height(18.dp))
        Button(
            enabled = !busy && address.isNotBlank() && password.isNotEmpty(),
            modifier = Modifier.fillMaxWidth().height(52.dp),
            onClick = {
                busy = true; error = ""
                scope.launch {
                    try { api.login(address, password); done() }
                    catch (e: CancellationException) { throw e }
                    catch (e: Exception) { error = e.message ?: "Không kết nối được" }
                    busy = false
                }
            },
        ) { Text(if (busy) "Đang đăng nhập…" else "Đăng nhập") }
    }
}

@Composable
private fun Shell(api: Api, theme: String, setTheme: (String) -> Unit, onLogout: () -> Unit) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val state = remember { AppState(api, scope, onLogout) }
    val magnet = remember { MagnetState(context.applicationContext) }
    val lab = remember { LabState() }
    val snackbar = remember { SnackbarHostState() }
    val owner = LocalLifecycleOwner.current
    LaunchedEffect(owner) {   // tự làm mới khi app đang hiện
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { while (true) { state.refresh(); delay(12_000) } }
    }
    LaunchedEffect(state.message) {
        if (state.message.isNotEmpty()) { snackbar.showSnackbar(state.message); state.message = "" }
    }
    BackHandler(state.stack.isNotEmpty() || state.tab != 0) { state.back() }
    val screen = state.stack.lastOrNull()
    Scaffold(
        snackbarHost = { SnackbarHost(snackbar) },
        bottomBar = {
            if (screen == null) NavigationBar {
                listOf("Tổng quan" to Icons.home, "Thư viện" to Icons.film, "Hàng đợi" to Icons.list, "Server" to Icons.tv, "Thêm" to Icons.more)
                    .forEachIndexed { i, (name, icon) ->
                        NavigationBarItem(state.tab == i, { state.tab = i }, { Icon(icon, null) }, label = { Text(name, fontSize = 11.sp) })
                    }
            }
        },
    ) { pad ->
        Column(Modifier.fillMaxSize().padding(pad).consumeWindowInsets(pad).imePadding()) {
            if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (state.error.isNotEmpty()) Text(state.error, Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.error, fontSize = 13.sp)
            when (screen) {
                null -> when (state.tab) {
                    0 -> Overview(state)
                    1 -> Library(state)
                    2 -> QueueTab(state)
                    3 -> ServerTab(state)
                    else -> MoreTab(state)
                }
                Screen.Sites -> Sites(state)
                is Screen.Play -> PlayerScreen(state, screen.id)
                is Screen.Add -> AddScreen(state, screen.prefill)
                is Screen.JobDetail -> JobScreen(state, screen.id)
                is Screen.Subs -> SubsScreen(state, screen.id)
                is Screen.ZipSubs -> ZipScreen(state, screen.groupId)
                Screen.Magnet -> MagnetScreen(state, magnet)
                Screen.Settings -> SettingsScreen(state, theme, setTheme)
                Screen.Speed -> SpeedScreen(state)
                Screen.Lab -> LabScreen(state, lab)
            }
        }
    }
}
