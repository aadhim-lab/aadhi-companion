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
import java.util.Locale

/** Speech to text through the device's own service. Use from the main thread. */
class Ears(private val context: Context) {
    private var recognizer: SpeechRecognizer? = null
    val available get() = SpeechRecognizer.isRecognitionAvailable(context)

    fun listen(language: String, onPartial: (String) -> Unit, onResult: (String) -> Unit, onError: (String) -> Unit) {
        stop()
        val current = SpeechRecognizer.createSpeechRecognizer(context).also { recognizer = it }
        current.setRecognitionListener(object : RecognitionListener {
            private fun text(results: Bundle?) =
                results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()

            override fun onPartialResults(results: Bundle?) {
                if (recognizer === current) text(results).takeIf { it.isNotBlank() }?.let(onPartial)
            }

            override fun onResults(results: Bundle?) = finish {
                val said = text(results)
                if (said.isBlank()) onError("I did not hear anything. Please try again.") else onResult(said)
            }

            override fun onError(error: Int) = finish {
                onError(when (error) {
                    SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "I did not catch that. Please try again."
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "I need permission to use the microphone."
                    SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "I need internet to understand speech. You can type instead."
                    else -> "The microphone is not working right now. You can type instead."
                })
            }

            private fun finish(then: () -> Unit) {
                if (recognizer !== current) return
                stop()
                then()
            }

            override fun onReadyForSpeech(params: Bundle?) {}
            override fun onBeginningOfSpeech() {}
            override fun onRmsChanged(rmsdB: Float) {}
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
        if (ready == null) { waiting = { say(text, language, id) } } else say(text, language, id)
    }

    private fun say(text: String, language: String, id: Int) {
        if (id != utterance) return
        val spoken = ready == true &&
            engine.setLanguage(Locale.forLanguageTag(language)) >= TextToSpeech.LANG_AVAILABLE &&
            engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, id.toString()) == TextToSpeech.SUCCESS
        if (!spoken) main.postDelayed({ finished(id.toString()) }, (text.length * 60L).coerceIn(2_000, 12_000))
    }

    private fun finished(id: String) {
        if (id == utterance.toString()) onDone?.also { onDone = null }?.invoke()
    }

    fun stop() {
        utterance++
        onDone = null
        waiting = null
        if (ready == true) engine.stop()
    }

    fun close() { stop(); engine.shutdown() }
}
