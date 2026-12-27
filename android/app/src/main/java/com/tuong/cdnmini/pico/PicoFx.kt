package com.tuong.cdnmini.pico

import androidx.media3.common.C
import androidx.media3.common.audio.AudioProcessor.AudioFormat
import androidx.media3.common.audio.BaseAudioProcessor
import androidx.media3.common.util.UnstableApi
import java.nio.ByteBuffer
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.tanh

/*
 * PICO OPTIONS - lõi DSP RIÊNG, độc lập với Audio Enhancement (FxCore / FxExtreme không bị đụng tới).
 * Thiết kế đầy đủ: xem PICO_OPTIONS_HANDOFF.pdf, chương 5.
 *
 * TRẠNG THÁI: 4a đã build. Bước gộp 4b+4c+4d (transient, de-esser, nâng thì thầm, gần tai, leveler) và xả đuôi
 * đã viết, chưa build, chưa nghe thử. Cờ từng khối ở PicoBlocks.
 */

/** Cấu hình do người dùng chọn. Bất biến. Mọi giá trị 0..1; 0.5 = mặc định. */
class PicoParams(
    val on: Boolean,
    /** 0 = Thoại rõ, 1 = ASMR gần, 0.5 = cân bằng. */
    val mix: Double = 0.5,
    val voice: Double = 0.5,
    val whisper: Double = 0.5,
    val impact: Double = 0.5,
    val near: Double = 0.5,
    /** 0 = Mềm, 1 = Cân bằng, 2 = Chặt (chống vỡ tiếng). */
    val safety: Int = 1,
)

/** Bảng ánh xạ từ các núm người dùng sang thông số DSP. Kotlin thuần, kiểm thử được trên JVM. */
internal object PicoMap {
    /** Vạch an toàn trên thanh trượt: vượt thì hiện cảnh báo "dễ vỡ tiếng". */
    const val SAFE = 0.8

    /** Hệ số khuếch đại của một núm: 0.5 -> 1.0 (mặc định), 1.0 -> 2.0. */
    fun g(s: Double) = s.coerceIn(0.0, 1.0) / 0.5

    private fun lerp(a: Double, b: Double, t: Double) = a + (b - a) * t

    class Plan(
        val mid: List<FSpec>,
        val side: List<FSpec>,
        /** Hệ số co hẹp stereo (<= 1). Không dùng delay tap: khác Audio Enhancement. */
        val width: Double,
        /** Whisper/breath lift: tối đa (dB) nâng âm nhỏ 3-10 kHz. */
        val liftMaxDb: Double,
        /** Mức đè lift khi giọng to (chỉ khi nghiêng về Thoại rõ). */
        val liftDuck: Double,
        /** Transient shaper: tối đa (dB), chỉ cộng vào băng 1.5-7 kHz. */
        val transientDb: Double,
        /** Ngưỡng de-esser (biên độ tuyến tính), băng > 6 kHz. */
        val deEssThr: Double,
        /** Expander trên Side: giảm tối đa (dB) vang phòng khi Side nhỏ. */
        val sideExpandDb: Double,
        /** Hạ gain trước EQ (dB, <= 0) cộng thêm theo mức an toàn. */
        val headroomDb: Double,
        val limCeilDb: Double,
        val limRelMs: Double,
        val softThr: Double,
        val lookaheadMs: Double = 3.0,
    )

