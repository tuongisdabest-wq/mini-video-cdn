package com.tuong.cdnmini

import android.app.PictureInPictureParams
import android.content.Context
import android.content.pm.ActivityInfo
import android.media.AudioManager
import android.os.Build
import android.view.View
import android.view.Window
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.app.PictureInPictureModeChangedInfo
import androidx.core.util.Consumer
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.text.Cue
import androidx.media3.common.text.CueGroup
import androidx.media3.common.Tracks
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import androidx.media3.ui.AspectRatioFrameLayout
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts

private fun clock(ms: Long): String {
    val s = (ms / 1000).coerceAtLeast(0)
    return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s % 3600 / 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
}

/** Toàn màn hình: vuốt mép mới hiện thanh hệ thống, chạm thường vẫn tới app. */
@Suppress("DEPRECATION")
private fun immerse(window: Window) {
    // Android 11 trở xuống cần thêm cờ kiểu cũ, nếu không lần chạm đầu bị hệ thống lấy để hiện thanh nút
    if (Build.VERSION.SDK_INT <= Build.VERSION_CODES.R) window.decorView.systemUiVisibility = window.decorView.systemUiVisibility or
        View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_FULLSCREEN or
        View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or View.SYSTEM_UI_FLAG_LAYOUT_STABLE
    WindowCompat.getInsetsController(window, window.decorView).apply {
        systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        hide(WindowInsetsCompat.Type.systemBars())
    }
}

@Composable
private fun Round(icon: ImageVector, label: String, size: Int = 44, back: Color = Color(0x66000000), tint: Color = Color.White, onClick: () -> Unit) =
    CircleButton(icon, label, size.dp, back, tint, onClick)

@Composable
private fun TextPill(text: String, solid: Boolean = false, onClick: () -> Unit) {
    TextButton(onClick, colors = ButtonDefaults.textButtonColors(containerColor = if (solid) Color.White else Color(0x99000000), contentColor = if (solid) Color.Black else Color.White)) {
        Text(text, fontSize = 12.sp, fontWeight = FontWeight.Bold)
    }
}

/** Thanh mức dọc hiện khi vuốt chỉnh sáng hoặc âm lượng. */
@Composable
private fun Level(value: Float, icon: ImageVector, modifier: Modifier) {
    Column(modifier, horizontalAlignment = Alignment.CenterHorizontally) {
        Box(Modifier.size(6.dp, 140.dp).background(Color(0x44FFFFFF))) {
            Box(Modifier.fillMaxWidth().fillMaxHeight(value.coerceIn(0f, 1f)).align(Alignment.BottomCenter).background(Color.White))
        }
        Icon(icon, null, Modifier.padding(top = 8.dp).size(22.dp), Color.White)
    }
}

