package com.tuong.cdnmini

import android.content.Context
import android.os.Bundle
import androidx.fragment.app.FragmentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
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
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import kotlinx.coroutines.flow.drop
import android.content.Intent
import androidx.compose.ui.draw.shadow
import android.os.Build
import androidx.core.app.PictureInPictureModeChangedInfo
import com.tuong.cdnmini.pico.AppIsland
import com.tuong.cdnmini.pico.I
import com.tuong.cdnmini.pico.Island
import com.tuong.cdnmini.pico.IslandMsg
import androidx.compose.ui.text.style.TextOverflow
import com.tuong.cdnmini.pico.AudioFx
import com.tuong.cdnmini.pico.PlayerScreen
import com.tuong.cdnmini.pico.FxIsland
import com.tuong.cdnmini.pico.NetCache
import com.tuong.cdnmini.pico.PicoOpt
import com.tuong.cdnmini.pico.Store
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts

class MainActivity : FragmentActivity() {
    override fun onStop() {
        super.onStop()
        Lock.visible = false
        AudioFx.setForeground(false)
        if (!isChangingConfigurations && !Lock.picking) Lock.close()   // rời app là khóa lại 0001
    }

    private var openJob by mutableLongStateOf(0L)   // job được chạm từ thông báo

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        openJob = intent.getLongExtra("job", 0L)
    }

    private var inPip by mutableStateOf(false)

    override fun onStart() {
        super.onStart()
        AudioFx.setForeground(true)
        Lock.visible = !isInPictureInPictureMode
    }

    override fun onDestroy() {
        if (isFinishing) AudioFx.stop()
        super.onDestroy()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (savedInstanceState == null) openJob = intent.getLongExtra("job", 0L)
        // âm thanh, Dynamic Island và tải trước lấy từ Pico
        val app = applicationContext
        Thread { NetCache.purge(app) }.start()
        NetCache.loadOpts(app)
        val store = Store(app)
        AudioFx.init(store)
        PicoOpt.init(store)
        AudioFx.start(this)
        addOnPictureInPictureModeChangedListener { info: PictureInPictureModeChangedInfo -> inPip = info.isInPictureInPictureMode; Lock.visible = !info.isInPictureInPictureMode }
        val api = Api(applicationContext)
        Cache.init(applicationContext)
        Uploads.wake(applicationContext)
        val prefs = getSharedPreferences("ui", Context.MODE_PRIVATE)
        setContent {
            var theme by remember { mutableStateOf(prefs.getString("theme2", "light") ?: "light") }
            val dark = theme == "dark" || (theme == "auto" && isSystemInDarkTheme())
            LaunchedEffect(dark) {
                val bars = androidx.core.view.WindowCompat.getInsetsController(window, window.decorView)
                bars.isAppearanceLightStatusBars = !dark
                bars.isAppearanceLightNavigationBars = !dark
            }
            AppTheme(dark) {
                Surface(Modifier.fillMaxSize()) {
                    var loggedIn by remember { mutableStateOf(api.cookie.isNotEmpty()) }
                    if (loggedIn) Shell(api, theme, { theme = it; prefs.edit().putString("theme2", it).apply() }, openJob, { openJob = 0L }) { loggedIn = false }
                    else Login(api) { loggedIn = true }
                    // vẽ trên mọi màn, kể cả trình phát
                    FxIsland(inPlayer = false, inPip = inPip)
                    AppIsland(inPip)
                    if (Lock.unlocking && !inPip) UnlockAnimation()
                }
            }
        }
    }
}

