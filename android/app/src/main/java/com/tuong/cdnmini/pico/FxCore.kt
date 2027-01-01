package com.tuong.cdnmini.pico

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.math.tanh

/*
 * Lõi DSP của Audio Enhancement. Kotlin thuần (không phụ thuộc Android / Media3) để kiểm thử trên JVM.
 *
 * Chuỗi xử lý (stereo):  L,R -> Mid/Side -> EQ riêng cho Mid và Side -> xử lý không gian trên Side
 *                        -> L,R -> trim an toàn + limiter mềm -> trộn với tín hiệu gốc (bypass mượt).
 *
 * Lưu ý trung thực: đây là EQ + xử lý Mid/Side. Lời thoại phim thường nằm ở kênh giữa (Mid) nên nhấn
 * vùng 1-4 kHz của Mid và giảm vùng này ở Side giúp lời thoại "nổi" hơn. Đây KHÔNG phải tách giọng nói
 * khỏi nhạc nền (source separation); việc đó cần mô hình AI chuyên dụng.
 */

/** Cấu hình do người dùng chọn. Bất biến, đổi cấu hình = tạo đối tượng mới. */
class FxParams(
    val on: Boolean,
    val dialogue: Boolean,
    val ambient: Boolean,
    val spatial: Boolean,
    /** 0 = Natural, 1 = Voice, 2 = Cinema */
    val profile: Int,
    /** Mức tăng cường: 1 = NORMAL (mặc định), 2 = HIGH. OFF = [on] false. */
    val level: Int = 1,
    /** Extreme: tầng xử lý độc lập chồng lên mức/profile đang chọn. Một công tắc ON/OFF duy nhất. */
    val extreme: Boolean = false,
    /** Mức chỉnh sâu của người dùng, cộng thêm lên cấu hình của mức đang chọn. */
    val tune: FxTune = FxTune(),
    /** Chế độ Sát tai (profile 1): độ nổi hơi thở, va chạm (0..1) và các nút chỉnh sâu. */
    val breath: Double = 0.6,
    val impact: Double = 0.6,
    val close: CloseTune = CloseTune(),
)

/**
 * Mức chỉnh sâu (đều là độ lệch so với mặc định, đã bị chặn trong khoảng an toàn).
 * Giá trị mặc định = không đổi gì so với trước.
 */
class FxTune(
    val bassDb: Double = 0.0,
    val bassHz: Double = 140.0,
    val mudCut: Boolean = true,
    val dlgDb: Double = 0.0,
    val trebleDb: Double = 0.0,
    val widthAdd: Double = 0.0,
    val gainDb: Double = 0.0,
) {
    fun clamped() = FxTune(
        bassDb.coerceIn(-4.0, 4.0), bassHz.coerceIn(100.0, 200.0), mudCut,
        dlgDb.coerceIn(-3.0, 3.0), trebleDb.coerceIn(-3.0, 3.0),
        widthAdd.coerceIn(-0.3, 0.3), gainDb.coerceIn(-3.0, 2.0),
    )

    val isDefault: Boolean
        get() = bassDb == 0.0 && bassHz == 140.0 && mudCut && dlgDb == 0.0 &&
            trebleDb == 0.0 && widthAdd == 0.0 && gainDb == 0.0

    companion object {
        /** Ngưỡng "vùng an toàn": vượt thì dễ méo/vỡ tiếng (limiter vẫn chặn đỉnh). */
        const val SAFE_BASS = 2.5
        const val SAFE_DLG = 2.0
        const val SAFE_TREBLE = 2.0
        const val SAFE_WIDTH = 0.15
        const val SAFE_GAIN = 1.0
    }
}

internal enum class FType { Peak, LowShelf, HighShelf, HighPass, LowPass }

internal class FSpec(val type: FType, val f: Double, val q: Double, val gDb: Double)

/** Biquad RBJ, dạng Direct Form II transposed. Trạng thái giữ riêng cho từng kênh. */
internal class Biquad {
    private var b0 = 1.0
    private var b1 = 0.0
    private var b2 = 0.0
    private var a1 = 0.0
    private var a2 = 0.0
    private var z1 = 0.0
    private var z2 = 0.0

    fun design(s: FSpec, fs: Double) {
        val c = coeffs(s, fs)
        b0 = c[0]; b1 = c[1]; b2 = c[2]; a1 = c[3]; a2 = c[4]
    }

    fun reset() { z1 = 0.0; z2 = 0.0 }