    fun build(p: PicoParams): Plan {
        val t = p.mix.coerceIn(0.0, 1.0)
        val gv = g(p.voice); val gw = g(p.whisper); val gi = g(p.impact); val gn = g(p.near)
        val s = p.safety.coerceIn(0, 2)
        val mid = ArrayList<FSpec>()
        val side = ArrayList<FSpec>()

        // Nền chung cho cả hai kiểu: bớt ù vùng 280 Hz.
        mid += FSpec(FType.Peak, 280.0, 1.0, -1.5); side += FSpec(FType.Peak, 280.0, 1.0, -1.5)
        // Giọng (Mid): Thoại rõ nhấn 1,8 kHz và 3,2 kHz mạnh; ASMR nhẹ hơn để giọng thì thầm không gắt.
        mid += FSpec(FType.Peak, 1800.0, 1.0, lerp(2.5, 0.8, t) * gv)
        mid += FSpec(FType.Peak, 3200.0, 1.2, lerp(4.0, 2.0, t) * gv)
        side += FSpec(FType.Peak, 2500.0, 0.9, lerp(-3.0, -2.0, t) * gv) // đẩy giọng ra giữa, bớt vang
        // Va chạm, da thịt: vùng 5 kHz.
        mid += FSpec(FType.Peak, 5000.0, 1.0, lerp(1.0, 2.5, t) * gi)
        side += FSpec(FType.Peak, 5000.0, 1.0, lerp(0.5, 1.0, t) * gi)
        // Không khí: hơi thở, tiếng xì nhỏ.
        mid += FSpec(FType.HighShelf, 9500.0, 0.7, lerp(0.5, 3.0, t) * gw)
        side += FSpec(FType.HighShelf, 9500.0, 0.7, lerp(0.5, 2.0, t) * gw)
        // Gần tai: hơi ấm proximity ở Mid.
        mid += FSpec(FType.LowShelf, 180.0, 0.7, 1.2 * gn * lerp(0.6, 1.0, t))

        val tsBase = doubleArrayOf(6.0, 4.5, 3.0)[s]
        val tsCap = doubleArrayOf(12.0, 9.0, 6.0)[s]
        return Plan(
            mid = mid, side = side,
            width = 1.0 - 0.10 * gn * lerp(0.5, 1.0, t),
            liftMaxDb = 6.0 * gw * lerp(0.5, 1.0, t),
            liftDuck = 1.0 - t,
            transientDb = min(tsBase * gi, tsCap),
            deEssThr = lerp(0.05, 0.07, t),
            sideExpandDb = 4.0 * gn,
            headroomDb = -doubleArrayOf(0.0, 1.5, 3.0)[s],
            limCeilDb = doubleArrayOf(-1.0, -1.5, -2.5)[s],
            limRelMs = doubleArrayOf(180.0, 150.0, 120.0)[s],
            softThr = doubleArrayOf(0.85, 0.80, 0.70)[s],
        )
    }

    /** Mức tăng trung bình 60 Hz - 8 kHz (dB), như FxPlan.levelBoostDb. Dùng để tự trừ pre-gain. */
    fun levelBoostDb(plan: Plan, fs: Double): Double {
        var sum = 0.0; var n = 0
        val widthDb = 20.0 * log10(plan.width)
        var f = 60.0
        while (f <= 8000.0) {
            var m = 0.0
            for (x in plan.mid) m += Biquad.magDb(Biquad.coeffs(x, fs), f, fs)
            var sd = widthDb
            for (x in plan.side) sd += Biquad.magDb(Biquad.coeffs(x, fs), f, fs)
            sum += 0.7 * m + 0.3 * sd; n++
            f *= 1.12
        }
        return if (n == 0) 0.0 else sum / n
    }

    /** Pre-gain (dB, <= 0): trừ gần hết mức EQ tăng để bản xử lý không to hơn giả tạo, cộng headroom an toàn. */
    fun preGainDb(plan: Plan, fs: Double): Double =
        -max(0.0, min(levelBoostDb(plan, fs) * 0.9, 3.5)) + plan.headroomDb
}

/** Bật/tắt từng khối động để khoanh vùng khi nghe thấy lỗi ("tắt khối X thì hết"). Đổi true/false rồi build lại. */
internal object PicoBlocks {
    const val LEVELER = true
    const val LIFT = true
    const val SHAPER = true
    const val DEESS = true
    const val NEAR = true
}

/** Lowpass RBJ Q = 0,7071 (FxCore không có LowPass nên tự làm, không đụng FxCore). */
private class PLow {
    private var b0 = 1.0
    private var b1 = 0.0
    private var b2 = 0.0
    private var a1 = 0.0
    private var a2 = 0.0
    private var z1 = 0.0
    private var z2 = 0.0

    fun design(f: Double, fs: Double) {
        val w0 = 2.0 * PI * min(f, fs * 0.45) / fs
        val cw = cos(w0)
        val al = sin(w0) / (2.0 * 0.7071)
        val a0 = 1.0 + al
        b0 = (1.0 - cw) / 2.0 / a0; b1 = (1.0 - cw) / a0; b2 = b0
        a1 = -2.0 * cw / a0; a2 = (1.0 - al) / a0
    }

    fun reset() { z1 = 0.0; z2 = 0.0 }

    fun process(x: Double): Double {
        val y = b0 * x + z1
        z1 = b1 * x - a1 * y + z2
        z2 = b2 * x - a2 * y
        return y
    }
}

