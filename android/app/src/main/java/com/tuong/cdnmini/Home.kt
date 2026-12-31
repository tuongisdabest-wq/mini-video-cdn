package com.tuong.cdnmini

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.shape.CircleShape
import kotlinx.coroutines.delay
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.layout.Layout
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.TextStyle
import kotlin.math.ceil
import kotlin.math.roundToLong

private fun dayOf(time: String): LocalDate? = runCatching { Instant.parse(time).atZone(ZoneId.systemDefault()).toLocalDate() }.getOrNull()
private fun within(time: String, seconds: Long) = runCatching { Instant.parse(time).isAfter(Instant.now().minusSeconds(seconds)) }.getOrDefault(false)
private fun usedBytes(state: AppState) = if (state.sites.isNotEmpty()) state.sites.sumOf { it.bytes } else state.films.sumOf { it.bytes }

@Composable
private fun LiveCard(state: AppState, job: Job, now: Long) {
    val l = live(state, job, now)
    val color = if (l.stale) Color(0xFFE0A23B) else MaterialTheme.colorScheme.primary
    Panel(Modifier.fillMaxWidth(), { state.open(Screen.JobDetail(job.id)) }, 14.dp) {
        Row {
            Text(state.name(job), Modifier.weight(1f), fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
            Text("${l.percent}%", fontWeight = FontWeight.ExtraBold)
        }
        LinearProgressIndicator({ l.percent / 100f }, Modifier.fillMaxWidth().padding(vertical = 8.dp).height(6.dp), color = color, gapSize = 0.dp, drawStopIndicator = {})
        Row { Muted(l.line, Modifier.weight(1f)); Muted(l.left) }
    }
}

@Composable
private fun Stat(icon: ImageVector, color: Color, value: Int, name: String, modifier: Modifier, onClick: () -> Unit) {
    Panel(modifier, onClick, 13.dp) {
        Icon(icon, null, Modifier.size(19.dp), color)
        Text("$value", Modifier.padding(top = 4.dp), fontSize = 23.sp, fontWeight = FontWeight.ExtraBold)
        Muted(name)
    }
}

/** Trang chủ: báo cáo trong ngày. */
@Composable
fun Report(state: AppState) {
    // phim 0001 không tính vào số đếm, giống dashboard web
    val films = state.films.filter { it.category != "sensitive" }
    val used = usedBytes(state)
    val week = state.films.filter { within(it.addedAt, 7 * 86400) }.sumOf { it.bytes }
    val jobs = state.jobs.filter { !state.hidden(it) }
    val running = jobs.count { it.state == "run" }
    val failed = jobs.count { it.state == "bad" && within(it.at, 86400) }
    val shelves = remember(films) { entries(films) }
    Column(Modifier.fillMaxSize().statusBarsPadding().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp, vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Row(Modifier.weight(1f)) {
                Text("mini", fontSize = 27.sp, fontWeight = FontWeight.ExtraBold)
                Text("cdn", fontSize = 27.sp, fontWeight = FontWeight.ExtraBold, color = MaterialTheme.colorScheme.primary)
            }
            val part = (used.toFloat() / TOTAL).coerceIn(0f, 1f)
            Box(Modifier.size(42.dp).clip(CircleShape).clickable(onClickLabel = "Mở Kho") { state.tab = 3 }, contentAlignment = Alignment.Center) {
                CircularProgressIndicator({ part }, Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.tertiary, strokeWidth = 4.dp,
                    trackColor = MaterialTheme.colorScheme.surfaceVariant, gapSize = 0.dp)
                Text("${(part * 100).toInt()}%", fontSize = 10.sp, fontWeight = FontWeight.ExtraBold)
            }
            Spacer(Modifier.width(8.dp))
            CircleButton(Icons.search, "Tìm phim") { state.open(Screen.Manage()) }
            Spacer(Modifier.width(8.dp))
            CircleButton(Icons.more, "Công cụ") { state.open(Screen.Tools) }
        }
        if (state.error.isNotEmpty() || !state.loaded) Text(
            if (state.error.isNotEmpty()) "● Mất kết nối dashboard" else "● Đang tải…",
            color = if (state.error.isNotEmpty()) Bad else Good, fontSize = 12.sp, fontWeight = FontWeight.SemiBold,
        )
        val now = rememberNow()
        val active = jobs.filter { it.state == "run" }
        LaunchedEffect(active.isNotEmpty()) { while (active.isNotEmpty()) { state.refreshProgress(); delay(5000) } }
        H2(if (active.isEmpty()) "Không có job đang chạy" else "Đang chạy")
        active.take(3).forEach { job -> LiveCard(state, job, now) }
        Row(horizontalArrangement = Arrangement.spacedBy(9.dp)) {
            Stat(Icons.down, MaterialTheme.colorScheme.primary, running, "đang chạy", Modifier.weight(1f)) { state.tab = 2 }
            Stat(Icons.list, MaterialTheme.colorScheme.onSurface, jobs.count { it.state == "wait" }, "đang chờ", Modifier.weight(1f)) { state.tab = 2 }
            Stat(Icons.list, Bad, failed, "lỗi 24 giờ", Modifier.weight(1f)) { state.tab = 2 }
        }
        Panel(Modifier.fillMaxWidth(), { state.tab = 3 }, 14.dp) {
            Row {
                Column(Modifier.weight(1f)) { Muted("Thêm trong 7 ngày"); Text(size(week), fontSize = 22.sp, fontWeight = FontWeight.ExtraBold) }
                Column(horizontalAlignment = Alignment.End) { Muted("Còn trống"); Text(size((TOTAL - used).coerceAtLeast(0)), fontSize = 22.sp, fontWeight = FontWeight.ExtraBold) }
            }
        }
        Bleed { Shelf(state, "Phim bộ", shelves.filter { it.group?.type == "series" }) }
        val attention = jobs.filter { it.state == "ask" || (it.state == "bad" && within(it.at, 86400)) }.take(4)
        if (attention.isNotEmpty()) {
            H2("Cần để ý", Modifier.padding(top = 8.dp))
            attention.forEach { job ->
                Panel(Modifier.fillMaxWidth(), { state.open(Screen.JobDetail(job.id)) }, 13.dp) {
                    Text(state.name(job), fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
                    Text(statusText(job), color = stateColor(job.state), fontSize = 12.sp)
                }
            }
        }
    }
}

private fun DrawScope.crate(x: Float, y: Float, fill: Float, empty: Color) {
    val dash = PathEffect.dashPathEffect(floatArrayOf(4f, 4f))
    if (fill <= 0f) { drawRoundRect(empty, Offset(x, y), Size(25f, 30f), CornerRadius(3f), style = Stroke(1f, pathEffect = dash)); return }
    val h = 30f * fill
    val top = y + 30f - h
    drawRoundRect(Color(0xFFD9954A), Offset(x, top), Size(25f, h), CornerRadius(3f))
    drawRoundRect(Color(0xFFF3BD78), Offset(x, top), Size(25f, minOf(4f, h)), CornerRadius(2f))
    if (fill >= 1f) {
        drawRect(Color(0xFFF8DCAE), Offset(x + 10f, y), Size(5f, 11f))
        drawLine(Color(0xFF7A4B1D), Offset(x + 4f, y + 23f), Offset(x + 13f, y + 23f), 2f)
    } else drawRoundRect(Orange, Offset(x, y), Size(25f, 30f), CornerRadius(3f), style = Stroke(1f, pathEffect = dash))
}

private const val CRATE = TOTAL / 40      // mỗi thùng 50 GB, kho 40 ô

/** Nhà kho cắt ngang. Khi dung lượng tăng so với lần xem trước, một thùng bay lên kệ. */
@Composable
private fun Warehouse(used: Long) {
    val prefs = LocalContext.current.getSharedPreferences("kho", Context.MODE_PRIVATE)
    var shown by remember { mutableLongStateOf(used) }
    val fly = remember { Animatable(1f) }
    var replay by remember { mutableIntStateOf(0) }
    LaunchedEffect(used, replay) {
        if (used <= 0) return@LaunchedEffect
        val seen = prefs.getLong("seen", 0)
        val from = if (replay > 0) (used - CRATE / 3).coerceAtLeast(0) else seen
        prefs.edit().putLong("seen", used).apply()
        if (from in 1 until used) {
            shown = from
            fly.snapTo(0f)
            fly.animateTo(1f, spring(dampingRatio = Spring.DampingRatioLowBouncy, stiffness = 45f))
        }
        shown = used
    }
    val dark = MaterialTheme.colorScheme.background.luminance() < .5f
    val wall = if (dark) Color(0xFF171922) else Color(0xFFE9E5DD)
    val beam = if (dark) Color(0xFF596072) else Color(0xFF8D8A86)
    val empty = if (dark) Color(0x22FFFFFF) else Color(0x33000000)
    Canvas(Modifier.fillMaxWidth().aspectRatio(350f / 262f).clickable(onClickLabel = "Xem thùng bay lên kệ") { replay++ }) {
        scale(size.width / 350f, size.width / 350f, Offset.Zero) {
            val house = Path().apply { moveTo(8f, 66f); lineTo(175f, 8f); lineTo(342f, 66f); lineTo(342f, 254f); lineTo(8f, 254f); close() }
            drawPath(house, wall)
            val roof = Path().apply { moveTo(3f, 70f); lineTo(175f, 8f); lineTo(347f, 70f) }
            drawPath(roof, beam, style = Stroke(8f, cap = StrokeCap.Round, join = StrokeJoin.Round))
            drawCircle(beam, 13f, Offset(175f, 46f), style = Stroke(3f))
            drawLine(beam, Offset(175f, 33f), Offset(175f, 59f), 2f)
            drawLine(beam, Offset(162f, 46f), Offset(188f, 46f), 2f)
            val count = shown.toFloat() / CRATE
            for (level in 0 until 4) {
                val y = 212f - level * 40f
                drawRoundRect(beam.copy(alpha = .75f), Offset(24f, y + 31f), Size(302f, 5f), CornerRadius(2f))
                for (col in 0 until 10) crate(27f + col * 30f, y, (count - (level * 10 + col)).coerceIn(0f, 1f), empty)
            }
            drawRect(beam, Offset(19f, 86f), Size(4f, 168f))
            drawRect(beam, Offset(327f, 86f), Size(4f, 168f))
            drawRoundRect(beam, Offset(0f, 253f), Size(350f, 5f), CornerRadius(2f))
            if (fly.value < .995f) {
                val slot = (ceil(used.toDouble() / CRATE).toInt() - 1).coerceIn(0, 39)
                val tx = 27f + slot % 10 * 30f
                val ty = 212f - slot / 10 * 40f
                val t = fly.value
                val x = 162f + (tx - 162f) * t
                val y = 262f + (ty - 262f) * t - 70f * 4 * t * (1 - t).coerceAtLeast(0f)
                crate(x, y, 1f, empty)
            }
        }
    }
}

@Composable
private fun Zone(color: Color, count: Int, name: String, modifier: Modifier, onClick: () -> Unit) {
    Panel(modifier, onClick, 12.dp) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(9.dp).clip(RoundedCornerShape(3.dp)).background(color))
            Spacer(Modifier.width(7.dp))
            Text("$count", fontSize = 21.sp, fontWeight = FontWeight.ExtraBold)
        }
        Muted(name)
    }
}