@Composable
private fun Login(api: Api, done: () -> Unit) {
    var address by remember { mutableStateOf(api.base.ifEmpty { "https://vcdn-dash.anhmuonemsongsao08.workers.dev" }) }
    var password by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    Column(
        Modifier.fillMaxSize().safeDrawingPadding().padding(28.dp),
        verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Image(painterResource(R.drawable.ic_fg), null, Modifier.size(128.dp).clip(RoundedCornerShape(34.dp)).background(Orange))
        Spacer(Modifier.height(14.dp))
        Text("minicdn", fontSize = 34.sp, style = MaterialTheme.typography.headlineLarge)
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
private fun Shell(api: Api, theme: String, setTheme: (String) -> Unit, openJob: Long, opened: () -> Unit, onLogout: () -> Unit) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val state = remember { AppState(api, scope, onLogout) }
    val magnet = remember { MagnetState(context.applicationContext) }
    val vaultMagnet = remember { MagnetState(context.applicationContext, secret = true) }
    val lab = remember { LabState() }
    val snackbar = remember { SnackbarHostState() }
    val owner = LocalLifecycleOwner.current
    LaunchedEffect(owner) {   // tự làm mới khi app đang hiện
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { while (true) { state.refresh(); delay(12_000) } }
    }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    LaunchedEffect(Unit) { if (Build.VERSION.SDK_INT >= 33) permission.launch(android.Manifest.permission.POST_NOTIFICATIONS) }
    // còn phim thường đang chạy thì bật theo dõi để báo cả khi đã thoát app
    val watching = state.jobs.any { it.active && !state.hidden(it) } || state.pending.isNotEmpty()
    LaunchedEffect(watching) { if (watching) WatchService.start(context) }
    LaunchedEffect(openJob) { if (openJob != 0L) { state.stack.clear(); state.tab = 2; state.open(Screen.JobDetail(openJob)); opened() } }
    LaunchedEffect(state.message) {
        if (state.message.isNotEmpty()) { snackbar.showSnackbar(state.message); state.message = "" }
    }
    SecureWindow()
    LaunchedEffect(owner) { owner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { listenProgress(state) } }
    LaunchedEffect(Lock.open) { if (!Lock.open) state.clearVault() }   // khoá lại là quên sạch chỗ đang xem
    val seen = remember { HashMap<Long, String>() }
    LaunchedEffect(state.jobs) {   // báo xong hoặc lỗi trên đảo
        state.jobs.forEach { job ->
            val before = seen.put(job.id, job.state)
            if (before == "run" && (job.state == "ok" || job.state == "bad") && !state.hidden(job)) {
                val bad = job.state == "bad"
                Island.flashAsync(IslandMsg(if (bad) I.bolt else I.film, statusText(job), state.name(job), right = if (bad) 0 else 1, shake = bad), 3200)
            }
        }
    }
    val vault = Lock.open
    // ở gốc 0001 bấm Quay lại là khoá, về app chính
    BackHandler(vault || state.stack.isNotEmpty() || state.tab != 0) {
        if (vault && state.stack.isEmpty() && state.tab == 0) Lock.close() else state.back()
    }
    val screen = state.stack.lastOrNull()
    val pages = rememberSaveableStateHolder()
    val running = if (!vault && screen == null && Island.msg == null) state.jobs.firstOrNull { it.state == "run" && !state.hidden(it) } else null
    Box(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize()) {
            Box(Modifier.weight(1f).padding(top = if (running != null) 34.dp else 0.dp).then(if (screen != null) Modifier.navigationBarsPadding().imePadding() else Modifier)) {
                // key: đổi khu là dựng lại, không để hoạt ảnh chuyển màn kéo nội dung 0001 sang app chính
                key(vault) { AnimatedContent(
                    screen,
                    transitionSpec = { fadeIn(tween(150)) togetherWith fadeOut(tween(90)) },
                    label = "screen",
                ) { target ->
                    Box(Modifier.fillMaxSize()) {
                        Locked(state, state.secret(target)) {
                            when (target) {
                                null -> if (vault) VaultRoot(state) else pages.SaveableStateProvider("tabs") {
                                    val pager = rememberPagerState(initialPage = state.tab) { 4 }
                                    LaunchedEffect(state.tab) { if (pager.targetPage != state.tab) pager.animateScrollToPage(state.tab) }
                                    LaunchedEffect(pager) { snapshotFlow { pager.settledPage }.drop(1).collect { if (!Lock.open) state.tab = it } }
                                    HorizontalPager(pager, Modifier.fillMaxSize(), beyondViewportPageCount = 3) { page ->
                                        Box(Modifier.fillMaxSize()) {
                                            when (page) {
                                                0 -> Report(state)
                                                1 -> FilmsTab(state)
                                                2 -> QueueTab(state)
                                                else -> StoreTab(state)
                                            }
                                        }
                                    }
                                }
                                Screen.Sites -> Sites(state)
                                is Screen.Detail -> DetailScreen(state, target.id)
                                is Screen.Manage -> Library(state, target.site)
                                Screen.Server -> ServerTab(state)
                                Screen.Tools -> ToolsScreen(state)
                                is Screen.Play -> AppTheme(true) { PlayerScreen(state, target.id) }   // trình phát luôn nền tối
                                is Screen.Add -> AddScreen(state, if (vault) vaultMagnet else magnet)
                                is Screen.JobDetail -> JobScreen(state, target.id)
                                is Screen.Subs -> SubsScreen(state, target.id)
                                is Screen.Translate -> TranslateScreen(state, target.id)
                                is Screen.Review -> ReviewScreen(state, target.id)
                                is Screen.ZipSubs -> ZipScreen(state, target.groupId)
                                Screen.Settings -> SettingsScreen(state, theme, setTheme)
                                Screen.Speed -> SpeedScreen(state)
                                Screen.Lab -> LabScreen(state, lab)
                                Screen.HiddenHistory -> HiddenHistory(state)
                            }
                        }
                    }
                } }
            }
            if (screen == null) {
                if (vault) VaultBar(state.tab, { state.tab = it }) { state.open(Screen.Add) }
                else BottomBar(state.tab, { state.tab = it }) { state.open(Screen.Add) }
            }
        }
        Column(Modifier.align(Alignment.TopCenter).statusBarsPadding()) {
            if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (state.error.isNotEmpty() && screen !is Screen.Play) Text(
                state.error, Modifier.padding(horizontal = 16.dp).background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(8.dp),
                color = MaterialTheme.colorScheme.error, fontSize = 12.sp,
            )
        }
        if (running != null) LiveIsland(state, running, Modifier.align(Alignment.TopCenter).statusBarsPadding().padding(horizontal = 12.dp, vertical = 2.dp))
        SnackbarHost(snackbar, Modifier.align(Alignment.BottomCenter).navigationBarsPadding().padding(bottom = if (screen == null) 84.dp else 0.dp))
    }
}

