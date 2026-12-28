package io.aadhi.device

import android.app.PendingIntent
import android.app.admin.DevicePolicyManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.util.Log
import io.aadhi.core.HttpBackend
import java.io.File

/** Installs new versions from the platform without anyone at the device. Only a dedicated device may do this. */
class Updater(private val context: Context) {
    private val dedicated get() = context.getSystemService(DevicePolicyManager::class.java).isDeviceOwnerApp(context.packageName)

    /** Blocks. Call only when nobody is using the device, because installing restarts the app. */
    fun run(platform: HttpBackend, battery: Battery?, stillIdle: () -> Boolean) {
        if (!dedicated || battery?.let { it.charging || it.percent > 50 } == false) return
        val release = platform.update(BuildConfig.VERSION_CODE) ?: return
        val file = File(context.cacheDir, "update.apk")
        try {
            platform.download(release, file)
            if (!isOurs(file, release.versionCode)) return Unit.also { Log.e(TAG, "The update is not a newer Aadhi app signed with the same key") }
            if (stillIdle()) install(file)
        } finally { file.delete() }
    }

    /** Android checks the signature again while installing. */
    private fun isOurs(file: File, versionCode: Int): Boolean {
        val packages = context.packageManager
        val found = packages.getPackageArchiveInfo(file.path, PackageManager.GET_SIGNING_CERTIFICATES) ?: return false
        val current = packages.getPackageInfo(context.packageName, PackageManager.GET_SIGNING_CERTIFICATES)
        return found.packageName == context.packageName && found.longVersionCode == versionCode.toLong() &&
            found.longVersionCode > current.longVersionCode && signers(found).isNotEmpty() && signers(found) == signers(current)
    }

    private fun signers(info: PackageInfo) = info.signingInfo?.apkContentsSigners.orEmpty().map { it.toCharsString() }.toSet()

    private fun install(file: File) {
        val installer = context.packageManager.packageInstaller
        val id = installer.createSession(PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
            .apply { setAppPackageName(context.packageName) })
        installer.openSession(id).use { session ->
            session.openWrite("aadhi", 0, file.length()).use { out -> file.inputStream().use { it.copyTo(out) }; session.fsync(out) }
            // Android writes the outcome into this intent, so it has to be changeable. It can only reach our own receiver.
            session.commit(PendingIntent.getBroadcast(context, id, Intent(context, UpdateReceiver::class.java),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE).intentSender)
        }
    }

    companion object { const val TAG = "Aadhi" }
}

/** Success needs nothing: Android restarts the app. */
class UpdateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        if (status != PackageInstaller.STATUS_SUCCESS) Log.e(Updater.TAG, "Update failed: ${intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)}")
    }
}
