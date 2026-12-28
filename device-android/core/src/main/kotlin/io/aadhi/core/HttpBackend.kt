package io.aadhi.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.net.URLEncoder

val AadhiJson = Json { ignoreUnknownKeys = true; encodeDefaults = true }

@Serializable
data class DeviceCredentials(
    @SerialName("device_id") val deviceId: String,
    @SerialName("device_token") val deviceToken: String,
)

/** A job a business gives the device. The platform's own page shows its tasks. */
@Serializable data class Role(val id: String, val name: String)

@Serializable
data class DeviceConfig(
    @SerialName("config_version") val configVersion: Int,
    @SerialName("companion_name") val companionName: String = "Aadhi",
    val language: String = "en-IN",
    val mode: String = "personal",
    @SerialName("camera_enabled") val cameraEnabled: Boolean = true,
    @SerialName("mic_enabled") val micEnabled: Boolean = true,
    val role: Role? = null,
)

/** Platform client. The paths follow section 11 of the specification. */
class HttpBackend(
    baseUrl: String,
    private val credentials: DeviceCredentials,
    private val timeoutMs: Int = 15_000,
) : AadhiBackend {
    private val base = checkedBase(baseUrl)
    override val isDemo = false

    @Serializable private data class SessionRequest(@SerialName("device_id") val deviceId: String, val language: String)
    @Serializable private data class SessionReply(@SerialName("session_id") val sessionId: String)
    @Serializable private data class MemoryList(val memories: List<MemoryItem>)
    @Serializable private data class Approval(@SerialName("approval_token") val approvalToken: String)
    @Serializable private data class Heartbeat(
        @SerialName("app_version") val appVersion: String,
        @SerialName("config_version") val configVersion: Int,
    )

    fun config(): DeviceConfig =
        decode(call("GET", "/v1/devices/${enc(credentials.deviceId)}/config"))

    fun heartbeat(appVersion: String, configVersion: Int) {
        call("POST", "/v1/devices/${enc(credentials.deviceId)}/heartbeat",
            AadhiJson.encodeToString(Heartbeat.serializer(), Heartbeat(appVersion, configVersion)))
    }

    override fun startSession(language: String): String =
        decode<SessionReply>(call("POST", "/v1/sessions",
            AadhiJson.encodeToString(SessionRequest.serializer(), SessionRequest(credentials.deviceId, language)))).sessionId

    override fun sendTurn(sessionId: String, request: TurnRequest): TurnReply =
        decode(call("POST", "/v1/sessions/${enc(sessionId)}/turns",
            AadhiJson.encodeToString(TurnRequest.serializer(), request)))

    override fun confirmMemory(id: String) { call("POST", "/v1/memories/${enc(id)}/confirm", "{}") }
    override fun memories(): List<MemoryItem> = decode<MemoryList>(call("GET", "/v1/memories")).memories
    override fun forget(id: String) { call("DELETE", "/v1/memories/${enc(id)}") }

    override fun confirmAction(action: Proposal.Action): ActionResult =
        decode(call("POST", "/v1/actions/${enc(action.id)}/confirm",
            AadhiJson.encodeToString(Approval.serializer(), Approval(action.approvalToken))))

    private fun call(method: String, path: String, body: String? = null) =
        request(base + path, method, body, credentials.deviceToken, timeoutMs)

    companion object {
        @Serializable private data class RegisterRequest(
            @SerialName("provisioning_token") val provisioningToken: String,
            val model: String,
            @SerialName("app_version") val appVersion: String,
        )

        fun register(baseUrl: String, provisioningToken: String, model: String, appVersion: String): DeviceCredentials =
            decode(request(checkedBase(baseUrl) + "/v1/devices/register", "POST",
                AadhiJson.encodeToString(RegisterRequest.serializer(),
                    RegisterRequest(provisioningToken, model, appVersion)), null, 15_000))

        /** Plain HTTP is accepted only for a server on the same machine, used in tests. */
        private fun checkedBase(url: String): String {
            val uri = try { URI(url.trim()) } catch (e: Exception) { throw IllegalArgumentException("Invalid platform address") }
            val local = uri.host == "127.0.0.1" || uri.host == "localhost"
            require(uri.host != null && (uri.scheme == "https" || (uri.scheme == "http" && local))) {
                "The platform address must start with https://"
            }
            return url.trim().trimEnd('/')
        }

        private fun enc(part: String) = URLEncoder.encode(part, "UTF-8").replace("+", "%20")

        private inline fun <reified T> decode(text: String): T =
            try { AadhiJson.decodeFromString<T>(text) }
            catch (e: IllegalArgumentException) { throw BackendException("The platform sent an unexpected reply", cause = e) }

        private fun request(url: String, method: String, body: String?, token: String?, timeoutMs: Int): String {
            val connection = URI(url).toURL().openConnection() as HttpURLConnection
            try {
                connection.requestMethod = method
                connection.connectTimeout = timeoutMs
                connection.readTimeout = timeoutMs
                connection.instanceFollowRedirects = false
                connection.setRequestProperty("Accept", "application/json")
                token?.let { connection.setRequestProperty("Authorization", "Bearer $it") }
                if (body != null) {
                    connection.doOutput = true
                    connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                    connection.outputStream.use { it.write(body.toByteArray()) }
                }
                val status = connection.responseCode
                if (status !in 200..299) throw BackendException("The platform answered with error $status", status)
                return connection.inputStream.use { it.readBytes().decodeToString() }
            } catch (e: IOException) {
                throw BackendException("Could not reach the Aadhi platform", cause = e)
            } finally {
                connection.disconnect()
            }
        }
    }
}
