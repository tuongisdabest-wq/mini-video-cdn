package com.tuong.cdnmini

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

private fun dayOf(time: String): LocalDate? = runCatching { Instant.parse(time).atZone(ZoneId.systemDefault()).toLocalDate() }.getOrNull()

private fun siteStatus(status: String) = when (status) {
    "full" -> "Đầy" to Bad
    "near_limit" -> "Gần đầy" to Warn
    "disabled" -> "Đã tắt" to Color(0xFF64748B)
    else -> "Còn chỗ" to Color(0xFF2DD4BF)
}

@Composable
fun Overview(state: AppState) {
    // phim 0001 không tính vào số đếm, giống dashboard web
    val films = state.films.filter { it.category != "sensitive" }
    val used = if (state.sites.isNotEmpty()) state.sites.sumOf { it.bytes } else state.films.sumOf { it.bytes }
    val running = state.jobs.count { it.state == "run" }
    val waiting = state.jobs.count { it.state == "wait" }
    val failed = state.jobs.count { it.state == "bad" && runCatching { Instant.parse(it.at).isAfter(Instant.now().minusSeconds(86400)) }.getOrDefault(false) }
    val week = films.count { runCatching { Instant.parse(it.addedAt).isAfter(Instant.now().minusSeconds(7 * 86400)) }.getOrDefault(false) }
    Page("Tổng quan", actions = { TextButton({ state.open(Screen.Add()) }) { Text("+ Thêm") } }) {
        if (!state.loaded && state.error.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth())
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Block(onClick = { state.open(Screen.Sites) }) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Silo(used.toFloat() / TOTAL, Color(0xFF2DD4BF), Modifier.size(96.dp, 110.dp))
                    Spacer(Modifier.width(16.dp))
                    Column {
                        Text(size((TOTAL - used).coerceAtLeast(0)), style = MaterialTheme.typography.headlineLarge)
                        Muted("còn trống, đã dùng ${size(used)}")
                        Text("${state.sites.size} site ›", color = MaterialTheme.colorScheme.primary)
                    }
                }
            }
            listOf(
                listOf(Triple("Phim sẵn sàng", films.size, "+$week tuần này"), Triple("Đang chạy", running, if (running > 0) "đang xử lý" else "rảnh")),
                listOf(Triple("Đang chờ", waiting, if (waiting > 0) "đang xếp hàng" else "không có job chờ"), Triple("Lỗi 24 giờ", failed, if (failed > 0) "cần thử lại" else "ổn định")),
            ).forEach { row ->
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    row.forEach { (name, value, note) ->
                        Card(Modifier.weight(1f)) {
                            Column(Modifier.padding(14.dp)) {
                                Muted(name)
                                Text("$value", style = MaterialTheme.typography.headlineLarge)
                                Muted(note)
                            }
                        }
                    }
                }
            }
            val days = (13 downTo 0).map { LocalDate.now().minusDays(it.toLong()) }
            val counts = days.map { d -> films.count { dayOf(it.addedAt) == d } }
            val max = (counts.maxOrNull() ?: 0).coerceAtLeast(1)
            Block("Phim thêm trong 14 ngày") {
                val primary = MaterialTheme.colorScheme.primary
                Canvas(Modifier.fillMaxWidth().height(90.dp)) {
                    val w = size.width / counts.size
                    counts.forEachIndexed { i, n ->
                        val h = (size.height * n / max).coerceAtLeast(4f)
                        drawRoundRect(primary, Offset(i * w + 3, size.height - h), Size(w - 6, h), CornerRadius(8f))
                    }
                }
                Muted("${days.first().dayOfMonth}/${days.first().monthValue} → hôm nay, ${counts.sum()} phim")
            }
            state.jobs.filter { it.state == "run" || it.state == "ask" }.forEach { job ->
                Block(onClick = { state.open(Screen.JobDetail(job.id)) }) {
                    Text(job.title, fontWeight = FontWeight.Bold)
                    Text("${STATE_NAMES[job.state]} · ${job.step}", color = stateColor(job.state), fontSize = 12.sp)
                }
            }
        }
    }
}

@Composable
fun Sites(state: AppState) {
    var filter by remember { mutableStateOf("") }
    val list = state.sites.filter { filter.isEmpty() || it.status == filter }
    Page("Kho site", state::back) {
        Chips(linkedMapOf("" to "Tất cả", "active" to "Còn chỗ", "near_limit" to "Gần đầy", "full" to "Đầy", "disabled" to "Đã tắt"), filter) { filter = it }
        Muted("${list.size} site, ${list.sumOf { it.movies }} phim, ${size(list.sumOf { it.bytes })}", Modifier.padding(bottom = 8.dp))
        LazyVerticalGrid(GridCells.Adaptive(150.dp), horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            items(list, key = { it.project }) { site ->
                val (label, color) = siteStatus(site.status)
                Card {
                    Column(Modifier.fillMaxWidth().padding(12.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                        Silo(if (site.cap > 0) site.bytes.toFloat() / site.cap else 0f, color, Modifier.size(82.dp, 92.dp))
                        Text(site.project, fontWeight = FontWeight.Bold)
                        Text("${size(site.bytes)} / ${size(site.cap)}", fontSize = 12.sp)
                        Muted("${site.movies} phim")
                        Text(label, color = color, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }
    }
}

@Composable
fun MoreTab(state: AppState) {
    val context = LocalContext.current
    fun browse(url: String) = runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
    val repo = state.jobs.firstOrNull()?.url?.substringBefore("/actions/runs/")
    Page("Thêm") {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(
                Triple("Thêm phim", "Từ link Drive, Yandex, PikPak, M3U8", { state.open(Screen.Add()) }),
                Triple("Magnet", "Quét và chọn file", { state.open(Screen.Magnet) }),
                Triple("Kho site", "${state.sites.size} site", { state.open(Screen.Sites) }),
                Triple("Tốc độ CDN", "Đo tốc độ tải từ máy này", { state.open(Screen.Speed) }),
                Triple("HLS Lab", "Thử cách cắt mảnh", { state.open(Screen.Lab) }),
                Triple("Cài đặt", "Giao diện, PikPak, bảo trì", { state.open(Screen.Settings) }),
                Triple("Trang xem phim", "Mở bằng trình duyệt", { browse(state.api.base + "/xem"); Unit }),
                Triple("GitHub Actions", "Xem log job", { browse(repo?.let { "$it/actions" } ?: "https://github.com"); Unit }),
            ).forEach { (name, note, open) ->
                Block(onClick = open) {
                    Text(name, fontWeight = FontWeight.Bold)
                    Muted(note)
                }
            }
        }
    }
}