/** Trình phát toàn màn hình, xoay ngang, điều khiển tự ẩn. */
@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun PlayerScreen(state: AppState, startId: String) {
    var id by remember { mutableStateOf(startId) }
    val film = state.films.firstOrNull { it.id == id }
    val context = LocalContext.current
    val activity = context as? ComponentActivity
    val owner = LocalLifecycleOwner.current
    val watch = remember { Watch(context) }
    val audio = remember { context.getSystemService(Context.AUDIO_SERVICE) as AudioManager }
    var error by remember { mutableStateOf("") }
    var tracks by remember { mutableStateOf(Tracks.EMPTY) }
    var playing by remember { mutableStateOf(true) }
    var position by remember { mutableLongStateOf(0) }
    var length by remember { mutableLongStateOf(0) }
    var seeking by remember { mutableStateOf<Float?>(null) }
    var controls by remember { mutableStateOf(true) }
    var touched by remember { mutableIntStateOf(0) }
    var menu by remember { mutableStateOf("") }
    var speed by remember { mutableFloatStateOf(1f) }
    var height by remember { mutableIntStateOf(0) }
    var bright by remember { mutableFloatStateOf(.6f) }
    var volume by remember { mutableFloatStateOf(audio.getStreamVolume(AudioManager.STREAM_MUSIC).toFloat() / audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC)) }
    var level by remember { mutableStateOf("") }
    var small by remember { mutableStateOf(activity?.isInPictureInPictureMode == true) }
    var buffering by remember { mutableStateOf(true) }
    val prefs = remember { context.getSharedPreferences("player", Context.MODE_PRIVATE) }
    var resize by remember { mutableIntStateOf(prefs.getInt("resize", 0)) }
    var sound by remember { mutableStateOf(false) }
    var subPanel by remember { mutableStateOf(false) }
    var cues by remember { mutableStateOf(emptyList<Cue>()) }
    var look by remember { mutableStateOf(SubLook.load(prefs)) }
    var local by remember { mutableStateOf<LocalSub?>(null) }
    var localText by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    val pickSub = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        Lock.pickDone()
        activity?.window?.let(::immerse)
        if (uri != null) scope.launch {
            runCatching { LocalSub.open(readFile(context, uri, 5_000_000)) }
                .onSuccess { local = it }.onFailure { state.message = it.message ?: "Không đọc được file" }
        }
    }
    val player = remember {
        ExoPlayer.Builder(context, FxRenderersFactory(context)).build().apply {
            trackSelectionParameters = trackSelectionParameters.buildUpon().setPreferredTextLanguages("vi", "vie").build()
        }
    }

    fun remember() = watch.save(player.currentMediaItem?.mediaId ?: "", player.currentPosition, player.duration.coerceAtLeast(0))
    val episodes = film?.group?.takeIf { it.type == "series" }?.let { g -> state.films.filter { it.group?.id == g.id }.sortedWith(episodeOrder) } ?: emptyList()
    val next = episodes.getOrNull(episodes.indexOfFirst { it.id == id } + 1)
    fun go(to: String) { remember(); id = to; menu = "" }

    DisposableEffect(player, owner) {
        val window = activity?.window
        val bars = window?.let { WindowCompat.getInsetsController(it, it.decorView) }
        val oldLight = bars?.isAppearanceLightStatusBars ?: false
        activity?.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        @Suppress("DEPRECATION") val oldFlags = window?.decorView?.systemUiVisibility ?: 0
        window?.let(::immerse)
        window?.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        // cho video tràn cả vào vùng tai thỏ / đục lỗ, không chừa viền đen
        val oldCutout = if (Build.VERSION.SDK_INT >= 28) window?.attributes?.layoutInDisplayCutoutMode else null
        if (Build.VERSION.SDK_INT >= 28) window?.attributes = window?.attributes?.apply {
            layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        }
        val listener = object : Player.Listener {
            override fun onPlayerError(e: PlaybackException) { error = "Không phát được: ${e.errorCodeName}" }
            override fun onTracksChanged(t: Tracks) { tracks = t }
            override fun onCues(cueGroup: CueGroup) { cues = cueGroup.cues }
            override fun onIsPlayingChanged(isPlaying: Boolean) { playing = isPlaying }
            override fun onPlaybackStateChanged(playbackState: Int) {
                buffering = playbackState == Player.STATE_BUFFERING
                if (playbackState != Player.STATE_ENDED) return
                remember()
                // hết tập thì phát tập kế
                val now = state.films.firstOrNull { it.id == id } ?: return
                if (now.group?.type != "series") return
                val list = state.films.filter { it.group?.id == now.group.id }.sortedWith(episodeOrder)
                list.getOrNull(list.indexOfFirst { it.id == now.id } + 1)?.let { id = it.id }
            }
        }
        val observer = LifecycleEventObserver { _, event -> if (event == Lifecycle.Event.ON_STOP) { remember(); player.pause() } }
        val pip = Consumer<PictureInPictureModeChangedInfo> { small = it.isInPictureInPictureMode }
        player.addListener(listener)
        owner.lifecycle.addObserver(observer)
        activity?.addOnPictureInPictureModeChangedListener(pip)
        onDispose {
            remember()
            activity?.removeOnPictureInPictureModeChangedListener(pip)
            owner.lifecycle.removeObserver(observer)
            player.release()
            window?.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            if (Build.VERSION.SDK_INT >= 28 && oldCutout != null) window?.attributes = window?.attributes?.apply { layoutInDisplayCutoutMode = oldCutout }
            window?.attributes = window?.attributes?.apply { screenBrightness = WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE }
            @Suppress("DEPRECATION") run { window?.decorView?.systemUiVisibility = oldFlags }
            bars?.show(WindowInsetsCompat.Type.systemBars())
            bars?.isAppearanceLightStatusBars = oldLight
            activity?.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
    }
    // xoay máy hoặc chạm có thể làm thanh hệ thống hiện lại, nên ẩn lại
    val orientation = LocalConfiguration.current.orientation
    LaunchedEffect(orientation, controls, menu, small) {
        delay(350)
        if (!small) activity?.window?.let(::immerse)
    }
    val navShown = WindowInsets.areNavigationBarsVisible
    LaunchedEffect(navShown) {
        if (navShown && !small) { delay(2500); activity?.window?.let(::immerse) }
    }
    LaunchedEffect(id, film?.master) {
        val url = film?.master.orEmpty()
        if (url.isNotEmpty()) {
            error = ""; height = 0; cues = emptyList()
            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon().clearOverrides().build()
            val from = watch.get(id)?.takeIf { it.started }?.position ?: 0
            player.setMediaItem(MediaItem.Builder().setMediaId(id).setUri(url).setMimeType(MimeTypes.APPLICATION_M3U8).build(), from)
            player.prepare()
            player.playWhenReady = true
        }
    }
    // đổi tập, hoặc server gắn sub xong (đổi link master) thì bỏ bản xem thử
    LaunchedEffect(id, film?.master) { local = null }
    LaunchedEffect(local) {
        val sub = local ?: return@LaunchedEffect
        while (true) { localText = sub.textAt(player.currentPosition); delay(100) }
    }
    LaunchedEffect(Unit) {
        var tick = 0
        while (true) {
            position = player.currentPosition
            length = player.duration.coerceAtLeast(0)
            if (++tick % 10 == 0 && player.isPlaying) remember()
            delay(500)
        }
    }
    LaunchedEffect(controls, playing, touched, menu, sound, subPanel) { if (controls && playing && menu.isEmpty() && !sound && !subPanel) { delay(4000); controls = false } }
    LaunchedEffect(level, bright, volume) { if (level.isNotEmpty()) { delay(900); level = "" } }

    Box(Modifier.fillMaxSize().background(Color.Black)) {
        AndroidView(
            // phụ đề vẽ ở lớp overlay riêng nên tắt lớp có sẵn của PlayerView
            factory = { PlayerView(it).apply { this.player = player; useController = false; subtitleView?.visibility = View.GONE } },
            modifier = Modifier.fillMaxSize(),
            update = { it.resizeMode = RESIZE[if (small) 0 else resize] },
        )
        SubLayer(if (local == null) cues else localCues(localText), look, small)
        if (small) return@Box
        // chạm để hiện/ẩn, chạm đúp để tua, vuốt dọc nửa trái chỉnh sáng, nửa phải chỉnh âm lượng
        Box(
            Modifier.fillMaxSize()
                .pointerInput(Unit) {
                    detectTapGestures(
                        onTap = { if (sound || subPanel) { sound = false; subPanel = false } else controls = !controls },
                        onDoubleTap = { player.seekTo((player.currentPosition + if (it.x > size.width / 2) 10_000 else -10_000).coerceAtLeast(0)) },
                    )
                }
                .pointerInput(Unit) {
                    var left = true
                    detectVerticalDragGestures(onDragStart = { left = it.x < size.width / 2 }) { change, dy ->
                        change.consume()
                        val step = -dy / size.height
                        if (left) {
                            bright = (bright + step).coerceIn(.02f, 1f); level = "bright"
                            activity?.window?.let { w -> w.attributes = w.attributes.apply { screenBrightness = bright } }
                        } else {
                            val max = audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
                            volume = (volume + step).coerceIn(0f, 1f); level = "volume"
                            audio.setStreamVolume(AudioManager.STREAM_MUSIC, (volume * max).toInt(), 0)
                        }
                    }
                },
        )
        if (level == "bright") Level(bright, Icons.sun, Modifier.align(Alignment.CenterStart).padding(start = 30.dp))
        if (level == "volume") Level(volume, Icons.volume, Modifier.align(Alignment.CenterEnd).padding(end = 30.dp))
        if (buffering && error.isEmpty()) CircularProgressIndicator(Modifier.align(Alignment.Center).size(96.dp), color = Teal, strokeWidth = 3.dp)
        if (error.isNotEmpty()) Column(Modifier.align(Alignment.TopCenter).padding(top = 70.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Text(error, color = Bad)
            TextPill("Thử lại", true) { error = ""; player.prepare(); player.play() }
        }

        if (controls) Box(Modifier.fillMaxSize().safeDrawingPadding().padding(horizontal = 20.dp, vertical = 10.dp)) {
            Row(Modifier.align(Alignment.TopCenter).fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Round(Icons.back, "Quay lại") { state.back() }
                Column(Modifier.weight(1f)) {
                    Text(film?.group?.name ?: film?.title ?: "Phim", color = Color.White, fontWeight = FontWeight.Bold, maxLines = 1)
                    if (film?.group != null) Text("Tập ${film.episode} · ${film.title}", color = Color(0xFFD6D4DC), fontSize = 12.sp, maxLines = 1)
                }
                Round(Icons.sub, "Phụ đề", back = if (subPanel) Orange else Color(0x66000000)) { subPanel = !subPanel; sound = false }
                if (episodes.isNotEmpty()) Round(Icons.list, "Chọn tập") { menu = "list" }
                TextPill(RESIZE_NAMES[resize]) { resize = (resize + 1) % RESIZE.size; prefs.edit().putInt("resize", resize).apply(); touched++ }
                Round(Icons.volume, "Âm thanh", back = if (sound || AudioFx.on) Orange else Color(0x66000000)) { sound = !sound; subPanel = false }
                Round(Icons.pip, "Thu nhỏ") {
                    controls = false
                    runCatching { activity?.enterPictureInPictureMode(PictureInPictureParams.Builder().build()) }
                }
            }
            Row(Modifier.align(Alignment.Center), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(44.dp)) {
                Round(Icons.rewind, "Lùi 10 giây", 58, Color.Transparent) { touched++; player.seekTo((player.currentPosition - 10_000).coerceAtLeast(0)) }
                Round(if (playing) Icons.pause else Icons.play, "Phát hoặc dừng", 72, Orange, OnOrange) {
                    touched++
                    if (player.playbackState == Player.STATE_ENDED) player.seekTo(0)
                    if (player.isPlaying) player.pause() else player.play()
                }
                Round(Icons.forward, "Tới 10 giây", 58, Color.Transparent) { touched++; player.seekTo(player.currentPosition + 10_000) }
            }
            Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth()) {
                Slider(
                    seeking ?: if (length > 0) (position.toFloat() / length).coerceIn(0f, 1f) else 0f,
                    { seeking = it; touched++ },
                    onValueChangeFinished = { seeking?.let { player.seekTo((it * length).toLong()) }; seeking = null },
                    thumb = { Box(Modifier.size(16.dp).background(Orange, CircleShape)) },
                    track = { slider ->
                        SliderDefaults.Track(
                            slider, Modifier.height(5.dp), thumbTrackGapSize = 0.dp, drawStopIndicator = null,
                            colors = SliderDefaults.colors(activeTrackColor = Orange, inactiveTrackColor = Color(0x66FFFFFF)),
                        )
                    },
                )
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("${clock(seeking?.let { (it * length).toLong() } ?: position)} / ${clock(length)}", Modifier.weight(1f), color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    TextPill(if (height == 0) "Tự động" else "${height}p") { menu = "quality" }
                    TextPill("$speed×") { speed = when (speed) { 1f -> 1.25f; 1.25f -> 1.5f; 1.5f -> 2f; else -> 1f }; player.setPlaybackSpeed(speed); touched++ }
                    if (next != null) TextPill("Tập tiếp theo ›", true) { go(next.id) }
                }
            }
        }
        if (sound) SoundPanel(Modifier.align(Alignment.CenterEnd).safeDrawingPadding().padding(end = 16.dp, top = 64.dp, bottom = 16.dp)) { sound = false }
        if (subPanel) SubPanel(
            tracks, look, { look = it; it.save(prefs) },
            { group ->
                val b = player.trackSelectionParameters.buildUpon().setTrackTypeDisabled(C.TRACK_TYPE_TEXT, group == null)
                if (group != null) b.setOverrideForType(TrackSelectionOverride(group.mediaTrackGroup, 0)) else cues = emptyList()
                player.trackSelectionParameters = b.build()
                local = null   // chọn sub của phim thì thôi xem thử
            },
            Modifier.align(Alignment.CenterEnd).safeDrawingPadding().padding(end = 16.dp, top = 64.dp, bottom = 16.dp),
            { Lock.pickStart(); pickSub.launch(arrayOf("*/*")) },
            { local?.let { LocalSubBox(state, id, it) { local = null } } },
        ) { subPanel = false }
        if (menu.isNotEmpty()) AlertDialog(
            onDismissRequest = { menu = "" },
            confirmButton = { TextButton({ menu = "" }) { Text("Đóng") } },
            title = { Text(when (menu) { "list" -> "Chọn tập"; else -> "Chất lượng" }) },
            text = {
                androidx.compose.foundation.lazy.LazyColumn {
                    fun choice(text: String, on: Boolean, pick: () -> Unit) = item {
                        TextButton({ pick(); menu = "" }, Modifier.fillMaxWidth()) { Text(if (on) "✓  $text" else text, Modifier.fillMaxWidth()) }
                    }
                    when (menu) {
                        "list" -> episodes.forEach { e -> choice("Tập ${e.episode} · ${e.title}", e.id == id) { go(e.id) } }
                        else -> {
                            val video = tracks.groups.firstOrNull { it.type == C.TRACK_TYPE_VIDEO }
                            fun set(h: Int) {
                                height = h
                                val builder = player.trackSelectionParameters.buildUpon().clearOverridesOfType(C.TRACK_TYPE_VIDEO)
                                if (video != null) (0 until video.length).firstOrNull { video.getTrackFormat(it).height == h }
                                    ?.let { builder.addOverride(TrackSelectionOverride(video.mediaTrackGroup, it)) }
                                player.trackSelectionParameters = builder.build()
                            }
                            choice("Tự động", height == 0) { set(0) }
                            if (video != null) (0 until video.length).map { video.getTrackFormat(it).height }.filter { it > 0 }.sortedDescending()
                                .forEach { h -> choice("${h}p", height == h) { set(h) } }
                        }
                    }
                }
            },
        )
    }
}