@Composable
private fun BottomBar(tab: Int, select: (Int) -> Unit, add: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    Box(Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal = 14.dp, vertical = 8.dp)) {
        Row(
            Modifier.fillMaxWidth().height(64.dp).shadow(10.dp, RoundedCornerShape(32.dp)).clip(RoundedCornerShape(32.dp))
                .background(colors.surfaceContainer).padding(horizontal = 8.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            @Composable
            fun item(index: Int, name: String, icon: ImageVector, on: Boolean = tab == index, tap: () -> Unit = { select(index) }) {
                Row(
                    (if (on) Modifier.weight(1f, fill = false) else Modifier.width(48.dp)).height(48.dp).clip(RoundedCornerShape(24.dp))
                        .background(if (on) colors.primary else Color.Transparent).clickable(onClick = tap)
                        .animateContentSize(spring(dampingRatio = 0.6f, stiffness = 420f)).padding(horizontal = if (on) 13.dp else 0.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center,
                ) {
                    KeoIcon(icon, name, Modifier.size(25.dp), if (on) colors.onPrimary else colors.onSurface, if (on) colors.onPrimary else colors.primary)
                    if (on) Text(name, Modifier.padding(start = 6.dp), color = colors.onPrimary, fontSize = 13.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            item(0, "Trang chủ", Icons.home)
            item(1, "Phim", Icons.film)
            item(-1, "Thêm phim", Icons.plus, false, add)
            item(2, "Tải", Icons.down)
            item(3, "Kho", Icons.box)
        }
    }
}
