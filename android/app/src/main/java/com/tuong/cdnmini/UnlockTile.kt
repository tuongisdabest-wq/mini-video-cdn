package com.tuong.cdnmini

import android.app.PendingIntent
import android.content.Intent
import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService

/** Ô cài đặt nhanh "Máy tính": bấm để mở 0001, bấm lần nữa để khoá. Chỉ tác dụng khi app đang hiện, không tự mở app. */
class UnlockTile : TileService() {
    override fun onStartListening() {
        qsTile?.apply { state = Tile.STATE_INACTIVE; updateTile() }
    }

    @Suppress("DEPRECATION", "StartActivityAndCollapseDeprecated")
    override fun onClick() {
        if (isLocked || !Lock.visible) return
        if (Lock.open) Lock.close() else Lock.unlocking = true
        // app đang hiện nên lệnh này chỉ để đóng bảng cài đặt nhanh
        val i = Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        if (Build.VERSION.SDK_INT >= 34) startActivityAndCollapse(PendingIntent.getActivity(this, 0, i, PendingIntent.FLAG_IMMUTABLE))
        else startActivityAndCollapse(i)
    }
}
