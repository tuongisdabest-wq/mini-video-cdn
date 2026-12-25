package com.tuong.cdnmini

import android.content.Context

/** Vị trí đang xem, chỉ lưu trên máy này. */
data class Seen(val position: Long, val length: Long, val at: Long) {
    val part get() = if (length > 0) (position.toFloat() / length).coerceIn(0f, 1f) else 0f
    val finished get() = part > .95f
    val started get() = position > 15_000 && !finished
}

class Watch(context: Context) {
    private val prefs = context.getSharedPreferences("watch", Context.MODE_PRIVATE)

    fun get(id: String): Seen? = prefs.getString(id, null)?.split(',')?.mapNotNull { it.toLongOrNull() }
        ?.takeIf { it.size == 3 }?.let { Seen(it[0], it[1], it[2]) }

    fun save(id: String, position: Long, length: Long) {
        if (id.isNotEmpty() && length > 0) prefs.edit().putString(id, "$position,$length,${System.currentTimeMillis()}").apply()
    }

    /** Tập nên phát tiếp trong một bộ: tập đang xem dở gần nhất, không thì tập sau tập vừa xem xong. */
    fun next(episodes: List<Film>): Film {
        val last = episodes.mapNotNull { f -> get(f.id)?.let { f to it } }.maxByOrNull { it.second.at } ?: return episodes.first()
        if (!last.second.finished) return last.first
        return episodes.getOrNull(episodes.indexOf(last.first) + 1) ?: episodes.first()
    }
}