    fun process(x: Double): Double {
        val y = b0 * x + z1
        z1 = b1 * x - a1 * y + z2
        z2 = b2 * x - a2 * y
        return y
    }

    companion object {
        /** Trả về [b0, b1, b2, a1, a2] đã chuẩn hóa theo a0. */
        fun coeffs(s: FSpec, fs: Double): DoubleArray {
            val f0 = min(s.f, fs * 0.45)
            val w0 = 2.0 * PI * f0 / fs
            val cw = cos(w0)
            val sw = sin(w0)
            val a = 10.0.pow(s.gDb / 40.0)
            val b0: Double; val b1: Double; val b2: Double
            val a0: Double; val a1: Double; val a2: Double
            when (s.type) {
                FType.Peak -> {
                    val al = sw / (2.0 * s.q)
                    b0 = 1 + al * a; b1 = -2 * cw; b2 = 1 - al * a
                    a0 = 1 + al / a; a1 = -2 * cw; a2 = 1 - al / a
                }
                FType.LowShelf -> {
                    val al = sw / 2.0 * sqrt(2.0)
                    val t = 2.0 * sqrt(a) * al
                    b0 = a * ((a + 1) - (a - 1) * cw + t)
                    b1 = 2 * a * ((a - 1) - (a + 1) * cw)
                    b2 = a * ((a + 1) - (a - 1) * cw - t)
                    a0 = (a + 1) + (a - 1) * cw + t
                    a1 = -2 * ((a - 1) + (a + 1) * cw)
                    a2 = (a + 1) + (a - 1) * cw - t
                }
                FType.HighShelf -> {
                    val al = sw / 2.0 * sqrt(2.0)
                    val t = 2.0 * sqrt(a) * al
                    b0 = a * ((a + 1) + (a - 1) * cw + t)
                    b1 = -2 * a * ((a - 1) + (a + 1) * cw)
                    b2 = a * ((a + 1) + (a - 1) * cw - t)
                    a0 = (a + 1) - (a - 1) * cw + t
                    a1 = 2 * ((a - 1) - (a + 1) * cw)
                    a2 = (a + 1) - (a - 1) * cw - t
                }
                FType.HighPass -> {
                    val al = sw / (2.0 * s.q)
                    b0 = (1 + cw) / 2; b1 = -(1 + cw); b2 = (1 + cw) / 2
                    a0 = 1 + al; a1 = -2 * cw; a2 = 1 - al
                }
                FType.LowPass -> {
                    val al = sw / (2.0 * s.q)
                    b0 = (1 - cw) / 2; b1 = 1 - cw; b2 = (1 - cw) / 2
                    a0 = 1 + al; a1 = -2 * cw; a2 = 1 - al
                }
            }
            return doubleArrayOf(b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)
        }

        /** Độ lớn đáp ứng tần số (dB) tại [freq]. Dùng để tính headroom. */
        fun magDb(c: DoubleArray, freq: Double, fs: Double): Double {
            val w = 2.0 * PI * freq / fs
            val c1 = cos(w); val s1 = sin(w)
            val c2 = cos(2 * w); val s2 = sin(2 * w)
            val nr = c[0] + c[1] * c1 + c[2] * c2
            val ni = -(c[1] * s1 + c[2] * s2)
            val dr = 1.0 + c[3] * c1 + c[4] * c2
            val di = -(c[3] * s1 + c[4] * s2)
            val n2 = nr * nr + ni * ni
            val d2 = dr * dr + di * di
            return 10.0 * log10(max(n2 / d2, 1e-20))
        }
    }
}

/**
 * Bộ thông số RIÊNG cho từng mức. Muốn chỉnh độ mạnh chỉ cần sửa số ở đây.
 *
 * Nền cân bằng (luôn có khi Master bật): low shelf [bassHz] (bass đầy, Side tăng ít hơn Mid để bass
 * không loãng) + giảm vùng ù 300 Hz ([mudDb], bass không lấn giọng).
 * Dialogue: 1.6 kHz và 3.2 kHz ở Mid (độ rõ, phụ âm), giảm Side 2.5 kHz.
 * Ambient: high shelf 8 kHz ở Mid và 5 kHz ở Side (chi tiết, không khí) - dừng ở 8 kHz để không chói.
 * Spatial: Side rộng thêm [widthAdd] (Mid giữ nguyên nên tổng mono không đổi).
 * Trim: trừ [trimFrac] x mức tăng trung bình (tối đa [trimMaxDb]) để độ to không tăng giả tạo.
 * Limiter: trần [limCeilDb] dBFS, attack tức thời, release [limRelMs] ms.
 */
