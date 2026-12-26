package com.tuong.cdnmini

import java.net.URI
import java.text.Normalizer

/* ---------- link dán vào ---------- */

data class Links(val list: List<String>, val duplicates: Int)

private fun driveId(u: String): String = runCatching {
    val x = URI(u)
    if (x.host !in listOf("drive.google.com", "docs.google.com")) return ""
    Regex("/d/([\\w-]{10,})").find(x.path ?: "")?.groupValues?.get(1)
        ?: Regex("(?:^|&)id=([\\w-]+)").find(x.query ?: "")?.groupValues?.get(1) ?: ""
}.getOrDefault("")

fun parseLinks(text: String): Links {
    val found = Regex("magnet:\\?(?:(?!magnet:\\?)\\S)+|https?://.+?(?=https?://|\\s|$)", setOf(RegexOption.IGNORE_CASE, RegexOption.MULTILINE))
        .findAll(text).map { it.value }.toList()
    val seen = HashSet<String>()
    val list = ArrayList<String>()
    var dup = 0
    for (raw in found) {
        val magnet = raw.startsWith("magnet:", true)
        val u = if (magnet) raw else raw.trimEnd('.', ',', ';', ')')
        val hash = Regex("btih:([a-z0-9]+)", RegexOption.IGNORE_CASE).find(u)?.groupValues?.get(1)?.lowercase()
        val key = if (magnet && hash != null) "btih:$hash" else driveId(u).ifEmpty { u }
        if (seen.add(key)) list.add(u) else dup++
    }
    return Links(list, dup)
}

fun validLink(u: String): Boolean {
    if (u.startsWith("magnet:", true))
        return Regex("magnet:\\?xt=urn:btih:([a-f0-9]{40}|[a-z2-7]{32})(&\\S*)?", RegexOption.IGNORE_CASE).matches(u)
    return runCatching {
        val x = URI(u)
        x.scheme in listOf("http", "https") && x.userInfo == null && x.path?.contains("/folders/") != true
    }.getOrDefault(u.startsWith("http"))
}

fun sourceOf(u: String): String {
    if (u.startsWith("magnet:", true)) return "Magnet"
    val x = runCatching { URI(u) }.getOrNull()
    val h = x?.host ?: ""
    return when {
        h == "drive.google.com" || h == "docs.google.com" -> "Drive"
        Regex("(^|\\.)(mypikpak\\.(com|net)|pikpak\\.me)$").containsMatchIn(h) -> "PikPak"
        h == "yadi.sk" || Regex("^disk\\.(360\\.)?yandex\\.").containsMatchIn(h) -> "Yandex Disk"
        x?.path?.endsWith(".m3u8", true) == true -> "M3U8"
        else -> "Link trực tiếp"
    }
}

/* ---------- file trong torrent ---------- */

data class TFile(val i: Int, val path: String, val size: Long, val video: Boolean) {
    val isSub get() = Regex("\\.(srt|vtt|ass|ssa)$", RegexOption.IGNORE_CASE).containsMatchIn(path)
}

data class Ep(val season: Int, val episode: Int)

private fun rx(p: String) = Regex(p, RegexOption.IGNORE_CASE)

fun episodeNumber(text: String): Ep {
    val t = Normalizer.normalize(text, Normalizer.Form.NFC)
        .replace(rx("\\[(\\d{1,3})(?:v\\d)?]"), " $1 ").replace(Regex("\\[[^\\]]*]|\\([^)]*\\)"), " ").trim()
    rx("(?<![a-z])s(\\d{1,2})[ ._-]*ep?(\\d{1,4})(?!\\d)").find(t)?.let { return Ep(it.groupValues[1].toInt(), it.groupValues[2].toInt()) }
    val sm = rx("(?<![a-z])(?:season|mùa|phần|s)[ ._-]*(\\d{1,2})(?![\\da-z])").find(t)
    val r = if (sm != null) t.replace(sm.value, " ").trim() else t
    val m = rx("(?<![a-zà-ỹ])(?:tập|tap|episode|ep)[ ._#-]*(\\d{1,4})(?!\\d)").find(r)
        ?: rx("(?:^|[ _#-]|\\.)(\\d{1,3})(?:v\\d)?(?=$|[ ._-]+(?:\\d{3,4}p|web|bd|bluray|hdtv|x26|h\\.?26|hevc|aac|10bit))").find(r)
        ?: rx(" - (\\d{1,3})(?:v\\d)?(?!\\d)").find(r)
    return Ep(sm?.groupValues?.get(1)?.toInt() ?: 0, m?.groupValues?.get(1)?.toInt() ?: 0)
}

private fun stripExt(name: String) = name.replace(Regex("\\.[^.]+$"), "")
fun fileName(path: String) = stripExt(path.substringAfterLast('/')).replace(Regex("[._]+"), " ")
private fun stem(path: String) = stripExt(path.substringAfterLast('/')).lowercase()

fun pathEpisode(path: String): Ep {
    val parts = path.split('/')
    val n = episodeNumber(stripExt(parts.last()))
    var s = n.season
    for (d in parts.dropLast(1).reversed()) if (s == 0) s = episodeNumber(d).season
    return Ep(if (s == 0) 1 else s, n.episode)
}

/* Chỉ giữ phụ đề tiếng Việt/Anh, theo quy tắc của dashboard web. */
private val noise = "sdh cc forced full sub subs subtitle subtitles default srt ass ssa vtt".split(" ").toSet()
private fun words(t: String) = Normalizer.normalize(t, Normalizer.Form.NFC).lowercase().split(Regex("[^a-zà-ỹ]+")).filter { it.isNotEmpty() }

