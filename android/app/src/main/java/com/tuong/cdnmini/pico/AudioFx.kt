package com.tuong.cdnmini.pico

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioDeviceCallback
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import org.json.JSONObject
import androidx.compose.runtime.getValue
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

/** RenderersFactory chỉ thay AudioSink để gắn [FxProcessor]; phần còn lại giữ mặc định. */
@UnstableApi
class FxRenderersFactory(ctx: Context) : DefaultRenderersFactory(ctx) {
    init {
        Boost.load(ctx)
    }

    override fun buildAudioSink(
        context: Context,
        enableFloatOutput: Boolean,
        enableAudioTrackPlaybackParams: Boolean
    ): AudioSink =
        DefaultAudioSink.Builder(context)
            .setEnableFloatOutput(enableFloatOutput)
            .setEnableAudioTrackPlaybackParams(enableAudioTrackPlaybackParams)
            .setAudioProcessors(arrayOf<AudioProcessor>(AudioFx.processor, PicoOpt.processor, Boost.processor))
            .build()
}

/**
 * Điều phối Audio Enhancement: cấu hình đã lưu + trạng thái tai nghe + bypass A/B -> tham số DSP.
 * DSP chỉ chạy khi:  người dùng bật  &&  đang dùng tai nghe  &&  không bấm "so sánh bản gốc".
 */
@OptIn(UnstableApi::class)
object AudioFx {
    internal val processor = FxProcessor()

    /** Đang có tai nghe (có dây / Bluetooth) là đầu ra âm thanh. */
    var headphones by mutableStateOf(false)
        private set

    /** So sánh A/B: true = nghe bản gốc. Chỉ trong phiên, không lưu. */
    var bypass by mutableStateOf(false)
        private set

    /** Tăng mỗi khi có lần kết nối tai nghe thật sự (đã lọc trùng) để hiện popup. */
    var connectEvent by mutableIntStateOf(0)
        private set

    private var store: Store? = null

    var master by mutableStateOf(false)
        private set
    var dialogue by mutableStateOf(true)
        private set
    var ambient by mutableStateOf(true)
        private set
    var spatial by mutableStateOf(true)
        private set
    var extreme by mutableStateOf(false)
        private set

    /** 0 = Natural, 1 = Voice, 2 = Cinema */
    var profile by mutableIntStateOf(0)
        private set

    /** 1 = Bình thường, 2 = Cao */
    var level by mutableIntStateOf(1)
        private set

    /** Sát tai: độ nổi hơi thở và va chạm, 0..1. */
    var breath by mutableStateOf(0.7f)
        private set
    var impact by mutableStateOf(0.7f)
        private set

    fun changeBreath(v: Float) { breath = v.coerceIn(0f, 1f); store?.fxBreath = breath; push() }
    fun changeImpact(v: Float) { impact = v.coerceIn(0f, 1f); store?.fxImpact = impact; push() }

    /** Sát tai: các nút chỉnh sâu. */
    var close by mutableStateOf(CloseTune())
        private set

    fun changeClose(t: CloseTune) {
        close = t.clamped()
        store?.fxClose = close
        push()
    }

    /** Đưa riêng phần Sát tai về mặc định. */
    fun resetClose() {
        changeBreath(0.7f); changeImpact(0.7f); changeClose(CloseTune())
    }

    /** Mức chỉnh sâu của người dùng (xem [FxTune]). */
    var tune by mutableStateOf(FxTune())
        private set

    /** Nạp cấu hình đã lưu. Gọi một lần khi mở app. */
    fun init(s: Store) {
        store = s
        master = s.fxMaster
        dialogue = s.fxDialogue
        ambient = s.fxAmbient
        spatial = s.fxSpatial
        extreme = s.fxExtreme
        profile = s.fxProfile.coerceIn(0, 2)
        level = s.fxLevel.coerceIn(1, 2)
        breath = s.fxBreath
        impact = s.fxImpact
        close = s.fxClose.clamped()
        if (profile == 1) extreme = false
        if (extreme) profile = 0 // bản cũ có thể bật Extreme chồng lên Cinema
        tune = readTune(s.fxTune)
        push()
    }

    private fun readTune(raw: String): FxTune = try {
        if (raw.isBlank()) FxTune() else {
            val o = JSONObject(raw)
            FxTune(
                o.optDouble("bass", 0.0), o.optDouble("hz", 140.0), o.optBoolean("mud", true),
                o.optDouble("dlg", 0.0), o.optDouble("tre", 0.0), o.optDouble("wid", 0.0),
                o.optDouble("gain", 0.0),
            ).clamped()
        }
    } catch (_: Exception) {
        FxTune()
    }

