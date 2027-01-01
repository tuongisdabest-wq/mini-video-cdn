package com.tuong.cdnmini.pico

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.setValue
import androidx.media3.common.C
import androidx.media3.common.audio.AudioProcessor.AudioFormat
import androidx.media3.common.audio.BaseAudioProcessor
import androidx.media3.common.util.UnstableApi
import java.nio.ByteBuffer
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.tanh

/** Tăng âm lượng khi phát (mặc định +10 dB), chạy cả loa ngoài lẫn tai nghe, mọi số kênh. */
object Boost {
    val levels = listOf(0, 6, 10)
    var db by mutableIntStateOf(10)
        private set

    internal val processor = BoostProcessor()

    /** Chế độ Extreme: to thêm khoảng 2 dB sau limiter. */
    var extra = false
        set(v) { field = v; processor.extra = v }

    /** true khi chế độ Sát tai đang tự lo âm lượng. */
    var bypassed = false
        set(v) { field = v; processor.gain = if (v) 1f else 10f.pow(db / 20f) }

    private fun sp(ctx: Context) = ctx.getSharedPreferences("audio", Context.MODE_PRIVATE)

    fun load(ctx: Context) {
        db = sp(ctx).getInt("boostDb", 10)
        processor.gain = if (bypassed) 1f else 10f.pow(db / 20f)
    }

    fun set(ctx: Context, value: Int) {
        sp(ctx).edit().putInt("boostDb", value).apply()
        load(ctx)
        AudioFx.push()
    }
}

/**
 * Khuếch đại kèm limiter: chia mỗi khối âm thanh thành đoạn 2 ms, biết trước đỉnh của đoạn kế
 * tiếp nên hạ gain kịp, không để vượt trần (không rè do cắt đỉnh) và không thêm độ trễ.
 */
@UnstableApi
class BoostProcessor : BaseAudioProcessor() {
    @Volatile var gain = 1f
    /** Thêm +2 dB sau limiter, bo mềm đỉnh để không vượt trần (tăng trước limiter thì bị ép lại hết). */
    @Volatile var extra = false
    private var current = -1f

    override fun onConfigure(inputAudioFormat: AudioFormat): AudioFormat =
        if (inputAudioFormat.encoding == C.ENCODING_PCM_16BIT) inputAudioFormat else AudioFormat.NOT_SET

    override fun onFlush() {
        current = -1f
    }

    override fun queueInput(inputBuffer: ByteBuffer) {
        val n = inputBuffer.remaining()
        if (n == 0) return
        val out = replaceOutputBuffer(n)
        val g = gain
        val hot = extra
        val ch = inputAudioFormat.channelCount
        val frames = n / (2 * ch)
        if ((g <= 1f && !hot) || frames == 0) {
            current = -1f
            out.put(inputBuffer)
            out.flip()
            return
        }
        val start = inputBuffer.position()
        val size = max(1, inputAudioFormat.sampleRate / 500)
        val blocks = (frames + size - 1) / size
        val need = FloatArray(blocks) { b ->
            var peak = 0
            var i = b * size * ch
            val end = min(frames, (b + 1) * size) * ch
            while (i < end) {
                peak = max(peak, abs(inputBuffer.getShort(start + i * 2).toInt()))
                i++
            }
            if (peak == 0) g else min(g, CEIL / peak)
        }
        val release = 1f - exp(-size.toFloat() / (inputAudioFormat.sampleRate * 0.15f))
        var from = if (current < 0f) need[0] else min(current, need[0])
        for (b in 0 until blocks) {
            val first = b * size
            val count = min(frames, first + size) - first
            val to = minOf(need[b], need[min(b + 1, blocks - 1)], from + max(0f, g - from) * release)
            for (f in 0 until count) {
                val k = from + (to - from) * (f + 1) / count
                for (c in 0 until ch) {
                    val x = inputBuffer.getShort(start + ((first + f) * ch + c) * 2)
                    val y = if (hot) lift(x * k) else x * k
                    out.putShort(y.toInt().coerceIn(-32768, 32767).toShort())
                }
            }
            from = to
        }
        current = from
        inputBuffer.position(start + frames * 2 * ch)
        if (inputBuffer.hasRemaining()) out.put(inputBuffer)
        out.flip()
    }

    private fun lift(x: Float): Float {
        val y = x * EXTRA_GAIN
        val a = abs(y)
        if (a <= KNEE) return y
        val z = KNEE + (CEIL - KNEE) * tanh((a - KNEE) / (CEIL - KNEE))
        return if (y < 0f) -z else z
    }

    private companion object {
        const val CEIL = 31800f // khoảng -0,26 dBFS
        const val EXTRA_GAIN = 1.2589f // +2 dB
        const val KNEE = 22900f // bắt đầu bo mềm ở khoảng 0,7 biên độ tối đa
    }
}
