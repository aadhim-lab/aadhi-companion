package io.aadhi.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** Something Aadhi wants to do. It only happens after the user confirms it on screen. */
@Serializable
sealed class Proposal {
    @Serializable @SerialName("memory")
    data class Memory(val id: String, val text: String) : Proposal()

    /** [at] is an ISO 8601 date-time with offset, for example 2026-12-28T20:00:00+05:30. */
    @Serializable @SerialName("reminder")
    data class Reminder(val text: String, val at: String, val daily: Boolean = false) : Proposal()

    @Serializable @SerialName("action")
    data class Action(
        val id: String,
        val title: String,
        val fields: Map<String, String> = emptyMap(),
        @SerialName("approval_token") val approvalToken: String,
    ) : Proposal()
}

@Serializable data class Source(val title: String)
@Serializable data class MemoryItem(val id: String, val text: String)

@Serializable
data class TurnRequest(
    val text: String,
    val input: String,
    val language: String,
    @SerialName("idempotency_key") val idempotencyKey: String,
)

@Serializable
data class TurnReply(
    @SerialName("turn_id") val turnId: String,
    @SerialName("reply_text") val replyText: String,
    val language: String = "en-IN",
    val sources: List<Source> = emptyList(),
    val proposal: Proposal? = null,
)

@Serializable data class ActionResult(val status: String, val reference: String? = null)

class BackendException(message: String, val status: Int? = null, cause: Throwable? = null) :
    Exception(message, cause)

/** The one place the app talks to the Aadhi platform. Calls block, so run them off the main thread. */
interface AadhiBackend {
    val isDemo: Boolean
    fun startSession(language: String): String
    fun sendTurn(sessionId: String, request: TurnRequest): TurnReply
    fun confirmMemory(id: String)
    fun memories(): List<MemoryItem>
    fun forget(id: String)
    fun confirmAction(action: Proposal.Action): ActionResult
}