    private fun tuneJson(t: FxTune): JSONObject = JSONObject()
        .put("bass", t.bassDb).put("hz", t.bassHz).put("mud", t.mudCut)
        .put("dlg", t.dlgDb).put("tre", t.trebleDb).put("wid", t.widthAdd).put("gain", t.gainDb)

    @JvmName("applyTune")
    fun setTune(t: FxTune) {
        tune = t.clamped()
        store?.fxTune = tuneJson(tune).toString()
        push()
    }

    /** Ảnh chụp toàn bộ cấu hình, dùng cho bản lưu và khôi phục. */
    private fun snapshot(): String = JSONObject()
        .put("master", master).put("dialogue", dialogue).put("ambient", ambient)
        .put("spatial", spatial).put("extreme", extreme).put("profile", profile)
        .put("level", level).put("tune", tuneJson(tune)).toString()

    fun saveBackup(key: String) { store?.setFxBackup(key, snapshot()) }
    fun hasBackup(key: String): Boolean = store?.fxBackup(key) != null
    fun backupTime(key: String): Long = store?.fxBackupTime(key) ?: 0L

    /** Trả về false nếu bản lưu không có hoặc hỏng; không đổi gì trong trường hợp đó. */
    fun restoreBackup(key: String): Boolean {
        val raw = store?.fxBackup(key) ?: return false
        return try {
            val o = JSONObject(raw)
            val t = readTune(o.getJSONObject("tune").toString())
            dialogue = o.getBoolean("dialogue"); store?.fxDialogue = dialogue
            ambient = o.getBoolean("ambient"); store?.fxAmbient = ambient
            spatial = o.getBoolean("spatial"); store?.fxSpatial = spatial
            extreme = o.getBoolean("extreme"); store?.fxExtreme = extreme
            profile = o.getInt("profile").coerceIn(0, 2); store?.fxProfile = profile
            level = o.getInt("level").coerceIn(1, 2); store?.fxLevel = level
            if (profile == 1) { extreme = false; store?.fxExtreme = false } // bản lưu cũ có thể bật cả hai
            if (extreme) { profile = 0; store?.fxProfile = 0 }
            setTune(t)
            true
        } catch (_: Exception) {
            false
        }
    }

    /** Về cấu hình gốc của Pico. Công tắc chính (bật/tắt) giữ nguyên. */
    fun resetDefaults() {
        dialogue = true; store?.fxDialogue = true
        ambient = true; store?.fxAmbient = true
        spatial = true; store?.fxSpatial = true
        extreme = false; store?.fxExtreme = false
        profile = 0; store?.fxProfile = 0
        level = 1; store?.fxLevel = 1
        resetClose()
        setTune(FxTune())
    }

    /** Người dùng đã bật và đang dùng tai nghe (kể cả khi đang tạm nghe bản gốc để so sánh). */
    val available: Boolean get() = master && headphones

    /** DSP thật sự đang chạy. */
    val active: Boolean get() = available && !bypass

    @JvmName("applyMaster")
    fun setMaster(v: Boolean) {
        master = v; store?.fxMaster = v; store?.fxAsked = true; bypass = false
        if (v && PicoOpt.master) PicoOpt.setMaster(false) // loại trừ lẫn nhau với Pico Options
        push()
    }

    /** Đã hỏi người dùng một lần chưa (hoặc họ đã tự bật trong Cài đặt). */
    val asked: Boolean get() = store?.fxAsked ?: true
    fun markAsked() { store?.fxAsked = true }
    @JvmName("applyDialogue")
    fun setDialogue(v: Boolean) { dialogue = v; store?.fxDialogue = v; push() }
    @JvmName("applyAmbient")
    fun setAmbient(v: Boolean) { ambient = v; store?.fxAmbient = v; push() }
    @JvmName("applySpatial")
    fun setSpatial(v: Boolean) { spatial = v; store?.fxSpatial = v; push() }
    @JvmName("applyExtreme")
    fun setExtreme(v: Boolean) {
        extreme = v; store?.fxExtreme = v
        if (v) { profile = 0; store?.fxProfile = 0 } // Extreme là một chế độ riêng, không chồng chế độ khác
        push()
    }
    @JvmName("applyProfile")
    fun setProfile(i: Int) {
        profile = i.coerceIn(0, 2); store?.fxProfile = profile
        extreme = false; store?.fxExtreme = false
        push()
    }
    /** Ô đang chọn trong hàng Natural / Extreme / Cinema; -1 khi đang ở Sát tai. */
    val modeSlot: Int get() = if (extreme) 1 else when (profile) { 0 -> 0; 2 -> 2; else -> -1 }
    fun chooseSlot(i: Int) = when (i) { 1 -> setExtreme(true); 2 -> setProfile(2); else -> setProfile(0) }