/** Băng thông [lo, hi] = highpass + lowpass, dùng cho detector và để cộng riêng phần băng vào tín hiệu. */
private class PBand(lo: Double, hi: Double, fs: Double) {
    private val hp = Biquad().also { it.design(FSpec(FType.HighPass, lo, 0.7071, 0.0), fs) }
    private val lp = PLow().also { it.design(hi, fs) }
    fun process(x: Double): Double = lp.process(hp.process(x))
    fun reset() { hp.reset(); lp.reset() }
}

/**
 * Bộ xử lý từng frame, chuỗi chương 5. Hai tầng, mỗi tầng trễ 3 ms (tổng 6 ms, thấp xa ngưỡng lệch hình-tiếng):
 *  Tầng 1 (thời gian thực): Mid/Side -> EQ -> voice leveler -> nâng thì thầm -> detector transient. Đẩy vào delay.
 *  Tầng 2 (trễ 3 ms): cộng transient bằng gain tính TRƯỚC 3 ms (tăng bắt đầu trước đỉnh) -> de-esser ->
 *         expander Side + co hẹp -> pre-gain -> limiter lookahead 3 ms -> soft clip -> trộn khô/ướt.
 * Mọi khối động chỉ CỘNG phần băng của nó vào tín hiệu (không nhân toàn dải). Cờ từng khối: [PicoBlocks].
 * Hợp đồng như FxCore: không cấp phát trong [frame], [set] gọi được từ luồng khác, đổi cấu hình không click.
 */
class PicoCore(private val fs: Double, private val channels: Int) {
    @Volatile private var pending = PicoParams(false)
    private var applied: PicoParams? = null
    private var plan: PicoMap.Plan? = null
    private var mix = 0.0
    private var target = 0.0
    private val mixStep = 1.0 / max(1.0, 0.03 * fs)
    private val stereo = channels >= 2
    private val la = max(1, (LOOKAHEAD_MS * 0.001 * fs).roundToInt())

    private fun c(ms: Double) = 1.0 - exp(-1.0 / max(1.0, ms * 0.001 * fs))
    private fun db(x: Double) = 20.0 * log10(x + 1e-9)
    private fun fol(e: Double, x: Double, ca: Double, cr: Double) = e + (x - e) * (if (x > e) ca else cr)
    private fun sstep(a: Double, b: Double, x: Double): Double {
        val t = ((x - a) / (b - a)).coerceIn(0.0, 1.0)
        return t * t * (3.0 - 2.0 * t)
    }

    // --- EQ Mid/Side + pre-gain ---
    private var midF = emptyArray<Biquad>()
    private var sideF = emptyArray<Biquad>()
    private var trim = 1.0
    private var trimCur = 1.0
    private val smooth = c(20.0)
    private var primed = false

    // --- Voice leveler: Mid 250 Hz - 4 kHz, 2:1, ngưỡng -24 dBFS, attack 15 / release 150 ms ---
    private val vBand = PBand(250.0, 4000.0, fs)
    private val caV = c(15.0); private val crV = c(150.0)
    private var vEnv = 0.0
    private var gV = 1.0

    // --- Nâng thì thầm / hơi thở: 3-10 kHz, sàn nhiễu (min giữ 1,5-3 s) + 6 dB, cổng giọng ---
    private val liftM = PBand(3000.0, 10000.0, fs)
    private val liftS = PBand(3000.0, 10000.0, fs)
    private val caL = c(5.0); private val crL = c(80.0)
    private var lEnv = 0.0
    private var liftG = 1.0
    private var minCur = 1.0
    private var minPrev = 1.0
    private var bucketN = 0
    private val bucketLen = max(1, (1.5 * fs).toInt())
    private val warmN = (0.3 * fs).toLong()
    private var liftMax = 0.0
    private var liftDuck = 0.0

    // --- Transient shaper: băng 1,5-7 kHz của Mid; detector nhanh/chậm ---
    private val tsBand = PBand(1500.0, 7000.0, fs)
    private val caF = c(1.0); private val crF = c(20.0)
    private val caS = c(25.0); private val crS = c(80.0)
    private val caT = c(0.8); private val crT = c(60.0)
    private var fast = 0.0
    private var slow = 0.0
    private var tsG = 1.0
    private var tsMax = 1.0

    // --- Delay tầng 1 -> tầng 2 (Mid, Side, băng transient) ---
    private val sM = DoubleArray(la)
    private val sS = DoubleArray(la)
    private val sB = DoubleArray(la)
    private var sp = 0

