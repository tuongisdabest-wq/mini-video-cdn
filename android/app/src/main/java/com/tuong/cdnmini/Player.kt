package com.tuong.cdnmini

import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView

@Composable
fun PlayerScreen(state: AppState, startId: String) {
    var id by remember { mutableStateOf(startId) }
    val film = state.films.firstOrNull { it.id == id }
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    var error by remember { mutableStateOf("") }
    var tracks by remember { mutableStateOf(Tracks.EMPTY) }
    var height by remember { mutableIntStateOf(0) }
    var confirm by remember { mutableStateOf(false) }
    var tmdb by remember { mutableStateOf(false) }
    val player = remember { ExoPlayer.Builder(context).build() }

    DisposableEffect(player, owner) {
        val listener = object : Player.Listener {
            override fun onPlayerError(e: PlaybackException) { error = "Không phát được: ${e.errorCodeName}" }
            override fun onTracksChanged(t: Tracks) { tracks = t }
            override fun onPlaybackStateChanged(playbackState: Int) {
                if (playbackState != Player.STATE_ENDED) return
                // hết tập thì phát tập kế
                val now = state.films.firstOrNull { it.id == id } ?: return
                if (now.group?.type != "series") return
                val list = state.films.filter { it.group?.id == now.group.id }.sortedWith(episodeOrder)
                list.getOrNull(list.indexOfFirst { it.id == now.id } + 1)?.let { id = it.id }
            }
        }
        val observer = LifecycleEventObserver { _, event -> if (event == Lifecycle.Event.ON_STOP) player.pause() }
        val window = (context as? ComponentActivity)?.window
        player.addListener(listener)
        owner.lifecycle.addObserver(observer)
        window?.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        onDispose {
            window?.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            owner.lifecycle.removeObserver(observer)
            player.release()
        }
    }
    LaunchedEffect(id, film?.master) {
        val url = film?.master.orEmpty()
        if (url.isNotEmpty()) {
            error = ""; height = 0
            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon().clearOverrides().build()
            player.setMediaItem(MediaItem.Builder().setUri(url).setMimeType(MimeTypes.APPLICATION_M3U8).build())
            player.prepare()
            player.playWhenReady = true
        }
    }

    Page(film?.title ?: "Phim", state::back) {
        AndroidView(
            factory = { PlayerView(it).apply { this.player = player; setShowSubtitleButton(true) } },
            modifier = Modifier.fillMaxWidth().aspectRatio(16f / 9f),
        )
        if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
        if (film == null) Muted("Phim không còn trong thư viện")
        else Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            val video = tracks.groups.firstOrNull { it.type == androidx.media3.common.C.TRACK_TYPE_VIDEO }
            if (video != null && video.length > 1) {
                val options = linkedMapOf("0" to "Tự động")
                (0 until video.length).map { video.getTrackFormat(it).height }.sortedDescending().forEach { options["$it"] = "${it}p" }
                Chips(options, "$height") { key ->
                    height = key.toInt()
                    val builder = player.trackSelectionParameters.buildUpon().clearOverrides()
                    (0 until video.length).firstOrNull { video.getTrackFormat(it).height == height }
                        ?.let { builder.addOverride(TrackSelectionOverride(video.mediaTrackGroup, it)) }
                    player.trackSelectionParameters = builder.build()
                }
            }
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton({ copyText(context, film.master); state.message = "Đã chép link" }) { Text("Chép link") }
                OutlinedButton({ player.pause(); state.open(Screen.Subs(film.id)) }) { Text("Sửa sub") }
                if (film.category != "sensitive") OutlinedButton({ tmdb = true }) { Text("TMDB") }
                OutlinedButton({ confirm = true }) { Text("Xóa", color = Bad) }
            }
            Block {
                if (film.group != null) Info(if (film.group.type == "series") "Phim bộ" else "Album", listOf(film.group.name, episodeName(film)).filter { it.isNotEmpty() }.joinToString(" · "))
                Info("Loại", CATEGORIES[film.category] ?: film.category)
                Info("Thời lượng", duration(film.duration))
                Info("Dung lượng", size(film.bytes))
                Info("Chất lượng", film.renditions.joinToString(", ").ifEmpty { "-" })
                state.sites.firstOrNull { it.site == film.site }?.let { Info("Site", it.project) }
                Info("Mã", film.id)
            }
        }
    }
    if (tmdb && film != null) TmdbDialog(state, listOf(film), { tmdb = false }) {}
    if (confirm && film != null) Confirm("Xóa phim này? Không hoàn tác được.", { confirm = false }) {
        state.act("Đã gửi lệnh xóa") { state.api.delete("/api/movies/${film.id}") }
        state.back()
    }
}
