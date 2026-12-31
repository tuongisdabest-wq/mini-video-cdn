import re, os
B='android/app/src/main/java/com/tuong/cdnmini/'
def sub(f,a,b,n=1):
    s=open(f).read(); assert s.count(a)==n,(f,a,s.count(a)); open(f,'w').write(s.replace(a,b))
f=B+'Lock.kt'; s=open(f).read()
a=s.index('    /*\n     * Theo dõi'); z=s.index('/** Đang mở khóa thì')
s=s[:a]+'''    /* Ô cài đặt nhanh đặt cờ trong bộ nhớ (cùng tiến trình): app khác không giả được như khi dùng Intent extra. */
    private var askedAt = 0L
    fun request() { askedAt = android.os.SystemClock.elapsedRealtime() }
    fun consume() {
        if (askedAt != 0L && android.os.SystemClock.elapsedRealtime() - askedAt < 10_000 && !open) unlocking = true
        askedAt = 0L
    }
}

'''+s[z:]
for x in ['import android.content.Context\n','import android.database.ContentObserver\n','import android.os.Handler\n','import android.os.Looper\n','import android.provider.Settings\n']: s=s.replace(x,'')
s=s.replace('Chỉ hiện khi Bluetooth vừa được BẬT trong lúc app đang hiện.','Chỉ hiện khi bấm ô cài đặt nhanh "Đồng bộ".')
open(f,'w').write(s)
open(B+'UnlockTile.kt','w').write('''package com.tuong.cdnmini

import android.app.PendingIntent
import android.content.Intent
import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService

/** Ô cài đặt nhanh: mở app và mở khoá. Máy đang khoá màn hình thì bắt mở khoá máy trước. */
class UnlockTile : TileService() {
    override fun onStartListening() {
        qsTile?.apply { state = Tile.STATE_INACTIVE; updateTile() }
    }

    override fun onClick() {
        if (isLocked) unlockAndRun { go() } else go()
    }

    @Suppress("DEPRECATION", "StartActivityAndCollapseDeprecated")
    private fun go() {
        Lock.request()
        val i = Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        if (Build.VERSION.SDK_INT >= 34) startActivityAndCollapse(PendingIntent.getActivity(this, 0, i, PendingIntent.FLAG_IMMUTABLE))
        else startActivityAndCollapse(i)
    }
}
''')
f=B+'MainActivity.kt'
sub(f,'        Lock.unwatch(this)\n','')
sub(f,'        Lock.watch(this)\n','')
sub(f,'    private var inPip by','    override fun onResume() {\n        super.onResume()\n        Lock.consume()\n    }\n\n    private var inPip by')
mask="M12,1L21.2,4.8 20,15.5 12,23 4,15.5 2.8,4.8ZM11.4,3h1.2v5.4l-0.6,1.3 -0.6,-1.3ZM5.1,9.4L10.7,11.3 9.6,14 5.6,12.5ZM18.9,9.4L13.3,11.3 14.4,14 18.4,12.5ZM9.4,17.3h5.2L12,20Z"
os.makedirs('android/app/src/main/res/drawable',exist_ok=True)
open('android/app/src/main/res/drawable/ic_tile_mask.xml','w').write(f'''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="24dp" android:height="24dp" android:viewportWidth="24" android:viewportHeight="24">
    <path android:fillColor="#FFFFFFFF" android:fillType="evenOdd" android:pathData="{mask}" />
</vector>
''')
sub('android/app/src/main/AndroidManifest.xml','        <service android:name=".WatchService"','''        <service android:name=".UnlockTile" android:exported="true" android:label="Đồng bộ" android:icon="@drawable/ic_tile_mask"
            android:permission="android.permission.BIND_QUICK_SETTINGS_TILE">
            <intent-filter>
                <action android:name="android.service.quicksettings.action.QS_TILE" />
            </intent-filter>
        </service>
        <service android:name=".WatchService"''')
f=B+'Unlock.kt'
sub(f,'"Bluetooth", right = 1','"Đồng bộ", right = 1')
sub(f,'"Phát hiện Bluetooth"','"Đang kết nối…"')
sub(f,'/** "Bluetooth phá khoá": đảo nở ra, logo Bluetooth','/** "Mặt nạ phá khoá": đảo nở ra, mặt nạ')
sub(f,'Offset(bx - 22, y)','Offset(bx - 50, y)')
s=open(f).read()
s,n=re.subn(r'            translate\(bx - 28, 84f\).*\n',f'''            drawCircle(Color(0xFF4A6CFF), 34f, Offset(bx - 12, 112f))
            translate(bx - 38.4f, 85.6f) {{ scale(2.2f, 2.2f, Offset.Zero) {{ drawPath(path("{mask}").apply {{ fillType = PathFillType.EvenOdd }}, Color.White) }} }}
''',s); assert n==1
s=s.replace('import androidx.compose.ui.graphics.Path\n','import androidx.compose.ui.graphics.Path\nimport androidx.compose.ui.graphics.PathFillType\n')
open(f,'w').write(s)
f=B+'pico/NetCache.kt'
sub(f,'            loadOpts(ctx)\n\n','''            loadOpts(ctx)
            // 0001 dưới 20 phút: tải sẵn cả phim
            fun short() = fast && player.duration in 1 until 20 * 60_000L

''')
sub(f,'waited < 6_000 && manual == applied','waited < 6_000 && manual == applied && !(short() && waited >= 2_000)')
sub(f,'val end = if (whole)','val all = short()\n                    val end = if (whole || all)')
sub(f,'if (paused) {\n                        if','if (all) {\n                        paused = false\n                    } else if (paused) {\n                        if')
sub(f,'d.idx < posIdx || d.idx > lastIdx','!all && (d.idx < posIdx || d.idx > lastIdx)')
sub(f,'lastIdx >= firstIdx && limit','(all || lastIdx >= firstIdx) && limit')
sub(f,'val slots = (if (now - seekAt < 6_000 && buffered < 15_000) 1 else 2) - active.size','''val max = if (all) {
                            if (now - seekAt < 3_000 && buffered < 4_000) 2 else 5
                        } else if (now - seekAt < 6_000 && buffered < 15_000) 1 else 2
                        // trước hết từ chỗ đang xem tới cuối; tải cả phim thì sau đó lùi dần về đầu
                        val order = (firstIdx..lastIdx).toList() + if (all) (firstIdx - 1 downTo 0).toList() else emptyList()''')
s=open(f).read()
end='                    delay(500)\n                }\n            } finally'
a=s.index('                        var left = slots'); z=s.index(end)
s=s[:a]+'''                        var left = max - active.size
                        for (i in order) {
                            if (left <= 0) break
                            val s = segs[i]
                            val failed = failAt[s.url]?.let { now - it < 5_000 } == true
                            if (s.url !in done && s.url !in active && !failed) {
                                if (full(cache, s.url)) {
                                    done.add(s.url)
                                } else {
                                    begin(i, s)
                                    left--
                                }
                            }
                        }
                    }
                    delay(if (all) 100 else 500)
                }
            } finally'''+s[z+len(end):]
s=s.replace(' * - Tối đa 2 luồng;',' * - 0001 dưới 20 phút: tải cả phim ngay, 5 luồng, không tạm dừng.\n     * - Tối đa 2 luồng;')
open(f,'w').write(s)
sub('android/app/build.gradle.kts','versionCode = 28; versionName = "1.18"','versionCode = 29; versionName = "1.19"')
