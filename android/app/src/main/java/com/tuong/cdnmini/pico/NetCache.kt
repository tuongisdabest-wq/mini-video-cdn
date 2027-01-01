package com.tuong.cdnmini.pico

import android.content.Context
import android.net.ConnectivityManager
import android.net.Uri
import android.os.SystemClock
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.TransferListener
import androidx.media3.datasource.okhttp.OkHttpDataSource
import androidx.media3.database.StandaloneDatabaseProvider
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DataSpec
import androidx.media3.datasource.cache.CacheDataSource
import androidx.media3.datasource.cache.Cache
import androidx.media3.datasource.cache.CacheWriter
import androidx.media3.datasource.cache.ContentMetadata
import androidx.media3.datasource.cache.LeastRecentlyUsedCacheEvictor
import androidx.media3.datasource.cache.SimpleCache
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.upstream.DefaultBandwidthMeter
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import java.io.InterruptedIOException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.io.File
import java.net.URL
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicLong

/**
 * Đệm đĩa cho phim CDN, làm giống bộ điều phối sw.js ở web:
 * tải trước 3-5 phút (nhân theo tốc độ phát), 2 luồng, tua thì huỷ ngay đoạn cũ và dồn mạng cho đoạn mới,
 * trình phát sắp cạn bộ đệm thì tạm dừng tải nền. Xem xong hoặc quá 24 giờ thì xoá.
 */
object NetCache {
    private const val MAX = 2_000_000_000L
    private const val RESERVE = 1_000_000_000L
    private const val TTL = 24 * 3600_000L

    private var cache: SimpleCache? = null
    private var limit = 0L

    /** Tiến độ tải cả phim cho thẻ trên trình phát; null khi chỉ tải trước một đoạn. */
    data class Progress(val percent: Int, val secondsLeft: Long?, val bytesPerSec: Long, val complete: Boolean)

    var progress by mutableStateOf<Progress?>(null)
        private set

    /** Các độ phân giải (chiều cao) của phim đang phát, cao đến thấp; rỗng khi chỉ có một mức. Dùng cho nút chọn chất lượng. */
    var levels by mutableStateOf<List<Int>>(emptyList())
        private set

    /** Chất lượng chọn tay: 0 = tự động, khác 0 = chiều cao (vd 1080). Chỉ giữ trong phiên. */
    var manual by mutableIntStateOf(0)

    /** Số phút tải trước: 0 = tự động (3 phút, 5 phút nếu mạng nhanh), hoặc 1, 3, 5. */
    var minutes by mutableIntStateOf(0)
        private set

    /** Chỉ tải trước khi không dùng mạng tính phí (4G/5G). */
    var wifiOnly by mutableStateOf(false)
        private set

    private var optsLoaded = false

    private fun opts(ctx: Context) = ctx.getSharedPreferences("netcache_opts", Context.MODE_PRIVATE)

    fun loadOpts(ctx: Context) {
        if (optsLoaded) return
        optsLoaded = true
        minutes = opts(ctx).getInt("minutes", 0)
        wifiOnly = opts(ctx).getBoolean("wifiOnly", false)
    }

    fun setMinutes(ctx: Context, v: Int) {
        minutes = v
        opts(ctx).edit().putInt("minutes", v).apply()
    }

    fun setWifiOnly(ctx: Context, v: Boolean) {
        wifiOnly = v
        opts(ctx).edit().putBoolean("wifiOnly", v).apply()
    }

    @Synchronized
    private fun get(ctx: Context): SimpleCache {
        cache?.let { return it }
        val app = ctx.applicationContext
        val dir = File(app.cacheDir, "netcache").apply { mkdirs() }
        val used = dir.walk().filter { it.isFile }.sumOf { it.length() }
        limit = minOf(MAX, maxOf(0L, dir.usableSpace + used - RESERVE))
        return SimpleCache(dir, LeastRecentlyUsedCacheEvictor(limit), StandaloneDatabaseProvider(app))
            .also { cache = it }
    }

    fun factory(ctx: Context, upstream: DataSource.Factory): CacheDataSource.Factory =
        CacheDataSource.Factory()
            .setCache(get(ctx))
            .setUpstreamDataSourceFactory(upstream)
            .setFlags(CacheDataSource.FLAG_IGNORE_CACHE_ON_ERROR)

    private fun prefs(ctx: Context) = ctx.getSharedPreferences("netcache", Context.MODE_PRIVATE)

