package com.tuong.cdnmini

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
import kotlinx.coroutines.launch

@Composable
fun AddScreen(state: AppState, prefill: String) {
    var kind by remember { mutableStateOf("single") }
    var text by remember { mutableStateOf(prefill) }
    var name by remember { mutableStateOf("") }
    var season by remember { mutableStateOf("") }
    var category by remember { mutableStateOf("normal") }
    var mode by remember { mutableStateOf("auto") }
    var bitrate by remember { mutableStateOf("") }
    var codec by remember { mutableStateOf("h264") }
    var reencode by remember { mutableStateOf("ask") }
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
        if (uri != null) scope.launch {
            runCatching { readFile(context, uri, 5_000_000) }.onSuccess { sub = it }.onFailure { state.message = it.message ?: "Không đọc được file" }
        }
    }

    val parsed = parseLinks(text)
    val links = parsed.list
    val good = links.filter(::validLink)
    val grouped = kind == "series" || kind == "album"
    val oneMovie = !grouped && links.size <= 1
    // nhiều link thì mặc định tự mã hóa để đăng một lần, giống dashboard
    val effective = if (bitrate.isNotEmpty()) "auto" else if (links.size > 1 && reencode == "ask") "auto" else reencode

    Page("Thêm phim", state::back) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Choice("Kiểu", linkedMapOf("single" to "Tự nhận diện", "movie" to "Điện ảnh", "video" to "Video thường", "series" to "Phim bộ", "album" to "Album video"), kind) { kind = it }
            if (grouped) {
                Field(name, { name = it.take(100) }, if (kind == "series") "Tên bộ phim" else "Tên album")
                if (kind == "series") Field(season, { season = it.filter(Char::isDigit).take(2) }, "Season (để trống: đọc từ tên file)")
            }
            Field(text, { text = it }, "Link nguồn, mỗi dòng một link (tối đa 30)", lines = 3)
            if (parsed.duplicates > 0) Muted("Đã bỏ ${parsed.duplicates} link trùng")
            if (links.size > 1) Row(verticalAlignment = Alignment.CenterVertically) {
                Field(common, { common = it }, "Tên chung", Modifier.weight(1f))
                TextButton({ links.forEachIndexed { i, u -> titles[u] = "${common.trim()} Tập ${i + 1}".trim() } }) { Text("Đặt Tập 1, 2…") }
            }
            links.forEachIndexed { i, u ->
                Block("${i + 1}. ${if (validLink(u)) sourceOf(u) else "Link sai định dạng"}") {
                    Muted("…" + u.takeLast(40))
                    Field(titles[u] ?: "", { titles[u] = it.take(150) }, "Tên (để trống: theo file)")
                    if (validLink(u) && sourceOf(u) in listOf("M3U8", "Link trực tiếp")) Field(referers[u] ?: "", { referers[u] = it }, "Link trang xem (nếu bị từ chối)")
                    TextButton({ text = links.filter { it != u }.joinToString("\n") }) { Text("Xóa link này") }
                }
            }
            Row(verticalAlignment = Alignment.CenterVertically) { Checkbox(noSubs, { noSubs = it }); Text("Bỏ sub có sẵn trong file") }
            if (oneMovie) Block("Sub mới (tùy chọn)") {
                OutlinedButton({ pick.launch(arrayOf("*/*")) }) { Text(sub?.name ?: "Chọn file sub") }
                if (sub != null) { SubForm(options); TextButton({ sub = null }) { Text("Bỏ file") } }
            }
            if (good.any { sourceOf(it) == "PikPak" }) {
                val accounts = linkedMapOf("" to "Token trong secret GitHub")
                state.accounts.forEach { accounts[it.id] = it.label }
                Choice("Tài khoản PikPak", accounts, pikpak) { pikpak = it }
            }
            Choice("Loại phim", CATEGORIES, category) { category = it }
            Choice("Cách xử lý", linkedMapOf("auto" to "Cắt nhanh", "slice" to "Cắt song song", "b" to "Mã hóa cách B"), mode) { mode = it }
            Choice("Bitrate", linkedMapOf("" to "Tối đa 16 Mbps", "1" to "Giữ bitrate gốc"), bitrate) { bitrate = it }
            Choice("Codec khi mã hóa lại", linkedMapOf("h264" to "H.264", "h265" to "H.265"), codec) { codec = it }
            Choice("Khi phải mã hóa lại", linkedMapOf("ask" to "Hỏi tôi", "auto" to "Tự mã hóa", "skip" to "Bỏ qua"), effective) { reencode = it }
            Button(
                {
                    val body = obj(
                        "type" to kind, "name" to name.trim(), "season" to season, "category" to category, "mode" to mode,
                        "keep_bitrate" to bitrate.isNotEmpty(), "codec" to codec, "on_reencode" to effective, "no_subs" to noSubs,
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
                Modifier.fillMaxWidth().height(52.dp),
                enabled = !state.busy && good.isNotEmpty() && links.size <= 30 && (!grouped || slug(name).isNotEmpty()),
            ) { Text(if (good.isEmpty()) "Thêm phim" else "Thêm ${good.size} phim") }
        }
    }
}