internal class FxLevelCfg(
    val bassHz: Double, val bassMidDb: Double, val bassSideDb: Double,
    val mudDb: Double,
    val dlgMid1Db: Double, val dlgMid2Db: Double, val dlgSideDb: Double,
    val airMidDb: Double, val ambSideDb: Double,
    val widthAdd: Double,
    val trimFrac: Double, val trimMaxDb: Double,
    val limCeilDb: Double, val limRelMs: Double,
    /** Tăng âm lượng tổng (dB), cộng sau trim. +1 dB ≈ +12% biên độ. Limiter vẫn chặn đỉnh ở [limCeilDb]. */
    val gainDb: Double
)

internal object FxLevels {
    /** NORMAL: mạnh nhưng cân bằng, nghe lâu không mệt. */
    val NORMAL = FxLevelCfg(
        bassHz = 140.0, bassMidDb = 4.5, bassSideDb = 3.0,
        mudDb = -1.5,
        dlgMid1Db = 2.5, dlgMid2Db = 4.0, dlgSideDb = -2.0,
        airMidDb = 3.0, ambSideDb = 4.0,
        widthAdd = 0.30,
        trimFrac = 0.9, trimMaxDb = 3.0,
        limCeilDb = -1.0, limRelMs = 120.0,
        gainDb = 3.0
    )

    /** HIGH: bass sâu hơn, lời thoại nổi hơn, treble chi tiết hơn, không gian rộng hơn. */
    val HIGH = FxLevelCfg(
        bassHz = 140.0, bassMidDb = 7.0, bassSideDb = 4.5,
        mudDb = -2.5,
        dlgMid1Db = 3.5, dlgMid2Db = 5.5, dlgSideDb = -3.0,
        airMidDb = 4.5, ambSideDb = 5.5,
        widthAdd = 0.45,
        trimFrac = 1.0, trimMaxDb = 3.5,
        limCeilDb = -1.0, limRelMs = 120.0,
        gainDb = 4.0
    )

    fun of(level: Int) = if (level >= 2) HIGH else NORMAL
}

/** Bảng cấu hình EQ suy ra từ [FxParams]. Tách riêng để test được. */
internal object FxPlan {
    class Plan(
        val mid: List<FSpec>, val side: List<FSpec>, val width: Double, val cfg: FxLevelCfg,
        /** Tăng âm lượng thêm theo profile (dB), cộng vào [FxLevelCfg.gainDb]. */
        val extraGainDb: Double = 0.0,
        /** Tăng tối đa (dB) cho phần "đập" đầu của tiếng va chạm; 0 = tắt transient shaper + de-esser. */
        val transientDb: Double = 0.0
    )

