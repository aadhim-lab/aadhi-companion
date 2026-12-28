package io.aadhi.core

import java.time.LocalDate
import java.time.LocalTime
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/**
 * Everything Aadhi itself shows or says, in one language. Answers from the platform are not here.
 * To add a language, copy one of the Words files, translate it, and add it to [all].
 */
class Words(
    /** Language code sent to the platform and to the device's voice, such as hi-IN. */
    val tag: String,
    /** The language's name in its own script. */
    val name: String,
    /** Morning, afternoon, evening and night, spoken before a time. Empty when AM and PM are used. */
    private val dayParts: List<String>,

    // Setup
    val hello: String,
    val askName: String,
    val yourName: String,
    val choosePin: String,
    val pinProtects: String,
    val start: String,

    // Home
    val notLinked: String,
    val charging: (Int) -> String,
    val battery: (Int) -> String,
    val micIsOff: String,
    val turnMicOff: String,
    val settings: String,
    val talkToAadhi: String,
    val you: String,
    val nameOrTap: (String) -> String,
    val tapFace: (String) -> String,
    val listening: String,
    val oneMoment: String,
    val source: String,
    val typeHere: String,
    val send: String,
    val chargeForStaff: (Int) -> String,

    // What Aadhi asks to do
    val remember: String,
    val reminder: String,
    val everyDay: String,
    val yes: String,
    val no: String,

    // PIN
    val enterPin: String,
    val wrongPin: String,
    val pinLocked: String,
    val back: String,
    val open: String,

    // Settings
    val backToAadhi: String,
    val whatIRemember: String,
    val nothingSaved: String,
    val forget: String,
    val reminders: String,
    val noReminders: String,
    val delete: String,
    val speakingFirst: String,
    val greetDaily: String,
    val greetingTime: String,
    val quietFrom: String,
    val quietUntil: String,
    val quietNote: String,
    val earlier: String,
    val later: String,
    val wakeByName: String,
    val wakeNote: String,
    val language: String,
    val languageOnPlatform: String,
    val platform: String,
    val builtInReplies: String,
    val platformAddress: String,
    val linkCode: String,
    val link: String,
    val isLinked: String,
    val unlink: String,
    val linked: String,
    val badAddress: String,
    val codeRefused: String,
    val failed: String,

    // The page of a business role
    val pageOffline: String,
    val tryAgain: String,
    val staffSettings: String,

    // Hearing
    val micOffTypeInstead: String,
    val micDisabled: String,
    val micNeedsPermission: String,
    val noSpeechHere: String,
    val heardNothing: String,
    val notCaught: String,
    val speechNeedsInternet: String,
    val micProblem: String,
    val voiceLimit: String,
    val examFirst: String,
    val voiceProblem: String,

    // Aadhi speaks first
    val lowBattery: (Int) -> String,
    /** For morning, afternoon and evening, in that order. */
    val greetings: List<(String) -> String>,
    val reminderDue: (String) -> String,

    // Results
    val declined: String,
    val memorySaved: String,
    val reminderSet: String,
    val requestSent: String,
    val reference: (String) -> String,
    val onlyDemo: String,
    val unsureStatus: (String) -> String,
    val unconfirmed: String,
    val unlinked: String,
    val offline: String,

    // Built-in replies, used until the device is linked
    val shallIRemember: String,
    val nothingAboutYou: String,
    val iRemember: String,
    val timeNow: (String) -> String,
    val today: (String) -> String,
    val helloBack: String,
    val whoIAm: String,
    val help: String,
    val cannotAnswer: String,
    val unclearTime: String,
    val askTime: String,
    val shallIRemind: (time: String, daily: Boolean, tomorrow: Boolean) -> String,
    /** Words that show what someone asks for, besides the English ones. */
    val asksTime: List<String> = emptyList(),
    val asksDate: List<String> = emptyList(),
    val saysHello: List<String> = emptyList(),
    val asksWho: List<String> = emptyList(),
    val asksHelp: List<String> = emptyList(),
) {
    private val locale: Locale = Locale.forLanguageTag(tag)

    fun time(at: LocalTime): String {
        if (dayParts.isEmpty()) return at.format(DateTimeFormatter.ofPattern("h:mm a", Locale.ENGLISH))
        val part = when (at.hour) { in 4..11 -> 0; in 12..15 -> 1; in 16..18 -> 2; else -> 3 }
        return dayParts[part] + " " + at.format(DateTimeFormatter.ofPattern("h:mm", Locale.ENGLISH))
    }

    fun date(day: LocalDate): String = day.format(DateTimeFormatter.ofPattern("EEEE, d MMMM", locale))

    fun dayAndTime(at: ZonedDateTime) = at.format(DateTimeFormatter.ofPattern("EEE d MMM", locale)) + ", " + time(at.toLocalTime())

    fun greeting(hour: Int, person: String) = greetings[when (hour) { in 0..11 -> 0; in 12..16 -> 1; else -> 2 }](person)

    /** The platform explains problems in English, so the device says its own words for each code. */
    fun voiceProblem(code: String) = when (code) {
        "signin" -> unlinked
        "microphone" -> micDisabled
        "limit" -> voiceLimit
        "exam" -> examFirst
        else -> voiceProblem
    }

    companion object {
        val all get() = listOf(ENGLISH, HINDI, TAMIL, TELUGU, KANNADA)

        /** English is used for a language that is not translated yet. */
        fun of(tag: String) = all.firstOrNull { it.tag == tag } ?: ENGLISH
    }
}
