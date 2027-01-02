package io.aadhi.device

import android.os.Handler
import android.os.Looper
import io.aadhi.core.Conversation
import io.aadhi.core.LiveVoice
import io.aadhi.core.Proposal
import io.aadhi.core.VoiceCall
import io.aadhi.core.VoiceEnd
import io.aadhi.core.VoiceEvents
import io.aadhi.core.VoiceReply
import io.aadhi.core.speechPieces
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.abs

/** The platform's own ears and voice. Use from the main thread. A new request ends the one before it. */
class PlatformVoice(private val microphone: Microphone, private val speaker: Speaker, private val onLevel: (Float) -> Unit) {
    private val main = Handler(Looper.getMainLooper())
    private var call: VoiceCall? = null
    private var hearing: ((ShortArray) -> Unit)? = null

    /** Changes with every request, so events from an earlier call are ignored. */
    @Volatile private var current = 0
    private val hangUp = Runnable { quiet?.invoke() }
    private var quiet: (() -> Unit)? = null

    fun stop() {
        current++
        main.removeCallbacks(hangUp)
        quiet = null
        call?.close()
        call = null
        microphone.release(hearing)
        hearing = null
        speaker.silence()
    }

    /**
     * A spoken conversation. It stays open for follow-up questions until nobody speaks for a while.
     * With [again] it goes on after an answer. [settled] handles a short answer such as yes or stop, and then ends this call itself.
     */
    fun talk(voice: LiveVoice, conversation: Conversation, again: Boolean, keepListening: () -> Boolean, settled: (String) -> Boolean) {
        stop()
        val turn = if (again) conversation.listenAgain() ?: return else conversation.listen()
        var problem: String? = null
        val over = { stop(); conversation.hungUp(turn) }
        val sender = Sender()
        if (!open(sender)) return conversation.fail(turn, conversation.words.micProblem)
        if (!again) speaker.chime()
        call = voice.open(LiveVoice.Mode.TALK, object : OnMain() {
            override fun onReady() { sender.start(call); waitForSpeech(over) }
            override fun onPartial(text: String) { main.removeCallbacks(hangUp); conversation.partial(turn, text) }
            override fun onFinal(text: String) { main.removeCallbacks(hangUp); if (!settled(text)) conversation.heard(turn, text) }
            override fun onReply(reply: VoiceReply) = conversation.answered(turn, reply)
            override fun onStop() { main.removeCallbacks(hangUp); conversation.interrupted(turn) }
            override fun onDone() {
                problem = null
                speaker.whenHeard { ifCurrent {
                    conversation.followUp(turn)
                    when {
                        conversation.state.proposal is Proposal.Action -> stop() // needs a tap, so nothing said now may count
                        conversation.state.proposal == null && !keepListening() -> over()
                        else -> waitForSpeech(over)
                    }
                } }
            }
            override fun onProblem(code: String) { problem = conversation.words.voiceProblem(code) }
            override fun onEnded(why: VoiceEnd) {
                val message = when {
                    why == VoiceEnd.SIGNED_OUT -> conversation.words.unlinked
                    problem != null -> problem
                    why == VoiceEnd.LOST -> conversation.words.offline
                    else -> null
                }
                stop()
                if (message == null) conversation.hungUp(turn) else conversation.fail(turn, message)
            }
        })
    }

    /** Hears one answer for a form. [heard] gets an empty text when nothing was understood. */
    fun hear(voice: LiveVoice, language: String, heard: (String) -> Unit) {
        stop()
        val finish = { text: String -> stop(); heard(text) }
        val sender = Sender()
        if (!open(sender)) return heard("")
        call = voice.open(LiveVoice.Mode.LISTEN, object : OnMain() {
            override fun onReady() { sender.start(call); waitForSpeech { finish("") } }
            override fun onPartial(text: String) = main.removeCallbacks(hangUp)
            override fun onFinal(text: String) = finish(text)
            override fun onEnded(why: VoiceEnd) = finish("")
        }, language)
    }

