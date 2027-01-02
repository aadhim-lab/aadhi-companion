package io.aadhi.device

import android.Manifest
import android.app.Application
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.SystemClock
import android.util.Log
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import io.aadhi.core.BackendException
import io.aadhi.core.Claim
import io.aadhi.core.Conversation
import io.aadhi.core.ConversationState
import io.aadhi.core.DeviceCredentials
import io.aadhi.core.DeviceHealth
import io.aadhi.core.Greeting
import io.aadhi.core.HttpBackend
import io.aadhi.core.LiveVoice
import io.aadhi.core.MemoryItem
import io.aadhi.core.Phase
import io.aadhi.core.PinLock
import io.aadhi.core.Profile
import io.aadhi.core.Proposal
import io.aadhi.core.Reminder
import io.aadhi.core.Role
import io.aadhi.core.Words
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.IOException
import java.time.LocalDateTime

/** Where connecting to the platform by a short code has got to. */
sealed interface Connecting {
    data object Off : Connecting
    data object Starting : Connecting
    data class Code(val code: String, val site: String) : Connecting
    data object Done : Connecting
    data class Failed(val message: String) : Connecting
}

data class LinkRequest(val url: String, val code: String)

class CompanionViewModel(application: Application) : AndroidViewModel(application) {
    private val app = AadhiApplication.from(application)
    /** How loud the person is while Aadhi listens, from 0 to 1. */
    val level = MutableStateFlow(0f)
    private val ears = Ears(application).apply { onLevel = { level.value = it } }
    private val mouth = Mouth(application)
    private val microphone = Microphone()
    private val platformVoice = PlatformVoice(microphone, Speaker()) { level.value = it }
    private val wakeWord = WakeWordListener(application, microphone) { listen(micPermitted = true) }
    /** Set while the platform can hear and speak for this device. */
    @Volatile private var live: LiveVoice? = null
    private var backend = app.backend()
    private var talk = newConversation()

    val conversation = MutableStateFlow(ConversationState())
    val profile = MutableStateFlow(app.profiles.load())
    val demo = MutableStateFlow(backend.isDemo)
    val micOff = MutableStateFlow(false)
    val memories = MutableStateFlow<List<MemoryItem>>(emptyList())
    val reminders = MutableStateFlow<List<Reminder>>(emptyList())
    val notice = MutableStateFlow<String?>(null)
    val role = MutableStateFlow<Role?>(null)
    /** Languages to choose from: the language code and its name in its own script. */
    val languages = MutableStateFlow(ownLanguages())
    val listeningForName get() = wakeWord.running
    val battery = MutableStateFlow(Battery.read(application))
    private var warnedOfLowBattery = false
    private val updater = Updater(application)
    @Volatile private var lastUsedMs = SystemClock.elapsedRealtime()
    private var updateCheckedMs = -UPDATE_EVERY_MS
    private val micAllowedByPlatform = MutableStateFlow(true)
    private val suggestedByPlatform = MutableStateFlow<List<String>>(emptyList())
    /** What to show as examples on the home screen. */
    val suggestions = combine(suggestedByPlatform, profile, demo) { given, person, alone ->
        if (alone) Words.of(person?.language.orEmpty()).examples else given.take(3)
    }.stateIn(viewModelScope, SharingStarted.Eagerly, emptyList())
    private var answeredMs = 0L
    val connecting = MutableStateFlow<Connecting>(Connecting.Off)
    private var connectJob: Job? = null
    /** Someone opened a link on this device that asks to connect it. */
    val linkRequest = MutableStateFlow<LinkRequest?>(null)

    init {
        app.scheduleNextReminder()
        viewModelScope.launch { while (true) { speakFirst(); delay(5_000) } }
        viewModelScope.launch { while (true) { delay(if (syncDevice()) 60_000L else 15_000L) } }
        viewModelScope.launch { while (true) { listenForName(); forgetOldAnswer(); delay(500) } }
        viewModelScope.launch { while (true) { watchBattery(); delay(10_000) } }
    }

    private fun newConversation(): Conversation {
        lateinit var created: Conversation
        created = Conversation(backend, app.reminders, { language() }) { next ->
            // State can change on a worker thread, so speech and screen updates go through the main thread in order.
            viewModelScope.launch(Dispatchers.Main) {
                if (created !== talk) return@launch
                conversation.value = next
                answeredMs = SystemClock.elapsedRealtime()
                if (next.phase == Phase.SPEAKING && !next.spokenByPlatform) speak(next.reply, next.language) { created.spoken(); goOn() }
            }
        }
        return created
    }

