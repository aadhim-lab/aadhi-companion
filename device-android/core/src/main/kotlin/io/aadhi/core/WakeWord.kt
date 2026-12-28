package io.aadhi.core

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import java.nio.FloatBuffer

/**
 * Listens for "Hey Aadhi" on the device. No sound leaves the device until it is heard.
 *
 * Sound becomes a spectrogram, a pretrained speech model turns that into features, and a small model trained
 * for this phrase scores the last 1.3 seconds of features. Use from one thread at a time.
 */
class WakeWord(spectrogram: ByteArray, features: ByteArray, phrase: ByteArray, private val threshold: Float = THRESHOLD) : AutoCloseable {
    private val env = OrtEnvironment.getEnvironment()
    private fun load(model: ByteArray) = OrtSession.SessionOptions().use { options ->
        options.setIntraOpNumThreads(1)
        env.createSession(model, options)
    }
    private val spectrogram = load(spectrogram)
    private val features = load(features)
    private val phrase = load(phrase)

    private val sound = FloatArray(OVERLAP + FRAME)
    private val lines = FloatArray(WINDOW * BANDS)
    private val recent = FloatArray(STEPS * SIZE)
    private var frames = 0
    private var above = 0

    /** Takes [FRAME] samples at 16,000 Hz. Returns true once each time the phrase is heard. */
    fun hears(frame: ShortArray): Boolean {
        val score = score(frame)
        above = if (score >= threshold) above + 1 else 0
        if (above < IN_A_ROW) return false
        reset()
        return true
    }

    /** From 0 to 1. Always 0 until enough sound has arrived. */
    fun score(frame: ShortArray): Float {
        require(frame.size == FRAME) { "Give $FRAME samples at a time" }
        sound.copyInto(sound, 0, FRAME)
        for (i in 0 until FRAME) sound[OVERLAP + i] = frame[i].toFloat()

        val fresh = run(spectrogram, sound, 1, sound.size.toLong())
        push(lines, FloatArray(fresh.size) { fresh[it] / 10 + 2 })
        push(recent, run(features, lines, 1, WINDOW.toLong(), BANDS.toLong(), 1))
        if (++frames < WARM_UP) return 0f
        return run(phrase, recent, 1, STEPS.toLong(), SIZE.toLong())[0]
    }

    /** Forgets what was heard, so one "Hey Aadhi" is not counted twice. */
    fun reset() { frames = 0; above = 0; sound.fill(0f) }

    private fun push(kept: FloatArray, fresh: FloatArray) {
        kept.copyInto(kept, 0, fresh.size)
        fresh.copyInto(kept, kept.size - fresh.size)
    }

    private fun run(model: OrtSession, input: FloatArray, vararg shape: Long): FloatArray =
        OnnxTensor.createTensor(env, FloatBuffer.wrap(input), shape).use { tensor ->
            model.run(mapOf(model.inputNames.first() to tensor)).use { result ->
                val out = (result[0] as OnnxTensor).floatBuffer
                FloatArray(out.remaining()).also { out.get(it) }
            }
        }

    override fun close() { spectrogram.close(); features.close(); phrase.close() }

    companion object {
        const val FRAME = 1_280
        const val THRESHOLD = 0.7f
        private const val OVERLAP = 480
        private const val WINDOW = 76
        private const val BANDS = 32
        private const val STEPS = 16
        private const val SIZE = 96
        /** Frames until every part of [recent] comes from real sound. */
        private const val WARM_UP = STEPS + WINDOW / 8 + 1
        private const val IN_A_ROW = 2
    }
}
