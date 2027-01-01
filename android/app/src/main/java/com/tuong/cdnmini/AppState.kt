package com.tuong.cdnmini

import androidx.compose.runtime.*
import androidx.compose.runtime.snapshots.SnapshotStateList
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import org.json.JSONObject

sealed interface Screen {
    data object Sites : Screen
    data class Detail(val id: String) : Screen
    data class Manage(val site: Int = 0) : Screen
    data object Server : Screen
    data object Tools : Screen
    data class Play(val id: String) : Screen
    data object Add : Screen
    data class JobDetail(val id: Long) : Screen
    data class Subs(val id: String) : Screen
    data class Translate(val id: String) : Screen
    data class Review(val id: String) : Screen
    data class ZipSubs(val groupId: String) : Screen
    data object HiddenHistory : Screen
    data object Settings : Screen
    data object Speed : Screen
    data object Lab : Screen
}

/** Dữ liệu dùng chung và các thao tác của toàn ứng dụng. */
class AppState(val api: Api, val scope: CoroutineScope, private val onLogout: () -> Unit) {
    var films by mutableStateOf<List<Film>>(emptyList())
    var sites by mutableStateOf<List<Site>>(emptyList())
    var jobs by mutableStateOf<List<Job>>(emptyList())
    var accounts by mutableStateOf<List<PikPak>>(emptyList())
    var drafts by mutableStateOf<Map<String, Boolean>>(emptyMap())
    var progress by mutableStateOf<Map<String, JSONObject>>(emptyMap())
    var loaded by mutableStateOf(false)
    var error by mutableStateOf("")
    var message by mutableStateOf("")
    var busy by mutableStateOf(false)
    // 0001 là một "app" riêng: ngăn xếp màn và tab của nó tách hẳn, app chính giữ nguyên chỗ đang đứng
    private var mainTab by mutableIntStateOf(0)
    private var vaultTab by mutableIntStateOf(0)
    private val mainStack = mutableStateListOf<Screen>()
    private val vaultStack = mutableStateListOf<Screen>()
    var tab: Int
        get() = if (Lock.open) vaultTab else mainTab
        set(v) { if (Lock.open) vaultTab = v else mainTab = v }
    val stack: SnapshotStateList<Screen> get() = if (Lock.open) vaultStack else mainStack
    fun clearVault() { vaultStack.clear(); vaultTab = 0 }
    var filmFilter by mutableStateOf("")
    val progressAt = mutableStateMapOf<String, Long>()   // lúc nhận số gần nhất của mỗi video

    init {   // hiện ngay bản đã lưu, lát sau dữ liệu mới đè lên
        Cache.read("library")?.let { films = parseLibrary(it); loaded = films.isNotEmpty() }
        Cache.read("sites")?.let { sites = parseSites(it) }
    }

    private fun parseLibrary(o: JSONObject) = o.optJSONObject("videos").entries().map { (id, v) -> parseFilm(id, v) }.sortedByDescending { it.addedAt }
    private fun parseSites(o: JSONObject) = o.optJSONArray("sites").objects().map(::parseSite).sortedByDescending { s -> s.site }

    fun applyProgress(next: Map<String, JSONObject>) {
        val changed = next.filter { (id, p) -> progress[id]?.toString() != p.toString() }
        if (changed.isEmpty()) return
        changed.keys.forEach { progressAt[it] = System.currentTimeMillis() }
        progress = progress + changed
    }
    var serverFocus by mutableStateOf("")       // phim được mở thẳng hộp thoại ở màn Server app

    /** Job của phim 0001: chỉ hiện trong mục 0001, không thông báo. */
    // dựng sẵn một lần cho mỗi lần thư viện đổi, không dò cả kho cho từng job
    private val secretNames by derivedStateOf {
        films.filter { it.category == "sensitive" }.flatMapTo(HashSet()) { listOf(it.id, it.title) }
    }
    fun hidden(job: Job) = job.secretId || job.videoId in secretNames || job.title in secretNames ||
        job.videoId in api.store.getStringSet("secret", emptySet()).orEmpty()

    fun secretFilm(id: String) = id in secretNames || id in api.store.getStringSet("secret", emptySet()).orEmpty()

    /** Màn hình này có lộ nội dung 0001 không. */
    fun secret(screen: Screen?) = when (screen) {
        Screen.HiddenHistory -> true
        is Screen.Detail -> secretFilm(screen.id)
        is Screen.Play -> secretFilm(screen.id)
        is Screen.Subs -> secretFilm(screen.id)
        is Screen.Translate -> secretFilm(screen.id)
        is Screen.Review -> secretFilm(screen.id)
        is Screen.ZipSubs -> films.any { it.group?.id == screen.groupId && it.category == "sensitive" }
        is Screen.JobDetail -> jobs.firstOrNull { it.id == screen.id }?.let(::hidden) ?: false
        else -> false
    }