    /** Speaks a text with the microphone closed. [failed] runs instead of [done] when no sound came. */
    fun say(voice: LiveVoice, text: String, language: String, done: () -> Unit, failed: () -> Unit) {
        stop()
        val pieces = ArrayDeque(speechPieces(text, VoiceCall.SAY_LIMIT))
        if (pieces.isEmpty()) return done()
        var spoke = false
        call = voice.open(LiveVoice.Mode.LISTEN, object : OnMain() {
            override fun onReady() { call?.say(pieces.removeFirst()) }
            override fun onSound() { spoke = true }
            override fun onDone() {
                if (pieces.isNotEmpty() && spoke) { call?.say(pieces.removeFirst()); return }
                call?.close()
                if (spoke) speaker.whenHeard { ifCurrent { stop(); done() } } else { stop(); failed() }
            }
            override fun onEnded(why: VoiceEnd) { if (spoke) speaker.whenHeard { ifCurrent { stop(); done() } } else { stop(); failed() } }
        }, language)
    }

    private fun open(sender: Sender): Boolean {
        val listener: (ShortArray) -> Unit = sender::hear
        hearing = listener
        return microphone.listen(listener)
    }

    private fun waitForSpeech(nobody: () -> Unit) {
        quiet = nobody
        main.removeCallbacks(hangUp)
        main.postDelayed(hangUp, QUIET_MS)
    }

    /** Keeps what is said while the call is still connecting, then sends it in order. */
    private inner class Sender {
        private val early = ArrayDeque<ByteArray>()
        private var call: VoiceCall? = null

        @Synchronized fun hear(frame: ShortArray) {
            onLevel((frame.maxOf { abs(it.toInt()) } / 8_000f).coerceAtMost(1f))
            val pcm = ByteBuffer.allocate(frame.size * 2).order(ByteOrder.LITTLE_ENDIAN).apply { asShortBuffer().put(frame) }.array()
            call?.hear(pcm) ?: run {
                // The platform refuses sound that arrives more than five seconds ahead of time.
                if (early.size >= EARLY_FRAMES) early.removeFirst()
                early.addLast(pcm)
            }
        }

        @Synchronized fun start(open: VoiceCall?) {
            early.forEach { open?.hear(it) }
            early.clear()
            call = open
        }
    }

    /** Moves events to the main thread and drops those of an earlier call. Sound goes straight to the speaker. */
    private abstract inner class OnMain : VoiceEvents {
        private val mine = current
        private var rate = 24_000
        @Volatile private var sounding = false

        fun ifCurrent(action: () -> Unit) { main.post { if (mine == current) action() } }

        open fun onReady() {}
        open fun onPartial(text: String) {}
        open fun onFinal(text: String) {}
        open fun onReply(reply: VoiceReply) {}
        open fun onSound() {}
        open fun onStop() {}
        open fun onDone() {}
        open fun onProblem(code: String) {}
        abstract fun onEnded(why: VoiceEnd)

        final override fun ready(sampleRate: Int) { rate = sampleRate; ifCurrent { onReady() } }
        final override fun partial(text: String) = ifCurrent { onPartial(text) }
        final override fun final(text: String) = ifCurrent { onFinal(text) }
        final override fun reply(reply: VoiceReply) = ifCurrent { onReply(reply) }
        final override fun sound(pcm: ByteArray) {
            if (mine != current) return
            speaker.play(pcm, rate)
            if (!sounding) { sounding = true; ifCurrent { onSound() } }
        }
        final override fun stop() { if (mine == current) speaker.silence(); ifCurrent { onStop() } }
        final override fun done() { sounding = false; ifCurrent { onDone() } }
        final override fun problem(code: String, message: String) = ifCurrent { onProblem(code) }
        final override fun ended(why: VoiceEnd) = ifCurrent { onEnded(why) }
    }

    private companion object {
        const val QUIET_MS = 8_000L
        const val EARLY_FRAMES = 50 // four seconds
    }
}
