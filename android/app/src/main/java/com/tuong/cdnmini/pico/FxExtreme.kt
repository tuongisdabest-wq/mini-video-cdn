package com.tuong.cdnmini.pico

import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.tanh

/*
 * EXTREME: tầng xử lý độc lập, chạy SAU Normal/High + profile + trim và TRƯỚC limiter của FxCore.
 * Chỉ chạy khi công tắc Extreme bật; tắt thì FxCore bỏ qua hoàn toàn (Normal/High giữ nguyên từng bit).
 * Kotlin thuần, không cấp phát trong [process], kiểm thử được trên JVM cùng FxCore.
 *
 * Chuỗi:
 *  1. Presence giọng (2-4.5 kHz, trên kênh giữa): lượng thêm phụ thuộc "độ giống giọng" (năng lượng dồn ở
 *     dải trung), giảm khi có sibilance (chống chói) và khi giọng đã to. Cộng đều L/R nên stereo không đổi.
 *  2. Bass hài (psychoacoustic): bass < 200 Hz -> soft saturation -> giữ hài bậc cao 150-500 Hz, cộng mono.
 *     Cảm giác lực/sâu tăng mà không tốn headroom, và loa nhỏ cũng "nghe" ra bass.
 *  3. Nén 3 băng (<180 Hz, 180-3.5k, >3.5k) detector liên kết L/R (giữ ảnh stereo), ratio thấp,
 *     attack chậm vừa (giữ attack tiếng va chạm), có soft-knee và bù gain nhỏ -> mật độ năng lượng cao hơn
 *     mà crest factor vẫn đủ.
 *  4. Nâng âm nhỏ (hơi thở, sột soạt, chi tiết): tối đa +5 dB ở băng giữa/cao, mờ dần khi xuống gần nền
 *     nhiễu (không nâng hiss), và tự tắt khi có transient hoặc tổng mức đã lớn (không chồng nhiều lớp).
 *  5. Tự bù độ to: so RMS sau xử lý với RMS bản gốc, cộng gain chậm để Extreme luôn to hơn bản gốc
 *     TARGET_DB (tối đa CAP_DB); tự nhả khi limiter đang đè quá mạnh (chống méo / pumping).
 *  6. Soft clip đỉnh kick ở băng bass trước limiter: đỉnh gọn hơn, RMS cao hơn mà không vượt trần.
 *
 * Transient shaping không nằm ở đây: dùng lại bộ shaper + de-esser sẵn có của FxCore (FxPlan nâng
 * transientDb khi Extreme bật) để không xử lý trùng.
 *
 * Trung thực: "độ giống giọng" ở đây là heuristic theo phân bố năng lượng, không phải nhận dạng giọng nói.
 */
internal class FxExtreme(private val fs: Double) {

    // ---- Bộ số chỉnh (sửa tại đây) -------------------------------------------------------------
    private companion object {
        const val PRES_K = 1.2           // độ mạnh presence tối đa (~ +6.8 dB ở đỉnh dải 2-4.5k)
        const val HARM_K = 2.4           // lượng bass hài cộng thêm
        const val HARM_DRIVE = 8.0       // độ bão hòa của bass hài
        const val TARGET_DB = 7.5        // Extreme muốn to hơn bản gốc bao nhiêu dB RMS
        const val CAP_DB = 10.0          // giới hạn gain bù tối đa
        const val LIM_FREE_DB = 4.0      // limiter đè trung bình quá mức này thì bắt đầu rút gain bù
        const val LIM_K = 1.5            // rút bao nhiêu dB cho mỗi dB limiter đè quá mức
        const val KICK_CLIP = 0.4        // ngưỡng soft clip của băng bass
        const val HARM_ASYM = 0.15       // lệch nhẹ để có cả hài bậc chẵn
        const val SPLIT_LO = 180.0
        const val SPLIT_HI = 3500.0
        const val DET_STEP = 8           // cập nhật gain mục tiêu mỗi 8 mẫu (tiết kiệm CPU)
    }

    private class Band(
        val thrDb: Double, val ratio: Double, val atkMs: Double, val relMs: Double,
        val liftDb: Double, val floorDb: Double, val makeupDb: Double
    )