    fun build(p: FxParams): Plan {
        val base = FxLevels.of(p.level)
        val t = p.tune.clamped()
        val cfg = FxLevelCfg(
            bassHz = t.bassHz, bassMidDb = base.bassMidDb + t.bassDb, bassSideDb = base.bassSideDb + t.bassDb * 0.66,
            mudDb = if (t.mudCut) base.mudDb else 0.0,
            dlgMid1Db = base.dlgMid1Db + t.dlgDb, dlgMid2Db = base.dlgMid2Db + t.dlgDb, dlgSideDb = base.dlgSideDb,
            airMidDb = base.airMidDb + t.trebleDb, ambSideDb = base.ambSideDb + t.trebleDb,
            widthAdd = max(0.0, base.widthAdd + t.widthAdd),
            trimFrac = base.trimFrac, trimMaxDb = base.trimMaxDb,
            limCeilDb = base.limCeilDb, limRelMs = base.limRelMs,
            gainDb = base.gainDb + t.gainDb,
        )
        val mid = ArrayList<FSpec>()
        val side = ArrayList<FSpec>()
        var dlg = 1.0
        var wide = 1.0
        var extraGain = 0.0
        var transient = 0.0
        // Nền cân bằng theo mức
        mid += FSpec(FType.LowShelf, cfg.bassHz, 0.7, cfg.bassMidDb)
        side += FSpec(FType.LowShelf, cfg.bassHz, 0.7, cfg.bassSideDb)
        mid += FSpec(FType.Peak, 300.0, 1.0, cfg.mudDb)
        side += FSpec(FType.Peak, 300.0, 1.0, cfg.mudDb)
        // Chế độ Extreme chạy trên nền Voice (chép từ Pico); Sát tai (profile 1) dùng CloseEar, không qua đây.
        when (if (p.extreme) 1 else p.profile) {
            1 -> { // Voice + ASMR: lời thoại rõ, giọng gần tai, tiếng va chạm / hơi thở / môi trường nổi chi tiết
                mid += FSpec(FType.LowShelf, 150.0, 0.7, -1.0)   // bớt bass lấn giọng, nhưng vẫn ấm
                side += FSpec(FType.LowShelf, 150.0, 0.7, -1.0)
                mid += FSpec(FType.Peak, 4500.0, 1.0, 2.5)       // hiện diện: dao thớt, muỗng chạm chén
                side += FSpec(FType.Peak, 4500.0, 1.0, 1.5)
                mid += FSpec(FType.HighShelf, 10500.0, 0.7, 3.0) // không khí: hơi thở, tiếng xì, sột soạt
                side += FSpec(FType.HighShelf, 10500.0, 0.7, 3.0)
                dlg = 1.0
                wide = 0.8
                extraGain = 1.5                                   // to hơn để nhập tâm; limiter vẫn chặn đỉnh
                transient = if (p.level >= 2) 5.0 else 4.0       // tiếng va chạm sắc hơn + de-esser chống chói chữ s
            }
            2 -> { // Cinema: thêm bass và không khí, rộng hơn (cộng lên trên nền của mức)
                mid += FSpec(FType.LowShelf, 100.0, 0.7, 1.5)
                side += FSpec(FType.LowShelf, 100.0, 0.7, 1.0)
                mid += FSpec(FType.HighShelf, 8000.0, 0.7, 1.5)
                side += FSpec(FType.HighShelf, 8000.0, 0.7, 1.5)
                dlg = 0.8
                wide = 1.25
            }
        }
        // Extreme dùng lại transient shaper + de-esser sẵn có (không thêm bộ thứ hai). Lấy max với mức của Voice, không cộng dồn.
        if (p.extreme) transient = max(transient, 12.0)
        if (p.dialogue) {
            mid += FSpec(FType.Peak, 1600.0, 1.0, cfg.dlgMid1Db * dlg)
            mid += FSpec(FType.Peak, 3200.0, 1.2, cfg.dlgMid2Db * dlg)
            side += FSpec(FType.Peak, 2500.0, 0.9, cfg.dlgSideDb * dlg) // bớt vang/ambience che lời thoại
        }
        if (p.ambient) {
            side += FSpec(FType.HighShelf, 5000.0, 0.7, cfg.ambSideDb)
            mid += FSpec(FType.HighShelf, 8000.0, 0.7, cfg.airMidDb)
        }
        val width = if (p.spatial) 1.0 + cfg.widthAdd * wide else 1.0
        return Plan(mid, side, width, cfg, extraGain, transient)
    }

    /**
     * Mức tăng trung bình (dB) ở dải 60 Hz - 8 kHz (phân bố đều theo log-tần số, như năng lượng
     * nhạc/phim; Mid chiếm 70%, Side 30%). Dùng để trừ bớt (xem [trimDb]) nên bản xử lý không "to hơn"
     * chỉ vì EQ cộng dB (so sánh A/B công bằng). Đỉnh nhọn còn lại do limiter lo.
     */
    fun levelBoostDb(plan: Plan, fs: Double): Double {
        var sum = 0.0
        var n = 0
        val widthDb = 20.0 * log10(plan.width)
        var f = 60.0
        while (f <= 8000.0) {
            var m = 0.0
            for (s in plan.mid) m += Biquad.magDb(Biquad.coeffs(s, fs), f, fs)
            var sd = widthDb
            for (s in plan.side) sd += Biquad.magDb(Biquad.coeffs(s, fs), f, fs)
            sum += 0.7 * m + 0.3 * sd
            n++
            f *= 1.12
        }
        return if (n == 0) 0.0 else sum / n
    }

    /** Hệ số trim (dB, <= 0) cho một kế hoạch. */
    fun trimDb(plan: Plan, fs: Double): Double {
        val boost = levelBoostDb(plan, fs)
        return -max(0.0, min(boost * plan.cfg.trimFrac, plan.cfg.trimMaxDb)) + plan.cfg.gainDb + plan.extraGainDb
    }
}

/**
 * Bộ xử lý từng frame. Không cấp phát bộ nhớ trong [frame]. Chỉ gọi từ một luồng âm thanh;
 * [set] có thể gọi từ luồng khác (đọc ở lần xử lý kế tiếp).
 */
