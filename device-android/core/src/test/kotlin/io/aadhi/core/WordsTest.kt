package io.aadhi.core

import java.time.Clock
import java.time.Instant
import java.time.LocalTime
import java.time.ZoneId
import kotlin.test.*

class WordsTest {
    private val india = ZoneId.of("Asia/Kolkata")
    private val store = FileStore(kotlin.io.path.createTempDirectory().toFile())
    /** Monday 28 December 2026, 8:05 in the evening. */
    private val demo = DemoBackend(store, Clock.fixed(Instant.parse("2026-12-28T14:35:00Z"), india))
    private fun ask(text: String, language: String) = demo.sendTurn("s", TurnRequest(text, "touch", language, "k"))

    /** Every fixed text of a language, so none can be left in English by mistake. */
    private fun texts(words: Words) = Words::class.java.declaredFields.filter { it.type == String::class.java }
        .onEach { it.isAccessible = true }.associate { it.name to it.get(words) as String } - "tag"

    @Test fun everyLanguageIsWrittenInItsOwnScript() {
        val scripts = mapOf("hi-IN" to 0x0900..0x097F, "ta-IN" to 0x0B80..0x0BFF, "te-IN" to 0x0C00..0x0C7F, "kn-IN" to 0x0C80..0x0CFF)
        assertEquals(listOf("en-IN") + scripts.keys, Words.all.map { it.tag })
        for ((tag, script) in scripts) {
            val words = Words.of(tag)
            val filled = listOf(words.charging(7), words.battery(7), words.chargeForStaff(7), words.lowBattery(7)).onEach { assertContains(it, "7") } +
                listOf(words.nameOrTap("Asha"), words.tapFace("Asha"), words.reminderDue("Asha"), words.reference("Asha"), words.unsureStatus("Asha"),
                    words.greeting(8, "Asha"), words.greeting(13, "Asha"), words.greeting(19, "Asha"), words.connectSteps("Asha"), words.connectTo("Asha")).onEach { assertContains(it, "Asha") }
            val lists = words.asksTime + words.asksDate + words.saysHello + words.asksWho + words.asksHelp + words.examples
            for (text in texts(words).values + filled + lists) {
                assertTrue(text.any { it.code in script }, "$tag is missing: $text")
                // The danda, the full stop of Hindi, belongs to the first block for every Indian script.
                assertTrue(text.none { it.code in 0x0900..0x0DFF && it.code !in script }, "$tag has letters of another script: $text")
            }
        }
        assertEquals("en-IN", Words.of("mr-IN").tag)
    }

    @Test fun answersInTheLanguageOfTheDevice() {
        val questions = mapOf(
            "hi-IN" to listOf("कितने बजे हैं?", "आज की तारीख क्या है", "नमस्ते", "आप कौन हैं", "मदद"),
            "ta-IN" to listOf("இப்போது மணி என்ன", "இன்று என்ன தேதி", "வணக்கம்", "நீங்கள் யார்?", "உதவி"),
            "te-IN" to listOf("సమయం ఎంత", "ఈరోజు తేదీ ఏమిటి", "నమస్తే", "మీరు ఎవరు", "సహాయం"),
            "kn-IN" to listOf("ಸಮಯ ಎಷ್ಟು", "ಇಂದಿನ ದಿನಾಂಕ ಏನು", "ನಮಸ್ಕಾರ", "ನೀವು ಯಾರು", "ಸಹಾಯ"),
        )
        for ((tag, asked) in questions) {
            val words = Words.of(tag)
            val answers = asked.map { ask(it, tag) }
            assertTrue(answers.all { it.language == tag })
            assertContains(answers[0].replyText, words.time(LocalTime.of(20, 5)))
            assertContains(answers[1].replyText, "28")
            assertEquals(listOf(words.helloBack, words.whoIAm, words.help), answers.drop(2).map { it.replyText })
            assertEquals(words.cannotAnswer, ask("xyz", tag).replyText)
            assertContains(ask("Remind me to drink water at 9 PM", tag).replyText, words.time(LocalTime.of(21, 0)))
        }
        assertEquals("रात 8:05", Words.of("hi-IN").time(LocalTime.of(20, 5)))
        assertEquals("8:05 PM", Words.of("en-IN").time(LocalTime.of(20, 5)).uppercase())
    }

