package com.tuong.cdnmini.pico

import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

/*
 * Lõi DSP của chế độ "Sát tai": giọng nghe sát tai, to rõ; nổi hơi thở và tiếng va chạm.
 * Kotlin thuần. Đây là EQ + nén + nhấn transient, KHÔNG tách giọng khỏi nhạc nền.
 *
 * Chuỗi: Mid/Side (thu hẹp Side) -> EQ gần tai -> nén đoạn to -> nâng hơi thở -> va chạm (lớp "chát" + lớp "bịch")
 *        -> một tầng âm lượng -> limiter nhìn trước 3 ms.
 * Transient được cộng SAU bộ nén nên không bị ép bẹp.
 */
class CloseEar(private val fs: Double, private val channels: Int) {
    private val midEq = listOf(
        FSpec(FType.HighPass, 40.0, 0.7, 0.0),
        FSpec(FType.LowShelf, 190.0, 0.7, 3.0),   // hơi ấm khi nói sát
        FSpec(FType.Peak, 320.0, 1.0, -2.0),      // bớt ù, bớt vọng phòng
        FSpec(FType.Peak, 1800.0, 1.0, 2.0),
        FSpec(FType.Peak, 3200.0, 1.2, 3.0),
    ).map { s -> Biquad().also { it.design(s, fs) } }

    private fun f(type: FType, hz: Double) = Biquad().also { it.design(FSpec(type, hz, 0.7071, 0.0), fs) }

    private val sideHp = f(FType.HighPass, 160.0)
    private val breathHp = f(FType.HighPass, 2500.0)
    private val slapHp = f(FType.HighPass, 1800.0)
    private val slapLp = f(FType.LowPass, 7000.0)
    private val thudHp = f(FType.HighPass, 60.0)
    private val thudLp = f(FType.LowPass, 180.0)
    private val thudLp2 = f(FType.LowPass, 180.0)
    private val essHp = f(FType.HighPass, 6500.0)

    private fun c(ms: Double) = 1.0 - exp(-1.0 / max(1.0, ms * 0.001 * fs))
    private fun follow(e: Double, x: Double, up: Double, down: Double) = e + (x - e) * (if (x > e) up else down)
    private fun db(x: Double) = 20.0 * log10(x + 1e-9)
    private fun lin(d: Double) = 10.0.pow(d / 20.0)

    private val vAtk = c(12.0); private val vRel = c(220.0)
    private val bAtk = c(8.0); private val bRel = c(90.0)
    private val fAtk = c(1.0); private val fRel = c(25.0)
    private val sAtk = c(30.0); private val sRel = c(120.0)
    private val eAtk = c(0.5); private val eRel = c(40.0)
    private val gSmooth = c(5.0)
    private val floorRise = c(2500.0)

    private var vEnv = 0.0
    private var bEnv = 0.0
    private var floorEnv = 0.01
    private var breathG = 1.0
    private var slapFast = 0.0; private var slapSlow = 0.0; private var slapG = 1.0
    private var thudFast = 0.0; private var thudSlow = 0.0; private var thudG = 1.0
    private var essEnv = 0.0

    private var breathMax = 0.0
    private var slapMax = 0.0
    private var thudMax = 0.0
    private var makeup = 1.0

    private val look = max(1, (0.003 * fs).toInt())
    private val dl = DoubleArray(look)
    private val dr = DoubleArray(look)
    private var pos = 0
    private var limG = 1.0
    private var hold = 0
    private var holdG = 1.0
    private val limDown = c(0.6)
    private val limUp = c(120.0)
    private val ceil = lin(-0.6)

    var outL = 0f
        private set
    var outR = 0f
        private set

    /** [breath], [impact]: 0..1. [gainDb]: mức to người dùng chọn (Tắt / +6 / +10). */
    fun set(breath: Double, impact: Double, gainDb: Double) {
        breathMax = 14.0 * breath.coerceIn(0.0, 1.0)
        slapMax = lin(10.0 * impact.coerceIn(0.0, 1.0)) - 1.0
        thudMax = lin(9.0 * impact.coerceIn(0.0, 1.0)) - 1.0
        makeup = lin(max(5.0, gainDb))
    }

