package com.tuong.cdnmini.pico

import android.content.Context
import android.content.SharedPreferences

fun subFrac(i: Int): Float = listOf(0.05f, 0.06f, 0.075f)[i.coerceIn(0, 2)]

class Store(ctx: Context) {
    val context: Context = ctx.applicationContext
    private val sp: SharedPreferences = ctx.getSharedPreferences("pico", Context.MODE_PRIVATE)

    var subBold: Boolean
        get() = sp.getBoolean("subBold", true)
        set(v) { sp.edit().putBoolean("subBold", v).apply() }

    var subSize: Int
        get() = sp.getInt("subSize", 1)
        set(v) { sp.edit().putInt("subSize", v).apply() }

    var subBottom: Float
        get() = sp.getFloat("subBottom", 0.10f)
        set(v) { sp.edit().putFloat("subBottom", v).apply() }

    var speed: Float
        get() = sp.getFloat("speed", 1f)
        set(v) { sp.edit().putFloat("speed", v).apply() }

    var doubleTap: Boolean
        get() = sp.getBoolean("doubleTap", true)
        set(v) { sp.edit().putBoolean("doubleTap", v).apply() }

    /** 0 = vừa khung, 1 = lấp màn hình, 2 = giãn */
    var resize: Int
        get() = sp.getInt("resize", 0)
        set(v) { sp.edit().putInt("resize", v).apply() }

    // Audio Enhancement
    /** Đã hỏi bật Audio Enhancement một lần chưa. */
    var fxAsked: Boolean
        get() = sp.getBoolean("fxAsked", false)
        set(v) { sp.edit().putBoolean("fxAsked", v).apply() }
    var fxMaster: Boolean
        get() = sp.getBoolean("fxMaster", false)
        set(v) { sp.edit().putBoolean("fxMaster", v).apply() }
    var fxDialogue: Boolean
        get() = sp.getBoolean("fxDialogue", true)
        set(v) { sp.edit().putBoolean("fxDialogue", v).apply() }
    var fxAmbient: Boolean
        get() = sp.getBoolean("fxAmbient", true)
        set(v) { sp.edit().putBoolean("fxAmbient", v).apply() }
    var fxSpatial: Boolean
        get() = sp.getBoolean("fxSpatial", true)
        set(v) { sp.edit().putBoolean("fxSpatial", v).apply() }
    var fxExtreme: Boolean
        get() = sp.getBoolean("fxExtreme", false)
        set(v) { sp.edit().putBoolean("fxExtreme", v).apply() }
    var fxProfile: Int
        get() = sp.getInt("fxProfile", 0)
        set(v) { sp.edit().putInt("fxProfile", v).apply() }
    var fxBreath: Float
        get() = sp.getFloat("fxBreath", 0.7f)
        set(v) { sp.edit().putFloat("fxBreath", v).apply() }
    var fxImpact: Float
        get() = sp.getFloat("fxImpact", 0.7f)
        set(v) { sp.edit().putFloat("fxImpact", v).apply() }
    var fxClose: CloseTune
        get() = CloseTune(
            sp.getFloat("closeTarget", -15f).toDouble(), sp.getFloat("closeMax", 14f).toDouble(),
            sp.getFloat("closeWarm", 3f).toDouble(), sp.getFloat("closeClear", 3f).toDouble(),
            sp.getFloat("closeNarrow", 0.5f).toDouble(), sp.getInt("closeDeEss", 1),
        )
        set(v) {
            sp.edit().putFloat("closeTarget", v.targetDb.toFloat()).putFloat("closeMax", v.maxBoostDb.toFloat())
                .putFloat("closeWarm", v.warmthDb.toFloat()).putFloat("closeClear", v.clarityDb.toFloat())
                .putFloat("closeNarrow", v.narrow.toFloat()).putInt("closeDeEss", v.deEss).apply()
        }
    var fxLevel: Int
        get() = sp.getInt("fxLevel", 1)
        set(v) { sp.edit().putInt("fxLevel", v).apply() }

    // Pico Options
    var poMaster: Boolean
        get() = sp.getBoolean("poMaster", false)
        set(v) { sp.edit().putBoolean("poMaster", v).apply() }
    var poMix: Float
        get() = sp.getFloat("poMix", 0.5f)
        set(v) { sp.edit().putFloat("poMix", v).apply() }
    var poVoice: Float
        get() = sp.getFloat("poVoice", 0.5f)
        set(v) { sp.edit().putFloat("poVoice", v).apply() }
    var poWhisper: Float
        get() = sp.getFloat("poWhisper", 0.5f)
        set(v) { sp.edit().putFloat("poWhisper", v).apply() }
    var poImpact: Float
        get() = sp.getFloat("poImpact", 0.5f)
        set(v) { sp.edit().putFloat("poImpact", v).apply() }
    var poNear: Float
        get() = sp.getFloat("poNear", 0.5f)
        set(v) { sp.edit().putFloat("poNear", v).apply() }
    var poSafety: Int
        get() = sp.getInt("poSafety", 1)
        set(v) { sp.edit().putInt("poSafety", v).apply() }

    // Tùy biến sâu Audio Enhancement
    var fxTune: String
        get() = sp.getString("fxTune", "") ?: ""
        set(v) { sp.edit().putString("fxTune", v).apply() }
    fun fxBackup(key: String): String? = sp.getString("fxBk:$key", null)
    fun setFxBackup(key: String, json: String) {
        sp.edit().putString("fxBk:$key", json).putLong("fxBkT:$key", System.currentTimeMillis()).apply()
    }
    fun fxBackupTime(key: String): Long = sp.getLong("fxBkT:$key", 0L)
}
