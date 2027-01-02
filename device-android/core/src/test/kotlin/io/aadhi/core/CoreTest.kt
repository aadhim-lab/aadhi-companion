package io.aadhi.core

import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.nio.file.Files
import java.time.*
import java.util.concurrent.CountDownLatch
import kotlin.concurrent.thread
import kotlin.test.*

class CoreTest {
    private val zone = ZoneId.of("Asia/Kolkata")
    private val now = ZonedDateTime.of(2026, 12, 27, 18, 0, 0, 0, zone)
    private val store = MapStore()
    private val demo = DemoBackend(store, Clock.fixed(now.toInstant(), zone))
    private val book = ReminderBook(store) { zone }
    private fun ask(text: String) = demo.sendTurn("s", TurnRequest(text, "touch", "en-IN", "k"))
    private fun reminder(text: String) = assertIs<Proposal.Reminder>(ask(text).proposal, text)
    private fun talk(backend: AadhiBackend = demo) = Conversation(backend, book, { "en-IN" }, {})

    @Test fun understandsReminderTimes() {
        assertEquals("2026-12-27T20:00:00+05:30", reminder("Remind me to take medicine at 8 pm").at)
        assertEquals("Take medicine", reminder("remind me to take medicine at 8 p.m.").text)
        assertEquals("2026-12-28T07:30:00+05:30", reminder("remind me to walk at 7:30 am").at)
        assertEquals("2026-12-28T20:00:00+05:30", reminder("remind me tomorrow to call Ravi at 8 PM").at)
        assertEquals("2026-12-27T18:10:00+05:30", reminder("remind me to stretch in 10 minutes").at)
        assertEquals("Stretch", reminder("remind me to stretch in 10 minutes").text)
        assertTrue(reminder("remind me to drink water every day at 9 am").daily)
        assertEquals("Drink water", reminder("remind me to drink water every day at 9 am").text)
    }

    @Test fun refusesUnclearTimes() {
        for (text in listOf("remind me to eat at 8", "remind me to eat", "remind me to eat at 25 pm", "remind me to eat at 8:75 pm"))
            assertNull(ask(text).proposal, text)
    }

    @Test fun remembersOnlyAfterConfirmation() {
        val talk = talk()
        talk.submit("Remember that I like filter coffee", "touch")
        assertTrue(demo.memories().isEmpty())
        talk.spoken(); assertEquals(Phase.CONFIRMING, talk.state.phase)
        talk.decide(true); talk.decide(true)
        assertEquals(listOf("I like filter coffee"), demo.memories().map { it.text })
        talk.submit("my name is Asha", "touch"); talk.decide(false)
        assertEquals(1, demo.memories().size)
        demo.forget(demo.memories().single().id)
        assertEquals("I have not saved anything about you.", ask("What do you remember?").replyText)
    }

    @Test fun doesNotPretendToKnow() = assertContains(ask("Who won the match?").replyText, "can't answer")

    @Test fun remindersSurviveRestartAndRepeat() {
        val folder = Files.createTempDirectory("aadhi").toFile()
        val first = ReminderBook(FileStore(folder)) { zone }
        first.add(Proposal.Reminder("Water", "2026-12-27T20:00:00+05:30", true))
        first.add(Proposal.Reminder("Call", "2026-12-27T19:00:00+05:30"))
        val second = ReminderBook(FileStore(folder)) { zone }
        assertEquals("Call", second.next()?.text)
        assertTrue(second.takeDue(now.toInstant()).isEmpty())
        // Device was off for three days: each reminder is given once, then daily moves on.
        assertEquals(2, second.takeDue(now.plusDays(3).toInstant()).size)
        assertEquals(now.plusDays(3).withHour(20).toEpochSecond(), second.next()?.dueEpochSeconds)
        assertEquals(1, second.all().size)
        folder.deleteRecursively()
    }

    @Test fun greetsOnceAndRespectsQuietHours() {
        val profile = Profile(greetingEnabled = true, greetingTime = "08:00")
        val day = LocalDate.of(2026, 12, 28)
        assertFalse(Greeting.isDue(profile, day.atTime(7, 59)))
        assertTrue(Greeting.isDue(profile, day.atTime(8, 0)))
        assertFalse(Greeting.isDue(profile, day.atTime(10, 0)))
        assertFalse(Greeting.isDue(Greeting.markDone(profile, day), day.atTime(8, 30)))
        assertFalse(Greeting.isDue(profile.copy(greetingTime = "23:00"), day.atTime(23, 5)))
        assertFalse(Greeting.isDue(profile.copy(greetingEnabled = false), day.atTime(8, 0)))
    }

    @Test fun pinLocksAfterFiveWrongTries() {
        var time = 0L
        val pin = PinLock(store) { time }
        pin.set("1234")
        assertFalse("1234" in store.read("pin")!!)
        repeat(4) { assertEquals(PinLock.Result.WRONG, pin.check("0000")) }
        assertEquals(PinLock.Result.LOCKED, pin.check("0000"))
        assertEquals(PinLock.Result.LOCKED, pin.check("1234"))
        time = 60_001
        assertEquals(PinLock.Result.OK, pin.check("1234"))
        assertFailsWith<IllegalArgumentException> { pin.set("12") }
    }

