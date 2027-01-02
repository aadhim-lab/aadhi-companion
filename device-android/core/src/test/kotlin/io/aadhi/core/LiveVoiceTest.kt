package io.aadhi.core

import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.test.*

class LiveVoiceTest {
    /** The platform's side of one call: records what arrives and sends what a test asks for. */
    private class Platform : WebSocketListener() {
        val arrived = LinkedBlockingQueue<String>()
        lateinit var socket: WebSocket
        override fun onOpen(webSocket: WebSocket, response: Response) { socket = webSocket }
        override fun onMessage(webSocket: WebSocket, text: String) { arrived.put(text) }
        override fun onMessage(webSocket: WebSocket, bytes: ByteString) { arrived.put("${bytes.size} bytes") }
        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { arrived.put("closed $code"); webSocket.close(code, null) }
        fun next() = assertNotNull(arrived.poll(5, TimeUnit.SECONDS), "nothing arrived")
    }

    private class Log : VoiceEvents {
        val seen = LinkedBlockingQueue<String>()
        override fun ready(sampleRate: Int) { seen.put("ready $sampleRate") }
        override fun partial(text: String) { seen.put("partial $text") }
        override fun final(text: String) { seen.put("final $text") }
        override fun reply(reply: VoiceReply) { seen.put("reply ${reply.text} ${reply.language} ${reply.proposal}") }
        override fun sound(pcm: ByteArray) { seen.put("sound ${pcm.size}") }
        override fun stop() { seen.put("stop") }
        override fun done() { seen.put("done") }
        override fun problem(code: String, message: String) { seen.put("problem $code") }
        override fun ended(why: VoiceEnd) { seen.put("ended $why") }
        fun next() = assertNotNull(seen.poll(5, TimeUnit.SECONDS), "nothing happened")
    }

    private val server = MockWebServer()
    private val platform = Platform()
    private val log = Log()
    private val voice by lazy { LiveVoice("http://127.0.0.1:${server.port}", "secret") }
    @AfterTest fun end() = server.shutdown()

    @Test fun holdsAConversation() {
        server.enqueue(MockResponse().withWebSocketUpgrade(platform))
        val call = voice.open(LiveVoice.Mode.TALK, log)
        assertEquals("""{"type":"start","mode":"talk"}""", platform.next())
        val request = server.takeRequest()
        assertEquals("/v1/voice", request.path)
        assertEquals("Bearer secret", request.getHeader("Authorization"))

        fun send(text: String) = platform.socket.send(text)
        send("""{"type":"ready","audio":{"encoding":"pcm_s16le","sample_rate":24000,"channels":1}}""")
        assertEquals("ready 24000", log.next())
        call.hear(ByteArray(2_560))
        assertEquals("2560 bytes", platform.next())
        send("""{"type":"partial","text":"Rem"}""")
        send("""{"type":"final","text":"Remember my tea"}""")
        send("""{"type":"reply","text":"Shall I?","sources":[],"proposal":{"type":"memory","id":"m1","text":"Tea"},"language":"ta-IN","mode":"assistant"}""")
        platform.socket.send(ByteArray(480).toByteString())
        send("""{"type":"something new"}""")
        send("""{"type":"stop"}""")
        send("""{"type":"done"}""")
        assertEquals(listOf("partial Rem", "final Remember my tea", "reply Shall I? ta-IN ${Proposal.Memory("m1", "Tea")}", "sound 480", "stop", "done"),
            List(6) { log.next() })
        call.say("  He said \"hi\"  "); call.interrupt()
        assertEquals("""{"type":"say","text":"He said \"hi\""}""", platform.next())
        assertEquals("""{"type":"interrupt"}""", platform.next())
        call.close()
        assertEquals("closed 1000", platform.next())
        call.hear(ByteArray(2))
        assertNull(log.seen.poll(200, TimeUnit.MILLISECONDS), "closing is silent")
    }

    private fun endsWith(code: Int): String {
        server.enqueue(MockResponse().withWebSocketUpgrade(platform))
        voice.open(LiveVoice.Mode.LISTEN, log, "ta-IN")
        assertEquals("""{"type":"start","mode":"listen","language":"ta-IN"}""", platform.next())
        platform.socket.close(code, null)
        return log.next()
    }
    @Test fun endsWhenQuiet() = assertEquals("ended FINISHED", endsWith(1000))
    @Test fun endsWhenReplaced() = assertEquals("ended REPLACED", endsWith(4409))
    @Test fun endsWhenRemoved() = assertEquals("ended SIGNED_OUT", endsWith(4401))
    @Test fun endsWhenRefused() {
        server.enqueue(MockResponse().setResponseCode(403))
        voice.open(LiveVoice.Mode.TALK, log)
        assertEquals("ended SIGNED_OUT", log.next())
    }
    @Test fun endsWhenOffline() {
        LiveVoice("http://127.0.0.1:9", "t").open(LiveVoice.Mode.TALK, log)
        assertEquals("ended LOST", log.next())
        assertFailsWith<IllegalArgumentException> { LiveVoice("http://example.com", "t") }
    }