private val RESIZE = listOf(AspectRatioFrameLayout.RESIZE_MODE_FIT, AspectRatioFrameLayout.RESIZE_MODE_ZOOM, AspectRatioFrameLayout.RESIZE_MODE_FILL)
private val RESIZE_NAMES = listOf("Vừa khung", "Lấp đầy", "Giãn")

/** Bảng tăng cường âm thanh ở mép phải. */
@Composable
private fun SoundPanel(modifier: Modifier, close: () -> Unit) {
    val context = LocalContext.current
    Column(
        modifier.width(320.dp).background(Color(0xF2121218), RoundedCornerShape(24.dp))
            .pointerInput(Unit) { detectTapGestures { } }.verticalScroll(rememberScrollState()).padding(18.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Âm thanh", Modifier.weight(1f), color = Color.White, fontWeight = FontWeight.ExtraBold)
            TextButton(close) { Text("✕", color = Color.White) }
        }
        Text("Âm lượng", color = Color(0xFF8B8B9C), fontSize = 12.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Boost.levels.forEach { db -> Pill(if (db == 0) "Gốc" else "+$db dB", Boost.db == db) { Boost.set(context, db) } }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Tăng cường (hợp với tai nghe)", Modifier.weight(1f), color = Color.White, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            Switch(AudioFx.on, { AudioFx.change(context, on = it) })
        }
        if (AudioFx.on) {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf("Tự nhiên", "Giọng nói", "Điện ảnh").forEachIndexed { i, name -> Pill(name, AudioFx.profile == i) { AudioFx.change(context, profile = i) } }
            }
            Tune("Rõ lời thoại", AudioFx.dialogue, 3f) { AudioFx.change(context, dialogue = it) }
            Tune("Âm trầm", AudioFx.bass, 4f) { AudioFx.change(context, bass = it) }
            Tune("Không gian", AudioFx.width, .3f) { AudioFx.change(context, width = it) }
        }
    }
}

@Composable
private fun Tune(name: String, value: Double, range: Float, set: (Double) -> Unit) {
    Column {
        Text(name, color = Color.White, fontSize = 12.sp)
        Slider(value.toFloat(), { set(it.toDouble()) }, valueRange = -range..range)
    }
}
