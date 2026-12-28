package io.aadhi.core

import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.random.Random
import kotlin.test.*

/** Uses the models the app ships and short clips of synthetic speech: raw mono 16-bit sound at 16,000 Hz. */
class WakeWordTest {
    private val models = File("../app/src/main/assets/wakeword")
    private val wake = WakeWord(File(models, "spectrogram.onnx").readBytes(), File(models, "speech_features.onnx").readBytes(), File(models, "hey_aadhi.onnx").readBytes())
    @AfterTest fun close() = wake.close()

    private fun clip(name: String): ShortArray {
        val bytes = javaClass.getResourceAsStream("/$name.pcm")!!.readBytes()
        return ShortArray(bytes.size / 2).also { ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer().get(it) }
    }

    /** A quiet room before and after, as on a real device. */
    private fun wakes(sound: ShortArray): Int {
        val room = Random(1)
        fun quiet(seconds: Int) = ShortArray(seconds * 16_000) { room.nextInt(-20, 20).toShort() }
        val all = quiet(3) + sound + quiet(1)
        return (0..all.size - WakeWord.FRAME step WakeWord.FRAME).count { wake.hears(all.copyOfRange(it, it + WakeWord.FRAME)) }
    }

    @Test fun wakesOnceForItsName() {
        for (voice in listOf("hey-aadhi-english", "hey-aadhi-hindi", "hey-aadhi-malayalam")) assertEquals(1, wakes(clip(voice)), voice)
    }

    @Test fun ignoresOtherSpeech() {
        assertEquals(0, wakes(ShortArray(16_000)))
        assertEquals(0, wakes(clip("other-speech")))
    }

    @Test fun refusesTheWrongAmount() { assertFailsWith<IllegalArgumentException> { wake.score(ShortArray(100)) } }
}
