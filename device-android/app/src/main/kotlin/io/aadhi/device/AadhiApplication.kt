package io.aadhi.device

import android.app.AlarmManager
import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import io.aadhi.core.AadhiBackend
import io.aadhi.core.AadhiJson
import io.aadhi.core.DemoBackend
import io.aadhi.core.DeviceCredentials
import io.aadhi.core.FileStore
import io.aadhi.core.HttpBackend
import io.aadhi.core.PinLock
import io.aadhi.core.ProfileStore
import io.aadhi.core.ReminderBook
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import java.io.File

class AadhiApplication : Application() {
    val store by lazy { FileStore(File(filesDir, "aadhi")) }
    val profiles by lazy { ProfileStore(store) }
    val pin by lazy { PinLock(store) }
    val reminders by lazy { ReminderBook(store) }

    /** Reminders that are due and waiting for Aadhi to say them. */
    val announcements = MutableStateFlow<List<String>>(emptyList())
    @Volatile var visible = false

    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, "Reminders", NotificationManager.IMPORTANCE_HIGH))
    }

    fun backend(): AadhiBackend {
        val url = store.read(LINK_URL) ?: return DemoBackend(store)
        val credentials = store.read(LINK) ?: return DemoBackend(store)
        return HttpBackend(url, AadhiJson.decodeFromString(DeviceCredentials.serializer(), credentials))
    }

    /** Address and token for the role page, or null when the device is not linked. */
    fun platform(): Pair<String, String>? {
        val url = store.read(LINK_URL) ?: return null
        val credentials = store.read(LINK) ?: return null
        return url to AadhiJson.decodeFromString(DeviceCredentials.serializer(), credentials).deviceToken
    }

    /** Blocks. The code is made by the owner in the companion app and works once. */
    fun link(url: String, code: String) {
        keepLink(url, HttpBackend.register(url, code.trim(), Build.MODEL, BuildConfig.VERSION_NAME))
    }

    fun keepLink(url: String, credentials: DeviceCredentials) {
        store.write(LINK_URL, url.trim())
        store.write(LINK, AadhiJson.encodeToString(DeviceCredentials.serializer(), credentials))
    }

    fun unlink() {
        store.delete(LINK)
        store.delete(LINK_URL)
    }

    fun scheduleNextReminder() {
        val alarms = getSystemService(AlarmManager::class.java)
        val alarm = PendingIntent.getBroadcast(this, 0, Intent(this, ReminderReceiver::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val next = reminders.next() ?: return alarms.cancel(alarm)
        val at = next.dueEpochSeconds * 1000
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || alarms.canScheduleExactAlarms()) {
            alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, alarm)
        } else {
            alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, alarm)
        }
    }

    fun announce(text: String) = announcements.update { it + text }

    companion object {
        const val CHANNEL = "reminders"
        private const val LINK = "link"
        private const val LINK_URL = "link-url"
        fun from(context: Context) = context.applicationContext as AadhiApplication
    }
}