    fun reset() {
        midEq.forEach { it.reset() }
        listOf(sideHp, breathHp, slapHp, slapLp, thudHp, thudLp, thudLp2, essHp).forEach { it.reset() }
        vEnv = 0.0; bEnv = 0.0; floorEnv = 0.01; breathG = 1.0
        slapFast = 0.0; slapSlow = 0.0; slapG = 1.0; thudFast = 0.0; thudSlow = 0.0; thudG = 1.0
        essEnv = 0.0; dl.fill(0.0); dr.fill(0.0); pos = 0; limG = 1.0; hold = 0; holdG = 1.0
    }

    fun frame(l: Float, r: Float) {
        var m = if (channels >= 2) (l + r) * 0.5 else l.toDouble()
        var s = if (channels >= 2) (l - r) * 0.5 else 0.0
        // thu hẹp hai bên: giọng vào giữa, nghe gần hơn
        s = sideHp.process(s) * 0.55
        for (q in midEq) m = q.process(m)

        // nén đoạn to (tiếng hét), ngưỡng -20 dBFS, tỉ lệ 2,5:1
        vEnv = follow(vEnv, abs(m), vAtk, vRel)
        val over = db(vEnv) + 20.0
        val comp = if (over > 0.0) lin(-over * 0.6) else 1.0

        // nâng hơi thở: chỉ nâng âm nhỏ trên 2,5 kHz, đứng trên sàn nhiễu để không kéo tiếng xì
        val hb = breathHp.process(m)
        bEnv = follow(bEnv, abs(hb), bAtk, bRel)
        floorEnv = if (bEnv < floorEnv) max(bEnv, 1e-5) else floorEnv + (bEnv - floorEnv) * floorRise * 0.2
        val level = db(bEnv)
        val gate = ((level - db(floorEnv) - 3.0) / 8.0).coerceIn(0.0, 1.0) * ((level + 66.0) / 8.0).coerceIn(0.0, 1.0)
        val quiet = ((-22.0 - level) / 12.0).coerceIn(0.0, 1.0)
        breathG += (lin(breathMax * gate * quiet) - breathG) * gSmooth

        // va chạm: so đường bao nhanh với chậm, chỉ cộng vào đúng băng
        val slap = slapLp.process(slapHp.process(m))
        slapFast = follow(slapFast, abs(slap), fAtk, fRel)
        slapSlow = follow(slapSlow, abs(slap), sAtk, sRel)
        slapG = follow(slapG, 1.0 + slapMax * punch(slapFast, slapSlow), fAtk, sAtk)
        val thud = thudLp2.process(thudLp.process(thudHp.process(m)))
        thudFast = follow(thudFast, abs(thud), c3, fRel)
        thudSlow = follow(thudSlow, abs(thud), sAtk, sRel)
        thudG = follow(thudG, 1.0 + thudMax * punch(thudFast, thudSlow), c3, sAtk)

        m = m * comp + (breathG - 1.0) * hb + (slapG - 1.0) * slap + (thudG - 1.0) * thud

        // chống chói chữ s
        val ess = essHp.process(m)
        essEnv = follow(essEnv, abs(ess), eAtk, eRel)
        if (essEnv > 0.07) m -= ess * (1.0 - max(0.6, 0.07 / essEnv))

        val wl = (m + s) * makeup
        val wr = (m - s) * makeup

        // limiter nhìn trước: hạ gain trước khi đỉnh đi ra khỏi bộ đệm trễ
        val peak = max(abs(wl), abs(wr))
        val need = if (peak > ceil) ceil / peak else 1.0
        if (need <= holdG) { holdG = need; hold = look }
        else if (hold > 0) hold--
        else holdG = need
        limG += (holdG - limG) * (if (holdG < limG) limDown else limUp)
        val yl = dl[pos]
        val yr = dr[pos]
        dl[pos] = wl
        dr[pos] = wr
        pos = if (pos + 1 == look) 0 else pos + 1
        outL = (yl * limG).coerceIn(-ceil, ceil).toFloat()
        outR = if (channels >= 2) (yr * limG).coerceIn(-ceil, ceil).toFloat() else outL
    }

    private val c3 = c(4.0)

    private fun punch(fast: Double, slow: Double): Double {
        val x = ((fast / (slow + 0.004) - 1.25) / 1.0).coerceIn(0.0, 1.0)
        return x * x * (3.0 - 2.0 * x)
    }
}
