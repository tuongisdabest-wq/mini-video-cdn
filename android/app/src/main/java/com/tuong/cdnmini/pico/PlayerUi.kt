package com.tuong.cdnmini.pico

import android.app.PictureInPictureParams
import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.graphics.Typeface
import android.util.Rational
import android.view.View
import android.view.Window
import android.view.WindowManager
import android.content.Context
import androidx.core.app.PictureInPictureModeChangedInfo
import androidx.core.util.Consumer
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import com.tuong.cdnmini.AppState
import com.tuong.cdnmini.LocalSub
import com.tuong.cdnmini.LocalSubBox
import com.tuong.cdnmini.Lock
import com.tuong.cdnmini.Watch
import com.tuong.cdnmini.episodeOrder
import com.tuong.cdnmini.localCues
import com.tuong.cdnmini.readFile
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.launch
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.text.Cue
import androidx.media3.common.text.CueGroup
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.okhttp.OkHttpDataSource
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.SeekParameters
import androidx.media3.ui.AspectRatioFrameLayout
import androidx.media3.ui.CaptionStyleCompat
import androidx.media3.ui.PlayerView
import androidx.media3.ui.SubtitleView
import kotlinx.coroutines.delay
import java.util.Locale

private fun fmtTime(ms: Long): String {
    val t = (ms / 1000).coerceAtLeast(0)
    val h = t / 3600
    val m = t / 60 % 60
    val s = t % 60
    return if (h > 0) String.format(Locale.US, "%d:%02d:%02d", h, m, s)
    else String.format(Locale.US, "%02d:%02d", m, s)
}

private fun trackLabel(g: Tracks.Group, idx: Int): String {
    val f = g.getTrackFormat(0)
    f.label?.let { if (it.isNotBlank()) return it }
    f.language?.let {
        val n = Locale.forLanguageTag(it).displayLanguage
        if (n.isNotBlank()) return n
    }
    return "Phụ đề ${idx + 1}"
}

/** Tên track âm thanh: ưu tiên tên do file đặt (MKV "Track name"), rồi đến ngôn ngữ, cuối cùng là số thứ tự. */
private fun audioName(f: Format, idx: Int): String {
    f.label?.let { if (it.isNotBlank()) return it }
    f.language?.let {
        if (it != "und" && it != "zxx") {
            val n = Locale.forLanguageTag(it).displayLanguage
            if (n.isNotBlank()) return n.replaceFirstChar { c -> c.uppercase() }
        }
    }
    return "Âm thanh ${idx + 1}"
}

/** Dòng phụ: định dạng + số kênh, vd "E-AC-3 · 5.1". */
private fun audioInfo(f: Format): String {
    val codec = when (f.sampleMimeType) {
        MimeTypes.AUDIO_AC3 -> "AC-3"
        MimeTypes.AUDIO_E_AC3 -> "E-AC-3"
        MimeTypes.AUDIO_E_AC3_JOC -> "Dolby Atmos"
        MimeTypes.AUDIO_TRUEHD -> "TrueHD"
        MimeTypes.AUDIO_DTS -> "DTS"
        MimeTypes.AUDIO_DTS_HD -> "DTS-HD"
        MimeTypes.AUDIO_DTS_EXPRESS -> "DTS Express"
        MimeTypes.AUDIO_AAC -> "AAC"
        MimeTypes.AUDIO_OPUS -> "Opus"
        MimeTypes.AUDIO_VORBIS -> "Vorbis"
        MimeTypes.AUDIO_FLAC -> "FLAC"
        MimeTypes.AUDIO_MPEG, MimeTypes.AUDIO_MPEG_L2 -> "MP3"
        else -> f.sampleMimeType?.substringAfter('/')?.uppercase().orEmpty()
    }
    val ch = when (f.channelCount) {
        Format.NO_VALUE -> ""
        1 -> "Mono"
        2 -> "Stereo"
        6 -> "5.1"
        8 -> "7.1"
        else -> "${f.channelCount} kênh"
    }
    return listOf(codec, ch).filter { it.isNotEmpty() }.joinToString(" · ")
}

private val ratios = listOf(
    AspectRatioFrameLayout.RESIZE_MODE_FIT,
    AspectRatioFrameLayout.RESIZE_MODE_ZOOM,
    AspectRatioFrameLayout.RESIZE_MODE_FILL,
)
private val resizeNames = listOf("Vừa khung", "Lấp màn hình", "Giãn")
private val speedList = listOf(0.5f, 0.75f, 1f, 1.25f, 1.5f, 2f)

private const val VLC_UA = "VLC/3.0.21 LibVLC/3.0.21"