@Composable
private fun Line(icon: ImageVector, title: String, note: String, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(38.dp).clip(RoundedCornerShape(12.dp)).background(MaterialTheme.colorScheme.surfaceVariant), contentAlignment = Alignment.Center) {
            Icon(icon, null, Modifier.size(19.dp))
        }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) { Text(title, fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold); Muted(note) }
        Icon(Icons.right, null, Modifier.size(17.dp), MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

private fun siteColor(status: String) = when (status) {
    "full" -> Bad; "near_limit" -> Orange; "disabled" -> Color(0xFF64748B); else -> Teal
}

/** Cho kệ phim tràn hết bề ngang, bỏ lề 20dp của trang. */
@Composable
private fun Bleed(content: @Composable () -> Unit) {
    Layout({ Column { content() } }) { m, c ->
        val extra = 40.dp.roundToPx()
        val p = m.first().measure(c.copy(minWidth = c.maxWidth + extra, maxWidth = c.maxWidth + extra))
        layout(c.maxWidth, p.height) { p.place(-extra / 2, 0) }
    }
}

/** Tab Kho. */
@Composable
fun StoreTab(state: AppState) {
    val used = usedBytes(state)
    fun count(status: String) = state.sites.count { it.status == status }
    Page("Kho", actions = { Muted("${state.sites.size} kho") }) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 16.dp)) {
            Row(Modifier.padding(bottom = 14.dp), verticalAlignment = Alignment.Bottom) {
                Column(Modifier.weight(1f)) {
                    Text(size(used), fontSize = 36.sp, fontWeight = FontWeight.ExtraBold)
                    Muted("đã chứa")
                }
                Column(horizontalAlignment = Alignment.End) {
                    Text(size((TOTAL - used).coerceAtLeast(0)), fontSize = 22.sp, fontWeight = FontWeight.ExtraBold, color = MaterialTheme.colorScheme.tertiary)
                    Muted("còn trống")
                }
            }
            Panel(Modifier.fillMaxWidth().padding(bottom = 10.dp), padding = 10.dp) {
                Warehouse(used)
                Muted("Mỗi thùng là 50 GB", Modifier.align(Alignment.CenterHorizontally).padding(top = 6.dp))
            }
            Row(horizontalArrangement = Arrangement.spacedBy(9.dp)) {
                val open = state.sites.size - count("near_limit") - count("full") - count("disabled")
                Zone(Teal, open, "còn chỗ", Modifier.weight(1f)) { state.open(Screen.Sites) }
                Zone(Orange, count("near_limit"), "gần đầy", Modifier.weight(1f)) { state.open(Screen.Sites) }
                Zone(Bad, count("full"), "đã đầy", Modifier.weight(1f)) { state.open(Screen.Sites) }
            }
            Panel(Modifier.padding(top = 10.dp).fillMaxWidth(), padding = 6.dp) {
                Column(Modifier.padding(horizontal = 8.dp)) {
                    Line(Icons.box, "Xem tất cả kho", "Mỗi kho một ô") { state.open(Screen.Sites) }
                    Line(Icons.tv, "Server app", "Phim đang hiện trong app xem") { state.open(Screen.Server) }
                    Line(Icons.more, "Công cụ và cài đặt", "Tốc độ CDN, HLS Lab, PikPak") { state.open(Screen.Tools) }
                }
            }
        }
    }
}

