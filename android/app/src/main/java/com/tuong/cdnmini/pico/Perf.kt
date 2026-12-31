package com.tuong.cdnmini.pico

import android.content.Context
import android.os.SystemClock
import android.util.Log
import androidx.media3.common.Player
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.analytics.AnalyticsListener
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.datasource.DataSource
import java.text.SimpleDateFormat
import java.util.ArrayDeque
import java.util.Date
import java.util.Locale

/**
 * Nhật ký tốc độ: chỉ ghi các con số thời gian (ms), KHÔNG ghi tên file, đường dẫn hay mã.
 * Xem/chép ở Cài đặt > Chẩn đoán > "Chép nhật ký tốc độ". Mất khi đóng app.
 */
object Perf {
    private val lines = ArrayDeque<String>()
    private val fmt = SimpleDateFormat("HH:mm:ss.SSS", Locale.US)

    @Volatile var tap = 0L

    @Synchronized fun add(s: String) {
        lines.addLast(fmt.format(Date()) + "  " + s)
        while (lines.size > 200) lines.removeFirst()
        Log.d("PICO_PERF", s)
    }

    @Synchronized fun dump(): String = lines.joinToString("\n")

    /** Đánh dấu thời điểm người dùng bấm phát / tua; các mốc sau tính từ đây. */
    fun mark(what: String) {
        tap = SystemClock.elapsedRealtime()
        add("— $what")
    }

    fun since(): Long = SystemClock.elapsedRealtime() - tap
}

/** Ghi mốc khung hình đầu tiên (sau bấm phát hoặc sau tua) và số khung bị rớt. */
object PerfListener : AnalyticsListener {
    override fun onRenderedFirstFrame(eventTime: AnalyticsListener.EventTime, output: Any, renderTimeMs: Long) {
        Perf.add("khung hình đầu: ${Perf.since()} ms kể từ lúc bấm/tua")
    }

    override fun onDroppedVideoFrames(eventTime: AnalyticsListener.EventTime, droppedFrames: Int, elapsedMs: Long) {
        Perf.add("rớt $droppedFrames khung trong $elapsedMs ms")
    }

    override fun onPositionDiscontinuity(
        eventTime: AnalyticsListener.EventTime,
        oldPosition: Player.PositionInfo,
        newPosition: Player.PositionInfo,
        reason: Int,
    ) {
        if (reason == Player.DISCONTINUITY_REASON_SEEK) Perf.mark("tua")
    }
}

/**
 * Tạo ExoPlayer. Phát từ gói trên máy (nguồn đọc rất nhanh) thì bắt đầu phát sau ~0,3 giây dữ liệu
 * và giữ bộ đệm ngắn (tối đa 48 MB) để đỡ tốn RAM; phát mạng giữ mặc định.
 */
fun newPlayer(ctx: Context, dsf: DataSource.Factory, local: Boolean, cdn: Boolean = false, fast: Boolean = false): ExoPlayer {
    val b = ExoPlayer.Builder(ctx)
        .setRenderersFactory(FxRenderersFactory(ctx))
        .setMediaSourceFactory(DefaultMediaSourceFactory(dsf))
    if (local) {
        b.setLoadControl(
            DefaultLoadControl.Builder()
                .setBufferDurationsMs(10_000, 20_000, 300, 1_000)
                .setTargetBufferBytes(48 * 1024 * 1024)
                .setPrioritizeTimeOverSizeThresholds(false)
                .build(),
        )
    }
    if (cdn) {
        // phim CDN (khớp hls.js ở web): đệm RAM 90 giây, tối đa 150 MB, giữ lại phía sau 30 giây để tua lùi không tải lại
        b.setLoadControl(
            DefaultLoadControl.Builder()
                // 0001 (fast): đủ 0,7 giây là phát, kể cả ngay sau khi tua
                .setBufferDurationsMs(45_000, 90_000, if (fast) 700 else 1_500, 3_000)
                .setTargetBufferBytes(150 * 1024 * 1024)
                .setPrioritizeTimeOverSizeThresholds(false)
                .setBackBuffer(30_000, true)
                .build(),
        )
    }
    return b.build().also { it.addAnalyticsListener(PerfListener) }
}
