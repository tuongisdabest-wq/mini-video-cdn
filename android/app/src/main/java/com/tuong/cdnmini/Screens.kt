package com.tuong.cdnmini

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage
import coil.request.ImageRequest
import java.util.Locale

private val vi = Locale.forLanguageTag("vi-VN")
private const val TOTAL = 2_000_000_000_000L   // giống hằng TOTAL của dashboard web
private val categories = linkedMapOf("" to "Tất cả", "long" to "Phim dài", "normal" to "Thường", "sensitive" to "0001")

private fun size(bytes: Long) =
    if (bytes >= 1_000_000_000L) String.format(vi, "%.1f GB", bytes / 1e9) else String.format(vi, "%.0f MB", bytes / 1e6)

private fun length(seconds: Double): String {
    val m = (seconds / 60).toInt()
    return if (m >= 60) "${m / 60} giờ ${m % 60} phút" else "$m phút"
}

private fun statusOf(status: String) = when (status) {
    "full" -> "Đầy" to Color(0xFFF87171)
    "near_limit" -> "Gần đầy" to Color(0xFFFBBF24)
    "disabled" -> "Đã tắt" to Color(0xFF64748B)
    else -> "Còn chỗ" to Color(0xFF2DD4BF)
}

@Composable
fun Overview(data: Data, openSites: () -> Unit) {
    // phim 0001 không tính vào số đếm, giống dashboard web
    val films = data.films.count { it.category != "sensitive" }
    val used = if (data.sites.isNotEmpty()) data.sites.sumOf { it.bytes } else data.films.sumOf { it.bytes }
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Card(onClick = openSites) {
            Row(Modifier.fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                Silo(used.toFloat() / TOTAL, Color(0xFF2DD4BF), Modifier.size(96.dp, 110.dp))
                Spacer(Modifier.width(16.dp))
                Column {
                    Text(size((TOTAL - used).coerceAtLeast(0)), style = MaterialTheme.typography.headlineLarge)
                    Text("còn trống, đã dùng ${size(used)}", color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text("${data.sites.size} site ›", color = MaterialTheme.colorScheme.primary)
                }
            }
        }
        listOf(
            listOf("Phim sẵn sàng" to films, "Site" to data.sites.size),
            listOf("Đang chạy" to data.running, "Đang chờ" to data.waiting),
        ).forEach { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                row.forEach { (name, value) ->
                    Card(Modifier.weight(1f)) {
                        Column(Modifier.padding(16.dp)) {
                            Text(name, color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp)
                            Text("$value", style = MaterialTheme.typography.headlineLarge)
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun Sites(sites: List<Site>) {
    if (sites.isEmpty()) return Text("Chưa có site.")
    LazyVerticalGrid(
        GridCells.Adaptive(150.dp),
        horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        items(sites, key = { it.project }) { site ->
            val (label, color) = statusOf(site.status)
            Card {
                Column(Modifier.fillMaxWidth().padding(12.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    Silo(if (site.cap > 0) site.bytes.toFloat() / site.cap else 0f, color, Modifier.size(82.dp, 92.dp))
                    Text(site.project, fontWeight = FontWeight.Bold)
                    Text("${size(site.bytes)} / ${size(site.cap)}", fontSize = 12.sp)
                    Text("${site.movies} phim", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text(label, color = color, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}

@Composable
fun Library(api: Api, films: List<Film>) {
    var query by rememberSaveable { mutableStateOf("") }
    var category by rememberSaveable { mutableStateOf("") }
    // "Tất cả" không gồm 0001
    val shown = films.filter {
        (if (category.isEmpty()) it.category != "sensitive" else it.category == category) &&
            (it.title.contains(query.trim(), true) || it.id.contains(query.trim(), true))
    }
    OutlinedTextField(query, { query = it }, Modifier.fillMaxWidth(), singleLine = true, placeholder = { Text("Tìm theo tên hoặc mã") })
    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        categories.forEach { (key, name) -> FilterChip(category == key, { category = key }, { Text(name) }) }
    }
    Text("${shown.size} phim, ${size(shown.sumOf { it.bytes })}", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp)
    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp), contentPadding = PaddingValues(vertical = 8.dp)) {
        items(shown, key = { it.id }) { film ->
            Card {
                Row(Modifier.fillMaxWidth().padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
                    Thumb(api, film)
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text(film.title, fontWeight = FontWeight.Bold)
                        Text("${categories[film.category] ?: film.category} · ${length(film.duration)}", fontSize = 12.sp)
                        Text("${film.quality} · ${size(film.bytes)}", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
    }
}

@Composable
private fun Thumb(api: Api, film: Film) {
    val context = LocalContext.current
    Box(
        Modifier.size(96.dp, 58.dp).clip(RoundedCornerShape(10.dp)).background(Color.hsv((film.id.hashCode() and 0xFFFF) % 360f, .6f, .4f)),
        contentAlignment = Alignment.Center,
    ) {
        Text(film.title.take(1).uppercase(), fontWeight = FontWeight.Bold)
        film.thumb?.let { path ->
            val url = api.absolute(path)
            val request = ImageRequest.Builder(context).data(url)
            if (url.startsWith(api.base + "/")) request.addHeader("Cookie", api.cookie)
            AsyncImage(request.build(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
        }
    }
}
