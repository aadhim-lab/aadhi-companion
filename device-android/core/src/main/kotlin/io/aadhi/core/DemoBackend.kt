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
 * phrases and says so when it cannot answer. Reminders and memories are understood only in English. It is not an AI model.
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
        val words = Words.of(request.language)
        fun reply(text: String, proposal: Proposal? = null) = reply(words, text, proposal)
        fun has(any: List<String>) = any.any { it in lower }

        REMIND.find(text)?.let { return reminder(it, now, words) }
        remember(text)?.let { memory ->
            val item = MemoryItem(UUID.randomUUID().toString(), memory)
            synchronized(pending) { pending[item.id] = item }
            return reply(words.shallIRemember, Proposal.Memory(item.id, memory))
        }
        return reply(when {
            "what do you remember" in lower || "what do you know about me" in lower -> {
                val items = memories()
                if (items.isEmpty()) words.nothingAboutYou
                else words.iRemember + ": " + items.joinToString("; ") { it.text } + "."
            }
            Regex("\\bwhat(?:'s| is)? (?:the )?time\\b|\\btime is it\\b").containsMatchIn(lower) || has(words.asksTime) -> words.timeNow(words.time(now.toLocalTime()))
            Regex("\\b(?:date|day)\\b.*\\btoday\\b|\\btoday'?s date\\b|\\bwhat day is it\\b").containsMatchIn(lower) || has(words.asksDate) ->
                words.today(words.date(now.toLocalDate()))
            Regex("^(?:hi|hello|hey|namaste|good (?:morning|afternoon|evening))\\b").containsMatchIn(lower) || words.saysHello.any { lower.startsWith(it) } -> words.helloBack
            "who are you" in lower || "your name" in lower || has(words.asksWho) -> words.whoIAm
            "help" in lower || "what can you do" in lower || has(words.asksHelp) -> words.help
            else -> words.cannotAnswer
        })
    }

    private fun reply(words: Words, text: String, proposal: Proposal? = null) =
        TurnReply(UUID.randomUUID().toString(), text, words.tag, proposal = proposal)

    private fun remember(text: String): String? {
        REMEMBER.find(text)?.let { return it.groupValues[1].trim().replaceFirstChar(Char::uppercase) }
        NAME.find(text)?.let { return "Your name is ${it.groupValues[1].trim()}" }
        return null
    }

    private fun reminder(match: MatchResult, now: ZonedDateTime, words: Words): TurnReply {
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
                val time = clockTime(absolute) ?: return reply(words, words.unclearTime)
                task = task.removeRange(absolute.range)
                val today = now.with(time)
                if (tomorrow || !today.isAfter(now)) today.plusDays(1) else today
            }
            else -> return reply(words, words.askTime)
        }.truncatedTo(if (relative != null) ChronoUnit.SECONDS else ChronoUnit.MINUTES)
        task = task.replace(Regex("\\s+"), " ").trim().ifEmpty { words.reminder }.replaceFirstChar(Char::uppercase)
        return reply(words, words.shallIRemind(words.time(at.toLocalTime()), daily, at.toLocalDate() != now.toLocalDate()),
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