    // --- De-esser: băng > 6 kHz của Mid ---
    private val deHp = Biquad().also { it.design(FSpec(FType.HighPass, 6000.0, 0.7071, 0.0), fs) }
    private val caD = c(1.0); private val crD = c(40.0)
    private var deEnv = 0.0
    private var deThr = 0.05

    // --- Gần tai: expander Side 1,5-8 kHz + co hẹp ---
    private val nearBand = PBand(1500.0, 8000.0, fs)
    private val caN = c(2.0); private val crN = c(80.0)
    private var nEnv = 0.0
    private var nearG = 1.0
    private var nearMax = 0.0
    private var widthT = 1.0
    private var widthCur = 1.0

    // --- Limiter lookahead: min cửa sổ N mẫu (hàng đợi đơn điệu) -> release -> trung bình N mẫu ---
    private val dlL = DoubleArray(la)
    private val dlR = DoubleArray(la)
    private var dp = 0
    private val dqV = DoubleArray(la + 1)
    private val dqI = LongArray(la + 1)
    private var dqHead = 0
    private var dqSize = 0
    private var n = 0L
    private val eRing = DoubleArray(la)
    private var ep = 0
    private var eSum = la.toDouble()
    private var env = 1.0
    private var limCeil = 0.84
    private var limRel = 0.001
    private var softThr = 0.8

    var outL = 0f
        private set
    var outR = 0f
        private set

    /** Số mẫu trễ tổng (hai tầng lookahead), dùng khi xả đuôi ở cuối luồng. */
    val latencySamples: Int get() = 2 * la

    val bypassed: Boolean get() = target == 0.0 && mix == 0.0 && !pending.on

    fun set(p: PicoParams) { pending = p }

    private fun clearState() {
        for (b in midF) b.reset()
        for (b in sideF) b.reset()
        vBand.reset(); liftM.reset(); liftS.reset(); tsBand.reset(); nearBand.reset(); deHp.reset()
        vEnv = 0.0; gV = 1.0
        lEnv = 0.0; liftG = 1.0; minCur = 1.0; minPrev = 1.0; bucketN = 0
        fast = 0.0; slow = 0.0; tsG = 1.0
        sM.fill(0.0); sS.fill(0.0); sB.fill(0.0); sp = 0
        deEnv = 0.0
        nEnv = 0.0; nearG = 1.0; widthCur = widthT
        dlL.fill(0.0); dlR.fill(0.0); dp = 0
        dqHead = 0; dqSize = 0; n = 0L
        eRing.fill(1.0); ep = 0; eSum = la.toDouble(); env = 1.0
        trimCur = trim
    }

    fun reset() {
        mix = if (pending.on) 1.0 else 0.0
        target = mix
        clearState()
    }

    fun beginBlock() {
        val p = pending
        if (p === applied) return
        applied = p
        val idle = target == 0.0 && mix == 0.0
        if (!p.on) { target = 0.0; return }
        val pl = PicoMap.build(p)
        plan = pl
        midF = rebuild(midF, pl.mid)
        sideF = rebuild(sideF, pl.side)
        trim = 10.0.pow(PicoMap.preGainDb(pl, fs) / 20.0)
        limCeil = 10.0.pow(pl.limCeilDb / 20.0)
        limRel = 1.0 - exp(-1.0 / max(1.0, pl.limRelMs * 0.001 * fs))
        softThr = pl.softThr
        tsMax = 10.0.pow(pl.transientDb / 20.0)
        liftMax = pl.liftMaxDb
        liftDuck = pl.liftDuck
        deThr = pl.deEssThr
        nearMax = pl.sideExpandDb
        widthT = pl.width
        if (!primed) { trimCur = trim; widthCur = widthT; primed = true }
        if (idle) clearState() // đang bypass hẳn: xóa trạng thái cũ trước khi bật lại
        target = 1.0
    }

    private fun rebuild(old: Array<Biquad>, specs: List<FSpec>): Array<Biquad> {
        if (old.size == specs.size) {
            for (i in old.indices) old[i].design(specs[i], fs)
            return old
        }
        return Array(specs.size) { Biquad().also { b -> b.design(specs[it], fs) } }
    }