    /** Thư mục phiên bản của phim, dùng làm tiền tố khoá cache. */
    private fun prefix(url: String) = url.substringBefore('?').substringBeforeLast('/') + "/"

    fun touch(ctx: Context, url: String) {
        prefs(ctx).edit().putLong(prefix(url), System.currentTimeMillis()).apply()
    }

    private fun remove(ctx: Context, pre: String) {
        val c = get(ctx)
        c.keys.filter { it.startsWith(pre) }.forEach { c.removeResource(it) }
    }

    /** Đã xem hết: xoá ngay. */
    fun finished(ctx: Context, url: String) {
        remove(ctx, prefix(url))
        prefs(ctx).edit().remove(prefix(url)).apply()
    }

    /** Gọi lúc mở app (luồng nền): xoá phim không xem quá 24 giờ. */
    fun purge(ctx: Context) {
        try {
            val now = System.currentTimeMillis()
            val all = prefs(ctx).all
            val alive = all.filter { now - (it.value as Long) < TTL }.keys
            val c = get(ctx)
            c.keys.filter { key -> alive.none { key.startsWith(it) } }.forEach { c.removeResource(it) }
            val edit = prefs(ctx).edit()
            (all.keys - alive).forEach { edit.remove(it) }
            edit.apply()
        } catch (_: Exception) {
        }
    }

    private fun lines(url: String): List<String> {
        val c = URL(url).openConnection()
        c.connectTimeout = 10_000
        c.readTimeout = 10_000
        return c.getInputStream().bufferedReader().use { it.readLines() }
    }

    private fun resolve(base: String, ref: String) = URL(URL(base), ref).toString()

    private class Variant(val w: Int, val h: Int, val bw: Long, val url: String)

    private class Seg(val at: Long, val url: String, val dur: Long)

    /** Một lượt tải nền đang chạy; huỷ không mất gì vì phần đã ghi vẫn nằm trong cache. */
    private class Dl(val idx: Int, val url: String) {
        @Volatile var frac = 0f
        @Volatile var writer: CacheWriter? = null
        @Volatile var stopped = false
        val done = CountDownLatch(1)   // mở khi lượt tải đã nhả khoá cache
        var job: Job? = null
        fun stop() {
            stopped = true
            writer?.cancel()
            job?.cancel()
        }
    }

    /** Các lượt tải nền đang chạy, để trình phát tiếp quản thay vì tải trùng. */
    private val inflight = ConcurrentHashMap<String, Dl>()
    /** Các mảnh trình phát đang tự đọc: tải nền không đụng vào. */
    private val playerOpen: MutableSet<String> = ConcurrentHashMap.newKeySet()

