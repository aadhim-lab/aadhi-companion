package io.aadhi.device

import android.annotation.SuppressLint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread
import kotlin.math.PI
import kotlin.math.min
import kotlin.math.sin

/**
 * The one microphone. It is open only while someone is listening, and passing it from the wake word
 * to a conversation keeps it open, so the first words are not lost.
 */
class Microphone {
    private class Session(val record: AudioRecord) { @Volatile var open = true }
    private var session: Session? = null
    @Volatile private var listener: ((ShortArray) -> Unit)? = null

    /** Gives [listener] 80 ms at a time, on a sound thread. Returns false when the microphone can't be opened. */
    @Synchronized fun listen(listener: (ShortArray) -> Unit): Boolean {
        this.listener = listener
        if (session?.open == true) return true
        val record = open() ?: return false.also { this.listener = null }
        val mine = Session(record).also { session = it }
        thread(name = "aadhi-microphone") {
            val frame = ShortArray(FRAME)
            while (mine.open) {
                if (record.read(frame, 0, FRAME) != FRAME) break
                if (mine.open) this.listener?.invoke(frame.copyOf())
            }
            mine.open = false
            record.release()
        }
        return true
    }

    val inUse @Synchronized get() = session?.open == true

    /** Closes the microphone, unless someone else has taken it over since. */
    @Synchronized fun release(listener: ((ShortArray) -> Unit)?) {
        if (listener == null || listener !== this.listener) return
        this.listener = null
        session?.open = false
        session = null
    }

    /** This source asks Android to remove Aadhi's own voice from what the microphone hears. */
    @SuppressLint("MissingPermission")
    private fun open(): AudioRecord? = try {
        AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, FRAME * 2 * 10)
            .let { record ->
                if (record.state == AudioRecord.STATE_INITIALIZED) record.startRecording()
                if (record.recordingState == AudioRecord.RECORDSTATE_RECORDING) record else null.also { record.release() }
            }
    } catch (e: RuntimeException) { null } // no microphone, or permission was taken away

    companion object { const val RATE = 16_000; const val FRAME = 1_280 }
}

/** Plays speech as it arrives, and can go silent at once when the person interrupts. */
class Speaker {
    private class Piece(val round: Int, val pcm: ByteArray, val rate: Int)
    private class End(val round: Int, val then: () -> Unit)

    private val queue = LinkedBlockingQueue<Any>()
    private val round = AtomicInteger()
    @Volatile private var track: AudioTrack? = null

    init { thread(name = "aadhi-speaker", isDaemon = true) { while (true) step(queue.take()) } }

    fun play(pcm: ByteArray, rate: Int) { queue.put(Piece(round.get(), pcm, rate)) }

    /** Runs [then] on the speaker thread when everything given so far has been heard. Never runs after [silence]. */
    fun whenHeard(then: () -> Unit) { queue.put(End(round.get(), then)) }

    fun silence() {
        round.incrementAndGet()
        queue.clear()
        try { track?.run { pause(); flush() } } catch (e: IllegalStateException) { /* it was being replaced */ }
    }

    /** A short rising sound that says "I am listening". */
    fun chime() {
        val rate = 24_000
        val length = rate / 6
        val pcm = ByteArray(length * 2)
        for (i in 0 until length) {
            val pitch = if (i < length / 2) 660.0 else 880.0
            val edge = min(1.0, min(i, length - i) / (rate * 0.02))
            val value = (sin(2 * PI * pitch * i / rate) * edge * 5_000).toInt()
            pcm[2 * i] = value.toByte()
            pcm[2 * i + 1] = (value shr 8).toByte()
        }
        play(pcm, rate)
        whenHeard {}
    }

    private var playing = -1
    private var written = 0

    private fun step(item: Any) {
        when (item) {
            is Piece -> if (item.round == round.get()) {
                val out = trackFor(item.rate)
                if (playing != item.round || out.playState != AudioTrack.PLAYSTATE_PLAYING) { playing = item.round; written = 0; out.play() }
                written += out.write(item.pcm, 0, item.pcm.size).coerceAtLeast(0) / 2
            }
            is End -> {
                val out = track
                if (out != null && playing == item.round && item.round == round.get() && out.playState == AudioTrack.PLAYSTATE_PLAYING) {
                    out.stop() // plays what is left first
                    val limit = System.nanoTime() + (written * 1_000_000_000L / out.sampleRate) + 1_000_000_000L
                    while (item.round == round.get() && out.playbackHeadPosition < written && System.nanoTime() < limit) Thread.sleep(20)
                }
                if (item.round == round.get()) item.then()
            }
        }
    }

    private fun trackFor(rate: Int): AudioTrack {
        track?.let { if (it.sampleRate == rate) return it else it.release() }
        val smallest = AudioTrack.getMinBufferSize(rate, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)
        return AudioTrack(
            AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build(),
            AudioFormat.Builder().setSampleRate(rate).setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build(),
            maxOf(smallest, rate / 2), AudioTrack.MODE_STREAM, AudioManager.AUDIO_SESSION_ID_GENERATE,
        ).also { track = it }
    }
}