    fun frame(l: Float, r: Float) {
        if (target == 0.0 && mix == 0.0) { outL = l; outR = r; return }
        if (mix < target) mix = min(target, mix + mixStep) else if (mix > target) mix = max(target, mix - mixStep)
        if (plan == null) { outL = l; outR = r; return }
        val tick = (n and 7L) == 0L // detector -> gain cập nhật mỗi 8 mẫu cho đỡ tốn CPU

        // ===== Tầng 1 =====
        var m: Double
        var s = 0.0
        if (stereo) { m = (l + r) * 0.5; s = (l - r) * 0.5 } else m = l.toDouble()
        for (f in midF) m = f.process(m)
        if (stereo) for (f in sideF) s = f.process(s)

        // 4. Voice leveler (chỉ cộng phần băng): giảm nhẹ khi giọng to, bù một nửa mức giảm
        val vb = vBand.process(m)
        vEnv = fol(vEnv, abs(vb), caV, crV)
        if (PicoBlocks.LEVELER) {
            if (tick) {
                val over = db(vEnv) + 24.0
                val gr = if (over > 0.0) min(12.0, over * 0.5) else 0.0
                gV = 10.0.pow(-0.5 * gr / 20.0)
            }
            m += (gV - 1.0) * vb
        }

        // 5. Nâng thì thầm / hơi thở: chỉ nâng âm nhỏ, trên sàn nhiễu, lùi khi giọng to (Thoại rõ)
        val lb = liftM.process(m)
        lEnv = fol(lEnv, abs(lb), caL, crL)
        if (n > warmN && lEnv > 1e-4 && lEnv < minCur) minCur = lEnv // bỏ qua 0,3 s đầu (envelope đang lên) và im lặng số
        if (++bucketN >= bucketLen) { bucketN = 0; minPrev = minCur; minCur = 1.0 }
        val sb = if (stereo) liftS.process(s) else 0.0
        if (PicoBlocks.LIFT) {
            if (tick) {
                val floorDb = db(min(minCur, minPrev)) + 6.0
                val eDb = db(lEnv)
                val up = sstep(floorDb, floorDb + 10.0, eDb)
                val down = 1.0 - sstep(-34.0, -26.0, eDb)
                val duck = 1.0 - liftDuck * sstep(-30.0, -18.0, db(vEnv))
                liftG = 10.0.pow(liftMax * up * down * duck / 20.0)
            }
            m += (liftG - 1.0) * lb
            if (stereo) s += (liftG - 1.0) * sb
        }

        // 6a. Detector transient (băng 1,5-7 kHz): gain tính ngay, áp lên tín hiệu trễ 3 ms
        val tb = tsBand.process(m)
        val ta = abs(tb)
        fast = fol(fast, ta, caF, crF)
        slow = fol(slow, ta, caS, crS)
        if (PicoBlocks.SHAPER) {
            val x = (fast / (slow + 1e-5) - 1.6) / 1.4
            val tgt = 1.0 + (tsMax - 1.0) * sstep(0.0, 1.0, x)
            tsG = fol(tsG, tgt, caT, crT)
        }

        // đẩy vào delay tầng 1 -> tầng 2
        val md = sM[sp]; val sd = sS[sp]; val bd = sB[sp]
        sM[sp] = m; sS[sp] = s; sB[sp] = tb
        sp = if (sp + 1 == la) 0 else sp + 1

        // ===== Tầng 2 =====
        // 6b. Transient: chỉ cộng vào băng, không nhân toàn dải
        var m2 = md + (tsG - 1.0) * bd

        // 6c. De-esser băng > 6 kHz, giảm tối đa ~4 dB (hệ số 0,63)
        val hf = deHp.process(m2)
        deEnv = fol(deEnv, abs(hf), caD, crD)
        if (PicoBlocks.DEESS && deEnv > deThr) m2 -= (1.0 - max(0.63, deThr / deEnv)) * hf

        // 7. Gần tai: expander Side (cắt đuôi vang) + co hẹp
        var s2 = sd
        if (stereo) {
            val nb = nearBand.process(s2)
            nEnv = fol(nEnv, abs(nb), caN, crN)
            widthCur += (widthT - widthCur) * smooth
            if (PicoBlocks.NEAR) {
                if (tick) nearG = 10.0.pow(-nearMax * (1.0 - sstep(-36.0, -30.0, db(nEnv))) / 20.0)
                s2 += (nearG - 1.0) * nb
                s2 *= widthCur
            }
        }

        // 8. Ghép L/R nhân pre-gain
        trimCur += (trim - trimCur) * smooth
        val wl: Double
        val wr: Double
        if (stereo) { wl = (m2 + s2) * trimCur; wr = (m2 - s2) * trimCur } else { wl = m2 * trimCur; wr = wl }

        // 9. Limiter lookahead: gain hạ dần trước đỉnh, chạm đích đúng lúc đỉnh ra khỏi delay line
        val pk = max(abs(wl), abs(wr))
        val tg = if (pk > limCeil) limCeil / pk else 1.0
        while (dqSize > 0 && dqV[(dqHead + dqSize - 1) % (la + 1)] >= tg) dqSize--
        val tail = (dqHead + dqSize) % (la + 1)
        dqV[tail] = tg; dqI[tail] = n; dqSize++
        while (dqI[dqHead] <= n - la) { dqHead = (dqHead + 1) % (la + 1); dqSize-- }
        val wmin = dqV[dqHead]
        env = if (wmin < env) wmin else env + (wmin - env) * limRel
        eSum += env - eRing[ep]; eRing[ep] = env; ep = if (ep + 1 == la) 0 else ep + 1
        val g = min(1.0, eSum / la)
        val dl = dlL[dp]; val dr = dlR[dp]
        dlL[dp] = wl; dlR[dp] = wr; dp = if (dp + 1 == la) 0 else dp + 1
        n++
        val ml = soft(dl * g); val mr = soft(dr * g)

        // 10. Trộn khô/ướt
        outL = (l + (ml - l) * mix).toFloat()
        outR = (r + (mr - r) * mix).toFloat()
    }

