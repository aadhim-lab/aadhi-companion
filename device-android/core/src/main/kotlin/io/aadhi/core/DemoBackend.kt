package io.aadhi.core

import kotlinx.serialization.builtins.ListSerializer
import java.time.Clock
import java.time.LocalTime
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale
import java.util.UUID

/**
 * Stand-in used until the device is linked to the Aadhi platform. It understands a few fixed
 * English phrases and says so when it cannot answer. It is not an AI model.
 */
class DemoBackend(private val store: Store, private val clock: Clock = Clock.systemDefaultZone()) : AadhiBackend {
    override val isDemo = true
    private val serializer = ListSerializer(MemoryItem.serializer())
    private val pending = mutableMapOf<String, MemoryItem>()

    override fun startSession(language: String) = "demo-" + UUID.randomUUID()

    override fun sendTurn(sessionId: String, request: TurnRequest): TurnReply {
        val text = request.text.trim().trimEnd('.', '?', '!').trim()
        val lower = text.lowercase(Locale.ROOT)
        val now = ZonedDateTime.now(clock)

        REMIND.find(text)?.let { return reminder(it, now) }
        remember(text)?.let { memory ->
            val item = MemoryItem(UUID.randomUUID().toString(), memory)
            synchronized(pending) { pending[item.id] = item }
            return reply("Shall I remember this?", Proposal.Memory(item.id, memory))
        }
        return reply(when {
            "what do you remember" in lower || "what do you know about me" in lower -> {
                val items = memories()
                if (items.isEmpty()) "I have not saved anything about you."
                else "I remember: " + items.joinToString("; ") { it.text } + "."
            }
            Regex("\\bwhat(?:'s| is)? (?:the )?time\\b|\\btime is it\\b").containsMatchIn(lower) -> "It is ${spoken(now.toLocalTime())}."
            Regex("\\b(?:date|day)\\b.*\\btoday\\b|\\btoday'?s date\\b|\\bwhat day is it\\b").containsMatchIn(lower) ->
                "Today is ${now.format(DateTimeFormatter.ofPattern("EEEE, d MMMM", Locale.ENGLISH))}."
            Regex("^(?:hi|hello|hey|namaste|good (?:morning|afternoon|evening))\\b").containsMatchIn(lower) ->
                "Hello! How can I help you?"
            "who are you" in lower || "your name" in lower -> "I am Aadhi, your companion."
            "help" in lower || "what can you do" in lower ->
                "In this demo I can set reminders, remember things you ask me to, and tell you the time and date."
            else -> "I can't answer that yet. I will be able to once I am connected to the Aadhi platform."
        })
    }

    private fun reply(text: String, proposal: Proposal? = null) =
        TurnReply(UUID.randomUUID().toString(), text, proposal = proposal)

    private fun remember(text: String): String? {
        REMEMBER.find(text)?.let { return it.groupValues[1].trim().replaceFirstChar(Char::uppercase) }
        NAME.find(text)?.let { return "Your name is ${it.groupValues[1].trim()}" }
        return null
    }

    private fun reminder(match: MatchResult, now: ZonedDateTime): TurnReply {
        var task = match.groupValues[1].trim()
        val daily = DAILY.containsMatchIn(task)
        task = task.replace(DAILY, " ").replace(Regex("\\s+"), " ").trim()
        val tomorrow = TOMORROW.containsMatchIn(task)
        task = task.replace(TOMORROW, " ").replace(Regex("\\s+"), " ").trim()

        val relative = IN.find(task)
        val absolute = AT.find(task)
        val at = when {
            relative != null -> {
                val amount = relative.groupValues[1].toLong()
                task = task.removeRange(relative.range)
                if (relative.groupValues[2].startsWith("h", true)) now.plusHours(amount) else now.plusMinutes(amount)
            }
            absolute != null -> {
                val time = clockTime(absolute) ?: return reply("I did not understand that time. Please say it like 8 PM.")
                task = task.removeRange(absolute.range)
                val today = now.with(time)
                if (tomorrow || !today.isAfter(now)) today.plusDays(1) else today
            }
            else -> return reply("What time should I remind you? Say, for example, remind me to drink water at 8 PM.")
        }.truncatedTo(if (relative != null) ChronoUnit.SECONDS else ChronoUnit.MINUTES)
        task = task.replace(Regex("\\s+"), " ").trim().ifEmpty { "Reminder" }.replaceFirstChar(Char::uppercase)
        val dayText = if (daily) " every day" else if (at.toLocalDate() != now.toLocalDate()) " tomorrow" else ""
        return reply("Shall I set this reminder for ${spoken(at.toLocalTime())}$dayText?",
            Proposal.Reminder(task, at.format(DateTimeFormatter.ISO_OFFSET_DATE_TIME), daily))
    }

    /** "8" without AM or PM is unclear, so it is refused rather than guessed. */
    private fun clockTime(match: MatchResult): LocalTime? {
        val hour = match.groupValues[1].toInt()
        val minute = match.groupValues[2].ifEmpty { "0" }.toInt()
        val half = match.groupValues[3].lowercase(Locale.ROOT).replace(".", "").replace(" ", "")
        if (minute > 59) return null
        return when (half) {
            "am" -> if (hour in 1..12) LocalTime.of(hour % 12, minute) else null
            "pm" -> if (hour in 1..12) LocalTime.of(hour % 12 + 12, minute) else null
            else -> if (hour in 13..23 || (hour == 0 && match.groupValues[2].isNotEmpty())) LocalTime.of(hour, minute) else null
        }
    }

    private fun spoken(time: LocalTime) = time.format(DateTimeFormatter.ofPattern("h:mm a", Locale.ENGLISH))

    override fun confirmMemory(id: String) {
        val item = synchronized(pending) { pending.remove(id) } ?: throw BackendException("That memory has expired")
        save(memories() + item)
    }

    @Synchronized override fun memories(): List<MemoryItem> =
        store.read("memories")?.let { AadhiJson.decodeFromString(serializer, it) } ?: emptyList()

    override fun forget(id: String) = save(memories().filterNot { it.id == id })
    override fun confirmAction(action: Proposal.Action): ActionResult = throw BackendException("Actions need the Aadhi platform")

    @Synchronized private fun save(items: List<MemoryItem>) =
        store.write("memories", AadhiJson.encodeToString(serializer, items))

    private companion object {
        val I = RegexOption.IGNORE_CASE
        val REMIND = Regex("\\bremind me (?:to |about |that )?(.+)", I)
        val REMEMBER = Regex("^(?:please )?remember (?:that )?(.+)", I)
        val NAME = Regex("^my name is (.+)", I)
        val DAILY = Regex("\\b(?:every ?day|daily)\\b", I)
        val TOMORROW = Regex("\\btomorrow\\b", I)
        val IN = Regex("\\bin (\\d{1,4}) (minutes?|mins?|hours?)\\b", I)
        val AT = Regex("\\bat (\\d{1,2})(?::(\\d{2}))? ?([ap]\\.? ?m\\b\\.?)?", I)
    }
}
