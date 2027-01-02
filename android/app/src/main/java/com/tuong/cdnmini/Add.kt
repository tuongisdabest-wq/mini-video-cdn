package com.tuong.cdnmini

import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.sp
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

@Composable
fun AddScreen(state: AppState, m: MagnetState) {
    var kind by remember { mutableStateOf("single") }
    var text by remember { mutableStateOf("") }
    var name by remember { mutableStateOf("") }
    var season by remember { mutableStateOf("") }
    var category by remember { mutableStateOf(if (Lock.open) "sensitive" else "normal") }
    var mode by remember { mutableStateOf("auto") }
    var noSubs by remember { mutableStateOf(false) }
    var pikpak by remember { mutableStateOf("") }
    var sub by remember { mutableStateOf<Picked?>(null) }
    val options = remember { SubOptions() }
    val titles = remember { mutableStateMapOf<String, String>() }
    val referers = remember { mutableStateMapOf<String, String>() }
    var common by remember { mutableStateOf("") }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        Lock.pickDone()
        if (uri != null) scope.launch {
            runCatching { readFile(context, uri, 5_000_000) }.onSuccess { sub = it }.onFailure { state.message = it.message ?: "Không đọc được file" }
        }
    }

    val files = remember { mutableStateListOf<LocalVideo>() }
    val fileTitles = remember { mutableStateMapOf<String, String>() }
    fun addVideos(uris: List<android.net.Uri>) {
        Lock.pickDone()
        uris.forEach { uri ->
            runCatching { localVideo(context, uri) }
                .onSuccess { v -> if (files.none { it.uri == v.uri }) files.add(v) }
                .onFailure { state.message = it.message ?: "Không đọc được file" }
        }
    }
    val pickAlbum = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(30)) { addVideos(it) }
    val pickFiles = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { addVideos(it) }

    val links = parseLinks(text).list
    val good = links.filter(::validLink)
    val grouped = kind == "series" || kind == "album"
    val oneMovie = !grouped && links.size <= 1
    // nhiều link thì mặc định tự mã hóa để đăng một lần, giống dashboard
    val magnets = links.filter { it.startsWith("magnet:", true) && validLink(it) }
    // phim bộ từ magnet phải chọn file trước; phim lẻ thì gửi thẳng, server lấy video lớn nhất
    val mustChoose = kind == "series" && magnets.isNotEmpty()
    val picking = m.torrents.isNotEmpty() || m.pending > 0
    // 0001 không tải file từ máy: file gốc trong repo công khai ai cũng tải được
    val canPick = !Lock.open && !picking
    val fromPhone = canPick && files.isNotEmpty()
    // phim bộ giữ nguyên tên file để còn đọc được số tập (S01E02...)
    fun titleOf(f: LocalVideo) = fileTitles[f.uri.toString()]?.trim()?.takeIf { it.isNotEmpty() }
        ?: f.name.substringBeforeLast('.').let { raw -> if (grouped) raw else cleanName(f.name).name.ifBlank { raw } }
    val onlyFiles = picking && links.isEmpty()
    val openTorrent = rememberTorrentPicker(state, m)
    fun choose() = scanMagnets(state, m, magnets.take(40)) { text = links.filter { it !in magnets }.joinToString("\n") }
    LaunchedEffect(Unit) { while (true) { m.poll(state); delay(4000) } }
    val effective = if (m.bitrate.isNotEmpty()) "auto" else if (links.size > 1 && m.reencode == "ask") "auto" else m.reencode

    var typed by remember { mutableStateOf("") }
    var removed by remember { mutableIntStateOf(0) }
    var open by remember { mutableStateOf("") }
    var more by remember { mutableStateOf(false) }
    fun take(input: String): Boolean {
        if (parseLinks(input).list.isEmpty()) return false
        val (next, dup) = appendLinks(text, input)
        text = next
        removed += dup
        return true
    }
    Page("Thêm phim", state::back) {
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(bottom = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(
                typed,
                // dán (nhiều ký tự cùng lúc) thì nhảy thẳng xuống danh sách; gõ tay thì bấm Xong
                { v -> if (v.length - typed.length > 8 && take(v)) typed = "" else typed = v },
                Modifier.fillMaxWidth(), singleLine = true, shape = RoundedCornerShape(16.dp),
                placeholder = { Text("Dán link, magnet…") },
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                keyboardActions = KeyboardActions(onDone = { if (take(typed)) typed = "" }),
                trailingIcon = {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                    IconButton(openTorrent) { Icon(Icons.folder, "Mở file .torrent", Modifier.size(24.dp), MaterialTheme.colorScheme.primary) }
                    Button({
                        val clip = (context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).primaryClip
                        val value = clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(context)?.toString().orEmpty()
                        if (!take(value)) state.message = "Bộ nhớ tạm không có link"
                    }, Modifier.padding(end = 6.dp), shape = RoundedCornerShape(12.dp)) { Text("Dán", fontWeight = FontWeight.Bold) }
                    }
                },
            )
            if (canPick) {
                Muted("Chọn video từ máy")
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    PickButton(Icons.film, "Album", Modifier.weight(1f)) {
                        Lock.pickStart()
                        pickAlbum.launch(androidx.activity.result.PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.VideoOnly))
                    }
                    PickButton(Icons.folder, "File", Modifier.weight(1f)) { Lock.pickStart(); pickFiles.launch(arrayOf("video/*")) }
                }
            }
            if (fromPhone) {
                Text("${files.size} file · ${size(files.sumOf { it.size })}", fontWeight = FontWeight.Bold)
                files.forEachIndexed { i, f ->
                    val k = f.uri.toString()
                    Panel(Modifier.fillMaxWidth(), { open = if (open == k) "" else k }, 11.dp) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Box(Modifier.size(38.dp).clip(RoundedCornerShape(13.dp)).background(MaterialTheme.colorScheme.secondaryContainer), contentAlignment = Alignment.Center) {
                                Text("${i + 1}", color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.ExtraBold)
                            }
                            Spacer(Modifier.width(11.dp))
                            Column(Modifier.weight(1f)) {
                                Text(titleOf(f), fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                Muted("Từ máy · ${size(f.size)}")
                            }
                            TextButton({ files.remove(f) }) { Text("✕", color = MaterialTheme.colorScheme.onSurfaceVariant) }
                        }
                        if (open == k) Field(fileTitles[k] ?: "", { fileTitles[k] = it.take(150) }, "Tên (để trống: theo file)")
                    }
                }
                Muted("Không mã hóa: file gốc có thể bị người khác tải trong lúc chờ xử lý.")
                if (links.isNotEmpty()) Text("Gửi link và file riêng: hãy xóa một bên.", color = Bad, fontSize = 13.sp)
            }
            if (links.isNotEmpty()) Row {
                Text("${links.size} link", Modifier.weight(1f), fontWeight = FontWeight.Bold)
                if (removed > 0) Muted("Đã bỏ $removed link trùng")
            }
            links.forEachIndexed { i, u ->
                val ok = validLink(u)
                Panel(Modifier.fillMaxWidth(), { open = if (open == u) "" else u }, 11.dp) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(38.dp).clip(RoundedCornerShape(13.dp)).background(MaterialTheme.colorScheme.secondaryContainer), contentAlignment = Alignment.Center) {
                            Text("${i + 1}", color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.ExtraBold)
                        }
                        Spacer(Modifier.width(11.dp))
                        Column(Modifier.weight(1f)) {
                            Text(titles[u]?.takeIf { it.isNotBlank() } ?: linkName(u), fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            if (ok) Muted("${sourceOf(u)}, …${u.takeLast(22)}") else Text("Link sai định dạng", color = Bad, fontSize = 13.sp)
                        }
                        TextButton({ text = links.filter { it != u }.joinToString("\n") }) { Text("✕", color = MaterialTheme.colorScheme.onSurfaceVariant) }
                    }
                    if (open == u) {
                        Field(titles[u] ?: "", { titles[u] = it.take(150) }, "Tên (để trống: theo file)")
                        if (ok && sourceOf(u) in listOf("M3U8", "Link trực tiếp")) Field(referers[u] ?: "", { referers[u] = it }, "Link trang xem (nếu bị từ chối)")
                    }
                }
            }
            if (links.size > 1) Row(verticalAlignment = Alignment.CenterVertically) {
                Field(common, { common = it }, "Tên chung", Modifier.weight(1f))
                TextButton({ links.forEachIndexed { i, u -> titles[u] = "${common.trim()} Tập ${i + 1}".trim() } }) { Text("Đặt Tập 1, 2…") }
            }
            if (magnets.isNotEmpty() && !mustChoose && kind != "album") OutlinedButton({ choose() }, Modifier.fillMaxWidth(), enabled = !state.busy) { Text("Chọn từng file trong magnet") }
            if (m.pending > 0) { MagnetAnimation(); Muted("Đang lấy danh sách file, còn ${m.pending} magnet…") }
            m.torrents.forEach { t -> key(t.key) { TorrentCard(state, m, t) { scanMagnets(state, m, listOf(t.url)) } } }
            if (m.torrents.any { it.selected.isNotEmpty() }) SendBlock(state, m)
            if (picking || m.scans.isNotEmpty()) TextButton({ m.clear() }) { Text("Xóa danh sách file") }
            if (!onlyFiles) {
            Segments(linkedMapOf("single" to "Tự động", "movie" to "Điện ảnh", "video" to "Video"), kind) { kind = it }
            Segments(linkedMapOf("series" to "Phim bộ", "album" to "Album"), kind) { kind = it }
            if (grouped) {
                Field(name, { name = it.take(100) }, if (kind == "series") "Tên bộ phim" else "Tên album")
                if (kind == "series") Field(season, { season = it.filter(Char::isDigit).take(2) }, "Season (để trống: đọc từ tên file)")
            }
            if (good.any { sourceOf(it) == "PikPak" }) {
                val accounts = linkedMapOf("" to "Token trong secret GitHub")
                state.accounts.forEach { accounts[it.id] = it.label }
                Choice("Tài khoản PikPak", accounts, pikpak) { pikpak = it }
            }
            Segments(LinkedHashMap(categories()), category) { category = it }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                ModeTile(Icons.bolt, "Nhanh", mode == "auto", Modifier.weight(1f)) { mode = "auto" }
                ModeTile(Icons.parallel, "Song song", mode == "slice", Modifier.weight(1f)) { mode = "slice" }
                ModeTile(Icons.chip, "Mã hóa", mode == "b", Modifier.weight(1f)) { mode = "b" }
            }
            Panel(Modifier.fillMaxWidth(), { more = !more }) {
                Text("Phụ đề và nâng cao", fontWeight = FontWeight.Bold)
            }
            if (more) {
                Row(verticalAlignment = Alignment.CenterVertically) { Checkbox(noSubs, { noSubs = it }); Text("Bỏ sub có sẵn trong file") }
                if (oneMovie && !fromPhone) Block("Sub mới (tùy chọn)") {
                    OutlinedButton({ Lock.pickStart(); pick.launch(arrayOf("*/*")) }) { Text(sub?.name ?: "Chọn file sub") }
                    if (sub != null) { SubForm(options); TextButton({ sub = null }) { Text("Bỏ file") } }
                }
                Choice("Bitrate", linkedMapOf("" to "Tối đa 16 Mbps", "1" to "Giữ bitrate gốc"), m.bitrate) { m.bitrate = it }
                Choice("Codec khi mã hóa lại", linkedMapOf("h264" to "H.264", "h265" to "H.265"), m.codec) { m.codec = it }
                Choice("Khi phải mã hóa lại", linkedMapOf("ask" to "Hỏi tôi", "auto" to "Tự mã hóa", "skip" to "Bỏ qua"), effective) { m.reencode = it }
            }
            }
        }
        if (!onlyFiles) Button(
            {
                if (fromPhone) {
                    val options = obj(
                        "type" to kind, "name" to if (grouped) name.trim() else "", "season" to season, "category" to category, "mode" to mode,
                        "keep_bitrate" to m.bitrate.isNotEmpty(), "codec" to m.codec,
                        "on_reencode" to if (effective == "skip") "skip" else "auto", "no_subs" to noSubs,
                    )
                    Uploads.add(context.applicationContext, files.toList(), files.map(::titleOf), options)
                    state.back()
                    state.tab = 2
                    return@Button
                }
                if (mustChoose) { choose(); return@Button }
                val body = obj(
                    "type" to kind, "name" to name.trim(), "season" to season, "category" to category, "mode" to mode,
                    "keep_bitrate" to m.bitrate.isNotEmpty(), "codec" to m.codec, "on_reencode" to effective, "no_subs" to noSubs,
                    "links" to arr(good), "titles" to arr(good.map { titles[it]?.trim() ?: "" }),
                    "referers" to arr(good.map { referers[it]?.trim() ?: "" }), "pikpak" to pikpak,
                )
                val file = sub.takeIf { oneMovie }
                state.act("Đã thêm ${good.size} phim vào hàng đợi") {
                    if (file != null) body.put("subfile", options.upload(state, file))
                    try {
                        state.api.post("/api/movies", body)
                    } catch (e: ApiError) {
                        // bỏ các link đã gửi để bấm lại không bị trùng
                        if (e.sent > 0) text = good.drop(e.sent).joinToString("\n")
                        throw e
                    }
                    state.back()
                    state.tab = 2
                }
            },
            Modifier.fillMaxWidth().padding(top = 8.dp, bottom = 14.dp).height(52.dp),
            shape = RoundedCornerShape(16.dp),
            enabled = !state.busy && if (fromPhone) links.isEmpty() && files.size <= 30 && category != "sensitive" && (!grouped || slug(name).isNotEmpty())
                else (mustChoose || good.isNotEmpty() && links.size <= 30 && (!grouped || slug(name).isNotEmpty())),
        ) { Text(if (fromPhone) "Tải lên ${files.size} phim" else if (mustChoose) "Lấy danh sách file" else if (good.isEmpty()) "Thêm phim" else "Thêm ${good.size} phim") }
    }
}

