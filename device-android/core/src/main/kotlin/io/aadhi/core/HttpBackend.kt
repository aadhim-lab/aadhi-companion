package io.aadhi.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.net.URLEncoder
import java.security.MessageDigest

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
    /** Languages this device may offer, each named in its own script. An older platform sends none. */
    val languages: Map<String, String> = emptyMap(),
    val mode: String = "personal",
    @SerialName("camera_enabled") val cameraEnabled: Boolean = true,
    @SerialName("mic_enabled") val micEnabled: Boolean = true,
    /** True when the platform can hear and speak for the device. */
    val voice: Boolean = false,
    /** Short questions to offer on the home screen. */
    val suggestions: List<String> = emptyList(),
    val role: Role? = null,
)

/** Waits for a signed-in person to type [code] on the platform. [claim] is the secret that then collects the device's identity. */
@Serializable
data class Claim(val claim: String, val code: String, @SerialName("expires_in") val expiresIn: Int)

/** What the platform shows staff about this device. Battery values are null on a device without one. */
data class DeviceHealth(val versionName: String, val versionCode: Int, val batteryPercent: Int?, val charging: Boolean?)

/** A newer app published on the platform. */
@Serializable
data class Release(
    @SerialName("version_code") val versionCode: Int,
    @SerialName("version_name") val versionName: String,
    val size: Long,
    val sha256: String,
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
        @SerialName("version_code") val versionCode: Int,
        @SerialName("battery_percent") val batteryPercent: Int?,
        val charging: Boolean?,
    )
    @Serializable private data class LanguageChoice(val language: String)
    @Serializable private data class UpdateReply(val update: Release? = null)

    fun config(): DeviceConfig =
        decode(call("GET", "/v1/devices/${enc(credentials.deviceId)}/config"))

    fun heartbeat(health: DeviceHealth, configVersion: Int) {
        call("POST", "/v1/devices/${enc(credentials.deviceId)}/heartbeat", WithoutNulls.encodeToString(Heartbeat.serializer(),
            Heartbeat(health.versionName, configVersion, health.versionCode, health.batteryPercent, health.charging)))
    }

    /** Refused with 409 when the language belongs to the device's business role. */
    fun chooseLanguage(tag: String) {
        call("PUT", "/v1/devices/me/language", AadhiJson.encodeToString(LanguageChoice.serializer(), LanguageChoice(tag)))
    }

    /** The newer version to install, or null. A platform that can't publish updates yet also gives null. */
    fun update(versionCode: Int): Release? = try {
        decode<UpdateReply>(call("GET", "/v1/devices/me/update?version_code=$versionCode")).update?.takeIf { it.versionCode > versionCode }
    } catch (e: BackendException) { if (e.status == 404) null else throw e }

    /** Saves the app to [target] and keeps it only when its size and fingerprint are exactly as published. */
    fun download(release: Release, target: File) {
        if (release.size !in 1..LARGEST_UPDATE) throw BackendException("The update has an impossible size")
        val digest = MessageDigest.getInstance("SHA-256")
        var good = false
        try {
            val connection = open(base + "/v1/devices/me/update/file", "GET", credentials.deviceToken, 30_000)
            try {
                if (connection.responseCode != 200) throw BackendException("The platform answered with error ${connection.responseCode}", connection.responseCode)
                var total = 0L
                connection.inputStream.use { from ->
                    target.outputStream().use { to ->
                        val part = ByteArray(64 * 1024)
                        while (true) {
                            val count = from.read(part)
                            if (count < 0) break
                            total += count
                            if (total > release.size) break
                            digest.update(part, 0, count)
                            to.write(part, 0, count)
                        }
                    }
                }
                val found = digest.digest().joinToString("") { "%02x".format(it) }
                if (total != release.size || !found.equals(release.sha256, ignoreCase = true)) throw BackendException("The update did not arrive intact")
                good = true
            } finally { connection.disconnect() }
        } catch (e: IOException) {
            throw BackendException("Could not download the update", cause = e)
        } finally { if (!good) target.delete() }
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
        private const val LARGEST_UPDATE = 300L * 1024 * 1024
        private val WithoutNulls = Json(AadhiJson) { explicitNulls = false }

        @Serializable private data class RegisterRequest(
            @SerialName("provisioning_token") val provisioningToken: String,
            val model: String,
            @SerialName("app_version") val appVersion: String,
        )

        @Serializable private data class ClaimRequest(val model: String, @SerialName("app_version") val appVersion: String)
        @Serializable private data class Collect(val claim: String)
        @Serializable private data class Collected(
            val status: String,
            @SerialName("device_id") val deviceId: String? = null,
            @SerialName("device_token") val deviceToken: String? = null,
        )

        fun claim(baseUrl: String, model: String, appVersion: String): Claim =
            decode(request(checkedBase(baseUrl) + "/v1/devices/claims", "POST",
                AadhiJson.encodeToString(ClaimRequest.serializer(), ClaimRequest(model, appVersion)), null, 15_000))

        /** Null while nobody has typed the code. Fails with 404 when the code is too old. */
        fun collect(baseUrl: String, claim: String): DeviceCredentials? {
            val found: Collected = decode(request(checkedBase(baseUrl) + "/v1/devices/claims/collect", "POST",
                AadhiJson.encodeToString(Collect.serializer(), Collect(claim)), null, 15_000))
            return if (found.deviceId != null && found.deviceToken != null) DeviceCredentials(found.deviceId, found.deviceToken) else null
        }

        fun register(baseUrl: String, provisioningToken: String, model: String, appVersion: String): DeviceCredentials =
            decode(request(checkedBase(baseUrl) + "/v1/devices/register", "POST",
                AadhiJson.encodeToString(RegisterRequest.serializer(),
                    RegisterRequest(provisioningToken, model, appVersion)), null, 15_000))

        /** Plain HTTP is accepted only for a server on the same machine, used in tests. */
        internal fun checkedBase(url: String): String {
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

        private fun open(url: String, method: String, token: String?, timeoutMs: Int) = (URI(url).toURL().openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = timeoutMs
            readTimeout = timeoutMs
            instanceFollowRedirects = false
            token?.let { setRequestProperty("Authorization", "Bearer $it") }
        }

        private fun request(url: String, method: String, body: String?, token: String?, timeoutMs: Int): String {
            val connection = open(url, method, token, timeoutMs)
            try {
                connection.setRequestProperty("Accept", "application/json")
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
