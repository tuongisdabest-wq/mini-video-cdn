package com.tuong.cdnmini.pico

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.media3.common.util.UnstableApi

/**
 * Điều phối Pico Options. Độc lập với [AudioFx] nhưng LOẠI TRỪ lẫn nhau: bật bên này thì bên kia tự tắt
 * (xem [setMaster] và AudioFx.setMaster). Tái dùng [AudioFx.headphones] để biết có tai nghe.
 * DSP chỉ chạy khi: master bật && đang dùng tai nghe && không giữ nút "nghe bản gốc".
 *
 * Các hàm setXxx có @JvmName vì property cùng tên có setter private sinh trùng chữ ký JVM (giống AudioFx).
 */
@OptIn(UnstableApi::class)
object PicoOpt {
    internal val processor = PicoProcessor()
    private var store: Store? = null

    var master by mutableStateOf(false)
        private set

    /** 0 = Thoại rõ, 1 = ASMR gần. */
    var mix by mutableStateOf(0.5)
        private set
    var voice by mutableStateOf(0.5)
        private set
    var whisper by mutableStateOf(0.5)
        private set
    var impact by mutableStateOf(0.5)
        private set
    var near by mutableStateOf(0.5)
        private set

    /** 0 = Mềm, 1 = Cân bằng, 2 = Chặt. */
    var safety by mutableIntStateOf(1)
        private set

    /** Đang giữ nút so sánh bản gốc (chỉ trong phiên). */
    var bypass by mutableStateOf(false)
        private set

    val available: Boolean get() = master && AudioFx.headphones
    val active: Boolean get() = available && !bypass

    fun init(s: Store) {
        store = s
        master = s.poMaster
        mix = s.poMix.toDouble().coerceIn(0.0, 1.0)
        voice = s.poVoice.toDouble().coerceIn(0.0, 1.0)
        whisper = s.poWhisper.toDouble().coerceIn(0.0, 1.0)
        impact = s.poImpact.toDouble().coerceIn(0.0, 1.0)
        near = s.poNear.toDouble().coerceIn(0.0, 1.0)
        safety = s.poSafety.coerceIn(0, 2)
        if (master && AudioFx.master) AudioFx.setMaster(false) // hai bên cùng bật (không xảy ra qua UI): Pico thắng
        push()
    }

    @JvmName("applyMaster")
    fun setMaster(v: Boolean) {
        master = v; store?.poMaster = v; bypass = false
        if (v && AudioFx.master) AudioFx.setMaster(false)
        push()
    }

    @JvmName("applyMix")
    fun setMix(v: Double) { mix = v.coerceIn(0.0, 1.0); store?.poMix = mix.toFloat(); push() }

    @JvmName("applyVoice")
    fun setVoice(v: Double) { voice = v.coerceIn(0.0, 1.0); store?.poVoice = voice.toFloat(); push() }

    @JvmName("applyWhisper")
    fun setWhisper(v: Double) { whisper = v.coerceIn(0.0, 1.0); store?.poWhisper = whisper.toFloat(); push() }

    @JvmName("applyImpact")
    fun setImpact(v: Double) { impact = v.coerceIn(0.0, 1.0); store?.poImpact = impact.toFloat(); push() }

    @JvmName("applyNear")
    fun setNear(v: Double) { near = v.coerceIn(0.0, 1.0); store?.poNear = near.toFloat(); push() }

    @JvmName("applySafety")
    fun setSafety(i: Int) { safety = i.coerceIn(0, 2); store?.poSafety = safety; push() }

    /** Giữ để nghe bản gốc, thả ra là về lại Pico Options. */
    fun hold(b: Boolean) { bypass = b; push() }

    /** Về cấu hình gốc. Công tắc chính giữ nguyên. */
    fun resetDefaults() {
        setMix(0.5); setVoice(0.5); setWhisper(0.5); setImpact(0.5); setNear(0.5); setSafety(1)
    }

    /** Gọi lại mỗi khi cấu hình hoặc trạng thái đổi (kể cả khi tai nghe cắm/rút: gọi từ AudioFx.push). */
    fun push() {
        processor.setParams(PicoParams(active, mix, voice, whisper, impact, near, safety))
    }
}