/** Toàn màn hình: vuốt mép mới hiện thanh hệ thống. */
private fun immerse(window: Window) {
    WindowCompat.getInsetsController(window, window.decorView).apply {
        systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        hide(WindowInsetsCompat.Type.systemBars())
    }
}

@Composable
fun PlayerScreen(state: AppState, startId: String) {
    val ctx = LocalContext.current
    val activity = ctx as ComponentActivity
    val store = remember { Store(ctx) }
    val watch = remember { Watch(ctx) }
    var id by remember { mutableStateOf(startId) }
    val film = state.films.firstOrNull { it.id == id }
    val url = film?.master.orEmpty()
    if (film == null || url.isEmpty()) {
        Box(Modifier.fillMaxSize().background(Color.Black), contentAlignment = Alignment.Center) { T("Phim chưa phát được", 16) }
        BackHandler { state.back() }
        return
    }
    val title = film.group?.let { "${it.name} · Tập ${film.episode} · ${film.title}" } ?: film.title
    val secret = state.secretFilm(id)
    val episodes = film.group?.takeIf { it.type == "series" }
        ?.let { g -> state.films.filter { it.group?.id == g.id }.sortedWith(episodeOrder) } ?: emptyList()
    val next = if (episodes.isEmpty()) null else episodes.getOrNull(episodes.indexOfFirst { it.id == id } + 1)
    val latestNext by rememberUpdatedState(next)
    var cdnUpstream by remember(url) { mutableStateOf<DataSource.Factory?>(null) }
    val player = remember(url) {
        val client = OkHttpClient.Builder()
            .followRedirects(true)
            .followSslRedirects(true)
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.SECONDS)
            .build()
        val http = OkHttpDataSource.Factory(client).setUserAgent(VLC_UA)
        val net = DefaultDataSource.Factory(ctx, http)
        NetCache.touch(ctx, url)
        cdnUpstream = net
        newPlayer(ctx, NetCache.factory(ctx, net), local = false, cdn = true, fast = secret)
            .apply {
                trackSelectionParameters = trackSelectionParameters.buildUpon()
                    .setPreferredTextLanguages("vi", "vie")
                    .build()
                val from = watch.get(id)?.takeIf { it.started }?.position ?: 0L
                setMediaItem(MediaItem.Builder().setUri(url).setMimeType(MimeTypes.APPLICATION_M3U8).build(), from)
                setPlaybackSpeed(store.speed)
                playWhenReady = true
                prepare()
            }
    }

    LaunchedEffect(player) {
        val up = cdnUpstream ?: return@LaunchedEffect
        NetCache.prefetch(ctx, player, url, up, fast = secret)
    }

    var playing by remember { mutableStateOf(true) }
    var buffering by remember { mutableStateOf(true) }
    var pos by remember { mutableLongStateOf(0L) }
    var dur by remember { mutableLongStateOf(0L) }
    var controls by remember { mutableStateOf(true) }
    var poke by remember { mutableIntStateOf(0) }
    var panel by remember { mutableIntStateOf(0) } // 0 không, 1 phụ đề, 2 tốc độ, 3 cài đặt, 4 âm thanh
    var resize by remember { mutableIntStateOf(store.resize) }
    var speed by remember { mutableFloatStateOf(store.speed) }
    var tracks by remember { mutableStateOf(Tracks.EMPTY) }
    var error by remember { mutableStateOf<String?>(null) }
    var bold by remember { mutableStateOf(store.subBold) }
    var sizeIdx by remember { mutableIntStateOf(store.subSize) }
    var bottom by remember { mutableFloatStateOf(store.subBottom) }
    var local by remember(url) { mutableStateOf<LocalSub?>(null) }
    var localText by remember(url) { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    var inPip by remember { mutableStateOf(activity.isInPictureInPictureMode) }
    var seekShow by remember { mutableStateOf(false) }
    var seekRight by remember { mutableStateOf(true) }
    var seekAcc by remember { mutableIntStateOf(0) }
    var seekTick by remember { mutableIntStateOf(0) }
    var drag by remember { mutableStateOf<Float?>(null) }
    var cues by remember(url) { mutableStateOf(emptyList<Cue>()) }
    var seeking by remember(player) { mutableStateOf(false) }   // đang chờ hình sau khi tua

    // giữ đúng mã phim của trình phát này, kể cả khi vừa bấm sang tập khác
    val playerId = remember(player) { id }
    fun save() {
        watch.save(playerId, player.currentPosition, player.duration.coerceAtLeast(0))
    }

    fun pip() {
        val v = player.videoSize
        val r = if (v.width > 0 && v.height > 0) (v.width * v.pixelWidthHeightRatio) / v.height else 16f / 9f
        val rc = r.coerceIn(0.45f, 2.3f)
        val params = PictureInPictureParams.Builder()
            .setAspectRatio(Rational((rc * 1000).toInt(), 1000))
            .setAutoEnterEnabled(player.isPlaying && !secret)
            .build()
        activity.setPictureInPictureParams(params)
    }

    fun doSeek(right: Boolean) {
        val d = if (right) 10_000L else -10_000L
        val max = if (player.duration > 0) player.duration else Long.MAX_VALUE
        player.setSeekParameters(SeekParameters.DEFAULT) // nút ±10 giây: tua đúng giây
        player.seekTo((player.currentPosition + d).coerceIn(0L, max))
        seekAcc = if (seekShow && seekRight == right) seekAcc + 10 else 10
        seekRight = right
        seekTick++
        poke++
    }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        Lock.pickDone()
        immerse(activity.window)
        if (uri != null) scope.launch {
            runCatching { LocalSub.open(readFile(ctx, uri, 5_000_000)) }
                .onSuccess { local = it }.onFailure { state.message = it.message ?: "Không đọc được file" }
        }
    }

    DisposableEffect(player) {
        val l = object : Player.Listener {
            override fun onIsPlayingChanged(isPlaying: Boolean) {
                playing = isPlaying
                if (!isPlaying) save()
                pip()
            }

            override fun onPlaybackStateChanged(state: Int) {
                buffering = state == Player.STATE_BUFFERING
                if (state == Player.STATE_READY || state == Player.STATE_ENDED) seeking = false
                if (state == Player.STATE_ENDED) {
                    controls = true
                    save()
                    Thread { NetCache.finished(ctx.applicationContext, url) }.start()
                    // Phim bộ: hết tập thì tự sang tập kế
                    latestNext?.let { id = it.id }
                }
            }

            override fun onPositionDiscontinuity(oldPosition: Player.PositionInfo, newPosition: Player.PositionInfo, reason: Int) {
                if (reason == Player.DISCONTINUITY_REASON_SEEK) seeking = true
            }

            override fun onTracksChanged(t: Tracks) {
                tracks = t
            }

            override fun onVideoSizeChanged(videoSize: androidx.media3.common.VideoSize) {
                pip()
            }

            override fun onPlayerError(e: PlaybackException) {
                error = e.errorCodeName + (e.cause?.message?.let { ": $it" } ?: "")
            }

            override fun onCues(cueGroup: CueGroup) {
                cues = cueGroup.cues
            }
        }
        player.addListener(l)
        onDispose {
            save()
            player.removeListener(l)
            player.release()
            // Rời trình phát thì tắt tự vào PiP, nếu không về trang chủ vẫn bị thu nhỏ
            activity.setPictureInPictureParams(PictureInPictureParams.Builder().setAutoEnterEnabled(false).build())
        }
    }

    DisposableEffect(player) {
        val obs = LifecycleEventObserver { _, e ->
            if (e == Lifecycle.Event.ON_STOP && !activity.isInPictureInPictureMode) {
                player.pause()
                save()
            }
        }
        activity.lifecycle.addObserver(obs)
        onDispose { activity.lifecycle.removeObserver(obs) }
    }

    DisposableEffect(Unit) {
        val window = activity.window
        val bars = WindowCompat.getInsetsController(window, window.decorView)
        val oldLight = bars.isAppearanceLightStatusBars
        val oldCutout = window.attributes.layoutInDisplayCutoutMode
        activity.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_PORTRAIT   // không tự xoay ngang: muốn ngang thì bấm nút xoay
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.attributes = window.attributes.apply { layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES }
        immerse(window)
        val pipListener = Consumer<PictureInPictureModeChangedInfo> { inPip = it.isInPictureInPictureMode }
        activity.addOnPictureInPictureModeChangedListener(pipListener)
        onDispose {
            activity.removeOnPictureInPictureModeChangedListener(pipListener)
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            window.attributes = window.attributes.apply {
                layoutInDisplayCutoutMode = oldCutout
                screenBrightness = WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE
            }
            bars.show(WindowInsetsCompat.Type.systemBars())
            bars.isAppearanceLightStatusBars = oldLight
            activity.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
    }
    // Island sóng âm: đếm 5 giây từ lúc mở video, phát hay tạm dừng đều tính
    LaunchedEffect(player) {
        Island.playWave(5000L)
    }

    LaunchedEffect(player) {
        var n = 0
        while (true) {
            pos = player.currentPosition
            val d = player.duration
            dur = if (d == C.TIME_UNSET || d < 0) 0L else d
            n++
            if (n % 20 == 0 && player.isPlaying) save()
            delay(250)
        }
    }

    // Đang kéo thanh tua thì hiện luôn hình tại chỗ ngón tay (tạm dừng tiếng, thả ra phát tiếp)
    val dragging = drag != null
    LaunchedEffect(player, dragging) {
        if (!dragging) return@LaunchedEffect
        val resume = player.playWhenReady
        player.pause()
        var last = -1f
        var shownAt = -1f
        try {
            while (true) {
                val f = drag ?: break
                val d = player.duration
                if (d > 0 && f != shownAt) {
                    val t = (f * d).toLong()
                    // đã có trong bộ đệm thì hiện ngay; chưa có thì đợi ngón tay dừng rồi mới tải
                    val cached = NetCache.progress?.complete == true || t in (player.currentPosition - 30_000L)..player.bufferedPosition
                    if (cached || f == last) {
                        player.setSeekParameters(SeekParameters.CLOSEST_SYNC)
                        player.seekTo(t)
                        shownAt = f
                    }
                }
                last = f
                delay(120)
            }
        } finally {
            if (resume) player.play()
        }
    }

    // 0001: tua thì không hiện vòng xoay; mạng nghẽn khi đang xem thì chờ hơn 0,35 giây mới hiện
    var spinner by remember { mutableStateOf(true) }
    LaunchedEffect(buffering) {
        if (buffering && secret) delay(350)
        spinner = buffering
    }

    LaunchedEffect(controls, playing, panel, poke) {
        if (controls && playing && panel == 0) {
            delay(3500)
            controls = false
        }
    }

    LaunchedEffect(seekTick) {
        if (seekTick > 0) {
            seekShow = true
            delay(900)
            seekShow = false
            seekAcc = 0
        }
    }

    LaunchedEffect(local) {
        val sub = local ?: return@LaunchedEffect
        while (true) { localText = sub.textAt(player.currentPosition); delay(100) }
    }
    val portrait = LocalConfiguration.current.orientation == Configuration.ORIENTATION_PORTRAIT
    // xoay máy hoặc chạm có thể làm thanh hệ thống hiện lại, nên ẩn lại
    LaunchedEffect(portrait, controls, panel, inPip) {
        delay(350)
        if (!inPip) immerse(activity.window)
    }
    fun rotate() {
        activity.requestedOrientation =
            if (portrait) ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
            else ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
        poke++
    }

    BackHandler(enabled = !inPip) {
        if (panel != 0) panel = 0 else state.back()
    }

    val audioGroups = tracks.groups.filter { it.type == C.TRACK_TYPE_AUDIO }
    val dblEnabled = store.doubleTap
    val subBottom = if (controls && !inPip) bottom + (if (NetCache.progress != null) 0.36f else 0.17f) else bottom

    Box(Modifier.fillMaxSize().background(Color.Black)) {
        // Video
        AndroidView(
            modifier = Modifier.fillMaxSize(),
            factory = { c ->
                val exo = player
                PlayerView(c).apply {
                    useController = false
                    this.player = exo
                    keepScreenOn = true
                    subtitleView?.visibility = View.GONE
                    setBackgroundColor(android.graphics.Color.BLACK)
                }
            },
            update = { it.player = player; it.resizeMode = ratios[if (inPip) 0 else resize] },
        )

        // Phụ đề phủ toàn màn hình (không bị cắt khi zoom)
        AndroidView(
            modifier = Modifier.fillMaxSize(),
            factory = { c -> SubtitleView(c) },
            update = { sv ->
                sv.setStyle(
                    CaptionStyleCompat(
                        android.graphics.Color.WHITE,
                        android.graphics.Color.TRANSPARENT,
                        android.graphics.Color.TRANSPARENT,
                        CaptionStyleCompat.EDGE_TYPE_OUTLINE,
                        android.graphics.Color.BLACK,
                        Typeface.create(Typeface.DEFAULT, if (bold) 800 else 400, false),
                    ),
                )
                sv.setApplyEmbeddedStyles(false)
                sv.setApplyEmbeddedFontSizes(false)
                sv.setFractionalTextSize(subFrac(sizeIdx))
                sv.setBottomPaddingFraction(subBottom)
                sv.setCues(liftCues(if (local == null) cues else localCues(localText), subBottom, loose = true))
            },
        )

        // Lớp cử chỉ
        Box(
            Modifier
                .fillMaxSize()
                .pointerInput(dblEnabled, player) {
                    detectTapGestures(
                        onTap = { o ->
                            if (seekShow && dblEnabled) doSeek(o.x > size.width / 2f)
                            else {
                                controls = !controls
                                poke++
                            }
                        },
                        onDoubleTap = { o ->
                            if (dblEnabled) doSeek(o.x > size.width / 2f)
                            else {
                                controls = !controls
                                poke++
                            }
                        },
                    )
                },
        )

        if (!inPip) {
            // Chỉ báo tua
            if (seekShow) {
                Box(
                    Modifier
                        .fillMaxHeight()
                        .fillMaxWidth(0.4f)
                        .align(if (seekRight) Alignment.CenterEnd else Alignment.CenterStart)
                        .clip(
                            if (seekRight) RoundedCornerShape(topStartPercent = 50, bottomStartPercent = 50)
                            else RoundedCornerShape(topEndPercent = 50, bottomEndPercent = 50),
                        )
                        .background(wa(0.12f)),
                    contentAlignment = Alignment.Center,
                ) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Ico(
                            I.dbl, 40.dp, stroke = 2f,
                            modifier = Modifier.graphicsLayer(scaleX = if (seekRight) -1f else 1f),
                        )
                        Spacer(Modifier.height(6.dp))
                        T("${if (seekRight) "+" else "−"}$seekAcc giây", 15, FontWeight.SemiBold)
                    }
                }
            }

            // Đang tải
            if (spinner && !(secret && seeking) && error == null) {
                val tr = rememberInfiniteTransition(label = "spin")
                val a by tr.animateFloat(
                    initialValue = 0f,
                    targetValue = 360f,
                    animationSpec = infiniteRepeatable(tween(900, easing = LinearEasing), RepeatMode.Restart),
                    label = "a",
                )
                Canvas(Modifier.align(Alignment.Center).size(44.dp)) {
                    drawArc(
                        color = Color.White, startAngle = a, sweepAngle = 270f, useCenter = false,
                        style = Stroke(width = 4f * density, cap = StrokeCap.Round),
                    )
                }
            }

            // Thanh điều khiển
            if (controls && error == null) {
                Box(Modifier.fillMaxSize()) {
                    Box(
                        Modifier
                            .fillMaxWidth().height(140.dp).align(Alignment.TopCenter)
                            .background(Brush.verticalGradient(listOf(Color.Black.copy(alpha = 0.72f), Color.Transparent))),
                    )
                    Box(
                        Modifier
                            .fillMaxWidth().height(230.dp).align(Alignment.BottomCenter)
                            .background(Brush.verticalGradient(listOf(Color.Transparent, Color.Black.copy(alpha = 0.82f)))),
                    )
                    // Trên
                    Row(
                        Modifier
                            .align(Alignment.TopStart)
                            .fillMaxWidth()
                            .windowInsetsPadding(WindowInsets.displayCutout)
                            .padding(start = 28.dp, top = 22.dp, end = 28.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Box(
                            Modifier.size(44.dp).clip(CircleShape).background(wa(0.16f)).clickable { state.back() },
                            contentAlignment = Alignment.Center,
                        ) { Ico(I.back, 24.dp) }
                        Spacer(Modifier.width(16.dp))
                        T(title, 18, FontWeight.SemiBold, modifier = Modifier.weight(1f), maxLines = 1)
                        Spacer(Modifier.width(12.dp))
                        Pill(I.audio, if (portrait) null else "Chỉnh âm") { controls = false; Island.openPanel() }
                        Spacer(Modifier.width(8.dp))
                        if (episodes.isNotEmpty()) {
                            Pill(I.film, if (portrait) null else "Tập") { panel = 6 }
                            Spacer(Modifier.width(8.dp))
                        }
                        Pill(I.aspect, if (portrait) null else "Thu nhỏ") {
                            controls = false
                            runCatching { activity.enterPictureInPictureMode(PictureInPictureParams.Builder().build()) }
                        }
                        Spacer(Modifier.width(8.dp))
                        Pill(I.rotate, if (portrait) "Ngang" else "Dọc") { rotate() }
                    }
                    // Giữa
                    Row(
                        Modifier.align(Alignment.Center),
                        horizontalArrangement = Arrangement.spacedBy(if (portrait) 48.dp else 72.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Box(Modifier.size(56.dp).clickable { doSeek(false) }, contentAlignment = Alignment.Center) {
                            Ico(I.rw, 52.dp, stroke = 1.5f)
                            T("10", 11, FontWeight.Bold, modifier = Modifier.padding(top = 1.dp))
                        }
                        Box(
                            Modifier.size(76.dp).clickable {
                                if (player.isPlaying) player.pause() else player.play()
                                poke++
                            },
                            contentAlignment = Alignment.Center,
                        ) { if (playing) PauseGlyph(76.dp) else PlayGlyph(76.dp) }
                        Box(Modifier.size(56.dp).clickable { doSeek(true) }, contentAlignment = Alignment.Center) {
                            Ico(I.ff, 52.dp, stroke = 1.5f)
                            T("10", 11, FontWeight.Bold, modifier = Modifier.padding(top = 1.dp))
                        }
                    }
                    NetCache.progress?.let {
                        DownloadCard(
                            it,
                            Modifier.align(Alignment.BottomCenter)
                                .windowInsetsPadding(WindowInsets.displayCutout)
                                .padding(bottom = 108.dp),
                        )
                    }
                    // Dưới
                    Column(
                        Modifier
                            .align(Alignment.BottomCenter)
                            .windowInsetsPadding(WindowInsets.displayCutout)
                            .padding(start = 28.dp, end = 28.dp, bottom = 18.dp),
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            val shown = drag?.let { (it * dur).toLong() } ?: pos
                            T(fmtTime(shown), 13, FontWeight.Medium, wa(0.7f))
                            Spacer(Modifier.width(14.dp))
                            PSlider(
                                frac = drag ?: (if (dur > 0) pos.toFloat() / dur else 0f),
                                modifier = Modifier.weight(1f),
                                knob = 16.dp,
                                onChange = { drag = it; poke++ },
                                onFinish = { f ->
                                    if (dur > 0) {
                                        // kéo thanh tua thì nhảy tới điểm cắt gần nhất để hiện hình nhanh
                                        player.setSeekParameters(SeekParameters.CLOSEST_SYNC)
                                        player.seekTo((f * dur).toLong())
                                        pos = (f * dur).toLong() // nút tròn đứng yên tại chỗ thả
                                    }
                                    drag = null
                                },
                            )
                            Spacer(Modifier.width(14.dp))
                            T("−" + fmtTime(dur - shown), 13, FontWeight.Medium, wa(0.7f))
                        }
                        Spacer(Modifier.height(8.dp))
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                Pill(I.speed, "${speed}×") { panel = 2 }
                                Pill(I.aspect, if (portrait) null else resizeNames[resize]) { resize = (resize + 1) % 3 }
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                if (audioGroups.size > 1) {
                                    Pill(I.audio, if (portrait) null else "Âm thanh") { panel = 4 }
                                }
                                Pill(I.sub, if (portrait) null else "Phụ đề") { panel = 1 }
                                Pill(I.film, if (portrait) null else "Chất lượng") { panel = 5 }
                                Pill(I.gear, null) { panel = 3 }
                                if (next != null) Pill(I.ff, if (portrait) null else "Tập tiếp theo") { save(); id = next.id }
                            }
                        }
                    }
                }
            }

            // Lỗi
            error?.let { msg ->
                Column(
                    Modifier
                        .align(Alignment.Center)
                        .padding(32.dp)
                        .clip(RoundedCornerShape(18.dp))
                        .background(wa(0.12f))
                        .padding(24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    T("Không phát được video", 18, FontWeight.Bold)
                    Spacer(Modifier.height(8.dp))
                    T("Kiểm tra mạng rồi bấm thử lại.", 14, color = wa(0.7f), center = true)
                    Spacer(Modifier.height(8.dp))
                    T(msg, 11, color = wa(0.4f), center = true)
                    Spacer(Modifier.height(16.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Box(
                            Modifier.clip(RoundedCornerShape(12.dp)).background(wa(0.16f))
                                .clickable { state.back() }.padding(horizontal = 18.dp, vertical = 10.dp),
                        ) { T("Thoát", 14, FontWeight.SemiBold) }
                        Box(
                            Modifier.clip(RoundedCornerShape(12.dp)).background(Color.White)
                                .clickable { error = null; player.prepare(); player.play() }
                                .padding(horizontal = 18.dp, vertical = 10.dp),
                        ) { T("Thử lại", 14, FontWeight.SemiBold, Color.Black) }
                    }
                }
            }

            // Bảng bên phải
            when (panel) {
                1 -> SidePanel("Phụ đề", { panel = 0 }) {
                    val tg = tracks.groups.filter { it.type == C.TRACK_TYPE_TEXT }
                    GroupLabel("Trong video")
                    Group {
                        SRow("Tắt", onClick = {
                            local = null
                            cues = emptyList()
                            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                                .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true).build()
                        }) { if (local == null && tg.none { it.isSelected }) Ico(I.check, 20.dp, stroke = 2.4f) }
                        tg.forEachIndexed { i, g ->
                            Div()
                            SRow(trackLabel(g, i), onClick = {
                                local = null
                                player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                                    .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
                                    .setOverrideForType(TrackSelectionOverride(g.mediaTrackGroup, 0))
                                    .build()
                            }) { if (local == null && g.isSelected) Ico(I.check, 20.dp, stroke = 2.4f) }
                        }
                    }
                    local?.let {
                        GroupLabel("Từ thiết bị")
                        LocalSubBox(state, id, it) { local = null }
                    }
                    Spacer(Modifier.height(14.dp))
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(14.dp))
                            .background(Color.White)
                            .clickable { Lock.pickStart(); picker.launch(arrayOf("*/*")) }
                            .padding(horizontal = 14.dp, vertical = 15.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Ico(I.folder, 20.dp, Color.Black)
                        Spacer(Modifier.width(12.dp))
                        T("Chọn tệp phụ đề", 15, FontWeight.SemiBold, Color.Black)
                    }
                    Spacer(Modifier.height(6.dp))
                    T("Hỗ trợ .srt, .vtt, .ass", 12, color = wa(0.45f), modifier = Modifier.padding(start = 4.dp))
                }

                4 -> SidePanel("Âm thanh", { panel = 0 }) {
                    Group {
                        audioGroups.forEachIndexed { i, g ->
                            if (i > 0) Div()
                            val f = g.getTrackFormat(0)
                            val ok = g.isTrackSupported(0)
                            val info = audioInfo(f)
                            SRow(
                                audioName(f, i),
                                sub = info.ifEmpty { null },
                                onClick = if (!ok) null else ({
                                    player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                                        .setTrackTypeDisabled(C.TRACK_TYPE_AUDIO, false)
                                        .setOverrideForType(TrackSelectionOverride(g.mediaTrackGroup, 0))
                                        .build()
                                    poke++
                                }),
                            ) {
                                if (!ok) T("Không hỗ trợ", 12, color = wa(0.4f))
                                else if (g.isSelected) Ico(I.check, 20.dp, stroke = 2.4f)
                            }
                        }
                    }
                    if (audioGroups.any { !it.isTrackSupported(0) }) {
                        Spacer(Modifier.height(8.dp))
                        T(
                            "Một số định dạng (vd DTS, TrueHD) máy này không giải mã được nên không chọn được.",
                            12, color = wa(0.45f), modifier = Modifier.padding(start = 4.dp),
                        )
                    }
                }

                2 -> SidePanel("Tốc độ phát", { panel = 0 }) {
                    Group {
                        speedList.forEachIndexed { i, v ->
                            if (i > 0) Div()
                            SRow("${v}×", onClick = {
                                speed = v
                                player.setPlaybackSpeed(v)
                                store.speed = v
                            }) { if (speed == v) Ico(I.check, 20.dp, stroke = 2.4f) }
                        }
                    }
                }

                5 -> SidePanel("Chất lượng & tải trước", { panel = 0 }) {
                    if (NetCache.levels.size > 1) {
                        GroupLabel("Chất lượng")
                        Group {
                            val auto = NetCache.manual == 0 || NetCache.manual !in NetCache.levels
                            SRow("Tự động", sub = "Mức cao nhất mạng gánh được", onClick = { NetCache.manual = 0 }) {
                                if (auto) Ico(I.check, 20.dp, stroke = 2.4f)
                            }
                            NetCache.levels.forEach { h ->
                                Div()
                                SRow("${h}p", onClick = { NetCache.manual = h }) {
                                    if (!auto && NetCache.manual == h) Ico(I.check, 20.dp, stroke = 2.4f)
                                }
                            }
                        }
                    }
                    GroupLabel("Tải trước")
                    Group {
                        val opts = listOf(0, 1, 3, 5)
                        Column(Modifier.padding(horizontal = 14.dp, vertical = 12.dp)) {
                            T("Thời gian tải trước", 16)
                            Spacer(Modifier.height(8.dp))
                            Seg(
                                listOf("Tự động", "1 phút", "3 phút", "5 phút"),
                                opts.indexOf(NetCache.minutes).coerceAtLeast(0),
                                { NetCache.setMinutes(ctx, opts[it]) },
                                Modifier.fillMaxWidth(),
                            )
                        }
                        Div()
                        SRow("Chỉ tải trước bằng Wi-Fi") {
                            Toggle(NetCache.wifiOnly) { NetCache.setWifiOnly(ctx, it) }
                        }
                    }
                    Spacer(Modifier.height(8.dp))
                    T(
                        "Tải trước giúp tua và xem mượt hơn. Tua là huỷ ngay phần cũ để dồn mạng cho đoạn mới.",
                        12, color = wa(0.45f), modifier = Modifier.padding(start = 4.dp),
                    )
                }

                6 -> SidePanel("Chọn tập", { panel = 0 }) {
                    Group {
                        episodes.forEachIndexed { i, e ->
                            if (i > 0) Div()
                            SRow("Tập ${e.episode} · ${e.title}", onClick = { save(); panel = 0; id = e.id }) {
                                if (e.id == id) Ico(I.check, 20.dp, stroke = 2.4f)
                            }
                        }
                    }
                }

                3 -> SidePanel("Cài đặt phụ đề", { panel = 0 }) {
                    Group {
                        SRow("Chữ đậm", I.bold) { Toggle(bold) { bold = it; store.subBold = it } }
                        Div(56.dp)
                        SRow("Cỡ chữ", I.sub, onClick = {
                            sizeIdx = (sizeIdx + 1) % 3
                            store.subSize = sizeIdx
                        }) { T(listOf("Nhỏ", "Vừa", "Lớn")[sizeIdx], 16, color = wa(0.45f)) }
                        Div(56.dp)
                        Column(Modifier.padding(horizontal = 14.dp, vertical = 10.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Tile(I.vert)
                                Spacer(Modifier.width(12.dp))
                                T("Độ cao từ đáy", 16, modifier = Modifier.weight(1f))
                                T("${(bottom * 100).toInt()}%", 16, color = wa(0.45f))
                            }
                            PSlider(
                                frac = bottom / 0.2f,
                                onChange = { bottom = it * 0.2f },
                                onFinish = { store.subBottom = it * 0.2f },
                            )
                        }
                    }
                }
            }
        }
    }
}

