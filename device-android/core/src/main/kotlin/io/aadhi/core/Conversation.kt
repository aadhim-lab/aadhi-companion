package io.aadhi.core

import java.util.UUID

enum class Phase { IDLE, LISTENING, THINKING, SPEAKING, CONFIRMING }

data class ConversationState(
    val phase: Phase = Phase.IDLE,
    val heard: String = "",
    val reply: String = "",
    val sources: List<Source> = emptyList(),
    val proposal: Proposal? = null,
    val problem: Boolean = false,
    /** Language of [reply], which can differ from the user's own. */
    val language: String = "en-IN",
    /** The platform's own voice is speaking [reply], so the device must not speak it too. */
    val spokenByPlatform: Boolean = false,
    /** The person is talking, not typing, so Aadhi may listen again after the answer. */
    val byVoice: Boolean = false,
)

/**
 * The turn-by-turn rules, kept free of Android so they can be tested.
 * Every result carries the turn it belongs to, so an answer that arrives after Cancel is ignored.
 */
class Conversation(
    private val backend: AadhiBackend,
    private val reminders: ReminderBook,
    private val language: () -> String,
    private val onChange: (ConversationState) -> Unit,
) {
    /** What Aadhi itself says, in the user's language. */
    val words get() = Words.of(language())
    @Volatile var state = ConversationState(); private set
    private var turn = 0
    private var sessionId: String? = null

    @Synchronized fun listen(): Int { turn++; set(ConversationState(Phase.LISTENING, byVoice = true)); return turn }

    /**
     * Opens the microphone again after an answer, so the person can go on without calling Aadhi. The answer stays on screen.
     * Returns null when nobody was talking, something failed, or the answer needs a tap: an action for others is never approved by voice.
     */
    @Synchronized fun listenAgain(): Int? {
        if (!state.byVoice || state.problem || state.proposal is Proposal.Action) return null
        when (state.phase) {
            Phase.IDLE -> set(state.copy(phase = Phase.LISTENING, heard = ""))
            Phase.CONFIRMING -> {}
            else -> return null
        }
        return ++turn
    }

    @Synchronized fun partial(forTurn: Int, text: String) { if (forTurn == turn && state.phase == Phase.LISTENING) set(state.copy(heard = text, reply = "")) }
    @Synchronized fun cancel() { turn++; set(ConversationState()) }

    /** Aadhi speaks first. Never interrupts a conversation. When it [asks] something, it listens for the answer. */
    @Synchronized fun announce(text: String, asks: Boolean = false): Boolean {
        if (state.phase != Phase.IDLE) return false
        turn++
        set(ConversationState(Phase.SPEAKING, reply = text, language = words.tag, byVoice = asks))
        return true
    }

    @Synchronized fun fail(forTurn: Int, message: String) {
        if (forTurn == turn) set(state.copy(phase = Phase.SPEAKING, reply = message, proposal = null, problem = true, language = words.tag, spokenByPlatform = false))
    }

    @Synchronized fun spoken() {
        if (state.phase == Phase.SPEAKING) set(state.copy(phase = if (state.proposal != null) Phase.CONFIRMING else Phase.IDLE))
    }

    /**
     * The live voice events below belong to the call that [listen] started, so each carries its turn.
     * One call can hold many questions, so a new question keeps the same turn.
     */
    @Synchronized fun heard(forTurn: Int, text: String) {
        if (forTurn == turn) set(ConversationState(Phase.THINKING, heard = text, byVoice = true))
    }

    @Synchronized fun answered(forTurn: Int, reply: VoiceReply) {
        if (forTurn == turn) set(state.copy(phase = Phase.SPEAKING, reply = reply.text, sources = reply.sources,
            proposal = reply.proposal, language = reply.language, spokenByPlatform = true))
    }

    /** The person spoke over Aadhi. A proposal they have not answered is dropped, so an old one can't be approved later. */
    @Synchronized fun interrupted(forTurn: Int) { if (forTurn == turn) set(ConversationState(Phase.LISTENING, byVoice = true)) }

    /** Aadhi has finished speaking and still listens. The last answer stays on screen. */
    @Synchronized fun followUp(forTurn: Int) {
        if (forTurn == turn && state.phase == Phase.SPEAKING) set(state.copy(phase = if (state.proposal != null) Phase.CONFIRMING else Phase.LISTENING))
    }

    /** The call ended quietly. */
    @Synchronized fun hungUp(forTurn: Int) {
        if (forTurn == turn && state.phase != Phase.CONFIRMING) set(state.copy(phase = Phase.IDLE, heard = ""))
    }

    /** Blocks while the platform answers. */
    fun submit(text: String, input: String) {
        val mine = synchronized(this) {
            turn++
            set(ConversationState(Phase.THINKING, heard = text, byVoice = input == "voice"))
            turn
        }
        try {
            val lang = language()
            val session = synchronized(this) { sessionId } ?: backend.startSession(lang).also { synchronized(this) { sessionId = it } }
            val reply = backend.sendTurn(session, TurnRequest(text, input, lang, UUID.randomUUID().toString()))
            synchronized(this) {
                if (mine == turn) set(state.copy(phase = Phase.SPEAKING, reply = reply.replyText, sources = reply.sources, proposal = reply.proposal, language = reply.language))
            }
        } catch (e: BackendException) {
            synchronized(this) { if (e.status == 404) sessionId = null }
            fail(mine, if (e.status == 401) words.unlinked else words.offline)
        }
    }

    /** Takes the proposal exactly once, so a double tap cannot run it twice. Blocks. */
    fun decide(accepted: Boolean) {
        val (mine, proposal) = synchronized(this) {
            val waiting = state.proposal ?: return
            turn++
            set(state.copy(phase = if (accepted) Phase.THINKING else Phase.SPEAKING, proposal = null, language = words.tag, spokenByPlatform = false,
                reply = if (accepted) state.reply else words.declined))
            turn to waiting
        }
        if (!accepted) return
        val message = try {
            when (proposal) {
                is Proposal.Memory -> { backend.confirmMemory(proposal.id); words.memorySaved }
                is Proposal.Reminder -> { reminders.add(proposal); words.reminderSet }
                is Proposal.Action -> {
                    val result = backend.confirmAction(proposal)
                    val reference = result.reference?.let { " " + words.reference(it) }.orEmpty()
                    when (result.status) {
                        "sent" -> words.requestSent + reference
                        "demo" -> words.onlyDemo
                        else -> words.unsureStatus(result.status)
                    }
                }
            }
        } catch (e: BackendException) {
            fail(mine, words.unconfirmed)
            return
        }
        synchronized(this) { if (mine == turn) set(state.copy(phase = Phase.SPEAKING, reply = message, language = words.tag, spokenByPlatform = false)) }
    }

    private fun set(next: ConversationState) { state = next; onChange(next) }
}
