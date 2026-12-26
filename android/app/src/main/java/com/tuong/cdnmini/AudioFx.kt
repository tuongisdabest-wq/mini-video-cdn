package com.tuong.cdnmini

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.media3.common.C
import androidx.media3.common.audio.AudioProcessor
import androidx.media3.common.audio.AudioProcessor.AudioFormat
import androidx.media3.common.audio.BaseAudioProcessor
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.audio.AudioSink
import androidx.media3.exoplayer.audio.DefaultAudioSink
import java.nio.ByteBuffer

// Lấy từ Pico (AudioFx): cùng lõi DSP, phần cài đặt rút gọn cho minicdn.

/**
 * AudioProcessor của Media3, chèn vào AudioSink của ExoPlayer. Chỉ sửa mẫu PCM ngay trước khi ra
 * loa/tai nghe nên không đụng tới giải mã hay hình ảnh của video.
 *
 * Fallback: định dạng không hỗ trợ (không phải PCM 16-bit, hoặc không phải mono/stereo) -> trả về
 * NOT_SET, Media3 tự bỏ qua bộ xử lý này và âm thanh đi nguyên bản. Không bao giờ ném lỗi làm hỏng phát.
 */
@UnstableApi
class FxProcessor : BaseAudioProcessor() {
    @Volatile private var params = FxParams(false, false, false, false, 0)
    private var core: FxCore? = null
    private var channels = 0

    fun setParams(p: FxParams) {
        params = p
        core?.set(p)
    }

    override fun onConfigure(inputAudioFormat: AudioFormat): AudioFormat {
        if (inputAudioFormat.encoding != C.ENCODING_PCM_16BIT ||
            inputAudioFormat.channelCount !in 1..2 ||
            inputAudioFormat.sampleRate < 8000
        ) return AudioFormat.NOT_SET
        return inputAudioFormat
    }

    override fun onFlush() {
        val f = inputAudioFormat
        channels = f.channelCount
        val c = FxCore(f.sampleRate.toDouble(), f.channelCount)
        c.set(params)
        c.beginBlock()
        c.reset()
        core = c
    }

    override fun onReset() {
        core = null
    }

    override fun queueInput(inputBuffer: ByteBuffer) {
        val n = inputBuffer.remaining()
        if (n == 0) return
        val c = core
        val out = replaceOutputBuffer(n)
        if (c == null) {
            out.put(inputBuffer)
            out.flip()
            return
        }
        c.beginBlock()
        val ch = channels
        var pos = inputBuffer.position()
        val end = pos + (n / (2 * ch)) * (2 * ch)
        if (c.bypassed) {
            out.put(inputBuffer)
        } else {
            val k = 1f / 32768f
            // Đọc/ghi từng byte, little-endian tường minh, không phụ thuộc thứ tự byte của buffer.
            while (pos < end) {
                val l = s16(inputBuffer, pos) * k
                if (ch == 2) {
                    val r = s16(inputBuffer, pos + 2) * k
                    c.frame(l, r)
                    put16(out, c.outL)
                    put16(out, c.outR)
                    pos += 4
                } else {
                    c.frame(l, l)
                    put16(out, c.outL)
                    pos += 2
                }
            }
            inputBuffer.position(end)
            if (inputBuffer.hasRemaining()) out.put(inputBuffer) // phần lẻ (không xảy ra với PCM chuẩn)
        }
        out.flip()
    }

    private fun s16(b: ByteBuffer, i: Int): Int =
        ((b.get(i).toInt() and 0xFF) or (b.get(i + 1).toInt() shl 8))

    private fun put16(out: ByteBuffer, x: Float) {
        var v = Math.round(x * 32768f)
        if (v > 32767) v = 32767 else if (v < -32768) v = -32768
        out.put(v.toByte())
        out.put((v shr 8).toByte())
    }
}

/** Chỉ thay AudioSink để gắn bộ tăng cường và tăng âm lượng. */
@UnstableApi
class FxRenderersFactory(ctx: Context) : DefaultRenderersFactory(ctx) {
    init {
        Boost.load(ctx)
        AudioFx.load(ctx)
    }

    override fun buildAudioSink(context: Context, enableFloatOutput: Boolean, enableAudioTrackPlaybackParams: Boolean): AudioSink =
        DefaultAudioSink.Builder(context)
            .setEnableFloatOutput(enableFloatOutput)
            .setEnableAudioTrackPlaybackParams(enableAudioTrackPlaybackParams)
            .setAudioProcessors(arrayOf<AudioProcessor>(AudioFx.processor, Boost.processor))
            .build()
}

/** Cài đặt Tăng cường âm thanh, nhớ giữa các lần xem. */
@androidx.annotation.OptIn(UnstableApi::class)
object AudioFx {
    internal val processor = FxProcessor()

    var on by mutableStateOf(false)
        private set
    /** 0 = Tự nhiên, 1 = Giọng nói, 2 = Điện ảnh */
    var profile by mutableIntStateOf(0)
        private set
    var dialogue by mutableDoubleStateOf(0.0)
        private set
    var bass by mutableDoubleStateOf(0.0)
        private set
    var width by mutableDoubleStateOf(0.0)
        private set

    private fun sp(ctx: Context) = ctx.getSharedPreferences("audio", Context.MODE_PRIVATE)

    fun load(ctx: Context) {
        val p = sp(ctx)
        on = p.getBoolean("fxOn", false)
        profile = p.getInt("fxProfile", 0)
        dialogue = p.getFloat("fxDialogue", 0f).toDouble()
        bass = p.getFloat("fxBass", 0f).toDouble()
        width = p.getFloat("fxWidth", 0f).toDouble()
        push()
    }

    fun change(ctx: Context, on: Boolean = this.on, profile: Int = this.profile, dialogue: Double = this.dialogue, bass: Double = this.bass, width: Double = this.width) {
        this.on = on; this.profile = profile; this.dialogue = dialogue; this.bass = bass; this.width = width
        sp(ctx).edit().putBoolean("fxOn", on).putInt("fxProfile", profile).putFloat("fxDialogue", dialogue.toFloat())
            .putFloat("fxBass", bass.toFloat()).putFloat("fxWidth", width.toFloat()).apply()
        push()
    }

    private fun push() {
        val tune = FxTune(bassDb = bass, dlgDb = dialogue, widthAdd = width).clamped()
        processor.setParams(FxParams(on, dialogue = true, ambient = true, spatial = true, profile = profile, level = 1, extreme = false, tune = tune))
    }
}