/** Thẻ trong suốt: % đã tải, thời gian còn lại, tốc độ; tải xong chuyển xanh. */
@Composable
private fun DownloadCard(p: NetCache.Progress, modifier: Modifier) {
    val green = Color(0xFF4CD97B)
    val shape = RoundedCornerShape(50)
    Row(
        modifier
            .clip(shape)
            .background(Color.Black.copy(alpha = 0.42f))
            .border(1.dp, wa(0.22f), shape)
            .padding(start = 12.dp, top = 8.dp, end = 20.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(38.dp), contentAlignment = Alignment.Center) {
            Canvas(Modifier.fillMaxSize()) {
                val ring = Stroke(width = 3.5f * density, cap = StrokeCap.Round)
                drawArc(Color.White.copy(alpha = 0.25f), 0f, 360f, false, style = ring)
                drawArc(if (p.complete) green else Color(0xFFFF8A3D), -90f, 3.6f * p.percent, false, style = ring)
                if (!p.complete) {
                    val x = size.width / 2
                    val y = size.height / 2
                    val u = 6f * density
                    val w = 2.5f * density
                    drawLine(Color.White, Offset(x, y - u), Offset(x, y + u), w, StrokeCap.Round)
                    drawLine(Color.White, Offset(x - u * 0.7f, y + u * 0.3f), Offset(x, y + u), w, StrokeCap.Round)
                    drawLine(Color.White, Offset(x + u * 0.7f, y + u * 0.3f), Offset(x, y + u), w, StrokeCap.Round)
                }
            }
            if (p.complete) Ico(I.check, 20.dp, green, stroke = 2.6f)
        }
        Spacer(Modifier.width(12.dp))
        if (p.complete) {
            T("Đã tải đủ", 15, FontWeight.Bold, green)
        } else {
            Column {
                T("Đã tải ${p.percent}%", 15, FontWeight.Bold)
                val left = p.secondsLeft?.let { if (it < 60) "Còn dưới 1 phút" else "Còn khoảng ${(it + 30) / 60} phút" } ?: "Đang tính"
                val speed = String.format(Locale("vi"), "%.1f MB/s", p.bytesPerSec / 1_000_000.0)
                T("$left · $speed", 12, color = wa(0.85f))
            }
        }
    }
}

