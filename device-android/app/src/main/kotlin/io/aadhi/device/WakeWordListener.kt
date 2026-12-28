package io.aadhi.device

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import io.aadhi.core.WakeWord
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/** Runs the wake word on the shared microphone. Use from the main thread. */
class WakeWordListener(private val context: Context, private val microphone: Microphone, private val onHeard: () -> Unit) {
    private val main = Handler(Looper.getMainLooper())
    private val on = MutableStateFlow(false)
    val running: StateFlow<Boolean> = on

    /** Made on first use, on the sound thread, because loading takes a moment. */
    private val model = lazy {
        try { WakeWord(asset("spectrogram"), asset("speech_features"), asset("hey_aadhi")) }
        catch (e: Exception) { Log.e("Aadhi", "The wake word can't run on this device", e); null }
    }
    private var broken = false
    private var hearing: ((ShortArray) -> Unit)? = null

    private fun asset(name: String) = context.assets.open("wakeword/$name.onnx").use { it.readBytes() }

    fun start() {
        if (broken || (on.value && microphone.inUse)) return
        var fresh = true
        lateinit var mine: (ShortArray) -> Unit
        mine = { frame ->
            val wake = model.value
            if (fresh) { wake?.reset(); fresh = false }
            if (wake == null) main.post { broken = true; stop() }
            else if (wake.hears(frame)) main.post { if (hearing === mine) onHeard() }
        }
        hearing = mine
        on.value = microphone.listen(mine)
    }

    fun stop() {
        on.value = false
        microphone.release(hearing)
        hearing = null
    }

}