/** Tất cả kho dạng ô nhỏ, chạm vào mới hiện thông tin. */
@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun Sites(state: AppState) {
    var filter by remember { mutableStateOf("") }
    var picked by remember { mutableStateOf<Site?>(null) }
    val context = LocalContext.current
    val list = state.sites.filter { filter.isEmpty() || it.status == filter || (filter == "active" && it.status !in listOf("full", "near_limit", "disabled")) }
    Page("Tất cả kho", state::back) {
        Muted("Mỗi ô là một kho · chạm để xem")
        Spacer(Modifier.height(8.dp))
        Chips(linkedMapOf("" to "Tất cả", "active" to "Còn chỗ", "near_limit" to "Gần đầy", "full" to "Đầy", "disabled" to "Đã tắt"), filter) { filter = it }
        Muted("${list.size} kho, ${list.sumOf { it.movies }} phim, ${size(list.sumOf { it.bytes })}", Modifier.padding(vertical = 8.dp))
        FlowRow(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 20.dp), horizontalArrangement = Arrangement.spacedBy(9.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
            list.forEach { site ->
                val color = siteColor(site.status)
                Box(
                    Modifier.size(24.dp).clip(RoundedCornerShape(6.dp)).background(color.copy(alpha = if (site.status == "full") .4f else 1f))
                        .then(if (picked?.project == site.project) Modifier.border(2.dp, MaterialTheme.colorScheme.onSurface, RoundedCornerShape(6.dp)) else Modifier)
                        .clickable(onClickLabel = site.project) { picked = site },
                )
            }
        }
    }
    picked?.let { site ->
        ModalBottomSheet({ picked = null }) {
            Column(Modifier.padding(start = 20.dp, end = 20.dp, bottom = 28.dp)) {
                Text(site.project, fontSize = 19.sp, fontWeight = FontWeight.ExtraBold)
                Muted("${size(site.bytes)} / ${size(site.cap)} · ${site.movies} phim")
                LinearProgressIndicator(
                    { if (site.cap > 0) (site.bytes.toFloat() / site.cap).coerceIn(0f, 1f) else 0f }, Modifier.fillMaxWidth().padding(vertical = 12.dp).height(6.dp),
                    color = siteColor(site.status), gapSize = 0.dp, drawStopIndicator = {},
                )
                Row(horizontalArrangement = Arrangement.spacedBy(9.dp)) {
                    Button({ picked = null; state.open(Screen.Manage(site.site)) }, Modifier.weight(1f), enabled = state.films.any { it.site == site.site }) { Text("Xem phim") }
                    FilledTonalButton({ copyText(context, site.url); state.message = "Đã chép địa chỉ" }, Modifier.weight(1f)) { Text("Chép địa chỉ") }
                }
            }
        }
    }
}

/** Công cụ ít dùng. */
@Composable
fun ToolsScreen(state: AppState) {
    val context = LocalContext.current
    fun browse(url: String) { runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) } }
    val repo = state.jobs.firstOrNull()?.url?.substringBefore("/actions/runs/")
    Page("Công cụ", state::back) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 16.dp)) {
            Panel(Modifier.fillMaxWidth(), padding = 6.dp) {
                Column(Modifier.padding(horizontal = 8.dp)) {
                    Line(Icons.down, "Tốc độ CDN", "Đo tốc độ tải từ máy này") { state.open(Screen.Speed) }
                    Line(Icons.film, "HLS Lab", "Thử cách cắt mảnh") { state.open(Screen.Lab) }
                    Line(Icons.more, "Cài đặt", "Giao diện, PikPak, bảo trì") { state.open(Screen.Settings) }
                    Line(Icons.tv, "Trang xem phim", "Mở bằng trình duyệt") { browse(state.api.base + "/xem") }
                    Line(Icons.link, "GitHub Actions", "Xem log job") { browse(repo?.let { "$it/actions" } ?: "https://github.com") }
                }
            }
        }
    }
}
