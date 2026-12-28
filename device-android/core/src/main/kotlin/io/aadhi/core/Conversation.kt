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
    @Volatile var state = ConversationState(); private set
    private var turn = 0
    private var sessionId: String? = null

    @Synchronized fun listen(): Int { turn++; set(ConversationState(Phase.LISTENING)); return turn }
    @Synchronized fun partial(forTurn: Int, text: String) { if (forTurn == turn && state.phase == Phase.LISTENING) set(state.copy(heard = text, reply = "")) }
    @Synchronized fun cancel() { turn++; set(ConversationState()) }

    /** Aadhi speaks first. Never interrupts a conversation. */
    @Synchronized fun announce(text: String): Boolean {
        if (state.phase != Phase.IDLE) return false
        turn++
        set(ConversationState(Phase.SPEAKING, reply = text))
        return true
    }

    @Synchronized fun fail(forTurn: Int, message: String) {
        if (forTurn == turn) set(state.copy(phase = Phase.SPEAKING, reply = message, proposal = null, problem = true, language = "en-IN", spokenByPlatform = false))
    }

    @Synchronized fun spoken() {
        if (state.phase == Phase.SPEAKING) set(state.copy(phase = if (state.proposal != null) Phase.CONFIRMING else Phase.IDLE))
    }

    /**
     * The live voice events below belong to the call that [listen] started, so each carries its turn.
     * One call can hold many questions, so a new question keeps the same turn.
     */
    @Synchronized fun heard(forTurn: Int, text: String) {
        if (forTurn == turn) set(ConversationState(Phase.THINKING, heard = text))
    }

    @Synchronized fun answered(forTurn: Int, reply: VoiceReply) {
        if (forTurn == turn) set(state.copy(phase = Phase.SPEAKING, reply = reply.text, sources = reply.sources,
            proposal = reply.proposal, language = reply.language, spokenByPlatform = true))
    }

    /** The person spoke over Aadhi. A proposal they have not answered is dropped, so an old one can't be approved later. */
    @Synchronized fun interrupted(forTurn: Int) { if (forTurn == turn) set(ConversationState(Phase.LISTENING)) }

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
            set(ConversationState(Phase.THINKING, heard = text))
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
            fail(mine, if (e.status == 401) UNLINKED else OFFLINE)
        }
    }

    /** Takes the proposal exactly once, so a double tap cannot run it twice. Blocks. */
    fun decide(accepted: Boolean) {
        val (mine, proposal) = synchronized(this) {
            val waiting = state.proposal ?: return
            turn++
            set(state.copy(phase = if (accepted) Phase.THINKING else Phase.SPEAKING, proposal = null, language = "en-IN", spokenByPlatform = false,
                reply = if (accepted) state.reply else "Okay, I won't."))
            turn to waiting
        }
        if (!accepted) return
        val message = try {
            when (proposal) {
                is Proposal.Memory -> { backend.confirmMemory(proposal.id); "Done. I will remember that." }
                is Proposal.Reminder -> { reminders.add(proposal); "Done. Your reminder is set." }
                is Proposal.Action -> {
                    val result = backend.confirmAction(proposal)
                    val reference = result.reference?.let { " Your reference is $it." }.orEmpty()
                    when (result.status) {
                        "sent" -> "Your request has been sent.$reference"
                        "demo" -> "This was only a demonstration. Nothing was sent to anyone."
                        else -> "I could not confirm that it was done. Its status is ${result.status}."
                    }
                }
            }
        } catch (e: BackendException) {
            fail(mine, "I could not confirm that it was done. Please check before trying again.")
            return
        }
        synchronized(this) { if (mine == turn) set(state.copy(phase = Phase.SPEAKING, reply = message, language = "en-IN", spokenByPlatform = false)) }
    }

    private fun set(next: ConversationState) { state = next; onChange(next) }

    companion object {
        const val UNLINKED = "This device is no longer linked to Aadhi. Please link it again in Settings."
        const val OFFLINE = "I can't reach the Aadhi platform right now. Your reminders still work."
    }
}
