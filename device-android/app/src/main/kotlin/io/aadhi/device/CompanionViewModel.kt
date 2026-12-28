package io.aadhi.device

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import io.aadhi.core.BackendException
import io.aadhi.core.Conversation
import io.aadhi.core.ConversationState
import io.aadhi.core.Greeting
import io.aadhi.core.HttpBackend
import io.aadhi.core.MemoryItem
import io.aadhi.core.Phase
import io.aadhi.core.PinLock
import io.aadhi.core.Profile
import io.aadhi.core.Reminder
import io.aadhi.core.Role
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.LocalDateTime

class CompanionViewModel(application: Application) : AndroidViewModel(application) {
    private val app = AadhiApplication.from(application)
    private val ears = Ears(application)
    private val mouth = Mouth(application)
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
    private val micAllowedByPlatform = MutableStateFlow(true)

    init {
        app.scheduleNextReminder()
        viewModelScope.launch { while (true) { speakFirst(); delay(5_000) } }
        viewModelScope.launch { while (true) { delay(if (syncDevice()) 60_000L else 15_000L) } }
    }

    private fun newConversation(): Conversation {
        lateinit var created: Conversation
        created = Conversation(backend, app.reminders, { language() }) { next ->
            // State can change on a worker thread, so speech and screen updates go through the main thread in order.
            viewModelScope.launch(Dispatchers.Main) {
                if (created !== talk) return@launch
                conversation.value = next
                if (next.phase == Phase.SPEAKING) mouth.speak(next.reply, next.language) { created.spoken() }
            }
        }
        return created
    }

    private fun language() = profile.value?.language ?: "en-IN"

    fun tapFace(micPermitted: Boolean) {
        when (conversation.value.phase) {
            Phase.LISTENING, Phase.THINKING -> cancel()
            else -> listen(micPermitted)
        }
    }

    private fun listen(micPermitted: Boolean) {
        mouth.stop()
        val turn = talk.listen()
        when {
            micOff.value -> talk.fail(turn, "My microphone is off. Turn it on, or type to me.")
            !micAllowedByPlatform.value -> talk.fail(turn, "The microphone has been turned off for this device.")
            !micPermitted -> talk.fail(turn, "I need permission to use the microphone. You can type instead.")
            !ears.available -> talk.fail(turn, "This device cannot understand speech yet. You can type instead.")
            else -> ears.listen(language(), { talk.partial(turn, it) }, { send(it, "voice") }, { talk.fail(turn, it) })
        }
    }

    fun send(text: String, input: String = "touch") {
        if (text.isBlank()) return
        ears.stop()
        mouth.stop()
        val current = talk
        viewModelScope.launch(Dispatchers.IO) { current.submit(text.trim(), input) }
    }

    fun decide(accepted: Boolean) {
        mouth.stop()
        val current = talk
        viewModelScope.launch(Dispatchers.IO) {
            current.decide(accepted)
            app.scheduleNextReminder()
        }
    }

    fun cancel() { ears.stop(); mouth.stop(); talk.cancel() }

    /** The microphone never stays on when Aadhi is not on screen. */
    fun cancelIfListening() { ears.stop(); if (conversation.value.phase == Phase.LISTENING) cancel() }

    fun toggleMic() {
        micOff.update { !it }
        if (micOff.value) cancelIfListening()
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
            val part = when (now.hour) { in 0..11 -> "morning"; in 12..16 -> "afternoon"; else -> "evening" }
            if (talk.announce("Good $part, ${current.name}. How are you today?")) save(Greeting.markDone(current, now.toLocalDate()))
        }
    }

    /** Returns false when the platform could not be reached. */
    private suspend fun syncDevice(): Boolean = withContext(Dispatchers.IO) {
        val platform = backend as? HttpBackend ?: return@withContext true
        try {
            val config = platform.config()
            micAllowedByPlatform.value = config.micEnabled
            if (platform === backend) role.value = config.role
            platform.heartbeat(BuildConfig.VERSION_NAME, config.configVersion)
            true
        } catch (e: BackendException) {
            // A removed device loses its role at once.
            if (e.status == 401 && platform === backend) role.value = null
            // Offline. The next conversation tells the user, and this is tried again later.
            false
        }
    }

    fun save(next: Profile) { app.profiles.save(next); profile.value = next }

    fun finishSetup(name: String, pin: String) {
        viewModelScope.launch {
            withContext(Dispatchers.Default) { app.pin.set(pin) }
            save(Profile(name = name.trim()))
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

    fun link(url: String, code: String) = background {
        app.link(url, code)
        withContext(Dispatchers.Main) { useBackend() }
        syncDevice()
        notice.value = "Linked to the Aadhi platform."
        memories.value = backend.memories()
    }

    fun unlink() { app.unlink(); useBackend(); micAllowedByPlatform.value = true; loadPrivate() }

    private fun useBackend() {
        cancel()
        backend = app.backend()
        talk = newConversation()
        conversation.value = ConversationState()
        demo.value = backend.isDemo
        role.value = null
    }

    /** [askForMic] asks Android for the microphone and returns true only when it is already allowed. */
    fun roleHost(askForMic: () -> Boolean, onLeave: () -> Unit): RoleHost? {
        val (url, secret) = app.platform() ?: return null
        return object : RoleHost {
            override val address = url
            override val token = secret
            override val micOff get() = this@CompanionViewModel.micOff.value || !micAllowedByPlatform.value
            override fun speak(text: String, language: String) = mouth.speak(text, language) {}
            override fun stopSpeaking() = mouth.stop()
            override fun leave() { ears.stop(); mouth.stop(); onLeave() }
            override fun stopListening() = ears.stop()
            override fun listen(language: String, heard: (String) -> Unit) {
                mouth.stop()
                if (micOff || !ears.available || !askForMic()) heard("") else ears.listen(language, {}, heard) { heard("") }
            }
        }
    }

    private fun background(work: suspend () -> Unit) {
        notice.value = null
        viewModelScope.launch(Dispatchers.IO) {
            try { work() }
            catch (e: BackendException) { notice.value = e.message }
            catch (e: IllegalArgumentException) { notice.value = e.message }
        }
    }

    override fun onCleared() { ears.stop(); mouth.close() }
}