    private fun language() = profile.value?.language ?: "en-IN"
    private val words get() = Words.of(language())

    /** The platform's voice is more natural. The device's own voice is used when that is not connected or fails. */
    private fun speak(text: String, language: String, done: () -> Unit) {
        hush()
        val voice = live
        if (voice == null) mouth.speak(text, language, done)
        else platformVoice.say(voice, text, language, done) { mouth.speak(text, language, done) }
    }

    private fun hush() { ears.stop(); mouth.stop(); platformVoice.stop() }

    /** Aadhi waits for its name only while it is on screen, idle, allowed to hear, and not doing a job for a business. */
    private fun listenForName() {
        val wanted = profile.value?.wakeWord == true && app.visible && role.value == null && !micOff.value &&
            micAllowedByPlatform.value && conversation.value.phase == Phase.IDLE && hasMicrophone()
        if (wanted) wakeWord.start() else wakeWord.stop()
    }

    fun tapFace(micPermitted: Boolean) {
        when (conversation.value.phase) {
            Phase.LISTENING, Phase.THINKING -> cancel()
            else -> listen(micPermitted)
        }
    }

    /** After an answer the person can go on talking, as with another person. Typed questions never open the microphone. */
    private fun goOn() {
        val current = talk
        if (current.state.proposal == null && profile.value?.keepListening != true) return
        if (!app.visible || role.value != null || micOff.value || !micAllowedByPlatform.value || !hasMicrophone()) return
        val voice = live
        if (voice != null) return platformVoice.talk(voice, current, true, ::keepsListening, ::settle)
        if (!ears.available) return
        val turn = current.listenAgain() ?: return
        ears.listen(language(), { current.partial(turn, it) }, { if (!settle(it)) send(it, "voice") }, { current.hungUp(turn) })
    }

    private fun keepsListening() = profile.value?.keepListening == true
    private fun hasMicrophone() = app.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    /** Handles yes, no and stop on the device. Returns false when it was something for Aadhi to answer. */
    private fun settle(said: String): Boolean {
        val now = talk.state
        val answer = if (now.phase == Phase.CONFIRMING && now.proposal !is Proposal.Action) words.agrees(said) else null
        when {
            answer != null -> decide(answer)
            words.wantsToStop(said) -> cancel()
            else -> return false
        }
        return true
    }

    /** An old answer is cleared, so the next person finds the home screen. */
    private fun forgetOldAnswer() {
        val now = conversation.value
        if (now.phase == Phase.IDLE && now.reply.isNotEmpty() && SystemClock.elapsedRealtime() - answeredMs > ANSWER_STAYS_MS) talk.cancel()
    }

    private fun listen(micPermitted: Boolean) {
        hush()
        val voice = live
        val blocked = when {
            micOff.value -> words.micOffTypeInstead
            !micAllowedByPlatform.value -> words.micDisabled
            !micPermitted -> words.micNeedsPermission
            voice == null && !ears.available -> words.noSpeechHere
            else -> null
        }
        if (blocked == null && voice != null) {
            platformVoice.talk(voice, talk, false, ::keepsListening, ::settle) // takes the microphone over from the wake word while it is open
            wakeWord.stop()
            return
        }
        wakeWord.stop()
        val turn = talk.listen()
        when {
            blocked != null -> talk.fail(turn, blocked)
            else -> ears.listen(language(), { talk.partial(turn, it) }, { if (!settle(it)) send(it, "voice") }, { talk.fail(turn, it) })
        }
    }

    fun send(text: String, input: String = "touch") {
        if (text.isBlank()) return
        hush()
        val current = talk
        viewModelScope.launch(Dispatchers.IO) { current.submit(text.trim(), input) }
    }

    fun decide(accepted: Boolean) {
        hush()
        val current = talk
        viewModelScope.launch(Dispatchers.IO) {
            current.decide(accepted)
            app.scheduleNextReminder()
        }
    }

    fun cancel() { hush(); talk.cancel() }

    /** The microphone never stays on when Aadhi is not on screen. */
    fun cancelIfListening() {
        ears.stop()
        wakeWord.stop()
        if (microphone.inUse || conversation.value.phase == Phase.LISTENING) cancel()
    }