    @Test fun conversationFollowsTheCall() {
        val store = MapStore()
        val talk = Conversation(DemoBackend(store), ReminderBook(store), { "en-IN" }, {})
        val turn = talk.listen()
        talk.partial(turn, "Rem"); assertEquals("Rem", talk.state.heard)
        talk.heard(turn, "Remember tea"); assertEquals(Phase.THINKING, talk.state.phase)
        val memory = VoiceReply("Shall I?", proposal = Proposal.Memory("m", "Tea"))
        talk.answered(turn, memory)
        assertTrue(talk.state.spokenByPlatform)
        talk.followUp(turn); assertEquals(Phase.CONFIRMING, talk.state.phase)
        talk.hungUp(turn); assertEquals(Phase.CONFIRMING, talk.state.phase, "the question stays on screen")
        talk.heard(turn, "What time is it"); assertNull(talk.state.proposal, "a new question drops the old offer")
        talk.answered(turn, memory); talk.interrupted(turn)
        assertEquals(ConversationState(Phase.LISTENING, byVoice = true), talk.state)
        talk.answered(turn, VoiceReply("Six")); talk.followUp(turn)
        assertEquals(Phase.LISTENING to "Six", talk.state.phase to talk.state.reply)
        talk.hungUp(turn); assertEquals(Phase.IDLE, talk.state.phase)
        talk.cancel(); talk.answered(turn, memory); assertEquals(Phase.IDLE, talk.state.phase)
        val next = talk.listen()
        talk.answered(next, memory); talk.fail(next, "Lost"); assertFalse(talk.state.spokenByPlatform)
    }

    @Test fun cutsLongTextsToSpeak() {
        assertEquals(emptyList(), speechPieces("  ", 10))
        assertEquals(listOf("One. Two.", "Three four"), speechPieces("One. Two. Three four", 11))
        assertEquals(listOf("नमस्ते।", "आप कैसे हैं"), speechPieces("नमस्ते। आप कैसे हैं", 12))
        assertEquals(listOf("one two", "three"), speechPieces("one two three", 9))
        assertEquals(listOf("abcd", "ef"), speechPieces("abcdef", 4))
    }

    /**
     * Runs against a real platform when AADHI_VOICE_URL and AADHI_CODE are set, and is skipped otherwise.
     * The platform needs a speech service that hears "Remember that I like filter coffee".
     */
    @Test fun talksToTheRealPlatform() {
        val url = System.getenv("AADHI_VOICE_URL") ?: return
        val credentials = HttpBackend.register(url, System.getenv("AADHI_CODE"), "bench", "0.1")
        assertTrue(HttpBackend(url, credentials).config().voice)
        val call = LiveVoice(url, credentials.deviceToken).open(LiveVoice.Mode.TALK, log)
        assertEquals("ready 24000", log.next())
        val seen = mutableListOf<String>()
        while (seen.lastOrNull() != "done") {
            call.hear(ByteArray(2_560))
            Thread.sleep(80)
            while (true) seen += log.seen.poll() ?: break
            assertTrue(seen.none { it.startsWith("ended") || it.startsWith("problem") }, seen.toString())
        }
        call.close()
        assertContains(seen, "final Remember that I like filter coffee")
        assertTrue(seen.any { it.startsWith("reply ") }, seen.toString())
        assertTrue(seen.any { it.startsWith("sound") })
        LiveVoice(url, "wrong").open(LiveVoice.Mode.TALK, log)
        assertEquals("ended SIGNED_OUT", log.next())
    }

    /** Needs a platform, the code of a personal device and the code of a device with a role. Skipped otherwise. */
    @Test fun changesLanguageOnTheRealPlatform() {
        val url = System.getenv("AADHI_VOICE_URL") ?: return
        val credentials = HttpBackend.register(url, System.getenv("AADHI_PERSONAL_CODE") ?: return, "bench", "0.3")
        val platform = HttpBackend(url, credentials)
        for (words in Words.all) {
            platform.chooseLanguage(words.tag)
            assertEquals(words.tag, platform.config().language)
            val talk = Conversation(platform, ReminderBook(FileStore(kotlin.io.path.createTempDirectory().toFile())), { words.tag }, {})
            talk.submit("chest pain", "touch")
            assertFalse(talk.state.problem)
            assertEquals(words.tag, talk.state.language, talk.state.reply)
        }
        assertEquals(Words.all.map { it.tag }.toSet(), platform.config().languages.keys.intersect(Words.all.map { it.tag }.toSet()))
        LiveVoice(url, credentials.deviceToken).open(LiveVoice.Mode.LISTEN, log, "ta-IN").apply {
            assertEquals("ready 24000", log.next())
            say(Words.of("ta-IN").hello)
            assertTrue(log.next().startsWith("sound"))
            close()
        }
        val desk = HttpBackend(url, HttpBackend.register(url, System.getenv("AADHI_ROLE_CODE"), "bench", "0.3"))
        assertNotNull(desk.config().role)
        assertEquals(409, assertFailsWith<BackendException> { desk.chooseLanguage("ta-IN") }.status)
    }

    /** Needs a platform and the token of a signed-in owner, who agrees to the code here as they would on the site. */
    @Test fun connectsToTheRealPlatformByAShortCode() {
        val url = System.getenv("AADHI_VOICE_URL") ?: return
        val owner = System.getenv("AADHI_OWNER_TOKEN") ?: return
        val claim = HttpBackend.claim(url, "bench", "0.4")
        assertNull(HttpBackend.collect(url, claim.claim))
        val agree = (java.net.URI("$url/v1/devices/claims/approve").toURL().openConnection() as java.net.HttpURLConnection).apply {
            requestMethod = "POST"; doOutput = true
            setRequestProperty("Authorization", "Bearer $owner"); setRequestProperty("Content-Type", "application/json")
            outputStream.use { it.write("""{"code":"${claim.code}"}""".toByteArray()) }
        }
        assertEquals(204, agree.responseCode)
        val config = HttpBackend(url, assertNotNull(HttpBackend.collect(url, claim.claim))).config()
        assertEquals("personal", config.mode)
        assertTrue(config.suggestions.isNotEmpty())
        assertEquals(404, assertFailsWith<BackendException> { HttpBackend.collect(url, claim.claim) }.status)
    }
}