class FxCore(private val fs: Double, private val channels: Int) {
    @Volatile private var pending = FxParams(false, false, false, false, 0)
    private var applied: FxParams? = null

    private var midF = emptyArray<Biquad>()
    private var sideF = emptyArray<Biquad>()
    private val sideHp = Biquad()
    private val xs = FxExtreme(fs)
    private val close = CloseEar(fs, channels)
    private var closeOn = false
    private var width = 1.0
    private var widthCur = 1.0
    private var trim = 1.0
    private var trimCur = 1.0
    private val smooth = 1.0 - exp(-1.0 / max(1.0, 0.02 * fs)) // làm mượt trim/width ~20 ms

    // Limiter: attack tức thời, release mượt. Chạy trước bộ chặn mềm cuối cùng.
    private var limCeil = 0.891
    private var limRel = 0.0
    private var limG = 1.0
    private var primed = false

    // Transient shaper + de-esser (chỉ bật ở profile Voice). Chạy trên Mid, sau EQ.
    private var tsOn = false
    private var tsMax = 1.0
    private var tsFast = 0.0
    private var tsSlow = 0.0
    private var tsG = 1.0
    private var deEnv = 0.0
    private val deHp = Biquad()
    private fun coef(ms: Double) = 1.0 - exp(-1.0 / max(1.0, ms * 0.001 * fs))
    private val tsAtkF = coef(1.0)
    private val tsRelF = coef(20.0)
    private val tsAtkS = coef(25.0)
    private val tsRelS = coef(80.0)
    private val tsGUp = coef(1.0)
    private val tsGDown = coef(40.0)
    private val deAtk = coef(0.5)
    private val deRel = coef(30.0)

    // Hai tap trễ trên kênh Side (13 ms, 23 ms) tạo cảm giác chiều sâu. Không trễ thêm cho Mid,
    // nên không lệch tiếng - hình.
    private val dlLen = ceil(0.030 * fs).toInt() + 2
    private val dl = FloatArray(dlLen)
    private var dlPos = 0
    private val tap1 = (0.013 * fs).toInt()
    private val tap2 = (0.023 * fs).toInt()
    private var spatialOn = false

    private var mix = 0.0
    private val mixStep = 1.0 / max(1.0, 0.03 * fs) // chuyển bypass <-> xử lý trong ~30 ms
    private var target = 0.0

    var outL = 0f
        private set
    var outR = 0f
        private set

    /** true khi đang ở trạng thái bypass hoàn toàn: có thể sao chép thẳng tín hiệu gốc. */
    val bypassed: Boolean get() = target == 0.0 && mix == 0.0 && pending.on.not()

    fun set(p: FxParams) { pending = p }

    fun reset() {
        for (b in midF) b.reset()
        for (b in sideF) b.reset()
        sideHp.reset()
        deHp.reset()
        xs.reset()
        close.reset()
        tsFast = 0.0; tsSlow = 0.0; tsG = 1.0; deEnv = 0.0
        dl.fill(0f)
        dlPos = 0
        limG = 1.0
        trimCur = trim
        widthCur = width
        mix = if (pending.on) 1.0 else 0.0
        target = mix
    }

    private fun sync() {
        val p = pending
        if (p === applied) return
        applied = p
        target = if (p.on) 1.0 else 0.0
        if (!p.on) return
        if ((p.profile == 1) != closeOn) { closeOn = p.profile == 1; close.reset() }
        if (closeOn) {
            close.set(p.breath, p.impact, p.close)
            return
        }
        val plan = FxPlan.build(p)
        // Cùng cấu trúc (vd NORMAL <-> HIGH): chỉ đổi hệ số, giữ trạng thái bộ lọc -> chuyển mức không bị click.
        midF = rebuild(midF, plan.mid)
        sideF = rebuild(sideF, plan.side)
        sideHp.design(FSpec(FType.HighPass, 150.0, 0.7, 0.0), fs)
        width = plan.width
        spatialOn = p.spatial
        tsOn = plan.transientDb > 0.0
        tsMax = 10.0.pow(plan.transientDb / 20.0)
        deHp.design(FSpec(FType.HighPass, 6000.0, 0.7, 0.0), fs)
        if (!tsOn) { tsG = 1.0; tsFast = 0.0; tsSlow = 0.0; deEnv = 0.0 }
        trim = 10.0.pow(FxPlan.trimDb(plan, fs) / 20.0)
        xs.setOn(p.extreme)
        limCeil = 10.0.pow(plan.cfg.limCeilDb / 20.0)
        limRel = 1.0 - exp(-1.0 / max(1.0, plan.cfg.limRelMs * 0.001 * fs))
        if (!primed) { trimCur = trim; widthCur = width; primed = true }
        if (!spatialOn) { dl.fill(0f) }
    }

