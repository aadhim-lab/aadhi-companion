package io.aadhi.core

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/** What a voice call reports. Calls arrive on a network thread, one at a time. */
interface VoiceEvents {
    /** Sound may be sent now. Speech will arrive at [sampleRate], mono, 16-bit. */
    fun ready(sampleRate: Int)
    fun partial(text: String) {}
    fun final(text: String) {}
    fun reply(reply: VoiceReply) {}
    fun sound(pcm: ByteArray) {}
    /** The person spoke over Aadhi. Drop sound that has not been played. */
    fun stop() {}
    /** Everything for this reply has been sent. The call stays open for a follow-up. */
    fun done() {}
    fun problem(code: String, message: String) {}
    /** Always the last event, and given once. */
    fun ended(why: VoiceEnd)
}

enum class VoiceEnd { FINISHED, SIGNED_OUT, REPLACED, LOST }

@Serializable
data class VoiceReply(
    val text: String,
    val sources: List<Source> = emptyList(),
    @Serializable(with = KnownProposal::class) val proposal: Proposal? = null,
    val language: String = "en-IN",
)

/** The platform's live voice at /v1/voice. */
class LiveVoice(baseUrl: String, private val token: String) {
    private val address = HttpBackend.checkedBase(baseUrl) + "/v1/voice"

    /** LISTEN gives words without a reply, for forms and for speaking a given text. */
    enum class Mode(internal val wire: String) { TALK("talk"), LISTEN("listen") }

    /** Without a [language], the platform uses the one set for this device. */
    fun open(mode: Mode, events: VoiceEvents, language: String? = null): VoiceCall {
        val call = VoiceCall(mode, language, events)
        call.socket = client.newWebSocket(Request.Builder().url(address).header("Authorization", "Bearer $token").build(), call.listener)
        return call
    }

    private companion object {
        /** Shared by every call. The pings notice a lost network, which would otherwise look like silence. */
        val client: OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(8, TimeUnit.SECONDS).pingInterval(10, TimeUnit.SECONDS).followRedirects(false).build()
    }
}

class VoiceCall internal constructor(private val mode: LiveVoice.Mode, private val language: String?, private val events: VoiceEvents) {
    internal lateinit var socket: WebSocket
    private val over = AtomicBoolean()

    fun hear(pcm: ByteArray) { if (!over.get()) socket.send(pcm.toByteString()) }
    fun say(text: String) = send("say", "text" to text.trim().take(SAY_LIMIT))
    fun interrupt() = send("interrupt")

    /** Ends the call. No event follows. */
    fun close() {
        if (over.compareAndSet(false, true) && !socket.close(1000, null)) socket.cancel()
    }

    private fun send(type: String, vararg fields: Pair<String, String>) {
        if (!over.get()) socket.send(JsonObject((listOf("type" to type) + fields).associate { it.first to JsonPrimitive(it.second) }).toString())
    }

    internal val listener = object : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) {
            send("start", *listOfNotNull("mode" to mode.wire, language?.let { "language" to it }).toTypedArray())
        }

        override fun onMessage(webSocket: WebSocket, bytes: ByteString) { if (!over.get()) events.sound(bytes.toByteArray()) }

        override fun onMessage(webSocket: WebSocket, text: String) {
            if (over.get()) return
            try {
                val body = AadhiJson.parseToJsonElement(text).jsonObject
                fun word(key: String) = body[key]?.jsonPrimitive?.contentOrNull.orEmpty()
                when (word("type")) {
                    "ready" -> events.ready(body["audio"]?.jsonObject?.get("sample_rate")?.jsonPrimitive?.intOrNull ?: 24_000)
                    "partial" -> events.partial(word("text"))
                    "final" -> events.final(word("text"))
                    "reply" -> events.reply(AadhiJson.decodeFromJsonElement(body))
                    "stop" -> events.stop()
                    "done" -> events.done()
                    "error" -> events.problem(word("code"), word("message"))
                }
            } catch (e: IllegalArgumentException) {
                finish(VoiceEnd.LOST)
                webSocket.cancel()
            }
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            webSocket.close(1000, null)
            finish(when (code) { 1000 -> VoiceEnd.FINISHED; 4401 -> VoiceEnd.SIGNED_OUT; 4409 -> VoiceEnd.REPLACED; else -> VoiceEnd.LOST })
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) =
            finish(if (response?.code == 401 || response?.code == 403) VoiceEnd.SIGNED_OUT else VoiceEnd.LOST)
    }

    private fun finish(why: VoiceEnd) { if (over.compareAndSet(false, true)) events.ended(why) }

    companion object { const val SAY_LIMIT = 500 }
}

/** Cuts a long text at sentence ends, or between words, so each piece can be spoken in one request. */
fun speechPieces(text: String, limit: Int): List<String> {
    val pieces = mutableListOf<String>()
    var rest = text.trim()
    while (rest.length > limit) {
        val part = rest.take(limit)
        val cut = part.indexOfLast { it in ".?!।\n" }.takeIf { it > 0 } ?: part.indexOfLast { it.isWhitespace() }.takeIf { it > 0 } ?: (limit - 1)
        pieces += rest.take(cut + 1).trim()
        rest = rest.drop(cut + 1).trim()
    }
    return pieces + listOf(rest).filter { it.isNotEmpty() }
}
