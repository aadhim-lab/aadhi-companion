package io.aadhi.core

import kotlinx.serialization.Serializable
import java.security.MessageDigest
import java.security.SecureRandom
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.Base64
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec

@Serializable
data class Profile(
    val name: String = "",
    val language: String = "en-IN",
    val greetingEnabled: Boolean = false,
    val greetingTime: String = "08:00",
    val quietStart: String = "22:00",
    val quietEnd: String = "07:00",
    val lastGreeting: String? = null,
    /** Wait for "Hey Aadhi". The listening happens on the device. */
    val wakeWord: Boolean = true,
    /** Listen for the next question after each answer. */
    val keepListening: Boolean = true,
)

class ProfileStore(private val store: Store) {
    fun load(): Profile? = store.read("profile")?.let { AadhiJson.decodeFromString(Profile.serializer(), it) }
    fun save(profile: Profile) = store.write("profile", AadhiJson.encodeToString(Profile.serializer(), profile))
}

/** Decides when Aadhi may speak first. Reminders the user set are never silenced by quiet hours. */
object Greeting {
    private const val WINDOW_MINUTES = 120L

    fun isQuiet(profile: Profile, time: LocalTime): Boolean {
        val start = LocalTime.parse(profile.quietStart)
        val end = LocalTime.parse(profile.quietEnd)
        return if (start <= end) time >= start && time < end else time >= start || time < end
    }

    fun isDue(profile: Profile, now: LocalDateTime): Boolean {
        if (!profile.greetingEnabled || isQuiet(profile, now.toLocalTime())) return false
        if (profile.lastGreeting == now.toLocalDate().toString()) return false
        val start = now.toLocalDate().atTime(LocalTime.parse(profile.greetingTime))
        return !now.isBefore(start) && now.isBefore(start.plusMinutes(WINDOW_MINUTES))
    }

    fun markDone(profile: Profile, day: LocalDate) = profile.copy(lastGreeting = day.toString())
}

/** PIN for private screens. Only a salted hash is stored, and repeated wrong tries cause a wait. */
class PinLock(private val store: Store, private val nowMs: () -> Long = System::currentTimeMillis) {
    @Serializable private data class Record(val salt: String, val hash: String, val failures: Int = 0, val lockedUntilMs: Long = 0)

    enum class Result { OK, WRONG, LOCKED }

    fun isSet() = store.read(FILE) != null

    fun set(pin: String) {
        require(pin.length in 4..8 && pin.all { it in '0'..'9' }) { "Use 4 to 8 digits" }
        val salt = ByteArray(16).also { SecureRandom().nextBytes(it) }
        save(Record(encode(salt), encode(hash(pin, salt))))
    }

    @Synchronized fun check(pin: String): Result {
        val record = store.read(FILE)?.let { AadhiJson.decodeFromString(Record.serializer(), it) } ?: return Result.WRONG
        if (nowMs() < record.lockedUntilMs) return Result.LOCKED
        val salt = Base64.getDecoder().decode(record.salt)
        if (MessageDigest.isEqual(hash(pin, salt), Base64.getDecoder().decode(record.hash))) {
            save(record.copy(failures = 0, lockedUntilMs = 0))
            return Result.OK
        }
        val failures = record.failures + 1
        val lock = failures >= MAX_FAILURES
        save(record.copy(failures = if (lock) 0 else failures, lockedUntilMs = if (lock) nowMs() + LOCK_MS else 0))
        return if (lock) Result.LOCKED else Result.WRONG
    }

    private fun save(record: Record) = store.write(FILE, AadhiJson.encodeToString(Record.serializer(), record))
    private fun encode(bytes: ByteArray) = Base64.getEncoder().encodeToString(bytes)
    private fun hash(pin: String, salt: ByteArray) = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256")
        .generateSecret(PBEKeySpec(pin.toCharArray(), salt, 120_000, 256)).encoded

    private companion object { const val FILE = "pin"; const val MAX_FAILURES = 5; const val LOCK_MS = 60_000L }
}