    // thr: mức envelope (dBFS) bắt đầu nén. makeup: nâng cả phần dưới thr (tăng mật độ). lift: nâng thêm âm nhỏ. floor: dưới mức này không nâng (nền nhiễu).
    private val bands = arrayOf(
        Band(thrDb = -12.0, ratio = 2.5, atkMs = 12.0, relMs = 140.0, liftDb = 0.0, floorDb = -60.0, makeupDb = 3.0), // bass
        Band(thrDb = -16.0, ratio = 4.0, atkMs = 6.0, relMs = 100.0, liftDb = 4.5, floorDb = -58.0, makeupDb = 3.0),  // giọng, thân
        Band(thrDb = -22.0, ratio = 3.5, atkMs = 2.0, relMs = 80.0, liftDb = 5.0, floorDb = -54.0, makeupDb = 2.0)    // chi tiết, hơi thở
    )

    private fun coef(ms: Double) = 1.0 - exp(-1.0 / max(1.0, ms * 0.001 * fs))
    private fun ss(a: Double, b: Double, x: Double): Double {
        val t = min(1.0, max(0.0, (x - a) / (b - a)))
        return t * t * (3.0 - 2.0 * t)
    }

    // Tách băng bù trừ: low = x - HP(x) nên tổng ba băng đúng bằng tín hiệu vào khi gain = 1.
    private val lHp1 = Biquad(); private val lHp2 = Biquad()
    private val rHp1 = Biquad(); private val rHp2 = Biquad()
    // Presence (2-4.5 kHz = HP2k - HP4.5k) và bass hài, chạy trên Mid.
    private val pHp1 = Biquad(); private val pHp2 = Biquad()
    private val bHp = Biquad(); private val hHp = Biquad(); private val hHp2 = Biquad()

    init {
        val q = 0.7071
        lHp1.design(FSpec(FType.HighPass, SPLIT_LO, q, 0.0), fs); rHp1.design(FSpec(FType.HighPass, SPLIT_LO, q, 0.0), fs)
        lHp2.design(FSpec(FType.HighPass, SPLIT_HI, q, 0.0), fs); rHp2.design(FSpec(FType.HighPass, SPLIT_HI, q, 0.0), fs)
        pHp1.design(FSpec(FType.HighPass, 2000.0, q, 0.0), fs); pHp2.design(FSpec(FType.HighPass, 4500.0, q, 0.0), fs)
        bHp.design(FSpec(FType.HighPass, 200.0, q, 0.0), fs)
        hHp.design(FSpec(FType.HighPass, 150.0, q, 0.0), fs); hHp2.design(FSpec(FType.HighPass, 500.0, q, 0.0), fs)
    }

    private val env = DoubleArray(3)
    private val gain = DoubleArray(3) { 1.0 }
    private val tgt = DoubleArray(3) { 1.0 }
    private val envAtk = coef(2.0)
    private val envRel = coef(60.0)
    private val gAtk = DoubleArray(3) { coef(bands[it].atkMs) }
    private val gRel = DoubleArray(3) { coef(bands[it].relMs) }

    // Detector transient (toàn dải): nhanh/chậm, giữ ~100 ms.
    private var tFast = 0.0
    private var tSlow = 0.0
    private var tAct = 0.0
    private val tAtkF = coef(1.0); private val tRelF = coef(20.0)
    private val tAtkS = coef(25.0); private val tRelS = coef(80.0)
    private val tDecay = exp(-1.0 / max(1.0, 0.1 * fs))

    private var liftScale = 1.0
    private var presT = 0.0
    private var pres = 0.0
    private val presC = coef(30.0)
    private var share = 0.0
    private val shareC = coef(120.0)
    private var cnt = 0

    // Tự bù độ to
    private var refPow = 0.0
    private var outPow = 0.0
    private val powC = coef(400.0)
    private var compTgt = 1.0
    private var compG = 1.0
    private val compAtk = coef(60.0)
    private val compRel = coef(500.0)
    private var limAvg = 1.0
    private val limAtk = coef(20.0)
    private val limRel = coef(300.0)

