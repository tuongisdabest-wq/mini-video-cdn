package com.tuong.cdnmini

import android.content.Intent
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import java.net.URI

/** Nhận link YouTube được chia sẻ từ app khác và gửi tải luôn (phim lẻ, tên theo video, tối đa 1080p). */
class ShareActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // tạo lại hoặc mở từ danh sách gần đây thì không gửi lần nữa
        if (savedInstanceState != null || intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY != 0) return finish()
        val text = intent.getStringExtra(Intent.EXTRA_TEXT).orEmpty()
        val link = Regex("https?://\\S+").findAll(text).map { it.value }.firstOrNull(::isYouTube)
            ?: return done("Chỉ tự tải link YouTube")
        val api = Api(applicationContext)
        if (api.cookie.isEmpty()) return done("Hãy mở minicdn và đăng nhập trước")
        Toast.makeText(applicationContext, "Đang gửi tải…", Toast.LENGTH_SHORT).show()
        lifecycleScope.launch {
            val message = try {
                api.post("/api/movies", obj(
                    "type" to "single", "category" to "normal", "mode" to "auto", "codec" to "h264",
                    "on_reencode" to "auto", "links" to arr(listOf(link)),
                ))
                "Đã thêm vào hàng đợi"
            } catch (e: CancellationException) {
                throw e
            } catch (e: Unauthorized) {
                "Phiên đăng nhập hết hạn, hãy mở minicdn đăng nhập lại"
            } catch (e: Exception) {
                e.message ?: "Không gửi được"
            }
            done(message)
        }
    }

    private fun done(message: String) {
        Toast.makeText(applicationContext, message, Toast.LENGTH_LONG).show()
        finish()
    }

    private fun isYouTube(u: String): Boolean {
        val h = runCatching { URI(u).host }.getOrNull()?.lowercase() ?: return false
        return h == "youtu.be" || h == "youtube.com" || h.endsWith(".youtube.com")
    }
}