/** Tên gợi ý của một link: tên file (đã lọc) hoặc dn của magnet, không có thì tên nguồn. */
private fun linkName(u: String): String {
    val raw = if (u.startsWith("magnet:", true)) Regex("[?&]dn=([^&]+)").find(u)?.groupValues?.get(1)
    else u.substringBefore('?').trimEnd('/').substringAfterLast('/').takeIf { Regex("\\.(mkv|mp4|m4v|avi|mov|webm|ts)$", RegexOption.IGNORE_CASE).containsMatchIn(it) }
    val name = raw?.let { runCatching { java.net.URLDecoder.decode(it, "UTF-8") }.getOrDefault(it) }
    return if (name.isNullOrBlank()) "Link ${sourceOf(u)}" else cleanName(name).let { if (it.year.isEmpty()) it.name else "${it.name} (${it.year})" }
}

@Composable
private fun Segments(options: Map<String, String>, selected: String, onSelect: (String) -> Unit) {
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainer).padding(4.dp)) {
        options.forEach { (key, name) ->
            val on = key == selected
            Box(
                Modifier.weight(1f).clip(RoundedCornerShape(20.dp)).background(if (on) MaterialTheme.colorScheme.primary else Color.Transparent)
                    .clickable { onSelect(key) }.padding(vertical = 11.dp),
                contentAlignment = Alignment.Center,
            ) { Text(name, color = if (on) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant, fontWeight = FontWeight.Bold, fontSize = 13.5.sp) }
        }
    }
}

@Composable
private fun PickButton(icon: ImageVector, name: String, modifier: Modifier, onClick: () -> Unit) {
    OutlinedButton(onClick, modifier.height(60.dp), shape = RoundedCornerShape(24.dp)) {
        Icon(icon, null, Modifier.size(24.dp))
        Spacer(Modifier.width(10.dp))
        Text(name, fontWeight = FontWeight.Bold)
    }
}

@Composable
private fun ModeTile(icon: ImageVector, name: String, on: Boolean, modifier: Modifier, onClick: () -> Unit) {
    val color = if (on) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
    Column(
        modifier.height(92.dp).clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainer)
            .border(2.dp, if (on) color else Color.Transparent, RoundedCornerShape(24.dp)).clickable(onClick = onClick),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center,
    ) {
        Icon(icon, null, Modifier.size(26.dp), color)
        Text(name, Modifier.padding(top = 8.dp), color = color, fontWeight = FontWeight.Bold, fontSize = 13.sp)
    }
}