    @Test fun speaksItsOwnWordsInTheLanguageOfTheDevice() {
        val talk = Conversation(demo, ReminderBook(store), { "ta-IN" }, {})
        talk.submit("Remember that I like filter coffee", "touch")
        talk.spoken()
        talk.decide(false)
        assertEquals(talk.words.declined to "ta-IN", talk.state.reply to talk.state.language)
        assertEquals("ta-IN", talk.words.tag)
    }

    @Test fun understandsShortAnswers() {
        val said = mapOf(
            "en-IN" to Triple(listOf("Yes", "yes please", "OK, do it."), listOf("No", "no don't", "Don\u2019t do it"), listOf("Stop", "Thank you, Aadhi", "That's all.")),
            "hi-IN" to Triple(listOf("हाँ", "जी हाँ", "ठीक है", "yes"), listOf("नहीं", "मत करो"), listOf("बस", "धन्यवाद।")),
            "ta-IN" to Triple(listOf("ஆம்", "சரி"), listOf("வேண்டாம்", "சரி வேண்டாம்"), listOf("போதும்", "நன்றி")),
            "te-IN" to Triple(listOf("అవును", "సరే"), listOf("వద్దు"), listOf("చాలు")),
            "kn-IN" to Triple(listOf("ಹೌದು", "ಸರಿ"), listOf("ಬೇಡ"), listOf("ಸಾಕು")),
        )
        assertEquals(Words.all.map { it.tag }.toSet(), said.keys)
        for ((tag, answers) in said) {
            val words = Words.of(tag)
            answers.first.forEach { assertEquals(true, words.agrees(it), "$tag $it") }
            answers.second.forEach { assertEquals(false, words.agrees(it), "$tag $it") }
            answers.third.forEach { assertTrue(words.wantsToStop(it), "$tag $it"); assertNotEquals(true, words.agrees(it)) }
            words.examples.forEach { assertNotEquals(words.cannotAnswer, ask(it, tag).replyText, "$tag $it") }
        }
        for (unclear in listOf("", "okay change it to nine", "yes but tomorrow", "yesterday", "what is the time")) assertNull(Words.of("en-IN").agrees(unclear), unclear)
        assertFalse(Words.of("en-IN").wantsToStop("when does the bus stop"))
    }

    @Test fun listensAgainOnlyInASpokenConversation() {
        val talk = Conversation(demo, ReminderBook(store), { "en-IN" }, {})
        talk.submit("What time is it?", "touch"); talk.spoken()
        assertNull(talk.listenAgain(), "a typed question never opens the microphone")
        talk.submit("What time is it?", "voice")
        assertNull(talk.listenAgain(), "not while speaking")
        talk.spoken()
        val answer = talk.state.reply
        val turn = assertNotNull(talk.listenAgain())
        assertEquals(Phase.LISTENING to answer, talk.state.phase to talk.state.reply)
        talk.hungUp(turn); assertEquals(Phase.IDLE, talk.state.phase)
        talk.submit("Remember that I like tea", "voice"); talk.spoken()
        assertNotNull(talk.listenAgain()); assertEquals(Phase.CONFIRMING, talk.state.phase)
        talk.decide(true); talk.spoken(); assertNotNull(talk.listenAgain(), "goes on after a yes")
        val call = talk.listen()
        talk.answered(call, VoiceReply("Send it?", proposal = Proposal.Action("a", "Book", approvalToken = "t"))); talk.followUp(call)
        assertNull(talk.listenAgain(), "an action for others needs a tap")
        talk.cancel(); talk.announce("Good morning", asks = true); talk.spoken(); assertNotNull(talk.listenAgain())
        talk.fail(talk.listen(), "Broken"); talk.spoken(); assertNull(talk.listenAgain())
    }
}
