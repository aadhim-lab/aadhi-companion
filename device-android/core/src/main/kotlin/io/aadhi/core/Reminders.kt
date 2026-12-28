package io.aadhi.core

import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import java.time.Instant
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.util.UUID

/** [time] keeps the wall-clock time, so a daily 8 PM reminder stays at 8 PM. */
@Serializable
data class Reminder(val id: String, val text: String, val dueEpochSeconds: Long, val daily: Boolean, val time: String)

/** Reminders live on the device so they still work without internet. */
class ReminderBook(private val store: Store, private val zone: () -> ZoneId = { ZoneId.systemDefault() }) {
    private val serializer = ListSerializer(Reminder.serializer())

    @Synchronized fun all(): List<Reminder> =
        (store.read(FILE)?.let { AadhiJson.decodeFromString(serializer, it) } ?: emptyList()).sortedBy { it.dueEpochSeconds }

    @Synchronized fun add(proposal: Proposal.Reminder): Reminder {
        val at = OffsetDateTime.parse(proposal.at).toInstant()
        val reminder = Reminder(UUID.randomUUID().toString(), proposal.text, at.epochSecond, proposal.daily,
            at.atZone(zone()).toLocalTime().toString())
        save(all() + reminder)
        return reminder
    }

    @Synchronized fun remove(id: String) = save(all().filterNot { it.id == id })

    @Synchronized fun next(): Reminder? = all().firstOrNull()

    /** Returns everything due, removes one-off reminders and moves daily ones to their next day. */
    @Synchronized fun takeDue(now: Instant): List<Reminder> {
        val (due, later) = all().partition { it.dueEpochSeconds <= now.epochSecond }
        if (due.isNotEmpty()) save(later + due.filter { it.daily }.map { it.copy(dueEpochSeconds = nextDaily(it, now)) })
        return due
    }

    private fun nextDaily(reminder: Reminder, now: Instant): Long {
        val today = now.atZone(zone()).toLocalDate()
        val time = LocalTime.parse(reminder.time)
        val candidate = today.atTime(time).atZone(zone()).toInstant()
        return (if (candidate.isAfter(now)) candidate else today.plusDays(1).atTime(time).atZone(zone()).toInstant()).epochSecond
    }

    private fun save(items: List<Reminder>) = store.write(FILE, AadhiJson.encodeToString(serializer, items))

    private companion object { const val FILE = "reminders" }
}