    fun toggleMic() {
        micOff.update { !it }
        if (micOff.value) cancelIfListening()
    }

    /** Someone touched the screen or is talking. */
    fun used() { lastUsedMs = SystemClock.elapsedRealtime() }
    fun unusedForMs() = if (conversation.value.phase == Phase.IDLE) SystemClock.elapsedRealtime() - lastUsedMs else 0L.also { used() }

    private fun watchBattery() {
        val now = Battery.read(app)
        battery.value = now
        if (now?.low != true) warnedOfLowBattery = false
        // A role page has its own voice, so there the warning is only shown.
        else if (!warnedOfLowBattery && role.value == null && app.visible) {
            warnedOfLowBattery = talk.announce(words.lowBattery(now.percent))
        }
    }

    /** Installing restarts the app, so this waits longer than any form stays open. */
    private fun updateIfQuiet(platform: HttpBackend) {
        val now = SystemClock.elapsedRealtime()
        if (unusedForMs() < QUIET_FOR_UPDATE_MS || now - updateCheckedMs < UPDATE_EVERY_MS) return
        updateCheckedMs = now
        try { updater.run(platform, battery.value) { unusedForMs() >= QUIET_FOR_UPDATE_MS } }
        catch (e: IOException) { Log.e(Updater.TAG, "The update could not be installed", e) }
    }

    private fun speakFirst() {
        if (!app.visible) return
        val waiting = app.announcements.value.firstOrNull()
        if (waiting != null) {
            if (talk.announce(waiting)) app.announcements.update { it.drop(1) }
            return
        }
        val current = profile.value ?: return
        val now = LocalDateTime.now()
        if (Greeting.isDue(current, now)) {
            if (talk.announce(words.greeting(now.hour, current.name), asks = true)) save(Greeting.markDone(current, now.toLocalDate()))
        }
    }

    /** Returns false when the platform could not be reached. */
    private suspend fun syncDevice(): Boolean = withContext(Dispatchers.IO) {
        val platform = backend as? HttpBackend ?: return@withContext true
        try {
            val config = platform.config()
            micAllowedByPlatform.value = config.micEnabled
            if (platform === backend) {
                role.value = config.role
                languages.value = config.languages.ifEmpty { ownLanguages() }
                useLanguage(config.language)
                suggestedByPlatform.value = config.suggestions
                live = if (config.voice) app.platform()?.let { (url, token) -> live ?: LiveVoice(url, token) } else null
            }
            val power = battery.value
            platform.heartbeat(DeviceHealth(BuildConfig.VERSION_NAME, BuildConfig.VERSION_CODE, power?.percent, power?.charging), config.configVersion)
            updateIfQuiet(platform)
            true
        } catch (e: BackendException) {
            // A removed device loses its role at once.
            if (e.status == 401 && platform === backend) role.value = null
            // Offline. The next conversation tells the user, and this is tried again later.
            false
        }
    }

    fun save(next: Profile) { app.profiles.save(next); profile.value = next }

    /** A linked device asks the platform first, because the platform answers and speaks in that language too. */
    fun chooseLanguage(tag: String) {
        val platform = backend as? HttpBackend
        if (platform == null) profile.value?.let { save(it.copy(language = tag)) }
        else background({ it.languageOnPlatform }) {
            platform.chooseLanguage(tag)
            useLanguage(tag)
        }
    }

    private suspend fun useLanguage(tag: String) = withContext(Dispatchers.Main) {
        profile.value?.let { if (it.language != tag) save(it.copy(language = tag)) }
    }

    fun finishSetup(name: String, pin: String, language: String) {
        viewModelScope.launch {
            withContext(Dispatchers.Default) { app.pin.set(pin) }
            save(Profile(name = name.trim(), language = language))
        }
    }

    fun unlock(pin: String, onResult: (PinLock.Result) -> Unit) {
        viewModelScope.launch { onResult(withContext(Dispatchers.Default) { app.pin.check(pin) }) }
    }

    fun loadPrivate() = background {
        reminders.value = app.reminders.all()
        memories.value = backend.memories()
    }

    fun forget(id: String) = background { backend.forget(id); memories.value = backend.memories() }

    fun removeReminder(id: String) = background {
        app.reminders.remove(id)
        app.scheduleNextReminder()
        reminders.value = app.reminders.all()
    }