    /** Một client cho cả app: sang phim khác vẫn dùng lại kết nối, không bắt tay TLS lại. */
    private val client by lazy {
        OkHttpClient.Builder()
            .followRedirects(true)
            .followSslRedirects(true)
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.SECONDS)
            .build()
    }

    fun upstream(ctx: Context): DataSource.Factory =
        DefaultDataSource.Factory(ctx.applicationContext, OkHttpDataSource.Factory(client).setUserAgent(VLC_UA))

    /** Nguồn dữ liệu cho trình phát: đọc qua cache, và giành lại mảnh đang được tải nền. */
    fun playerFactory(ctx: Context, upstream: DataSource.Factory): DataSource.Factory {
        val cached = factory(ctx, upstream)
        return DataSource.Factory { Handoff(cached.createDataSource()) }
    }

    /**
     * Mảnh đang tải nền mà trình phát cần: gần xong thì chờ nốt, chưa thì dừng lượt nền.
     * Phần đã tải được ghi vào cache, trình phát đọc từ đĩa rồi tải tiếp phần còn lại.
     */
    private fun takeOver(url: String) {
        val d = inflight[url] ?: return
        try {
            if (d.frac >= 0.75f && d.done.await(1_500, TimeUnit.MILLISECONDS)) return
            d.stop()
            d.done.await(800, TimeUnit.MILLISECONDS)
        } catch (_: InterruptedException) {
            throw InterruptedIOException()
        }
    }

    private class Handoff(private val inner: DataSource) : DataSource {
        private var key: String? = null
        override fun addTransferListener(transferListener: TransferListener) = inner.addTransferListener(transferListener)
        override fun open(dataSpec: DataSpec): Long {
            val url = dataSpec.uri.toString()
            if (!url.substringBefore('?').endsWith(".m3u8")) {
                key = url
                playerOpen.add(url)
                takeOver(url)
            }
            return inner.open(dataSpec)
        }
        override fun read(buffer: ByteArray, offset: Int, length: Int) = inner.read(buffer, offset, length)
        override fun getUri() = inner.uri
        override fun getResponseHeaders() = inner.responseHeaders
        override fun close() {
            try {
                inner.close()
            } finally {
                key?.let { playerOpen.remove(it) }
                key = null
            }
        }
    }

    /** Một lượt ghi vào cache, đăng ký trong [inflight]; tốc độ được tính chung vào bộ đo băng thông. */
    private fun CoroutineScope.download(ctx: Context, source: CacheDataSource.Factory, d: Dl, onBytes: (Long) -> Unit = {}, onEnd: (Boolean) -> Unit = {}) {
        val input = source.createDataSource()
        DefaultBandwidthMeter.getSingletonInstance(ctx).transferListener?.let(input::addTransferListener)
        val w = CacheWriter(
            input,
            DataSpec(Uri.parse(d.url)),
            null,
            CacheWriter.ProgressListener { requestLength, bytesCached, newBytes ->
                onBytes(newBytes)
                if (requestLength > 0) d.frac = bytesCached.toFloat() / requestLength
            },
        )
        d.writer = w
        inflight[d.url] = d
        d.job = launch(Dispatchers.IO) {
            try {
                if (!d.stopped) w.cache()
                onEnd(true)
            } catch (_: Exception) {
                if (!d.stopped) onEnd(false)
            }
        }.also { job ->
            job.invokeOnCompletion {
                inflight.remove(d.url, d)
                d.done.countDown()
            }
        }
    }

    /**
     * Làm nóng trước khi bấm Phát: tải sẵn init và 3 mảnh đầu tính từ chỗ đang xem dở.
     * Rời trang thì dừng; phần đã tải vẫn dùng được.
     */
    suspend fun warm(ctx: Context, url: String, upstream: DataSource.Factory, fromMs: Long) {
        loadOpts(ctx)
        if (wifiOnly && ctx.getSystemService(ConnectivityManager::class.java).isActiveNetworkMetered) return
        touch(ctx, url)
        val bps = DefaultBandwidthMeter.getSingletonInstance(ctx).bitrateEstimate.toDouble()
        val urls = try {
            withContext(Dispatchers.IO) {
                val variants = loadVariants(url)
                val pick = variants.firstOrNull { it.h == manual }
                    ?: variants.filter { it.bw * 1.3 <= bps }.maxByOrNull { it.h * 1_000_000_000L + it.bw }
                    ?: variants.minByOrNull { it.bw }
                    ?: return@withContext emptyList()
                val segs = loadSegments(pick.url)
                val init = lines(pick.url).firstOrNull { it.startsWith("#EXT-X-MAP:") }
                    ?.substringAfter("URI=\"", "")?.substringBefore('"')?.takeIf { it.isNotEmpty() }
                    ?.let { resolve(pick.url, it) }
                val from = maxOf(0, segs.indexOfLast { it.at <= fromMs })
                listOfNotNull(init) + segs.drop(from).take(3).map { it.url }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            return
        }
        val source = factory(ctx, upstream)
        val cache = get(ctx)
        for (u in urls) {
            if (u in playerOpen || inflight.containsKey(u) || full(cache, u)) continue
            val d = Dl(-1, u)
            coroutineScope {
                download(ctx, source, d)
                try {
                    d.job?.join()
                } finally {
                    d.stop()
                }
            }
        }
    }

    private val resRe = Regex("RESOLUTION=(\\d+)x(\\d+)")
    private val bwRe = Regex("(?:^|[:,])BANDWIDTH=(\\d+)")

    /** Các mức chất lượng trong master. Link là playlist một mức thì coi như có đúng một mức. */
    private fun loadVariants(master: String): List<Variant> {
        val m = lines(master)
        val out = ArrayList<Variant>()
        for ((i, l) in m.withIndex()) {
            if (!l.startsWith("#EXT-X-STREAM-INF")) continue
            val next = m.drop(i + 1).firstOrNull { it.isNotBlank() && !it.startsWith("#") } ?: continue
            val r = resRe.find(l)
            out.add(
                Variant(
                    r?.groupValues?.get(1)?.toInt() ?: 0,
                    r?.groupValues?.get(2)?.toInt() ?: 0,
                    bwRe.find(l)?.groupValues?.get(1)?.toLong() ?: 0L,
                    resolve(master, next),
                ),
            )
        }
        if (out.isEmpty() && m.any { it.startsWith("#EXTINF") }) out.add(Variant(0, 0, 0L, master))
        return out
    }

    /** (thời điểm bắt đầu ms, url) của từng segment trong một mức. */
    private fun loadSegments(variant: String): List<Seg> {
        var at = 0L
        var dur = 0L
        val out = ArrayList<Seg>()
        for (l in lines(variant)) {
            if (l.startsWith("#EXTINF:")) {
                dur = (l.removePrefix("#EXTINF:").substringBefore(',').trim().toDoubleOrNull() ?: 0.0).times(1000).toLong()
            } else if (l.isNotBlank() && !l.startsWith("#")) {
                out.add(Seg(at, resolve(variant, l.trim()), dur))
                at += dur
            }
        }
        return out
    }

    private fun lock(player: ExoPlayer, width: Int, height: Int) {
        val b = player.trackSelectionParameters.buildUpon()
        if (width > 0) {
            b.setMaxVideoSize(width, height).setMinVideoSize(width, height)
        } else {
            b.setMaxVideoSize(Int.MAX_VALUE, Int.MAX_VALUE).setMinVideoSize(0, 0)
        }
        player.trackSelectionParameters = b.build()
    }

    /** Đoạn đã nằm đủ trong cache (khoá cache = url, giống cách trình phát dùng). */
    private fun full(cache: Cache, url: String): Boolean {
        val len = ContentMetadata.getContentLength(cache.getContentMetadata(url))
        return len > 0 && cache.isCached(url, 0, len)
    }

    /**
     * Chạy trên luồng chính suốt lúc phát; tự huỷ khi thoát trình phát.
     * - Tải trước 3 phút (5 phút nếu mạng từ 15 Mbps và không tính phí), nhân theo tốc độ phát.
 * - Chế độ Tự động, mạng không tính phí và đủ chỗ: tải cả phim (mọi phim), 3 luồng.
 * - 0001 dưới 20 phút: khi tải cả phim thì 0/2/5 luồng tuỳ lượng đệm, không tạm dừng.
     * - Không bao giờ tải trùng mảnh trình phát đang đọc (xem takeOver).
 * - Còn lại tối đa 2 luồng; vừa tua thì chỉ 1 luồng cho đến khi có đệm.
 * - Tua: huỷ ngay các đoạn ngoài cửa sổ mới (trừ đoạn đã tải trên 70%).
     * - Bộ đệm của trình phát dưới 12 giây thì tạm dừng tải nền (và huỷ phần xa), trên 20 giây mới chạy lại.
     */
    suspend fun prefetch(ctx: Context, player: ExoPlayer, url: String, upstream: DataSource.Factory, fast: Boolean = false) {
        coroutineScope {
            val meter = DefaultBandwidthMeter.getSingletonInstance(ctx)
            val net = ctx.getSystemService(ConnectivityManager::class.java)
            val source = factory(ctx, upstream)
            val cache = get(ctx)
            val active = HashMap<String, Dl>()
            val done = ConcurrentHashMap.newKeySet<String>()
            val failAt = ConcurrentHashMap<String, Long>()
            var variants = emptyList<Variant>()
            var cur: Variant? = null
            var locked: Variant? = null
            var segs = emptyList<Seg>()
            var seekAt = 0L
            var paused = false
            var applied = manual
            loadOpts(ctx)
            val got = AtomicLong()   // số byte tải nền đã ghi, để tính tốc độ
            var lastGot = 0L
            var lastAt = SystemClock.elapsedRealtime()
            var rate = 0.0
            var complete = false
            val sizes = HashMap<String, Long>()   // cỡ mảnh đã xong, chỉ hỏi cache một lần
            progress = null
            // 0001 dưới 20 phút: tải cả phim dồn dập hơn
            fun short() = fast && player.duration in 1 until 20 * 60_000L

            val listener = object : Player.Listener {
                override fun onPositionDiscontinuity(
                    oldPosition: Player.PositionInfo,
                    newPosition: Player.PositionInfo,
                    reason: Int,
                ) {
                    if (reason == Player.DISCONTINUITY_REASON_SEEK) {
                        seekAt = SystemClock.elapsedRealtime()
                        // 0001: dừng ngay các lượt nằm xa chỗ vừa tua tới; lượt còn dùng được thì giữ (tua ±10 giây không mất công)
                        if (fast) {
                            val t = newPosition.positionMs
                            active.values.toList().forEach { d ->
                                val at = segs.getOrNull(d.idx)?.at ?: -1L
                                if (at < t - 2_000 || at > t + 12_000) {
                                    d.stop()
                                    active.remove(d.url)
                                }
                            }
                        }
                    }
                }
            }
            player.addListener(listener)

            fun begin(idx: Int, s: Seg) {
                val d = Dl(idx, s.url)
                active[s.url] = d
                download(ctx, source, d, onBytes = { got.addAndGet(it) }) { ok ->
                    if (ok) done.add(s.url) else failAt[s.url] = SystemClock.elapsedRealtime()
                }
            }

            try {
                // đọc danh sách mức chất lượng sớm để nút "Chất lượng" hiện ngay
                variants = try {
                    withContext(Dispatchers.IO) { loadVariants(url) }
                } catch (_: Exception) {
                    emptyList()
                }
                if (variants.size > 1) levels = variants.map { it.h }.filter { it > 0 }.distinct().sortedDescending()
                // chờ có số đo tốc độ và đủ đệm đầu; chọn chất lượng tay thì áp dụng ngay
                var waited = 0
                while (waited < 6_000 && manual == applied && !(short() && waited >= 2_000)) {
                    delay(500)
                    waited += 500
                }
                while (true) {
                    val now = SystemClock.elapsedRealtime()
                    active.entries.removeAll { it.value.job?.isCompleted == true }
                    val mbps = meter.bitrateEstimate / 1_000_000.0
                    val bps = mbps * 1_000_000

                    if (variants.isEmpty()) {
                        variants = try {
                            withContext(Dispatchers.IO) { loadVariants(url) }
                        } catch (_: Exception) {
                            emptyList()
                        }
                        if (variants.isEmpty()) {
                            delay(10_000)
                            continue
                        }
                        levels = if (variants.size > 1) variants.map { it.h }.filter { it > 0 }.distinct().sortedDescending() else emptyList()
                    }

                    // đổi chất lượng tay: bỏ khoá và các lượt tải của mức cũ, chọn lại từ đầu
                    if (manual != applied) {
                        applied = manual
                        lock(player, 0, 0)
                        locked = null
                        cur = null
                        complete = false
                        progress = null
                        active.values.forEach { it.stop() }
                        active.clear()
                    }

                    // mạng tụt dưới mức đang khoá: trả lại chế độ tự chọn chất lượng
                    val lk = locked
                    if (lk != null && applied == 0 && !complete && bps < lk.bw * 0.9) {
                        lock(player, 0, 0)
                        locked = null
                        cur = null
                        active.values.forEach { it.stop() }
                        active.clear()
                    }
                    if (cur == null) {
                        // mức cao nhất mà mạng gánh được (dư 30%); chỉ có một mức thì lấy luôn
                        val chosen = if (applied != 0) variants.firstOrNull { it.h == applied } else null
                        val pick = if (variants.size == 1) {
                            variants[0]
                        } else if (chosen != null) {
                            chosen
                        } else {
                            variants.filter { it.bw * 1.3 <= bps }.maxByOrNull { it.h * 1_000_000_000L + it.bw }
                        }
                        if (pick == null) {
                            delay(3_000)
                            continue
                        }
                        segs = try {
                            withContext(Dispatchers.IO) { loadSegments(pick.url) }
                        } catch (_: Exception) {
                            emptyList()
                        }
                        if (segs.isEmpty()) {
                            delay(10_000)
                            continue
                        }
                        cur = pick
                        complete = false
                        segs.forEach { if (full(cache, it.url)) done.add(it.url) }
                        if (variants.size > 1 && pick.w > 0) {
                            lock(player, pick.w, pick.h) // giữ một mức để không phí phần đã tải
                            locked = pick
                        }
                    }

                    val metered = net.isActiveNetworkMetered
                    val pos = player.currentPosition
                    val buffered = player.totalBufferedDuration
                    val speed = player.playbackParameters.speed.coerceAtLeast(1f)
                    val mins = if (minutes != 0) minutes else if (mbps >= 15 && !metered) 5 else 3
                    val ahead = ((mins * 60_000L) * speed).toLong()
                    val allowed = !(wifiOnly && metered)
                    // ước lượng cỡ cả phim: theo các đoạn đã tải, chưa có thì theo BANDWIDTH của mức đang chọn
                    var total = 0L
                    var doneDur = 0L
                    var doneBytes = 0L
                    var doneCount = 0
                    for (s in segs) {
                        total += s.dur
                        if (s.url in done) {
                            doneCount++
                            doneDur += s.dur
                            doneBytes += sizes[s.url]
                                ?: ContentMetadata.getContentLength(cache.getContentMetadata(s.url))
                                    .coerceAtLeast(0L).also { if (it > 0) sizes[s.url] = it }
                        }
                    }
                    complete = doneCount == segs.size
                    val size = if (doneDur > 0) (doneBytes.toDouble() / doneDur * total).toLong()
                    else (cur?.bw ?: 0L) / 8 * total / 1000
                    // tải cả phim: chế độ Tự động, không tính phí (Wi-Fi) và đủ chỗ (tối đa 2 GB)
                    val all = minutes == 0 && !metered && size > 0 && size <= limit * 0.95
                    val rush = all && short()
                    val end = if (all) Long.MAX_VALUE else pos + ahead

                    // tốc độ và thời gian còn lại, cập nhật mỗi giây
                    if (now - lastAt >= 1_000) {
                        val bytes = got.get()
                        val inst = (bytes - lastGot) * 1000.0 / (now - lastAt)
                        rate = if (rate <= 0) inst else rate * 0.6 + inst * 0.4
                        lastGot = bytes
                        lastAt = now
                    }
                    progress = if ((all || complete) && total > 0) {
                        val part = active.values.sumOf { d -> (segs.getOrNull(d.idx)?.dur ?: 0L) * d.frac.toDouble() }
                        val frac = ((doneDur + part) / total).coerceIn(0.0, 1.0)
                        val left = if (rate > 10_000 && size > 0) (size * (1 - frac) / rate).toLong() else null
                        Progress(if (complete) 100 else (frac * 100).toInt().coerceAtMost(99), left, rate.toLong(), complete)
                    } else {
                        null
                    }

                    if (rush) {
                        paused = false
                    } else if (paused) {
                        if (buffered > 20_000) paused = false
                    } else if (buffered < 12_000) {
                        paused = true
                    }

                    val posIdx = maxOf(0, segs.indexOfLast { it.at <= pos })
                    val firstIdx = maxOf(0, segs.indexOfLast { it.at <= pos + buffered })
                    val lastIdx = segs.indexOfLast { it.at < end }

                    // tua / đệm cạn: huỷ đoạn nằm ngoài cửa sổ, dồn mạng cho đoạn trình phát đang cần
                    for (d in active.values.toList()) {
                        val outside = !all && (d.idx < posIdx || d.idx > lastIdx)
                        val tooFar = paused && (d.idx > firstIdx + 1 || d.idx < posIdx)
                        if (!allowed || ((outside || tooFar) && d.frac < 0.7f)) {
                            d.stop()
                            active.remove(d.url)
                        }
                    }

                    if (allowed && !paused && (all || lastIdx >= firstIdx) && limit >= 100_000_000L) {
                        // 0001 ngắn: số luồng theo lượng đệm. Sắp cạn thì nhường hết mạng cho mảnh đang phát.
                        val max = if (rush) {
                            if (buffered < 2_000 && player.isLoading) 0 else if (buffered < 8_000) 2 else 5
                        } else if (now - seekAt < 6_000 && buffered < 15_000) 1 else if (all) 3 else 2
                        // trước hết từ chỗ đang xem tới cuối; tải cả phim thì sau đó lùi dần về đầu
                        val order = (firstIdx..lastIdx).toList() + if (all) (firstIdx - 1 downTo 0).toList() else emptyList()
                        var left = max - active.size
                        for (i in order) {
                            if (left <= 0) break
                            val s = segs[i]
                            val failed = failAt[s.url]?.let { now - it < 5_000 } == true
                            if (s.url !in done && s.url !in active && s.url !in playerOpen && !failed) {
                                if (full(cache, s.url)) {
                                    done.add(s.url)
                                } else {
                                    begin(i, s)
                                    left--
                                }
                            }
                        }
                    }
                    delay(if (rush) 150 else 500)
                }
            } finally {
                levels = emptyList()
                progress = null
                player.removeListener(listener)
                active.values.forEach { it.stop() }
                active.clear()
            }
        }
    }
}