    /** Tuyến tính đến softThr rồi tanh về 1,0 (như soft() của FxCore). */
    private fun soft(x: Double): Double {
        val a = abs(x)
        if (a <= softThr) return x
        val k = 1.0 - softThr
        val y = softThr + k * tanh((a - softThr) / k)
        return if (x < 0) -y else y
    }

    companion object { const val LOOKAHEAD_MS = 3.0 }
}

/** AudioProcessor của Media3 cho Pico Options. Cùng khuôn với FxProcessor: không PCM16 mono/stereo thì bỏ qua. */
@UnstableApi
class PicoProcessor : BaseAudioProcessor() {
    @Volatile private var params = PicoParams(false)
    private var core: PicoCore? = null
    private var channels = 0

    fun setParams(p: PicoParams) { params = p; core?.set(p) }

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
        val c = PicoCore(f.sampleRate.toDouble(), f.channelCount)
        c.set(params); c.beginBlock(); c.reset()
        core = c
    }

    override fun onReset() { core = null }

    /** Hết luồng: đẩy thêm khung im lặng để xả phần đuôi còn nằm trong hai delay line (tổng ~6 ms). */
    override fun onQueueEndOfStream() {
        val c = core ?: return
        c.beginBlock()
        if (c.bypassed) return
        val frames = c.latencySamples
        val out = replaceOutputBuffer(frames * 2 * channels)
        for (i in 0 until frames) {
            c.frame(0f, 0f)
            put16(out, c.outL)
            if (channels == 2) put16(out, c.outR)
        }
        out.flip()
    }

    override fun queueInput(inputBuffer: ByteBuffer) {
        val n = inputBuffer.remaining()
        if (n == 0) return
        val c = core
        val out = replaceOutputBuffer(n)
        if (c == null) { out.put(inputBuffer); out.flip(); return }
        c.beginBlock()
        val ch = channels
        var pos = inputBuffer.position()
        val end = pos + (n / (2 * ch)) * (2 * ch)
        if (c.bypassed) {
            out.put(inputBuffer)
        } else {
            val k = 1f / 32768f
            while (pos < end) {
                val l = s16(inputBuffer, pos) * k
                if (ch == 2) {
                    val r = s16(inputBuffer, pos + 2) * k
                    c.frame(l, r); put16(out, c.outL); put16(out, c.outR); pos += 4
                } else {
                    c.frame(l, l); put16(out, c.outL); pos += 2
                }
            }
            inputBuffer.position(end)
            if (inputBuffer.hasRemaining()) out.put(inputBuffer)
        }
        out.flip()
    }

    private fun s16(b: ByteBuffer, i: Int): Int =
        ((b.get(i).toInt() and 0xFF) or (b.get(i + 1).toInt() shl 8))

    private fun put16(out: ByteBuffer, x: Float) {
        var v = Math.round(x * 32768f)
        if (v > 32767) v = 32767 else if (v < -32768) v = -32768
        out.put(v.toByte()); out.put((v shr 8).toByte())
    }
}