    fun link(url: String, code: String) = background({ it.codeRefused }) {
        app.link(url, code)
        withContext(Dispatchers.Main) { useBackend() }
        syncAndSayLinked()
        notice.value = words.linked
        memories.value = backend.memories()
    }

    /** Shows a short code and waits until a signed-in person has typed it on the platform. */
    fun startConnecting(url: String) {
        stopConnecting()
        connecting.value = Connecting.Starting
        connectJob = viewModelScope.launch {
            try {
                while (true) {
                    val claim = withContext(Dispatchers.IO) { HttpBackend.claim(url, Build.MODEL, BuildConfig.VERSION_NAME) }
                    connecting.value = Connecting.Code(claim.code, Uri.parse(url.trim()).host.orEmpty())
                    val credentials = waitForCode(url, claim) ?: continue // too old, so show a new one
                    app.keepLink(url, credentials)
                    useBackend()
                    connecting.value = Connecting.Done
                    viewModelScope.launch { syncAndSayLinked() } // on its own, because leaving this screen ends the waiting
                    return@launch
                }
            } catch (e: BackendException) {
                connecting.value = Connecting.Failed(if (e.status == null) words.offline else words.failed)
            } catch (e: IllegalArgumentException) { connecting.value = Connecting.Failed(words.badAddress) }
        }
    }

    private suspend fun syncAndSayLinked() {
        syncDevice()
        if (role.value == null) withContext(Dispatchers.Main) { talk.announce(words.linked) }
    }

    private suspend fun waitForCode(url: String, claim: Claim): DeviceCredentials? {
        val end = SystemClock.elapsedRealtime() + claim.expiresIn * 1_000L
        while (SystemClock.elapsedRealtime() < end) {
            delay(3_000)
            try { withContext(Dispatchers.IO) { HttpBackend.collect(url, claim.claim) }?.let { return it } }
            catch (e: BackendException) {
                if (e.status == 404) return null
                if (e.status != null && e.status != 429) throw e // otherwise the network is away for a moment
            }
        }
        return null
    }

    fun stopConnecting() {
        connectJob?.cancel()
        connectJob = null
        connecting.value = Connecting.Off
    }

    fun unlink() { app.unlink(); useBackend(); micAllowedByPlatform.value = true; loadPrivate() }

    private fun useBackend() {
        cancel()
        backend = app.backend()
        talk = newConversation()
        conversation.value = ConversationState()
        demo.value = backend.isDemo
        role.value = null
        languages.value = ownLanguages()
        live = null
        suggestedByPlatform.value = emptyList()
    }

    /** [askForMic] asks Android for the microphone and returns true only when it is already allowed. */
    fun roleHost(askForMic: () -> Boolean, onLeave: () -> Unit): RoleHost? {
        val (url, secret) = app.platform() ?: return null
        return object : RoleHost {
            override val address = url
            override val token = secret
            override val micOff get() = this@CompanionViewModel.micOff.value || !micAllowedByPlatform.value
            override fun speak(text: String, language: String, done: () -> Unit) = this@CompanionViewModel.speak(text, language, done)
            override fun stopSpeaking() = hush()
            override fun leave() { hush(); onLeave() }
            override fun stopListening() = hush()
            override fun listen(language: String, heard: (String) -> Unit) {
                hush()
                val voice = live
                when {
                    micOff || (voice == null && !ears.available) || !askForMic() -> heard("")
                    voice != null -> platformVoice.hear(voice, language, heard)
                    else -> ears.listen(language, {}, heard) { heard("") }
                }
            }
        }
    }

    private fun ownLanguages() = Words.all.associate { it.tag to it.name }

    /** [refused] is what to say when the platform was reached but did not agree. */
    private fun background(refused: (Words) -> String = { it.failed }, work: suspend () -> Unit) {
        notice.value = null
        viewModelScope.launch(Dispatchers.IO) {
            try { work() }
            catch (e: BackendException) { notice.value = if (e.status == null) words.offline else refused(words) }
            catch (e: IllegalArgumentException) { notice.value = words.badAddress }
        }
    }

    private companion object {
        /** A platform form clears itself after 15 minutes at most. */
        const val QUIET_FOR_UPDATE_MS = 16 * 60_000L
        const val ANSWER_STAYS_MS = 60_000L
        const val UPDATE_EVERY_MS = 60 * 60_000L
    }

    override fun onCleared() { hush(); wakeWord.stop(); mouth.close() }
}
