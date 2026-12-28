package io.aadhi.device

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager

data class Battery(val percent: Int, val charging: Boolean) {
    val low get() = percent <= 20 && !charging

    companion object {
        /** Null on a device that has no battery. */
        fun read(context: Context): Battery? {
            val now = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) ?: return null
            val level = now.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
            val full = now.getIntExtra(BatteryManager.EXTRA_SCALE, 0)
            if (!now.getBooleanExtra(BatteryManager.EXTRA_PRESENT, true) || level < 0 || full <= 0) return null
            return Battery(level * 100 / full, now.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0)
        }
    }
}