    @JvmName("applyLevel")
    fun setLevel(i: Int) { level = i.coerceIn(1, 2); store?.fxLevel = level; push() }

    private var am: AudioManager? = null
    private val main = Handler(Looper.getMainLooper())
    private var lastEvent = 0L
    private var foreground = false
    private var started = false
    private val check = Runnable { refresh(announce = true) }

    private val cb = object : AudioDeviceCallback() {
        override fun onAudioDevicesAdded(added: Array<out AudioDeviceInfo>) = schedule()
        override fun onAudioDevicesRemoved(removed: Array<out AudioDeviceInfo>) = schedule()
    }

    /** Gộp nhiều sự kiện liên tiếp của hệ thống (BT hay bắn 2-3 lần) thành một lần kiểm tra. */
    private fun schedule() {
        main.removeCallbacks(check)
        main.postDelayed(check, 350)
    }

    fun start(ctx: Context) {
        if (started) return
        started = true
        val m = ctx.applicationContext.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        am = m
        headphones = detect(m)
        m.registerAudioDeviceCallback(cb, main)
        push()
    }

    fun stop() {
        if (!started) return
        started = false
        main.removeCallbacks(check)
        try { am?.unregisterAudioDeviceCallback(cb) } catch (e: Exception) { }
        am = null
    }

    fun setForeground(on: Boolean) {
        foreground = on
        // Quay lại app: cập nhật trạng thái im lặng, không hiện popup cho sự kiện đã xảy ra lúc ở nền.
        if (on) am?.let { headphones = detect(it); push() }
    }

    private fun refresh(announce: Boolean) {
        val m = am ?: return
        val now = detect(m)
        val was = headphones
        headphones = now
        push()
        val t = android.os.SystemClock.elapsedRealtime()
        if (announce && foreground && now && !was && t - lastEvent > 1500) {
            lastEvent = t
            connectEvent++
        }
    }

    /** Gọi lại mỗi khi cấu hình hoặc trạng thái đổi. */
    fun push() {
        processor.setParams(
            FxParams(
                active, dialogue, ambient, spatial, profile, level, extreme, tune,
                breath.toDouble(), impact.toDouble(), close,
            )
        )
        // Sát tai tự lo âm lượng: tắt tầng Boost để không khuếch đại hai lần
        Boost.bypassed = active && profile == 1
        Boost.extra = active && extreme
        PicoOpt.push() // tai nghe cắm/rút cũng cập nhật Pico Options
    }

    fun changeBypass(b: Boolean) {
        bypass = b
        push()
    }

    /**
     * Đầu ra là tai nghe? Chỉ xét thiết bị PHÁT (sink), nên micro không bao giờ bị nhầm.
     * Android 13+: hỏi đúng tuyến đang dùng cho nội dung media (loa ngoài đang ép bật sẽ không tính).
     * Android cũ hơn: xét các thiết bị đầu ra đang cắm.
     */
    private fun detect(m: AudioManager): Boolean {
        val list: List<AudioDeviceInfo> = try {
            if (Build.VERSION.SDK_INT >= 33) {
                val a = AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_MOVIE)
                    .build()
                m.getAudioDevicesForAttributes(a)
            } else {
                m.getDevices(AudioManager.GET_DEVICES_OUTPUTS).toList()
            }
        } catch (e: Throwable) {
            emptyList()
        }
        return list.any { it.isSink && isHeadphone(it.type) }
    }

    private fun isHeadphone(t: Int): Boolean = when (t) {
        AudioDeviceInfo.TYPE_WIRED_HEADPHONES,
        AudioDeviceInfo.TYPE_WIRED_HEADSET,
        AudioDeviceInfo.TYPE_USB_HEADSET,
        AudioDeviceInfo.TYPE_BLUETOOTH_A2DP -> true
        else -> Build.VERSION.SDK_INT >= 31 && t == AudioDeviceInfo.TYPE_BLE_HEADSET
    }
}
