package io.aadhi.device

import android.Manifest
import android.app.Activity
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Intent
import android.content.IntentFilter
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat

/** On a dedicated device, makes Aadhi the home screen and blocks everything else. */
object Kiosk {
    fun isDedicated(activity: Activity) =
        activity.getSystemService(DevicePolicyManager::class.java).isDeviceOwnerApp(activity.packageName)

    /** Does nothing on an ordinary phone or tablet, where Aadhi is not the device owner. */
    fun apply(activity: Activity) {
        if (!isDedicated(activity)) return
        val policy = activity.getSystemService(DevicePolicyManager::class.java)
        val admin = ComponentName(activity, DeviceOwnerReceiver::class.java)
        policy.setLockTaskPackages(admin, arrayOf(activity.packageName))
        policy.addPersistentPreferredActivity(admin,
            IntentFilter(Intent.ACTION_MAIN).apply {
                addCategory(Intent.CATEGORY_HOME)
                addCategory(Intent.CATEGORY_DEFAULT)
            },
            ComponentName(activity, MainActivity::class.java))
        policy.setKeyguardDisabled(admin, true)
        // The owner agreed to these by setting up a dedicated device, and nobody at a desk could answer the prompts.
        for (permission in listOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS)) {
            policy.setPermissionGrantState(admin, activity.packageName, permission, DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED)
        }
        // Large screens show a bar with other apps on it, even though the lock stops them from opening.
        WindowCompat.getInsetsController(activity.window, activity.window.decorView).run {
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            hide(WindowInsetsCompat.Type.systemBars())
        }
        activity.startLockTask()
    }
}