private fun langOf(text: String, two: Boolean): String? {
    val w = words(text).dropLastWhile { it in noise }
    val x = w.lastOrNull() ?: return null
    return when {
        x == "vi" || x == "en" -> if (two) x else null
        x in listOf("vie", "viet", "vietnamese", "vietsub", "việt") -> "vi"
        x in listOf("eng", "english", "engsub") -> "en"
        else -> null
    }
}

fun subLanguage(path: String): String? {
    val parts = path.split('/')
    val s = stripExt(parts.last())
    val two = Regex("(?:^|[._-])(vi|en)(?:[._-](?:sdh|cc|forced|full|sub|subs|default))*$").containsMatchIn(s.lowercase())
    return langOf(s, two) ?: if (parts.size > 1 && words(parts[parts.size - 2]).size == 1) langOf(parts[parts.size - 2], true) else null
}

/** Ghép sub Việt/Anh vào từng video; sub tiếng Việt đứng trước. */
fun pairSubs(files: List<TFile>, episodes: Map<Int, Ep>): Map<Int, List<TFile>> {
    val videos = files.filter { it.video }
    val out = videos.associate { it.i to mutableListOf<TFile>() }
    val lang = files.filter { it.isSub }.mapNotNull { f -> subLanguage(f.path)?.let { f to it } }.toMap()
    for (f in lang.keys) {
        val parts = f.path.split('/')
        val names = listOf(stem(f.path)) + parts.dropLast(1).map { it.lowercase() }
        var hit = if (videos.size == 1) videos[0] else videos.filter { v ->
            val s = stem(v.path)
            names.any { n -> n == s || (n.startsWith(s) && Regex("^[ ._\\-\\[(].*").matches(n.substring(s.length))) }
        }.maxByOrNull { stem(it.path).length }
        if (hit == null) {
            var k = episodeNumber(stem(f.path))
            if (k.episode == 0 && parts.size > 1) k = episodeNumber(parts[parts.size - 2])
            if (k.episode > 0) hit = videos.filter { v ->
                val x = episodes[v.i]
                x != null && x.episode == k.episode && (k.season == 0 || x.season == k.season)
            }.singleOrNull()
        }
        hit?.let { out.getValue(it.i).add(f) }
    }
    return out.mapValues { (_, l) -> l.sortedBy { if (lang[it] == "vi") 0 else 1 } }
}

/* ---------- tên file rác -> tên phim để tìm TMDB ---------- */

data class CleanName(val name: String, val year: String)

private val videoExt = rx("\\.(mkv|mp4|m4v|mov|avi|webm|ts|m2ts|wmv|flv)$")
private val junkTag = rx("(?<![\\p{L}\\d])(2160p|1440p|1080p|720p|480p|4k|uhd|web[ -]?dl|web[ -]?rip|blu[ -]?ray|bd[ -]?rip|br[ -]?rip|hd[ -]?rip|hdtv|dvd[ -]?rip|remux|x26[45]|h ?26[45]|hevc|10bit|ddp?\\+? ?\\d|aac\\d?|dts|atmos|hdr10?|vietsub|thuyết minh|thuyet minh|amzn|nf web)(?![\\p{L}\\d])")
private val episodeTag = rx("(?<![\\p{L}\\d])(s\\d{1,2}([ ]?e\\d{1,4})?|season ?\\d{1,2}|mùa ?\\d{1,2}|phần ?\\d{1,2}|tập ?\\d{1,4}|ep(isode)? ?\\d{1,4})(?![\\p{L}\\d])")

/** "The.Great.Flood.2025.1080p.NF.WEB-DL.mkv" -> ("The Great Flood", "2025") */
fun cleanName(raw: String): CleanName {
    var t = Normalizer.normalize(raw, Normalizer.Form.NFC).trim().replace(videoExt, "")
        .replace(Regex("\\[[^\\]]*]"), " ").replace(Regex("[._]+"), " ").replace(Regex("\\s+"), " ").trim()
    for (tag in listOf(junkTag, episodeTag)) tag.find(t)?.takeIf { it.range.first > 0 }?.let { t = t.substring(0, it.range.first).trim() }
    var year = ""
    val latest = java.time.LocalDate.now().year + 1
    Regex("(?<!\\d)(19\\d\\d|20\\d\\d)(?!\\d)").findAll(t).lastOrNull { it.range.first > 0 && it.value.toInt() <= latest }?.let {
        year = it.value
        t = t.substring(0, it.range.first)
    }
    t = t.trim().trimEnd('(', '-', '–', ' ', ':').trim()
    return CleanName(t.ifEmpty { raw.trim() }, year)
}

/** Tên để hiện: chỉ đổi khi đúng là tên file rác. */
fun displayName(raw: String): String =
    if (junkTag.containsMatchIn(raw.replace(Regex("[._]+"), " "))) cleanName(raw).name else raw

/** Thêm link vừa dán vào danh sách, mỗi link một dòng. Trả về (danh sách mới, số link trùng đã bỏ). */
fun appendLinks(old: String, more: String): Pair<String, Int> {
    val added = parseLinks(more)
    if (added.list.isEmpty()) return old to 0
    val all = parseLinks((parseLinks(old).list + added.list).joinToString("\n"))
    return all.list.joinToString("\n") to (all.duplicates + added.duplicates)
}