    @Test fun lateAnswerAfterCancelIsIgnored() {
        val started = CountDownLatch(1); val release = CountDownLatch(1)
        val slow = object : AadhiBackend by demo {
            override fun sendTurn(sessionId: String, request: TurnRequest): TurnReply {
                started.countDown(); release.await(); return demo.sendTurn(sessionId, request)
            }
        }
        val talk = talk(slow)
        val worker = thread { talk.submit("hello", "voice") }
        started.await(); talk.cancel(); release.countDown(); worker.join()
        assertEquals(ConversationState(), talk.state)
    }

    @Test fun reportsOfflineAndDoesNotInterrupt() {
        val talk = talk(HttpBackend("http://127.0.0.1:9", DeviceCredentials("d", "t"), 500))
        talk.submit("hello", "voice")
        assertTrue(talk.state.problem); assertEquals(talk.words.offline, talk.state.reply)
        assertFalse(talk.announce("Good morning"))
        talk.spoken(); assertTrue(talk.announce("Good morning"))
    }

    @Test fun speaksTheAgreedPlatformFormat() {
        val seen = mutableListOf<String>()
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") { x ->
            val body = x.requestBody.readBytes().decodeToString()
            seen += "${x.requestMethod} ${x.requestURI} ${x.requestHeaders.getFirst("Authorization")} $body"
            val answer = when (x.requestURI.path) {
                "/v1/devices/register" -> """{"device_id":"d1","device_token":"secret"}"""
                "/v1/sessions" -> """{"session_id":"s1"}"""
                "/v1/sessions/s1/turns" -> """{"turn_id":"t1","reply_text":"Book it?","language":"en-IN","new_field":1,
                    "sources":[{"title":"Guide"}],"proposal":{"type":"action","id":"a1","title":"Create task","fields":{"name":"Call"},"approval_token":"once"}}"""
                "/v1/actions/a1/confirm" -> """{"status":"sent","reference":"TASK-7"}"""
                else -> "{}"
            }.toByteArray()
            x.sendResponseHeaders(200, answer.size.toLong()); x.responseBody.use { it.write(answer) }
        }
        server.start()
        try {
            val url = "http://127.0.0.1:${server.address.port}"
            val credentials = HttpBackend.register(url, "one-time", "bench", "0.1")
            val talk = talk(HttpBackend(url, credentials))
            talk.submit("create a task", "voice")
            assertEquals("Guide", talk.state.sources.single().title)
            assertTrue(seen.none { "confirm" in it })
            talk.decide(true); talk.decide(true)
            assertContains(talk.state.reply, "TASK-7")
            assertEquals(1, seen.count { "/v1/actions/a1/confirm Bearer secret" in it && "once" in it })
        } finally { server.stop(0) }
    }

    @Test fun showsTheAnswerWhenAProposalIsUnknown() {
        val form = """"proposal":{"type":"form","task_id":"t1","title":"Register"}"""
        assertEquals(TurnReply("t", "Here is the form"), AadhiJson.decodeFromString("""{"turn_id":"t","reply_text":"Here is the form",$form}"""))
        assertEquals(VoiceReply("Here is the form"), AadhiJson.decodeFromString("""{"type":"reply","text":"Here is the form",$form}"""))
        assertNull(AadhiJson.decodeFromString<TurnReply>("""{"turn_id":"t","reply_text":"Hi","proposal":null}""").proposal)
    }

    @Test fun readsRoleFromConfig() {
        val text = """{"config_version":3,"role":{"id":"r1","name":"Exam desk","tasks":[{"kind":"exam"}],"allow":{"camera":false}}}"""
        assertEquals(Role("r1", "Exam desk"), AadhiJson.decodeFromString<DeviceConfig>(text).role)
        assertNull(AadhiJson.decodeFromString<DeviceConfig>("""{"config_version":3,"role":null}""").role)
    }

    @Test fun connectsByAShortCode() {
        val seen = mutableListOf<String>()
        val answers = ArrayDeque(listOf(201 to """{"claim":"long-secret","code":"482913","expires_in":600}""", 200 to """{"status":"waiting"}""",
            200 to """{"status":"ready","device_id":"d1","device_token":"secret"}""", 404 to "{}"))
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") { x ->
            seen += "${x.requestMethod} ${x.requestURI} ${x.requestBody.readBytes().decodeToString()}"
            val (status, answer) = answers.removeFirst()
            x.sendResponseHeaders(status, answer.length.toLong()); x.responseBody.use { it.write(answer.toByteArray()) }
        }
        server.start()
        try {
            val url = "http://127.0.0.1:${server.address.port}"
            val claim = HttpBackend.claim(url, "bench", "0.4")
            assertEquals(Claim("long-secret", "482913", 600), claim)
            assertNull(HttpBackend.collect(url, claim.claim))
            assertEquals(DeviceCredentials("d1", "secret"), HttpBackend.collect(url, claim.claim))
            assertEquals(404, assertFailsWith<BackendException> { HttpBackend.collect(url, claim.claim) }.status)
            assertEquals(listOf("""POST /v1/devices/claims {"model":"bench","app_version":"0.4"}""", """POST /v1/devices/claims/collect {"claim":"long-secret"}"""), seen.take(2))
        } finally { server.stop(0) }
    }

    @Test fun followsAndChangesThePlatformLanguage() {
        val config = AadhiJson.decodeFromString<DeviceConfig>("""{"config_version":3,"language":"kn-IN","languages":{"en-IN":"English","kn-IN":"ಕನ್ನಡ"}}""")
        assertEquals("kn-IN" to "ಕನ್ನಡ", config.language to config.languages["kn-IN"])
        var seen = ""; var status = 204
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") { x ->
            seen = "${x.requestMethod} ${x.requestURI} ${x.requestBody.readBytes().decodeToString()}"
            x.sendResponseHeaders(status, -1); x.close()
        }
        server.start()
        try {
            val platform = HttpBackend("http://127.0.0.1:${server.address.port}", DeviceCredentials("d1", "secret"))
            platform.chooseLanguage("te-IN")
            assertEquals("""PUT /v1/devices/me/language {"language":"te-IN"}""", seen)
            status = 409
            assertEquals(409, assertFailsWith<BackendException> { platform.chooseLanguage("te-IN") }.status)
        } finally { server.stop(0) }
    }

    @Test fun reportsHealthAndChecksUpdates() {
        val app = ByteArray(200_000) { it.toByte() }
        val real = java.security.MessageDigest.getInstance("SHA-256").digest(app).joinToString("") { "%02x".format(it) }
        var published = """{"update":{"version_code":7,"version_name":"0.7","size":${app.size},"sha256":"$real"}}"""
        var health = ""
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") { x ->
            val body = x.requestBody.readBytes().decodeToString()
            val answer = when (x.requestURI.path) {
                "/v1/devices/me/update" -> published.toByteArray()
                "/v1/devices/me/update/file" -> app
                else -> "{}".toByteArray().also { health = body }
            }
            x.sendResponseHeaders(200, answer.size.toLong()); x.responseBody.use { it.write(answer) }
        }
        server.start()
        val file = Files.createTempFile("aadhi", ".apk").toFile()
        try {
            val platform = HttpBackend("http://127.0.0.1:${server.address.port}", DeviceCredentials("d1", "secret"))
            platform.heartbeat(DeviceHealth("0.6", 6, 18, false), 3)
            assertEquals("""{"app_version":"0.6","config_version":3,"version_code":6,"battery_percent":18,"charging":false}""", health)
            platform.heartbeat(DeviceHealth("0.6", 6, null, null), 3)
            assertEquals("""{"app_version":"0.6","config_version":3,"version_code":6}""", health)

            assertNull(platform.update(7), "the same version is not an update")
            val release = assertNotNull(platform.update(6))
            platform.download(release, file)
            assertContentEquals(app, file.readBytes())
            for (wrong in listOf(release.copy(sha256 = "0".repeat(64)), release.copy(size = release.size - 1), release.copy(size = release.size + 1), release.copy(size = 0))) {
                file.writeText("old")
                assertFailsWith<BackendException> { platform.download(wrong, file) }
                assertTrue(wrong.size == 0L || !file.exists(), "a bad download is not kept")
            }
            published = """{"update":null}"""
            assertNull(platform.update(6))
        } finally { server.stop(0); file.delete() }
    }

    @Test fun refusesUnencryptedPlatform() {
        assertFailsWith<IllegalArgumentException> { HttpBackend("http://example.com", DeviceCredentials("d", "t")) }
    }

    /** Runs against a real platform when AADHI_URL and AADHI_CODE are set, and is skipped otherwise. */
    @Test fun worksWithTheRealPlatform() {
        val url = System.getenv("AADHI_URL") ?: return
        val backend = HttpBackend(url, HttpBackend.register(url, System.getenv("AADHI_CODE"), "bench", "0.1"))
        val config = backend.config()
        backend.heartbeat(DeviceHealth("0.1", 1, 80, true), config.configVersion)
        val talk = talk(backend)
        talk.submit("Remember that I like filter coffee", "touch")
        assertIs<Proposal.Memory>(talk.state.proposal, talk.state.toString())
        assertTrue(backend.memories().isEmpty())
        talk.decide(true)
        assertFalse(talk.state.problem)
        val saved = backend.memories().single()
        assertContains(saved.text.lowercase(), "filter coffee")
        backend.forget(saved.id)
        assertTrue(backend.memories().isEmpty())
        talk.submit("Remind me to drink water at 8 pm", "touch")
        assertIs<Proposal.Reminder>(talk.state.proposal, talk.state.toString())
        talk.decide(true)
        assertEquals(1, book.all().size)
        val revoked = talk(HttpBackend(url, DeviceCredentials("unknown", "wrong")))
        revoked.submit("hello", "touch")
        assertEquals(revoked.words.unlinked, revoked.state.reply)
    }
}