    private fun rebuild(old: Array<Biquad>, specs: List<FSpec>): Array<Biquad> {
        if (old.size == specs.size) {
            for (i in old.indices) old[i].design(specs[i], fs)
            return old
        }
        return Array(specs.size) { Biquad().also { b -> b.design(specs[it], fs) } }
    }

    /** Gọi một lần ở đầu mỗi buffer để áp cấu hình mới. */
    fun beginBlock() = sync()

    /** Xử lý một frame, kết quả ở [outL], [outR]. Mẫu vào/ra trong khoảng [-1, 1]. */
    fun frame(l: Float, r: Float) {
        if (target == 0.0 && mix == 0.0) { outL = l; outR = r; return }
        if (mix < target) mix = min(target, mix + mixStep)
        else if (mix > target) mix = max(target, mix - mixStep)

        if (closeOn) {
            close.frame(l, r)
            outL = (l + (close.outL - l) * mix).toFloat()
            outR = (r + (close.outR - r) * mix).toFloat()
            return
        }

        var m: Double
        var s: Double
        if (channels >= 2) {
            m = (l + r) * 0.5
            s = (l - r) * 0.5
        } else {
            m = l.toDouble(); s = 0.0
        }
        trimCur += (trim - trimCur) * smooth
        widthCur += (width - widthCur) * smooth
        for (f in midF) m = f.process(m)
        if (channels >= 2) {
            for (f in sideF) s = f.process(s)
        }
        if (tsOn) {
            // De-esser: giảm tối đa ~4 dB phần trên 6 kHz khi quá lớn (chữ s, x) để treble tăng không bị chói.
            val hf = deHp.process(m)
            val ha = abs(hf)
            deEnv += (ha - deEnv) * (if (ha > deEnv) deAtk else deRel)
            if (deEnv > 0.06) {
                val dg = max(0.63, sqrt(0.06 / deEnv))
                m -= hf * (1.0 - dg)
            }
            // Transient shaper: so envelope nhanh với chậm (bỏ phần > 6 kHz để chữ s không bị coi là tiếng gõ).
            val a = abs(m - hf)
            tsFast += (a - tsFast) * (if (a > tsFast) tsAtkF else tsRelF)
            tsSlow += (a - tsSlow) * (if (a > tsSlow) tsAtkS else tsRelS)
            val ratio = (tsFast + 0.002) / (tsSlow + 0.002)
            var t = min(1.0, max(0.0, (ratio - 1.6) / 1.4))
            t = t * t * (3.0 - 2.0 * t)
            val tg = 1.0 + (tsMax - 1.0) * t
            tsG += (tg - tsG) * (if (tg > tsG) tsGUp else tsGDown)
            m *= tsG
            s *= tsG
        }
        if (channels >= 2) {
            if (spatialOn) {
                val hp = sideHp.process(s)
                dl[dlPos] = hp.toFloat()
                val d1 = dl[(dlPos - tap1 + dlLen) % dlLen]
                val d2 = dl[(dlPos - tap2 + dlLen) % dlLen]
                dlPos = (dlPos + 1) % dlLen
                s += (widthCur - 1.0) * hp + 0.12 * d1 + 0.08 * d2
            }
        }
        var wl: Double
        var wr: Double
        if (channels >= 2) { wl = (m + s) * trimCur; wr = (m - s) * trimCur } else { wl = m * trimCur; wr = wl }
        if (xs.active) { // tầng Extreme; tắt thì bỏ qua hoàn toàn
            xs.process(wl, wr, l.toDouble(), r.toDouble(), limG)
            wl = xs.outL
            wr = if (channels >= 2) xs.outR else wl
        }
        val pk = max(abs(wl), abs(wr))
        val tg = if (pk > limCeil) limCeil / pk else 1.0
        limG = if (tg < limG) tg else limG + (1.0 - limG) * limRel
        val ml = soft(wl * limG); val mr = soft(wr * limG)
        outL = (l + (ml - l) * mix).toFloat()
        outR = (r + (mr - r) * mix).toFloat()
    }

    private fun soft(x: Double): Double {
        val a = abs(x)
        if (a <= 0.8) return x
        val y = 0.8 + 0.2 * tanh((a - 0.8) / 0.2)
        return if (x < 0) -y else y
    }
}
