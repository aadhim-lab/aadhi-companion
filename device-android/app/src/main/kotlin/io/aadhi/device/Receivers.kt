package io.aadhi.device

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.admin.DeviceAdminReceiver
import android.app.admin.DevicePolicyManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import io.aadhi.core.Words
import java.time.Instant

class DeviceOwnerReceiver : DeviceAdminReceiver()

/** Runs when a reminder is due. Works without internet. */
class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val app = AadhiApplication.from(context)
        val words = Words.of(app.profiles.load()?.language.orEmpty())
        for (reminder in app.reminders.takeDue(Instant.now())) {
            app.announce(words.reminderDue(reminder.text))
            if (!app.visible) notify(app, reminder.id, words.reminder, reminder.text)
        }
        app.scheduleNextReminder()
    }

    private fun notify(app: AadhiApplication, id: String, title: String, text: String) {
        val open = PendingIntent.getActivity(app, 0, Intent(app, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        app.getSystemService(NotificationManager::class.java).notify(id.hashCode(),
            Notification.Builder(app, AadhiApplication.CHANNEL)
                .setSmallIcon(R.drawable.ic_aadhi)
                .setContentTitle(title)
                .setContentText(text)
                .setContentIntent(open)
                .setAutoCancel(true)
                .build())
    }
}

/** Alarms are lost on restart and can be wrong after a clock change, so set the next one again. */
class RestoreReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action !in ACTIONS) return
        AadhiApplication.from(context).scheduleNextReminder()
        // After an update nobody is there to open Aadhi again. Android allows this only for the device's owner app.
        if (intent.action == Intent.ACTION_MY_PACKAGE_REPLACED && context.getSystemService(DevicePolicyManager::class.java).isDeviceOwnerApp(context.packageName)) {
            context.startActivity(Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
    }

    private companion object {
        val ACTIONS = setOf(Intent.ACTION_BOOT_COMPLETED, Intent.ACTION_MY_PACKAGE_REPLACED,
            Intent.ACTION_TIME_CHANGED, Intent.ACTION_TIMEZONE_CHANGED)
    }
}