    private var amt = 0.0
    private var target = 0.0
    private val step = 1.0 / max(1.0, 0.03 * fs) // vào/ra ~30 ms, không click

    var outL = 0.0
        private set
    var outR = 0.0
        private set

    /** Còn việc phải làm (đang bật hoặc đang mờ dần ra). Nếu false, FxCore bỏ qua hẳn. */
    val active: Boolean get() = target > 0.0 || amt > 0.0

    fun setOn(on: Boolean) {
        if (on && target == 0.0 && amt == 0.0) reset() // bật từ trạng thái nghỉ: xóa trạng thái cũ
        target = if (on) 1.0 else 0.0
    }

    fun reset() {
        for (b in arrayOf(lHp1, lHp2, rHp1, rHp2, pHp1, pHp2, bHp, hHp, hHp2)) b.reset()
        for (i in 0 until 3) { env[i] = 0.0; gain[i] = 1.0; tgt[i] = 1.0 }
        tFast = 0.0; tSlow = 0.0; tAct = 0.0
        liftScale = 1.0; presT = 0.0; pres = 0.0; share = 0.0; cnt = 0
        refPow = 0.0; outPow = 0.0; compTgt = 1.0; compG = 1.0; limAvg = 1.0
        amt = target
    }

    /** Đường cong gain tĩnh (dB) của một băng theo mức envelope. */
    private fun curve(b: Band, envDb: Double): Double {
        var g = b.makeupDb
        val over = envDb - b.thrDb
        val knee = 3.0 // soft-knee rộng 6 dB
        val comp = when {
            over <= -knee -> 0.0
            over >= knee -> over
            else -> (over + knee) * (over + knee) / (4.0 * knee)
        }
        g -= comp * (1.0 - 1.0 / b.ratio)
        if (b.liftDb > 0.0) {
            val liftEnd = b.thrDb - 4.0
            val up = ss(b.floorDb, b.floorDb + 10.0, envDb) * (1.0 - ss(liftEnd - 14.0, liftEnd, envDb))
            g += b.liftDb * up * liftScale
        }
        return g
    }

    private fun db(x: Double) = 20.0 * log10(x + 1e-9)

    private fun update() {
        val e0 = env[0]; val e1 = env[1]; val e2 = env[2]
        // Ngữ cảnh: có transient hoặc tổng mức đã lớn -> không nâng âm nhỏ thêm.
        val loudDb = db(e0 + e1 + e2)
        liftScale = (1.0 - tAct) * (1.0 - ss(-28.0, -16.0, loudDb))
        for (i in 0 until 3) tgt[i] = 10.0.pow(curve(bands[i], db(env[i])) / 20.0)
        // Presence: giọng = năng lượng dồn ở dải trung; chống sibilance; không đẩy thêm khi giọng đã to.
        val tot = e0 + e1 + e2 + 1e-9
        val voice = ss(0.5, 0.8, share)
        val sib = 1.0 - ss(0.4, 0.9, e2 / (e1 + 1e-9))
        val loud = 1.0 - ss(-16.0, -6.0, db(e1))
        presT = PRES_K * voice * sib * loud * (1.0 - 0.5 * tAct)
        // Gain bù độ to: đưa RMS sau xử lý lên TARGET_DB so với bản gốc, không bù khi gần như im lặng.
        var gDb = 0.0
        if (refPow > 1e-9 && outPow > 1e-12) {
            gDb = 10.0 * log10(refPow / outPow) + TARGET_DB
            gDb *= ss(-64.0, -50.0, 10.0 * log10(refPow + 1e-12))
        }
        gDb = min(CAP_DB, max(0.0, gDb))
        val limDb = 20.0 * log10(limAvg)
        gDb = max(0.0, gDb - max(0.0, -limDb - LIM_FREE_DB) * LIM_K)
        compTgt = 10.0.pow(gDb / 20.0)
        share += (e1 / tot - share) * min(1.0, shareC * DET_STEP)
    }

