package io.aadhi.device

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import io.aadhi.core.Words
import java.util.Locale

/** Speech to text through the device's own service. Use from the main thread. */
class Ears(private val context: Context) {
    private var recognizer: SpeechRecognizer? = null
    val available get() = SpeechRecognizer.isRecognitionAvailable(context)

    /** How loud the person is, from 0 to 1. */
    var onLevel: (Float) -> Unit = {}

    fun listen(language: String, onPartial: (String) -> Unit, onResult: (String) -> Unit, onError: (String) -> Unit) {
        stop()
        val words = Words.of(language)
        val current = SpeechRecognizer.createSpeechRecognizer(context).also { recognizer = it }
        current.setRecognitionListener(object : RecognitionListener {
            private fun text(results: Bundle?) =
                results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()

            override fun onPartialResults(results: Bundle?) {
                if (recognizer === current) text(results).takeIf { it.isNotBlank() }?.let(onPartial)
            }

            override fun onResults(results: Bundle?) = finish {
                val said = text(results)
                if (said.isBlank()) onError(words.heardNothing) else onResult(said)
            }

            override fun onError(error: Int) = finish {
                onError(when (error) {
                    SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> words.notCaught
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> words.micNeedsPermission
                    SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> words.speechNeedsInternet
                    else -> words.micProblem
                })
            }

            private fun finish(then: () -> Unit) {
                if (recognizer !== current) return
                stop()
                then()
            }

            override fun onReadyForSpeech(params: Bundle?) {}
            override fun onBeginningOfSpeech() {}
            override fun onRmsChanged(rmsdB: Float) { if (recognizer === current) onLevel(((rmsdB + 2) / 12).coerceIn(0f, 1f)) }
            override fun onBufferReceived(buffer: ByteArray?) {}
            override fun onEndOfSpeech() {}
            override fun onEvent(eventType: Int, params: Bundle?) {}
        })
        current.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE, language)
            .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true))
    }

    fun stop() {
        recognizer?.let { recognizer = null; it.cancel(); it.destroy() }
    }
}

/** Text to speech. If the device has no voice, the text stays on screen long enough to read. */
class Mouth(context: Context) {
    private val main = Handler(Looper.getMainLooper())
    private var ready: Boolean? = null
    private var waiting: (() -> Unit)? = null
    private var utterance = 0
    private var onDone: (() -> Unit)? = null

    private val engine: TextToSpeech = TextToSpeech(context) { status ->
        main.post {
            ready = status == TextToSpeech.SUCCESS
            waiting?.also { waiting = null }?.invoke()
        }
    }

    init {
        engine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(id: String) {}
            override fun onDone(id: String) { main.post { finished(id) } }
            @Deprecated("Deprecated in Java") override fun onError(id: String) { main.post { finished(id) } }
        })
    }

    fun speak(text: String, language: String, done: () -> Unit) {
        stop()
        onDone = done
        val id = utterance
        if (ready != null) return say(text, language, id)
        waiting = { say(text, language, id) }
        // Some devices never say whether they have a voice. The conversation goes on without sound then.
        main.postDelayed({ if (waiting != null) finished(id.toString()) }, 8_000)
    }

    private fun say(text: String, language: String, id: Int) {
        if (id != utterance) return
        val spoken = ready == true &&
            engine.setLanguage(Locale.forLanguageTag(language)) >= TextToSpeech.LANG_AVAILABLE &&
            engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, id.toString()) == TextToSpeech.SUCCESS
        if (!spoken) main.postDelayed({ finished(id.toString()) }, (text.length * 60L).coerceIn(2_000, 12_000))
    }

    private fun finished(id: String) {
        if (id != utterance.toString()) return
        waiting = null
        onDone?.also { onDone = null }?.invoke()
    }

    fun stop() {
        utterance++
        onDone = null
        waiting = null
        if (ready == true) engine.stop()
    }

    fun close() { stop(); engine.shutdown() }
}
