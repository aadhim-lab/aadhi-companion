package io.aadhi.device

import android.annotation.SuppressLint
import android.graphics.Bitmap
import android.net.Uri
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Button
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.foundation.layout.Column
import kotlinx.coroutines.delay
import org.json.JSONObject
import java.io.ByteArrayInputStream

/** What the platform's role page may ask the device to do. */
interface RoleHost {
    val address: String
    val token: String
    val micOff: Boolean
    fun speak(text: String, language: String, done: () -> Unit)
    fun stopSpeaking()
    fun listen(language: String, heard: (String) -> Unit)
    fun stopListening()
    fun leave()
}

/** Calls arrive on a WebView thread, so every action moves to the main thread first. */
private class Bridge(private val view: WebView, private val host: RoleHost, private val trusted: () -> Boolean) {
    private fun run(action: () -> Unit) { view.post { if (trusted()) action() } }

    @JavascriptInterface fun token(): String = if (trusted()) host.token else ""
    @JavascriptInterface fun micOff(): Boolean = host.micOff
    @JavascriptInterface fun speak(text: String, language: String) = run {
        // The page starts to listen when it knows that Aadhi has finished.
        host.speak(text.take(2_000), language) { if (trusted()) view.evaluateJavascript("window.aadhiSpoken && window.aadhiSpoken()", null) }
    }
    @JavascriptInterface fun stopSpeaking() = run { host.stopSpeaking() }
    @JavascriptInterface fun stopListening() = run { host.stopListening() }
    @JavascriptInterface fun leave() = run { host.leave() }
    @JavascriptInterface fun listen(language: String) = run {
        host.listen(language) { heard ->
            if (trusted()) view.evaluateJavascript("window.aadhiHeard && window.aadhiHeard(${JSONObject.quote(heard)})", null)
        }
    }
}

/** Shows only pages from the Aadhi platform the device is linked to. Every other address is blocked. */
private class PlatformOnly(address: String, private val onFailed: () -> Unit) : WebViewClient() {
    private val home = Uri.parse(address)
    @Volatile var trusted = false; private set

    private fun allowed(uri: Uri) = uri.scheme == home.scheme && uri.host == home.host && uri.port == home.port

    override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) { trusted = allowed(Uri.parse(url)) }
    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = !allowed(request.url)
    override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
        if (allowed(request.url)) null
        else WebResourceResponse("text/plain", "utf-8", 403, "Blocked", emptyMap(), ByteArrayInputStream(ByteArray(0)))

    /** Without this, Android closes the whole app when the page's process stops, which would also end the device lock. */
    override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
        trusted = false
        onFailed()
        return true
    }

    override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
        if (request.isForMainFrame) onFailed()
    }
    override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
        if (request.isForMainFrame) onFailed()
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
fun RolePage(host: RoleHost) {
    var failed by remember { mutableStateOf(false) }
    BackHandler {}
    // Nobody may be at the desk to press Try again.
    LaunchedEffect(failed) {
        if (failed) {
            delay(15_000)
            failed = false
        }
    }
    Box(Modifier.fillMaxSize()) {
        if (failed) {
            Column(Modifier.align(Alignment.Center), horizontalAlignment = Alignment.CenterHorizontally) {
                Text(LocalWords.current.pageOffline)
                Button({ failed = false }) { Text(LocalWords.current.tryAgain) }
                TextButton(host::leave) { Text(LocalWords.current.staffSettings) }
            }
        } else {
            AndroidView(modifier = Modifier.fillMaxSize(), onRelease = { host.stopSpeaking(); it.destroy() }, factory = { context ->
                WebView(context).apply {
                    val guard = PlatformOnly(host.address) { failed = true }
                    webViewClient = guard
                    settings.javaScriptEnabled = true
                    // The page reads browser storage when it starts. It never puts the device token there.
                    settings.domStorageEnabled = true
                    settings.allowFileAccess = false
                    settings.allowContentAccess = false
                    settings.setGeolocationEnabled(false)
                    addJavascriptInterface(Bridge(this, host) { guard.trusted }, "AadhiDevice")
                    loadUrl(host.address.trimEnd('/') + "/device.html")
                }
            })
        }
    }
}