    /** Xử lý một frame (L, R sau trim, trước limiter). Kết quả ở [outL], [outR]. */
    private fun kick(x: Double): Double {
        val a = abs(x)
        if (a <= KICK_CLIP) return x
        val y = KICK_CLIP + (1.0 - KICK_CLIP) * tanh((a - KICK_CLIP) / (1.0 - KICK_CLIP))
        return if (x < 0.0) -y else y
    }

    /**
     * Xử lý một frame. [l], [r]: tín hiệu sau trim, trước limiter. [refL], [refR]: tín hiệu GỐC (trước mọi xử lý),
     * dùng để đo độ to tham chiếu. [limGain]: hệ số giảm gain hiện tại của limiter (1 = không đè).
     */
    fun process(l: Double, r: Double, refL: Double, refR: Double, limGain: Double) {
        if (amt < target) amt = min(target, amt + step)
        else if (amt > target) amt = max(target, amt - step)

        // 1+2. Presence giọng và bass hài trên Mid, cộng đều L/R.
        val m = (l + r) * 0.5
        val bp = pHp1.process(m) - pHp2.process(m)
        val lo = m - bHp.process(m)
        val hx = tanh(HARM_DRIVE * lo + HARM_ASYM) - tanh(HARM_ASYM)
        val hb = hHp.process(hx)
        val harm = (hb - hHp2.process(hb)) * (HARM_K / HARM_DRIVE)
        pres += (presT - pres) * presC
        val add = bp * pres + harm
        val xl = l + add
        val xr = r + add

        // 3. Tách 3 băng cho từng kênh.
        val l1 = lHp1.process(xl); val lLow = xl - l1; val l2 = lHp2.process(l1); val lMid = l1 - l2; val lHi = l2
        val r1 = rHp1.process(xr); val rLow = xr - r1; val r2 = rHp2.process(r1); val rMid = r1 - r2; val rHi = r2

        // Envelope liên kết L/R (cùng một gain cho cả hai kênh -> giữ ảnh stereo).
        val a0 = max(abs(lLow), abs(rLow)); env[0] += (a0 - env[0]) * (if (a0 > env[0]) envAtk else envRel)
        val a1 = max(abs(lMid), abs(rMid)); env[1] += (a1 - env[1]) * (if (a1 > env[1]) envAtk else envRel)
        val a2 = max(abs(lHi), abs(rHi)); env[2] += (a2 - env[2]) * (if (a2 > env[2]) envAtk else envRel)

        // Detector transient toàn dải.
        val ta = (abs(xl) + abs(xr)) * 0.5
        tFast += (ta - tFast) * (if (ta > tFast) tAtkF else tRelF)
        tSlow += (ta - tSlow) * (if (ta > tSlow) tAtkS else tRelS)
        val tNow = ss(1.6, 3.0, (tFast + 0.002) / (tSlow + 0.002))
        tAct = max(tNow, tAct * tDecay)

        if (++cnt >= DET_STEP) { cnt = 0; update() }

        for (i in 0 until 3) {
            val t = tgt[i]; val g = gain[i]
            gain[i] = g + (t - g) * (if (t < g) gAtk[i] else gRel[i])
        }
        val blL = lLow * gain[0]; val blR = rLow * gain[0]
        val olL = lMid * gain[1] + lHi * gain[2]; val olR = rMid * gain[1] + rHi * gain[2]
        val yl = blL + olL
        val yr = blR + olR
        if (yl.isNaN() || yr.isNaN()) { reset(); outL = l; outR = r; return }

        // Đo độ to (gốc và sau xử lý), theo dõi limiter, gain bù đổi chậm nên không gây pumping.
        refPow += ((refL * refL + refR * refR) * 0.5 - refPow) * powC
        outPow += ((yl * yl + yr * yr) * 0.5 - outPow) * powC
        limAvg += (limGain - limAvg) * (if (limGain < limAvg) limAtk else limRel)
        compG += (compTgt - compG) * (if (compTgt < compG) compAtk else compRel)

        // Gain bù cho cả hai kênh, rồi soft clip đỉnh kick ở băng bass.
        val fl = kick(blL * compG) + olL * compG
        val fr = kick(blR * compG) + olR * compG
        outL = l + (fl - l) * amt
        outR = r + (fr - r) * amt
    }
}