@Composable
private fun Pill(icon: List<String>, label: String?, onClick: () -> Unit) {
    Row(
        Modifier
            .clip(RoundedCornerShape(50))
            .background(wa(0.16f))
            .clickable { onClick() }
            .padding(horizontal = if (label == null) 10.dp else 14.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Ico(icon, 20.dp)
        if (label != null) {
            Spacer(Modifier.width(8.dp))
            T(label, 14, FontWeight.SemiBold)
        }
    }
}

@Composable
private fun SidePanel(title: String, onClose: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    Box(
        Modifier
            .fillMaxSize()
            .background(Color.Black.copy(alpha = 0.55f))
            .pointerInput(Unit) { detectTapGestures { onClose() } },
    ) {
        Column(
            Modifier
                .align(Alignment.CenterEnd)
                .fillMaxHeight()
                .width(380.dp)
                .background(Color(0xE6121212))
                .pointerInput(Unit) { detectTapGestures { } }
                .windowInsetsPadding(WindowInsets.displayCutout)
                .verticalScroll(rememberScrollState())
                .padding(24.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                T(title, 22, FontWeight.Bold, modifier = Modifier.weight(1f))
                Box(
                    Modifier.size(32.dp).clip(CircleShape).background(wa(0.14f)).clickable { onClose() },
                    contentAlignment = Alignment.Center,
                ) { Ico(I.x, 16.dp, stroke = 2.4f) }
            }
            Spacer(Modifier.height(8.dp))
            content()
        }
    }
}
