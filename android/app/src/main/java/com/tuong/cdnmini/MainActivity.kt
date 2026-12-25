package com.tuong.cdnmini

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val api = Api(applicationContext)
        setContent { AppTheme { App(api) } }
    }
}

@Composable
private fun App(api: Api) {
    var loggedIn by remember { mutableStateOf(api.cookie.isNotEmpty()) }
    Surface(Modifier.fillMaxSize()) {
        if (loggedIn) Home(api) { api.logout(); loggedIn = false }
        else Login(api) { loggedIn = true }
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
private fun Home(api: Api, logout: () -> Unit) {
    var tab by remember { mutableIntStateOf(0) }
    var data by remember { mutableStateOf<Data?>(null) }
    var error by remember { mutableStateOf("") }
    var reload by remember { mutableIntStateOf(0) }
    LaunchedEffect(reload) {
        error = ""
        try { data = api.load() }
        catch (e: CancellationException) { throw e }
        catch (e: Unauthorized) { logout() }
        catch (e: Exception) { error = e.message ?: "Không tải được" }
    }
    BackHandler(tab != 0) { tab = 0 }
    Scaffold(
        bottomBar = {
            NavigationBar {
                listOf("Tổng quan" to Icons.home, "Kho site" to Icons.hdd, "Thư viện" to Icons.film).forEachIndexed { i, (name, icon) ->
                    NavigationBarItem(tab == i, { tab = i }, { Icon(icon, null) }, label = { Text(name) })
                }
            }
        },
    ) { pad ->
        Column(Modifier.fillMaxSize().padding(pad).padding(horizontal = 16.dp)) {
            Row(Modifier.fillMaxWidth().padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(listOf("Tổng quan", "Kho site", "Thư viện")[tab], Modifier.weight(1f), style = MaterialTheme.typography.headlineLarge)
                TextButton({ reload++ }) { Text("Tải lại") }
                if (tab == 0) TextButton(logout) { Text("Thoát") }
            }
            if (error.isNotEmpty()) Text(error, Modifier.padding(bottom = 8.dp), color = MaterialTheme.colorScheme.error)
            val d = data
            if (d == null) {
                if (error.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth())
            } else when (tab) {
                0 -> Overview(d) { tab = 1 }
                1 -> Sites(d.sites)
                else -> Library(api, d.films)
            }
        }
    }
}