    fun name(job: Job) = jobName(api.store, job)

    /** Lệnh vừa gửi mà GitHub chưa kịp liệt kê: mã video -> (loại job, giờ gửi). */
    val pending = mutableStateMapOf<String, Pair<String, Long>>()
    fun sent(id: String, kind: String) { pending[id] = kind to System.currentTimeMillis() / 1000 }

    private fun settlePending() {
        val now = System.currentTimeMillis() / 1000
        pending.entries.filter { (id, p) ->
            now - p.second > 600 || jobs.any { it.videoId == id && it.kind == p.first && recent(it.at, now - p.second + 120) }
        }.map { it.key }.forEach { pending.remove(it) }
    }

    private suspend fun checkResults() {
        jobs.filter { it.needsCheck && it.real.isEmpty() && recent(it.ended, 3 * 86400) }.take(6).forEach { job ->
            val checked = try { verify(api, job) } catch (e: CancellationException) { throw e } catch (e: Exception) { return@forEach }
            jobs = jobs.map { if (it.id == checked.id) checked else it }
        }
    }

    fun deleteFilms(ids: List<String>) = act("") {
        var count = 0
        try {
            ids.forEach { api.delete("/api/movies/$it"); sent(it, "delete"); count++ }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Unauthorized) {
            throw e
        } catch (e: Exception) {
            throw ApiError("Lỗi xóa: mới gửi được $count/${ids.size}. ${e.message ?: ""}")
        }
        message = "Đã gửi lệnh xóa ${ids.size} video, đang chờ server"
    }

    fun open(screen: Screen) { stack.add(screen) }
    fun back() { if (stack.isNotEmpty()) stack.removeAt(stack.lastIndex) else tab = 0 }
    fun logout() { api.logout(); Cache.clear(); onLogout() }

    fun film(job: Job) = films.firstOrNull { it.id == job.title || it.title == job.title || (job.videoId.isNotEmpty() && it.id == job.videoId) }

    suspend fun refresh() {
        try {
            coroutineScope {
                val library = async { runCatching { api.get("/api/library") } }
                val jobList = async { runCatching { api.getArray("/api/jobs") } }
                val siteList = async { runCatching { api.get("/api/sites") } }
                val pk = async { runCatching { api.get("/api/pikpak") } }
                val draftList = async { runCatching { draftIds(api) } }
                library.await().onSuccess { o ->
                    films = withContext(Dispatchers.Default) { parseLibrary(o).also { Cache.library(o) } }
                    loaded = true
                    rememberNames(api.store, films)
                }
                draftList.await().onSuccess { drafts = it }
                jobList.await().onSuccess { a -> jobs = withContext(Dispatchers.Default) { link(a.objects().map { parseJob(it).cached(api.store) }, drafts) } }
                siteList.await().onSuccess { sites = parseSites(it); Cache.write("sites", it) }
                pk.await().onSuccess { accounts = it.optJSONArray("accounts").objects().map { a -> PikPak(a.text("id"), a.text("label"), a.text("hint"), a.text("exp")) } }
                val results = listOf(library.await(), jobList.await(), siteList.await(), pk.await())
                results.firstNotNullOfOrNull { it.exceptionOrNull() as? Unauthorized }?.let { throw it }
                settlePending()
                checkResults()
                error = results.firstNotNullOfOrNull { it.exceptionOrNull() }?.let { if (it is CancellationException) throw it else it.message ?: "Không tải được" } ?: ""
            }
        } catch (e: Unauthorized) {
            logout()
        }
    }

    suspend fun refreshProgress() {
        val ids = jobs.filter { it.state == "run" }.map { it.videoId }.filter { it.isNotEmpty() }.take(40)
        if (ids.isEmpty()) return
        runCatching { api.get("/api/magnet/progress?ids=" + ids.joinToString(",")) }
            .onSuccess { applyProgress(it.entries().toMap()) }
    }

    /** Chạy một thao tác ghi, báo kết quả rồi tải lại. */
    fun act(done: String, block: suspend () -> Unit) {
        if (busy) { message = "Đang gửi lệnh trước, chờ một chút"; return }
        busy = true
        scope.launch {
            try {
                block()
                if (done.isNotEmpty()) message = done
                refresh()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Unauthorized) {
                logout()
            } catch (e: Exception) {
                message = e.message ?: "Không thực hiện được"
            } finally {
                busy = false
            }
        }
    }
}


fun CoroutineScope.launchProgress(state: AppState, next: Map<String, JSONObject>) { launch { state.applyProgress(next) } }
